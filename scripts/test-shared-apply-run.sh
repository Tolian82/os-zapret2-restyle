#!/bin/sh
# Invoke the exact common native stage/build/execute owner with mock internals.
set -eu
TMP=$(mktemp -d /tmp/zapret-common-run.XXXXXXXX) || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }
ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
SOURCE="$ROOT/src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
sed -n '/^shared_apply_no_change_service()$/,/^}$/p' "$SOURCE" > "$TMP/runner.sh"
sed -n '/^shared_apply_run_service()$/,/^}$/p' "$SOURCE" >> "$TMP/runner.sh"
sh -n "$TMP/runner.sh" || fail "native runner syntax"
. "$TMP/runner.sh"
# The isolated runner records only the diagnostic stage, without system log I/O.
shared_apply_voice_trace_service() { printf '%s\n' "$1" >> "$TMP/voice-trace"; }
LOG="$TMP/log"
ID=eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee
preflight_shared_apply_journal() {
    echo "guard:$1" >> "$LOG"
    if [ "${BOUND_GUI:-0}" = 1 ]; then
        [ "$1" = common-bound-stopped-stage ]
        return $?
    fi
    if [ "${BOUND_NC:-0}" = 1 ]; then
        case "$1" in
            common-bound-no-change-stage) return 0 ;;
            common-bound-no-change-sealed)
                [ "${SEALED_OK:-1}" = 1 ] || return 69
                printf 'bound-no-change-owner=%s\n' aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
                return 0 ;;
            *) return 69 ;;
        esac
    fi
    if [ -n "${BOUND_VOICE:-}" ]; then
        [ "$1" = common-bound-voice-running-stage ] && [ "${2:-}" = "$BOUND_VOICE" ]
        return $?
    fi
    if [ "${BOUND_LIST:-0}" = 1 ]; then
        [ "$1" = common-bound-list-running-stage ]
        return $?
    fi
    if [ "${BOUND_STOPPED:-0}" = 1 ]; then
        [ "$1" = common-bound-list-stopped-stage ]
        return $?
    fi
    [ "$GUARD_OK" = 1 ]
}
shared_apply_build_service() {
    echo "build:$1${2:+:$2}" >> "$LOG"
    _shared_build_receipt=
    [ "$BUILD_OK" = 1 ] || return 69
    if [ "${BUILD_REFUSED:-0}" = 1 ]; then
        _shared_build_receipt=preflight-rejected=candidate
        echo "$_shared_build_receipt"
        return 0
    fi
    if [ "${RETIRED_ENABLE:-0}" = 1 ]; then
        _shared_build_receipt="retired-enable-id=$ID"
        _shared_prepare_receipt="prepared-id=$ID"
        return 0
    fi
    if [ "${RETIRED_DISABLE:-0}" = 1 ]; then
        _shared_build_receipt="retired-disable-id=$ID"
        _shared_prepare_receipt="prepared-id=$ID"
        return 0
    fi
    if [ "${AUTO_CHANGED:-0}" = 1 ]; then
        _shared_build_receipt="changed-auto-id=$ID"
        return 0
    fi
    if [ "${AUTO_SAVED:-0}" = 1 ]; then
        _shared_build_receipt="saved-start-id=${AUTO_ID:-$ID}"
        return 0
    fi
    # These are the original in-memory generator scalars. A subshell
    # build would lose them, even though its prepared-id is correct.
    TRAFFIC_ARGS="--filter-tcp=443
--lua-desync=fake"
    HOSTLIST_MODE=list
    _shared_build_receipt="prepared-id=$ID"
    _shared_prepare_receipt="prepared-id=$ID"
    echo 'native template and runtime generated'
    echo "$_shared_build_receipt"
}
shared_apply_original_source_gate() {
    echo "source:$1:$2" >> "$LOG"
    [ "${LIST_REFUSED:-0}" = 0 ] || return 70
    case "$2" in
        --bound-voice-lineage-apply)
            [ "${3:-}" = "$BOUND_VOICE" ] || fail "Voice source page changed"
            [ "${HOSTLIST_MODE:-}" = list ] || fail "Voice lost original producer"
            printf 'apply-decision=RESTART\napplied-id=%s\n' "$1" ;;
        --bound-list-apply) printf 'apply-decision=RELOAD\napplied-id=%s\n' "$1" ;;
        --bound-list-stopped-apply) printf 'apply-decision=SAVE_ONLY\napplied-id=%s\n' aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa ;;
        *) fail "wrong bound List source gate" ;;
    esac
}
shared_apply_execute_service() {
    echo "execute:$1:$2" >> "$LOG"
    [ "${TRAFFIC_ARGS:-}" = "--filter-tcp=443
--lua-desync=fake" ] && [ "${HOSTLIST_MODE:-}" = list ] &&
    [ "${_shared_prepare_receipt:-}" = "prepared-id=$1" ] ||
        fail "execute lost original in-memory producer input"
    [ "$EXECUTE_OK" = 1 ] || return 70
    echo "applied-id=$1"
}
check() {
    expected="$1"; shift
    : > "$LOG"
    unset TRAFFIC_ARGS HOSTLIST_MODE _shared_prepare_receipt
    set +e
    shared_apply_run_service "$@" > "$TMP/response"
    code=$?
    set -e
    [ "$code" = "$expected" ] || fail "status $code expected $expected"
}
shared_apply_has_record_service() { [ "${FOUND_PENDING:-0}" = 1 ]; }
shared_apply_pending_found_service() { printf '%s\n' "$ID"; }
shared_apply_recover_found_service() { echo "recover:$1" >> "$LOG"; }
GUARD_OK=1; BUILD_OK=1; EXECUTE_OK=1
check 0 voice c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply build:c2FmZQ execute:$ID:voice " ] ||
    fail "build and execute not dispatched under one owner"
grep -Fqx "applied-id=$ID" "$TMP/response" || fail "Apply receipt missing"
[ "$(cat "$TMP/response")" = "applied-id=$ID" ] ||
    fail "internal producer output leaked into Apply receipt"
check 0 strategies c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply build:c2FmZQ execute:$ID:strategies " ] ||
    fail "Strategies used foreign page"
GUARD_OK=0
check 69 voice c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply guard:common-bound-stopped-stage guard:common-bound-voice-running-stage " ] || fail "busy lock mutated"
BOUND_NC=1
check 0 strategies c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply guard:common-bound-list-stopped-stage guard:common-bound-stopped-stage guard:common-bound-no-change-stage build:c2FmZQ:bound-no-change guard:common-bound-no-change-sealed " ] ||
    fail "bound NO_CHANGE must not dispatch executor"
[ "$(cat "$TMP/response")" = "$(printf 'apply-decision=NO_CHANGE\napplied-id=%s' aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa)" ] ||
    fail "bound NO_CHANGE did not retain original owner"
SEALED_OK=0
check 69 strategies c2FmZQ
! grep -q '^execute:' "$LOG" || fail "bound refusal fell through to executor"
check 69 voice c2FmZQ
! grep -q '^build:' "$LOG" || fail "bound Strategies admission leaked to Voice"
BOUND_NC=0; SEALED_OK=1
BOUND_LIST=1
mkdir -p "$TMP/running"
printf '{}\n' > "$TMP/running/plan.json"
shared_apply_workspace() { printf '%s\n' "$TMP/running"; }
shared_apply_json_field() { jq -er "$1"; }
check 0 strategies c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply guard:common-bound-list-stopped-stage guard:common-bound-stopped-stage guard:common-bound-no-change-stage guard:common-bound-list-running-stage build:c2FmZQ:bound-list source:$ID:--bound-list-apply " ] ||
    fail "bound List reload must dispatch only original managed source"
[ "$(cat "$TMP/response")" = "$(printf 'apply-decision=RELOAD\napplied-id=%s' "$ID")" ] ||
    fail "bound List typed receipt missing"
LIST_REFUSED=1
check 70 strategies c2FmZQ
! grep -q '^execute:' "$LOG" || fail "bound List refusal fell through to restart"
check 69 voice c2FmZQ
! grep -q '^build:' "$LOG" || fail "bound List Strategies admission leaked to Voice"
LIST_REFUSED=0
(
    shared_apply_execute_bound_found_service() {
        echo "joined-found:$1:$2" >> "$LOG"
        [ "$2" = 1 ] && [ "$HOSTLIST_MODE" = list ] || return 69
        [ "${FOUND_OK:-1}" = 1 ] || return 70
        printf 'apply-decision=RESTART\napplied-id=%s\n' "$1"
    }
    printf '%s\n' '{"found_intent":{},"found_batch":{"youtube":{"before":"a","after":"b"}}}' > "$TMP/running/plan.json"
    check 0 strategies c2FmZQ
    grep -Fqx "joined-found:$ID:1" "$LOG" || fail "RUNNING changed Found not selected"
    ! grep -Eq '^(execute|source):' "$LOG" || fail "RUNNING Found fell through"
    FOUND_OK=0
    check 70 strategies c2FmZQ
    ! grep -Eq '^(execute|source):' "$LOG" || fail "RUNNING Found refusal fell through"
    printf '%s\n' '{"found_intent":{}}' > "$TMP/running/plan.json"
    check 69 strategies c2FmZQ
    ! grep -Eq '^(execute|source|joined-found):' "$LOG" || fail "malformed RUNNING Found dispatched"
)
printf '{}\n' > "$TMP/running/plan.json"
BOUND_LIST=0; LIST_REFUSED=0
for BOUND_VOICE in voice strategies; do
    check 0 "$BOUND_VOICE" c2FmZQ
    grep -Fqx "build:c2FmZQ:bound-voice:$BOUND_VOICE" "$LOG" || fail "Voice detached build not selected"
    grep -Fqx "source:$ID:--bound-voice-lineage-apply" "$LOG" || fail "Voice source not selected"
    [ "$(cat "$TMP/response")" = "$(printf 'apply-decision=RESTART\napplied-id=%s' "$ID")" ] || fail "Voice receipt"
    ! grep -q '^execute:' "$LOG" || fail "Voice fell through to legacy execute"
    LIST_REFUSED=1
    : > "$TMP/voice-trace"
    check 70 "$BOUND_VOICE" c2FmZQ
    ! grep -q '^execute:' "$LOG" || fail "Voice refusal fell through"
    [ "$(cat "$TMP/voice-trace")" = source-refused ] || fail "Voice source stage missing"
    LIST_REFUSED=0; BUILD_OK=0
    : > "$TMP/voice-trace"
    check 69 "$BOUND_VOICE" c2FmZQ
    [ "$(cat "$TMP/voice-trace")" = build-refused ] || fail "Voice build stage missing"
    ! grep -Eq '^(execute|source):' "$LOG" || fail "Voice build failure fell through"
    BUILD_OK=1
done
BOUND_VOICE=
(
    shared_apply_has_record_service() { return 0; }
    shared_apply_pending_found_service() { :; }
    shared_apply_inspect_service() {
        printf 'running-activated %s voice %s strategies\n' "$ID" aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    }
    shared_apply_recover_running_service() {
        [ "$1" = "$(shared_apply_inspect_service)" ] || return 69
        echo "recover-running:$1" >> "$LOG"
        [ "${RECOVERY_OK:-1}" = 1 ]
    }
    check 0 voice c2FmZQ
    grep -Fqx "apply-recovered=$ID" "$TMP/response" || fail "Voice recovery receipt missing"
    [ "$(wc -l < "$LOG" | tr -d ' ')" = 1 ] || fail "Voice recovery dispatched second operation"
    RECOVERY_OK=0
    check 70 strategies c2FmZQ
    [ "$(wc -l < "$LOG" | tr -d ' ')" = 1 ] || fail "uncertain Voice recovery fell through"
)
(
    BOUND_STOPPED=1
    mkdir -p "$TMP/stopped"
    printf '{}\n' > "$TMP/stopped/plan.json"
    shared_apply_workspace() { printf '%s\n' "$TMP/stopped"; }
    shared_apply_json_field() { jq -er "$1"; }
    shared_apply_execute_bound_stopped_found_service() {
        [ "$#" -eq 1 ] && [ "$1" = "$ID" ] || return 69
        echo "found:$1" >> "$LOG"
        [ "${FOUND_OK:-1}" = 1 ] || return 70
        printf 'applied-id=%s\n' "$1"
    }
    shared_apply_execute_bound_found_service() {
        [ "$#" -eq 2 ] && [ "$1:$2" = "$ID:stopped-on" ] || return 69
        echo "joined-found:$1:$2" >> "$LOG"
        [ "${FOUND_OK:-1}" = 1 ] || return 70
        printf 'apply-decision=START\napplied-id=%s\n' "$1"
    }
    check 0 strategies c2FmZQ
    [ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply guard:common-bound-list-stopped-stage build:c2FmZQ:bound-list-stopped source:$ID:--bound-list-stopped-apply " ] ||
        fail "STOPPED Apply dispatch"
    LIST_REFUSED=1
    check 70 strategies c2FmZQ
    ! grep -Eq '^(execute|found|joined-found):' "$LOG" || fail "STOPPED refusal fell through"
    LIST_REFUSED=0
    for MODE in 0 1; do
        printf '{"found_intent":{},"found_batch":{"youtube":{"before":"a","after":"b"}},"candidate":{"general":{"enabled":"%s"}}}\n' "$MODE" > "$TMP/stopped/plan.json"
        check 0 strategies c2FmZQ
        if [ "$MODE" = 0 ]; then
            grep -Fqx "found:$ID" "$LOG" || fail "original OFF Found executor lost"
            ! grep -q '^joined-found:' "$LOG" || fail "OFF Found selected ON executor"
        else
            grep -Fqx "joined-found:$ID:stopped-on" "$LOG" || fail "original ON Found executor lost"
            ! grep -q '^found:' "$LOG" || fail "ON Found selected OFF executor"
            [ "$(cat "$TMP/response")" = "$(printf 'apply-decision=START\napplied-id=%s' "$ID")" ] || fail "STOPPED ON Found receipt"
        fi
        ! grep -Eq '^(execute|source):' "$LOG" || fail "Found edit entered ordinary executor"
        FOUND_OK=0
        check 70 strategies c2FmZQ
        ! grep -Eq '^(execute|source):' "$LOG" || fail "Found refusal fell through"
        [ "$(grep -Ec '^(found|joined-found):' "$LOG")" = 1 ] || fail "Found refusal dispatched another executor"
        FOUND_OK=1
    done
    for PLAN in '{"found_intent":{}}' \
        '{"found_batch":{}}' \
        '{"found_intent":{},"found_batch":{"youtube":{"before":"a","after":"b"}}}' \
        '{"found_intent":{},"found_batch":{"youtube":{"before":"a","after":"b"}},"candidate":{"general":{"enabled":"write"}}}' \
        '{"found_intent":{},"found_batch":{"youtube":{"before":"a","after":"b"}},"candidate":{"general":{"enabled":1}}}'; do
        printf '%s\n' "$PLAN" > "$TMP/stopped/plan.json"
        check 69 strategies c2FmZQ
        ! grep -Eq '^(execute|found|joined-found|source):' "$LOG" || fail "malformed Found plan dispatched"
    done
    printf '%s\n' '{"found_intent":{},"found_batch":{"youtube":{"before":"a","after":"a"}}}' > "$TMP/stopped/plan.json"
    check 0 strategies c2FmZQ
    grep -Fqx "source:$ID:--bound-list-stopped-apply" "$LOG" || fail "unchanged Found batch lost original selector"
    ! grep -Eq '^(execute|found|joined-found):' "$LOG" || fail "unchanged Found batch dispatched write"
)
(
    BOUND_GUI=1; AUTO_SAVED=1
    OLD=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    AUTO_ID=$ID
    shared_apply_inspect_service() {
        printf '%s\n' "${AUTO_OWNER:-committed $OLD strategies}"
    }
    extra_resources_block_pending_start_service() {
        echo extra >> "$LOG"
        [ "${AUTO_FAULT:-}" != extra ]
    }
    wan_first_service() {
        echo wan >> "$LOG"
        [ "$1" = require ] && [ "${AUTO_FAULT:-}" != wan ]
    }
    shared_apply_saved_start_public_service() {
        echo "saved-start:$1:$2" >> "$LOG"
        [ "$#" -eq 2 ] && [ "$1" = "$OLD" ] && [ "$2" = "$ID" ] || return 69
        [ "${AUTO_FAULT:-}" != physical ] || return 70
        printf 'native-common-boot=%s\n' "${AUTO_REPLY:-$ID}"
    }
    check 0 strategies c2FmZQ
    [ "$(cat "$TMP/response")" = "$(printf 'apply-decision=START\napplied-id=%s' "$ID")" ] ||
        fail "STOPPED Auto Apply receipt"
    [ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply guard:common-bound-list-stopped-stage guard:common-bound-stopped-stage build:c2FmZQ:bound-stopped-gui extra wan saved-start:$OLD:$ID " ] ||
        fail "STOPPED Auto did not use original saved Start"
    for AUTO_FAULT in extra wan physical; do
        case "$AUTO_FAULT" in extra) expected=69 ;; wan) expected=1 ;; physical) expected=70 ;; esac
        check "$expected" strategies c2FmZQ
        [ ! -s "$TMP/response" ] || fail "STOPPED Auto false success"
        ! grep -Eq '^(execute|source|found):' "$LOG" || fail "STOPPED Auto fallback"
        [ "$(grep -c '^saved-start:' "$LOG" || true)" -le 1 ] || fail "STOPPED Auto retried"
    done
    AUTO_FAULT=; AUTO_REPLY=$OLD
    check 70 strategies c2FmZQ
    [ ! -s "$TMP/response" ] || fail "wrong saved Start receipt"
    AUTO_REPLY=; AUTO_ID=$OLD
    check 69 strategies c2FmZQ
    ! grep -q '^saved-start:' "$LOG" || fail "reused generation accepted"
    AUTO_ID=$ID; AUTO_OWNER="committed $OLD voice"
    check 69 strategies c2FmZQ
    ! grep -q '^saved-start:' "$LOG" || fail "foreign owner accepted"
    AUTO_OWNER=
    check 69 voice c2FmZQ
    ! grep -q '^saved-start:' "$LOG" || fail "Voice saved Auto route accepted"
    # Retired disable must select only original STOPPED transaction.
    AUTO_SAVED=0; RETIRED_DISABLE=1
    shared_apply_original_source_gate() {
        echo "source:$1:$2" >> "$LOG"
        [ "$#" -eq 2 ] && [ "$1" = "$ID" ] &&
            [ "$2" = --bound-retired-disable-apply ] || return 69
        [ "${DISABLE_FAIL:-0}" = 0 ] || return 70
        printf 'apply-decision=SAVE_ONLY\napplied-id=%s\n' "$ID"
    }
    check 0 strategies c2FmZQ
    [ "$(cat "$TMP/response")" = "$(printf 'apply-decision=SAVE_ONLY\napplied-id=%s' "$ID")" ] ||
        fail "retired disable receipt"
    grep -Fqx "source:$ID:--bound-retired-disable-apply" "$LOG" || fail "retired disable dispatcher"
    ! grep -Eq '^(execute|found|saved-start):' "$LOG" || fail "retired disable fallback"
    DISABLE_FAIL=1
    check 70 strategies c2FmZQ
    [ ! -s "$TMP/response" ] || fail "retired disable false success"
    ! grep -Eq '^(execute|found|saved-start):' "$LOG" || fail "retired disable failure fallback"
    check 69 voice c2FmZQ
    ! grep -Eq '^(execute|source|found|saved-start):' "$LOG" || fail "retired disable Voice admission"
    RETIRED_DISABLE=0; RETIRED_ENABLE=1; DISABLE_FAIL=0
    shared_apply_original_source_gate() {
        echo "source:$1:$2" >> "$LOG"
        [ "$#" -eq 2 ] && [ "$1" = "$ID" ] &&
            [ "$2" = --bound-retired-enable-apply ] || return 69
        [ "${ENABLE_FAIL:-0}" = 0 ] || return 70
        printf 'apply-decision=START\napplied-id=%s\n' "$ID"
    }
    check 0 strategies c2FmZQ
    [ "$(cat "$TMP/response")" = "$(printf 'apply-decision=START\napplied-id=%s' "$ID")" ] ||
        fail "retired enable receipt"
    grep -Fqx "source:$ID:--bound-retired-enable-apply" "$LOG" || fail "retired enable dispatcher"
    ! grep -Eq '^(execute|found|saved-start):' "$LOG" || fail "retired enable fallback"
    ENABLE_FAIL=1
    check 70 strategies c2FmZQ
    [ ! -s "$TMP/response" ] || fail "retired enable false success"
    ! grep -Eq '^(execute|found|saved-start):' "$LOG" || fail "retired enable failure fallback"
    ENABLE_FAIL=0; AUTO_FAULT=extra
    check 69 strategies c2FmZQ
    ! grep -Eq '^(execute|source|found|saved-start):' "$LOG" || fail "retired enable pending Extra Resources"
    AUTO_FAULT=
    check 69 voice c2FmZQ
    ! grep -Eq '^(execute|source|found|saved-start):' "$LOG" || fail "retired enable Voice admission"
    RETIRED_ENABLE=0
    # Existing disabled Found path retains its ordinary prepared receipt.
    AUTO_SAVED=0
    check 0 strategies c2FmZQ
    grep -Fqx "execute:$ID:strategies" "$LOG" || fail "disabled Found path lost"
    ! grep -q '^saved-start:' "$LOG" || fail "ordinary prepared candidate started"
)
# Exercise the exact detached build selector separately from the mocked
# public runner. Replace only the fixed PHP executable in this source-only
# harness; the production native gate and original stage stay untouched.
(
    cat > "$TMP/php-stage" <<'STAGE'
#!/bin/sh
[ "$#" -eq 3 ] && [ "$2" = stage ] && [ "$3" = c2FmZQ ] || exit 69
printf 'stage\n' >> "$LOG"
printf 'prepared-id=%s\n' "$ID"
STAGE
    chmod 700 "$TMP/php-stage"
    export LOG ID
    SCRIPT_DIR="$TMP"
    sed -n '/^shared_apply_build_service()$/,/^}$/p' "$SOURCE" |
        sed "s@/usr/local/bin/php@$TMP/php-stage@g" > "$TMP/build.sh"
    sh -n "$TMP/build.sh" || fail "stopped GUI build syntax"
    . "$TMP/build.sh"
    preflight_shared_apply_journal() {
        echo "guard:$1" >> "$LOG"
        case "$1" in
            common-bound-stopped-stage) return 0 ;;
            common-bound-prepare)
                [ "$2" = "$ID" ] && [ "$CHOICE" = found ] ;;
            common-bound-retired-disable-build)
                [ "$2" = "$ID" ] || return 69
                case "$CHOICE" in
                    disable) echo bound-retired-disable-build=qualified ;;
                    disable-malformed) echo unexpected ;;
                    *) return 69 ;;
                esac ;;
            common-bound-retired-enable-build)
                [ "$2" = "$ID" ] || return 69
                case "$CHOICE" in
                    enable) echo bound-retired-enable-build=qualified ;;
                    enable-malformed) echo unexpected ;;
                    *) return 69 ;;
                esac ;;
            common-bound-saved-start-build)
                [ "$2" = "$ID" ] || return 69
                case "$CHOICE" in
                    auto) echo bound-saved-start-build=qualified ;;
                    malformed) echo unexpected ;;
                    *) return 69 ;;
                esac ;;
            common-bound-changed-auto-build)
                [ "$2" = "$ID" ] || return 69
                case "$CHOICE" in
                    schedule) echo bound-changed-auto-build=qualified ;;
                    schedule-malformed) echo unexpected ;;
                    *) return 69 ;;
                esac ;;
            *) return 69 ;;
        esac
    }
    shared_apply_prepare_service() {
        echo "prepare:$1" >> "$LOG"
        [ "$1" = "$ID" ] || return 69
        if [ "$CHOICE" = found ]; then
            [ "$#" -eq 1 ] || return 69
        elif [ "$CHOICE" = disable ]; then
            [ "$#" -eq 2 ] && [ "$2" = bound-retired-disable ] || return 69
        elif [ "$CHOICE" = enable ]; then
            [ "$#" -eq 2 ] && [ "$2" = bound-retired-enable ] || return 69
        else
            return 69
        fi
        _shared_prepare_receipt="prepared-id=$1"
    }
    for CHOICE in auto found disable enable schedule schedule-malformed changed malformed disable-malformed enable-malformed; do
        : > "$LOG"
        set +e
        shared_apply_build_service c2FmZQ bound-stopped-gui > "$TMP/build-reply"
        code=$?
        set -e
        case "$CHOICE" in
            auto)
                [ "$code" = 0 ] && [ "$_shared_build_receipt" = "saved-start-id=$ID" ] &&
                    [ "$(cat "$TMP/build-reply")" = "$_shared_build_receipt" ] ||
                    fail "exact saved Auto build not selected"
                ! grep -q '^prepare:' "$LOG" || fail "saved Auto prepared twice" ;;
            schedule)
                [ "$code" = 0 ] && [ "$_shared_build_receipt" = "changed-auto-id=$ID" ] &&
                    [ "$(cat "$TMP/build-reply")" = "$_shared_build_receipt" ] ||
                    fail "exact changed schedule Auto build not selected"
                ! grep -q '^prepare:' "$LOG" || fail "changed Auto prepared twice" ;;
            found)
                [ "$code" = 0 ] && [ "$_shared_build_receipt" = "prepared-id=$ID" ] &&
                    grep -Fqx "prepare:$ID" "$LOG" ||
                    fail "disabled Found prepare not preserved"
                ! grep -q '^guard:common-bound-saved-start-build' "$LOG" ||
                    fail "Found attempted saved Start" ;;
            disable)
                [ "$code" = 0 ] && [ "$_shared_build_receipt" = "retired-disable-id=$ID" ] &&
                    grep -Fqx "prepare:$ID" "$LOG" ||
                    fail "retired disabled build not selected"
                ! grep -q '^guard:common-bound-saved-start-build' "$LOG" ||
                    fail "retired disable attempted saved Start" ;;
            enable)
                [ "$code" = 0 ] && [ "$_shared_build_receipt" = "retired-enable-id=$ID" ] &&
                    grep -Fqx "prepare:$ID" "$LOG" ||
                    fail "retired enabled build not selected"
                ! grep -q '^guard:common-bound-saved-start-build' "$LOG" ||
                    fail "retired enable attempted saved Start" ;;
            *)
                [ "$code" = 69 ] && [ ! -s "$TMP/build-reply" ] ||
                    fail "changed or malformed Auto accepted"
                ! grep -q '^prepare:' "$LOG" || fail "refused Auto prepared" ;;
        esac
        [ "$(grep -cx stage "$LOG")" = 1 ] || fail "GUI restaged"
    done
)
(
    shared_apply_changed_auto_service() {
        echo "changed-auto:$1" >> "$LOG"
        [ "$1" = "$ID" ] || return 69
        [ "${CHANGED_FAIL:-0}" = 0 ] || return 70
        printf 'apply-decision=START\napplied-id=%s\n' "$1"
    }
    GUARD_OK=0; BUILD_OK=1; BOUND_GUI=1; AUTO_CHANGED=1
    check 0 strategies c2FmZQ
    [ "$(grep -c '^changed-auto:' "$LOG")" = 1 ] &&
        ! grep -q '^execute:' "$LOG" || fail "changed Auto fell through or executed twice"
    [ "$(cat "$TMP/response")" = "$(printf 'apply-decision=START\napplied-id=%s' "$ID")" ] ||
        fail "changed Auto START receipt"
    CHANGED_FAIL=1
    check 70 strategies c2FmZQ
    [ "$(grep -c '^changed-auto:' "$LOG")" = 1 ] &&
        ! grep -q '^execute:' "$LOG" && [ ! -s "$TMP/response" ] ||
        fail "failed changed Auto fallback or false success"
)
GUARD_OK=1; BUILD_OK=1; BUILD_REFUSED=1
check 0 voice c2FmZQ
[ "$(cat "$TMP/response")" = 'preflight-rejected=candidate' ] ||
    fail "a native rejected candidate was incorrectly reported as an unknown Apply"
