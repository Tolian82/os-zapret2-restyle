#!/bin/sh
set -eu
ROOT=$(mktemp -d /tmp/zapret-native-stop.XXXXXXXX) || exit 1
trap 'rm -rf "$ROOT"' EXIT HUP INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }
SOURCE=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)/src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh
RUNTIME=$(dirname "$SOURCE")/backend/apply_runtime.sh
sed -n '/^shared_apply_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/stop.sh"
# Exercise the real preflight on an ordinary sealed (non-observer)
# runtime instead of bypassing its refusal semantics in a mock.
sed -n '/^apply_runtime_observer_retirement_preflight()$/,/^}$/p' "$RUNTIME" >> "$ROOT/stop.sh"
sh -n "$ROOT/stop.sh" || fail "shell syntax"
. "$ROOT/stop.sh"
ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
ACTIVE_DIR="$ROOT/active"
CHILD_PIDFILE="$ROOT/child.pid"
SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
SUPERVISOR_LOOP="$ROOT/monitor-loop"
mkdir -p "$ROOT/work/release" "$ACTIVE_DIR"
printf '%s\n' '--port=989' > "$ACTIVE_DIR/dvtws.args"
LOG="$ROOT/events"
preflight_shared_apply_journal() { echo "guard:$1" >> "$LOG"; [ "$GUARD_OK" = 1 ]; }
shared_apply_require_tools() { return 0; }
shared_apply_bundle_service() { echo "seal:$1" >> "$LOG"; [ "$SEAL_OK" = 1 ]; }
shared_apply_inspect_service() {
    echo owner:inspect >> "$LOG"
    [ "$OWNER_OK" = 1 ] || return 69
    printf 'committed %s voice\n' "$ID"
}
# Any later read of a changed editable Config must fail these tests.
shared_apply_native_config() {
    echo unexpected-config-call >> "$LOG"
    return 69
}
shared_apply_json_field() { echo committed; }
shared_apply_workspace() { echo "$ROOT/work"; }
atomic_verify_tree() { echo tree-verify >> "$LOG"; [ "$TREE_OK" = 1 ]; }
launcher_is_running() { [ "$ENGINE_RUNNING" = 1 ]; }
supervisor_is_running() { [ "$MONITOR_RUNNING" = 1 ]; }
supervisor_pidfile_read() { [ "$MONITOR_RUNNING" = 1 ] && printf '%s\n' 777; }
common_process_matches() {
    [ "$1" = 777 ] && [ "$2" = "$SUPERVISOR_LOOP" ] &&
    [ "$OLD_MONITOR_SURVIVED" = 1 ]
}
common_error() { echo "error:$*" >> "$LOG"; }
# This fixture models one exact registered engine; the separate real-census
# regression covers orphan/duplicate/surviving PID scenarios.
apply_runtime_attest_engine_inventory() {
    [ "$_apply_engine" = "$ENGINE_RUNNING" ] && [ "$ORPHAN_ENGINE" = 0 ]
}
supervisor_stop() {
    echo supervisor-stop >> "$LOG"
    [ "$STOP_OK" = 1 ] || return 1
    MONITOR_RUNNING=0
    [ "$STUCK_MONITOR" = 0 ] || OLD_MONITOR_SURVIVED=1
}
launcher_stop() {
    echo launcher-stop >> "$LOG"
    [ "$STOP_OK" = 1 ] || return 1
    ENGINE_RUNNING=0
}
common_pidfile_read() { [ -r "$1" ] && sed -n '1p' "$1"; }
firewall_shared_runtime() {
    echo "ipfw:$1:$2:$3" >> "$LOG"
    case "$1" in
        verify) [ "$KERNEL_OK" = 1 ] ;;
        install) [ "$INSTALL_OK" = 1 ] ;;
        commit)
            [ "$COMMIT_OK" = 1 ] || return 1
            [ "$POST_TREE_DRIFT" = 0 ] || TREE_OK=0
            [ "$POST_ENGINE_RESPAWN" = 0 ] || ENGINE_RUNNING=1
            [ "$POST_MONITOR_RESPAWN" = 0 ] || MONITOR_RUNNING=1
            [ "$POST_ORPHAN_ENGINE" = 0 ] || ORPHAN_ENGINE=1
            [ "$POST_OLD_MONITOR_SURVIVE" = 0 ] || OLD_MONITOR_SURVIVED=1
            [ "$POST_KERNEL_DRIFT" = 0 ] || KERNEL_OK=0
            ;;
        *) return 1 ;;
    esac
}
reset() {
    GUARD_OK=1; SEAL_OK=1; OWNER_OK=1; TREE_OK=1
    ENGINE_RUNNING=1; MONITOR_RUNNING=1
    STOP_OK=1; KERNEL_OK=1; INSTALL_OK=1; COMMIT_OK=1
    OLD_MONITOR_SURVIVED=0; STUCK_MONITOR=0; ORPHAN_ENGINE=0
    POST_TREE_DRIFT=0; POST_ENGINE_RESPAWN=0
    POST_MONITOR_RESPAWN=0; POST_ORPHAN_ENGINE=0
    POST_OLD_MONITOR_SURVIVE=0; POST_KERNEL_DRIFT=0
    : > "$LOG"
}
check() {
    expected="$1"; shift
    set +e
    shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"
    status=$?
    set -e
    [ "$status" -eq "$expected" ] || fail "status $status, expected $expected"
    got=$(tr '\n' ' ' < "$LOG")
    [ "$got" = "$*" ] || fail "steps: $got"
}
reset
check 0 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify ipfw:verify:$ACTIVE_DIR:- "
grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "stop receipt"
[ "$ENGINE_RUNNING" = 0 ] && [ "$MONITOR_RUNNING" = 0 ] || fail "processes still alive"
# The source mock rejects ANY mutable Config request; both RUNNING and
# already-STOPPED prior sealed owners must remain stoppable without it.
printf 'S12_STOP_INDEPENDENT_OF_EDITABLE_CONFIG=PASS\n'
reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0
check 0 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:$ACTIVE_DIR:- "
# Native supervisor_stop_one may discard its PID file after a failed
# signal. The original monitor identity must still block IPFW removal.
reset; STUCK_MONITOR=1
check 70 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop "
[ ! -s "$ROOT/receipt" ] || fail "surviving old monitor claimed Stop"
# COMMIT destroys the reversible stage. Every post-COMMIT check must
# fail closed rather than claim Stop if the active release or process/IPFW
# state changes at this precise boundary.
for fault in tree child monitor orphan old-monitor kernel; do
    reset
    case "$fault" in
        tree) POST_TREE_DRIFT=1 ;;
        child) POST_ENGINE_RESPAWN=1 ;;
        monitor) POST_MONITOR_RESPAWN=1 ;;
        orphan) POST_ORPHAN_ENGINE=1 ;;
        old-monitor) POST_OLD_MONITOR_SURVIVE=1 ;;
        kernel) POST_KERNEL_DRIFT=1 ;;
    esac
    case "$fault" in
        tree) expected="owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify " ;;
        child|monitor|old-monitor)
            expected="owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify error:native common Stop: process survived IPFW commit "
            ;;
        orphan) expected="owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify " ;;
        kernel) expected="owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify ipfw:verify:$ACTIVE_DIR:- " ;;
    esac
    check 70 "$expected"
    [ ! -s "$ROOT/receipt" ] || fail "$fault post-COMMIT drift claimed Stop"
done
reset; GUARD_OK=0
check 69 "owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop "
reset; SEAL_OK=0
check 69 "owner:inspect guard:common-apply seal:verify "
reset; OWNER_OK=0
check 69 "owner:inspect "
reset; TREE_OK=0
check 69 "owner:inspect guard:common-apply seal:verify tree-verify "
reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0
check 69 "owner:inspect guard:common-apply seal:verify tree-verify "
reset; KERNEL_OK=0
check 69 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR "
reset; STOP_OK=0
check 70 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop "
reset; INSTALL_OK=0
check 70 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- "
reset; COMMIT_OK=0
check 70 "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- "
# The supervisor reports the PID it watched, even after that engine died.
# Only that exact dead incarnation may retire an attested common IPFW owner.
printf '542\n' > "$CHILD_PIDFILE"
reset; ENGINE_RUNNING=0; MONITOR_RUNNING=1
: > "$LOG"
set +e
shared_apply_stop_service "committed $ID voice" 542 > "$ROOT/receipt"
code=$?
set -e
[ "$code" -eq 0 ] || fail "dead common engine callback could not retire exact owner: $code"
[ "$ENGINE_RUNNING" = 0 ] && [ "$MONITOR_RUNNING" = 0 ] || fail "callback left native monitor running"
[ "$(tr '\n' ' ' < "$LOG")" = "owner:inspect guard:common-apply seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify ipfw:verify:$ACTIVE_DIR:- " ] ||
    fail "callback did not use the verified common Stop transaction"
reset; ENGINE_RUNNING=0; MONITOR_RUNNING=1
if shared_apply_stop_service "committed $ID voice" 541 > /dev/null; then
    fail "stale supervisor callback accepted for newer common engine"
fi
[ "$MONITOR_RUNNING" = 1 ] || fail "stale callback stopped the newer owner"
reset
if shared_apply_stop_service "committed $ID voice" 542 > /dev/null; then
    fail "healthy common engine was killed by supervisor callback"
fi
[ "$ENGINE_RUNNING" = 1 ] || fail "healthy engine stopped by callback"
reset; ENGINE_RUNNING=0; MONITOR_RUNNING=1; KERNEL_OK=0
if shared_apply_stop_service "committed $ID voice" 542 > /dev/null; then
    fail "callback removed unverified kernel state"
fi
[ "$MONITOR_RUNNING" = 1 ] || fail "unknown kernel callback stopped supervisor"
rm -f "$CHILD_PIDFILE"
reset
if shared_apply_stop_service "committed $ID voice" 542 >/dev/null; then
    fail "callback without original PID evidence accepted"
