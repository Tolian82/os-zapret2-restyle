#!/bin/sh
# Stage-3 shared runtime integration with injected engine/kernel adapters.
set -eu
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/shared-apply.XXXXXXXX") || exit 1
trap 'rm -rf "$ROOT"' EXIT HUP INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }
common_error() { echo "$*" >&2; }
validator_validate_runtime_modes() { [ -f "$1/voice-plan.json" ]; }
validator_validate_engine_mapped() { [ -f "$2" ]; }
firewall_prepare() { FW_PREPARE=1; }
launcher_is_running() { [ "$PROCESS" = 1 ]; }
supervisor_is_running() { [ "$MONITOR" = 1 ]; }
supervisor_pidfile_read() { echo 24680; }
common_process_matches() { [ "$SURVIVING_MONITOR" = 1 ]; }
launcher_stop() { [ "$STOP_LAUNCHER_FAIL" = 0 ] || return 1; [ "$SURVIVING_ENGINE" = 1 ] || PROCESS=0; }
supervisor_stop() { [ "$STOP_SUPERVISOR_FAIL" = 0 ] || return 1; MONITOR=0; }
launcher_start_once() {
    LAUNCH_CALLS=$((LAUNCH_CALLS + 1))
    # Fail the replacement once, not the later restoration launch.
    if [ "$FAIL_LAUNCH" = 1 ]; then FAIL_LAUNCH=0; return 1; fi
    PROCESS=1
}
supervisor_start() {
    [ -n "${5:-}" ] && [ "$5" = "$SERVICE_SCRIPT" ] && [ -x "$5" ] ||
        fail "runtime activation/recovery handed supervisor a missing callback"
    MONITOR=1
}
firewall_shared_runtime() {
    case "$1" in
        verify-cleanup)
            # Real post-COMMIT reconciliation accepts missing or owned
            # remnants, but rejects unrelated/modified stage contents.
            [ "$FW" = active ] || return 1
            case "$FW_STAGE" in 0|1) ;; *) return 1 ;; esac ;;
        verify-staged)
            [ "$FW_STAGE" = 1 ] && [ "$FAIL_STAGE_CHECK" = 0 ] || return 1
            if [ "$3" = - ]; then [ "$FW" = empty ]; else [ "$FW" = active ]; fi ;;
        verify)
            # The real shared IPFW adapter refuses ALL staging tables after
            # native commit. The mock must not hide an orphan stage.
            [ "$FW_STAGE" = 0 ] || return 1
            if [ "$3" = - ]; then [ "$FW" = empty ]; else [ "$FW" = active ]; fi ;;
        install)
            [ "$FAIL_FW" = 0 ] || return 1
            if [ "$3" = - ]; then FW=empty; else FW=active; fi
            FW_STAGE=1 ;;
        rollback)
            if [ "$2" = - ]; then FW=empty; else FW=active; fi
            FW_STAGE=0 ;;
        commit) FW_STAGE=0 ;;
        *) return 1 ;;
    esac
}
atomic_install_tree() {
    mkdir -p "$3"
    OLD=
    if [ -d "$2" ]; then
        if [ "$#" -eq 4 ]; then
            OLD="$3/$(basename "$2")-$4"
        else
            OLD="$3/previous"
        fi
        mv "$2" "$OLD" || return 1
    fi
    cp -R "$1" "$2" || return 1
    printf '%s\n' "$OLD"
}
atomic_restore_tree() {
    rm -rf "$1"
    [ -z "$2" ] || mv "$2" "$1"
}
atomic_verify_tree() {
    cmp -s "$1/voice-plan.json" "$2/voice-plan.json" &&
    cmp -s "$1/dvtws.args" "$2/dvtws.args"
}
BASE=$(CDPATH= cd -- "$(dirname -- "$0")/../src/opnsense/scripts/OPNsense/Zapret/backend" && pwd)
. "$BASE/orchestrator.sh"
. "$BASE/apply_runtime.sh"
# Verify the actual common pair including the ordinary Stop stage boundary.
(
    EVENTS="$ROOT/stop-order"
    orchestrator_stage() {
        printf 'stage%s\n' "$2" >> "$EVENTS"
        [ "$FAIL_PAIR" != "stage$2" ]
    }
    supervisor_stop() {
        [ "$#" -eq 2 ] && [ "$1:$2" = daemon:monitor ] || fail "wrong supervisor identity"
        printf '%s\n' supervisor >> "$EVENTS"
        [ "$FAIL_PAIR" != supervisor ]
    }
    launcher_stop() {
        [ "$#" -eq 2 ] && [ "$1:$2" = child:5 ] || fail "wrong child identity or timeout"
        printf '%s\n' launcher >> "$EVENTS"
        [ "$FAIL_PAIR" != launcher ]
    }
    for FAIL_PAIR in none stage1 supervisor stage2 launcher; do
        : > "$EVENTS"
        rc=0
        orchestrator_stop_processes daemon monitor child 5 stage || rc=$?
        case "$FAIL_PAIR" in
            none) expected='stage1 supervisor stage2 launcher'; want=0 ;;
            stage1) expected='stage1'; want=1 ;;
            supervisor) expected='stage1 supervisor'; want=1 ;;
            stage2) expected='stage1 supervisor stage2'; want=1 ;;
            launcher) expected='stage1 supervisor stage2 launcher'; want=1 ;;
        esac
        [ "$rc" = "$want" ] && [ "$(paste -sd ' ' "$EVENTS")" = "$expected" ] ||
            fail "ordinary Stop order/rc: $FAIL_PAIR"
    done
    : > "$EVENTS"; FAIL_PAIR=none
    orchestrator_stop_processes daemon monitor child 5 || fail "unstaged Stop"
    [ "$(paste -sd ' ' "$EVENTS")" = 'supervisor launcher' ] || fail "unstaged Stop order"
    : > "$EVENTS"; rc=0
    orchestrator_stop_processes daemon monitor child || rc=$?
    [ "$rc" = 64 ] && [ ! -s "$EVENTS" ] || fail "invalid Stop pair arity"
)
echo 'S13_ORDINARY_STOP_PAIR_ORDER=PASS'
# Exercise the real service entrypoint header: mocks must never silently
# supply SERVICE_SCRIPT when production leaves it unset (the owner-live _19
# failure). Do not source the full CLI dispatcher or touch any real runtime.
SERVICE_SOURCE="$BASE/../zapret_service.sh"
# Git stores the root service script as a source file (0644); its installed
# OPNsense package path is executable. Mirror ONLY that packaging mode in a
# disposable test tree, rather than asserting the Git checkout is executable.
NATIVE_INSTALL="$ROOT/installed"
mkdir -p "$NATIVE_INSTALL"
cp "$SERVICE_SOURCE" "$NATIVE_INSTALL/zapret_service.sh"
chmod 0755 "$NATIVE_INSTALL/zapret_service.sh"
awk '/^ensure_runtime_components\(\)$/ { exit } { print }' "$SERVICE_SOURCE" > "$ROOT/service-header.sh"
[ -s "$ROOT/service-header.sh" ] || fail "native service entrypoint header unavailable"
(
    unset SERVICE_SCRIPT
    SCRIPT_DIR="$NATIVE_INSTALL"
    BACKEND_DIR="$BASE"
    . "$ROOT/service-header.sh"
    [ "$SERVICE_SCRIPT" = "$SCRIPT_DIR/zapret_service.sh" ] &&
    [ -x "$SERVICE_SCRIPT" ] ||
        fail "shared Apply has no executable supervisor callback in real service"
) || fail "production shared Apply service callback initialization"
# Separate census regression exercises the REAL production function.
# This process-less activation harness injects only its process witness.
apply_runtime_attest_engine_inventory() {
    # The real process census must also refuse dvtws2 without a live PID
    # even after launcher_stop() deletes the previous PID file.
    [ "$_apply_engine" = 1 ] || [ "$ORPHAN_AFTER_STOP" = 0 ]
}
DVTWS_BIN="$ROOT/engine"; : > "$DVTWS_BIN"; chmod +x "$DVTWS_BIN"
ACTIVE_DIR="$ROOT/active"; BACKUP_ROOT="$ROOT/backup"
CHILD_PIDFILE="$ROOT/child"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/sd"
SUPERVISOR_MONITOR_PIDFILE="$ROOT/sm"; SUPERVISOR_LOOP="$ROOT/loop"
SERVICE_SCRIPT="$NATIVE_INSTALL/zapret_service.sh"; DVTWS_LOG="$ROOT/dvtws.log"
SUPERVISOR_LOG="$ROOT/supervisor.log"
for name in one two off; do
    mkdir -p "$ROOT/$name"
    echo "$name" > "$ROOT/$name/voice-plan.json"
    echo '--filter-tcp=443' > "$ROOT/$name/dvtws.args"
