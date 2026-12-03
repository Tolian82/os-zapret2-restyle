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

# Bound All/List callback uses ONLY the old monitor Stop; no engine TERM.
(
    shared_apply_inspect_service() {
        echo owner:inspect >> "$LOG"
        printf 'committed %s strategies\n' "$ID"
    }
    shared_apply_callback_monitor_service() {
        [ "$1:$2" = 542:777 ] && [ "$FAULT" != stale ]
    }
    kill() { [ "$1:$2" = "-0:542" ] && [ "$FAULT" = reused ]; }
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-bound-inert-exit)
                [ "$2:$3:$4:$5" = "$ID:strategies:542:777" ] &&
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING:$KERNEL_OK:$TREE_OK" = 0:1:1:1 ] &&
                [ "$FAULT" != preflight ] || return 69
                printf '%s\n' bound-inert-exit=qualified ;;
            common-bound-inert-exited)
                [ "$2:$3:$4:$5" = "$ID:strategies:542:777" ] &&
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING" = 0:0 ] &&
                [ "$FAULT" != exited ] || return 69
                printf '%s\n' bound-inert-exit=exited ;;
            common-bound-inert-stop)
                [ "$ENGINE_RUNNING:$MONITOR_RUNNING:$KERNEL_OK" = 0:0:1 ] || return 69
                printf '%s\n' bound-inert-stop=stopped ;;
            *) return 69 ;;
        esac
    }
    for FAULT in ok missing stale live preflight reused exited post-kernel; do
        reset
        ENGINE_RUNNING=0
        [ "$FAULT" != live ] || ENGINE_RUNNING=1
        [ "$FAULT" != post-kernel ] || POST_KERNEL_DRIFT=1
        rm -f "$CHILD_PIDFILE"
        [ "$FAULT" = missing ] || printf '542\n' > "$CHILD_PIDFILE"
        set +e
        shared_apply_stop_service "committed $ID strategies" 542 777 > "$ROOT/receipt"
        code=$?
        set -e
        ! grep -Eq '^(launcher-stop|unexpected-config-call|guard:common-bound-auto-stop)' "$LOG" ||
            fail "bound callback entered unrelated actuator ($FAULT)"
        case "$FAULT" in
            ok|missing)
                [ "$code" = 0 ] || fail "bound callback refused ($FAULT): $code"
                [ ! -e "$CHILD_PIDFILE" ] || fail "bound callback left stale child file"
                grep -Fqx "native-common-stopped=$ID" "$ROOT/receipt" || fail "callback receipt"
                [ "$(grep -c '^guard:common-bound-inert-exit$' "$LOG")" = 2 ] || fail "callback proof not repeated"
                [ "$(grep -c '^ipfw:commit:' "$LOG")" = 1 ] || fail "callback kernel commit count" ;;
            stale|live|preflight)
                [ "$code" = 69 ] && [ "$MONITOR_RUNNING" = 1 ] || fail "unsafe callback ($FAULT)"
                ! grep -Eq '^(supervisor-stop|ipfw:install:|ipfw:commit:)' "$LOG" || fail "callback mutated ($FAULT)" ;;
            reused|exited)
                [ "$code" = 70 ] || fail "callback failed to fence ($FAULT)"
                ! grep -Eq '^ipfw:(install|commit):' "$LOG" || fail "callback touched kernel ($FAULT)" ;;
            post-kernel)
                [ "$code" = 70 ] || fail "callback reported unproved terminal state" ;;
        esac
        case "$FAULT" in ok|missing) ;; *) [ ! -s "$ROOT/receipt" ] || fail "false callback success";; esac
    done
    rm -f "$CHILD_PIDFILE"
    printf 'S13_BOUND_INERT_RUNTIME_EXIT_DISPATCH=PASS\n'
)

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
    ! grep -Eq '^(launcher-stop|supervisor-stop|guard:common-bound-inert-stop)$' "$LOG" ||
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
                   [ "$(grep -c '^guard:common-bound-start$' "$LOG")" -gt 1 ]; then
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
        [ "$(grep -c '^activate$' "$LOG" || :)" = "$activations" ] || fail "inert Boot duplicate/missing activation"
        [ "$(grep -c '^commit$' "$LOG" || :)" = "$commits" ] || fail "inert Boot commit mismatch"
        ! grep -q '^forbidden-auto$' "$LOG" || fail "inert Voice Boot used Auto fallback"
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