[ "$(tr '\n' ' ' < "$LOG")" = 'guard:common-apply build:c2FmZQ ' ] ||
    fail "preflight rejection started runtime mutation"
BUILD_REFUSED=0; BUILD_OK=0
check 69 voice c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = 'guard:common-apply build:c2FmZQ ' ] ||
    fail "failed build entered native Config save"
BUILD_OK=1; EXECUTE_OK=0
check 70 voice c2FmZQ
[ "$(tr '\n' ' ' < "$LOG")" = "guard:common-apply build:c2FmZQ execute:$ID:voice " ] ||
    fail "failed runtime concealed"
EXECUTE_OK=1
FOUND_PENDING=1
check 0 strategies c2FmZQ
[ "$(cat "$LOG")" = "recover:$ID" ] || fail "pending found Apply submitted another request"
grep -Fqx "apply-recovered=$ID" "$TMP/response" || fail "recovery receipt missing"
FOUND_PENDING=0
check 64 other c2FmZQ
[ ! -s "$LOG" ] || fail "unknown page started mutation"
check 64 voice ''
[ ! -s "$LOG" ] || fail "blank request started mutation"
grep -Fq 'shared_apply_run_service' "$SOURCE" || fail "production native runner missing"
grep -Fq 'shared-apply-run)' "$SOURCE" || fail "native dispatch missing"
grep -Fq 'shared-apply-run)' "$SOURCE" || fail "FD9 entry missing"
ACTIONS="$ROOT/src/opnsense/service/conf/actions.d/actions_zapret.conf"
grep -A 5 '^\[shared_apply\]$' "$ACTIONS" | grep -Fq 'parameters:%s %s' ||
    fail "single native configd Apply action missing"