done
PROCESS=0 MONITOR=0 FW=empty FW_STAGE=0 FAIL_LAUNCH=0 FAIL_FW=0 FAIL_STAGE_CHECK=0 FW_PREPARE=0
SURVIVING_MONITOR=0 SURVIVING_ENGINE=0 ORPHAN_AFTER_STOP=0 LAUNCH_CALLS=0
STOP_SUPERVISOR_FAIL=0 STOP_LAUNCHER_FAIL=0
apply_runtime_clear
apply_runtime_activate "$ROOT/one" 1 || fail "first activation"
[ "$APPLY_PHASE" = activated ] && [ "$PROCESS" = 1 ] &&
[ "$MONITOR" = 1 ] && [ "$FW_STAGE" = 1 ] || fail "first staged runtime"
apply_runtime_attest_activated || fail "shared Apply rejected its actual live candidate"
MONITOR=0
if apply_runtime_attest_activated; then fail "missing supervisor reached Config save"; fi
MONITOR=1
PROCESS=0
if apply_runtime_attest_activated; then fail "missing engine reached Config save"; fi
PROCESS=1
FW_STAGE=0
if apply_runtime_attest_activated; then fail "missing IPFW snapshot reached Config save"; fi
FW_STAGE=1
printf '%s\n' broken-live-args > "$ACTIVE_DIR/dvtws.args"
if apply_runtime_attest_activated; then fail "changed active tree reached Config save"; fi
cp "$ROOT/one/dvtws.args" "$ACTIVE_DIR/dvtws.args"
apply_runtime_attest_activated || fail "restored staged owner rejected"
apply_runtime_commit || fail "first commit"
[ "$APPLY_PHASE" = idle ] && [ "$FW_STAGE" = 0 ] || fail "first cleanup"
# D15 installed-but-quiescent recovery uses the original restore, not a
# fictitious activated candidate. Native ownership/Config/P2 proof is a
# separate caller requirement; these adapters exercise the shell boundary.
(
    ACTIVE_DIR="$ROOT/d15-active"; BACKUP_ROOT="$ROOT/d15-backup"
    CHILD_PIDFILE="$ROOT/d15-child"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/d15-sd"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/d15-sm"
    cp -R "$ROOT/one" "$ACTIVE_DIR"
    apply_runtime_clear
    APPLY_CANDIDATE="$ROOT/two"
    APPLY_BACKUP=$(atomic_install_tree "$APPLY_CANDIDATE" "$ACTIVE_DIR" "$BACKUP_ROOT")
    APPLY_PHASE=installed; APPLY_OLD="$APPLY_BACKUP"; APPLY_OLD_RUNNING=1
    APPLY_NEW_RUNNING=1; APPLY_NEW=-
    PROCESS=0; MONITOR=0; FW=active; FW_STAGE=0
    before_launches=$LAUNCH_CALLS
    # The earlier Stop already completed. Do not send even a graceful
    # signal, or roll back an IPFW stage which has never been installed.
    orchestrator_stop_processes() { fail "quiescent restore called Stop"; }
    original_fw() {
        [ "$1" = verify ] || fail "quiescent restore changed IPFW"
        [ "$FW:$FW_STAGE" = active:0 ] && [ "$3" = "$APPLY_BACKUP" ]
    }
    firewall_shared_runtime() { original_fw "$@"; }
    for failure in live-engine live-monitor orphan pidfile symlink staged wrong-phase prior-kernel; do
        case "$failure" in
            live-engine) PROCESS=1 ;;
            live-monitor) MONITOR=1 ;;
            orphan) ORPHAN_AFTER_STOP=1 ;;
            pidfile) : > "$SUPERVISOR_DAEMON_PIDFILE" ;;
            symlink) ln -s "$ROOT/absent" "$CHILD_PIDFILE" ;;
            staged) APPLY_IPFW_INSTALLED=1 ;;
            wrong-phase) APPLY_PHASE=activated ;;
            prior-kernel) FW=empty ;;
        esac
        rc=0
        apply_runtime_restore quiescent || rc=$?
        [ "$rc" = 69 ] || [ "$rc" = 70 ] || fail "$failure quiescent refusal status: $rc"
        [ -d "$APPLY_BACKUP" ] && [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = two ] &&
            [ "$LAUNCH_CALLS" = "$before_launches" ] || fail "$failure changed quiescent evidence"
        PROCESS=0; MONITOR=0; ORPHAN_AFTER_STOP=0; APPLY_IPFW_INSTALLED=0; APPLY_PHASE=installed
        FW=active
        rm -f "$SUPERVISOR_DAEMON_PIDFILE" "$CHILD_PIDFILE"
    done
    rc=0; apply_runtime_restore unknown || rc=$?
    [ "$rc" = 64 ] || fail "invalid private restore mode"
    rc=0; apply_runtime_restore quiescent extra || rc=$?
    [ "$rc" = 64 ] || fail "invalid private restore arity"
    apply_runtime_restore quiescent || fail "D15 quiescent restore"
    [ "$APPLY_PHASE" = idle ] && [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] &&
        [ "$PROCESS:$MONITOR:$FW_STAGE" = 1:1:0 ] &&
        [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] || fail "D15 restored owner"
)
echo 'S14_D15_QUIESCENT_ORIGINAL_RESTORE_SOURCE=PASS'
# Exercise the common D14/D15 and D16-D20 bodies without opening a new
# CLI route. A private native caller must attest the Found postimages first.
# On any joined failure, ordinary rollback must NOT relaunch the old
# engine against candidate Found files. Use the same injected adapters.
for failure in none wrong-phase wrong-backup live orphan changed-tree auto prior-kernel launcher ipfw staged supervisor; do
    (
        ACTIVE_DIR="$ROOT/joined-active-$failure"; BACKUP_ROOT="$ROOT/joined-backup-$failure"
        CHILD_PIDFILE="$ROOT/joined-child-$failure"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/joined-sd-$failure"
        SUPERVISOR_MONITOR_PIDFILE="$ROOT/joined-sm-$failure"
        cp -R "$ROOT/one" "$ACTIVE_DIR"
        PROCESS=1; MONITOR=1; FW=active; FW_STAGE=0
        operation=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
        digest=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
        apply_runtime_clear
        before_launches=$LAUNCH_CALLS
        apply_runtime_activate_prepare "$ROOT/two" 1 "$operation" "$digest" ||
            fail "$failure joined D15 prepare"
        [ "$APPLY_ACTIVATION_STEP:$APPLY_PHASE:$PROCESS:$MONITOR:$FW_STAGE:$APPLY_NEW" = D15:installed:0:0:0:- ] &&
            [ "$LAUNCH_CALLS" = "$before_launches" ] &&
            [ "$(cat "$APPLY_BACKUP/voice-plan.json")" = one ] ||
            fail "$failure D15 advanced into D16"
        backup="$APPLY_BACKUP"
        # This is deliberately not a replacement rollback implementation.
        apply_runtime_restore() { fail "$failure invoked ordinary restore"; }
        atomic_restore_tree() { fail "$failure erased candidate tree"; }
        case "$failure" in
            wrong-phase) APPLY_PHASE=prepared ;;
            wrong-backup) APPLY_BACKUP="$ROOT/foreign" ;;
            live) PROCESS=1 ;;
            orphan) ORPHAN_AFTER_STOP=1 ;;
            changed-tree) echo foreign > "$ACTIVE_DIR/voice-plan.json" ;;
            auto)
                cp -R "$ROOT/two" "$ROOT/joined-auto"
                echo '--hostlist-auto=/not-used' > "$ROOT/joined-auto/dvtws.args"
                cp "$ROOT/joined-auto/dvtws.args" "$ACTIVE_DIR/dvtws.args"
                APPLY_CANDIDATE="$ROOT/joined-auto" ;;
            prior-kernel) FW=empty ;;
            launcher) FAIL_LAUNCH=1 ;;
            ipfw) FAIL_FW=1 ;;
            staged) FAIL_STAGE_CHECK=1 ;;
            supervisor) supervisor_start() { return 1; } ;;
        esac
        rc=0
        apply_runtime_activate_finish joined-found "$APPLY_CANDIDATE" 1 "$operation" "$digest" || rc=$?
        case "$failure" in
            none)
                [ "$rc:$APPLY_PHASE:$APPLY_ACTIVATION_STEP:$PROCESS:$MONITOR:$FW_STAGE" = 0:activated:D20:1:1:1 ] &&
                    [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] ||
                    fail "joined D16-D20 not staged" ;;
            wrong-phase|wrong-backup|live|orphan|changed-tree|auto|prior-kernel)
                [ "$rc" = 69 ] || [ "$rc" = 70 ] || fail "$failure guard rc $rc"
                [ "$LAUNCH_CALLS" = "$before_launches" ] || fail "$failure guard launched" ;;
            launcher|ipfw|staged|supervisor)
                [ "$rc" = 70 ] && [ "$APPLY_PHASE" = installed ] &&
                    [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] ||
                    fail "$failure joined failure lost evidence or relaunched"
                # A failed D16+ is not an implicit retry permission.
                before_retry=$LAUNCH_CALLS
                rc=0
                apply_runtime_activate_finish joined-found "$APPLY_CANDIDATE" 1 "$operation" "$digest" || rc=$?
                [ "$rc" = 69 ] && [ "$LAUNCH_CALLS" = "$before_retry" ] ||
                    fail "$failure second launch accepted" ;;
        esac
        [ -d "$backup" ] && [ "$(cat "$backup/voice-plan.json")" = one ] ||
            fail "$failure lost original backup"
    ) || fail "joined D16 continuation $failure"