# Exact pending RUNNING Apply uses the same original physical Stop, but
# only the private scope may proceed to the retired PREPARED handoff.
(
    NEW=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    printf '%s\n' '{}' > "$ACTIVE_DIR/auto-detect-generation.json"
    apply_runtime_observer_preflight() { _apply_native_schema=3; }
    shared_apply_inspect_service() { fail "pending scope attempted terminal owner projection"; }
    preflight_shared_apply_journal() {
        printf 'guard:%s\n' "$1" >> "$LOG"
        [ "$#" -eq 3 ] && [ "$2" = "$NEW" ] && [ "$3" = "$ID" ] || return 69
        [ "$1" != "$REFUSE_STEP" ] || return 69
        case "$1" in
            common-pending-auto-stop-classify) printf 'pending-auto-stop=%s\n' "$PHASE" ;;
            common-pending-auto-stop-warm) printf '%s\n' pending-auto-stop=warm ;;
            common-pending-auto-stop-continuation) printf '%s\n' pending-auto-stop=continuation ;;
            common-pending-auto-stop-finalization) printf '%s\n' pending-auto-stop=finalization ;;
            common-pending-auto-stop-cleanup-begin) printf '%s\n' pending-auto-stop=cleanup-begin ;;
            common-pending-auto-stop-retire) printf '%s\n' pending-auto-stop=retired ;;
            common-pending-auto-stop-handoff) printf '%s\n' pending-auto-stop=prepared ;;
            *) return 69 ;;
        esac
    }
    sed -n '/^shared_apply_running_auto_retire_service()$/,/^}$/p' "$SOURCE" > "$ROOT/pending-retire.sh"
    . "$ROOT/pending-retire.sh"
    for PHASE in warm continuation finalization cleanup; do
        reset; REFUSE_STEP=
        case "$PHASE" in
            continuation) MONITOR_RUNNING=0 ;;
            finalization|cleanup) ENGINE_RUNNING=0; MONITOR_RUNNING=0 ;;
        esac
        shared_apply_running_auto_retire_service "$NEW" "$ID" > "$ROOT/receipt" || fail "pending $PHASE"
        [ "$(cat "$ROOT/receipt")" = "running-auto-prepared=$NEW" ] || fail "pending handoff receipt"
        case "$PHASE" in
            warm|continuation) grep -Fqx launcher-stop "$LOG" || fail "pending $PHASE missed TERM" ;;
            *) ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "pending $PHASE repeated signal" ;;
        esac
        if [ "$PHASE" = cleanup ]; then
            ! grep -Fqx guard:common-pending-auto-stop-cleanup-begin "$LOG" || fail "pending cleanup repeated intent"
        else
            grep -Fqx guard:common-pending-auto-stop-cleanup-begin "$LOG" || fail "pending cleanup missing intent"
        fi
        ! grep -Eq '^ipfw:(install|commit):' "$LOG" || fail "pending used generic kernel actuator"
        grep -Fqx guard:common-pending-auto-stop-handoff "$LOG" || fail "missing durable handoff"
    done
    for REFUSE_STEP in common-pending-auto-stop-classify common-pending-auto-stop-warm \
                       common-pending-auto-stop-continuation common-pending-auto-stop-cleanup-begin \
                       common-pending-auto-stop-retire common-pending-auto-stop-handoff; do
        reset; PHASE=warm
        if shared_apply_running_auto_retire_service "$NEW" "$ID" > "$ROOT/receipt"; then
            fail "pending accepted $REFUSE_STEP refusal"
        fi
        [ ! -s "$ROOT/receipt" ] || fail "pending fabricated receipt"
        case "$REFUSE_STEP" in
            common-pending-auto-stop-classify|common-pending-auto-stop-warm)
                ! grep -Eq '^(launcher-stop|supervisor-stop)$' "$LOG" || fail "pending signal without warm proof" ;;
            common-pending-auto-stop-continuation)
                ! grep -Fqx launcher-stop "$LOG" || fail "pending child TERM without continuation proof" ;;
        esac
    done
    printf 'S13_PENDING_AUTO_ORIGINAL_STOP_HANDOFF=PASS\n'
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

