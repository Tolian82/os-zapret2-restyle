#!/usr/bin/env python3
"""Portable route-only checks: native oracles and actuators are mocked, never run."""
import ast
import contextlib
import copy
import io
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET

SOURCE = Path(__file__).with_name("stage2-opnsense-schema3-native-lifecycle.py")
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
STUBS = '''
def kernel(enabled):
    fixture.trace.append(("kernel", enabled))

def apply(label, fields, enabled, mode, *, stop_after=True, wan="lo0", device=None):
    nonlocal previous
    fixture.trace.append(("apply", label, enabled, mode, stop_after))
    assert wan == "lo0" and device is None
    previous = fixture.record()
    results.append({"case": label, "generation": previous["detail"]["id"]})

def stopped_early_exit_then_retry(*args, **kwargs):
    raise AssertionError("disposable early exit called")

def file_image(*args, **kwargs):
    raise AssertionError("mocked native readback called")

def running_image():
    fixture.images += 1
    return {"release": "fixture", "config": [b"fixture"],
            "pid": 2 if fixture.no_change_drift and fixture.images == 2 else 1}

def public_apply(fields):
    fixture.trace.append(("public", fields))
    return fields

def exact_apply_receipt(reply, choice, ident):
    assert choice == "NO_CHANGE" and ident == previous["detail"]["id"]
    fixture.trace.append(("receipt", choice))

def verify_running_successor(prior, before, reply, choice, mode, *, unchanged=False, wan="lo0"):
    assert wan == "lo0"
    fixture.trace.append(("successor", choice, mode, unchanged))
    return fixture.record(), None if choice == "STOP" else 42

def verify_single_managed_change(prior, name, field, value, choice):
    fixture.trace.append(("managed", choice))
    record = fixture.record()
    results.append({"case": "WRONG" if fixture.case_drift else "RUNNING_" + choice,
                    "generation": record["detail"]["id"]})
    return record
'''


def build_route(environment):
    node = copy.deepcopy(next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
                              and n.name == "stopped_list_matrix"))
    # Strip only the exact installed-backend import preamble; all other route
    # statements remain original. No installed module is imported on this host.
    expected = ["backend = SERVICE.parent / 'backend'", "sys.path.insert(0, str(backend))",
                "from shared_apply_seal import verify_seal, _release_hash, WORK",
                "from voice_live_inspect import _ipfw_kernel_confirmed_absent"]
    assert [ast.unparse(n) for n in node.body[1:5]] == expected
    stubs = {n.name: n for n in ast.parse(STUBS).body}
    body, replaced = [node.body[0]], set()
    for stmt in node.body[5:]:
        if isinstance(stmt, ast.FunctionDef) and stmt.name in stubs:
            replaced.add(stmt.name)
            body.append(stubs[stmt.name])
        else:
            body.append(stmt)
        if isinstance(stmt, ast.If) and ast.unparse(stmt.test) == "reusable" and any(
                isinstance(n, ast.Return) and "PASS_NCE_LIST_ORDINARY_LIFECYCLE" in ast.unparse(n)
                for n in ast.walk(stmt)):
            break
    else:
        raise AssertionError("reusable terminal branch missing")
    assert replaced == set(stubs)
    body.append(ast.parse('raise AssertionError("fell through to disposable section")').body[0])
    node.body = body
    module = ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[]))
    exec(compile(module, str(SOURCE), "exec"), environment)
    return environment[node.name]