done
echo 'S14_D16_JOINED_ACTIVATION_SOURCE=PASS'
# Test the actual private service dispatch, not a second restore executor.
# The Python guard is substituted here; its real lock and WAL proof is
# exercised by test-shared-apply-found-files.py.
awk '/^service_dispatch\(\)$/ { copy=1 } copy { print } copy && /^}$/ { exit }' \
    "$SERVICE_SOURCE" > "$ROOT/d15-dispatch.sh"
[ -s "$ROOT/d15-dispatch.sh" ] || fail "original service dispatcher missing"
cat > "$ROOT/d15-guard" <<'SH'
#!/bin/sh
[ "$2" = guard-running-bound-restore-shell ] && [ "$#" -ge 5 ] || exit 64
case "$5" in
    --found-fd=5) : <&5 ;;
    --found-fd=6) : <&6 ;;
    --found-fd=7) : <&7 ;;
    --found-fd=8) : <&8 ;;
    *) exit 64 ;;
esac
[ "${D15_GUARD_MODE:-ok}" = ok ] || { printf '%s\n' running-bound-restore-shell=1; exit 0; }
printf '%s\n' running-bound-restore-shell=quiescent
SH
chmod 0700 "$ROOT/d15-guard"
for borrowed in 5 6 7 8; do
    (
        . "$ROOT/d15-dispatch.sh"
        PYTHON_RUNTIME="$ROOT/d15-guard"; BACKEND_DIR="$BASE"
        ACTIVE_DIR="$ROOT/dispatch-active-$borrowed"; BACKUP_ROOT="$ROOT/dispatch-backup-$borrowed"
        CHILD_PIDFILE="$ROOT/dispatch-child-$borrowed"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/dispatch-sd-$borrowed"
        SUPERVISOR_MONITOR_PIDFILE="$ROOT/dispatch-sm-$borrowed"
        cp -R "$ROOT/one" "$ACTIVE_DIR"
        operation=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
        witness=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
        backup=$(atomic_install_tree "$ROOT/two" "$ACTIVE_DIR" "$BACKUP_ROOT" "$operation")
        PROCESS=0; MONITOR=0; FW=active; FW_STAGE=0
        before_launches=$LAUNCH_CALLS
        orchestrator_stop_processes() { fail "joined D15 called Stop"; }
        firewall_shared_runtime() {
            [ "$1" = verify ] && [ "$3" = "$backup" ] && [ "$FW:$FW_STAGE" = active:0 ] ||
                fail "joined D15 changed prior IPFW"
        }
        launcher_start_once() {
            case "$borrowed" in
                5) if ( : <&5 ) 2>/dev/null; then fail "borrowed P2 leaked into launcher"; fi ;;
                6) if ( : <&6 ) 2>/dev/null; then fail "borrowed P2 leaked into launcher"; fi ;;
                7) if ( : <&7 ) 2>/dev/null; then fail "borrowed P2 leaked into launcher"; fi ;;
                8) if ( : <&8 ) 2>/dev/null; then fail "borrowed P2 leaked into launcher"; fi ;;
            esac
            LAUNCH_CALLS=$((LAUNCH_CALLS + 1)); PROCESS=1
        }
        case "$borrowed" in
            5) exec 5<"$ROOT/d15-guard" ;;
            6) exec 6<"$ROOT/d15-guard" ;;
            7) exec 7<"$ROOT/d15-guard" ;;
            8) exec 8<"$ROOT/d15-guard" ;;
        esac
        rc=0; service_dispatch shared-apply-running-bound-restore-physical "$operation" "$witness" \
            --found-fd=9 || rc=$?
        [ "$rc" = 64 ] || fail "invalid borrowed P2 descriptor"
        rc=0; service_dispatch shared-apply-running-bound-restore-physical "$operation" "$witness" \
            "--found-fd=$borrowed" extra || rc=$?
        [ "$rc" = 64 ] || fail "invalid joined guard arguments"
        D15_GUARD_MODE=wrong; export D15_GUARD_MODE
        rc=0; service_dispatch shared-apply-running-bound-restore-physical "$operation" "$witness" \
            "--found-fd=$borrowed" || rc=$?
        [ "$rc" = 69 ] && [ "$LAUNCH_CALLS" = "$before_launches" ] &&
            [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = two ] || fail "wrong guard allowed mutation"
        D15_GUARD_MODE=ok
        service_dispatch shared-apply-running-bound-restore-physical "$operation" "$witness" \
            "--found-fd=$borrowed" --inherited-queue > "$ROOT/d15-reply-$borrowed" ||
            fail "joined D15 restore dispatch"
        [ "$(cat "$ROOT/d15-reply-$borrowed")" = running-bound-physical=restored ] &&
            [ "$APPLY_PHASE" = idle ] && [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] &&
            [ "$PROCESS:$MONITOR:$FW_STAGE" = 1:1:0 ] &&
            [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] || fail "joined D15 dispatch receipt"
    ) || fail "joined D15 borrowed FD$borrowed"
