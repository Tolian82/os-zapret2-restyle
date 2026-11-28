#!/usr/bin/env python3
"""Real private child only: original graceful helper, never router processes."""
from pathlib import Path
import subprocess
import tempfile
import threading
import time

BACKEND = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/backend"
SHELL = r'''
. "$1/common.sh"
. "$1/launcher.sh"
. "$1/supervisor.sh"
COMMON_PS_BIN=/bin/ps
DVTWS_BIN="$3"
SUPERVISOR_LOOP="$3"
case "$4" in
    launcher) launcher_stop "$2" 1 ;;
    supervisor) supervisor_stop_one "$2" ;;
    *) exit 64 ;;
esac
'''


def stop(pidfile, expected, kind):
    return subprocess.run(["/bin/sh", "-c", SHELL, "s12", str(BACKEND),
                           str(pidfile), expected, kind], capture_output=True,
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
                assert result.returncode != 0, (kind, result)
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


def main():
    for kind in ("launcher", "supervisor"):
        exercise(kind, False)
        exercise(kind, True)
        exercise(kind, False, foreign=True)
    print("S12_GRACEFUL_ONLY_PRIVATE_PROCESS=PASS", flush=True)


if __name__ == "__main__":
    main()
