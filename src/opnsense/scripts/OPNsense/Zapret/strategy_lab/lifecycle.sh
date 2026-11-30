#!/bin/sh

STRATEGY_LAB_SERVICE_SCRIPT="${STRATEGY_LAB_SERVICE_SCRIPT:-/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh}"
STRATEGY_LAB_TIMEOUT_BIN="${STRATEGY_LAB_TIMEOUT_BIN:-/usr/bin/timeout}"
STRATEGY_LAB_UNAME_BIN="${STRATEGY_LAB_UNAME_BIN:-/usr/bin/uname}"
# Full original Stop includes post-engine/IPFW Auto epoch retirement, not
# merely the physical TERM. Native rc124 at the former 10-second boundary
# left a stopped but unretired owner. Match the bounded restoration budget;
# never retry a nonzero transition or weaken its original FD9 checks.
STRATEGY_LAB_STOP_TIMEOUT="${STRATEGY_LAB_STOP_TIMEOUT:-120}"
STRATEGY_LAB_RESTORE_TIMEOUT="${STRATEGY_LAB_RESTORE_TIMEOUT:-120}"
STRATEGY_LAB_INITIAL_SERVICE_STATE=""
STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE=""

strategy_lab_service_status_code()
{
    if "${STRATEGY_LAB_SERVICE_SCRIPT}" strategy-lab-status >/dev/null 2>&1; then return 0; else _strategy_lab_service_status=$?; fi
    return "${_strategy_lab_service_status}"
}

strategy_lab_lifecycle_snapshot_file(){ printf '%s/lifecycle-snapshot.json\n' "${JOB_DIR}"; }
strategy_lab_lifecycle_restoration_file(){ printf '%s/lifecycle-restoration.json\n' "${JOB_DIR}"; }

strategy_lab_durable_command()
{
    _sl_durable_action="$1"
    shift
    _sl_durable_status=$(strategy_lab_status_file "${JOB_ID}") || return 1
    case "${_sl_durable_status}" in
        */status.json) STRATEGY_LAB_DURABLE_KIND=automated ;;
        */state.json) STRATEGY_LAB_DURABLE_KIND=circular ;;
        *) return 1 ;;
    esac
    export STRATEGY_LAB_DURABLE_KIND JOB_ID
    "${SCRIPT_DIR}/python_runtime.sh" "${SCRIPT_DIR}/backend/strategy_lab_durable.py" \
        "${_sl_durable_action}" "${STRATEGY_LAB_DURABLE_KIND}" "${JOB_ID}" "$@"
}

strategy_lab_load_durable_context()
{
    # The sealed snapshot, not status.json or the volatile projection, owns
    # the initial state. Restore the projection only for existing consumers.
    _sl_durable_snapshot=$(strategy_lab_lifecycle_snapshot_file) || return 1
    _sl_durable_tmp=$(mktemp "${JOB_DIR}/.durable-snapshot.XXXXXX") || return 1
    if strategy_lab_durable_command read-pending > "${_sl_durable_tmp}"; then
        _sl_durable_rc=0
    else
        _sl_durable_rc=$?
    fi
    if [ "${_sl_durable_rc}" -eq 3 ]; then
        rm -f "${_sl_durable_tmp}"
        # No durable obligation means no ordinary mutation. A prior GUI
        # snapshot claiming capture without its authority is an error.
        _sl_durable_status=$(strategy_lab_status_file "${JOB_ID}") || return 1
        "${STRATEGY_LAB_JQ}" -e '((.lifecycle_snapshot.state // "")=="") and ((.initial_service_state // "")=="")' \
            "${_sl_durable_status}" >/dev/null || return 1
        STRATEGY_LAB_INITIAL_SERVICE_STATE=''
        STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE=''
        return 0
    fi
    if [ "${_sl_durable_rc}" -ne 0 ]; then
        rm -f "${_sl_durable_tmp}"
        return 1
    fi
    STRATEGY_LAB_INITIAL_SERVICE_STATE=$("${STRATEGY_LAB_JQ}" -er '.state | select(.=="RUNNING" or .=="STOPPED")' "${_sl_durable_tmp}") &&
    STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE=$("${STRATEGY_LAB_JQ}" -er '.source | select(.=="zapret_service")' "${_sl_durable_tmp}") &&
    chmod 0644 "${_sl_durable_tmp}" &&
    mv -f "${_sl_durable_tmp}" "${_sl_durable_snapshot}" || {
        rm -f "${_sl_durable_tmp}"
        return 1
    }
    export STRATEGY_LAB_INITIAL_SERVICE_STATE STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE
}

