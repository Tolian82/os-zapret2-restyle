#!/usr/bin/env python3
"""Portable route-only checks: native oracles and actuators are mocked, never run."""
import ast
import contextlib
import copy
import io
import json
from pathlib import Path
import re
import subprocess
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

    def test_wan_drift_classifies_both_original_owner_projections(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("s14_wan_owner_drift", SOURCE)
        native = importlib.util.module_from_spec(spec)
        inventory = {"config": "same", "engine": "same", "process": "same",
                     "kernel": dict.fromkeys(("rules", "tables", "ipfw_module", "ipdivert_module"), "same"),
                     "tree": {}}
        spec.loader.exec_module(native)
        a, b = (1, "2", ("argv-private", "birth"), "a", "conf", "wal"), (1, "2", ("argv-private", "birth"), "b", "conf", "other")
        self.assertEqual(native.static_ipv6_reload_drift((a, inventory), (b, inventory))["owner"],
                         ["generation", "wal"])
        a, b = {"config": "private", "pid": 1}, {"config": "changed", "pid": 1, "wal": None, "secret-field": "value"}
        self.assertEqual(native.static_ipv6_reload_drift((a, inventory), (b, inventory))["owner"],
                         ["config", "wal", "other"])

    def test_running_wan_reproducer_reuses_original_change_and_reverse(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("s14_running_wan_route", SOURCE)
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        matrix = next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
                      and n.name == "stopped_list_matrix")
        block = next(n for n in matrix.body if isinstance(n, ast.If) and
                     ast.unparse(n.test) == "not reusable" and
                     "RUNNING_WAN_CHANGE" in ast.unparse(n))
        # Execute the existing original matrix WAN block, not a second fake
        # implementation. Native Apply/owner/kernel are deliberately stubs.
        route = ast.parse("def run(previous):\n    pass\n")
        route.body[0].body = [copy.deepcopy(block), ast.Return(value=ast.Constant("continue"))]
        code = compile(ast.fix_missing_locations(route), str(SOURCE), "exec")
        generations = ["a" * 32, "b" * 32, "c" * 32]
        for case in ("focused", "ordinary", "check-refused", "stop-drift", "foreign-drift"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                config, wal, active = root / "config.xml", root / "operation.json", root / "active"
                active.mkdir()
                config.write_bytes(b"old-config")
                wal.write_bytes(b"old-wal")
                trace, rows = [], []
                current = [generations[0]]
                def apply(fields):
                    wan = fields["general"]["waninterface"]
                    trace.append(("apply", wan))
                    return wan
                def successor(prior, before, reply, choice, mode, *, wan):
                    self.assertEqual((prior["detail"]["id"], before, reply, choice, mode),
                                     (current[0], "owner", wan, "RESTART", "list"))
                    current[0] = generations[1 if wan == "opt1" else 2]
                    device = "lo1" if wan == "opt1" else "lo0"
                    (active / "voice-plan.json").write_text(json.dumps({"capture": {
                        "logical_wan": wan, "wan": device}}))
                    return {"detail": {"id": current[0], "changed_fields": ["general.waninterface"]}}, 42
                def check(generation, wan, device, observe):
                    self.assertEqual((generation, wan, device, observe()), (generations[1], "opt1", "lo1", "owner"))
                    trace.append(("check",))
                    if case == "check-refused":
                        raise native.Refused("S14_WAN_RELOAD_CHECK_MUTATED_STATE")
                def stop(verb):
                    trace.append((verb,))
                    if case == "stop-drift":
                        config.write_bytes(b"changed")
                env = dict(reusable=False, temporary_wan="opt1", temporary_device="lo1",
                           wan_change_only=case != "ordinary", wan_foreign_config=b"foreign",
                           running_image=lambda: "owner", public_apply=apply,
                           verify_running_successor=successor, verify_static_ipv6_reload=check,
                           ACTIVE=active, CONFIG=config, JOURNAL=wal, json=json,
                           require=native.require, results=rows, head="d" * 40,
                           service_action=stop, check_process=lambda enabled: trace.append(("process", enabled)),
                           kernel=lambda enabled: trace.append(("kernel", enabled)),
                           committed_id=lambda: current[0],
                           reusable_config_projection=lambda: b"changed" if case == "foreign-drift" else b"foreign")
                exec(code, env)
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    if case in ("check-refused", "stop-drift", "foreign-drift"):
                        reason = "MUTATED_STATE" if case == "check-refused" else "FINAL_STOP_DRIFT"
                        with self.assertRaisesRegex(native.Refused, reason):
                            env["run"]({"detail": {"id": generations[0]}})
                        self.assertNotIn("WAN_CHANGE_FINAL_STOPPED=PASS", out.getvalue())
                    else:
                        result = env["run"]({"detail": {"id": generations[0]}})
                        if case == "ordinary":
                            self.assertEqual(result, "continue")
                        else:
                            self.assertEqual(result["status"], "PASS_S14_STATIC_IPV6_RUNNING_WAN_CHANGE_RELOAD_CHECK")
                            self.assertEqual(result["checked_generation"], generations[1])
                            self.assertEqual(result["generation"], generations[2])
                            self.assertTrue(result["terminal_stopped"])
                expected = [("apply", "opt1"), ("check",)]
                if case != "check-refused":
                    expected.append(("apply", "lo0"))
                if case not in ("check-refused", "ordinary"):
                    expected.extend([("stop",), ("process", False), ("kernel", False)])
                self.assertEqual(trace, expected)
        with self.assertRaisesRegex(native.Refused, "MODE_CONFLICT"):
            native.execute(wan_change_only=True)
        with patch.object(native.os.path, "lexists", return_value=True):
            with self.assertRaisesRegex(native.Refused, "REUSABLE_GUEST_FORBIDDEN"):
                native.execute(wan_only=True, wan_change_only=True)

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
                    # Model the actual native inventory shape, including a
                    # secret-like filename/content, which must not reach logs.
                    original = {"config": ["private-config"], "engine": "same",
                                "process": ["private-argv"],
                                "kernel": {"rules": "same", "tables": "same",
                                           "ipfw_module": "same", "ipdivert_module": "same"},
                                "tree": {"/var/db/zapret2/secret-filename": "old-private-value"}}
                    changed = copy.deepcopy(original)
                    if case == "mutated":
                        changed["tree"]["/var/db/zapret2/secret-filename"] = "new-private-value"
                        changed["tree"][str(native.SERVICE.parent / "backend/__pycache__/secret.pyc")] = "private-bytecode"
                        changed["kernel"]["tables"] = "private-kernel-value"
                    snapshots = iter((original, changed))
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
                            if case == "mutated":
                                prefix = "S14_WAN_RELOAD_CHECK_DRIFT="
                                rows = out.getvalue().splitlines()
                                self.assertEqual(len(rows), 1)
                                self.assertTrue(rows[0].startswith(prefix))
                                drift = json.loads(rows[0][len(prefix):])
                                self.assertEqual(drift, {"owner": [], "inventory": [],
                                    "kernel": ["tables"], "tree": {
                                        "shared": {"added": 0, "removed": 0, "changed": 1},
                                        "backend-bytecode": {"added": 1, "removed": 0, "changed": 0}}})
                                self.assertNotIn("private", out.getvalue())
                                self.assertNotIn("secret", out.getvalue())
                                self.assertNotIn("/var/", out.getvalue())
                    self.assertEqual(len(calls), 1 if case in ("missing-address", "tentative") else 2)


class KnownReloadCheck(unittest.TestCase):
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("s14_known_route", SOURCE)
        self.native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.native)
        self.generation = "a" * 32

    def reply(self, decision, reason):
        qualified = decision != "REFUSE"
        code = decision if qualified else "RELOAD_CHECK_UNAVAILABLE"
        rc = 0 if decision == "RELOAD_SAFE" else 2
        receipt = {"schema": 1, "action": "reload-check", "decision": decision, "code": code,
                   "reason": reason, "runtime_state": "RUNNING", "runtime_verification": "verified",
                   "verification": "verified" if qualified else "refused", "semantic_diff_verified": qualified,
                   "authorization": "NONE", "physical_transition_allowed": False,
                   "active_generation": self.generation if qualified else None,
                   "lifecycle_result": {"schema": 1, "action": "reload", "operation_id": None,
                       "code": code, "stage": "preflight", "exit_status": rc, "runtime_before": "RUNNING",
                       "runtime_after": "RUNNING", "active_generation": self.generation if qualified else None,
                       "verification": "verified" if qualified else "refused", "stderr_excerpt": None, "log_ref": None}}
        return SimpleNamespace(returncode=rc, stdout=json.dumps(receipt)+"\n", stderr="")

    def test_receipt_rejects_authority_and_ambiguous_evidence(self):
        for decision, reason in (("RELOAD_SAFE", "candidate-reload-eligible"),
                                 ("RESTART_REQUIRED", "candidate-restart-required"),
                                 ("REFUSE", "committed-reread-unverified")):
            reply = self.reply(decision, reason)
            self.assertTrue(self.native.known_reload_receipt(reply, self.generation, decision, reason))
            for change in ({"authorization": "FD9"}, {"physical_transition_allowed": True},
                           {"runtime_verification": "uncertain"}, {"active_generation": "b"*32},
                           {"reason": "other"}, {"semantic_diff_verified": None},
                           {"lifecycle_result": {"code": decision}}):
                bad = SimpleNamespace(returncode=reply.returncode, stderr="",
                                      stdout=json.dumps({**json.loads(reply.stdout), **change})+"\n")
                self.assertFalse(self.native.known_reload_receipt(bad, self.generation, decision, reason))

    def test_stock_save_php_scalar_preimage_and_bounded_diagnostics(self):
        # Execute the actual embedded PHP, replacing only the installed
        # OPNsense bootstrap with a portable stock API contract facade.
        # BaseListField::getNodeData() returns options; getValue() is scalar.
        fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
                  and n.name == "focused_known_reload")
        code = next(n.value.value for n in fn.body if isinstance(n, ast.Assign)
                    and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "php")
        self.assertEqual(code.count("require_once('script/load_phalcon.php');"), 1)
        code = code.replace("require_once('script/load_phalcon.php');", "")
        fixture = r"""
namespace OPNsense\Core {
class Config {
    static $locked = false, $saved = false;
    static function getInstance() { return new self(); }
    function lock() { self::$locked = true; }
    function unlock() { self::$locked = false; }
    function save($revision) {
        if (!self::$locked || !\OPNsense\Zapret\Zapret::$serialized) {
            throw new \RuntimeException('private data');
        }
        if (getenv('S14_TEST_FAULT') === 'SAVE') { throw new \RuntimeException('private data'); }
        self::$saved = true;
    }
}}
namespace OPNsense\Zapret {
class Field {
    function __construct(private string $value) {}
    function getValue(): string { return $this->value; }
}
class Zapret {
    static $serialized = false;
    private $fields = ['hostlist.youtubedomains'=>'example.com', 'hostlist.userdomains'=>'example.net',
        'general.enabled'=>'1', 'general.waninterface'=>'lo0', 'hostlist.mode'=>'list', 'general.autorestart'=>'off'];
    function getNodes() { return ['general'=>['enabled'=>'1', 'waninterface'=>['lo0'=>['selected'=>1]],
        'autorestart'=>['off'=>['selected'=>1]]], 'hostlist'=>['mode'=>['list'=>['selected'=>1]],
        'youtubedomains'=>'example.com', 'userdomains'=>'example.net']]; }
    function getNodeByReference($ref) {
        if (getenv('S14_TEST_FAULT') === 'PREIMAGE_WAN' && $ref === 'general.waninterface') { return new Field('wan'); }
        return isset($this->fields[$ref]) ? new Field($this->fields[$ref]) : null;
    }
    function setNodeByReference($ref, $value) {
        if (getenv('S14_TEST_FAULT') === 'SET_USER' && $ref === 'hostlist.userdomains') { return false; }
        $this->fields[$ref]=$value; return true;
    }
    function performValidation($full) { return getenv('S14_TEST_FAULT') === 'VALIDATION' ? ['private data'] : []; }
    function serializeToConfig($full, $disabled) {
        if (getenv('S14_TEST_FAULT') === 'SERIALIZE') { return false; }
        if ($this->fields['hostlist.youtubedomains'] !== 'example.org' ||
            $this->fields['hostlist.userdomains'] !== 'example.net') { throw new \RuntimeException('private data'); }
        self::$serialized=true; return true;
    }
}}
namespace {
register_shutdown_function(function() {
    $expected = getenv('S14_TEST_FAULT') === '';
    if (\OPNsense\Core\Config::$locked || \OPNsense\Core\Config::$saved !== $expected) {
        fwrite(STDERR, "fixture save/lock invariant failed\n");
    }
});
"""
        import os
        for fault in ("", "PREIMAGE_WAN", "SET_USER", "VALIDATION", "SERIALIZE", "SAVE"):
            with self.subTest(fault=fault):
                reply = subprocess.run(["php", "-r", fixture + code + "\n}", "--",
                    "example.com", "example.net", "example.org", "example.net"],
                    capture_output=True, text=True, timeout=10,
                    env={**os.environ, "S14_TEST_FAULT":fault})
                self.assertEqual((reply.returncode, reply.stdout, reply.stderr),
                    (70, "", "S14_STOCK_SAVE=REFUSED:" + fault + "\n") if fault else
                    (0, "S14_STOCK_SAVE=PASS\n", ""))
                self.assertEqual(self.native.known_stock_save_result(reply), fault or "PASS")
        for rc, stdout, stderr, expected in (
                (70, "", "PHP warning: private value\nS14_STOCK_SAVE=REFUSED:BOOTSTRAP\n", "BOOTSTRAP"),
                (70, "", "S14_STOCK_SAVE=REFUSED:unknown private data\n", "UNCONFIRMED"),
                (70, "", "S14_STOCK_SAVE=REFUSED:SAVE\nS14_STOCK_SAVE=REFUSED:MODEL\n", "UNCONFIRMED"),
                (1, "", "S14_STOCK_SAVE=REFUSED:SAVE\n", "UNCONFIRMED"),
                (0, "", "", "UNCONFIRMED"),
                (0, "S14_STOCK_SAVE=PASS\n", "warning", "UNCONFIRMED")):
            with self.subTest(rc=rc, expected=expected):
                self.assertEqual(self.native.known_stock_save_result(SimpleNamespace(
                    returncode=rc, stdout=stdout, stderr=stderr)), expected)

    def test_dedicated_route_restores_only_known_fields_and_never_retries(self):
        from unittest.mock import patch
        native = self.native
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config, wal, active = root/"config.xml", root/"operation.json", root/"active"
            (active/"managed").mkdir(parents=True)
            for name, _, before, _, _ in native.MANAGED_LIST_CASES:
                (active/"managed"/name).write_text(before+"\n")
            (active/"dvtws.args").write_text("--hostlist="+str(active/"managed/hostlist-youtube.txt"))
            wal.write_text("committed")
            monitor = root/"monitor.pid"
            monitor.write_text("43")
            for fault in (None, "wrong-receipt", "check-mutates", "save-mutates"):
                with self.subTest(fault=fault):
                    trace = []
                    def put(y,u):
                        config.write_text(f"<opnsense><OPNsense><Zapret><general><enabled>1</enabled>"
                            f"</general><hostlist><youtubedomains>{y}</youtubedomains><userdomains>{u}</userdomains>"
                            "</hostlist></Zapret></OPNsense></opnsense>")
                    put("example.com", "example.net")
                    original_path = Path
                    def path(value):
                        return monitor if value == "/var/run/zapret2-supervisor-monitor.pid" else original_path(value)
                    def values():
                        node=ET.fromstring(config.read_bytes()).find("./OPNsense/Zapret/hostlist")
                        return node.findtext("youtubedomains"), node.findtext("userdomains")
                    def apply(label, fields, enabled, mode, **kwargs):
                        trace.append("apply")
                        self.assertEqual((label, enabled, mode, kwargs),
                                         ("KNOWN_RELOAD_FIRST_ON", True, "list", {"stop_after":False}))
                    def command(*argv, timeout):
                        if argv[0] == "/bin/ps":
                            return SimpleNamespace(returncode=0,stdout="birth",stderr="")
                        if argv[0] == "/bin/sh":
                            self.assertIn("exec 9<",argv[2]); self.assertIn("Config::getInstance()",argv[6])
                            self.assertEqual(tuple(argv[-4:-2]), values())
                            trace.append("save"); put(*argv[-2:])
                            if fault == "save-mutates": wal.write_text("changed")
                            return SimpleNamespace(returncode=0,stdout="S14_STOCK_SAVE=PASS\n",stderr="")
                        self.assertEqual(argv,(str(native.SERVICE),"reload","--check","--json"))
                        trace.append("check")
                        decision,reason={
                            ("example.com","example.net"):("RELOAD_SAFE","committed-reread-eligible"),
                            ("example.org","example.net"):("RELOAD_SAFE","candidate-reload-eligible"),
                            ("example.org","example.com"):("RESTART_REQUIRED","candidate-restart-required"),
                            ("example.com","example.com"):("REFUSE","committed-reread-unverified"),
                        }[values()]
                        reply=self.reply(decision,reason)
                        if len(trace)>2 and fault=="wrong-receipt": reply.returncode=64
                        if len(trace)>2 and fault=="check-mutates": wal.write_text("changed")
                        return reply
                    wal.write_text("committed")
                    snapshot=SimpleNamespace(ROOTS=(),snapshot=lambda:{"config":config.read_bytes(),"wal":wal.read_bytes()})
                    with patch.object(native,"Path",side_effect=path), patch.object(native,"CONFIG",config), \
                         patch.object(native,"JOURNAL",wal), patch.object(native,"ACTIVE",active), \
                         patch.object(native,"reusable_auto_context",return_value="b"*40) as context, \
                         patch.object(native,"reusable_config_projection",return_value=b"foreign"), \
                         patch.object(native,"committed_id",return_value=self.generation), \
                         patch.object(native,"module",return_value=snapshot), patch.object(native,"command",side_effect=command), \
                         patch.object(native,"check_process",side_effect=lambda enabled:42 if enabled else None), \
                         patch.object(native,"service_action",side_effect=lambda verb:trace.append(verb)), \
                         contextlib.redirect_stdout(io.StringIO()):
                        if fault is None:
                            result=native.focused_known_reload("b"*40,apply,lambda enabled:trace.append(("kernel",enabled)))
                            self.assertTrue(result["terminal_stopped"])
                            self.assertEqual(values(),("example.com","example.net"))
                            self.assertEqual(trace,["apply","check","save","check","save","check","save","check","save","check","stop",("kernel",False)])
                        else:
                            expected={"wrong-receipt":"WRONG_DECISION","check-mutates":"CHECK_MUTATED","save-mutates":"SAVE_DRIFT"}[fault]
                            with self.assertRaisesRegex(native.Refused,expected):
                                native.focused_known_reload("b"*40,apply,lambda enabled:trace.append(("kernel",enabled)))
                            self.assertEqual(trace,["apply","check","save"]+([] if fault=="save-mutates" else ["check"]))
                        context.assert_called_once_with("s14-known-reload-check")
        with self.assertRaisesRegex(native.Refused,"MODE_CONFLICT"):
            native.execute(known_only=True,reusable_list=True)

    def test_registry_is_bounded_zfs_only(self):
        registry=json.loads(SOURCE.with_name("native-ci-suites.json").read_text())
        e=registry["suites"]["s14-known-reload-check"]
        self.assertEqual((e["runners"],e["filesystems"],e["initial"],e["final"],e["cleanup"]),
                         (["tnas"],["zfs"],"CLEAN","STOPPED","purge"))
        self.assertEqual(e["args"],["--native-known-reload-check"])
        self.assertFalse(e["requires_disposable"] or e["requires_reboot"])
        self.assertEqual(len(e["evidence"]["markers"]),6)


if __name__ == "__main__":
    unittest.main()
