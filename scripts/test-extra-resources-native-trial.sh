#!/bin/sh
# Exercise the ACTUAL installed native Remove trial shell body with bounded
# fake service/kernel primitives. No copy of the compiler, parser or runtime
# algorithm and no real OPNsense files/IPFW are touched.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
SOURCE="$ROOT/src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
TMP=$(mktemp -d "${TMPDIR:-/tmp}/native-remove-trial.XXXXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }
OLD=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
NEW=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
HASH=$(printf '%064d' 0 | tr 0 c)
export OLD NEW HASH
cat > "$TMP/fakepython" <<'SH'
#!/bin/sh
case "$2" in
    remove-trial-context)
        [ "${BAD_CONTEXT:-0}" = 0 ] || exit 69
        printf 'remove-trial-owner %s %s %s\n' "$OLD" "$OLD_PAGE" "$HASH" ;;
    "$NEW")
        [ "$3" = --inert-remove-trial ] || exit 69
        printf '%s\n' joined-bound-trial >> "$LOG"
        case "$BOUND_REPLY" in
            ok) printf 'native-remove-applied=%s\n' "$NEW" ;;
            foreign) printf 'native-remove-applied=%s\n' "$OLD" ;;
            *) exit 70 ;;
        esac ;;
    remove-pin-trial)
        [ "${BAD_PIN:-0}" = 0 ] && [ "$3" = "$NEW" ] || exit 69
        printf 'remove-trial-bound=%s\n' "$NEW" ;;
    *) exit 69 ;;
