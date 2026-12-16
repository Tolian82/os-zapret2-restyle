#!/bin/sh
# Shared Strategies/Voice runtime activation in the existing FD9 lifecycle.
# Source from zapret_service.sh. The native Config worker will own commit.
# This is not a standalone executor or a public GUI/configd Apply route.

apply_runtime_clear()
{
    APPLY_PHASE=idle
    APPLY_CANDIDATE=
    APPLY_BACKUP=
    APPLY_OLD=-
    APPLY_NEW=-
    APPLY_OLD_RUNNING=0
    APPLY_NEW_RUNNING=0
    APPLY_IPFW_INSTALLED=0
    APPLY_SAVE_ONLY=0
}

# #1052 P2 original FD9's single launcher boundary. A producer is
# authorized only for an exact original shared-work seal, validated native
# source profiles and schema-2 generation. The separate original queue,
# pretraffic zero seed, post-drop process and terminal epoch remain mandatory.
# No environment override, second Config owner or detached engine is allowed.
apply_runtime_observer_preflight()
{
    [ "$#" -eq 1 ] || return 64
    [ -d "$1" ] && [ ! -L "$1" ] &&
    [ -f "$1/dvtws.args" ] && [ ! -L "$1/dvtws.args" ] || return 69
    _apply_observer_map="$1/auto-detect-generation.json"
    _apply_native_schema=
    if ! /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto([=-]|[[:space:]]|$)' "$1/dvtws.args"; then
        # An active generation map without original native argv is untrusted.
        # P2h's inert preview has a DIFFERENT file name.
        [ ! -e "$_apply_observer_map" ] &&
        [ ! -L "$_apply_observer_map" ] || return 69
        return 0
    fi
    [ -f "$_apply_observer_map" ] &&
    [ ! -L "$_apply_observer_map" ] || {
        common_error "shared Apply: native observer lacks sealed generation"
        return 69
    }
    # Read-only: the original sealed native candidate must match this
    # release byte-for-byte BEFORE any durable Apply record or process stop.
    # Producer creation and fresh-inode checks belong solely to FD9 launcher.
    # A schema3 active map cannot take the schema2 single-observer path.
    # Schema is only a dispatcher hint; each native command independently
    # verifies the exact sealed original candidate, argv and FD9 owner.
    _apply_native_schema=$(/usr/local/bin/jq -er \
        '.schema | select(. == 2 or . == 3)' "$_apply_observer_map") || return 69
    case "$_apply_native_schema" in
        2)
            _apply_authorized=$("$PYTHON_RUNTIME" \
                "$BACKEND_DIR/auto_detect_post_drop.py" authorize "$1") || return 69
            [ "$_apply_authorized" = original-fd9-observer=authorized ] || return 69
            ;;
        3)
            _apply_authorized=$("$PYTHON_RUNTIME" \
                "$BACKEND_DIR/auto_detect_post_drop.py" authorize-learning "$1") || return 69
            [ "$_apply_authorized" = original-fd9-learning-release=authorized ] || return 69
            ;;
        *) return 69 ;;
    esac
}

apply_runtime_original_launcher_once()
{
    # This attempt may refuse before reaching launcher_start_once(), which
    # normally resets the reason. Never attribute an older attempt's failure.
    LAUNCHER_FAILURE_STAGE=
    LAUNCHER_STDERR_CODE=
    [ "$#" -eq 5 ] || [ "$#" -eq 7 ] || [ "$#" -eq 8 ] || return 64
    if [ "$#" -eq 8 ]; then
        case "$8" in --inherited-queue|--running-learning-d16) ;; *) return 64 ;; esac
    fi
    apply_runtime_observer_preflight "$ACTIVE_DIR" || return 69
    _apply_observer_witness=
    if [ "$#" -eq 8 ] && [ "$8" = --running-learning-d16 ]; then
        # A fresh WAL claim consumes the existing seed. Do not prepare,
        # capture, lock P2a or seal a second epoch here.
        [ "${_apply_native_schema:-}" = 3 ] && [ "$2" = "$ACTIVE_DIR/dvtws.args" ] &&
            [ "$1" = "$DVTWS_BIN" ] && [ "$3" = "$CHILD_PIDFILE" ] &&
            /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto=' "$2" || return 69
        _apply_d16_claim=$("$PYTHON_RUNTIME" "$BACKEND_DIR/auto_detect_effective_known.py" \
            claim-running-learning-d16-shell launch "$6" "$7" --inherited-queue) || return 69
        case "$_apply_d16_claim" in launch=*:p2k8i3:"$6":*) ;; *) return 70 ;; esac
        _apply_d16_candidate="${_apply_d16_claim#launch=}"
        _apply_d16_candidate="${_apply_d16_candidate%%:*}"
        case "$_apply_d16_candidate" in ""|*[!0-9a-f]*) return 70 ;; esac
        [ "${#_apply_d16_candidate}" = 64 ] || return 70
        _apply_observer_witness="${_apply_d16_claim#*:}"
        case "$_apply_observer_witness" in "p2k8i3:$6:"*) ;; *) return 70 ;; esac
        set -- "$1" "$2" "$3" "$4" "$5" "$6" "$_apply_d16_candidate" "$8"
    elif /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto=' \
        "$ACTIVE_DIR/dvtws.args"; then
        # A real active observer MUST carry the independently attested native
        # Config candidate and original shared-work generation. An old-boot/
        # rollback caller with no such provenance refuses before launching.
        [ "$#" -eq 7 ] || [ "$#" -eq 8 ] || return 69
        case "$6" in ""|*[!a-f0-9]*) return 69 ;; esac
        case "$7" in ""|*[!a-f0-9]*) return 69 ;; esac
        [ "${#6}" -eq 32 ] && [ "${#7}" -eq 64 ] || return 69
        # Exactly one verified original FD9 producer cohort and immutable
        # pretraffic epoch, BEFORE starting the only dvtws2. The schema3
        # capture carries all N native identities, not a single raw inode.
        case "$_apply_native_schema" in
            2)
                [ "$#" -eq 7 ] || return 69
                _apply_producer=$("$PYTHON_RUNTIME" \
                    "$BACKEND_DIR/auto_detect_post_drop.py" prepare) || return 69
                [ "$_apply_producer" = original-fd9-producer=prepared ] || return 69
                _apply_observer_witness=$("$PYTHON_RUNTIME" \
                    "$BACKEND_DIR/auto_detect_post_drop.py" capture) || return 69
                case "$_apply_observer_witness" in p2k8i:*) ;; *) return 69 ;; esac
                _apply_observer_seed=$("$PYTHON_RUNTIME" \
                    "$BACKEND_DIR/auto_detect_post_drop.py" seal-epoch "$6" "$7") || return 69
                [ "$_apply_observer_seed" = original-fd9-pretraffic=sealed ] || return 69
                ;;
            3)
                if [ "$#" -eq 8 ]; then
                    # The original coordinator prepared the qualified producer
                    # and holds P2a before Config. Never initialize or reacquire
                    # worker.lock under the native Config lock.
                    _apply_observer_witness=$("$PYTHON_RUNTIME" \
                        "$BACKEND_DIR/auto_detect_post_drop.py" capture-learning "$ACTIVE_DIR" "$8") || return 69
                else
                    _apply_producer=$("$PYTHON_RUNTIME" \
                        "$BACKEND_DIR/auto_detect_post_drop.py" prepare-learning "$ACTIVE_DIR") || return 69
                    [ "$_apply_producer" = original-fd9-learning-producer=prepared ] || return 69
                    _apply_observer_witness=$("$PYTHON_RUNTIME" \
                        "$BACKEND_DIR/auto_detect_post_drop.py" capture-learning "$ACTIVE_DIR") || return 69
                fi
                case "$_apply_observer_witness" in "p2k8i3:$6:"*) ;; *) return 69 ;; esac
                if [ "$#" -eq 8 ]; then
                    _apply_observer_seed=$("$PYTHON_RUNTIME" \
                        "$BACKEND_DIR/auto_detect_post_drop.py" seal-learning-epoch \
                        "$6" "$7" "$_apply_observer_witness" "$8") || return 69
                else
                    _apply_observer_seed=$("$PYTHON_RUNTIME" \
                        "$BACKEND_DIR/auto_detect_post_drop.py" seal-learning-epoch \
                        "$6" "$7" "$_apply_observer_witness") || return 69
                fi
                [ "$_apply_observer_seed" = original-fd9-learning-pretraffic=sealed ] || return 69
                ;;
            *) return 69 ;;
        esac
    else
        # An ordinary/preview release may never create an active epoch.
        [ "$#" -eq 5 ] || return 69
    fi
    if [ "$#" -eq 8 ] && [ "$8" = --running-learning-d16 ]; then
        launcher_start_once "$1" "$2" "$3" "$4" "$5" 3<&- 4<&- || return 70
    elif [ "$#" -eq 8 ]; then
        # The single original engine/daemon must never retain the P2a OFD.
        launcher_start_once "$1" "$2" "$3" "$4" "$5" 3<&- || return 1
    else
        launcher_start_once "$1" "$2" "$3" "$4" "$5" || return 1
    fi
    if [ -n "$_apply_observer_witness" ]; then
        _apply_observer_pid=$(common_pidfile_read "$CHILD_PIDFILE") || {
            [ "${8:-}" = --running-learning-d16 ] || launcher_stop "$CHILD_PIDFILE" 5
            return 70
        }
        # Exact original PID/birth/absolute executable and original producer
        # inodes must survive --user=nobody and finish root reownership BEFORE
        # existing shared firewall_shared_runtime install.
        case "$_apply_native_schema" in
            2)
                _apply_observer_result=$("$PYTHON_RUNTIME" \
                    "$BACKEND_DIR/auto_detect_post_drop.py" restore \
                    "$_apply_observer_witness" "$_apply_observer_pid" "$DVTWS_BIN") || {
                    launcher_stop "$CHILD_PIDFILE" 5
                    return 70
                }
                [ "$_apply_observer_result" = original-fd9-postdrop=attested ] || {
                    launcher_stop "$CHILD_PIDFILE" 5
                    return 70
                }
                ;;
            3)
                _apply_observer_result=$("$PYTHON_RUNTIME" \
                    "$BACKEND_DIR/auto_detect_post_drop.py" restore-learning \
                    "$_apply_observer_witness" "$_apply_observer_pid" \
                    "$DVTWS_BIN" "$6" "$7") || {
                    [ "${8:-}" = --running-learning-d16 ] || launcher_stop "$CHILD_PIDFILE" 5
                    return 70
                }
                [ "$_apply_observer_result" = original-fd9-learning-postdrop=attested ] || {
                    [ "${8:-}" = --running-learning-d16 ] || launcher_stop "$CHILD_PIDFILE" 5
                    return 70
                }
                ;;
            *) [ "${8:-}" = --running-learning-d16 ] || launcher_stop "$CHILD_PIDFILE" 5; return 70 ;;
        esac
    fi
}

