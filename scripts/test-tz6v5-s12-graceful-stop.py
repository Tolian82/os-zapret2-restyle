#!/usr/bin/env python3
"""Real private child only: original graceful helper, never router processes."""
from pathlib import Path
import os
import subprocess
import tempfile
import threading
import time

BACKEND = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/backend"
SHELL = r'''
. "$1/common.sh"
. "$1/launcher.sh"
. "$1/supervisor.sh"
COMMON_PS_BIN="${S12_TEST_PS_BIN:-/bin/ps}"
DVTWS_BIN="$3"
SUPERVISOR_LOOP="$3"
case "$4" in
    launcher) launcher_stop "$2" 1 ;;
    launcher-typed) launcher_stop "$2" 1 classify-timeout ;;
    launcher-pinned) launcher_stop "$2" 1 classify-timeout "$5" "$6" ;;
    supervisor) supervisor_stop_one "$2" ;;
    *) exit 64 ;;
esac
'''


def stop(pidfile, expected, kind, env=None, pin=()):
    return subprocess.run(["/bin/sh", "-c", SHELL, "s12", str(BACKEND),
                           str(pidfile), expected, kind, *pin], env=env, capture_output=True,
                          text=True, timeout=15, check=False)


def exercise(kind, stubborn, foreign=False):
    with tempfile.TemporaryDirectory(prefix="s12-private-") as directory:
        pidfile = Path(directory) / "pid"
        command = (["/bin/sh", "-c", 'trap "" TERM; exec /bin/sleep 120']
                   if stubborn else ["/bin/sleep", "120"])
        child = subprocess.Popen(command)
        reaper = threading.Thread(target=child.wait, daemon=True)
        reaper.start()
        try:
            for _ in range(100):
                probe = subprocess.run(["/bin/ps", "-p", str(child.pid), "-o", "command="],
                                       capture_output=True, text=True, check=False)
                if probe.returncode == 0 and probe.stdout.strip().startswith("/bin/sleep "):
                    break
                time.sleep(.02)
            else:
                raise AssertionError("private child did not become ready")
            pidfile.write_text(str(child.pid) + "\n")
            result = stop(pidfile, "/bin/false" if foreign else "/bin/sleep", kind)
            if stubborn or foreign:
                wanted = 2 if kind == "launcher-typed" and stubborn and not foreign else 1
                assert result.returncode == wanted, (kind, result)
                expected_reason = ("owner-command-unverified" if foreign else
                                   "graceful Stop timed out")
                assert expected_reason in result.stderr, (kind, result.stderr)
                assert str(pidfile) not in result.stderr, (kind, "private path leaked")
                assert child.poll() is None, (kind, "unexpected termination")
                assert pidfile.read_text() == str(child.pid) + "\n", (kind, "lost evidence")
            else:
                assert result.returncode == 0, (kind, result)
                reaper.join(3)
                assert child.returncode == -15 and not pidfile.exists(), (kind, child.returncode)
            # Missing pidfile is idempotent; no process signal is needed.
            assert stop(Path(directory) / "absent", "/bin/sleep", kind).returncode == 0
        finally:
            # Test-owned private subprocess ONLY; production helpers never KILL.
            if child.poll() is None:
                child.kill()
            reaper.join(5)


# The actual TERM-ignoring child remains private. Only the test process
# observation is fault-injected; the original helper still sends real TERM.
# The third lstart query is the post-wait identity read.
RACING_PS = r'''#!/bin/sh
case "$*" in
    *lstart=*)
        count=0
        if [ -f "$S12_TEST_COUNT" ]; then count=$(cat "$S12_TEST_COUNT"); fi
        count=$((count + 1))
        printf '%s\n' "$count" > "$S12_TEST_COUNT"
        if [ "$count" -ge 3 ]; then
            case "$S12_TEST_FAULT" in
                birth) printf '%s\n' 'changed birth'; exit 0 ;;
                pidfile) printf '1\n' > "$S12_TEST_PIDFILE" ;;
                symlink) rm -f "$S12_TEST_PIDFILE"; ln -s "$S12_TEST_OTHER" "$S12_TEST_PIDFILE" ;;
                query) exit 1 ;;
            esac
        fi ;;
esac
exec /bin/ps "$@"
'''