esac
SH
chmod 700 "$TMP/fakepython"
sed -n '/^extra_resources_native_trial_abort_service()$/,/^}$/p' "$SOURCE" > "$TMP/native.sh"
sed -n '/^extra_resources_native_trial_service()$/,/^}$/p' "$SOURCE" >> "$TMP/native.sh"
PYTHON_RUNTIME="$TMP/fakepython"
cp "$TMP/native.sh" "$TMP/native-test.sh"
sh -n "$TMP/native-test.sh" || fail "actual native trial body syntax"
. "$TMP/native-test.sh"
EXTRA_RESOURCES_SETUP_LOCK_OWNER=1
EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL=1
BACKEND_DIR="$TMP"
ACTIVE_DIR="$TMP/active"
CHILD_PIDFILE="$TMP/child"
SUPERVISOR_MONITOR_PIDFILE="$TMP/monitor"
LOG="$TMP/log"
mkdir -p "$TMP/old/release" "$TMP/new/release" "$ACTIVE_DIR"
shared_apply_workspace() {
    case "$1" in "$OLD") echo "$TMP/old" ;; "$NEW") echo "$TMP/new" ;; *) return 69 ;; esac
}
preflight_shared_apply_journal() {
    case "$BOUND_ROUTE:$1" in
        0:common-apply|1:common-bound-list-stopped-stage) return 0 ;;
        *) return 69 ;;
    esac
}
shared_apply_inspect_service() {
    [ "$BOUND_INSPECT" = 1 ] || return 69
    printf 'committed %s strategies\n' "$NEW"
}
shared_apply_require_tools() { return 0; }
shared_apply_bundle_service() { echo "bundle:$1:$2" >> "$LOG"; return 0; }
shared_apply_native_config() {
    [ "$1" != save ] || fail "native Remove must NEVER save Config"
    case "$1" in
        preflight) echo candidate-readback >> "$LOG" ;;
        saved) echo "saved:$2" >> "$LOG" ;;
        *) return 69 ;;
    esac
    echo '{}'
}
shared_apply_json_field() {
    case "$1" in
        *'.enabled'*) echo 1 ;;
        *'.result'*) echo committed ;;
        *'.snapshot'*) echo "$HASH" ;;
        *'.base'*) if [ "$DRIFT" = 1 ]; then printf '%064d\n' 0 | tr 0 d; else echo "$HASH"; fi ;;
        *'.candidate'*) echo "$HASH" ;;
        *'.changes'*) echo 0 ;;
        *'.fields'*) echo 0 ;;
        *) return 69 ;;
    esac
}
extra_resources_native_build_saved_service() {
    echo gui-common-saved-builder >> "$LOG"
    printf 'prepared-id=%s\n' "$NEW"
}
atomic_verify_tree() { echo "verify-tree:$1" >> "$LOG"; return 0; }
launcher_is_running() { [ "$ENGINE" = 1 ]; }
supervisor_is_running() { [ "$ENGINE" = 1 ]; }
apply_runtime_attest_engine_inventory() { [ "$_apply_engine" = 0 ]; }
firewall_shared_runtime() {
    echo "ipfw:$1" >> "$LOG"
    [ "$1" = verify ] && [ "$3" = - ]
}
apply_runtime_probe() { echo runtime-probe >> "$LOG"; return 0; }
shared_apply_record_service() {
    echo "record:$1" >> "$LOG"
    [ "$1" != "$BAD_RECORD" ]
}
apply_runtime_activate() {
    echo runtime-activate >> "$LOG"
    APPLY_PHASE=installed
    if [ "$ACTIVATE_FAIL" = 1 ]; then return 70; fi
    ENGINE=1
    APPLY_PHASE=activated
}
apply_runtime_restore() {
    echo runtime-restore >> "$LOG"
    ENGINE=0
    APPLY_PHASE=idle
}
apply_runtime_attest_activated() {
    echo runtime-attest >> "$LOG"
    [ "$ATTEST_FAIL" = 0 ]
}
apply_runtime_commit() {
    echo runtime-commit >> "$LOG"
    APPLY_PHASE=idle
    [ "$COMMIT_FAIL" = 0 ]
}
shared_apply_status_observe_service() {
    [ "$STATUS_FAIL" = 0 ] || return 69
    echo ready
}
common_error() { echo "$*" >> "$LOG"; }
reset() {
    : > "$LOG"
    DRIFT=0; ENGINE=0; BAD_RECORD=none; ACTIVATE_FAIL=0
    ATTEST_FAIL=0; COMMIT_FAIL=0; STATUS_FAIL=0
    BAD_CONTEXT=0; BAD_PIN=0; APPLY_PHASE=idle
    BOUND_ROUTE=0; BOUND_REPLY=ok; BOUND_INSPECT=1; OLD_PAGE=voice
    export BAD_CONTEXT BAD_PIN BOUND_REPLY OLD_PAGE LOG
}
check() {
    expected="$1"; shift
    set +e
    extra_resources_native_trial_service "$@" > "$TMP/output"
    actual=$?
    set -e
    [ "$actual" = "$expected" ] || {
        cat "$LOG" >&2
        fail "return=$actual expected=$expected"
    }
}
reset
check 0
grep -Fqx "native-remove-applied=$NEW" "$TMP/output" || fail "missing committed trial receipt"
grep -Fq 'gui-common-saved-builder' "$LOG" || fail "did not reuse GUI candidate compiler"
grep -Fq 'record:prepared' "$LOG" && grep -Fq 'record:activating' "$LOG" &&
grep -Fq 'record:activated' "$LOG" && grep -Fq 'record:config-saved' "$LOG" &&
grep -Fq 'record:committed' "$LOG" || fail "missing standard Apply journal phases"
grep -Fq runtime-activate "$LOG" && grep -Fq runtime-commit "$LOG" ||
    fail "missing original native runtime actuation"
if grep -Fqx 'config-save' "$LOG"; then fail "wrote Config"; fi
reset; DRIFT=1
check 69
if grep -Fq 'record:' "$LOG" || grep -Fq runtime-activate "$LOG"; then
    fail "saved Config drift reached journal/runtime"
fi
reset; BAD_PIN=1
check 69
! grep -Fq 'record:' "$LOG" && ! grep -Fq runtime-activate "$LOG" ||
    fail "unbound resource trial reached WAL or physical actuator"
