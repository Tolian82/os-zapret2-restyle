#!/usr/bin/env python3
"""S11-B regression: distinguish explicit original probe REFUSED from unavailable exec.

No native locks or external programs: each fixed child outcome is deliberately
mocked and the real production classifier is called unchanged.
"""
import contextlib
import io
import os
import pathlib
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] /
    "src/opnsense/scripts/OPNsense/Zapret/backend"))
from neutral_schema3_saved_wan_preimage import (
    _native_call, SavedWanPreimageRefused, _SIZE)

COMMAND = ("/usr/local/bin/php", "preflight")


def test_result(obj, expected):
    with patch("neutral_schema3_saved_wan_preimage.subprocess.run", return_value=obj) as runner:
        if expected is None:
            assert _native_call(COMMAND) == b"prepared\n"
        else:
            try:
                _native_call(COMMAND)
            except SavedWanPreimageRefused as error:
                assert str(error) == expected, (str(error), expected)
            else:
                raise AssertionError("unsafe probe result accepted")
        runner.assert_called_once_with(
            COMMAND, capture_output=True, timeout=12, check=False, pass_fds=(9,))


test_result(subprocess.CompletedProcess(COMMAND, 0, b"prepared\n", b""), None)
for result in (
    subprocess.CompletedProcess(COMMAND, 69, b"", b"guard refused"),
    subprocess.CompletedProcess(COMMAND, 1, b"bad\n", b""),
    subprocess.CompletedProcess(COMMAND, 0, b"", b""),
    subprocess.CompletedProcess(COMMAND, 0, b"x" * (_SIZE + 1), b""),
):
    test_result(result, "NATIVE_ORIGINAL_PROBE_REFUSED")
for error in (
    subprocess.TimeoutExpired(COMMAND, 12),
    FileNotFoundError(2, "missing executable"),
    ValueError("runner input invalid"),
):
    with patch("neutral_schema3_saved_wan_preimage.subprocess.run", side_effect=error):
        try:
            _native_call(COMMAND)
        except SavedWanPreimageRefused as raised:
            assert str(raised) == "NATIVE_ORIGINAL_PROBE_UNAVAILABLE", str(raised)
        else:
            raise AssertionError("unavailable native probe accepted")
print("S11_NATIVE_ORIGINAL_PROBE_RESULT_CODES=PASS")

# Native diagnostics must survive configd's clean environment. Never forward
# child payload, paths, or unrecognized lookalike codes. Same rc and timeout.
RETIRED = ("/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh",
           "auto_detect_minute.py", "--retired-ready")
F = "S11_RETIRE_NATIVE_FAILURE="
G = "S11_RETIRE_NATIVE_GUARD="
R = "NATIVE_ORIGINAL_PROBE_REFUSED"
U = "NATIVE_ORIGINAL_PROBE_UNAVAILABLE"

def check_diagnostic(arg, response, error, expected, markers):
    output = io.StringIO()
    replacement = {"side_effect": error} if error is not None else {"return_value": response}
    with patch.dict(os.environ, {}, clear=True), \
            patch("neutral_schema3_saved_wan_preimage.subprocess.run", **replacement) as runner, \
            contextlib.redirect_stderr(output):
        try:
            actual = _native_call(arg)
        except SavedWanPreimageRefused as exc:
            actual = str(exc)
        assert actual == expected, (actual, expected)
        runner.assert_called_once_with(
            arg, capture_output=True, timeout=12, check=False, pass_fds=(9,))
    assert output.getvalue().splitlines() == markers, output.getvalue()

def retired_result(rc, stdout, stderr=b""):
    return subprocess.CompletedProcess(RETIRED, rc, stdout, stderr)

check_diagnostic(RETIRED, retired_result(0, b"auto-detect-retire=ready\n"),
                 None, b"auto-detect-retire=ready\n", [])
check_diagnostic(RETIRED, retired_result(69, b"",
    b"auto-detect-retire-guard=stopped_learning_source_fd_unknown\n"
    b"auto-detect-retire-refused=LearningRetirementRefused\nprivate.example\n"),
    None, R, [F+"child-refused", G+"fd-unknown", G+"retirement-refused"])
check_diagnostic(RETIRED, retired_result(69, b"",
    b"auto-detect-retire-guard=stopped_learning_source_fd_unknown secret\n/private/config.xml\n"),
    None, R, [F+"child-refused"])
check_diagnostic(RETIRED, retired_result(69, b"",
    b"auto-detect-retire-guard=stopped_learning_source_fd_busy\n"),
    None, R, [F+"child-refused", G+"fd-busy"])
check_diagnostic(RETIRED, retired_result(69, b"",
    b"auto-detect-retire-refused=GenerationRefused\n"), None, R,
    [F+"child-refused", G+"owner-refused"])
check_diagnostic(RETIRED, retired_result(69, b"",
    b"x"*17000+b"\nauto-detect-retire-refused=ReceiptRefused\n"), None, R,
    [F+"child-refused"])
check_diagnostic(RETIRED, None, subprocess.TimeoutExpired(RETIRED, 12), U, [F+"child-timeout"])
check_diagnostic(RETIRED, None, FileNotFoundError("private"), U, [F+"child-unavailable"])
check_diagnostic(COMMAND, retired_result(69, b"",
    b"auto-detect-retire-refused=GenerationRefused\n"), None, R, [])
check_diagnostic(COMMAND, None, subprocess.TimeoutExpired(COMMAND, 12), U, [])
print("S11_RETIRE_NATIVE_FAILURE_PROPAGATION=PASS")