def timeout_races():
    for fault, reason in (
        ("birth", "identity-changed-during-wait"),
        ("pidfile", "owner-raced-after-term"),
        ("symlink", "owner-raced-after-term"),
        ("query", "identity-query-failed-after-term"),
    ):
        with tempfile.TemporaryDirectory(prefix="s12-timeout-") as directory:
            root = Path(directory)
            pidfile, other, ps, count = (root / n for n in ("pid", "other", "ps", "count"))
            ps.write_text(RACING_PS)
            ps.chmod(0o700)
            child = subprocess.Popen(["/bin/sh", "-c", 'trap "" TERM; exec /bin/sleep 120'])
            reaper = threading.Thread(target=child.wait, daemon=True)
            reaper.start()
            try:
                for _ in range(100):
                    probe = subprocess.run(["/bin/ps", "-p", str(child.pid), "-o", "command="],
                                           capture_output=True, text=True, check=False)
                    if probe.returncode == 0 and probe.stdout.strip().startswith("/bin/sleep "):
                        break
                    time.sleep(.02)
                else:
                    raise AssertionError("private timeout child not ready")
                pidfile.write_text(str(child.pid) + "\n")
                other.write_text(str(child.pid) + "\n")
                env = dict(os.environ, S12_TEST_PS_BIN=str(ps), S12_TEST_COUNT=str(count),
                           S12_TEST_FAULT=fault, S12_TEST_PIDFILE=str(pidfile),
                           S12_TEST_OTHER=str(other))
                result = stop(pidfile, "/bin/sleep", "launcher-typed", env)
                assert result.returncode == 1 and reason in result.stderr, (fault, result)
                assert "timed out" not in result.stderr, (fault, "false qualified timeout")
                assert child.poll() is None, (fault, "unexpected termination")
                assert int(count.read_text()) == 3, (fault, "wrong race boundary")
                assert pidfile.exists() and other.read_text() == str(child.pid) + "\n"
                if fault == "pidfile":
                    assert pidfile.read_text() == "1\n"
                if fault == "symlink":
                    assert pidfile.is_symlink()
            finally:
                if child.poll() is None:
                    child.kill()
                reaper.join(5)
    print("S12_TERM_TIMEOUT_RACE_REFUSALS=PASS", flush=True)




# Reproduce the FreeBSD daemon(8) race with an isolated real TERM/exiting
# child. Fault injection is limited to the test's private pidfile via PATH;
# the production common_pidfile_read() and physical TERM run unmodified.
RACING_POST_TERM_SED = r'''#!/bin/sh
case "$*" in
    *"$S12_RACE_PIDFILE"*)
        count=0
        if [ -f "$S12_RACE_COUNT" ]; then count=$(cat "$S12_RACE_COUNT"); fi
        count=$((count + 1))
        printf '%s\n' "$count" > "$S12_RACE_COUNT"
        if [ "$count" -eq 3 ]; then
            case "$S12_RACE_KIND" in
                disappear) rm -f "$S12_RACE_PIDFILE" ;;
                replace) printf '1\n' > "$S12_RACE_PIDFILE" ;;
                symlink) rm -f "$S12_RACE_PIDFILE"; ln -s "$S12_RACE_OTHER" "$S12_RACE_PIDFILE" ;;
            esac
        fi ;;
esac
exec /usr/bin/sed "$@"
'''