done
echo 'S14_D15_JOINED_RESTORE_SHELL_HANDOFF=PASS'
# Execute the actual private dispatcher with a disposable shared-work path.
# Only root location, physical adapters and the Python guard are substituted.
mkdir -p "$ROOT/physical-work/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
cp -R "$ROOT/two" "$ROOT/physical-work/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/release"
sed "s|/var/db/zapret2/shared-work/|$ROOT/physical-work/|g" "$ROOT/d15-dispatch.sh" > "$ROOT/joined-dispatch.sh"
# Learning D15 uses the same installer and quiescent restore, never D16.
learning_op=cccccccccccccccccccccccccccccccc
mkdir -p "$ROOT/physical-work/$learning_op"
cp -R "$ROOT/two" "$ROOT/physical-work/$learning_op/release"
printf '%s\n' '--hostlist-auto=/not-used' > "$ROOT/physical-work/$learning_op/release/dvtws.args"
printf '%s\n' '{"schema":3}' > "$ROOT/physical-work/$learning_op/release/auto-detect-generation.json"
cat > "$ROOT/learning-d15-guard" <<'SH'
#!/bin/sh
[ "$2" = guard-running-learning-d15-shell ] || exit 64
case "$3" in prepare|restore) ;; *) exit 64 ;; esac
: <&4
if [ "$#" = 6 ]; then [ "$6" = --inherited-queue ] || exit 64; : <&3; else [ "$#" = 5 ] || exit 64; fi
case "$LEARNING_GUARD" in refuse) exit 69 ;; malformed) echo running-learning-d15-shell=bad; exit 0 ;; esac
printf '%s\n' running-learning-d15-shell=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
SH
chmod 0700 "$ROOT/learning-d15-guard"
for queue in absent idle; do
    (
        . "$ROOT/joined-dispatch.sh"
        PYTHON_RUNTIME="$ROOT/learning-d15-guard"; BACKEND_DIR="$BASE"
        ACTIVE_DIR="$ROOT/learning-d15-active-$queue"; BACKUP_ROOT="$ROOT/learning-d15-backup-$queue"
        CHILD_PIDFILE="$ROOT/learning-d15-child-$queue"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/learning-d15-sd-$queue"
        SUPERVISOR_MONITOR_PIDFILE="$ROOT/learning-d15-sm-$queue"
        cp -R "$ROOT/one" "$ACTIVE_DIR"
        PROCESS=1; MONITOR=1; FW=active; FW_STAGE=0; before_launches=$LAUNCH_CALLS
        witness=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
        # Native generation authorization is separately exercised by Python;
        # the portable shell harness has no FreeBSD jq/FD9 environment.
        apply_runtime_observer_preflight() {
            if [ -f "$1/auto-detect-generation.json" ]; then
                grep -q '^--hostlist-auto=' "$1/dvtws.args"
            else ! grep -q '^--hostlist-auto=' "$1/dvtws.args"; fi
        }
        apply_runtime_activate_finish() { fail "learning D15 reached D16"; }
        open_descriptors() {
            exec 4<"$ROOT/learning-d15-guard"
            if [ "$queue" = idle ]; then exec 3<"$ROOT/learning-d15-guard"; else exec 3<&-; fi
        }
        closed_descriptors() {
            if ( : <&3 ) 2>/dev/null || ( : <&4 ) 2>/dev/null; then fail "learning D15 leaked FD3/4"; fi
        }
        launcher_start_once() { closed_descriptors; LAUNCH_CALLS=$((LAUNCH_CALLS+1)); PROCESS=1; }
        supervisor_start() { closed_descriptors; MONITOR=1; }
        queue_arg=; [ "$queue" != idle ] || queue_arg=--inherited-queue
        for LEARNING_GUARD in refuse malformed; do
            export LEARNING_GUARD; open_descriptors; rc=0
            service_dispatch shared-apply-running-learning-d15 prepare "$learning_op" "$witness" ${queue_arg:+"$queue_arg"} || rc=$?
            [ "$rc" = 69 ] && [ "$PROCESS:$MONITOR:$FW_STAGE:$LAUNCH_CALLS" = "1:1:0:$before_launches" ] || fail "learning D15 guard mutated runtime"
        done
        LEARNING_GUARD=ok; open_descriptors
        service_dispatch shared-apply-running-learning-d15 prepare "$learning_op" "$witness" ${queue_arg:+"$queue_arg"} > "$ROOT/learning-d15-reply" || fail "learning D15 prepare"
        [ "$(cat "$ROOT/learning-d15-reply")" = running-learning-d15=installed ] &&
            [ "$PROCESS:$MONITOR:$FW_STAGE:$LAUNCH_CALLS" = "0:0:0:$before_launches" ] &&
            [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] &&
            [ "$(cat "$APPLY_BACKUP/voice-plan.json")" = one ] || fail "learning D15 installed state"
        orchestrator_stop_processes() { fail "learning D15 restore repeated Stop"; }
        open_descriptors
        service_dispatch shared-apply-running-learning-d15 restore "$learning_op" "$witness" ${queue_arg:+"$queue_arg"} > "$ROOT/learning-d15-reply" || fail "learning D15 restore"
        [ "$(cat "$ROOT/learning-d15-reply")" = running-learning-d15=restored ] &&
            [ "$PROCESS:$MONITOR:$FW_STAGE" = 1:1:0 ] && [ "$LAUNCH_CALLS" -eq "$((before_launches+1))" ] &&
            [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] && [ ! -e "$ACTIVE_DIR/auto-detect-generation.json" ] || fail "learning D15 restored state"
    ) || fail "learning D15 $queue"
done
echo 'S14_RUNNING_LEARNING_D15_SHELL_HANDOFF=PASS'
# The existing launcher must consume the exact sealed N-file witness once.
# Test the real service entry with modeled native guard, launcher and drop.
cat > "$ROOT/d16-learning-python" <<'SH'
#!/bin/sh
set -eu
: <&3; : <&4
case "$2" in
    claim-running-learning-d16-shell)
        [ "$#" = 6 ] && [ "$6" = --inherited-queue ] || exit 64
        case "$3" in
            launch)
                [ ! -e "$MARK" ] || exit 69
                : > "$MARK"
                [ "$FAULT" != bad-wire ] || { echo invalid; exit 0; }
                echo "launch=$5:p2k8i3:$4:2:proof" ;;
            stop)
                [ -e "$MARK" ] && [ ! -e "$MARK.stop" ] || exit 69
                : > "$MARK.stop"
                echo "stop=2511:Wed Dec 16 01:02:03 2026" ;;
            *) exit 64 ;;
        esac ;;
    restore-learning)
        [ "$#" = 7 ] && [ "$3" = "p2k8i3:$6:2:proof" ] && [ "$4" = 2511 ] || exit 69
        [ "$FAULT" != drop ] || exit 70
        echo original-fd9-learning-postdrop=attested ;;
    *) echo unexpected > "$MARK.reseed"; exit 69 ;;
esac
SH
chmod 0700 "$ROOT/d16-learning-python"
for FAULT in ok bad-wire drop launch; do
    (
        . "$ROOT/joined-dispatch.sh"
        export FAULT
        MARK="$ROOT/d16-$FAULT"; export MARK
        PYTHON_RUNTIME="$ROOT/d16-learning-python"; BACKEND_DIR="$BASE"
        ACTIVE_DIR="$ROOT/physical-work/$learning_op/release"
        CHILD_PIDFILE="$ROOT/d16-child"; DVTWS_BIN=/dummy/dvtws2; DVTWS_LOG=/dev/null
        witness=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
        apply_runtime_observer_preflight() { _apply_native_schema=3; }
        common_pidfile_read() { echo 2511; }
        launcher_start_once() {
            if ( : <&3 ) 2>/dev/null || ( : <&4 ) 2>/dev/null; then fail "D16 leaked FD3/4"; fi
            LAUNCH_CALLS=$((LAUNCH_CALLS+1))
            [ "$FAULT" != launch ] || return 1
        }
        launcher_stop() {
            [ "$#" = 5 ] && [ "$3" = classify-timeout ] && [ "$4" = 2511 ] &&
                [ "$5" = "Wed Dec 16 01:02:03 2026" ] || fail "unmatched D16 Stop"
            : > "$MARK.signalled"
        }
        supervisor_start() { fail "D16 reached supervisor"; }
        firewall_shared_runtime() { fail "D16 reached IPFW"; }
        apply_runtime_restore() { fail "bypassed zero-cut proof"; }
        d16() { service_dispatch shared-apply-running-learning-d16 "$1" "$learning_op" "$witness" --inherited-queue; }
        exec 3<"$PYTHON_RUNTIME" 4<"$PYTHON_RUNTIME"
        LAUNCH_CALLS=0; rc=0
        d16 launch > "$MARK.out" || rc=$?
        [ -e "$MARK" ] && [ ! -e "$MARK.reseed" ] || fail "D16 skipped claim or reseeded"
        if [ "$FAULT" = bad-wire ]; then [ "$LAUNCH_CALLS" = 0 ] || fail "stale wire"
        else [ "$LAUNCH_CALLS" = 1 ] || fail "D16 launch count"; fi
        if [ "$FAULT" = ok ]; then
            [ "$rc" = 0 ] && [ "$(cat "$MARK.out")" = running-learning-d16=launched ] || fail "D16 receipt"
            d16 stop > "$MARK.out" && [ -e "$MARK.signalled" ] &&
                [ "$(cat "$MARK.out")" = running-learning-d16=stopped ] || fail "D16 stop"
            if d16 stop; then fail "duplicate D16 stop"; fi
        else
            [ "$rc" != 0 ] && [ ! -s "$MARK.out" ] && [ ! -e "$MARK.signalled" ] || fail "D16 false success"
        fi
        before=$LAUNCH_CALLS
        if d16 launch; then fail "duplicate D16"; fi
        [ "$before" = "$LAUNCH_CALLS" ] || fail "D16 replay"
    ) || fail "D16 $FAULT"
done
echo 'S14_RUNNING_LEARNING_D16_SHELL_HANDOFF=PASS'
cat > "$ROOT/joined-guard" <<'SH'
#!/bin/sh
[ "$#" -eq 6 ] && [ "$6" = --inherited-queue ] || exit 64
case "$5" in
    --found-fd=5) : <&5 ;; --found-fd=6) : <&6 ;; --found-fd=7) : <&7 ;; --found-fd=8) : <&8 ;; *) exit 64 ;;
esac
: <&3; : <&4
case "$2" in
    guard-running-found-prepare-shell) stage=prepared ;;
    claim-running-found-launch-shell)
        [ ! -e "$CLAIM_FILE" ] || exit 69
        : > "$CLAIM_FILE"; stage=claimed ;;
    *) exit 64 ;;
esac
case "$GUARD_MODE" in
    refuse) exit 69 ;;
    malformed) printf 'running-bound-found-shell=%s:bad\n' "$stage"; exit 0 ;;
    wrong) stage=other ;;
