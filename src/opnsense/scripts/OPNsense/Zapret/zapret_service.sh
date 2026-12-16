#!/bin/sh

# S11-C: public option grammar BEFORE backend imports, FD9, Config, PID or IPFW.
# This validates syntax only. No second lifecycle owner or physical path.
# Explicit force is restricted to verified original bound Auto owners.
zapret_cli_usage()
{
    case "${1:-}" in
        start|stop|restart)
            printf 'Usage: zapret_service.sh %s [--force|--help]\n' "$1"
            printf '       --force: verified original bound Auto owner only\n'
            ;;
        reload)
            printf 'Usage: zapret_service.sh reload [--check [--json]|--help]\n'
            printf '       reload: request reread of the verified running generation\n'
            ;;
        status)
            printf 'Usage: zapret_service.sh status [--json]\n'
            ;;
        *)
            printf '%s\n' 'Usage: zapret_service.sh start|stop|restart|reload|status [OPTIONS]'
            printf '%s\n' '       Use COMMAND --help for supported options.'
            ;;
    esac
}

case "${1:-}" in
    --help)
        [ "$#" -eq 1 ] || { echo 'ERROR: INVALID_ARGUMENT' >&2; exit 64; }
        zapret_cli_usage
        exit 0
        ;;
    start|stop|restart|reload|status)
        if [ "${2:-}" = --help ]; then
            [ "$#" -eq 2 ] || { echo 'ERROR: INVALID_ARGUMENT' >&2; exit 64; }
            zapret_cli_usage "$1"
            exit 0
        fi
        case "$1" in
            start|stop|restart)
                case "$#:${2:-}" in
                    1:|2:--configd-receipt|2:--force) ;;
                    *) echo 'ERROR: INVALID_ARGUMENT' >&2; exit 64 ;;
                esac
                ;;
            reload)
                case "$#:${2:-}:${3:-}" in
                    1::) _reload_format=request ;;
                    2:--check:) _reload_format=plain ;;
                    3:--check:--json) _reload_format=json ;;
                    *) echo 'ERROR: INVALID_ARGUMENT' >&2; exit 64 ;;
                esac
                ;;
            status)
                case "$#:${2:-}" in
                    1:|2:--json) ;;
                    *) echo 'ERROR: INVALID_ARGUMENT' >&2; exit 64 ;;
                esac
                ;;
        esac
        ;;
esac

SCRIPT_DIR="${SCRIPT_DIR:-/usr/local/opnsense/scripts/OPNsense/Zapret}"
BACKEND_DIR="${BACKEND_DIR:-${SCRIPT_DIR}/backend}"
PYTHON_RUNTIME="${PYTHON_RUNTIME:-${SCRIPT_DIR}/python_runtime.sh}"

for module in common config parser registry storage targets target_mode \
    profile_normalizer profile_pipeline exclude blobs ports firewall generator validator atomic \
    stage launcher supervisor orchestrator apply_runtime
do
    module_path="${BACKEND_DIR}/${module}.sh"
    [ -r "${module_path}" ] || {
        echo "ERROR: required backend module is missing: ${module_path}" >&2
        exit 1
    }
    . "${module_path}"
done

ZAPRET_DIR="/usr/local/etc/zapret2"
CONFIG="${ZAPRET_DIR}/zapret.conf"
DVTWS_BIN="${ZAPRET_DIR}/binaries/my/dvtws2"
ACTIVE_DIR="${ZAPRET_DIR}/runtime-v2"
BACKUP_ROOT="${ZAPRET_DIR}/runtime-v2-backups"
CHILD_PIDFILE="/var/run/dvtws2.pid"
SUPERVISOR_DAEMON_PIDFILE="/var/run/zapret2-supervisor-daemon.pid"
SUPERVISOR_MONITOR_PIDFILE="/var/run/zapret2-supervisor-monitor.pid"
# SCRIPT_DIR selects the verified code bundle; it is not necessarily the
# original LIVE supervisor executable when root intentionally runs the SAME
# new .pkg from protected staging to repair an older installed owner.
# An explicit override can name ONLY the canonical installed OPNsense path,
# never a caller-defined foreign process or arbitrary supervisor. All actual
# PID/argv/FD9 and sealed runtime checks remain mandatory.
if [ -n "${ZAPRET_INSTALLED_SUPERVISOR_LOOP:-}" ]; then
    _zapret_expected_live_loop=/usr/local/opnsense/scripts/OPNsense/Zapret/supervisor_loop.sh
    [ "${ZAPRET_INSTALLED_SUPERVISOR_LOOP}" = "${_zapret_expected_live_loop}" ] || {
        echo "ERROR: unqualified native supervisor identity path" >&2
        exit 69
    }
    SUPERVISOR_LOOP="${ZAPRET_INSTALLED_SUPERVISOR_LOOP}"
else
    SUPERVISOR_LOOP="${SCRIPT_DIR}/supervisor_loop.sh"
fi
# Shared native Apply and recovery call supervisor_start() from apply_runtime.sh
# and require the absolute executable service callback. Ordinary Strategies
# passed "$0" via orchestrator, but the common path otherwise inherited an
# unset SERVICE_SCRIPT and could not start or restore the supervisor.
SERVICE_SCRIPT="${SCRIPT_DIR}/zapret_service.sh"
STAGE_FILE="/var/run/zapret2-execution.status"
DVTWS_LOG="/var/log/zapret2/dvtws2.log"
SUPERVISOR_LOG="/var/log/zapret2/supervisor.log"
RULE_BASE=19000
# Owner-allocated ordinary IPFW rules: 19000..19099 (inclusive).
# Current Lab uses 19100..19131; 19140..19200 is FUTURE-only, never swept here.
RULE_MAX=19099
LIFECYCLE_LOCK_FILE="${LIFECYCLE_LOCK_FILE:-/var/run/zapret2-lifecycle.lock}"
LIFECYCLE_LOCK_TIMEOUT=30
STRATEGY_LAB_LOCK_TIMEOUT=3
LOCKF_BIN="${LOCKF_BIN:-/usr/bin/lockf}"
PKG_UPDATE_RECORD="/var/db/zapret2/pkg-update/operation.json"
PKG_UPDATE_RESTART_MARKER="/var/run/zapret2-restyle/pkg-replacement.restart"
PKG_UPDATE_LEGACY_MARKER="/var/run/zapret2-restyle/pkg-upgrade.restart"
STRATEGY_LAB_WORKER="${STRATEGY_LAB_WORKER:-${SCRIPT_DIR}/strategy_lab_worker.sh}"
STRATEGY_LAB_CIRCULAR_WORKER="${STRATEGY_LAB_CIRCULAR_WORKER:-${SCRIPT_DIR}/strategy_lab_circular_worker.sh}"
STRATEGY_LAB_RECOVERY_WORKER="${STRATEGY_LAB_RECOVERY_WORKER:-${SCRIPT_DIR}/strategy_lab_recovery_worker.sh}"
STRATEGY_LAB_SEMANTIC_IPFW_BIN="${STRATEGY_LAB_SEMANTIC_IPFW_BIN:-${IPFW_BIN}}"
STRATEGY_LAB_SEMANTIC_PS_BIN="${STRATEGY_LAB_SEMANTIC_PS_BIN:-${ZAPRET_PROCESS_QUERY_BIN}}"
STRATEGY_LAB_SEMANTIC_SHA256_BIN="${STRATEGY_LAB_SEMANTIC_SHA256_BIN:-/sbin/sha256}"

wan_first_service()
{
    _wan_response=$("${SCRIPT_DIR}/wan_preflight.sh" "$1") || return 69
    case "${_wan_response}" in
        wan-ready|wan-not-required) return 0 ;;
        wan-required) echo 'ERROR: WAN_REQUIRED: Select a WAN interface' >&2; return 64 ;;
        wan-invalid) echo 'ERROR: WAN_INVALID: Selected WAN interface is not assigned or unavailable' >&2; return 64 ;;
        *) echo 'ERROR: WAN_PREFLIGHT_UNAVAILABLE: Saved WAN cannot be verified' >&2; return 69 ;;
    esac
}

# Original WAN decision under SAME FD9. Only private Start/Restart exposes
# exact native rc and source cause, never public CLI, Voice or arbitrary stderr.
service_wan_first_private()
{
    [ "$#" -eq 2 ] || return 64
    case "$1:$2" in start:require|restart:if-start) ;; *) return 64 ;; esac
    _service_wan_verb="$1"
    if wan_first_service "$2"; then return 0; else _service_wan_rc=$?; fi
    if [ "${_service_receipt_action:-}" = "${_service_wan_verb}" ]; then
        case "${_service_wan_rc}:${_wan_response:-}" in
            64:wan-required)
                printf 'zapret-api-lifecycle-v1:%s:refused:wan-required\n' "${_service_wan_verb}" ;;
            64:wan-invalid)
                printf 'zapret-api-lifecycle-v1:%s:refused:wan-invalid\n' "${_service_wan_verb}" ;;
            69:wan-unavailable)
                printf 'zapret-api-lifecycle-v1:%s:refused:wan-unavailable\n' "${_service_wan_verb}" ;;
        esac
    fi
    return "${_service_wan_rc}"
}

ensure_runtime_components()
{
    [ -x "${DVTWS_BIN}" ] && return 0
    # S05c2c: fixed private refusal from the existing original FD9 Start
    # only when the engine path is truly absent; foreign symlinks are not absent.
    if [ "${_service_receipt_action:-}" = start ] &&
       [ ! -e "${DVTWS_BIN}" ] && [ ! -L "${DVTWS_BIN}" ]; then
        printf '%s\n' 'zapret-api-lifecycle-v1:start:refused:engine-not-installed'
    elif [ "${_service_receipt_action:-}" = restart ] &&
         [ ! -e "${DVTWS_BIN}" ] && [ ! -L "${DVTWS_BIN}" ]; then
        printf '%s\n' 'zapret-api-lifecycle-v1:restart:refused:engine-not-installed'
    fi

    echo "ERROR: zapret2 runtime is not installed or installation is incomplete" >&2
    echo "ERROR: reinstall the plugin and inspect /var/log/zapret2/setup.log" >&2
    return 1
}

refresh_generated_configuration()
{
    if ! config_reload_template OPNsense/Zapret; then
        # S05c3b: only the actual original persisted stage-13 failure
        # qualifies this fixed private Start cause. No stale stage file read.
        if orchestrator_fail_stage \
            "${STAGE_FILE}" 1 13 config \
            "template generation failed"; then
            if [ "${_service_receipt_action:-}" = start ]; then
                printf '%s\n' \
                    'zapret-api-lifecycle-v1:start:refused:template-generation-failed'
            elif [ "${_service_receipt_action:-}" = restart ]; then
                printf '%s\n' \
                    'zapret-api-lifecycle-v1:restart:refused:template-generation-failed'
            fi
        fi
        return 1
    fi
}

# Run the staged-only Voice ON refusal immediately after rendering the
# generated config and before firewall_prepare can load or change IPFW.
# Overall Zapret OFF is an exception: reconfigure must still be allowed to
# stop the existing service, even if a Voice checkbox was saved as ON.
preflight_native_voice_before_firewall()
{
    config_load "${CONFIG}" || return 1
    if [ "${ZAPRET_ENABLED:-0}" = 1 ]; then
        config_voice_staged_only_guard || {
            echo "ERROR: Voice ON requires native transactional runtime; firewall unchanged" >&2
            return 1
        }
    fi
}

prepare_firewall_prerequisites()
{
    if ! firewall_prepare; then
        echo "ERROR: firewall prerequisites could not be prepared before dvtws2 launch" >&2
        return 1
    fi
}

start_service()
{
    "${PYTHON_RUNTIME}" --check || return 69
    ensure_runtime_components || return 1
    refresh_generated_configuration || return 1
    preflight_native_voice_before_firewall || return 1
    prepare_firewall_prerequisites || return 1
    orchestrator_native_start \
        "${CONFIG}" "${ZAPRET_DIR}" "${ACTIVE_DIR}" "${BACKUP_ROOT}" \
        "${DVTWS_BIN}" "${CHILD_PIDFILE}" \
        "${SUPERVISOR_DAEMON_PIDFILE}" "${SUPERVISOR_MONITOR_PIDFILE}" \
        "${SUPERVISOR_LOOP}" "$0" \
        "${RULE_BASE}" "${RULE_MAX}" "${STAGE_FILE}" \
        "${DVTWS_LOG}" "${SUPERVISOR_LOG}"
}

stop_service()
{
    orchestrator_native_stop \
        "${CHILD_PIDFILE}" \
        "${SUPERVISOR_DAEMON_PIDFILE}" "${SUPERVISOR_MONITOR_PIDFILE}" \
        "${RULE_BASE}" "${RULE_MAX}" "${STAGE_FILE}"
}

reconfigure_service()
{
    "${PYTHON_RUNTIME}" --check || return 69
    ensure_runtime_components || return 1
    refresh_generated_configuration || return 1
    preflight_native_voice_before_firewall || return 1
    prepare_firewall_prerequisites || return 1
    orchestrator_native_reconfigure \
        "${CONFIG}" "${ZAPRET_DIR}" "${ACTIVE_DIR}" "${BACKUP_ROOT}" \
        "${DVTWS_BIN}" "${CHILD_PIDFILE}" \
        "${SUPERVISOR_DAEMON_PIDFILE}" "${SUPERVISOR_MONITOR_PIDFILE}" \
        "${SUPERVISOR_LOOP}" "$0" \
        "${RULE_BASE}" "${RULE_MAX}" "${STAGE_FILE}" \
        "${DVTWS_LOG}" "${SUPERVISOR_LOG}"
}

strategy_lab_job_id_valid()
{
    printf '%s\n' "$1" | grep -Eq '^job\.[A-Za-z0-9]+$'
}

strategy_lab_lock_owner_valid()
{
    [ "${STRATEGY_LAB_LIFECYCLE_OWNER:-0}" = 1 ] || return 1
    ( : >&9 ) 2>/dev/null
}

strategy_lab_semantic_pid_matches()
{
    _strategy_lab_semantic_pidfile="$1"
    _strategy_lab_semantic_expected="$2"
    _strategy_lab_semantic_pid=$(common_pidfile_read \
        "${_strategy_lab_semantic_pidfile}") || return 1
    kill -0 "${_strategy_lab_semantic_pid}" 2>/dev/null || return 1
    [ -x "${STRATEGY_LAB_SEMANTIC_PS_BIN}" ] || return 1
    _strategy_lab_semantic_command=$("${STRATEGY_LAB_SEMANTIC_PS_BIN}" \
        -p "${_strategy_lab_semantic_pid}" -o command= 2>/dev/null || true)
    printf '%s\n' "${_strategy_lab_semantic_command}" | grep -Fq "${_strategy_lab_semantic_expected}"
}

strategy_lab_semantic_hash_file()
{
    _strategy_lab_semantic_file="$1"
    [ -r "${_strategy_lab_semantic_file}" ] || {
        printf '%s\n' missing
        return 0
    }
    if [ -x "${STRATEGY_LAB_SEMANTIC_SHA256_BIN}" ]; then
        "${STRATEGY_LAB_SEMANTIC_SHA256_BIN}" -q "${_strategy_lab_semantic_file}"
        return $?
    fi
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "${_strategy_lab_semantic_file}" | awk '{print $1}'
        return $?
    fi
    return 1
}

strategy_lab_semantic_firewall_hash()
{
    [ -x "${STRATEGY_LAB_SEMANTIC_IPFW_BIN}" ] || return 1
    _strategy_lab_semantic_rules=$(mktemp "${TMPDIR:-/tmp}/zapret-rules.XXXXXX") || return 1
    : > "${_strategy_lab_semantic_rules}"
    _strategy_lab_semantic_rule="${RULE_BASE}"
    while [ "${_strategy_lab_semantic_rule}" -le "${RULE_MAX}" ]
    do
        "${STRATEGY_LAB_SEMANTIC_IPFW_BIN}" list "${_strategy_lab_semantic_rule}" 2>/dev/null |
            grep '^[0-9]' >> "${_strategy_lab_semantic_rules}" || true
        _strategy_lab_semantic_rule=$((_strategy_lab_semantic_rule + 1))
    done
    # Cover all five destination-scoped Voice tables, not only old Telegram.
    for _strategy_lab_voice_name in telegram discord x sip custom; do
        _strategy_lab_voice_table="zapret2_voice_${_strategy_lab_voice_name}"
        if "${STRATEGY_LAB_SEMANTIC_IPFW_BIN}" table \
            "${_strategy_lab_voice_table}" info >/dev/null 2>&1; then
            printf 'table %s\n' "${_strategy_lab_voice_table}" \
                >> "${_strategy_lab_semantic_rules}"
            "${STRATEGY_LAB_SEMANTIC_IPFW_BIN}" table \
                "${_strategy_lab_voice_table}" list 2>/dev/null |
                LC_ALL=C sort >> "${_strategy_lab_semantic_rules}" || {
                    rm -f "${_strategy_lab_semantic_rules}"
                    return 1
                }
        fi
    done
    if [ ! -s "${_strategy_lab_semantic_rules}" ]; then
        rm -f "${_strategy_lab_semantic_rules}"
        printf '%s\n' empty
        return 0
    fi
    _strategy_lab_semantic_hash=$(strategy_lab_semantic_hash_file \
        "${_strategy_lab_semantic_rules}") || {
            rm -f "${_strategy_lab_semantic_rules}"
            return 1
        }
    rm -f "${_strategy_lab_semantic_rules}"
    printf '%s\n' "${_strategy_lab_semantic_hash}"
}

strategy_lab_semantic_service_state()
{
    if service_dispatch status >/dev/null 2>&1; then
        printf '%s\n' RUNNING
        return 0
    else
        _strategy_lab_semantic_status=$?
    fi
    case "${_strategy_lab_semantic_status}" in
        1) printf '%s\n' STOPPED ;;
        *) printf '%s\n' INCOMPLETE ;;
    esac
}

strategy_lab_semantic_evidence()
{
    _strategy_lab_semantic_state=$(strategy_lab_semantic_service_state) || return 1
    if strategy_lab_semantic_pid_matches "${CHILD_PIDFILE}" "${DVTWS_BIN}"; then
        _strategy_lab_semantic_child=true
    else
        _strategy_lab_semantic_child=false
    fi
    if strategy_lab_semantic_pid_matches "${SUPERVISOR_MONITOR_PIDFILE}" "${SUPERVISOR_LOOP}"; then
        _strategy_lab_semantic_supervisor=true
    else
        _strategy_lab_semantic_supervisor=false
    fi
    _strategy_lab_semantic_args_hash=$(strategy_lab_semantic_hash_file \
        "${ACTIVE_DIR}/dvtws.args") || return 1
    _strategy_lab_semantic_config_hash=$(strategy_lab_semantic_hash_file \
        "${CONFIG}") || return 1
    _strategy_lab_semantic_firewall_hash=$(strategy_lab_semantic_firewall_hash) || return 1
    # Preserve the original forensic raw argv hash. The optional schema3
    # witness is a *separate*, fully read-only original-FD9/P2c proof,
    # not a global relaxation of the Stage90 semantic comparison.
    _strategy_lab_semantic_bound_auto=null
    if [ "${_strategy_lab_semantic_state}" = RUNNING ]; then
        _strategy_lab_semantic_bound_auto=$("${PYTHON_RUNTIME}" \
            "${BACKEND_DIR}/strategy_lab_semantic_witness.py" 2>/dev/null) || return 1
        [ -n "${_strategy_lab_semantic_bound_auto}" ] || return 1
    fi

    printf '{"schema":1,"source":"zapret_service","state":"%s",' \
        "${_strategy_lab_semantic_state}"
    printf '"child_running":%s,"supervisor_running":%s,' \
        "${_strategy_lab_semantic_child}" "${_strategy_lab_semantic_supervisor}"
    printf '"runtime_args_hash":"%s","effective_config_hash":"%s",' \
        "${_strategy_lab_semantic_args_hash}" "${_strategy_lab_semantic_config_hash}"
    printf '"normal_firewall_hash":"%s","bound_auto":%s}\n' \
        "${_strategy_lab_semantic_firewall_hash}" "${_strategy_lab_semantic_bound_auto}"
}

strategy_lab_cold_running_service()
{
    [ "$#" -eq 0 ] || return 64
    # The existing durable store attests original FD9, real new kernel,
    # exact retired predecessor and publishes the single original Start intent.
    # A failed/uncertain action MUST NOT enter any other executor.
    _lab_cold_old=$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
        authorize-cold-running) || return $?
    case "$_lab_cold_old" in ''|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_lab_cold_old}" -eq 32 ] || return 69
    shared_apply_saved_start_public_service "$_lab_cold_old" || return $?
    # The existing successor must be actually RUNNING and directly linked.
    # Receipt-only recovery is separate; it cannot issue a physical Start.
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
        complete-cold-running || return 70
}

# One boot dispatcher, under the same original FD9 for selection, retirement,
# single Start and receipt. Only explicit no-pending permits normal Boot.
strategy_lab_cold_boot_service()
{
    [ "$#" -eq 0 ] || return 64
    _lab_boot_route=$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
        cold-boot-route) || return 69
    case "$_lab_boot_route" in
        none) return 3 ;;
        stopped)
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
                complete-cold-stopped || return 69
            ;;
        running-start)
            wan_first_service require || return $?
            # The existing terminal-only executor verifies an already ready
            # archive or completes only exactly ACKed retirement. No P1 replay.
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
                repair-cold-acked || return 69
            strategy_lab_cold_running_service || return 70
            ;;
        running-receipt)
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
                complete-cold-running || return 70
            ;;
        running-nonauto-start)
            wan_first_service require || return $?
            _lab_nonauto_id=$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
                authorize-cold-nonauto) || return 69
            case "$_lab_nonauto_id" in ''|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_lab_nonauto_id}" -eq 32 ] || return 69
            _lab_nonauto_owner=$(shared_apply_inspect_service) || return 69
            case "$_lab_nonauto_owner" in
                "committed $_lab_nonauto_id strategies"|"committed $_lab_nonauto_id voice") ;;
                *) return 69 ;;
            esac
            # Reuse the already guarded ordinary unbound Common Start.
            # No Auto retirement or alternate physical executor.
            shared_apply_boot_service "$_lab_nonauto_owner" start || return 70
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
                complete-cold-nonauto-running || return 70
            ;;
        running-nonauto-receipt)
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" \
                complete-cold-nonauto-running || return 70
            ;;
        *) return 69 ;;
    esac
    return 0
}

# C4: seal the existing single-use Lab intent only at the admitted physical
# transition boundary, under the same inherited FD9. Preflight refusal must
# not consume an intent for a Stop/Start that could never be attempted.
strategy_lab_authorize_transition_service()
{
    case "${1:-}" in stop|start) ;; *) return 64 ;; esac
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
        "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" authorize \
            "${STRATEGY_LAB_DURABLE_KIND:-}" "${JOB_ID:-}" "$1" >/dev/null || return 69
    fi
}

ordinary_service_owner_service()
{
    # Selection only: callers still hold original FD9 and their own admission,
    # recovery and receipt checks. A failed inspect never becomes legacy.
    case "$#:${1:-}" in
        1:terminal|1:package|1:committed|1:recovery) ;;
        *) return 64 ;;
    esac
    if ! shared_apply_has_record_service; then
        [ "$1" != committed ] || return 69
        printf '%s\n' legacy
        return 0
    fi
    if [ "$1" = recovery ]; then
        _ordinary_selected=$(shared_apply_inspect_service --running-auto-recovery) || return 69
    else
        _ordinary_selected=$(shared_apply_inspect_service) || return 69
    fi
    case "$_ordinary_selected" in
        committed\ *) printf '%s\n' "$_ordinary_selected" ;;
        none|restored)
            case "$1" in
                terminal) printf '%s\n' legacy ;;
                recovery) printf '%s\n' "$_ordinary_selected" ;;
                *) return 69 ;;
            esac
            ;;
        *)
            [ "$1" = recovery ] || return 69
            printf '%s\n' "$_ordinary_selected"
            ;;
    esac
}

ordinary_inherited_lifecycle_dispatch()
{
    : "${PKG_UPDATE_RECORD:=/var/db/zapret2/pkg-update/operation.json}"
    strategy_lab_lock_owner_valid || {
        echo "ERROR: Strategy Lab internal lifecycle action has no lock owner" >&2
        return 77
    }
    # Setup already owns setup.lock -> original FD9. Distinguish that
    # context from a durable Lab job before any observation or actuator.
    # The historical STRATEGY_LAB_LIFECYCLE_OWNER flag is still the shared
    # inherited-FD9 transport marker for installed setup/extra resources.
    case "${1:-}" in
        upstream-service-status|upstream-service-stop|upstream-service-start)
            [ "$#" -eq 1 ] || return 64
            [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" = 1 ] &&
            [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 0 ] || return 75
            case "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}:${UPSTREAM_RECOVERY_LIFECYCLE_OWNER:-0}" in
                1:0|0:1) ;;
                *) return 75 ;;
            esac
            ;;
        *)
            # Never use the Lab/extra-resource context as an alternate
            # setup transport or consume Lab intent from an installer.
            [ "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}:${UPSTREAM_RECOVERY_LIFECYCLE_OWNER:-0}" = 0:0 ] || return 75
            ;;
    esac
    # Inherited-FD9 actions bypass the ordinary service wrapper, but honor
    # the SAME native package-update transaction.
    if [ -e "${PKG_UPDATE_RECORD}" ] || [ -L "${PKG_UPDATE_RECORD}" ]; then
        case "${1:-}" in strategy-lab-status|upstream-service-status|strategy-lab-evidence) ;;
            *) echo "ERROR: protected package update requires review" >&2
               return 69 ;;
        esac
    fi

    # Both admitted contexts borrow original FD9. Share the same guarded
    # physical owner selection and actuators; never re-enter the public CLI.
    # The legacy-named native journal gate remains the original policy;
    # only a durable Lab job may record a Lab transition intent.
    case "${1:-}" in
        strategy-lab-status|upstream-service-status)
            service_dispatch status
            ;;
        strategy-lab-evidence)
            strategy_lab_semantic_evidence
            ;;
        strategy-lab-stop|upstream-service-stop)
            _lab_owner=$(ordinary_service_owner_service terminal) || return 69
            if [ "$_lab_owner" != legacy ]; then
                case "$_lab_owner" in
                    committed\ *)
                        preflight_shared_apply_journal strategy-lab-native || return 69
                        strategy_lab_authorize_transition_service stop || return $?
                        shared_apply_stop_service "$_lab_owner"
                        return $?
                        ;;
                    *) return 69 ;;
                esac
            fi
            preflight_shared_apply_journal || return 69
            strategy_lab_authorize_transition_service stop || return $?
            stop_service
            ;;
        extra-resources-native-build-auto-recovery|extra-resources-native-build-auto-cold|extra-resources-native-join-auto-recovery)
            [ "$#" -eq 2 ] || return 64
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL:-0}" != 1 ] || return 75
            case "$2" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#2}" -eq 32 ] || return 69
            case "$1" in
                extra-resources-native-build-auto-recovery)
                    shared_apply_auto_remove_recovery_build_service "$2" ;;
                extra-resources-native-build-auto-cold)
                    shared_apply_auto_remove_cold_build_service "$2" ;;
                extra-resources-native-join-auto-recovery)
                    (
                        _auto_remove_join_queue=/var/db/zapret2-auto-detect/worker.lock
                        [ -f "$_auto_remove_join_queue" ] && [ ! -L "$_auto_remove_join_queue" ] || exit 70
                        exec 3<>"$_auto_remove_join_queue" || exit 70
                        /usr/bin/lockf -s -t 0 3 || exit 70
                        shared_apply_native_config auto-remove-recovery-join "$2" strategies --queue-fd=3
                    ) ;;
            esac ;;
        extra-resources-native-retire-auto-trial)
            [ "$#" -eq 2 ] || return 64
            extra_resources_native_retire_auto_trial_service "$2"
            ;;
        extra-resources-native-recover-prepared)
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 75
            extra_resources_native_recover_prepared_service "${2:-}" "${3:-}" "${4:-}"
            ;;
        extra-resources-native-restore-previous)
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 75
            extra_resources_native_restore_previous_service "${2:-}" "${3:-}" "${4:-}"
            ;;
        extra-resources-native-previous-owner)
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
            extra_resources_native_previous_owner_service
            ;;
        extra-resources-native-trial)
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL:-0}" = 1 ] || return 75
            extra_resources_native_trial_service
            ;;
        extra-resources-native-build-saved)
            # Original FD9 is INHERITED from the transaction worker. This
            # action stages a real saved Config common GUI release but does
            # not start the engine, save Config or touch IPFW.
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL:-0}" = 1 ] || return 75
            extra_resources_native_build_saved_service
            ;;
        strategy-lab-cold-running)
            shift
            strategy_lab_cold_running_service "$@"
            ;;
        strategy-lab-start|upstream-service-start)
            # Internal Start inherits FD9. A direct caller must not bypass
            # the external launcher WAN-first gate before ANY
            # common/legacy engine or IPFW owner restoration.
            wan_first_service require || return $?
            _lab_owner=$(ordinary_service_owner_service terminal) || return 69
            if [ "$_lab_owner" != legacy ]; then
                case "$_lab_owner" in
                    committed\ *)
                        preflight_shared_apply_journal strategy-lab-native || return 69
                        strategy_lab_authorize_transition_service start || return $?
                        # Reuse verified saved Start for bound Strategies Auto.
                        # Voice and older Common Boot keep their existing route.
                        case "$_lab_owner" in
                            committed\ *\ strategies)
                                shared_apply_boot_service "$_lab_owner" start ;;
                            *) shared_apply_boot_service "$_lab_owner" ;;
                        esac
                        return $?
                        ;;
                    *) return 69 ;;
                esac
            fi
            preflight_shared_apply_journal || return 69
            strategy_lab_authorize_transition_service start || return $?
            start_service
            ;;
        *)
            return 64
            ;;
    esac
}

strategy_lab_internal_dispatch()
{
    # Compatibility entry for existing Lab and extra-resource callers.
    ordinary_inherited_lifecycle_dispatch "$@"
}

run_strategy_lab_worker()
{
    _strategy_lab_worker="$1"
    _strategy_lab_job_id="$2"
    strategy_lab_job_id_valid "${_strategy_lab_job_id}" || {
        echo "ERROR: invalid Strategy Lab job id" >&2
        return 64
    }
    [ -x "${_strategy_lab_worker}" ] || {
        echo "ERROR: Strategy Lab worker is unavailable: ${_strategy_lab_worker}" >&2
        return 1
    }

    STRATEGY_LAB_LIFECYCLE_OWNER=1
    STRATEGY_LAB_DURABLE_OWNER=1
    STRATEGY_LAB_SERVICE_SCRIPT="$0"
    export STRATEGY_LAB_LIFECYCLE_OWNER STRATEGY_LAB_DURABLE_OWNER STRATEGY_LAB_SERVICE_SCRIPT
    exec "${_strategy_lab_worker}" "${_strategy_lab_job_id}"
}

strategy_lab_report_lock_failure()
{
    _strategy_lab_action="$1"
    _strategy_lab_job_id="$2"
    case "${_strategy_lab_action}" in
        strategy-lab)
            _strategy_lab_failure_worker="${STRATEGY_LAB_WORKER}"
            ;;
        strategy-lab-circular)
            _strategy_lab_failure_worker="${STRATEGY_LAB_CIRCULAR_WORKER}"
            ;;
        *)
            return 0
            ;;
    esac
    if [ -x "${_strategy_lab_failure_worker}" ] &&
        strategy_lab_job_id_valid "${_strategy_lab_job_id}"; then
        STRATEGY_LAB_LIFECYCLE_LOCK_FAILED=1 \
        STRATEGY_LAB_SERVICE_SCRIPT="$0" \
            "${_strategy_lab_failure_worker}" "${_strategy_lab_job_id}" || true
    fi
}

# Read-only saved Voice model / compiled candidate under common FD9 and Config.
# This observes the already-running ordinary service; does not generate
# Config, touch IPFW, stop/start a process, or authorize Voice ON.
native_voice_lifecycle_inspect_service()
{
    # One read-only lifecycle classifier shares the existing FD9 route.
    # It never mutates the common owner or activates Voice ON.
    _native_voice_router_python="${PYTHON_RUNTIME}"
    _native_voice_router_script="${BACKEND_DIR}/voice_native_lifecycle_router.py"
    [ -x "${_native_voice_router_python}" ] &&
    [ -r "${_native_voice_router_script}" ] || {
        echo "ERROR: native Voice lifecycle router is unavailable" >&2
        return 69
    }
    "${_native_voice_router_python}" "${_native_voice_router_script}" inspect
}

# Read-only saved-model -> native compiler bridge, under the same FD9.
# This MUST NOT invoke the private five-resource actuator.
native_voice_candidate_preflight_service()
{
    _native_voice_router_python="${PYTHON_RUNTIME}"
    _native_voice_router_script="${BACKEND_DIR}/voice_native_lifecycle_router.py"
    [ -x "${_native_voice_router_python}" ] &&
    [ -r "${_native_voice_router_script}" ] || {
        echo "ERROR: native Voice candidate preflight is unavailable" >&2
        return 69
    }
    "${_native_voice_router_python}" "${_native_voice_router_script}" candidate-preflight
}

# Read-only GUI native Voice saved-draft candidate preview. This is NOT
# prepare-from-draft, does NOT seal PREPARED, and changes no persisted state.
native_voice_preview_draft_service()
{
    _voice_mask="${1:-}"
    _voice_sha="${2:-}"
    case "${_voice_mask}" in
        [01][01][01][01][01]) ;;
        *) return 64 ;;
    esac
    [ "${_voice_mask}" != 00000 ] || return 64
    printf '%s\n' "${_voice_sha}" | grep -Eq '^[0-9a-f]{64}$' || return 64
    _voice_python="${PYTHON_RUNTIME}"
    _voice_route="${BACKEND_DIR}/voice_native_draft_preview_route.py"
    [ -x "${_voice_python}" ] && [ -r "${_voice_route}" ] || {
        echo "ERROR: native Voice read-only preview unavailable" >&2
        return 69
    }
    "${_voice_python}" "${_voice_route}" preview-draft "${_voice_mask}" "${_voice_sha}"
}

# Root-only native preview of saved ordinary Strategies. setup.lock is held
# by the existing extra_resources_launcher.sh BEFORE this FD9 owner enters.
# This only proves saved Config and future Git HEAD input provenance; it
# never compiles engine Lua exports or authorizes removal.
extra_resources_preview_saved_service()
{
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    [ -r "${SCRIPT_DIR}/extra_resources_saved_route.py" ] || return 69
    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/extra_resources_saved_route.py" preview-saved
}

# One actual runtime/Config Apply owner: the existing service process holds
# FD9 for the ENTIRE operation; Python journal and PHP Config worker run as
# children inheriting that ownership. No nested configd/lockf acquisition,
# no second Voice daemon, no old Config XML file replacement.
shared_apply_require_tools()
{
    [ -x /usr/local/bin/php ] && [ -x /usr/local/bin/jq ]
}
shared_apply_workspace()
{
    printf "/var/db/zapret2/shared-work/%s\n" "$1"
}
shared_apply_native_config()
{
    # Bound retired Found rollback needs the original P2a BEFORE the
    # native Config lock. The Python parent invokes this SAME PHP owner.
    if [ "$#" -eq 3 ] && [ "$1" = found-recover ] && [ "$3" = strategies ]; then
        "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" recover-found-original "$2"
        return $?
    fi
    if [ "$#" -eq 3 ] && [ "$1" = running-bound-recover ]; then
        case "$3" in voice|strategies) ;; *) return 69 ;; esac
        "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" recover-running-original "$2"
        return $?
    fi
    if [ "$#" -eq 3 ] && [ "$1" = stopped-bound-recover ] && [ "$3" = strategies ]; then
        "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" recover-stopped-original "$2"
        return $?
    fi
    if [ "$#" -eq 3 ] && [ "$3" = strategies ]; then
        case "$1" in
            changed-auto-apply|changed-auto-recover|saved-start-locked-reconcile)
                (
                    _changed_queue=/var/db/zapret2-auto-detect/worker.lock
                    [ -f "$_changed_queue" ] && [ ! -L "$_changed_queue" ] || exit 70
                    exec 3<>"$_changed_queue" || exit 70
                    /usr/bin/lockf -s -t 0 3 || exit 70
                    /usr/local/bin/php "${SCRIPT_DIR}/shared_apply_config.php" "$@" --queue-fd=3
                )
                return $? ;;
        esac
    fi
    /usr/local/bin/php "${SCRIPT_DIR}/shared_apply_config.php" "$@"
}
shared_apply_json_field()
{
    /usr/local/bin/jq -er "$1"
}
# Cold reconciliation for a completed native Config save whose final common
# IPFW/runtime commit was interrupted by power loss. This is NOT generic
# crash recovery: no engine, monitor, plugin IPFW rules or tables may remain.
shared_apply_recover_saved_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in config-saved\ *) ;; *) return 69 ;; esac
    _shared_saved_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _shared_saved_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    [ "$1" = "config-saved $_shared_saved_id $_shared_saved_page" ] || return 69
    [ "${#_shared_saved_id}" -eq 32 ] || return 69
    case "$_shared_saved_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    case "$_shared_saved_page" in voice|strategies) ;; *) return 69 ;; esac
    # Guard accepts only this exact phase and only original root FD9.
    preflight_shared_apply_journal common-recover-saved || return 69
    shared_apply_bundle_service verify "$_shared_saved_id" || return 69
    _shared_saved_config=$(shared_apply_native_config saved "$_shared_saved_id" "$_shared_saved_page") || return 69
    _shared_saved_mode=$(printf "%s\n" "$_shared_saved_config" |
        shared_apply_json_field '.enabled | select(.=="0" or .=="1")') || return 69
    _shared_saved_ok=$(printf "%s\n" "$_shared_saved_config" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _shared_saved_root=$(shared_apply_workspace "$_shared_saved_id") || return 69
    [ -d "$_shared_saved_root/release" ] && [ ! -L "$_shared_saved_root/release" ] || return 69
    # Existing processes or IPFW indicate a non-cold/partial transaction.
    # No guessed cleanup or old-PoC fallback is permitted in this state.
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        return 69
    fi
    firewall_shared_runtime verify "$_shared_saved_root/release" - || return 69
    # Reuse the SAME sealed operation ID for native atomic stage/park
    # artifacts. PID-scoped names in a power-cut recovery cannot be tied
    # back to the one durable shared Apply record.
    apply_runtime_activate "$_shared_saved_root/release" "$_shared_saved_mode" \
        "$_shared_saved_id" || return 70
    # Native Config save is already durable in this phase. Never destroy
    # the IPFW rollback stages until BOTH actual runtime and a freshly
    # reread native Config still attest the exact same committed owner.
    shared_apply_bundle_service verify "$_shared_saved_id" || return 70
    apply_runtime_attest_activated || return 70
    _shared_saved_again=$(shared_apply_native_config saved \
        "$_shared_saved_id" "$_shared_saved_page") || return 70
    if ! {
        _shared_saved_again_result=$(printf "%s\n" "$_shared_saved_again" | \
            shared_apply_json_field '.result | select(.=="committed")') &&
        _shared_saved_again_mode=$(printf "%s\n" "$_shared_saved_again" | \
            shared_apply_json_field '.enabled | select(.=="0" or .=="1")') &&
        _shared_saved_again_digest=$(printf "%s\n" "$_shared_saved_again" | \
            shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') &&
        _shared_saved_initial_digest=$(printf "%s\n" "$_shared_saved_config" | \
            shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') &&
        [ "$_shared_saved_again_result" = committed ] &&
        [ "$_shared_saved_again_mode" = "$_shared_saved_mode" ] &&
        [ "$_shared_saved_again_digest" = "$_shared_saved_initial_digest" ] &&
        apply_runtime_attest_activated
    }; then
        # Config may have changed independently while the stopped owner
        # was starting. Do not roll back a saved Config or delete stages.
        return 70
    fi
    apply_runtime_commit || return 70
    # This terminal transition is made ONLY after physical runtime/IPFW
    # completion. If this write fails, Config-saved evidence remains pending.
    [ -x "${PYTHON_RUNTIME}" ] || return 70
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        finish-saved "$_shared_saved_id" || return 70
    printf "recovered-saved-id=%s\n" "$_shared_saved_id"
}
# An interrupted ACTIVATING can be closed only when every observed
# resource is still the previous *sealed common* release, i.e. no mutation
# took effect. Never infer safety from empty IPFW/processes alone.
# Bound stage deletion and terminal fsync share original P2a/Config/FD9.
# Only rc 3 from the positively identified unbound journal selects legacy.
shared_apply_bound_pristine_service()
{
    [ "$#" -eq 2 ] || return 70
    [ -x "${PYTHON_RUNTIME}" ] || return 70
    if "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        recover-activating "$1" "$2" --bound-only; then
        return 0
    else
        _bound_pristine_rc=$?
    fi
    [ "$_bound_pristine_rc" -eq 3 ] && return 3
    return 70
}

shared_apply_recover_activating_pristine_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in activating\ *) ;; *) return 69 ;; esac
    _shared_pristine_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _shared_pristine_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    _shared_pristine_old=$(printf "%s\n" "$1" | cut -d " " -f 4)
    _shared_pristine_old_page=$(printf "%s\n" "$1" | cut -d " " -f 5)
    [ "$1" = "activating $_shared_pristine_id $_shared_pristine_page $_shared_pristine_old $_shared_pristine_old_page" ] || return 69
    for _shared_pristine_value in "$_shared_pristine_id" "$_shared_pristine_old"; do
        [ "${#_shared_pristine_value}" -eq 32 ] || return 69
        case "$_shared_pristine_value" in ""|*[!a-f0-9]*) return 69 ;; esac
    done
    case "$_shared_pristine_page" in voice|strategies) ;; *) return 69 ;; esac
    case "$_shared_pristine_old_page" in voice|strategies) ;; *) return 69 ;; esac
    [ "$_shared_pristine_id" != "$_shared_pristine_old" ] || return 69
    preflight_shared_apply_journal common-recover-activating || return 69
    shared_apply_bundle_service verify "$_shared_pristine_id" || return 69
    shared_apply_bundle_service verify "$_shared_pristine_old" || return 69
    _shared_pristine_config=$(shared_apply_native_config saved         "$_shared_pristine_old" "$_shared_pristine_old_page") || return 69
    _shared_pristine_saved=$(printf "%s\n" "$_shared_pristine_config" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _shared_pristine_dir=$(shared_apply_workspace "$_shared_pristine_old") || return 69
    [ -d "$_shared_pristine_dir/release" ] && [ ! -L "$_shared_pristine_dir/release" ] || return 69
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    atomic_verify_tree "$_shared_pristine_dir/release" "$ACTIVE_DIR" || return 69
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        return 69
    fi
    # A lost PID file must not hide an orphan running dvtws2.
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    firewall_shared_runtime verify "$_shared_pristine_dir/release" - || return 69
    # Crash during the operation-ID atomic copy can leave a *complete* new
    # stage even though the previous active release was never displaced.
    # A partial stage is NOT an authorized rollback target and stays for
    # manual inspection. Reject unexpected parked/backup old owners.
    _shared_pristine_parent=$(dirname "$ACTIVE_DIR") || return 69
    _shared_pristine_name=$(basename "$ACTIVE_DIR") || return 69
    _shared_pristine_stage="$_shared_pristine_parent/.$_shared_pristine_name.stage.$_shared_pristine_id"
    _shared_pristine_parked="$_shared_pristine_parent/.$_shared_pristine_name.old.$_shared_pristine_id"
    _shared_pristine_backup="$BACKUP_ROOT/$_shared_pristine_name-$_shared_pristine_id"
    [ ! -e "$_shared_pristine_parked" ] && [ ! -L "$_shared_pristine_parked" ] &&
    [ ! -e "$_shared_pristine_backup" ] && [ ! -L "$_shared_pristine_backup" ] || return 69
    if [ -e "$_shared_pristine_stage" ] || [ -L "$_shared_pristine_stage" ]; then
        [ -d "$_shared_pristine_stage" ] && [ ! -L "$_shared_pristine_stage" ] || return 69
        _shared_pristine_new_dir=$(shared_apply_workspace "$_shared_pristine_id") || return 69
        [ -d "$_shared_pristine_new_dir/release" ] &&
        [ ! -L "$_shared_pristine_new_dir/release" ] || return 69
        atomic_verify_tree "$_shared_pristine_new_dir/release" "$_shared_pristine_stage" || return 69
        shared_apply_bundle_service verify "$_shared_pristine_id" || return 69
        # Recheck immutable operation pins and saved old Config at the
        # existing physical stage-removal boundary, not just entry.
        preflight_shared_apply_journal common-recover-activating || return 69
    fi
    # A bound owner also uses this route if a prior crash already removed
    # its stage. Never retry another actuator after an uncertain WAL write.
    if shared_apply_bound_pristine_service "$_shared_pristine_id" "$_shared_pristine_old"; then
        [ ! -e "$_shared_pristine_stage" ] && [ ! -L "$_shared_pristine_stage" ] || return 70
        printf "recovered-pristine-id=%s\n" "$_shared_pristine_id"
        return 0
    else
        _shared_pristine_bound_rc=$?
    fi
    [ "$_shared_pristine_bound_rc" -eq 3 ] || return 70
    if [ -e "$_shared_pristine_stage" ] || [ -L "$_shared_pristine_stage" ]; then
        atomic_remove_tree "$_shared_pristine_stage" || return 70
        [ ! -e "$_shared_pristine_stage" ] && [ ! -L "$_shared_pristine_stage" ] || return 70
    fi
    # Re-check all native owners after removing only an exact sealed stage.
    # A power cut after deletion is idempotent: the existing journal remains
    # activating until the durable recover-activating terminal command.
    shared_apply_bundle_service verify "$_shared_pristine_old" || return 69
    atomic_verify_tree "$_shared_pristine_dir/release" "$ACTIVE_DIR" || return 69
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        return 69
    fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    firewall_shared_runtime verify "$_shared_pristine_dir/release" - || return 69
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        recover-activating "$_shared_pristine_id" "$_shared_pristine_old" || return 69
    printf "recovered-pristine-id=%s\n" "$_shared_pristine_id"
}
# Recover a cold pre-save ACTIVATED or interrupted ACTIVATING in which the
# atomic rename already installed the *whole* new common release. Old saved
# Config, sealed bundles, no engine and empty IPFW are attested under FD9.
# The pristine-activating path remains separate; no partial tree is trusted.
shared_apply_recover_activated_cold_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in activated\ *|activating\ *|config-saved\ *) ;; *) return 69 ;; esac
    _shared_cold_phase=$(printf "%s\n" "$1" | cut -d " " -f 1)
    _shared_cold_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _shared_cold_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    _shared_cold_old=$(printf "%s\n" "$1" | cut -d " " -f 4)
    _shared_cold_old_page=$(printf "%s\n" "$1" | cut -d " " -f 5)
    [ "$1" = "$_shared_cold_phase $_shared_cold_id $_shared_cold_page $_shared_cold_old $_shared_cold_old_page" ] || return 69
    for _shared_cold_value in "$_shared_cold_id" "$_shared_cold_old"; do
        [ "${#_shared_cold_value}" -eq 32 ] || return 69
        case "$_shared_cold_value" in ""|*[!a-f0-9]*) return 69 ;; esac
    done
    case "$_shared_cold_page" in voice|strategies) ;; *) return 69 ;; esac
    case "$_shared_cold_old_page" in voice|strategies) ;; *) return 69 ;; esac
    [ "$_shared_cold_id" != "$_shared_cold_old" ] || return 69
    # Config-saved is shared by normal persistent Apply and unchanged Remove.
    # Only the ORIGINAL Remove resource journal may authorize an old-owner
    # rollback here; ordinary saved recovery still commits the new owner.
    if [ "$_shared_cold_phase" = config-saved ]; then
        [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
        [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 75
        _shared_cold_context=$("${PYTHON_RUNTIME}" \
            "${BACKEND_DIR}/shared_apply_operation.py" remove-prepared-context) || return 69
        _shared_cold_old_snapshot=$(shared_apply_native_config saved \
            "$_shared_cold_old" "$_shared_cold_old_page" |
            shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
        [ "$_shared_cold_context" = "remove-prepared config-saved $_shared_cold_id $_shared_cold_old $_shared_cold_old_page $_shared_cold_old_snapshot" ] || return 69
        preflight_shared_apply_journal common-recover-saved || return 69
    else
        preflight_shared_apply_journal "common-recover-$_shared_cold_phase" || return 69
    fi
    shared_apply_bundle_service verify "$_shared_cold_id" || return 69
    shared_apply_bundle_service verify "$_shared_cold_old" || return 69
    _shared_cold_saved=$(shared_apply_native_config saved \
        "$_shared_cold_old" "$_shared_cold_old_page") || return 69
    _shared_cold_ok=$(printf "%s\n" "$_shared_cold_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _shared_cold_new_root=$(shared_apply_workspace "$_shared_cold_id") || return 69
    _shared_cold_old_root=$(shared_apply_workspace "$_shared_cold_old") || return 69
    for _shared_cold_tree in "$_shared_cold_new_root/release" "$_shared_cold_old_root/release" "$ACTIVE_DIR"; do
        [ -d "$_shared_cold_tree" ] && [ ! -L "$_shared_cold_tree" ] || return 69
    done
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        return 69
    fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    # Bound installed-new recovery uses the original PHP Config owner
    # for physical IPFW/tree rollback and terminal WAL closure. Only an
    # exact unbound journal (rc3) can still enter the legacy actuator.
    if [ "$_shared_cold_phase" != config-saved ]; then
        if [ ! -x "${PYTHON_RUNTIME}" ]; then return 70; fi
        if "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
            "finish-$_shared_cold_phase" "$_shared_cold_id" "$_shared_cold_old" --bound-only; then
            printf "recovered-%s-id=%s\n" "$_shared_cold_phase" "$_shared_cold_id"
            return 0
        else
            _shared_cold_bound_rc=$?
        fi
        [ "$_shared_cold_bound_rc" -eq 3 ] || return 70
    fi
    # On power loss before native Config save, ACTIVATED may contain a whole
    # new release and its exact uncommitted IPFW rules/stage tables. No
    # process may be live. Recover only a verified common predecessor: first
    # roll back its staged tables/rules, then quiesce its kernel range so that
    # ordinary committed-owner boot can safely start it again. A restart in
    # either verified intermediate state resumes; unknown state stays blocked.
    if ! firewall_shared_runtime verify "$_shared_cold_old_root/release" -; then
        # An interrupted activation may have completed runtime/IPFW mutation
        # before its journal advanced from activating to activated. Both
        # phases require the SAME exact installed-new/cold-owner witnesses.
        # The phase-specific terminal CLI still enforces the durable journal.
        atomic_verify_tree "$_shared_cold_new_root/release" "$ACTIVE_DIR" || return 69
        shared_apply_bundle_service verify "$_shared_cold_id" || return 69
        shared_apply_bundle_service verify "$_shared_cold_old" || return 69
        _shared_cold_saved=$(shared_apply_native_config saved \
            "$_shared_cold_old" "$_shared_cold_old_page") || return 69
        _shared_cold_ok=$(printf "%s\n" "$_shared_cold_saved" |
            shared_apply_json_field '.result | select(.=="committed")') || return 69
        if launcher_is_running "$CHILD_PIDFILE" ||
           supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then return 69; fi
        _apply_engine=0
        apply_runtime_attest_engine_inventory || return 69
        if [ "$_shared_cold_phase" != config-saved ]; then
            preflight_shared_apply_journal "common-recover-$_shared_cold_phase" || return 69
        fi
        if firewall_shared_runtime verify-staged \
            "$_shared_cold_old_root/release" "$_shared_cold_new_root/release"; then
            # The existing IPFW transaction proves exact active new rules,
            # tables and old stage snapshots before any kernel mutation.
            firewall_shared_runtime rollback \
                "$_shared_cold_old_root/release" "$_shared_cold_new_root/release" || return 70
            firewall_shared_runtime verify \
                "$_shared_cold_old_root/release" "$_shared_cold_old_root/release" || return 70
        elif ! firewall_shared_runtime verify \
            "$_shared_cold_old_root/release" "$_shared_cold_old_root/release" &&
             ! firewall_shared_runtime verify-staged \
            "$_shared_cold_old_root/release" -; then
            return 69
        fi
        # A power cut after rollback leaves exact old IPFW; one after the
        # empty install may leave verified retired tables awaiting commit.
        if ! firewall_shared_runtime verify-staged "$_shared_cold_old_root/release" -; then
            firewall_shared_runtime install "$_shared_cold_old_root/release" - || return 70
        fi
        firewall_shared_runtime verify-staged "$_shared_cold_old_root/release" - || return 70
        firewall_shared_runtime commit "$_shared_cold_old_root/release" - || return 70
        firewall_shared_runtime verify "$_shared_cold_old_root/release" - || return 70
    fi
    # Idempotent completion if the previous tree was already restored.
    # Otherwise only an EXACT new sealed release may be replaced.
    if ! atomic_verify_tree "$_shared_cold_old_root/release" "$ACTIVE_DIR"; then
        atomic_verify_tree "$_shared_cold_new_root/release" "$ACTIVE_DIR" || return 69
        shared_apply_bundle_service verify "$_shared_cold_old" || return 69
        # Existing common atomic helper preserves failed candidate in BACKUP_ROOT.
        if [ "$_shared_cold_phase" != config-saved ]; then
            preflight_shared_apply_journal "common-recover-$_shared_cold_phase" || return 69
        fi
        atomic_install_tree "$_shared_cold_old_root/release" "$ACTIVE_DIR" "$BACKUP_ROOT" >/dev/null || return 70
    fi
    atomic_verify_tree "$_shared_cold_old_root/release" "$ACTIVE_DIR" || return 70
    shared_apply_bundle_service verify "$_shared_cold_old" || return 70
    shared_apply_bundle_service verify "$_shared_cold_id" || return 70
    _shared_cold_saved=$(shared_apply_native_config saved \
        "$_shared_cold_old" "$_shared_cold_old_page") || return 70
    _shared_cold_ok=$(printf "%s\n" "$_shared_cold_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 70
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        return 70
    fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 70
    firewall_shared_runtime verify "$_shared_cold_old_root/release" - || return 70
    [ -x "${PYTHON_RUNTIME}" ] || return 70
    if [ "$_shared_cold_phase" = config-saved ]; then
        "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
            finish-remove-saved "$_shared_cold_id" "$_shared_cold_old" || return 70
    else
        "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
            "finish-$_shared_cold_phase" "$_shared_cold_id" "$_shared_cold_old" || return 70
    fi
    printf "recovered-%s-id=%s\n" "$_shared_cold_phase" "$_shared_cold_id"
}
# Cold rescue of an operation-ID-scoped atomic rename gap. PID-only
# stage/backup names from older installs are intentionally NOT recoverable.
# Original root FD9 and the existing shared journal are the only owners.
shared_apply_recover_activating_parked_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in activating\ *) ;; *) return 69 ;; esac
    _parked_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _parked_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    _parked_old=$(printf "%s\n" "$1" | cut -d " " -f 4)
    _parked_old_page=$(printf "%s\n" "$1" | cut -d " " -f 5)
    [ "$1" = "activating $_parked_id $_parked_page $_parked_old $_parked_old_page" ] || return 69
    for _parked_value in "$_parked_id" "$_parked_old"; do
        case "$_parked_value" in ""|*[!a-f0-9]*) return 69 ;; esac
        [ "${#_parked_value}" -eq 32 ] || return 69
    done
    [ "$_parked_id" != "$_parked_old" ] || return 69
    case "$_parked_page" in voice|strategies) ;; *) return 69 ;; esac
    case "$_parked_old_page" in voice|strategies) ;; *) return 69 ;; esac
    preflight_shared_apply_journal common-recover-activating || return 69
    shared_apply_bundle_service verify "$_parked_id" || return 69
    shared_apply_bundle_service verify "$_parked_old" || return 69
    _parked_config=$(shared_apply_native_config saved "$_parked_old" "$_parked_old_page") || return 69
    _parked_ok=$(printf "%s\n" "$_parked_config" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _parked_new_root=$(shared_apply_workspace "$_parked_id") || return 69
    _parked_old_root=$(shared_apply_workspace "$_parked_old") || return 69
    _parked_parent=$(dirname "$ACTIVE_DIR") || return 69
    _parked_name=$(basename "$ACTIVE_DIR") || return 69
    _parked_stage="$_parked_parent/.$_parked_name.stage.$_parked_id"
    _parked_hold="$_parked_parent/.$_parked_name.old.$_parked_id"
    _parked_backup="$BACKUP_ROOT/$_parked_name-$_parked_id"
    # Positive evidence: exact new stage and ONE exact old hold/backup.
    [ ! -e "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    [ -d "$_parked_stage" ] && [ ! -L "$_parked_stage" ] || return 69
    atomic_verify_tree "$_parked_new_root/release" "$_parked_stage" || return 69
    if [ -d "$_parked_hold" ] && [ ! -L "$_parked_hold" ] &&
       [ ! -e "$_parked_backup" ] && [ ! -L "$_parked_backup" ]; then
        _parked_previous="$_parked_hold"
    elif [ -d "$_parked_backup" ] && [ ! -L "$_parked_backup" ] &&
         [ ! -e "$_parked_hold" ] && [ ! -L "$_parked_hold" ]; then
        _parked_previous="$_parked_backup"
    else
        return 69
    fi
    atomic_verify_tree "$_parked_old_root/release" "$_parked_previous" || return 69
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then return 69; fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    firewall_shared_runtime verify "$_parked_old_root/release" - || return 69
    # Re-attest before mutation. Never consume/remove parked artifacts.
    [ ! -e "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    shared_apply_bundle_service verify "$_parked_id" || return 69
    shared_apply_bundle_service verify "$_parked_old" || return 69
    atomic_verify_tree "$_parked_new_root/release" "$_parked_stage" || return 69
    atomic_verify_tree "$_parked_old_root/release" "$_parked_previous" || return 69
    preflight_shared_apply_journal common-recover-activating || return 69
    # Bound parked recovery must keep Config locked through the copy
    # and the original journal fsync. Only a proven unbound owner may
    # enter the legacy atomic installer below.
    if [ ! -x "${PYTHON_RUNTIME}" ]; then return 70; fi
    if "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        finish-activating "$_parked_id" "$_parked_old" --bound-only; then
        printf "recovered-parked-id=%s\n" "$_parked_id"
        return 0
    else
        _parked_bound_rc=$?
    fi
    [ "$_parked_bound_rc" -eq 3 ] || return 70
    atomic_install_tree "$_parked_old_root/release" "$ACTIVE_DIR" "$BACKUP_ROOT" >/dev/null || return 70
    atomic_verify_tree "$_parked_old_root/release" "$ACTIVE_DIR" || return 70
    atomic_verify_tree "$_parked_new_root/release" "$_parked_stage" || return 70
    atomic_verify_tree "$_parked_old_root/release" "$_parked_previous" || return 70
    shared_apply_bundle_service verify "$_parked_id" || return 70
    shared_apply_bundle_service verify "$_parked_old" || return 70
    _parked_config=$(shared_apply_native_config saved "$_parked_old" "$_parked_old_page") || return 70
    _parked_ok=$(printf "%s\n" "$_parked_config" |
        shared_apply_json_field '.result | select(.=="committed")') || return 70
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then return 70; fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 70
    firewall_shared_runtime verify "$_parked_old_root/release" - || return 70
    [ -x "${PYTHON_RUNTIME}" ] || return 70
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        finish-activating "$_parked_id" "$_parked_old" || return 70
    printf "recovered-parked-id=%s\n" "$_parked_id"
}
# Only a PREPARED journal (before any mutation) can be auto-closed at boot.
# The root FD9 Python command rechecks the sealed candidate and journal.
shared_apply_recover_prepared_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in prepared\ *) ;; *) return 69 ;; esac
    _shared_recover_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _shared_recover_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    [ "$1" = "prepared $_shared_recover_id $_shared_recover_page" ] || return 69
    [ "${#_shared_recover_id}" -eq 32 ] || return 69
    case "$_shared_recover_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    case "$_shared_recover_page" in voice|strategies) ;; *) return 69 ;; esac
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        recover-prepared "$_shared_recover_id"
}
# Read the durable owner only under the existing FreeBSD FD9. This is a
# tiny native boot dispatcher, not a second runtime or Config persistence.
shared_apply_inspect_service()
{
    case "$#:${1:-}" in 0:|1:--running-auto-recovery) ;; *) return 64 ;; esac
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" inspect "$@"
}

# The original RUNNING WAL has its own PHP/FD4 recovery. Do not select
# any of the STOPPED-only physical recovery actuators on refusal.
shared_apply_recover_running_service()
{
    [ "$#" -eq 1 ] || return 64
    IFS=' ' read -r _running_phase _running_id _running_page _running_old _running_old_page <<EOF_RUNNING
$1
EOF_RUNNING
    case "$_running_phase" in
        running-activating|running-activated|running-config-saved) _running_recover_action=running-bound-recover ;;
        stopped-activating|stopped-activated|stopped-config-saved) _running_recover_action=stopped-bound-recover ;;
        linked-learning-activating|linked-learning-activated|linked-learning-epoch-finalizing) _running_recover_action=changed-auto-recover ;;
        *) return 69 ;;
    esac
    if [ "$_running_recover_action" = running-bound-recover ]; then
        case "$_running_page:$_running_old_page" in
            strategies:strategies|voice:strategies|voice:voice|strategies:voice) ;;
            *) return 69 ;;
        esac
    else
        [ "$_running_page:$_running_old_page" = strategies:strategies ] || return 69
    fi
    [ "$1" = "$_running_phase $_running_id $_running_page $_running_old $_running_old_page" ] || return 69
    case "$_running_id:$_running_old" in *[!a-f0-9:]*) return 69 ;; esac
    [ "${#_running_id}" -eq 32 ] && [ "${#_running_old}" -eq 32 ] &&
        [ "$_running_id" != "$_running_old" ] || return 69
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 69
    _running_reply=$(shared_apply_native_config "$_running_recover_action" "$_running_id" "$_running_page") || return 70
    case "$_running_reply" in
        "{\"result\":\"restored\",\"id\":\"$_running_id\"}")
            case "$_running_phase" in *-config-saved|linked-learning-epoch-finalizing) return 70 ;; esac
            _running_expected="committed $_running_old $_running_old_page" ;;
        "{\"result\":\"committed\",\"id\":\"$_running_id\"}")
            case "$_running_phase" in *-activating) return 70 ;; esac
            _running_expected="committed $_running_id $_running_page" ;;
        *) return 70 ;;
    esac
    _running_owner=$(shared_apply_inspect_service) || return 70
    [ "$_running_owner" = "$_running_expected" ] || return 70
    printf '%s\n' "$_running_owner"
}

shared_apply_resume_running_service()
{
    case "$#:${2:-}" in 2:start|2:reconfigure) ;; *) return 64 ;; esac
    _running_resume_owner=$(shared_apply_recover_running_service "$1") || return $?
    _running_resume_id=$(printf '%s\n' "$_running_resume_owner" | cut -d ' ' -f 2)
    _running_resume_page=$(printf '%s\n' "$_running_resume_owner" | cut -d ' ' -f 3)
    case "$_running_resume_page" in voice|strategies) ;; *) return 70 ;; esac
    [ "$_running_resume_owner" = "committed $_running_resume_id $_running_resume_page" ] || return 70
    _running_resume_saved=$(shared_apply_native_config saved "$_running_resume_id" "$_running_resume_page") || return 70
    _running_resume_enabled=$(printf '%s\n' "$_running_resume_saved" | shared_apply_json_field '
        select(keys==["enabled","result","snapshot"] and .result=="committed" and
               (.snapshot|test("^[a-f0-9]{64}$"))) | .enabled | select(.=="0" or .=="1")') || return 70
    [ "$(shared_apply_inspect_service)" = "$_running_resume_owner" ] || return 70
    if [ "$_running_resume_enabled" = 1 ]; then
        # The existing bound Start proves a healthy warm owner without
        # signals, or activates the exact cold selected owner once.
        shared_apply_boot_service "$_running_resume_owner" start
        return $?
    fi
    # Saved OFF is a successful reconciliation, never a successful Start.
    # Require exact physical STOPPED, both saved-model observations and
    # the same terminal owner; no firewall load or launcher action.
    [ "$(preflight_shared_apply_journal common-bound-inert-stop "$_running_resume_id" "$_running_resume_page")" = bound-inert-stop=stopped ] || return 70
    [ "$(shared_apply_status_observe_service)" = stopped ] || return 70
    [ "$(shared_apply_native_config saved "$_running_resume_id" "$_running_resume_page")" = "$_running_resume_saved" ] || return 70
    [ "$(shared_apply_inspect_service)" = "$_running_resume_owner" ] || return 70
    printf 'native-common-boot-stopped=%s\n' "$_running_resume_id"
    [ "$2" = reconfigure ] || return 69
}

# The managed-file recovery has no whole-tree or IPFW rollback fallback.
shared_apply_recover_managed_cold_service()
{
    [ "$#" -eq 1 ] || return 64
    IFS=' ' read -r _managed_phase _managed_id _managed_page _managed_old _managed_old_page <<EOF
$1
EOF
    case "$_managed_phase:$_managed_page" in
        managed-writing:strategies|managed-config-saving:strategies) ;;
        *) return 69 ;;
    esac
    [ "$1" = "$_managed_phase $_managed_id $_managed_page $_managed_old $_managed_old_page" ] || return 69
    case "$_managed_id:$_managed_old" in *[!a-f0-9:]*) return 69 ;; esac
    [ "${#_managed_id}" -eq 32 ] && [ "${#_managed_old}" -eq 32 ] || return 69
    case "$_managed_old_page" in strategies|voice) ;; *) return 69 ;; esac

    _managed_receipt=$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        recover-managed "$_managed_id" "$_managed_old") || return 70
    case "$_managed_receipt" in
        "managed-restored=$_managed_id") _managed_expected="committed $_managed_old $_managed_old_page" ;;
        "managed-committed=$_managed_id")
            [ "$_managed_phase" = managed-config-saving ] || return 70
            _managed_expected="committed $_managed_id $_managed_page"
            ;;
        *) return 70 ;;
    esac
    _managed_owner=$(shared_apply_inspect_service) || return 70
    [ "$_managed_owner" = "$_managed_expected" ] || return 70
    printf '%s\n' "$_managed_owner"
}

# Stop exactly the committed common owner, using the original FD9 lifecycle.
# Native Config and the durable committed owner stay unchanged: start can
# bring the same sealed release back, without legacy fallback or a new Apply.
# Only after an explicit shared Stop removed the old engine AND scoped
# divert rules. Every pass uses the same FD9 → original P2a queue → native
# Config/P1 → durable cursor ACK. A crash can resume through stopped epoch.
# No minute tick ever calls this and no traffic engine is signaled by it.
shared_apply_retire_stopped_original_service()
{
    [ "$#" -eq 0 ] || return 64
    [ -x "$PYTHON_RUNTIME" ] || return 70
    _shared_retire_round=0
    while [ "$_shared_retire_round" -lt 16 ]; do
        _shared_retire_result=$("$PYTHON_RUNTIME" \
            "$BACKEND_DIR/auto_detect_minute.py" --retire-once) || return 70
        case "$_shared_retire_result" in
            auto-detect-retire=processed)
                _shared_retire_round=$((_shared_retire_round + 1))
                ;;
            auto-detect-retire=idle)
                return 0
                ;;
            *)
                return 70
                ;;
        esac
    done
    # Bounded work, never a fabricated successful Stop. The old journal,
    # queue, raw and checkpoint remain intact for the next FD9 retry.
    return 70
}


# Original, non-queued FD9 callback proof, not a second process/owner ledger.
# The monitor is still alive synchronously while invoking runtime-failure.
# Its exact OS command (including pinned CHILD PID) and start-time must agree
# with the current daemon -p PID, even if daemon removed the child's PIDFILE.
# Old/replaced monitors cannot authorize a new common owner or kernel cleanup.
shared_apply_callback_monitor_service()
{
    [ "$#" -eq 2 ] || return 69
    _cb_child="$1"
    _cb_monitor="$2"
    case "$_cb_child:$_cb_monitor" in *[!0-9:]*|:*|*:) return 69 ;; esac
    [ "$_cb_child" -gt 1 ] 2>/dev/null && [ "$_cb_monitor" -gt 1 ] 2>/dev/null || return 69
    [ "$_cb_child" != "$_cb_monitor" ] || return 69
    [ -f "$SUPERVISOR_MONITOR_PIDFILE" ] && [ ! -L "$SUPERVISOR_MONITOR_PIDFILE" ] || return 69
    _cb_current=$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE") || return 69
    [ "$_cb_monitor" = "$_cb_current" ] || return 69
    common_process_matches "$_cb_monitor" "$SUPERVISOR_LOOP" || return 69
    _cb_ps="${COMMON_PS_BIN:-${ZAPRET_PROCESS_QUERY_BIN}}"
    [ -x "$_cb_ps" ] || return 69
    _cb_first=$("$_cb_ps" -p "$_cb_monitor" -o lstart= -o command= 2>/dev/null) || return 69
    case "$_cb_first" in
        *" /bin/sh $SUPERVISOR_LOOP $CHILD_PIDFILE $SERVICE_SCRIPT $DVTWS_BIN $_cb_child" | \
        *" $SUPERVISOR_LOOP $CHILD_PIDFILE $SERVICE_SCRIPT $DVTWS_BIN $_cb_child")
            ;;
        *) return 69 ;;
    esac
    # Verify process birth/argv and fixed current monitor PID a second time
    # before original Common sealed-release and owned-IPFW preflight.
    [ "$_cb_first" = "$("$_cb_ps" -p "$_cb_monitor" -o lstart= -o command= 2>/dev/null)" ] || return 69
    [ "$_cb_monitor" = "$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE")" ] || return 69
}

# Fixed best-effort refusal diagnostics in the existing supervisor log.
# No user input, PID, path, Config, second journal or authority. The
# callback can outlive its monitor, so do not depend on its stdout pipe.
shared_apply_callback_refusal_log()
{
    case "${1:-}" in
        LOCK_BUSY|OWNER|MONITOR|PREIMAGE|STOP_MONITOR|STOP_CHILD|ZERO|EXIT_PROOF|IPFW|FINAL|RECORD) ;;
        *) return 0 ;;
    esac
    if [ -f "$SUPERVISOR_LOG" ] && [ ! -L "$SUPERVISOR_LOG" ]; then
        printf 'S13_RUNTIME_CALLBACK_REFUSAL=%s\n' "$1" 2>/dev/null >> "$SUPERVISOR_LOG" || :
    fi
    return 0
}

# Read-only positive admission after completed Auto ACK: the sealed old
# HOSTLIST is NOT byte-for-byte identical to its original P1/ACK postimage.
# This is only the existing original FD9 operator Stop, not another writer,
# a shell-supplied digest, Restart, Force, callback or Remove authorization.
shared_apply_stop_acked_tree_guard_service()
{
    [ "$#" -eq 1 ] || return 64
    [ "$_shared_stop_operator" = 1 ] &&
    [ "$_shared_stop_remove" = 0 ] &&
    [ "$_shared_stop_force" = 0 ] &&
    [ -z "$_shared_stop_pending_auto" ] &&
    [ "$_shared_stop_bound" = 1 ] &&
    [ "$_shared_stop_page" = strategies ] || return 69
    case "$1:$_shared_stop_resume" in
        before:0)
            preflight_shared_apply_journal common-bound-auto-stop "$_shared_stop_id"
            ;;
        before:1)
            _shared_stop_ack_receipt=$(preflight_shared_apply_journal \
                common-bound-auto-stop-continuation "$_shared_stop_id") || return 69
            [ "$_shared_stop_ack_receipt" = native-common-stop-continuation=qualified ]
            ;;
        before:2)
            _shared_stop_ack_receipt=$(preflight_shared_apply_journal \
                common-bound-auto-stop-finalization "$_shared_stop_id") || return 69
            [ "$_shared_stop_ack_receipt" = native-common-stop-finalization=qualified ]
            ;;
        before:3|after:0|after:1|after:2|after:3)
            [ "$1" != after ] || [ "$_shared_stop_cleanup" = 1 ] || return 69
            _shared_stop_ack_receipt=$(preflight_shared_apply_journal \
                common-bound-auto-stop-cleanup-inspect "$_shared_stop_id") || return 69
            [ "$_shared_stop_ack_receipt" = native-common-stop-cleanup=inspect ]
            ;;
        *) return 69 ;;
    esac
}

shared_apply_stop_service()
{
    _shared_callback_point=MONITOR
    [ "$#" -eq 1 ] || [ "$#" -eq 2 ] || [ "$#" -eq 3 ] || return 64
    # The original supervisor's *live* PID+birth+exact pinned-child argv
    # supplies post-ready provenance after daemon(8) has removed its child
    # PIDFILE. A delayed callback can NEVER adopt a replacement monitor.
    # The two-argument path preserves the old private direct-Stop API, but
    # the public runtime-failure dispatch NEVER permits it as a callback.
    _shared_stop_failed_pid=
    _shared_stop_operator=0
    _shared_stop_remove=0
    _shared_stop_force=0
    _shared_stop_force_result=
    _shared_stop_pending_auto=
    _shared_stop_cleanup_only=0
    if [ "$#" -eq 2 ] && [ "${2#pending-auto:}" != "$2" ]; then
        # Private joined Apply only, both IDs revalidated against actual WAL.
        _shared_stop_pending_auto="${2#pending-auto:}"
        case "$_shared_stop_pending_auto" in ""|*[!a-f0-9]*) return 69 ;; esac
        [ "${#_shared_stop_pending_auto}" -eq 32 ] || return 69
        set -- "$1"
    elif [ "$#" -eq 2 ] && [ "$2" = remove-rollback ]; then
        # Dedicated resource rollback, never an operator or force request.
        _shared_stop_remove=1
        set -- "$1"
    elif [ "$#" -eq 2 ] && [ "$2" = operator-force ]; then
        _shared_stop_operator=1
        _shared_stop_force=1
        set -- "$1"
    elif [ "$#" -eq 2 ] && [ "$2" = resume-cleanup ]; then
        # Private Start/Boot continuation of an already authorized Stop.
        # Never a new Stop request, operator force or process signal.
        _shared_stop_cleanup_only=1
        set -- "$1"
    elif [ "$#" -eq 2 ] && [ "$2" = operator-stop ]; then
        # Only explicit public Stop passes this internal selector. No
        # restart, Apply, Lab, callback or automatic escalation.
        _shared_stop_operator=1
        set -- "$1"
    fi
    if [ "$#" -eq 2 ]; then
        _shared_stop_failed_pid="$2"
        case "$_shared_stop_failed_pid" in ""|*[!0-9]*) return 69 ;; esac
        _shared_stop_recorded_pid=$(common_pidfile_read "$CHILD_PIDFILE") || return 69
        [ "$_shared_stop_failed_pid" = "$_shared_stop_recorded_pid" ] || return 69
    elif [ "$#" -eq 3 ]; then
        _shared_stop_failed_pid="$2"
        shared_apply_callback_monitor_service "$2" "$3" || return 69
        if [ -e "$CHILD_PIDFILE" ] || [ -L "$CHILD_PIDFILE" ]; then
            _shared_stop_recorded_pid=$(common_pidfile_read "$CHILD_PIDFILE") || return 69
            [ "$_shared_stop_failed_pid" = "$_shared_stop_recorded_pid" ] || return 69
        fi
    fi
    _shared_callback_point=PREIMAGE
    case "$1" in committed\ *) ;; *) return 69 ;; esac
    _shared_stop_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _shared_stop_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    [ "$1" = "committed $_shared_stop_id $_shared_stop_page" ] || return 69
    case "$_shared_stop_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_shared_stop_id}" -eq 32 ] || return 69
    case "$_shared_stop_page" in voice|strategies) ;; *) return 69 ;; esac
    if [ "$_shared_stop_remove" = 1 ]; then
        [ "$_shared_stop_page" = strategies ] || return 69
        _shared_stop_remove_scope=$(preflight_shared_apply_journal common-auto-remove-stop-scope \
            "$_shared_stop_id") || return 69
    fi
    # Only the exact committed journal owner may be stopped. A stale sealed
    # work directory with otherwise identical compiled files is not authority.
    # This is read-only under the original FD9, NOT a new Config writer.
    if [ -n "$_shared_stop_pending_auto" ]; then
        [ "$_shared_stop_page" = strategies ] || return 69
        _shared_stop_pending_phase=$(preflight_shared_apply_journal common-pending-auto-stop-classify \
            "$_shared_stop_pending_auto" "$_shared_stop_id") || return 69
        case "$_shared_stop_pending_phase" in
            pending-auto-stop=warm|pending-auto-stop=continuation|pending-auto-stop=finalization) ;;
            pending-auto-stop=cleanup)
                # No signals, no old sealed-tree equality after P1. The
                # existing exact suffix/P1/ACK coordinator proves everything.
                _shared_stop_pending_reply=$(preflight_shared_apply_journal common-pending-auto-stop-retire \
                    "$_shared_stop_pending_auto" "$_shared_stop_id") || return 70
                [ "$_shared_stop_pending_reply" = pending-auto-stop=retired ] || return 70
                printf 'pending-auto-retired=%s\n' "$_shared_stop_id"
                return 0 ;;
            *) return 69 ;;
        esac
    else
        _shared_stop_current=$(shared_apply_inspect_service) || return 69
        [ "$_shared_stop_current" = "$1" ] || return 69
    fi
    if [ "$_shared_stop_cleanup_only" = 1 ]; then
        [ "$_shared_stop_page" = strategies ] || return 69
        # Revalidate the exact committed exited Auto owner and durable
        # checkpoint in the existing original Stop authority. A force
        # intent, foreign owner or unknown IPFW suffix cannot qualify.
        _shared_stop_cleanup_receipt=$(preflight_shared_apply_journal \
            common-bound-auto-stop-cleanup-inspect "$_shared_stop_id") || return 69
        [ "$_shared_stop_cleanup_receipt" = native-common-stop-cleanup=inspect ] || return 70
        _shared_stop_cleanup_receipt=$(preflight_shared_apply_journal \
            common-bound-auto-stop-cleanup-resume "$_shared_stop_id") || return 70
        [ "$_shared_stop_cleanup_receipt" = native-common-stop-cleanup=resume ] || return 70
        shared_apply_retire_stopped_original_service || return 70
        _shared_stop_cleanup_receipt=$(preflight_shared_apply_journal \
            common-bound-auto-stop-cleanup-finish "$_shared_stop_id") || return 70
        [ "$_shared_stop_cleanup_receipt" = native-common-stop-cleanup=finish ] || return 70
        [ "$(shared_apply_inspect_service)" = "$1" ] || return 70
        printf 'native-common-stopped=%s\n' "$_shared_stop_id"
        return 0
    fi
    # Explicit idempotent operator Stop AFTER genuine original P1 + physical
    # terminal ACK. The old sealed release differs only in proved managed
    # HOSTLIST postimages; never skip full tree, Found, stopped PID/epoch,
    # empty owned IPFW, complete N archive or original journal readbacks.
    # This is a read-only POSITIVE gate under the inherited original FD9.
    # Automatic Restart, callbacks, force, partial Stop and Voice cannot
    # borrow this route. The separate pinned Remove rollback is the only
    # private graceful exception. Refusal retains fail-closed behavior.
    if { [ "$_shared_stop_operator" = 1 ] || [ "$_shared_stop_remove" = 1 ]; } &&
       [ "$_shared_stop_force" = 0 ] &&
       [ "$_shared_stop_page" = strategies ]; then
        _shared_stop_noop=$(preflight_shared_apply_journal \
            common-bound-auto-stop-terminal-noop "$_shared_stop_id" 2>/dev/null) ||
            _shared_stop_noop=
        if [ "$_shared_stop_noop" = native-common-stop-noop=qualified ]; then
            printf 'native-common-stopped=%s\n' "$_shared_stop_id"
            return 0
        fi
    fi
    # The public original explicit Stop cannot be fenced by common-apply
    # merely because its genuine active Auto owner has immutable schema2.
    # This read-only positive gate never replaces original Stop; all native
    # process/IPFW/epoch checks below remain mandatory and in the same FD9.
    _shared_stop_bound=0
    _shared_stop_inert=0
    _shared_stop_inert_callback=0
    _shared_stop_resume=0
    if [ -n "$_shared_stop_pending_auto" ]; then
        _shared_stop_bound=1
        case "$_shared_stop_pending_phase" in
            pending-auto-stop=warm) ;;
            pending-auto-stop=continuation) _shared_stop_resume=1 ;;
            pending-auto-stop=finalization) _shared_stop_resume=2 ;;
            *) return 69 ;;
        esac
    elif [ "$_shared_stop_force" = 1 ] ||
       ! preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
        if [ "$#" -eq 3 ]; then
            # Only the original monitor callback may select this scope.
            # No fallback to Auto, ordinary Stop or force on a refusal.
            [ "$(preflight_shared_apply_journal common-bound-inert-exit \
                "$_shared_stop_id" "$_shared_stop_page" "$2" "$3")" = bound-inert-exit=qualified ] || return 69
            _shared_stop_inert=1
            _shared_stop_inert_callback=1
        else
        [ "$#" -eq 1 ] || return 69
        if [ "$_shared_stop_force" = 0 ] &&
           _shared_stop_inert_pre=$(preflight_shared_apply_journal common-bound-inert-stop \
                "$_shared_stop_id" "$_shared_stop_page" 2>/dev/null); then
            case "$_shared_stop_inert_pre" in
                bound-inert-stop=stopped)
                    printf 'native-common-stopped=%s\n' "$_shared_stop_id"
                    return 0 ;;
                bound-inert-stop=running) _shared_stop_inert=1 ;;
                *) return 69 ;;
            esac
        elif preflight_shared_apply_journal common-bound-auto-stop "$_shared_stop_id"; then
            :
        elif [ "$_shared_stop_operator" = 1 ] || [ "$_shared_stop_remove" = 1 ]; then
            # An interrupted graceful Stop may have removed its monitor
            # but not its original child. Only the separate complete
            # original FD9 partial-owner gate can admit a retry.
            if [ "$_shared_stop_force" = 1 ] &&
               _shared_stop_resume_proof=$(preflight_shared_apply_journal \
                   common-bound-auto-stop-force-live "$_shared_stop_id" 2>/dev/null); then
                [ "$_shared_stop_resume_proof" = native-common-stop-force=live ] || return 69
                _shared_stop_resume=1
            elif [ "$_shared_stop_force" = 1 ] &&
                 _shared_stop_resume_proof=$(preflight_shared_apply_journal \
                     common-bound-auto-stop-force-dead "$_shared_stop_id" 2>/dev/null); then
                [ "$_shared_stop_resume_proof" = native-common-stop-force=dead ] || return 69
                _shared_stop_resume=4
            elif _shared_stop_resume_proof=$(preflight_shared_apply_journal \
                common-bound-auto-stop-continuation "$_shared_stop_id" 2>/dev/null); then
                [ "$_shared_stop_resume_proof" = native-common-stop-continuation=qualified ] || return 69
                _shared_stop_resume=1
            else
                # Child and supervisor already exited. Only the complete
                # previous scoped kernel image + immutable epoch can
                # authorize finishing the original Stop, without signals.
                if _shared_stop_resume_proof=$(preflight_shared_apply_journal \
                    common-bound-auto-stop-finalization "$_shared_stop_id" 2>/dev/null); then
                    [ "$_shared_stop_resume_proof" = native-common-stop-finalization=qualified ] || return 69
                    _shared_stop_resume=2
                else
                    _shared_stop_resume_proof=$(preflight_shared_apply_journal \
                        common-bound-auto-stop-cleanup-inspect "$_shared_stop_id") || return 69
                    [ "$_shared_stop_resume_proof" = native-common-stop-cleanup=inspect ] || return 69
                    _shared_stop_resume=3
                fi
            fi
        else
            return 69
        fi
        [ "$_shared_stop_inert" = 1 ] || _shared_stop_bound=1
        fi
    fi
    shared_apply_require_tools || return 69
    shared_apply_bundle_service verify "$_shared_stop_id" || return 69
    # S12-A: Stop the VERIFIED PREVIOUS owner, not the newly edited candidate.
    # Immutable sealed work, journal, active tree, native process/epoch and
    # scoped IPFW remain authoritative. A changed mutable native Config must
    # not strand a proven own engine. No rebuild and no replacement Start.
    _shared_stop_dir=$(shared_apply_workspace "$_shared_stop_id") || return 69
    [ -d "$_shared_stop_dir/release" ] && [ ! -L "$_shared_stop_dir/release" ] || return 69
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    # Check the entire installed tree, not merely the managed IPFW manifest.
    # Cleanup retry already passed the native full-tree/owner inspect gate;
    # resume rechecks that gate before and after the original IPFW action.
    if [ "$_shared_stop_operator" = 1 ] && [ "$_shared_stop_remove" = 0 ] &&
       [ "$_shared_stop_force" = 0 ] && [ -z "$_shared_stop_pending_auto" ] &&
       [ "$_shared_stop_bound" = 1 ] && [ "$_shared_stop_page" = strategies ]; then
        # The exact phase-specific FD9/P2a/Config/ACK projection replaces
        # the INCORRECT old literal equality, not the integrity requirement.
        shared_apply_stop_acked_tree_guard_service before || return 69
    elif [ "$_shared_stop_resume" != 3 ]; then
        atomic_verify_tree "$_shared_stop_dir/release" "$ACTIVE_DIR" || return 69
    fi
    _shared_stop_engine=0
    _shared_stop_monitor=0
    launcher_is_running "$CHILD_PIDFILE" && _shared_stop_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _shared_stop_monitor=1
    if [ -n "$_shared_stop_failed_pid" ]; then
        # Exact old PID no longer runs. The monitor may still be delivering
        # the callback, but a healthy/replaced engine invalidates it.
        [ "$_shared_stop_engine" = 0 ] || return 69
    elif [ "$_shared_stop_resume" = 1 ]; then
        [ "$_shared_stop_engine:$_shared_stop_monitor" = 1:0 ] || return 69
    elif [ "$_shared_stop_resume" = 2 ] || [ "$_shared_stop_resume" = 3 ] ||
         [ "$_shared_stop_resume" = 4 ]; then
        [ "$_shared_stop_engine:$_shared_stop_monitor" = 0:0 ] || return 69
    else
        [ "$_shared_stop_engine" = "$_shared_stop_monitor" ] || return 69
    fi
    # Classify the old original observer by the SEALED runtime, not by a
    # user toggle or the presence of a possibly missing PID file.
    _shared_stop_observer=0
    if [ -e "$ACTIVE_DIR/auto-detect-generation.json" ] ||
       [ -L "$ACTIVE_DIR/auto-detect-generation.json" ]; then
        apply_runtime_observer_preflight "$ACTIVE_DIR" || return 69
        _shared_stop_observer=1
    elif /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto([=-]|[[:space:]]|$)' \
        "$ACTIVE_DIR/dvtws.args"; then
        return 69
    else
        _shared_stop_grep_status=$?
        [ "$_shared_stop_grep_status" -eq 1 ] || return 69
    fi
    if [ "$_shared_stop_resume" != 0 ] || [ "$_shared_stop_force" = 1 ] ||
       [ -n "$_shared_stop_pending_auto" ]; then
        [ "$_shared_stop_observer:${_apply_native_schema:-}" = 1:3 ] || return 69
    fi
    if [ -n "$_shared_stop_pending_auto" ]; then
        case "$_shared_stop_pending_phase:$_shared_stop_engine:$_shared_stop_monitor" in
            pending-auto-stop=warm:1:1|pending-auto-stop=continuation:1:0|pending-auto-stop=finalization:0:0) ;;
            *) return 69 ;;
        esac
    fi
    # A missing PID file is not evidence of an empty engine inventory.
    # The same exact-binary census already protects common Apply.
    _apply_engine="$_shared_stop_engine"
    apply_runtime_attest_engine_inventory || return 69
    if [ "$_shared_stop_engine" = 0 ] && [ -z "$_shared_stop_failed_pid" ] &&
       [ "$_shared_stop_resume" != 2 ] && [ "$_shared_stop_resume" != 3 ] &&
       [ "$_shared_stop_resume" != 4 ]; then
        # An already stopped common runtime is idempotent only with an
        # empty, independently verified plugin-owned kernel range.
        firewall_shared_runtime verify "$ACTIVE_DIR" - || return 69
        if [ "$_shared_stop_observer" = 1 ]; then
            shared_apply_retire_stopped_original_service || return 70
        fi
        printf "native-common-stopped=%s\n" "$_shared_stop_id"
        return 0
    fi
    # A journaled cleanup retry has its own exact remaining-suffix proof.
    # All other paths still require the complete original IPFW image.
    if [ "$_shared_stop_resume" != 3 ]; then
        firewall_shared_runtime verify - "$ACTIVE_DIR" || return 69
    fi
    # A live original observer may be stopped ONLY with its existing
    # immutable postlaunch PID/birth epoch already verified. The later
    # post-Stop path checks exact old owner again with NO live dvtws2.
    # Normal Stop remains an explicitly requested engine transition, never
    # a minute-worker rotation or periodic packet pause.
    if [ "$_shared_stop_engine" = 1 ]; then
        if [ "$_shared_stop_resume" = 1 ]; then
            # Already qualified as the original immutable post-monitor
            # child; the RUNNING witness requires a monitor by definition.
            :
        elif [ -n "$_shared_stop_pending_auto" ]; then
            # The exact pending warm gate is the original FD9 epoch proof.
            [ "$(preflight_shared_apply_journal common-pending-auto-stop-warm \
                "$_shared_stop_pending_auto" "$_shared_stop_id")" = pending-auto-stop=warm ] || return 69
        elif [ "$_shared_stop_observer" = 1 ]; then
            _shared_stop_epoch=$("$PYTHON_RUNTIME" \
                "$BACKEND_DIR/auto_detect_minute.py" --pre-retire) || return 69
            # Only the exact sealed active schema may authorize stopping
            # this original owner. The original post-Stop FD9 retirement
            # MUST complete before Stop returns success or a new Boot.
            case "$_apply_native_schema:$_shared_stop_epoch" in
                2:auto-detect-retire=original-running-attested|\
                3:auto-detect-retire=original-learning-running-attested) ;;
                *) return 69 ;;
            esac
        else
            apply_runtime_observer_retirement_preflight || return 69
        fi
    fi
    # supervisor_stop_one unlinks a PID file after signaling even if the
    # original process remains alive. Pin its exact old identity so Stop
    # cannot silently strand the monitor after losing its PID file.
    _shared_stop_old_monitor_pid=
    if [ "$_shared_stop_monitor" = 1 ]; then
        _shared_stop_old_monitor_pid=$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE") || return 69
    fi
    # Close journal-to-signal window; an untrusted WAL cannot authorize TERM.
    if [ "$_shared_stop_remove" = 1 ]; then
        [ "$(preflight_shared_apply_journal common-auto-remove-stop-scope "$_shared_stop_id")" = \
            "$_shared_stop_remove_scope" ] || return 69
    fi
    if [ -n "$_shared_stop_pending_auto" ]; then
        _shared_stop_pending_action="${_shared_stop_pending_phase#pending-auto-stop=}"
        [ "$(preflight_shared_apply_journal "common-pending-auto-stop-$_shared_stop_pending_action" \
            "$_shared_stop_pending_auto" "$_shared_stop_id")" = "$_shared_stop_pending_phase" ] || return 69
    else
        _shared_stop_current=$(shared_apply_inspect_service) || return 69
        [ "$_shared_stop_current" = "$1" ] || return 69
    fi
    # The inert owner uses the same physical Stop pair, not the Auto
    # continuation/retirement path. Re-prove it without reading saved Config.
    if [ "$_shared_stop_inert_callback" = 1 ]; then
        [ "$_shared_stop_observer:$_shared_stop_engine:$_shared_stop_monitor" = 0:0:1 ] || return 69
        [ "$(preflight_shared_apply_journal common-bound-inert-exit \
            "$_shared_stop_id" "$_shared_stop_page" "$2" "$3")" = bound-inert-exit=qualified ] || return 69
    elif [ "$_shared_stop_inert" = 1 ]; then
        [ "$_shared_stop_observer:$_shared_stop_engine:$_shared_stop_monitor" = 0:1:1 ] || return 69
        [ "$(preflight_shared_apply_journal common-bound-inert-stop \
            "$_shared_stop_id" "$_shared_stop_page")" = bound-inert-stop=running ] || return 69
    fi
    _shared_stop_continuation=
    if [ "$_shared_stop_resume" = 4 ]; then
        _shared_stop_force_result=$(preflight_shared_apply_journal \
            common-bound-auto-stop-force-complete "$_shared_stop_id") || return 70
        [ "$_shared_stop_force_result" = native-common-stop-force=recovered ] || return 70
    elif [ "$_shared_stop_resume" != 2 ] && [ "$_shared_stop_resume" != 3 ]; then
    _shared_callback_point=STOP_MONITOR
    supervisor_stop "$SUPERVISOR_DAEMON_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" || return 70
    _shared_callback_point=STOP_CHILD
    # Explicit force delegates the original launcher TERM and, only on
    # its typed timeout with the same complete owner, the protected signal.
    if [ "$_shared_stop_force" = 1 ] && [ "$_shared_stop_engine" = 1 ]; then
        _shared_stop_force_result=$(preflight_shared_apply_journal \
            common-bound-auto-stop-force-execute "$_shared_stop_id") || return 70
        case "$_shared_stop_force_result" in
            native-common-stop-force=graceful|native-common-stop-force=killed|native-common-stop-force=recovered) ;;
            *) return 70 ;;
        esac
    else
    # S12-B2a: re-attest the existing sealed Auto epoch AFTER monitor Stop
    # and BEFORE normal child TERM.
    if [ "$_shared_stop_bound" = 1 ] && [ "$_shared_stop_engine" = 1 ]; then
        if [ -n "$_shared_stop_pending_auto" ]; then
            _shared_stop_continuation=$(preflight_shared_apply_journal common-pending-auto-stop-continuation \
                "$_shared_stop_pending_auto" "$_shared_stop_id") || return 70
            [ "$_shared_stop_continuation" = pending-auto-stop=continuation ] || return 70
        else
            _shared_stop_continuation=$(preflight_shared_apply_journal \
                common-bound-auto-stop-continuation "$_shared_stop_id") || return 70
            [ "$_shared_stop_continuation" = native-common-stop-continuation=qualified ] || return 70
        fi
    fi
    if [ -n "$_shared_stop_continuation" ]; then
        if launcher_stop "$CHILD_PIDFILE" 5 classify-timeout; then
            :
        else
            _shared_stop_launcher_rc=$?
            if [ "$_shared_stop_launcher_rc" -eq 2 ]; then
                # Only the original immutable owner can qualify the observed
                # timeout. No journal write, force signal, or terminal receipt.
                if [ -n "$_shared_stop_pending_auto" ]; then
                    [ "$(preflight_shared_apply_journal common-pending-auto-stop-continuation \
                        "$_shared_stop_pending_auto" "$_shared_stop_id")" = pending-auto-stop=continuation ] || return 70
                else
                    _shared_stop_timeout=$(preflight_shared_apply_journal \
                        common-bound-auto-stop-continuation "$_shared_stop_id") || return 70
                    [ "$_shared_stop_timeout" = native-common-stop-continuation=qualified ] || return 70
                fi
                common_error "native common Stop: qualified engine TERM timeout"
            fi
            return 70
        fi
    elif [ "$_shared_stop_inert_callback" = 1 ]; then
        # The child was proved absent; never send TERM from this callback.
        # Only its still-exact stale PID file may be removed.
        if kill -0 "$_shared_stop_failed_pid" 2>/dev/null; then return 70; fi
        [ ! -L "$CHILD_PIDFILE" ] || return 70
        if [ -e "$CHILD_PIDFILE" ]; then
            [ -f "$CHILD_PIDFILE" ] &&
            [ "$(common_pidfile_read "$CHILD_PIDFILE")" = "$_shared_stop_failed_pid" ] || return 70
            rm -f "$CHILD_PIDFILE" || return 70
        fi
    else
        launcher_stop "$CHILD_PIDFILE" 5 || return 70
    fi
    fi
    fi
    _shared_callback_point=ZERO
    if supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" ||
       launcher_is_running "$CHILD_PIDFILE" ||
       { [ -n "$_shared_stop_old_monitor_pid" ] &&
         common_process_matches "$_shared_stop_old_monitor_pid" "$SUPERVISOR_LOOP"; }; then
        return 70
    fi
    # Do not remove the firewall and announce STOP when another dvtws2
    # survived the PID-based stop (or appeared as an orphan).
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 70
    if [ -n "$_shared_stop_pending_auto" ]; then
        # Exactly the existing Stop pair above, followed by the durable
        # exited intent and original suffix/retirement coordinator. No
        # ordinary Stop finish may clear the RUNNING Apply obligation.
        _shared_stop_pending_reply=$(preflight_shared_apply_journal common-pending-auto-stop-cleanup-begin \
            "$_shared_stop_pending_auto" "$_shared_stop_id") || return 70
        [ "$_shared_stop_pending_reply" = pending-auto-stop=cleanup-begin ] || return 70
        _shared_stop_pending_reply=$(preflight_shared_apply_journal common-pending-auto-stop-retire \
            "$_shared_stop_pending_auto" "$_shared_stop_id") || return 70
        [ "$_shared_stop_pending_reply" = pending-auto-stop=retired ] || return 70
        printf 'pending-auto-retired=%s\n' "$_shared_stop_id"
        return 0
    fi
    if [ "$_shared_stop_resume" = 2 ]; then
        # Re-attest the exited owner immediately before the existing
        # firewall actuator. No signal or PID file removal on this route.
        _shared_stop_finalization=$(preflight_shared_apply_journal \
            common-bound-auto-stop-finalization "$_shared_stop_id") || return 70
        [ "$_shared_stop_finalization" = native-common-stop-finalization=qualified ] || return 70
    fi
    _shared_callback_point=EXIT_PROOF
    if [ "$_shared_stop_inert_callback" = 1 ]; then
        [ "$(preflight_shared_apply_journal common-bound-inert-exited \
            "$_shared_stop_id" "$_shared_stop_page" "$2" "$3")" = bound-inert-exit=exited ] || return 70
    fi
    _shared_callback_point=IPFW
    # Common IPFW transaction installs an empty rule set, then commits
    # removal only for objects attested to this precise common release.
    # Failure retains committed ownership; no blind rule/table sweep.
    _shared_stop_cleanup=0
    if [ "$_shared_stop_bound" = 1 ] &&
       { [ "$_shared_stop_operator" = 1 ] || [ "$_shared_stop_remove" = 1 ]; }; then
        # The same original journal pins the exact exited owner BEFORE
        # the first deletion. Retry uses the existing install/commit
        # backend, with only the independently verified remaining suffix.
        if [ "$_shared_stop_resume" != 3 ] &&
           [ "$_shared_stop_force_result" != native-common-stop-force=killed ] &&
           [ "$_shared_stop_force_result" != native-common-stop-force=recovered ]; then
            _shared_stop_cleanup_receipt=$(preflight_shared_apply_journal \
                common-bound-auto-stop-cleanup-begin "$_shared_stop_id") || return 70
            [ "$_shared_stop_cleanup_receipt" = native-common-stop-cleanup=begin ] || return 70
        fi
        _shared_stop_cleanup_receipt=$(preflight_shared_apply_journal \
            common-bound-auto-stop-cleanup-resume "$_shared_stop_id") || return 70
        [ "$_shared_stop_cleanup_receipt" = native-common-stop-cleanup=resume ] || return 70
        _shared_stop_cleanup=1
    else
        firewall_shared_runtime install "$ACTIVE_DIR" - || return 70
        firewall_shared_runtime commit "$ACTIVE_DIR" - || return 70
    fi
    _shared_callback_point=FINAL
    # COMMIT removed the reversible kernel stage; do not report successful
    # Stop if an old monitor survives, a child respawns, the installed
    # traffic/IPSET release drifts, or IPFW changes at this boundary.
    # No blind retry or fabricated rollback after the irreversible commit.
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 70
    # The native cleanup-resume gate just re-attested the full projected
    # tree, original exited owner and empty kernel under the same FD9.
    if [ "$_shared_stop_operator" = 1 ] && [ "$_shared_stop_remove" = 0 ] &&
       [ "$_shared_stop_force" = 0 ] && [ -z "$_shared_stop_pending_auto" ] &&
       [ "$_shared_stop_bound" = 1 ] && [ "$_shared_stop_page" = strategies ]; then
        # AFTER original IPFW cleanup, re-prove the same post-ACK tree,
        # exact exited PID/epoch, journal and empty owned kernel.
        shared_apply_stop_acked_tree_guard_service after || return 70
    elif [ "$_shared_stop_resume" != 3 ]; then
        atomic_verify_tree "$_shared_stop_dir/release" "$ACTIVE_DIR" || return 70
    fi
    if supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" ||
       launcher_is_running "$CHILD_PIDFILE" ||
       { [ -n "$_shared_stop_old_monitor_pid" ] &&
         common_process_matches "$_shared_stop_old_monitor_pid" "$SUPERVISOR_LOOP"; }; then
        common_error "native common Stop: process survived IPFW commit"
        return 70
    fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 70
    firewall_shared_runtime verify "$ACTIVE_DIR" - || return 70
    if [ "$_shared_stop_observer" = 1 ]; then
        shared_apply_retire_stopped_original_service || return 70
    fi
    if [ "$_shared_stop_cleanup" = 1 ]; then
        _shared_stop_cleanup_receipt=$(preflight_shared_apply_journal \
            common-bound-auto-stop-cleanup-finish "$_shared_stop_id") || return 70
        [ "$_shared_stop_cleanup_receipt" = native-common-stop-cleanup=finish ] || return 70
    fi
    if [ "$_shared_stop_inert" = 1 ]; then
        [ "$(preflight_shared_apply_journal common-bound-inert-stop \
            "$_shared_stop_id" "$_shared_stop_page")" = bound-inert-stop=stopped ] || return 70
    fi
    # Additive fixed diagnostic only after the entire original Stop verified.
    [ -z "$_shared_stop_continuation" ] || printf '%s\n' "$_shared_stop_continuation"
    case "$_shared_stop_resume" in
        1) printf '%s\n' native-common-stop-resumed=qualified ;;
        2) printf '%s\n' native-common-stop-finalization=qualified ;;
        3) printf '%s\n' native-common-stop-cleanup-resumed=qualified ;;
    esac
    [ -z "$_shared_stop_force_result" ] || printf '%s\n' "$_shared_stop_force_result"
    printf "native-common-stopped=%s\n" "$_shared_stop_id"
}
# Private joined retirement/handoff; not registered as a public command.
# Fresh intent is written by the original caller only after detached seal.
# A resume never rewrites intent or repeats a completed retirement.
shared_apply_running_auto_retire_service()
{
    [ "$#" -eq 2 ] || return 64
    case "$1:$2" in *[!a-f0-9:]*|:*|*:) return 69 ;; esac
    [ "${#1}" -eq 32 ] && [ "${#2}" -eq 32 ] && [ "$1" != "$2" ] || return 69
    _running_retire_candidate="$1"
    _running_retire_previous="$2"
    _running_retire_receipt=$(shared_apply_stop_service "committed $_running_retire_previous strategies" \
        "pending-auto:$_running_retire_candidate") || return $?
    [ "$_running_retire_receipt" = "pending-auto-retired=$_running_retire_previous" ] || return 70
    _running_retire_handoff=$(preflight_shared_apply_journal common-pending-auto-stop-handoff \
        "$_running_retire_candidate" "$_running_retire_previous") || return 70
    [ "$_running_retire_handoff" = pending-auto-stop=prepared ] || return 70
    printf 'running-auto-prepared=%s\n' "$_running_retire_candidate"
}
# Reapply the saved COMMON candidate after reboot, without changing Config.
# Every boot must prove the same completed journal, release and native saved
# model. The original apply_runtime code owns dvtws2, supervisor and IPFW.
# Only exact cold-kernel ENOPROTOOPT is eligible; no rules are removed.
shared_apply_ipfw_kernel_absent_service()
{
    _kldstat_bin="${SHARED_APPLY_KLDSTAT_BIN:-/sbin/kldstat}"
    _ipfw_bin="${SHARED_APPLY_IPFW_BIN:-/sbin/ipfw}"
    [ -x "$_kldstat_bin" ] && [ -x "$_ipfw_bin" ] || return 1
    "$_kldstat_bin" -q -m ipfw >/dev/null 2>&1
    _ipfw_absence_rc=$?
    [ "$_ipfw_absence_rc" -eq 1 ] || return 1
    "$_kldstat_bin" -q -m ipdivert >/dev/null 2>&1
    _ipdivert_absence_rc=$?
    [ "$_ipdivert_absence_rc" -eq 1 ] || return 1
    _absent_message=$(LC_ALL=C "$_ipfw_bin" -q list 2>&1)
    _absent_rc=$?
    [ "$_absent_rc" = 71 ] || return 1
    case "$_absent_message" in
        *"Protocol not available"*) return 0 ;;
        *) return 1 ;;
    esac
}

# Cold Auto-detect boot's saved-unchanged Apply emits exactly two native
# receipts: one PHP Config result (unchanged) and one terminal Apply ID.
# Reject extra lines, malformed JSON and mismatched IDs under original FD9.
shared_apply_boot_receipt_verified_service()
{
    [ "$#" -eq 2 ] || return 64
    _shared_boot_receipt_text="$1"
    _shared_boot_receipt_id="$2"
    case "$_shared_boot_receipt_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_shared_boot_receipt_id}" -eq 32 ] || return 69
    _shared_boot_receipt_lines=$(printf '%s\n' "$_shared_boot_receipt_text" |
        /usr/bin/wc -l) || return 69
    [ "$_shared_boot_receipt_lines" -eq 2 ] || return 69
    _shared_boot_receipt_header=$(printf '%s\n' "$_shared_boot_receipt_text" |
        /usr/bin/sed -n '1p') || return 69
    _shared_boot_receipt_final=$(printf '%s\n' "$_shared_boot_receipt_text" |
        /usr/bin/sed -n '2p') || return 69
    [ "$_shared_boot_receipt_final" = "applied-id=$_shared_boot_receipt_id" ] ||
        return 69
    _shared_boot_receipt_valid=$(printf '%s\n' "$_shared_boot_receipt_header" |
        shared_apply_json_field '
            if type=="object" and .result=="unchanged" and
               .saved==false and .change_count==0 and
               (.snapshot | type)=="string" and
               (.snapshot | test("^[a-f0-9]{64}$"))
            then "verified" else empty end
        ') || return 69
    [ "$_shared_boot_receipt_valid" = verified ]
}

# Existing Boot calls public Start. The read-only cleanup witness must
# positively identify an interrupted Stop before that Start may delegate
# to the canonical Stop continuation. Unknown evidence leaves the normal
# (still fail-closed) Start admission unchanged.
shared_apply_boot_pending_cleanup_service()
{
    [ "$#" -eq 2 ] || return 64
    [ "$1" = "committed $2 strategies" ] || return 69
    _shared_boot_cleanup_probe=$(preflight_shared_apply_journal \
        common-bound-auto-stop-cleanup-inspect "$2" 2>/dev/null) || return 69
    [ "$_shared_boot_cleanup_probe" = native-common-stop-cleanup=inspect ] || return 70
    _shared_boot_cleanup_result=$(shared_apply_stop_service "$1" resume-cleanup) || return 70
    [ "$_shared_boot_cleanup_result" = "native-common-stopped=$2" ] || return 70
}

shared_apply_boot_service()
{
    case "$#:${2:-}" in 1:|2:start|2:reconfigure) ;; *) return 64 ;; esac
    case "$1" in committed\ *) ;; *) return 69 ;; esac
    _shared_boot_id=$(printf "%s\n" "$1" | cut -d " " -f 2)
    _shared_boot_page=$(printf "%s\n" "$1" | cut -d " " -f 3)
    [ "$1" = "committed $_shared_boot_id $_shared_boot_page" ] || return 69
    case "$_shared_boot_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_shared_boot_id}" -eq 32 ] || return 69
    case "$_shared_boot_page" in voice|strategies) ;; *) return 69 ;; esac
    _shared_boot_inert=0
    _shared_boot_common_admitted=0
    if [ "${2:-}" = reconfigure ]; then
        if preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
            _shared_boot_common_admitted=1
        else
            _shared_boot_saved_state=$(preflight_shared_apply_journal common-bound-inert-saved-state \
                "$_shared_boot_id" "$_shared_boot_page") || return 69
            case "$_shared_boot_saved_state" in
                bound-inert-saved=off-stopped)
                    # Saved OFF plus exact STOPPED: no WAN, no Config save,
                    # no launcher or IPFW mutation. Explicit Start remains refused.
                    [ "$(shared_apply_inspect_service)" = "$1" ] || return 69
                    printf 'native-common-boot=%s\n' "$_shared_boot_id"
                    return 0 ;;
                bound-inert-saved=on-running|bound-inert-saved=on-stopped)
                    set -- "$1" start ;;
                *) return 69 ;;
            esac
        fi
    fi
    if [ "${2:-}" = start ]; then
        if ! preflight_shared_apply_journal common-apply 2>/dev/null; then
            if [ "$_shared_boot_page" = strategies ]; then
                _shared_boot_cleanup_rc=0
                shared_apply_boot_pending_cleanup_service "$1" "$_shared_boot_id" ||
                    _shared_boot_cleanup_rc=$?
                # No positive checkpoint: ordinary Start retains all
                # its original fences. Once admitted, a failed recovery
                # can NEVER fall through to any Start.
                case "$_shared_boot_cleanup_rc" in 0|69) ;; *) return 70 ;; esac
            fi
            _shared_boot_preflight=$(preflight_shared_apply_journal common-bound-start \
                "$_shared_boot_id" "$_shared_boot_page") || return 69
            case "$_shared_boot_preflight" in
                bound-start=running)
                    # A lost terminal receipt can leave a late diagnostic
                    # after a genuine successful inert Start. Clear it only
                    # through the original exact running-owner verifier.
                    if [ "$(preflight_shared_apply_journal common-bound-inert-stop \
                            "$_shared_boot_id" "$_shared_boot_page" 2>/dev/null)" = bound-inert-stop=running ]; then
                        "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
                            runtime-exit-clear "$_shared_boot_id" >/dev/null || return 70
                    fi
                    printf 'native-common-boot=%s\n' "$_shared_boot_id"
                    return 0 ;;
                bound-start=stopped)
                    # Exact stopped inert owner may reuse its sealed runtime;
                    # Auto must instead open a new original learning epoch.
                    if _shared_boot_inert_pre=$(preflight_shared_apply_journal common-bound-inert-stop \
                            "$_shared_boot_id" "$_shared_boot_page" 2>/dev/null); then
                        [ "$_shared_boot_inert_pre" = bound-inert-stop=stopped ] || return 69
                        _shared_boot_inert=1
                    else
                        [ "$_shared_boot_page" = strategies ] || return 69
                        shared_apply_saved_start_public_service "$_shared_boot_id"
                        return $?
                    fi ;;
                *) return 69 ;;
            esac
        fi
    else
        [ "$_shared_boot_common_admitted" = 1 ] ||
            preflight_shared_apply_journal common-apply || return 69
    fi
    shared_apply_bundle_service verify "$_shared_boot_id" || return 69
    _shared_boot_saved=$(shared_apply_native_config saved "$_shared_boot_id" "$_shared_boot_page") || return 69
    _shared_boot_mode=$(printf "%s\n" "$_shared_boot_saved" |
        shared_apply_json_field '.enabled | select(.=="0" or .=="1")') || return 69
    # Even internal committed-owner boot must validate WAN before engine/IPFW.
    if [ "$_shared_boot_mode" = 1 ]; then
        wan_first_service require || return $?
    fi
    _shared_boot_check=$(printf "%s\n" "$_shared_boot_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _shared_boot_dir=$(shared_apply_workspace "$_shared_boot_id") || return 69
    [ -d "$_shared_boot_dir/release" ] &&
    [ ! -L "$_shared_boot_dir/release" ] || return 69
    # Start/reconfigure are idempotent when the sealed common engine is
    # already running. An unconditional activate() otherwise stops dvtws2,
    # swaps its release and rewrites IPFW on every ordinary 'start'.
    # This is an inspection only: an unknown process/kernel or mixed
    # supervisor state is never treated as a healthy previous owner.
    _shared_boot_engine=0
    _shared_boot_monitor=0
    launcher_is_running "$CHILD_PIDFILE" && _shared_boot_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _shared_boot_monitor=1
    [ "$_shared_boot_engine" = "$_shared_boot_monitor" ] || return 69
    if [ "$_shared_boot_engine" = 1 ]; then
        # A stopped inert admission cannot silently become a running no-op.
        [ "$_shared_boot_inert" = 0 ] || return 69
        [ "$_shared_boot_mode" = 1 ] || return 69
        [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
        atomic_verify_tree "$_shared_boot_dir/release" "$ACTIVE_DIR" || return 69
        # Reuse the authoritative non-mutating Apply probe for engine
        # census, mapped native argv and exact installed IPFW ownership.
        apply_runtime_probe "$_shared_boot_dir/release" 1 || return 69
        # Only a VERIFIED new RUNNING owner may retire the original
        # delayed-exit diagnostic; never clear on a failed activation.
        "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
            runtime-exit-clear "$_shared_boot_id" >/dev/null || return 70
        printf "native-common-boot=%s\n" "$_shared_boot_id"
        return 0
    fi
    # A stopped original observer has a historical PID/birth and cannot
    # be launched a second time under its first Apply operation ID.
    # After verifying empty/absent plugin IPFW and zero live engines,
    # finish any interrupted old queue/ACK retirement under the SAME FD9.
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    _shared_boot_prior_observer=0
    if [ -e "$ACTIVE_DIR/auto-detect-generation.json" ] ||
       [ -L "$ACTIVE_DIR/auto-detect-generation.json" ]; then
        _shared_boot_prior_observer=1
        if ! shared_apply_ipfw_kernel_absent_service; then
            firewall_shared_runtime verify "$ACTIVE_DIR" - || return 69
        fi
        _shared_boot_retired=$("$PYTHON_RUNTIME" \
            "$BACKEND_DIR/auto_detect_minute.py" --retired-ready) || _shared_boot_retired=
        if [ "$_shared_boot_retired" != auto-detect-retire=ready ]; then
            shared_apply_retire_stopped_original_service || return 69
        fi
    elif [ -f "$_shared_boot_dir/release/auto-detect-source-map.json" ] &&
         [ ! -e "$_shared_boot_dir/release/auto-detect-generation.json" ]; then
        atomic_verify_tree "$_shared_boot_dir/release" "$ACTIVE_DIR" || return 69
        _shared_boot_prior_observer=1
    fi
    apply_runtime_observer_previous_preflight || return 69
    if [ "$_shared_boot_prior_observer" = 1 ] &&
       [ "$_shared_boot_mode" = 1 ]; then
        # Reuse the EXISTING native Saved-Unchanged candidate and generator.
        # This opens a NEW journal operation and native epoch, with the
        # exact same user Config and only one original shared engine.
        [ -x /usr/local/bin/php ] || return 69
        _shared_boot_stage=$(/usr/local/bin/php \
            "$SCRIPT_DIR/shared_apply_request.php" saved-unchanged) || {
            echo "native-common-boot-guard=saved-candidate" >&2
            return 69
        }
        case "$_shared_boot_stage" in
            prepared-id=*) _shared_boot_new_id="${_shared_boot_stage#prepared-id=}" ;;
            *) echo "native-common-boot-guard=candidate-identity" >&2; return 69 ;;
        esac
        case "$_shared_boot_new_id" in ""|*[!a-f0-9]*) return 69 ;; esac
        [ "${#_shared_boot_new_id}" -eq 32 ] &&
        [ "$_shared_boot_new_id" != "$_shared_boot_id" ] || return 69
        _shared_boot_build=$(shared_apply_prepare_service "$_shared_boot_new_id") || {
            echo "native-common-boot-guard=build-command" >&2
            return 69
        }
        _shared_boot_last=$(printf '%s\n' "$_shared_boot_build" | tail -n 1)
        case "$_shared_boot_last" in
            preflight-rejected=*) echo "native-common-boot-guard=build-preflight" >&2; return 69 ;;
        esac
        # Shared Apply intentionally reports preflight-rejected=... with
        # shell exit 0. A cold Boot must NOT translate that non-activation
        # into success or claim a new engine merely from the exit status.
        _shared_boot_apply=$(
            shared_apply_execute_service "$_shared_boot_new_id" strategies
        ) || {
            echo "native-common-boot-guard=execute" >&2
            return 70
        }
        shared_apply_boot_receipt_verified_service             "$_shared_boot_apply" "$_shared_boot_new_id" || {
            common_error "native common boot: saved-unchanged Config/Apply receipts do not match"
            echo "native-common-boot-guard=receipt" >&2
            return 70
        }
        return 0
    fi
    # After verifying the sealed owner and absence of an engine/monitor,
    # FreeBSD may have no IPFW module loaded after a cold boot. First attest
    # that there are no untracked engines. Only then prepare native firewall
    # prerequisites under original FD9; the normal adapter still verifies
    # exact IPFW ownership before startup. No legacy fallback or reset.
    if shared_apply_ipfw_kernel_absent_service; then
        _apply_engine=0
        apply_runtime_attest_engine_inventory || return 69
        if [ "$_shared_boot_mode" = 0 ]; then
            printf "native-common-boot-stopped=%s\n" "$_shared_boot_id"
            return 0
        fi
        prepare_firewall_prerequisites || return 70
    fi

    if [ "$_shared_boot_inert" = 1 ]; then
        [ "$_shared_boot_mode:$_shared_boot_prior_observer" = 1:0 ] || return 69
        [ "$(preflight_shared_apply_journal common-bound-start \
            "$_shared_boot_id" "$_shared_boot_page")" = bound-start=stopped ] || return 69
    fi
    # A partial failure is never a successful boot.
    apply_runtime_activate "$_shared_boot_dir/release" "$_shared_boot_mode" || {
        echo "native-common-boot-guard=ordinary-activate" >&2
        return 70
    }
    apply_runtime_commit || {
        echo "native-common-boot-guard=ordinary-commit" >&2
        return 70
    }
    # A successful IPFW commit is not a running service receipt. The
    # cold-boot path must meet the same post-COMMIT guarantee as normal
    # Voice/Strategies Apply: the installed profile/traffic.conf/IPSET
    # match the sealed release, the exact process census is correct, and
    # kernel rules are still owned. Check both global ON and OFF.
    _shared_boot_final_engine=0
    _shared_boot_final_monitor=0
    launcher_is_running "$CHILD_PIDFILE" && _shared_boot_final_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _shared_boot_final_monitor=1
    if ! {
        [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] &&
        atomic_verify_tree "$_shared_boot_dir/release" "$ACTIVE_DIR" &&
        apply_runtime_probe "$_shared_boot_dir/release" "$_shared_boot_mode" &&
        [ "$_shared_boot_final_engine" = "$_shared_boot_mode" ] &&
        [ "$_shared_boot_final_monitor" = "$_shared_boot_mode" ]
    }; then
        # Config and committed IPFW have already changed. Do not claim
        # rollback or print a successful boot receipt after uncertain state.
        common_error "native common boot: committed runtime or IPFW not verified"
        return 70
    fi
    if [ "$_shared_boot_inert" = 1 ]; then
        [ "$(preflight_shared_apply_journal common-bound-start \
            "$_shared_boot_id" "$_shared_boot_page")" = bound-start=running ] || return 70
    fi
    if [ "$_shared_boot_mode" = 1 ]; then
        "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
            runtime-exit-clear "$_shared_boot_id" >/dev/null || return 70
    fi
    printf "native-common-boot=%s\n" "$_shared_boot_id"
}
# Seal/attest the exact native XML, plan and all generated release bytes.
# This is one evidence bundle inside the same FD9 operation, NOT a new WAL.
shared_apply_bundle_service()
{
    [ "$#" -eq 2 ] || return 64
    case "$1" in seal|verify) ;; *) return 64 ;; esac
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_seal.py" "$1" "$2"
}
# Original FD9 legacy Apply has no S10 source attestation or bound root
# handoff. A sibling/pending root or second sealed release root must NEVER
# fall through its unbound PREPARED -> ACTIVATING path. This check does not
# open, fix, delete, promote or interpret the proposed manifest. S10b2b must
# add its separate positively attested bound transition before using a root.
shared_apply_unbound_root_preflight_service()
{
    [ "$#" -eq 1 ] || return 64
    [ -d "$1" ] && [ ! -L "$1" ] &&
    [ -d "$1/release" ] && [ ! -L "$1/release" ] || return 69
    for _shared_root_fence in \
        "$1/manifest.json" "$1/.manifest.json.pending" \
        "$1/release/manifest.json" "$1/release/.manifest.json.pending"; do
        # -L also detects a dangling symlink. Nothing can be silently
        # unlinked, overwritten or misclassified as an absent candidate.
        if [ -e "$_shared_root_fence" ] || [ -L "$_shared_root_fence" ]; then
            return 69
        fi
    done
    return 0
}
# S10 narrow positive path. The inherited original FD9 shell has just
# built this exact GUI request and retained its original producer scalars.
# Both qualified inert Found routes delegate to the same original PHP
# FD4/P2 writer and terminal attestation. No legacy fallback on refusal.
shared_apply_execute_bound_stopped_found_service()
{
    [ "$#" -eq 1 ] || return 69
    shared_apply_execute_bound_found_service "$1" 0
}
shared_apply_execute_bound_found_service()
{
    [ "$#" -eq 2 ] &&
    [ "${_shared_run_page:-}" = strategies ] &&
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$1" ] &&
    [ -n "${_shared_run_encoded:-}" ] || return 69
    _bound_id="$1"
    _bound_expected_mode="$2"
    _bound_work=$(shared_apply_workspace "$_bound_id") || return 69
    case "$_bound_expected_mode" in
        0)
            _bound_route=$(preflight_shared_apply_journal common-bound-stopped-execute "$_bound_id") || return 69
            case "$_bound_route" in
                bound-stopped-schema=1|bound-stopped-schema=2) ;;
                *) return 69 ;;
            esac ;;
        stopped-on)
            case "${HOSTLIST_MODE:-}" in all|list) ;; *) return 69 ;; esac
            extra_resources_block_pending_start_service || return 69
            [ "$(preflight_shared_apply_journal common-bound-stopped-found-start "$_bound_id")" = bound-stopped-found-start=qualified ] || return 69
            _bound_expected_mode=1
            _bound_route=bound-stopped-found-start ;;
        1)
            case "${HOSTLIST_MODE:-}" in all|list) ;; *) return 69 ;; esac
            # The detached build gate requires only plan.json/candidate.xml.
            # At this point the bundle is already sealed; recheck the owner.
            preflight_shared_apply_journal common-bound-list-running-stage >/dev/null || return 69
            _bound_route=bound-running-schema=1 ;;
        *) return 69 ;;
    esac
    shared_apply_bundle_service verify "$_bound_id" || return 69
    _bound_native=$(shared_apply_native_config preflight "$_bound_id" strategies) || return 69
    _bound_mode=$(printf '%s\n' "$_bound_native" |
        shared_apply_json_field '.enabled | select(.=="0" or .=="1")') || return 69
    _bound_candidate=$(printf '%s\n' "$_bound_native" |
        shared_apply_json_field '.candidate | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_bound_mode" = "$_bound_expected_mode" ] || return 69
    if [ -f "$_bound_work/release/auto-detect-source-map.json" ]; then
        shared_apply_original_source_gate "$_bound_id" "$_bound_candidate" --sealed ||
            return 69
    else
        shared_apply_original_source_gate "$_bound_id" --sealed || return 69
    fi
    # Pass the SAME producer's original NUL frame; not a second config writer
    # or a synthetic traffic.input. The native PHP worker requires pipe stdin
    # and hands the byte-identical frame to its inherited FD5 child.
    _bound_save=$(
        {
            printf 'S10C2B1_ORIGINAL_INPUT_V1\0'
            printf '%s\0' "${TRAFFIC_ARGS:-}" "${YOUTUBE_DOMAINS:-}" "${USER_DOMAINS:-}" \
                "${TELEGRAM_IPS:-}" "${DISCORD_IPS:-}" "${X_IPS:-}" \
                "${SIP_IPS:-}" "${CUSTOM_IPS:-}" "${EXCLUDE_DOMAINS:-}" \
                "${EXCLUDE_IPSET:-}" "${HOSTLIST_MODE:-}" "${DIVERT_PORT:-}" "${WAN_IF:-}"
        } | {
            case "$_bound_route" in
                bound-stopped-found-start)
                    shared_apply_native_config found-bound-save "$_bound_id" strategies 1 --stopped-predecessor ;;
                bound-stopped-schema=1|bound-running-schema=1)
                    shared_apply_native_config found-bound-save "$_bound_id" strategies "$_bound_mode" ;;
                bound-stopped-schema=2)
                    "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                        bound-retired-save-original "$_bound_id" ;;
                *) return 69 ;;
            esac
        }
    ) || return 70
    printf '%s\n' "$_bound_save" | /usr/local/bin/jq -e \
        --arg expected "$_bound_candidate" \
        'select(.result=="found-config-saved-nonterminal" and
            .snapshot==$expected and .applied==false and
            .commit_authorized==false and .requires_review==false)' \
        >/dev/null || return 70
    # Original Config locked readback, both root pins, exact three P1
    # post-images, physical runtime/IPFW, then original WAL commit.
    case "$_bound_route" in
        bound-stopped-found-start|bound-stopped-schema=1|bound-running-schema=1)
            _bound_terminal=$(shared_apply_native_config found-bound-finish "$_bound_id" strategies) ||
                return 70 ;;
        bound-stopped-schema=2)
            _bound_terminal=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                bound-retired-finish-original "$_bound_id") || return 70 ;;
        *) return 70 ;;
    esac
    printf '%s\n' "$_bound_terminal" | /usr/local/bin/jq -e --arg mode "$_bound_mode" \
        'select(.result=="committed" and .mode==$mode)' >/dev/null || return 70
    _bound_saved=$(shared_apply_native_config saved "$_bound_id" strategies) || return 70
    printf '%s\n' "$_bound_saved" | /usr/local/bin/jq -e \
        --arg expected "$_bound_candidate" --arg mode "$_bound_mode" \
        'select(.result=="committed" and .enabled==$mode and .snapshot==$expected)' \
        >/dev/null || return 70
    if [ "$_bound_mode" = 1 ]; then
        [ "$(preflight_shared_apply_journal common-bound-start "$_bound_id" strategies)" = bound-start=running ] || return 70
        case "$_bound_route" in
            bound-stopped-found-start) printf 'apply-decision=START\n' ;;
            bound-running-schema=1) printf 'apply-decision=RESTART\n' ;;
            *) return 70 ;;
        esac
    fi
    printf 'applied-id=%s\n' "$_bound_id"
}

# Existing STOPPED ordinary owner, mode-only Strategies Apply: preserve the
# original pre-S10 transaction. No WAL alone is not evidence of ownership.
# Never use this route for a clean first enable or an immutable-root owner.
shared_apply_existing_stopped_legacy_auto_service()
{
    [ "${_shared_run_page:-}" = strategies ] &&
    [ -n "${_shared_run_encoded:-}" ] &&
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_apply_id" ] &&
    [ "${HOSTLIST_MODE:-}" = auto ] &&
    [ "$_shared_apply_base" != "$_shared_apply_candidate" ] &&
    [ "$_shared_apply_fields" = hostlist.mode ] &&
    ! shared_apply_has_record_service || return 69
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    for _legacy_marker in voice-plan.json manifest.json .manifest.json.pending auto-detect-source-map.json auto-detect-generation.json; do
        [ ! -e "$ACTIVE_DIR/$_legacy_marker" ] &&
        [ ! -L "$ACTIVE_DIR/$_legacy_marker" ] || return 69
    done
    for _legacy_item in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$ACTIVE_DIR/$_legacy_item" ] &&
        [ ! -L "$ACTIVE_DIR/$_legacy_item" ] || return 69
    done
    _legacy_work_parent=${_shared_apply_root%/*}
    [ -d "$_legacy_work_parent" ] && [ ! -L "$_legacy_work_parent" ] || return 69
    for _legacy_work in "$_legacy_work_parent"/* "$_legacy_work_parent"/.[!.]* "$_legacy_work_parent"/..?*; do
        [ -e "$_legacy_work" ] || [ -L "$_legacy_work" ] || continue
        [ "$_legacy_work" = "$_shared_apply_root" ] || return 69
    done
    for _legacy_pid in "$CHILD_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" "$SUPERVISOR_DAEMON_PIDFILE"; do
        [ -n "$_legacy_pid" ] && [ ! -e "$_legacy_pid" ] &&
        [ ! -L "$_legacy_pid" ] || return 69
    done
    validator_validate_runtime_modes "$ACTIVE_DIR" || return 69
    apply_runtime_observer_retirement_preflight || return 69
    # Original candidate validation, full process census and empty IPFW
    # probes still follow, before PREPARED and any physical mutation.
    return 0
}

# Fixed, bounded same-request diagnostic. Standalone/Voice retain the old
# receipt. This reports a refused read-only guard, never a new authorization.
shared_apply_runtime_preflight_refusal_service()
{
    case "${1:-}" in
        input|candidate-shape|candidate-modes|candidate-observer|candidate-engine|owner-pair|owner-census|owner-legacy|owner-ipfw|stopped-ipfw|first-inert-owner|previous-observer)
            if [ "${_shared_run_page:-}:${_shared_apply_page:-}" = strategies:strategies ] &&
               [ -n "${_shared_run_encoded:-}" ]; then
                printf 'preflight-rejected=runtime-preflight:%s\n' "$1"
                return 0
            fi ;;
    esac
    printf '%s\n' preflight-rejected=runtime-preflight
}

shared_apply_execute_service()
{
    [ "$#" -eq 2 ] || { [ "$#" -eq 3 ] && { [ "$3" = after-retirement ] || [ "$3" = first-retry ]; }; } || return 64
    case "$1" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#1}" -eq 32 ] || return 64
    case "$2" in voice|strategies) ;; *) return 64 ;; esac
    # This is NOT a generalized bound-root activation. The gate admits
    # only one genuine disabled STOPPED Found successor from the same GUI
    # producer; all other traffic still meets the original unbound fence.
    if [ "${3:-}" = first-retry ]; then
        [ "$2" = strategies ] &&
        [ "${_shared_prepare_receipt:-}" = "prepared-id=$1" ] &&
        [ "${_shared_run_page:-}" = strategies ] &&
        preflight_shared_apply_journal common-first-retry-execute "$1" || return 69
    else
        if preflight_shared_apply_journal common-bound-stopped-execute "$1" >/dev/null 2>&1; then
            shared_apply_execute_bound_stopped_found_service "$1"
            return $?
        fi
        preflight_shared_apply_journal common-apply || return 69
    fi
    shared_apply_require_tools || return 69
    _shared_apply_id="$1"
    _shared_apply_page="$2"
    _shared_apply_root=$(shared_apply_workspace "$_shared_apply_id") || return 69
    [ -d "$_shared_apply_root/release" ] &&
    [ -f "$_shared_apply_root/candidate.xml" ] &&
    [ -f "$_shared_apply_root/plan.json" ] || return 69
    # A root proposal is NOT an activation permit. Check before any
    # original journal or Config/P1/kernel mutation (and again at the last
    # PREPARED boundary); original legacy candidates remain unchanged.
    if ! shared_apply_unbound_root_preflight_service "$_shared_apply_root"; then
        printf '%s\n' preflight-rejected=manifest-unbound
        return 0
    fi
    # These gates run before the first durable Apply record and mutate
    # neither Config nor runtime/IPFW. Report their exact bounded stage
    # instead of mislabelling them as uncertain post-activation results.
    if ! shared_apply_bundle_service verify "$_shared_apply_id"; then
        printf '%s\n' preflight-rejected=bundle-verify
        return 0
    fi
    _shared_found_scope=$(shared_apply_json_field '
        if has("found_intent") and has("found_batch") and .page=="strategies"
        then "found"
        elif has("found_intent") or has("found_batch") then "invalid"
        else "ordinary" end' < "$_shared_apply_root/plan.json") || return 69
    case "$_shared_found_scope:$_shared_apply_page" in
        ordinary:*) ;;
        found:strategies)
            if ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                verify-planned "$_shared_apply_id"; then
                printf '%s\n' preflight-rejected=found-source-drift
                return 0
            fi
            ;;
        *) printf '%s\n' preflight-rejected=found-intent; return 0 ;;
    esac
    _shared_apply_preview=$(shared_apply_native_config preflight \
        "$_shared_apply_id" "$_shared_apply_page") || {
        printf '%s\n' preflight-rejected=config-preflight
        return 0
    }
    _shared_apply_mode=$(printf "%s\n" "$_shared_apply_preview" |
        shared_apply_json_field '.enabled | select(.=="0" or .=="1")') || return 69
    _shared_apply_base=$(printf "%s\n" "$_shared_apply_preview" |
        shared_apply_json_field '.base | select(test("^[a-f0-9]{64}$"))') || return 69
    _shared_apply_candidate=$(printf "%s\n" "$_shared_apply_preview" |
        shared_apply_json_field '.candidate | select(test("^[a-f0-9]{64}$"))') || return 69
    _shared_apply_fields=$(printf "%s\n" "$_shared_apply_preview" |
        shared_apply_json_field '.fields | if length==0 then "-" else join(",") end') || return 69
    _shared_apply_enabled="$_shared_apply_mode"
    # The combined original Apply now retains the exact generator scalars.
    # Recheck their parity against the sealed release and freshly read
    # Config candidate BEFORE runtime probing, retirement or journal writes.
    # A standalone legacy build/execute has no same-shell receipt and still
    # follows its existing unbound fence; this check grants no activation.
    if [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_apply_id" ]; then
        if [ -f "$_shared_apply_root/release/auto-detect-source-map.json" ]; then
            shared_apply_original_source_gate "$_shared_apply_id" \
                "$_shared_apply_candidate" --sealed || {
                printf '%s\n' preflight-rejected=seal
                return 0
            }
        else
            shared_apply_original_source_gate "$_shared_apply_id" --sealed || {
                printf '%s\n' preflight-rejected=seal
                return 0
            }
        fi
    fi
    if [ "$_shared_found_scope" = found ] &&
       ! launcher_is_running "$CHILD_PIDFILE" &&
       [ "${3:-}" != after-retirement ]; then
        # An intentional Stop is independent of the saved Enabled checkbox.
        # Start only when the form explicitly switches Enabled on.
        case ",$_shared_apply_fields," in
            *,general.enabled,*) ;;
            *) _shared_apply_mode=0 ;;
        esac
    fi
    _shared_first_auto=0
    _shared_first_inert=0
    # Only the genuine first combined Strategies Apply selects the bound
    # schema1 coordinator. No migration of existing unbound owners.
    if [ "$#" -eq 2 ] &&
       [ "$_shared_found_scope:$_shared_apply_page:${_shared_run_page:-}" = ordinary:strategies:strategies ] &&
       [ -n "${_shared_run_encoded:-}" ] &&
       [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_apply_id" ] &&
       [ "$_shared_apply_base" != "$_shared_apply_candidate" ] &&
       [ "$_shared_apply_fields" != - ] && ! shared_apply_has_record_service; then
        case "${HOSTLIST_MODE:-}" in
            all|list) _shared_first_inert=1 ;;
        esac
    fi
    # Re-read the original source-to-native profile mapping after seal.
    # Each schema has a DIFFERENT independently authenticated verifier.
    # Schema3 can never be accepted by the old schema2 observer verifier.
    # This is before durable Apply preparation or service/IPFW mutation.
    if [ "$_shared_apply_mode" = 1 ] &&
       [ -f "$_shared_apply_root/release/auto-detect-generation.json" ]; then
        _shared_apply_native_schema=$(/usr/local/bin/jq -er \
            '.schema | select(. == 2 or . == 3)' \
            "$_shared_apply_root/release/auto-detect-generation.json") || {
            printf '%s\n' preflight-rejected=observer-generation
            return 0
        }
        case "$_shared_apply_native_schema" in
            2)
                if ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_origin_map.py" verify-active \
                    "$_shared_apply_root" "$_shared_apply_candidate" >/dev/null; then
                    printf '%s\n' preflight-rejected=observer-generation
                    return 0
                fi
                ;;
            3)
                if ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_origin_map.py" verify-learning-active \
                    "$_shared_apply_root" "$_shared_apply_candidate" >/dev/null; then
                    printf '%s\n' preflight-rejected=observer-generation
                    return 0
                fi
                # Only the genuine combined first Strategies Apply can
                # select the bound Auto executor. Never admit a standalone
                # execute, a Found/retired/old owner, or legacy schema3 Start.
                if { [ "$#" -eq 2 ] || [ "${3:-}" = first-retry ]; } &&
                   [ "$_shared_found_scope" = ordinary ] &&
                   [ "$_shared_apply_page" = strategies ] &&
                   [ "${_shared_run_page:-}" = strategies ] &&
                   [ -n "${_shared_run_encoded:-}" ] &&
                   [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_apply_id" ] &&
                   [ "${HOSTLIST_MODE:-}" = auto ] &&
                   [ "$_shared_apply_base" != "$_shared_apply_candidate" ] &&
                   { ! shared_apply_has_record_service || [ "${3:-}" = first-retry ]; }; then
                    case ",$_shared_apply_fields," in
                        *,general.enabled,*) _shared_first_auto=1 ;;
                    esac
                fi
                if [ "$_shared_first_auto" != 1 ]; then
                    # Do not disable a previously supported ordinary Apply or
                    # saved-unchanged Boot of an existing unbound owner merely
                    # because first bound Auto now has a separate executor.
                    # This is still the ORIGINAL unbound path, not a fallback
                    # from failed binding. Both the journal and candidate
                    # root fences have already passed; the old full physical
                    # owner/epoch probes below remain mandatory.
                    if [ "$_shared_found_scope" != ordinary ] ||
                       [ "$_shared_apply_page" != strategies ] ||
                       [ "$#" -ne 2 ] ||
                       { ! preflight_shared_apply_journal common-existing-unbound-auto &&
                         ! shared_apply_existing_stopped_legacy_auto_service; }; then
                        printf '%s\n' preflight-rejected=bound-auto-required
                        return 0
                    fi
                fi
                ;;
            *) printf '%s\n' preflight-rejected=observer-generation; return 0 ;;
        esac
    elif [ "$_shared_apply_mode" = 1 ] &&
         [ -f "$_shared_apply_root/release/auto-detect-source-map.json" ]; then
        # Source says Target Mode=auto, but the one protected schema-2
        # native promotion is missing: never silently activate ordinary
        # args in lieu of the approved Auto-detect observer.
        printf '%s\n' preflight-rejected=observer-generation
        return 0
    fi
    if [ "${3:-}" = first-retry ] && [ "$_shared_first_auto" != 1 ]; then
        printf '%s\n' preflight-rejected=bound-auto-required
        return 0
    fi
    # Reject an active old/legacy owner, partial monitor, foreign IPFW, or
    # invalid candidate BEFORE any durable phase is recorded. This must be
    # purely read-only. The mutating activation repeats the exact probe.
    # A failed transition must not permanently poison the common journal
    # when no kernel or Config change has even been attempted.
    if ! apply_runtime_probe "$_shared_apply_root/release" "$_shared_apply_mode"; then
        shared_apply_runtime_preflight_refusal_service "${_apply_probe_stage:-}"
        return 0
    fi
    if [ "$_shared_first_inert" = 1 ] && [ "$_apply_engine" != 0 ]; then
        shared_apply_runtime_preflight_refusal_service first-inert-owner
        return 0
    fi
    # §5.2: classify STOPPED + Enabled OFF before any durable/mutating
    # phase. Only the combined GUI Apply can emit the typed SAVE_ONLY
    # receipt; standalone execute, Found recovery and explicit Restart
    # retain their existing contract.
    _shared_apply_save_only=0
    if [ "$#" -eq 2 ] &&
       [ "$_shared_found_scope:$_shared_apply_mode:$_shared_apply_enabled:$_apply_engine" = ordinary:0:0:0 ] &&
       [ "${_shared_run_id:-}" = "$_shared_apply_id" ] &&
       [ "${_shared_run_page:-}" = "$_shared_apply_page" ] &&
       [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_apply_id" ]; then
        ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE" || return 69
        _shared_apply_save_only=1
    fi
    # First bound Auto may not retire or signal a predecessor. The original
    # Python quiescent proof repeats the stricter complete cold inventory.
    if [ "$_shared_first_auto" = 1 ] &&
       { [ "$_apply_engine" != 0 ] || { [ "${3:-}" != first-retry ] && shared_apply_has_record_service; }; }; then
        printf '%s\n' preflight-rejected=bound-auto-required
        return 0
    fi
    # A previously RUNNING original observer must finish its old PID-bound
    # source lifetime BEFORE the new prepared/activating journal and runtime
    # tree can own the same physical producer. This is an explicit user
    # Apply, not minute maintenance. Use the ONE existing committed Stop,
    # P2a queue, Config/P1 and ACK, and then re-probe the validated candidate.
    _shared_apply_retired_old=0
    if [ "$_apply_engine" = 1 ] &&
       { [ -e "$ACTIVE_DIR/auto-detect-generation.json" ] ||
         [ -L "$ACTIVE_DIR/auto-detect-generation.json" ]; }; then
        if [ "$_shared_apply_mode" = 1 ]; then
            wan_first_service require || return $?
        fi
        _shared_apply_previous=$(shared_apply_inspect_service) || return 69
        case "$_shared_apply_previous" in committed\ *) ;; *) return 69 ;; esac
        if [ "$_shared_found_scope" = found ] && [ -z "${_shared_run_encoded:-}" ]; then
            printf '%s\n' preflight-rejected=found-intent
            return 0
        fi
        shared_apply_stop_service "$_shared_apply_previous" || return 70
        if [ "$_shared_found_scope" = found ]; then
            # The retired epoch's final ACK can add HOSTLIST entries. Build
            # from the same submitted three-way intent against those bytes.
            shared_apply_run_after_found_retirement "$_shared_apply_previous"
            return $?
        fi
        _shared_apply_retired_old=1
        if ! apply_runtime_probe "$_shared_apply_root/release" "$_shared_apply_mode"; then
            common_error "shared Apply: candidate changed after retiring old original"
            return 70
        fi
    fi
    # A STOPPED old observer is allowed ONLY after the same immutable old
    # epoch proves full ACK, archived original inodes, and empty new paths.
    # The runtime preflight repeats this proof under prepared/activating.
    if ! apply_runtime_observer_previous_preflight; then
        if [ "$_shared_apply_retired_old" = 1 ]; then
            common_error "shared Apply: old generation retired but new candidate unavailable"
            return 70
        fi
        shared_apply_runtime_preflight_refusal_service previous-observer
        return 0
    fi
    # Initial P3 known HOSTLIST ownership is only an EMPTY, root-private
    # component baseline under the SAME original FD9 and native PHP Config
    # lock. Once sealed it is preserved across Apply/Boot and cannot import
    # obsolete zapret-hosts-auto.txt or overwrite manual YouTube/User text.
    if [ "$_shared_apply_page" = strategies ] ||
       { [ "$_shared_apply_mode" = 1 ] &&
         [ -f "$_shared_apply_root/release/auto-detect-generation.json" ]; }; then
        _shared_owned_start=$(/usr/local/bin/php \
            "$SCRIPT_DIR/auto_detect_config_snapshot.php" \
            bootstrap-known "$_shared_apply_base") || {
            printf '%s\n' preflight-rejected=owned-baseline
            return 0
        }
        _shared_owned_state=$(printf '%s\n' "$_shared_owned_start" |
            shared_apply_json_field '.result | select(.=="created" or .=="existing")') || return 69
        case "$_shared_owned_state" in created|existing) ;; *) return 69 ;; esac
    fi
    # External root staging between the first preflight and the durable
    # PREPARED/Found save MUST NOT inherit an unbound legacy activation.
    if ! shared_apply_unbound_root_preflight_service "$_shared_apply_root"; then
        printf '%s\n' preflight-rejected=manifest-unbound
        return 0
    fi
    if [ "${3:-}" = first-retry ]; then
        # The original source-gate child writes PREPARED only after the
        # archived P2a -> Config FD4 proof. Never call generic record here.
        [ "$_shared_first_auto" = 1 ] || return 69
    elif [ "$_shared_found_scope" = found ]; then
        if ! shared_apply_native_config found-save "$_shared_apply_id" \
            strategies "$_shared_apply_mode" >/dev/null; then
            _found_pending=$(shared_apply_pending_found_service) || return 70
            case "$_found_pending" in
                "") printf '%s\n' preflight-rejected=found-source-drift; return 0 ;;
                "$_shared_apply_id") shared_apply_recover_found_service "$_found_pending"; return $? ;;
                *) return 70 ;;
            esac
        fi
    else
        shared_apply_record_service prepared "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 69
    fi
    if [ "$_shared_first_inert" = 1 ]; then
        # Same original PREPARED and FD9 -> bound root -> PHP Config
        # transaction. Never fall into legacy activation on refusal.
        shared_apply_original_source_gate "$_shared_apply_id" \
            "$_shared_apply_candidate" --first-inert-apply
        return $?
    fi
    if [ "$_shared_first_auto" = 1 ]; then
        # The existing original scalar frame is the ONLY source. From the
        # durable PREPARED onward a failure is uncertain: do not retry,
        # report a preflight rejection, or fall into the legacy actuator.
        if ! shared_apply_original_source_gate "$_shared_apply_id" \
            "$_shared_apply_candidate" --first-auto-apply; then
            # Existing execution-status channel, not a second WAL. Only
            # the fixed original source-gate refusal token is retained.
            orchestrator_fail_stage "$STAGE_FILE" 8 8 source-gate "$_shared_original_gate_reason" || :
            common_error "shared Apply: first bound Auto requires review: $_shared_original_gate_reason"
            return 70
        fi
        _shared_first_owner=$(shared_apply_inspect_service) || return 70
        [ "$_shared_first_owner" = "committed $_shared_apply_id $_shared_apply_page" ] || return 70
        printf 'applied-id=%s\n' "$_shared_apply_id"
        return 0
    fi
    if [ "$_shared_apply_save_only" = 1 ]; then
        # The existing transaction still owns every Config/tree/WAL step.
        # Emit a typed receipt ONLY after its terminal commit; internal
        # Config JSON is not part of this bounded public success frame.
        shared_apply_activate_and_commit_service --save-only >/dev/null || return $?
        printf 'apply-decision=SAVE_ONLY\napplied-id=%s\n' "$_shared_apply_id"
        return 0
    fi
    shared_apply_activate_and_commit_service
}
# Ordinary and five-list Apply share the same runtime, IPFW and epoch path.
shared_apply_record_current_service()
{
    if [ "$_shared_found_scope" = found ]; then
        case "$1" in
            activating|activated|config-saved|epoch-finalizing|committed)
                shared_apply_native_config "found-runtime-$1" "$2" strategies >/dev/null
                ;;
            requires-review) return 0 ;; # Keep the original found WAL intact.
            *) return 70 ;;
        esac
    else
        shared_apply_record_service "$@"
    fi
}

shared_apply_activate_and_commit_service()
{
    [ "$#" -eq 0 ] || { [ "$#" -eq 1 ] && [ "$1" = --save-only ] &&
        [ "$_shared_found_scope:$_shared_apply_mode:$_shared_apply_enabled" = ordinary:0:0 ]; } || return 64
    # Last no-mutation fence. If an immutable root appeared AFTER PREPARED
    # (or after a Found-file save), retain the original uncertain journal
    # rather than executing the old unbound launcher. Do not auto-clean it.
    if ! shared_apply_unbound_root_preflight_service "$_shared_apply_root"; then
        common_error "shared Apply: unbound root at PREPARED transition"
        return 70
    fi
    shared_apply_record_current_service activating "$_shared_apply_id" "$_shared_apply_page" \
        "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 69
    if ! APPLY_EXPECT_SAVE_ONLY="${1:+1}" apply_runtime_activate "$_shared_apply_root/release" "$_shared_apply_mode" "$_shared_apply_id" "$_shared_apply_candidate"; then
        # activate() may have restored internally, or may have failed between
        # irreversible observations. Never claim a verified rollback merely
        # because a shell status is zero or APPLY_PHASE was reset.
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        # The verified original launcher failed to confirm readiness.
        # Persist only its fixed reason in THIS FD9 operation; no guessed
        # child exit status, second writer, or raw stderr. Found has its own WAL.
        if [ "${_shared_found_scope:-}" = ordinary ]; then
            case "${APPLY_EARLY_ENGINE_FAILURE:-}" in
                no-live-pid|stability-unverified)
                    "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
                        record-early-start "$_shared_apply_id" \
                        "$APPLY_EARLY_ENGINE_FAILURE" \
                        ${APPLY_EARLY_ENGINE_STDERR_CODE:+"$APPLY_EARLY_ENGINE_STDERR_CODE"} >/dev/null || return 70
                    "$PYTHON_RUNTIME" "$BACKEND_DIR/status_error_original.py" \
                        ordinary-apply-failure "$_shared_apply_id" "$_shared_apply_page" \
                        "$APPLY_EARLY_ENGINE_FAILURE" || return 70
                    ;;
            esac
            # Emit the private marker only after the SAME original FD9
            # journal writer records the qualified post-rollback cause.
            # Never store it in the separate Found WAL.
            if [ "${APPLY_IPFW_ATTACH_FAILURE:-}" = rule-add-rejected ] &&
               [ -z "${APPLY_EARLY_ENGINE_FAILURE:-}" ]; then
                "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
                    record-ipfw-attach "$_shared_apply_id" rule-add-rejected \
                    ${APPLY_IPFW_ATTACH_STDERR_CODE:+"$APPLY_IPFW_ATTACH_STDERR_CODE"} >/dev/null || return 70
                "$PYTHON_RUNTIME" "$BACKEND_DIR/status_error_original.py" \
                    ordinary-apply-failure "$_shared_apply_id" "$_shared_apply_page" rule-add-rejected || return 70
            fi
        fi
        printf '%s\n' 'shared-apply-guard=activate' >&2
        return 70
    fi
    if ! shared_apply_record_current_service activated "$_shared_apply_id" "$_shared_apply_page" \
        "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields"; then
        if [ "$_shared_found_scope" = ordinary ] && apply_runtime_restore; then
            shared_apply_record_current_service restored "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 70
            return 69
        fi
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=activated-journal' >&2
        return 70
    fi
    # Independent proof against a swap between preflight and kernel install.
    # A failed proof is still pre-Config; restore only if fully attested.
    if ! shared_apply_bundle_service verify "$_shared_apply_id"; then
        if [ "$_shared_found_scope" = ordinary ] && apply_runtime_restore; then
            shared_apply_record_current_service restored "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 70
            return 69
        fi
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=activated-bundle' >&2
        return 70
    fi
    # Independent post-activation proof for both Strategies and Voice Apply.
    # Reject dead/replaced engine, changed active tree or unexpected IPFW
    # BEFORE native Config::save. Never claim rollback on ambiguous drift.
    if ! apply_runtime_attest_activated; then
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=activated-probe' >&2
        return 70
    fi
    if [ "$_shared_found_scope" = ordinary ]; then
        # Native Config::save is performed by the SAME existing model writer.
        # Only explicit 69 means no save was attempted; every other nonzero
        # status could be a mid-save crash and MUST preserve runtime/evidence.
        shared_apply_native_config save "$_shared_apply_id" "$_shared_apply_page"
        _shared_apply_save_status=$?
        if [ "$_shared_apply_save_status" -ne 0 ]; then
            if [ "$_shared_apply_save_status" -eq 69 ]; then
                if apply_runtime_restore; then
                    shared_apply_record_current_service restored "$_shared_apply_id" "$_shared_apply_page" \
                        "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 70
                    return 69
                fi
            fi
            shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
            printf '%s\n' 'shared-apply-guard=config-save' >&2
            return 70
        fi
    fi
    # An active observer MUST enter a nonterminal journal phase immediately
    # after Config::save, before IPFW commit or any saved-only recovery path.
    _shared_apply_epoch_required=0
    if [ "$_shared_apply_mode" = 1 ] &&
       [ -f "$_shared_apply_root/release/auto-detect-generation.json" ]; then
        _shared_apply_epoch_required=1
        if ! shared_apply_record_current_service epoch-finalizing "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields"; then
            shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
            printf '%s\n' 'shared-apply-guard=epoch-journal' >&2
            return 70
        fi
    else
        shared_apply_record_current_service config-saved "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 70
    fi
    # Native Config::save releases its own lock. Reacquire/read the saved
    # model before DISCARDING IPFW rollback stages. No Config XML writer is
    # introduced here: the same OPNsense worker handles the readback.
    _shared_apply_saved=$(shared_apply_native_config saved \
        "$_shared_apply_id" "$_shared_apply_page") || {
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=saved-readback' >&2
        return 70
    }
    if ! {
        _shared_apply_saved_result=$(printf "%s\n" "$_shared_apply_saved" | \
            shared_apply_json_field '.result | select(.=="committed")') &&
        _shared_apply_saved_digest=$(printf "%s\n" "$_shared_apply_saved" | \
            shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') &&
        _shared_apply_saved_mode=$(printf "%s\n" "$_shared_apply_saved" | \
            shared_apply_json_field '.enabled | select(.=="0" or .=="1")') &&
        [ "$_shared_apply_saved_result" = committed ] &&
        [ "$_shared_apply_saved_digest" = "$_shared_apply_candidate" ] &&
        [ "$_shared_apply_saved_mode" = "$_shared_apply_enabled" ] &&
        apply_runtime_attest_activated
    }; then
        # A changed native Config, a dead common engine or foreign IPFW
        # AFTER save cannot be undone by merely restoring the old release.
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=saved-probe' >&2
        return 70
    fi
    if ! apply_runtime_commit; then
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=ipfw-commit' >&2
        return 70
    fi
    # COMMIT discarded the reversible IPFW stage. Only now can the final
    # exact installed state (not verify-staged) be inspected. A dead process,
    # changed traffic.conf/IPSET, or modified scoped rules after Config save
    # MUST NOT be reported to the GUI as a successful Apply.
    _shared_apply_final_engine=0
    _shared_apply_final_monitor=0
    launcher_is_running "$CHILD_PIDFILE" && _shared_apply_final_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _shared_apply_final_monitor=1
    if ! {
        shared_apply_bundle_service verify "$_shared_apply_id" &&
        atomic_verify_tree "$_shared_apply_root/release" "$ACTIVE_DIR" &&
        apply_runtime_probe "$_shared_apply_root/release" "$_shared_apply_mode" &&
        [ "$_shared_apply_final_engine" = "$_shared_apply_mode" ] &&
        [ "$_shared_apply_final_monitor" = "$_shared_apply_mode" ] &&
        { [ "${1:-}" != --save-only ] ||
          ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE"; }
    }; then
        # No rollback after IPFW COMMIT / native Config::save: retain the
        # durable transaction and force review instead of false success.
        shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
            "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
        printf '%s\n' 'shared-apply-guard=committed-probe' >&2
        return 70
    fi
    # Do NOT write terminal committed before the original pretraffic epoch
    # is complete. Otherwise failure of PID/birth/FD/debug proof leaves a
    # falsely successful durable owner. The same journal has remained
    # nonterminal since Config::save through IPFW commit/runtime proof.
    if [ "$_shared_apply_epoch_required" = 1 ]; then
        # First native packets may already have been appended. Do not reset
        # original raw/debug or move the starting cursor away from zero.
        # The finalized sealed map alone chooses which existing original
        # FD9 epoch attester to call. A schema3 N-inbox generation must NOT
        # be falsely completed with the schema2 observer PID/debug receipt.
        _shared_epoch_schema=$(/usr/local/bin/jq -er \
            '.schema | select(. == 2 or . == 3)' \
            "$_shared_apply_root/release/auto-detect-generation.json") || {
            shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
            common_error "shared Apply: original epoch schema unavailable"
            printf '%s\n' 'shared-apply-guard=epoch-schema' >&2
            return 70
        }
        case "$_shared_epoch_schema" in
            2)
                _shared_epoch_verb=finish-epoch
                _shared_epoch_expected=original-fd9-running-epoch=attested
                ;;
            3)
                _shared_epoch_verb=finish-learning-epoch
                _shared_epoch_expected=original-fd9-learning-running-epoch=attested
                ;;
            *)
                shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
                    "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
                printf '%s\n' 'shared-apply-guard=epoch-dispatch' >&2
                return 70
                ;;
        esac
        _shared_epoch_complete=$("$PYTHON_RUNTIME" \
            "$BACKEND_DIR/auto_detect_post_drop.py" "$_shared_epoch_verb" "$_shared_apply_id") || {
            shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
            common_error "shared Apply: original epoch completion refused"
            printf '%s\n' 'shared-apply-guard=epoch-attest' >&2
            return 70
        }
        if [ "$_shared_epoch_complete" != "$_shared_epoch_expected" ]; then
            shared_apply_record_current_service requires-review "$_shared_apply_id" "$_shared_apply_page" \
                "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || true
            common_error "shared Apply: original epoch completion unverified"
            printf '%s\n' 'shared-apply-guard=epoch-receipt' >&2
            return 70
        fi
    fi
    # Ordinary no-observer Apply retains its prior route. Only a completed
    # real native observer epoch can become the terminal shared owner.
    shared_apply_record_current_service committed "$_shared_apply_id" "$_shared_apply_page" \
        "$_shared_apply_base" "$_shared_apply_candidate" "$_shared_apply_fields" || return 70
    printf "applied-id=%s\n" "$_shared_apply_id"
}

shared_apply_pending_found_service()
{
    [ -x "$PYTHON_RUNTIME" ] || return 69
    "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" found-pending
}

# Called only by existing Apply/Start under FD9. A proven saved candidate
# continues the same operation; a proven base goes through file rollback.
shared_apply_recover_found_service()
{
    [ "$#" -eq 1 ] || return 64
    _shared_apply_id="$1"
    _shared_apply_page=strategies
    _shared_found_scope=found
    _shared_apply_root=$(shared_apply_workspace "$1") || return 70
    _found_recovery=$(shared_apply_native_config found-recover "$1" strategies) || return 70
    _found_recovery_result=$(printf '%s\n' "$_found_recovery" |
        shared_apply_json_field '.result') || return 70
    case "$_found_recovery_result" in
        restored|original-found-prepared-pristine-restored)
            printf 'apply-restored=%s\n' "$_shared_apply_id"
            return 0
            ;;
        committed)
            # The original bound locked finisher has already checked the
            # exact Config/P1/root/physical evidence. Never invoke legacy.
            _found_committed_mode=$(printf '%s\n' "$_found_recovery" |
                shared_apply_json_field '.mode | select(.=="0" or .=="1")') || return 70
            [ "$(shared_apply_inspect_service)" = "committed $1 strategies" ] || return 70
            if [ "$_found_committed_mode" = 1 ]; then
                [ "$(preflight_shared_apply_journal common-bound-start "$1" strategies)" = bound-start=running ] || return 70
            fi
            printf 'applied-id=%s\n' "$1"
            return 0
            ;;
        found-config-saved) ;;
        *) return 70 ;;
    esac
    _shared_apply_mode=$(printf '%s\n' "$_found_recovery" |
        shared_apply_json_field '.mode | select(.=="0" or .=="1")') || return 70
    _shared_apply_saved=$(shared_apply_native_config saved "$1" strategies) || return 70
    _shared_apply_candidate=$(printf '%s\n' "$_shared_apply_saved" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 70
    _shared_apply_enabled=$(printf '%s\n' "$_shared_apply_saved" |
        shared_apply_json_field '.enabled | select(.=="0" or .=="1")') || return 70
    if [ "$_shared_apply_mode" = 1 ]; then
        [ "$_shared_apply_enabled" = 1 ] && wan_first_service require || return 70
    fi
    _shared_apply_base=
    _shared_apply_fields=-
    shared_apply_activate_and_commit_service
}

shared_apply_run_after_found_retirement()
{
    [ "$#" -eq 1 ] || return 64
    _found_old_owner="$1"
    # Rebuild in this same FD9 shell as the subsequent execute. The
    # after-retirement build still has its original scoped mode override.
    if _shared_found_rebuild_running=1 shared_apply_build_service \
        "$_shared_run_encoded" >/dev/null; then
        _found_new_receipt="${_shared_build_receipt:-}"
    else
        _found_new_receipt=
    fi
    case "$_found_new_receipt" in
        prepared-id=*)
            _found_new_result=$(shared_apply_execute_service "${_found_new_receipt#prepared-id=}" \
                strategies after-retirement) || return 70
            case "$(printf '%s\n' "$_found_new_result" | tail -n 1)" in
                preflight-rejected=*|apply-restored=*) ;;
                *) printf '%s\n' "$_found_new_result"; return 0 ;;
            esac
            ;;
        *) _found_new_result=preflight-rejected=found-source-drift ;;
    esac
    # The proven original was RUNNING before the explicit Apply. If the
    # new attempt never switched it, use the original Boot to resume it.
    shared_apply_boot_service "$_found_old_owner" >/dev/null || return 70
    printf '%s\n' "$_found_new_result"
}
# LC-06 WAN-only Config mode of the ORIGINAL FD9, not a second owner.
# A committed native journal requires the full runtime transaction. With
# no journal, only a fully stopped, independently clean owner may save WAN.
shared_apply_wan_save_service()
{
    [ "$#" -eq 1 ] && [ -n "$1" ] || return 64
    _wan_encoded="$1"
    [ -x /usr/local/bin/php ] && [ -r "${SCRIPT_DIR}/shared_apply_wan.php" ] || return 69
    _wan_probe=$(/usr/local/bin/php "${SCRIPT_DIR}/shared_apply_wan.php" probe "$_wan_encoded") || {
        printf '%s\n' preflight-rejected=wan-candidate
        return 0
    }
    [ "$_wan_probe" = wan-eligible=1 ] || return 69
    preflight_shared_apply_journal common-apply || return 69
    extra_resources_block_pending_start_service || {
        printf '%s\n' preflight-rejected=wan-lifecycle
        return 0
    }
    # Never stale a sealed shared owner. RUNNING/previously committed paths
    # retain the original fully atomic Config/runtime/IPFW Apply/rollback.
    if shared_apply_has_record_service; then
        shared_apply_run_service strategies "$_wan_encoded"
        return $?
    fi
    # STOPPED is an expected nonzero result. Retain it even when a source-
    # mounted test (or another CLI invoker) has inherited shell errexit.
    _wan_status_rc=0
    _wan_status=$(orchestrator_native_status \
        "$CHILD_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" \
        "$RULE_BASE" "$RULE_MAX" "$ACTIVE_DIR" 2>/dev/null) || _wan_status_rc=$?
    case "$_wan_status_rc" in
        0)
            shared_apply_run_service strategies "$_wan_encoded"
            return $?
            ;;
        1) ;;
        *)
            printf '%s\n' preflight-rejected=wan-runtime-owner
            return 0
            ;;
    esac
    for _wan_pidfile in "$CHILD_PIDFILE" \
                        "$SUPERVISOR_MONITOR_PIDFILE" \
                        "$SUPERVISOR_DAEMON_PIDFILE"; do
        if [ -e "$_wan_pidfile" ] || [ -L "$_wan_pidfile" ]; then
            printf '%s\n' preflight-rejected=wan-runtime-owner
            return 0
        fi
    done
    _apply_engine=0
    if ! apply_runtime_attest_engine_inventory; then
        printf '%s\n' preflight-rejected=wan-runtime-owner
        return 0
    fi
    _wan_ps=$("${COMMON_PS_BIN:-/bin/ps}" ax -o pid= -o command=) || return 69
    _wan_orphan_supervisor=$(printf '%s\n' "$_wan_ps" |
        awk -v expected="$SUPERVISOR_LOOP" '
            $1 ~ /^[0-9]+$/ &&
            ($2 == expected || (($2 == "/bin/sh" || $2 == "sh") && $3 == expected)) {
                print $1
            }') || return 69
    [ -z "$_wan_orphan_supervisor" ] || {
        printf '%s\n' preflight-rejected=wan-runtime-owner
        return 0
    }
    # Both ipfw/ipdivert absent is the ONLY no-ipfw-list exception. For an
    # already loaded kernel, both must exist; reject any Zapret/Lab rule in
    # reserved 19000..19131, without changing any foreign rule.
    if ! shared_apply_ipfw_kernel_absent_service; then
        _wan_kldstat="${SHARED_APPLY_KLDSTAT_BIN:-/sbin/kldstat}"
        _wan_ipfw="${SHARED_APPLY_IPFW_BIN:-/sbin/ipfw}"
        if [ ! -x "$_wan_kldstat" ] || [ ! -x "$_wan_ipfw" ] ||
           ! "$_wan_kldstat" -q -m ipfw >/dev/null 2>&1 ||
           ! "$_wan_kldstat" -q -m ipdivert >/dev/null 2>&1; then
            printf '%s\n' preflight-rejected=wan-kernel
            return 0
        fi
        _wan_rules=$("$_wan_ipfw" -q list 2>/dev/null) || {
            printf '%s\n' preflight-rejected=wan-kernel
            return 0
        }
        if ! printf '%s\n' "$_wan_rules" | awk '
            $1 ~ /^[0-9]+$/ && $1 >= 19000 && $1 <= 19131 { blocked=1 }
            END { exit (blocked ? 1 : 0) }'; then
            printf '%s\n' preflight-rejected=wan-kernel
            return 0
        fi
    fi
    # Reuse SharedConfigCommit::persist() from the existing native PHP worker.
    # It revalidates the generation + one field under the standard Config lock.
    # Native 69 is a known model refusal; 70 or an invalid receipt requires
    # review. Never discard that distinction through inherited shell errexit.
    _wan_rc=0
    _wan_receipt=$(/usr/local/bin/php "${SCRIPT_DIR}/shared_apply_wan.php" commit "$_wan_encoded") || _wan_rc=$?
    case "$_wan_rc" in
        0)
            case "$_wan_receipt" in wan-saved=*) ;; *) return 70 ;; esac
            _wan_hash="${_wan_receipt#wan-saved=}"
            [ "${#_wan_hash}" -eq 64 ] &&
            ! printf '%s\n' "$_wan_hash" | grep -q '[^a-f0-9]' || return 70
            printf '%s\n' "$_wan_receipt"
            ;;
        69) printf '%s\n' preflight-rejected=wan-model ;;
        *) return 70 ;;
    esac
}

# A periodic RESTART is an explicit saved preference, not a 60-second
# Auto-detect maintenance operation. The parent already holds original FD9;
# do not reacquire it and do not start a stopped appliance from a cron tick.
shared_apply_auto_restart_tick_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in hourly|daily|weekly|monthly) ;; *) return 64 ;; esac
    _auto_restart_due="$1"
    # Config is always the authority, never a cron argument or environment.
    # An absent/stopped common owner means no involuntary engine startup.
    _auto_restart_owner=$(ordinary_service_owner_service terminal) || return 69
    case "$_auto_restart_owner" in
        committed\ *) ;;
        legacy)
            printf '%s\n' auto-restart=inactive
            return 0
            ;;
        *) return 69 ;;
    esac
    [ -x /usr/local/bin/php ] || return 69
    _auto_restart_preference=$(/usr/local/bin/php \
        "$SCRIPT_DIR/shared_apply_config.php" auto-restart) || return 69
    case "$_auto_restart_preference" in
        0:*|1:off)
            printf '%s\n' auto-restart=disabled
            return 0
            ;;
        1:hourly|1:daily|1:weekly|1:monthly) ;;
        *) return 69 ;;
    esac
    [ "$_auto_restart_preference" = "1:$_auto_restart_due" ] || {
        printf '%s\n' auto-restart=not-due
        return 0
    }
    # The existing status observer proves BOTH current native dvtws2 and
    # original monitor/kernel ownership. Stopped must never turn into ON.
    # Native status observer validates its internal ready:0/stopped:2
    # JSON process result and returns an ordinary shell exit 0 for BOTH
    # qualified states. Never infer stopped directly from the inner code 2.
    _auto_restart_status=$(shared_apply_status_observe_service) || return 69
    case "$_auto_restart_status" in
        ready) ;;
        stopped)
            printf '%s\n' auto-restart=stopped
            return 0
            ;;
        *) return 69 ;;
    esac
    extra_resources_block_pending_start_service || return 69
    # WAN-first BEFORE the scheduled stop: never tear down a working
    # service only to discover that its selected WAN cannot be started.
    wan_first_service require || return $?
    # Schedule and operator share the ordinary Restart dispatcher. This
    # caller never supplies force or re-enters the public CLI.
    case "$_auto_restart_owner" in
        committed\ *\ strategies|committed\ *\ voice)
            shared_apply_restart_service "$_auto_restart_owner" || return 70
            ;;
        *) return 69 ;;
    esac
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
    printf '%s\n' auto-restart=completed
}

# One indivisible FD9 entrypoint for the EXISTING Voice and Strategies
# Apply buttons: stage → installed native template → full release →
# seal → native Config/runtime/IPFW transaction, all under the same lock.
# Both operations still revalidate native Config and bundle content.
shared_apply_no_change_service()
{
    [ "$#" -eq 2 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#1}" -eq 32 ] || return 64
    case "$2" in strategies|voice) ;; *) return 64 ;; esac
    # Only the combined GUI Apply calls this before any PREPARED record.
    # rc=3 selects the existing Apply for other scopes, never a retry.
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$1" ] || return 69
    shared_apply_has_record_service || return 3
    preflight_shared_apply_journal common-apply >/dev/null 2>&1 || return 3
    _nc_owner=$(ordinary_service_owner_service terminal) || return 69
    case "$_nc_owner" in legacy) return 3 ;; committed\ *) ;; *) return 69 ;; esac
    _nc_id=$(printf '%s\n' "$_nc_owner" | cut -d ' ' -f 2)
    _nc_page=$(printf '%s\n' "$_nc_owner" | cut -d ' ' -f 3)
    case "$_nc_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_nc_id}" -eq 32 ] && [ "$_nc_id" != "$1" ] || return 69
    case "$_nc_page" in strategies|voice) ;; *) return 69 ;; esac
    [ "$_nc_owner" = "committed $_nc_id $_nc_page" ] || return 69
    _nc_new=$(shared_apply_workspace "$1") || return 69
    _nc_old=$(shared_apply_workspace "$_nc_id") || return 69
    shared_apply_unbound_root_preflight_service "$_nc_new" || return 69
    shared_apply_bundle_service verify "$1" || return 69
    [ "$(shared_apply_json_field '.page' < "$_nc_new/plan.json")" = "$2" ] || return 69
    _nc_scope=$(shared_apply_json_field '
        if has("found_intent") or has("found_batch") or .changed_fields != []
        then "other" else "unchanged" end' < "$_nc_new/plan.json") || return 69
    case "$_nc_scope" in other) return 3 ;; unchanged) ;; *) return 69 ;; esac
    # Native OptionField may be a selected-option dictionary. Use the same
    # original generator scalar that is verified against the sealed release.
    case "${HOSTLIST_MODE:-}" in all|list) ;; *) return 3 ;; esac
    _nc_preview=$(shared_apply_native_config preflight "$1" "$2") || return 69
    _nc_digest=$(printf '%s\n' "$_nc_preview" | shared_apply_json_field '
        select(.result=="prepared" and .changes==0 and .fields==[] and
               .base==.candidate and .snapshot==.candidate and
               (.enabled=="0" or .enabled=="1")) |
        .candidate | select(test("^[a-f0-9]{64}$"))') || return 69
    _nc_enabled=$(printf '%s\n' "$_nc_preview" | shared_apply_json_field '.enabled') || return 69
    # TZ6v5 5.2: OFF must select STOP/SAVE_ONLY, never NO_CHANGE.
    [ "$_nc_enabled" = 1 ] || return 3
    shared_apply_original_source_gate "$1" --sealed || return 69
    shared_apply_bundle_service verify "$_nc_id" || return 69
    _nc_saved=$(shared_apply_native_config saved "$_nc_id" "$_nc_page") || return 69
    _nc_saved_digest=$(printf '%s\n' "$_nc_saved" | shared_apply_json_field '
        select(.result=="committed" and (.enabled=="0" or .enabled=="1")) |
        .snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_nc_digest" = "$_nc_saved_digest" ] || return 69
    # A byte-different detached release may contain real list changes even
    # when Config fields are unchanged. Keep the existing Apply decision.
    atomic_verify_tree "$_nc_old/release" "$_nc_new/release" || return 3
    _nc_state=$(shared_apply_status_observe_service) || return 69
    # STOPPED + Enabled ON selects START in the existing Apply executor.
    case "$_nc_state" in ready) ;; stopped) return 3 ;; *) return 69 ;; esac
    atomic_verify_tree "$_nc_old/release" "$ACTIVE_DIR" || return 69
    [ "$(shared_apply_inspect_service)" = "$_nc_owner" ] || return 69
    [ "$(shared_apply_native_config saved "$_nc_id" "$_nc_page")" = "$_nc_saved" ] || return 69
    [ "$(shared_apply_status_observe_service)" = "$_nc_state" ] || return 69
    # Retain the original committed ID. No Config save, WAL replacement,
    # active tree mutation, engine signal or IPFW change.
    printf 'apply-decision=NO_CHANGE\napplied-id=%s\n' "$_nc_id"
}

# Diagnostics only, fixed labels, no arguments/paths/Config or new durable
# operation state. Never change the existing refusal status if syslog fails.
shared_apply_voice_trace_service()
{
    [ "$#" -eq 1 ] || return 0
    case "$1" in
        stage-refused|stage-recheck-refused|php-stage-refused|detached-gate-refused|prepare-refused|build-refused|source-refused|source-receipt-refused) ;;
        *) return 0 ;;
    esac
    /usr/bin/logger -p daemon.err -t zapret2-s13-voice "S13_VOICE_APPLY_TRACE=$1" 2>/dev/null || true
}

shared_apply_run_service()
{
    [ "$#" -eq 2 ] || return 64
    case "$1" in voice|strategies) ;; *) return 64 ;; esac
    _shared_run_page="$1"
    _shared_run_encoded="$2"
    [ -n "$_shared_run_encoded" ] || return 64
    if shared_apply_has_record_service; then
        _found_pending=$(shared_apply_pending_found_service) || return 69
        if [ -n "$_found_pending" ]; then
            # Resolve the interrupted operation first. This click must not
            # dispatch a second candidate after an uncertain earlier Apply.
            # One original FD9 recovery dispatcher chooses the branch under
            # native Config lock and inherited P2a when required. Failure
            # is not permission to invoke another physical route.
            shared_apply_recover_found_service "$_found_pending" >/dev/null || return 70
            printf 'apply-recovered=%s\n' "$_found_pending"
            return 0
        fi
        _shared_existing_pending=$(shared_apply_inspect_service --running-auto-recovery) || return 69
        case "$_shared_existing_pending" in
            running-auto-retiring\ *|running-auto-prepared\ *|running-auto-restore-required\ *|running-auto-recovery-unbound-prepared\ *|running-auto-recovery-bound-prepared\ *|running-auto-recovery-restored\ *|running-auto-recovery-activating\ *|running-auto-recovery-activated\ *|running-auto-recovery-epoch-finalizing\ *|running-auto-linked-activating\ *|running-auto-linked-activated\ *|running-auto-linked-epoch-finalizing\ *)
                # Reconcile the original obligation only. Do not execute
                # a second candidate or report the new Apply as successful.
                _shared_existing_id=$(printf '%s\n' "$_shared_existing_pending" | cut -d ' ' -f 2)
                shared_apply_running_auto_resume_service "$_shared_existing_pending" >/dev/null || return 70
                printf 'apply-recovered=%s\n' "$_shared_existing_id"
                return 0 ;;
            running-activating\ *|running-activated\ *|running-config-saved\ *|linked-learning-activating\ *|linked-learning-activated\ *|linked-learning-epoch-finalizing\ *)
                _shared_existing_id=$(printf '%s\n' "$_shared_existing_pending" | cut -d ' ' -f 2)
                shared_apply_recover_running_service "$_shared_existing_pending" >/dev/null || return 70
                printf 'apply-recovered=%s\n' "$_shared_existing_id"
                return 0 ;;
        esac
    fi
    _shared_run_retry=
    _shared_run_bound_no_change=
    _shared_run_bound_list=
    _shared_run_bound_stopped=
    _shared_run_bound_gui=
    if [ "$_shared_run_page" = strategies ] && shared_apply_has_record_service &&
       [ "$(shared_apply_inspect_service)" = restored ]; then
        _shared_retry_old=$("$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" first-retry-context) || return 69
        case "$_shared_retry_old" in
            none) ;;
            ""|*[!a-f0-9]*) return 69 ;;
            *)
                [ "${#_shared_retry_old}" -eq 32 ] || return 69
                _shared_retry_receipt=$("$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" archive-first-restored "$_shared_retry_old") || return 70
                [ "$_shared_retry_receipt" = "first-restored-archived=$_shared_retry_old" ] || return 70
                _shared_run_retry=first-retry
                ;;
        esac
    fi
    if [ "$_shared_run_retry" = first-retry ]; then
        preflight_shared_apply_journal common-first-retry-stage || return 69
    else
        if preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
            :
        elif [ "$_shared_run_page" = strategies ] &&
             preflight_shared_apply_journal common-bound-list-stopped-stage >/dev/null 2>&1; then
            _shared_run_bound_stopped=bound-list-stopped
        elif preflight_shared_apply_journal common-bound-stopped-stage >/dev/null 2>&1; then
            if [ "$_shared_run_page" = strategies ]; then
                _shared_run_bound_gui=bound-stopped-gui
            fi
        elif [ "$_shared_run_page" = strategies ] &&
             preflight_shared_apply_journal common-bound-no-change-stage >/dev/null 2>&1; then
            _shared_run_bound_no_change=bound-no-change
        elif [ "$_shared_run_page" = strategies ] &&
             preflight_shared_apply_journal common-bound-list-running-stage >/dev/null 2>&1; then
            _shared_run_bound_list=bound-list
        elif preflight_shared_apply_journal common-bound-voice-running-stage "$_shared_run_page" >/dev/null; then
            _shared_run_bound_list="bound-voice:$_shared_run_page"
        else
            [ "$_shared_run_page" != voice ] || shared_apply_voice_trace_service stage-refused
            return 69
        fi
    fi
    # Do not put the original producer in a command-substitution subshell:
    # its loaded scalars are the same-source input for the final FD9 gate.
    # The build helper returns its bounded receipt separately from stdout.
    shared_apply_build_service "$_shared_run_encoded" ${_shared_run_retry:+first-retry} ${_shared_run_bound_no_change:+bound-no-change} ${_shared_run_bound_list:+"$_shared_run_bound_list"} ${_shared_run_bound_stopped:+bound-list-stopped} ${_shared_run_bound_gui:+bound-stopped-gui} >/dev/null || {
        _shared_voice_build_rc=$?
        case "$_shared_run_bound_list" in bound-voice:*) shared_apply_voice_trace_service build-refused ;; esac
        return "$_shared_voice_build_rc"
    }
    _shared_run_receipt="${_shared_build_receipt:-}"
    case "$_shared_run_receipt" in
        preflight-rejected=root-gate|preflight-rejected=bootstrap|preflight-rejected=model|preflight-rejected=decode|preflight-rejected=candidate|preflight-rejected=wan-required|preflight-rejected=candidate-plan|preflight-rejected=candidate-validation|preflight-rejected=candidate-xml|preflight-rejected=candidate-size|preflight-rejected=workspace|preflight-rejected=render|preflight-rejected=runtime-build|preflight-rejected=seal|preflight-rejected=found-intent|preflight-rejected=found-intent-config-changed|preflight-rejected=found-intent-upload-*|preflight-rejected=found-batch|preflight-rejected=found-youtube-line-*|preflight-rejected=found-user-line-*|preflight-rejected=found-auto-line-*)
            # Nothing reached shared_apply_execute_service: no Config save,
            # runtime handoff, IPFW mutation or durable operation was started.
            printf '%s\n' "$_shared_run_receipt"
            return 0
            ;;
        retired-enable-id=*)
            [ "$_shared_run_bound_gui" = bound-stopped-gui ] && [ "$_shared_run_page" = strategies ] || return 69
            _shared_retired_id=${_shared_run_receipt#retired-enable-id=}
            case "$_shared_retired_id" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_shared_retired_id}" -eq 32 ] &&
                [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_retired_id" ] || return 69
            extra_resources_block_pending_start_service || return 69
            wan_first_service require || return $?
            shared_apply_original_source_gate "$_shared_retired_id" --bound-retired-enable-apply
            return $?
            ;;
        retired-disable-id=*)
            [ "$_shared_run_bound_gui" = bound-stopped-gui ] && [ "$_shared_run_page" = strategies ] || return 69
            _shared_retired_id=${_shared_run_receipt#retired-disable-id=}
            case "$_shared_retired_id" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_shared_retired_id}" -eq 32 ] &&
                [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_retired_id" ] || return 69
            shared_apply_original_source_gate "$_shared_retired_id" --bound-retired-disable-apply
            return $?
            ;;
        running-changed-auto-id=*)
            [ "$_shared_run_bound_no_change" = bound-no-change ] && [ "$_shared_run_page" = strategies ] || return 69
            shared_apply_running_changed_auto_service "${_shared_run_receipt#running-changed-auto-id=}" "$_shared_run_encoded"
            return $? ;;
        changed-auto-id=*)
            [ "$_shared_run_bound_gui" = bound-stopped-gui ] && [ "$_shared_run_page" = strategies ] || return 69
            shared_apply_changed_auto_service "${_shared_run_receipt#changed-auto-id=}"
            return $? ;;
        saved-start-id=*)
            # A detached exact saved ON Auto candidate is not an ordinary
            # Apply transaction. Use that very candidate in the original
            # linked saved Start, under this same FD9, without restaging.
            [ "$_shared_run_bound_gui" = bound-stopped-gui ] || return 69
            _shared_auto_start_id=${_shared_run_receipt#saved-start-id=}
            case "$_shared_auto_start_id" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_shared_auto_start_id}" -eq 32 ] || return 69
            _shared_auto_start_owner=$(shared_apply_inspect_service) || return 69
            _shared_auto_start_old=$(printf '%s\n' "$_shared_auto_start_owner" | cut -d ' ' -f 2)
            case "$_shared_auto_start_old" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_shared_auto_start_old}" -eq 32 ] &&
                [ "$_shared_auto_start_owner" = "committed $_shared_auto_start_old strategies" ] &&
                [ "$_shared_auto_start_old" != "$_shared_auto_start_id" ] || return 69
            extra_resources_block_pending_start_service || return 69
            wan_first_service require || return $?
            _shared_auto_start_rc=0
            _shared_auto_start_reply=$(shared_apply_saved_start_public_service \
                "$_shared_auto_start_old" "$_shared_auto_start_id") || _shared_auto_start_rc=$?
            if [ "$_shared_auto_start_rc" -ne 0 ]; then
                case "$_shared_auto_start_rc:$_shared_auto_start_reply" in
                    70:zapret-api-apply-diagnostic-v1=*) printf '%s\n' "$_shared_auto_start_reply" ;;
                esac
                return "$_shared_auto_start_rc"
            fi
            [ "$_shared_auto_start_reply" = "native-common-boot=$_shared_auto_start_id" ] || return 70
            printf 'apply-decision=START\napplied-id=%s\n' "$_shared_auto_start_id"
            return 0
            ;;
        prepared-id=*) ;;
        *) return 69 ;;
    esac
    _shared_run_id="${_shared_run_receipt#prepared-id=}"
    case "$_shared_run_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_shared_run_id}" -eq 32 ] || return 69
    if [ "$_shared_run_bound_stopped" = bound-list-stopped ]; then
        [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_run_id" ] || return 69
        _shared_stopped_work=$(shared_apply_workspace "$_shared_run_id") || return 69
        # A genuine P1 edit uses the matching original STOPPED Found executor;
        # unchanged previews never create a Found write merely to Apply.
        _shared_stopped_found=$(shared_apply_json_field '
            if has("found_intent") and has("found_batch") then
                if any(.found_batch[]; .before != .after) then "write" else "unchanged" end
            elif has("found_intent") or has("found_batch") then "invalid"
            else "unchanged" end' < "$_shared_stopped_work/plan.json") || return 69
        case "$_shared_stopped_found" in
            write)
                _shared_stopped_mode=$(shared_apply_json_field '.candidate.general.enabled | select(.=="0" or .=="1")' < "$_shared_stopped_work/plan.json") || return 69
                case "$_shared_stopped_mode" in
                    0) shared_apply_execute_bound_stopped_found_service "$_shared_run_id" ;;
                    1) shared_apply_execute_bound_found_service "$_shared_run_id" stopped-on ;;
                    *) return 69 ;;
                esac
                return $? ;;
            unchanged) ;;
            *) return 69 ;;
        esac
        shared_apply_original_source_gate "$_shared_run_id" --bound-list-stopped-apply
        return $?
    fi
    if [ "$_shared_run_bound_list" = "bound-voice:$_shared_run_page" ]; then
        [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_run_id" ] || return 69
        shared_apply_original_source_gate "$_shared_run_id" --bound-voice-lineage-apply "$_shared_run_page" || {
            _shared_voice_source_rc=$?
            shared_apply_voice_trace_service source-refused
            return "$_shared_voice_source_rc"
        }
        return 0
    fi
    if [ "$_shared_run_bound_list" = bound-list ]; then
        [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_run_id" ] || return 69
        # A real Found delta needs the joined original Config/P2 writer,
        # not the unchanged-Found managed selector. Never fall through
        # after selecting it; Auto remains a separate qualified transition.
        _shared_running_work=$(shared_apply_workspace "$_shared_run_id") || return 69
        _shared_running_found=$(shared_apply_json_field '
            if has("found_intent") and has("found_batch") then
                if any(.found_batch[]; .before != .after) then "write" else "unchanged" end
            elif has("found_intent") or has("found_batch") then "invalid"
            else "unchanged" end' < "$_shared_running_work/plan.json") || return 69
        case "$_shared_running_found" in
            write)
                shared_apply_execute_bound_found_service "$_shared_run_id" 1
                return $? ;;
            unchanged) ;;
            *) return 69 ;;
        esac
        # The same sealed original input frame selects and invokes S10.
        # No physical executor fallback on any refused or uncertain outcome.
        shared_apply_original_source_gate "$_shared_run_id" --bound-list-apply || return $?
        return 0
    fi
    if [ "$_shared_run_bound_no_change" = bound-no-change ]; then
        # The detached build has no physical authority; do not fall back
        # to an executor on a failed or changed bound candidate.
        [ "${_shared_prepare_receipt:-}" = "prepared-id=$_shared_run_id" ] || return 69
        _shared_nc_receipt=$(preflight_shared_apply_journal common-bound-no-change-sealed "$_shared_run_id") || return 69
        _shared_nc_old="${_shared_nc_receipt#bound-no-change-owner=}"
        [ "$_shared_nc_receipt" = "bound-no-change-owner=$_shared_nc_old" ] || return 69
        case "$_shared_nc_old" in ""|*[!a-f0-9]*) return 69 ;; esac
        [ "${#_shared_nc_old}" -eq 32 ] && [ "$_shared_nc_old" != "$_shared_run_id" ] || return 69
        printf 'apply-decision=NO_CHANGE\napplied-id=%s\n' "$_shared_nc_old"
        return 0
    fi
    # Only ordinary GUI Apply may select NO_CHANGE. Explicit Restart,
    # first retry, Found recovery and standalone execute keep their routes.
    if [ -z "$_shared_run_retry" ]; then
        _shared_no_change_rc=0
        shared_apply_no_change_service "$_shared_run_id" "$_shared_run_page" || _shared_no_change_rc=$?
        case "$_shared_no_change_rc" in
            0) return 0 ;;
            3) ;;
            *) return "$_shared_no_change_rc" ;;
        esac
    fi
    # The root PHP worker verifies plan.page against the requested page
    # BEFORE checking the candidate snapshot, and again before Config::save.
    shared_apply_execute_service "$_shared_run_id" "$_shared_run_page" ${_shared_run_retry:+first-retry}
}
# S11 private pre-Start *preparation*, not a lifecycle command.
# Retain the same original shell source scalars from orchestrator_build_release
# through PREPARED and S10 immutable bind; an independently invoked renderer
# cannot supply this original producer's NUL frame.
# Exact STOPPED changed Auto transaction; no saved-Start fallback, no
# second Config save or physical attempt on a lost receipt.
# RUNNING Auto schedule edit: same saved Config writer and physical
# actuator as STOPPED changed Auto, but a durable retirement obligation
# precedes the fresh immutable P1-preserving successor.
shared_apply_running_changed_auto_service()
{
    [ "$#" -eq 2 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    case "$2" in ""|*[!A-Za-z0-9_-]*) return 69 ;; esac
    [ "${#2}" -le 65536 ] || return 69
    _running_apply_initial="$1"
    _running_apply_encoded="$2"
    _running_apply_new=
    extra_resources_block_pending_start_service || return 69
    wan_first_service require || return $?
    shared_apply_prepare_service "$_running_apply_initial" bound-running-changed-auto >/dev/null || return $?
    case "${_shared_prepare_receipt:-}" in
        "prepared-id=$_running_apply_initial") ;;
        preflight-rejected=render|preflight-rejected=runtime-build|preflight-rejected=seal)
            printf '%s\n' "$_shared_prepare_receipt"
            return 0 ;;
        *) return 69 ;;
    esac
    _running_apply_old="${_shared_running_changed_owner:-}"
    case "$_running_apply_old" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_running_apply_old}" -eq 32 ] &&
        [ "$_running_apply_old" != "$_running_apply_initial" ] || return 69
    # From the first durable intent onward failures are not preflight
    # rejections. Never report success for a recovered failed Apply.
    if [ "$(preflight_shared_apply_journal common-pending-auto-stop-intent \
            "$_running_apply_initial" "$_running_apply_old")" = pending-auto-stop=intent ] &&
       [ "$(shared_apply_running_auto_retire_service "$_running_apply_initial" "$_running_apply_old")" = \
            "running-auto-prepared=$_running_apply_initial" ] &&
       shared_apply_running_auto_rebuild_service "$_running_apply_initial" "$_running_apply_encoded" >/dev/null; then
        _running_apply_new="${_running_rebuild_id:-}"
        case "$_running_apply_new" in ""|*[!a-f0-9]*) return 70 ;; esac
        if [ "${#_running_apply_new}" -eq 32 ] &&
           [ "$_running_apply_new" != "$_running_apply_initial" ] &&
           [ "$_running_apply_new" != "$_running_apply_old" ] &&
           [ "${_shared_prepare_receipt:-}" = "prepared-id=$_running_apply_new" ] &&
           [ "$(preflight_shared_apply_journal common-running-auto-rebuild-record \
                "$_running_apply_initial" "$_running_apply_new")" = running-auto-rebuild-record=prepared ] &&
           shared_apply_original_source_gate "$_running_apply_new" --changed-auto-bind &&
           shared_apply_changed_auto_commit_service "$_running_apply_new" RESTART; then
            return 0
        fi
    fi
    # Read the actual durable state after the joined child returned.
    # Recovery uses the old intent or the fresh transferred ID only.
    _running_apply_pending=$(shared_apply_inspect_service --running-auto-recovery) || return 70
    case "$_running_apply_pending" in
        "running-auto-retiring $_running_apply_initial strategies $_running_apply_old"|"running-auto-prepared $_running_apply_initial strategies"|"running-auto-restore-required $_running_apply_initial strategies")
            shared_apply_running_auto_resume_service "$_running_apply_pending" >/dev/null || return 70 ;;
        "running-auto-prepared ${_running_apply_new:-} strategies"|"running-auto-restore-required ${_running_apply_new:-} strategies"|"running-auto-linked-activating ${_running_apply_new:-} strategies"|"running-auto-linked-activated ${_running_apply_new:-} strategies"|"running-auto-linked-epoch-finalizing ${_running_apply_new:-} strategies")
            shared_apply_running_auto_resume_service "$_running_apply_pending" >/dev/null || return 70 ;;
        # A lost terminal receipt still does not authorize another Apply.
        "committed $_running_apply_old strategies"|"committed ${_running_apply_new:-} strategies") ;;
        *) return 70 ;;
    esac
    return 70
}

# One original PHP stage and renderer, retaining source fields in this
# same shell. The native rebuild gate proves exact original plan/XML.
shared_apply_running_auto_rebuild_service()
{
    [ "$#" -eq 2 ] || return 64
    _running_rebuild_id=
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    case "$2" in ""|*[!A-Za-z0-9_-]*) return 69 ;; esac
    [ "${#2}" -le 65536 ] || return 69
    _running_rebuild_stage=$(/usr/local/bin/php "$SCRIPT_DIR/shared_apply_request.php" stage "$2") || return 69
    case "$_running_rebuild_stage" in
        prepared-id=*) _running_rebuild_id="${_running_rebuild_stage#prepared-id=}" ;;
        *) return 69 ;;
    esac
    case "$_running_rebuild_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_running_rebuild_id}" -eq 32 ] && [ "$_running_rebuild_id" != "$1" ] || return 69
    shared_apply_prepare_service "$_running_rebuild_id" "bound-running-auto-rebuild:$1" >/dev/null || return $?
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_running_rebuild_id" ] || return 69
}

# Same original PHP commit, shared by STOPPED START and RUNNING RESTART.
shared_apply_changed_auto_commit_service()
{
    [ "$#" -eq 2 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    case "$2" in START|RESTART) ;; *) return 69 ;; esac
    _changed_reply=$(shared_apply_native_config changed-auto-apply "$1" strategies) || return 70
    _changed_snapshot=$(printf '%s\n' "$_changed_reply" | shared_apply_json_field '
        select(keys==["applied","change_count","result","saved","snapshot"] and
        .result=="saved" and .saved==true and .applied==false and .change_count==1) |
        .snapshot | select(test("^[a-f0-9]{64}$"))') || return 70
    [ "$(shared_apply_inspect_service)" = "committed $1 strategies" ] &&
    [ "$(shared_apply_native_config saved "$1" strategies)" = "{\"result\":\"committed\",\"snapshot\":\"$_changed_snapshot\",\"enabled\":\"1\"}" ] &&
    [ "$(preflight_shared_apply_journal common-bound-start "$1" strategies)" = bound-start=running ] &&
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
    printf 'apply-decision=%s\napplied-id=%s\n' "$2" "$1"
}

shared_apply_changed_auto_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    _changed_id="$1"
    extra_resources_block_pending_start_service || return 69
    wan_first_service require || return $?
    shared_apply_prepare_service "$_changed_id" bound-changed-auto >/dev/null || return $?
    case "${_shared_prepare_receipt:-}" in
        "prepared-id=$_changed_id") ;;
        preflight-rejected=render|preflight-rejected=runtime-build|preflight-rejected=seal)
            printf '%s\n' "$_shared_prepare_receipt"
            return 0 ;;
        *) return 69 ;;
    esac
    # The original FD9 persists PREPARED and the same original source NUL
    # frame binds the genuine candidate; keep both in this caller.
    if [ "$(preflight_shared_apply_journal common-bound-changed-auto-record "$_changed_id")" = bound-changed-auto-record=prepared ] &&
       shared_apply_original_source_gate "$_changed_id" --changed-auto-bind &&
       shared_apply_changed_auto_commit_service "$_changed_id" START; then
        return 0
    fi
    # Original Config classification decides rollback/commit. Even an
    # exact recovered result never turns a failed public request into PASS.
    _changed_pending=$(shared_apply_inspect_service) || return 70
    case "$_changed_pending" in
        "prepared $_changed_id strategies")
            shared_apply_recover_prepared_service "$_changed_pending" >/dev/null || return 70 ;;
        "linked-learning-activating $_changed_id strategies "*|"linked-learning-activated $_changed_id strategies "*|"linked-learning-epoch-finalizing $_changed_id strategies "*)
            shared_apply_recover_running_service "$_changed_pending" >/dev/null || return 70 ;;
    esac
    return 70
}

shared_apply_saved_start_bind_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#1}" -eq 32 ] || return 64
    _s11_id=$1
    _s11_old=$(shared_apply_inspect_service) || return 69
    case "$_s11_old" in committed\ *\ strategies) ;; *) return 69 ;; esac
    _s11_old_id=$(printf '%s\n' "$_s11_old" | cut -d ' ' -f 2)
    case "$_s11_old_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_s11_old_id}" -eq 32 ] && [ "$_s11_old_id" != "$_s11_id" ] || return 69
    _s11_stopped=$(preflight_shared_apply_journal common-bound-start "$_s11_old_id" strategies) || return 69
    [ "$_s11_stopped" = bound-start=stopped ] || return 69
    wan_first_service require || return $?
    # The original PHP has already placed fresh detached candidate.xml and
    # plan.json. This call must stay in the current shell: no $(...) child.
    shared_apply_prepare_service "$_s11_id" >/dev/null || {
        echo 'S11_SAVED_BIND_REFUSED=build-command' >&2
        return 69
    }
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_s11_id" ] || {
        echo 'S11_SAVED_BIND_REFUSED=build-receipt' >&2
        return 69
    }
    # The saved-Start-specific original prepare path has already verified
    # this completed seal and linked retired owner before exposing its
    # exact in-memory receipt. Do not repeat that expensive read-only gate
    # here: the ORIGINAL PREPARED writer below re-attests the full seal,
    # retired owner, Config and source twice immediately before its WAL CAS.
    [ "${_shared_saved_start_build:-0}" = 1 ] || {
        echo 'S11_SAVED_BIND_REFUSED=sealed-build-scope' >&2
        return 69
    }
    _s11_prepared=$("$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
        native-gate common-bound-saved-start-record "$_s11_id") || {
        echo 'S11_SAVED_BIND_REFUSED=original-wal' >&2
        return 70
    }
    [ "$_s11_prepared" = bound-saved-start-record=prepared ] || {
        echo 'S11_SAVED_BIND_REFUSED=prepared-receipt' >&2
        return 70
    }
    # Original thirteen-source-field frame, native setup-bound engine, S10
    # stage + original atomic manifest writer + same original PREPARED WAL.
    shared_apply_original_source_gate "$_s11_id" --saved-start-bind || {
        echo 'S11_SAVED_BIND_REFUSED=native-s10-source' >&2
        # The original source gate already sanitizes its fixed refusal code.
        # configd workers need not inherit the disposable CI environment.
        printf 'S11_SAVED_BIND_SOURCE_REASON=%s\n' "${_shared_original_gate_reason:-UNCLASSIFIED_PARITY_REFUSAL}" >&2
        return 70
    }
    # Exact original FD9 -> inherited P2a/FD3 -> native Config/FD4.
    # Never acquire P2a while PHP holds Config. The scoped child borrows
    # FD9; both children must join before this original caller returns.
    _s11_locked=$(
        (
            _s11_p2a=/var/db/zapret2-auto-detect/worker.lock
            [ -f "$_s11_p2a" ] && [ ! -L "$_s11_p2a" ] || exit 70
            exec 3<>"$_s11_p2a" || exit 70
            /usr/bin/lockf -s -t 0 3 || exit 70
            shared_apply_native_config saved-start-locked-preflight \
                "$_s11_id" strategies --queue-fd=3
        )
    ) || {
        echo 'S11_SAVED_BIND_REFUSED=original-fd3-fd4' >&2
        return 70
    }
    [ "$_s11_locked" = "{\"result\":\"saved-start-locked-attested\",\"id\":\"$_s11_id\"}" ] || {
        echo 'S11_SAVED_BIND_REFUSED=original-locked-receipt' >&2
        return 70
    }
    printf 'bound-saved-start-bind=%s\n' "$_s11_id"
}
# Public bound Start reuses the already accepted private bind/execute.
# This is orchestration, not a second physical actuator or Config writer.
shared_apply_saved_start_stage_service()
{
    [ "$#" -eq 0 ] && [ -x /usr/local/bin/php ] || return 69
    /usr/local/bin/php "$SCRIPT_DIR/shared_apply_request.php" saved-unchanged
}
# Private original renderer for recovery, not a Start permit. Reuse
# saved-unchanged PHP stage and the same source frame/seal in this shell.
shared_apply_running_auto_recovery_build_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    _running_recovery_failed="$1"
    _running_recovery_stage=$(shared_apply_saved_start_stage_service) || return 69
    case "$_running_recovery_stage" in
        prepared-id=*) _running_recovery_id="${_running_recovery_stage#prepared-id=}" ;;
        *) return 69 ;;
    esac
    case "$_running_recovery_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_running_recovery_id}" -eq 32 ] &&
        [ "$_running_recovery_id" != "$_running_recovery_failed" ] || return 69
    shared_apply_prepare_service "$_running_recovery_id" "bound-running-auto-recovery:$_running_recovery_failed" >/dev/null || return $?
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_running_recovery_id" ] || return 69
    printf 'running-auto-recovery-sealed=%s\n' "$_running_recovery_id"
}

# Private detached recovery renderer only; the actual Remove WAL stays
# tree-restored. No source receipt authorizes a fresh Start by itself.
shared_apply_auto_remove_recovery_build_service()
{
    [ "$#" -eq 1 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
        [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 69
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    _auto_remove_recovery_trial="$1"
    _auto_remove_recovery_stage=$(shared_apply_saved_start_stage_service) || return 69
    case "$_auto_remove_recovery_stage" in
        prepared-id=*) _auto_remove_recovery_id="${_auto_remove_recovery_stage#prepared-id=}" ;;
        *) return 69 ;;
    esac
    case "$_auto_remove_recovery_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_auto_remove_recovery_id}" -eq 32 ] &&
        [ "$_auto_remove_recovery_id" != "$_auto_remove_recovery_trial" ] || return 69
    shared_apply_prepare_service "$_auto_remove_recovery_id" "bound-auto-remove-recovery:$_auto_remove_recovery_trial" >/dev/null || return $?
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_auto_remove_recovery_id" ] || return 69
    printf 'auto-remove-recovery-sealed=%s\n' "$_auto_remove_recovery_id"
}
# Cold Remove detached builder, never a public Start admission.
shared_apply_auto_remove_cold_build_service()
{
    [ "$#" -eq 1 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
        [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 69
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    _auto_remove_cold_prior="$1"
    _auto_remove_cold_stage=$(shared_apply_saved_start_stage_service) || return 69
    case "$_auto_remove_cold_stage" in
        prepared-id=*) _auto_remove_cold_id="${_auto_remove_cold_stage#prepared-id=}" ;;
        *) return 69 ;;
    esac
    case "$_auto_remove_cold_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_auto_remove_cold_id}" -eq 32 ] &&
        [ "$_auto_remove_cold_id" != "$_auto_remove_cold_prior" ] || return 69
    shared_apply_prepare_service "$_auto_remove_cold_id" "bound-auto-remove-cold:$_auto_remove_cold_prior" >/dev/null || return $?
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_auto_remove_cold_id" ] || return 69
    printf 'auto-remove-cold-sealed=%s\n' "$_auto_remove_cold_id"
}
shared_apply_saved_start_join_service()
{
    [ "$#" -eq 1 ] || return 64
    (
        _s11_join_p2a=/var/db/zapret2-auto-detect/worker.lock
        [ -f "$_s11_join_p2a" ] && [ ! -L "$_s11_join_p2a" ] || exit 70
        exec 3<>"$_s11_join_p2a" || exit 70
        /usr/bin/lockf -s -t 0 3 || exit 70
        shared_apply_native_config saved-start-locked-execute "$1" strategies --queue-fd=3
    )
}
# Recover the saved ON/Auto owner after original RUNNING replacement was
# interrupted before activation. One joined Start, no generic rollback,
# Config save or second physical actuator. Original FD9 remains inherited.
shared_apply_running_auto_resume_bind_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#1}" -eq 32 ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/neutral_shared_apply_source_gate.py" "$1" --resume-saved-start-bind >/dev/null
}
shared_apply_running_auto_resume_service()
{
    [ "$#" -eq 1 ] || { [ "$#" -eq 2 ] && [ "$2" = start ]; } || return 64
    _running_resume_context="${2:-}"
    IFS=' ' read -r _running_resume_phase _running_resume_failed _running_resume_page _running_resume_prior <<EOF_AUTO_RECOVERY
$1
EOF_AUTO_RECOVERY
    case "$_running_resume_failed" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_running_resume_failed}" -eq 32 ] &&
        [ "$_running_resume_page" = strategies ] || return 69
    case "$_running_resume_phase" in
        running-auto-retiring)
            case "$_running_resume_prior" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_running_resume_prior}" -eq 32 ] &&
                [ "$_running_resume_prior" != "$_running_resume_failed" ] &&
                [ "$1" = "running-auto-retiring $_running_resume_failed strategies $_running_resume_prior" ] || return 69 ;;
        running-auto-prepared|running-auto-restore-required|running-auto-recovery-unbound-prepared|running-auto-recovery-bound-prepared|running-auto-recovery-restored|running-auto-recovery-activating|running-auto-recovery-activated|running-auto-recovery-epoch-finalizing|running-auto-linked-activating|running-auto-linked-activated|running-auto-linked-epoch-finalizing)
            [ "$1" = "$_running_resume_phase $_running_resume_failed strategies" ] || return 69 ;;
        *) return 69 ;;
    esac
    [ "$(shared_apply_inspect_service --running-auto-recovery)" = "$1" ] || return 69
    case "$_running_resume_phase" in
        running-auto-recovery-activating|running-auto-recovery-activated|running-auto-recovery-epoch-finalizing)
            # Finish only the existing pinned RUNNING successor; never
            # recreate a recovery generation or re-enter physical Start.
            _running_resume_outcome=$(shared_apply_native_config saved-start-locked-reconcile "$_running_resume_failed" strategies) || return 70
            [ "$_running_resume_outcome" = "{\"result\":\"committed\",\"id\":\"$_running_resume_failed\"}" ] &&
                [ "$(shared_apply_inspect_service)" = "committed $_running_resume_failed strategies" ] &&
                [ "$(preflight_shared_apply_journal common-bound-start "$_running_resume_failed" strategies)" = bound-start=running ] &&
                [ "$(shared_apply_status_observe_service)" = ready ] || return 70
            printf 'native-common-boot=%s\n' "$_running_resume_failed"
            return 0 ;;
        running-auto-linked-activating|running-auto-linked-activated|running-auto-linked-epoch-finalizing)
            # Original PHP classifies the saved image under FD3/FD4.
            # Only exact restored-base or committed-candidate receipts
            # select further action; no reactivation of the changed ID.
            _running_resume_outcome=$(shared_apply_native_config changed-auto-recover "$_running_resume_failed" strategies) || return 70
            case "$_running_resume_outcome" in
                "{\"result\":\"committed\",\"id\":\"$_running_resume_failed\"}")
                    [ "$(shared_apply_inspect_service)" = "committed $_running_resume_failed strategies" ] &&
                    [ "$(preflight_shared_apply_journal common-bound-start "$_running_resume_failed" strategies)" = bound-start=running ] &&
                    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
                    printf 'native-common-boot=%s\n' "$_running_resume_failed"
                    return 0 ;;
                "{\"result\":\"restored\",\"id\":\"$_running_resume_failed\"}")
                    [ "$(shared_apply_inspect_service --running-auto-recovery)" = \
                        "running-auto-restore-required $_running_resume_failed strategies" ] || return 70
                    _running_resume_phase=running-auto-restore-required ;;
                *) return 70 ;;
            esac ;;
    esac
    if [ "$_running_resume_phase" = running-auto-retiring ]; then
        # A still-exact RUNNING predecessor can cancel the abandoned
        # intent without any signal or new generation. Select exactly one
        # branch from the native observer; a failed warm cancellation is
        # never permission to fall through to a destructive Stop.
        _running_resume_stop=$(preflight_shared_apply_journal common-pending-auto-stop-classify \
            "$_running_resume_failed" "$_running_resume_prior") || return 70
        case "$_running_resume_stop" in
            pending-auto-stop=warm)
                [ "$(preflight_shared_apply_journal common-running-auto-recovery-cancel "$_running_resume_failed")" = \
                    "running-auto-recovery-cancelled=$_running_resume_prior" ] || return 70
                [ "$(shared_apply_inspect_service)" = "committed $_running_resume_prior strategies" ] || return 70
                [ "$(preflight_shared_apply_journal common-bound-start "$_running_resume_prior" strategies)" = bound-start=running ] || return 70
                [ "$(shared_apply_status_observe_service)" = ready ] || return 70
                printf 'native-common-boot=%s\n' "$_running_resume_prior"
                return 0 ;;
            pending-auto-stop=continuation|pending-auto-stop=finalization|pending-auto-stop=cleanup) ;;
            *) return 70 ;;
        esac
        # The existing pending Stop independently reattests continuation/
        # exited/cleanup. It cannot replay completed signals or retirement.
        [ "$(shared_apply_running_auto_retire_service "$_running_resume_failed" "$_running_resume_prior")" = \
            "running-auto-prepared=$_running_resume_failed" ] || return 70
        _running_resume_phase=running-auto-prepared
        [ "$(shared_apply_inspect_service --running-auto-recovery)" = \
            "running-auto-prepared $_running_resume_failed strategies" ] || return 70
    fi
    if [ "$_running_resume_phase" = running-auto-prepared ]; then
        [ "$(preflight_shared_apply_journal common-running-auto-recovery-abort "$_running_resume_failed")" = \
            running-auto-recovery-abort=restore-required ] || return 70
        _running_resume_phase=running-auto-restore-required
    fi
    if [ "$_running_resume_phase" = running-auto-recovery-restored ]; then
        # A new Start invocation only. Never rearm inside the failed Apply
        # or reconfigure, nor loop on another failed joined Start.
        [ "$_running_resume_context" = start ] || return 70
    fi
    wan_first_service require || return $?
    if [ "$_running_resume_phase" = running-auto-recovery-restored ]; then
        _running_resume_new="$_running_resume_failed"
        [ "$(preflight_shared_apply_journal common-running-auto-recovery-rearm "$_running_resume_new")" = \
            running-auto-recovery-rearm=prepared ] || return 70
    elif [ "$_running_resume_phase" = running-auto-recovery-unbound-prepared ]; then
        # The transferred seal already exists. Bind the SAME ID.
        _running_resume_new="$_running_resume_failed"
        # A cold kernel may not yet have IPFW loaded. Only public Start
        # of this exact unbound recovery may prepare it, AFTER full
        # read-only retired-owner/Config/seal/ACK proof under original FD9.
        # The original bind then repeats the strict loaded-kernel proof.
        if [ "$_running_resume_context" = start ] &&
           shared_apply_ipfw_kernel_absent_service; then
            [ "$(preflight_shared_apply_journal common-running-auto-recovery-cold-preflight "$_running_resume_new")" = \
                running-auto-recovery-cold=qualified ] || return 70
            prepare_firewall_prerequisites || {
                /usr/bin/logger -p daemon.err -t zapret2-s13-boot 'S13_BOOT_REFUSAL=cold-prepare' 2>/dev/null || true
                return 70
            }
        fi
        shared_apply_running_auto_resume_bind_service "$_running_resume_new" || {
            /usr/bin/logger -p daemon.err -t zapret2-s13-boot 'S13_BOOT_REFUSAL=resume-bind' 2>/dev/null || true
            return 70
        }
    elif [ "$_running_resume_phase" = running-auto-recovery-bound-prepared ]; then
        # PREPARED cannot itself authorize a replay. The joined executor
        # reattests both original locks, immutable roots and absence of
        # candidate process/epoch/rename residue before its first launch.
        _running_resume_new="$_running_resume_failed"
    else
        [ "$(shared_apply_inspect_service --running-auto-recovery)" = \
            "running-auto-restore-required $_running_resume_failed strategies" ] || return 70
        # Do not use command substitution here: the original renderer sets
        # the thirteen native source fields in this very shell for S10 bind.
        _running_recovery_id=
        shared_apply_running_auto_recovery_build_service "$_running_resume_failed" >/dev/null || return $?
        _running_resume_new="$_running_recovery_id"
        case "$_running_resume_new" in ""|*[!a-f0-9]*) return 70 ;; esac
        [ "${#_running_resume_new}" -eq 32 ] &&
            [ "$_running_resume_new" != "$_running_resume_failed" ] &&
            [ "${_shared_prepare_receipt:-}" = "prepared-id=$_running_resume_new" ] || return 70
        [ "$(preflight_shared_apply_journal common-running-auto-recovery-record "$_running_resume_failed" "$_running_resume_new")" = \
            running-auto-recovery-record=prepared ] || return 70
        shared_apply_original_source_gate "$_running_resume_new" --saved-start-bind || return 70
    fi
    [ "$(shared_apply_inspect_service --running-auto-recovery)" = \
        "running-auto-recovery-bound-prepared $_running_resume_new strategies" ] || return 70
    _running_resume_reply=$(shared_apply_saved_start_join_service "$_running_resume_new") || return 70
    # The SAME canonical PHP receipt and independent original RUNNING
    # observation used for ordinary saved Start. A restored/uncertain reply
    # never becomes success or permits another actuator in this invocation.
    _running_resume_expected=$(printf '%s' '{"result":"saved-start-committed","id":"'"$_running_resume_new"'","lifecycle_result":{"schema":1,"action":"start","operation_id":"'"$_running_resume_new"'","code":"TERMINAL_RUNNING_CONFIRMED","stage":"before-after-state","exit_status":0,"runtime_before":"STOPPED","runtime_after":"RUNNING","active_generation":"'"$_running_resume_new"'","verification":"verified","stderr_excerpt":null,"log_ref":null}}')
    [ "$_running_resume_reply" = "$_running_resume_expected" ] || return 70
    [ "$(shared_apply_inspect_service)" = "committed $_running_resume_new strategies" ] || return 70
    [ "$(preflight_shared_apply_journal common-bound-start "$_running_resume_new" strategies)" = bound-start=running ] || return 70
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
    printf 'native-common-boot=%s\n' "$_running_resume_new"
}
# S11-C/S14: exact canonical PHP typed outcomes, with current WAL evidence
# for extended diagnostics. No raw stderr or second physical action.
shared_apply_saved_start_failure_code_service()
{
    [ "$#" -eq 2 ] || return 69
    _s11_failure_reply="$1"
    _s11_failure_id="$2"
    case "$_s11_failure_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_s11_failure_id}" -eq 32 ] &&
    [ "${#_s11_failure_reply}" -le 1024 ] || return 69
    for _s11_failure_case in \
        'D16 1 no-live-pid ENGINE_START_NO_LIVE_PID engine-start-no-live-pid' \
        'D16 70 no-live-pid ENGINE_START_NO_LIVE_PID engine-start-no-live-pid' \
        'D16 1 stability-unverified ENGINE_START_STABILITY_UNVERIFIED engine-start-stability-unverified' \
        'D16 70 stability-unverified ENGINE_START_STABILITY_UNVERIFIED engine-start-stability-unverified' \
        'D17 1 rule-add-rejected IPFW_ATTACH_FAILED ipfw-attach-failed'; do
        set -- $_s11_failure_case
        _s11_failure_expected=$(printf '{"result":"saved-start-restored-failure","id":"%s","stage":"%s","activation_exit_status":%s,"cause":"%s","lifecycle_result":{"schema":1,"action":"start","operation_id":"%s","code":"%s","stage":"%s","exit_status":70,"runtime_before":"STOPPED","runtime_after":"STOPPED","active_generation":null,"verification":"verified","stderr_excerpt":null,"log_ref":null}}' \
            "$_s11_failure_id" "$1" "$2" "$3" "$_s11_failure_id" "$4" "$1")
        if [ "$_s11_failure_reply" = "$_s11_failure_expected" ]; then
            printf '%s\n' "$5"
            return 0
        fi
    done
    # Extended PHP receipt: re-read the original WAL under the same FD9.
    # The reader accepts only the exact canonical payload and current event.
    case "$_s11_failure_reply" in
        *'"log_ref":"original-shared-apply-journal:'*)
            printf '%s' "$_s11_failure_reply" | "$PYTHON_RUNTIME" \
                "$BACKEND_DIR/status_error_original.py" verify-saved-start-receipt "$_s11_failure_id"
            return $? ;;
    esac
    return 69
}
shared_apply_saved_start_public_service()
{
    [ "$#" -eq 1 ] || [ "$#" -eq 2 ] || return 64
    _s11_public_old="$1"
    case "$_s11_public_old" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_s11_public_old}" -eq 32 ] || return 69
    [ "$(shared_apply_inspect_service)" = "committed $_s11_public_old strategies" ] || return 69
    _s11_public_pre=$(preflight_shared_apply_journal common-bound-start "$_s11_public_old" strategies) || return 69
    [ "$_s11_public_pre" = bound-start=stopped ] || return 69
    if [ "$#" -eq 2 ]; then
        # The GUI has already staged the original candidate and proved
        # exact unchanged saved Auto. Bind repeats the full original
        # saved-start build gate; no second PHP stage or new writer.
        _s11_public_new="$2"
    else
        _s11_public_stage=$(shared_apply_saved_start_stage_service) || return 69
        case "$_s11_public_stage" in
            prepared-id=*) _s11_public_new=${_s11_public_stage#prepared-id=} ;;
            *) return 69 ;;
        esac
    fi
    case "$_s11_public_new" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_s11_public_new}" -eq 32 ] && [ "$_s11_public_old" != "$_s11_public_new" ] || return 69
    # The existing original prepare/render/source/seal/record path owns
    # this candidate. Do not use shared-apply-run or acquire a second FD9.
    [ "$(shared_apply_inspect_service)" = "committed $_s11_public_old strategies" ] || return 69
    _s11_public_bind=$(shared_apply_saved_start_bind_service "$_s11_public_new") || return $?
    [ "$_s11_public_bind" = "bound-saved-start-bind=$_s11_public_new" ] || return 70
    # Joined PHP retains original Config FD4 while the same native
    # saved-Start executor activates and commits or restores. On any error,
    # preserve the original journal; never invoke a second launch.
    _s11_public_join_rc=0
    _s11_public_reply=$(shared_apply_saved_start_join_service "$_s11_public_new") ||
        _s11_public_join_rc=$?
    if [ "$_s11_public_join_rc" -ne 0 ]; then
        # PHP's original FD4 join may qualify exactly one RESTORED/STOPPED
        # cause. Unknown, pending, malformed or mismatched replies have
        # no public cause and are always rc70.
        if [ "$_s11_public_join_rc" -eq 70 ]; then
            _s11_public_cause=$(shared_apply_saved_start_failure_code_service \
                "$_s11_public_reply" "$_s11_public_new") || return 70
            [ "$(shared_apply_inspect_service)" = "committed $_s11_public_old strategies" ] || return 70
            _s11_public_restored=$(preflight_shared_apply_journal common-bound-start \
                "$_s11_public_old" strategies) || return 70
            [ "$_s11_public_restored" = bound-start=stopped ] || return 70
            [ "$(shared_apply_status_observe_service)" = stopped ] || return 70
            case "${_service_receipt_action:-}" in
                start|restart)
                    printf 'zapret-api-lifecycle-v1:%s:refused:%s\n' \
                        "$_service_receipt_action" "$_s11_public_cause"
                    # Only the already WAL-verified extended receipt can match.
                    case "$_s11_public_reply" in
                        *'"log_ref":"original-shared-apply-journal:'*)
                            printf 'zapret-api-lifecycle-diagnostic-v1=%s\n' "$_s11_public_reply" ;;
                    esac ;;
                *)
                    # Only the detached Strategies Apply caller supplies a
                    # second ID. Boot, Lab, force and CLI keep their output.
                    if [ "$#" -eq 2 ] && [ -z "${_service_receipt_action:-}" ]; then
                        case "$_s11_public_reply" in
                            *'"log_ref":"original-shared-apply-journal:'*)
                                printf '%s' "$_s11_public_reply" | "$PYTHON_RUNTIME" \
                                    "$BACKEND_DIR/status_error_original.py" project-saved-start-apply-receipt "$_s11_public_new" || return 70 ;;
                        esac
                    fi
                    printf 'ERROR: %s\n' "$_s11_public_cause" >&2 ;;
            esac
        fi
        return 70
    fi
    _s11_public_expected=$(printf '%s' '{"result":"saved-start-committed","id":"'"$_s11_public_new"'","lifecycle_result":{"schema":1,"action":"start","operation_id":"'"$_s11_public_new"'","code":"TERMINAL_RUNNING_CONFIRMED","stage":"before-after-state","exit_status":0,"runtime_before":"STOPPED","runtime_after":"RUNNING","active_generation":"'"$_s11_public_new"'","verification":"verified","stderr_excerpt":null,"log_ref":null}}')
    [ "$_s11_public_reply" = "$_s11_public_expected" ] || return 70
    [ "$(shared_apply_inspect_service)" = "committed $_s11_public_new strategies" ] || return 70
    _s11_public_after=$(preflight_shared_apply_journal common-bound-start "$_s11_public_new" strategies) || return 70
    [ "$_s11_public_after" = bound-start=running ] || return 70
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
    printf 'native-common-boot=%s\n' "$_s11_public_new"
}
# S11: explicit force Start may remove only a proven original blocker.
# Healthy RUNNING is idempotent. No pending-force recovery or legacy fallback.
shared_apply_start_force_bound_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in committed\ *\ strategies) ;; *) return 69 ;; esac
    _s11_force_old=$(printf '%s\n' "$1" | cut -d ' ' -f 2)
    case "$_s11_force_old" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_s11_force_old}" -eq 32 ] || return 69
    [ "$1" = "committed $_s11_force_old strategies" ] || return 69
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 69
    _s11_force_pre=$(preflight_shared_apply_journal common-bound-force-start \
        "$_s11_force_old" strategies) || return 69
    case "$_s11_force_pre" in
        bound-force-start=running)
            [ "$(shared_apply_status_observe_service)" = ready ] || return 69
            printf 'native-common-boot=%s\n' "$_s11_force_old"
            return 0 ;;
        bound-force-start=stopped)
            ;;
        bound-force-start=blocked)
            shared_apply_stop_service "$1" operator-force || return $?
            ;;
        *) return 69 ;;
    esac
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 70
    [ "$(shared_apply_status_observe_service)" = stopped ] || return 70
    shared_apply_saved_start_public_service "$_s11_force_old"
}
# Unbound All/List Restart must preserve the old RUNNING preimage, rather
# than making a cold Boot whose rollback can only restore STOPPED.
shared_apply_restart_unchanged_service()
{
    case "$#:${4:-}" in 3:|4:bound-list) ;; *) return 64 ;; esac
    _restart_unchanged_owner="$1"
    _restart_unchanged_release="$2"
    _restart_unchanged_digest="$3"
    case "$_restart_unchanged_digest" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_restart_unchanged_digest}" -eq 64 ] || return 69
    _restart_unchanged_stage=$(shared_apply_saved_start_stage_service) || return 69
    case "$_restart_unchanged_stage" in
        prepared-id=*) _restart_unchanged_id=${_restart_unchanged_stage#prepared-id=} ;;
        *) return 69 ;;
    esac
    case "$_restart_unchanged_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_restart_unchanged_id}" -eq 32 ] || return 69
    case "$_restart_unchanged_owner" in "committed $_restart_unchanged_id "*) return 69 ;; esac
    # Keep the original generator scalars in this FD9 shell. The new
    # operation uses the existing Apply journal and its RUNNING preimage.
    shared_apply_prepare_service "$_restart_unchanged_id" ${4:+"$4"} >/dev/null || return 69
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$_restart_unchanged_id" ] || return 69
    shared_apply_bundle_service verify "$_restart_unchanged_id" || return 69
    _restart_unchanged_work=$(shared_apply_workspace "$_restart_unchanged_id") || return 69
    atomic_verify_tree "$_restart_unchanged_release" "$_restart_unchanged_work/release" || return 69
    _restart_unchanged_preview=$(shared_apply_native_config preflight \
        "$_restart_unchanged_id" strategies) || return 69
    _restart_unchanged_proof=$(printf '%s\n' "$_restart_unchanged_preview" | shared_apply_json_field '
        select(.result=="prepared" and .enabled=="1" and .changes==0 and
               .fields==[] and .base==.candidate and .snapshot==.candidate) | .candidate') || return 69
    [ "$_restart_unchanged_proof" = "$_restart_unchanged_digest" ] || return 69
    [ "$(shared_apply_inspect_service)" = "$_restart_unchanged_owner" ] || return 69
    [ "$(shared_apply_status_observe_service)" = ready ] || return 69
    atomic_verify_tree "$_restart_unchanged_release" "$ACTIVE_DIR" || return 69
    # No preliminary Stop: the original transactional Apply records the
    # previous RUNNING state and owns Stop, activation and rollback. Never
    # try a second executor on a failed or uncertain Apply receipt.
    if [ "${4:-}" = bound-list ]; then
        _restart_unchanged_result=$(shared_apply_original_source_gate "$_restart_unchanged_id" --bound-list-restart) || return 70
        [ "$_restart_unchanged_result" = "$(printf 'apply-decision=RESTART\napplied-id=%s' "$_restart_unchanged_id")" ] || return 70
    else
        _restart_unchanged_result=$(shared_apply_execute_service "$_restart_unchanged_id" strategies) || return 70
        shared_apply_boot_receipt_verified_service "$_restart_unchanged_result" "$_restart_unchanged_id" || return 70
    fi
    [ "$(shared_apply_inspect_service)" = "committed $_restart_unchanged_id strategies" ] || return 70
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
    printf '%s\n' "$_restart_unchanged_result"
}

# One original FD9 Restart policy for operator and scheduler.
shared_apply_restart_service()
{
    case "$#:${2:-}" in 1:|2:operator-force) ;; *) return 64 ;; esac
    case "$1" in committed\ *\ strategies|committed\ *\ voice) ;; *) return 69 ;; esac
    _ordinary_restart_id=$(printf '%s\n' "$1" | cut -d ' ' -f 2)
    _ordinary_restart_page=$(printf '%s\n' "$1" | cut -d ' ' -f 3)
    case "$_ordinary_restart_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_ordinary_restart_id}" -eq 32 ] || return 69
    [ "$1" = "committed $_ordinary_restart_id $_ordinary_restart_page" ] || return 69
    # Bound and explicit force retain the exact original qualified route.
    # Never choose legacy Boot after any failed bound operation.
    if [ "$#" -eq 2 ] || ! preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
        shared_apply_restart_bound_service "$@"
        return $?
    fi
    # Ordinary Restart is not Start. Verify the saved ON intent and exact
    # RUNNING owner before any physical stop, including scheduled callers.
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 69
    [ "$(shared_apply_status_observe_service)" = ready ] || return 69
    _ordinary_restart_saved=$(shared_apply_native_config saved \
        "$_ordinary_restart_id" "$_ordinary_restart_page") || return 69
    [ "$(printf '%s\n' "$_ordinary_restart_saved" | \
        shared_apply_json_field '.enabled | select(.=="1")')" = 1 ] || return 69
    [ "$(printf '%s\n' "$_ordinary_restart_saved" | \
        shared_apply_json_field '.result | select(.=="committed")')" = committed ] || return 69
    wan_first_service require || return $?
    shared_apply_bundle_service verify "$_ordinary_restart_id" || return 69
    _ordinary_restart_work=$(shared_apply_workspace "$_ordinary_restart_id") || return 69
    # Saved getNodes() OptionField values retain the selected-option map
    # when the field was not edited. Accept that same unambiguous model
    # representation, as well as an explicitly submitted scalar; never
    # infer a mode from an unknown, missing or multiply selected option.
    _ordinary_restart_mode=$(shared_apply_json_field '
        .candidate.hostlist.mode |
        if type=="string" then .
        elif type=="object" and length>0 then
            to_entries |
            if all(.[]; (.value|type)=="object" and
                (.value.selected| .==0 or .==1 or .==false or .==true or .=="0" or .=="1")) then
                map(select(.value.selected| .==1 or .==true or .=="1")) |
                select(length==1) | .[0].key
            else empty end
        else empty end |
        select(.=="all" or .=="list" or .=="auto")' \
        < "$_ordinary_restart_work/plan.json") || return 69
    case "$_ordinary_restart_mode" in
        all|list)
            _ordinary_restart_digest=$(printf '%s\n' "$_ordinary_restart_saved" | \
                shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
            shared_apply_restart_unchanged_service "$1" "$_ordinary_restart_work/release" \
                "$_ordinary_restart_digest"
            return $?
            ;;
        auto) ;;
        *) return 69 ;;
    esac
    # Preserve the existing unbound Auto retirement path. The generic
    # non-Auto rollback cannot recreate a retired producer epoch.
    shared_apply_stop_service "$1" || return $?
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 70
    [ "$(shared_apply_status_observe_service)" = stopped ] || return 70
    shared_apply_boot_service "$1" || return $?
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
}

# S12: full operator Restart for the qualified bound Strategies Auto owner.
# The original FD9 dispatcher already owns the lock. Only the accepted
# physical Stop and public saved Start may mutate runtime on this route.
shared_apply_restart_bound_service()
{
    case "$#:${2:-}" in 1:|2:operator-force) ;; *) return 64 ;; esac
    case "$1" in committed\ *\ strategies) ;; *) return 69 ;; esac
    _s12_restart_old=$(printf '%s\n' "$1" | cut -d ' ' -f 2)
    case "$_s12_restart_old" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_s12_restart_old}" -eq 32 ] || return 69
    [ "$1" = "committed $_s12_restart_old strategies" ] || return 69
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 69
    _s12_restart_pre=$(preflight_shared_apply_journal common-bound-start \
        "$_s12_restart_old" strategies) || return 69
    [ "$_s12_restart_pre" = bound-start=running ] || return 69
    [ "$(shared_apply_status_observe_service)" = ready ] || return 69
    # The normal inert Restart uses the same original transactional
    # executor as structural Apply, but proves the exact saved release
    # unchanged. Do NOT stop it first or save Config a second time.
    if [ "$#" -eq 1 ] &&
       _s13_restart_inert=$(preflight_shared_apply_journal common-bound-inert-stop "$_s12_restart_old" strategies 2>/dev/null); then
        [ "$_s13_restart_inert" = bound-inert-stop=running ] || return 69
        preflight_shared_apply_journal common-bound-list-running-stage >/dev/null || return 69
        _s13_restart_saved=$(shared_apply_native_config saved "$_s12_restart_old" strategies) || return 69
        _s13_restart_digest=$(printf '%s\n' "$_s13_restart_saved" | shared_apply_json_field '
            select(keys==["enabled","result","snapshot"] and .result=="committed" and .enabled=="1") |
            .snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
        wan_first_service require || return $?
        shared_apply_bundle_service verify "$_s12_restart_old" || return 69
        _s13_restart_work=$(shared_apply_workspace "$_s12_restart_old") || return 69
        shared_apply_restart_unchanged_service "$1" "$_s13_restart_work/release" "$_s13_restart_digest" bound-list
        return $?
    fi
    # The linked Auto Restart requires its own positive schema2 evidence.
    # No force-inert or automatic fallback on an attempted transaction.
    preflight_shared_apply_journal common-bound-auto-stop "$_s12_restart_old" >/dev/null || return 69
    # Force is an explicit operator choice, never an automatic retry.
    # The same Stop actuator still owns graceful TERM, escalation and cleanup.
    shared_apply_stop_service "$1" "${2:-operator-stop}" || return $?
    [ "$(shared_apply_inspect_service)" = "$1" ] || return 70
    [ "$(shared_apply_status_observe_service)" = stopped ] || return 70
    shared_apply_saved_start_public_service "$_s12_restart_old"
}
# One FD9 operation now stages a submitted native request AND builds its
# entire detached shared runtime. No kernel, Config save, or engine changes.
shared_apply_build_service()
{
    _shared_build_receipt=
    _shared_retired_disable_build=0
    _shared_retired_enable_build=0
    _shared_prepare_receipt=
    [ "$#" -eq 1 ] || { [ "$#" -eq 2 ] && { [ "$2" = first-retry ] || [ "$2" = bound-no-change ] || [ "$2" = bound-list ] || [ "$2" = bound-list-stopped ] || [ "$2" = bound-stopped-gui ] || [ "$2" = bound-voice:voice ] || [ "$2" = bound-voice:strategies ]; }; } || return 64
    case "$1" in
        ""|*[!A-Za-z0-9_-]*) return 64 ;;
    esac
    [ "${#1}" -le 65536 ] || return 64
    if [ "${2:-}" = first-retry ]; then
        preflight_shared_apply_journal common-first-retry-stage || return 69
        _shared_stage_action=stage-first-retry
    elif [ "${2:-}" = bound-no-change ]; then
        preflight_shared_apply_journal common-bound-no-change-stage >/dev/null || return 69
        _shared_stage_action=stage
    elif [ "${2:-}" = bound-list ]; then
        preflight_shared_apply_journal common-bound-list-running-stage >/dev/null || return 69
        _shared_stage_action=stage
    elif [ "${2:-}" = bound-voice:voice ] || [ "${2:-}" = bound-voice:strategies ]; then
        preflight_shared_apply_journal common-bound-voice-running-stage "${2#bound-voice:}" >/dev/null || {
            shared_apply_voice_trace_service stage-recheck-refused
            return 69
        }
        _shared_stage_action=stage
    elif [ "${2:-}" = bound-list-stopped ]; then
        preflight_shared_apply_journal common-bound-list-stopped-stage >/dev/null || return 69
        _shared_stage_action=stage
    elif [ "${2:-}" = bound-stopped-gui ]; then
        preflight_shared_apply_journal common-bound-stopped-stage >/dev/null || return 69
        _shared_stage_action=stage
    else
        preflight_shared_apply_journal common-apply >/dev/null 2>&1 ||
            preflight_shared_apply_journal common-bound-stopped-stage || return 69
        _shared_stage_action=stage
    fi
    [ -x /usr/local/bin/php ] || return 69
    _shared_stage_result=$(/usr/local/bin/php \
        "${SCRIPT_DIR}/shared_apply_request.php" "$_shared_stage_action" "$1") || {
        case "${2:-}" in bound-voice:*) shared_apply_voice_trace_service php-stage-refused ;; esac
        return 69
    }
    case "$_shared_stage_result" in
        prepared-id=*) _shared_stage_id="${_shared_stage_result#prepared-id=}" ;;
        preflight-rejected=root-gate|preflight-rejected=bootstrap|preflight-rejected=model|preflight-rejected=decode|preflight-rejected=candidate|preflight-rejected=wan-required|preflight-rejected=candidate-plan|preflight-rejected=candidate-validation|preflight-rejected=candidate-xml|preflight-rejected=candidate-size|preflight-rejected=workspace|preflight-rejected=found-intent|preflight-rejected=found-intent-config-changed|preflight-rejected=found-intent-upload-*|preflight-rejected=found-batch|preflight-rejected=found-youtube-line-*|preflight-rejected=found-user-line-*|preflight-rejected=found-auto-line-*)
            _shared_build_receipt="$_shared_stage_result"
            printf '%s\n' "$_shared_build_receipt"
            return 0
            ;;
        *) return 69 ;;
    esac
    case "$_shared_stage_id" in
        *[!a-f0-9]*|"") return 69 ;;
    esac
    [ "${#_shared_stage_id}" -eq 32 ] || return 69
    if [ "${2:-}" = bound-no-change ]; then
        # Only exact detached unchanged or the narrow schedule delta.
        # Neither read-only gate grants physical authority.
        if preflight_shared_apply_journal common-bound-no-change-build "$_shared_stage_id" >/dev/null 2>&1; then
            shared_apply_prepare_service "$_shared_stage_id" bound-no-change >/dev/null || return $?
        else
            _shared_running_stage=$(preflight_shared_apply_journal common-running-auto-changed-build "$_shared_stage_id") || return 69
            case "$_shared_running_stage" in running-auto-changed-owner=*) ;; *) return 69 ;; esac
            _shared_build_receipt="running-changed-auto-id=$_shared_stage_id"
            printf '%s\n' "$_shared_build_receipt"
            return 0
        fi
    elif [ "${2:-}" = bound-stopped-gui ]; then
        # Preserve the existing disabled Found admission. Only after a
        # read-only ordinary prepare refusal may the same fresh candidate
        # qualify as exact unchanged saved Auto. No mutation has happened.
        if preflight_shared_apply_journal common-bound-prepare "$_shared_stage_id" >/dev/null 2>&1; then
            shared_apply_prepare_service "$_shared_stage_id" >/dev/null || return $?
        elif _shared_retired_gate=$(preflight_shared_apply_journal common-bound-retired-disable-build "$_shared_stage_id" 2>/dev/null); then
            [ "$_shared_retired_gate" = bound-retired-disable-build=qualified ] || return 69
            _shared_retired_disable_build=1
            shared_apply_prepare_service "$_shared_stage_id" bound-retired-disable >/dev/null || return $?
        elif _shared_retired_gate=$(preflight_shared_apply_journal common-bound-retired-enable-build "$_shared_stage_id" 2>/dev/null); then
            [ "$_shared_retired_gate" = bound-retired-enable-build=qualified ] || return 69
            _shared_retired_enable_build=1
            shared_apply_prepare_service "$_shared_stage_id" bound-retired-enable >/dev/null || return $?
        elif _shared_staged_auto=$(preflight_shared_apply_journal common-bound-saved-start-build "$_shared_stage_id" 2>/dev/null); then
            [ "$_shared_staged_auto" = bound-saved-start-build=qualified ] || return 69
            _shared_build_receipt="saved-start-id=$_shared_stage_id"
            printf '%s\n' "$_shared_build_receipt"
            return 0
        else
            _shared_staged_auto=$(preflight_shared_apply_journal common-bound-changed-auto-build "$_shared_stage_id") || return 69
            [ "$_shared_staged_auto" = bound-changed-auto-build=qualified ] || return 69
            _shared_build_receipt="changed-auto-id=$_shared_stage_id"
            printf '%s\n' "$_shared_build_receipt"
            return 0
        fi
    else
        shared_apply_prepare_service "$_shared_stage_id" ${2:+"$2"} >/dev/null || {
            _shared_voice_prepare_rc=$?
            case "${2:-}" in bound-voice:*) shared_apply_voice_trace_service prepare-refused ;; esac
            return "$_shared_voice_prepare_rc"
        }
    fi
    case "${_shared_prepare_receipt:-}" in
        preflight-rejected=render|preflight-rejected=runtime-build|preflight-rejected=seal)
            _shared_build_receipt="$_shared_prepare_receipt"
            ;;
        "prepared-id=$_shared_stage_id")
            if [ "$_shared_retired_disable_build" = 1 ]; then
                _shared_build_receipt="retired-disable-id=$_shared_stage_id"
            elif [ "$_shared_retired_enable_build" = 1 ]; then
                _shared_build_receipt="retired-enable-id=$_shared_stage_id"
            else
                _shared_build_receipt="$_shared_prepare_receipt"
            fi
            ;;
        *) return 69 ;;
    esac
    printf '%s\n' "$_shared_build_receipt"
}
# Finalize only the public runtime root before sealing this private FD9 bundle.
# The parent shared-work directory, candidate.xml and plan remain root-only.
shared_apply_finalize_release_modes()
{
    [ "$#" -eq 1 ] || return 64
    [ -d "$1" ] && [ ! -L "$1" ] || return 69
    common_set_directory_mode "$1" 0755 || return 69
    validator_validate_runtime_modes "$1" || return 69
}
# S10c2b2: the ONE original FD9 Shared Apply streams the original loaded
# scalars to the read-only S07/S08a/S08b/S08c parity witness. Auto candidate
# digest comes exclusively from the original native PHP preflight.
# Nothing is retained in a second input directory or passed in process argv.
# This does not act on Config, P1, runtime, IPFW or any engine process.
shared_apply_finish_stopped_choice_service()
{
    [ "$#" -eq 2 ] || return 64
    [ "$2" != preflight-rejected=runtime-preflight ] || {
        printf '%s\n' "$2"
        return 0
    }
    _stopped_choice_owner=$(shared_apply_inspect_service) || return 69
    case "$_stopped_choice_owner" in committed\ *\ strategies) ;; *) return 69 ;; esac
    _stopped_choice_id=$(printf '%s\n' "$_stopped_choice_owner" | cut -d ' ' -f 2)
    case "$_stopped_choice_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_stopped_choice_id}" -eq 32 ] &&
        [ "$_stopped_choice_owner" = "committed $_stopped_choice_id strategies" ] || return 69
    if [ "$_stopped_choice_id" = "$1" ]; then
        # Changed Apply is already physically committed by the original
        # transaction. Do not call saved Start, even if the receipt is bad.
        case "$2" in
            "$(printf 'apply-decision=START\napplied-id=%s' "$1")")
                _stopped_expected=on-running ;;
            "$(printf 'apply-decision=SAVE_ONLY\napplied-id=%s' "$1")")
                _stopped_expected=off-stopped ;;
            *) return 70 ;;
        esac
        [ "$(preflight_shared_apply_journal common-bound-inert-saved-state "$1" strategies)" = "bound-inert-saved=$_stopped_expected" ] &&
        [ "$(shared_apply_inspect_service)" = "$_stopped_choice_owner" ] || return 70
        printf '%s\n' "$2"
    elif [ "$2" = "start-required=$_stopped_choice_id" ]; then
        [ "$(preflight_shared_apply_journal common-bound-inert-saved-state "$_stopped_choice_id" strategies)" = bound-inert-saved=on-stopped ] || return 69
        _stopped_choice_boot=$(shared_apply_boot_service "$_stopped_choice_owner" start) || return 70
        [ "$_stopped_choice_boot" = "native-common-boot=$_stopped_choice_id" ] || return 70
        [ "$(shared_apply_inspect_service)" = "$_stopped_choice_owner" ] &&
        [ "$(preflight_shared_apply_journal common-bound-start "$_stopped_choice_id" strategies)" = bound-start=running ] || return 70
        printf 'apply-decision=START\napplied-id=%s\n' "$_stopped_choice_id"
    elif [ "$2" = "$(printf 'apply-decision=SAVE_ONLY\napplied-id=%s' "$_stopped_choice_id")" ]; then
        [ "$(preflight_shared_apply_journal common-bound-inert-saved-state "$_stopped_choice_id" strategies)" = bound-inert-saved=off-stopped ] || return 69
        [ "$(shared_apply_inspect_service)" = "$_stopped_choice_owner" ] || return 69
        printf '%s\n' "$2"
    else
        return 70
    fi
}

shared_apply_original_source_gate()
{
    [ "$#" -ge 1 ] && [ "$#" -le 3 ] &&
    [ -x "${PYTHON_RUNTIME}" ] &&
    [ -r "${BACKEND_DIR}/neutral_shared_apply_source_gate.py" ] || return 69
    _shared_original_gate_reason=UNCLASSIFIED_PARITY_REFUSAL
    _shared_original_gate_output=$(
        {
            printf 'S10C2B1_ORIGINAL_INPUT_V1\0'
        printf '%s\0' \
            "${TRAFFIC_ARGS:-}" \
            "${YOUTUBE_DOMAINS:-}" "${USER_DOMAINS:-}" \
            "${TELEGRAM_IPS:-}" "${DISCORD_IPS:-}" "${X_IPS:-}" \
            "${SIP_IPS:-}" "${CUSTOM_IPS:-}" \
            "${EXCLUDE_DOMAINS:-}" "${EXCLUDE_IPSET:-}" \
            "${HOSTLIST_MODE:-}" "${DIVERT_PORT:-}" "${WAN_IF:-}"
        } | if [ "${2:-}" = --bound-list-apply ] || [ "${2:-}" = --bound-list-restart ] ||
               [ "${2:-}" = --bound-voice-lineage-apply ] ||
               [ "${2:-}" = --bound-list-stopped-apply ] || [ "${2:-}" = --bound-retired-disable-apply ] ||
               [ "${2:-}" = --bound-retired-enable-apply ] ||
               [ "${3:-}" = --first-inert-apply ]; then
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/neutral_shared_apply_source_gate.py" "$@" 2>&1
        else
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/neutral_shared_apply_source_gate.py" "$@" 2>&1 >/dev/null
        fi
    )
    _shared_original_gate_rc=$?
    if [ "$_shared_original_gate_rc" -eq 0 ]; then
        if [ "${2:-}" = --bound-retired-enable-apply ]; then
            case "$_shared_original_gate_output" in
                "$(printf 'apply-decision=START\napplied-id=%s' "$1")"|preflight-rejected=runtime-preflight)
                    printf '%s\n' "$_shared_original_gate_output"; return 0 ;;
                *) return 70 ;;
            esac
        elif [ "${2:-}" = --bound-retired-disable-apply ]; then
            case "$_shared_original_gate_output" in
                "$(printf 'apply-decision=SAVE_ONLY\napplied-id=%s' "$1")"|preflight-rejected=runtime-preflight)
                    printf '%s\n' "$_shared_original_gate_output"; return 0 ;;
                *) return 70 ;;
            esac
        elif [ "${2:-}" = --bound-list-stopped-apply ] ||
           [ "${3:-}" = --first-inert-apply ]; then
            if [ "${3:-}" = --first-inert-apply ]; then
                case "$_shared_original_gate_output" in
                    "$(printf 'apply-decision=START\napplied-id=%s' "$1")"|"$(printf 'apply-decision=SAVE_ONLY\napplied-id=%s' "$1")") ;;
                    *) return 70 ;;
                esac
            fi
            shared_apply_finish_stopped_choice_service "$1" "$_shared_original_gate_output"
            return $?
        elif [ "${2:-}" = --bound-list-restart ]; then
            [ "$_shared_original_gate_output" = "$(printf 'apply-decision=RESTART\napplied-id=%s' "$1")" ] || return 70
            printf '%s\n' "$_shared_original_gate_output"
        elif [ "${2:-}" = --bound-voice-lineage-apply ]; then
            case "$_shared_original_gate_output" in
                "$(printf 'apply-decision=RESTART\napplied-id=%s' "$1")"|preflight-rejected=runtime-preflight)
                    printf '%s\n' "$_shared_original_gate_output"; return 0 ;;
                *) shared_apply_voice_trace_service source-receipt-refused; return 70 ;;
            esac
        elif [ "${2:-}" = --bound-list-apply ]; then
            if [ "$_shared_original_gate_output" = preflight-rejected=runtime-preflight ]; then
                printf '%s\n' "$_shared_original_gate_output"
                return 0
            fi
            _shared_list_receipt_id="${_shared_original_gate_output##*applied-id=}"
            case "$_shared_list_receipt_id" in ""|*[!a-f0-9]*) return 70 ;; esac
            [ "${#_shared_list_receipt_id}" -eq 32 ] || return 70
            if [ "$_shared_original_gate_output" = "$(printf 'apply-decision=RELOAD\napplied-id=%s' "$1")" ] ||
               [ "$_shared_original_gate_output" = "$(printf 'apply-decision=SAVE_ONLY\napplied-id=%s' "$1")" ] ||
               [ "$_shared_original_gate_output" = "$(printf 'apply-decision=RESTART\napplied-id=%s' "$1")" ] ||
               [ "$_shared_original_gate_output" = "$(printf 'apply-decision=STOP\napplied-id=%s' "$1")" ] ||
               { [ "$_shared_list_receipt_id" != "$1" ] &&
                 [ "$_shared_original_gate_output" = "$(printf 'apply-decision=NO_CHANGE\napplied-id=%s' "$_shared_list_receipt_id")" ]; }; then
                printf '%s\n' "$_shared_original_gate_output"
            else
                return 70
            fi
        fi
        return 0
    fi
    if [ "$_shared_original_gate_rc" -eq 70 ] && [ "${3:-}" = --first-inert-apply ]; then
        _first_inert_cause=
        case "$_shared_original_gate_output" in
            ORIGINAL_SOURCE_GATE_REFUSAL=S14_FIRST_INERT_NO_LIVE_PID) _first_inert_cause=no-live-pid ;;
            ORIGINAL_SOURCE_GATE_REFUSAL=S14_FIRST_INERT_STABILITY_UNVERIFIED) _first_inert_cause=stability-unverified ;;
            ORIGINAL_SOURCE_GATE_REFUSAL=S14_FIRST_INERT_IPFW_ATTACH_FAILED) _first_inert_cause=rule-add-rejected ;;
        esac
        if [ -n "$_first_inert_cause" ]; then
            "$PYTHON_RUNTIME" "$BACKEND_DIR/status_error_original.py" \
                ordinary-apply-failure "$1" strategies "$_first_inert_cause" || return 70
            return 70
        fi
    fi
    case "$_shared_original_gate_output" in
        ORIGINAL_SOURCE_GATE_REFUSAL=*)
            _shared_original_gate_reason=${_shared_original_gate_output#ORIGINAL_SOURCE_GATE_REFUSAL=}
            case "$_shared_original_gate_reason" in
                ""|*[!A-Z0-9_]*) _shared_original_gate_reason=UNCLASSIFIED_PARITY_REFUSAL ;;
            esac
            [ "${#_shared_original_gate_reason}" -le 64 ] ||
                _shared_original_gate_reason=UNCLASSIFIED_PARITY_REFUSAL
            ;;
    esac
    if [ "${2:-}" = --bound-list-apply ] || [ "${2:-}" = --bound-list-restart ] ||
       [ "${2:-}" = --bound-voice-lineage-apply ]; then
        printf '%s\n' "S13_RUNNING_APPLY_REFUSAL=$_shared_original_gate_reason" >&2
        if [ "${2:-}" = --bound-voice-lineage-apply ]; then
            # The Python entrypoint emits only its fixed refusal vocabulary.
            /usr/bin/logger -p daemon.err -t zapret2-s13-voice \
                "S13_RUNNING_APPLY_REFUSAL=$_shared_original_gate_reason" 2>/dev/null || true
        fi
    fi
    if [ "${2:-}" = --bound-list-stopped-apply ] || [ "${2:-}" = --bound-retired-disable-apply ] ||
       [ "${2:-}" = --bound-retired-enable-apply ]; then
        # Only the already-filtered finite refusal token reaches stderr.
        # This is not a second journal and cannot authorize recovery.
        printf '%s\n' "S13_STOPPED_APPLY_REFUSAL=$_shared_original_gate_reason" >&2
        # The joined Python/PHP worker has returned. Reconcile only the
        # SAME operation under the still-held FD9, never replay Apply.
        # A recovered old/new owner does not turn a failed request into
        # success. Unknown or partially owned physical images stay fenced.
        _stopped_pending=$(shared_apply_inspect_service) || return 70
        case "$_stopped_pending" in
            "prepared $1 strategies")
                shared_apply_recover_prepared_service "$_stopped_pending" >/dev/null || return 70 ;;
            "stopped-activating $1 strategies "*|"stopped-activated $1 strategies "*|"stopped-config-saved $1 strategies "*)
                shared_apply_recover_running_service "$_stopped_pending" >/dev/null || return 70 ;;
        esac
        return 70
    fi
    return "$_shared_original_gate_rc"
}
# Prepare one complete Voice+Strategies release from the detached OPNsense
# candidate. This is an INTERNAL FD9 operation, not a Config/runtime Apply.
# Caller must have placed its root-owned candidate.xml in the fixed private
# shared-work directory; no arbitrary file paths can reach this command.
shared_apply_prepare_service()
{
    _shared_prepare_receipt=
    [ "$#" -eq 1 ] || [ "$#" -eq 2 ] || return 64
    _shared_auto_remove_recovery=
    _shared_auto_remove_cold=
    _shared_running_auto_recovery=
    _shared_running_auto_rebuild=
    _shared_running_changed_owner=
    case "${2:-}" in
        "") [ "$#" -eq 1 ] || return 64 ;;
        first-retry|bound-no-change|bound-list|bound-voice:voice|bound-voice:strategies|bound-list-stopped|bound-retired-disable|bound-retired-enable|bound-changed-auto|bound-running-changed-auto) ;;
        bound-running-auto-rebuild:*)
            _shared_running_auto_rebuild="${2#bound-running-auto-rebuild:}"
            case "$_shared_running_auto_rebuild" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#_shared_running_auto_rebuild}" -eq 32 ] || return 64 ;;
        bound-auto-remove-cold:*)
            _shared_auto_remove_cold="${2#bound-auto-remove-cold:}"
            case "$_shared_auto_remove_cold" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#_shared_auto_remove_cold}" -eq 32 ] || return 64 ;;
        bound-auto-remove-recovery:*)
            _shared_auto_remove_recovery="${2#bound-auto-remove-recovery:}"
            case "$_shared_auto_remove_recovery" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#_shared_auto_remove_recovery}" -eq 32 ] || return 64 ;;
        bound-running-auto-recovery:*)
            _shared_running_auto_recovery="${2#bound-running-auto-recovery:}"
            case "$_shared_running_auto_recovery" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#_shared_running_auto_recovery}" -eq 32 ] || return 64 ;;
        *) return 64 ;;
    esac
    case "$1" in
        *[!a-f0-9]*|"") return 64 ;;
    esac
    [ "${#1}" -eq 32 ] || return 64
    # The original FD9 has three distinct private build admissions:
    # unbound ordinary, disabled stopped Found, and *saved-unchanged*
    # sealed STOPPED Auto successor. The last is only an inert build; public
    # Start, generic record and runtime activation remain fenced.
    _shared_saved_start_build=0
    if [ -n "$_shared_running_auto_rebuild" ]; then
        [ "$(preflight_shared_apply_journal common-running-auto-rebuild-build \
            "$_shared_running_auto_rebuild" "$1")" = running-auto-rebuild-candidate=qualified ] || return 69
    elif [ "${2:-}" = bound-running-changed-auto ]; then
        _shared_running_build=$(preflight_shared_apply_journal common-running-auto-changed-build "$1") || return 69
        _shared_running_changed_owner="${_shared_running_build#running-auto-changed-owner=}"
        case "$_shared_running_changed_owner" in ""|*[!a-f0-9]*) return 69 ;; esac
        [ "${#_shared_running_changed_owner}" -eq 32 ] || return 69
    elif [ -n "$_shared_auto_remove_cold" ]; then
        [ "$(preflight_shared_apply_journal common-auto-remove-cold-build \
            "$_shared_auto_remove_cold" "$1")" = auto-remove-cold-candidate=qualified ] || return 69
    elif [ -n "$_shared_auto_remove_recovery" ]; then
        [ "$(preflight_shared_apply_journal common-auto-remove-recovery-build \
            "$_shared_auto_remove_recovery" "$1")" = auto-remove-recovery-candidate=qualified ] || return 69
    elif [ -n "$_shared_running_auto_recovery" ]; then
        [ "$(preflight_shared_apply_journal common-running-auto-recovery-build \
            "$_shared_running_auto_recovery" "$1")" = running-auto-recovery-candidate=qualified ] || return 69
    elif [ "${2:-}" = bound-changed-auto ]; then
        preflight_shared_apply_journal common-bound-changed-auto-build "$1" >/dev/null || return 69
    elif [ "${2:-}" = first-retry ]; then
        preflight_shared_apply_journal common-first-retry-prepare "$1" || return 69
    elif [ "${2:-}" = bound-no-change ]; then
        preflight_shared_apply_journal common-bound-no-change-build "$1" >/dev/null || return 69
    elif [ "${2:-}" = bound-list ]; then
        preflight_shared_apply_journal common-bound-list-running-build "$1" >/dev/null || return 69
    elif [ "${2:-}" = bound-voice:voice ] || [ "${2:-}" = bound-voice:strategies ]; then
        preflight_shared_apply_journal common-bound-voice-running-build "$1" "${2#bound-voice:}" >/dev/null || {
            shared_apply_voice_trace_service detached-gate-refused
            return 69
        }
    elif [ "${2:-}" = bound-list-stopped ]; then
        preflight_shared_apply_journal common-bound-list-stopped-build "$1" >/dev/null || return 69
    elif [ "${2:-}" = bound-retired-disable ]; then
        preflight_shared_apply_journal common-bound-retired-disable-build "$1" >/dev/null || return 69
    elif [ "${2:-}" = bound-retired-enable ]; then
        preflight_shared_apply_journal common-bound-retired-enable-build "$1" >/dev/null || return 69
    elif preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
        :
    elif preflight_shared_apply_journal common-bound-prepare "$1" >/dev/null 2>&1; then
        :
    else
        preflight_shared_apply_journal common-bound-saved-start-build "$1" || return 69
        _shared_saved_start_build=1
    fi
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    _shared_work="/var/db/zapret2/shared-work/$1"
    [ -d "$_shared_work" ] && [ ! -L "$_shared_work" ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_render.py" render "$1" || {
        _shared_prepare_receipt=preflight-rejected=render
        printf '%s\n' "$_shared_prepare_receipt"
        return 0
    }
    _shared_template="$_shared_work/templates/usr/local/etc/zapret2/zapret.conf"
    [ -f "$_shared_template" ] && [ ! -L "$_shared_template" ] || return 69
    # A discovered-source candidate MUST use its original P1-rebased
    # after-image for the detached managed runtime. Never snapshot currently
    # live known files a second time and silently lose the user deletion.
    # Unsealed plan is root-private; Python revalidates all three original
    # physical preimages under the existing P2 destination lock.
    _shared_found_build_scope=$(/usr/local/bin/jq -er '
        if has("found_intent") and has("found_batch") then "planned"
        elif has("found_intent") or has("found_batch") then "invalid"
        else "ordinary" end
    ' "$_shared_work/plan.json") || {
        _shared_prepare_receipt=preflight-rejected=runtime-build
        printf '%s\n' "$_shared_prepare_receipt"
        return 0
    }
    _shared_found_build_id=
    case "$_shared_found_build_scope" in
        planned) _shared_found_build_id="$1" ;;
        ordinary) ;;
        *)
            _shared_prepare_receipt=preflight-rejected=runtime-build
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
            ;;
    esac
    orchestrator_build_release \
        "$_shared_template" "$ZAPRET_DIR" "$ACTIVE_DIR" \
        "$_shared_work" "$_shared_work/release" "$STAGE_FILE" \
        shared-candidate "$_shared_work/candidate.xml" "$_shared_found_build_id" || {
        _shared_prepare_receipt=preflight-rejected=runtime-build
        printf '%s\n' "$_shared_prepare_receipt"
        return 0
    }
    # The original FD9 and native PHP candidate must agree BEFORE seal.
    # Explicit native Target Mode AUTO selects the now-qualified per-profile
    # schema3 lifecycle, not a hidden global observer. List/All retain the
    # existing schema2 route for a safe and intentional compatibility boundary.
    # No environment-only CI flag may change user traffic semantics; the
    # schema3 eligibility and source map are independently checked below.
    # Neither path owns an extra process, Config writer, or lifecycle lock.
    if [ -f "$_shared_work/release/auto-detect-source-map.json" ]; then
        _shared_auto_page=$(/usr/local/bin/jq -er \
            '.page | select(.=="voice" or .=="strategies")' \
            "$_shared_work/plan.json") || {
            _shared_prepare_receipt=preflight-rejected=runtime-build
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
        _shared_auto_preflight=$(shared_apply_native_config preflight \
            "$1" "$_shared_auto_page") || {
            _shared_prepare_receipt=preflight-rejected=runtime-build
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
        _shared_auto_mode=$(printf "%s\n" "$_shared_auto_preflight" |
            shared_apply_json_field '.enabled | select(.=="0" or .=="1")') || return 69
        _shared_auto_digest=$(printf "%s\n" "$_shared_auto_preflight" |
            shared_apply_json_field '.candidate | select(test("^[a-f0-9]{64}$"))') || return 69
        # The original PHP preflight produces the ONLY qualified Auto
        # candidate digest. Compare original argv/Voice/IPFW/source-map under
        # that exact identity BEFORE any schema2/schema3 promotion or seal.
        shared_apply_original_source_gate "$1" "$_shared_auto_digest" || {
            orchestrator_fail_stage "$STAGE_FILE" 8 8 source-gate "${_shared_original_gate_reason:-UNCLASSIFIED_PARITY_REFUSAL}" || return 69
            _shared_prepare_receipt=preflight-rejected=runtime-build
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
        if [ "$_shared_found_build_scope" = planned ] &&
           [ "${_shared_found_rebuild_running:-0}" != 1 ] &&
           ! launcher_is_running "$CHILD_PIDFILE"; then
            _shared_auto_fields=$(printf '%s\n' "$_shared_auto_preflight" |
                shared_apply_json_field '.fields | join(",")') || return 69
            case ",$_shared_auto_fields," in
                *,general.enabled,*) ;;
                *) _shared_auto_mode=0 ;;
            esac
        fi
        if [ "$_shared_auto_mode" = 1 ]; then
            _shared_target_mode=$(/usr/local/bin/jq -er \
                '.mode | select(.=="auto" or .=="list" or .=="all")' \
                "$_shared_work/release/auto-detect-source-map.json") || {
                _shared_prepare_receipt=preflight-rejected=runtime-build
                printf '%s\n' "$_shared_prepare_receipt"
                return 0
            }
            if [ "$_shared_target_mode" = auto ]; then
                _shared_learning_preflight=$("$PYTHON_RUNTIME" \
                    "$BACKEND_DIR/auto_detect_origin_map.py" preflight-learning \
                    "$_shared_work" "$_shared_auto_digest") || {
                    _shared_prepare_receipt=preflight-rejected=runtime-build
                    printf '%s\n' "$_shared_prepare_receipt"
                    return 0
                }
                # No eligible per-profile HOSTLIST means no learning epoch.
                # Never replace it with an unqualified global observer.
                if ! printf '%s\n' "$_shared_learning_preflight" | \
                    /usr/local/bin/jq -e --arg id "$1" --arg digest "$_shared_auto_digest" \
                    'select(.generation == $id and .native_candidate_sha256 == $digest and
                        .evidence == "TZ6V4_ORIGINAL_FD9_LEARNING_PREFLIGHT_NONACTIVATING") |
                     .learning_native_numbers | select(type == "array" and length > 0 and length <= 255)' \
                    >/dev/null; then
                    _shared_prepare_receipt=preflight-rejected=runtime-build
                    printf '%s\n' "$_shared_prepare_receipt"
                    return 0
                fi
                if ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_origin_map.py" \
                    promote-learning "$_shared_work" "$_shared_auto_digest" >/dev/null ||
                   ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_origin_map.py" \
                    verify-learning-active "$_shared_work" "$_shared_auto_digest" >/dev/null; then
                    _shared_prepare_receipt=preflight-rejected=runtime-build
                    printf '%s\n' "$_shared_prepare_receipt"
                    return 0
                fi
            else
                # List and All retain the original schema2 preview/promotion.
                # They do not create per-profile learning N-inboxes.
                if ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_origin_map.py" \
                    preview "$_shared_work" "$_shared_auto_digest" >/dev/null ||
                   ! "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_origin_map.py" \
                    promote "$_shared_work" "$_shared_auto_digest" >/dev/null; then
                    _shared_prepare_receipt=preflight-rejected=runtime-build
                    printf '%s\n' "$_shared_prepare_receipt"
                    return 0
                fi
            fi
        fi
    else
        # All/List have no original Auto source-map, no hidden learner and
        # no synthetic candidate digest. Same single preseal read-only gate.
        shared_apply_original_source_gate "$1" || {
            orchestrator_fail_stage "$STAGE_FILE" 8 8 source-gate "${_shared_original_gate_reason:-UNCLASSIFIED_PARITY_REFUSAL}" || return 69
            _shared_prepare_receipt=preflight-rejected=runtime-build
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    fi
    # Normal Start/Reconfigure make their release 0755 before activation.
    # The native shared candidate needs the same normalization BEFORE SEAL.
    shared_apply_finalize_release_modes "$_shared_work/release" || {
        orchestrator_fail_stage "$STAGE_FILE" 8 8 release-modes VALIDATION_FAILED || return 69
        _shared_prepare_receipt=preflight-rejected=runtime-build
        printf '%s\n' "$_shared_prepare_receipt"
        return 0
    }
    shared_apply_bundle_service seal "$1" || {
        _shared_prepare_receipt=preflight-rejected=seal
        printf '%s\n' "$_shared_prepare_receipt"
        return 0
    }
    # S10c2b3a: verify the SAME source + final ORIGINAL native refs AFTER
    # schema3 promotion and the one original seal, before returning the
    # candidate to the existing FD9 Apply. No journal, Config or IPFW write.
    if [ -f "$_shared_work/release/auto-detect-source-map.json" ]; then
        shared_apply_original_source_gate "$1" "$_shared_auto_digest" --sealed || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    else
        shared_apply_original_source_gate "$1" --sealed || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    fi
    if [ -n "$_shared_running_auto_rebuild" ]; then
        [ "$(preflight_shared_apply_journal common-running-auto-rebuild-sealed \
            "$_shared_running_auto_rebuild" "$1")" = running-auto-rebuild-candidate=qualified ] || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    elif [ "${2:-}" = bound-running-changed-auto ]; then
        [ "$(preflight_shared_apply_journal common-running-auto-changed-sealed "$1")" = \
            "running-auto-changed-owner=$_shared_running_changed_owner" ] || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    elif [ -n "$_shared_auto_remove_cold" ]; then
        [ "$(preflight_shared_apply_journal common-auto-remove-cold-sealed \
            "$_shared_auto_remove_cold" "$1")" = auto-remove-cold-candidate=qualified ] || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    elif [ -n "$_shared_auto_remove_recovery" ]; then
        [ "$(preflight_shared_apply_journal common-auto-remove-recovery-sealed \
            "$_shared_auto_remove_recovery" "$1")" = auto-remove-recovery-candidate=qualified ] || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    elif [ -n "$_shared_running_auto_recovery" ]; then
        [ "$(preflight_shared_apply_journal common-running-auto-recovery-sealed \
            "$_shared_running_auto_recovery" "$1")" = running-auto-recovery-candidate=qualified ] || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    elif [ "${2:-}" = bound-changed-auto ]; then
        [ "$(preflight_shared_apply_journal common-bound-changed-auto-sealed "$1")" = bound-changed-auto-sealed=qualified ] || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    elif [ "$_shared_saved_start_build" = 1 ]; then
        # The same original FD9 must verify the finished seal against the
        # completed predecessor projection before exposing ANY build receipt.
        # A failed projection remains inert, without WAL or launcher fallback.
        preflight_shared_apply_journal common-bound-saved-start-sealed "$1" || {
            _shared_prepare_receipt=preflight-rejected=seal
            printf '%s\n' "$_shared_prepare_receipt"
            return 0
        }
    fi
    # In-memory receipt of this very producer, never a physical permit.
    # Standalone prepare retains its old stdout contract.
    _shared_prepare_receipt="prepared-id=$1"
}
# Original common owner is defined by the one shared Apply journal. Before
# Remove Stop, independently attest saved Config, sealed release, exact active
# tree, processes and managed IPFW. Observation only under the inherited FD9.
extra_resources_native_previous_owner_service()
{
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
    preflight_shared_apply_journal strategy-lab-native || return 69
    _extra_owner_line=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/shared_apply_operation.py" owner-witness) || return 69
    set -- $_extra_owner_line
    [ "$#" -eq 4 ] && [ "$1" = owner-witness ] || return 69
    _extra_old_id="$2"
    _extra_old_page="$3"
    _extra_old_digest="$4"
    case "$_extra_old_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_old_id}" -eq 32 ] || return 69
    case "$_extra_old_page" in strategies|voice) ;; *) return 69 ;; esac
    case "$_extra_old_digest" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_old_digest}" -eq 64 ] || return 69
    [ "$_extra_owner_line" = "owner-witness $_extra_old_id $_extra_old_page $_extra_old_digest" ] || return 69
    _extra_live_owner=$(shared_apply_inspect_service) || return 69
    [ "$_extra_live_owner" = "committed $_extra_old_id $_extra_old_page" ] || return 69
    shared_apply_bundle_service verify "$_extra_old_id" || return 69
    _extra_old_saved=$(shared_apply_native_config saved \
        "$_extra_old_id" "$_extra_old_page") || return 69
    _extra_old_result=$(printf '%s\n' "$_extra_old_saved" | \
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _extra_old_mode=$(printf '%s\n' "$_extra_old_saved" | \
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    _extra_old_snapshot=$(printf '%s\n' "$_extra_old_saved" | \
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_extra_old_result" = committed ] &&
    [ "$_extra_old_mode" = 1 ] &&
    [ "$_extra_old_snapshot" = "$_extra_old_digest" ] || return 69
    _extra_old_work=$(shared_apply_workspace "$_extra_old_id") || return 69
    [ -d "$_extra_old_work/release" ] &&
    [ ! -L "$_extra_old_work/release" ] &&
    [ -d "$ACTIVE_DIR" ] &&
    [ ! -L "$ACTIVE_DIR" ] || return 69
    atomic_verify_tree "$_extra_old_work/release" "$ACTIVE_DIR" || return 69
    apply_runtime_probe "$_extra_old_work/release" 1 || return 69
    _extra_old_status=$(shared_apply_status_observe_service) || return 69
    [ "$_extra_old_status" = ready ] || return 69
    printf 'native-owner=%s:%s:%s\n' "$_extra_old_id" "$_extra_old_page" "$_extra_old_digest"
}


# Read-only owner acceptance after Remove: reuse the EXISTING native
# shared-Apply witness and the Strategy Lab semantic process/IPFW census.
# The caller already owns setup.lock -> original FD9. No second owner, no
# Config writer, no extra runtime, no direct IPFW mutation.
extra_resources_native_audit_service()
{
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
    [ "${STRATEGY_LAB_LIFECYCLE_OWNER:-0}" = 1 ] &&
    [ "$(/usr/bin/id -u)" -eq 0 ] || return 75
    strategy_lab_lock_owner_valid || return 75
    [ -x /usr/local/bin/jq ] || return 69
    # An interrupted Remove or orphaned quarantine is NEVER a healthy audit.
    _extra_audit_tx=/var/db/zapret2-restyle/extra-resources/transaction
    _extra_audit_q=/usr/local/etc/zapret2/.extra-resources-remove-quarantine
    if [ -e "$_extra_audit_tx" ] || [ -L "$_extra_audit_tx" ] ||
       [ -e "$_extra_audit_q" ] || [ -L "$_extra_audit_q" ]; then
        echo "ERROR: pending Additional Resources transaction/quarantine" >&2
        return 69
    fi
    _extra_audit_owner=$(extra_resources_native_previous_owner_service) || return 69
    case "$_extra_audit_owner" in native-owner=*) ;; *) return 69 ;; esac
    _extra_audit_evidence=$(strategy_lab_semantic_evidence) || return 69
    # Only hashes/booleans, no hostlists, process arguments, IP addresses or
    # raw rules. A missing or empty managed-IPFW fingerprint fails closed.
    _extra_audit_verified=$(printf '%s\n' "$_extra_audit_evidence" |
        /usr/local/bin/jq -er '
            .schema == 1 and
            .source == "zapret_service" and .state == "RUNNING" and
            .child_running == true and .supervisor_running == true and
            (.runtime_args_hash | type == "string" and test("^[a-f0-9]{64}$")) and
            (.effective_config_hash | type == "string" and test("^[a-f0-9]{64}$")) and
            (.normal_firewall_hash | type == "string" and test("^[a-f0-9]{64}$"))
        ') || return 69
    [ "$_extra_audit_verified" = true ] || return 69
    printf '%s\n' "$_extra_audit_owner"
    printf 'native-health=%s\n' "$_extra_audit_evidence"
}

# Internal staging seam for Remove Additional Resources. This uses the
# SAME PHP native saved-Config planner and common GUI candidate compiler
# as ordinary Strategies/Voice Apply. No alternate placeholder resolution,
# engine start, Config save, or private activation machinery.
extra_resources_native_build_saved_service()
{
    [ "$#" -eq 0 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL:-0}" = 1 ] || return 75
    # The original resource journal and actual quarantine must already
    # own the still-selected old release. These are build admissions only.
    _extra_build_context=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/shared_apply_operation.py" remove-trial-context) || return 69
    set -- $_extra_build_context
    [ "$#" -eq 4 ] && [ "$1" = remove-trial-owner ] || return 69
    _extra_build_old="$2"
    _extra_build_page="$3"
    _extra_build_digest="$4"
    case "$_extra_build_old" in ""|*[!a-f0-9]*) return 69 ;; esac
    case "$_extra_build_page" in voice|strategies) ;; *) return 69 ;; esac
    case "$_extra_build_digest" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_build_old}" -eq 32 ] && [ "${#_extra_build_digest}" -eq 64 ] &&
        [ "$_extra_build_context" = "remove-trial-owner $_extra_build_old $_extra_build_page $_extra_build_digest" ] || return 69
    _extra_build_route=ordinary
    if ! preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
        [ "$_extra_build_page" = strategies ] || return 69
        if preflight_shared_apply_journal common-bound-list-stopped-stage >/dev/null 2>&1; then
            _extra_build_route=bound-list-stopped
        else
            preflight_shared_apply_journal common-bound-stopped-stage >/dev/null || return 69
            [ "$(preflight_shared_apply_journal common-bound-start "$_extra_build_old" strategies)" = bound-start=stopped ] || return 69
            _extra_build_route=bound-auto
        fi
    fi
    [ -x /usr/local/bin/php ] || return 69
    _extra_saved_report=$(/usr/local/bin/php \
        "${SCRIPT_DIR}/shared_apply_request.php" saved-unchanged) || return 69
    case "$_extra_saved_report" in
        prepared-id=*) _extra_saved_id="${_extra_saved_report#prepared-id=}" ;;
        *) return 69 ;;
    esac
    case "$_extra_saved_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_saved_id}" -eq 32 ] && [ "$_extra_saved_id" != "$_extra_build_old" ] || return 69
    case "$_extra_build_route" in
        ordinary)
            _extra_build_report=$(shared_apply_prepare_service "$_extra_saved_id") || return $? ;;
        bound-list-stopped)
            _extra_build_report=$(shared_apply_prepare_service "$_extra_saved_id" bound-list-stopped) || return $? ;;
        bound-auto)
            [ "$(preflight_shared_apply_journal common-bound-saved-start-build "$_extra_saved_id")" = bound-saved-start-build=qualified ] || return 69
            _extra_build_report=$(shared_apply_prepare_service "$_extra_saved_id") || return $? ;;
        *) return 69 ;;
    esac
    _extra_build_last=$(printf '%s\n' "$_extra_build_report" | tail -n 1)
    case "$_extra_build_last" in preflight-rejected=*) return 69 ;; esac
    shared_apply_bundle_service verify "$_extra_saved_id" || return 69
    _extra_saved_preflight=$(shared_apply_native_config preflight \
        "$_extra_saved_id" strategies) || return 69
    _extra_saved_fields=$(printf '%s\n' "$_extra_saved_preflight" | \
        shared_apply_json_field '.changes | select(.==0)') || return 69
    _extra_saved_empty=$(printf '%s\n' "$_extra_saved_preflight" | \
        shared_apply_json_field '.fields | select(length==0) | length') || return 69
    _extra_saved_mode=$(printf '%s\n' "$_extra_saved_preflight" | \
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    _extra_saved_base=$(printf '%s\n' "$_extra_saved_preflight" | \
        shared_apply_json_field '.base | select(test("^[a-f0-9]{64}$"))') || return 69
    _extra_saved_candidate=$(printf '%s\n' "$_extra_saved_preflight" | \
        shared_apply_json_field '.candidate | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_extra_saved_fields" = 0 ] && [ "$_extra_saved_empty" = 0 ] &&
        [ "$_extra_saved_mode" = 1 ] && [ "$_extra_saved_base" = "$_extra_build_digest" ] &&
        [ "$_extra_saved_candidate" = "$_extra_build_digest" ] || return 69
    case "$_extra_build_route" in
        ordinary) preflight_shared_apply_journal common-apply || return 69 ;;
        bound-list-stopped)
            preflight_shared_apply_journal common-bound-list-stopped-stage >/dev/null || return 69 ;;
        bound-auto)
            [ "$(preflight_shared_apply_journal common-bound-saved-start-sealed "$_extra_saved_id")" = bound-saved-start-sealed=qualified ] || return 69 ;;
        *) return 69 ;;
    esac
    [ "$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" remove-trial-context)" = "$_extra_build_context" ] || return 69
    printf 'prepared-id=%s\n' "$_extra_saved_id"
}

# Restore the original sealed, STOPPED common runtime after a pre-commit
# trial failure. Parent transaction must restore original Lua/BIN bytes and
# restart the old owner only after this returns. Never report restoration
# merely because apply_runtime_restore() returned success.
extra_resources_native_trial_abort_service()
{
    [ "$#" -eq 1 ] || return 64
    _extra_trial_failure="$1"
    if [ "${APPLY_PHASE:-idle}" != idle ]; then
        if ! apply_runtime_restore; then
            common_error "RESTORE_FAILED: native trial runtime rollback: $_extra_trial_failure"
            return 70
        fi
    fi
    if ! {
        shared_apply_bundle_service verify "$_extra_trial_old_id" &&
        atomic_verify_tree "$_extra_trial_old_release" "$ACTIVE_DIR" &&
        ! launcher_is_running "$CHILD_PIDFILE" &&
        ! supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" &&
        _apply_engine=0 &&
        apply_runtime_attest_engine_inventory &&
        firewall_shared_runtime verify "$_extra_trial_old_release" - &&
        shared_apply_record_service restored "$_extra_trial_id" strategies \
            "$_extra_trial_base" "$_extra_trial_candidate" -
    }; then
        shared_apply_record_service requires-review "$_extra_trial_id" strategies \
            "$_extra_trial_base" "$_extra_trial_candidate" - || true
        common_error "RESTORE_FAILED: native trial cannot prove original stopped owner"
        return 70
    fi
    common_error "native trial rejected: $_extra_trial_failure; original stopped common owner restored"
    return 69
}

# Actual Remove startup: run the SAME original saved Config candidate compiler,
# native Apply journal, apply_runtime actuator and full process/IPFW probes.
# The resource transaction has ALREADY stopped the old service and quarantined
# extras under setup.lock -> original inherited FD9. A Config save is NEVER
# necessary/allowed: both full snapshots and all changed fields are identical.
extra_resources_native_trial_service()
{
    [ "$#" -eq 0 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL:-0}" = 1 ] || return 75
    _extra_trial_route=ordinary
    if ! preflight_shared_apply_journal common-apply >/dev/null 2>&1; then
        if preflight_shared_apply_journal common-bound-list-stopped-stage >/dev/null 2>&1; then
            _extra_trial_route=bound-list-stopped
        else
            preflight_shared_apply_journal common-bound-stopped-stage >/dev/null || return 69
            _extra_trial_route=bound-auto
        fi
    fi
    shared_apply_require_tools || return 69
    _extra_trial_context=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/shared_apply_operation.py" remove-trial-context) || return 69
    set -- $_extra_trial_context
    [ "$#" -eq 4 ] && [ "$1" = remove-trial-owner ] || return 69
    _extra_trial_old_id="$2"
    _extra_trial_old_page="$3"
    _extra_trial_old_digest="$4"
    case "$_extra_trial_old_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_trial_old_id}" -eq 32 ] || return 69
    case "$_extra_trial_old_page" in strategies|voice) ;; *) return 69 ;; esac
    case "$_extra_trial_old_digest" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_trial_old_digest}" -eq 64 ] || return 69
    [ "$_extra_trial_context" = "remove-trial-owner $_extra_trial_old_id $_extra_trial_old_page $_extra_trial_old_digest" ] || return 69
    shared_apply_bundle_service verify "$_extra_trial_old_id" || return 69
    _extra_trial_old_saved=$(shared_apply_native_config saved \
        "$_extra_trial_old_id" "$_extra_trial_old_page") || return 69
    _extra_trial_old_mode=$(printf '%s\n' "$_extra_trial_old_saved" |
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    _extra_trial_old_result=$(printf '%s\n' "$_extra_trial_old_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _extra_trial_old_actual=$(printf '%s\n' "$_extra_trial_old_saved" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_extra_trial_old_mode" = 1 ] &&
    [ "$_extra_trial_old_result" = committed ] &&
    [ "$_extra_trial_old_actual" = "$_extra_trial_old_digest" ] || return 69
    _extra_trial_old_work=$(shared_apply_workspace "$_extra_trial_old_id") || return 69
    _extra_trial_old_release="$_extra_trial_old_work/release"
    [ -d "$_extra_trial_old_release" ] &&
    [ ! -L "$_extra_trial_old_release" ] &&
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    atomic_verify_tree "$_extra_trial_old_release" "$ACTIVE_DIR" || return 69
    # Parent Stop must have retired the original process and managed IPFW.
    ! launcher_is_running "$CHILD_PIDFILE" &&
    ! supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 69
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    firewall_shared_runtime verify "$_extra_trial_old_release" - || return 69

    _extra_trial_build=$(extra_resources_native_build_saved_service) || return 69
    case "$_extra_trial_build" in prepared-id=*) ;; *) return 69 ;; esac
    _extra_trial_id="${_extra_trial_build#prepared-id=}"
    case "$_extra_trial_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_trial_id}" -eq 32 ] &&
    [ "$_extra_trial_id" != "$_extra_trial_old_id" ] || return 69
    _extra_trial_root=$(shared_apply_workspace "$_extra_trial_id") || return 69
    [ -d "$_extra_trial_root/release" ] &&
    [ ! -L "$_extra_trial_root/release" ] || return 69
    shared_apply_bundle_service verify "$_extra_trial_id" || return 69
    _extra_trial_preview=$(shared_apply_native_config preflight \
        "$_extra_trial_id" strategies) || return 69
    _extra_trial_base=$(printf '%s\n' "$_extra_trial_preview" |
        shared_apply_json_field '.base | select(test("^[a-f0-9]{64}$"))') || return 69
    _extra_trial_candidate=$(printf '%s\n' "$_extra_trial_preview" |
        shared_apply_json_field '.candidate | select(test("^[a-f0-9]{64}$"))') || return 69
    _extra_trial_changes=$(printf '%s\n' "$_extra_trial_preview" |
        shared_apply_json_field '.changes | select(.==0)') || return 69
    _extra_trial_fields=$(printf '%s\n' "$_extra_trial_preview" |
        shared_apply_json_field '.fields | select(length==0) | length') || return 69
    _extra_trial_mode=$(printf '%s\n' "$_extra_trial_preview" |
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    [ "$_extra_trial_base" = "$_extra_trial_old_digest" ] &&
    [ "$_extra_trial_candidate" = "$_extra_trial_old_digest" ] &&
    [ "$_extra_trial_changes" = 0 ] &&
    [ "$_extra_trial_fields" = 0 ] &&
    [ "$_extra_trial_mode" = 1 ] || return 69
    apply_runtime_probe "$_extra_trial_root/release" 1 || return 69
    if [ "$_extra_trial_route" = bound-list-stopped ] || [ "$_extra_trial_route" = bound-auto ]; then
        # The joined coordinator owns the resource pin, PREPARED, FD4 and
        # original activation. A refused or lost receipt belongs to the
        # existing resource rollback, never the legacy abort actuator.
        [ "$_extra_trial_old_page" = strategies ] || return 69
        case "$_extra_trial_route" in
            bound-list-stopped) _extra_trial_action=--inert-remove-trial ;;
            bound-auto) _extra_trial_action=--auto-remove-trial ;;
            *) return 69 ;;
        esac
        _extra_trial_bound_reply=$("${PYTHON_RUNTIME}" \
            "${BACKEND_DIR}/neutral_shared_apply_source_gate.py" \
            "$_extra_trial_id" "$_extra_trial_action") || return 70
        [ "$_extra_trial_bound_reply" = "native-remove-applied=$_extra_trial_id" ] || return 70
        [ "$(shared_apply_inspect_service)" = "committed $_extra_trial_id strategies" ] || return 70
        [ "$(shared_apply_status_observe_service)" = ready ] || return 70
        printf '%s\n' "$_extra_trial_bound_reply"
        return 0
    fi
    # Correlate this exact verified sealed candidate before the sole native
    # WAL records PREPARED. Same-Config foreign generations never qualify.
    [ "$("${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        remove-pin-trial "$_extra_trial_id")" = "remove-trial-bound=$_extra_trial_id" ] || return 69
    # Only the original Apply's single durable journal can own new dvtws2.
    shared_apply_record_service prepared "$_extra_trial_id" strategies \
        "$_extra_trial_base" "$_extra_trial_candidate" - || return 69
    if ! shared_apply_record_service activating "$_extra_trial_id" strategies \
        "$_extra_trial_base" "$_extra_trial_candidate" -; then
        shared_apply_record_service restored "$_extra_trial_id" strategies \
            "$_extra_trial_base" "$_extra_trial_candidate" - || return 70
        return 69
    fi
    if ! apply_runtime_activate "$_extra_trial_root/release" 1 "$_extra_trial_id"; then
        extra_resources_native_trial_abort_service activation
        return $?
    fi
    if ! shared_apply_record_service activated "$_extra_trial_id" strategies \
        "$_extra_trial_base" "$_extra_trial_candidate" -; then
        extra_resources_native_trial_abort_service journal-activated
        return $?
    fi
    if ! {
        shared_apply_bundle_service verify "$_extra_trial_id" &&
        apply_runtime_attest_activated
    }; then
        extra_resources_native_trial_abort_service activated-witness
        return $?
    fi
    _extra_trial_saved=$(shared_apply_native_config saved \
        "$_extra_trial_id" strategies) || {
        extra_resources_native_trial_abort_service saved-config-readback
        return $?
    }
    _extra_trial_saved_result=$(printf '%s\n' "$_extra_trial_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || {
        extra_resources_native_trial_abort_service saved-result
        return $?
    }
    _extra_trial_saved_hash=$(printf '%s\n' "$_extra_trial_saved" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || {
        extra_resources_native_trial_abort_service saved-digest
        return $?
    }
    _extra_trial_saved_mode=$(printf '%s\n' "$_extra_trial_saved" |
        shared_apply_json_field '.enabled | select(.=="1")') || {
        extra_resources_native_trial_abort_service saved-mode
        return $?
    }
    if ! {
        [ "$_extra_trial_saved_result" = committed ] &&
        [ "$_extra_trial_saved_hash" = "$_extra_trial_old_digest" ] &&
        [ "$_extra_trial_saved_mode" = 1 ] &&
        apply_runtime_attest_activated
    }; then
        extra_resources_native_trial_abort_service native-config-drift
        return $?
    fi
    # Config was already persisted and unchanged before the trial. This
    # phase records that attested fact, NOT a second native Config::save.
    shared_apply_record_service config-saved "$_extra_trial_id" strategies \
        "$_extra_trial_base" "$_extra_trial_candidate" - || return 70
    apply_runtime_commit || return 70
    _extra_trial_final_engine=0
    _extra_trial_final_monitor=0
    launcher_is_running "$CHILD_PIDFILE" && _extra_trial_final_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _extra_trial_final_monitor=1
    if ! {
        shared_apply_bundle_service verify "$_extra_trial_id" &&
        atomic_verify_tree "$_extra_trial_root/release" "$ACTIVE_DIR" &&
        apply_runtime_probe "$_extra_trial_root/release" 1 &&
        [ "$_extra_trial_final_engine" = 1 ] &&
        [ "$_extra_trial_final_monitor" = 1 ]
    }; then
        common_error "RESTORE_FAILED: committed native trial state not attested"
        return 70
    fi
    shared_apply_record_service committed "$_extra_trial_id" strategies \
        "$_extra_trial_base" "$_extra_trial_candidate" - || return 70
    _extra_trial_status=$(shared_apply_status_observe_service) || return 70
    [ "$_extra_trial_status" = ready ] || return 70
    printf 'native-remove-applied=%s\n' "$_extra_trial_id"
}

# Internal root-only Apply phases; service_with_lifecycle_lock supplies FD9.
shared_apply_record_service()
{
    [ "$#" -eq 6 ] || return 64
    [ -x "${PYTHON_RUNTIME}" ] || return 69
    [ -r "${BACKEND_DIR}/shared_apply_operation.py" ] || return 69
    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
        record "$1" "$2" "$3" "$4" "$5" "$6"
}

# Native committed owners need the existing read-only full-runtime/IPFW
# witness, never legacy PID-plus-any-divert status.

# Private completed Auto Remove retirement, not a Start or WAL rollback.
extra_resources_native_retire_auto_trial_service()
{
    [ "$#" -eq 1 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 75
    _extra_retire_id="$1"
    case "$_extra_retire_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_retire_id}" -eq 32 ] || return 69
    _extra_retire_before=$(preflight_shared_apply_journal common-auto-remove-stop-scope \
        "$_extra_retire_id") || return 69
    _extra_retire_reply=$(shared_apply_stop_service \
        "committed $_extra_retire_id strategies" remove-rollback) || return 70
    [ "$(printf '%s\n' "$_extra_retire_reply" | tail -n 1)" = "native-common-stopped=$_extra_retire_id" ] || return 70
    _extra_retire_after=$(preflight_shared_apply_journal common-auto-remove-stop-retired \
        "$_extra_retire_id") || return 70
    [ "$_extra_retire_after" = "$_extra_retire_before" ] || return 70
    printf 'native-auto-remove-retired=%s\n' "$_extra_retire_id"
}

# Cold interruption at PREPARED: original Apply has durably recorded the
# candidate but has NOT invoked apply_runtime_activate. Reuse the canonical
# common recover-prepared under original FD9 only after proving the EXACT old
# stopped runtime, old sealed Config, empty process inventory and managed IPFW.
# A foreign/advanced phase never reaches the terminal journal write.
extra_resources_native_recover_prepared_service()
{
    [ "$#" -eq 3 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 75
    _extra_prepared_old_id="$1"
    _extra_prepared_old_page="$2"
    _extra_prepared_old_hash="$3"
    case "$_extra_prepared_old_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_prepared_old_id}" -eq 32 ] || return 69
    case "$_extra_prepared_old_page" in strategies|voice) ;; *) return 69 ;; esac
    case "$_extra_prepared_old_hash" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_prepared_old_hash}" -eq 64 ] || return 69
    # Bound recovery must never select the legacy prepared actuator.
    _extra_bound_route=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/auto_detect_effective_known.py" dispatch-inert-remove-recovery \
        "$_extra_prepared_old_id" "$_extra_prepared_old_page" "$_extra_prepared_old_hash") || return 69
    case "$_extra_bound_route" in
        native-remove-bound=restored)
            printf '%s\n' "native-remove-prepared-restored=$_extra_prepared_old_id"
            return 0 ;;
        native-remove-bound=not-needed)
            printf '%s\n' native-remove-prepared=not-needed
            return 0 ;;
        native-remove-bound=legacy) ;;
        *) return 69 ;;
    esac
    _extra_prepared_probe=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/shared_apply_operation.py" remove-prepared-context) || return 69
    if [ "$_extra_prepared_probe" = "remove-prepared none" ]; then
        printf '%s\n' native-remove-prepared=not-needed
        return 0
    fi
    set -- $_extra_prepared_probe
    [ "$#" -eq 6 ] && [ "$1" = remove-prepared ] || return 69
    _extra_prepared_phase="$2"
    _extra_prepared_trial="$3"
    [ "$4" = "$_extra_prepared_old_id" ] &&
    [ "$5" = "$_extra_prepared_old_page" ] &&
    [ "$6" = "$_extra_prepared_old_hash" ] || return 69
    case "$_extra_prepared_phase" in prepared|activating|activated|config-saved) ;; *) return 69 ;; esac
    case "$_extra_prepared_trial" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_extra_prepared_trial}" -eq 32 ] &&
    [ "$_extra_prepared_trial" != "$_extra_prepared_old_id" ] || return 69
    shared_apply_bundle_service verify "$_extra_prepared_trial" || return 69
    shared_apply_bundle_service verify "$_extra_prepared_old_id" || return 69
    _extra_prepared_saved=$(shared_apply_native_config saved \
        "$_extra_prepared_old_id" "$_extra_prepared_old_page") || return 69
    _extra_prepared_result=$(printf '%s\n' "$_extra_prepared_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _extra_prepared_hash=$(printf '%s\n' "$_extra_prepared_saved" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
    _extra_prepared_mode=$(printf '%s\n' "$_extra_prepared_saved" |
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    [ "$_extra_prepared_result" = committed ] &&
    [ "$_extra_prepared_hash" = "$_extra_prepared_old_hash" ] &&
    [ "$_extra_prepared_mode" = 1 ] || return 69
    _extra_prepared_work=$(shared_apply_workspace "$_extra_prepared_old_id") || return 69
    [ -d "$_extra_prepared_work/release" ] &&
    [ ! -L "$_extra_prepared_work/release" ] &&
    [ -d "$ACTIVE_DIR" ] &&
    [ ! -L "$ACTIVE_DIR" ] || return 69
    # Only the original or the exact newly sealed release may own ACTIVE_DIR.
    # The native common cold actuator independently repeats this witness,
    # including IPFW/staged-table ownership, before any mutation.
    _extra_prepared_active=old
    if ! atomic_verify_tree "$_extra_prepared_work/release" "$ACTIVE_DIR"; then
        [ "$_extra_prepared_phase" != prepared ] || return 69
        _extra_prepared_new_work=$(shared_apply_workspace "$_extra_prepared_trial") || return 69
        [ -d "$_extra_prepared_new_work/release" ] &&
        [ ! -L "$_extra_prepared_new_work/release" ] || return 69
        atomic_verify_tree "$_extra_prepared_new_work/release" "$ACTIVE_DIR" || return 69
        _extra_prepared_active=new
    fi
    ! launcher_is_running "$CHILD_PIDFILE" &&
    ! supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 69
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 69
    if [ "$_extra_prepared_active" = old ]; then
        firewall_shared_runtime verify "$_extra_prepared_work/release" - || return 69
    fi
    case "$_extra_prepared_phase" in
        prepared)
            shared_apply_recover_prepared_service "prepared $_extra_prepared_trial strategies" || return 70
            ;;
        activating)
            if [ "$_extra_prepared_active" = old ]; then
                # Exact pristine source/backup proof stays in the ORIGINAL
                # native activating routine, not in Remove.
                shared_apply_recover_activating_pristine_service \
                    "activating $_extra_prepared_trial strategies $_extra_prepared_old_id $_extra_prepared_old_page" || return 70
            else
                # Atomic replacement happened before the activating journal
                # advanced. Reuse the ORIGINAL staged-IPFW/cold-tree rollback.
                shared_apply_recover_activated_cold_service \
                    "activating $_extra_prepared_trial strategies $_extra_prepared_old_id $_extra_prepared_old_page" || return 70
            fi
            ;;
        activated)
            # Both newly installed and partially restored OLD tree are
            # qualified by the ORIGINAL idempotent cold recovery.
            shared_apply_recover_activated_cold_service \
                "activated $_extra_prepared_trial strategies $_extra_prepared_old_id $_extra_prepared_old_page" || return 70
            ;;
        config-saved)
            # For Remove this marker means SAVED UNCHANGED Config was
            # attested, not rewritten. The normal recover-saved would start
            # the NEW release. Reuse existing cold kernel/tree rollback,
            # with a dedicated old-owner journal completion after attestation.
            shared_apply_recover_activated_cold_service \
                "config-saved $_extra_prepared_trial strategies $_extra_prepared_old_id $_extra_prepared_old_page" || return 70
            ;;
    esac
    _extra_prepared_status=$(shared_apply_inspect_service) || return 70
    # Original shared-apply inspect exposes a terminal RESTORED predecessor
    # as 'committed OLD_ID OLD_PAGE' so ordinary boot stays native. Checking
    # the literal word 'restored' would falsely claim RESTORE_FAILED.
    [ "$_extra_prepared_status" = "committed $_extra_prepared_old_id $_extra_prepared_old_page" ] || return 70
    printf 'native-remove-prepared-restored=%s\n' "$_extra_prepared_old_id"
}

# Restore ONLY the previous saved common owner pinned in the existing
# resource and shared Apply journals. Called after the original extra Lua/BIN
# bytes are back; never recompile or invent any Strategies/Voice arguments.
# The SAME native apply_runtime actuator performs a committed new->old
# transition, while the original shared journal returns to its predecessor.
extra_resources_native_restore_previous_service()
{
    [ "$#" -eq 3 ] || return 64
    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 75
    shared_apply_require_tools || return 69
    _extra_restore_id="$1"
    _extra_restore_page="$2"
    _extra_restore_hash="$3"
    case "$_extra_restore_id" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_extra_restore_id}" -eq 32 ] || return 64
    case "$_extra_restore_page" in strategies|voice) ;; *) return 64 ;; esac
    case "$_extra_restore_hash" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_extra_restore_hash}" -eq 64 ] || return 64
    # This CLI checks exact old witness in the original fsynced resource
    # journal and the existing committed/restored shared Apply predecessor.
    _extra_pair=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/shared_apply_operation.py" remove-rollback-pair) || return 69
    set -- $_extra_pair
    [ "$#" -eq 6 ] && [ "$1" = remove-rollback ] || return 69
    _extra_restore_state="$2"
    [ "$3" = "$_extra_restore_id" ] &&
    [ "$4" = "$_extra_restore_page" ] &&
    [ "$5" = "$_extra_restore_hash" ] || return 69
    _extra_trial_id="$6"
    case "$_extra_restore_state:$_extra_trial_id" in
        old:-) ;;
        trial:*) case "$_extra_trial_id" in ""|-|*[!a-f0-9]*) return 69 ;; esac
                 [ "${#_extra_trial_id}" -eq 32 ] || return 69 ;;
        *) return 69 ;;
    esac
    shared_apply_bundle_service verify "$_extra_restore_id" || return 69
    _extra_restore_saved=$(shared_apply_native_config saved \
        "$_extra_restore_id" "$_extra_restore_page") || return 69
    _extra_restore_ok=$(printf '%s\n' "$_extra_restore_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _extra_restore_mode=$(printf '%s\n' "$_extra_restore_saved" |
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    _extra_restore_digest=$(printf '%s\n' "$_extra_restore_saved" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_extra_restore_ok" = committed ] &&
    [ "$_extra_restore_mode" = 1 ] &&
    [ "$_extra_restore_digest" = "$_extra_restore_hash" ] || return 69
    _extra_restore_work=$(shared_apply_workspace "$_extra_restore_id") || return 69
    [ -d "$_extra_restore_work/release" ] &&
    [ ! -L "$_extra_restore_work/release" ] || return 69
    if [ "$_extra_restore_state" = old ]; then
        # No committed trial took ownership. Only the exact previous sealed
        # active tree may be brought back using the normal common boot path.
        [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
        atomic_verify_tree "$_extra_restore_work/release" "$ACTIVE_DIR" || return 69
        # Use the existing explicit bound Start preflight, not the
        # legacy common-apply gate that intentionally refuses immutable
        # owners. The resource worker has already returned original inodes.
        shared_apply_boot_service "committed $_extra_restore_id $_extra_restore_page" start || return 70
    else
        # A completed trial may already have stopped. Verify its exact
        # release BEFORE the existing actuator touches processes or IPFW.
        shared_apply_bundle_service verify "$_extra_trial_id" || return 69
        _extra_trial_work=$(shared_apply_workspace "$_extra_trial_id") || return 69
        [ -d "$_extra_trial_work/release" ] &&
        [ ! -L "$_extra_trial_work/release" ] &&
        [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
        atomic_verify_tree "$_extra_trial_work/release" "$ACTIVE_DIR" || return 69
        apply_runtime_activate "$_extra_restore_work/release" 1 || return 70
        apply_runtime_attest_activated || return 70
        shared_apply_bundle_service verify "$_extra_restore_id" || return 70
        _extra_restore_again=$(shared_apply_native_config saved \
            "$_extra_restore_id" "$_extra_restore_page") || return 70
        _extra_restore_again_digest=$(printf '%s\n' "$_extra_restore_again" |
            shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 70
        [ "$_extra_restore_again_digest" = "$_extra_restore_hash" ] || return 70
        apply_runtime_commit || return 70
        # This independent post-commit proof is required BEFORE the one
        # journal is atomically reverted. No other config or owner writer.
        atomic_verify_tree "$_extra_restore_work/release" "$ACTIVE_DIR" || return 70
        apply_runtime_probe "$_extra_restore_work/release" 1 || return 70
        "${PYTHON_RUNTIME}" "${BACKEND_DIR}/shared_apply_operation.py" \
            remove-revert-committed "$_extra_trial_id" "$_extra_restore_id" || return 70
    fi
    shared_apply_bundle_service verify "$_extra_restore_id" || return 70
    atomic_verify_tree "$_extra_restore_work/release" "$ACTIVE_DIR" || return 70
    apply_runtime_probe "$_extra_restore_work/release" 1 || return 70
    _extra_restored_state=$(shared_apply_status_observe_service) || return 70
    [ "$_extra_restored_state" = ready ] || return 70
    printf 'native-owner-restored=%s\n' "$_extra_restore_id"
}

# Explicit operator-only closure of the FIRST failed Voice handoff.
# No Config, IPFW or engine restart; only the missing monitor is reattached
# and only after all old ownership has been attested under original root FD9.
shared_apply_reviewed_legacy_attest_service()
{
    [ "$#" -eq 4 ] || return 64
    _review_id="$1"
    _review_base="$2"
    _review_candidate="$3"
    _review_monitor="$4"
    case "$_review_monitor" in 0|1) ;; *) return 64 ;; esac

    shared_apply_bundle_service verify "$_review_id" || return 69
    # Native mergeForCommit revalidates the LIVE Config dependency snapshot.
    _review_config=$(shared_apply_native_config preflight "$_review_id" voice) || return 69
    _review_config_base=$(printf '%s\n' "$_review_config" |
        shared_apply_json_field '.base | select(test("^[a-f0-9]{64}$"))') || return 69
    _review_config_candidate=$(printf '%s\n' "$_review_config" |
        shared_apply_json_field '.candidate | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_review_config_base" = "$_review_base" ] &&
    [ "$_review_config_candidate" = "$_review_candidate" ] || return 69

    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] &&
    [ ! -e "$ACTIVE_DIR/voice-plan.json" ] &&
    [ ! -L "$ACTIVE_DIR/voice-plan.json" ] || return 69
    _review_stage="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").stage.$_review_id"
    _review_park="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").old.$_review_id"
    _review_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$_review_id"
    for _review_artifact in "$_review_stage" "$_review_park" "$_review_backup"; do
        [ ! -e "$_review_artifact" ] && [ ! -L "$_review_artifact" ] || return 69
    done
    # Verify the exact old-owned Strategies rules from the root-owned old
    # runtime artifacts, WAN of sealed candidate, and all ten absent tables.
    _review_work=$(shared_apply_workspace "$_review_id") || return 69
    firewall_shared_runtime verify-legacy "$ACTIVE_DIR" "$_review_work/release" || return 69
    launcher_is_running "$CHILD_PIDFILE" || return 69
    _apply_engine=1
    apply_runtime_attest_engine_inventory || return 69

    _review_processes=$("$COMMON_PS_BIN" ax -o pid= -o command=) || return 69
    _review_loop_pids=$(printf '%s\n' "$_review_processes" | awk -v target="$SUPERVISOR_LOOP" '
        $1 ~ /^[0-9]+$/ &&
        ($2 == target || (($2 == "/bin/sh" || $2 == "sh") && $3 == target)) {
            print $1
        }') || return 69
    if [ "$_review_monitor" = 1 ]; then
        supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 69
        _review_supervisor_pid=$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE") || return 69
        [ "$_review_loop_pids" = "$_review_supervisor_pid" ] || return 69
    else
        supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && return 69
        [ -z "$_review_loop_pids" ] &&
        [ ! -e "$SUPERVISOR_MONITOR_PIDFILE" ] &&
        [ ! -L "$SUPERVISOR_MONITOR_PIDFILE" ] &&
        [ ! -e "$SUPERVISOR_DAEMON_PIDFILE" ] &&
        [ ! -L "$SUPERVISOR_DAEMON_PIDFILE" ] || return 69
    fi
}

# Only an owner-invoked recovery of the exact failed native Strategies
# Target Mode generation. No new lock, Config writer, IPFW mutation or Stop.
shared_apply_recover_reviewed_native_service()
{
    [ "$#" -eq 0 ] || return 64
    [ "${ZAPRET_OWNER_REVIEW_RECOVERY:-0}" = 1 ] || return 75
    preflight_shared_apply_journal common-recover-reviewed-native || return 69
    shared_apply_require_tools || return 69
    _review_native_line=$("$PYTHON_RUNTIME" \
        "$BACKEND_DIR/shared_apply_operation.py" review-native) || return 69
    set -- $_review_native_line
    [ "$#" -eq 5 ] && [ "$1" = review-native ] &&
        [ "$3" = strategies ] || return 69
    _review_native_id="$2"
    _review_native_base="$4"
    _review_native_candidate="$5"
    case "$_review_native_id" in ""|*[!a-f0-9]*) return 69 ;; esac
    [ "${#_review_native_id}" -eq 32 ] || return 69
    case "$_review_native_base:$_review_native_candidate" in
        *[!a-f0-9:]*|'') return 69 ;;
    esac
    [ "${#_review_native_base}" -eq 64 ] &&
        [ "${#_review_native_candidate}" -eq 64 ] || return 69
    # Follow the WAN-first runtime gate, even for a running recovery.
    wan_first_service require || return $?
    _review_native_root=$(shared_apply_workspace "$_review_native_id") || return 69
    [ -d "$_review_native_root/release" ] &&
        [ ! -L "$_review_native_root/release" ] || return 69

    # Original locked Config snapshot. A pre-save failure cannot be marked
    # committed just because the child or its supervisor is still alive.
    shared_apply_bundle_service verify "$_review_native_id" || return 69
    _review_native_saved=$(shared_apply_native_config saved \
        "$_review_native_id" strategies) || return 69
    _review_native_result=$(printf '%s\n' "$_review_native_saved" |
        shared_apply_json_field '.result | select(.=="committed")') || return 69
    _review_native_mode=$(printf '%s\n' "$_review_native_saved" |
        shared_apply_json_field '.enabled | select(.=="1")') || return 69
    _review_native_digest=$(printf '%s\n' "$_review_native_saved" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 69
    [ "$_review_native_result" = committed ] &&
    [ "$_review_native_mode" = 1 ] &&
    [ "$_review_native_digest" = "$_review_native_candidate" ] || return 69

    # Protected exact active copy; committed (never staged) managed IPFW,
    # same one physical process/monitor. No signal or forceful repair.
    atomic_verify_tree "$_review_native_root/release" "$ACTIVE_DIR" || return 69
    apply_runtime_probe "$_review_native_root/release" 1 || return 69
    firewall_shared_runtime verify - "$ACTIVE_DIR" || return 69

    # Original FD9 -> original P2a queue -> original pretraffic inode proof.
    # This only publishes the same write-once original epoch.json.
    _review_native_epoch=$("$PYTHON_RUNTIME" \
        "$BACKEND_DIR/auto_detect_post_drop.py" \
        finish-reviewed-epoch "$_review_native_id") || return 70
    [ "$_review_native_epoch" = original-fd9-reviewed-epoch=attested ] || return 70

    # Repeat Config, sealed runtime and final IPFW before terminal journal.
    preflight_shared_apply_journal common-recover-reviewed-native || return 70
    shared_apply_bundle_service verify "$_review_native_id" || return 70
    _review_native_again=$(shared_apply_native_config saved \
        "$_review_native_id" strategies) || return 70
    _review_native_again_result=$(printf '%s\n' "$_review_native_again" |
        shared_apply_json_field '.result | select(.=="committed")') || return 70
    _review_native_again_digest=$(printf '%s\n' "$_review_native_again" |
        shared_apply_json_field '.snapshot | select(test("^[a-f0-9]{64}$"))') || return 70
    _review_native_again_mode=$(printf '%s\n' "$_review_native_again" |
        shared_apply_json_field '.enabled | select(.=="1")') || return 70
    [ "$_review_native_again_result" = committed ] &&
    [ "$_review_native_again_digest" = "$_review_native_candidate" ] &&
    [ "$_review_native_again_mode" = 1 ] || return 70
    atomic_verify_tree "$_review_native_root/release" "$ACTIVE_DIR" || return 70
    apply_runtime_probe "$_review_native_root/release" 1 || return 70
    firewall_shared_runtime verify - "$ACTIVE_DIR" || return 70
    # The durable writer itself re-attests true child/birth/argv, monitor
    # and the original epoch receipt, then fsyncs exactly this journal.
    _review_native_final=$("$PYTHON_RUNTIME" \
        "$BACKEND_DIR/shared_apply_operation.py" \
        finish-reviewed-native "$_review_native_id") || return 70
    [ "$_review_native_final" = reviewed-native-committed ] || return 70
    [ "$(shared_apply_status_observe_service)" = ready ] || return 70
    printf 'recovered-reviewed-native-id=%s\n' "$_review_native_id"
}

shared_apply_recover_reviewed_legacy_service()
{
    [ "$#" -eq 0 ] || return 64
    preflight_shared_apply_journal common-recover-reviewed-legacy || return 69
    _review_identity=$("${PYTHON_RUNTIME}" \
        "$BACKEND_DIR/shared_apply_operation.py" review-legacy) || return 69
    set -- $_review_identity
    [ "$#" -eq 4 ] && [ "$1" = review-legacy ] || return 69
    _review_id="$2"
    _review_base="$3"
    _review_candidate="$4"
    _review_has_monitor=0
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _review_has_monitor=1
    shared_apply_reviewed_legacy_attest_service "$_review_id" \
        "$_review_base" "$_review_candidate" "$_review_has_monitor" || return 70
    if [ "$_review_has_monitor" = 0 ]; then
        supervisor_start "$SUPERVISOR_LOOP" "$SUPERVISOR_DAEMON_PIDFILE" \
            "$SUPERVISOR_MONITOR_PIDFILE" "$CHILD_PIDFILE" \
            "$SERVICE_SCRIPT" "$DVTWS_BIN" "$SUPERVISOR_LOG" || return 70
    fi
    shared_apply_reviewed_legacy_attest_service "$_review_id" \
        "$_review_base" "$_review_candidate" 1 || return 70
    # Root FD9 CLI rechecks sealed bundle, operation ID and phase.
    "${PYTHON_RUNTIME}" "$BACKEND_DIR/shared_apply_operation.py" \
        finish-reviewed-legacy "$_review_id" || return 70
    printf 'reviewed-legacy-restored=%s\n' "$_review_id"
}

shared_apply_status_observe_service()
{
    _status_python="${PYTHON_RUNTIME}"
    _status_inspector="${BACKEND_DIR}/voice_live_inspect.py"
    [ -x "$_status_python" ] && [ -r "$_status_inspector" ] || return 69
    if _status_json=$("$_status_python" "$_status_inspector" 2>/dev/null); then
        _status_rc=0
    else
        _status_rc=$?
    fi
    case "$_status_rc" in 0|2) ;; *) return 69 ;; esac
    _status_state=$(printf '%s\n' "$_status_json" | "$_status_python" -c '
import json, sys
try:
    x = json.load(sys.stdin)
except (TypeError, ValueError):
    sys.exit(69)
if not isinstance(x, dict) or x.get("source") != "native-common":
    sys.exit(69)
s = x.get("state")
if s not in ("ready", "stopped"):
    sys.exit(69)
print(s)
' 2>/dev/null) || return 69
    case "$_status_state:$_status_rc" in
        ready:0|stopped:2) printf '%s\n' "$_status_state" ;;
        *) return 69 ;;
    esac
}

shared_apply_status_service()
{
    if shared_apply_has_record_service; then
        _status_owner=$(shared_apply_inspect_service) || {
            echo "zapret is in an incomplete runtime state"
            return 2
        }
        case "$_status_owner" in
            committed\ *)
                _status_verified=$(shared_apply_status_observe_service) || {
                    echo "zapret is in an incomplete runtime state"
                    return 2
                }
                case "$_status_verified" in
                    ready) echo "zapret is running"; return 0 ;;
                    stopped) echo "zapret is not running"; return 1 ;;
                    *) echo "zapret is in an incomplete runtime state"; return 2 ;;
                esac
                ;;
            none|restored) ;;
            *) echo "zapret is in an incomplete runtime state"; return 2 ;;
        esac
    fi
    if [ -e "$ACTIVE_DIR/voice-plan.json" ] ||
       [ -L "$ACTIVE_DIR/voice-plan.json" ]; then
        echo "zapret is in an incomplete runtime state"
        return 2
    fi
    orchestrator_native_status \
        "$CHILD_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" \
        "$RULE_BASE" "$RULE_MAX" "$ACTIVE_DIR"
}

# The historical configctl names now select Telegram in the SAME native
# shared Apply transaction, under the ORIGINAL caller's FD9. The root PHP
# request worker loads locked Config and preserves all other Voice fields.
telegram_voice_compat_apply_service()
{
    [ "$#" -eq 1 ] || return 64
    case "$1" in enable|disable) ;; *) return 64 ;; esac
    preflight_shared_apply_journal common-apply || return 69
    shared_apply_require_tools || return 69
    # Always forget the previous shell invocation's shared owner first.
    _compat_owner=
    if shared_apply_has_record_service; then
        _compat_owner=$(shared_apply_inspect_service) || return 69
        case "$_compat_owner" in committed\ *|none|restored) ;; *) return 69 ;; esac
    fi
    if [ -e "$ACTIVE_DIR/voice-plan.json" ] ||
       [ -L "$ACTIVE_DIR/voice-plan.json" ]; then
        case "${_compat_owner:-}" in committed\ *) ;; *) return 69 ;; esac
    fi
    _compat_encoded=$(/usr/local/bin/php \
        "$SCRIPT_DIR/shared_apply_request.php" telegram-envelope "$1") || return 69
    case "$_compat_encoded" in ""|*[!A-Za-z0-9_-]*) return 69 ;; esac
    shared_apply_run_service voice "$_compat_encoded"
}

# Preserve the old key names while reporting the *real*, already-sealed
# native Telegram profile. Read-only Config preference and runtime witness
# must agree bit-for-bit before this command may claim effective=on.
telegram_voice_native_status_service()
{
    shared_apply_require_tools || return 2
    [ -x "${PYTHON_RUNTIME}" ] || return 2
    _compat_saved=$(/usr/local/bin/php \
        "$SCRIPT_DIR/shared_apply_request.php" telegram-saved) || return 2
    _compat_requested=$(printf '%s\n' "$_compat_saved" |
        shared_apply_json_field '.requested|select(.=="on" or .=="off")') || return 2
    _compat_digest=$(printf '%s\n' "$_compat_saved" |
        shared_apply_json_field '.snapshot|select(test("^[a-f0-9]{64}$"))') || return 2
    if _compat_report=$("${PYTHON_RUNTIME}" \
        "$BACKEND_DIR/voice_live_inspect.py" 2>/dev/null); then
        _compat_rc=0
    else
        _compat_rc=$?
    fi
    case "$_compat_rc" in 0|2) ;; *) return 2 ;; esac
    _compat_state=$(printf '%s\n' "$_compat_report" |
        shared_apply_json_field '.state|select(.=="ready" or .=="stopped")') || return 2
    _compat_source=$(printf '%s\n' "$_compat_report" |
        shared_apply_json_field '.source|select(.=="native-common")') || return 2
    _compat_runtime_digest=$(printf '%s\n' "$_compat_report" |
        shared_apply_json_field '.config_digest|select(test("^[a-f0-9]{64}$"))') || return 2
    [ "$_compat_digest" = "$_compat_runtime_digest" ] || return 2
    case "$_compat_state:$_compat_rc" in ready:0|stopped:2) ;; *) return 2 ;; esac
    _compat_profile=$(printf '%s\n' "$_compat_report" |
        shared_apply_json_field '
            if .runtime.services.telegram.configured == true then "on"
            elif .runtime.services.telegram.configured == false then "off"
            else empty end') || return 2
    [ "$_compat_requested" = "$_compat_profile" ] || return 2
    _compat_revision=none
    _compat_ports=none
    _compat_wan=none
    _compat_entries=0
    _compat_rule=unavailable
    _compat_rule_packets=unavailable
    _compat_rule_bytes=unavailable
    if [ "$_compat_profile" = on ]; then
        _compat_revision=$(printf '%s\n' "$_compat_report" |
            shared_apply_json_field '.runtime.services.telegram.profile_revision|
                                     select(test("^[a-f0-9]{12}$"))') || return 2
        _compat_ports=$(printf '%s\n' "$_compat_report" |
            shared_apply_json_field '.runtime.services.telegram.udp_ports|
                                     select(test("^[0-9,-]+$"))') || return 2
        _compat_wan=$(printf '%s\n' "$_compat_report" |
            shared_apply_json_field '.runtime.services.telegram.wan|
                                     select(test("^[A-Za-z][A-Za-z0-9_.:-]{0,63}$"))') || return 2
        _compat_entries=$(printf '%s\n' "$_compat_report" |
            shared_apply_json_field '.runtime.services.telegram.ipset_entries|
                                     select(type=="number" and .>=1 and .<=4096)') || return 2
        if [ "$_compat_state" = ready ]; then
            _compat_rule=$(printf '%s\n' "$_compat_report" |
                shared_apply_json_field '.runtime.services.telegram.rule|
                                         select(type=="number" and .>=1 and .<=65534)') || return 2
            _compat_rule_packets=$(printf '%s\n' "$_compat_report" |
                shared_apply_json_field '.runtime.services.telegram.rule_packets|
                                         select(type=="number" and .>=0)' ||
                printf 'unavailable\n')
            _compat_rule_bytes=$(printf '%s\n' "$_compat_report" |
                shared_apply_json_field '.runtime.services.telegram.rule_bytes|
                                         select(type=="number" and .>=0)' ||
                printf 'unavailable\n')
        fi
    fi
    _compat_effective=off
    _compat_table_present=no
    _compat_table_entries=0
    _compat_service=stopped
    if [ "$_compat_state" = ready ]; then
        _compat_service=running
        if [ "$_compat_profile" = on ]; then
            _compat_effective=on
            _compat_table_present=yes
            _compat_table_entries=$_compat_entries
        fi
    fi
    printf '%s\n' \
        "telegram_voice_poc.requested=$_compat_requested" \
        "telegram_voice_poc.effective=$_compat_effective" \
        "telegram_voice_poc.service=$_compat_service" \
        "telegram_voice_poc.active_profile=$_compat_profile" \
        "telegram_voice_poc.strategy=voice-telegram@$_compat_revision" \
        "telegram_voice_poc.scope=$_compat_ports" \
        "telegram_voice_poc.table=zapret2_voice_telegram" \
        "telegram_voice_poc.table_present=$_compat_table_present" \
        "telegram_voice_poc.table_entries=$_compat_table_entries" \
        "telegram_voice_poc.stage_table=zapret2_voice_telegram_stage" \
        "telegram_voice_poc.stage_table_present=no" \
        "telegram_voice_poc.rule=$_compat_rule" \
        "telegram_voice_poc.rule_packets=$_compat_rule_packets" \
        "telegram_voice_poc.rule_bytes=$_compat_rule_bytes" \
        "telegram_voice_poc.source=native-common" \
        "telegram_voice_poc.wan=$_compat_wan" \
        "telegram_voice_poc.udp_ports=$_compat_ports" \
        "telegram_voice_poc.profile_revision=$_compat_revision"
    if [ "$_compat_requested" = on ] && [ "$_compat_effective" != on ]; then
        return 2
    fi
    return 0
}

telegram_voice_compat_status_service()
{
    if shared_apply_has_record_service; then
        _compat_status_owner=$(shared_apply_inspect_service) || return 2
        case "$_compat_status_owner" in
            committed\ *) telegram_voice_native_status_service; return $? ;;
            none|restored) ;;
            *) echo "telegram_voice_poc.service=incomplete"; return 2 ;;
        esac
    fi
    if [ -e "$ACTIVE_DIR/voice-plan.json" ] ||
       [ -L "$ACTIVE_DIR/voice-plan.json" ]; then
        echo "telegram_voice_poc.service=incomplete"
        return 2
    fi
    # Native saved Config and shared Apply are the sole preference sources.
    telegram_voice_native_status_service
}


# The same original FD9 owner prepares and finishes package replacement.
# Native pkg runs only after its lock is released, so hooks can acquire FD9.
pkg_update_prepare_service()
{
    [ "$#" -eq 4 ] || return 64
    [ ! -e "${PKG_UPDATE_RECORD}" ] && [ ! -L "${PKG_UPDATE_RECORD}" ] ||
        return 69
    [ ! -e "${PKG_UPDATE_RESTART_MARKER}" ] &&
        [ ! -e "${PKG_UPDATE_LEGACY_MARKER}" ] || {
        echo "ERROR: prior pkg restart marker needs review" >&2
        return 69
    }
    shared_apply_status_service >/dev/null 2>&1
    _pkg_prev_rc=$?
    case "${_pkg_prev_rc}" in
        0) _pkg_prev_running=running ;;
        1) _pkg_prev_running=stopped ;;
        *) echo "ERROR: protected package update refuses incomplete owner" >&2
           return 69 ;;
    esac
    if [ "${_pkg_prev_running}" = running ]; then
        # The protected updater stops the old service BEFORE pkg invokes the
        # incoming PRE_INSTALL hook. Guard the same IPFW policy here too, while
        # original FD9 is held, before creating a prepared record or stopping.
        # Never classify/delete a rule 65534 (or touch 65535) by its expression.
        _pkg_ipfw_policy=$(/sbin/sysctl -n net.inet.ip.fw.default_to_accept 2>/dev/null)
        _pkg_ipfw_policy_rc=$?
        if [ "${_pkg_ipfw_policy_rc}" -eq 0 ]; then
            if [ "${_pkg_ipfw_policy}" != "1" ]; then
                echo "ERROR: protected pkg update refuses IPFW default_to_accept != 1 before Stop; firewall unchanged" >&2
                return 69
            fi
        elif ! shared_apply_ipfw_kernel_absent_service; then
            echo "ERROR: protected pkg update cannot attest compatible IPFW policy before Stop" >&2
            return 69
        fi
    fi
    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" record \
        "$2" "$3" "$4" "${_pkg_prev_running}" || return 69
    if [ "${_pkg_prev_running}" = running ]; then
        # The live original common/Voice generation has its own complete
        # owner, observer retirement and IPFW proof. Never call legacy Stop.
        _pkg_current_owner=$(ordinary_service_owner_service package) || return 69
        if [ "$_pkg_current_owner" != legacy ]; then
            case "${_pkg_current_owner}" in
                committed\ *) shared_apply_stop_service "${_pkg_current_owner}" || return 70 ;;
                *) return 69 ;;
            esac
        else
            stop_service || return 70
        fi
    fi
    shared_apply_status_service >/dev/null 2>&1
    [ "$?" -eq 1 ] || {
        echo "ERROR: original runtime did not reach verified STOPPED" >&2
        return 70
    }
    if [ "${_pkg_prev_running}" = running ]; then
        mkdir -p /var/run/zapret2-restyle || return 70
        : > "${PKG_UPDATE_RESTART_MARKER}" || return 70
    fi
    echo "zapret-pkg-update-prepared=1"
    return 0
}

pkg_update_postinstall_service()
{
    [ "$#" -eq 1 ] || return 64
    # The real native POST_INSTALL hook runs outside FD9, then re-enters
    # the ONE installed service owner. No separate witness or pkg interceptor.
    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py"         postinstall-attest || return 69
    printf 'zapret-pkg-postinstall-attested=1\n'
}

pkg_update_continue_prepare_service()
{
    [ "$#" -eq 5 ] || return 64
    # Explicit failed-restore continuation only. Never start the old package
    # or graft source files to make its status agree with a new generation.
    shared_apply_status_service >/dev/null 2>&1
    [ "$?" -eq 1 ] || return 69
    _pkg_continue_owner=$(shared_apply_inspect_service) || return 69
    case "${_pkg_continue_owner}" in
        committed\ *) ;;
        *) return 69 ;;
    esac
    # The previous generation must already have completed its original
    # native retirement. No Stop/ACK/Config writer is introduced here.
    _pkg_continue_retired=$("${PYTHON_RUNTIME}" \
        "${BACKEND_DIR}/auto_detect_minute.py" --retired-ready) || return 69
    case "${_pkg_continue_retired}" in
        auto-detect-retire=ready) ;;
        *) return 69 ;;
    esac
    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" \
        continue-record "$2" "$3" "$4" "$5"
}

pkg_update_finish_service()
{
    [ "$#" -eq 3 ] || return 64
    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" verify \
        "$2" "$3" || return 69
    _pkg_prior=$("${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" previous \
        "$2" "$3") || return 69
    case "${_pkg_prior}" in running|stopped) ;; *) return 69 ;; esac
    shared_apply_status_service >/dev/null 2>&1
    [ "$?" -eq 1 ] || {
        echo "ERROR: successor not verified stopped before guarded restore" >&2
        return 69
    }
    if [ "${_pkg_prior}" = running ]; then
        # Restore uses the same WAN-first rule as ordinary Start.
        wan_first_service require || return 69
        extra_resources_block_pending_start_service || return 69
        _pkg_new_owner=$(ordinary_service_owner_service package) || return 69
        if [ "$_pkg_new_owner" != legacy ]; then
            case "${_pkg_new_owner}" in
                committed\ *) shared_apply_boot_service "${_pkg_new_owner}" start || {
                    # Original Start-mode gate is mandatory for bound Auto:
                    # verified STOPPED -> one linked saved Start, never a
                    # historical Boot bypass or legacy process fallback.
                    # Keep the exact existing failure stage/record for review.
                    # Fixed diagnostic only; never expose saved Config or shell trace.
                    echo "pkg-update-finish-failed=boot" >&2
                    return 70
                } ;;
                *) return 69 ;;
            esac
        else
            start_service || {
                # Only this original failed Start action may identify the stage.
                echo "pkg-update-finish-failed=start" >&2
                return 70
            }
        fi
        shared_apply_status_service >/dev/null 2>&1
        [ "$?" -eq 0 ] || {
            echo "ERROR: successor did not reach verified RUNNING" >&2
            # No claim about process exit, actual engine state or child rc.
            echo "pkg-update-finish-failed=verify" >&2
            return 70
        }
    fi
    # Do not clear durable blocking state on failed marker removal.
    rm -f "${PKG_UPDATE_RESTART_MARKER}" "${PKG_UPDATE_LEGACY_MARKER}" ||
        return 70
    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" complete \
        "$2" "$3" || return 70
    echo "zapret-pkg-update-committed=1"
    return 0
}

shared_apply_first_running_base_stop_service()
{
    # Private joined child of the original FD9 + native Config FD4 owner.
    # Both variants share exactly one process-only Stop boundary.
    _first_stop_scope=first-running-base
    if [ "${1:-}" = --inert-remove ]; then
        shift
        _first_stop_scope=inert-remove-pending
    fi
    [ "$#" -eq 2 ] || [ "$#" -eq 3 ] || return 64
    if [ "$#" -eq 3 ]; then
        [ "$3" = --inherited-queue ] || return 64
    fi
    case "$1" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#1}" -eq 32 ] || return 64
    case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#2}" -eq 64 ] || return 64
    [ -x "$PYTHON_RUNTIME" ] || return 69
    _first_stop_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
        "guard-$_first_stop_scope-shell" "$@") || return 70
    case "$_first_stop_guard" in "$_first_stop_scope-shell=qualified:"*:*) ;; *) return 70 ;; esac
    _first_stop_pids=${_first_stop_guard#"$_first_stop_scope-shell=qualified:"}
    case "$_first_stop_pids" in *:*:*) return 70 ;; esac
    _first_stop_child=${_first_stop_pids%%:*}
    _first_stop_monitor=${_first_stop_pids#*:}
    for _first_stop_pid in "$_first_stop_child" "$_first_stop_monitor"; do
        case "$_first_stop_pid" in ""|*[!0-9]*) return 70 ;; esac
        [ "$_first_stop_pid" -gt 1 ] 2>/dev/null || return 70
    done
    [ "$_first_stop_child" != "$_first_stop_monitor" ] || return 70
    [ "$(common_pidfile_read "$CHILD_PIDFILE")" = "$_first_stop_child" ] || return 70
    [ "$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE")" = "$_first_stop_monitor" ] || return 70
    # Close the original guard-to-signal window: reattest birth/argv/kernel.
    _first_stop_immediate=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
        "guard-$_first_stop_scope-shell" "$@") || return 70
    [ "$_first_stop_immediate" = "$_first_stop_guard" ] || return 70
    # Only the original service Stop helpers send signals, never this Python guard.
    orchestrator_stop_processes "$SUPERVISOR_DAEMON_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" \
        "$CHILD_PIDFILE" 5 || return 70
    _first_stop_after=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
        "guard-$_first_stop_scope-stopped" "$@") || return 70
    [ "$_first_stop_after" = "$_first_stop_scope-stopped=qualified" ] || return 70
    printf '%s\n' "$_first_stop_scope-physical=stopped"
}

service_dispatch()
{
    case "${1:-}" in
        start)
            start_service
            ;;
        stop)
            stop_service
            ;;
        restart)
            reconfigure_service
            ;;
        auto-detect-minute)
            # Existing FD9 is inherited by the Python child. Never detach,
            # stop dvtws2, acquire another lifecycle lock or start an engine.
            [ "$#" -eq 1 ] || return 64
            "$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_minute.py"
            ;;
        auto-restart-tick)
            shared_apply_auto_restart_tick_service "${2:-}"
            ;;
        pkg-update-prepare)
            pkg_update_prepare_service "$@"
            ;;
        pkg-update-postinstall)
            pkg_update_postinstall_service "$@"
            ;;
        pkg-update-continue-prepare)
            pkg_update_continue_prepare_service "$@"
            ;;
        pkg-update-finish)
            pkg_update_finish_service "$@"
            ;;
        status)
            shared_apply_status_service
            ;;
        telegram-voice-enable)
            telegram_voice_compat_apply_service enable
            ;;
        telegram-voice-disable)
            telegram_voice_compat_apply_service disable
            ;;
        telegram-voice-status)
            telegram_voice_compat_status_service
            ;;
        reconfigure)
            reconfigure_service
            ;;
        shared-apply-recover-reviewed-legacy)
            shared_apply_recover_reviewed_legacy_service
            ;;
        shared-apply-recover-reviewed-native)
            shared_apply_recover_reviewed_native_service
            ;;
        shared-apply-wan)
            shared_apply_wan_save_service "${2:-}"
            ;;
        shared-apply-run)
            shared_apply_run_service "${2:-}" "${3:-}"
            ;;
        shared-apply-execute)
            shared_apply_execute_service "${2:-}" "${3:-}"
            ;;
        shared-apply-build)
            shared_apply_build_service "${2:-}"
            ;;
        shared-apply-prepare)
            shared_apply_prepare_service "${2:-}"
            ;;
        shared-apply-saved-start-bind)
            [ "$#" -eq 2 ] || return 64
            shared_apply_saved_start_bind_service "$2"
            ;;
        shared-apply-record)
            shift
            shared_apply_record_service "$@"
            ;;
        shared-apply-first-running-base-physical|shared-apply-inert-remove-stop-physical)
            # Never acquire a second FD9 or allow unbound public Stop.
            [ "$#" -eq 3 ] || [ "$#" -eq 4 ] || return 64
            _first_stop_action="$1"
            shift
            if [ "$_first_stop_action" = shared-apply-inert-remove-stop-physical ]; then
                shared_apply_first_running_base_stop_service --inert-remove "$@"
            else
                shared_apply_first_running_base_stop_service "$@"
            fi
            ;;
        shared-apply-saved-start-physical|shared-apply-changed-auto-physical|shared-apply-auto-remove-recovery-physical|shared-apply-auto-remove-cold-physical)
            # Private inherited FD9/FD3/FD4 only, never acquire another lock.
            [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ] || return 64
            case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#2}" -eq 32 ] || return 64
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 64 ] || return 64
            [ -x "$PYTHON_RUNTIME" ] || return 69
            _s11_guard_verb=guard-saved-start-shell
            _s11_guard_expected=saved-start-shell=qualified
            case "$1" in
                shared-apply-changed-auto-physical) _s11_guard_verb=guard-changed-auto-shell ;;
                shared-apply-auto-remove-cold-physical)
                    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
                    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 69
                    _s11_guard_verb=guard-auto-remove-cold-shell
                    _s11_guard_expected=auto-remove-cold-shell=claimed ;;
                shared-apply-auto-remove-recovery-physical)
                    [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
                    [ "${EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE:-0}" = 1 ] || return 69
                    _s11_guard_verb=guard-auto-remove-recovery-shell
                    _s11_guard_expected=auto-remove-recovery-shell=claimed ;;
            esac
            _s11_physical_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                "$_s11_guard_verb" "$2" "$3" "$4" "$5") || return 69
            [ "$_s11_physical_guard" = "$_s11_guard_expected" ] || return 69
            _s11_physical_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
            # Same original actuator and launcher; native child must not
            # inherit Config FD4. FD3/FD9 are closed by existing launcher.
            if apply_runtime_activate "/var/db/zapret2/shared-work/$2/release" 1 "$2" "$3" "$5" >/dev/null 4<&-; then
                :
            else
                _s11_activation_rc=$?
                # The existing actuator owns these fixed causes. Preserve
                # its rc before another command; it is NOT dvtws2's exit code.
                case "${APPLY_ACTIVATION_STEP:-}:${_s11_activation_rc}:${APPLY_EARLY_ENGINE_FAILURE:-}:${APPLY_IPFW_ATTACH_FAILURE:-}" in
                    D16:1:no-live-pid:|D16:70:no-live-pid:|D16:1:stability-unverified:|D16:70:stability-unverified:)
                        if [ "$1" = shared-apply-saved-start-physical ]; then
                            case "${APPLY_EARLY_ENGINE_STDERR_CODE:-}" in
                                hostlists-load|ipset-load|out-of-memory|divert4-address-in-use|\
                                divert4-permission-denied|divert4-operation-not-permitted)
                                    printf 'saved-start-physical=failed:D16:%s:%s:stderr=%s\n' \
                                        "$_s11_activation_rc" "$APPLY_EARLY_ENGINE_FAILURE" "$APPLY_EARLY_ENGINE_STDERR_CODE" ;;
                                *) printf 'saved-start-physical=failed:D16:%s:%s\n' "$_s11_activation_rc" "$APPLY_EARLY_ENGINE_FAILURE" ;;
                            esac
                        else
                            printf 'saved-start-physical=failed:D16:%s:%s\n' "$_s11_activation_rc" "$APPLY_EARLY_ENGINE_FAILURE"
                        fi ;;
                    D17:1::rule-add-rejected)
                        # Only this joined saved Start parser accepts the
                        # optional diagnostic; other resource/changed routes
                        # retain their original exact protocol.
                        if [ "$1" = shared-apply-saved-start-physical ]; then
                            case "${APPLY_IPFW_ATTACH_STDERR_CODE:-}" in
                                invalid-argument|operation-not-permitted|permission-denied|\
                                no-buffer-space|out-of-memory|file-exists|no-such-process)
                                    printf 'saved-start-physical=failed:D17:1:rule-add-rejected:stderr=%s\n' \
                                        "$APPLY_IPFW_ATTACH_STDERR_CODE" ;;
                                *) printf '%s\n' saved-start-physical=failed:D17:1:rule-add-rejected ;;
                            esac
                        else
                            printf '%s\n' saved-start-physical=failed:D17:1:rule-add-rejected
                        fi ;;
                    *) printf '%s\n' saved-start-physical=failed ;;
                esac
                # Preserve the existing joined coordinator's failure rc.
                return 70
            fi
            [ "$APPLY_PHASE" = activated ] &&
            [ "$APPLY_NEW_RUNNING" = 1 ] && [ "$APPLY_OLD_RUNNING" = 0 ] &&
            [ "$APPLY_IPFW_INSTALLED" = 1 ] &&
            [ "$APPLY_BACKUP" = "$_s11_physical_backup" ] &&
            [ "$APPLY_OLD" = - ] && [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 70
            printf '%s\n' saved-start-physical=activated
            ;;
        shared-apply-stopped-bound-restore-physical|shared-apply-changed-auto-restore-physical|shared-apply-running-bound-restore-physical)
            # Original inherited FD9 and FD4, exact base Config witness and
            # durable staged receipt. No new Stop/Start executor.
            case "${4:-}" in
                --found-quiesce-fd=5|--found-quiesce-fd=6|--found-quiesce-fd=7|--found-quiesce-fd=8)
                    case "$1" in
                        shared-apply-running-bound-restore-physical)
                            [ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ]; } || return 64
                            _found_quiet_kind=running ;;
                        shared-apply-stopped-bound-restore-physical)
                            [ "$#" -eq 4 ] || return 64
                            _found_quiet_kind=stopped ;;
                        *) return 64 ;;
                    esac
                    case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
                    case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
                    [ "${#2}" -eq 32 ] && [ "${#3}" -eq 64 ] && [ -x "$PYTHON_RUNTIME" ] || return 64
                    _found_quiet_fd="${4##*=}"
                    _found_quiet_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                        "guard-$_found_quiet_kind-found-quiesce-shell" "$2" "$3" "--found-fd=$_found_quiet_fd" ${5:+"$5"}) || return 69
                    case "$_found_quiet_guard" in
                        "$_found_quiet_kind-bound-found-quiesce="prior:quiet|"$_found_quiet_kind-bound-found-quiesce="prior:running|\
                        "$_found_quiet_kind-bound-found-quiesce="staged:quiet|"$_found_quiet_kind-bound-found-quiesce="staged:running) ;;
                        "$_found_quiet_kind-bound-found-quiesce="prior:engine-only:*|"$_found_quiet_kind-bound-found-quiesce="staged:engine-only:*)
                            _found_engine_pin="${_found_quiet_guard#*:engine-only:}"
                            _found_engine_pid="${_found_engine_pin%%:*}"
                            _found_engine_birth="${_found_engine_pin#*:}"
                            case "$_found_engine_pid" in ""|*[!0-9]*) return 69 ;; esac
                            [ "${#_found_engine_pid}" -le 10 ] && [ "$_found_engine_pid" -gt 1 ] &&
                                [ "$_found_engine_birth" != "$_found_engine_pin" ] && [ -n "$_found_engine_birth" ] || return 69 ;;
                        *) return 69 ;;
                    esac
                    case "$_found_quiet_fd" in
                        5) exec 5<&- ;; 6) exec 6<&- ;; 7) exec 7<&- ;; 8) exec 8<&- ;;
                    esac
                    apply_runtime_clear
                    APPLY_PHASE=installed; APPLY_CANDIDATE="/var/db/zapret2/shared-work/$2/release"
                    APPLY_BACKUP="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
                    APPLY_NEW="$ACTIVE_DIR"; APPLY_NEW_RUNNING=1
                    if [ "$_found_quiet_kind" = running ]; then
                        APPLY_OLD="$APPLY_BACKUP"; APPLY_OLD_RUNNING=1
                    else
                        # Prior tree may describe enabled rules, but the prior
                        # physical owner was STOPPED. Roll back to empty IPFW.
                        APPLY_OLD=-; APPLY_OLD_RUNNING=0
                    fi
                    case "$_found_quiet_guard" in *staged:*) APPLY_IPFW_INSTALLED=1 ;; esac
                    case "$_found_quiet_guard" in
                        *:quiet) apply_runtime_restore_quiesce candidate-quiescent >/dev/null 3<&- 4<&- || return 70 ;;
                        *:running) apply_runtime_restore_quiesce >/dev/null 3<&- 4<&- || return 70 ;;
                        *:engine-only:*) apply_runtime_restore_quiesce candidate-engine-only "$_found_engine_pid" "$_found_engine_birth" >/dev/null 3<&- 4<&- || return 70 ;;
                    esac
                    printf '%s\n' "$_found_quiet_kind-bound-found-physical=quiescent"
                    return 0
                    ;;
                --found-fd=5|--found-fd=6|--found-fd=7|--found-fd=8)
                    [ "$1" = shared-apply-running-bound-restore-physical ] || return 64
                    # Original parent retains the one P2 OFD through this
                    # joined D15 rollback. The guard checks it, not a token.
                    [ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ]; } || return 64
                    case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
                    [ "${#2}" -eq 32 ] || return 64
                    case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
                    [ "${#3}" -eq 64 ] || return 64
                    [ -x "$PYTHON_RUNTIME" ] || return 69
                    _running_restore_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                        guard-running-bound-restore-shell "$2" "$3" "$4" ${5:+"$5"}) || return 69
                    [ "$_running_restore_guard" = running-bound-restore-shell=quiescent ] || return 69
                    # Never inherit the GUI lock into the engine/supervisor.
                    # Closing this copy leaves the original parent locked.
                    case "$4" in
                        --found-fd=5) exec 5<&- ;;
                        --found-fd=6) exec 6<&- ;;
                        --found-fd=7) exec 7<&- ;;
                        --found-fd=8) exec 8<&- ;;
                    esac
                    apply_runtime_clear
                    APPLY_PHASE=installed
                    APPLY_CANDIDATE="/var/db/zapret2/shared-work/$2/release"
                    APPLY_BACKUP="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
                    APPLY_OLD="$APPLY_BACKUP"
                    APPLY_OLD_RUNNING=1
                    APPLY_NEW_RUNNING=1
                    APPLY_NEW=-
                    apply_runtime_restore quiescent >/dev/null 3<&- 4<&- || return 70
                    [ "$APPLY_PHASE" = idle ] || return 70
                    printf '%s\n' running-bound-physical=restored
                    return 0
                    ;;
            esac
            if [ "$1" != shared-apply-running-bound-restore-physical ]; then
                [ "$#" -eq 3 ] || { [ "$#" -eq 4 ] && [ "$4" = --inherited-queue ]; } || return 64
                case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
                [ "${#2}" -eq 32 ] || return 64
                case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
                [ "${#3}" -eq 64 ] || return 64
                [ -x "$PYTHON_RUNTIME" ] || return 69
                _stopped_restore_verb=guard-stopped-bound-restore-shell
                if [ "$1" = shared-apply-changed-auto-restore-physical ]; then
                    [ "$#" -eq 4 ] && [ "$4" = --inherited-queue ] || return 64
                    _stopped_restore_verb=guard-changed-auto-restore-shell
                fi
                _stopped_restore_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                    "$_stopped_restore_verb" "$2" "$3" ${4:+--inherited-queue}) || return 69
                [ "$_stopped_restore_guard" = stopped-bound-restore-shell=qualified ] || return 69
                apply_runtime_clear
                APPLY_PHASE=activated
                APPLY_CANDIDATE="/var/db/zapret2/shared-work/$2/release"
                APPLY_BACKUP="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
                APPLY_OLD=-
                APPLY_OLD_RUNNING=0
                APPLY_NEW_RUNNING=1
                APPLY_NEW="$ACTIVE_DIR"
                APPLY_IPFW_INSTALLED=1
                apply_runtime_restore >/dev/null 3<&- 4<&- || return 70
                [ "$APPLY_PHASE" = idle ] || return 70
                printf '%s\n' stopped-bound-physical=restored
                return 0
            fi
            [ "$#" -eq 3 ] || { [ "$#" -eq 4 ] && [ "$4" = --inherited-queue ]; } || return 64
            case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#2}" -eq 32 ] || return 64
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 64 ] || return 64
            [ -x "$PYTHON_RUNTIME" ] || return 69
            _running_restore_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                guard-running-bound-restore-shell "$2" "$3" ${4:+"$4"}) || return 69
            apply_runtime_clear
            case "$_running_restore_guard" in
                running-bound-restore-shell=1) APPLY_NEW_RUNNING=1; APPLY_NEW="$ACTIVE_DIR" ;;
                running-bound-restore-shell=0) APPLY_NEW_RUNNING=0; APPLY_NEW=- ;;
                *) return 69 ;;
            esac
            APPLY_PHASE=activated
            APPLY_CANDIDATE="/var/db/zapret2/shared-work/$2/release"
            APPLY_BACKUP="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
            APPLY_OLD="$APPLY_BACKUP"
            APPLY_OLD_RUNNING=1
            APPLY_IPFW_INSTALLED=1
            apply_runtime_restore >/dev/null 3<&- 4<&- || return 70
            [ "$APPLY_PHASE" = idle ] || return 70
            printf '%s\n' running-bound-physical=restored
            ;;
        shared-apply-running-learning-d16)
            [ "$#" = 5 ] && [ "$5" = --inherited-queue ] && [ -x "$PYTHON_RUNTIME" ] || return 64
            case "$3$4" in *[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" = 32 ] && [ "${#4}" = 64 ] || return 64
            case "$2" in
                launch)
                    apply_runtime_original_launcher_once "$DVTWS_BIN" "$ACTIVE_DIR/dvtws.args" \
                        "$CHILD_PIDFILE" "$DVTWS_LOG" 5 "$3" "$4" --running-learning-d16 >/dev/null || return 70
                    printf '%s\n' running-learning-d16=launched ;;
                stop)
                    _learning_stop=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                        claim-running-learning-d16-shell stop "$3" "$4" --inherited-queue) || return 69
                    case "$_learning_stop" in stop=?*:?*) ;; *) return 70 ;; esac
                    _learning_stop="${_learning_stop#stop=}"
                    _learning_pid="${_learning_stop%%:*}"
                    case "$_learning_pid" in ""|*[!0-9]*) return 70 ;; esac
                    launcher_stop "$CHILD_PIDFILE" 5 classify-timeout "$_learning_pid" \
                        "${_learning_stop#*:}" >/dev/null 3<&- 4<&- || return 70
                    printf '%s\n' running-learning-d16=stopped ;;
                *) return 64 ;;
            esac
            ;;
        shared-apply-running-learning-d15)
            # Private D15 only. The original parent retains FD9/P2a/FD4;
            # no candidate launcher, producer or epoch may execute here.
            [ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ]; } || return 64
            case "$2" in prepare|restore) ;; *) return 64 ;; esac
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            case "$4" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 32 ] && [ "${#4}" -eq 64 ] && [ -x "$PYTHON_RUNTIME" ] || return 64
            _learning_d15_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                guard-running-learning-d15-shell "$2" "$3" "$4" ${5:+"$5"}) || return 69
            case "$_learning_d15_guard" in running-learning-d15-shell=*) ;; *) return 69 ;; esac
            _learning_d15_candidate="${_learning_d15_guard#*=}"
            case "$_learning_d15_candidate" in ""|*[!a-f0-9]*) return 69 ;; esac
            [ "${#_learning_d15_candidate}" -eq 64 ] || return 69
            apply_runtime_clear
            _learning_d15_release="/var/db/zapret2/shared-work/$3/release"
            _learning_d15_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$3"
            if [ "$2" = prepare ]; then
                apply_runtime_activate_prepare "$_learning_d15_release" 1 "$3" "$_learning_d15_candidate" \
                    >/dev/null 3<&- 4<&- || return 70
                [ "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:$APPLY_NEW" = installed:1:1:0:- ] &&
                    [ "$APPLY_BACKUP" = "$_learning_d15_backup" ] && [ "$APPLY_OLD" = "$APPLY_BACKUP" ] || return 70
                printf '%s\n' running-learning-d15=installed
            else
                APPLY_PHASE=installed; APPLY_CANDIDATE="$_learning_d15_release"
                APPLY_BACKUP="$_learning_d15_backup"; APPLY_OLD="$APPLY_BACKUP"
                APPLY_OLD_RUNNING=1; APPLY_NEW_RUNNING=1; APPLY_NEW=-
                apply_runtime_restore quiescent >/dev/null 3<&- 4<&- || return 70
                [ "$APPLY_PHASE" = idle ] || return 70
                printf '%s\n' running-learning-d15=restored
            fi
            ;;
        shared-apply-running-bound-physical)
            case "${4:-}" in
                --found-prepare-fd=5|--found-prepare-fd=6|--found-prepare-fd=7|--found-prepare-fd=8|\
                --found-fd=5|--found-fd=6|--found-fd=7|--found-fd=8)
                    [ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ]; } || return 64
                    case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
                    case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
                    [ "${#2}" -eq 32 ] && [ "${#3}" -eq 64 ] && [ -x "$PYTHON_RUNTIME" ] || return 64
                    _joined_found_fd="${4##*=}"
                    case "$4" in
                        --found-prepare-fd=*) _joined_found_verb=guard-running-found-prepare-shell; _joined_found_expected=prepared ;;
                        *) _joined_found_verb=claim-running-found-launch-shell; _joined_found_expected=claimed ;;
                    esac
                    _joined_found_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                        "$_joined_found_verb" "$2" "$3" "--found-fd=$_joined_found_fd" ${5:+"$5"}) || return 69
                    case "$_joined_found_guard" in
                        "running-bound-found-shell=$_joined_found_expected:"*) ;;
                        *) return 69 ;;
                    esac
                    _joined_found_digest="${_joined_found_guard#*:}"
                    case "$_joined_found_digest" in ""|*[!a-f0-9]*) return 69 ;; esac
                    [ "${#_joined_found_digest}" -eq 64 ] || return 69
                    # Parent still owns P2; never pass the borrowed copy or
                    # Config/P2a to a newly launched runtime/supervisor.
                    case "$_joined_found_fd" in
                        5) exec 5<&- ;; 6) exec 6<&- ;; 7) exec 7<&- ;; 8) exec 8<&- ;;
                    esac
                    apply_runtime_clear
                    _joined_found_release="/var/db/zapret2/shared-work/$2/release"
                    _joined_found_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
                    if [ "$_joined_found_expected" = prepared ]; then
                        apply_runtime_activate_prepare "$_joined_found_release" 1 "$2" "$_joined_found_digest" \
                            >/dev/null 3<&- 4<&- || return 70
                        [ "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:$APPLY_NEW" = installed:1:1:0:- ] &&
                            [ "$APPLY_BACKUP" = "$_joined_found_backup" ] && [ "$APPLY_OLD" = "$APPLY_BACKUP" ] || return 70
                        printf '%s\n' running-bound-found-physical=prepared
                    else
                        APPLY_PHASE=installed; APPLY_CANDIDATE="$_joined_found_release"
                        APPLY_BACKUP="$_joined_found_backup"; APPLY_OLD="$APPLY_BACKUP"
                        APPLY_OLD_RUNNING=1; APPLY_NEW_RUNNING=1; APPLY_NEW=-
                        apply_runtime_activate_finish joined-found "$_joined_found_release" 1 "$2" "$_joined_found_digest" \
                            >/dev/null 3<&- 4<&- || return 70
                        [ "$APPLY_PHASE:$APPLY_ACTIVATION_STEP:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = activated:D20:1:1:1 ] &&
                            [ "$APPLY_BACKUP" = "$_joined_found_backup" ] && [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 70
                        printf '%s\n' running-bound-found-physical=staged
                    fi
                    return 0
                    ;;
            esac
            # Original inherited FD9, Config FD4 and optional P2a FD3.
            [ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ]; } || return 64
            case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#2}" -eq 32 ] || return 64
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 64 ] || return 64
            case "$4" in 0|1) ;; *) return 64 ;; esac
            [ -x "$PYTHON_RUNTIME" ] || return 69
            printf '%s\n' S13_RUNNING_TRACE=SH01 >&2
            _running_bound_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                guard-running-bound-shell "$2" "$3" "$4" ${5:+"$5"}) || return 69
            [ "$_running_bound_guard" = running-bound-shell=qualified ] || return 69
            printf '%s\n' S13_RUNNING_TRACE=SH02 >&2
            _running_bound_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
            # One existing physical transaction. Never a Stop+Boot fallback.
            apply_runtime_activate "/var/db/zapret2/shared-work/$2/release" "$4" "$2" "$3" >/dev/null 3<&- 4<&- || {
                case "$APPLY_ACTIVATION_STEP" in
                    D14|D15|D16|D17|D18|D19|D20)
                        printf '%s\n' "S13_RUNNING_TRACE=SH${APPLY_ACTIVATION_STEP#D}" >&2 ;;
                esac
                return 70
            }
            printf '%s\n' S13_RUNNING_TRACE=SH03 >&2
            [ "$APPLY_PHASE" = activated ] &&
            [ "$APPLY_OLD_RUNNING" = 1 ] && [ "$APPLY_NEW_RUNNING" = "$4" ] &&
            [ "$APPLY_IPFW_INSTALLED" = 1 ] &&
            [ "$APPLY_BACKUP" = "$_running_bound_backup" ] &&
            [ "$APPLY_OLD" = "$_running_bound_backup" ] || return 70
            case "$4:$APPLY_NEW" in
                "1:$ACTIVE_DIR"|0:-) ;;
                *) return 70 ;;
            esac
            printf '%s\n' running-bound-physical=activated
            ;;
        shared-apply-stopped-bound-physical)
            case "${4:-}" in
                --found-fd=5|--found-fd=6|--found-fd=7|--found-fd=8)
                    [ "$#" -eq 4 ] || return 64
                    case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
                    case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
                    [ "${#2}" -eq 32 ] && [ "${#3}" -eq 64 ] && [ -x "$PYTHON_RUNTIME" ] || return 64
                    # The exact in-flight preimage arrives on stdin. The
                    # native guard consumes the ORIGINAL WAL claim once,
                    # after P2/Config/postimage and inert-owner readback.
                    _stopped_found_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                        claim-stopped-found-launch-shell "$2" "$3" "$4") || return 69
                    case "$_stopped_found_guard" in
                        stopped-bound-found-shell=claimed:*) ;;
                        *) return 69 ;;
                    esac
                    _stopped_found_digest="${_stopped_found_guard#*:}"
                    case "$_stopped_found_digest" in ""|*[!a-f0-9]*) return 69 ;; esac
                    [ "${#_stopped_found_digest}" -eq 64 ] || return 69
                    case "$4" in
                        --found-fd=5) exec 5<&- ;; --found-fd=6) exec 6<&- ;;
                        --found-fd=7) exec 7<&- ;; --found-fd=8) exec 8<&- ;;
                    esac
                    apply_runtime_clear
                    _stopped_found_release="/var/db/zapret2/shared-work/$2/release"
                    _stopped_found_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
                    APPLY_EXPECT_STOPPED=1 APPLY_EXPECT_SAVE_ONLY=0 \
                        apply_runtime_activate_prepare "$_stopped_found_release" 1 "$2" "$_stopped_found_digest" \
                        >/dev/null 3<&- 4<&- || return 70
                    [ "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:$APPLY_NEW:$APPLY_OLD" = installed:0:1:0:-:- ] &&
                        [ "$APPLY_BACKUP" = "$_stopped_found_backup" ] || return 70
                    # No ordinary abort: the attributed Found postimages
                    # still belong to this candidate. Joined recovery owns
                    # all partial physical results and the retained backup.
                    apply_runtime_activate_finish joined-stopped-found "$_stopped_found_release" 1 "$2" "$_stopped_found_digest" \
                        >/dev/null 3<&- 4<&- || return 70
                    [ "$APPLY_PHASE:$APPLY_ACTIVATION_STEP:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = activated:D20:0:1:1 ] &&
                        [ "$APPLY_BACKUP" = "$_stopped_found_backup" ] && [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 70
                    printf '%s\n' stopped-bound-found-physical=staged
                    return 0
                    ;;
            esac
            # Same original FD9/FD4 physical actuator, not public Start.
            [ "$#" -eq 4 ] || { [ "$#" -eq 5 ] && [ "$5" = --inherited-queue ]; } || return 64
            case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#2}" -eq 32 ] || return 64
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 64 ] || return 64
            case "$4" in 0|1) ;; *) return 64 ;; esac
            [ -x "$PYTHON_RUNTIME" ] || return 69
            printf '%s\n' S13_STOPPED_TRACE=SH01 >&2
            _stopped_bound_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                guard-stopped-bound-shell "$2" "$3" "$4" ${5:+--inherited-queue}) || {
                    printf '%s\n' S13_STOPPED_TRACE=SX01 >&2
                    return 69
                }
            [ "$_stopped_bound_guard" = stopped-bound-shell=qualified ] || {
                printf '%s\n' S13_STOPPED_TRACE=SX02 >&2
                return 69
            }
            printf '%s\n' S13_STOPPED_TRACE=SH02 >&2
            _stopped_bound_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$2"
            _stopped_bound_save=
            [ "$4" != 0 ] || _stopped_bound_save=1
            # The preceding native guard proves exact retired history
            # while borrowing the parent's P2a. Carry that SAME FD into
            # the original preflight when the active tree is retired Auto.
            # The inert idle-queue path keeps its original closed-FD call.
            _stopped_activation_rc=0
            if [ "$#" -eq 5 ] &&
               [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] &&
               [ ! -L "$ACTIVE_DIR/auto-detect-generation.json" ]; then
                if [ "$4" = 0 ]; then
                    APPLY_EXPECT_STOPPED=1 APPLY_EXPECT_SAVE_ONLY=1 \
                        apply_runtime_activate "/var/db/zapret2/shared-work/$2/release" "$4" "$2" "$3" --inherited-queue >/dev/null 4<&- ||
                        _stopped_activation_rc=$?
                else
                    APPLY_EXPECT_STOPPED=1 APPLY_EXPECT_SAVE_ONLY=0 APPLY_EXPECT_RETIRED_INERT_START=1 \
                        apply_runtime_activate "/var/db/zapret2/shared-work/$2/release" "$4" "$2" "$3" --inherited-queue >/dev/null 4<&- ||
                        _stopped_activation_rc=$?
                fi
            else
                APPLY_EXPECT_STOPPED=1 APPLY_EXPECT_SAVE_ONLY="$_stopped_bound_save" \
                    apply_runtime_activate "/var/db/zapret2/shared-work/$2/release" "$4" "$2" "$3" >/dev/null 3<&- 4<&- ||
                    _stopped_activation_rc=$?
            fi
            if [ "$_stopped_activation_rc" -ne 0 ]; then
                    # These are finite observations from the original
                    # actuator, not engine exit codes or recovery authority.
                    _stopped_diag_marker=
                    _stopped_diag_code=-
                    case "${APPLY_ACTIVATION_STEP:-}:${_stopped_activation_rc}:${APPLY_EARLY_ENGINE_FAILURE:-}:${APPLY_IPFW_ATTACH_FAILURE:-}" in
                        D16:1:no-live-pid:|D16:70:no-live-pid:)
                            _stopped_diag_marker=SX21 ;;
                        D16:1:stability-unverified:|D16:70:stability-unverified:)
                            _stopped_diag_marker=SX22 ;;
                        D17:1::rule-add-rejected)
                            _stopped_diag_marker=SX23 ;;
                        *)
                            case "$APPLY_ACTIVATION_STEP" in
                                D14|D15|D16|D17|D18|D19|D20)
                                    printf '%s\n' "S13_STOPPED_TRACE=SX${APPLY_ACTIVATION_STEP#D}" >&2 ;;
                                *) printf '%s\n' S13_STOPPED_TRACE=SX00 >&2 ;;
                            esac ;;
                    esac
                    if [ -n "$_stopped_diag_marker" ]; then
                        printf 'S13_STOPPED_TRACE=%s\n' "$_stopped_diag_marker" >&2
                        case "$_stopped_diag_marker" in
                            SX21|SX22)
                                case "${APPLY_EARLY_ENGINE_STDERR_CODE:-}" in
                                    hostlists-load|ipset-load|out-of-memory|divert4-address-in-use|\
                                    divert4-permission-denied|divert4-operation-not-permitted)
                                        _stopped_diag_code="$APPLY_EARLY_ENGINE_STDERR_CODE" ;;
                                esac ;;
                            SX23)
                                case "${APPLY_IPFW_ATTACH_STDERR_CODE:-}" in
                                    invalid-argument|operation-not-permitted|permission-denied|\
                                    no-buffer-space|out-of-memory|file-exists|no-such-process)
                                        _stopped_diag_code="$APPLY_IPFW_ATTACH_STDERR_CODE" ;;
                                esac ;;
                        esac
                        if [ "$4" = 1 ]; then
                            printf 'S13_STOPPED_DIAGNOSTIC=%s:%s:%s\n' \
                                "$_stopped_diag_marker" "$_stopped_activation_rc" "$_stopped_diag_code" >&2
                        fi
                    fi
                    return 70
            fi
            printf '%s\n' S13_STOPPED_TRACE=SH03 >&2
            [ "$APPLY_PHASE" = activated ] &&
            [ "$APPLY_OLD_RUNNING" = 0 ] && [ "$APPLY_NEW_RUNNING" = "$4" ] &&
            [ "$APPLY_IPFW_INSTALLED" = "$4" ] &&
            [ "$APPLY_BACKUP" = "$_stopped_bound_backup" ] &&
            [ "$APPLY_OLD" = - ] || {
                printf '%s\n' S13_STOPPED_TRACE=SX03 >&2
                return 70
            }
            case "$4:$APPLY_NEW" in
                "1:$ACTIVE_DIR"|0:-) ;;
                *) printf '%s\n' S13_STOPPED_TRACE=SX04 >&2; return 70 ;;
            esac
            printf '%s\n' stopped-bound-physical=activated
            ;;
        shared-apply-first-enabled-physical)
            # This private action is not part of the normal service lock
            # router; it REQUIRES original inherited FD9 and Config FD4.
            printf '%s\n' S10_FIRST_TRACE=D12 >&2
            [ "$#" -eq 4 ] || [ "$#" -eq 5 ] || return 64
            if [ "$#" -eq 5 ]; then
                [ "$5" = --inherited-queue ] || return 64
            fi
            case "$2" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#2}" -eq 32 ] || return 64
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 64 ] || return 64
            [ -x "$PYTHON_RUNTIME" ] || return 69
            shift
            _first_enabled_guard=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
                guard-first-enabled-shell "$@") || return 70
            [ "$_first_enabled_guard" = first-enabled-shell=qualified ] || return 70
            printf '%s\n' S10_FIRST_TRACE=D13 >&2
            # FD4 must not enter the long-lived engine/supervisor. The
            # original PHP parent still holds its Config flock, and both
            # original daemon launches already close the original FD9.
            # After shift: operation, candidate digest, WAN, optional queue.
            # Both physical variants use the same actuator. No other Start.
            if [ "$#" -eq 4 ]; then
                set -- "/var/db/zapret2/shared-work/$1/release" 1 "$1" "$2" "$4"
            else
                set -- "/var/db/zapret2/shared-work/$1/release" 1 "$1"
            fi
            _first_enabled_rc=0
            apply_runtime_activate "$@" >/dev/null 4<&- || _first_enabled_rc=$?
            if [ "$_first_enabled_rc" -ne 0 ]; then
                case "$APPLY_ACTIVATION_STEP" in
                    D14|D15|D16|D17|D18|D19|D20)
                        printf '%s\n' "S10_FIRST_TRACE=$APPLY_ACTIVATION_STEP" >&2 ;;
                esac
                # Only first inert physical failure. Auto retains its own
                # original recovery scope. Never forward raw engine stderr.
                if [ "$#" -eq 3 ]; then
                    _first_diag_code=-
                    case "${APPLY_ACTIVATION_STEP:-}:$_first_enabled_rc:${APPLY_EARLY_ENGINE_FAILURE:-}:${APPLY_IPFW_ATTACH_FAILURE:-}" in
                        D16:1:no-live-pid:|D16:70:no-live-pid:|D16:1:stability-unverified:|D16:70:stability-unverified:)
                            case "${APPLY_EARLY_ENGINE_STDERR_CODE:-}" in
                                hostlists-load|ipset-load|out-of-memory|divert4-address-in-use|divert4-permission-denied|divert4-operation-not-permitted)
                                    _first_diag_code="$APPLY_EARLY_ENGINE_STDERR_CODE" ;;
                            esac
                            printf 'S10_FIRST_DIAGNOSTIC=D16:%s:%s:%s\n' "$_first_enabled_rc" "$APPLY_EARLY_ENGINE_FAILURE" "$_first_diag_code" >&2 ;;
                        D17:1::rule-add-rejected)
                            case "${APPLY_IPFW_ATTACH_STDERR_CODE:-}" in
                                invalid-argument|operation-not-permitted|permission-denied|no-buffer-space|out-of-memory|file-exists|no-such-process)
                                    _first_diag_code="$APPLY_IPFW_ATTACH_STDERR_CODE" ;;
                            esac
                            printf 'S10_FIRST_DIAGNOSTIC=D17:1:rule-add-rejected:%s\n' "$_first_diag_code" >&2 ;;
                    esac
                fi
                return 70
            fi
            printf '%s\n' S10_FIRST_TRACE=D20 >&2
            [ "$APPLY_PHASE" = activated ] &&
            [ "$APPLY_NEW_RUNNING" = 1 ] && [ "$APPLY_OLD_RUNNING" = 0 ] &&
            [ "$APPLY_IPFW_INSTALLED" = 1 ] &&
            [ -z "$APPLY_BACKUP" ] && [ "$APPLY_OLD" = - ] &&
            [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 70
            printf '%s\n' first-enabled-physical=activated
            ;;
        extra-resources-preview-saved)
            extra_resources_preview_saved_service
            ;;
        extra-resources-native-audit)
            # Read-only, original FD9 and setup.lock, no configd/GUI action.
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
            STRATEGY_LAB_LIFECYCLE_OWNER=1
            export STRATEGY_LAB_LIFECYCLE_OWNER
            extra_resources_native_audit_service
            ;;
        extra-resources-remove-plan)
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
            [ -r "${SCRIPT_DIR}/extra_resources_operation.py" ] || return 69
            STRATEGY_LAB_LIFECYCLE_OWNER=1
            export STRATEGY_LAB_LIFECYCLE_OWNER
            "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/extra_resources_operation.py" plan
            ;;
        native-voice-lifecycle-inspect)
            native_voice_lifecycle_inspect_service
            ;;
        native-voice-candidate-preflight)
            native_voice_candidate_preflight_service
            ;;
        strategy-preview)
            [ "$#" -eq 2 ] || return 64
            [ -x "${PYTHON_RUNTIME}" ] && [ -r "${BACKEND_DIR}/strategy_preview_route.py" ] ||
                return 69
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_preview_route.py" preview "$2"
            ;;
        native-voice-preview-draft)
            native_voice_preview_draft_service "${2:-}" "${3:-}"
            ;;
        runtime-failure)
            orchestrator_runtime_failure \
                "${CHILD_PIDFILE}" \
                "${SUPERVISOR_DAEMON_PIDFILE}" "${SUPERVISOR_MONITOR_PIDFILE}" \
                "${RULE_BASE}" "${RULE_MAX}" "${STAGE_FILE}" \
                "${2:-dvtws2 runtime failure}"
            ;;
        upstream-install)
            # Setup lock is acquired before the original FD9. The worker
            # inherits FD9 over all old/target bytes and native Stop/Start.
            [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" = 1 ] || return 75
            [ -x "${SCRIPT_DIR}/setup_transaction.sh" ] || return 69
            STRATEGY_LAB_LIFECYCLE_OWNER=1 UPSTREAM_RUNTIME_LIFECYCLE_OWNER=1 \
                "${SCRIPT_DIR}/setup_transaction.sh" install-under-native-lock "${2:-}"
            ;;
        upstream-recover-mutating)
            # setup_transaction acquired setup.lock first, and the native
            # service owns the original FD9. Never start a second firewall
            # implementation or hide a Stop inside the setup shell script.
            [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" = 1 ] || return 75
            [ -x "${SCRIPT_DIR}/setup_transaction.sh" ] || return 69
            STRATEGY_LAB_LIFECYCLE_OWNER=1 UPSTREAM_RECOVERY_LIFECYCLE_OWNER=1 \
                "${SCRIPT_DIR}/setup_transaction.sh" recover-mutating-under-parent-lock
            ;;
        remove-test|remove-test-fail|remove-test-interrupt|remove-test-commit-interrupt|extra-resources-recover-test)
            # Private root-console owner acceptance only; no configd key or
            # GUI Remove endpoint. launcher already owns setup.lock and this
            # original native service owns FD9 through the full transaction.
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_REMOVE_OWNER_ACCEPTANCE:-0}" = 1 ] || return 75
            [ -x "${PYTHON_RUNTIME}" ] &&
            [ -r "${SCRIPT_DIR}/extra_resources_operation.py" ] || return 69
            STRATEGY_LAB_LIFECYCLE_OWNER=1
            export STRATEGY_LAB_LIFECYCLE_OWNER
            case "$1" in
                extra-resources-recover-test)
                    [ "$#" -eq 1 ] || return 64
                    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/extra_resources_operation.py" recover-test
                    ;;
                *)
                    [ "$#" -eq 2 ] || return 64
                    "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/extra_resources_operation.py" "$1" "$2"
                    ;;
            esac
            ;;
        extra-resources-remove)
            # Production path under original setup.lock -> FD9. Accept only
            # a native launcher-confirmed removal and exact revalidated plan.
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] &&
            [ "${EXTRA_RESOURCES_REMOVE_CONFIRMED:-0}" = 1 ] || return 75
            [ -x "${PYTHON_RUNTIME}" ] &&
            [ -r "${SCRIPT_DIR}/extra_resources_operation.py" ] || return 69
            STRATEGY_LAB_LIFECYCLE_OWNER=1
            export STRATEGY_LAB_LIFECYCLE_OWNER
            "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/extra_resources_operation.py" remove "${2:-}"
            ;;
        extra-resources-install|extra-resources-recover)
            # Launcher owns setup.lock before acquiring original FD9.
            # Native lifecycle callbacks never acquire a second lock.
            [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
            [ -x "${PYTHON_RUNTIME}" ] || return 69
            [ -r "${SCRIPT_DIR}/extra_resources_operation.py" ] || return 69
            STRATEGY_LAB_LIFECYCLE_OWNER=1
            export STRATEGY_LAB_LIFECYCLE_OWNER
            case "$1" in
                extra-resources-install) _extra_mode=install ;;
                *) _extra_mode=recover ;;
            esac
            "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/extra_resources_operation.py" "$_extra_mode"
            ;;
        strategy-lab)
            run_strategy_lab_worker "${STRATEGY_LAB_WORKER}" "${2:-}"
            ;;
        strategy-lab-circular)
            run_strategy_lab_worker "${STRATEGY_LAB_CIRCULAR_WORKER}" "${2:-}"
            ;;
        strategy-lab-recover)
            run_strategy_lab_worker "${STRATEGY_LAB_RECOVERY_WORKER}" "${2:-}"
            ;;
        *)
            echo "usage: zapret_service.sh {start|stop|restart|status|reconfigure|telegram-voice-enable|telegram-voice-disable|telegram-voice-status}" >&2
            return 64
            ;;
    esac
}

# Before mutation the existing FD9 owner checks the ONE shared Apply journal.
# Historical Telegram PoC journals/markers are never consulted for runtime
# authority. Common recovery exceptions remain scoped to their exact phase.
preflight_shared_apply_journal()
{
    _shared_gate_script="${BACKEND_DIR}/shared_apply_operation.py"
    _shared_gate_python="${PYTHON_RUNTIME}"
    if [ ! -x "${_shared_gate_python}" ]; then
        case "${BACKEND_DIR}" in
            /usr/local/opnsense/scripts/OPNsense/Zapret/backend) ;;
            *) _shared_gate_python=$(command -v python3.13 2>/dev/null || true) ;;
        esac
    fi
    if [ ! -r "${_shared_gate_script}" ] ||
       [ -z "${_shared_gate_python}" ] ||
       [ ! -x "${_shared_gate_python}" ]; then
        echo "ERROR: shared Apply journal gate is unavailable" >&2
        return 69
    fi
    "${_shared_gate_python}" "${_shared_gate_script}" native-gate "$@"
}

# Fixed native journal locator (mockable only by isolated shell extraction).
# A live unclosed resource transaction and an ordinary start/reconfigure
# cannot share the engine/IPFW owner. This is only a FAIL-CLOSED observation,
# not a new lock and not a substitute for setup.lock -> original FD9 recovery.
extra_resources_block_pending_start_service()
{
    _extra_pending=/var/db/zapret2-restyle/extra-resources/transaction
    if [ -e "$_extra_pending" ] || [ -L "$_extra_pending" ]; then
        echo "ERROR: unresolved Additional Resources transaction blocks ordinary Start; recover it first" >&2
        return 69
    fi
    return 0
}
shared_apply_has_record_service()
{
    [ -e /var/db/zapret2/shared-apply ] ||
    [ -L /var/db/zapret2/shared-apply ]
}
# Emergency STOP only for an independently verified *ordinary Strategies*
# owner, if the qualified interpreter or its policy is unavailable. Never
# classify a shared Apply journal (even a symlink), Voice release or an
# unfinished resource transaction as legacy. The original FD9 is held by
# service_with_lifecycle_lock throughout these checks and Stop.
stop_legacy_without_python_service()
{
    if shared_apply_has_record_service ||
       [ -e "${ACTIVE_DIR}/voice-plan.json" ] ||
       [ -L "${ACTIVE_DIR}/voice-plan.json" ]; then
        echo "ERROR: shared/Voice ownership requires qualified Python; refusing unverified Stop" >&2
        return 69
    fi
    extra_resources_block_pending_start_service || return 69

    _pythonless_legacy_status=$(orchestrator_native_status \
        "${CHILD_PIDFILE}" "${SUPERVISOR_MONITOR_PIDFILE}" \
        "${RULE_BASE}" "${RULE_MAX}" "${ACTIVE_DIR}")
    _pythonless_legacy_rc=$?
    case "${_pythonless_legacy_rc}" in
        1)
            # No owned process or intercepting rules: an idempotent no-op,
            # never an unconditional IPFW delete.
            echo "zapret is not running (stopped)"
            return 0
            ;;
        0) ;;
        *)
            echo "ERROR: incomplete/unknown legacy owner; no Python-down Stop performed" >&2
            return 69
            ;;
    esac

    # The existing native shell owner still verifies expected dvtws2 and
    # supervisor PIDs; its ordinary Stop manages only the normal rule range.
    stop_service || return 70
    _pythonless_legacy_after=$(orchestrator_native_status \
        "${CHILD_PIDFILE}" "${SUPERVISOR_MONITOR_PIDFILE}" \
        "${RULE_BASE}" "${RULE_MAX}" "${ACTIVE_DIR}")
    _pythonless_legacy_after_rc=$?
    if [ "${_pythonless_legacy_after_rc}" -ne 1 ]; then
        echo "ERROR: Python-down Stop did not verify complete native shutdown" >&2
        return 70
    fi
    return 0
}

# A single writer (the original FD9 holder) may print this fixed, bounded
# GUI receipt, and ONLY after the normal mutation returns success AND a
# read-only native state probe verifies the target while FD9 is still held.
# Old public start/stop/restart callers never request a receipt.
service_api_terminal_receipt()
{
    # Standalone legacy inert tests use two arguments. The actual private
    # original-FD9 bridge provides a third argument: the read-only state
    # observed AFTER lock acquisition but BEFORE any lifecycle mutation.
    [ "$#" -eq 2 ] || [ "$#" -eq 3 ] || return 64
    _service_api_verb="$1"
    _service_api_rc="$2"
    [ "$_service_api_rc" -eq 0 ] || return "$_service_api_rc"
    _service_api_before=
    if [ "$#" -eq 3 ]; then
        case "$3" in
            RUNNING|STOPPED|UNKNOWN) _service_api_before="$3" ;;
            *) return 70 ;;
        esac
    fi
    _service_api_state_rc=0
    shared_apply_status_service >/dev/null 2>&1 || _service_api_state_rc=$?
    case "$_service_api_verb:$_service_api_state_rc" in
        stop:1) _service_api_terminal=zapret-api-lifecycle-v1:stop:stopped ;;
        restart:0) _service_api_terminal=zapret-api-lifecycle-v1:restart:running ;;
        start:0) _service_api_terminal=zapret-api-lifecycle-v1:start:running ;;
        *)
            # rc=0 from a dispatcher is NOT a terminal runtime witness.
            return 70
            ;;
    esac
    # The second bounded marker follows only a verified terminal status;
    # nothing is printed if any physical verification failed. A previous
    # UNKNOWN never masquerades as a proven before/after transition.
    if [ -n "$_service_api_before" ]; then
        printf 'zapret-api-lifecycle-before-v1:%s:%s\n' \
            "$_service_api_verb" "$_service_api_before"
    fi
    printf '%s\n' "$_service_api_terminal"
    return 0
}

service_with_lifecycle_lock()
{
    # Only the existing dispatcher's known pre-signal branches can emit
    # these refusals. Keep the 12-field result even if Python is unavailable.
    # No owner, native exit cause or generation is inferred from a refusal.
    service_reload_guard_receipt()
    {
        [ "$#" -eq 1 ] || return 64
        case "$1" in
            FD9_BUSY|RELOAD_LOCK_UNVERIFIED) _reload_guard_rc=75; _reload_guard_stage=lock ;;
            RELOAD_LOCK_UNAVAILABLE) _reload_guard_rc=1; _reload_guard_stage=lock ;;
            RELOAD_LAB_UNVERIFIED|RELOAD_PKG_PENDING|RELOAD_RESOURCES_PENDING|RELOAD_RUNTIME_UNAVAILABLE)
                _reload_guard_rc=69; _reload_guard_stage=preflight ;;
            *) return 64 ;;
        esac
        printf '{"schema":1,"action":"reload","operation_id":null,"code":"%s","stage":"%s","exit_status":%s,"runtime_before":"UNKNOWN","runtime_after":"UNKNOWN","active_generation":null,"verification":"refused","stderr_excerpt":null,"log_ref":null}\n' \
            "$1" "$_reload_guard_stage" "$_reload_guard_rc"
        return "$_reload_guard_rc"
    }

    # Local completion is defined WITHIN the original extracted FD9 function,
    # so cold/status and shell-source witnesses remain self-contained.
    # It is used only from already-existing Common/Recovery Start returns.
    service_api_complete()
    {
        [ "$#" -eq 1 ] || return 64
        _service_complete_rc="$1"
        if [ -n "$_service_receipt_action" ]; then
            service_api_terminal_receipt "$_service_receipt_action" "$_service_complete_rc" "$_service_before_state"
            return $?
        fi
        return "$_service_complete_rc"
    }

    service_first_recover_pending()
    {
        [ "$#" -eq 1 ] || return 70
        IFS=' ' read -r _first_phase _first_id _first_page <<EOF_FIRST
$1
EOF_FIRST
        case "$_first_phase" in activating-first|activated-first|config-saved-first|epoch-finalizing-first) ;; *) return 70 ;; esac
        [ "$1" = "$_first_phase $_first_id $_first_page" ] || return 70
        _first_stage=${_first_phase%-first}
        case "$_first_id" in ""|*[!a-f0-9]*) return 70 ;; esac
        [ "${#_first_id}" -eq 32 ] || return 70
        case "$_first_page" in strategies|voice) ;; *) return 70 ;; esac
        _first_receipt=$("$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
            "recover-first-$_first_stage" "$_first_id") || return 70
        case "$_first_stage:$_first_receipt" in
            "activating:first-activating-restored=$_first_id"|"activated:first-activated-restored=$_first_id")
                [ "$(shared_apply_inspect_service)" = restored ] || return 70 ;;
            "activated:first-activated-committed=$_first_id"|"config-saved:first-config-saved-committed=$_first_id"|"epoch-finalizing:first-epoch-finalizing-committed=$_first_id")
                [ "$(shared_apply_inspect_service)" = "committed $_first_id $_first_page" ] || return 70 ;;
            *) return 70 ;;
        esac
        # Recovery never reports that a new Start has run.
        return 69
    }

    # This function is also sourced alone by native fail-closed shell tests.
    : "${PKG_UPDATE_RECORD:=/var/db/zapret2/pkg-update/operation.json}"
    _service_lock_timeout="$1"
    shift
    # The GUI transport is an optional parameter to the EXISTING original
    # Start/Stop/Restart dispatcher, not an independent lifecycle implementation.
    # The private parameter is stripped before any normal guarded operation.
    _service_receipt_action=
    _service_force_stop=0
    _service_force_restart=0
    _service_force_start=0
    if [ "$#" -eq 2 ] && [ "$1" = start ] && [ "$2" = --force ]; then
        _service_force_start=1
        set -- start
    elif [ "$#" -eq 2 ] && [ "$1" = stop ] && [ "$2" = --force ]; then
        _service_force_stop=1
        set -- stop
    elif [ "$#" -eq 2 ] && [ "$1" = restart ] && [ "$2" = --force ]; then
        _service_force_restart=1
        set -- restart
    elif [ "$#" -eq 2 ] && [ "$2" = "--configd-receipt" ]; then
        case "$1" in
            start|stop|restart)
                _service_receipt_action="$1"
                set -- "$1"
                ;;
            *) return 64 ;;
        esac
    fi

    [ -x "${LOCKF_BIN}" ] || {
        if [ "${1:-}" = reload ]; then
            service_reload_guard_receipt RELOAD_LOCK_UNAVAILABLE
            return $?
        fi
        echo "ERROR: required lock utility is missing: ${LOCKF_BIN}" >&2
        return 1
    }

    # The original FD9 lock inode may be absent immediately after an install.
    # Plain Status MUST NEVER create it just to report a physical state.
    # Reuse the EXISTING native plain Status observer, not the Python S04
    # JSON reader: old script Status also works when Python is unavailable.
    # Accept only exact original STOPPED (rc1 + fixed message). Any RUNNING,
    # failed or ambiguous observation without FD9 is INCOMPLETE (rc2);
    # neither path is lifecycle authority. Recheck absence after observation
    # to refuse a concurrent first original FD9 writer.
    if [ "${1:-}" = status ] &&
       [ ! -e "${LIFECYCLE_LOCK_FILE}" ] &&
       [ ! -L "${LIFECYCLE_LOCK_FILE}" ]; then
        _plain_missing_fd9_rc=2
        _plain_missing_fd9_text=
        if _plain_missing_fd9_text=$(shared_apply_status_service 2>/dev/null); then
            _plain_missing_fd9_rc=0
        else
            _plain_missing_fd9_rc=$?
        fi
        if [ -e "${LIFECYCLE_LOCK_FILE}" ] ||
           [ -L "${LIFECYCLE_LOCK_FILE}" ]; then
            echo "zapret is in an incomplete runtime state"
            return 2
        fi
        if [ "${_plain_missing_fd9_rc}" -eq 1 ] &&
           [ "${_plain_missing_fd9_text}" = "zapret is not running" ]; then
            echo "zapret is not running"
            return 1
        fi
        echo "zapret is in an incomplete runtime state"
        return 2
    fi

    (
        # Preserve the ONE original FD9 + BSD flock across every public
        # lifecycle operation. A local FreeBSD original lockf(1) uses
        # flock(2), which supports an exclusive lock on a read-only FD9.
        # Opening 9< is strictly noncreating and nontruncating even if the
        # lockfile disappears after the preflight. Mutators retain 9>.
        case "${1:-}" in
            status)
                if [ -L "${LIFECYCLE_LOCK_FILE}" ] ||
                   [ ! -f "${LIFECYCLE_LOCK_FILE}" ]; then
                    echo "zapret is in an incomplete runtime state"
                    return 2
                fi
                exec 9<"${LIFECYCLE_LOCK_FILE}"
                ;;
            *) exec 9>"${LIFECYCLE_LOCK_FILE}" ;;
        esac
        if "${LOCKF_BIN}" -s -t "${_service_lock_timeout}" 9; then
            :
        else
            _service_fd9_refusal_rc=$?
            if [ "${1:-}" = reload ]; then
                if [ "${_service_fd9_refusal_rc}" -eq 75 ]; then
                    service_reload_guard_receipt FD9_BUSY
                else
                    service_reload_guard_receipt RELOAD_LOCK_UNVERIFIED
                fi
                return $?
            fi
            # S05c2a: only an actual native lockf timeout (rc75) may
            # produce a bounded refusal for the private configd bridge.
            # This is NOT a terminal receipt, success or durable journal.
            # Public lifecycle stdout and rc are unchanged.
            if [ "${_service_fd9_refusal_rc}" -eq 75 ] &&
               [ -n "${_service_receipt_action}" ]; then
                printf 'zapret-api-lifecycle-v1:%s:refused:fd9-busy\n' \
                    "${_service_receipt_action}"
            fi
            return 75
        fi
        # Package hooks need a read-only pending-obligation check even when
        # ordinary Status reports STOPPED. No Stop or restart intent here.
        if [ "${1:-}" = strategy-lab-package-check ]; then
            [ "$#" -eq 1 ] || return 64
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" pending
            return $?
        fi
        if [ "${1:-}" = strategy-lab-cold-boot ]; then
            [ "$#" -eq 1 ] || return 64
            strategy_lab_cold_boot_service
            return $?
        fi
        # C4-B1: the compatibility STOPPED-only command resolves a genuine
        # post-reboot STOPPED Lab obligation, with the SAME original FD9.
        # The original durable backend independently verifies the new kernel,
        # exact saved journal, zero Lab/ordinary residue and identical semantic
        # STOPPED state before sealing its existing restoration receipt.
        # No Start, Stop, Config or IPFW mutation is authorized here. A
        # RUNNING, same-boot, corrupt or ambiguous obligation stays blocked.
        if [ "${1:-}" = strategy-lab-cold-stopped ]; then
            [ "$#" -eq 1 ] || return 64
            "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" complete-cold-stopped
            return $?
        fi
        # Original FD9 also protects unresolved Lab obligations. The
        # volatile active/latest pointers are not authority. With no durable
        # directory there is no new Python dependency on ordinary Stop.
        # A cold pending owner currently refuses activation; do not guess a
        # reboot recovery or issue a blind second Start.
        if [ -e /var/db/zapret2-restyle/strategy-lab ] ||
           [ -L /var/db/zapret2-restyle/strategy-lab ] ||
           [ -L /var/db/zapret2-restyle ]; then
            case "${1:-}" in
                status|telegram-voice-status|native-voice-lifecycle-inspect) ;;
                strategy-lab-recover)
                    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" recover-owner "${2:-}" >/dev/null || return 69
                    ;;
                *)
                    "${PYTHON_RUNTIME}" "${BACKEND_DIR}/strategy_lab_durable.py" pending >/dev/null || {
                        if [ "${1:-}" = reload ]; then
                            service_reload_guard_receipt RELOAD_LAB_UNVERIFIED
                            return $?
                        fi
                        echo 'ERROR: STRATEGY_LAB_DURABLE_PENDING_OR_UNVERIFIED' >&2
                        return 69
                    }
                    ;;
            esac
        fi
        # S11-C: original FD9 is already held. Capture an independent
        # read-only pre-action state from the same existing native observer.
        # This must happen before any recovery, Stop, Start or Restart.
        # An incomplete/foreign/stale result is UNKNOWN, not STOPPED.
        _service_before_state=UNKNOWN
        if [ -n "$_service_receipt_action" ]; then
            _service_before_text=
            _service_before_rc=0
            if _service_before_text=$(shared_apply_status_service 2>/dev/null); then
                :
            else
                _service_before_rc=$?
            fi
            case "$_service_before_rc:$_service_before_text" in
                '0:zapret is running') _service_before_state=RUNNING ;;
                '1:zapret is not running') _service_before_state=STOPPED ;;
                '0:zapret is running as pid '*)
                    _service_before_pid=${_service_before_text#zapret is running as pid }
                    case "$_service_before_pid" in
                        ''|*[!0-9]*) ;;
                        *) _service_before_state=RUNNING ;;
                    esac
                    ;;
                *) : ;;
            esac
        fi
        # The original FD9 owns the durable guarded-package state.
        if [ -e "${PKG_UPDATE_RECORD}" ] || [ -L "${PKG_UPDATE_RECORD}" ]; then
            case "${1:-}" in
                status|stop|pkg-update-finish|pkg-update-postinstall|pkg-update-continue-prepare) ;;
                reload) service_reload_guard_receipt RELOAD_PKG_PENDING; return $? ;;
                *) echo "ERROR: protected package update requires review" >&2
                   return 69 ;;
            esac
        fi
        # Explicit Reload stays within the SAME original FD9 after the
        # existing Lab and protected pkg guards. Never enter Start recovery.
        if [ "${1:-}" = reload ]; then
            [ "$#" -eq 1 ] || return 64
            extra_resources_block_pending_start_service || {
                service_reload_guard_receipt RELOAD_RESOURCES_PENDING
                return $?
            }
            "${PYTHON_RUNTIME}" --check >/dev/null 2>&1 || {
                service_reload_guard_receipt RELOAD_RUNTIME_UNAVAILABLE
                return $?
            }
            PYTHONDONTWRITEBYTECODE=1 "${PYTHON_RUNTIME}" "${BACKEND_DIR}/reload_request.py"
            return $?
        fi
        # WAN-first before any native Start or Restart mutation. A strict
        # action-bound private refusal comes only from original WAN source.
        case "${1:-}" in
            start)
                # A pending FIRST_BASE may have saved Enabled=OFF and no WAN.
                # Admit only original recovery, never a new Start without WAN.
                if [ "$_service_force_start" = 0 ] &&
                   shared_apply_has_record_service &&
                   "${PYTHON_RUNTIME}" --check >/dev/null 2>&1 &&
                   _first_pending=$(shared_apply_inspect_service); then
                    case "$_first_pending" in
                        running-activating\ *|running-activated\ *|running-config-saved\ *|stopped-activating\ *|stopped-activated\ *|stopped-config-saved\ *|linked-learning-activating\ *|linked-learning-activated\ *|linked-learning-epoch-finalizing\ *)
                            _wan_response=
                            if wan_first_service if-start && [ "$_wan_response" = wan-not-required ]; then
                                extra_resources_block_pending_start_service || return 69
                                _first_found_pending=$(shared_apply_pending_found_service) || return 70
                                [ -z "$_first_found_pending" ] || return 70
                                [ "$(shared_apply_inspect_service)" = "$_first_pending" ] || return 70
                                shared_apply_resume_running_service "$_first_pending" start
                                service_api_complete "$?"
                                return $?
                            fi
                            ;;
                        prepared-first-retry\ *)
                            _wan_response=
                            if wan_first_service if-start && [ "$_wan_response" = wan-not-required ]; then
                                extra_resources_block_pending_start_service || return 69
                                _first_found_pending=$(shared_apply_pending_found_service) || return 70
                                [ -z "$_first_found_pending" ] || return 70
                                [ "$(shared_apply_inspect_service)" = "$_first_pending" ] || return 70
                                shared_apply_recover_prepared_service "prepared ${_first_pending#prepared-first-retry }" || return 70
                                [ "$(shared_apply_inspect_service)" = restored ] || return 70
                                return 69
                            fi
                            ;;
                        activated-first\ *)
                            _wan_response=
                            if wan_first_service if-start && [ "$_wan_response" = wan-not-required ]; then
                                extra_resources_block_pending_start_service || return 69
                                _first_found_pending=$(shared_apply_pending_found_service) || return 70
                                [ -z "$_first_found_pending" ] || return 70
                                [ "$(shared_apply_inspect_service)" = "$_first_pending" ] || return 70
                                service_first_recover_pending "$_first_pending"
                                return $?
                            fi
                            ;;
                    esac
                fi
                service_wan_first_private start require || return $?
                ;;
            restart) service_wan_first_private restart if-start || return $? ;;
            reconfigure) wan_first_service if-start || return $? ;;
            telegram-voice-enable) wan_first_service require || return $? ;;
        esac
        # Refuse Python-dependent operations BEFORE any Config/engine/IPFW
        # mutation. Status, Stop and runtime-failure retain native access
        # even when the generic interpreter link is unavailable.
        case "${1:-}" in
            start|restart|reconfigure|auto-detect-minute|auto-restart-tick|telegram-voice-enable|telegram-voice-disable|strategy-preview|shared-apply-*|strategy-lab|strategy-lab-circular|strategy-lab-recover|extra-resources-*|upstream-install|pkg-update-prepare|pkg-update-postinstall|pkg-update-finish|pkg-update-continue-prepare)
                "${PYTHON_RUNTIME}" --check || return 69
                ;;
        esac
        # A verified ordinary Strategies owner is shell-controlled. If
        # Python is broken, allow ONLY its bounded native Stop; all unknown
        # common/Voice ownership remains blocked, and Restart/Apply still
        # fail before any Config or IPFW mutation.
        if [ "${1:-}" = stop ] &&
           ! "${PYTHON_RUNTIME}" --check >/dev/null 2>&1; then
            [ "$_service_force_stop" = 0 ] || return 69
            stop_legacy_without_python_service
            _service_pythonless_rc=$?
            if [ -n "$_service_receipt_action" ]; then
                service_api_terminal_receipt "$_service_receipt_action" "$_service_pythonless_rc" "$_service_before_state"
                return $?
            fi
            return "$_service_pythonless_rc"
        fi
        # Do not permit ANY legacy lifecycle action to overwrite the
        # evidence of an interrupted Voice cutover. Status/inspection remain
        # available, and no journal is created during normal operation.
        case "${1:-}" in
            start|reconfigure)
                extra_resources_block_pending_start_service || return 69
                if [ "$_service_force_start" = 1 ]; then
                    _shared_owner=$(ordinary_service_owner_service committed) || return 69
                    shared_apply_start_force_bound_service "$_shared_owner"
                    return $?
                fi
                # A committed common owner gets the common native boot path,
                # never the old template/engine builder. Pending/foreign
                # evidence still blocks start before any kernel mutation.
                if shared_apply_has_record_service; then
                    _found_pending=$(shared_apply_pending_found_service) || return 69
                    if [ -n "$_found_pending" ]; then
                        _found_reconciled=$(shared_apply_recover_found_service "$_found_pending") || return 70
                        case "$(printf '%s\n' "$_found_reconciled" | tail -n 1)" in
                            applied-id=*)
                                printf '%s\n' "$_found_reconciled"
                                service_api_complete 0
                                return $?
                                ;;
                            apply-restored=*) ;;
                            *) return 70 ;;
                        esac
                    fi
                    _shared_owner=$(ordinary_service_owner_service recovery) || return 69
                    case "$_shared_owner" in
                        committed\ *)
                            shared_apply_boot_service "$_shared_owner" "$1"
                            service_api_complete "$?"
                            return $?
                            ;;
                        running-auto-retiring\ *|running-auto-prepared\ *|running-auto-restore-required\ *|running-auto-recovery-unbound-prepared\ *|running-auto-recovery-bound-prepared\ *|running-auto-recovery-restored\ *|running-auto-recovery-activating\ *|running-auto-recovery-activated\ *|running-auto-recovery-epoch-finalizing\ *|running-auto-linked-activating\ *|running-auto-linked-activated\ *|running-auto-linked-epoch-finalizing\ *)
                            if [ "$1" = start ]; then
                                shared_apply_running_auto_resume_service "$_shared_owner" start
                            else
                                shared_apply_running_auto_resume_service "$_shared_owner"
                            fi
                            service_api_complete "$?"
                            return $?
                            ;;
                        running-activating\ *|running-activated\ *|running-config-saved\ *|stopped-activating\ *|stopped-activated\ *|stopped-config-saved\ *|linked-learning-activating\ *|linked-learning-activated\ *|linked-learning-epoch-finalizing\ *)
                            shared_apply_resume_running_service "$_shared_owner" "$1"
                            service_api_complete "$?"
                            return $?
                            ;;
                        config-saved\ *)
                            # Cold recovery proves Config was persisted and
                            # the kernel contains NO active Zapret2 owner.
                            # Never invoke legacy start after native save.
                            shared_apply_recover_saved_service "$_shared_owner"
                            service_api_complete "$?"
                            return $?
                            ;;
                        managed-writing\ *|managed-config-saving\ *)
                            _shared_owner=$(shared_apply_recover_managed_cold_service "$_shared_owner") || return $?
                            shared_apply_boot_service "$_shared_owner"
                            service_api_complete "$?"
                            return $?
                            ;;
                        activating-first\ *|activated-first\ *|config-saved-first\ *|epoch-finalizing-first\ *)
                            service_first_recover_pending "$_shared_owner"
                            return $?
                            ;;
                        activated\ *)
                            shared_apply_recover_activated_cold_service "$_shared_owner" || return 69
                            _shared_owner=$(shared_apply_inspect_service) || return 69
                            case "$_shared_owner" in
                                committed\ *)
                                    shared_apply_boot_service "$_shared_owner"
                                    service_api_complete "$?"
                                    return $?
                                    ;;
                                *) return 69 ;;
                            esac
                            ;;
                        activating\ *)
                            # Two *exclusive* post-crash layouts: full old
                            # release unchanged, or full new release installed
                            # before the phase record reached ACTIVATED.
                            # Each path independently proves Config, owner,
                            # installed tree, process census and scoped IPFW.
                            if shared_apply_recover_activating_pristine_service "$_shared_owner"; then
                                :
                            else
                                _shared_recovery_rc=$?
                                # A failed/uncertain physical mutation must
                                # never select another recovery actuator.
                                [ "$_shared_recovery_rc" -eq 69 ] || return "$_shared_recovery_rc"
                                if shared_apply_recover_activated_cold_service "$_shared_owner"; then
                                    :
                                else
                                    _shared_recovery_rc=$?
                                    [ "$_shared_recovery_rc" -eq 69 ] || return "$_shared_recovery_rc"
                                    shared_apply_recover_activating_parked_service "$_shared_owner" || return $?
                                fi
                            fi
                            _shared_owner=$(shared_apply_inspect_service) || return 69
                            case "$_shared_owner" in
                                committed\ *)
                                    shared_apply_boot_service "$_shared_owner"
                                    service_api_complete "$?"
                                    return $?
                                    ;;
                                restored) ;;
                                *) return 69 ;;
                            esac
                            ;;
                        prepared-first-retry\ *)
                            shared_apply_recover_prepared_service "prepared ${_shared_owner#prepared-first-retry }" || return 70
                            [ "$(shared_apply_inspect_service)" = restored ] || return 70
                            # Restoring the canceled first owner is not Start.
                            return 69
                            ;;
                        prepared\ *)
                            shared_apply_recover_prepared_service "$_shared_owner" || return 69
                            # Recovery may uncover a previous committed
                            # common owner. Reinspect and boot that owner;
                            # NEVER fall through to legacy after restoring a
                            # second Apply over an already committed engine.
                            _shared_owner=$(shared_apply_inspect_service) || return 69
                            case "$_shared_owner" in
                                committed\ *)
                                    shared_apply_boot_service "$_shared_owner"
                                    service_api_complete "$?"
                                    return $?
                                    ;;
                                restored) ;;
                                *) return 69 ;;
                            esac
                            ;;
                        none|restored) ;;
                        *) return 69 ;;
                    esac
                fi
                preflight_shared_apply_journal || return 69
                ;;
            stop|restart)
                if [ "$_service_force_stop" = 1 ]; then
                    # No legacy, unbound, pending-package or callback fallback.
                    [ ! -e "$PKG_UPDATE_RECORD" ] && [ ! -L "$PKG_UPDATE_RECORD" ] || return 69
                    _shared_owner=$(ordinary_service_owner_service committed) || return 69
                    case "$_shared_owner" in
                        committed\ *) shared_apply_stop_service "$_shared_owner" operator-force; return $? ;;
                        *) return 69 ;;
                    esac
                fi
                if [ "${1:-}" = restart ]; then
                    extra_resources_block_pending_start_service || return 69
                    if [ "$_service_force_restart" = 1 ]; then
                        # No fallback, recovery-as-Restart, or old Boot. The
                        # existing bound helper admits only exact RUNNING.
                        _shared_owner=$(ordinary_service_owner_service committed) || return 69
                        shared_apply_restart_service "$_shared_owner" operator-force
                        return $?
                    fi
                fi
                # A committed common owner has the same native stop/restart
                # behavior whether it was applied now or restored at boot.
                # A pending record never falls through to the legacy engine.
                _shared_owner=$(ordinary_service_owner_service terminal) || return 69
                if [ "$_shared_owner" != legacy ]; then
                    case "$_shared_owner" in
                        committed\ *)
                            if [ "${1:-}" = restart ]; then
                                shared_apply_restart_service "$_shared_owner"
                                service_api_complete "$?"
                                return $?
                            fi
                            shared_apply_stop_service "$_shared_owner" operator-stop || return $?
                            service_api_complete 0
                            return $?
                            ;;
                        *) return 69 ;;
                    esac
                fi
                preflight_shared_apply_journal || return 69
                # Legacy compatibility reconfigure may only replace a
                # verified RUNNING owner for an explicit Restart. A saved
                # Enabled value is not evidence that the service is running.
                if [ "${1:-}" = restart ]; then
                    shared_apply_status_service >/dev/null 2>&1 || return 69
                fi
                ;;
            runtime-failure)
                # Common committed runtime must NOT execute the old blind
                # orchestrator cleanup. Bind the callback to its original
                # child PID; stale callbacks after a new Apply are rejected.
                _shared_owner=$(ordinary_service_owner_service terminal) || {
                    shared_apply_callback_refusal_log OWNER
                    return 69
                }
                if [ "$_shared_owner" != legacy ]; then
                    case "$_shared_owner" in
                        committed\ *)
                            [ "$#" -eq 4 ] || return 69
                            # Original live monitor must match the exact
                            # child PID pinned at start; kernel/Config/seal
                            # must still qualify before any cleanup.
                            shared_apply_stop_service "$_shared_owner" "$3" "$4" || {
                                _callback_rc=$?
                                shared_apply_callback_refusal_log "$_shared_callback_point"
                                return "$_callback_rc"
                            }
                            _exit_owner_id=$(printf '%s\n' "$_shared_owner" | cut -d ' ' -f 2)
                            "$PYTHON_RUNTIME" "$BACKEND_DIR/shared_apply_operation.py" \
                                runtime-exit-record "$_exit_owner_id" >/dev/null || {
                                shared_apply_callback_refusal_log RECORD
                                return 70
                            }
                            return 0
                            ;;
                        *) return 69 ;;
                    esac
                fi
                preflight_shared_apply_journal || return 69
                ;;
            auto-detect-minute)
                [ "$#" -eq 1 ] || return 64
                # Only the original FD9 service caller can authorize a
                # native raw/debug reader and Config-held P1 destination.
                ;;
            auto-restart-tick)
                # The tick itself checks the persisted OPNsense model and
                # complete RUNNING status; never use legacy fallback.
                [ "$#" -eq 2 ] || return 64
                case "$2" in hourly|daily|weekly|monthly) ;; *) return 64 ;; esac
                ;;
            telegram-voice-enable|telegram-voice-disable)
                # Compatibility names are common native Apply, not old PoC.
                preflight_shared_apply_journal common-apply || return 69
                ;;
            extra-resources-recover|extra-resources-recover-test)
                # An interrupted Remove can leave the existing shared Apply
                # journal at PREPARED/ACTIVATING/ACTIVATED/CONFIG-SAVED. A
                # generic preflight would refuse BEFORE its one authorized
                # resource recovery worker could restore that exact owner.
                # Only a caller holding setup.lock -> original FD9 may enter;
                # the worker verifies the exact linked journals and runtime
                # and refuses any unproven recovery. This does NOT relax
                # normal Start/Apply or a new Install/Remove preflight.
                [ "${EXTRA_RESOURCES_SETUP_LOCK_OWNER:-0}" = 1 ] || return 75
                ;;
            strategy-lab|strategy-lab-circular|strategy-lab-recover|extra-resources-install|extra-resources-remove|extra-resources-preview-saved|extra-resources-remove-plan|extra-resources-native-audit|remove-test|remove-test-fail|remove-test-interrupt|remove-test-commit-interrupt|upstream-recover-mutating|upstream-install)
                # Under the inherited FD9, a committed native owner can be
                # temporarily stopped/restored only by native common service
                # actions. Pending or foreign owners remain fail-closed.
                _lab_launch_owner=$(ordinary_service_owner_service terminal) || return 69
                if [ "$_lab_launch_owner" != legacy ]; then
                    case "$_lab_launch_owner" in
                        committed\ *)
                            preflight_shared_apply_journal strategy-lab-launch || return 69
                            ;;
                        *) return 69 ;;
                    esac
                else
                    preflight_shared_apply_journal || return 69
                fi
                ;;
        esac
        service_dispatch "$@"
        _service_dispatch_rc=$?
        if [ -n "$_service_receipt_action" ]; then
            service_api_terminal_receipt "$_service_receipt_action" "$_service_dispatch_rc" "$_service_before_state"
            return $?
        fi
        return "$_service_dispatch_rc"
    )
}

# Existing CLI rc remains unchanged. This is only the configd stdout
# boundary, not a lifecycle owner, journal reader or recovery dispatcher.
service_shared_apply_transport()
{
    _apply_transport_rc=0
    _apply_transport_output=$(service_with_lifecycle_lock "${LIFECYCLE_LOCK_TIMEOUT}" "$@") ||
        _apply_transport_rc=$?
    case "$_apply_transport_rc" in
        0)
            [ -z "$_apply_transport_output" ] || printf '%s\n' "$_apply_transport_output"
            return $? ;;
        70)
            # PHP still validates the entire exact schema and page.
            # Refuse mixed, multiline, oversized or non-diagnostic output.
            case "$_apply_transport_output" in
                *'
'*) ;;
                zapret-api-apply-diagnostic-v1=*)
                    if [ "${#_apply_transport_output}" -le 1024 ]; then
                        printf '%s\n' "$_apply_transport_output"
                    fi ;;
                ipfw-attach-failure=rule-add-rejected)
                    printf '%s\n' "$_apply_transport_output" ;;
            esac ;;
        75) echo "ERROR: another zapret lifecycle operation is already running" >&2 ;;
    esac
    return "$_apply_transport_rc"
}


case "${1:-}" in
    pkg-update-continue)
        # Explicit root recovery; a verified package staging tree is allowed.
        [ "$#" -eq 3 ] || exit 64
        "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" \
            continue-postinstall "$2" "$3"
        exit $?
        ;;
    pkg-update)
        # Root-only installed updater delegates both mutations to original FD9.
        [ "$#" -eq 2 ] || exit 64
        "${PYTHON_RUNTIME}" "${SCRIPT_DIR}/protected_pkg_update.py" replace "$2"
        exit $?
        ;;
    reload)
        # Public grammar was resolved before backend imports. Bare Reload
        # takes the existing FD9; --check remains the separate read-only path.
        if [ "$_reload_format" = request ]; then
            service_with_lifecycle_lock "${LIFECYCLE_LOCK_TIMEOUT}" "$@"
            exit $?
        fi
        [ -r "${BACKEND_DIR}/reload_check_readonly.py" ] || {
            echo 'ERROR: RELOAD_CHECK_UNAVAILABLE' >&2
            exit 69
        }
        if [ "$_reload_format" = json ]; then
            PYTHONDONTWRITEBYTECODE=1 "${PYTHON_RUNTIME}" "${BACKEND_DIR}/reload_check_readonly.py" --json
        else
            PYTHONDONTWRITEBYTECODE=1 "${PYTHON_RUNTIME}" "${BACKEND_DIR}/reload_check_readonly.py"
        fi
        exit $?
        ;;
    status)
        # Preserve the original plain status stdout, rc and FD9 semantics.
        # JSON is a distinct strictly read-only S05a view of the qualified
        # S04 inventory, no FD9 acquisition and no lifecycle dispatch.
        # Reject extra/unsupported options BEFORE lock or filesystem mutation.
        case "$#" in
            1) service_with_lifecycle_lock "${LIFECYCLE_LOCK_TIMEOUT}" "$@" ;;
            2)
                [ -r "${BACKEND_DIR}/status_readonly.py" ] || {
                    echo "ERROR: STATUS_UNAVAILABLE" >&2
                    exit 69
                }
                PYTHONDONTWRITEBYTECODE=1 "${PYTHON_RUNTIME}" "${BACKEND_DIR}/status_readonly.py"
                exit $?
                ;;
        esac
        ;;
    upstream-service-status|upstream-service-stop|upstream-service-start)
        ordinary_inherited_lifecycle_dispatch "$@"
        ;;
    strategy-lab-status|strategy-lab-evidence|strategy-lab-stop|strategy-lab-start|strategy-lab-cold-running|extra-resources-native-build-saved|extra-resources-native-trial|extra-resources-native-previous-owner|extra-resources-native-retire-auto-trial|extra-resources-native-recover-prepared|extra-resources-native-restore-previous|extra-resources-native-build-auto-recovery|extra-resources-native-build-auto-cold|extra-resources-native-join-auto-recovery)
        strategy_lab_internal_dispatch "$@"
        ;;
    strategy-lab-package-check|strategy-lab-cold-boot|strategy-lab-cold-stopped)
        # Native boot-only completion: acquired original FD9, no nested lock.
        # No owner or filename comes from argv or caller environment.
        [ "$#" -eq 1 ] || exit 64
        service_with_lifecycle_lock "${LIFECYCLE_LOCK_TIMEOUT}" "$@"
        exit $?
        ;;
    strategy-lab|strategy-lab-circular|strategy-lab-recover)
        service_with_lifecycle_lock "${STRATEGY_LAB_LOCK_TIMEOUT}" "$@"
        _service_status=$?
        if [ "${_service_status}" -eq 75 ]; then
            echo "ERROR: Strategy Lab could not acquire the zapret lifecycle lock" >&2
            strategy_lab_report_lock_failure "${1}" "${2:-}"
        fi
        exit "${_service_status}"
        ;;
    shared-apply-run|shared-apply-wan)
        # configd script_output uses errors:no for these two actions so
        # qualified rc70 failure stdout can reach the same-request API.
        # Never pass success-looking partial stdout from a failed command.
        service_shared_apply_transport "$@"
        exit $?
        ;;
    runtime-failure)
        # A callback from the previous supervisor can arrive while stop or
        # reconfigure already owns the runtime. Do not queue stale cleanup
        # behind that operation and risk tearing down the replacement runtime.
        service_with_lifecycle_lock 0 "$@"
        _service_status=$?
        [ "${_service_status}" -ne 75 ] || {
            shared_apply_callback_refusal_log LOCK_BUSY
            exit 0
        }
        exit "${_service_status}"
        ;;
    start|stop|restart|reconfigure|auto-detect-minute|auto-restart-tick|telegram-voice-status|native-voice-lifecycle-inspect|native-voice-candidate-preflight|native-voice-preview-draft|strategy-preview|telegram-voice-enable|telegram-voice-disable|shared-apply-record|shared-apply-prepare|shared-apply-saved-start-bind|shared-apply-build|shared-apply-execute|shared-apply-recover-reviewed-legacy|shared-apply-recover-reviewed-native|pkg-update-prepare|pkg-update-postinstall|pkg-update-finish|pkg-update-continue-prepare|extra-resources-install|extra-resources-recover|extra-resources-remove|extra-resources-remove-plan|extra-resources-native-audit|remove-test|remove-test-fail|remove-test-interrupt|remove-test-commit-interrupt|extra-resources-recover-test|upstream-recover-mutating|upstream-install)
        service_with_lifecycle_lock "${LIFECYCLE_LOCK_TIMEOUT}" "$@"
        _service_status=$?
        if [ "${_service_status}" -eq 75 ]; then
            echo "ERROR: another zapret lifecycle operation is already running" >&2
        fi
        exit "${_service_status}"
        ;;
    *)
        service_dispatch "$@"
        ;;
esac
