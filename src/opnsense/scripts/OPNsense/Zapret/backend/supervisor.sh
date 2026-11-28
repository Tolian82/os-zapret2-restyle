#!/bin/sh

# Supervisor public API
#
#   supervisor_start LOOP SUPERVISOR_PIDFILE MONITOR_PIDFILE CHILD_PIDFILE
#                    SERVICE_SCRIPT EXPECTED_CHILD LOG_FILE
#   supervisor_stop SUPERVISOR_PIDFILE MONITOR_PIDFILE
#   supervisor_is_running MONITOR_PIDFILE
#
# SUPERVISOR_LOOP must contain the expected absolute supervisor loop path.
#
# Supervisor starts only after Launcher and Firewall have succeeded. It does
# not launch or restart dvtws2. If the ready process disappears, it asks the
# service entry point to perform the common runtime-failure cleanup.

supervisor_pidfile_read()
{
    common_pidfile_read "$1"
}

supervisor_is_running()
{
    _supervisor_running_pid=$(supervisor_pidfile_read "$1") || return 1
    common_process_matches "${_supervisor_running_pid}" "${SUPERVISOR_LOOP:-}"
}

supervisor_stop_one()
{
    common_graceful_stop_pidfile "$1" "${SUPERVISOR_LOOP:-}" 5
}
supervisor_stop()
{
    supervisor_stop_one "$1" || { common_error "supervisor daemon graceful Stop unconfirmed"; return 1; }
    supervisor_stop_one "$2" || { common_error "supervisor monitor graceful Stop unconfirmed"; return 1; }
}

supervisor_start()
{
    _supervisor_loop="$1"
    _supervisor_daemon_pidfile="$2"
    _supervisor_monitor_pidfile="$3"
    _supervisor_child_pidfile="$4"
    _supervisor_service_script="$5"
    _supervisor_expected_child="$6"
    _supervisor_log="$7"
    _supervisor_daemon="${SUPERVISOR_DAEMON_BIN:-/usr/sbin/daemon}"

    [ -x "${_supervisor_loop}" ] || {
        common_error "supervisor loop is not executable: ${_supervisor_loop}"
        return 1
    }
    [ -x "${_supervisor_service_script}" ] || {
        common_error "service entry point is not executable"
        return 1
    }
    [ -x "${_supervisor_expected_child}" ] || {
        common_error "expected supervised child is not executable"
        return 1
    }
    [ -x "${_supervisor_daemon}" ] || {
        common_error "daemon binary is not executable"
        return 1
    }

    # Bind the ORIGINAL live child to this monitor's immutable argv while
    # original FD9 still owns a healthy launcher. daemon(8) removes -p on
    # exit, so callback-time evidence cannot depend on that file surviving.
    _supervisor_pinned_child=$(common_pidfile_read "${_supervisor_child_pidfile}") || return 1
    common_process_matches "${_supervisor_pinned_child}" "${_supervisor_expected_child}" || return 1

    supervisor_stop \
        "${_supervisor_daemon_pidfile}" \
        "${_supervisor_monitor_pidfile}" || return 1

    mkdir -p "$(dirname "${_supervisor_log}")" || return 1

    "${_supervisor_daemon}" \
        -P "${_supervisor_daemon_pidfile}" \
        -p "${_supervisor_monitor_pidfile}" \
        -o "${_supervisor_log}" \
        -f "${_supervisor_loop}" \
        "${_supervisor_child_pidfile}" \
        "${_supervisor_service_script}" \
        "${_supervisor_expected_child}" \
        "${_supervisor_pinned_child}" 9>&- || {
            common_error "failed to start runtime supervisor"
            return 1
        }

    _supervisor_wait=0
    while [ "${_supervisor_wait}" -lt 5 ]; do
        supervisor_is_running "${_supervisor_monitor_pidfile}" && return 0
        sleep 1
        _supervisor_wait=$((_supervisor_wait + 1))
    done

    common_error "runtime supervisor did not become active"
    return 1
}