strategy_lab_record_json_field()
{
    _strategy_lab_record_field="$1"
    _strategy_lab_record_input="$2"
    _strategy_lab_record_status=$(strategy_lab_status_file "${JOB_ID}")

    # Migration Patch 2 moves automated-job status.json persistence to Python.
    # Private circular session state.json remains on its pre-existing shell writer
    # until the circular state contract receives its own explicit cutover.
    case "${_strategy_lab_record_status}" in
        */state.json)
            _strategy_lab_record_tmp=$(mktemp "$(dirname "${_strategy_lab_record_status}")/.state-field.XXXXXX") || return 1
            "${STRATEGY_LAB_JQ}" --arg field "${_strategy_lab_record_field}" --slurpfile value "${_strategy_lab_record_input}" \
                '.[$field]=$value[0]' "${_strategy_lab_record_status}" > "${_strategy_lab_record_tmp}" || {
                    rm -f "${_strategy_lab_record_tmp}"
                    return 1
                }
            chmod 0600 "${_strategy_lab_record_tmp}"
            mv -f "${_strategy_lab_record_tmp}" "${_strategy_lab_record_status}"
            ;;
        *)
            strategy_lab_set_json_field "${JOB_ID}" "${_strategy_lab_record_field}" "${_strategy_lab_record_input}"
            ;;
    esac
}

strategy_lab_fetch_semantic_evidence()
{
    _strategy_lab_evidence_output="$1"; _strategy_lab_evidence_tmp="${_strategy_lab_evidence_output}.tmp.$$"
    if "${STRATEGY_LAB_SERVICE_SCRIPT}" strategy-lab-evidence > "${_strategy_lab_evidence_tmp}" 2>/dev/null; then _strategy_lab_evidence_status=0; else _strategy_lab_evidence_status=$?; fi
    if [ "${_strategy_lab_evidence_status}" -eq 64 ]; then rm -f "${_strategy_lab_evidence_tmp}"; return 2; fi
    [ "${_strategy_lab_evidence_status}" -eq 0 ] || { rm -f "${_strategy_lab_evidence_tmp}"; return 1; }
    "${STRATEGY_LAB_JQ}" -e '
        def hex32: (type=="string" and test("^[a-f0-9]{32}$"));
        def hex64: (type=="string" and test("^[a-f0-9]{64}$"));
        .schema==1 and .source=="zapret_service" and
        (.state=="RUNNING" or .state=="STOPPED" or .state=="INCOMPLETE") and
        (.child_running|type)=="boolean" and (.supervisor_running|type)=="boolean" and
        (.runtime_args_hash|type)=="string" and (.effective_config_hash|type)=="string" and
        (.normal_firewall_hash|type)=="string" and
        (.bound_auto == null or (
            (.bound_auto|type)=="object" and .bound_auto.schema==1 and
            (.bound_auto.owner_id|hex32) and
            (.bound_auto.candidate_sha256|hex64) and
            (.bound_auto.previous_id == null or (.bound_auto.previous_id|hex32)) and
            (.bound_auto.canonical_args_sha256|hex64) and
            (.bound_auto.original_args_sha256|hex64) and
            (.bound_auto.learning_roles_sha256|hex64) and
            (.bound_auto.learning_count|type)=="number" and
            .bound_auto.learning_count >= 1 and .bound_auto.learning_count <= 64
        ))
    ' "${_strategy_lab_evidence_tmp}" >/dev/null || { rm -f "${_strategy_lab_evidence_tmp}"; return 1; }
    mv -f "${_strategy_lab_evidence_tmp}" "${_strategy_lab_evidence_output}"
    chmod 0644 "${_strategy_lab_evidence_output}"
}

