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


class StaticWanCheck(unittest.TestCase):
    def test_focused_wan_uses_one_original_apply_and_final_stop(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("s14_wan_route", SOURCE)
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        generation = "a" * 32
        with tempfile.TemporaryDirectory() as tmp:
            config, wal = Path(tmp) / "config.xml", Path(tmp) / "operation.json"
            config.write_text("fixture")
            wal.write_text("committed")
            for drift in (False, True):
                trace = []
                config.write_text("fixture")
                def apply(label, fields, enabled, mode, **kwargs):
                    trace.append("apply")
                    self.assertEqual(label, "STATIC_IPV6_WAN_FIRST_ON")
                    self.assertTrue(enabled)
                    self.assertEqual(mode, "list")
                    self.assertEqual(fields["general"], {"waninterface": "opt1", "enabled": "1"})
                    self.assertEqual(kwargs, {"stop_after": False, "wan": "opt1", "device": "lo1"})
                def verify(ident, logical, device, observe):
                    trace.append("check")
                    self.assertEqual((ident, logical, device), (generation, "opt1", "lo1"))
                    self.assertTrue(callable(observe))
                def stop(verb):
                    self.assertEqual(verb, "stop")
                    trace.append("stop")
                    if drift:
                        config.write_text("changed")
                with patch.object(native, "native_root"), patch.object(native.os.path, "lexists", return_value=False), \
                        patch.object(native, "CONFIG", config), patch.object(native, "JOURNAL", wal), \
                        patch.object(native, "reusable_config_projection", return_value=b"foreign"), \
                        patch.object(native, "committed_id", return_value=generation), \
                        patch.object(native, "verify_static_ipv6_reload", side_effect=verify), \
                        patch.object(native, "service_action", side_effect=stop), \
                        patch.object(native, "check_process", side_effect=lambda enabled: trace.append(("process", enabled))), \
                        contextlib.redirect_stdout(io.StringIO()):
                    if drift:
                        with self.assertRaisesRegex(native.Refused, "FINAL_STOP_DRIFT"):
                            native.focused_static_ipv6_wan("b" * 40, "opt1", "lo1", apply,
                                                           lambda enabled: trace.append(("kernel", enabled)))
                    else:
                        result = native.focused_static_ipv6_wan("b" * 40, "opt1", "lo1", apply,
                                                               lambda enabled: trace.append(("kernel", enabled)))
                        self.assertEqual(result["status"], "PASS_S14_STATIC_IPV6_WAN_RELOAD_CHECK")
                        self.assertTrue(result["terminal_stopped"])
                self.assertEqual(trace, ["apply", "check", "stop", ("process", False), ("kernel", False)])
        with self.assertRaisesRegex(native.Refused, "MODE_CONFLICT"):
            native.execute(wan_only=True, reusable_list=True)

    def test_disposable_static_ipv6_check_requires_exact_receipt_and_no_write(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("s14_wan_fixture", SOURCE)
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        g07 = native.module("stage2-opnsense-g07-native-lifecycle.py")
        generation = "a" * 32
        receipt = {
            "decision": "RELOAD_SAFE", "authorization": "NONE",
            "physical_transition_allowed": False, "semantic_diff_verified": True,
            "lifecycle_result": {
                "schema": 1, "action": "reload", "operation_id": None,
                "code": "RELOAD_SAFE", "stage": "preflight", "exit_status": 0,
                "runtime_before": "RUNNING", "runtime_after": "RUNNING",
                "active_generation": generation, "verification": "verified",
                "stderr_excerpt": None, "log_ref": None,
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.xml"
            config.write_text("<opnsense><interfaces><opt1><if>lo1</if>"
                              "<ipaddrv6>2001:db8::10</ipaddrv6></opt1>"
                              "</interfaces></opnsense>")
            for case in ("eligible", "mutated", "wrong-generation", "missing-address", "tentative"):
                with self.subTest(case=case):
                    row = copy.deepcopy(receipt)
                    if case == "wrong-generation":
                        row["lifecycle_result"]["active_generation"] = "b" * 32
                    calls = []
                    def run(*argv, timeout):
                        calls.append(argv)
                        if argv == ("/sbin/ifconfig", "lo1"):
                            address = ("inet 192.0.2.10" if case == "missing-address" else
                                       "inet6 2001:db8::10 tentative" if case == "tentative" else
                                       "inet6 2001:db8::10 prefixlen 128")
                            return SimpleNamespace(returncode=0, stdout=address+"\n", stderr="")
                        self.assertEqual(argv, (str(native.SERVICE), "reload", "--check", "--json"))
                        return SimpleNamespace(returncode=0, stdout=json.dumps(row)+"\n", stderr="")
                    snapshots = iter(("original", "changed" if case == "mutated" else "original"))
                    s04 = SimpleNamespace(ROOTS=(), snapshot=lambda: next(snapshots))
                    with patch.object(native, "native_root"), patch.object(native, "CONFIG", config), \
                            patch.object(native, "command", side_effect=run), \
                            patch.object(native, "module", side_effect=lambda name: g07 if "g07" in name else s04), \
                            contextlib.redirect_stdout(io.StringIO()) as out:
                        if case == "eligible":
                            native.verify_static_ipv6_reload(generation, "opt1", "lo1", lambda: "owner")
                            self.assertIn("S14_NATIVE_STATIC_IPV6_RELOAD_CHECK=PASS", out.getvalue())
                        else:
                            expected = ("MUTATED_STATE" if case == "mutated" else
                                        "NOT_ELIGIBLE" if case == "wrong-generation" else "NOT_PRESENT")
                            with self.assertRaisesRegex(native.Refused, expected):
                                native.verify_static_ipv6_reload(generation, "opt1", "lo1", lambda: "owner")
                            self.assertNotIn("=PASS", out.getvalue())
                    self.assertEqual(len(calls), 1 if case in ("missing-address", "tentative") else 2)


if __name__ == "__main__":
    unittest.main()