fi
reset
if shared_apply_stop_service "restored $ID voice" >/dev/null; then fail "unowned stop"; fi
if shared_apply_stop_service "committed /tmp/invalid voice" >/dev/null; then fail "path injection"; fi

# Ordinary bound inert owner: same Stop pair, no Config/epoch/force path.
(
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-bound-inert-stop)
                [ "$2:$3" = "$ID:voice" ] || return 69
                [ "$GUARD_OK" = 1 ] && [ "$TREE_OK" = 1 ] &&
                    [ "$KERNEL_OK" = 1 ] && [ "$ORPHAN_ENGINE" = 0 ] || return 69
                case "$ENGINE_RUNNING:$MONITOR_RUNNING" in
                    1:1) printf '%s\n' bound-inert-stop=running ;;
                    0:0) printf '%s\n' bound-inert-stop=stopped ;;
                    *) return 69 ;;
                esac ;;
            *) return 69 ;;
        esac
    }
    reset
    check 0 "owner:inspect guard:common-apply guard:common-bound-inert-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect guard:common-bound-inert-stop supervisor-stop launcher-stop ipfw:install:$ACTIVE_DIR:- ipfw:commit:$ACTIVE_DIR:- tree-verify ipfw:verify:$ACTIVE_DIR:- guard:common-bound-inert-stop "
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "inert Stop receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0
    check 0 "owner:inspect guard:common-apply guard:common-bound-inert-stop "
    reset; GUARD_OK=0
    check 69 "owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop "
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0
    check 69 "owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop "
    reset; POST_KERNEL_DRIFT=1
    set +e
    shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"
    rc=$?
    set -e
    [ "$rc" = 70 ] && [ ! -s "$ROOT/receipt" ] || fail "inert post-Stop failure falsely verified"
    reset
    # The unsupported force path must not use the ordinary inert proof.
    if shared_apply_stop_service "committed $ID voice" operator-force >/dev/null; then
        fail "inert force used ordinary Stop gate"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-inert-stop)
# engine timeout; an ordinary refusal must not start the post-timeout gate.
(
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; return 0; }
    stop_python_mock() {
        [ "$2" = --pre-retire ] || return 69
        printf '%s\n' auto-detect-retire=original-learning-running-attested
    }
    PYTHON_RUNTIME=stop_python_mock
    BACKEND_DIR="$ROOT"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-apply) return 69 ;;
            common-bound-auto-stop) [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1 ] ;;
            common-bound-auto-stop-force-live)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1:0 ] || return 69
                printf '%s\n' native-common-stop-force=live ;;
            common-bound-auto-stop-force-dead)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=dead ;;
            common-bound-auto-stop-force-execute)
                [ "${FORCE_RESULT:-refuse}" = killed ] || return 69
                ENGINE_RUNNING=0
                printf '%s\n' native-common-stop-force=killed ;;
            common-bound-auto-stop-force-complete)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=recovered ;;
            common-bound-auto-stop-cleanup-begin)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=begin ;;
            common-bound-auto-stop-cleanup-inspect)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${PENDING_CLEANUP:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=inspect ;;
            common-bound-auto-stop-cleanup-resume)
                firewall_shared_runtime install "$ACTIVE_DIR" - &&
                    firewall_shared_runtime commit "$ACTIVE_DIR" - || return 69
                printf '%s\n' native-common-stop-cleanup=resume ;;
            common-bound-auto-stop-cleanup-finish)
                [ "${FINISH_OK:-1}" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=finish ;;
            common-bound-auto-stop-finalization)
                [ "${PENDING_CLEANUP:-0}:${PENDING_FORCE:-0}" = 0:0 ] || return 69
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${FINALIZATION_OK:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                FINALIZATION_CALLS=$((${FINALIZATION_CALLS:-0} + 1))
                printf '%s\n' native-common-stop-finalization=qualified ;;
            common-bound-auto-stop-continuation)
                [ "$ENGINE_RUNNING:${PENDING_FORCE:-0}" = 1:0 ] &&
                    [ "${CONTINUATION_OK:-1}" = 1 ] || return 69
                [ "$STOP_LAUNCH_ATTEMPTED" = 0 ] || [ "$AFTER_GUARD_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-continuation=qualified ;;
            *) return 69 ;;
        esac
    }
    launcher_stop() {
        echo launcher-stop >> "$LOG"
        [ "$#" -eq 3 ] && [ "$3" = classify-timeout ] || fail "untyped bound Stop"
        STOP_LAUNCH_ATTEMPTED=1
        [ "$STOP_LAUNCH_RC" != 0 ] || ENGINE_RUNNING=0
        return "$STOP_LAUNCH_RC"
    }
    prefix="owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop guard:common-bound-auto-stop-continuation launcher-stop "
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation error:native common Stop: qualified engine TERM timeout '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=0; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "raced timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=1
    check 70 "$prefix"
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "ordinary refusal falsely terminal"
    printf 'S12_BOUND_AUTO_TERM_TIMEOUT_ROUTE=PASS\n'
    shared_apply_retire_stopped_original_service() { echo retire >> "$LOG"; }
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed partial Stop"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "automatic partial Stop signalled"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unverified partial owner resumed"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "unverified partial Stop signalled"
    [ ! -s "$ROOT/receipt" ] || fail "unverified partial Stop receipt"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "original partial retry"
    grep -Fqx native-common-stop-resumed=qualified "$ROOT/receipt" || fail "missing resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal Stop receipt"
    [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] || fail "resume left process"
    [ "$(grep -c '^guard:common-bound-auto-stop-continuation$' "$LOG")" = 2 ] || fail "resume not reattested"
    grep -Fqx retire "$LOG" || fail "resume skipped original retirement"
    printf 'S12_ORIGINAL_PARTIAL_GRACEFUL_RESUME_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller finalized exited Stop"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "automatic finalization mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1; KERNEL_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "foreign/missing kernel accepted"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "unknown owner mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "exited Stop retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "exited Stop sent signals"
    [ "$(grep -c '^guard:common-bound-auto-stop-finalization$' "$LOG")" = 2 ] || fail "exited owner not reattested"
    grep -Fqx "ipfw:install:$ACTIVE_DIR:-" "$LOG" || fail "exited Stop skipped original IPFW"
    grep -Fqx retire "$LOG" || fail "exited Stop skipped original retirement"
    grep -Fqx native-common-stop-finalization=qualified "$ROOT/receipt" || fail "exited Stop receipt missing"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "exited Stop terminal missing"
    printf 'S12_ORIGINAL_EXITED_STOP_FINALIZATION_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed cleanup"
    fi
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "automatic cleanup mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    FINISH_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unfinished cleanup reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unfinished cleanup receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1; FINISH_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "protected cleanup retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "cleanup retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "cleanup retry overwrote intent"
    grep -Fqx native-common-stop-cleanup-resumed=qualified "$ROOT/receipt" || fail "missing cleanup resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal cleanup receipt"
    printf 'S12_ORIGINAL_STOP_CLEANUP_REPLAY_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_CLEANUP=0; PENDING_FORCE=1
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "ordinary Stop adopted pending force"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)' "$LOG" || fail "ordinary Stop signalled"
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    if shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt"; then
        fail "unverified force reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unverified force receipt"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "unverified force cleaned firewall"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt" || fail "dead force retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)$' "$LOG" || fail "dead force retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "dead force retry replaced checkpoint"
    grep -Fqx 'guard:common-bound-auto-stop-force-complete' "$LOG" || fail "dead force did not convert intent"
    grep -Fqx 'guard:common-bound-auto-stop-cleanup-resume' "$LOG" || fail "dead force did not resume cleanup"
    grep -Fqx native-common-stop-force=recovered "$ROOT/receipt" || fail "missing dead force receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal force receipt"
    printf 'S12_ORIGINAL_FORCE_RECOVERY_ROUTE=PASS\n'
)
rm -f "$ACTIVE_DIR/auto-detect-generation.json"

echo 'PASS: common native stop validates active release and owned kernel lifecycle'
# Join-only first ACTIVATED Stop, never a public committed Stop.
sed -n '/^shared_apply_first_running_base_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/first-running-base-stop.sh"
sed -n '/^orchestrator_stop_processes()$/,/^}$/p' "$(dirname "$RUNTIME")/orchestrator.sh" >> "$ROOT/first-running-base-stop.sh"
[ -s "$ROOT/first-running-base-stop.sh" ] || fail "first running base private Stop missing"
sh -n "$ROOT/first-running-base-stop.sh" || fail "first running base Stop syntax"
(
    . "$ROOT/first-running-base-stop.sh"
    ROOT="$ROOT/first-running-base"
    mkdir -p "$ROOT"
    ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    BASE=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    BACKEND_DIR="$ROOT"
    PYTHON_RUNTIME="$ROOT/python-stub"
    CHILD_PIDFILE="$ROOT/child.pid"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
    SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
    LOG="$ROOT/log"
    cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
printf 'guard:%s\n' "$2" >> "$LOG"
[ "${GUARD_FAIL:-0}" = 0 ] || exit 69
case "$2" in
 guard-first-running-base-shell)
   if [ "${SECOND_GUARD_FAIL:-0}" = 1 ]; then
      [ -e "$LOG.guardcall" ] && exit 69
      : > "$LOG.guardcall"
   fi
   printf '%s\n' "${OWNER_WIRE:-first-running-base-shell=qualified:321:654}" ;;
 guard-first-running-base-stopped) printf '%s\n' "${AFTER_WIRE:-first-running-base-stopped=qualified}" ;;
 *) exit 69 ;;
