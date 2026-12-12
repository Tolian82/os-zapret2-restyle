#!/bin/sh
set -eu
SOURCE=${1:-$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)/src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh}
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/retired-n.XXXXXXXX")
trap 'rm -rf "$ROOT"' EXIT HUP INT TERM
ID=eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee
OWNER="committed $ID strategies"
LOG=$ROOT/log
STATE=$ROOT/state
fail(){ printf 'FAIL: %s\n' "$*" >&2; exit 1; }
for fn in shared_apply_stop_service shared_apply_boot_pending_cleanup_service shared_apply_boot_service; do
    sed -n "/^${fn}()$/,/^}$/p" "$SOURCE"
done > "$ROOT/functions.sh"
. "$ROOT/functions.sh"
shared_apply_inspect_service() {
    if [ "$(cat "$STATE")" = finished ] && [ "$FAULT" = owner ]; then
        echo "committed aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa strategies"
    else
        printf '%s\n' "$OWNER"
    fi
}
preflight_shared_apply_journal(){
    printf '%s\n' "$1" >> "$LOG"
    case "$1" in
        common-apply) return 69 ;;
        common-bound-auto-stop-cleanup-*) [ "$#:$2" = "2:$ID" ] || return 69 ;;
        common-bound-start|common-bound-inert-stop|common-bound-inert-saved-state)
            [ "$#:$2:$3" = "3:$ID:strategies" ] || return 69 ;;
        *) fail "unexpected gate: $*" ;;
    esac
    case "$1" in
        common-bound-auto-stop-cleanup-inspect)
            case "$(cat "$STATE")" in checkpoint|retired) ;; *) return 69 ;; esac
            [ "$FAULT" != inspect ] || return 69
            if [ "$FAULT" = inspect-race ] && [ "$(grep -cx common-bound-auto-stop-cleanup-inspect "$LOG")" -gt 1 ]; then return 69; fi
            if [ "$FAULT" = inspect-receipt ]; then echo unexpected; else echo native-common-stop-cleanup=inspect; fi ;;
        common-bound-auto-stop-cleanup-resume)
            case "$(cat "$STATE")" in checkpoint|retired) ;; *) return 70 ;; esac
            [ "$FAULT" != resume ] || return 70
            echo resumed > "$STATE"
            if [ "$FAULT" = resume-receipt ]; then echo unexpected; else echo native-common-stop-cleanup=resume; fi ;;
        common-bound-auto-stop-cleanup-finish)
            [ "$(cat "$STATE")" = retired ] || return 70
            [ "$FAULT" != finish ] || return 70
            echo finished > "$STATE"
            if [ "$FAULT" = finish-receipt ]; then echo unexpected; else echo native-common-stop-cleanup=finish; fi ;;
        common-bound-start)
            [ "$FAULT" != config ] || return 69
            case "$(cat "$STATE")" in finished|no-checkpoint) echo bound-start=stopped ;; *) return 69 ;; esac ;;
        *) return 69 ;;
    esac
}
shared_apply_retire_stopped_original_service(){
    echo retire >> "$LOG"
    [ "$#" = 0 ] && [ "$(cat "$STATE")" = resumed ] && [ "$FAULT" != retire ] || return 70
    echo retired > "$STATE"
}
shared_apply_saved_start_public_service(){
    echo saved-start >> "$LOG"
    [ "$#:$1" = "1:$ID" ] || return 69
    case "$(cat "$STATE")" in finished|no-checkpoint) ;; *) return 69 ;; esac
    [ "$FAULT" != saved-start ] || return 70
    echo "native-common-boot=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}
