#!/bin/sh

# Launcher public API
#
#   launcher_start_once BIN ARGS_FILE PIDFILE LOG_FILE STABILITY_SECONDS
#   launcher_stop PIDFILE [TIMEOUT [classify-timeout [PINNED_PID BIRTH]]]
#   launcher_is_running PIDFILE
#
# DVTWS_BIN must contain the expected absolute dvtws2 path.
#   launcher_status PIDFILE
#
# Launcher starts exactly one dvtws2 instance. It never uses daemon -r and
# never supervises or restarts a process.

launcher_pidfile_read()
{
    common_pidfile_read "$1"
}

launcher_is_running()
{
    _launcher_running_pid=$(launcher_pidfile_read "$1") || return 1
    common_process_matches "${_launcher_running_pid}" "${DVTWS_BIN:-}"
}

launcher_prepare_argv()
{
    _launcher_args_input="$1"
    _launcher_args_output="$2"
    _launcher_args_tmp="${_launcher_args_output}.tmp.$$"

    common_require_file "${_launcher_args_input}" "dvtws2 argument file" || return 1
    [ -s "${_launcher_args_input}" ] || {
        common_error "dvtws2 argument file is empty"
        return 1
    }

    awk '{
        for (i = 1; i <= NF; i++) {
            print $i
        }
    }' "${_launcher_args_input}" > "${_launcher_args_tmp}" || {
        rm -f "${_launcher_args_tmp}"
        return 1
    }

    [ -s "${_launcher_args_tmp}" ] || {
        rm -f "${_launcher_args_tmp}"
        common_error "dvtws2 argument file contains no arguments"
        return 1
    }

    mv -f "${_launcher_args_tmp}" "${_launcher_args_output}"
}

launcher_stop()
{
    case "$#:${3:-}" in
        1:|2:|3:classify-timeout|5:classify-timeout) ;;
        *) return 1 ;;
    esac
    _launcher_stop_rc=0
    if [ "$#" -eq 5 ]; then
        common_graceful_stop_pidfile "$1" "${DVTWS_BIN:-}" "${2:-5}" "$4" "$5" ||
            _launcher_stop_rc=$?
    else
        common_graceful_stop_pidfile "$1" "${DVTWS_BIN:-}" "${2:-5}" ||
            _launcher_stop_rc=$?
    fi
    [ "$_launcher_stop_rc" -ne 0 ] || return 0
    common_error "engine graceful Stop unconfirmed"
    if [ "${3:-}" = classify-timeout ] && [ "$_launcher_stop_rc" -eq 2 ]; then
        return 2
    fi
    return 1
}
launcher_capture_stderr()
{
    # Read only the current attempt's inode; no stderr bytes reach shell.
    LAUNCHER_STDERR_CODE=
    _launcher_excerpt=$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/engine_start_diagnostics.py" \
        excerpt "${_launcher_once_log}" "${_launcher_once_log_token}" 2>/dev/null) || return 0
    case "$_launcher_excerpt" in
        hostlists-load|ipset-load|out-of-memory|divert4-address-in-use|\
        divert4-permission-denied|divert4-operation-not-permitted)
            LAUNCHER_STDERR_CODE="$_launcher_excerpt" ;;
    esac
}

