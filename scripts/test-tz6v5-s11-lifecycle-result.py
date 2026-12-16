#!/usr/bin/env python3
"""S11-C real read-only Status/Reload output contract and strict failures.

Does not attest mutating Start/Stop/Restart or create a new physical owner.
Only S04/S05 already-qualified projections are materialized here.
"""
from __future__ import annotations

import json
from itertools import product
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
from component_inventory import classify, COMPONENT_ENUMS
from status_projection import project, unavailable
import lifecycle_result as result
import status_readonly as status_cli
import reload_check_readonly as reload_cli


class ReadonlyLifecycleResult(unittest.TestCase):
    @staticmethod
    def facts(runtime: str, **overrides: str) -> dict:
        base = {"plugin": "installed", "engine": "valid", "config": "initialized",
                "manifest": "valid", "runtime": runtime}
        base.update(overrides)
        return classify(base)

    def status(self, fact: dict, failure=None):
        with patch.object(status_cli, "collect", return_value=fact), \
                patch.object(status_cli, "read_qualified_failure", return_value=failure), \
                patch("builtins.print") as captured:
            rc = status_cli.main(["status_readonly.py"])
        return rc, json.loads(captured.call_args.args[0])

    def reload(self, fact: dict, json_mode=True):
        with patch.object(reload_cli, "collect", return_value=fact), \
                patch.object(reload_cli, "observe_native_stopped", return_value=None), \
                patch("builtins.print") as captured:
            rc = reload_cli.main(["reload_check_readonly.py"] +
                                 (["--json"] if json_mode else []))
        return rc, captured.call_args.args[0]

    def assert_receipt(self, row: dict, action: str, rc: int, state: str,
                       code: str, stage: str, verification: str):
        self.assertEqual(set(row), result.FIELDS)
        self.assertEqual(row, {
            "schema": 1, "action": action, "operation_id": None,
            "code": code, "stage": stage, "exit_status": rc,
            "runtime_before": state, "runtime_after": state,
            "active_generation": None, "verification": verification,
            "stderr_excerpt": None, "log_ref": None,
        })

    def test_status_uses_only_single_original_s04_observation(self):
        for state, rc in (("RUNNING", 0), ("STOPPED", 1),
                          ("INCOMPLETE", 2), ("FOREIGN_OR_UNVERIFIED", 2),
                          ("UNKNOWN", 2)):
            with self.subTest(state=state):
                original = self.facts(state)
                code = original["classification"]
                returned, report = self.status(original)
                self.assertEqual(returned, rc)
                self.assertEqual(report["status_exit_code"], rc)
                self.assertEqual(report["code"], code)
                self.assertEqual(report["authorization"], "NONE")
                self.assertFalse(report["physical_transition_allowed"])
                self.assert_receipt(
                    report["lifecycle_result"], "status", rc, state,
                    code, "observe", "verified" if rc in (0, 1) else "uncertain")

    def test_all_original_component_combinations_keep_exact_status_and_reload_codes(self):
        # A complete finite cross-product of the existing S04 enum domain,
        # rather than a hand-picked subset that could mask a genuine state.
        fields = ("plugin", "engine", "config", "manifest", "runtime")
        choices = [sorted(COMPONENT_ENUMS[key]) for key in fields]
        count = 0
        for combination in product(*choices):
            fact = classify(dict(zip(fields, combination)))
            report = project(fact, "2026-11-28T14:00:00Z")
            state = fact["components"]["runtime"]
            status = result.project_status(report)
            self.assertEqual(status["code"], fact["classification"])
            self.assertEqual(status["exit_status"], report["status_exit_code"])
            self.assertEqual(status["runtime_after"], state)
            preflight = reload_cli.project_preflight(fact)
            reload = result.project_reload_check(preflight)
            self.assertEqual(reload["code"], preflight["code"])
            self.assertEqual(reload["runtime_before"], state)
            self.assertEqual(reload["verification"], "refused")
            count += 1
        self.assertEqual(count, 1200)

    def test_status_observes_missing_engine_without_claiming_new_operation(self):
        fact = self.facts("STOPPED", engine="absent", manifest="missing")
        rc, row = self.status(fact)
        self.assert_receipt(row["lifecycle_result"], "status", rc,
                            "STOPPED", "ENGINE_NOT_INSTALLED", "observe", "verified")
        self.assertEqual(row["code"], "ENGINE_NOT_INSTALLED")

    def test_original_historical_failure_is_not_relabelled_as_status_action(self):
        event = {
            "source": "original-shared-apply-journal", "action": "apply",
            "stage": "apply", "code": "APPLY_REQUIRES_REVIEW",
            "message": "Original Apply requires operator review",
            "operation_id": "a" * 32, "timestamp": None, "generation": None,
            "exit_status": None, "runtime_before": None,
            "runtime_after": "INCOMPLETE", "verification": "uncertain",
            "stderr_excerpt": None, "log_ref": None,
        }
        rc, row = self.status(self.facts("INCOMPLETE"), failure=event)
        self.assertEqual(row["last_error"], event)
        self.assertEqual(row["stage"], "apply")
        self.assertEqual(row["operation_id"], "a" * 32)
        self.assert_receipt(row["lifecycle_result"], "status", rc,
                            "INCOMPLETE", "RUNTIME_INCOMPLETE", "observe", "uncertain")

    def test_status_exception_without_text_leak_and_no_false_owner(self):
        with patch.object(status_cli, "collect",
                          side_effect=RuntimeError("secret.example /conf/config.xml")), \
                patch("builtins.print") as captured:
            rc = status_cli.main(["status_readonly.py"])
        raw = captured.call_args.args[0]
        row = json.loads(raw)
        self.assertEqual(rc, 2)
        self.assert_receipt(row["lifecycle_result"], "status", 2,
                            "UNKNOWN", "STATUS_UNAVAILABLE", "observe", "uncertain")
        self.assertNotIn("secret.example", raw)
        self.assertNotIn("/conf/", raw)

    def test_reload_readonly_has_no_delivery_or_success_receipt(self):
        for state, rc, code in (("STOPPED", 1, "NOT_RUNNING"),
                                ("RUNNING", 2, "RELOAD_CHECK_UNAVAILABLE"),
                                ("UNKNOWN", 2, "RELOAD_CHECK_UNAVAILABLE"),
                                ("INCOMPLETE", 2, "RELOAD_CHECK_UNAVAILABLE"),
                                ("FOREIGN_OR_UNVERIFIED", 2,
                                 "RELOAD_CHECK_UNAVAILABLE")):
            with self.subTest(state=state):
                original = self.facts(state)
                actual_rc, raw = self.reload(original)
                self.assertEqual(actual_rc, rc)
                row = json.loads(raw)
                self.assertEqual(row["code"], code)
                self.assertEqual(row["decision"],
                                 "NOT_RUNNING" if state == "STOPPED" else "REFUSE")
                self.assertFalse(row["semantic_diff_verified"])
                self.assertFalse(row["physical_transition_allowed"])
                self.assert_receipt(row["lifecycle_result"], "reload", rc,
                                    state, code, "preflight", "refused")
                for forbidden in ("RELOAD_REQUESTED", "RELOAD_SAFE", "RELOAD_APPLIED"):
                    self.assertNotIn(forbidden, raw)

    def test_candidate_check_result_is_never_a_physical_transition_receipt(self):
        for code, reason, rc in (("RELOAD_SAFE", "candidate-reload-eligible", 0),
                                 ("RESTART_REQUIRED", "candidate-restart-required", 2)):
            report = {"schema": 1, "action": "reload-check", "code": code, "decision": code,
                      "reason": reason, "runtime_state": "RUNNING", "runtime_verification": "verified",
                      "verification": "verified", "semantic_diff_verified": True,
                      "active_generation": "a" * 32, "authorization": "NONE",
                      "physical_transition_allowed": False}
            receipt = result.project_reload_check(report)
            self.assertEqual((receipt["exit_status"], receipt["code"], receipt["stage"],
                              receipt["operation_id"], receipt["active_generation"]),
                             (rc, code, "preflight", None, "a" * 32))
            self.assertEqual(receipt["runtime_before"], "RUNNING")
            self.assertEqual(receipt["runtime_after"], "RUNNING")
            for edits in ({"physical_transition_allowed": True}, {"authorization": "FD9"},
                          {"semantic_diff_verified": False}, {"active_generation": "other"},
                          {"runtime_verification": "uncertain"}, {"runtime_state": "STOPPED"},
                          {"reason": "unknown"}, {"decision": "REFUSE"},
                          {"verification": "requested"}):
                with self.subTest(code=code, edits=edits), self.assertRaises(result.LifecycleResultRefused):
                    result.project_reload_check({**report, **edits})

    def test_reload_unsupported_or_unavailable_remains_unknown(self):
        with patch.object(reload_cli, "collect",
                          side_effect=OSError("private.example --filter-tcp=443")), \
                patch("builtins.print") as captured:
            rc = reload_cli.main(["reload_check_readonly.py", "--json"])
        raw = captured.call_args.args[0]
        row = json.loads(raw)
        self.assertEqual(rc, 2)
        self.assert_receipt(row["lifecycle_result"], "reload", 2,
                            "UNKNOWN", "RELOAD_CHECK_UNAVAILABLE", "preflight", "refused")
        self.assertNotIn("private.example", raw)
        self.assertNotIn("--filter", raw)
        plain_rc, plain = self.reload(self.facts("STOPPED"), json_mode=False)
        self.assertEqual((plain_rc, plain), (1, "reload-check=NOT_RUNNING"))
        self.assertNotIn("lifecycle_result", plain)

    def test_forgeries_and_mutating_actions_never_become_verified(self):
        row = project(self.facts("STOPPED"), "2026-11-28T14:00:00Z")
        for forged in (
            {**row, "authorization": "START"},
            {**row, "code": "ENGINE_EXIT_EARLY"},
            {**row, "code": "RUNNING_REQUIRES_ORIGINAL_OWNER_ATTESTATION"},
            {**row, "status_exit_code": 0},
            {**row, "verification": "requested"},
            {**row, "runtime_state": "RUNNING"},
            {**row, "code": ["RUNTIME_UNVERIFIED"]},
        ):
            with self.subTest(forged=list(forged.keys())):
                with self.assertRaises(result.LifecycleResultRefused):
                    result.project_status(forged)
        baseline = reload_cli.project_preflight(self.facts("STOPPED"))
        for edited in (
            {**baseline, "physical_transition_allowed": True},
            {**baseline, "code": "RELOAD_REQUESTED"},
            {**baseline, "decision": "REFUSE"},
            {**baseline, "verification": "requested"},
            {**baseline, "runtime_state": "RUNNING"},
            {**baseline, "code": ["NOT_RUNNING"]},
        ):
            with self.assertRaises(result.LifecycleResultRefused):
                result.project_reload_check(edited)
        # Only an exact pre-signal refusal may carry a qualified S11 stage.
        for code, stage, generation in (
                ("RELOAD_REFUSED", "private /conf/config.xml", None),
                ("RELOAD_REFUSED", ["config"], None),
                ("RELOAD_REQUESTED", "config", "a" * 32),
                ("RELOAD_UNCERTAIN", "engine", None)):
            with self.assertRaises(result.LifecycleResultRefused):
                result.project_reload_request(code, generation=generation,
                                              refusal_stage=stage)
        for action in ("start", "stop", "restart"):
            with self.assertRaises(result.LifecycleResultRefused):
                result._readonly_result(action, "RUNNING", "terminal", 0,
                                        "RUNNING", "verified")

    def test_public_option_errors_precede_backend_import(self):
        service = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "must-not-create-fd9"
            env = {**os.environ, "BACKEND_DIR": str(Path(tmp) / "missing"),
                   "LIFECYCLE_LOCK_FILE": str(lock)}
            for args, rc, error in (
                (["reload", "--force"], 64, "INVALID_ARGUMENT"),
                (["reload", "--json", "--check"], 64, "INVALID_ARGUMENT"),
                (["reload", "--check", "--json", "extra"], 64, "INVALID_ARGUMENT"),
                (["status", "--force"], 64, "INVALID_ARGUMENT"),
                (["status", "--json", "--help"], 64, "INVALID_ARGUMENT"),
                (["start", "--force", "--help"], 64, "INVALID_ARGUMENT"),
            ):
                with self.subTest(args=args):
                    proc = subprocess.run(["/bin/sh", str(service), *args],
                                          env=env, capture_output=True, text=True,
                                          timeout=8)
                    self.assertEqual(proc.returncode, rc, proc.stderr)
                    self.assertIn("ERROR: " + error, proc.stderr)
                    self.assertNotIn("backend module", proc.stderr)
                    self.assertFalse(lock.exists())

    def test_json_shell_entrypoints_do_not_create_fd9_and_preserve_rc(self):
        service = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "original-fd9-must-not-be-created"
            env = {**os.environ, "SCRIPT_DIR": str(service.parent),
                   "BACKEND_DIR": str(BACKEND),
                   "PYTHON_RUNTIME": sys.executable,
                   "PYTHONDONTWRITEBYTECODE": "1",
                   "LIFECYCLE_LOCK_FILE": str(lock)}
            for args, action in ((["status", "--json"], "status"),
                                 (["reload", "--check", "--json"], "reload")):
                with self.subTest(args=args):
                    proc = subprocess.run(["/bin/sh", str(service), *args],
                                          env=env, capture_output=True, text=True,
                                          timeout=18)
                    self.assertIn(proc.returncode, (0, 1, 2), proc.stderr)
                    data = json.loads(proc.stdout)
                    receipt = data["lifecycle_result"]
                    self.assertEqual(receipt["action"], action)
                    self.assertEqual(receipt["exit_status"], proc.returncode)
                    self.assertIsNone(receipt["active_generation"])
                    self.assertIsNone(receipt["operation_id"])
                    self.assertFalse(lock.exists())

    def test_php_fd9_before_after_state_receipt_matches_canonical_field_set(self):
        # PHP accepts the independent original-FD9 before-state marker and
        # after-state terminal marker, but never invents a PID/generation.
        controller = (ROOT / "src/opnsense/mvc/app/controllers/OPNsense/Zapret"
                      "/Api/ServiceController.php").read_text()
        begin = controller.index("$terminalResult = [")
        end = controller.index("\n        ];", begin)
        body = controller[begin:end]
        keys = set(re.findall(r"^\s*'([a-z_]+)'\s*=>", body, re.MULTILINE))
        self.assertEqual(keys, result.FIELDS)
        for required in ("'stage' => $beforeStage",
                         "'runtime_before' => $beforeState",
                         "'operation_id' => null",
                         "'active_generation' => null",
                         "'stderr_excerpt' => null",
                         "'log_ref' => null"):
            self.assertIn(required, body)
        self.assertNotIn("Config::save", body)
        self.assertIn("$beforeState = $beforeMatch[1]", controller)
        self.assertIn("$beforeState === 'UNKNOWN'", controller)
        self.assertIn("'before-after-state'", controller)
        self.assertIn("substr_count($raw, 'zapret-api-lifecycle-before-v1:') === 1", controller)

    def test_no_second_owner_or_persistent_writer(self):
        source = (BACKEND / "lifecycle_result.py").read_text()
        for forbidden in ("subprocess", "fcntl", "flock(", "lockf ",
                          "O_CREAT", "os.kill(", "os.open(", "os.rename(",
                          ".write_bytes(", ".write_text(", "Config::save"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