reset; ACTIVATE_FAIL=1
check 69
grep -Fqx runtime-restore "$LOG" && grep -Fqx record:restored "$LOG" ||
    fail "failed native activation did not restore old stopped owner"
[ ! -s "$TMP/output" ] || fail "failed activation produced success receipt"
reset; ATTEST_FAIL=1
check 69
grep -Fqx runtime-restore "$LOG" && grep -Fqx record:restored "$LOG" ||
    fail "failed post-activation witness did not restore old stopped owner"
reset; COMMIT_FAIL=1
check 70
grep -Fqx record:config-saved "$LOG" || fail "lost durable pending common owner"
! grep -Fqx record:committed "$LOG" || fail "uncertain commit claimed success"
reset; STATUS_FAIL=1
check 70
grep -Fqx record:committed "$LOG" || fail "lost completed trial evidence"
[ ! -s "$TMP/output" ] || fail "unverified native status produced success receipt"
reset; BAD_CONTEXT=1
check 69
[ ! -s "$LOG" ] || fail "missing journal witness reached service operation"
# Bound Remove is a distinct original joined route. On every refusal the
# resource parent, not the legacy shell abort, owns subsequent recovery.
for fault in ok failed foreign status inspect drift unsupported; do
    reset; BOUND_ROUTE=1; OLD_PAGE=strategies
    case "$fault" in
        failed) BOUND_REPLY=failed ;;
        foreign) BOUND_REPLY=foreign ;;
        status) STATUS_FAIL=1 ;;
        inspect) BOUND_INSPECT=0 ;;
        drift) DRIFT=1 ;;
        unsupported) BOUND_ROUTE=2 ;;
    esac
    case "$fault" in
        ok) check 0; grep -Fqx "native-remove-applied=$NEW" "$TMP/output" || fail "bound receipt missing" ;;
        drift|unsupported) check 69 ;;
        *) check 70 ;;
    esac
    if grep -Eq '^(record:|runtime-activate|runtime-restore|runtime-commit)' "$LOG"; then
        fail "bound trial fell back to the legacy actuator: $fault"
    fi
    case "$fault" in
        drift|unsupported) ! grep -Fqx joined-bound-trial "$LOG" || fail "unadmitted trial joined" ;;
        *) [ "$(grep -Fxc joined-bound-trial "$LOG")" = 1 ] || fail "bound trial replay or omission" ;;
    esac
    [ "$fault" = ok ] || [ ! -s "$TMP/output" ] || fail "refused trial produced receipt"
done
echo 'PASS: real saved common trial shell stages, native runtime, exact commit/rollback and refusal'

# Dedicated committed Auto retirement borrows the exact original Stop once.
sed -n '/^extra_resources_native_retire_auto_trial_service()$/,/^}$/p' "$SOURCE" > "$TMP/retire.sh"
sh -n "$TMP/retire.sh" || fail "Auto Remove retirement wrapper syntax"
. "$TMP/retire.sh"
EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=1
preflight_shared_apply_journal() {
    [ "$2" = "$NEW" ] || return 69
    case "$1" in
        common-auto-remove-stop-scope)
            [ "$RETIRE_FAULT" != scope ] || return 69
            printf '%s\n' "$HASH" ;;
        common-auto-remove-stop-retired)
            [ "$RETIRE_FAULT" != retired ] || return 69
            if [ "$RETIRE_FAULT" = drift ]; then printf '%064d\n' 0; else printf '%s\n' "$HASH"; fi ;;
        *) return 69 ;;
    esac
}
shared_apply_stop_service() {
    [ "$1" = "committed $NEW strategies" ] && [ "$2" = remove-rollback ] || return 69
    echo protected-stop >> "$LOG"
    [ "$RETIRE_FAULT" != stop ] || return 70
    if [ "$RETIRE_FAULT" = receipt ]; then
        printf 'native-common-stopped=%s\n' "$OLD"
    else
        printf 'native-common-stopped=%s\n' "$NEW"
    fi
}
for RETIRE_FAULT in ok scope stop receipt retired drift context foreign; do
    : > "$LOG"
    EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=1
    RETIRE_ID="$NEW"
    case "$RETIRE_FAULT" in context) EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=0 ;; foreign) RETIRE_ID="$OLD" ;; esac
    rc=0
    result=$(extra_resources_native_retire_auto_trial_service "$RETIRE_ID") || rc=$?
    case "$RETIRE_FAULT" in
        ok) [ "$rc" = 0 ] && [ "$result" = "native-auto-remove-retired=$NEW" ] || fail "retirement receipt" ;;
        scope|foreign) [ "$rc" = 69 ] && [ ! -s "$LOG" ] && [ -z "$result" ] || fail "retirement admission" ;;
        context) [ "$rc" = 75 ] && [ ! -s "$LOG" ] && [ -z "$result" ] || fail "retirement context" ;;
        *) [ "$rc" = 70 ] && [ -z "$result" ] || fail "uncertain retirement receipt" ;;
    esac
    case "$RETIRE_FAULT" in
        scope|context|foreign) ;;
        *) [ "$(grep -Fxc protected-stop "$LOG")" = 1 ] || fail "retirement replay" ;;
    esac
