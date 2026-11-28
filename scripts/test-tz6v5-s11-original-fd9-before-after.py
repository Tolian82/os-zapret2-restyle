#!/usr/bin/env python3
"""Exact-source original FD9 bounded before/after state receipt S11-C.

Inert extraction test, NEVER acquires actual FD9, stops a process or inspects
owner equipment. Genuine OPNsense evidence is an additional S2 boundary.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / 'src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh'


def require(flag: bool, reason: str) -> None:
    if not flag:
        raise RuntimeError('S11C_FD9_BEFORE_AFTER_REFUSED:' + reason)


def extract(source: str, start: str, end: str) -> str:
    i = source.find(start)
    j = source.find(end, i + len(start))
    require(i >= 0 and j > i, 'MISSING_ORIGINAL_SOURCE_SECTION')
    return source[i:j]


def run_shell(source: str) -> tuple[int, str, str]:
    p = subprocess.run(['/bin/sh'], input=source, capture_output=True,
                       text=True, timeout=8)
    return p.returncode, p.stdout, p.stderr


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=SHELL)
    args = parser.parse_args()
    source = args.source.read_text()
    acquire = source.index('if "${LOCKF_BIN}" -s -t "${_service_lock_timeout}" 9; then')
    capture = source.index('# S11-C: original FD9 is already held.')
    package = source.index('# The original FD9 owns the durable guarded-package state.')
    require(acquire < capture < package,
            'BEFORE_PROBE_MUST_FOLLOW_LOCK_AND_PRECEDE_MUTATION')
    source_capture = extract(source,
                             '        # S11-C: original FD9 is already held.',
                             '        # The original FD9 owns the durable guarded-package state.')
    terminal = extract(source, 'service_api_terminal_receipt()\n{',
                       '\nservice_with_lifecycle_lock()\n{')
    # Only the existing common FD9 owner invokes these call sites. An inert
    # two-argument helper stays backward compatible for legacy source tests.
    for arg in ('_service_complete_rc', '_service_pythonless_rc',
                '_service_common_rc', '_service_dispatch_rc'):
        require('service_api_terminal_receipt "$_service_receipt_action" "$' +
                arg + '" "$_service_before_state"' in source,
                'CALLER_DOES_NOT_PASS_ORIGINAL_BEFORE_' + arg)
    marker = 'zapret-api-lifecycle-before-v1:'
    require(marker in terminal, 'BEFORE_MARKER_NOT_TIED_TO_TERMINAL')
    samples = [(0, 'zapret is running', 'RUNNING'),
               (0, 'zapret is running as pid 12345', 'RUNNING'),
               (1, 'zapret is not running', 'STOPPED'),
               (2, 'zapret is in an incomplete runtime state', 'UNKNOWN'),
               (69, 'unverified /conf/Config.xml SECRET', 'UNKNOWN'),
               (0, 'zapret is running as pid SECRET', 'UNKNOWN'),
               (0, 'zapret is running as pid 123\nMALICIOUS', 'UNKNOWN'),
               (1, 'zapret is not running (stopped)', 'UNKNOWN'),
               (2, 'zapret is not running', 'UNKNOWN'),
               (0, 'zapret is not running', 'UNKNOWN'),
               (1, 'zapret is running', 'UNKNOWN')]
    for rc, text, expected in samples:
        harness = ('_service_receipt_action=start\n'
                   'shared_apply_status_service() { printf "%s\\n" ' +
                   "'" + text.replace("'", "'\\''") + "'" +
                   '; return ' + str(rc) + '; }\n' + source_capture +
                   '\nprintf "%s\\n" "$_service_before_state"\n')
        observed = run_shell(harness)
        require(observed == (0, expected + '\n', ''),
                f'BEFORE_MAPPING_rc{rc}_' + expected + '_'+repr(observed))
    print('S11C_ORIGINAL_FD9_BEFORE_MAPPINGS=PASS')
    for verb, after_rc, before, expected_end in [
        ('start', 0, 'STOPPED', 'running'),
        ('stop', 1, 'RUNNING', 'stopped'),
        ('restart', 0, 'RUNNING', 'running'),
        ('start', 0, 'UNKNOWN', 'running')]:
        out = run_shell(terminal + '\nshared_apply_status_service() { return ' +
                        str(after_rc) + '; }\nservice_api_terminal_receipt ' +
                        verb + ' 0 ' + before + '\n')
        expected = (marker + verb + ':' + before + '\n' +
                    'zapret-api-lifecycle-v1:' + verb + ':' + expected_end + '\n')
        require(out == (0, expected, ''),
                'TERMINAL_AFTER_BEFORE_MARKER_' + verb + repr(out))
    for bad_rc, status, before in [(70, 0, 'STOPPED'),
                                   (75, 0, 'RUNNING'),
                                   (0, 2, 'UNKNOWN'),
                                   (0, 1, 'STOPPED'),
                                   (0, 0, 'UNTRUSTED')]:
        out = run_shell(terminal + '\nshared_apply_status_service() { return ' +
                        str(status) + '; }\nservice_api_terminal_receipt start ' +
                        str(bad_rc) + ' ' + before + '\n')
        require(out[0] != 0 and out[1] == '',
                'FAILED_MUTATION_PRODUCED_FALSE_TERMINAL_' + repr(out))
    print('S11C_TERMINAL_AFTER_REQUIRES_REAL_SUCCESS=PASS')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