# Compatibility configctl names must reuse the canonical shared owner and
# root PHP model envelope, not the old request-marker toggle/reconfigure.
grep -Fq 'telegram_voice_compat_apply_service()' "$SOURCE" ||
    fail "Telegram compatibility does not use shared native Apply"
grep -Fq 'shared_apply_run_service voice "$_compat_encoded"' "$SOURCE" ||
    fail "Telegram compatibility uses a second runtime writer"
grep -Fq 'shared_apply_request.php" telegram-envelope' "$SOURCE" ||
    fail "Telegram adapter ignores the saved native Config baseline"
grep -Fq 'telegram_voice_native_status_service()' "$SOURCE" ||
    fail "Telegram status still reports only hardcoded PoC profile"
grep -Fq 'shared_apply_request.php" telegram-saved' "$SOURCE" ||
    fail "Telegram status uses old marker as saved preference"
# Public Telegram status and common Voice inspection must use the SAME
# original FD9 dispatch as lifecycle. Verify the dispatch arm and its
# lock call, not an obsolete assumption that no newer action may appear
# between reconfigure and telegram-voice-status.
awk '
    index($0, "start|stop|restart|reconfigure|") &&
    index($0, "|telegram-voice-status|native-voice-lifecycle-inspect|") {
        if (getline > 0 &&
            index($0, "service_with_lifecycle_lock") &&
            index($0, "LIFECYCLE_LOCK_TIMEOUT")) matched = 1
    }
    END { exit !matched }
