#!/usr/bin/env python3
"""S11-C canonical saved-Start failure transport; inert extracted shell source."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
OLD, NEW = "a" * 32, "b" * 32


def require(ok, why):
    if not ok:
        raise RuntimeError("S11C_TYPED_PHYSICAL_FAILURE_REFUSED:" + why)


def extract(source, start, end):
    first = source.find(start)
    last = source.find(end, first + len(start))
    require(first >= 0 and last > first, "HELPER_NOT_EXTRACTABLE")
    return source[first:last]


def execute(script, **env):
    proc = subprocess.run(["/bin/sh"], input=script, text=True,
                          capture_output=True, timeout=8, env={**os.environ, **env})
    return proc.returncode, proc.stdout, proc.stderr


def receipt(stage, activation, cause, code):
    return json.dumps({
        "result": "saved-start-restored-failure", "id": NEW,
        "stage": stage, "activation_exit_status": activation, "cause": cause,
        "lifecycle_result": {
            "schema": 1, "action": "start", "operation_id": NEW,
            "code": code, "stage": stage, "exit_status": 70,
            "runtime_before": "STOPPED", "runtime_after": "STOPPED",
            "active_generation": None, "verification": "verified",
            "stderr_excerpt": None, "log_ref": None,
        },
    }, separators=(",", ":"))


def main():
    source = SOURCE.read_text()
    helper = extract(source, "shared_apply_saved_start_failure_code_service()\n{",
                     "\nshared_apply_saved_start_public_service()\n{")
    public = extract(source, "shared_apply_saved_start_public_service()\n{",
                     "\n# S11: explicit force Start")
    require('_s11_public_reply=$(shared_apply_saved_start_join_service "$_s11_public_new")' in public
            and '[ "$_s11_public_restored" = bound-start=stopped ]' in public
            and '[ "$(shared_apply_status_observe_service)" = stopped ]' in public,
            "ORIGINAL_STOPPED_REPROOF_MISSING")
    variants = [
        ("D16", 1, "no-live-pid", "ENGINE_START_NO_LIVE_PID", "engine-start-no-live-pid"),
        ("D16", 70, "no-live-pid", "ENGINE_START_NO_LIVE_PID", "engine-start-no-live-pid"),
        ("D16", 1, "stability-unverified", "ENGINE_START_STABILITY_UNVERIFIED",
         "engine-start-stability-unverified"),
        ("D16", 70, "stability-unverified", "ENGINE_START_STABILITY_UNVERIFIED",
         "engine-start-stability-unverified"),
        ("D17", 1, "rule-add-rejected", "IPFW_ATTACH_FAILED", "ipfw-attach-failed"),
    ]
    for stage, activation, cause, code, suffix in variants:
        rc, stdout, stderr = execute(helper +
            '\nshared_apply_saved_start_failure_code_service "$REPLY" "$NEW"\n',
            REPLY=receipt(stage, activation, cause, code), NEW=NEW)
        require(rc == 0 and stdout == suffix + "\n" and not stderr,
                "CANONICAL_CASE_" + suffix + "_" + str(activation))
    sample = json.loads(receipt(*variants[0][:4]))
    tampered = [
        {**sample, "id": OLD},
        {**sample, "stage": "D17"},
        {**sample, "activation_exit_status": 2},
        {**sample, "extra": "secret"},
        {**sample, "lifecycle_result": {**sample["lifecycle_result"], "code": "IPFW_ATTACH_FAILED"}},
        {**sample, "lifecycle_result": {**sample["lifecycle_result"], "runtime_after": "RUNNING"}},
        {**sample, "lifecycle_result": {**sample["lifecycle_result"], "exit_status": 0}},
    ]
    for bad in tampered:
        rc, out, _ = execute(helper +
            '\nshared_apply_saved_start_failure_code_service "$REPLY" "$NEW"\n',
            REPLY=json.dumps(bad, separators=(",", ":")), NEW=NEW)
        require(rc != 0 and not out, "FORGED_CANONICAL_FAILURE_ACCEPTED")
    rc, out, _ = execute(helper +
        '\nshared_apply_saved_start_failure_code_service "$REPLY" "$NEW"\n',
        REPLY=receipt(*variants[0][:4]) + "\n" + receipt(*variants[0][:4]), NEW=NEW)
    require(rc != 0 and not out, "DUPLICATE_JSON_ACCEPTED")

    harness = r'''
shared_apply_inspect_service() { echo "committed $OLD strategies"; }
preflight_shared_apply_journal() {
  [ "$1:$2:$3" = "common-bound-start:$OLD:strategies" ] || return 69
  echo bound-start=stopped
}
shared_apply_saved_start_stage_service() { echo "prepared-id=$NEW"; }
shared_apply_saved_start_bind_service() { echo "bound-saved-start-bind=$NEW"; }
shared_apply_saved_start_join_service() { printf '%s\n' "$REPLY"; return "$JOIN_RC"; }
shared_apply_status_observe_service() {
  [ "$BAD" != status ] || return 69
  echo stopped
}
'''
    for stage, activation, cause, code, suffix in variants:
        for verb in ("start", "restart"):
            rc, out, err = execute(helper + "\n" + public + "\n" + harness +
                    '\nshared_apply_saved_start_public_service "$OLD"\n',
                REPLY=receipt(stage, activation, cause, code),
                JOIN_RC="70", BAD="none", OLD=OLD, NEW=NEW,
                _service_receipt_action=verb)
            require(rc == 70 and out ==
                    "zapret-api-lifecycle-v1:" + verb + ":refused:" + suffix + "\n"
                    and not err, "QUALIFIED_FAILURE_NOT_BOUND_TO_VERB_" + verb)
    for bad in ("status", "reply", "unknown"):
        rc, out, _ = execute(helper + "\n" + public + "\n" + harness +
                '\nshared_apply_saved_start_public_service "$OLD"\n',
            REPLY=receipt(*variants[0][:4]) if bad != "reply" else "unexpected",
            JOIN_RC="70" if bad != "unknown" else "69",
            BAD=bad, OLD=OLD, NEW=NEW, _service_receipt_action="start")
        require(rc == 70 and not out, "UNCERTAIN_FAILURE_CLAIMED_" + bad)
    # Extended PHP output goes only to the same-FD9 readback adapter.
    # The real reader/validator is exercised with a real temporary WAL by
    # the saved-start coordinator fixture; here double only that boundary.
    with tempfile.TemporaryDirectory() as tmp:
        runtime = Path(tmp) / 'runtime'
        runtime.write_text('''#!/bin/sh
[ "$#" -eq 3 ] && [ "$1" = "$BACKEND_DIR/status_error_original.py" ] &&
[ "$2" = verify-saved-start-receipt ] && [ "$3" = "$NEW" ] || exit 69
input=$(cat) || exit 69
[ "$input" = "$EXPECTED" ] && [ "$BAD" != wal ] || exit 69
printf '%s\\n' "$MARKER"
''')
        runtime.chmod(0o700)
        for stage, activation, cause, code, marker in (variants[0], variants[-1]):
            base = json.loads(receipt(stage, activation, cause, code))
            terminal = base.pop('lifecycle_result')
            excerpt = ('bind (DIVERT4): Address already in use' if stage == 'D16'
                       else 'ipfw: getsockopt(IP_FW_XADD): Invalid argument')
            ref = 'original-shared-apply-journal:' + NEW + ':' + 'd'*64
            row = {**base, 'stderr_excerpt':excerpt, 'log_ref':ref, 'lifecycle_result':{
                **terminal, 'stderr_excerpt':excerpt, 'log_ref':ref}}
            expected = json.dumps(row, separators=(',', ':'))
            for verb in ('start', 'restart'):
                for bad in ('none', 'wal', 'status'):
                    rc, out, err = execute(helper + "\n" + public + "\n" + harness +
                        '\nshared_apply_saved_start_public_service "$OLD"\n',
                        REPLY=expected, EXPECTED=expected, JOIN_RC="70", BAD=bad,
                        OLD=OLD, NEW=NEW, MARKER=marker, _service_receipt_action=verb,
                        BACKEND_DIR=tmp, PYTHON_RUNTIME=str(runtime))
                    require(rc == 70 and not err and out == (
                        "zapret-api-lifecycle-v1:" + verb + ":refused:" + marker + "\n" +
                        "zapret-api-lifecycle-diagnostic-v1=" + expected + "\n"
                        if bad == 'none' else ''), "S14_EXTENDED_REPLY_OR_REPROOF")
    # The existing saved-start-id branch must not lose rc70 diagnostics
    # in command substitution, nor misclassify a failed Apply as committed.
    route = extract(source, '            _shared_auto_start_rc=0\n',
                    '            ;;\n        prepared-id=*)')
    frame = 'zapret-api-apply-diagnostic-v1={"operation_id":"' + NEW + '"}'
    route_harness = r'''
shared_apply_saved_start_public_service() { printf '%s\n' "$REPLY"; return "$JOIN_RC"; }
route() {
    _shared_auto_start_old="$OLD"
    _shared_auto_start_id="$NEW"
''' + route + '\n}\nroute\n'
    for rc, reply, expected_rc, expected in (
        (70, frame, 70, frame + '\n'), (70, '', 70, ''),
        (69, frame, 69, ''), (0, 'native-common-boot=' + NEW, 0,
                               'apply-decision=START\napplied-id=' + NEW + '\n'),
        (0, frame, 70, ''),
    ):
        got, out, err = execute(route_harness, REPLY=reply, JOIN_RC=str(rc), OLD=OLD, NEW=NEW)
        require((got, out, err) == (expected_rc, expected, ''), 'S14_LINKED_APPLY_FRAME_LOST')
    print("S11C_TYPED_PHYSICAL_FAILURE_SOURCE=PASS")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
