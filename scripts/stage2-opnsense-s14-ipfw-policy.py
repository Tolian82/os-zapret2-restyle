#!/usr/bin/env python3
"""S14 native installed firewall-policy guard; no real deny-policy mutation.

A true FreeBSD boot-time default-deny requires a separately approved boot test.
This witness injects only a denied policy *return* into the unmodified installed
firewall_prepare function, while all kldstat/kldload callbacks are inert.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = Path("src/opnsense/scripts/OPNsense/Zapret/backend/firewall.sh")
INSTALLED = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/backend/firewall.sh")


class Refusal(RuntimeError):
    pass


def require(ok: bool, code: str) -> None:
    if not ok:
        raise Refusal(code)


def load(name: str):
    file = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location("s14_" + name.replace(".", "_").replace("-", "_"), file)
    require(spec is not None and spec.loader is not None, "S14_DEPENDENCY_MISSING")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def simulate_guard(source: Path) -> None:
    """The real sourced function, but *no* real kernel command or sysctl write."""
    with tempfile.TemporaryDirectory(prefix="s14-ipfw-guard-") as temp:
        root = Path(temp)
        trace = root / "trace"
        kldstat = root / "kldstat"
        kldload = root / "kldload"
        kldstat.write_text("""#!/bin/sh
[ "$1" = -q ] && [ "$2" = -m ] || exit 98
[ "$3" = ipfw ] && exit 0
[ "$3" = ipdivert ] && [ "$TEST_DIVERT" = loaded ] && exit 0
exit 1
""")
        kldload.write_text("""#!/bin/sh
echo "load:$1" >> "$TEST_TRACE"
exit 0
""")
        for path in (kldstat, kldload):
            path.chmod(0o700)
        # Sourcing the exact installed file adds only function definitions.
        # Replace the policy checker, not firewall_prepare itself, to exercise
        # the policy-refusal branch without touching real boot-time sysctls.
        command = r"""
