#!/bin/sh
# Exercise the exact public stopped receipt and recovery dispatcher, no native mutations.
set -eu
ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT HUP INT TERM
SOURCE=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)/src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh
for fn in shared_apply_finish_stopped_choice_service shared_apply_original_source_gate shared_apply_recover_running_service; do
    sed -n "/^${fn}()$/,/^}$/p" "$SOURCE" >> "$ROOT/dispatch.sh"
done
sh -n "$ROOT/dispatch.sh"
. "$ROOT/dispatch.sh"
OLD=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
NEW=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
FOREIGN=cccccccccccccccccccccccccccccccc
LOG="$ROOT/calls"
fail() { echo "S13_STOPPED_RECEIPT_REFUSED=$1" >&2; exit 1; }
shared_apply_inspect_service() {
    cat "$ROOT/owner"
}
preflight_shared_apply_journal() {
    [ "$1:$2:$3" = "common-bound-inert-saved-state:$NEW:strategies" ] || return 69
    printf 'bound-inert-saved=%s\n' "$STATE"
}
shared_apply_boot_service() {
    echo unexpected-boot >> "$LOG"
    return 70
}
for MODE in START SAVE_ONLY; do
    for CASE in ok wrong-state wrong-id wrong-owner private-start; do
        : > "$LOG"
        printf 'committed %s strategies\n' "$NEW" > "$ROOT/owner"
        case "$MODE:$CASE" in
            START:wrong-state) STATE=on-stopped ;;
            START:*) STATE=on-running ;;
            SAVE_ONLY:wrong-state) STATE=on-running ;;
            *) STATE=off-stopped ;;
        esac
        RECEIPT=$(printf 'apply-decision=%s\napplied-id=%s' "$MODE" "$NEW")
        case "$CASE" in
            wrong-id) RECEIPT=$(printf 'apply-decision=%s\napplied-id=%s' "$MODE" "$FOREIGN") ;;
            wrong-owner) printf 'committed %s strategies\n' "$FOREIGN" > "$ROOT/owner" ;;
            private-start) RECEIPT="start-required=$NEW" ;;
        esac
        rc=0
        shared_apply_finish_stopped_choice_service "$NEW" "$RECEIPT" > "$ROOT/out" || rc=$?
        if [ "$CASE" = ok ]; then
            [ "$rc" = 0 ] && [ "$(cat "$ROOT/out")" = "$RECEIPT" ] || fail "$MODE-$CASE"
        else
            [ "$rc" != 0 ] && [ ! -s "$ROOT/out" ] || fail "$MODE-$CASE"
        fi
        [ ! -s "$LOG" ] || fail unexpected-second-launch
    done
done
# Source worker failure may reconcile only its own pending WAL.
BACKEND_DIR="$ROOT"
touch "$ROOT/neutral_shared_apply_source_gate.py"
PYTHON_RUNTIME="$ROOT/python"
cat > "$PYTHON_RUNTIME" <<'PY'
#!/bin/sh
cat >/dev/null
echo ORIGINAL_SOURCE_GATE_REFUSAL=S13_STOPPED_APPLY_REFUSED >&2
exit 70
PY
chmod 700 "$PYTHON_RUNTIME"
shared_apply_recover_prepared_service() {
    [ "$1" = "prepared $NEW strategies" ] || return 69
    echo prepared >> "$LOG"
    printf 'committed %s strategies\n' "$OLD" > "$ROOT/owner"
}
shared_apply_native_config() {
    [ "$1:$2:$3" = "stopped-bound-recover:$NEW:strategies" ] || return 69
    echo recover >> "$LOG"
    case "$RECOVERY" in
        restored)
            printf 'committed %s strategies\n' "$OLD" > "$ROOT/owner"
            printf '{"result":"restored","id":"%s"}\n' "$NEW" ;;
        committed)
            printf 'committed %s strategies\n' "$NEW" > "$ROOT/owner"
            printf '{"result":"committed","id":"%s"}\n' "$NEW" ;;
        refused) return 70 ;;
        *) return 69 ;;
    esac
}
for CASE in prepared activating activated config-saved refused foreign already-committed; do
    : > "$LOG"
    RECOVERY=restored
    case "$CASE" in
        prepared) printf 'prepared %s strategies\n' "$NEW" > "$ROOT/owner"; EXPECT=prepared ;;
        activating|activated) printf 'stopped-%s %s strategies %s strategies\n' "$CASE" "$NEW" "$OLD" > "$ROOT/owner"; EXPECT=recover ;;
        config-saved) printf 'stopped-config-saved %s strategies %s strategies\n' "$NEW" "$OLD" > "$ROOT/owner"; RECOVERY=committed; EXPECT=recover ;;
        refused) printf 'stopped-activated %s strategies %s strategies\n' "$NEW" "$OLD" > "$ROOT/owner"; RECOVERY=refused; EXPECT=recover ;;
        foreign) printf 'stopped-activated %s strategies %s strategies\n' "$FOREIGN" "$OLD" > "$ROOT/owner"; EXPECT= ;;
        already-committed) printf 'committed %s strategies\n' "$NEW" > "$ROOT/owner"; EXPECT= ;;
    esac
    rc=0
    shared_apply_original_source_gate "$NEW" --bound-list-stopped-apply > "$ROOT/out" || rc=$?
    [ "$rc" = 70 ] && [ ! -s "$ROOT/out" ] &&
        [ "$(cat "$LOG")" = "$EXPECT" ] || fail "recovery-$CASE"
done
echo S13_STOPPED_APPLY_RECEIPT_SOURCE=PASS
