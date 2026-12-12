#!/usr/bin/env python3
"""TZ6v5 S03d: current low-level graceful Stop witness and public CLI/FD9.

Never run on owner's device. Only test-owned /bin/sleep may receive a signal.
The direct pinned launcher witness is not public --force authorization.
The public help and held-FD9 refusal now enforce V5-16 and the BUSY boundary
of V5-15. The engine is ABSENT; successful force retirement is not claimed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src/opnsense/scripts/OPNsense/Zapret"
COMMON = SRC / "backend/common.sh"
LAUNCHER = SRC / "backend/launcher.sh"
SERVICE = SRC / "zapret_service.sh"
PROCESS_QUERY = SRC / "process_query.sh"
CONFIG = Path("/conf/config.xml")
ENGINE = Path("/usr/local/etc/zapret2/binaries/my/dvtws2")
PIDFILE = Path("/var/run/dvtws2.pid")
IPFW = Path("/sbin/ipfw")
LOCKF = Path("/usr/bin/lockf")
PS = Path("/bin/ps")


class Refusal(RuntimeError):
    pass


def need(ok: bool, reason: str) -> None:
    if not ok:
        raise Refusal(reason)


def run(args: list[str], *, env=None, timeout=12) -> subprocess.CompletedProcess:
    return subprocess.run(args, env=env, text=True, capture_output=True,
                          timeout=timeout, check=False)


def snapshot(path: Path) -> tuple[bool, str]:
    need(not path.is_symlink(), "S03D_FOREIGN_SYMLINK_" + path.name)
    if not path.exists():
        return False, ""
    need(path.is_file(), "S03D_FOREIGN_NONREGULAR_" + path.name)
    return True, hashlib.sha256(path.read_bytes()).hexdigest()


def ipfw_state() -> tuple[int, str, str]:
    p = run([str(IPFW), "-q", "list"], timeout=8)
    return p.returncode, p.stdout, p.stderr


def inventory() -> list[str]:
    p = run([str(PS), "-ax", "-o", "command="])
    need(p.returncode == 0, "S03D_NATIVE_PS_FAILED")
    return p.stdout.splitlines()


def preflight() -> None:
    # Strong gate before ANY process, disk or IPFW tests.
    need(sys.platform.startswith("freebsd") and os.geteuid() == 0,
         "S03D_FREEBSD_ROOT_ONLY")
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_S03D_DISPOSABLE_NATIVE") == "1" and
         Path("/usr/local/opnsense").is_dir(),
         "S03D_DISPOSABLE_CI_OPT_IN_REQUIRED")
    need(all(p.is_file() for p in (COMMON, LAUNCHER, SERVICE, PROCESS_QUERY,
                                     IPFW, LOCKF, PS)) and
         os.access(PROCESS_QUERY, os.X_OK),
         "S03D_ACTUAL_SOURCE_OR_NATIVE_PROCESS_QUERY_MISSING")
    need(not ENGINE.exists() and not ENGINE.is_symlink() and
         not PIDFILE.exists() and not PIDFILE.is_symlink(),
         "S03D_REFUSE_INSTALLED_ENGINE_OR_REAL_PID")
    need(not any("binaries/my/dvtws2" in s or
                 "strategy_lab_worker.sh" in s
                 for s in inventory()),
         "S03D_REFUSE_REAL_ENGINE_OR_LAB_WORKER")


def source_shell(command: str, *args: str, timeout=10) -> subprocess.CompletedProcess:
    # Source REAL common.sh and launcher.sh, not extracted functions/mocks.
    # common.sh binds ps to the REAL process_query.sh under SCRIPT_DIR.
    # A bare source with default /usr/local/opnsense path (uninstalled on
    # this cold guest) would fail BEFORE checking ps/owner. Never replace
    # this native wrapper with a fake /bin/ps or mocked kill.
    env = {**os.environ, "SCRIPT_DIR": str(SRC),
           "BACKEND_DIR": str(SRC / "backend"),
           "ZAPRET_PROCESS_QUERY_BIN": str(PROCESS_QUERY),
           "COMMON_PS_BIN": str(PROCESS_QUERY),
           "PYTHONDONTWRITEBYTECODE": "1"}
    return run(["/bin/sh", "-c",
                '. "$1"; . "$2"; ' + command,
                "s03d-native", str(COMMON), str(LAUNCHER), *args],
               env=env, timeout=timeout)


def inspect_cli(lock: Path, original_config, original_ipfw) -> dict:
    env = {**os.environ, "SCRIPT_DIR": str(SRC),
           "BACKEND_DIR": str(SRC / "backend"),
           "LIFECYCLE_LOCK_FILE": str(lock),
           "LOCKF_BIN": str(LOCKF),
           "PYTHONDONTWRITEBYTECODE": "1"}
    # S11-C implemented the formerly RED help contract. Require actual
    # command-specific stdout and no lock/config/kernel side effects.
    help_result = run(["/bin/sh", str(SERVICE), "--help"], env=env)
    reload_result = run(["/bin/sh", str(SERVICE), "reload", "--help"],
                        env=env)
    need(help_result.returncode == reload_result.returncode == 0 and
         not help_result.stderr and not reload_result.stderr and
         "start|stop|restart|reload|status" in help_result.stdout and
         "Usage: zapret_service.sh reload" in reload_result.stdout and
         "--check [--json]" in reload_result.stdout,
         "S03D_CURRENT_HELP_CONTRACT_REFUSED")
    need(not lock.exists(), "S03D_HELP_TOUCHED_FD9")
    need(snapshot(CONFIG) == original_config and
         ipfw_state() == original_ipfw,
         "S03D_HELP_MUTATED_FOREIGN_STATE")
    return {"global_help_rc0": True,
            "reload_help_rc0": True,
            "help_fd9_unmodified": True}


def pid_evidence(base: Path) -> dict:
    # Only a child created here may receive a signal. Low-level PID/birth
    # evidence does not substitute for the public sealed-owner gate.
    p = subprocess.Popen(["/bin/sleep", "90"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    pidfile = base / "not-owned.pid"
    reaper = None
    try:
        need(p.poll() is None, "S03D_OWN_TEST_PROCESS_NOT_RUNNING")
        pidfile.write_text(str(p.pid) + "\n", encoding="ascii")
        before = snapshot(pidfile)
        observed = run([str(PS), "-p", str(p.pid), "-o", "command="])
        need(observed.returncode == 0 and observed.stdout.strip(),
             "S03D_NATIVE_CONTROLLED_CHILD_PS_MISSING")
        command = observed.stdout.strip()
        token = command.split()[0]
        need(token in ("/bin/sleep", "sleep") and command.split()[1:] == ["90"],
             "S03D_NATIVE_CONTROLLED_CHILD_ARGV_UNEXPECTED")
        precheck = source_shell('common_process_matches "$3" "$4"', str(p.pid), token)
        need(precheck.returncode == 0, "S03D_NATIVE_PS_DID_NOT_MATCH_OBSERVED_TEST_CHILD")
        # The formerly RED behavior has been repaired: unverified owner
        # MUST preserve the evidence, not silently unlink the PID file.
        mismatch = source_shell('DVTWS_BIN=/bin/false; launcher_stop "$3" 0', str(pidfile))
        need(mismatch.returncode == 1 and snapshot(pidfile) == before and
             p.poll() is None and "owner-command-unverified" in mismatch.stderr,
             "S03D_FOREIGN_PIDFILE_NOT_PRESERVED")
        observed_birth = run([str(PROCESS_QUERY), "-p", str(p.pid), "-o", "lstart=", "-o", "command="],
                             env={**os.environ, "LC_ALL": "C"})
        words = observed_birth.stdout.split()
        need(observed_birth.returncode == 0 and len(words) >= 7 and
             words[5:] == command.split(), "S03D_CONTROLLED_BIRTH_UNVERIFIED")
        birth = " ".join(words[:5])
        pinned_stop = 'DVTWS_BIN="$4"; launcher_stop "$3" 5 classify-timeout "$5" "$6"'
        wrong_birth = source_shell(pinned_stop, str(pidfile), token, str(p.pid), "unverified-birth")
        need(wrong_birth.returncode == 1 and snapshot(pidfile) == before and
             p.poll() is None and "pinned-birth-changed" in wrong_birth.stderr,
             "S03D_WRONG_BIRTH_NOT_REFUSED")
        # Reap our child concurrently: an exited but unreaped child still
        # responds to kill -0. This proves graceful Stop, not zombie timeout.
        reaper = threading.Thread(target=p.wait, daemon=True)
        reaper.start()
        stop = source_shell(pinned_stop, str(pidfile), token, str(p.pid), birth, timeout=12)
        reaper.join(timeout=5)
        need(not reaper.is_alive() and p.returncode == -15 and
             stop.returncode == 0 and not pidfile.exists() and not pidfile.is_symlink(),
             "S03D_PINNED_GRACEFUL_STOP_UNVERIFIED")
    finally:
        if p.poll() is None:
            # Cleanup signals ONLY the test-owned child, never a PID read
            # from an arbitrary file. No production force claim.
            p.terminate()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=2)
        if reaper is not None:
            reaper.join(timeout=2)
    stale = base / "stale.pid"
    stale.write_text("99999999\n", encoding="ascii")
    gone = source_shell('DVTWS_BIN=/bin/sleep; launcher_stop "$3" 0', str(stale))
    need(gone.returncode == 0 and not stale.exists() and not stale.is_symlink(),
         "S03D_STALE_DEAD_PIDFILE_NOT_CLEANED")
    return {"foreign_pidfile_preserved": True,
            "wrong_birth_refused_without_signal": True,
            "controlled_pinned_child_graceful_term_only": True,
            "stale_dead_pidfile_cleaned": True,
            "no_real_dvtws_or_foreign_process_was_signalled": True,
            "public_sealed_force_not_claimed": True}


def lock_evidence(lock: Path, before_config, before_ipfw) -> dict:
    # Kernel lock is held by a single test-owned /bin/sleep under REAL
    # FreeBSD /usr/bin/lockf; no mock lock or synthetic FD9 is used.
    # The production service must never enter a start under FD9 BUSY,
    # even when the explicitly supported --force token is present.
    env = {**os.environ, "SCRIPT_DIR": str(SRC),
           "BACKEND_DIR": str(SRC / "backend"),
           "LIFECYCLE_LOCK_FILE": str(lock),
           "LOCKF_BIN": str(LOCKF),
           "PYTHONDONTWRITEBYTECODE": "1"}
    # FreeBSD lockf has TWO distinct syntaxes: (file command) and
    # (-s -t n fd) WITHOUT command. Passing "9 /bin/true" would lock
    # a FILE named "9", not our open descriptor! Use the exact FD9
    # no-command form as the real service and prove positive/negative.
    free = run(["/bin/sh", "-c",
                'exec 9>"$1"; /usr/bin/lockf -s -t 0 9',
                "s03d-uncontended-positive-control", str(lock)], timeout=3)
    need(free.returncode == 0,
         "S03D_NATIVE_UNCONTENDED_LOCKF_CONTROL_FAILED:rc=" +
         str(free.returncode) + ":stderr=" + repr(free.stderr[:130]))
    # Shell retains fd9 (and its flock) while running its own sleep.
    # No command is supplied to lockf itself.
    holder = subprocess.Popen(
        ["/bin/sh", "-c",
         'exec 9>"$1"; /usr/bin/lockf -s -t 0 9 || exit $?; /bin/sleep 90',
         "s03d-lock-owner", str(lock)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        acquired = False
        for _ in range(20):
            need(holder.poll() is None, "S03D_NATIVE_LOCK_HOLDER_EXITED")
            attempt = run(
                ["/bin/sh", "-c",
                 'exec 9>"$1"; /usr/bin/lockf -s -t 0 9',
                 "s03d-competing-lock", str(lock)],
                timeout=2)
            if attempt.returncode != 0:
                acquired = True
                break
            time.sleep(0.1)
        need(acquired, "S03D_NATIVE_LOCK_NOT_VERIFIED_HELD")
        before = time.monotonic()
        denied = run(["/bin/sh", str(SERVICE), "start", "--force"],
                     env=env, timeout=38)
        elapsed = time.monotonic() - before
        expected_msg = "another zapret lifecycle operation is already running"
        need(denied.returncode == 75 and expected_msg in denied.stderr,
             "S03D_REAL_FD9_BUSY_FORCE_DID_NOT_REFUSE:rc=" +
             str(denied.returncode) + ":busy_msg=" +
             str(expected_msg in denied.stderr) + ":elapsed=" +
             str(round(elapsed, 1)) + ":stderr=" +
             repr(denied.stderr[-140:]))
        need(elapsed <= 37 and holder.poll() is None,
             "S03D_FD9_OWNER_DID_NOT_SURVIVE_REFUSAL")
        need(snapshot(CONFIG) == before_config and
             ipfw_state() == before_ipfw and
             not ENGINE.exists() and not PIDFILE.exists(),
             "S03D_BUSY_FORCE_MUTATED_CONFIG_IPFW_OR_ENGINE")
        return {"actual_fd9_busy_start_force_rc75_no_mutation": True,
                "force_owner_attestation_reached": False}
    finally:
        if holder.poll() is None:
            holder.terminate()
            try:
                holder.wait(timeout=2)
            except subprocess.TimeoutExpired:
                holder.kill()
                holder.wait(timeout=2)


def main() -> None:
    preflight()
    old_config, old_ipfw = snapshot(CONFIG), ipfw_state()
    with tempfile.TemporaryDirectory(prefix="s03d-foreign-pid-fd9-",
                                      dir="/tmp") as dirname:
        root = Path(dirname)
        lock = root / "private-original-fd9.lock"
        cli = inspect_cli(lock, old_config, old_ipfw)
        pid = pid_evidence(root)
        print("S03D_CONTROLLED_PID_BIRTH_GRACEFUL_STOP=PASS", flush=True)
        need(snapshot(CONFIG) == old_config and ipfw_state() == old_ipfw,
             "S03D_PID_FIXTURE_MUTATED_CONFIG_OR_IPFW")
        busy = lock_evidence(lock, old_config, old_ipfw)
    need(snapshot(CONFIG) == old_config and ipfw_state() == old_ipfw and
         not ENGINE.exists() and not PIDFILE.exists(),
         "S03D_POST_NATIVE_FOREIGN_STATE_CHANGED")
    print("S03D_NATIVE_PID_BIRTH_AND_CURRENT_CLI=" +
          json.dumps({**cli, **pid, **busy}, sort_keys=True))
    print("S03D_ACTUAL_HELP_AND_FD9_BUSY_CONTRACT=PASS")
    print("S03D_V5_15_FORCE_IMPLEMENTATION_NOT_CLAIMED=1")
    print("S03D_ACTUAL_FOREIGN_ROUTER_PID_NEVER_USED=1")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--pid-source"]:
            # Portable real-child check only; never on the owner appliance.
            need(sys.platform.startswith("linux") and os.geteuid() != 0,
                 "S03D_PORTABLE_LINUX_NONROOT_ONLY")
            with tempfile.TemporaryDirectory(prefix="s03d-pid-source-") as folder:
                print("S03D_PORTABLE_PID_BIRTH=" + json.dumps(pid_evidence(Path(folder)), sort_keys=True))
        elif not sys.argv[1:]:
            main()
        else:
            raise Refusal("S03D_UNKNOWN_ARGUMENT")
    except (Refusal, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print("S03D_NATIVE_FAIL=" + str(exc)[:220], file=sys.stderr)
        raise SystemExit(1)