esac
printf 'running-bound-found-shell=%s:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n' "$stage"
SH
chmod 0700 "$ROOT/joined-guard"
for borrowed in 5 6 7 8; do
    for failure in none launcher ipfw staged supervisor; do
        (
            . "$ROOT/joined-dispatch.sh"
            PYTHON_RUNTIME="$ROOT/joined-guard"; BACKEND_DIR="$BASE"
            ACTIVE_DIR="$ROOT/joined-route-$borrowed-$failure"; BACKUP_ROOT="$ROOT/joined-route-backup-$borrowed-$failure"
            CHILD_PIDFILE="$ROOT/joined-route-child-$borrowed-$failure"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/joined-route-sd-$borrowed-$failure"
            SUPERVISOR_MONITOR_PIDFILE="$ROOT/joined-route-sm-$borrowed-$failure"
            cp -R "$ROOT/one" "$ACTIVE_DIR"
            operation=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
            witness=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
            CLAIM_FILE="$ROOT/claim-$borrowed-$failure"; GUARD_MODE=ok; export CLAIM_FILE GUARD_MODE
            PROCESS=1; MONITOR=1; FW=active; FW_STAGE=0; before_launches=$LAUNCH_CALLS
            open_descriptors() {
                exec 3<"$ROOT/joined-guard" 4<"$ROOT/joined-guard"
                case "$borrowed" in
                    5) exec 5<"$ROOT/joined-guard" ;; 6) exec 6<"$ROOT/joined-guard" ;;
                    7) exec 7<"$ROOT/joined-guard" ;; 8) exec 8<"$ROOT/joined-guard" ;;
                esac
            }
            closed_descriptors() {
                for number in 3 4 "$borrowed"; do
                    case "$number" in
                        3) if ( : <&3 ) 2>/dev/null; then fail "FD3 leaked"; fi ;;
                        4) if ( : <&4 ) 2>/dev/null; then fail "FD4 leaked"; fi ;;
                        5) if ( : <&5 ) 2>/dev/null; then fail "FD5 leaked"; fi ;;
                        6) if ( : <&6 ) 2>/dev/null; then fail "FD6 leaked"; fi ;;
                        7) if ( : <&7 ) 2>/dev/null; then fail "FD7 leaked"; fi ;;
                        8) if ( : <&8 ) 2>/dev/null; then fail "FD8 leaked"; fi ;;
                    esac
                done
            }
            launcher_start_once() {
                closed_descriptors
                LAUNCH_CALLS=$((LAUNCH_CALLS + 1))
                [ "$FAIL_LAUNCH" = 0 ] || return 1
                PROCESS=1
            }
            supervisor_start() { closed_descriptors; [ "$failure" != supervisor ] || return 1; MONITOR=1; }
            for GUARD_MODE in refuse malformed wrong; do
                open_descriptors
                rc=0; service_dispatch shared-apply-running-bound-physical "$operation" "$witness" \
                    "--found-prepare-fd=$borrowed" --inherited-queue || rc=$?
                [ "$rc" = 69 ] && [ "$PROCESS:$MONITOR:$FW_STAGE" = 1:1:0 ] &&
                    [ "$LAUNCH_CALLS" = "$before_launches" ] || fail "D15 invalid guard mutated runtime"
            done
            GUARD_MODE=ok; open_descriptors
            service_dispatch shared-apply-running-bound-physical "$operation" "$witness" \
                "--found-prepare-fd=$borrowed" --inherited-queue > "$ROOT/joined-reply" || fail "joined D15 dispatch"
            [ "$(cat "$ROOT/joined-reply")" = running-bound-found-physical=prepared ] &&
                [ "$PROCESS:$MONITOR:$FW_STAGE" = 0:0:0 ] && [ "$LAUNCH_CALLS" = "$before_launches" ] || fail "D15 wrong result"
            case "$failure" in launcher) FAIL_LAUNCH=1 ;; ipfw) FAIL_FW=1 ;; staged) FAIL_STAGE_CHECK=1 ;; esac
            apply_runtime_restore() { fail "joined D16 invoked ordinary rollback"; }
            open_descriptors
            rc=0; service_dispatch shared-apply-running-bound-physical "$operation" "$witness" \
                "--found-fd=$borrowed" --inherited-queue > "$ROOT/joined-reply" || rc=$?
            [ -e "$CLAIM_FILE" ] && [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] || fail "D16 did not consume one claim"
            if [ "$failure" = none ]; then
                [ "$rc" = 0 ] && [ "$(cat "$ROOT/joined-reply")" = running-bound-found-physical=staged ] &&
                    [ "$PROCESS:$MONITOR:$FW_STAGE" = 1:1:1 ] || fail "D20 missing staged image"
            else
                [ "$rc" = 70 ] && [ ! -s "$ROOT/joined-reply" ] || fail "D16-D19 false success"
            fi
            open_descriptors
            rc=0; service_dispatch shared-apply-running-bound-physical "$operation" "$witness" \
                "--found-fd=$borrowed" --inherited-queue || rc=$?
            [ "$rc" = 69 ] && [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] || fail "D16 replay admitted"
            [ -d "$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$operation" ] || fail "joined backup lost"
        ) || fail "joined forward shell FD$borrowed $failure"
    done
done
echo 'S14_JOINED_FORWARD_SHELL_HANDOFF=PASS'
# The STOPPED Found path must consume a distinct original claim before
# installation and must not invoke the ordinary abort after D16.
cat > "$ROOT/stopped-found-guard" <<'SH'
#!/bin/sh
[ "$#" -eq 5 ] && [ "$2" = claim-stopped-found-launch-shell ] || exit 64
case "$5" in
    --found-fd=5) : <&5 ;; --found-fd=6) : <&6 ;; --found-fd=7) : <&7 ;; --found-fd=8) : <&8 ;; *) exit 64 ;;
esac
: <&4
[ ! -e "$CLAIM_FILE" ] || exit 69
case "$GUARD_MODE" in refuse) exit 69 ;; malformed) printf 'bad\n'; exit 0 ;; esac
: > "$CLAIM_FILE"
printf 'stopped-bound-found-shell=claimed:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n'
SH
chmod 0700 "$ROOT/stopped-found-guard"
for borrowed in 5 6 7 8; do
    for failure in none launcher ipfw staged supervisor; do
        (
            . "$ROOT/joined-dispatch.sh"
            PYTHON_RUNTIME="$ROOT/stopped-found-guard"; BACKEND_DIR="$BASE"
            ACTIVE_DIR="$ROOT/stopped-joined-$borrowed-$failure"; BACKUP_ROOT="$ROOT/stopped-joined-backup-$borrowed-$failure"
            CHILD_PIDFILE="$ROOT/stopped-joined-child-$borrowed-$failure"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/stopped-joined-sd-$borrowed-$failure"
            SUPERVISOR_MONITOR_PIDFILE="$ROOT/stopped-joined-sm-$borrowed-$failure"
            cp -R "$ROOT/one" "$ACTIVE_DIR"
            operation=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
            witness=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
            CLAIM_FILE="$ROOT/stopped-claim-$borrowed-$failure"; GUARD_MODE=ok; export CLAIM_FILE GUARD_MODE
            PROCESS=0; MONITOR=0; FW=empty; FW_STAGE=0; before_launches=$LAUNCH_CALLS
            open_descriptors() {
                exec 3<"$ROOT/stopped-found-guard" 4<"$ROOT/stopped-found-guard"
                case "$borrowed" in
                    5) exec 5<"$ROOT/stopped-found-guard" ;; 6) exec 6<"$ROOT/stopped-found-guard" ;;
                    7) exec 7<"$ROOT/stopped-found-guard" ;; 8) exec 8<"$ROOT/stopped-found-guard" ;;
                esac
            }
            closed_descriptors() {
                if ( : <&3 ) 2>/dev/null || ( : <&4 ) 2>/dev/null; then fail "Config/queue FD leaked"; fi
                case "$borrowed" in
                    5) if ( : <&5 ) 2>/dev/null; then fail "FD5 leaked"; fi ;;
                    6) if ( : <&6 ) 2>/dev/null; then fail "FD6 leaked"; fi ;;
                    7) if ( : <&7 ) 2>/dev/null; then fail "FD7 leaked"; fi ;;
                    8) if ( : <&8 ) 2>/dev/null; then fail "FD8 leaked"; fi ;;
                esac
            }
            launcher_start_once() {
                closed_descriptors
                LAUNCH_CALLS=$((LAUNCH_CALLS + 1))
                [ "$FAIL_LAUNCH" = 0 ] || return 1
                PROCESS=1
            }
            supervisor_start() { closed_descriptors; [ "$failure" != supervisor ] || return 1; MONITOR=1; }
            apply_runtime_restore() { fail "STOPPED joined invoked ordinary rollback"; }
            for GUARD_MODE in refuse malformed; do
                open_descriptors; rc=0
                service_dispatch shared-apply-stopped-bound-physical "$operation" "$witness" \
                    "--found-fd=$borrowed" || rc=$?
                [ "$rc" = 69 ] && [ "$PROCESS:$MONITOR:$FW_STAGE" = 0:0:0 ] &&
                    [ "$LAUNCH_CALLS" = "$before_launches" ] && [ ! -e "$BACKUP_ROOT" ] || fail "STOPPED invalid guard mutated runtime (rc=$rc)"
            done
            GUARD_MODE=ok; open_descriptors
            case "$failure" in launcher) FAIL_LAUNCH=1 ;; ipfw) FAIL_FW=1 ;; staged) FAIL_STAGE_CHECK=1 ;; esac
            rc=0; service_dispatch shared-apply-stopped-bound-physical "$operation" "$witness" \
                "--found-fd=$borrowed" > "$ROOT/stopped-joined-reply" || rc=$?
            [ -e "$CLAIM_FILE" ] && [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] || fail "STOPPED D16 did not consume one claim (rc=$rc)"
            if [ "$failure" = none ]; then
                [ "$rc" = 0 ] && [ "$(cat "$ROOT/stopped-joined-reply")" = stopped-bound-found-physical=staged ] &&
                    [ "$PROCESS:$MONITOR:$FW_STAGE" = 1:1:1 ] || fail "STOPPED D20 missing staged image"
            else
                [ "$rc" = 70 ] && [ ! -s "$ROOT/stopped-joined-reply" ] || fail "STOPPED D16-D19 false success"
            fi
            open_descriptors; rc=0
            service_dispatch shared-apply-stopped-bound-physical "$operation" "$witness" \
                "--found-fd=$borrowed" || rc=$?
            [ "$rc" = 69 ] && [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] || fail "STOPPED D16 replay admitted"
            [ -d "$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$operation" ] || fail "STOPPED joined backup lost"
        ) || fail "STOPPED joined forward FD$borrowed $failure"
    done