done
echo 'PASS: committed Auto Remove protected Stop wrapper, exact retirement receipt and refusal'

# Fresh successor renderer must remain detached and use only the explicit
# Remove recovery build route, never the ordinary public Start path.
sed -n '/^shared_apply_auto_remove_recovery_build_service()$/,/^}$/p' "$SOURCE" > "$TMP/recovery-build.sh"
sh -n "$TMP/recovery-build.sh" || fail "Auto Remove recovery renderer syntax"
. "$TMP/recovery-build.sh"
shared_apply_saved_start_stage_service() {
    echo stage >> "$LOG"
    case "$BUILD_FAULT" in
        stage) return 69 ;;
        same) printf 'prepared-id=%s\n' "$OLD" ;;
        malformed) printf 'invalid\n' ;;
        *) printf 'prepared-id=%s\n' "$NEW" ;;
    esac
}
shared_apply_prepare_service() {
    [ "$1" = "$NEW" ] && [ "$2" = "bound-auto-remove-recovery:$OLD" ] || fail "wrong detached build route"
    echo build >> "$LOG"
    _shared_prepare_receipt="prepared-id=$1"
    case "$BUILD_FAULT" in
        rejected) _shared_prepare_receipt=preflight-rejected=seal ;;
        failed) return 70 ;;
    esac
}
for BUILD_FAULT in ok context malformed same stage rejected failed; do
    : > "$LOG"
    EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=1
    [ "$BUILD_FAULT" != context ] || EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=0
    rc=0
    result=$(shared_apply_auto_remove_recovery_build_service "$OLD") || rc=$?
    case "$BUILD_FAULT" in
        ok) [ "$rc" = 0 ] && [ "$result" = "auto-remove-recovery-sealed=$NEW" ] || fail "detached build receipt" ;;
        failed) [ "$rc" = 70 ] && [ -z "$result" ] || fail "failed build receipt" ;;
        *) [ "$rc" = 69 ] && [ -z "$result" ] || fail "refused build receipt" ;;
    esac
    case "$BUILD_FAULT" in
        ok|rejected|failed) [ "$(grep -Fxc build "$LOG")" = 1 ] || fail "build replay" ;;
        *) ! grep -Fqx build "$LOG" || fail "unadmitted detached build" ;;
    esac
done
echo 'PASS: Auto Remove fresh detached renderer exact receipt and refusals'