# Original recovery shell bridge. Actual function body, mocked native
# evidence; record and bind must happen in order, and launch at most once.
(
    sed -n '/^shared_apply_running_auto_resume_service()$/,/^}$/p' "$SOURCE" > "$ROOT/running-auto-resume.sh"
    sh -n "$ROOT/running-auto-resume.sh" || fail "running Auto recovery syntax"
    . "$ROOT/running-auto-resume.sh"
    FAILED=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    PRIOR=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    FRESH=cccccccccccccccccccccccccccccccc
    STATE="$ROOT/recovery-state"
    LOG="$ROOT/recovery-events"
    COLD=0
    shared_apply_ipfw_kernel_absent_service() { [ "$COLD" = 1 ]; }
    prepare_firewall_prerequisites() {
        echo prepare-cold >> "$LOG"
        [ "$FAULT" != cold-prepare ] || return 70
        COLD=0
    }
    shared_apply_inspect_service() {
        if [ "$#" -eq 1 ] && [ "$1" = --running-auto-recovery ]; then
            cat "$STATE"
        else
            case "$(cat "$STATE")" in
                "committed $FRESH strategies"|"committed $PRIOR strategies") cat "$STATE" ;;
                *) return 69 ;;
            esac
        fi
    }
    shared_apply_running_auto_retire_service() {
        echo retire >> "$LOG"
        [ "$1:$2" = "$FAILED:$PRIOR" ] && [ "$FAULT" != retire ] || return 69
        printf 'running-auto-prepared %s strategies\n' "$FAILED" > "$STATE"
        printf 'running-auto-prepared=%s\n' "$FAILED"
    }
    preflight_shared_apply_journal() {
        echo "$1" >> "$LOG"
        case "$1" in
            common-pending-auto-stop-classify)
                [ "$2:$3" = "$FAILED:$PRIOR" ] && [ "$FAULT" != classify ] || return 69
                printf 'pending-auto-stop=%s\n' "$STOP_PHASE" ;;
            common-running-auto-recovery-cancel)
                [ "$2" = "$FAILED" ] && [ "$STOP_PHASE" = warm ] && [ "$FAULT" != cancel ] || return 69
                printf 'committed %s strategies\n' "$PRIOR" > "$STATE"
                printf 'running-auto-recovery-cancelled=%s\n' "$PRIOR" ;;
            common-running-auto-recovery-abort)
                [ "$2" = "$FAILED" ] && [ "$FAULT" != abort ] || return 69
                printf 'running-auto-restore-required %s strategies\n' "$FAILED" > "$STATE"
                echo running-auto-recovery-abort=restore-required ;;
            common-running-auto-recovery-cold-preflight)
                [ "$2" = "$FRESH" ] && [ "$COLD" = 1 ] &&
                    [ "$(cat "$STATE")" = "running-auto-recovery-unbound-prepared $FRESH strategies" ] &&
                    [ "$FAULT" != cold-preflight ] || return 69
                echo running-auto-recovery-cold=qualified ;;
            common-running-auto-recovery-rearm)
                [ "$2" = "$FRESH" ] && [ "$FAULT" != rearm ] &&
                    [ "$(cat "$STATE")" = "running-auto-recovery-restored $FRESH strategies" ] || return 69
                printf 'running-auto-recovery-bound-prepared %s strategies\n' "$FRESH" > "$STATE"
                echo running-auto-recovery-rearm=prepared ;;
            common-running-auto-recovery-record)
                [ "$2:$3" = "$FAILED:$FRESH" ] && [ "$FAULT" != record ] || return 69
                printf 'unbound %s strategies\n' "$FRESH" > "$STATE"
                echo running-auto-recovery-record=prepared ;;
            common-bound-start)
                case "$2:$3" in "$FRESH:strategies"|"$PRIOR:strategies") ;; *) return 69 ;; esac
                [ "$FAULT" != running ] || return 69
                echo bound-start=running ;;
            *) return 69 ;;
        esac
    }
    wan_first_service() { [ "$1" = require ] && [ "$FAULT" != wan ]; }
    shared_apply_running_auto_recovery_build_service() {
        echo build >> "$LOG"
        [ "$1" = "$FAILED" ] && [ "$FAULT" != build ] || return 69
        _running_recovery_id="$FRESH"
        _shared_prepare_receipt="prepared-id=$FRESH"
        _recovery_source_in_current_shell=1
        [ "$FAULT" != build-receipt ] || _shared_prepare_receipt=invalid
        printf 'running-auto-recovery-sealed=%s\n' "$FRESH"
    }
    shared_apply_original_source_gate() {
        echo bind >> "$LOG"
        [ "$1:$2" = "$FRESH:--saved-start-bind" ] &&
            [ "${_recovery_source_in_current_shell:-0}" = 1 ] &&
            [ "$(cat "$STATE")" = "unbound $FRESH strategies" ] &&
            [ "$FAULT" != bind ] || return 69
        printf 'running-auto-recovery-bound-prepared %s strategies\n' "$FRESH" > "$STATE"
    }
    shared_apply_running_auto_resume_bind_service() {
        echo resume-bind >> "$LOG"
        [ "$1" = "$FRESH" ] &&
            [ "$(cat "$STATE")" = "running-auto-recovery-unbound-prepared $FRESH strategies" ] &&
            [ "$FAULT" != resume-bind ] && [ "$COLD" = 0 ] || return 69
        printf 'running-auto-recovery-bound-prepared %s strategies\n' "$FRESH" > "$STATE"
    }
    shared_apply_saved_start_join_service() {
        echo launch >> "$LOG"
        [ "$1" = "$FRESH" ] &&
            [ "$(cat "$STATE")" = "running-auto-recovery-bound-prepared $FRESH strategies" ] &&
            [ "$FAULT" != launch ] || return 70
        if [ "$FAULT" = reply ]; then
            echo malformed
            return 0
        fi
        printf 'committed %s strategies\n' "$FRESH" > "$STATE"
        printf '%s\n' '{"result":"saved-start-committed","id":"'"$FRESH"'","lifecycle_result":{"schema":1,"action":"start","operation_id":"'"$FRESH"'","code":"TERMINAL_RUNNING_CONFIRMED","stage":"before-after-state","exit_status":0,"runtime_before":"STOPPED","runtime_after":"RUNNING","active_generation":"'"$FRESH"'","verification":"verified","stderr_excerpt":null,"log_ref":null}}'
    }
    shared_apply_native_config() {
        echo reconcile >> "$LOG"
        [ "$1:$2:$3" = "saved-start-locked-reconcile:$FRESH:strategies" ] &&
            [ "$FAULT" != reconcile ] || return 70
        printf 'committed %s strategies\n' "$FRESH" > "$STATE"
        [ "$FAULT" != reply ] || { echo malformed; return 0; }
        printf '%s\n' '{"result":"committed","id":"'"$FRESH"'"}'
    }
    shared_apply_status_observe_service() { [ "$FAULT" != status ] && echo ready; }
    for PHASE in activating activated epoch-finalizing; do
        SELECTED="running-auto-recovery-$PHASE $FRESH strategies"
        for FAULT in none reconcile reply running status; do
            : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
            if shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt"; then
                [ "$FAULT" = none ] || fail "late recovery accepted $FAULT"
                [ "$(cat "$ROOT/receipt")" = "native-common-boot=$FRESH" ] || fail "late recovery receipt"
            else
                [ "$FAULT" != none ] || fail "late recovery refused $PHASE"
                [ ! -s "$ROOT/receipt" ] || fail "late recovery false receipt"
            fi
            [ "$(grep -c '^reconcile$' "$LOG")" = 1 ] || fail "late recovery duplicate reconciliation"
            ! grep -Eq '^(launch|retire|build|bind|resume-bind|common-running-auto-recovery-record)$' "$LOG" || fail "late recovery replayed launch"
        done
    done
    SELECTED="running-auto-recovery-restored $FRESH strategies"
    FAULT=none; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    if shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt"; then
        fail "restored retry accepted without new Start"
    fi
    [ ! -s "$LOG" ] && [ ! -s "$ROOT/receipt" ] || fail "restored retry changed state"
    for FAULT in none wan rearm launch reply running status; do
        : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
        if shared_apply_running_auto_resume_service "$SELECTED" start > "$ROOT/receipt"; then
            [ "$FAULT" = none ] || fail "restored retry accepted $FAULT"
            [ "$(cat "$ROOT/receipt")" = "native-common-boot=$FRESH" ] || fail "restored retry receipt"
        else
            [ "$FAULT" != none ] || fail "restored retry refused"
            [ ! -s "$ROOT/receipt" ] || fail "restored retry false receipt"
        fi
        case "$FAULT" in
            wan|rearm) ! grep -q '^launch$' "$LOG" || fail "restored retry launched without proof" ;;
            *) [ "$(grep -c '^launch$' "$LOG")" = 1 ] || fail "restored retry duplicate launch" ;;
        esac
        ! grep -Eq '^(build|bind|retire|resume-bind|common-running-auto-recovery-record)$' "$LOG" || fail "restored retry rebuilt"
    done
    STOP_PHASE=cleanup
    for PHASE in retiring prepared restore-required recovery-unbound-prepared recovery-bound-prepared; do
        case "$PHASE" in
            retiring) SELECTED="running-auto-retiring $FAILED strategies $PRIOR" ;;
            recovery-unbound-prepared|recovery-bound-prepared) SELECTED="running-auto-$PHASE $FRESH strategies" ;;
            *) SELECTED="running-auto-$PHASE $FAILED strategies" ;;
        esac
        FAULT=none; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
        shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt" || fail "recovery $PHASE"
        [ "$(cat "$ROOT/receipt")" = "native-common-boot=$FRESH" ] || fail "recovery terminal receipt"
        [ "$(grep -c '^launch$' "$LOG")" = 1 ] || fail "recovery duplicate launch"
        if [ "$PHASE" = recovery-bound-prepared ] || [ "$PHASE" = recovery-unbound-prepared ]; then
            ! grep -Eq '^(build|bind|retire|common-running-auto-recovery-record)$' "$LOG" || fail "transferred recovery rebuilt"
        fi
        if [ "$PHASE" = recovery-unbound-prepared ]; then
            [ "$(grep -c '^resume-bind$' "$LOG")" = 1 ] || fail "resume did not bind same transfer"
        fi
        if [ "$PHASE" = restore-required ]; then
            ! grep -q '^common-running-auto-recovery-abort$' "$LOG" || fail "restored obligation aborted twice"
        fi
    done
    SELECTED="running-auto-retiring $FAILED strategies $PRIOR"
    for FAULT in classify retire abort wan build build-receipt record bind launch reply running status; do
        : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
        _recovery_source_in_current_shell=0
        if shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt"; then
            fail "recovery accepted fault $FAULT"
        fi
        [ ! -s "$ROOT/receipt" ] || fail "recovery fabricated success $FAULT"
        case "$FAULT" in
            launch|reply|running|status)
                [ "$(grep -c '^launch$' "$LOG")" = 1 ] || fail "recovery replay $FAULT" ;;
            *) ! grep -q '^launch$' "$LOG" || fail "recovery launched without proof $FAULT" ;;
        esac
    done
    # The original owner is still RUNNING: cancel rather than restart.
    STOP_PHASE=warm
    FAULT=none; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt" || fail "warm recovery"
    [ "$(cat "$ROOT/receipt")" = "native-common-boot=$PRIOR" ] || fail "warm recovery owner changed"
    ! grep -Eq '^(retire|build|bind|launch|common-running-auto-recovery-abort|common-running-auto-recovery-record)$' "$LOG" || fail "warm recovery mutated runtime"
    FAULT=cancel; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    if shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt"; then fail "warm cancel refusal"; fi
    [ ! -s "$ROOT/receipt" ] || fail "warm cancel fabricated receipt"
    ! grep -Eq '^(retire|build|bind|launch)$' "$LOG" || fail "warm refusal fell through"
    FAULT=none; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    if shared_apply_running_auto_resume_service "running-auto-prepared $FAILED strategies" > "$ROOT/receipt"; then
        fail "recovery stale selection accepted"
    fi
    [ ! -s "$LOG" ] || fail "stale recovery performed action"
    SELECTED="running-auto-recovery-unbound-prepared $FRESH strategies"
    FAULT=resume-bind; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    if shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt"; then
        fail "resume bind refusal accepted"
    fi
    [ ! -s "$ROOT/receipt" ] || fail "resume bind fabricated success"
    ! grep -Eq '^(build|bind|retire|launch|common-running-auto-recovery-record)$' "$LOG" || fail "resume refusal fell through"
    # Exact cold transferred Start only. No firewall preparation before
    # the complete read-only admission, and no bind/launch after refusal.
    SELECTED="running-auto-recovery-unbound-prepared $FRESH strategies"
    for FAULT in none wan cold-preflight cold-prepare resume-bind; do
        COLD=1; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
        if shared_apply_running_auto_resume_service "$SELECTED" start > "$ROOT/receipt"; then
            [ "$FAULT" = none ] || fail "cold recovery accepted $FAULT"
            [ "$(cat "$ROOT/receipt")" = "native-common-boot=$FRESH" ] || fail "cold recovery terminal receipt"
            [ "$(cat "$LOG")" = "$(printf '%s\n' common-running-auto-recovery-cold-preflight prepare-cold resume-bind launch common-bound-start)" ] || fail "cold recovery wrong order"
        else
            [ "$FAULT" != none ] && [ ! -s "$ROOT/receipt" ] || fail "cold recovery false success"
            [ "$(cat "$STATE")" = "$SELECTED" ] || fail "cold refusal changed WAL"
            ! grep -q '^launch)

 "$LOG" || fail "cold refusal launched"
            case "$FAULT" in
                wan|cold-preflight)
                    ! grep -Eq '^(prepare-cold|resume-bind))

 "$LOG" || fail "cold proof refusal mutated kernel" ;;
                cold-prepare)
                    ! grep -q '^resume-bind)

 "$LOG" || fail "cold preparation failure bound" ;;
            esac
        fi
    done
    # The same unbound pending record through reconfigure gets no cold
    # preparation authority, and loaded public Start keeps the warm path.
    COLD=1; FAULT=none; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    if shared_apply_running_auto_resume_service "$SELECTED" > "$ROOT/receipt"; then
        fail "cold reconfigure launched"
    fi
    ! grep -Eq '^(common-running-auto-recovery-cold-preflight|prepare-cold|launch))

 "$LOG" || fail "cold reconfigure gained authority"
    [ "$(cat "$STATE")" = "$SELECTED" ] && [ ! -s "$ROOT/receipt" ] || fail "cold reconfigure changed state"
    COLD=0; : > "$LOG"; printf '%s\n' "$SELECTED" > "$STATE"
    shared_apply_running_auto_resume_service "$SELECTED" start > "$ROOT/receipt" || fail "loaded recovery refused"
    [ "$(cat "$LOG")" = "$(printf '%s\n' resume-bind launch common-bound-start)" ] || fail "loaded recovery changed route"
    printf 'S13_RUNNING_AUTO_COLD_GUARD=PASS\n'
    printf 'S13_RUNNING_AUTO_SAVED_RECOVERY_JOIN=PASS\n'
)

