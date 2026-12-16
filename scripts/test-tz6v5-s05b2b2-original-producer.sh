#!/bin/sh
# Targeted real source function contract; no synthetic engine success/rc.
set -eu
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/s05b2b2.XXXXXXXX") || exit 1
trap 'rm -rf "$ROOT"' EXIT HUP INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }
SOURCE=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
RUNTIME="$SOURCE/src/opnsense/scripts/OPNsense/Zapret/backend/apply_runtime.sh"
SERVICE="$SOURCE/src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
sed -n '/^apply_runtime_abort_after_launcher_failure()$/,/^}$/p' "$RUNTIME" > "$ROOT/abort.sh"
sed -n '/^apply_runtime_finish_abort()$/,/^}$/p' "$RUNTIME" >> "$ROOT/abort.sh"
sed -n '/^shared_apply_unbound_root_preflight_service()$/,/^}$/p' "$SERVICE" > "$ROOT/owner.sh"
sed -n '/^shared_apply_activate_and_commit_service()$/,/^}$/p' "$SERVICE" >> "$ROOT/owner.sh"
[ -s "$ROOT/abort.sh" ] && [ -s "$ROOT/owner.sh" ] || fail "production functions absent"
sh -n "$ROOT/abort.sh" && sh -n "$ROOT/owner.sh" || fail "production shell syntax"
. "$ROOT/abort.sh"
. "$ROOT/owner.sh"

# Production helper must freeze the original stage and stderr BEFORE rollback mutates them.
apply_runtime_abort() { LAUNCHER_FAILURE_STAGE=rollback-overwrote; LAUNCHER_STDERR_CODE=other; return 70; }
for original in no-live-pid stability-unverified; do
    LAUNCHER_FAILURE_STAGE=$original
    LAUNCHER_STDERR_CODE=divert4-address-in-use
    APPLY_EARLY_ENGINE_FAILURE=
    APPLY_EARLY_ENGINE_STDERR_CODE=stale
    if apply_runtime_abort_after_launcher_failure "replacement engine failed"; then
        fail "original rollback unexpectedly succeeded"
    else
        [ "$?" -eq 70 ] || fail "original abort rc lost"
    fi
    [ "$APPLY_EARLY_ENGINE_FAILURE" = "$original" ] || fail "rollback overwrote original cause"
    [ "$APPLY_EARLY_ENGINE_STDERR_CODE" = divert4-address-in-use ] || fail "rollback overwrote original stderr code"
done
LAUNCHER_FAILURE_STAGE=not-a-launcher-failure
LAUNCHER_STDERR_CODE=divert4-address-in-use
APPLY_EARLY_ENGINE_FAILURE=
APPLY_EARLY_ENGINE_STDERR_CODE=stale
if apply_runtime_abort_after_launcher_failure "other failure"; then fail "unexpected success"; fi
[ -z "$APPLY_EARLY_ENGINE_FAILURE" ] || fail "unsupported cause accepted"
[ -z "$APPLY_EARLY_ENGINE_STDERR_CODE" ] || fail "unqualified stderr accepted"