' "$SOURCE" || fail "compatibility status must own original FD9"
# Verify the actual release finalizer, not a mock of its implementation.
sed -n '/^shared_apply_finalize_release_modes()$/,/^}$/p' "$SOURCE" > "$TMP/release-modes.sh"
[ -s "$TMP/release-modes.sh" ] || fail "common runtime mode finalizer missing"
sh -n "$TMP/release-modes.sh" || fail "common runtime mode finalizer syntax"
. "$TMP/release-modes.sh"
common_set_directory_mode() { [ -d "$1" ] && chmod "$2" "$1"; }
validator_validate_runtime_modes() {
    [ "$(find "$1" -prune -perm 755 -print)" = "$1" ] &&
    [ -d "$1/managed" ] &&
    [ "$(find "$1/managed" -prune -perm 755 -print)" = "$1/managed" ]
}
mkdir -p "$TMP/private/release/managed"
chmod 0700 "$TMP/private" "$TMP/private/release"
chmod 0755 "$TMP/private/release/managed"
shared_apply_finalize_release_modes "$TMP/private/release" ||
    fail "native candidate runtime still has private 0700 mode"
[ "$(find "$TMP/private" -prune -perm 700 -print)" = "$TMP/private" ] ||
    fail "candidate workspace must remain private 0700"
