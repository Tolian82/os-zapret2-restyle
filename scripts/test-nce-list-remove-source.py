#!/usr/bin/env python3
"""Portable fixture checks; the real native worker remains a separate gate."""
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

SOURCE = Path(__file__).with_name("stage2-opnsense-schema3-native-lifecycle.py")
TREE = ast.parse(SOURCE.read_text())
TRIAL = next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
             and n.name == "native_list_remove_trial")


class RemoveFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.root, self.state = home / "runtime", home / "state"
        self.active, self.config, self.wal = self.root / "runtime-v2", home / "config", home / "wal"
        self.active.mkdir(parents=True)
        (self.root / "lua").mkdir()
        self.state.mkdir()
        self.resource = "lua/stage5_disposable_remove_acceptance.lua"
        self.path = self.root / self.resource
        self.fixture = SimpleNamespace(ROOT=self.root, STATE=self.state, RESOURCE=self.resource,
                                       FIXTURE=b"-- test-only unused resource\n")
        self.upstream = {"lua/native.lua": "a" * 64}
        self.source = home / "source"
        here = self.source / "scripts"
        here.mkdir(parents=True)
        source = self.source / "src/opnsense/scripts/OPNsense/Zapret"
        source.mkdir(parents=True)
        service = home / "installed/service"
        service.parent.mkdir()
        for name in ("extra_resources_launcher.sh", "extra_resources_operation.py",
                     "extra_resources_transaction.py", "extra_resources_reconcile.py"):
            (service.parent / name).write_bytes(b"fixture")
            (source / name).write_bytes(b"fixture")
        self.prior = {"phase": "committed", "detail": {"id": "1" * 32, "page": "strategies",
                      "candidate": "a" * 64}, "manifest": {"schema": 1, "generation": "1" * 32}}
        self.next = {"phase": "committed", "detail": {"id": "2" * 32, "page": "strategies",
                     "base": "a" * 64, "candidate": "a" * 64, "changed_fields": []},
                     "manifest": {"schema": 1, "generation": "2" * 32},
                     "previous": self.prior["detail"], "previous_manifest": self.prior["manifest"]}
        self.wal.write_text(json.dumps(self.prior))
        self.pid = 12
        self.rules = (["19000 owned"], ["65535 foreign"])
        self.calls = []
        self.mode = "list"
        self.fault = None
        self.failure_report = None
        self.config.write_text("<root><OPNsense><Zapret><general><enabled>1</enabled></general>"
                               "<hostlist><mode>list</mode></hostlist></Zapret></OPNsense></root>")
        reconcile = SimpleNamespace(__file__=str(service.with_name("extra_resources_reconcile.py")),
                                    make_remove_plan=self.plan, installed_resources=self.resources)
        seal = SimpleNamespace(WORK=home / "work", verify_seal=lambda *a, **k: {"sha256":{"release":"seal"}},
                               _release_hash=lambda *a: "seal")
        self.enterContext(patch.dict(sys.modules, {"extra_resources_reconcile": reconcile, "shared_apply_seal": seal}))
        self.enterContext(patch.object(sys, "path", list(sys.path)))
        env = dict(os=os, sys=sys, json=json, re=re, ET=ET, Path=Path, HERE=here, SERVICE=service,
                   ACTIVE=self.active, CONFIG=self.config, JOURNAL=self.wal, module=lambda name: self.fixture,
                   require=self.require, committed_id=lambda: json.loads(self.wal.read_text())["detail"]["id"],
                   config_identity=lambda st: (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns),
                   check_process=lambda enabled: self.pid if enabled else None,
                   stopped_list_kernel_census=lambda: self.rules, command=self.command,
                   Refused=RuntimeError, _running_status_failure_diagnostic=lambda reply: {"state":"incomplete"})
        exec(compile(ast.Module(body=[TRIAL], type_ignores=[]), str(SOURCE), "exec"), env)
        self.trial = env["native_list_remove_trial"]

    @staticmethod
    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    def resources(self, root):
        return {**self.upstream, **({self.resource: "b" * 64} if self.path.exists() else {})}

    def plan(self, *args):
        names = [{"path":self.resource}] if self.path.exists() else []
        n = len(names)
        return {"remove":names, "counts":{"lua":n,"bin":0,"total":n}, "upstream":self.upstream,
                "witness":{"inventory_sha256":str(n) * 64}}

    def command(self, *argv, timeout):
        action = argv[1]
        self.calls.append(action)
        if action == "status":
            return SimpleNamespace(returncode=2, stdout="zapret is in an incomplete runtime state\n")
        if action == "plan":
            plan = self.plan()
            report = {"status":"dry_run_only", "ready":False, **plan["counts"], **plan["witness"]}
            if self.fault == "plan" and self.path.exists():
                report["inventory_sha256"] = "e" * 64
            return SimpleNamespace(returncode=0, stdout="extra-resources-remove-plan=" + json.dumps(report) + "\n")
        self.assertEqual(argv[1:], ("remove-test", "1" * 64))
        self.assertEqual(self.path.read_bytes(), self.fixture.FIXTURE)
        if self.fault in ("refused", "private"):
            message = ("EXTRA_RESOURCES_FAILED: REMOVE_FAILED_RESTORED: native common Remove trial not attested: "
                       "ORIGINAL_SOURCE_GATE_REFUSAL=S13_STOPPED_ACTIVATING_SX21\n")
            if self.fault == "private":
                message = "private /conf/config.xml value\n"
            return SimpleNamespace(returncode=1, stdout="", stderr=message)
        self.path.unlink()
        self.wal.write_text(json.dumps(self.next))
        if self.fault != "pid":
            self.pid += 1
        if self.fault == "config":
            self.config.write_bytes(self.config.read_bytes())
        if self.fault == "ipfw":
            self.rules = (["19000 changed"], self.rules[1])
        return SimpleNamespace(returncode=0, stdout=json.dumps({"status":"REMOVED", "lua":1,
                               "bin":0, "removed":1, "restarted":True}))

    def invoke(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.trial(self.mode, self.prior)

    def test_exact_native_transport_sequence(self):
        self.assertEqual(self.invoke(), self.next)
        self.assertEqual(self.calls, ["plan", "plan", "remove-test", "plan"])
        self.assertFalse(self.path.exists())

    def test_stale_plan_refused_before_remove(self):
        self.fault = "plan"
        with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_PLAN_RECEIPT"):
            self.invoke()
        self.assertEqual(self.calls, ["plan", "plan"])
        self.assertEqual(json.loads(self.wal.read_text()), self.prior)

    def test_foreign_resource_refused_before_plan(self):
        self.path.write_bytes(b"foreign")
        with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_RESOURCE_SCOPE"):
            self.invoke()
        self.assertEqual(self.path.read_bytes(), b"foreign")
        self.assertFalse(self.calls)

    def test_failed_worker_not_replayed(self):
        self.fault = "refused"
        with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_TRIAL_REFUSED"):
            self.invoke()
        self.assertEqual(self.calls.count("remove-test"), 1)
        self.assertEqual(self.calls[-1], "status")

    def test_failure_diagnostic_does_not_replay_or_leak(self):
        for fault, expected in (("refused", "S13_STOPPED_ACTIVATING_SX21"),
                                ("private", "UNCLASSIFIED")):
            with self.subTest(fault=fault):
                if self.path.exists():
                    self.path.unlink()
                self.fault = fault
                out = io.StringIO()
                with contextlib.redirect_stdout(out), self.assertRaisesRegex(
                        RuntimeError, "S13_REMOVE_NATIVE_TRIAL_REFUSED"):
                    self.trial(self.mode, self.prior)
                line = next(x for x in out.getvalue().splitlines()
                            if x.startswith("S13_NATIVE_REMOVE_FAILURE="))
                report = json.loads(line.split("=", 1)[1])
                self.assertEqual(report, {"worker_rc":1, "checkpoint":expected,
                                          "status":{"state":"incomplete"}})
                self.assertNotIn("/conf", out.getvalue())

    def test_same_process_not_success(self):
        self.fault = "pid"
        with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_NEW_OWNER_SCOPE"):
            self.invoke()

    def test_config_inode_metadata_drift_refused(self):
        self.fault = "config"
        with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_FINAL_STATE"):
            self.invoke()

    def test_ipfw_drift_refused(self):
        self.fault = "ipfw"
        with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_FINAL_STATE"):
            self.invoke()


class RemoveRoute(unittest.TestCase):
    def run_route(self, *, drift=False):
        matrix = next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
                      and n.name == "stopped_list_matrix")
        branch = next(n for n in matrix.body if isinstance(n, ast.If)
                      and ast.unparse(n.test) == "remove_trial")
        function = ast.parse("def route(head): pass").body[0]
        function.body = branch.body
        trace = []
        with tempfile.TemporaryDirectory() as tmp:
            config, wal = Path(tmp) / "config", Path(tmp) / "wal"
            config.write_bytes(b"saved")
            wal.write_bytes(b"committed")
            def apply(label, fields, enabled, mode, **kw):
                trace.append((label, enabled, mode, kw))
            def trial(mode, prior):
                trace.append(("trial", mode))
                return {"detail":{"id": ("a" if mode == "all" else "b") * 32}}
            def stop(action):
                trace.append((action,))
                if drift:
                    wal.write_bytes(b"changed")
            env = dict(apply=apply, previous={}, native_list_remove_trial=trial,
                       CONFIG=config, JOURNAL=wal, config_identity=lambda st: st.st_mtime_ns,
                       service_action=stop, check_process=lambda enabled: None,
                       require=RemoveFixture.require, kernel=lambda enabled: trace.append(("kernel", enabled)),
                       reusable_config_projection=lambda: b"foreign", foreign_config=b"foreign")
            # The original matrix establishes previous before this branch;
            # the fixture has no native owner and substitutes an inert value.
            function.body.insert(0, ast.parse("previous = {}").body[0])
            exec(compile(ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
                         str(SOURCE), "exec"), env)
            with contextlib.redirect_stdout(io.StringIO()):
                if drift:
                    with self.assertRaisesRegex(RuntimeError, "S13_REMOVE_NATIVE_FINAL_STOP_DRIFT"):
                        env["route"]("c" * 40)
                    self.assertNotIn(("trial", "all"), trace)
                    return
                result = env["route"]("c" * 40)
        self.assertEqual(result["status"], "PASS_S13_NATIVE_ALL_LIST_REMOVE")
        self.assertEqual([x for x in trace if x[0] == "trial"], [("trial", "list"), ("trial", "all")])
        self.assertEqual([x[0] for x in trace if len(x) == 4], ["FIRST_OFF", "REMOVE_LIST", "REMOVE_ALL"])
        self.assertEqual(trace[-2:], [("stop",), ("kernel", False)])
        self.assertFalse(result["fault_recovery_tested"])
        self.assertFalse(result["authenticated_http_tested"])

    def test_exact_focused_route(self):
        self.run_route()

    def test_stop_drift_blocks_next_trial(self):
        self.run_route(drift=True)


if __name__ == "__main__":
    unittest.main()