# Exercise the actual FD9 Apply failure branch. The CLI mock is deliberately
# narrow; the Python journal writer has a separate direct real-file test.
LOG="$ROOT/ordered.log"
BACKEND_DIR="$ROOT/backend"
PYTHON_RUNTIME="$ROOT/python-cli"
ID=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export BACKEND_DIR LOG ID
cat > "$PYTHON_RUNTIME" <<'MOCK'
#!/bin/sh
{ [ "$#" -eq 4 ] || [ "$#" -eq 5 ]; } &&
[ "$1" = "$BACKEND_DIR/shared_apply_operation.py" ] &&
[ "$2" = record-early-start ] &&
[ "$3" = "$ID" ] || exit 69
case "$4" in no-live-pid|stability-unverified) ;; *) exit 69 ;; esac
[ "${5:-}" = "" ] || [ "$5" = out-of-memory ] || exit 69
printf "producer:%s%s\n" "$4" "${5:+:$5}" >> "$LOG"
MOCK
chmod 700 "$PYTHON_RUNTIME"
_shared_apply_id=$ID
_shared_apply_page=strategies
_shared_apply_base=$(printf "%064d" 0 | tr 0 b)
_shared_apply_candidate=$(printf "%064d" 0 | tr 0 c)
_shared_apply_fields=general.enabled
_shared_apply_root="$ROOT/candidate"
# The actual original owner has this sealed shared-work/release layout.
# Extracting an owner function without its required native directory is
# no longer a valid production-fault fixture after S10b2a's safety gate.
mkdir -p "$_shared_apply_root/release"
_shared_apply_mode=1
shared_apply_record_current_service() { printf "journal:%s\n" "$1" >> "$LOG"; }
apply_runtime_activate() { APPLY_EARLY_ENGINE_FAILURE=$STAGE; APPLY_EARLY_ENGINE_STDERR_CODE=${STDERR_CODE:-}; APPLY_IPFW_ATTACH_FAILURE=; return 1; }
for STAGE in no-live-pid stability-unverified "" ; do
    : > "$LOG"
    _shared_found_scope=ordinary
    if shared_apply_activate_and_commit_service >/dev/null 2>&1; then
        fail "Apply accepted unverified engine"
    else
        [ "$?" -eq 70 ] || fail "Apply incorrectly changed failure rc"
    fi
    grep -Fxq "journal:activating" "$LOG" || fail "missing original activating"
    grep -Fxq "journal:requires-review" "$LOG" || fail "missing original requires-review"
    case "$STAGE" in
        "") ! grep -Fq producer: "$LOG" || fail "generic error invented a receipt" ;;
        *) grep -Fxq "producer:$STAGE" "$LOG" || fail "original early event not delivered" ;;
    esac
done
STAGE=stability-unverified
STDERR_CODE=out-of-memory
_shared_found_scope=ordinary
: > "$LOG"
if shared_apply_activate_and_commit_service >/dev/null 2>&1; then fail "unexpected success"; fi
grep -Fxq 'producer:stability-unverified:out-of-memory' "$LOG" || fail "stderr code not forwarded"
_shared_found_scope=found
: > "$LOG"
if shared_apply_activate_and_commit_service >/dev/null 2>&1; then fail "found accepted"; fi
! grep -Fq producer: "$LOG" || fail "found WAL bypassed by ordinary event"
# Original FD9 emits a typed receipt only after the writer and projection.
FRAME='zapret-api-apply-diagnostic-v1={"schema":1,"action":"apply","operation_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","code":"IPFW_ATTACH_FAILED","stage":"D17","exit_status":70,"runtime_before":"UNKNOWN","runtime_after":"UNKNOWN","active_generation":null,"verification":"uncertain","stderr_excerpt":null,"log_ref":"original-shared-apply-journal:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}'
export FRAME WRITE_RC PROJECT_RC
cat > "$PYTHON_RUNTIME" <<'MOCK_IPFW'
#!/bin/sh
case "$1:$2" in
    "$BACKEND_DIR/shared_apply_operation.py:record-ipfw-attach")
        [ "$#" -eq 4 ] && [ "$3:$4" = "$ID:rule-add-rejected" ] || exit 69
        printf 'producer:%s\n' "$4" >> "$LOG"
        exit "$WRITE_RC" ;;
    "$BACKEND_DIR/status_error_original.py:ordinary-apply-failure")
        [ "$#" -eq 5 ] && [ "$3:$4:$5" = "$ID:strategies:rule-add-rejected" ] || exit 69
        grep -Fxq producer:rule-add-rejected "$LOG" || exit 69
        printf '%s\n' projection >> "$LOG"
        [ "$PROJECT_RC" = 0 ] || exit "$PROJECT_RC"
        printf '%s\n' "$FRAME" ;;
    *) exit 69 ;;
