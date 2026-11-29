#!/bin/sh

ZAPRET_PROCESS_QUERY_BIN="${ZAPRET_PROCESS_QUERY_BIN:-${SCRIPT_DIR:-/usr/local/opnsense/scripts/OPNsense/Zapret}/process_query.sh}"
COMMON_PS_BIN="${COMMON_PS_BIN:-${ZAPRET_PROCESS_QUERY_BIN}}"
STRATEGY_LAB_SEMANTIC_PS_BIN="${STRATEGY_LAB_SEMANTIC_PS_BIN:-${ZAPRET_PROCESS_QUERY_BIN}}"
STRATEGY_LAB_PS_BIN="${STRATEGY_LAB_PS_BIN:-${ZAPRET_PROCESS_QUERY_BIN}}"
export ZAPRET_PROCESS_QUERY_BIN COMMON_PS_BIN STRATEGY_LAB_SEMANTIC_PS_BIN STRATEGY_LAB_PS_BIN

common_error()
{
    echo "ERROR: $*" >&2
}

common_cleanup_dir()
{
    _common_dir="$1"
    [ -n "${_common_dir}" ] && [ -d "${_common_dir}" ] && rm -rf "${_common_dir}"
}

common_pidfile_read()
{
    _common_pidfile="$1"
    [ -r "${_common_pidfile}" ] || return 1

    _common_pid=$(sed -n '1{s/[[:space:]]//g;p;}' "${_common_pidfile}")
    case "${_common_pid}" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "${_common_pid}" -gt 1 ] 2>/dev/null || return 1

    printf '%s\n' "${_common_pid}"
}

common_process_matches()
{
    _common_process_pid="$1"
    _common_process_expected="$2"
    _common_process_ps="${COMMON_PS_BIN:-/bin/ps}"

    case "${_common_process_pid}" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "${_common_process_pid}" -gt 1 ] 2>/dev/null || return 1
    [ -n "${_common_process_expected}" ] || return 1
    [ -x "${_common_process_ps}" ] || return 1
    kill -0 "${_common_process_pid}" 2>/dev/null || return 1

    _common_process_command=$(
        "${_common_process_ps}" -p "${_common_process_pid}" -o command= 2>/dev/null
    ) || return 1
    [ -n "${_common_process_command}" ] || return 1

    case " ${_common_process_command} " in
        *" ${_common_process_expected} "*) return 0 ;;
    esac

    return 1
}

# Graceful-only primitive shared by the original launcher and supervisor.
# rc0 = stopped, rc1 = refusal/unverified, rc2 = observed TERM timeout.
# rc2 is INTERNAL evidence, not authority for KILL or discarding a live PID.
common_graceful_stop_pidfile()
(
    [ "$#" -eq 3 ] || [ "$#" -eq 4 ] || [ "$#" -eq 5 ] || return 1
    # Fixed bounded causes only; no raw process argv, PID or file path.
    _gs_refuse() { common_error "graceful Stop refused: $1"; }
    _gs_file="$1"; _gs_expected="$2"; _gs_limit="$3"
    _gs_pinned="${4:-}"
    _gs_birth="${5:-}"
    if [ "$#" -eq 5 ]; then
        [ -n "$_gs_pinned" ] && [ -n "$_gs_birth" ] || return 1
    fi
    _gs_ps="${COMMON_PS_BIN:-/bin/ps}"
    case "$_gs_pinned" in '') ;; *[!0-9]*) return 1 ;; *) [ "$_gs_pinned" -gt 1 ] || return 1 ;; esac
    case "$_gs_limit" in ''|*[!0-9]*) return 1 ;; esac
    [ "$_gs_limit" -le 30 ] 2>/dev/null || return 1
    [ ! -L "$_gs_file" ] || return 1
    if [ ! -e "$_gs_file" ]; then
        if [ -n "$_gs_pinned" ] && kill -0 "$_gs_pinned" 2>/dev/null; then
            _gs_refuse pinned-pidfile-disappeared; return 1
        fi
        return 0
    fi
    [ -f "$_gs_file" ] || { _gs_refuse pidfile-not-regular; return 1; }
    _gs_pid=$(common_pidfile_read "$_gs_file") || { _gs_refuse pidfile-unreadable; return 1; }
    [ -z "$_gs_pinned" ] || [ "$_gs_pid" = "$_gs_pinned" ] || { _gs_refuse pinned-pid-changed; return 1; }
    if kill -0 "$_gs_pid" 2>/dev/null; then
        common_process_matches "$_gs_pid" "$_gs_expected" || { _gs_refuse owner-command-unverified; return 1; }
        _gs_before=$(LC_ALL=C "$_gs_ps" -p "$_gs_pid" -o lstart= -o command= 2>/dev/null) || { _gs_refuse identity-query-failed; return 1; }
        [ -n "$_gs_before" ] || { _gs_refuse identity-empty; return 1; }
        if [ -n "$_gs_birth" ]; then
            _gs_observed_birth=$(printf '%s\n' "$_gs_before" |
                awk 'NF >= 6 {print $1, $2, $3, $4, $5}')
            [ "$_gs_observed_birth" = "$_gs_birth" ] || {
                _gs_refuse pinned-birth-changed; return 1;
            }
        fi
        [ "$(common_pidfile_read "$_gs_file")" = "$_gs_pid" ] || { _gs_refuse pidfile-changed-before-term; return 1; }
        common_process_matches "$_gs_pid" "$_gs_expected" || { _gs_refuse owner-changed-before-term; return 1; }
        [ "$(LC_ALL=C "$_gs_ps" -p "$_gs_pid" -o lstart= -o command= 2>/dev/null)" = "$_gs_before" ] || { _gs_refuse identity-changed-before-term; return 1; }
        _gs_term_sent=0
        if kill -TERM "$_gs_pid" 2>/dev/null; then
            _gs_term_sent=1
        elif kill -0 "$_gs_pid" 2>/dev/null; then
            _gs_refuse term-rejected; return 1
        fi
        _gs_wait=0
        while kill -0 "$_gs_pid" 2>/dev/null; do
            if [ "$_gs_wait" -ge "$_gs_limit" ]; then
                # rc2 is an internal observation, NEVER a signal permit.
                [ "$_gs_term_sent" = 1 ] && [ "$_gs_wait" -gt 0 ] || {
                    _gs_refuse timeout-without-confirmed-term; return 1;
                }
                [ ! -L "$_gs_file" ] && [ -f "$_gs_file" ] &&
                    [ "$(common_pidfile_read "$_gs_file")" = "$_gs_pid" ] || {
                    _gs_refuse pidfile-changed-during-wait; return 1;
                }
                common_process_matches "$_gs_pid" "$_gs_expected" || {
                    _gs_refuse owner-changed-during-wait; return 1;
                }
                _gs_after=$(LC_ALL=C "$_gs_ps" -p "$_gs_pid" -o lstart= -o command= 2>/dev/null) || {
                    _gs_refuse identity-query-failed-after-term; return 1;
                }
                [ "$_gs_after" = "$_gs_before" ] || {
                    _gs_refuse identity-changed-during-wait; return 1;
                }
                [ ! -L "$_gs_file" ] && [ -f "$_gs_file" ] &&
                    [ "$(common_pidfile_read "$_gs_file")" = "$_gs_pid" ] &&
                    kill -0 "$_gs_pid" 2>/dev/null || {
                    _gs_refuse owner-raced-after-term; return 1;
                }
                common_error "graceful Stop timed out; process evidence retained"
                return 2
            fi
            sleep 1 || { _gs_refuse wait-interrupted; return 1; }
            _gs_wait=$((_gs_wait + 1))
        done
    fi
    # daemon(8) may remove its own file. Never erase replacement evidence.
    [ ! -L "$_gs_file" ] || return 1
    [ -e "$_gs_file" ] || return 0
    _gs_final_pid=$(common_pidfile_read "$_gs_file" 2>/dev/null) || {
        # daemon(8) can remove the original monitor file after the first
        # existence check but before the final read. Accept ONLY if the
        # pinned process is already dead and the path is now truly absent.
        # A replaced, unreadable or symlinked file must still be refused.
        if [ ! -e "$_gs_file" ] && [ ! -L "$_gs_file" ] &&
           ! kill -0 "$_gs_pid" 2>/dev/null; then
            return 0
        fi
        _gs_refuse pidfile-changed-after-term
        return 1
    }
    [ ! -L "$_gs_file" ] && [ "$_gs_final_pid" = "$_gs_pid" ] || {
        _gs_refuse pidfile-changed-after-term; return 1;
    }
    if kill -0 "$_gs_pid" 2>/dev/null; then _gs_refuse pid-live-after-term; return 1; fi
    rm -f "$_gs_file"
)