# RUNNING changed Auto public route: real shell coordinator, exact native
# evidence doubles. The original source fields must survive both builds.
(
    sed -n '/^shared_apply_running_changed_auto_service()$/,/^}$/p' "$SOURCE" > "$ROOT/changed-running.sh"
    sed -n '/^shared_apply_changed_auto_commit_service()$/,/^}$/p' "$SOURCE" >> "$ROOT/changed-running.sh"
    sh -n "$ROOT/changed-running.sh" || fail "running changed syntax"
    . "$ROOT/changed-running.sh"
    INITIAL=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    OLD=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
    FRESH=cccccccccccccccccccccccccccccccc
    DIGEST=dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd
    STATE="$ROOT/changed-state"
    LOG="$ROOT/changed-events"
    extra_resources_block_pending_start_service() { [ "$FAULT" != resource ]; }
    wan_first_service() { [ "$1" = require ] && [ "$FAULT" != wan ]; }
    shared_apply_prepare_service() {
        echo prepare >> "$LOG"
        [ "$1:$2" = "$INITIAL:bound-running-changed-auto" ] && [ "$FAULT" != build ] || return 69
        _shared_prepare_receipt="prepared-id=$INITIAL"
        _shared_running_changed_owner="$OLD"
    }
    preflight_shared_apply_journal() {
        echo "$1" >> "$LOG"
        case "$1" in
            common-pending-auto-stop-intent)
                [ "$2:$3" = "$INITIAL:$OLD" ] && [ "$FAULT" != intent ] || return 69
                printf 'running-auto-retiring %s strategies %s\n' "$INITIAL" "$OLD" > "$STATE"
                echo pending-auto-stop=intent ;;
            common-running-auto-rebuild-record)
                [ "$2:$3" = "$INITIAL:$FRESH" ] && [ "$FAULT" != record ] || return 69
                printf 'running-auto-prepared %s strategies\n' "$FRESH" > "$STATE"
                echo running-auto-rebuild-record=prepared ;;
            common-bound-start)
                [ "$2:$3" = "$FRESH:strategies" ] && [ "$FAULT" != running ] || return 69
                echo bound-start=running ;;
            *) return 69 ;;
        esac
    }
    shared_apply_running_auto_retire_service() {
        echo retire >> "$LOG"
        [ "$1:$2" = "$INITIAL:$OLD" ] && [ "$FAULT" != retire ] || return 69
        printf 'running-auto-prepared %s strategies\n' "$INITIAL" > "$STATE"
        printf 'running-auto-prepared=%s\n' "$INITIAL"
    }
    shared_apply_running_auto_rebuild_service() {
        echo rebuild >> "$LOG"
        [ "$1:$2" = "$INITIAL:encoded" ] && [ "$FAULT" != rebuild ] || return 69
        _running_rebuild_id="$FRESH"
        _shared_prepare_receipt="prepared-id=$FRESH"
        _test_original_source="$FRESH"
        [ "$FAULT" != rebuild-receipt ] || _shared_prepare_receipt=invalid
    }
    shared_apply_original_source_gate() {
        echo bind >> "$LOG"
        [ "$1:$2:${_test_original_source:-}" = "$FRESH:--changed-auto-bind:$FRESH" ] &&
        [ "$(cat "$STATE")" = "running-auto-prepared $FRESH strategies" ] && [ "$FAULT" != bind ]
    }
    shared_apply_native_config() {
        case "$1:$2:$3" in
            "changed-auto-apply:$FRESH:strategies")
                echo activate >> "$LOG"
                printf 'running-auto-linked-activating %s strategies\n' "$FRESH" > "$STATE"
                [ "$FAULT" != activate ] || return 70
                printf 'committed %s strategies\n' "$FRESH" > "$STATE"
                printf '{"result":"saved","snapshot":"%s","saved":true,"applied":false,"change_count":1}\n' "$DIGEST" ;;
            "saved:$FRESH:strategies")
                [ "$FAULT" != saved ] || return 69
                printf '{"result":"committed","snapshot":"%s","enabled":"1"}\n' "$DIGEST" ;;
            *) return 69 ;;
        esac
    }
    shared_apply_json_field() { cat >/dev/null; [ "$FAULT" != receipt ] && echo "$DIGEST"; }
    shared_apply_inspect_service() { cat "$STATE"; }
    shared_apply_status_observe_service() { [ "$FAULT" != status ] && echo ready; }
    shared_apply_running_auto_resume_service() {
        echo "recover:$1" >> "$LOG"
        [ "$1" = "$(cat "$STATE")" ] || return 69
        echo "native-common-boot=$OLD"
    }
    FAULT=none; : > "$LOG"; printf 'committed %s strategies\n' "$OLD" > "$STATE"
    shared_apply_running_changed_auto_service "$INITIAL" encoded > "$ROOT/receipt" || fail "running changed success"
    [ "$(cat "$ROOT/receipt")" = "$(printf 'apply-decision=RESTART\napplied-id=%s' "$FRESH")" ] || fail "running changed receipt"
    [ "$(tr '\n' ' ' < "$LOG")" = "prepare common-pending-auto-stop-intent retire rebuild common-running-auto-rebuild-record bind activate common-bound-start " ] || fail "running changed ordering"
    for FAULT in resource wan build intent retire rebuild rebuild-receipt record bind activate receipt saved running status; do
        : > "$LOG"; printf 'committed %s strategies\n' "$OLD" > "$STATE"
        _test_original_source=
        if shared_apply_running_changed_auto_service "$INITIAL" encoded > "$ROOT/receipt"; then
            fail "running changed accepted $FAULT"
        fi
        [ ! -s "$ROOT/receipt" ] || fail "running changed false success $FAULT"
        case "$FAULT" in
            activate|receipt|saved|running|status)
                [ "$(grep -c '^activate$' "$LOG")" = 1 ] || fail "running changed duplicate activation" ;;
            *) ! grep -q '^activate$' "$LOG" || fail "running changed launch before proof $FAULT" ;;
        esac
        case "$FAULT" in
            retire|rebuild|rebuild-receipt|record|bind|activate)
                [ "$(grep -c '^recover:' "$LOG")" = 1 ] || fail "running changed missing reconciliation $FAULT" ;;
            *) ! grep -q '^recover:' "$LOG" || fail "running changed unnecessary recovery $FAULT" ;;
        esac
    done
    printf 'S13_RUNNING_AUTO_CHANGED_APPLY_JOIN=PASS\n'
)