done
echo 'S14_STOPPED_JOINED_FORWARD_SHELL_HANDOFF=PASS'
# Test the actual candidate quiesce dispatch before the Found rollback.
# Neither an invalid guard nor a successful quiesce may launch the old tree.
cat > "$ROOT/quiesce-guard" <<'SH'
#!/bin/sh
case "$2" in
    guard-running-found-quiesce-shell)
        [ "$#" -eq 6 ] && [ "$6" = --inherited-queue ] || exit 64
        prefix=running-bound-found-quiesce; : <&3 ;;
    guard-stopped-found-quiesce-shell)
        [ "$#" -eq 5 ] || exit 64
        prefix=stopped-bound-found-quiesce ;;
    *) exit 64 ;;
esac
case "$5" in
    --found-fd=5) : <&5 ;; --found-fd=6) : <&6 ;; --found-fd=7) : <&7 ;; --found-fd=8) : <&8 ;; *) exit 64 ;;
esac
: <&4
[ "$QUIESCE_MODE" != refuse ] || exit 69
printf '%s=%s\n' "$prefix" "$QUIESCE_MODE"
SH
chmod 0700 "$ROOT/quiesce-guard"
for predecessor in running stopped; do
for borrowed in 5 6 7 8; do
    for mode in prior:quiet prior:running staged:quiet staged:running prior:engine-only staged:engine-only; do
        (
            . "$ROOT/joined-dispatch.sh"
            PYTHON_RUNTIME="$ROOT/quiesce-guard"; BACKEND_DIR="$BASE"
            ACTIVE_DIR="$ROOT/quiesce-active-$predecessor-$borrowed-$mode"; BACKUP_ROOT="$ROOT/quiesce-backup-$predecessor-$borrowed-$mode"
            CHILD_PIDFILE="$ROOT/quiesce-child-$borrowed-$mode"; SUPERVISOR_DAEMON_PIDFILE="$ROOT/quiesce-sd-$borrowed-$mode"
            SUPERVISOR_MONITOR_PIDFILE="$ROOT/quiesce-sm-$borrowed-$mode"
            cp -R "$ROOT/one" "$ACTIVE_DIR"
            operation=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
            witness=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
            backup=$(atomic_install_tree "$ROOT/two" "$ACTIVE_DIR" "$BACKUP_ROOT" "$operation")
            PROCESS=0; MONITOR=0; FW=active; FW_STAGE=0
            prior="$backup"; queue=--inherited-queue
            if [ "$predecessor" = stopped ]; then prior=-; queue=; FW=empty; fi
            case "$mode" in *:running) PROCESS=1; MONITOR=1 ;; *:engine-only) PROCESS=1 ;; esac
            case "$mode" in staged:*) FW_STAGE=1 ;; esac
            initial="$PROCESS:$MONITOR:$FW_STAGE"
            before_launches=$LAUNCH_CALLS; STOP_CALLS=0; ROLLBACK_CALLS=0
            open_descriptors() {
                exec 3<"$ROOT/quiesce-guard" 4<"$ROOT/quiesce-guard"
                case "$borrowed" in
                    5) exec 5<"$ROOT/quiesce-guard" ;; 6) exec 6<"$ROOT/quiesce-guard" ;;
                    7) exec 7<"$ROOT/quiesce-guard" ;; 8) exec 8<"$ROOT/quiesce-guard" ;;
                esac
            }
            orchestrator_stop_processes() {
                case "$mode" in *:quiet|*:engine-only) fail "unqualified full Stop" ;; esac
                STOP_CALLS=$((STOP_CALLS+1)); PROCESS=0; MONITOR=0
                return 0
            }
            engine_birth='Sat Dec 12 20:00:00 2026'
            launcher_stop() {
                [ "$mode" = prior:engine-only ] || [ "$mode" = staged:engine-only ] || fail "unexpected pinned Stop"
                [ "$#" -eq 5 ] && [ "$1:$2:$3:$4:$5" = "$CHILD_PIDFILE:5:classify-timeout:101:$engine_birth" ] || fail "lost exact engine pin"
                for descriptor in 3 4 "$borrowed"; do
                    case "$descriptor" in
                        3) if ( : <&3 ) 2>/dev/null; then fail "FD3 leaked"; fi ;;
                        4) if ( : <&4 ) 2>/dev/null; then fail "FD4 leaked"; fi ;;
                        5) if ( : <&5 ) 2>/dev/null; then fail "P2 leaked"; fi ;;
                        6) if ( : <&6 ) 2>/dev/null; then fail "P2 leaked"; fi ;;
                        7) if ( : <&7 ) 2>/dev/null; then fail "P2 leaked"; fi ;;
                        8) if ( : <&8 ) 2>/dev/null; then fail "P2 leaked"; fi ;;
                    esac
                done
                STOP_CALLS=$((STOP_CALLS+1)); PROCESS=0
                return 0
            }
            firewall_shared_runtime() {
                [ "$PROCESS:$MONITOR" = 0:0 ] || fail "IPFW changed before Stop"
                case "$1" in
                    rollback) [ "$2:$3:$FW_STAGE" = "$prior:$ACTIVE_DIR:1" ] || fail "wrong rollback image"
                        ROLLBACK_CALLS=$((ROLLBACK_CALLS+1)); FW_STAGE=0 ;;
                    verify) [ "$3:$FW_STAGE" = "$prior:0" ] || fail "prior IPFW not verified" ;;
                    *) fail "unexpected firewall action" ;;
                esac
            }
            atomic_restore_tree() { fail "candidate quiesce restored old tree"; }
            launcher_start_once() { fail "candidate quiesce launched old engine"; }
            supervisor_start() { fail "candidate quiesce launched old supervisor"; }
            for QUIESCE_MODE in refuse malformed; do
                export QUIESCE_MODE; open_descriptors
                rc=0; service_dispatch "shared-apply-$predecessor-bound-restore-physical" "$operation" "$witness" \
                    "--found-quiesce-fd=$borrowed" ${queue:+"$queue"} || rc=$?
                [ "$rc" = 69 ] && [ "$PROCESS:$MONITOR:$FW_STAGE" = "$initial" ] || fail "invalid quiesce guard mutated"
            done
            QUIESCE_MODE="$mode"
            case "$mode" in
                *:engine-only)
                    QUIESCE_MODE="$mode:101:$engine_birth"; export QUIESCE_MODE
                    # The partial path must not Stop an intervening supervisor.
                    : > "$SUPERVISOR_MONITOR_PIDFILE"
                    open_descriptors; rc=0
                    service_dispatch "shared-apply-$predecessor-bound-restore-physical" "$operation" "$witness" \
                        "--found-quiesce-fd=$borrowed" ${queue:+"$queue"} || rc=$?
                    [ "$rc" = 70 ] && [ "$STOP_CALLS:$ROLLBACK_CALLS" = 0:0 ] &&
                        [ "$PROCESS:$MONITOR:$FW_STAGE" = "$initial" ] || fail "partial Stop accepted new supervisor"
                    rm -f "$SUPERVISOR_MONITOR_PIDFILE" ;;
            esac
            open_descriptors
            service_dispatch "shared-apply-$predecessor-bound-restore-physical" "$operation" "$witness" \
                "--found-quiesce-fd=$borrowed" ${queue:+"$queue"} > "$ROOT/quiesce-reply" || fail "candidate quiesce"
            [ "$(cat "$ROOT/quiesce-reply")" = "$predecessor-bound-found-physical=quiescent" ] &&
                [ "$PROCESS:$MONITOR:$FW_STAGE" = 0:0:0 ] && [ "$LAUNCH_CALLS" = "$before_launches" ] &&
                [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = two ] && [ "$(cat "$backup/voice-plan.json")" = one ] ||
                fail "quiesce lost evidence or restored runtime"
            case "$mode" in *:running|*:engine-only) [ "$STOP_CALLS" = 1 ] ;; *) [ "$STOP_CALLS" = 0 ] ;; esac || fail "wrong Stop count"
            case "$mode" in staged:*) [ "$ROLLBACK_CALLS" = 1 ] ;; *) [ "$ROLLBACK_CALLS" = 0 ] ;; esac || fail "wrong kernel rollback count"
        ) || fail "joined $predecessor quiesce FD$borrowed $mode"
    done