esac
PY
    chmod +x "$PYTHON_RUNTIME"
    export LOG GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL
    common_pidfile_read() { cat "$1"; }
    supervisor_pidfile_read() { cat "$1"; }
    supervisor_stop() { printf 'stop:supervisor\n' >> "$LOG"; [ "$STOP_SUP_FAIL" = 0 ]; }
    launcher_stop() { printf 'stop:launcher\n' >> "$LOG"; [ "$STOP_LAUNCH_FAIL" = 0 ]; }
    reset() { printf '321\n' > "$CHILD_PIDFILE"; printf '654\n' > "$SUPERVISOR_MONITOR_PIDFILE"; : > "$LOG"; GUARD_FAIL=0; SECOND_GUARD_FAIL=0; rm -f "$LOG.guardcall"; OWNER_WIRE=first-running-base-shell=qualified:321:654; AFTER_WIRE=first-running-base-stopped=qualified; STOP_SUP_FAIL=0; STOP_LAUNCH_FAIL=0; export GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL; }
    fail() { echo "FAIL: $1" >&2; exit 1; }
    reset
    shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out" || fail positive
    [ "$(cat "$ROOT/out")" = first-running-base-physical=stopped ] || fail receipt
    [ "$(grep -c '^stop:' "$LOG")" = 2 ] || fail positive-stops
    reset; GUARD_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard; fi
    ! grep -q '^stop:' "$LOG" || fail guard-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:322:654; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-child; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-child-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:321:655; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-monitor; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-monitor-stop
    reset; SECOND_GUARD_FAIL=1; export SECOND_GUARD_FAIL
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard-window; fi
    ! grep -q '^stop:' "$LOG" || fail guard-window-signalled
    reset; STOP_SUP_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail supervisor; fi
    ! grep -q 'stop:launcher' "$LOG" || fail supervisor-launcher
    reset; STOP_LAUNCH_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail launcher; fi
    ! grep -q '^guard:guard-first-running-base-stopped' "$LOG" || fail launcher-after
    reset; AFTER_WIRE=first-running-base-stopped=unverified; export AFTER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail post; fi
    [ ! -s "$ROOT/out" ] || fail post-receipt
    reset
    if shared_apply_first_running_base_stop_service "$ID" "${BASE}x" > "$ROOT/out"; then fail args; fi
    ! grep -q '^guard:' "$LOG" || fail malformed-guard
    printf 'PASS: first running base shell stop cases (including guard race)\n'
)
 "$LOG" ||
        fail "inert force entered ordinary actuator"
    printf 'S13_BOUND_INERT_STOP_DISPATCH=PASS\n'
)

# Run the real Boot entry point with inert adapters. The bound stopped
# owner must use the existing activation once, not the Auto successor path.
(
    sed -n '/^shared_apply_boot_service()$/,/^}$/p' "$SOURCE" > "$ROOT/boot.sh"
    sh -n "$ROOT/boot.sh" || fail "bound inert Boot syntax"
    . "$ROOT/boot.sh"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-bound-start)
                [ "$2:$3" = "$ID:voice" ] || return 69
                if [ "$BOOT_FAULT" = recheck ] &&
                   [ "$(grep -c '^guard:common-bound-start
# engine timeout; an ordinary refusal must not start the post-timeout gate.
(
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; return 0; }
    stop_python_mock() {
        [ "$2" = --pre-retire ] || return 69
        printf '%s\n' auto-detect-retire=original-learning-running-attested
    }
    PYTHON_RUNTIME=stop_python_mock
    BACKEND_DIR="$ROOT"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-apply) return 69 ;;
            common-bound-auto-stop) [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1 ] ;;
            common-bound-auto-stop-force-live)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1:0 ] || return 69
                printf '%s\n' native-common-stop-force=live ;;
            common-bound-auto-stop-force-dead)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=dead ;;
            common-bound-auto-stop-force-execute)
                [ "${FORCE_RESULT:-refuse}" = killed ] || return 69
                ENGINE_RUNNING=0
                printf '%s\n' native-common-stop-force=killed ;;
            common-bound-auto-stop-force-complete)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=recovered ;;
            common-bound-auto-stop-cleanup-begin)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=begin ;;
            common-bound-auto-stop-cleanup-inspect)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${PENDING_CLEANUP:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=inspect ;;
            common-bound-auto-stop-cleanup-resume)
                firewall_shared_runtime install "$ACTIVE_DIR" - &&
                    firewall_shared_runtime commit "$ACTIVE_DIR" - || return 69
                printf '%s\n' native-common-stop-cleanup=resume ;;
            common-bound-auto-stop-cleanup-finish)
                [ "${FINISH_OK:-1}" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=finish ;;
            common-bound-auto-stop-finalization)
                [ "${PENDING_CLEANUP:-0}:${PENDING_FORCE:-0}" = 0:0 ] || return 69
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${FINALIZATION_OK:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                FINALIZATION_CALLS=$((${FINALIZATION_CALLS:-0} + 1))
                printf '%s\n' native-common-stop-finalization=qualified ;;
            common-bound-auto-stop-continuation)
                [ "$ENGINE_RUNNING:${PENDING_FORCE:-0}" = 1:0 ] &&
                    [ "${CONTINUATION_OK:-1}" = 1 ] || return 69
                [ "$STOP_LAUNCH_ATTEMPTED" = 0 ] || [ "$AFTER_GUARD_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-continuation=qualified ;;
            *) return 69 ;;
        esac
    }
    launcher_stop() {
        echo launcher-stop >> "$LOG"
        [ "$#" -eq 3 ] && [ "$3" = classify-timeout ] || fail "untyped bound Stop"
        STOP_LAUNCH_ATTEMPTED=1
        [ "$STOP_LAUNCH_RC" != 0 ] || ENGINE_RUNNING=0
        return "$STOP_LAUNCH_RC"
    }
    prefix="owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop guard:common-bound-auto-stop-continuation launcher-stop "
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation error:native common Stop: qualified engine TERM timeout '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=0; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "raced timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=1
    check 70 "$prefix"
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "ordinary refusal falsely terminal"
    printf 'S12_BOUND_AUTO_TERM_TIMEOUT_ROUTE=PASS\n'
    shared_apply_retire_stopped_original_service() { echo retire >> "$LOG"; }
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed partial Stop"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "automatic partial Stop signalled"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unverified partial owner resumed"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "unverified partial Stop signalled"
    [ ! -s "$ROOT/receipt" ] || fail "unverified partial Stop receipt"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "original partial retry"
    grep -Fqx native-common-stop-resumed=qualified "$ROOT/receipt" || fail "missing resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal Stop receipt"
    [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] || fail "resume left process"
    [ "$(grep -c '^guard:common-bound-auto-stop-continuation$' "$LOG")" = 2 ] || fail "resume not reattested"
    grep -Fqx retire "$LOG" || fail "resume skipped original retirement"
    printf 'S12_ORIGINAL_PARTIAL_GRACEFUL_RESUME_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller finalized exited Stop"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "automatic finalization mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1; KERNEL_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "foreign/missing kernel accepted"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "unknown owner mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "exited Stop retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "exited Stop sent signals"
    [ "$(grep -c '^guard:common-bound-auto-stop-finalization$' "$LOG")" = 2 ] || fail "exited owner not reattested"
    grep -Fqx "ipfw:install:$ACTIVE_DIR:-" "$LOG" || fail "exited Stop skipped original IPFW"
    grep -Fqx retire "$LOG" || fail "exited Stop skipped original retirement"
    grep -Fqx native-common-stop-finalization=qualified "$ROOT/receipt" || fail "exited Stop receipt missing"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "exited Stop terminal missing"
    printf 'S12_ORIGINAL_EXITED_STOP_FINALIZATION_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed cleanup"
    fi
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "automatic cleanup mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    FINISH_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unfinished cleanup reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unfinished cleanup receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1; FINISH_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "protected cleanup retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "cleanup retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "cleanup retry overwrote intent"
    grep -Fqx native-common-stop-cleanup-resumed=qualified "$ROOT/receipt" || fail "missing cleanup resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal cleanup receipt"
    printf 'S12_ORIGINAL_STOP_CLEANUP_REPLAY_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_CLEANUP=0; PENDING_FORCE=1
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "ordinary Stop adopted pending force"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)' "$LOG" || fail "ordinary Stop signalled"
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    if shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt"; then
        fail "unverified force reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unverified force receipt"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "unverified force cleaned firewall"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt" || fail "dead force retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)$' "$LOG" || fail "dead force retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "dead force retry replaced checkpoint"
    grep -Fqx 'guard:common-bound-auto-stop-force-complete' "$LOG" || fail "dead force did not convert intent"
    grep -Fqx 'guard:common-bound-auto-stop-cleanup-resume' "$LOG" || fail "dead force did not resume cleanup"
    grep -Fqx native-common-stop-force=recovered "$ROOT/receipt" || fail "missing dead force receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal force receipt"
    printf 'S12_ORIGINAL_FORCE_RECOVERY_ROUTE=PASS\n'
)
rm -f "$ACTIVE_DIR/auto-detect-generation.json"

echo 'PASS: common native stop validates active release and owned kernel lifecycle'
# Join-only first ACTIVATED Stop, never a public committed Stop.
sed -n '/^shared_apply_first_running_base_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/first-running-base-stop.sh"
sed -n '/^orchestrator_stop_processes()$/,/^}$/p' "$(dirname "$RUNTIME")/orchestrator.sh" >> "$ROOT/first-running-base-stop.sh"
[ -s "$ROOT/first-running-base-stop.sh" ] || fail "first running base private Stop missing"
sh -n "$ROOT/first-running-base-stop.sh" || fail "first running base Stop syntax"
(
    . "$ROOT/first-running-base-stop.sh"
    ROOT="$ROOT/first-running-base"
    mkdir -p "$ROOT"
    ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    BASE=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    BACKEND_DIR="$ROOT"
    PYTHON_RUNTIME="$ROOT/python-stub"
    CHILD_PIDFILE="$ROOT/child.pid"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
    SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
    LOG="$ROOT/log"
    cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
printf 'guard:%s\n' "$2" >> "$LOG"
[ "${GUARD_FAIL:-0}" = 0 ] || exit 69
case "$2" in
 guard-first-running-base-shell)
   if [ "${SECOND_GUARD_FAIL:-0}" = 1 ]; then
      [ -e "$LOG.guardcall" ] && exit 69
      : > "$LOG.guardcall"
   fi
   printf '%s\n' "${OWNER_WIRE:-first-running-base-shell=qualified:321:654}" ;;
 guard-first-running-base-stopped) printf '%s\n' "${AFTER_WIRE:-first-running-base-stopped=qualified}" ;;
 *) exit 69 ;;