common_require_file()
{
    _common_path="$1"
    _common_label="$2"
    if [ ! -f "${_common_path}" ]; then
        common_error "${_common_label} does not exist:"
        echo "       ${_common_path}" >&2
        return 1
    fi
}

# Compatible Milestone 5 extensions.

common_create_workspace()
{
    _common_workspace_prefix="$1"

    case "${_common_workspace_prefix}" in
        ''|*[!A-Za-z0-9_.-]*)
            common_error "invalid workspace prefix '${_common_workspace_prefix}'"
            return 1
            ;;
    esac

    mktemp -d "/tmp/${_common_workspace_prefix}.XXXXXX"
}

common_require_dir()
{
    _common_require_dir_path="$1"
    _common_require_dir_label="$2"

    [ -d "${_common_require_dir_path}" ] || {
        common_error "${_common_require_dir_label} does not exist:"
        echo "       ${_common_require_dir_path}" >&2
        return 1
    }
}

common_prepare_dir()
{
    _common_prepare_dir_path="$1"

    [ -n "${_common_prepare_dir_path}" ] || {
        common_error "common_prepare_dir requires a path"
        return 1
    }

    mkdir -p "${_common_prepare_dir_path}"
}

common_write_text_file()
{
    _common_write_path="$1"
    _common_write_value="$2"
    _common_write_parent=$(dirname "${_common_write_path}")
    _common_write_tmp="${_common_write_path}.tmp.$$"

    mkdir -p "${_common_write_parent}" || return 1
    printf '%s\n' "${_common_write_value}" > "${_common_write_tmp}" || {
        rm -f "${_common_write_tmp}"
        return 1
    }
    mv -f "${_common_write_tmp}" "${_common_write_path}" || {
        rm -f "${_common_write_tmp}"
        return 1
    }
}

# Milestone 5 Commit 4 public runtime helpers.

common_set_directory_mode()
{
    _common_mode_dir="$1"
    _common_mode_value="$2"

    [ -d "${_common_mode_dir}" ] || {
        common_error "directory does not exist: ${_common_mode_dir}"
        return 1
    }

    chmod "${_common_mode_value}" "${_common_mode_dir}" || {
        common_error "cannot set mode ${_common_mode_value} on ${_common_mode_dir}"
        return 1
    }
}

common_set_file_mode()
{
    _common_mode_file="$1"
    _common_mode_value="$2"

    [ -f "${_common_mode_file}" ] || {
        common_error "file does not exist: ${_common_mode_file}"
        return 1
    }

    chmod "${_common_mode_value}" "${_common_mode_file}" || {
        common_error "cannot set mode ${_common_mode_value} on ${_common_mode_file}"
        return 1
    }
}
