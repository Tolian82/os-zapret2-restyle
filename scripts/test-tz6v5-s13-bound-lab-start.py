#!/usr/bin/env python3
"""S13: original inherited-FD9 Lab Start dispatch, exercised inertly."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
GEN = "a" * 32
NEW = "b" * 32


def need(ok, label):
    if not ok:
        raise RuntimeError("S13_BOUND_LAB_START_REFUSED:" + label)


def main():
    source = SERVICE.read_text()
    # Extract both real production functions. The C4 transition-admission
    # helper is not a stub and must not disappear from this inert dispatcher.
    beginning = "strategy_lab_authorize_transition_service()\n{"
    ending = "\nrun_strategy_lab_worker()"
    need(source.count(beginning) == 1 and source.count(ending) == 1 and
         source.count("strategy_lab_internal_dispatch()\n{") == 1,
         "NO_ORIGINAL_DISPATCH_OR_C4_INTENT_HELPER")
    body = beginning + source.split(beginning, 1)[1].split(ending, 1)[0]
    need(body.rstrip().endswith("}") and
         'shared_apply_stop_service "$_lab_owner"' in body and
         "preflight_shared_apply_journal strategy-lab-native" in body and
         'strategy_lab_authorize_transition_service start || return $?' in body and
         'strategy_lab_durable.py" authorize' in body,
         "LAB_ORIGINAL_FD9_OR_GUARDS_MISSING")
    stubs = r'''
strategy_lab_lock_owner_valid() { [ "$LOCK" = 1 ]; }
shared_apply_has_record_service() { [ "$MODE" != legacy ]; }
shared_apply_inspect_service() {
    case "$MODE" in
        strategies) printf 'committed %s strategies\n' "$GEN" ;;
        voice) printf 'committed %s voice\n' "$GEN" ;;
        none|restored) printf '%s\n' "$MODE" ;;
        broken) printf 'committed partial\n'; return 69 ;;
        invalid) printf 'activating %s strategies\n' "$GEN" ;;
        *) return 69 ;;
    esac
}
wan_first_service() {
    [ "$1" = require ] || return 64
    printf 'wan\n' >>"$LOG"
    [ "$FAIL" != wan ]
}
preflight_shared_apply_journal() {
    printf 'gate:%s\n' "$1" >>"$LOG"
    [ "$FAIL" != gate ]
}
shared_apply_boot_service() {
    if [ "$#" -eq 2 ]; then printf 'boot:start\n' >>"$LOG"
    else printf 'boot:bare\n' >>"$LOG"; fi
    case "$1" in "committed $GEN strategies"|"committed $GEN voice") ;; *) return 69 ;; esac
    case "$1:$#" in
        "committed $GEN strategies:2"|"committed $GEN voice:1") ;;
        *) return 69 ;;
    esac
    [ "$FAIL" != boot ] || return 70
    printf 'native-common-boot=%s\n' "$NEW"
}
start_service() {
    printf 'legacy-start\n' >>"$LOG"
    [ "$FAIL" != legacy ] || return 70
    printf 'native-legacy-start=1\n'
}
'''
    cases = [
        ("strategies", 1, "", False, 0,
         ["wan", "gate:strategy-lab-native", "boot:start"],
         ["native-common-boot=" + NEW]),
        ("voice", 1, "", False, 0,
         ["wan", "gate:strategy-lab-native", "boot:bare"],
         ["native-common-boot=" + NEW]),
        ("legacy", 1, "", False, 0,
         ["wan", "gate:", "legacy-start"], ["native-legacy-start=1"]),
        ("none", 1, "", False, 0,
         ["wan", "gate:", "legacy-start"], ["native-legacy-start=1"]),
        ("restored", 1, "", False, 0, ["wan", "gate:", "legacy-start"],
         ["native-legacy-start=1"]),
        ("broken", 1, "", False, 69, ["wan"], []),
        ("invalid", 1, "", False, 69, ["wan"], []),
        ("strategies", 1, "wan", False, 1, ["wan"], []),
        ("strategies", 1, "gate", False, 69,
         ["wan", "gate:strategy-lab-native"], []),
        ("strategies", 1, "boot", False, 70,
         ["wan", "gate:strategy-lab-native", "boot:start"], []),
        ("legacy", 1, "legacy", False, 70, ["wan", "gate:", "legacy-start"], []),
        ("strategies", 0, "", False, 77, [], []),
        ("strategies", 1, "", True, 69, [], []),
    ]
    with tempfile.TemporaryDirectory(prefix="s13-lab-inert-") as tmp:
        log = Path(tmp) / "actions.log"
        pkg = Path(tmp) / "operation.json"
        for idx, (mode, lock, fail, pending, rc, actions, output) in enumerate(cases):
            log.write_text("")
            if pending:
                pkg.write_text("pending")
            else:
                pkg.unlink(missing_ok=True)
            env = {**os.environ, "GEN": GEN, "NEW": NEW,
                   "MODE": mode, "LOCK": str(lock), "FAIL": fail,
                   "LOG": str(log), "PKG_UPDATE_RECORD": str(pkg)}
            result = subprocess.run(["/bin/sh"], input=stubs + body +
                                    "\nstrategy_lab_internal_dispatch strategy-lab-start\n",
                                    env=env, text=True, capture_output=True,
                                    timeout=8, check=False)
            need(result.returncode == rc and
                 log.read_text().splitlines() == actions and
                 result.stdout.splitlines() == output and
                 (not result.stderr if rc == 0 else True),
                 f"CASE_{idx}_{mode}: rc={result.returncode} "
                 f"log={log.read_text()!r} stderr={result.stderr[-120:]!r}")
    print("S13_BOUND_LAB_ORIGINAL_FD9_START_SOURCE=PASS")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2)