strategy_lab_semantic_snapshot_valid()
{
    # This read-only helper must not overwrite the caller's snapshot path.
    # The bound Stage10 route validates a temporary file before publishing
    # it to lifecycle-snapshot.json. Use positional arguments directly.
    # Genuine RUNNING with zero ordinary/Voice rules has firewall_hash=empty.
    # Native service status remains authoritative for the actual owner.
    "${STRATEGY_LAB_JQ}" -e --arg state "$2" '
        .state==$state and .effective_config_hash!="missing" and
        (if $state=="RUNNING" then
            .child_running==true and .supervisor_running==true and .runtime_args_hash!="missing" and
            .normal_firewall_hash!="missing"
         else .child_running==false and .supervisor_running==false and .normal_firewall_hash=="empty" end)
    ' "$1" >/dev/null
}

strategy_lab_write_legacy_snapshot()
{
    _strategy_lab_legacy_output="$1"
    "${STRATEGY_LAB_JQ}" -nc --arg state "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" '
        {schema:1,source:"legacy-status",state:$state,child_running:null,supervisor_running:null,
         runtime_args_hash:"unavailable",effective_config_hash:"unavailable",normal_firewall_hash:"unavailable"}
    ' > "${_strategy_lab_legacy_output}"
    chmod 0644 "${_strategy_lab_legacy_output}"
}

strategy_lab_capture_initial_service_state()
{
    if strategy_lab_service_status_code; then STRATEGY_LAB_INITIAL_SERVICE_STATE="RUNNING"; else
        _strategy_lab_state_status=$?
        case "${_strategy_lab_state_status}" in 1) STRATEGY_LAB_INITIAL_SERVICE_STATE="STOPPED" ;; *) STRATEGY_LAB_INITIAL_SERVICE_STATE="INCOMPLETE"; return 1 ;; esac
    fi
    _strategy_lab_snapshot=$(strategy_lab_lifecycle_snapshot_file)
    # Only the selected committed bound Strategies Auto owner uses the new
    # joined FD9/P2a/Config capture. rc=3 explicitly means a different scope;
    # all selected-owner refusals are fatal, never a legacy snapshot fallback.
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
        case "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" in
            STOPPED) _sl_capture_action=capture-bound-stopped ;;
            RUNNING) _sl_capture_action=capture-bound-running ;;
            *) return 1 ;;
        esac
        _sl_bound_tmp=$(mktemp "${JOB_DIR}/.bound-capture.XXXXXX") || return 1
        if strategy_lab_durable_command "${_sl_capture_action}" > "${_sl_bound_tmp}"; then
            STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE=zapret_service
            if ! strategy_lab_semantic_snapshot_valid "${_sl_bound_tmp}" "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" ||
               ! chmod 0644 "${_sl_bound_tmp}" ||
               ! mv -f "${_sl_bound_tmp}" "${_strategy_lab_snapshot}"; then
                rm -f "${_sl_bound_tmp}"
                STRATEGY_LAB_INITIAL_SERVICE_STATE=INCOMPLETE
                return 1
            fi
            export STRATEGY_LAB_INITIAL_SERVICE_STATE STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE
            strategy_lab_record_json_field lifecycle_snapshot "${_strategy_lab_snapshot}"
            return $?
        else
            _sl_bound_rc=$?
        fi
        rm -f "${_sl_bound_tmp}"
        [ "${_sl_bound_rc}" -eq 3 ] || { STRATEGY_LAB_INITIAL_SERVICE_STATE=INCOMPLETE; return 1; }
    fi
    if strategy_lab_fetch_semantic_evidence "${_strategy_lab_snapshot}"; then
        STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE=zapret_service
        strategy_lab_semantic_snapshot_valid "${_strategy_lab_snapshot}" "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" || { STRATEGY_LAB_INITIAL_SERVICE_STATE="INCOMPLETE"; return 1; }
    else
        _strategy_lab_evidence_status=$?
        [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" != 1 ] &&
            [ "${_strategy_lab_evidence_status}" -eq 2 ] || { STRATEGY_LAB_INITIAL_SERVICE_STATE="INCOMPLETE"; return 1; }
        STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE=legacy-status
        strategy_lab_write_legacy_snapshot "${_strategy_lab_snapshot}" || return 1
    fi
    export STRATEGY_LAB_INITIAL_SERVICE_STATE STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE
    # Native jobs cannot pass Stage10 until the existing semantic snapshot
    # has been sealed, fsynced and read back under original FD9.
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
        _sl_capture_context=$("${SCRIPT_DIR}/python_runtime.sh" \
            "${SCRIPT_DIR}/backend/strategy_lab_durable.py" capture-context) || return 1
        _sl_capture_tmp=$(mktemp "${JOB_DIR}/.capture-context.XXXXXX") || return 1
        if ! "${STRATEGY_LAB_JQ}" -c --argjson context "${_sl_capture_context}" \
            '. + $context' "${_strategy_lab_snapshot}" > "${_sl_capture_tmp}" ||
           ! chmod 0644 "${_sl_capture_tmp}" ||
           ! mv -f "${_sl_capture_tmp}" "${_strategy_lab_snapshot}"; then
            rm -f "${_sl_capture_tmp}"
            return 1
        fi
        strategy_lab_durable_command capture "${_strategy_lab_snapshot}" >/dev/null || return 1
    fi
    strategy_lab_record_json_field lifecycle_snapshot "${_strategy_lab_snapshot}"
}