esac
MOCK_IPFW
chmod 700 "$PYTHON_RUNTIME"
apply_runtime_activate() {
    APPLY_EARLY_ENGINE_FAILURE=
    APPLY_IPFW_ATTACH_FAILURE=$IPFW_CAUSE
    return 1
}
for _shared_found_scope in ordinary found; do
    for IPFW_CAUSE in rule-add-rejected unknown ""; do
        WRITE_RC=0 PROJECT_RC=0
        : > "$LOG"
        if _ipfw_stdout=$(shared_apply_activate_and_commit_service 2>/dev/null); then
            fail "unexpected IPFW Apply success"
        else
            [ "$?" -eq 70 ] || fail "FD9 refused with wrong rc"
        fi
        case "$_shared_found_scope:$IPFW_CAUSE" in
            ordinary:rule-add-rejected)
                [ "$_ipfw_stdout" = "$FRAME" ] || fail "verified typed receipt not forwarded"
                [ "$(grep -E '^(producer:|projection$)' "$LOG")" = "$(printf 'producer:rule-add-rejected\nprojection')" ] || fail "journal/projection order" ;;
            *)
                [ -z "$_ipfw_stdout" ] || fail "unqualified output surfaced"
                ! grep -Eq '^(producer:|projection$)' "$LOG" || fail "found/unknown cause persisted" ;;
        esac
    done
done
_shared_found_scope=ordinary
IPFW_CAUSE=rule-add-rejected
for FAILED in writer projection; do
    WRITE_RC=0 PROJECT_RC=0
    case "$FAILED" in writer) WRITE_RC=69 ;; projection) PROJECT_RC=69 ;; esac
    : > "$LOG"
    if _ipfw_stdout=$(shared_apply_activate_and_commit_service 2>/dev/null); then
        fail "failed diagnostic accepted"
    else
        [ "$?" -eq 70 ] && [ -z "$_ipfw_stdout" ] || fail "failed diagnostic surfaced"
    fi
    grep -Fxq producer:rule-add-rejected "$LOG" || fail "writer not attempted"
    case "$FAILED" in
        writer) ! grep -Fxq projection "$LOG" || fail "projection after failed writer" ;;
        projection) grep -Fxq projection "$LOG" || fail "projection not attempted" ;;
    esac
done
echo "PASS: original FD9 IPFW cause emitted only after qualified ordinary journal and projection"

# The installed configd script_output transport must never expose an
# applied-id from a failed process. Keep the actual CLI refusal status.
sed -n '/^service_shared_apply_transport()$/,/^}$/p' "$SERVICE" > "$ROOT/transport.sh"
[ -s "$ROOT/transport.sh" ] || fail "Apply transport absent"
. "$ROOT/transport.sh"
LIFECYCLE_LOCK_TIMEOUT=5
service_with_lifecycle_lock() {
    [ "$1" = 5 ] || return 64
    shift
    [ "$1" = "$TRANSPORT_ACTION" ] || return 64
    printf '%s\n' "$TRANSPORT_OUTPUT"
    return "$TRANSPORT_RC"
}
for TRANSPORT_ACTION in shared-apply-run shared-apply-wan; do
    for TRANSPORT_RC in 0 69 70 75; do
        for TRANSPORT_OUTPUT in "$FRAME" "applied-id=$ID" "ipfw-attach-failure=rule-add-rejected" "$(printf '%s\napplied-id=%s' "$FRAME" "$ID")" "$(printf 'zapret-api-apply-diagnostic-v1=%1100s' x)" ""; do
            actual_rc=0
            actual=$(service_shared_apply_transport "$TRANSPORT_ACTION" test 2>/dev/null) || actual_rc=$?
            [ "$actual_rc" -eq "$TRANSPORT_RC" ] || fail "Apply transport rc changed"
            expected=
            case "$TRANSPORT_RC:$TRANSPORT_OUTPUT" in
                0:*) expected=$TRANSPORT_OUTPUT ;;
                "70:$FRAME"|70:ipfw-attach-failure=rule-add-rejected) expected=$TRANSPORT_OUTPUT ;;
            esac
            [ "$actual" = "$expected" ] || fail "Apply transport leaked failed stdout"
        done
    done
done
echo "PASS: both Apply configd transports preserve only bounded refusal stdout and original rc"
