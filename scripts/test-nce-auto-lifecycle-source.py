#!/usr/bin/env python3
"""Source-only checks for the NCE ordinary route. No guest access."""
import ast
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

SOURCE = Path(__file__).with_name("stage2-opnsense-schema3-native-lifecycle.py")
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
FUNCS = {node.name: node for node in TREE.body if isinstance(node, ast.FunctionDef)}


def calls(node):
    return [n.func.id for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]


class ReusableAutoSource(unittest.TestCase):
    def test_exact_oracles_shared(self):
        for name, marker in (
            ("verify_auto_no_change", "S13_NATIVE_BOUND_AUTO_NO_CHANGE=PASS"),
            ("verify_stopped_auto_apply", "S13_NATIVE_STOPPED_AUTO_UNCHANGED_APPLY_START=PASS"),
        ):
            self.assertIn(marker, ast.unparse(FUNCS[name]))
            self.assertIn(name, calls(FUNCS["execute"]))
        self.assertIn("verify_stopped_auto_apply", calls(FUNCS["ordinary_auto_lifecycle"]))

    def test_mode_separated_before_setup_and_disposable_sections(self):
        source = ast.unparse(FUNCS["execute"])
        self.assertLess(source.index("NCE_REUSABLE_MODE_CONFLICT"), source.index("reusable_auto_context()"))
        self.assertLess(source.index("reusable_auto_context()"), source.index("verify_native_pkg_and_first_config()"))
        self.assertLess(source.index("return ordinary_auto_lifecycle("), source.index("verify_negative_stopped_lab("))
        self.assertLess(source.index("return ordinary_auto_lifecycle("), source.index("interrupted_original_retirement("))
        self.assertIn("PASS_S12_PUBLIC_BOUND_RESTART_ROLLBACK", source)
        self.assertIn("PASS_S13_C3_REAL_STOPPED_P2C_NATIVE_SOURCE_INJECTION", source)

    def test_guard_binding_is_read_only(self):
        source = ast.unparse(FUNCS["reusable_auto_context"])
        for marker in ("allow-stopped-purge", "request.json", "pending.json",
                       "result.json", "s13-auto-lifecycle", "kern.vm_guest", "zfs",
                       "0o700", "0o600"):
            # ast.unparse normalizes octal literals.
            expected = str(int(marker, 8)) if marker.startswith("0o") else marker
            self.assertIn(expected, source)
        for forbidden in ("write_bytes(", "unlink(", "mkdir(", "chmod(", "flock("):
            self.assertNotIn(forbidden, source)

    def test_focused_and_reusable_routes_separate(self):
        execute = ast.unparse(FUNCS["execute"])
        self.assertIn("if start_physical or auto_no_change or retired_disable or retired_enable:", execute)
        self.assertIn("nc_after = verify_auto_no_change(ident, first_pid, saved)", execute)
        self.assertIn("nc_after[0][0]", execute)
        self.assertIn("return nc_after", ast.unparse(FUNCS["verify_auto_no_change"]))
        self.assertLess(execute.index("PASS_S13_NATIVE_AUTO_NO_CHANGE"), execute.index("return ordinary_auto_lifecycle("))
        self.assertIn("NCE_AUTO_SCHEDULER_NOT_OFF", execute)
        self.assertIn("PASS_NCE_AUTO_ORDINARY_LIFECYCLE", ast.unparse(FUNCS["ordinary_auto_lifecycle"]))
        h = load_harness()
        with mock.patch.object(h, "native_root") as cloud, mock.patch.object(h, "reusable_auto_context") as local:
            for modes in ({"auto_no_change": True, "reusable_auto": True},
                          {"auto_no_change": True, "crash": True}):
                with self.assertRaisesRegex(h.Refused, "NCE_REUSABLE_MODE_CONFLICT"):
                    h.execute(**modes)
            cloud.assert_not_called()
            local.assert_not_called()

    def test_changed_successor_zfs_retry_uses_exact_existing_oracle(self):
        execute = ast.unparse(FUNCS["execute"])
        journey = ast.unparse(FUNCS["retired_changed_auto_journey"])
        retry = ast.unparse(FUNCS["verify_auto_no_change"])
        self.assertIn("reusable_auto_context('s13-auto-no-change')", execute)
        self.assertIn("verify_retry=True", execute)
        self.assertIn("verify_auto_no_change(ident, pid, saved, changed_retry=True)", journey)
        self.assertIn("'autorestart': 'off'", retry)
        self.assertIn("S13_NATIVE_STOPPED_CHANGED_AUTO_NO_CHANGE=PASS", retry)
        self.assertIn("nc_equal = nc_after == nc_before", retry)
        self.assertIn("completed_history_snapshot() == history", journey)
        self.assertLess(journey.index("verify_auto_no_change(ident, pid, saved, changed_retry=True)"),
                        journey.rindex("service_action('stop')"))
        registry = json.loads(SOURCE.with_name("native-ci-suites.json").read_text())
        entry = registry["suites"]["s13-auto-no-change"]
        self.assertEqual(entry["args"], ["--native-auto-no-change"])
        self.assertEqual(entry["runners"], ["tnas"])
        self.assertEqual(entry["filesystems"], ["zfs"])
        self.assertFalse(entry["requires_disposable"])
        self.assertEqual(entry["final"], "STOPPED")
        self.assertIs(entry["evidence"]["fields"]["changed_successor_no_change"], True)
        self.assertEqual(entry["evidence"]["hex_fields"]["changed_generation"], 32)
        self.assertIn("S13_NATIVE_STOPPED_CHANGED_AUTO_NO_CHANGE=PASS", entry["evidence"]["markers"])

    def test_running_diagnostic_is_not_product_acceptance(self):
        execute = ast.unparse(FUNCS["execute"])
        journey = ast.unparse(FUNCS["running_changed_auto_journey"])
        self.assertIn("reusable_auto_context('s13-auto-running-diagnostic')", execute)
        self.assertIn("reply.returncode == 69", journey)
        self.assertIn("diagnostic_running_image() == diagnostic_before", journey)
        self.assertIn("'product_apply_accepted': False", journey)
        self.assertIn("S13_RUNNING_DIAGNOSTIC_UNEXPECTED_ACCEPTANCE", journey)
        self.assertLess(journey.index("S13_NATIVE_RUNNING_CHANGED_AUTO_REFUSAL_ATTESTED=PASS"),
                        journey.index("S13_NATIVE_RUNNING_CHANGED_AUTO_DIAGNOSTIC_STOPPED=PASS"))
        for forbidden in ("overlay", "kill(", "force", "prepare_private_wan_assignment", "reboot("):
            self.assertNotIn(forbidden, journey)
        entry = json.loads(SOURCE.with_name("native-ci-suites.json").read_text())["suites"]["s13-auto-running-diagnostic"]
        self.assertEqual(entry["args"], ["--native-reusable-running-auto-diagnostic"])
        self.assertEqual(entry["runners"], ["tnas"])
        self.assertEqual(entry["filesystems"], ["zfs"])
        self.assertEqual(entry["initial"], "CLEAN")
        self.assertEqual(entry["final"], "STOPPED")
        self.assertFalse(entry["requires_disposable"])
        self.assertFalse(entry["requires_reboot"])
        self.assertIs(entry["evidence"]["fields"]["product_apply_accepted"], False)
        self.assertEqual(entry["evidence"]["status"], "PASS_S13_RUNNING_CHANGED_AUTO_REFUSAL_DIAGNOSTIC")

    def test_running_changed_positive_is_distinct_from_diagnostic(self):
        execute = ast.unparse(FUNCS["execute"])
        journey = ast.unparse(FUNCS["running_changed_auto_journey"])
        self.assertIn("reusable_auto_context('s13-auto-running-change')", execute)
        self.assertIn("S13_NATIVE_RUNNING_CHANGED_AUTO_P1_PRESERVED=PASS", journey)
        self.assertIn("p2c.append_once(native", journey)
        self.assertIn("p2c.ack_files(prior_id)", journey)
        entry = json.loads(SOURCE.with_name("native-ci-suites.json").read_text())["suites"]["s13-auto-running-change"]
        self.assertEqual(entry["args"], ["--native-reusable-running-auto-change"])
        self.assertEqual(entry["runners"], ["tnas"])
        self.assertEqual(entry["filesystems"], ["zfs"])
        self.assertEqual(entry["initial"], "CLEAN")
        self.assertEqual(entry["final"], "STOPPED")
        self.assertFalse(entry["requires_disposable"])
        self.assertFalse(entry["requires_reboot"])
        self.assertIs(entry["evidence"]["fields"]["product_apply_accepted"], True)
        self.assertIs(entry["evidence"]["fields"]["retired_p1_preserved"], True)
        self.assertIs(entry["evidence"]["fields"]["real_network_discovery"], False)
        self.assertEqual(entry["evidence"]["status"], "PASS_S13_NATIVE_RUNNING_CHANGED_AUTO_RESTART")

    def test_ordinary_scope(self):
        node = FUNCS["ordinary_auto_lifecycle"]
        self.assertEqual([n.args[0].value for n in ast.walk(node)
                          if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                          and n.func.id == "service_action"],
                         ["stop", "start", "restart", "stop"])
        source = ast.unparse(node)
        self.assertIn("PASS_NCE_AUTO_ORDINARY_LIFECYCLE", source)
        self.assertIn("NCE_NATIVE_AUTO_FINAL_STOPPED=PASS", source)
        self.assertIn("reusable_config_projection() == foreign_config", source)
        self.assertIn("reusable_firewall_image() == ([], foreign_rules)", source)
        for forbidden in ("overlay", "kill(", "force", "prepare_private_wan_assignment", "reboot("):
            self.assertNotIn(forbidden, source)


