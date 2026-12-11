#!/usr/bin/env python3
"""S13: the actual Auto Restart tick selects the accepted original FD9 bound route.

Extract the real production shell body, replacing ONLY the native PHP command
with a fixed inert preference stub. No lock, Config, engine, or IPFW access.
The real native changed-Apply/due-tick path is in the disposable OPNsense test.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
GEN = "a" * 32
NEW = "b" * 32


def require(ok: bool, label: str) -> None:
    if not ok:
        raise RuntimeError("S13_AUTO_RESTART_REFUSED:" + label)


def main():
    source = SOURCE.read_text()
    before = "shared_apply_auto_restart_tick_service()\n{"
    after = "\n# One indivisible FD9 entrypoint"
    require(source.count(before) == 1, "NO_UNIQUE_SCHEDULER_HELPER")
    block = source.split(before, 1)[1].split(after, 1)[0]
    require(block.endswith("}\n"), "SCHEDULER_BODY_NOT_EXTRACTABLE")
    body = before + block
    original_php = ("/usr/local/bin/php \\\n"
                    '        "$SCRIPT_DIR/shared_apply_config.php" auto-restart')
    require(body.count(original_php) == 1 and
            body.count('[ -x /usr/local/bin/php ]') == 1,
            "NO_UNIQUE_NATIVE_PREFERENCE_BRIDGE")
    # This is a source-extracted shell harness only; leave production untouched.
    body = body.replace(original_php, "auto_restart_inert_preference")
    body = body.replace('[ -x /usr/local/bin/php ]', '[ -x /bin/sh ]')
    require('shared_apply_restart_service "$_auto_restart_owner"' in body and
            'ordinary_service_owner_service terminal' in body and
            'committed\\ *\\ strategies|committed\\ *\\ voice)' in body and
            '[ "$(shared_apply_status_observe_service)" = ready ]' in body,
            "SCHEDULED_BOUND_ROUTE_OR_READINESS_MISSING")
    require('service_with_lifecycle_lock' not in body and
            'launcher_start' not in body and 'launcher_stop' not in body and
            'operator-force' not in body, "SCHEDULER_SECOND_ACTUATOR_OR_FORCE")

    # Exercise the actual common restart selection, not an imitation.
    selector = "ordinary_service_owner_service()\n{"
    helper = "shared_apply_restart_service()\n{"
    body = (selector + source.split(selector, 1)[1].split("\n}\n", 1)[0] + "\n}\n" +
            helper + source.split(helper, 1)[1].split("\n}\n", 1)[0] + "\n}\n" + body)

    harness = r'''
shared_apply_has_record_service() { [ "$OWNER" != absent ]; }
shared_apply_inspect_service() {
    case "$OWNER" in
        strategies|strategies-unbound) printf 'committed %s strategies\n' "$GEN" ;;
        voice|voice-auto) printf 'committed %s voice\n' "$GEN" ;;
        none|restored) printf '%s\n' "$OWNER" ;;
        foreign) printf 'committed %s unknown\n' "$GEN" ;;
        pending) printf 'activating %s strategies\n' "$GEN" ;;
        *) return 69 ;;
    esac
}
auto_restart_inert_preference() {
    [ "$FAIL" != pref ] || return 69
    printf '%s\n' "$PREF"
}
shared_apply_status_observe_service() {
    [ "$FAIL" != status ] || return 69
    printf '%s\n' "$STATE"
}
extra_resources_block_pending_start_service() {
    [ "$FAIL" != pending ] || return 69
}
wan_first_service() {
    [ "$1" = require ] || return 64
    [ "$FAIL" != wan ] || return 69
    printf '%s\n' wan >>"$LOG"
}
shared_apply_restart_bound_service() {
    [ "$1" = "committed $GEN strategies" ] || return 69
    printf '%s\n' bound >>"$LOG"
    [ "$FAIL" != bound ] || return 70
    printf 'native-common-stopped=%s\nnative-common-boot=%s\n' "$GEN" "$NEW"
}
preflight_shared_apply_journal() { [ "$1" = common-apply ] && [ "$OWNER" != strategies ]; }
shared_apply_native_config() {
    [ "$1" = saved ] && [ "$2" = "$GEN" ] || return 69
    [ "$FAIL" != config ] || return 69
    printf '%s\n' '{"result":"committed","enabled":"1"}'
}
shared_apply_json_field() {
    cat >/dev/null
    case "$1" in
        *'.enabled'*) [ "$FAIL" != disabled ] && printf '1\n' ;;
        *'.result'*) [ "$FAIL" != stale ] && printf 'committed\n' ;;
        *'.snapshot'*) printf '%s\n' "$DIGEST" ;;
        *'.candidate.hostlist.mode'*) [ "$OWNER" = voice-auto ] && printf 'auto\n' || printf 'list\n' ;;
        *) return 69 ;;
    esac
}
shared_apply_bundle_service() { [ "$1:$2" = "verify:$GEN" ]; }
shared_apply_workspace() { printf '%s\n' "$WORK"; }
shared_apply_restart_unchanged_service() {
    [ "$2:$3" = "$WORK/release:$DIGEST" ] || return 69
    printf '%s\n' transaction >>"$LOG"
    [ "$FAIL" != transaction ] || return 70
    printf 'unchanged-restart=%s\n' "$NEW"
}
shared_apply_stop_service() {
    case "$1" in
        "committed $GEN voice") page=voice ;;
        "committed $GEN strategies") page=strategies ;;
        *) return 69 ;;
    esac
    printf '%s-stop\n' "$page" >>"$LOG"
    [ "$FAIL" != stop ] || return 70
    [ "$FAIL" = stop-drift ] || STATE=stopped
    printf '%s-stopped=%s\n' "$page" "$GEN"
}
shared_apply_boot_service() {
    case "$1" in
        "committed $GEN voice") page=voice ;;
        "committed $GEN strategies") page=strategies ;;
        *) return 69 ;;
    esac
    printf '%s-boot\n' "$page" >>"$LOG"
    [ "$FAIL" != boot ] || return 70
    [ "$FAIL" = boot-drift ] || STATE=ready
    printf '%s-boot=%s\n' "$page" "$NEW"
}
'''
    with tempfile.TemporaryDirectory(prefix="s13-auto-inert-") as tmp:
        log = Path(tmp) / "actions.log"
        work = Path(tmp) / "work"
        work.mkdir()
        (work / "plan.json").write_text("{}")
        digest = "c" * 64
        success_strategies = [
            "native-common-stopped=" + GEN,
            "native-common-boot=" + NEW,
            "auto-restart=completed",
        ]
        success_voice = [
            "voice-stopped=" + GEN,
            "voice-boot=" + NEW,
            "auto-restart=completed",
        ]
        cases = [
            ("strategies", "1:daily", "daily", "ready", "", 0,
             ["wan", "bound"], success_strategies),
            ("voice", "1:daily", "daily", "ready", "", 0,
             ["wan", "wan", "transaction"], ["unchanged-restart=" + NEW, "auto-restart=completed"]),
            ("strategies-unbound", "1:daily", "daily", "ready", "", 0,
             ["wan", "wan", "transaction"], ["unchanged-restart=" + NEW, "auto-restart=completed"]),
            ("voice-auto", "1:daily", "daily", "ready", "", 0,
             ["wan", "wan", "voice-stop", "voice-boot"], success_voice),
            ("voice", "1:daily", "daily", "ready", "transaction", 70,
             ["wan", "wan", "transaction"], []),
            ("voice", "1:daily", "daily", "stopped", "", 0, [], ["auto-restart=stopped"]),
            ("strategies-unbound", "1:daily", "daily", "stopped", "", 0, [], ["auto-restart=stopped"]),
            ("voice", "1:daily", "daily", "ready", "disabled", 70, ["wan"], []),
            ("voice", "1:daily", "daily", "ready", "stale", 70, ["wan"], []),
            ("voice", "1:daily", "daily", "ready", "config", 70, ["wan"], []),
            ("voice-auto", "1:daily", "daily", "ready", "stop-drift", 70,
             ["wan", "wan", "voice-stop"], ["voice-stopped=" + GEN]),
            ("voice-auto", "1:daily", "daily", "ready", "boot-drift", 70,
             ["wan", "wan", "voice-stop", "voice-boot"], ["voice-stopped=" + GEN, "voice-boot=" + NEW]),
            ("strategies", "1:daily", "hourly", "ready", "", 0, [],
             ["auto-restart=not-due"]),
            ("strategies", "0:daily", "daily", "ready", "", 0, [],
             ["auto-restart=disabled"]),
            ("strategies", "1:off", "daily", "ready", "", 0, [],
             ["auto-restart=disabled"]),
            ("strategies", "1:daily", "daily", "stopped", "", 0, [],
             ["auto-restart=stopped"]),
            ("absent", "1:daily", "daily", "ready", "", 0, [],
             ["auto-restart=inactive"]),
            ("none", "1:daily", "daily", "ready", "", 0, [],
             ["auto-restart=inactive"]),
            ("pending", "1:daily", "daily", "ready", "", 69, [], []),
            ("foreign", "1:daily", "daily", "ready", "", 69, ["wan"], []),
            ("strategies", "1:daily", "daily", "untrusted", "", 69, [], []),
            ("strategies", "1:daily", "daily", "ready", "pending", 69, [], []),
            ("strategies", "1:daily", "daily", "ready", "wan", 69, [], []),
            ("strategies", "1:daily", "daily", "ready", "bound", 70,
             ["wan", "bound"], []),
            ("voice-auto", "1:daily", "daily", "ready", "stop", 70,
             ["wan", "wan", "voice-stop"], []),
            ("voice-auto", "1:daily", "daily", "ready", "boot", 70,
             ["wan", "wan", "voice-stop", "voice-boot"], ["voice-stopped=" + GEN]),
            ("strategies", "1:daily", "daily", "ready", "pref", 69, [], []),
            ("strategies", "1:daily", "weekly", "ready", "", 0, [],
             ["auto-restart=not-due"]),
            ("strategies", "1:daily", "bad-interval", "ready", "", 64, [], []),
        ]
        for idx, (owner, pref, due, state, failure, rc, called, expected) in enumerate(cases):
            log.write_text("")
            env = {**os.environ, "GEN": GEN, "NEW": NEW, "OWNER": owner,
                   "PREF": pref, "STATE": state, "FAIL": failure, "LOG": str(log),
                   "WORK": str(work), "DIGEST": digest}
            cmd = body + "\n" + harness + '\nshared_apply_auto_restart_tick_service "$DUE"\n'
            result = subprocess.run(["/bin/sh"], input=cmd, text=True,
                                    capture_output=True, timeout=8,
                                    env={**env, "DUE": due}, check=False)
            require(result.returncode == rc and
                    log.read_text().splitlines() == called and
                    result.stdout.splitlines() == expected and
                    not result.stderr,
                    "CASE_" + str(idx) + "_" + owner + "_" + failure +
                    ":" + repr((result.returncode, result.stdout[-200:],
                                result.stderr[-200:], log.read_text())))
    print("S13_AUTO_RESTART_BOUND_CALLER_SOURCE=PASS")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2)
