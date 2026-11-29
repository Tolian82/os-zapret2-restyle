#!/usr/bin/env python3
"""R3 native, disposable-only qualification of the installed cleanup observer.

No normal service action, packet redirection, Config write or second lock.
Invoked by the native canary only after genuine STOPPED Lab restoration,
with the existing FD9 inherited from the original lifecycle lock.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import sys
import tempfile

SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret")
BACKEND = SERVICE / "backend"
CONFIG = Path("/conf/config.xml")
WAL = Path("/var/db/zapret2/shared-apply/operation.json")
PORTS = (9989, 9990, 9991, 9992)
# FreeBSD stable/15 sys/netinet/in.h: IPPROTO_DIVERT=258.
DIVERT = 258


def need(ok, label):
    if not ok:
        raise RuntimeError("S13_NATIVE_LAB_CENSUS_" + label)


def preflight():
    need(platform.system() == "FreeBSD" and platform.machine() == "amd64"
         and platform.release().startswith("15.") and os.geteuid() == 0
         and all(os.environ.get(key) == value for key, value in (
             ("GITHUB_ACTIONS", "true"),
             ("ZAPRET2_NATIVE_BUILD_CI", "1"),
             ("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE", "1"),
             ("ZAPRET2_TZ6V4_SCHEMA3_NATIVE_TRIAL", "1"),
             ("ZAPRET2_STAGE2_REAL_CLEAN_INSTALL", "1")))
         and re.fullmatch(r"[a-f0-9]{40}", os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")) is not None,
         "DISPOSABLE_ONLY")


def exercise():
    preflight()
    sys.path.insert(0, str(BACKEND))
    from voice_ipfw_adapter import require_lifecycle_lock
    from strategy_lab_cleanup_evidence import (
        Evidence, ipfw_evidence, process_evidence, socket_evidence, main,
        _pcb_read, _pcb_envelope, _read, _netstat_ports)
    require_lifecycle_lock()

    # Exact real installed observer, never a simulated subprocess response.
    # The parent canary separately verifies this is a stopped normal owner.
    cfg, wal = CONFIG.read_bytes(), WAL.read_bytes()
    need(ipfw_evidence() is Evidence.ABSENT and
         process_evidence() is Evidence.ABSENT and
         socket_evidence() is Evidence.ABSENT, "CLEAN_PREIMAGE_REQUIRED")

    def observation(expected):
        require_lifecycle_lock()
        found = (ipfw_evidence(), process_evidence(), socket_evidence())
        if found != expected:
            # Bounded structural diagnostics, no port numbers, addresses,
            # rule text, process argv or raw netstat output.
            pcb = _pcb_read(subprocess.run)
            envelope = (_pcb_envelope(pcb.stdout) if pcb is not None
                        and pcb.returncode == 0 and not pcb.stderr else None)
            report = _read(subprocess.run, [
                "/usr/bin/netstat", "-anW", "-f", "inet", "-p", "divert"])
            lines = report.stdout.splitlines() if report is not None else []
            diag = {
                "expected": [x.value for x in expected],
                "observed": [x.value for x in found],
                "pcb_rc": pcb.returncode if pcb is not None else -1,
                "pcb_bytes": len(pcb.stdout) if pcb is not None else -1,
                "pcb_count": envelope[0] if envelope is not None else -1,
                "listing_rc": report.returncode if report is not None else -1,
                "listing_lines": len(lines),
                "header0_ok": bool(lines and lines[0] ==
                    "Active Internet connections (including servers)"),
                "header1_columns": len(lines[1].split()) if len(lines) > 1 else -1,
                "listing_parsed": _netstat_ports(report.stdout) is not None
                    if report is not None else False,
            }
            print("S13_NATIVE_LAB_CENSUS_DIAGNOSTIC=" +
                  json.dumps(diag, sort_keys=True), file=sys.stderr)
        need(found == expected, "UNEXPECTED_RESOURCE_CLASSIFICATION")
        need(main() == (0 if all(x is Evidence.ABSENT for x in expected) else 69),
             "WRONG_OBSERVER_EXIT")
        require_lifecycle_lock()

    absent, present = Evidence.ABSENT, Evidence.PRESENT
    # No IPFW rule redirects packets to these test sockets. Binding itself
    # is sufficient to exercise the real nonempty PCB + netstat decoder.
    with socket.socket(socket.AF_INET, socket.SOCK_RAW, DIVERT) as foreign:
        foreign.bind(("0.0.0.0", 19989))
        observation((absent, absent, absent))
        print("S13_NATIVE_LAB_CENSUS_FOREIGN_SOCKET_IGNORED=PASS", flush=True)
        for port in PORTS:
            with socket.socket(socket.AF_INET, socket.SOCK_RAW, DIVERT) as lab:
                lab.bind(("0.0.0.0", port))
                observation((absent, absent, present))
            observation((absent, absent, absent))
    print("S13_NATIVE_LAB_CENSUS_ALL_DIVERT_PORTS=PASS", flush=True)

    # Real private process with the Lab command signature, not an actual
    # packet engine; distinguish the process observer from the socket one.
    # No command-line text in the parent or observer names contains the
    # simulated Lab port and engine name together.
    with tempfile.TemporaryDirectory(prefix="s13-census-") as tmp:
        fixture = Path(tmp) / "dvtws2-private.py"
        fixture.write_text("import time\nprint('ready', flush=True)\ntime.sleep(120)\n")
        child = subprocess.Popen([sys.executable, str(fixture), "--port=9989"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 text=True, close_fds=True)
        try:
            # The exec-ed child is visible to ps before the ready line.
            import select
            need(bool(select.select([child.stdout], [], [], 5)[0])
                 and child.stdout.readline().strip() == "ready"
                 and child.poll() is None, "PRIVATE_PROCESS_NOT_READY")
            observation((absent, present, absent))
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
            if child.stdout is not None:
                child.stdout.close()
        observation((absent, absent, absent))
    print("S13_NATIVE_LAB_CENSUS_PRIVATE_PROCESS=PASS", flush=True)

    # A harmless count rule (no diversion, permit, deny or redirect).
    # The exact owned Lab number must be unused and all mutations occur
    # only in this throwaway guest under the original lock.
    rule = "19131"
    def ipfw(*args):
        return subprocess.run(["/sbin/ipfw", "-q", *args],
                              capture_output=True, text=True, check=False,
                              timeout=5, env={**os.environ, "LC_ALL": "C"})

    before = ipfw("list")
    need(before.returncode == 0 and not before.stderr.strip() and
         not any(line.split() and line.split()[0] == rule
                 for line in before.stdout.splitlines()), "RULE_PREIMAGE_REQUIRED")
    added = ipfw("add", rule, "count", "ip", "from", "127.0.0.1", "to", "127.0.0.1")
    need(added.returncode == 0, "PRIVATE_RULE_ADD_REFUSED")
    try:
        observation((present, absent, absent))
    finally:
        # Do not delete an unexpected replacement or an ambiguous duplicate.
        current = ipfw("list")
        rows = [line.split() for line in current.stdout.splitlines()
                if line.split() and line.split()[0] == rule]
        need(current.returncode == 0 and not current.stderr.strip() and
             rows == [[rule, "count", "ip", "from", "127.0.0.1", "to", "127.0.0.1"]],
             "PRIVATE_RULE_OWNERSHIP_UNVERIFIED")
        need(ipfw("delete", rule).returncode == 0, "PRIVATE_RULE_DELETE_REFUSED")
    after = ipfw("list")
    need(after.returncode == 0 and after.stdout == before.stdout and
         not after.stderr.strip(), "FOREIGN_RULES_CHANGED")
    observation((absent, absent, absent))
    need(CONFIG.read_bytes() == cfg and WAL.read_bytes() == wal,
         "CONFIG_OR_WAL_CHANGED")
    print("S13_NATIVE_LAB_CENSUS_PRIVATE_RULE=PASS", flush=True)
    print("S13_NATIVE_LAB_CENSUS_FULL=PASS", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--native"]:
        raise SystemExit(64)
    exercise()