# Exact original physical shell dispatch. No kernel/process mutation here.
sed -n '/^service_dispatch()$/,/^}$/p' "$SOURCE" > "$TMP/physical-dispatch.sh"
sh -n "$TMP/physical-dispatch.sh" || fail "original physical dispatch syntax"
. "$TMP/physical-dispatch.sh"
BACKUP_ROOT="$TMP/backups"
CLAIM="$TMP/claim"
export CLAIM
cat > "$TMP/fakepython" <<'SH'
#!/bin/sh
[ "$2" = guard-auto-remove-recovery-shell ] &&
[ "$3" = "$NEW" ] && [ "$4" = "$HASH" ] &&
[ "$5" = lo0 ] && [ "$6" = --inherited-queue ] || exit 69
( : <&4 ) 2>/dev/null && ( : <&3 ) 2>/dev/null && ( : <&9 ) 2>/dev/null || exit 69
[ "${PHYSICAL_FAULT:-}" != guard ] && [ ! -e "$CLAIM" ] || exit 69
: > "$CLAIM"
if [ "$PHYSICAL_FAULT" = receipt ]; then
    echo saved-start-shell=qualified
else
    echo auto-remove-recovery-shell=claimed
fi
SH
chmod 700 "$TMP/fakepython"
apply_runtime_activate() {
    [ "$#" = 5 ] && [ "$1" = "/var/db/zapret2/shared-work/$NEW/release" ] &&
    [ "$2" = 1 ] && [ "$3" = "$NEW" ] && [ "$4" = "$HASH" ] &&
    [ "$5" = --inherited-queue ] || fail "wrong original physical invocation"
    if ( : <&4 ) 2>/dev/null; then fail "Config FD4 leaked to actuator"; fi
    [ -f "$CLAIM" ] || fail "actuator invoked without consumed claim"
    echo original-physical >> "$LOG"
    if [ "$PHYSICAL_FAULT" = physical ]; then
        APPLY_ACTIVATION_STEP=D16; APPLY_EARLY_ENGINE_FAILURE=no-live-pid
        return 70
    fi
    APPLY_PHASE=activated; APPLY_NEW_RUNNING=1; APPLY_OLD_RUNNING=0
    APPLY_IPFW_INSTALLED=1; APPLY_BACKUP="$BACKUP_ROOT/$(basename "$ACTIVE_DIR")-$NEW"
    APPLY_OLD=-; APPLY_NEW="$ACTIVE_DIR"
    [ "$PHYSICAL_FAULT" != backup ] || APPLY_BACKUP=foreign
}
for PHYSICAL_FAULT in ok guard receipt physical backup context; do
    : > "$LOG"
    rm -f "$CLAIM"
    EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=1
    [ "$PHYSICAL_FAULT" != context ] || EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=0
    export PHYSICAL_FAULT
    rc=0
    result=$(service_dispatch shared-apply-auto-remove-recovery-physical "$NEW" "$HASH" lo0 --inherited-queue 9</dev/null 4</dev/null 3</dev/null) || rc=$?
    case "$PHYSICAL_FAULT" in
        ok) [ "$rc" = 0 ] && [ "$result" = saved-start-physical=activated ] || fail "physical success receipt" ;;
        physical) [ "$rc" = 70 ] && [ "$result" = saved-start-physical=failed:D16:70:no-live-pid ] || fail "physical failure receipt" ;;
        backup) [ "$rc" = 70 ] && [ -z "$result" ] || fail "foreign backup receipt" ;;
        *) [ "$rc" = 69 ] && [ -z "$result" ] || fail "physical guard receipt" ;;
    esac
    case "$PHYSICAL_FAULT" in
        ok|physical|backup)
            [ "$(grep -Fxc original-physical "$LOG")" = 1 ] || fail "physical count"
            rc=0
            result=$(service_dispatch shared-apply-auto-remove-recovery-physical "$NEW" "$HASH" lo0 --inherited-queue 9</dev/null 4</dev/null 3</dev/null) || rc=$?
            [ "$rc" = 69 ] && [ -z "$result" ] &&
            [ "$(grep -Fxc original-physical "$LOG")" = 1 ] || fail "consumed attempt replay" ;;
        *) [ ! -s "$LOG" ] || fail "unqualified physical invocation" ;;
    esac
done
echo 'PASS: original Auto Remove recovery physical dispatch, closed FD4, exact claim and no replay'