strategy_lab_timed_service_action()
{
    _strategy_lab_action="$1"; _strategy_lab_timeout="$2"
    [ -x "${STRATEGY_LAB_TIMEOUT_BIN}" ] || { echo "ERROR: Strategy Lab timeout utility is unavailable" >&2; return 1; }
    [ -x "${STRATEGY_LAB_SERVICE_SCRIPT}" ] || { echo "ERROR: Strategy Lab service control is unavailable" >&2; return 1; }

    _strategy_lab_platform=""
    if [ -x "${STRATEGY_LAB_UNAME_BIN}" ]; then
        _strategy_lab_platform=$("${STRATEGY_LAB_UNAME_BIN}" -s 2>/dev/null || true)
    fi

    if [ "${_strategy_lab_action}" = start ] && [ "${_strategy_lab_platform}" = FreeBSD ]; then
        "${STRATEGY_LAB_TIMEOUT_BIN}" -f "${_strategy_lab_timeout}" \
            "${STRATEGY_LAB_SERVICE_SCRIPT}" "strategy-lab-${_strategy_lab_action}"
    else
        "${STRATEGY_LAB_TIMEOUT_BIN}" "${_strategy_lab_timeout}" \
            "${STRATEGY_LAB_SERVICE_SCRIPT}" "strategy-lab-${_strategy_lab_action}"
    fi
}

strategy_lab_verify_stopped()
{
    # Preserve the original native status exit for Stage20 attribution.
    if strategy_lab_service_status_code; then _strategy_lab_verify_status=0; else _strategy_lab_verify_status=$?; fi
    [ "${_strategy_lab_verify_status}" -eq 1 ]
}
strategy_lab_verify_running(){ strategy_lab_service_status_code; }

strategy_lab_stop_normal_service()
{
    # A job-local diagnostic in the original FD9 worker, not an extra writer.
    # command: is the timeout WRAPPER exit, never an invented nested Stop rc.
    STRATEGY_LAB_STOP_FAILURE=''
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
        strategy_lab_load_durable_context || return 1
        [ -n "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" ] || return 1
    fi
    case "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" in
        RUNNING)
            if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
                if strategy_lab_service_status_code; then :; else
                    STRATEGY_LAB_STOP_FAILURE="status:$?"
                    return 1
                fi
            fi
            if strategy_lab_timed_service_action stop "${STRATEGY_LAB_STOP_TIMEOUT}"; then :; else
                STRATEGY_LAB_STOP_FAILURE="command:$?"
                return 1
            fi
            if strategy_lab_verify_stopped; then return 0; fi
            STRATEGY_LAB_STOP_FAILURE="status:${_strategy_lab_verify_status}"
            return 1
            ;;
        STOPPED)
            if strategy_lab_verify_stopped; then return 0; fi
            STRATEGY_LAB_STOP_FAILURE="status:${_strategy_lab_verify_status}"
            return 1
            ;;
        *) return 1 ;;
    esac
}

