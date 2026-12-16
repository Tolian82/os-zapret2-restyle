#!/usr/bin/env python3
"""Real isolated parent/monitor pair; FreeBSD uses the stock daemon(8)."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

BACKEND = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/backend"
SHELL = r'''
. "$1/common.sh"
. "$1/supervisor.sh"
COMMON_PS_BIN=/bin/ps
SUPERVISOR_LOOP=/bin/sleep
if [ -n "$4" ]; then
    # Linux only: replace the unavailable FreeBSD executable query, not
    # the original PID/PPID/UID checks or physical TERM primitive.
    _test_executable="$4"
    supervisor_daemon_executable() { [ "$(readlink "/proc/$1/exe")" = "$_test_executable" ]; }
fi
supervisor_stop "$2" "$3"
'''


def stop(parent, monitor, executable=""):
    return subprocess.run(["/bin/sh", "-c", SHELL, "s12", str(BACKEND),
                           str(parent), str(monitor), executable],
                          capture_output=True, text=True, timeout=20, check=False)


def live(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def main():
    native = sys.platform.startswith("freebsd")
    if native:
        assert os.environ.get("GITHUB_ACTIONS") == "true"
        assert os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1"
    with tempfile.TemporaryDirectory(prefix="s12-pair-") as directory:
        root = Path(directory)
        parent, monitor = root / "parent.pid", root / "monitor.pid"
        fake_parent = root / "wrong.pid"
        proc = None
        reaper = None
        executable = ""
        if native:
            subprocess.run(["/usr/sbin/daemon", "-P", str(parent), "-p", str(monitor),
                            "-o", str(root / "output"), "-f", "/bin/sleep", "120"],
                           check=True, timeout=10)
        else:
            executable = os.path.realpath(sys.executable)
            code = ('import subprocess,sys,pathlib; '
                    'p=subprocess.Popen(["/bin/sleep","120"]); '
                    'pathlib.Path(sys.argv[1]).write_text(str(p.pid)+"\\n"); '
                    'p.wait()')
            proc = subprocess.Popen([sys.executable, "-c", code, str(monitor)])
            parent.write_text(str(proc.pid) + "\n")
            reaper = threading.Thread(target=proc.wait, daemon=True)
            reaper.start()
        child_pid = None
        try:
            for _ in range(100):
                if parent.is_file() and monitor.is_file():
                    try:
                        parent_pid, child_pid = int(parent.read_text()), int(monitor.read_text())
                    except ValueError:
                        time.sleep(.05)
                        continue
                    query = subprocess.run(["/bin/ps", "-p", str(child_pid), "-o", "command="],
                                           capture_output=True, text=True, check=False)
                    if query.stdout.strip().startswith("/bin/sleep "):
                        break
                time.sleep(.05)
            else:
                raise AssertionError("private monitor pair not ready")
            assert parent_pid != child_pid and live(parent_pid) and live(child_pid)
            fake_parent.write_text(str(os.getpid()) + "\n")
            rejected = stop(fake_parent, monitor, executable)
            assert rejected.returncode != 0, rejected
            assert "parent relationship unverified" in rejected.stderr, rejected.stderr
            assert live(parent_pid) and live(child_pid)
            assert fake_parent.read_text() == str(os.getpid()) + "\n"
            assert monitor.read_text().strip() == str(child_pid)
            result = stop(parent, monitor, executable)
            assert result.returncode == 0, (result.stdout, result.stderr)
            assert not live(child_pid) and not live(parent_pid)
            assert not parent.exists() and not monitor.exists()
            if proc is not None:
                reaper.join(3)
                assert proc.returncode == 0, "parent received a termination signal"
            assert stop(parent, monitor, executable).returncode == 0
        finally:
            # Only our private fixture, never a plugin or router PID.
            if proc is not None and proc.poll() is None:
                if child_pid is not None and live(child_pid):
                    os.kill(child_pid, 15)
                reaper.join(5)
            # A failed native fixture is confined to its disposable VM;
            # do not introduce a second actuator or signal a pidfile blindly.
    print("S12_SUPERVISOR_PARENT_MONITOR_PAIR=PASS", flush=True)


if __name__ == "__main__":
    main()