esac
PY
    chmod +x "$PYTHON_RUNTIME"
    export LOG GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL
    common_pidfile_read() { cat "$1"; }
    supervisor_pidfile_read() { cat "$1"; }
    supervisor_stop() { printf 'stop:supervisor\n' >> "$LOG"; [ "$STOP_SUP_FAIL" = 0 ]; }
    launcher_stop() { printf 'stop:launcher\n' >> "$LOG"; [ "$STOP_LAUNCH_FAIL" = 0 ]; }
    reset() { printf '321\n' > "$CHILD_PIDFILE"; printf '654\n' > "$SUPERVISOR_MONITOR_PIDFILE"; : > "$LOG"; GUARD_FAIL=0; SECOND_GUARD_FAIL=0; rm -f "$LOG.guardcall"; OWNER_WIRE=first-running-base-shell=qualified:321:654; AFTER_WIRE=first-running-base-stopped=qualified; STOP_SUP_FAIL=0; STOP_LAUNCH_FAIL=0; export GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL; }
    fail() { echo "FAIL: $1" >&2; exit 1; }
    reset
    shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out" || fail positive
    [ "$(cat "$ROOT/out")" = first-running-base-physical=stopped ] || fail receipt
    [ "$(grep -c '^stop:' "$LOG")" = 2 ] || fail positive-stops
    reset; GUARD_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard; fi
    ! grep -q '^stop:' "$LOG" || fail guard-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:322:654; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-child; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-child-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:321:655; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-monitor; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-monitor-stop
    reset; SECOND_GUARD_FAIL=1; export SECOND_GUARD_FAIL
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard-window; fi
    ! grep -q '^stop:' "$LOG" || fail guard-window-signalled
    reset; STOP_SUP_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail supervisor; fi
    ! grep -q 'stop:launcher' "$LOG" || fail supervisor-launcher
    reset; STOP_LAUNCH_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail launcher; fi
    ! grep -q '^guard:guard-first-running-base-stopped' "$LOG" || fail launcher-after
    reset; AFTER_WIRE=first-running-base-stopped=unverified; export AFTER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail post; fi
    [ ! -s "$ROOT/out" ] || fail post-receipt
    reset
    if shared_apply_first_running_base_stop_service "$ID" "${BASE}x" > "$ROOT/out"; then fail args; fi
    ! grep -q '^guard:' "$LOG" || fail malformed-guard
    printf 'PASS: first running base shell stop cases (including guard race)\n'
)
 "$LOG")" -gt 1 ]; then
                    return 69
                fi
                if [ "$ENGINE_RUNNING" = 1 ]; then
                    [ "$BOOT_FAULT" != final ] || return 69
                    echo bound-start=running
                else
                    echo bound-start=stopped
                fi ;;
            common-bound-inert-stop)
                [ "$BOOT_FAULT" != wrong-schema ] || return 69
                [ "$BOOT_FAULT" != bad-receipt ] || { echo invalid; return 0; }
                echo bound-inert-stop=stopped ;;
            *) return 69 ;;
        esac
    }
    shared_apply_native_config() {
        echo config >> "$LOG"
        [ "$1:$2:$3" = "saved:$ID:voice" ] || return 69
        [ "$BOOT_FAULT" != config ] || return 69
        printf '%s\n' '{"result":"committed","enabled":"1"}'
    }
    shared_apply_json_field() {
        case "$1" in
            *enabled*) echo 1 ;;
            *result*) echo committed ;;
            *) return 69 ;;
        esac
    }
    wan_first_service() { [ "$1" = require ]; }
    apply_runtime_observer_previous_preflight() { return 0; }
    shared_apply_ipfw_kernel_absent_service() { return 1; }
    apply_runtime_activate() {
        echo activate >> "$LOG"
        [ "$1:$2" = "$ROOT/work/release:1" ] && [ "$BOOT_FAULT" != activate ] || return 70
        ENGINE_RUNNING=1; MONITOR_RUNNING=1
    }
    apply_runtime_commit() { echo commit >> "$LOG"; [ "$BOOT_FAULT" != commit ]; }
    apply_runtime_probe() { echo probe >> "$LOG"; [ "$BOOT_FAULT" != probe ]; }
    shared_apply_saved_start_public_service() { echo forbidden-auto >> "$LOG"; return 69; }
    boot_python_mock() { [ "$2:$3" = "runtime-exit-clear:$ID" ]; }
    PYTHON_RUNTIME=boot_python_mock
    BACKEND_DIR="$ROOT"
    for BOOT_FAULT in ok running wrong-schema bad-receipt config recheck activate commit probe final; do
        reset
        ENGINE_RUNNING=0; MONITOR_RUNNING=0
        [ "$BOOT_FAULT" != running ] || { ENGINE_RUNNING=1; MONITOR_RUNNING=1; }
        set +e
        shared_apply_boot_service "committed $ID voice" start > "$ROOT/receipt"
        rc=$?
        set -e
        case "$BOOT_FAULT" in
            ok) expected=0; activations=1; commits=1 ;;
            running) expected=0; activations=0; commits=0 ;;
            wrong-schema|bad-receipt|config|recheck) expected=69; activations=0; commits=0 ;;
            activate) expected=70; activations=1; commits=0 ;;
            *) expected=70; activations=1; commits=1 ;;
        esac
        [ "$rc" = "$expected" ] || fail "inert Boot $BOOT_FAULT rc=$rc"
        [ "$(grep -c '^activate
# engine timeout; an ordinary refusal must not start the post-timeout gate.
(
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; return 0; }
    stop_python_mock() {
        [ "$2" = --pre-retire ] || return 69
        printf '%s\n' auto-detect-retire=original-learning-running-attested
    }
    PYTHON_RUNTIME=stop_python_mock
    BACKEND_DIR="$ROOT"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-apply) return 69 ;;
            common-bound-auto-stop) [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1 ] ;;
            common-bound-auto-stop-force-live)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1:0 ] || return 69
                printf '%s\n' native-common-stop-force=live ;;
            common-bound-auto-stop-force-dead)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=dead ;;
            common-bound-auto-stop-force-execute)
                [ "${FORCE_RESULT:-refuse}" = killed ] || return 69
                ENGINE_RUNNING=0
                printf '%s\n' native-common-stop-force=killed ;;
            common-bound-auto-stop-force-complete)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=recovered ;;
            common-bound-auto-stop-cleanup-begin)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=begin ;;
            common-bound-auto-stop-cleanup-inspect)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${PENDING_CLEANUP:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=inspect ;;
            common-bound-auto-stop-cleanup-resume)
                firewall_shared_runtime install "$ACTIVE_DIR" - &&
                    firewall_shared_runtime commit "$ACTIVE_DIR" - || return 69
                printf '%s\n' native-common-stop-cleanup=resume ;;
            common-bound-auto-stop-cleanup-finish)
                [ "${FINISH_OK:-1}" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=finish ;;
            common-bound-auto-stop-finalization)
                [ "${PENDING_CLEANUP:-0}:${PENDING_FORCE:-0}" = 0:0 ] || return 69
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${FINALIZATION_OK:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                FINALIZATION_CALLS=$((${FINALIZATION_CALLS:-0} + 1))
                printf '%s\n' native-common-stop-finalization=qualified ;;
            common-bound-auto-stop-continuation)
                [ "$ENGINE_RUNNING:${PENDING_FORCE:-0}" = 1:0 ] &&
                    [ "${CONTINUATION_OK:-1}" = 1 ] || return 69
                [ "$STOP_LAUNCH_ATTEMPTED" = 0 ] || [ "$AFTER_GUARD_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-continuation=qualified ;;
            *) return 69 ;;
        esac
    }
    launcher_stop() {
        echo launcher-stop >> "$LOG"
        [ "$#" -eq 3 ] && [ "$3" = classify-timeout ] || fail "untyped bound Stop"
        STOP_LAUNCH_ATTEMPTED=1
        [ "$STOP_LAUNCH_RC" != 0 ] || ENGINE_RUNNING=0
        return "$STOP_LAUNCH_RC"
    }
    prefix="owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop guard:common-bound-auto-stop-continuation launcher-stop "
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation error:native common Stop: qualified engine TERM timeout '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=0; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "raced timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=1
    check 70 "$prefix"
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "ordinary refusal falsely terminal"
    printf 'S12_BOUND_AUTO_TERM_TIMEOUT_ROUTE=PASS\n'
    shared_apply_retire_stopped_original_service() { echo retire >> "$LOG"; }
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed partial Stop"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "automatic partial Stop signalled"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unverified partial owner resumed"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "unverified partial Stop signalled"
    [ ! -s "$ROOT/receipt" ] || fail "unverified partial Stop receipt"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "original partial retry"
    grep -Fqx native-common-stop-resumed=qualified "$ROOT/receipt" || fail "missing resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal Stop receipt"
    [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] || fail "resume left process"
    [ "$(grep -c '^guard:common-bound-auto-stop-continuation$' "$LOG")" = 2 ] || fail "resume not reattested"
    grep -Fqx retire "$LOG" || fail "resume skipped original retirement"
    printf 'S12_ORIGINAL_PARTIAL_GRACEFUL_RESUME_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller finalized exited Stop"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "automatic finalization mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1; KERNEL_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "foreign/missing kernel accepted"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "unknown owner mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "exited Stop retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "exited Stop sent signals"
    [ "$(grep -c '^guard:common-bound-auto-stop-finalization$' "$LOG")" = 2 ] || fail "exited owner not reattested"
    grep -Fqx "ipfw:install:$ACTIVE_DIR:-" "$LOG" || fail "exited Stop skipped original IPFW"
    grep -Fqx retire "$LOG" || fail "exited Stop skipped original retirement"
    grep -Fqx native-common-stop-finalization=qualified "$ROOT/receipt" || fail "exited Stop receipt missing"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "exited Stop terminal missing"
    printf 'S12_ORIGINAL_EXITED_STOP_FINALIZATION_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed cleanup"
    fi
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "automatic cleanup mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    FINISH_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unfinished cleanup reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unfinished cleanup receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1; FINISH_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "protected cleanup retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "cleanup retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "cleanup retry overwrote intent"
    grep -Fqx native-common-stop-cleanup-resumed=qualified "$ROOT/receipt" || fail "missing cleanup resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal cleanup receipt"
    printf 'S12_ORIGINAL_STOP_CLEANUP_REPLAY_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_CLEANUP=0; PENDING_FORCE=1
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "ordinary Stop adopted pending force"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)' "$LOG" || fail "ordinary Stop signalled"
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    if shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt"; then
        fail "unverified force reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unverified force receipt"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "unverified force cleaned firewall"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt" || fail "dead force retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)$' "$LOG" || fail "dead force retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "dead force retry replaced checkpoint"
    grep -Fqx 'guard:common-bound-auto-stop-force-complete' "$LOG" || fail "dead force did not convert intent"
    grep -Fqx 'guard:common-bound-auto-stop-cleanup-resume' "$LOG" || fail "dead force did not resume cleanup"
    grep -Fqx native-common-stop-force=recovered "$ROOT/receipt" || fail "missing dead force receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal force receipt"
    printf 'S12_ORIGINAL_FORCE_RECOVERY_ROUTE=PASS\n'
)
rm -f "$ACTIVE_DIR/auto-detect-generation.json"