strategy_lab_cleanup_temporary_runtime()
{
    if command -v strategy_lab_candidate_cleanup >/dev/null 2>&1 && [ -n "${JOB_ID:-}" ]; then strategy_lab_candidate_cleanup "${JOB_ID}" || return 1; fi
    if command -v strategy_lab_firewall_range_empty >/dev/null 2>&1; then strategy_lab_firewall_range_empty || return 1; fi
    if command -v strategy_lab_candidate_pid_file >/dev/null 2>&1 && command -v strategy_lab_candidate_process_running >/dev/null 2>&1 && [ -n "${JOB_ID:-}" ]; then
        _strategy_lab_candidate_pid=$(strategy_lab_candidate_pid_file "${JOB_ID}")
        strategy_lab_candidate_process_running "${_strategy_lab_candidate_pid}" && return 1
        [ ! -e "${_strategy_lab_candidate_pid}" ] && [ ! -L "${_strategy_lab_candidate_pid}" ] || return 1
    fi
    # Legacy cleanup commands can swallow a failed system query. Native
    # restoration may proceed only after a separate read-only proof of
    # absence for the full Lab rule/process/divert allocation, under FD9.
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
        "${SCRIPT_DIR}/python_runtime.sh" "${SCRIPT_DIR}/backend/strategy_lab_cleanup_evidence.py" || return 1
    fi
    return 0
}

strategy_lab_restore_running_state()
{
    # Only a verified STOPPED state may enter the shared guarded Start.
    # A failed or uncertain transition is not authorization for another Stop
    # or Start; the original lifecycle owner retains recovery authority.
    if strategy_lab_service_status_code; then _strategy_lab_current_status=0; else _strategy_lab_current_status=$?; fi
    printf 'S13_LAB_RESTORE_BEFORE_RC=%s\n' "${_strategy_lab_current_status}" >&2
    [ "${_strategy_lab_current_status}" -ne 0 ] || return 0
    [ "${_strategy_lab_current_status}" -eq 1 ] || return 1
    if strategy_lab_timed_service_action start "${STRATEGY_LAB_RESTORE_TIMEOUT}"; then _strategy_lab_start_rc=0; else _strategy_lab_start_rc=$?; fi
    printf 'S13_LAB_RESTORE_START_RC=%s\n' "${_strategy_lab_start_rc}" >&2
    [ "${_strategy_lab_start_rc}" -eq 0 ] || return 1
    if strategy_lab_verify_running; then _strategy_lab_after_rc=0; else _strategy_lab_after_rc=$?; fi
    printf 'S13_LAB_RESTORE_AFTER_RC=%s\n' "${_strategy_lab_after_rc}" >&2
    return "${_strategy_lab_after_rc}"
}
strategy_lab_restore_stopped_state(){ strategy_lab_verify_stopped; }

strategy_lab_write_restoration_result()
{
    _strategy_lab_restore_verified="$1"; _strategy_lab_restore_source="$2"; _strategy_lab_restore_final_state="$3"; _strategy_lab_restore_strategy_unchanged="$4"; _strategy_lab_restore_runtime_clean="$5"
    _strategy_lab_restore_output=$(strategy_lab_lifecycle_restoration_file)
    "${STRATEGY_LAB_JQ}" -nc --argjson verified "${_strategy_lab_restore_verified}" --arg source "${_strategy_lab_restore_source}" \
        --arg initial_state "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" --arg final_state "${_strategy_lab_restore_final_state}" \
        --argjson strategy_unchanged "${_strategy_lab_restore_strategy_unchanged}" --argjson temporary_runtime_clean "${_strategy_lab_restore_runtime_clean}" '
        {verified:$verified,source:$source,initial_state:$initial_state,final_state:$final_state,
         strategy_unchanged:$strategy_unchanged,temporary_runtime_clean:$temporary_runtime_clean}' > "${_strategy_lab_restore_output}" || return 1
    chmod 0644 "${_strategy_lab_restore_output}" || return 1
    # The existing GUI receipt is a projection, not recovery authority.
    # Resolve the original durable obligation BEFORE reporting verified=true.
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ] &&
       [ "${_strategy_lab_restore_verified}" = true ]; then
        if ! strategy_lab_durable_command complete "${JOB_DIR}/lifecycle-final.json" \
            "${_strategy_lab_restore_output}" >/dev/null; then
            rm -f "${_strategy_lab_restore_output}"
            return 1
        fi
    fi
    strategy_lab_record_json_field restoration "${_strategy_lab_restore_output}"
}