# Physical Stop and activation primitives must never be reached in this
# isolated checkpoint-only dispatch. They remain covered by native suites.
common_pidfile_read(){ fail 'PID file read in cleanup-only route'; }
supervisor_stop(){ fail 'supervisor Stop in cleanup-only route'; }
launcher_stop(){ fail 'launcher Stop in cleanup-only route'; }
shared_apply_require_tools(){ fail 'ordinary Stop in cleanup-only route'; }
apply_runtime_activate(){ fail 'unjoined activation'; }
firewall_shared_runtime(){ fail 'direct firewall mutation'; }
check(){
    verb=$1; FAULT=$2; expected=$3; init=${4:-checkpoint}
    : > "$LOG"; echo "$init" > "$STATE"
    rc=0; shared_apply_boot_service "$OWNER" "$verb" > "$ROOT/output" 2> "$ROOT/stderr" || rc=$?
    [ "$rc" = "$expected" ] || { cat "$LOG" >&2; fail "$verb/$FAULT rc=$rc expected=$expected"; }
    if [ "$expected" = 0 ]; then
        grep -Fqx 'native-common-boot=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' "$ROOT/output" || fail 'missing verified Start receipt'
        [ "$(grep -cx saved-start "$LOG")" = 1 ] || fail 'Start not unique'
        if [ "$init" = checkpoint ]; then
            [ "$(cat "$STATE")" = finished ] || fail 'Start before terminal retirement'
            [ "$(grep -Ec '^(common-bound-auto-stop-cleanup-resume|retire|common-bound-auto-stop-cleanup-finish)$' "$LOG")" = 3 ] || fail 'missing recovery stage'
            [ "$(grep -E '^(common-bound-auto-stop-cleanup-resume|retire|common-bound-auto-stop-cleanup-finish|saved-start)$' "$LOG" | tr '\n' ' ')" = 'common-bound-auto-stop-cleanup-resume retire common-bound-auto-stop-cleanup-finish saved-start ' ] || fail 'recovery ordering'
        else
            ! grep -Eq 'cleanup-(resume|finish)|^retire$' "$LOG" || fail 'no-checkpoint mutation'
        fi
    else
        [ ! -s "$ROOT/output" ] || fail 'false success receipt'
        if [ "$FAULT" != saved-start ]; then ! grep -qx saved-start "$LOG" || fail 'Start after refusal'; fi
        case "$FAULT" in
            inspect|inspect-receipt|inspect-race) ! grep -Eq 'cleanup-(resume|finish)|^retire$' "$LOG" || fail 'mutation without positive inspection';;
            resume|resume-receipt) ! grep -Eq '^retire$|cleanup-finish' "$LOG" || fail 'continued after resume refusal';;
            retire) ! grep -q cleanup-finish "$LOG" || fail 'finished failed retirement';;
        esac
    fi
    printf 'PASS %s/%s/%s rc=%s\n' "$verb" "$FAULT" "$init" "$rc"
}
for verb in start; do
    check "$verb" ok 0
    check "$verb" inspect 69
    check "$verb" inspect-receipt 70
    check "$verb" inspect-race 70
    check "$verb" resume 70
    check "$verb" resume-receipt 70
    check "$verb" retire 70
    check "$verb" finish 70
    check "$verb" finish-receipt 70
    check "$verb" owner 70
    check "$verb" config 69
    check "$verb" saved-start 70
done
# Keep the *same* outstanding checkpoint after finish failure and retry.
# The fixture models idempotent native resume/retire after completed retirement.
check start finish 70
[ "$(cat "$STATE")" = retired ] || fail 'failed finish lost checkpoint'
FAULT=ok
: > "$LOG"
rc=0; shared_apply_boot_service "$OWNER" start > "$ROOT/output" 2> "$ROOT/stderr" || rc=$?
[ "$rc" = 0 ] && [ "$(cat "$STATE")" = finished ] || fail 'retry refused'
[ "$(grep -cx saved-start "$LOG")" = 1 ] || fail 'retry Start not unique'
[ "$(grep -E '^(common-bound-auto-stop-cleanup-resume|retire|common-bound-auto-stop-cleanup-finish|saved-start)$' "$LOG" | tr '\n' ' ')" = 'common-bound-auto-stop-cleanup-resume retire common-bound-auto-stop-cleanup-finish saved-start ' ] || fail 'retry order'
printf 'PASS finish refusal followed by exact checkpoint retry\n'
check start ok 0 no-checkpoint
check reconfigure ok 69
! grep -Eq 'cleanup-(inspect|resume|finish)|^retire$' "$LOG" || fail 'reconfigure borrowed recovery'
check start inspect 69 foreign-checkpoint
! grep -Eq 'cleanup-(resume|finish)|^retire$' "$LOG" || fail 'foreign checkpoint changed'
printf 'PASS_RETIRED_N_SOURCE_ROUTING=16_CASES\n'