echo 'PASS: common native stop validates active release and owned kernel lifecycle'
# Join-only first ACTIVATED Stop, never a public committed Stop.
sed -n '/^shared_apply_first_running_base_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/first-running-base-stop.sh"
sed -n '/^orchestrator_stop_processes()$/,/^}$/p' "$(dirname "$RUNTIME")/orchestrator.sh" >> "$ROOT/first-running-base-stop.sh"
[ -s "$ROOT/first-running-base-stop.sh" ] || fail "first running base private Stop missing"
sh -n "$ROOT/first-running-base-stop.sh" || fail "first running base Stop syntax"
(
    . "$ROOT/first-running-base-stop.sh"
    ROOT="$ROOT/first-running-base"
    mkdir -p "$ROOT"
    ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    BASE=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    BACKEND_DIR="$ROOT"
    PYTHON_RUNTIME="$ROOT/python-stub"
    CHILD_PIDFILE="$ROOT/child.pid"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
    SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
    LOG="$ROOT/log"
    cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
printf 'guard:%s\n' "$2" >> "$LOG"
[ "${GUARD_FAIL:-0}" = 0 ] || exit 69
case "$2" in
 guard-first-running-base-shell)
   if [ "${SECOND_GUARD_FAIL:-0}" = 1 ]; then
      [ -e "$LOG.guardcall" ] && exit 69
      : > "$LOG.guardcall"
   fi
   printf '%s\n' "${OWNER_WIRE:-first-running-base-shell=qualified:321:654}" ;;
 guard-first-running-base-stopped) printf '%s\n' "${AFTER_WIRE:-first-running-base-stopped=qualified}" ;;
 *) exit 69 ;;
esac
PY
    chmod +x "$PYTHON_RUNTIME"
    export LOG GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL
    common_pidfile_read() { cat "$1"; }
    supervisor_pidfile_read() { cat "$1"; }
    supervisor_stop() { printf 'stop:supervisor\n' >> "$LOG"; [ "$STOP_SUP_FAIL" = 0 ]; }
    launcher_stop() { printf 'stop:launcher\n' >> "$LOG"; [ "$STOP_LAUNCH_FAIL" = 0 ]; }
    reset() { printf '321\n' > "$CHILD_PIDFILE"; printf '654\n' > "$SUPERVISOR_MONITOR_PIDFILE"; : > "$LOG"; GUARD_FAIL=0; SECOND_GUARD_FAIL=0; rm -f "$LOG.guardcall"; OWNER_WIRE=first-running-base-shell=qualified:321:654; AFTER_WIRE=first-running-base-stopped=qualified; STOP_SUP_FAIL=0; STOP_LAUNCH_FAIL=0; export GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL; }
    fail() { echo "FAIL: $1" >&2; exit 1; }
    reset
    shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out" || fail positive
    [ "$(cat "$ROOT/out")" = first-running-base-physical=stopped ] || fail receipt
    [ "$(grep -c '^stop:' "$LOG")" = 2 ] || fail positive-stops
    reset; GUARD_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard; fi
    ! grep -q '^stop:' "$LOG" || fail guard-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:322:654; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-child; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-child-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:321:655; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-monitor; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-monitor-stop
    reset; SECOND_GUARD_FAIL=1; export SECOND_GUARD_FAIL
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard-window; fi
    ! grep -q '^stop:' "$LOG" || fail guard-window-signalled
    reset; STOP_SUP_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail supervisor; fi
    ! grep -q 'stop:launcher' "$LOG" || fail supervisor-launcher
    reset; STOP_LAUNCH_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail launcher; fi
    ! grep -q '^guard:guard-first-running-base-stopped' "$LOG" || fail launcher-after
    reset; AFTER_WIRE=first-running-base-stopped=unverified; export AFTER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail post; fi
    [ ! -s "$ROOT/out" ] || fail post-receipt
    reset
    if shared_apply_first_running_base_stop_service "$ID" "${BASE}x" > "$ROOT/out"; then fail args; fi
    ! grep -q '^guard:' "$LOG" || fail malformed-guard
    printf 'PASS: first running base shell stop cases (including guard race)\n'
)
 "$LOG" || :)" = "$activations" ] || fail "inert Boot duplicate/missing activation"
        [ "$(grep -c '^commit
# engine timeout; an ordinary refusal must not start the post-timeout gate.
(
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; return 0; }
    stop_python_mock() {
        [ "$2" = --pre-retire ] || return 69
        printf '%s\n' auto-detect-retire=original-learning-running-attested
    }
    PYTHON_RUNTIME=stop_python_mock
    BACKEND_DIR="$ROOT"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-apply) return 69 ;;
            common-bound-auto-stop) [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1 ] ;;
            common-bound-auto-stop-force-live)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1:0 ] || return 69
                printf '%s\n' native-common-stop-force=live ;;
            common-bound-auto-stop-force-dead)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=dead ;;
            common-bound-auto-stop-force-execute)
                [ "${FORCE_RESULT:-refuse}" = killed ] || return 69
                ENGINE_RUNNING=0
                printf '%s\n' native-common-stop-force=killed ;;
            common-bound-auto-stop-force-complete)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=recovered ;;
            common-bound-auto-stop-cleanup-begin)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=begin ;;
            common-bound-auto-stop-cleanup-inspect)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${PENDING_CLEANUP:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=inspect ;;
            common-bound-auto-stop-cleanup-resume)
                firewall_shared_runtime install "$ACTIVE_DIR" - &&
                    firewall_shared_runtime commit "$ACTIVE_DIR" - || return 69
                printf '%s\n' native-common-stop-cleanup=resume ;;
            common-bound-auto-stop-cleanup-finish)
                [ "${FINISH_OK:-1}" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=finish ;;
            common-bound-auto-stop-finalization)
                [ "${PENDING_CLEANUP:-0}:${PENDING_FORCE:-0}" = 0:0 ] || return 69
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${FINALIZATION_OK:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                FINALIZATION_CALLS=$((${FINALIZATION_CALLS:-0} + 1))
                printf '%s\n' native-common-stop-finalization=qualified ;;
            common-bound-auto-stop-continuation)
                [ "$ENGINE_RUNNING:${PENDING_FORCE:-0}" = 1:0 ] &&
                    [ "${CONTINUATION_OK:-1}" = 1 ] || return 69
                [ "$STOP_LAUNCH_ATTEMPTED" = 0 ] || [ "$AFTER_GUARD_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-continuation=qualified ;;
            *) return 69 ;;
        esac
    }
    launcher_stop() {
        echo launcher-stop >> "$LOG"
        [ "$#" -eq 3 ] && [ "$3" = classify-timeout ] || fail "untyped bound Stop"
        STOP_LAUNCH_ATTEMPTED=1
        [ "$STOP_LAUNCH_RC" != 0 ] || ENGINE_RUNNING=0
        return "$STOP_LAUNCH_RC"
    }
    prefix="owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop guard:common-bound-auto-stop-continuation launcher-stop "
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation error:native common Stop: qualified engine TERM timeout '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=0; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "raced timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=1
    check 70 "$prefix"
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "ordinary refusal falsely terminal"
    printf 'S12_BOUND_AUTO_TERM_TIMEOUT_ROUTE=PASS\n'
    shared_apply_retire_stopped_original_service() { echo retire >> "$LOG"; }
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed partial Stop"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "automatic partial Stop signalled"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unverified partial owner resumed"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "unverified partial Stop signalled"
    [ ! -s "$ROOT/receipt" ] || fail "unverified partial Stop receipt"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "original partial retry"
    grep -Fqx native-common-stop-resumed=qualified "$ROOT/receipt" || fail "missing resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal Stop receipt"
    [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] || fail "resume left process"
    [ "$(grep -c '^guard:common-bound-auto-stop-continuation$' "$LOG")" = 2 ] || fail "resume not reattested"
    grep -Fqx retire "$LOG" || fail "resume skipped original retirement"
    printf 'S12_ORIGINAL_PARTIAL_GRACEFUL_RESUME_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller finalized exited Stop"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "automatic finalization mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1; KERNEL_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "foreign/missing kernel accepted"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "unknown owner mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "exited Stop retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "exited Stop sent signals"
    [ "$(grep -c '^guard:common-bound-auto-stop-finalization$' "$LOG")" = 2 ] || fail "exited owner not reattested"
    grep -Fqx "ipfw:install:$ACTIVE_DIR:-" "$LOG" || fail "exited Stop skipped original IPFW"
    grep -Fqx retire "$LOG" || fail "exited Stop skipped original retirement"
    grep -Fqx native-common-stop-finalization=qualified "$ROOT/receipt" || fail "exited Stop receipt missing"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "exited Stop terminal missing"
    printf 'S12_ORIGINAL_EXITED_STOP_FINALIZATION_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed cleanup"
    fi
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "automatic cleanup mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    FINISH_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unfinished cleanup reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unfinished cleanup receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1; FINISH_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "protected cleanup retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "cleanup retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "cleanup retry overwrote intent"
    grep -Fqx native-common-stop-cleanup-resumed=qualified "$ROOT/receipt" || fail "missing cleanup resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal cleanup receipt"
    printf 'S12_ORIGINAL_STOP_CLEANUP_REPLAY_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_CLEANUP=0; PENDING_FORCE=1
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "ordinary Stop adopted pending force"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)' "$LOG" || fail "ordinary Stop signalled"
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    if shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt"; then
        fail "unverified force reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unverified force receipt"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "unverified force cleaned firewall"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt" || fail "dead force retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)$' "$LOG" || fail "dead force retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "dead force retry replaced checkpoint"
    grep -Fqx 'guard:common-bound-auto-stop-force-complete' "$LOG" || fail "dead force did not convert intent"
    grep -Fqx 'guard:common-bound-auto-stop-cleanup-resume' "$LOG" || fail "dead force did not resume cleanup"
    grep -Fqx native-common-stop-force=recovered "$ROOT/receipt" || fail "missing dead force receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal force receipt"
    printf 'S12_ORIGINAL_FORCE_RECOVERY_ROUTE=PASS\n'
)
rm -f "$ACTIVE_DIR/auto-detect-generation.json"