class Route(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.config = root / "config.xml"
        self.active = root / "active"
        self.work = root / "work"
        self.work.mkdir()
        (self.active / "managed").mkdir(parents=True)
        self.cases = (("hostlist-youtube.txt", "youtubedomains", "example.com", "example.org", "RELOAD"),
                      ("hostlist-user.txt", "userdomains", "example.net", "example.com", "SAVE_ONLY"))
        for name, _, before, _, _ in self.cases:
            (self.active / "managed" / name).write_text(before + "\n")
        (self.active / "dvtws.args").write_text("--hostlist=" + str(self.active / "managed" / self.cases[0][0]))
        self.set_scheduler("off")
        self.trace, self.generations, self.images, self.projections = [], 0, 0, 0
        self.no_change_drift = self.case_drift = self.foreign_drift = self.process_leak = False
        self.census = ([], ["65535 allow ip from any to any"])
        env = dict(fixture=self, require=self.require, Path=Path, ET=ET, re=re, json=json,
                   CONFIG=self.config, ACTIVE=self.active, WORK=self.work,
                   SERVICE=root / "service", JOURNAL=root / "wal", PID=root / "pid",
                   MANAGED_LIST_CASES=self.cases, managed_list_seed=lambda: {"fixture": "seed"},
                   owner_service_environment=lambda: {}, subprocess=SimpleNamespace(run=self.restart),
                   reusable_config_projection=self.projection,
                   stopped_list_kernel_census=lambda: self.census,
                   _ipfw_kernel_confirmed_absent=lambda: False,
                   prepare_private_wan_assignment=self.forbidden, verify_seal=self.forbidden,
                   check_process=lambda enabled: 99 if self.process_leak else None)
        self.route = build_route(env)

    def set_scheduler(self, value):
        self.config.write_text("<root><OPNsense><Zapret><general><autorestart>" + value +
                               "</autorestart></general></Zapret></OPNsense></root>")

    def record(self):
        self.generations += 1
        return {"detail": {"id": f"{self.generations:032x}"}}

    def projection(self):
        self.projections += 1
        return b"drift" if self.foreign_drift and self.projections > 1 else b"foreign"

    def restart(self, argv, **kwargs):
        self.assertEqual(argv[-1:], ["restart"])
        self.trace.append(("restart",))
        return {"fixture": "restart"}

    @staticmethod
    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected disposable or native operation")

    @staticmethod
    def require(ok, message):
        if not ok:
            raise RuntimeError(message)

    def run_route(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.route("a" * 40, "", reusable=True, **kwargs)

    def test_exact_ordinary_sequence(self):
        result = self.run_route()
        self.assertEqual(result["status"], "PASS_NCE_LIST_ORDINARY_LIFECYCLE")
        self.assertEqual(result["generation"], f"{12:032x}")
        self.assertEqual([x[1] for x in self.trace if x[0] == "apply"],
                         ["FIRST_OFF", "OFF_OFF", "OFF_ON", "ON_ON", "ON_OFF", "ORDINARY_RUNNING_START"])
        self.assertEqual([x[1:] for x in self.trace if x[0] == "successor"],
                         [("RESTART", "all", True), ("RESTART", "list", False),
                          ("RESTART", "list", False), ("STOP", "list", False)])
        self.assertEqual([x[1] for x in self.trace if x[0] == "managed"], ["RELOAD", "SAVE_ONLY"])
        self.assertEqual(self.trace[-1], ("kernel", False))
        self.assertFalse(result["assigned_opt_fixture"])
        self.assertFalse(result["disposable_fault_injection"])

    def test_conflicting_first_on(self):
        with self.assertRaisesRegex(RuntimeError, "NCE_LIST_MODE_CONFLICT"):
            self.run_route(first_on=True)
        self.assertFalse(self.trace)

    def test_scheduler_enabled(self):
        self.set_scheduler("daily")
        with self.assertRaisesRegex(RuntimeError, "NCE_LIST_SCHEDULER_NOT_OFF"):
            self.run_route()
        self.assertFalse(self.trace)

    def test_owned_rule_at_entry(self):
        self.census = (["19000 count ip from any to any"], self.census[1])
        with self.assertRaisesRegex(RuntimeError, "S13_STOPPED_LIST_UNEXPECTED_INITIAL_OWNED_RULE"):
            self.run_route()
        self.assertFalse(self.trace)

    def test_unavailable_census(self):
        self.census = None
        with self.assertRaisesRegex(RuntimeError, "S13_STOPPED_LIST_FOREIGN_RULES_UNREADABLE"):
            self.run_route()
        self.assertFalse(self.trace)

    def test_no_change_drift(self):
        self.no_change_drift = True
        with self.assertRaisesRegex(RuntimeError, "S13_RUNNING_LIST_NO_CHANGE_MUTATED"):
            self.run_route()
        self.assertNotIn(("restart",), self.trace)

    def test_managed_seed_mismatch(self):
        (self.active / "managed" / self.cases[0][0]).write_text("wrong\n")
        with self.assertRaisesRegex(RuntimeError, "S13_RUNNING_LIST_MANAGED_FIXTURE_NOT_QUALIFIED"):
            self.run_route()

    def test_foreign_config_drift(self):
        self.foreign_drift = True
        with self.assertRaisesRegex(RuntimeError, "NCE_LIST_FINAL_CONFIG_OR_PROCESS_DRIFT"):
            self.run_route()

    def test_process_leak(self):
        self.process_leak = True
        with self.assertRaisesRegex(RuntimeError, "NCE_LIST_FINAL_CONFIG_OR_PROCESS_DRIFT"):
            self.run_route()

    def test_case_drift(self):
        self.case_drift = True
        with self.assertRaisesRegex(RuntimeError, "NCE_LIST_CASE_SCOPE_CHANGED"):
            self.run_route()


if __name__ == "__main__":
    unittest.main()