def post_term_pidfile_races():
    for kind in ("disappear", "replace", "symlink"):
        with tempfile.TemporaryDirectory(prefix="s12-postterm-") as directory:
            root = Path(directory)
            pidfile, counter, other, fake_sed = (root / name for name in (
                "private.pid", "counter", "other.pid", "sed"))
            fake_sed.write_text(RACING_POST_TERM_SED)
            fake_sed.chmod(0o700)
            child = subprocess.Popen(["/bin/sleep", "120"])
            reaper = threading.Thread(target=child.wait, daemon=True)
            reaper.start()
            try:
                for _ in range(100):
                    probe = subprocess.run(
                        ["/bin/ps", "-p", str(child.pid), "-o", "command="],
                        capture_output=True, text=True, check=False)
                    if probe.returncode == 0 and probe.stdout.strip().startswith("/bin/sleep "):
                        break
                    time.sleep(.02)
                else:
                    raise AssertionError("private post-TERM child did not become ready")
                pidfile.write_text(str(child.pid) + "\n")
                other.write_text(str(child.pid) + "\n")
                env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ.get("PATH", ""),
                           S12_RACE_PIDFILE=str(pidfile), S12_RACE_COUNT=str(counter),
                           S12_RACE_KIND=kind, S12_RACE_OTHER=str(other))
                result = stop(pidfile, "/bin/sleep", "launcher", env)
                assert int(counter.read_text()) == 3, (kind, "incorrect post-TERM boundary")
                reaper.join(3)
                assert child.returncode == -15, (kind, child.returncode)
                if kind == "disappear":
                    assert result.returncode == 0 and not pidfile.exists(), (kind, result)
                else:
                    assert result.returncode == 1 and "pidfile-changed-after-term" in result.stderr, (kind, result)
                    if kind == "replace":
                        assert pidfile.read_text() == "1\n"
                    else:
                        assert pidfile.is_symlink() and other.read_text() == str(child.pid) + "\n"
                assert str(pidfile) not in result.stderr, (kind, "private path leaked")
            finally:
                if child.poll() is None:
                    child.kill()
                reaper.join(5)
    print("S12_POST_TERM_DAEMON_PIDFILE_RACE=PASS", flush=True)


def pinned_birth():
    with tempfile.TemporaryDirectory(prefix="s12-birth-") as directory:
        pidfile = Path(directory) / "pid"
        child = subprocess.Popen(["/bin/sleep", "120"])
        reaper = threading.Thread(target=child.wait, daemon=True)
        reaper.start()
        try:
            pidfile.write_text(str(child.pid) + "\n")
            birth = subprocess.run(["/bin/ps", "-p", str(child.pid), "-o", "lstart="],
                                   capture_output=True, text=True, check=True,
                                   env=dict(os.environ, LC_ALL="C")).stdout
            birth = " ".join(birth.split())
            refused = stop(pidfile, "/bin/sleep", "launcher-pinned",
                           pin=(str(child.pid), "Sat Nov 28 00:00:00 1900"))
            assert refused.returncode == 1 and "pinned-birth-changed" in refused.stderr, refused
            assert child.poll() is None and pidfile.exists()
            accepted = stop(pidfile, "/bin/sleep", "launcher-pinned",
                            pin=(str(child.pid), birth))
            assert accepted.returncode == 0, accepted
            reaper.join(3)
            assert child.returncode == -15 and not pidfile.exists()
        finally:
            if child.poll() is None:
                child.kill()
            reaper.join(5)
    print("S12_PINNED_TERM_BIRTH=PASS", flush=True)


def main():
    pinned_birth()
    for kind in ("launcher", "supervisor", "launcher-typed"):
        exercise(kind, False)
        exercise(kind, True)
        exercise(kind, False, foreign=True)
    timeout_races()
    post_term_pidfile_races()
    print("S12_GRACEFUL_ONLY_PRIVATE_PROCESS=PASS", flush=True)
    print("S12_TERM_TIMEOUT_CLASSIFICATION=PASS", flush=True)


if __name__ == "__main__":
    main()
