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
                '_service_dispatch_rc'):
        require('service_api_terminal_receipt "$_service_receipt_action" "$' +
                arg + '" "$_service_before_state"' in source,
                'CALLER_DOES_NOT_PASS_ORIGINAL_BEFORE_' + arg)
    # The common Stop now goes through the same terminal handler as
    # Restart. Keep the BEFORE-state requirement at the real shared
    # handler and verify the actual caller instead of a removed rc alias.
    require('shared_apply_stop_service "$_shared_owner" operator-stop || return $?\n'
            '                            service_api_complete 0\n'
            '                            return $?' in source,
            'COMMON_STOP_NOT_WIRED_TO_TERMINAL_HANDLER')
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
    public = extract(source, 'shared_apply_saved_start_public_service()\n{',
                     '\n# One FD9 operation now stages')
    old, new = "a" * 32, "b" * 32
    import json
    expected = json.dumps({"result":"saved-start-committed","id":new,
        "lifecycle_result":{"schema":1,"action":"start","operation_id":new,
        "code":"TERMINAL_RUNNING_CONFIRMED","stage":"before-after-state","exit_status":0,
        "runtime_before":"STOPPED","runtime_after":"RUNNING","active_generation":new,
        "verification":"verified","stderr_excerpt":None,"log_ref":None}}, separators=(",", ":"))
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / "log"
        for fault in ("ok", "before", "stage", "bind", "execute", "reply", "after", "status"):
            log.write_text("")
            harness = f"""
OLD={old}; NEW={new}; FAULT={fault}; LOG='{log}'
REPLY='{expected}'
shared_apply_inspect_service() {{
    if grep -qx execute "$LOG"; then echo "committed $NEW strategies"
    else echo "committed $OLD strategies"; fi
}}
preflight_shared_apply_journal() {{
    [ "$1" = common-bound-start ] && [ "$3" = strategies ] || return 69
    if [ "$2" = "$OLD" ]; then
        [ "$FAULT" != before ] || return 69
        echo bound-start=stopped
    else
        [ "$FAULT" != after ] || return 69
        echo bound-start=running
    fi
}}
shared_apply_saved_start_stage_service() {{
    echo stage >> "$LOG"
    [ "$FAULT" != stage ] || return 69
    echo "prepared-id=$NEW"
}}
shared_apply_saved_start_bind_service() {{
    echo bind >> "$LOG"
    [ "$1" = "$NEW" ] && [ "$FAULT" != bind ] || return 69
    echo "bound-saved-start-bind=$NEW"
}}
shared_apply_saved_start_join_service() {{
    echo execute >> "$LOG"
    [ "$1" = "$NEW" ] && [ "$FAULT" != execute ] || return 70
    if [ "$FAULT" = reply ]; then echo unexpected; else echo "$REPLY"; fi
}}
shared_apply_status_observe_service() {{
    [ "$FAULT" != status ] || return 69
    echo ready
}}
"""
            rc, stdout, stderr = run_shell(public + "\n" + harness +
                                          '\nshared_apply_saved_start_public_service "$OLD"\n')
            calls = log.read_text().splitlines()
            if fault == "ok":
                require(rc == 0 and stdout == "native-common-boot=" + new + "\n" and
                        calls == ["stage", "bind", "execute"], "PUBLIC_BOUND_START_SUCCESS")
            else:
                require(rc != 0 and not stdout, "PUBLIC_BOUND_START_FALSE_SUCCESS_" + fault)
                if fault in ("before", "stage", "bind"):
                    require("execute" not in calls, "PUBLIC_BOUND_START_EARLY_EXECUTE_" + fault)
                require(calls.count("execute") <= 1, "PUBLIC_BOUND_START_RETRIED")
        # Reuse the exact same original physical owner for an already
        # staged GUI candidate. No restage even if stage would fail.
        for fault in ("stage", "before", "bind", "execute", "reply", "after", "status"):
            log.write_text("")
            selected = harness.replace("FAULT=status;", "FAULT=" + fault + ";")
            rc, stdout, stderr = run_shell(public + "\n" + selected +
                '\nshared_apply_saved_start_public_service "$OLD" "$NEW"\n')
            calls = log.read_text().splitlines()
            require("stage" not in calls and calls.count("execute") <= 1,
                    "STAGED_AUTO_RESTAGED_OR_RETRIED_" + fault)
            if fault == "stage":
                require(rc == 0 and stdout == "native-common-boot=" + new + "\n" and
                        calls == ["bind", "execute"], "STAGED_AUTO_START_SUCCESS")
            else:
                require(rc != 0 and not stdout, "STAGED_AUTO_FALSE_SUCCESS_" + fault)
    print('S11C_PUBLIC_BOUND_START_ROUTE=PASS')

    restart = extract(source, 'shared_apply_restart_bound_service()\n{',
                      '\n# One FD9 operation now stages')
    require('shared_apply_restart_service "$_shared_owner"\n'
            '                                service_api_complete "$?"\n'
            '                                return $?' in source,
            'BOUND_RESTART_NOT_WIRED_TO_ORIGINAL_DISPATCH')
    require('shared_apply_restart_service "$_shared_owner" operator-force\n'
            '                        return $?' in source,
            'BOUND_FORCE_RESTART_NOT_WIRED_TO_ORIGINAL_DISPATCH')
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / "restart.log"
        cases = [
                ("ok", 0, ["stop", "start"]),
                ("stopped", 69, []),
                ("inert", 69, []),
                ("pre", 69, []),
                ("foreign", 69, []),
                ("status", 69, []),
                ("stop", 70, ["stop"]),
                ("after", 70, ["stop"]),
                ("owner-after", 70, ["stop"]),
                ("start", 70, ["stop", "start"])]
        for mode, (fault, expected_rc, expected_calls) in (
                (mode, case) for mode in ("operator-stop", "operator-force") for case in cases):
            log.write_text("")
            harness = f"""
OLD={old}; NEW={new}; FAULT={fault}; LOG='{log}'; MODE={mode}
PHASE=running
shared_apply_inspect_service() {{
    if [ "$FAULT" = foreign ] || {{
        [ "$FAULT" = owner-after ] && [ "$PHASE" = stopped ]; }}; then
        echo "committed $NEW strategies"
    else echo "committed $OLD strategies"; fi
}}
preflight_shared_apply_journal() {{
    if [ "$1:$2" = "common-bound-auto-stop:$OLD" ]; then
        [ "$FAULT" != inert ] || return 69
        return 0
    fi
    [ "$1:$2:$3" = "common-bound-start:$OLD:strategies" ] || return 69
    [ "$FAULT" != pre ] || return 69
    if [ "$FAULT" = stopped ]; then echo bound-start=stopped
    else echo bound-start=running; fi
}}
shared_apply_status_observe_service() {{
    [ "$FAULT" != status ] || return 69
    if [ "$PHASE" = stopped ]; then
        [ "$FAULT" != after ] || return 69
        echo stopped
    else echo ready; fi
}}
shared_apply_stop_service() {{
    [ "$1" = "committed $OLD strategies" ] && [ "$2" = "$MODE" ] || return 69
    echo stop >> "$LOG"
    [ "$FAULT" != stop ] || return 70
    PHASE=stopped
}}
shared_apply_saved_start_public_service() {{
    [ "$1" = "$OLD" ] && [ "$PHASE" = stopped ] || return 69
    echo start >> "$LOG"
    [ "$FAULT" != start ] || return 70
    echo "native-common-boot=$NEW"
}}
"""
            args = ' operator-force' if mode == "operator-force" else ''
            rc, stdout, stderr = run_shell(restart + "\n" + harness +
                                           '\nshared_apply_restart_bound_service "committed $OLD strategies"' + args + '\n')
            require(rc == expected_rc and log.read_text().splitlines() == expected_calls and
                    stdout == ("native-common-boot=" + new + "\n" if fault == "ok" else ""),
                    "BOUND_RESTART_ROUTE_" + mode + "_" + fault + repr((rc, stdout, stderr)))
    print('S12_BOUND_RESTART_ROUTE=PASS')
    print('S12_BOUND_FORCE_RESTART_ROUTE=PASS')

    force_start = extract(source, 'shared_apply_start_force_bound_service()\n{',
                          '\n# S12: full operator Restart')
    require('shared_apply_start_force_bound_service "$_shared_owner"\n'
            '                    return $?' in source,
            'FORCE_START_NOT_WIRED_TO_ORIGINAL_DISPATCH')
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / "force-start.log"
        for mode, fault, expected_rc, calls in [
                ("running", "ok", 0, []),
                ("running", "status", 69, []),
                ("stopped", "ok", 0, ["start"]),
                ("blocked", "ok", 0, ["stop", "start"]),
                ("blocked", "pre", 69, []),
                ("blocked", "foreign", 69, []),
                ("blocked", "stop", 70, ["stop"]),
                ("blocked", "status", 70, ["stop"]),
                ("blocked", "start", 70, ["stop", "start"]),
                ("unknown", "ok", 69, [])]:
            log.write_text("")
            harness = f"""
OLD={old}; NEW={new}; MODE={mode}; FAULT={fault}; LOG='{log}'
PHASE=$MODE
shared_apply_inspect_service() {{
    if [ "$FAULT" = foreign ]; then echo "committed $NEW strategies"
    else echo "committed $OLD strategies"; fi
}}
preflight_shared_apply_journal() {{
    [ "$1:$2:$3" = "common-bound-force-start:$OLD:strategies" ] || return 69
    [ "$FAULT" != pre ] || return 69
    echo "bound-force-start=$MODE"
}}
shared_apply_status_observe_service() {{
    [ "$FAULT" != status ] || return 69
    case "$PHASE" in running) echo ready ;; stopped) echo stopped ;; *) return 69 ;; esac
}}
shared_apply_stop_service() {{
    [ "$1" = "committed $OLD strategies" ] && [ "$2" = operator-force ] || return 69
    echo stop >> "$LOG"
    [ "$FAULT" != stop ] || return 70
    PHASE=stopped
}}
shared_apply_saved_start_public_service() {{
    [ "$1" = "$OLD" ] && [ "$PHASE" = stopped ] || return 69
    echo start >> "$LOG"
    [ "$FAULT" != start ] || return 70
    echo "native-common-boot=$NEW"
}}
"""
            rc, stdout, stderr = run_shell(force_start + "\n" + harness +
                                           '\nshared_apply_start_force_bound_service "committed $OLD strategies"\n')
            expected = ("native-common-boot=" + (old if mode == "running" else new) + "\n"
                        if expected_rc == 0 else "")
            require(rc == expected_rc and log.read_text().splitlines() == calls and
                    stdout == expected,
                    "FORCE_START_ROUTE_" + mode + "_" + fault + repr((rc, stdout, stderr)))
    print('S11C_BOUND_FORCE_START_ROUTE=PASS')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
