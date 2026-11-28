#!/usr/bin/env python3
"""S11-B regression: distinguish explicit original probe REFUSED from unavailable exec.

No native locks or external programs: each fixed child outcome is deliberately
mocked and the real production classifier is called unchanged.
"""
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