. "$TEST_PRODUCTION_FIREWALL" || exit 99
firewall_ensure_default_accept() {
    echo "guard:$TEST_POLICY" >> "$TEST_TRACE"
    [ "$TEST_POLICY" = allow ]
}
firewall_configure_reinject() { echo reinject >> "$TEST_TRACE"; }
firewall_prepare
"""
        cases = (
            ("absent", "deny", 1, ["guard:deny"]),
            ("loaded", "deny", 1, ["guard:deny"]),
            ("absent", "allow", 0, ["guard:allow", "load:ipdivert", "guard:allow", "reinject"]),
            ("loaded", "allow", 0, ["guard:allow", "guard:allow", "reinject"]),
        )
        for divert, policy, want_rc, want_trace in cases:
            trace.write_text("")
            env = dict(os.environ, FIREWALL_KLDSTAT_BIN=str(kldstat),
                       FIREWALL_KLDLOAD_BIN=str(kldload),
                       TEST_PRODUCTION_FIREWALL=str(source), TEST_TRACE=str(trace),
                       TEST_DIVERT=divert, TEST_POLICY=policy)
            result = subprocess.run(["/bin/sh", "-c", command], env=env,
                                    capture_output=True, text=True, timeout=15)
            actions = trace.read_text().splitlines()
            require((result.returncode != 0) == bool(want_rc) and actions == want_trace,
                    "S14_POLICY_INTERLOCK_FAIL:" + divert + ":" + policy)
    print("S14_LOADED_IPFW_DENY_POLICY_SOURCE_INTERLOCK=PASS", flush=True)


def native() -> None:
    require(os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
            os.environ.get("ZAPRET2_S14_IPFW_NATIVE") == "1" and
            os.geteuid() == 0 and platform.system() == "FreeBSD" and
            Path("/usr/local/opnsense").is_dir(), "S14_DISPOSABLE_OPNSENSE_ONLY")
    expected = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
    require(re.fullmatch(r"[a-f0-9]{40}", expected) is not None,
            "S14_SOURCE_SHA_MISSING")
    source = ROOT / PRODUCT
    require(source.is_file() and not source.is_symlink() and
            INSTALLED.is_file() and not INSTALLED.is_symlink() and
            hashlib.sha256(source.read_bytes()).digest() ==
            hashlib.sha256(INSTALLED.read_bytes()).digest(),
            "S14_INSTALLED_FIREWALL_BYTES_DIFFER")
    g07 = load("stage2-opnsense-g07-native-lifecycle.py")
    g06 = g07.load("stage2-opnsense-g06-native-shared-voice.py")
    g05 = g07.load("stage2-opnsense-g05-wan-save.py")
    core = g07.load("stage2-opnsense-real-native-voice-http.py")
    require(g06.ENGINE.is_file() and not g06.ENGINE.is_symlink() and
            not g06.PID.exists() and not g06.PID.is_symlink() and
            not g06.JOURNAL.exists() and not g06.JOURNAL.is_symlink(),
            "S14_G04_DISPOSABLE_OWNER_UNQUALIFIED")
    engine_sha = hashlib.sha256(g06.ENGINE.read_bytes()).hexdigest()
    initial_config = g06.CONFIG.read_bytes()
    before_rules = g06.prestart_rule_sets()
    # The negative policy cases run against installed production function,
    # with inert kernel callbacks and no real policy/boot/module changes.
    simulate_guard(INSTALLED)
    require(g06.CONFIG.read_bytes() == initial_config and
            g06.prestart_rule_sets() == before_rules and
            not g06.PID.exists() and not g06.JOURNAL.exists(),
            "S14_NEGATIVE_HARNESS_MUTATED_NATIVE_OWNER")
    print("S14_NATIVE_INSTALLED_POLICY_INJECTION_NO_SIDE_EFFECTS=PASS", flush=True)
    # Minimal genuine installed service journey, not the historical full G07
    # matrix: cold Start/Stop then warm Start/Stop via authenticated HTTPS.
    web = core.GuestHttps()
    core.login(web)
    g07.status(web, "stopped")
    g07.apply_wan_only(web, g05)
    g07.status(web, "stopped")
    g06.strategies(web, "", first=True, target_mode="all")
    g06.require_all_target_mode()
    foreign = g06.first_foreign_rules(before_rules)
    first = g06.running(engine_sha, foreign, voice=0, ordinary=0, page="strategies")
    g07.status(web, "started")
    g07.action(web, "stop")
    g07.status(web, "stopped")
    require(g06.rule_sets() == ([], foreign) and not g06.PID.exists(),
            "S14_REAL_STOP_LEFT_OWNED_IPFW_OR_ENGINE")
    g07.action(web, "start")
    again = g06.running(engine_sha, foreign, voice=0, ordinary=0, page="strategies")
    require(again["pid"] != first["pid"], "S14_REAL_WARM_START_PID_UNCHANGED")
    g07.status(web, "started")
    g07.action(web, "stop")
    g07.status(web, "stopped")
    require(g06.rule_sets() == ([], foreign) and not g06.PID.exists(),
            "S14_FINAL_STOP_LEFT_OWNED_IPFW_OR_ENGINE")
    require(INSTALLED.read_bytes() == source.read_bytes(),
            "S14_INSTALLED_SCRIPT_CHANGED")
    print("S14_NATIVE_INSTALLED_COLD_WARM_HTTPS_START_STOP=PASS", flush=True)


def main(argv: list[str]) -> int:
    try:
        require(argv in (["--self-test"], ["run"]), "S14_ARGS_REFUSED")
        if argv == ["--self-test"]:
            source = Path(os.environ.get("S14_SELF_TEST_SOURCE", str(ROOT / PRODUCT)))
            simulate_guard(source)
        else:
            native()
    except (Refusal, OSError, ValueError, TypeError, KeyError,
            subprocess.TimeoutExpired) as exc:
        print("S14_IPFW_NATIVE=REFUSED:" + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