[ "$(find "$TMP/private/release" -prune -perm 755 -print)" = "$TMP/private/release" ] ||
    fail "release mode must be 0755"
ln -s release "$TMP/private/symlink"
if shared_apply_finalize_release_modes "$TMP/private/symlink"; then
    fail "symlink candidate was accepted"
fi
chmod 0700 "$TMP/private/release/managed"
if shared_apply_finalize_release_modes "$TMP/private/release"; then
    fail "managed directory validator was bypassed"
fi
sed -n '/^shared_apply_prepare_service()$/,/^}$/p' "$SOURCE" > "$TMP/prepare.sh"
awk '/orchestrator_build_release / { build=NR }
     /_shared_auto_digest=\$\(/ { digest=NR }
     /shared_apply_original_source_gate "\$1" "\$_shared_auto_digest" \|\|/ { auto_gate=NR }
     /shared_apply_original_source_gate "\$1" \|\|/ { nonauto_gate=NR }
     /shared_apply_finalize_release_modes "\$_shared_work\/release"/ { modes=NR }
     /shared_apply_bundle_service seal / { seal=NR }
     /shared_apply_original_source_gate "\$1" "\$_shared_auto_digest" --sealed/ { final_auto=NR }
     /shared_apply_original_source_gate "\$1" --sealed/ { final_nonautos=NR }
     END { exit !(build > 0 && digest > build && auto_gate > digest &&
                  nonauto_gate > auto_gate && modes > nonauto_gate &&
                  seal > modes && final_auto > seal &&
                  final_nonautos > final_auto) }' "$TMP/prepare.sh" ||
    fail "original source gate preseal and postseal must bracket original promotion/seal"

# Stream the original shell scalars through the installed gate, without
# generating a second file-backed Config or passing user data in argv.
sed -n '/^shared_apply_original_source_gate()$/,/^}$/p' "$SOURCE" > "$TMP/source-gate.sh"
sh -n "$TMP/source-gate.sh" || fail "source gate shell syntax"
. "$TMP/source-gate.sh"
cat > "$TMP/source-gate-python-stub" <<EOF
#!/bin/sh
cat > "$TMP/source-gate.stdin"
EOF
chmod 0755 "$TMP/source-gate-python-stub"
BACKEND_DIR="$ROOT/src/opnsense/scripts/OPNsense/Zapret/backend"
PYTHON_RUNTIME="$TMP/source-gate-python-stub"
TRAFFIC_ARGS='--filter-tcp=443
--lua-desync=fake'
YOUTUBE_DOMAINS='youtube.com'
USER_DOMAINS='example.org'
TELEGRAM_IPS='91.108.13.10'
DISCORD_IPS=''
X_IPS=''
SIP_IPS=''
CUSTOM_IPS=''
EXCLUDE_DOMAINS='ads.example.org'
EXCLUDE_IPSET='203.0.113.0/24'
HOSTLIST_MODE='list'
DIVERT_PORT='989'
WAN_IF='opt0'
shared_apply_original_source_gate "$ID" || fail "same-operation source gate pipe failed"
shared_apply_original_source_gate "$ID" "$(printf '%064d' 0)" ||
    fail "same-operation Auto source digest forwarding failed"
shared_apply_original_source_gate "$ID" --sealed ||
    fail "same-operation sealed nonauto source forwarding failed"
shared_apply_original_source_gate "$ID" "$(printf '%064d' 0)" --sealed ||
    fail "same-operation sealed Auto source forwarding failed"
python3 - "$TMP/source-gate.stdin" <<'PY'
import pathlib, sys
data = pathlib.Path(sys.argv[1]).read_bytes()
assert data.endswith(b'\x00')
fields = data[:-1].split(b'\x00')
assert len(fields) == 14, len(fields)
assert fields[0] == b'S10C2B1_ORIGINAL_INPUT_V1'
assert fields[1] == b'--filter-tcp=443\n--lua-desync=fake'
assert fields[2] == b'youtube.com' and fields[3] == b'example.org'
assert fields[10] == b'203.0.113.0/24'
assert fields[11:] == [b'list', b'989', b'opt0']
PY
echo 'PASS: original-FD9 one-request shared Voice/Strategies transaction, source gate and configd action'
# Execute the actual sealed RUNNING Found transport, not only its selector.
(
    # Portable source fixture: retain the exact production jq predicates;
    # only resolve the executable through the runner PATH instead of FreeBSD.
    sed -n '/^shared_apply_execute_bound_found_service()$/,/^}$/p' "$SOURCE" |
        sed 's|/usr/local/bin/jq|jq|g' > "$TMP/bound-found.sh"
    . "$TMP/bound-found.sh"
    _shared_run_page=strategies
    _shared_prepare_receipt="prepared-id=$ID"
    _shared_run_encoded=fixture
    CANDIDATE=$(printf '%064d' 1)
    mkdir -p "$TMP/sealed/release"
    shared_apply_workspace() { printf '%s\n' "$TMP/sealed"; }
    preflight_shared_apply_journal() {
        printf 'guard:%s\n' "$1" >> "$TMP/found-route"
        case "$1" in
            common-bound-list-running-stage) [ "$#" -eq 1 ] ;;
            common-bound-start) [ "$2" = "$ID" ] && [ "$3" = strategies ] && [ "$FAULT" != running ] && echo bound-start=running ;;
            *) return 69 ;;
        esac
    }
    shared_apply_bundle_service() { [ "$1:$2" = "verify:$ID" ]; }
    shared_apply_original_source_gate() { [ "$1:$2" = "$ID:--sealed" ]; }
    shared_apply_json_field() { jq -er "$1"; }
    shared_apply_native_config() {
        [ "$2:$3" = "$ID:strategies" ] || return 69
        printf 'config:%s\n' "$1" >> "$TMP/found-route"
        case "$1" in
            preflight) printf '{"enabled":"1","candidate":"%s"}\n' "$CANDIDATE" ;;
            found-bound-save)
                [ "$4" = 1 ] || return 69
                cat > "$TMP/found-frame"
                [ "$FAULT" != save ] || return 70
                printf '{"result":"found-config-saved-nonterminal","snapshot":"%s","applied":false,"commit_authorized":false,"requires_review":false}\n' "$CANDIDATE" ;;
            found-bound-finish)
                if [ "$FAULT" = mode ]; then printf '{"result":"committed","mode":"0"}\n';
                else printf '{"result":"committed","mode":"1"}\n'; fi ;;
            saved) printf '{"result":"committed","enabled":"1","snapshot":"%s"}\n' "$CANDIDATE" ;;
            *) return 69 ;;
        esac
    }
    for FAULT in none save mode running; do
        : > "$TMP/found-route"
        rc=0
        result=$(shared_apply_execute_bound_found_service "$ID" 1) || rc=$?
        if [ "$FAULT" = none ]; then
            [ "$rc" -eq 0 ] && [ "$result" = "apply-decision=RESTART
applied-id=$ID" ] || fail 'RUNNING Found transport receipt'
            cmp "$TMP/found-frame" "$TMP/source-gate.stdin" || fail 'RUNNING Found original NUL frame changed'
            [ "$(cat "$TMP/found-route")" = 'guard:common-bound-list-running-stage
config:preflight
config:found-bound-save
config:found-bound-finish
config:saved
guard:common-bound-start' ] || fail 'RUNNING Found transport order'
        else
            [ "$rc" -eq 70 ] && [ -z "$result" ] || fail "RUNNING Found accepted $FAULT"
            if [ "$FAULT" = save ]; then
                ! grep -q 'config:found-bound-finish' "$TMP/found-route" || fail 'save refusal reached finish'
            elif [ "$FAULT" = mode ]; then
                ! grep -q 'config:saved' "$TMP/found-route" || fail 'wrong mode reached saved readback'
            fi
        fi
    done
)
echo 'S14_JOINED_RUNNING_FOUND_TRANSPORT_SOURCE=PASS'