launcher_start_once()
{
    _launcher_once_bin="$1"
    _launcher_once_args="$2"
    _launcher_once_pidfile="$3"
    _launcher_once_log="$4"
    _launcher_once_stability="${5:-5}"
    # Readiness is all this launcher can attest; no native wait(2) rc.
    LAUNCHER_FAILURE_STAGE=
    LAUNCHER_STDERR_CODE=
    _launcher_once_log_token=
    _launcher_once_daemon="${LAUNCHER_DAEMON_BIN:-/usr/sbin/daemon}"
    _launcher_once_argv=$(mktemp /tmp/zapret-launcher-argv.XXXXXX) ||
        return 1

    [ -x "${_launcher_once_bin}" ] || {
        rm -f "${_launcher_once_argv}"
        common_error "dvtws2 binary is not executable: ${_launcher_once_bin}"
        return 1
    }

    [ -x "${_launcher_once_daemon}" ] || {
        rm -f "${_launcher_once_argv}"
        common_error "daemon binary is not executable: ${_launcher_once_daemon}"
        return 1
    }

    case "${_launcher_once_stability}" in
        ''|*[!0-9]*)
            rm -f "${_launcher_once_argv}"
            common_error "invalid stability window '${_launcher_once_stability}'"
            return 1
            ;;
    esac

    [ "${_launcher_once_stability}" -ge 1 ] || {
        rm -f "${_launcher_once_argv}"
        common_error "stability window must be at least one second"
        return 1
    }

    launcher_prepare_argv "${_launcher_once_args}" "${_launcher_once_argv}" || {
        rm -f "${_launcher_once_argv}"
        return 1
    }

    mkdir -p "$(dirname "${_launcher_once_log}")" || {
        rm -f "${_launcher_once_argv}"
        return 1
    }
    launcher_stop "${_launcher_once_pidfile}" 1 || {
        rm -f "${_launcher_once_argv}"
        common_error "previous engine graceful Stop unconfirmed"
        return 1
    }

    # Create fresh private stdout/stderr inodes only AFTER old Stop. The
    # old daemon's still-open output fd cannot write into this attempt.
    _launcher_once_log_token=$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/engine_start_diagnostics.py" \
        prepare "${_launcher_once_log}" 2>/dev/null) || {
        rm -f "${_launcher_once_argv}"
        common_error "engine log streams could not be prepared"
        return 1
    }
    _launcher_once_stderr="${_launcher_once_log%.log}.stderr.log"

    set -- "${_launcher_once_bin}"
    while IFS= read -r _launcher_once_argument ||
          [ -n "${_launcher_once_argument}" ]; do
        set -- "$@" "${_launcher_once_argument}"
    done < "${_launcher_once_argv}"
    set -- "$@" "--sockarg=0x200" "--user=nobody"

    "${_launcher_once_daemon}" \
        -p "${_launcher_once_pidfile}" \
        -m 2 -o "${_launcher_once_stderr}" \
        "$@" </dev/null >>"${_launcher_once_log}" 2>&1 9>&- || {
            rm -f "${_launcher_once_argv}"
            common_error "failed to launch dvtws2"
            return 1
        }

    rm -f "${_launcher_once_argv}"

    _launcher_once_wait=0
    while [ "${_launcher_once_wait}" -lt 10 ]; do
        launcher_is_running "${_launcher_once_pidfile}" && break
        sleep 1
        _launcher_once_wait=$((_launcher_once_wait + 1))
    done

    launcher_is_running "${_launcher_once_pidfile}" || {
        LAUNCHER_FAILURE_STAGE=no-live-pid
        launcher_capture_stderr
        common_error "dvtws2 did not create a live PID"
        return 1
    }

    _launcher_once_stable=0
    while [ "${_launcher_once_stable}" -lt "${_launcher_once_stability}" ]; do
        launcher_is_running "${_launcher_once_pidfile}" || {
            LAUNCHER_FAILURE_STAGE=stability-unverified
            launcher_capture_stderr
            common_error "dvtws2 readiness became unverified during startup stability window"
            launcher_stop "${_launcher_once_pidfile}" 1
            return 1
        }
        sleep 1
        _launcher_once_stable=$((_launcher_once_stable + 1))
    done
}

launcher_status()
{
    _launcher_status_pidfile="$1"

    if launcher_is_running "${_launcher_status_pidfile}"; then
        _launcher_status_pid=$(launcher_pidfile_read "${_launcher_status_pidfile}")
        echo "zapret is running as pid ${_launcher_status_pid}"
        return 0
    fi

    echo "zapret is not running"
    return 1
}