done
done
echo 'S14_JOINED_CANDIDATE_QUIESCE_SOURCE=PASS'
# ON -> ON is a full replacement, but must NEVER start the new engine
# if the old monitor survives its PID file removal, old engine survives,
# or the independent binary inventory sees an orphan after stop.
for failure in monitor engine orphan; do
    _before_launches=$LAUNCH_CALLS
    case "$failure" in
        monitor) SURVIVING_MONITOR=1 ;;
        engine) SURVIVING_ENGINE=1 ;;
        orphan) ORPHAN_AFTER_STOP=1 ;;
    esac
    if apply_runtime_activate "$ROOT/two" 1; then
        fail "$failure survivor allowed a replacement Voice engine"
    fi
    [ "$LAUNCH_CALLS" -eq "$_before_launches" ] ||
        fail "$failure survivor started a second dvtws2"
    [ "$APPLY_PHASE" = installed ] && [ "$APPLY_OLD_RUNNING" = 1 ] &&
    [ -d "$APPLY_BACKUP" ] &&
    [ "$FW" = active ] && [ "$FW_STAGE" = 0 ] ||
        fail "$failure survivor erased evidence or modified IPFW"
    SURVIVING_MONITOR=0 SURVIVING_ENGINE=0 ORPHAN_AFTER_STOP=0
    apply_runtime_restore ||
        fail "$failure previous sealed release could not be manually restored"
    [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] &&
    [ "$PROCESS" = 1 ] && [ "$MONITOR" = 1 ] ||
        fail "$failure did not restore original ON service"
done
# An aborted replacement must not restore IPFW/tree or launch the old
# engine until the existing Stop and process census have succeeded.
for failure in supervisor launcher monitor engine orphan; do
    apply_runtime_activate "$ROOT/two" 1 || fail "rollback $failure setup"
    _before_launches=$LAUNCH_CALLS
    _before_backup=$APPLY_BACKUP
    case "$failure" in
        supervisor) STOP_SUPERVISOR_FAIL=1 ;;
        launcher) STOP_LAUNCHER_FAIL=1 ;;
        monitor) SURVIVING_MONITOR=1 ;;
        engine) SURVIVING_ENGINE=1 ;;
        orphan) ORPHAN_AFTER_STOP=1 ;;
    esac
    if apply_runtime_restore; then
        fail "$failure allowed unsafe rollback"
    else
        [ "$?" -eq 70 ] || fail "$failure unexpected restore status"
    fi
    [ "$APPLY_PHASE" = activated ] && [ "$APPLY_BACKUP" = "$_before_backup" ] &&
    [ -d "$APPLY_BACKUP" ] && [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = two ] &&
    [ "$FW" = active ] && [ "$FW_STAGE" = 1 ] &&
    [ "$LAUNCH_CALLS" -eq "$_before_launches" ] || fail "$failure modified rollback evidence"
    STOP_SUPERVISOR_FAIL=0 STOP_LAUNCHER_FAIL=0 SURVIVING_MONITOR=0 SURVIVING_ENGINE=0 ORPHAN_AFTER_STOP=0
    apply_runtime_restore || fail "$failure safe recovery after fault cleared"
    [ "$APPLY_PHASE" = idle ] && [ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] &&
    [ "$PROCESS" = 1 ] && [ "$MONITOR" = 1 ] && [ "$FW_STAGE" = 0 ] || fail "$failure recovery result"
done
apply_runtime_activate "$ROOT/two" 1 || fail "ON edit"
[ "$FW_STAGE" = 1 ] || fail "precommit IPFW tables prematurely removed"
apply_runtime_restore || fail "failed Config save rollback"
[ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] &&
[ "$PROCESS" = 1 ] && [ "$FW_STAGE" = 0 ] || fail "previous runtime rollback"
FAIL_LAUNCH=1
if apply_runtime_activate "$ROOT/two" 1; then fail "invalid engine accepted"; fi
FAIL_LAUNCH=0
[ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] &&
[ "$PROCESS" = 1 ] || fail "launcher rollback"
FAIL_STAGE_CHECK=1
if apply_runtime_activate "$ROOT/two" 1; then fail "invalid precommit IPFW accepted"; fi
FAIL_STAGE_CHECK=0
[ "$(cat "$ACTIVE_DIR/voice-plan.json")" = one ] || fail "stage failure did not restore old release"
apply_runtime_activate "$ROOT/off" 0 || fail "global OFF"
[ "$PROCESS" = 0 ] && [ "$MONITOR" = 0 ] && [ "$FW" = empty ] || fail "OFF was not clean"
apply_runtime_commit || fail "OFF commit"
# SAVE_ONLY uses the same atomic tree and existing transaction but neither
# success nor pre-Config rollback may call a process or IPFW actuator.
old_launches="$LAUNCH_CALLS"
STOP_SUPERVISOR_FAIL=1; STOP_LAUNCHER_FAIL=1; FW_PREPARE=0
APPLY_EXPECT_SAVE_ONLY=1 apply_runtime_activate "$ROOT/two" 0 \
    aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
    aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa || fail "SAVE_ONLY activation"