# Independent, read-only census of the ONE shared engine. A stale,
# absent or replaced PID file cannot make a live dvtws2 process disappear.
# Use the established process_query.sh wrapper (FreeBSD -xww / ax adapter),
# not a new daemon, lock or process owner.
apply_runtime_attest_engine_inventory()
{
    _apply_census_bin="${COMMON_PS_BIN:-/bin/ps}"
    [ -x "$_apply_census_bin" ] || return 69
    _apply_census_processes=$("$_apply_census_bin" ax -o pid= -o command=) || return 69
    # ps lists the executable as the first command token (column 2).
    # Never scan later argv: a shell/diagnostic command mentioning the
    # dvtws2 path is NOT another running engine. Keep strict PID equality
    # so genuine duplicate or orphan engine processes still fail closed.
    _apply_census_pids=$(printf '%s\n' "$_apply_census_processes" |
        awk -v expected="$DVTWS_BIN" '
            $1 ~ /^[0-9]+$/ && $2 == expected { print $1 }
        ') || return 69
    if [ "$_apply_engine" = 1 ]; then
        _apply_census_pid=$(common_pidfile_read "$CHILD_PIDFILE") || return 69
        [ -n "$_apply_census_pids" ] &&
        [ "$_apply_census_pids" = "$_apply_census_pid" ] || {
            common_error "shared Apply: unexpected or untracked dvtws2 process"
            return 69
        }
    else
        [ -z "$_apply_census_pids" ] || {
            common_error "shared Apply: dvtws2 process without valid PID owner"
            return 69
        }
    fi
}

apply_runtime_probe()
{
    _apply_probe_stage=input
    [ "$#" -eq 2 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69
    case "$1" in /*) ;; *) return 64 ;; esac
    case "$2" in 0|1) ;; *) return 64 ;; esac
    case "$1" in "$ACTIVE_DIR"/*) common_error "candidate inside active runtime"; return 69 ;; esac
    _apply_probe_stage=candidate-shape
    [ -d "$1" ] && [ ! -L "$1" ] &&
    [ -f "$1/voice-plan.json" ] &&
    [ "$1" != "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    _apply_probe_stage=candidate-modes
    validator_validate_runtime_modes "$1" || return 1
    _apply_probe_stage=candidate-observer
    apply_runtime_observer_preflight "$1" || return 69
    _apply_probe_stage=candidate-engine
    if [ "$2" = 1 ]; then
        [ -x "$DVTWS_BIN" ] || return 1
        validator_validate_engine_mapped "$DVTWS_BIN" "$1/dvtws.args" \
            "$ACTIVE_DIR" "$1" "${PYTHON_BIN:-${PYTHON_RUNTIME:-/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh}}" || return 1
    fi
    _apply_probe_stage=owner-pair
    _apply_engine=0
    _apply_supervisor=0
    launcher_is_running "$CHILD_PIDFILE" && _apply_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _apply_supervisor=1
    [ "$_apply_engine" = "$_apply_supervisor" ] || {
        common_error "shared Apply: incomplete previous engine/supervisor"
        return 69
    }
    _apply_probe_stage=owner-census
    apply_runtime_attest_engine_inventory || return 69
    if [ "$_apply_engine" = 1 ]; then
        if [ -f "$ACTIVE_DIR/voice-plan.json" ]; then
            _apply_probe_stage=owner-ipfw
            firewall_shared_runtime verify - "$ACTIVE_DIR" || return 69
        else
            # First common Strategies/Voice Apply from a live ordinary
            # Strategies runtime. Require BOTH exact process/supervisor
            # identity and the old-owned TCP/UDP divert rules. The adapter
            # reconstructs that bounded old manifest from installed files
            # and rejects foreign rules/tables before the durable journal.
            # The same FD9 owns the later atomic handoff and IPFW rollback.
            _apply_probe_stage=owner-legacy
            apply_runtime_observe_live_legacy || return 69
            _apply_probe_stage=owner-ipfw
            firewall_shared_runtime verify-legacy "$ACTIVE_DIR" "$1" || return 69
        fi
    else
        # On a genuine first HTTPS Strategies Apply, the clean OPNsense
        # kernel can have NEITHER ipfw NOR ipdivert loaded. The read-only
        # adapter cannot list rules in that precise ENOPROTOOPT state.
        # Reuse the stock cold-boot classifier only after the engine,
        # supervisor and independent process census above all passed.
        # No module is loaded here. The existing native activation later
        # prepares IPFW under original FD9 and repeats ownership checks.
        # Loaded, partial or ambiguous kernels always use exact IPFW
        # manifest verification; never guess "empty" from a query error.
        _apply_probe_stage=stopped-ipfw
        if command -v shared_apply_ipfw_kernel_absent_service >/dev/null 2>&1 &&
           shared_apply_ipfw_kernel_absent_service; then
            :
        else
            firewall_shared_runtime verify "$1" - || return 69
        fi
    fi
    _apply_probe_stage=
    return 0
}


# Read-only legacy observation for a future reversible native handoff.
# This verifies registered engine/supervisor, one complete old runtime and
# old kernel presence. It is NOT exact IPFW ownership or stop authorization.
apply_runtime_observe_live_legacy()
{
    [ "$#" -eq 0 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    [ ! -e "$ACTIVE_DIR/voice-plan.json" ] &&
    [ ! -L "$ACTIVE_DIR/voice-plan.json" ] || return 69
    for _legacy_item in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$ACTIVE_DIR/$_legacy_item" ] &&
        [ ! -L "$ACTIVE_DIR/$_legacy_item" ] || return 69
    done
    launcher_is_running "$CHILD_PIDFILE" || return 69
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 69
    _apply_engine=1
    apply_runtime_attest_engine_inventory || return 69
    orchestrator_runtime_is_complete \
        "$CHILD_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" \
        "$RULE_BASE" "$RULE_MAX" "$ACTIVE_DIR" || return 69
    launcher_is_running "$CHILD_PIDFILE" &&
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"
}

# #1052 P2: an old RUNNING native observer cannot be stopped merely
# because a new candidate passed validation. Raw/debug may still be open
# and the original v2 pending/ACK chain belongs to that old generation.
# Until its authenticated final handoff is complete, refuse BEFORE process
# stop, tree swap or new shared-Apply journal. No file or Config mutation.
# This is a safety gate, NOT evidence that generation turnover is finished.
apply_runtime_observer_retirement_preflight()
{
    [ "$#" -eq 0 ] || return 64
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69
    _apply_retirement_args="$ACTIVE_DIR/dvtws.args"
    _apply_retirement_map="$ACTIVE_DIR/auto-detect-generation.json"
    [ -f "$_apply_retirement_args" ] && [ ! -L "$_apply_retirement_args" ] &&
        [ -r "$_apply_retirement_args" ] || return 69
    if [ -e "$_apply_retirement_map" ] || [ -L "$_apply_retirement_map" ]; then
        common_error "shared Apply: old observer needs durable generation handoff before stop"
        return 69
    fi
    if /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto([=-]|[[:space:]]|$)' \
        "$_apply_retirement_args"; then
        common_error "shared Apply: old observer needs durable generation handoff before stop"
        return 69
    else
        _apply_retirement_grep_status=$?
        [ "$_apply_retirement_grep_status" -eq 1 ] || return 69
    fi
    return 0
}

# A stopped previous release can also retain old-generation raw/debug.
# This read-only gate runs BEFORE the replacement Apply journal or tree swap.
apply_runtime_observer_previous_preflight()
{
    case "$#:${1:-}" in 0:|1:--inherited-queue) ;; *) return 64 ;; esac
    case "${_apply_engine:-}" in 0|1) ;; *) return 69 ;; esac
    if [ "$#" -eq 1 ]; then
        [ "$_apply_engine" = 0 ] && ( : <&3 ) 2>/dev/null || return 69
    fi
    # TZ6v4: a RUNNING schema3 generation legitimately owns native
    # --hostlist-auto on learning profiles. Authenticate the existing exact
    # generation/argv and original PID-bound epoch BEFORE routing to the
    # already qualified FD9 Stop/retirement path. This is read-only;
    # the actual Stop independently repeats these guards before signaling.
    if [ "$_apply_engine" = 1 ] &&
       [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] &&
       [ ! -L "$ACTIVE_DIR/auto-detect-generation.json" ]; then
        apply_runtime_observer_preflight "$ACTIVE_DIR" || return 69
        if [ "$_apply_native_schema" = 3 ]; then
            _apply_learning_epoch=$("$PYTHON_RUNTIME" \
                "$BACKEND_DIR/auto_detect_minute.py" --pre-retire) || return 69
            [ "$_apply_learning_epoch" = \
              auto-detect-retire=original-learning-running-attested ] || return 69
            return 0
        fi
    fi
    if [ "$_apply_engine" = 0 ] &&
       { [ -e "$ACTIVE_DIR/auto-detect-generation.json" ] ||
         [ -L "$ACTIVE_DIR/auto-detect-generation.json" ]; }; then
        # One completed original Stop may authorize a DIFFERENT new Apply
        # generation. The existing old epoch must durably prove all pending
        # data ACKed and old inodes archived; both original FD9 and the old
        # process-free journal are rechecked, including the single prepared/
        # activating predecessor before ACTIVE_DIR is replaced.
        _apply_retired_ready=$("$PYTHON_RUNTIME" \
            "$BACKEND_DIR/auto_detect_minute.py" --retired-ready "$@") || return 69
        [ "$_apply_retired_ready" = auto-detect-retire=ready ] || return 69
        return 0
    fi
    if [ "$_apply_engine" = 1 ] ||
       [ -e "$ACTIVE_DIR/dvtws.args" ] ||
       [ -L "$ACTIVE_DIR/dvtws.args" ] ||
       [ -e "$ACTIVE_DIR/auto-detect-generation.json" ] ||
       [ -L "$ACTIVE_DIR/auto-detect-generation.json" ]; then
        apply_runtime_observer_retirement_preflight || return 69
    fi
    return 0
}

# Final activation preflight: all refusal-only probes precede the existing
# firewall prerequisites. This never acquires a new lock, writes Config,
# starts a process, or touches the durable Apply journal.
apply_runtime_preflight()
{
    [ "$#" -eq 2 ] || { [ "$#" -eq 3 ] && [ "$3" = --inherited-queue ]; } || return 64
    apply_runtime_probe "$1" "$2" || return $?
    # Includes a stopped predecessor with retained old-generation data.
    apply_runtime_observer_previous_preflight ${3:+"$3"} || return 69
    if [ "${APPLY_EXPECT_STOPPED:-0}" = 1 ]; then
        [ "$_apply_engine" = 0 ] &&
            ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE" || return 69
    fi
    # The decision was made before PREPARED. If the read-only original
    # probe no longer proves STOPPED, do not convert SAVE_ONLY into STOP
    # or any other physical action. No install or signal has happened.
    APPLY_SAVE_ONLY=0
    if [ "${APPLY_EXPECT_SAVE_ONLY:-0}" = 1 ]; then
        [ "$_apply_engine:$2" = 0:0 ] &&
            ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE" || return 69
        APPLY_SAVE_ONLY=1
    fi
    # Inherited P2a only admits the existing STOPPED learning successor
    # or explicitly qualified retired inert successor. Reject all other
    # shapes before firewall_prepare can load modules or alter sysctls,
    # and before publishing the in-memory prepared state. Do not grant a
    # RUNNING learning cutover just because a queue descriptor is present.
    if [ "$#" -eq 3 ]; then
        [ "$_apply_engine" = 0 ] || return 69
        if [ "$2" = 1 ]; then
            if [ "${APPLY_EXPECT_RETIRED_INERT_START:-0}" = 1 ]; then
                [ "${APPLY_EXPECT_STOPPED:-0}" = 1 ] && [ "$APPLY_SAVE_ONLY" = 0 ] &&
                    [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] &&
                    [ ! -L "$ACTIVE_DIR/auto-detect-generation.json" ] &&
                    [ ! -e "$1/auto-detect-generation.json" ] &&
                    [ ! -L "$1/auto-detect-generation.json" ] &&
                    ! /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto([=-]|[[:space:]]|$)' "$1/dvtws.args" ||
                    return 69
            else
                /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto=' "$1/dvtws.args" || return 69
            fi
        else
            [ "$APPLY_SAVE_ONLY" = 1 ] &&
                [ ! -e "$1/auto-detect-generation.json" ] &&
                [ ! -L "$1/auto-detect-generation.json" ] &&
                ! /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto=' "$1/dvtws.args" ||
                return 69
        fi
    fi
    # The actual engine activation still repeats all observations after
    # the durable "activating" record (an external actor may change IPFW).
    # Only this second phase is permitted to initialize firewall modules.
    if [ "$2" = 1 ]; then firewall_prepare || return 1; fi
    APPLY_CANDIDATE="$1"
    APPLY_NEW_RUNNING="$2"
    APPLY_OLD_RUNNING="$_apply_engine"
    APPLY_PHASE=prepared
    APPLY_BACKUP=
    APPLY_OLD=-
    APPLY_NEW=-
    APPLY_IPFW_INSTALLED=0
}

apply_runtime_restore_quiesce()
{
    # Private joined quiescent continuation: the native caller must independently
    # attest the joined WAL, restored Found, base Config, old IPFW and the
    # exact installed candidate/backup with zero native processes under
    # original FD9/Config/P2. This argument is NOT a CLI admission token.
    case "$#" in
        0) ;;
        1) case "$1" in quiescent|candidate-quiescent) ;; *) return 64 ;; esac ;;
        3) [ "$1" = candidate-engine-only ] || return 64 ;;
        *) return 64 ;;
    esac
    [ "${APPLY_PHASE:-idle}" != idle ] || return 69
    # Same original Stop boundary as replacement Apply: retain the monitor
    # PID even if its pidfile disappears, and prove the engine census empty
    # before touching IPFW, the backup or the previous launcher.
    _apply_restore_monitor_pid=
    if [ "$#" -eq 0 ] && supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        _apply_restore_monitor_pid=$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE") || return 70
    fi
    if [ "$#" -eq 1 ]; then
        # The caller proved zero processes: D15 alone, or the claimed
        # candidate with a fully identified kernel image. Never Stop
        # an owner that appeared after that proof.
        [ -n "$APPLY_BACKUP" ] || return 69
        case "$1" in
            quiescent)
                [ "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:${APPLY_SAVE_ONLY:-0}" = installed:1:1:0:0 ] &&
                    [ "$APPLY_OLD" = "$APPLY_BACKUP" ] && [ "$APPLY_NEW" = - ] || return 69 ;;
            candidate-quiescent)
                case "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:${APPLY_SAVE_ONLY:-0}" in
                    installed:1:1:0:0|installed:1:1:1:0)
                        [ "$APPLY_OLD" = "$APPLY_BACKUP" ] || return 69 ;;
                    installed:0:1:0:0|installed:0:1:1:0)
                        [ "$APPLY_OLD" = - ] || return 69 ;;
                    *) return 69 ;;
                esac
                [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 69 ;;
        esac
        for _apply_restore_pidfile in "$CHILD_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" "$SUPERVISOR_DAEMON_PIDFILE"; do
            [ ! -e "$_apply_restore_pidfile" ] && [ ! -L "$_apply_restore_pidfile" ] || return 70
        done
    elif [ "$#" -eq 3 ]; then
        # Original native guard proved exactly the claimed candidate engine,
        # with no supervisor. Do not select or signal a later monitor.
        case "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:${APPLY_SAVE_ONLY:-0}" in
            installed:1:1:0:0|installed:1:1:1:0)
                [ "$APPLY_OLD" = "$APPLY_BACKUP" ] || return 69 ;;
            installed:0:1:0:0|installed:0:1:1:0)
                [ "$APPLY_OLD" = - ] || return 69 ;;
            *) return 69 ;;
        esac
        [ -n "$APPLY_BACKUP" ] && [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 69
        for _apply_restore_pidfile in "$SUPERVISOR_MONITOR_PIDFILE" "$SUPERVISOR_DAEMON_PIDFILE"; do
            [ ! -e "$_apply_restore_pidfile" ] && [ ! -L "$_apply_restore_pidfile" ] || return 70
        done
        # The existing graceful launcher Stop checks the pinned PID and
        # native birth before TERM. No force or fallback to an unpinned stop.
        launcher_stop "$CHILD_PIDFILE" 5 classify-timeout "$2" "$3" || return 70
        for _apply_restore_pidfile in "$SUPERVISOR_MONITOR_PIDFILE" "$SUPERVISOR_DAEMON_PIDFILE"; do
            [ ! -e "$_apply_restore_pidfile" ] && [ ! -L "$_apply_restore_pidfile" ] || return 70
        done
    elif [ "${APPLY_SAVE_ONLY:-0}" = 1 ]; then
        # SAVE_ONLY rollback may restore the old detached tree, never
        # stop an unexpected process that appeared after our proof.
        [ "$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = 0:0:0 ] &&
            ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE" || return 70
    else
        orchestrator_stop_processes "$SUPERVISOR_DAEMON_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" \
            "$CHILD_PIDFILE" 5 || return 70
    fi
    if supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" ||
       launcher_is_running "$CHILD_PIDFILE" ||
       { [ -n "$_apply_restore_monitor_pid" ] &&
         common_process_matches "$_apply_restore_monitor_pid" "$SUPERVISOR_LOOP"; }; then
        common_error "RESTORE_FAILED: engine or monitor survived stop"
        return 70
    fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || {
        common_error "RESTORE_FAILED: orphan engine after stop"
        return 70
    }
    if [ "$APPLY_IPFW_INSTALLED" = 1 ]; then
        firewall_shared_runtime rollback "$APPLY_OLD" "$APPLY_NEW" || {
            common_error "RESTORE_FAILED: IPFW rollback"
            return 70
        }
    fi
    firewall_shared_runtime verify "$APPLY_CANDIDATE" "$APPLY_OLD" || {
        common_error "RESTORE_FAILED: previous IPFW state"
        return 70
    }
    return 0
}

# Joined rollback uses the original stop/kernel half WITHOUT restoring the
# old tree/engine until the original Found writer has restored its files.
apply_runtime_restore()
{
    # Only the joined private quiesce path may use candidate-quiescent.
    [ "$#" -eq 0 ] || { [ "$#" -eq 1 ] && [ "$1" = quiescent ]; } || return 64
    apply_runtime_restore_quiesce "$@" || return $?
    if [ "$APPLY_PHASE" != prepared ]; then
        atomic_restore_tree "$ACTIVE_DIR" "$APPLY_BACKUP" || {
            common_error "RESTORE_FAILED: runtime tree"
            return 70
        }
    fi
    if [ "$APPLY_OLD_RUNNING" = 1 ]; then
        apply_runtime_original_launcher_once "$DVTWS_BIN" "$ACTIVE_DIR/dvtws.args" \
            "$CHILD_PIDFILE" "$DVTWS_LOG" 5 || {
            common_error "RESTORE_FAILED: previous engine"
            return 70
        }
        supervisor_start "$SUPERVISOR_LOOP" "$SUPERVISOR_DAEMON_PIDFILE" \
            "$SUPERVISOR_MONITOR_PIDFILE" "$CHILD_PIDFILE" \
            "$SERVICE_SCRIPT" "$DVTWS_BIN" "$SUPERVISOR_LOG" || {
            common_error "RESTORE_FAILED: previous supervisor"
            return 70
        }
    fi
    apply_runtime_clear
}

# Preserve the *first* genuine launcher failure before original rollback
# may launch the previous owner and overwrite launcher-global observations.
# This is only in-memory causality. Original FD9 persists its own receipt.
apply_runtime_abort_after_launcher_failure()
{
    [ "$#" -eq 1 ] || [ "$#" -eq 2 ] || return 64
    _apply_failed_stage="${LAUNCHER_FAILURE_STAGE:-}"
    _apply_failed_stderr="${LAUNCHER_STDERR_CODE:-}"
    APPLY_EARLY_ENGINE_STDERR_CODE=
    if apply_runtime_finish_abort "${2:-ordinary}" "$1"; then
        # A successfully returned abort cannot erase a failed engine Start.
        _apply_failed_rc=70
    else
        _apply_failed_rc=$?
    fi
    case "$_apply_failed_stage" in
        no-live-pid|stability-unverified)
            APPLY_EARLY_ENGINE_FAILURE="$_apply_failed_stage"
            APPLY_EARLY_ENGINE_STDERR_CODE="$_apply_failed_stderr" ;;
    esac
    return "$_apply_failed_rc"
}

apply_runtime_abort()
{
    _apply_reason="$1"
    if apply_runtime_restore; then
        common_error "$_apply_reason; previous runtime restored"
        return 1
    fi
    common_error "RESTORE_FAILED: $_apply_reason; rollback artifacts retained"
    return 70
}

# Joined Found has two durable obligations. Never relaunch the old runtime
# from the ordinary shell abort while the original P2 writer's postimages
# still belong to the candidate. Keep the exact partial physical image for
# the original joined rollback; an uncertain result is not restored.
apply_runtime_finish_abort()
{
    [ "$#" -eq 2 ] || return 64
    case "$1" in
        ordinary) apply_runtime_abort "$2" ;;
        joined-found|joined-stopped-found)
            common_error "$2; joined Found recovery required"
            return 70 ;;
        *) return 64 ;;
    esac
}

apply_runtime_activate_prepare()
{
    APPLY_ACTIVATION_STEP=D14
    APPLY_EARLY_ENGINE_FAILURE=
    APPLY_EARLY_ENGINE_STDERR_CODE=
    APPLY_IPFW_ATTACH_FAILURE=
    APPLY_IPFW_ATTACH_STDERR_CODE=
    [ "$#" -eq 2 ] || [ "$#" -eq 3 ] || [ "$#" -eq 4 ] || [ "$#" -eq 5 ] || return 64
    if [ "$#" -eq 5 ]; then
        [ "$5" = --inherited-queue ] || return 64
        case "$2" in
            1) ;;
            0)
                # Private disabled successor of a fully retired Auto owner.
                # Only the stopped SAVE_ONLY actuator may borrow this
                # descriptor; the read-only original retirement gate below
                # proves the actual prior map and historical owner.
                [ "${APPLY_EXPECT_STOPPED:-0}" = 1 ] &&
                    [ "${APPLY_EXPECT_SAVE_ONLY:-0}" = 1 ] &&
                    [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] &&
                    [ ! -L "$ACTIVE_DIR/auto-detect-generation.json" ] || return 69 ;;
            *) return 64 ;;
        esac
        ( : <&3 ) 2>/dev/null || return 69
    fi
    # The optional third argument is already recorded in the durable shared
    # Apply journal before this invocation. Keep normal boot/legacy callers
    # on their original 2-argument API and original PID layout.
    if [ "$#" -ge 3 ]; then
        case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
        [ "${#3}" -eq 32 ] || return 64
    fi
    if [ "$#" -ge 4 ]; then
        case "$4" in ""|*[!a-f0-9]*) return 64 ;; esac
        [ "${#4}" -eq 64 ] || return 64
    fi
    apply_runtime_preflight "$1" "$2" ${5:+"$5"} || return $?
    APPLY_ACTIVATION_STEP=D15
    if [ "$#" -ge 3 ]; then
        APPLY_BACKUP=$(atomic_install_tree "$APPLY_CANDIDATE" "$ACTIVE_DIR" "$BACKUP_ROOT" "$3") || {
            apply_runtime_clear
            return 1
        }
    else
        APPLY_BACKUP=$(atomic_install_tree "$APPLY_CANDIDATE" "$ACTIVE_DIR" "$BACKUP_ROOT") || {
            apply_runtime_clear
            return 1
        }
    fi
    APPLY_PHASE=installed
    if [ "$APPLY_OLD_RUNNING" = 1 ]; then
        [ -n "$APPLY_BACKUP" ] || {
            apply_runtime_abort "missing previous release backup"
            return $?
        }
        APPLY_OLD="$APPLY_BACKUP"
        # supervisor_stop removes its PID files even after an unsuccessful
        # signal. Keep the original monitor PID so an untracked survivor
        # cannot coexist with the new native engine after ON -> ON reapply.
        _apply_old_monitor_pid=$(supervisor_pidfile_read "$SUPERVISOR_MONITOR_PIDFILE") || {
            common_error "shared Apply: old monitor identity disappeared"
            return 70
        }
        orchestrator_stop_processes "$SUPERVISOR_DAEMON_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" \
            "$CHILD_PIDFILE" 5 || return 70
        if common_process_matches "$_apply_old_monitor_pid" "$SUPERVISOR_LOOP" ||
           supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" ||
           launcher_is_running "$CHILD_PIDFILE"; then
            # The installed candidate and exact old release backup remain
            # available for the journal's requires-review path. Do not
            # auto-restore or start a second engine while ownership is mixed.
            common_error "shared Apply: old engine or monitor survived stop"
            return 70
        fi
        # A missing child PID file is not evidence of no live engine.
        # Reuse the existing exact-binary process census before restarting.
        _apply_engine=0
        apply_runtime_attest_engine_inventory || {
            common_error "shared Apply: orphan engine after previous stop"
            return 70
        }
    fi
    return 0
}

# Private joined continuation. The original FD9/Config/P2 caller must
# prove its exact one-shot claim and close borrowed descriptors in the
# child before entering this seam. STOPPED and RUNNING retain distinct
# old-owner/kernel prerequisites and share the same physical actuator.
apply_runtime_activate_finish()
{
    [ "$#" -ge 1 ] || return 64
    _apply_finish_mode="$1"
    shift
    case "$_apply_finish_mode" in
        ordinary) ;;
        joined-found|joined-stopped-found)
            [ "$#" -eq 4 ] && [ "$2" = 1 ] || return 64
            case "$3" in ""|*[!a-f0-9]*) return 64 ;; esac
            case "$4" in ""|*[!a-f0-9]*) return 64 ;; esac
            [ "${#3}" -eq 32 ] && [ "${#4}" -eq 64 ] || return 64
            case "$_apply_finish_mode" in
                joined-found)
                    [ "$APPLY_OLD_RUNNING" = 1 ] && [ "$APPLY_OLD" = "$APPLY_BACKUP" ] || return 69 ;;
                joined-stopped-found)
                    [ "$APPLY_OLD_RUNNING" = 0 ] && [ "$APPLY_OLD" = - ] || return 69 ;;
            esac
            [ "$APPLY_PHASE:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED:${APPLY_SAVE_ONLY:-0}" = installed:1:0:0 ] &&
                [ "$APPLY_NEW" = - ] && [ "$APPLY_CANDIDATE" = "$1" ] &&
                [ "$APPLY_BACKUP" = "$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$3" ] &&
                [ -d "$APPLY_BACKUP" ] && [ ! -L "$APPLY_BACKUP" ] || return 69
            for _apply_finish_pidfile in "$CHILD_PIDFILE" "$SUPERVISOR_MONITOR_PIDFILE" "$SUPERVISOR_DAEMON_PIDFILE"; do
                [ ! -e "$_apply_finish_pidfile" ] && [ ! -L "$_apply_finish_pidfile" ] || return 70
            done
            ! supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" &&
                ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE" &&
                ! launcher_is_running "$CHILD_PIDFILE" || return 70
            _apply_engine=0
            apply_runtime_attest_engine_inventory || return 70
            atomic_verify_tree "$APPLY_CANDIDATE" "$ACTIVE_DIR" || return 70
            [ -f "$ACTIVE_DIR/dvtws.args" ] && [ ! -L "$ACTIVE_DIR/dvtws.args" ] &&
                [ -r "$ACTIVE_DIR/dvtws.args" ] || return 69
            if /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto([=-]|[[:space:]]|$)' "$ACTIVE_DIR/dvtws.args"; then
                return 69
            else
                [ "$?" -eq 1 ] || return 70
            fi
            apply_runtime_observer_preflight "$ACTIVE_DIR" || return 69
            firewall_shared_runtime verify "$APPLY_CANDIDATE" "$APPLY_OLD" || return 70
            ;;
        *) return 64 ;;
    esac
    APPLY_ACTIVATION_STEP=D16
    if [ "$APPLY_NEW_RUNNING" = 1 ]; then
        APPLY_NEW="$ACTIVE_DIR"
        if /usr/bin/grep -Eq -- '(^|[[:space:]])--hostlist-auto=' \
            "$ACTIVE_DIR/dvtws.args"; then
            # Never synthesize a candidate digest from argv or an old owner.
            [ "$#" -eq 4 ] || [ "$#" -eq 5 ] || {
                apply_runtime_finish_abort "$_apply_finish_mode" "original observer candidate unavailable"
                return $?
            }
            if [ "$#" -eq 5 ]; then
                apply_runtime_original_launcher_once "$DVTWS_BIN" "$ACTIVE_DIR/dvtws.args" \
                    "$CHILD_PIDFILE" "$DVTWS_LOG" 5 "$3" "$4" "$5" || {
                    apply_runtime_abort_after_launcher_failure "replacement observer failed" "$_apply_finish_mode"
                    return $?
                }
            else
                apply_runtime_original_launcher_once "$DVTWS_BIN" "$ACTIVE_DIR/dvtws.args" \
                    "$CHILD_PIDFILE" "$DVTWS_LOG" 5 "$3" "$4" || {
                    apply_runtime_abort_after_launcher_failure "replacement observer failed" "$_apply_finish_mode"
                    return $?
                }
            fi
        else
            if [ "$#" -eq 5 ]; then
                # Retired Auto history remains pinned in the caller, but the
                # inert engine and supervisor must not inherit its P2a OFD.
                apply_runtime_original_launcher_once "$DVTWS_BIN" "$ACTIVE_DIR/dvtws.args" \
                    "$CHILD_PIDFILE" "$DVTWS_LOG" 5 3<&- || {
                    apply_runtime_abort_after_launcher_failure "replacement engine failed" "$_apply_finish_mode"
                    return $?
                }
            else
                apply_runtime_original_launcher_once "$DVTWS_BIN" "$ACTIVE_DIR/dvtws.args" \
                    "$CHILD_PIDFILE" "$DVTWS_LOG" 5 || {
                    apply_runtime_abort_after_launcher_failure "replacement engine failed" "$_apply_finish_mode"
                    return $?
                }
            fi
        fi
    fi
    APPLY_ACTIVATION_STEP=D17
    if [ "$APPLY_OLD_RUNNING" = 1 ] || [ "$APPLY_NEW_RUNNING" = 1 ]; then
        # The original firewall_shared_runtime() shell function captures
        # only the adapter's exact fixed refusal. Do not use $(...) here:
        # shell-scope activation and rollback must stay in the FD9 caller.
        if firewall_shared_runtime install "$APPLY_OLD" "$APPLY_NEW"; then
            APPLY_IPFW_INSTALLED=1
        else
            _apply_ipfw_rejected_add=0
            # Capture before verify/rollback can overwrite the adapter globals.
            _apply_ipfw_stderr_code="${FIREWALL_SHARED_ATTACH_STDERR_CODE:-}"
            [ "${FIREWALL_SHARED_ATTACH_CAUSE:-}" = rule-add-rejected ] &&
                _apply_ipfw_rejected_add=1
            firewall_shared_runtime verify "$APPLY_CANDIDATE" "$APPLY_OLD" || {
                common_error "RESTORE_FAILED: shared IPFW install"
                return 70
            }
            if apply_runtime_finish_abort "$_apply_finish_mode" "IPFW activation failed"; then
                _apply_ipfw_abort_rc=0
            else
                _apply_ipfw_abort_rc=$?
            fi
            if [ "$_apply_ipfw_abort_rc" -eq 1 ] &&
               [ "$_apply_ipfw_rejected_add" -eq 1 ]; then
                APPLY_IPFW_ATTACH_FAILURE=rule-add-rejected
                APPLY_IPFW_ATTACH_STDERR_CODE="$_apply_ipfw_stderr_code"
            fi
            return "$_apply_ipfw_abort_rc"
        fi
    fi
    APPLY_ACTIVATION_STEP=D18
    # Before native Config commit, the staged old IPFW table values are
    # intentional. Ordinary verify is only valid after commit or rollback.
    if [ "$APPLY_IPFW_INSTALLED" = 1 ]; then
        firewall_shared_runtime verify-staged "$APPLY_OLD" "$APPLY_NEW" || {
            apply_runtime_finish_abort "$_apply_finish_mode" "uncommitted IPFW verification failed"
            return $?
        }
    else
        firewall_shared_runtime verify "$APPLY_CANDIDATE" "$APPLY_NEW" || {
            apply_runtime_finish_abort "$_apply_finish_mode" "IPFW verification failed"
            return $?
        }
    fi
    APPLY_ACTIVATION_STEP=D19
    if [ "$APPLY_NEW_RUNNING" = 1 ]; then
        if [ "$#" -eq 5 ]; then
            supervisor_start "$SUPERVISOR_LOOP" "$SUPERVISOR_DAEMON_PIDFILE" \
                "$SUPERVISOR_MONITOR_PIDFILE" "$CHILD_PIDFILE" \
                "$SERVICE_SCRIPT" "$DVTWS_BIN" "$SUPERVISOR_LOG" 3<&- || {
                apply_runtime_finish_abort "$_apply_finish_mode" "replacement supervisor failed"
                return $?
            }
        else
            supervisor_start "$SUPERVISOR_LOOP" "$SUPERVISOR_DAEMON_PIDFILE" \
                "$SUPERVISOR_MONITOR_PIDFILE" "$CHILD_PIDFILE" \
                "$SERVICE_SCRIPT" "$DVTWS_BIN" "$SUPERVISOR_LOG" || {
                apply_runtime_finish_abort "$_apply_finish_mode" "replacement supervisor failed"
                return $?
            }
        fi
    fi
    APPLY_PHASE=activated
    APPLY_ACTIVATION_STEP=D20
    # Not yet committed: previous tree and stage tables remain available.
}

apply_runtime_activate()
{
    apply_runtime_activate_prepare "$@" || return $?
    apply_runtime_activate_finish ordinary "$@"
}


# Private forward seam from a VERIFIED, FULLY RETIRED old Telegram PoC.
# Its caller must have fsynced legacy-common-activating in the ONE shared
# journal under original FD9 and pinned native Config. There is no route
# from GUI/configd/boot to this helper until Config commit + reversible
# old-owner rollback are connected. Do not create an alternate engine:
# execute the EXACT existing common runtime activation once.
apply_runtime_activate_retired_legacy()
{
    [ "$#" -eq 2 ] || return 64
    _apply_legacy_candidate="$1"
    _apply_legacy_id="$2"
    case "$_apply_legacy_id" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_apply_legacy_id}" -eq 32 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69

    # The old ACTIVE_DIR must be the original stopped PoC, never a native
    # release adopted as a legacy predecessor. A symlink or missing original
    # runtime manifest is not sufficient rollback evidence.
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] &&
    [ ! -e "$ACTIVE_DIR/voice-plan.json" ] &&
    [ ! -L "$ACTIVE_DIR/voice-plan.json" ] || return 69
    for _apply_legacy_file in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$ACTIVE_DIR/$_apply_legacy_file" ] &&
        [ ! -L "$ACTIVE_DIR/$_apply_legacy_file" ] || return 69
    done
    # This ordinary probe proves a stopped engine/supervisor, independent
    # engine census and EMPTY owned IPFW. It runs before any installation.
    apply_runtime_probe "$_apply_legacy_candidate" 1 || return 69

    _apply_legacy_expected_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$_apply_legacy_id"
    apply_runtime_activate "$_apply_legacy_candidate" 1 "$_apply_legacy_id" || return 70

    # The old Config and full old runtime have not been discarded. The
    # precise deterministic atomic backup must be available for the SAME
    # original operation before we can attest common native activation.
    if [ "$APPLY_PHASE" != activated ] ||
       [ "$APPLY_OLD_RUNNING" != 0 ] ||
       [ "$APPLY_NEW_RUNNING" != 1 ] ||
       [ "$APPLY_IPFW_INSTALLED" != 1 ] ||
       [ "$APPLY_OLD" != - ] ||
       [ "$APPLY_NEW" != "$ACTIVE_DIR" ] ||
       [ "$APPLY_BACKUP" != "$_apply_legacy_expected_backup" ] ||
       [ ! -d "$APPLY_BACKUP" ] ||
       [ -L "$APPLY_BACKUP" ] ||
       ! apply_runtime_attest_activated; then
        # No optimistic second start/automatic old restore. The original
        # shared journal remains pending, preserving reverse evidence.
        common_error "shared Apply: retired legacy forward requires review"
        return 70
    fi
}

# Reconstruct only the verified pre-Config context after Python's fixed
# native child exited. Its shell variables cannot survive subprocess exit.
# Private legacy→common ONLY, never for generic Apply or unsealed rollback.
# Must run under original FD9; the Python owner also holds the original
# Config flock and verifies the sealed old predecessor independently.
apply_runtime_rehydrate_retired_legacy()
{
    [ "$#" -eq 2 ] || return 64
    _apply_rehydrate_candidate="$1"
    _apply_rehydrate_id="$2"
    case "$_apply_rehydrate_id" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_apply_rehydrate_id}" -eq 32 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69
    case "$_apply_rehydrate_candidate" in /*) ;; *) return 64 ;; esac
    [ -d "$_apply_rehydrate_candidate" ] &&
    [ ! -L "$_apply_rehydrate_candidate" ] &&
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 69

    _apply_rehydrate_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$_apply_rehydrate_id"
    [ -d "$_apply_rehydrate_backup" ] &&
    [ ! -L "$_apply_rehydrate_backup" ] &&
    [ ! -e "$_apply_rehydrate_backup/voice-plan.json" ] &&
    [ ! -L "$_apply_rehydrate_backup/voice-plan.json" ] || return 69
    for _apply_rehydrate_file in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$_apply_rehydrate_backup/$_apply_rehydrate_file" ] &&
        [ ! -L "$_apply_rehydrate_backup/$_apply_rehydrate_file" ] || return 69
    done
    _apply_rehydrate_stage="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").stage.$_apply_rehydrate_id"
    _apply_rehydrate_park="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").old.$_apply_rehydrate_id"
    [ ! -e "$_apply_rehydrate_stage" ] && [ ! -L "$_apply_rehydrate_stage" ] &&
    [ ! -e "$_apply_rehydrate_park" ] && [ ! -L "$_apply_rehydrate_park" ] ||
        return 69

    # All checks are read-only until the original context can be proven.
    validator_validate_runtime_modes "$_apply_rehydrate_candidate" || return 70
    atomic_verify_tree "$_apply_rehydrate_candidate" "$ACTIVE_DIR" || return 70
    launcher_is_running "$CHILD_PIDFILE" &&
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 70
    _apply_engine=1
    apply_runtime_attest_engine_inventory || return 70
    firewall_shared_runtime verify-staged - "$ACTIVE_DIR" || return 70

    APPLY_CANDIDATE="$_apply_rehydrate_candidate"
    APPLY_BACKUP="$_apply_rehydrate_backup"
    APPLY_OLD=-
    APPLY_NEW="$ACTIVE_DIR"
    APPLY_OLD_RUNNING=0
    APPLY_NEW_RUNNING=1
    APPLY_IPFW_INSTALLED=1
    APPLY_PHASE=activated
    if ! apply_runtime_attest_activated; then
        # The parent journal remains pending; this only clears ephemeral
        # child-process variables, NEVER old/native files or IPFW objects.
        apply_runtime_clear
        return 70
    fi
}

# Private READ-ONLY witness after native IPFW has committed. This is the
# physical counterpart to rehydrate_retired_legacy(), which expects staged
# tables and must NEVER be used as a post-commit success witness.
apply_runtime_verify_retired_legacy_committed()
{
    [ "$#" -eq 2 ] || return 64
    _apply_done_candidate="$1"
    _apply_done_id="$2"
    case "$_apply_done_id" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_apply_done_id}" -eq 32 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69
    case "$_apply_done_candidate" in /*) ;; *) return 64 ;; esac
    _apply_done_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$_apply_done_id"
    [ -d "$_apply_done_candidate" ] &&
    [ ! -L "$_apply_done_candidate" ] &&
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] &&
    [ -d "$_apply_done_backup" ] && [ ! -L "$_apply_done_backup" ] &&
    [ ! -e "$_apply_done_backup/voice-plan.json" ] || return 69
    for _apply_done_file in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$_apply_done_backup/$_apply_done_file" ] &&
        [ ! -L "$_apply_done_backup/$_apply_done_file" ] || return 69
    done
    validator_validate_runtime_modes "$_apply_done_candidate" || return 70
    atomic_verify_tree "$_apply_done_candidate" "$ACTIVE_DIR" || return 70
    launcher_is_running "$CHILD_PIDFILE" &&
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 70
    _apply_engine=1
    apply_runtime_attest_engine_inventory || return 70
    # Final verify rejects ALL staging tables as well as foreign rules.
    firewall_shared_runtime verify "$_apply_done_candidate" "$ACTIVE_DIR" || return 70
}

# Explicit operator-only completion of EXACT partial native IPFW staging.
# Caller has already fsynced the common COMMIT intent and saved Config.
# No engine activation, native Config save or general IPFW rule sweep here.
apply_runtime_resume_retired_legacy_cleanup()
{
    [ "$#" -eq 2 ] || return 64
    _apply_done_candidate="$1"
    _apply_done_id="$2"
    case "$_apply_done_id" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_apply_done_id}" -eq 32 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69
    case "$_apply_done_candidate" in /*) ;; *) return 64 ;; esac
    _apply_done_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$_apply_done_id"
    [ -d "$_apply_done_candidate" ] &&
    [ ! -L "$_apply_done_candidate" ] &&
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] &&
    [ -d "$_apply_done_backup" ] && [ ! -L "$_apply_done_backup" ] &&
    [ ! -e "$_apply_done_backup/voice-plan.json" ] || return 69
    for _apply_done_file in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$_apply_done_backup/$_apply_done_file" ] &&
        [ ! -L "$_apply_done_backup/$_apply_done_file" ] || return 69
    done
    validator_validate_runtime_modes "$_apply_done_candidate" || return 70
    atomic_verify_tree "$_apply_done_candidate" "$ACTIVE_DIR" || return 70
    launcher_is_running "$CHILD_PIDFILE" &&
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" || return 70
    _apply_engine=1
    apply_runtime_attest_engine_inventory || return 70
    # No pending operation-ID atomic rename may be silently adopted.
    _apply_stage="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").stage.$_apply_done_id"
    _apply_park="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").old.$_apply_done_id"
    [ ! -e "$_apply_stage" ] && [ ! -L "$_apply_stage" ] &&
    [ ! -e "$_apply_park" ] && [ ! -L "$_apply_park" ] || return 70
    # READ ONLY classification first. A subset of correctly EMPTY initial
    # stage tables may remain after power interruption; foreign content,
    # divergent rules or active address sets must fail before any mutation.
    firewall_shared_runtime verify-cleanup - "$ACTIVE_DIR" || return 70
    # Exact existing common postcommit cleanup is idempotent and internally
    # rechecks the manifest before deleting each verified stage.
    firewall_shared_runtime commit - "$ACTIVE_DIR" || return 70
    apply_runtime_verify_retired_legacy_committed "$_apply_done_candidate" "$_apply_done_id" || return 70
}

# Strict read-only cold witness before adopting a persisted native Config.
# The entire common IPFW range must be empty, with no engine, monitor or
# atomic staging gap. The sealed previous legacy backup remains untouched.
apply_runtime_verify_retired_legacy_cold()
{
    [ "$#" -eq 2 ] || return 64
    _cold_release="$1"
    _cold_id="$2"
    case "$_cold_id" in ""|*[!a-f0-9]*) return 64 ;; esac
    [ "${#_cold_id}" -eq 32 ] || return 64
    [ "${APPLY_PHASE:-idle}" = idle ] || return 69
    case "$_cold_release" in /*) ;; *) return 64 ;; esac
    _cold_backup="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$_cold_id"
    [ -d "$_cold_release" ] && [ ! -L "$_cold_release" ] &&
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] &&
    [ -d "$_cold_backup" ] && [ ! -L "$_cold_backup" ] &&
    [ ! -e "$_cold_backup/voice-plan.json" ] &&
    [ ! -L "$_cold_backup/voice-plan.json" ] || return 69
    for _cold_file in dvtws.args tcp-ports.txt udp-ports.txt; do
        [ -f "$_cold_backup/$_cold_file" ] &&
        [ ! -L "$_cold_backup/$_cold_file" ] || return 69
    done
    _cold_stage="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").stage.$_cold_id"
    _cold_park="$(dirname "$ACTIVE_DIR")/.$(basename "$ACTIVE_DIR").old.$_cold_id"
    [ ! -e "$_cold_stage" ] && [ ! -L "$_cold_stage" ] &&
    [ ! -e "$_cold_park" ] && [ ! -L "$_cold_park" ] || return 70
    validator_validate_runtime_modes "$_cold_release" || return 70
    atomic_verify_tree "$_cold_release" "$ACTIVE_DIR" || return 70
    if launcher_is_running "$CHILD_PIDFILE" ||
       supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE"; then
        return 70
    fi
    _apply_engine=0
    apply_runtime_attest_engine_inventory || return 70
    firewall_shared_runtime verify "$_cold_release" - || return 70
}

# Post-activation proof for the ACTUAL shared Strategies/Voice Apply.
# Invoke under original FD9, after native activation and immediately before
# Config::save. Never return success based on the launcher/adapter exit code
# alone: confirm installed bytes, one process owner and precommit firewall.
# This helper is read-only and is reused by either page's same executor.
apply_runtime_attest_activated()
{
    [ "$#" -eq 0 ] || return 64
    [ "${APPLY_PHASE:-idle}" = activated ] || return 69
    [ -d "$APPLY_CANDIDATE" ] && [ ! -L "$APPLY_CANDIDATE" ] &&
    [ -d "$ACTIVE_DIR" ] && [ ! -L "$ACTIVE_DIR" ] || return 70
    case "$APPLY_NEW_RUNNING" in 0|1) ;; *) return 70 ;; esac
    if [ "${APPLY_SAVE_ONLY:-0}" = 1 ]; then
        [ "$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = 0:0:0 ] &&
            ! supervisor_is_running "$SUPERVISOR_DAEMON_PIDFILE" || return 70
    fi

    # The atomic installer verifies its copy BEFORE the rename. A later
    # alteration of the live tree must not slip into persisted native Config.
    atomic_verify_tree "$APPLY_CANDIDATE" "$ACTIVE_DIR" || return 70

    _apply_engine=0
    _apply_monitor=0
    launcher_is_running "$CHILD_PIDFILE" && _apply_engine=1
    supervisor_is_running "$SUPERVISOR_MONITOR_PIDFILE" && _apply_monitor=1
    [ "$_apply_engine" = "$APPLY_NEW_RUNNING" ] &&
    [ "$_apply_monitor" = "$APPLY_NEW_RUNNING" ] || return 70
    apply_runtime_attest_engine_inventory || return 70

    if [ "$APPLY_NEW_RUNNING" = 1 ]; then
        [ "$APPLY_NEW" = "$ACTIVE_DIR" ] || return 70
    else
        [ "$APPLY_NEW" = - ] || return 70
    fi
    if [ "$APPLY_IPFW_INSTALLED" = 1 ]; then
        firewall_shared_runtime verify-staged "$APPLY_OLD" "$APPLY_NEW" || return 70
    else
        firewall_shared_runtime verify "$APPLY_CANDIDATE" "$APPLY_NEW" || return 70
    fi
}

apply_runtime_commit()
{
    [ "${APPLY_PHASE:-idle}" = activated ] || return 69
    # ONLY after native Config save and post-save consistency check.
    if [ "$APPLY_IPFW_INSTALLED" = 1 ]; then
        firewall_shared_runtime commit "$APPLY_OLD" "$APPLY_NEW" || return 70
    fi
    firewall_shared_runtime verify "$APPLY_CANDIDATE" "$APPLY_NEW" || return 70
    apply_runtime_clear
}
