#!/usr/bin/env python3
"""Pure C4-B1 tests of the EXACT native preboot stabilization function.

No FreeBSD, physical engine, Config writer, IPFW, FD9 or Lab files are touched.
"""
from __future__ import annotations
import ast
from pathlib import Path
import types
import unittest
from unittest.mock import Mock

SOURCE = Path(__file__).resolve().parent / "test-tz6v5-s13-c4-cold-stopped-reboot-native.py"
raw = SOURCE.read_text()
tree = ast.parse(raw)
function = next((x for x in tree.body if isinstance(x, ast.FunctionDef)
                 and x.name == "canonicalize_clean_stopped_fixture"), None)
if function is None:
    raise RuntimeError("C4_CANONICAL_TEST_MISSING_NATIVE_FUNCTION")
mod = ast.Module(body=[function], type_ignores=[])
ast.fix_missing_locations(mod)


class FakePath:
    def __init__(self, name):
        self.name = str(name)
        self.present = False

    def exists(self):
        return self.present

    def is_symlink(self):
        return False


class CanonicalStoppedTests(unittest.TestCase):
    def setUp(self):
        self.images = {"rendered": "stale", "/conf/config.xml": "config",
                       "journal": "wal"}
        self.before = {
            "source": "zapret_service", "state": "STOPPED",
            "child_running": False, "supervisor_running": False,
            "normal_firewall_hash": "empty", "runtime_args_hash": "args",
            "effective_config_hash": "stale", "bound_auto": None,
        }
        self.template = {
            "owner_id": "f"*32, "digest": "seal",
            "fixture": {"ZAPRET_ENABLED": True, "WAN_IF": True,
                        "HOSTLIST_MODE": True}}
        self.actions = []
        self.reload_rc = 0
        self.drift_saved = False
        self.drift_ipfw = False
        self.drift_args = False
        self.pid = FakePath("pid")
        self.rendered = FakePath("rendered")
        self.journal = FakePath("journal")
        self.output = []

        def require(ok, code):
            if not ok:
                raise RuntimeError(code)

        def sha(path):
            return self.images[path.name]

        def runner(argv, **kwargs):
            self.assertTrue(kwargs["capture_output"])
            self.assertFalse(kwargs["check"])
            if argv[:3] == ["/sbin/ipfw", "-q", "list"]:
                self.actions.append("ipfw")
                count = self.actions.count("ipfw")
                return types.SimpleNamespace(returncode=0, stdout=(
                    b"original" if not self.drift_ipfw or count == 1 else b"foreign"
                ), stderr=b"")
            self.assertEqual(argv, ["/usr/local/sbin/configctl", "template",
                                    "reload", "OPNsense/Zapret"])
            self.actions.append("reload")
            if self.reload_rc == 0:
                self.images["rendered"] = "seal"
                if self.drift_saved:
                    self.images["/conf/config.xml"] = "drift"
            return types.SimpleNamespace(returncode=self.reload_rc,
                                         stdout=b"", stderr=b"")

        def evidence():
            observed = dict(self.before)
            observed["effective_config_hash"] = self.images["rendered"]
            if self.drift_args:
                observed["runtime_args_hash"] = "changed"
            return observed

        context = {
            "need": require, "require_lifecycle_lock": lambda: self.actions.append("fd9"),
            "sha": sha, "Path": FakePath, "JOURNAL": self.journal,
            "PID": self.pid, "RENDERED": self.rendered,
            "sealed_common_template_probe": lambda: dict(self.template),
            "subprocess": types.SimpleNamespace(run=runner),
            "evidence": evidence,
            "print": lambda *args, **kwargs: self.output.append("".join(map(str, args)))
        }
        exec(compile(mod, str(SOURCE), "exec"), context)
        self.call = context["canonicalize_clean_stopped_fixture"]

    def test_stale_original_render_normalized_only_under_fd9(self):
        out = self.call(self.before)
        self.assertEqual(out["effective_config_hash"], "seal")
        self.assertEqual(self.actions, ["fd9", "ipfw", "reload", "ipfw"])
        self.assertEqual(self.output, [
            "S13_C4_REBOOT_CANONICAL_STOPPED_PREIMAGE=PASS_STALE_RENDERED_REPAIRED"])
        self.assertEqual(self.images["/conf/config.xml"], "config")
        self.assertEqual(self.images["journal"], "wal")

    def test_already_sealed_never_invokes_mutator(self):
        self.images["rendered"] = "seal"
        self.call(self.before)
        self.assertEqual(self.actions, ["fd9", "ipfw", "ipfw"])
        self.assertIn("PASS_ALREADY_ORIGINAL_SEALED_TEMPLATE", self.output[-1])

    def test_refuses_running_without_touching_runtime(self):
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_NOT_VERIFIED_STOPPED"):
            self.call({**self.before, "state": "RUNNING"})
        self.assertEqual(self.actions, [])

    def test_refuses_pid_before_any_mutation(self):
        self.pid.present = True
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_NOT_VERIFIED_STOPPED"):
            self.call(self.before)
        self.assertEqual(self.actions, [])

    def test_wrong_sealed_template_refuses_without_reload(self):
        self.template["fixture"]["WAN_IF"] = False
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_NOT_ORIGINAL_SEALED_TEMPLATE"):
            self.call(self.before)
        self.assertEqual(self.actions, ["fd9"])

    def test_template_reload_refusal_never_yields_snapshot(self):
        self.reload_rc = 69
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_ORIGINAL_TEMPLATE_RELOAD_REFUSED"):
            self.call(self.before)
        self.assertEqual(self.actions, ["fd9", "ipfw", "reload"])

    def test_mutated_saved_config_refused(self):
        self.drift_saved = True
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_MODIFIED_ORIGINAL_STATE"):
            self.call(self.before)

    def test_foreign_ipfw_drift_refused(self):
        self.drift_ipfw = True
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_MODIFIED_ORIGINAL_STATE"):
            self.call(self.before)

    def test_runtime_argv_drift_refused(self):
        self.drift_args = True
        with self.assertRaisesRegex(RuntimeError, "CANONICAL_SEED_MODIFIED_ORIGINAL_STATE"):
            self.call(self.before)

    def test_preboot_snapshot_is_after_qualification(self):
        capture = next(x for x in tree.body if isinstance(x, ast.FunctionDef)
                       and x.name == 'before_reboot')
        stage10 = next(x for x in tree.body if isinstance(x, ast.FunctionDef)
                       and x.name == 'capture_product_stage10')
        capture_source = ast.get_source_segment(raw, capture)
        stage10_source = ast.get_source_segment(raw, stage10)
        call = 'initial = capture_product_stage10(job, store, evidence())'
        self.assertIn(call, capture_source)
        self.assertLess(capture_source.index('need(not store.pending()'), capture_source.index(call))
        self.assertLess(capture_source.index(call), capture_source.index('pending = store.pending_context()'))
        self.assertNotIn('canonicalize_clean_stopped_fixture(', capture_source)
        self.assertNotIn('store.capture(', capture_source)
        self.assertIn('strategy_lab_capture_initial_service_state', stage10_source)
        self.assertNotIn('store.capture(', stage10_source)
        self.assertNotIn('"template", "reload"', stage10_source)


    def test_observer_diagnostic_redacts_error_values_and_paths(self):
        import subprocess
        helper = next(x for x in tree.body if isinstance(x, ast.FunctionDef)
                      and x.name == 'observer_refusal')
        scope = {'Path': Path, 'subprocess': subprocess, '__file__': str(SOURCE)}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), str(SOURCE), 'exec'), scope)
        exec(compile("def sha(path):\n    raise FileNotFoundError(2, 'secret-payload', '/private/secret-file')\n"
                     "def capture_product_stage10():\n    sha('/private/secret-file')\n",
                     str(SOURCE), 'exec'), scope)
        try:
            scope['capture_product_stage10']()
        except FileNotFoundError as error:
            diagnostic = scope['observer_refusal'](error)
            self.assertEqual(diagnostic,
                             'S13_C4_REBOOT_OBSERVER_DIAG=missing-file:2:capture_product_stage10:4,sha:2')
        else:
            self.fail('missing observer failure')
        for error, kind in ((KeyError('secret'), 'key-error'),
                            (ValueError('secret'), 'value-error'),
                            (PermissionError(13, 'secret'), 'permission'),
                            (subprocess.TimeoutExpired('secret', 1), 'timeout')):
            with self.subTest(kind=kind):
                diagnostic = scope['observer_refusal'](error)
                self.assertTrue(diagnostic.startswith('S13_C4_REBOOT_OBSERVER_DIAG=' + kind + ':'))
                self.assertNotIn('secret', diagnostic)


if __name__ == "__main__":
    unittest.main(verbosity=2)