strategy_lab_verify_semantic_restoration()
{
    _strategy_lab_initial=$(strategy_lab_lifecycle_snapshot_file); _strategy_lab_final="${JOB_DIR}/lifecycle-final.json"
    strategy_lab_fetch_semantic_evidence "${_strategy_lab_final}" || return 1
    strategy_lab_semantic_snapshot_valid "${_strategy_lab_final}" "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" || return 1
    _strategy_lab_strategy_unchanged=false; _strategy_lab_runtime_clean=true
    # Raw argv hashes stay forensic and byte-exact. ONLY schema3 running
    # successors attested by original P2c may differ in per-generation
    # --hostlist-auto inbox filenames. Require the direct old->new WAL
    # predecessor, same pinned candidate, original generator, source roles
    # and the entire byte-preserving normalized argument vector.
    # All unbound/Voice/Legacy/STOPPED paths keep original strict equality.
    if "${STRATEGY_LAB_JQ}" -e --slurpfile initial "${_strategy_lab_initial}" '
        .effective_config_hash==$initial[0].effective_config_hash and
        .normal_firewall_hash==$initial[0].normal_firewall_hash and
        (.runtime_args_hash==$initial[0].runtime_args_hash or
            (.state=="RUNNING" and $initial[0].state=="RUNNING" and
             (.bound_auto|type)=="object" and
             ($initial[0].bound_auto|type)=="object" and
             .bound_auto.schema==1 and $initial[0].bound_auto.schema==1 and
             .bound_auto.owner_id != $initial[0].bound_auto.owner_id and
             .bound_auto.previous_id == $initial[0].bound_auto.owner_id and
             .bound_auto.candidate_sha256 == $initial[0].bound_auto.candidate_sha256 and
             .bound_auto.canonical_args_sha256 == $initial[0].bound_auto.canonical_args_sha256 and
             .bound_auto.original_args_sha256 == $initial[0].bound_auto.original_args_sha256 and
             .bound_auto.learning_roles_sha256 == $initial[0].bound_auto.learning_roles_sha256 and
             .bound_auto.learning_count == $initial[0].bound_auto.learning_count and
             .bound_auto.learning_count > 0))
    ' "${_strategy_lab_final}" >/dev/null; then _strategy_lab_strategy_unchanged=true; fi
    [ "${_strategy_lab_strategy_unchanged}" = true ] || { strategy_lab_write_restoration_result false zapret_service "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" false true || true; return 1; }
    strategy_lab_write_restoration_result true zapret_service "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" true "${_strategy_lab_runtime_clean}"
}

strategy_lab_restore_initial_service_state()
{
    if [ "${STRATEGY_LAB_DURABLE_OWNER:-0}" = 1 ]; then
        strategy_lab_load_durable_context || return 1
    fi
    if ! strategy_lab_cleanup_temporary_runtime; then strategy_lab_write_restoration_result false "${STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE:-unknown}" unknown false false || true; return 1; fi
    case "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" in
        RUNNING) strategy_lab_restore_running_state || { strategy_lab_write_restoration_result false "${STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE:-unknown}" unknown false true || true; return 1; } ;;
        STOPPED) strategy_lab_restore_stopped_state || { strategy_lab_write_restoration_result false "${STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE:-unknown}" unknown false true || true; return 1; } ;;
        '') return 0 ;;
        *) return 1 ;;
    esac
    if [ "${STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE}" = zapret_service ]; then strategy_lab_verify_semantic_restoration; return $?; fi
    strategy_lab_write_restoration_result true legacy-status "${STRATEGY_LAB_INITIAL_SERVICE_STATE}" true true
}
