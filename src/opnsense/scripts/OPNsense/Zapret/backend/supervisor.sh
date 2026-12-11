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
    # Monitor timeout remains a normal refusal; never an engine force permit.
    common_graceful_stop_pidfile "$1" "${SUPERVISOR_LOOP:-}" 5 "${2:-}" || return 1
}

# daemon(8) changes its process title; use the kernel executable, not a
# substring of its displayed command. Never send a signal to this parent.
supervisor_daemon_executable()
{
    _ss_binary=$(/usr/bin/procstat -b "$1" 2>/dev/null) || return 1
    printf '%s\n' "$_ss_binary" | /usr/bin/awk -v pid="$1" '
        $1 == pid && NF == 4 && $4 == "/usr/sbin/daemon" { matches++ }
        END { exit !(matches == 1) }'
}

supervisor_stop()
(
    [ "$#" -eq 2 ] || return 1
    _ss_parent_file="$1"; _ss_monitor_file="$2"
    [ "$_ss_parent_file" != "$_ss_monitor_file" ] || return 1
    _ss_ps="${COMMON_PS_BIN:-/bin/ps}"
    _ss_parent=; _ss_monitor=
    for _ss_file in "$_ss_parent_file" "$_ss_monitor_file"; do
        [ ! -L "$_ss_file" ] || return 1
        if [ -e "$_ss_file" ]; then
            [ -f "$_ss_file" ] || return 1
            _ss_pid=$(common_pidfile_read "$_ss_file") || return 1
            if [ "$_ss_file" = "$_ss_parent_file" ]; then
                _ss_parent="$_ss_pid"
            else
                _ss_monitor="$_ss_pid"
            fi
        fi
    done
    _ss_parent_live=0; _ss_monitor_live=0
    if [ -n "$_ss_parent" ] && kill -0 "$_ss_parent" 2>/dev/null; then _ss_parent_live=1; fi
    if [ -n "$_ss_monitor" ] && kill -0 "$_ss_monitor" 2>/dev/null; then _ss_monitor_live=1; fi
    if [ "$_ss_parent_live:$_ss_monitor_live" = 1:1 ]; then
        [ "$_ss_parent" != "$_ss_monitor" ] || return 1
        _ss_uid=$(/usr/bin/id -u) || return 1
        _ss_pair=$(LC_ALL=C "$_ss_ps" -p "$_ss_monitor" -o ppid= -o uid= 2>/dev/null) || return 1
        printf '%s\n' "$_ss_pair" | /usr/bin/awk -v parent="$_ss_parent" -v uid="$_ss_uid" '
            NF == 2 && $1 == parent && $2 == uid { matches++ }
            END { exit !(matches == 1 && NR == 1) }' || {
                common_error "supervisor parent relationship unverified"; return 1;
            }
        _ss_parent_uid=$(LC_ALL=C "$_ss_ps" -p "$_ss_parent" -o uid= 2>/dev/null | tr -d '[:space:]')
        [ "$_ss_parent_uid" = "$_ss_uid" ] && supervisor_daemon_executable "$_ss_parent" || {
            common_error "supervisor parent executable unverified"; return 1;
        }
    elif [ "$_ss_parent_live:$_ss_monitor_live" != 0:0 ]; then
        common_error "supervisor parent/monitor ownership incomplete"; return 1
    fi
    # Only the pinned monitor receives TERM. Without restart options the
    # genuine daemon parent reaps its child and exits on its own.
    [ "$_ss_parent" = "$(common_pidfile_read "$_ss_parent_file" 2>/dev/null)" ] || return 1
    if [ -n "$_ss_monitor" ]; then
        supervisor_stop_one "$_ss_monitor_file" "$_ss_monitor" || {
            common_error "supervisor monitor graceful Stop unconfirmed"; return 1;
        }
    else
        [ ! -e "$_ss_monitor_file" ] && [ ! -L "$_ss_monitor_file" ] || return 1
    fi
    _ss_wait=0
    while [ -n "$_ss_parent" ] && kill -0 "$_ss_parent" 2>/dev/null; do
        if [ "$_ss_wait" -ge 5 ]; then
            common_error "supervisor parent exit unconfirmed"; return 1
        fi
        sleep 1
        _ss_wait=$((_ss_wait + 1))
    done
    # Never unlink a different PID file or adopt a respawned monitor.
    if [ -n "$_ss_monitor" ] && kill -0 "$_ss_monitor" 2>/dev/null; then return 1; fi
    [ ! -e "$_ss_monitor_file" ] && [ ! -L "$_ss_monitor_file" ] || return 1
    [ ! -L "$_ss_parent_file" ] || return 1
    if [ -e "$_ss_parent_file" ]; then
        [ -n "$_ss_parent" ] && [ -f "$_ss_parent_file" ] || return 1
        [ "$(common_pidfile_read "$_ss_parent_file")" = "$_ss_parent" ] || return 1
        if kill -0 "$_ss_parent" 2>/dev/null; then return 1; fi
        rm -f "$_ss_parent_file" || return 1
    fi
    return 0
)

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