echo 'PASS: common native stop validates active release and owned kernel lifecycle'
# Join-only first ACTIVATED Stop, never a public committed Stop.
sed -n '/^shared_apply_first_running_base_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/first-running-base-stop.sh"
sed -n '/^orchestrator_stop_processes()$/,/^}$/p' "$(dirname "$RUNTIME")/orchestrator.sh" >> "$ROOT/first-running-base-stop.sh"
[ -s "$ROOT/first-running-base-stop.sh" ] || fail "first running base private Stop missing"
sh -n "$ROOT/first-running-base-stop.sh" || fail "first running base Stop syntax"
(
    . "$ROOT/first-running-base-stop.sh"
    ROOT="$ROOT/first-running-base"
    mkdir -p "$ROOT"
    ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    BASE=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    BACKEND_DIR="$ROOT"
    PYTHON_RUNTIME="$ROOT/python-stub"
    CHILD_PIDFILE="$ROOT/child.pid"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
    SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
    LOG="$ROOT/log"
    cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
printf 'guard:%s\n' "$2" >> "$LOG"
[ "${GUARD_FAIL:-0}" = 0 ] || exit 69
case "$2" in
 guard-first-running-base-shell)
   if [ "${SECOND_GUARD_FAIL:-0}" = 1 ]; then
      [ -e "$LOG.guardcall" ] && exit 69
      : > "$LOG.guardcall"
   fi
   printf '%s\n' "${OWNER_WIRE:-first-running-base-shell=qualified:321:654}" ;;
 guard-first-running-base-stopped) printf '%s\n' "${AFTER_WIRE:-first-running-base-stopped=qualified}" ;;
 *) exit 69 ;;
esac
PY
    chmod +x "$PYTHON_RUNTIME"
    export LOG GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL
    common_pidfile_read() { cat "$1"; }
    supervisor_pidfile_read() { cat "$1"; }
    supervisor_stop() { printf 'stop:supervisor\n' >> "$LOG"; [ "$STOP_SUP_FAIL" = 0 ]; }
    launcher_stop() { printf 'stop:launcher\n' >> "$LOG"; [ "$STOP_LAUNCH_FAIL" = 0 ]; }
    reset() { printf '321\n' > "$CHILD_PIDFILE"; printf '654\n' > "$SUPERVISOR_MONITOR_PIDFILE"; : > "$LOG"; GUARD_FAIL=0; SECOND_GUARD_FAIL=0; rm -f "$LOG.guardcall"; OWNER_WIRE=first-running-base-shell=qualified:321:654; AFTER_WIRE=first-running-base-stopped=qualified; STOP_SUP_FAIL=0; STOP_LAUNCH_FAIL=0; export GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL; }
    fail() { echo "FAIL: $1" >&2; exit 1; }
    reset
    shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out" || fail positive
    [ "$(cat "$ROOT/out")" = first-running-base-physical=stopped ] || fail receipt
    [ "$(grep -c '^stop:' "$LOG")" = 2 ] || fail positive-stops
    reset; GUARD_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard; fi
    ! grep -q '^stop:' "$LOG" || fail guard-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:322:654; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-child; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-child-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:321:655; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-monitor; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-monitor-stop
    reset; SECOND_GUARD_FAIL=1; export SECOND_GUARD_FAIL
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard-window; fi
    ! grep -q '^stop:' "$LOG" || fail guard-window-signalled
    reset; STOP_SUP_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail supervisor; fi
    ! grep -q 'stop:launcher' "$LOG" || fail supervisor-launcher
    reset; STOP_LAUNCH_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail launcher; fi
    ! grep -q '^guard:guard-first-running-base-stopped' "$LOG" || fail launcher-after
    reset; AFTER_WIRE=first-running-base-stopped=unverified; export AFTER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail post; fi
    [ ! -s "$ROOT/out" ] || fail post-receipt
    reset
    if shared_apply_first_running_base_stop_service "$ID" "${BASE}x" > "$ROOT/out"; then fail args; fi
    ! grep -q '^guard:' "$LOG" || fail malformed-guard
    printf 'PASS: first running base shell stop cases (including guard race)\n'
)
 "$LOG" || :)" = "$commits" ] || fail "inert Boot commit mismatch"
        ! grep -q '^forbidden-auto
# engine timeout; an ordinary refusal must not start the post-timeout gate.
(
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; return 0; }
    stop_python_mock() {
        [ "$2" = --pre-retire ] || return 69
        printf '%s\n' auto-detect-retire=original-learning-running-attested
    }
    PYTHON_RUNTIME=stop_python_mock
    BACKEND_DIR="$ROOT"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-apply) return 69 ;;
            common-bound-auto-stop) [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1 ] ;;
            common-bound-auto-stop-force-live)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1:0 ] || return 69
                printf '%s\n' native-common-stop-force=live ;;
            common-bound-auto-stop-force-dead)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=dead ;;
            common-bound-auto-stop-force-execute)
                [ "${FORCE_RESULT:-refuse}" = killed ] || return 69
                ENGINE_RUNNING=0
                printf '%s\n' native-common-stop-force=killed ;;
            common-bound-auto-stop-force-complete)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=recovered ;;
            common-bound-auto-stop-cleanup-begin)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=begin ;;
            common-bound-auto-stop-cleanup-inspect)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${PENDING_CLEANUP:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=inspect ;;
            common-bound-auto-stop-cleanup-resume)
                firewall_shared_runtime install "$ACTIVE_DIR" - &&
                    firewall_shared_runtime commit "$ACTIVE_DIR" - || return 69
                printf '%s\n' native-common-stop-cleanup=resume ;;
            common-bound-auto-stop-cleanup-finish)
                [ "${FINISH_OK:-1}" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=finish ;;
            common-bound-auto-stop-finalization)
                [ "${PENDING_CLEANUP:-0}:${PENDING_FORCE:-0}" = 0:0 ] || return 69
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${FINALIZATION_OK:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                FINALIZATION_CALLS=$((${FINALIZATION_CALLS:-0} + 1))
                printf '%s\n' native-common-stop-finalization=qualified ;;
            common-bound-auto-stop-continuation)
                [ "$ENGINE_RUNNING:${PENDING_FORCE:-0}" = 1:0 ] &&
                    [ "${CONTINUATION_OK:-1}" = 1 ] || return 69
                [ "$STOP_LAUNCH_ATTEMPTED" = 0 ] || [ "$AFTER_GUARD_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-continuation=qualified ;;
            *) return 69 ;;
        esac
    }
    launcher_stop() {
        echo launcher-stop >> "$LOG"
        [ "$#" -eq 3 ] && [ "$3" = classify-timeout ] || fail "untyped bound Stop"
        STOP_LAUNCH_ATTEMPTED=1
        [ "$STOP_LAUNCH_RC" != 0 ] || ENGINE_RUNNING=0
        return "$STOP_LAUNCH_RC"
    }
    prefix="owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop guard:common-bound-auto-stop-continuation launcher-stop "
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation error:native common Stop: qualified engine TERM timeout '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=0; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "raced timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=1
    check 70 "$prefix"
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "ordinary refusal falsely terminal"
    printf 'S12_BOUND_AUTO_TERM_TIMEOUT_ROUTE=PASS\n'
    shared_apply_retire_stopped_original_service() { echo retire >> "$LOG"; }
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed partial Stop"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "automatic partial Stop signalled"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unverified partial owner resumed"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "unverified partial Stop signalled"
    [ ! -s "$ROOT/receipt" ] || fail "unverified partial Stop receipt"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "original partial retry"
    grep -Fqx native-common-stop-resumed=qualified "$ROOT/receipt" || fail "missing resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal Stop receipt"
    [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] || fail "resume left process"
    [ "$(grep -c '^guard:common-bound-auto-stop-continuation$' "$LOG")" = 2 ] || fail "resume not reattested"
    grep -Fqx retire "$LOG" || fail "resume skipped original retirement"
    printf 'S12_ORIGINAL_PARTIAL_GRACEFUL_RESUME_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller finalized exited Stop"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "automatic finalization mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1; KERNEL_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "foreign/missing kernel accepted"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "unknown owner mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "exited Stop retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "exited Stop sent signals"
    [ "$(grep -c '^guard:common-bound-auto-stop-finalization$' "$LOG")" = 2 ] || fail "exited owner not reattested"
    grep -Fqx "ipfw:install:$ACTIVE_DIR:-" "$LOG" || fail "exited Stop skipped original IPFW"
    grep -Fqx retire "$LOG" || fail "exited Stop skipped original retirement"
    grep -Fqx native-common-stop-finalization=qualified "$ROOT/receipt" || fail "exited Stop receipt missing"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "exited Stop terminal missing"
    printf 'S12_ORIGINAL_EXITED_STOP_FINALIZATION_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed cleanup"
    fi
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "automatic cleanup mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    FINISH_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unfinished cleanup reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unfinished cleanup receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1; FINISH_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "protected cleanup retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "cleanup retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "cleanup retry overwrote intent"
    grep -Fqx native-common-stop-cleanup-resumed=qualified "$ROOT/receipt" || fail "missing cleanup resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal cleanup receipt"
    printf 'S12_ORIGINAL_STOP_CLEANUP_REPLAY_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_CLEANUP=0; PENDING_FORCE=1
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "ordinary Stop adopted pending force"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)' "$LOG" || fail "ordinary Stop signalled"
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    if shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt"; then
        fail "unverified force reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unverified force receipt"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "unverified force cleaned firewall"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt" || fail "dead force retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)$' "$LOG" || fail "dead force retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "dead force retry replaced checkpoint"
    grep -Fqx 'guard:common-bound-auto-stop-force-complete' "$LOG" || fail "dead force did not convert intent"
    grep -Fqx 'guard:common-bound-auto-stop-cleanup-resume' "$LOG" || fail "dead force did not resume cleanup"
    grep -Fqx native-common-stop-force=recovered "$ROOT/receipt" || fail "missing dead force receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal force receipt"
    printf 'S12_ORIGINAL_FORCE_RECOVERY_ROUTE=PASS\n'
)
rm -f "$ACTIVE_DIR/auto-detect-generation.json"

