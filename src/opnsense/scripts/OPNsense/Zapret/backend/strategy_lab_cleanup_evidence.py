#!/usr/bin/env python3
"""Strict read-only native Lab rule, process and divert-socket census.

No cleanup or physical action is performed here. Unknown is not absence.
"""
from __future__ import annotations

import os
import re
import struct
import sys
import subprocess
from enum import Enum


class Evidence(Enum):
    ABSENT = 'absent'
    PRESENT = 'present'
    UNKNOWN = 'unknown'


RULE = re.compile(r'^\s*([0-9]{1,5})\s+\S.*$')
PROCESS = re.compile(r'^\s*([0-9]+)\s+(\S.*)$')
LAB_PORT = re.compile(r'(?:^|\s)--port=(?:9989|9990|9991|9992)(?:\s|$)')
LAB_RUNTIME = re.compile(r'/var/run/zapret2-restyle/strategy-lab(?:/|\s|$)')
MAX_OUTPUT = 2 * 1024 * 1024


def _read(runner, argv):
    try:
        result = runner(argv, capture_output=True, text=True, encoding='utf-8',
                        errors='strict', timeout=5, check=False,
                        env={**os.environ, 'LC_ALL': 'C'})
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
    if not isinstance(result.stdout, str) or not isinstance(result.stderr, str):
        return None
    if len(result.stdout) + len(result.stderr) > MAX_OUTPUT:
        return None
    return result


def ipfw_evidence(runner=subprocess.run):
    """One full read; a failed per-number lookup cannot prove absence."""
    report = _read(runner, ['/sbin/ipfw', '-q', 'list'])
    if report is None:
        return Evidence.UNKNOWN
    if report.returncode != 0:
        # Same independently checked unloaded kernel boundary as ordinary
        # voice_live_inspect, but this result is only about firewall rules.
        if (report.returncode != 71 or report.stdout.strip() or
                report.stderr.strip() != 'ipfw: retrieving config failed: Protocol not available'):
            return Evidence.UNKNOWN
        for module in ('ipfw', 'ipdivert'):
            probe = _read(runner, ['/sbin/kldstat', '-q', '-m', module])
            if probe is None or probe.returncode != 1 or probe.stdout.strip() or probe.stderr.strip():
                return Evidence.UNKNOWN
        return Evidence.ABSENT
    if report.stderr.strip():
        return Evidence.UNKNOWN
    numbers = []
    for line in report.stdout.splitlines():
        match = RULE.fullmatch(line)
        if match is None or not 1 <= int(match[1]) <= 65535:
            return Evidence.UNKNOWN
        numbers.append(int(match[1]))
    # A successful but truncated/empty list is not a complete kernel census.
    # Installed OPNsense 26.7 / FreeBSD 15.1 returned two terminal
    # default-rule rows numbered 65535. This is still a complete census
    # only when ALL 65535 rows form the final contiguous suffix. Reject
    # more than two, gaps, malformed lines or missing terminal defaults.
    default_count = numbers.count(65535)
    if default_count not in (1, 2) or numbers[-default_count:] != [65535] * default_count:
        return Evidence.UNKNOWN
    return Evidence.PRESENT if any(19100 <= n <= 19131 for n in numbers) else Evidence.ABSENT


def process_evidence(runner=subprocess.run):
    """Detect Lab process/monitor command references, not just stale pidfiles.

    This is command-census evidence only; it deliberately makes no socket claim.
    """
    report = _read(runner, ['/bin/ps', 'axww', '-o', 'pid=', '-o', 'command='])
    if report is None or report.returncode != 0 or report.stderr.strip() or not report.stdout.strip():
        return Evidence.UNKNOWN
    pids = set()
    found = False
    for line in report.stdout.splitlines():
        match = PROCESS.fullmatch(line)
        if match is None or int(match[1]) in pids:
            return Evidence.UNKNOWN
        pids.add(int(match[1]))
        command = match[2]
        # Match the engine or its wrapper (not arbitrary mentions of a port).
        if 'dvtws2' in command and (LAB_PORT.search(command) or LAB_RUNTIME.search(command)):
            found = True
    if not pids:
        return Evidence.UNKNOWN
    return Evidence.PRESENT if found else Evidence.ABSENT


# FreeBSD 15 amd64: sys/netinet/in_pcb.h xinpgen (64 bytes),
# sys/netinet/ip_divert.c div_pcblist, usr.bin/netstat/inet.c protopr.
# Never interpret an unknown ABI as an empty list. The generation/count
# envelope independently attests the text decoder's input population.
XIG = struct.Struct('<QIIQQ4Q')
PCB_OID = 'net.inet.divert.pcblist'
LAB_PORTS = frozenset(range(9989, 9993))


