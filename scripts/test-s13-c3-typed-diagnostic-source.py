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
import shared_apply_operation as shared
from auto_detect_cursor_chain import CursorChain
from auto_detect_fd import probe_stopped_learning_pending_fd
import inspect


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
            # Snapshot-only mode must be accepted for fixed failure typing
            # without enabling any additional checkpoint lstat phase.
            with patch.dict(os.environ, {
                    "ZAPRET2_S13_C3_TYPED_DIAGNOSTIC": "2"}):
                assert bridge._s13_ci_diag_enabled()
                marker2 = bridge._s13_ci_child_failure(
                    bridge.V2OriginalConfigRefused("pins_fourth_ctime"))
                assert marker2 is not None and marker2.endswith(
                    ":unclassified\n")
                # Raw pins_* is intentionally NOT in the transport allowlist.
                # The original double-snapshot caller namespaces fixed codes.
                wrapped2 = bridge._s13_ci_child_failure(
                    bridge.V2OriginalConfigRefused(
                        "learning_checkpoint_pins_fourth_ctime"))
                assert wrapped2 is not None and wrapped2.endswith(
                    ":learning_checkpoint_pins_fourth_ctime\n")
                # End-to-end fixed grammar, not merely a source helper
                # label. A previous native run suppressed p1first because
                # numeric reasons are forbidden by both the Python and PHP
                # diagnostic transports.
                for category in (
                    "postfirst_ctime_noatime", "postsecond_ctime_noatime",
                    "postprior_ctime_noatime", "postfirst_ctime_atime",
                    "foreign"):
                    reason = "learning_checkpoint_" + category
                    tagged = bridge._s13_ci_child_failure(
                        bridge.V2OriginalConfigRefused(reason))
                    assert tagged is not None and tagged.endswith(":" + reason + "\n")
                    php_marker = tagged.replace(
                        "S13C3PY:", "S13C3PHPFAIL:").encode("ascii")
                    assert bridge._S13_CHILD_MARKER.fullmatch(php_marker)
            with patch.dict(os.environ, {
                    "ZAPRET2_S13_C3_TYPED_DIAGNOSTIC": "3"}):
                assert not bridge._s13_ci_diag_enabled()
                assert bridge._s13_ci_child_failure(
                    bridge.V2OriginalConfigRefused("pins_fourth_ctime")) is None
            for category in ("process_gone", "file_gone", "permission", "memory",
                             "file_type", "process_table", "mixed"):
                reason = "learning_cycle_sealed_native_unknown_fd_census_stderr_" + category
                tagged = bridge._s13_ci_child_failure(bridge.V2OriginalConfigRefused(reason))
                assert tagged is not None and tagged.endswith(":" + reason + "\n")
                assert bridge._S13_CHILD_MARKER.fullmatch(
                    tagged.replace("S13C3PY:", "S13C3PHPFAIL:").encode("ascii"))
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
    # Native mode 2 compares ONLY metadata previously read by original P1
    # and existing two full checkpoint snapshots. No extra stat or new
    # trust source is needed, and every other modification is refused.
    monitored = str(model.COMMON_ACTIVE / "managed" / "hostlist-youtube.txt")
    left = {monitored: ((1, 2, 3, 4, 5), "sha")}
    right = {monitored: ((1, 2, 8, 4, 5), "sha")}
    clocks = [(0, 0, 0, 6), (0, 0, 0, 6)]
    assert model._s13_c3_p1_ctime_boundary(
        {"youtube": ((1, 2, 3, 4, 5), 6)}, left, right, clocks
    ) == "postfirst_ctime_noatime"
    assert model._s13_c3_p1_ctime_boundary(
        {"youtube": ((1, 2, 8, 4, 5), 6)}, left, right, clocks
    ) == "postsecond_ctime_noatime"
    assert model._s13_c3_p1_ctime_boundary(
        {"youtube": ((1, 2, 1, 4, 5), 6)}, left, right, clocks
    ) == "postprior_ctime_noatime"
    assert model._s13_c3_p1_ctime_boundary(
        {"youtube": ((1, 2, 3, 4, 5), 6)}, left, right,
        [(0, 0, 0, 6), (0, 0, 0, 7)]
    ) == "postfirst_ctime_atime"
    assert model._s13_c3_p1_ctime_boundary(
        {"youtube": ((1, 9, 3, 4, 5), 6)}, left, right, clocks
    ) == "foreign"
    assert model._s13_c3_p1_ctime_boundary(
        {}, left, right, clocks
    ) == "unknown"
    assert model._s13_c3_p1_ctime_boundary(
        {"youtube": ((1, 2, 3, 4, 5), 6)}, left, left, clocks
    ) == "unknown"
    stages = ("entry", "queue", "tip", "checkpoint", "prefix",
              "found", "projection", "pins", "return")
    nochange = [[(label, 100, (100, 33188, 0, 0, 1))
                 for label in stages] for _ in range(2)]
    assert model._s13_c3_ctime_phase(nochange) == "unknown"
    altered = [[(label, 100, (100, 33188, 0, 0, 1))
                for label in stages] for _ in range(2)]
    altered[1][3] = ("checkpoint", 102, (100, 33188, 0, 0, 1))
    for index in range(4, len(stages)):
        altered[1][index] = (stages[index], 102, (100, 33188, 0, 0, 1))
    assert model._s13_c3_ctime_phase(altered) == "tip_checkpoint"
    altered[1][3] = ("checkpoint", 102, (100, 33188, 0, 1, 1))
    assert model._s13_c3_ctime_phase(altered) == "tip_checkpoint_foreign"
    assert model._s13_c3_ctime_phase([]) == "unknown"
    assert "_s13_ci_step" in inspect.signature(
        CursorChain.attest_learning_cycle_prefix).parameters
    assert "_s13_ci_step" in inspect.signature(
        probe_stopped_learning_pending_fd).parameters
    e = [[(name, 100, (100, 33188, 0, 0, 1)) for name in
          ("entry", "queue", "tip", "checkpoint", "prefix_entry",
           "prefix_epoch", "prefix_scan_pre", "prefix_scan_read",
           "prefix_scan_fd_pre", "prefix_scan_fd", "prefix_scan_owner",
           "prefix_done", "prefix", "found", "projection", "pins", "return")]
         for _ in range(2)]
    e[1][9] = ("prefix_scan_fd", 102, (100, 33188, 0, 0, 1))
    for i in range(10, len(e[1])):
        label = e[1][i][0]
        e[1][i] = (label, 102, (100, 33188, 0, 0, 1))
    assert model._s13_c3_ctime_phase(e) == "prefix_scan_fd_pre_prefix_scan_fd"
    f = [[(name, 100, (100, 33188, 0, 0, 1)) for name in (
          "entry", "tip", "checkpoint", "prefix_entry",
          "prefix_scan_fd_pre", "fd_open_pre", "fd_open", "fd_owner_pre",
          "fd_owner", "fd_census_pre", "fd_census", "fd_owner2_pre",
          "fd_owner2", "fd_inode", "prefix_scan_fd", "prefix_done",
          "prefix", "pins", "return")] for _ in range(2)]
    f[1][10] = ("fd_census", 101, (100, 33188, 0, 0, 1))
    for i in range(11, len(f[1])):
        tag = f[1][i][0]
        f[1][i] = (tag, 101, (100, 33188, 0, 0, 1))
    assert model._s13_c3_ctime_phase(f) == "fd_census_pre_fd_census"
    # The new native-only eight-field observation uses the same lstat.
    # Only fixed metadata categories may leave the disposable VM.
    for suffix, physical in (
        ("ctime_only", (100, 33188, 0, 0, 1, 8, 9, 10)),
        ("atime", (100, 33188, 0, 0, 1, 11, 9, 10)),
        ("mtime", (100, 33188, 0, 0, 1, 8, 11, 10)),
        ("size", (100, 33188, 0, 0, 1, 8, 9, 11)),
        ("foreign", (101, 33188, 0, 0, 1, 8, 9, 10)),
    ):
        first = [(name, 100, (100, 33188, 0, 0, 1, 8, 9, 10))
                 for name in stages]
        last = first.copy()
        for position in range(3, len(stages)):
            last[position] = (stages[position], 102, physical)
        reason = model._s13_c3_ctime_phase([first, last])
        assert reason == "tip_checkpoint_" + suffix, reason
        assert "/never/" not in reason and len(reason) <= 85
    assert model._s13_c3_ctime_phase([
        [(name, 100, (1, 2, 3, 4, 5, 6, 7, 8)) for name in stages],
        [(name, 100, (1, 2, 3, 4, 5, 6, 7, 8)) for name in stages],
    ]) == "unknown"
    try:
        shared._native_bound_terminal_acked_tree(
            "a" * 32, "b" * 64, Path("/tmp/untrusted-work"),
            Path("/tmp/untrusted-active"), 0)
    except shared.SharedOperationError as exc:
        assert str(exc) == "original terminal ACK full-tree scope required"
    else:
        raise AssertionError("terminal ACK accepted unqualified platform")
    shared_code = (ROOT /
        "src/opnsense/scripts/OPNsense/Zapret/backend/shared_apply_operation.py"
    ).read_text()
    for needle in (
        "with queue.exclusive(existing_only=True):",
        'with writer.exclusive_targets():',
        "qualified_completed_learning(",
        "_project_acked_learning_tree(",
        'if finalization and cleanup and _exists(terminal_ready):',
        "original terminal ACK Found postimage changed",
    ):
        assert needle in shared_code, needle
    # No terminal no-op can be authorized by a portable/synthetic caller.
    with patch.object(shared.sys, "platform", "linux"):
        try:
            shared.native_bound_terminal_stop_noop("a" * 32)
        except shared.SharedOperationError as exc:
            assert str(exc) == "original terminal Stop no-op scope required"
        else:
            raise AssertionError("terminal STOPPED no-op bypassed FreeBSD")
    shell_code = (ROOT /
        "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
    ).read_text()
    assert "common-bound-auto-stop-terminal-noop" in shell_code
    # Current C3 production path must retain its exact executable Git mode.
    import subprocess
    track = subprocess.run(
        ["git", "ls-files", "-s", "--",
         "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert track.split()[0] == "100755", track
    workflow_code = (ROOT /
        ".github/workflows/tz6v5-s13-c3-real-owner.yml").read_text()
    assert ("      - src/opnsense/scripts/OPNsense/Zapret/"
            "zapret_service.sh") in workflow_code
    assert "native-common-stop-noop=qualified" in shell_code
    assert '"$_shared_stop_operator" = 1' in shell_code
    assert '"$_shared_stop_force" = 0' in shell_code
    assert '"$_shared_stop_page" = strategies' in shell_code
    for code in (
        "def native_bound_terminal_stop_noop(",
        "attest_learning_stopped_generation()",
        "verify_original_operation_pins(",
        "_native_bound_terminal_acked_tree(",
        "verify_prior_state(adapter, empty, empty)",
        '"stop_cleanup" in record',
        '"stop_force" in record',
        "bound_stop_noop_request",
        'print("native-common-stop-noop=qualified")',
    ):
        assert code in shared_code, code
    model_source = (ROOT /
        "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_original_v2_model.py"
    ).read_text()
    assert ('os.environ.get("ZAPRET2_S13_C3_TYPED_DIAGNOSTIC") == "1"'
            in model_source)
    assert ('s13_diag = (_s13_ci_diag_enabled() and'
            in model_source)
    assert ('category = _s13_c3_checkpoint_drift(first, second)'
            in model_source)
    assert "if second != first:" in model_source
    assert 'category = "learning_checkpoint_" + category' in model_source
    native_source = (ROOT /
        "scripts/test-tz6v5-s13-c3-real-stopped-owner-native.py"
    ).read_text()
    assert 'def snapshot_only_service_environment(canary)' in native_source
    assert 'env["ZAPRET2_S13_C3_TYPED_DIAGNOSTIC"] = "2"' in native_source
    # PHP owns the original Config FD4 and explicitly creates a minimal
    # child environment: it must transfer the authenticated exact CI
    # snapshot-only mode 2, not drop or silently force it back to mode 1.
    php_bridge = (ROOT /
        "src/opnsense/scripts/OPNsense/Zapret/auto_detect_config_snapshot.php"
    ).read_text()
    assert ("in_array(getenv('ZAPRET2_S13_C3_TYPED_DIAGNOSTIC'),"
            " ['1', '2'], true)") in php_bridge
    assert ("'ZAPRET2_S13_C3_TYPED_DIAGNOSTIC' =>"
            "\n                                (string)getenv("
            "'ZAPRET2_S13_C3_TYPED_DIAGNOSTIC')") in php_bridge
    assert "'ZAPRET2_S13_C3_TYPED_DIAGNOSTIC' => '1'" not in php_bridge
    assert "getenv('ZAPRET2_S13_C3_TYPED_DIAGNOSTIC') === '1'" not in php_bridge
    private_test = (ROOT /
        "scripts/test-tz6v5-s13-c3-real-stopped-owner-native.py"
    ).read_text()
    assert "def original_ufs_private_ctime_probe() -> dict:" in private_test
    assert "native_root()" in private_test
    assert ('sys.path.insert(0, "/usr/local/opnsense/scripts/OPNsense/'
            'Zapret/backend")') in private_test
    assert "except (ImportError, OSError):" in private_test
    assert 'prefix=".s13-c3-private-ufs-", dir=str(parent)' in private_test
    assert "managed_stat.st_dev != parent_stat.st_dev" in private_test
    assert '["/bin/df", "-T", str(parent)]' in private_test
    assert 'rows[1][1] != "ufs"' in private_test
    assert '["/usr/bin/stat", "-f", "%T", str(parent)]' not in private_test
    assert "_replace(target, original, replacement, 0," in private_test
    assert "[\"/usr/bin/fstat\", \"-n\", \"-v\", \"-m\"," in private_test
    assert "S13_C3_NATIVE_ISOLATED_UFS_CTIME=" in private_test
    assert "S13_C3_NATIVE_TEST_EVENT_IN_ORIGINAL_INODES=PASS" in private_test
    writer_source = (ROOT /
        "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_destination_commit.py"
    ).read_text()
    assert 'self._s13_c3_post_p1_pins = s13_postimage' in writer_source
    assert 's13_postimage[name] = (_file_identity(installed),' in writer_source
    assert 'installed.st_atime_ns)' in writer_source
    assert 'if s13_diag or s13_p1:' in model_source
    # Mode 2 populates existing atimes too. Never let the old mode 1
    # per-phase branch eat mode 2, which has ZERO extra phase lstat.
    assert ('if (category == "pins_fourth_ctime" and s13_diag and'
            in model_source)
    assert 'elif category == "pins_fourth_ctime" and s13_p1:' in model_source
    assert 'category = _s13_c3_checkpoint_drift(first, second)' in model_source
    assert 'if second != first:' in model_source
    # The post-rename fsync experiment failed on native FreeBSD; do not
    # retain an unproven writer mutation.
    before = writer_source.index("        os.fsync(fd)\n        written = os.fstat(fd)")
    after = writer_source.index(
        "        os.replace(temp, path)\n        _sync(path.parent)")
    assert before < after and (
        "        os.replace(temp, path)\n        os.fsync(fd)" not in writer_source)
    print("S13_C3_TYPED_FAILURE_SOURCE_GUARD=PASS")


if __name__ == "__main__":
    main()