echo 'PASS: common native stop validates active release and owned kernel lifecycle'
# Join-only first ACTIVATED Stop, never a public committed Stop.
sed -n '/^shared_apply_first_running_base_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/first-running-base-stop.sh"
sed -n '/^orchestrator_stop_processes()$/,/^}$/p' "$(dirname "$RUNTIME")/orchestrator.sh" >> "$ROOT/first-running-base-stop.sh"
[ -s "$ROOT/first-running-base-stop.sh" ] || fail "first running base private Stop missing"
sh -n "$ROOT/first-running-base-stop.sh" || fail "first running base Stop syntax"
(
    . "$ROOT/first-running-base-stop.sh"
    ROOT="$ROOT/first-running-base"
    mkdir -p "$ROOT"
    ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    BASE=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    BACKEND_DIR="$ROOT"
    PYTHON_RUNTIME="$ROOT/python-stub"
    CHILD_PIDFILE="$ROOT/child.pid"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
    SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
    LOG="$ROOT/log"
    cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
printf 'guard:%s\n' "$2" >> "$LOG"
[ "${GUARD_FAIL:-0}" = 0 ] || exit 69
case "$2" in
 guard-first-running-base-shell)
   if [ "${SECOND_GUARD_FAIL:-0}" = 1 ]; then
      [ -e "$LOG.guardcall" ] && exit 69
      : > "$LOG.guardcall"
   fi
   printf '%s\n' "${OWNER_WIRE:-first-running-base-shell=qualified:321:654}" ;;
 guard-first-running-base-stopped) printf '%s\n' "${AFTER_WIRE:-first-running-base-stopped=qualified}" ;;
 *) exit 69 ;;
esac
PY
    chmod +x "$PYTHON_RUNTIME"
    export LOG GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL
    common_pidfile_read() { cat "$1"; }
    supervisor_pidfile_read() { cat "$1"; }
    supervisor_stop() { printf 'stop:supervisor\n' >> "$LOG"; [ "$STOP_SUP_FAIL" = 0 ]; }
    launcher_stop() { printf 'stop:launcher\n' >> "$LOG"; [ "$STOP_LAUNCH_FAIL" = 0 ]; }
    reset() { printf '321\n' > "$CHILD_PIDFILE"; printf '654\n' > "$SUPERVISOR_MONITOR_PIDFILE"; : > "$LOG"; GUARD_FAIL=0; SECOND_GUARD_FAIL=0; rm -f "$LOG.guardcall"; OWNER_WIRE=first-running-base-shell=qualified:321:654; AFTER_WIRE=first-running-base-stopped=qualified; STOP_SUP_FAIL=0; STOP_LAUNCH_FAIL=0; export GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL; }
    fail() { echo "FAIL: $1" >&2; exit 1; }
    reset
    shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out" || fail positive
    [ "$(cat "$ROOT/out")" = first-running-base-physical=stopped ] || fail receipt
    [ "$(grep -c '^stop:' "$LOG")" = 2 ] || fail positive-stops
    reset; GUARD_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard; fi
    ! grep -q '^stop:' "$LOG" || fail guard-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:322:654; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-child; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-child-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:321:655; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-monitor; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-monitor-stop
    reset; SECOND_GUARD_FAIL=1; export SECOND_GUARD_FAIL
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard-window; fi
    ! grep -q '^stop:' "$LOG" || fail guard-window-signalled
    reset; STOP_SUP_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail supervisor; fi
    ! grep -q 'stop:launcher' "$LOG" || fail supervisor-launcher
    reset; STOP_LAUNCH_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail launcher; fi
    ! grep -q '^guard:guard-first-running-base-stopped' "$LOG" || fail launcher-after
    reset; AFTER_WIRE=first-running-base-stopped=unverified; export AFTER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail post; fi
    [ ! -s "$ROOT/out" ] || fail post-receipt
    reset
    if shared_apply_first_running_base_stop_service "$ID" "${BASE}x" > "$ROOT/out"; then fail args; fi
    ! grep -q '^guard:' "$LOG" || fail malformed-guard
    printf 'PASS: first running base shell stop cases (including guard race)\n'
)
 "$LOG" || fail "inert Voice Boot used Auto fallback"
        if [ "$expected" = 0 ]; then
            grep -Fqx "native-common-boot=$ID" "$ROOT/receipt" || fail "inert Boot receipt"
        else
            [ ! -s "$ROOT/receipt" ] || fail "inert Boot false receipt"
        fi
    done
    printf 'S13_BOUND_INERT_START_DISPATCH=PASS\n'
)

