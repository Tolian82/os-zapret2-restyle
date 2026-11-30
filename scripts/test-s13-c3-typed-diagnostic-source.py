#!/usr/bin/env python3
"""Source gate: typed C3 code cannot accidentally publish private data."""
from __future__ import annotations

import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"))
import auto_detect_original_lock_handoff as bridge
import auto_detect_original_v2_model as model


def main() -> None:
    keys = {key for key, _ in bridge._S13_CI_KEYS}
    assert {"ZAPRET2_TZ6V4_SCHEMA3_NATIVE_TRIAL",
            "ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE"}.isdisjoint(keys)
    with patch.dict(os.environ, {key: value for key, value in bridge._S13_CI_KEYS},
                    clear=True):
        assert not bridge._s13_ci_diag_enabled(), "linux cannot emit native details"
        assert bridge._s13_ci_child_failure(RuntimeError("learning_trace")) is None
        with patch.object(bridge.sys, "platform", "freebsd15"), patch.object(
                bridge.os, "geteuid", return_value=0):
            assert bridge._s13_ci_diag_enabled()
            marker = bridge._s13_ci_child_failure(
                bridge.V2OriginalConfigRefused("learning_cycle_test_guard"))
            assert marker is not None and marker.startswith("S13C3PY:v2:")
            assert marker.endswith(":learning_cycle_test_guard\n")
            assert bridge._s13_ci_child_failure(
                RuntimeError("secret.example.com /conf/config.xml")).endswith(
                    ":unclassified\n")
            assert bridge._S13_CHILD_MARKER.fullmatch(
                marker.replace("S13C3PY:", "S13C3PHPFAIL:").encode("ascii"))
            assert not bridge._S13_CHILD_MARKER.fullmatch(
                b"S13C3PHPFAIL:v2:v2:1:learning_test\nleak")
            assert not bridge._S13_CHILD_MARKER.fullmatch(
                b"S13C3PHPFAIL:v2:v2:1:/conf/config.xml\n")
    def records():
        return ({"state": ("unchanged",)}, {}, b"", {},
                {"tree_sha256": "unchanged"},
                {"/never/expose/private/path": ((1, 2, 3, 4, 5), "sha")})
    a = records()
    b = list(a)
    b[5] = {"/never/expose/private/path": ((1, 2, 99, 4, 5), "sha")}
    result = model._s13_c3_checkpoint_drift(a, tuple(b))
    assert result == "pins_first_ctime"
    assert "/never/" not in result and "99" not in result
    c = list(a)
    c[4] = {"tree_sha256": "changed"}
    assert model._s13_c3_checkpoint_drift(a, tuple(c)) == "projection_tree_sha256"
    d = list(a)
    d[0] = {"state": ("changed",)}
    assert model._s13_c3_checkpoint_drift(a, tuple(d)) == "tip_state"
    assert model._s13_c3_checkpoint_drift(a, a) == "unknown"
    writer_source = (ROOT /
        "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_destination_commit.py"
    ).read_text()
    # The same original writer must fsync the staged inode both BEFORE and
    # AFTER the final rename, and still sync the destination directory.
    before = writer_source.index("        os.fsync(fd)\n        written = os.fstat(fd)")
    after = writer_source.index(
        "        os.replace(temp, path)\n"
        "        # The original staged OFD remains open after the final pathname")
    post = writer_source.index("        os.fsync(fd)\n        _sync(path.parent)", after)
    assert before < after < post
    print("S13_C3_TYPED_FAILURE_SOURCE_GUARD=PASS")


if __name__ == "__main__":
    main()