def load_harness():
    spec = importlib.util.spec_from_file_location("nce_harness", SOURCE)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


class ReusableAutoGuard(unittest.TestCase):
    def setUp(self):
        self.h = load_harness()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "zapret2-ci-tools" / "universal-v1"
        self.jobdir = self.root / "jobs" / "53"
        self.work = self.jobdir / "source"
        for directory in (self.root.parent, self.root, self.root / "jobs", self.jobdir, self.work):
            directory.mkdir(mode=0o700)
            directory.chmod(0o700)
        self.sha = "a" * 40
        self.job = {"operation": "native", "schema": 2, "source": self.sha,
                    "suite": "s13-auto-lifecycle"}
        self.write(self.root / "allow-stopped-purge", b"APPROVED DEDICATED TNAS TEST GUEST\n")
        self.write(self.jobdir / "request.json", self.canonical(self.job))
        self.write(self.root / "pending.json", self.canonical({"id": 53, "job": self.job}))
        root, work = self.root, self.work

        class FixturePath:
            def __new__(cls, value):
                if str(value) == "/root/zapret2-ci-tools/universal-v1":
                    return root
                raise AssertionError("unexpected path construction")
            @staticmethod
            def cwd():
                return work

        self.enterContext(mock.patch.object(self.h, "Path", FixturePath))
        self.enterContext(mock.patch.object(self.h, "HERE", self.work / "scripts"))
        self.enterContext(mock.patch.object(self.h, "native_root", return_value=self.sha))
        # Simulate root-owned fixture metadata only; no real privileged actions.
        real_lstat = Path.lstat
        def root_lstat(path, *args, **kwargs):
            m = real_lstat(path, *args, **kwargs)
            return SimpleNamespace(st_mode=m.st_mode, st_uid=0, st_nlink=m.st_nlink, st_size=m.st_size)
        self.enterContext(mock.patch.object(Path, "lstat", root_lstat))
        self.cmd = self.enterContext(mock.patch.object(self.h, "command", side_effect=self.command))

    @staticmethod
    def canonical(value):
        return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")

    @staticmethod
    def write(path, data):
        path.write_bytes(data)
        path.chmod(0o600)

    def command(self, *argv, timeout):
        if argv == ("git", "rev-parse", "HEAD"):
            out = self.sha + "\n"
        elif argv == ("sysctl", "-n", "kern.vm_guest"):
            out = "kvm\n"
        elif len(argv) == 3 and argv[:2] == ("/bin/df", "-T"):
            out = "Filesystem Type\npool zfs\n"
        else:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, out, "")

    def test_exact_context(self):
        self.assertEqual(self.h.reusable_auto_context(), self.sha)
        self.assertEqual(self.cmd.call_count, 5)

    def test_exact_list_context_and_cross_suite_refusal(self):
        list_job = {**self.job, "suite": "s13-list-lifecycle"}
        self.write(self.jobdir / "request.json", self.canonical(list_job))
        self.write(self.root / "pending.json", self.canonical({"id": 53, "job": list_job}))
        self.assertEqual(self.h.reusable_auto_context("s13-list-lifecycle"), self.sha)
        self.assertEqual(self.cmd.call_count, 5)
        self.cmd.reset_mock()
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()
        self.cmd.assert_not_called()

    def test_exact_focused_context_and_cross_suite_refusal(self):
        focused_job = {**self.job, "suite": "s13-auto-no-change"}
        self.write(self.jobdir / "request.json", self.canonical(focused_job))
        self.write(self.root / "pending.json", self.canonical({"id": 53, "job": focused_job}))
        self.assertEqual(self.h.reusable_auto_context("s13-auto-no-change"), self.sha)
        self.assertEqual(self.cmd.call_count, 5)
        self.cmd.reset_mock()
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()
        self.cmd.assert_not_called()

    def test_exact_running_diagnostic_context_and_conflicts(self):
        job = {**self.job, "suite": "s13-auto-running-diagnostic"}
        self.write(self.jobdir / "request.json", self.canonical(job))
        self.write(self.root / "pending.json", self.canonical({"id": 53, "job": job}))
        self.assertEqual(self.h.reusable_auto_context("s13-auto-running-diagnostic"), self.sha)
        self.assertEqual(self.cmd.call_count, 5)
        self.cmd.reset_mock()
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()
        self.cmd.assert_not_called()
        with mock.patch.object(self.h, "native_root") as cloud, \
                mock.patch.object(self.h, "reusable_auto_context") as local:
            with self.assertRaisesRegex(self.h.Refused, "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT"):
                self.h.execute(running_auto_diagnostic=True)
            for other in ("reusable_auto", "auto_no_change", "reusable_list", "crash", "retired_disable"):
                with self.assertRaisesRegex(self.h.Refused, "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT"):
                    self.h.execute(running_auto_change=True, running_auto_diagnostic=True, **{other: True})
            cloud.assert_not_called()
            local.assert_not_called()

    def test_exact_running_change_context_and_conflicts(self):
        job = {**self.job, "suite": "s13-auto-running-change"}
        self.write(self.jobdir / "request.json", self.canonical(job))
        self.write(self.root / "pending.json", self.canonical({"id": 53, "job": job}))
        self.assertEqual(self.h.reusable_auto_context("s13-auto-running-change"), self.sha)
        self.assertEqual(self.cmd.call_count, 5)
        self.cmd.reset_mock()
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context("s13-auto-running-diagnostic")
        self.cmd.assert_not_called()
        with mock.patch.object(self.h, "native_root") as cloud, \
                mock.patch.object(self.h, "reusable_auto_context") as local:
            with self.assertRaisesRegex(self.h.Refused, "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT"):
                self.h.execute(running_auto_reusable=True)
            with self.assertRaisesRegex(self.h.Refused, "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT"):
                self.h.execute(running_auto_change=True, running_auto_reusable=True, running_auto_diagnostic=True)
            for other in ("reusable_auto", "auto_no_change", "reusable_list", "crash", "retired_disable"):
                with self.assertRaisesRegex(self.h.Refused, "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT"):
                    self.h.execute(running_auto_change=True, running_auto_reusable=True, **{other: True})
            cloud.assert_not_called()
            local.assert_not_called()

    def test_list_mode_conflicts_refused_before_setup(self):
        with mock.patch.object(self.h, "reusable_auto_context") as guard:
            for other in ("reusable_auto", "auto_no_change", "first_on",
                          "stopped_list", "crash", "start_physical", "stopped_p2c", "retired_disable"):
                with self.subTest(other=other), self.assertRaisesRegex(
                        self.h.Refused, "NCE_REUSABLE_MODE_CONFLICT"):
                    self.h.execute(reusable_list=True, **{other: True})
            guard.assert_not_called()

    def test_retired_disable_exclusive_with_reusable_modes(self):
        with mock.patch.object(self.h, "native_root") as cloud, \
                mock.patch.object(self.h, "reusable_auto_context") as local:
            for mode in ("reusable_auto", "auto_no_change", "reusable_list"):
                for retired in ("retired_disable", "retired_enable"):
                    with self.subTest(mode=mode, retired=retired), self.assertRaisesRegex(
                            self.h.Refused, "NCE_REUSABLE_MODE_CONFLICT"):
                        self.h.execute(**{retired: True, mode: True})
            with self.assertRaisesRegex(self.h.Refused, "S13_RETIRED_MODE_CONFLICT"):
                self.h.execute(retired_disable=True, retired_enable=True)
            with self.assertRaisesRegex(self.h.Refused, "S13_RETIRED_MODE_CONFLICT"):
                self.h.execute(retired_enable_saved=True)
            cloud.assert_not_called()
            local.assert_not_called()
        self.assertNotIn("foreign_rules", self.h.execute.__code__.co_varnames)
        self.assertTrue(callable(self.h.foreign_rules))

    def test_unregistered_context_refused(self):
        with mock.patch.object(self.h, "native_root") as root:
            with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_MODE_CONFLICT"):
                self.h.reusable_auto_context("s13-c3-stopped")
            root.assert_not_called()
        self.cmd.assert_not_called()

    def test_wrong_request(self):
        self.write(self.jobdir / "request.json", self.canonical({**self.job, "suite": "s13-c3-stopped"}))
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()
        self.cmd.assert_not_called()

    def test_wrong_pending_id(self):
        self.write(self.root / "pending.json", self.canonical({"id": 54, "job": self.job}))
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()
        self.cmd.assert_not_called()

    def test_result_exists(self):
        self.write(self.jobdir / "result.json", b"{}\n")
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()

    def test_request_symlink(self):
        request = self.jobdir / "request.json"
        request.unlink()
        request.symlink_to(self.root / "pending.json")
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()

    def test_insecure_mode(self):
        (self.jobdir / "request.json").chmod(0o644)
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_BINDING_REFUSED"):
            self.h.reusable_auto_context()

    def test_non_zfs(self):
        normal = self.command
        def command(*argv, timeout):
            if argv == ("/bin/df", "-T", "/var/db"):
                return subprocess.CompletedProcess(argv, 0, "Filesystem Type\n/dev/ada ufs\n", "")
            return normal(*argv, timeout=timeout)
        self.cmd.side_effect = command
        with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_PLATFORM_REFUSED"):
            self.h.reusable_auto_context()

    def test_conflicting_mode_refused_before_setup(self):
        with mock.patch.object(self.h, "reusable_auto_context") as guard:
            with self.assertRaisesRegex(self.h.Refused, "NCE_REUSABLE_MODE_CONFLICT"):
                self.h.execute(reusable_auto=True, crash=True)
            guard.assert_not_called()


class ReusableAutoHostRefusal(unittest.TestCase):
    def test_linux_refusal_before_any_command(self):
        h = load_harness()
        with mock.patch.object(h.sys, "platform", "linux"), mock.patch.object(h, "command") as cmd:
            with self.assertRaisesRegex(h.Refused, "NOT_DISPOSABLE_OPNSENSE_SCHEMA3_NATIVE_TRIAL"):
                h.reusable_auto_context()
            cmd.assert_not_called()

    def test_firewall_ranges(self):
        h = load_harness()
        output = "19000 allow ip from any to any\n19099 count ip from any to any\n19100 count ip from any to any\n65535 allow ip from any to any\n"
        with mock.patch.object(h, "command", return_value=subprocess.CompletedProcess([], 0, output, "")):
            owned, foreign = h.reusable_firewall_image()
        self.assertEqual([x.split()[0] for x in owned], ["19000", "19099"])
        self.assertEqual([x.split()[0] for x in foreign], ["19100", "65535"])


if __name__ == "__main__":
    unittest.main()