# Only a qualified bound original Auto continuation can receive a typed
# engine timeout; an ordinary refusal must not start the post-timeout gate.
(
    printf '{}\n' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; return 0; }
    stop_python_mock() {
        [ "$2" = --pre-retire ] || return 69
        printf '%s\n' auto-detect-retire=original-learning-running-attested
    }
    PYTHON_RUNTIME=stop_python_mock
    BACKEND_DIR="$ROOT"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-apply) return 69 ;;
            common-bound-auto-stop) [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1 ] ;;
            common-bound-auto-stop-force-live)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:1:0 ] || return 69
                printf '%s\n' native-common-stop-force=live ;;
            common-bound-auto-stop-force-dead)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=dead ;;
            common-bound-auto-stop-force-execute)
                [ "${FORCE_RESULT:-refuse}" = killed ] || return 69
                ENGINE_RUNNING=0
                printf '%s\n' native-common-stop-force=killed ;;
            common-bound-auto-stop-force-complete)
                [ "${PENDING_FORCE:-0}:$ENGINE_RUNNING:$MONITOR_RUNNING" = 1:0:0 ] || return 69
                printf '%s\n' native-common-stop-force=recovered ;;
            common-bound-auto-stop-cleanup-begin)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=begin ;;
            common-bound-auto-stop-cleanup-inspect)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${PENDING_CLEANUP:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=inspect ;;
            common-bound-auto-stop-cleanup-resume)
                firewall_shared_runtime install "$ACTIVE_DIR" - &&
                    firewall_shared_runtime commit "$ACTIVE_DIR" - || return 69
                printf '%s\n' native-common-stop-cleanup=resume ;;
            common-bound-auto-stop-cleanup-finish)
                [ "${FINISH_OK:-1}" = 1 ] || return 69
                printf '%s\n' native-common-stop-cleanup=finish ;;
            common-bound-auto-stop-finalization)
                [ "${PENDING_CLEANUP:-0}:${PENDING_FORCE:-0}" = 0:0 ] || return 69
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                    [ "${FINALIZATION_OK:-0}" = 1 ] && [ "$KERNEL_OK" = 1 ] || return 69
                FINALIZATION_CALLS=$((${FINALIZATION_CALLS:-0} + 1))
                printf '%s\n' native-common-stop-finalization=qualified ;;
            common-bound-auto-stop-continuation)
                [ "$ENGINE_RUNNING:${PENDING_FORCE:-0}" = 1:0 ] &&
                    [ "${CONTINUATION_OK:-1}" = 1 ] || return 69
                [ "$STOP_LAUNCH_ATTEMPTED" = 0 ] || [ "$AFTER_GUARD_OK" = 1 ] || return 69
                printf '%s\n' native-common-stop-continuation=qualified ;;
            *) return 69 ;;
        esac
    }
    launcher_stop() {
        echo launcher-stop >> "$LOG"
        [ "$#" -eq 3 ] && [ "$3" = classify-timeout ] || fail "untyped bound Stop"
        STOP_LAUNCH_ATTEMPTED=1
        [ "$STOP_LAUNCH_RC" != 0 ] || ENGINE_RUNNING=0
        return "$STOP_LAUNCH_RC"
    }
    prefix="owner:inspect guard:common-apply guard:common-bound-inert-stop guard:common-bound-auto-stop seal:verify tree-verify ipfw:verify:-:$ACTIVE_DIR owner:inspect supervisor-stop guard:common-bound-auto-stop-continuation launcher-stop "
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation error:native common Stop: qualified engine TERM timeout '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=0; STOP_LAUNCH_RC=2
    check 70 "$prefix"'guard:common-bound-auto-stop-continuation '
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "raced timeout falsely terminal"
    reset; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=1
    check 70 "$prefix"
    [ ! -s "$ROOT/receipt" ] && [ "$ENGINE_RUNNING" = 1 ] || fail "ordinary refusal falsely terminal"
    printf 'S12_BOUND_AUTO_TERM_TIMEOUT_ROUTE=PASS\n'
    shared_apply_retire_stopped_original_service() { echo retire >> "$LOG"; }
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed partial Stop"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "automatic partial Stop signalled"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unverified partial owner resumed"
    fi
    ! grep -q '^launcher-stop$' "$LOG" || fail "unverified partial Stop signalled"
    [ ! -s "$ROOT/receipt" ] || fail "unverified partial Stop receipt"
    reset; MONITOR_RUNNING=0; STOP_LAUNCH_ATTEMPTED=0; AFTER_GUARD_OK=1; STOP_LAUNCH_RC=0
    CONTINUATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "original partial retry"
    grep -Fqx native-common-stop-resumed=qualified "$ROOT/receipt" || fail "missing resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal Stop receipt"
    [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] || fail "resume left process"
    [ "$(grep -c '^guard:common-bound-auto-stop-continuation$' "$LOG")" = 2 ] || fail "resume not reattested"
    grep -Fqx retire "$LOG" || fail "resume skipped original retirement"
    printf 'S12_ORIGINAL_PARTIAL_GRACEFUL_RESUME_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller finalized exited Stop"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "automatic finalization mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1; KERNEL_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "foreign/missing kernel accepted"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|ipfw:install)' "$LOG" || fail "unknown owner mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; FINALIZATION_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "exited Stop retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "exited Stop sent signals"
    [ "$(grep -c '^guard:common-bound-auto-stop-finalization$' "$LOG")" = 2 ] || fail "exited owner not reattested"
    grep -Fqx "ipfw:install:$ACTIVE_DIR:-" "$LOG" || fail "exited Stop skipped original IPFW"
    grep -Fqx retire "$LOG" || fail "exited Stop skipped original retirement"
    grep -Fqx native-common-stop-finalization=qualified "$ROOT/receipt" || fail "exited Stop receipt missing"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "exited Stop terminal missing"
    printf 'S12_ORIGINAL_EXITED_STOP_FINALIZATION_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    if shared_apply_stop_service "committed $ID voice" > "$ROOT/receipt"; then
        fail "automatic caller resumed cleanup"
    fi
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "automatic cleanup mutated"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1
    FINISH_OK=0
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "unfinished cleanup reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unfinished cleanup receipt"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_CLEANUP=1; FINISH_OK=1
    shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt" || fail "protected cleanup retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "cleanup retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "cleanup retry overwrote intent"
    grep -Fqx native-common-stop-cleanup-resumed=qualified "$ROOT/receipt" || fail "missing cleanup resume receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal cleanup receipt"
    printf 'S12_ORIGINAL_STOP_CLEANUP_REPLAY_ROUTE=PASS\n'
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_CLEANUP=0; PENDING_FORCE=1
    if shared_apply_stop_service "committed $ID voice" operator-stop > "$ROOT/receipt"; then
        fail "ordinary Stop adopted pending force"
    fi
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)' "$LOG" || fail "ordinary Stop signalled"
    reset; ENGINE_RUNNING=1; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    if shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt"; then
        fail "unverified force reported success"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "unverified force receipt"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-resume$' "$LOG" || fail "unverified force cleaned firewall"
    reset; ENGINE_RUNNING=0; MONITOR_RUNNING=0; PENDING_FORCE=1; FORCE_RESULT=refuse
    shared_apply_stop_service "committed $ID voice" operator-force > "$ROOT/receipt" || fail "dead force retry"
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-auto-stop-force-execute)$' "$LOG" || fail "dead force retry signalled"
    ! grep -q '^guard:common-bound-auto-stop-cleanup-begin$' "$LOG" || fail "dead force retry replaced checkpoint"
    grep -Fqx 'guard:common-bound-auto-stop-force-complete' "$LOG" || fail "dead force did not convert intent"
    grep -Fqx 'guard:common-bound-auto-stop-cleanup-resume' "$LOG" || fail "dead force did not resume cleanup"
    grep -Fqx native-common-stop-force=recovered "$ROOT/receipt" || fail "missing dead force receipt"
    grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "missing terminal force receipt"
    printf 'S12_ORIGINAL_FORCE_RECOVERY_ROUTE=PASS\n'
)
rm -f "$ACTIVE_DIR/auto-detect-generation.json"

echo 'PASS: common native stop validates active release and owned kernel lifecycle'
# Join-only first ACTIVATED Stop, never a public committed Stop.
sed -n '/^shared_apply_first_running_base_stop_service()$/,/^}$/p' "$SOURCE" > "$ROOT/first-running-base-stop.sh"
sed -n '/^orchestrator_stop_processes()$/,/^}$/p' "$(dirname "$RUNTIME")/orchestrator.sh" >> "$ROOT/first-running-base-stop.sh"
[ -s "$ROOT/first-running-base-stop.sh" ] || fail "first running base private Stop missing"
sh -n "$ROOT/first-running-base-stop.sh" || fail "first running base Stop syntax"
(
    . "$ROOT/first-running-base-stop.sh"
    ROOT="$ROOT/first-running-base"
    mkdir -p "$ROOT"
    ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    BASE=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    BACKEND_DIR="$ROOT"
    PYTHON_RUNTIME="$ROOT/python-stub"
    CHILD_PIDFILE="$ROOT/child.pid"
    SUPERVISOR_MONITOR_PIDFILE="$ROOT/monitor.pid"
    SUPERVISOR_DAEMON_PIDFILE="$ROOT/daemon.pid"
    LOG="$ROOT/log"
    cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
printf 'guard:%s\n' "$2" >> "$LOG"
[ "${GUARD_FAIL:-0}" = 0 ] || exit 69
case "$2" in
 guard-first-running-base-shell)
   if [ "${SECOND_GUARD_FAIL:-0}" = 1 ]; then
      [ -e "$LOG.guardcall" ] && exit 69
      : > "$LOG.guardcall"
   fi
   printf '%s\n' "${OWNER_WIRE:-first-running-base-shell=qualified:321:654}" ;;
 guard-first-running-base-stopped) printf '%s\n' "${AFTER_WIRE:-first-running-base-stopped=qualified}" ;;
 *) exit 69 ;;
esac
PY
    chmod +x "$PYTHON_RUNTIME"
    export LOG GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL
    common_pidfile_read() { cat "$1"; }
    supervisor_pidfile_read() { cat "$1"; }
    supervisor_stop() { printf 'stop:supervisor\n' >> "$LOG"; [ "$STOP_SUP_FAIL" = 0 ]; }
    launcher_stop() { printf 'stop:launcher\n' >> "$LOG"; [ "$STOP_LAUNCH_FAIL" = 0 ]; }
    reset() { printf '321\n' > "$CHILD_PIDFILE"; printf '654\n' > "$SUPERVISOR_MONITOR_PIDFILE"; : > "$LOG"; GUARD_FAIL=0; SECOND_GUARD_FAIL=0; rm -f "$LOG.guardcall"; OWNER_WIRE=first-running-base-shell=qualified:321:654; AFTER_WIRE=first-running-base-stopped=qualified; STOP_SUP_FAIL=0; STOP_LAUNCH_FAIL=0; export GUARD_FAIL OWNER_WIRE AFTER_WIRE SECOND_GUARD_FAIL; }
    fail() { echo "FAIL: $1" >&2; exit 1; }
    reset
    shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out" || fail positive
    [ "$(cat "$ROOT/out")" = first-running-base-physical=stopped ] || fail receipt
    [ "$(grep -c '^stop:' "$LOG")" = 2 ] || fail positive-stops
    reset; GUARD_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard; fi
    ! grep -q '^stop:' "$LOG" || fail guard-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:322:654; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-child; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-child-stop
    reset; OWNER_WIRE=first-running-base-shell=qualified:321:655; export OWNER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail replaced-monitor; fi
    ! grep -q '^stop:' "$LOG" || fail replaced-monitor-stop
    reset; SECOND_GUARD_FAIL=1; export SECOND_GUARD_FAIL
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail guard-window; fi
    ! grep -q '^stop:' "$LOG" || fail guard-window-signalled
    reset; STOP_SUP_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail supervisor; fi
    ! grep -q 'stop:launcher' "$LOG" || fail supervisor-launcher
    reset; STOP_LAUNCH_FAIL=1
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail launcher; fi
    ! grep -q '^guard:guard-first-running-base-stopped' "$LOG" || fail launcher-after
    reset; AFTER_WIRE=first-running-base-stopped=unverified; export AFTER_WIRE
    if shared_apply_first_running_base_stop_service "$ID" "$BASE" > "$ROOT/out"; then fail post; fi
    [ ! -s "$ROOT/out" ] || fail post-receipt
    reset
    if shared_apply_first_running_base_stop_service "$ID" "${BASE}x" > "$ROOT/out"; then fail args; fi
    ! grep -q '^guard:' "$LOG" || fail malformed-guard
    printf 'PASS: first running base shell stop cases (including guard race)\n'
)