[ "$APPLY_SAVE_ONLY:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = 1:0:0:0 ] &&
    [ "$PROCESS:$MONITOR:$FW:$FW_STAGE:$FW_PREPARE" = 0:0:empty:0:0 ] ||
    fail "SAVE_ONLY called physical actuator"
apply_runtime_attest_activated || fail "SAVE_ONLY activated attestation"
apply_runtime_restore || fail "SAVE_ONLY rollback called Stop"
[ "$(cat "$ACTIVE_DIR/voice-plan.json")" = off ] || fail "SAVE_ONLY rollback tree drift"
APPLY_EXPECT_SAVE_ONLY=1 apply_runtime_activate "$ROOT/two" 0 \
    bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb \
    bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb || fail "SAVE_ONLY commit setup"
apply_runtime_commit || fail "SAVE_ONLY commit"
[ "$LAUNCH_CALLS" = "$old_launches" ] &&
    [ "$PROCESS:$MONITOR:$FW:$FW_STAGE:$FW_PREPARE" = 0:0:empty:0:0 ] &&
    [ "$APPLY_SAVE_ONLY:$APPLY_PHASE" = 0:idle ] || fail "SAVE_ONLY physical state drift"
STOP_SUPERVISOR_FAIL=0; STOP_LAUNCHER_FAIL=0
echo 'S13_SAVE_ONLY_ORIGINAL_RUNTIME=PASS'
# A retired Auto predecessor's P2a belongs to the original parent.
# Exercise the exact shell preflight: no independent queue acquisition.
(
    ACTIVE_DIR="$ROOT/retired-active"; BACKUP_ROOT="$ROOT/retired-backup"
    cp -R "$ROOT/one" "$ACTIVE_DIR"
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    PYTHON_RUNTIME="$ROOT/retired-ready"
    BACKEND_DIR="$BASE"
    cat > "$PYTHON_RUNTIME" <<'STUB'
#!/bin/sh
[ "$#" -eq 3 ] && [ "$2" = --retired-ready ] && [ "$3" = --inherited-queue ] &&
    ( : <&3 ) 2>/dev/null || exit 69
printf '%s\n' auto-detect-retire=ready
STUB
    chmod 700 "$PYTHON_RUNTIME"
    # This is just an inherited descriptor witness for source tests;
    # the real native proof uses the existing locked original P2a inode.
    : > "$ROOT/retired-fd"
    exec 3< "$ROOT/retired-fd"
    STOP_SUPERVISOR_FAIL=1; STOP_LAUNCHER_FAIL=1; FW_PREPARE=0
    before_launches="$LAUNCH_CALLS"
    if APPLY_EXPECT_STOPPED=1 apply_runtime_activate "$ROOT/off" 0 \
        cccccccccccccccccccccccccccccccc \
        cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc --inherited-queue; then
        fail "inherited disabled activation without SAVE_ONLY"
    fi
    [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] || fail "retired preimage changed"
    # An inert ON successor borrowing P2a must have the explicitly scoped
    # retired-inert START route. Even a rejected candidate must not prepare
    # IPFW (module loading/sysctl), install a tree or touch the old owner.
    rc=0
    APPLY_EXPECT_STOPPED=1 apply_runtime_activate "$ROOT/two" 1 \
        cccccccccccccccccccccccccccccccc \
        cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc --inherited-queue || rc=$?
    [ "$rc" = 69 ] && [ "$FW_PREPARE:$PROCESS:$MONITOR:$FW:$FW_STAGE" = 0:0:0:empty:0 ] &&
        [ "$LAUNCH_CALLS" = "$before_launches" ] &&
        [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] && [ ! -e "$BACKUP_ROOT" ] ||
        fail "unsupported inherited ON touched kernel or predecessor"
    # The refusal must not poison the in-memory activation phase either.
    [ "$APPLY_PHASE" = idle ] || fail "unsupported inherited ON left prepared phase"
    APPLY_EXPECT_STOPPED=1 APPLY_EXPECT_SAVE_ONLY=1 apply_runtime_activate "$ROOT/off" 0 \
        dddddddddddddddddddddddddddddddd \
        dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd --inherited-queue ||
        fail "retired SAVE_ONLY lost original queue"
    [ "$APPLY_SAVE_ONLY:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = 1:0:0:0 ] &&
        [ "$LAUNCH_CALLS:$FW_PREPARE" = "$before_launches:0" ] &&
        [ ! -e "$ACTIVE_DIR/auto-detect-generation.json" ] ||
        fail "retired SAVE_ONLY physical mutation"
    apply_runtime_restore || fail "retired SAVE_ONLY rollback"
    [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] || fail "retired map not restored"
    # Positive existing retired-inert ON route still uses the original
    # actuator and does not give the new process the inherited queue FD.
    STOP_SUPERVISOR_FAIL=0; STOP_LAUNCHER_FAIL=0; FW_PREPARE=0
    APPLY_EXPECT_STOPPED=1 APPLY_EXPECT_RETIRED_INERT_START=1 apply_runtime_activate "$ROOT/two" 1 \
        eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee \
        eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee --inherited-queue ||
        fail "retired inert START lost original queue"
    [ "$APPLY_PHASE:$APPLY_OLD_RUNNING:$APPLY_NEW_RUNNING:$APPLY_IPFW_INSTALLED" = activated:0:1:1 ] &&
        [ "$PROCESS:$MONITOR:$FW:$FW_STAGE:$FW_PREPARE" = 1:1:active:1:1 ] &&
        [ "$LAUNCH_CALLS" -eq "$((before_launches + 1))" ] ||
        fail "retired inert START did not activate original actuator"
    apply_runtime_restore || fail "retired inert START rollback"
    [ "$APPLY_PHASE:$PROCESS:$MONITOR:$FW:$FW_STAGE" = idle:0:0:empty:0 ] &&
        [ -f "$ACTIVE_DIR/auto-detect-generation.json" ] || fail "retired inert START rollback drift"
    exec 3<&-
)
echo 'S13_RETIRED_SAVE_ONLY_INHERITED_P2A_SOURCE=PASS'
echo 'S14_INHERITED_QUEUE_SCOPE_BEFORE_FIREWALL=PASS'
apply_runtime_activate "$ROOT/two" 1 || fail "OFF to ON"
apply_runtime_commit || fail "OFF to ON commit"
MONITOR=0
if apply_runtime_activate "$ROOT/one" 1; then fail "partial process accepted"; fi
MONITOR=1
FW=empty
FW_PREPARE=0
if apply_runtime_activate "$ROOT/one" 1; then fail "foreign kernel accepted"; fi
[ "$FW_PREPARE" = 0 ] || fail "foreign state modified kernel prerequisites"
mkdir "$ACTIVE_DIR/nested"
cp "$ROOT/one/voice-plan.json" "$ACTIVE_DIR/nested/voice-plan.json"
if apply_runtime_activate "$ACTIVE_DIR/nested" 1; then fail "nested release accepted"; fi
[ "$(cat "$ACTIVE_DIR/voice-plan.json")" = two ] || fail "foreign state changed runtime"
FW_PREPARE=0
MONITOR=0
if apply_runtime_probe "$ROOT/one" 1; then fail "partial supervisor passed non-mutating gate"; fi
[ "$_apply_probe_stage" = owner-pair ] || fail "partial owner diagnostic lost"
[ "$FW_PREPARE" = 0 ] || fail "read-only probe touched firewall"
MONITOR=1
FW=empty
if apply_runtime_probe "$ROOT/one" 1; then fail "foreign IPFW passed non-mutating gate"; fi
[ "$_apply_probe_stage" = owner-ipfw ] || fail "foreign IPFW diagnostic lost"
[ "$FW_PREPARE" = 0 ] || fail "foreign rules triggered firewall preparation"
FW=active
apply_runtime_probe "$ROOT/one" 1 || fail "valid runtime probe refused"
[ -z "$_apply_probe_stage" ] || fail "stale diagnostic survived success"
(
    awk '/^shared_apply_runtime_preflight_refusal_service\(\)$/ { copy=1 } copy { print } copy && /^}$/ { exit }' \
        "$SERVICE_SOURCE" > "$ROOT/runtime-preflight-receipt.sh"
    [ -s "$ROOT/runtime-preflight-receipt.sh" ] || fail "missing original preflight receipt"
    . "$ROOT/runtime-preflight-receipt.sh"
    _shared_run_page=strategies; _shared_apply_page=strategies; _shared_run_encoded=synthetic
    for stage in input candidate-shape candidate-modes candidate-observer candidate-engine owner-pair owner-census owner-legacy owner-ipfw stopped-ipfw first-inert-owner previous-observer; do
        [ "$(shared_apply_runtime_preflight_refusal_service "$stage")" = "preflight-rejected=runtime-preflight:$stage" ] ||
            fail "fixed runtime preflight receipt lost"
    done
    [ "$(shared_apply_runtime_preflight_refusal_service 'private.example')" = preflight-rejected=runtime-preflight ] ||
        fail "untrusted diagnostic accepted"
    _shared_run_page=voice; _shared_apply_page=voice
    [ "$(shared_apply_runtime_preflight_refusal_service owner-ipfw)" = preflight-rejected=runtime-preflight ] ||
        fail "Voice receipt changed"
    _shared_run_page=strategies; _shared_apply_page=strategies; _shared_run_encoded=
    [ "$(shared_apply_runtime_preflight_refusal_service owner-ipfw)" = preflight-rejected=runtime-preflight ] ||
        fail "standalone receipt changed"
)
echo 'S14_RUNTIME_PREFLIGHT_RECEIPT_SOURCE=PASS'
# The old Telegram PoC migration/rollback harness is intentionally absent.
# Voice/Strategies share the tested native runtime and normal error handling.
SERVICE_SOURCE="$BASE/../zapret_service.sh"
if grep -Fq 'shared-apply-legacy-' "$SERVICE_SOURCE"; then
    fail "retired private legacy migration commands remain in service"
fi
if grep -Fq 'voice_native_legacy_' "$SERVICE_SOURCE"; then
    fail "retired Telegram PoC backend is still called"
fi
echo 'PASS: shared runtime activation, failure cleanup and single-owner paths'