def _pcb_envelope(data):
    if not isinstance(data, bytes) or not 2 * XIG.size <= len(data) <= MAX_OUTPUT:
        return None
    head = XIG.unpack_from(data)
    tail = XIG.unpack_from(data, len(data) - XIG.size)
    if (head[0] != XIG.size or tail[0] != XIG.size or
            head[1] != tail[1] or head[3] != tail[3] or
            any(head[2:3] + head[5:] + tail[2:3] + tail[5:])):
        return None
    offset = XIG.size
    count = 0
    size = None
    while offset < len(data) - XIG.size:
        length = struct.unpack_from('<Q', data, offset)[0]
        if length <= XIG.size or length % 8 or offset + length > len(data) - XIG.size:
            return None
        if size is not None and length != size:
            return None
        size = length
        offset += length
        count += 1
    if offset != len(data) - XIG.size or count != head[1]:
        return None
    # The global socket-generation count may change for unrelated TCP/UDP;
    # divert generation/count must remain stable across both kernel reads.
    return count, head[3]


def _pcb_read(runner):
    try:
        result = runner(['/sbin/sysctl', '-b', PCB_OID], capture_output=True,
                        timeout=5, check=False, env={**os.environ, 'LC_ALL': 'C'})
    except (OSError, subprocess.SubprocessError):
        return None
    if not isinstance(result.stdout, bytes) or not isinstance(result.stderr, bytes):
        return None
    if len(result.stdout) + len(result.stderr) > MAX_OUTPUT:
        return None
    return result


def _netstat_ports(text):
    lines = text.splitlines()
    if len(lines) < 3 or lines[0] != 'Active Internet connections (including servers)':
        return None
    if lines[1].split() != ['Proto', 'Recv-Q', 'Send-Q', 'Local', 'Address',
                             'Foreign', 'Address', '(state)']:
        return None
    ports = []
    for line in lines[2:]:
        cols = line.split()
        if len(cols) != 5 or cols[0] != 'divert4' or not all(x.isdecimal() for x in cols[1:3]):
            return None
        address = re.fullmatch(r'(?:\*|[0-9]+(?:\.[0-9]+){3})\.(\*|[0-9]+)', cols[3])
        if address is None:
            return None
        port = 0 if address[1] == '*' else int(address[1])
        if not 0 <= port <= 65535:
            return None
        ports.append(port)
    return ports


def socket_evidence(runner=subprocess.run):
    first = _pcb_read(runner)
    if first is None:
        return Evidence.UNKNOWN
    if first.returncode != 0:
        if (first.returncode != 1 or first.stdout or first.stderr.strip() !=
                b"sysctl: unknown oid 'net.inet.divert.pcblist'"):
            return Evidence.UNKNOWN
        module = _read(runner, ['/sbin/kldstat', '-q', '-m', 'ipdivert'])
        return (Evidence.ABSENT if module is not None and module.returncode == 1
                and not module.stdout.strip() and not module.stderr.strip() else Evidence.UNKNOWN)
    if first.stderr:
        return Evidence.UNKNOWN
    before = _pcb_envelope(first.stdout)
    if before is None:
        return Evidence.UNKNOWN
    if before[0] == 0:
        return Evidence.ABSENT
    listing = _read(runner, ['/usr/bin/netstat', '-anW', '-f', 'inet', '-p', 'divert'])
    if listing is None or listing.returncode != 0 or listing.stderr:
        return Evidence.UNKNOWN
    ports = _netstat_ports(listing.stdout)
    if ports is None or len(ports) != before[0]:
        return Evidence.UNKNOWN
    last = _pcb_read(runner)
    if last is None or last.returncode != 0 or last.stderr or _pcb_envelope(last.stdout) != before:
        return Evidence.UNKNOWN
    return Evidence.PRESENT if LAB_PORTS.intersection(ports) else Evidence.ABSENT


def main():
    import platform
    from voice_ipfw_adapter import require_lifecycle_lock
    try:
        require_lifecycle_lock()
        if platform.machine() != 'amd64' or not platform.release().startswith('15.'):
            return 69
        findings = (ipfw_evidence(), process_evidence(), socket_evidence())
        require_lifecycle_lock()
    except Exception:
        print('S13_LAB_CLEANUP_EVIDENCE=unknown', file=sys.stderr)
        return 69
    print('S13_LAB_CLEANUP_EVIDENCE=' + ':'.join(x.value for x in findings), file=sys.stderr)
    return 0 if all(x is Evidence.ABSENT for x in findings) else 69


if __name__ == '__main__':
    raise SystemExit(main())
