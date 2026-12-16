#!/usr/bin/env python3
"""Targeted offline resource-transaction checks; no FreeBSD services invoked."""
from __future__ import annotations

import importlib.util
import copy
import json
import os
import stat
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
INSTALLED_MODE = os.environ.get("ZAPRET2_STAGE5_INSTALLED_FUNCTIONS") == "1"
if INSTALLED_MODE and os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("REFUSED: installed resource transaction tests require disposable GitHub CI")
SRC = (Path("/usr/local/opnsense/scripts/OPNsense/Zapret")
       if INSTALLED_MODE else ROOT / "src/opnsense/scripts/OPNsense/Zapret")
sys.path.insert(0, str(SRC))
spec = importlib.util.spec_from_file_location("extra_resources_transaction", SRC / "extra_resources_transaction.py")
assert spec and spec.loader
tx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tx)

REV = "a" * 40
LUA = b"function user_dynamic(ctx, d) return true end\n"
BIN = b"\x16\x03\x03\x00\x07\x01\x00\x00\x03yes"


class Lifecycle:
    def __init__(self):
        self.running = True
        self.pid = 41
        self.stops = 0
        self.starts = 0
        self.fail_once = False
        self.crash_once = False

    def assert_started(self):
        if not self.running:
            raise RuntimeError("not running")
        return str(self.pid)

    def assert_stopped(self):
        if self.running:
            raise RuntimeError("not stopped")

    def stop(self):
        self.stops += 1
        self.running = False

    def start(self):
        self.starts += 1
        if self.crash_once:
            self.crash_once = False
            raise KeyboardInterrupt()
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("start failure")
        self.running = True
        self.pid += 1


class TestNativeRecoveryReceipt(unittest.TestCase):
    def test_native_mutation_join_holds_parent_until_child_completion(self):
        import subprocess
        from extra_resources_operation import NativeLifecycle
        backend = str(SRC / "backend")
        sys.path.insert(0, backend)
        try:
            from neutral_schema3_quiescent_preimage import _run_bound_restore_joined
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (root / "lock").open("w+") as held:
                ready, finished = root / "ready", root / "finished"
                # Run a genuine shell parent and nested shell worker, not
                # an emulated timeout. The worker must inherit the lock FD.
                command = ["/bin/sh", "-c",
                    '(printf "%s" "$MARKER" >&"$3"; touch "$1"; sleep 2; touch "$2") & wait',
                    "joined", str(ready), str(finished), str(held.fileno())]
                with self.assertRaises(subprocess.TimeoutExpired):
                    _run_bound_restore_joined(command, pass_fds=(held.fileno(),),
                        budget=0.5, capture_output=True,
                        environment={**os.environ, "MARKER":"inherited"}, text_mode=True)
                self.assertTrue(ready.is_file())
                self.assertTrue(finished.is_file(), "deadline returned before joined worker")
                held.seek(0)
                self.assertEqual(held.read(), "inherited")
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script = Path("/fake-native-service")
        with patch("neutral_schema3_quiescent_preimage._run_bound_restore_joined",
                   return_value=SimpleNamespace(returncode=0, stdout="ok", stderr="")) as transport:
            self.assertEqual(lifecycle._invoke("strategy-lab-stop"), 0)
            self.assertEqual(transport.call_args.kwargs["pass_fds"], (9,))
            self.assertEqual(transport.call_args.kwargs["budget"], 180)
            self.assertTrue(transport.call_args.kwargs["text_mode"])
            self.assertEqual(lifecycle._invoke("strategy-lab-start"), 0)
            self.assertEqual(transport.call_count, 2)

    def test_auto_remove_dispatch_receipt_is_exact(self):
        from extra_resources_operation import NativeLifecycle
        from extra_resources_transaction import TransactionError as NativeTransactionError
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script=Path("/fake-native-service")
        owner={"id":"a"*32,"page":"strategies","candidate":"b"*64}
        for rc,output,expected in ((0,"native-auto-remove-dispatch=RESTORED\n","RESTORED"),
            (0,"native-auto-remove-dispatch=NOT_APPLICABLE\n","NOT_APPLICABLE"),
            (70,"native-auto-remove-dispatch=RESTORED\n",None),
            (0,"noise\nnative-auto-remove-dispatch=RESTORED\n",None),
            (0,"native-auto-remove-dispatch=pending\n",None)):
            with self.subTest(output=output), patch.object(NativeLifecycle,"_run_joined_native",
                    return_value=SimpleNamespace(returncode=rc,stdout=output,stderr="")) as run:
                if expected is None:
                    with self.assertRaises(NativeTransactionError):
                        lifecycle.recover_auto_remove_native_common_apply(owner)
                else:
                    self.assertEqual(lifecycle.recover_auto_remove_native_common_apply(owner),expected)
                self.assertEqual(run.call_args.args[0][-4:],
                    ["dispatch-auto-remove-recovery",owner["id"],owner["page"],owner["candidate"]])
                self.assertEqual(run.call_args.kwargs["environment"]["EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"],"1")

    def test_cold_prepared_native_recovery_receipt_is_exact(self):
        from extra_resources_operation import NativeLifecycle
        from extra_resources_transaction import TransactionError as NativeTransactionError
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script = Path("/fake-native-service")
        owner = {"id":"a"*32,"page":"voice","candidate":"b"*64}
        for message,expected in (
            ("native-remove-prepared=not-needed\n",False),
            ("native-remove-prepared-restored="+"a"*32+"\n",True),
        ):
            with patch.object(NativeLifecycle, "_run_joined_native",
                       return_value=SimpleNamespace(returncode=0,stdout=message,
                                                     stderr="")) as runner:
                self.assertIs(lifecycle.recover_prepared_native_common_apply(owner), expected)
                self.assertEqual(runner.call_args.kwargs["budget"], 180)
                self.assertEqual(runner.call_args.kwargs["environment"][
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"],"1")
        for returncode,stdout in ((70,""),(0,""),(0,"fake-success\n"),
                                  (0,"native-remove-prepared-restored="+"c"*32+"\n")):
            with patch.object(NativeLifecycle, "_run_joined_native",
                       return_value=SimpleNamespace(returncode=returncode,
                                                     stdout=stdout,stderr="")):
                with self.assertRaisesRegex(NativeTransactionError,"RESTORE_FAILED"):
                    lifecycle.recover_prepared_native_common_apply(owner)

    def test_native_remove_preflight_uses_original_read_only_gate(self):
        from extra_resources_operation import NativeLifecycle
        from extra_resources_transaction import TransactionError as NativeTransactionError
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script = Path("/fake-native-service")
        immutable = "ERROR: shared Apply operation cannot advance: native common " \
                    "lifecycle gate blocked: immutable-root-preflight-required"
        ok = (0, "", "")
        refusal = (69, "", immutable)
        for ordinary, bound, expected in (
            (ok, None, None),
            (refusal, ok, None),
            (refusal, (69, "", "private-value"), "immutable-root-preflight-required"),
            (refusal, (0, "unexpected", ""), "immutable-root-preflight-required"),
            (refusal, (0, "", "unexpected"), "immutable-root-preflight-required"),
            ((0, "unexpected", ""), None, "not admitted before Stop"),
            ((69, "", "private-value"), None, "not admitted before Stop"),
            ((70, "", immutable), None, "not admitted before Stop"),
            ((69, "unexpected", immutable), None, "not admitted before Stop"),
        ):
            with self.subTest(ordinary=ordinary, bound=bound, expected=expected), patch(
                "extra_resources_operation.subprocess.run",
                side_effect=[SimpleNamespace(returncode=code, stdout=output, stderr=error)
                             for code, output, error in ([ordinary] if bound is None else [ordinary, bound])],
            ) as runner:
                if expected is None:
                    lifecycle.assert_remove_trial_admitted()
                else:
                    with self.assertRaisesRegex(NativeTransactionError, expected) as refused:
                        lifecycle.assert_remove_trial_admitted()
                    self.assertNotIn("private-value", str(refused.exception))
                actions = ["common-apply"] if bound is None else [
                    "common-apply", "common-bound-list-running-stage"]
                self.assertEqual(len(runner.call_args_list), len(actions))
                for call, action in zip(runner.call_args_list, actions):
                    self.assertEqual(call.args[0], [
                        sys.executable, str(lifecycle.script.parent / "backend" / "shared_apply_operation.py"),
                        "native-gate", action])
                    self.assertEqual(call.kwargs["pass_fds"], (9,))
                    self.assertEqual(call.kwargs["timeout"], 180)

        # Auto admission uses the same original read-only RUNNING owner
        # gate only after the exact inert schema mismatch.
        mismatch = (69,"","ERROR: shared Apply operation cannot advance: bound List Apply requires ordinary terminal schema1")
        with patch("extra_resources_operation.subprocess.run",side_effect=[
                SimpleNamespace(returncode=code,stdout=output,stderr=error)
                for code,output,error in (refusal,mismatch,(0,"bound-no-change-owner="+"a"*32+"\n",""))]) as runner:
            lifecycle.assert_remove_trial_admitted()
            self.assertEqual([call.args[0][-1] for call in runner.call_args_list],
                ["common-apply","common-bound-list-running-stage","common-bound-no-change-stage"])

    def test_fresh_native_remove_trial_requires_full_success_receipt(self):
        from extra_resources_operation import NativeLifecycle
        from extra_resources_transaction import TransactionError as NativeTransactionError
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script = Path("/fake-native-service")
        with patch.object(NativeLifecycle, "_run_joined_native",
                   return_value=SimpleNamespace(returncode=0,
                       stdout="native-remove-applied=" + "a"*32 + "\n",
                       stderr="")) as runner:
            self.assertEqual(lifecycle.start_trial_native_common_apply(), "a"*32)
            self.assertEqual(runner.call_args.args[0][1], "extra-resources-native-trial")
            self.assertEqual(runner.call_args.kwargs["environment"][
                "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL"], "1")
            self.assertEqual(runner.call_args.kwargs["budget"], 300)
        for status, stdout in (
            (70, "native-remove-applied=" + "a"*32 + "\n"),
            (0, "prepared-id=" + "a"*32 + "\n"),
            (0, "native-remove-applied=" + "b"*31 + "\n"),
            (0, ""),
        ):
            with patch.object(NativeLifecycle, "_run_joined_native",
                       return_value=SimpleNamespace(returncode=status,
                                                     stdout=stdout, stderr="")):
                with self.assertRaisesRegex(NativeTransactionError, "not attested"):
                    lifecycle.start_trial_native_common_apply()

    def test_committed_binding_transport_checks_exact_receipt_and_fd9(self):
        from extra_resources_operation import NativeLifecycle
        from extra_resources_transaction import TransactionError as NativeTransactionError
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script = Path("/fake-native-service")
        owner = {"id":"a"*32, "page":"strategies", "candidate":"b"*64}
        binding = {"owner":owner, "seal_sha256":"e"*64}
        for rc, stdout in ((0, "remove-committed-bound="+"a"*32+"\n"),
                           (0, "remove-committed-bound="+"d"*32+"\n"), (69, "")):
            with patch("extra_resources_operation.subprocess.run",
                       return_value=SimpleNamespace(returncode=rc,stdout=stdout,stderr="")) as run:
                if rc == 0 and stdout.startswith("remove-committed-bound="+"a"*32):
                    lifecycle.verify_remove_committed_binding(owner, binding)
                else:
                    with self.assertRaisesRegex(NativeTransactionError, "binding not attested"):
                        lifecycle.verify_remove_committed_binding(owner, binding)
                self.assertEqual(run.call_args.args[0][-3:], [
                    "remove-verify-committed", owner["id"], binding["seal_sha256"]])
                self.assertEqual(run.call_args.kwargs["pass_fds"], (9,))

    def test_exact_native_owner_restore_accepts_normal_common_boot_receipt(self):
        from extra_resources_operation import NativeLifecycle
        from extra_resources_transaction import TransactionError as NativeTransactionError
        lifecycle = NativeLifecycle.__new__(NativeLifecycle)
        lifecycle.script = Path("/fake-native-service")
        owner = {"id": "a"*32, "page": "voice", "candidate": "b"*64}
        for prefix in ("native-common-boot=" + owner["id"] + "\n",
                       "remove-owner-restored\n"):
            output = prefix + "native-owner-restored=" + owner["id"] + "\n"
            with patch.object(NativeLifecycle, "_run_joined_native",
                       return_value=SimpleNamespace(returncode=0, stdout=output,
                                                     stderr="")) as runner:
                lifecycle.restore_previous_native_common_apply(owner)
                self.assertEqual(runner.call_args.args[0][-3:],
                                 [owner["id"], owner["page"], owner["candidate"]])
                self.assertEqual(runner.call_args.kwargs["environment"][
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"], "1")
                self.assertEqual(runner.call_args.kwargs["budget"], 180)
        for output, code in (("", 0), ("native-common-boot=" + owner["id"] + "\n", 0),
                             ("native-owner-restored=" + "c"*32 + "\n", 0),
                             ("native-owner-restored=" + owner["id"] + "\n", 70)):
            with patch.object(NativeLifecycle, "_run_joined_native",
                       return_value=SimpleNamespace(returncode=code, stdout=output,
                                                     stderr="")):
                with self.assertRaisesRegex(NativeTransactionError, "RESTORE_FAILED"):
                    lifecycle.restore_previous_native_common_apply(owner)


class TestResourceTransaction(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "zapret2"
        self.state = Path(self.temp.name) / "state"
        (self.root / "lua").mkdir(parents=True)
        (self.root / "files/fake").mkdir(parents=True)
        self.lifecycle = Lifecycle()
        self.payloads = {"lua/user_dynamic.lua": LUA,
                         "files/fake/user_dynamic.bin": BIN}

    def install(self, payloads=None):
        return tx.install(payloads if payloads is not None else self.payloads,
                          REV, self.root, self.state, self.lifecycle,
                          capabilities={"schema": 1, "resources": []})

    def test_first_install_and_restart(self):
        result = self.install()
        self.assertEqual(result["status"], "INSTALLED")
        self.assertTrue(result["restarted"])
        self.assertEqual(self.lifecycle.stops, 1)
        self.assertEqual(self.lifecycle.starts, 1)
        self.assertEqual((self.root / "lua/user_dynamic.lua").read_bytes(), LUA)
        self.assertEqual(json.loads((self.state / "installed.json").read_text())["source_commit"], REV)
        self.assertFalse((self.state / "transaction").exists())

    def test_identical_second_click_still_restarts(self):
        self.install()
        first = self.lifecycle.pid
        self.install()
        self.assertNotEqual(first, self.lifecycle.pid)
        self.assertEqual((self.lifecycle.starts, self.lifecycle.stops), (2, 2))
        self.assertEqual(list((self.root / "lua").glob("*.lua")),
                         [self.root / "lua/user_dynamic.lua"])

    def test_dynamic_add_remove_and_update(self):
        self.install()
        next_set = {"lua/next_dynamic.lua": b"function next_dynamic() end\n",
                    "files/fake/user_dynamic.bin": b"new-payload"}
        result = self.install(next_set)
        self.assertEqual((result["lua"], result["bin"]), (1, 1))
        self.assertFalse((self.root / "lua/user_dynamic.lua").exists())
        self.assertEqual((self.root / "lua/next_dynamic.lua").read_bytes(),
                         b"function next_dynamic() end\n")
        self.assertEqual((self.root / "files/fake/user_dynamic.bin").read_bytes(),
                         b"new-payload")

    def test_upstream_filename_collision_rejected_before_stop(self):
        (self.root / "lua/user_dynamic.lua").write_bytes(LUA)
        with self.assertRaisesRegex(tx.TransactionError, "upstream/user"):
            self.install()
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertFalse(self.state.joinpath("transaction").exists())

    def test_initial_stopped_service_rejected_without_write(self):
        self.lifecycle.running = False
        with self.assertRaisesRegex(RuntimeError, "not running"):
            self.install()
        self.assertFalse((self.root / "lua/user_dynamic.lua").exists())

    def test_start_failure_rolls_back_previous_managed_files(self):
        self.install()
        old_metadata = (self.state / "installed.json").read_bytes()
        self.lifecycle.fail_once = True
        with self.assertRaisesRegex(tx.TransactionError, "INSTALL_FAILED_RESTORED"):
            self.install({"lua/user_dynamic.lua": b"modified", "files/fake/user_dynamic.bin": BIN})
        self.assertEqual((self.root / "lua/user_dynamic.lua").read_bytes(), LUA)
        self.assertEqual((self.state / "installed.json").read_bytes(), old_metadata)
        self.assertTrue(self.lifecycle.running)
        self.assertFalse((self.state / "transaction").exists())

    def test_crash_keeps_backups_and_recovery_restores(self):
        self.install()
        self.lifecycle.crash_once = True
        with self.assertRaises(KeyboardInterrupt):
            self.install({"lua/user_dynamic.lua": b"updated", "files/fake/user_dynamic.bin": BIN})
        self.assertTrue((self.state / "transaction/journal.json").exists())
        with self.assertRaisesRegex(tx.TransactionError, "RECOVERY_REQUIRED"):
            self.install()
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "RESTORED")
        self.assertEqual((self.root / "lua/user_dynamic.lua").read_bytes(), LUA)
        self.assertTrue(self.lifecycle.running)

    def test_recovery_rejects_unexpected_user_modifications(self):
        self.install()
        self.lifecycle.crash_once = True
        with self.assertRaises(KeyboardInterrupt):
            self.install({"lua/user_dynamic.lua": b"updated", "files/fake/user_dynamic.bin": BIN})
        (self.root / "lua/user_dynamic.lua").write_bytes(b"not from either revision")
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue((self.state / "transaction/journal.json").exists())

    def test_invalid_paths_and_revision_are_refused(self):
        with self.assertRaisesRegex(tx.TransactionError, "immutable Git SHA"):
            tx.install(self.payloads, "main", self.root, self.state, self.lifecycle)
        with self.assertRaisesRegex(tx.TransactionError, "unsafe"):
            self.install({"../escape.lua": b"bad"})
        self.assertEqual(self.lifecycle.stops, 0)

    def test_managed_file_drift_fails_without_stop(self):
        self.install()
        (self.root / "lua/user_dynamic.lua").write_bytes(b"modified outside ownership")
        old_stops = self.lifecycle.stops
        with self.assertRaisesRegex(tx.TransactionError, "changed or missing"):
            self.install()
        self.assertEqual(self.lifecycle.stops, old_stops)



class TestExactReconciliation(unittest.TestCase):
    """A real local Git checkout; no network or OPNsense service invoked."""

    def setUp(self):
        TestResourceTransaction.setUp(self)
        import subprocess
        self.subprocess = subprocess
        self.git("init", "-q")
        self.git("config", "user.name", "Resource Test")
        self.git("config", "user.email", "test@example.invalid")
        (self.root / "lua/native.lua").write_bytes(b"function native() end\n")
        (self.root / "files/fake/native.bin").write_bytes(b"native")
        self.git("add", "lua/native.lua", "files/fake/native.bin")
        self.git("commit", "-qm", "upstream fixture")
        (self.root / "lua/orphan.lua").write_bytes(b"orphaned bytes")
        (self.root / "files/fake/user_dynamic.bin").write_bytes(b"unmanaged existing bytes")

    def git(self, *args):
        self.subprocess.run(["git", "-C", str(self.root), *args],
                            check=True, capture_output=True)

    def install(self, payloads=None):
        return tx.install(payloads if payloads is not None else self.payloads,
                          REV, self.root, self.state, self.lifecycle,
                          capabilities={"schema": 1, "resources": []},
                          reconcile=True)

    def test_replaces_preexisting_and_prunes_orphans(self):
        result = self.install()
        self.assertEqual(result["removed"], 1)
        self.assertFalse((self.root / "lua/orphan.lua").exists())
        self.assertEqual((self.root / "files/fake/user_dynamic.bin").read_bytes(), BIN)
        self.assertEqual((self.root / "files/fake/native.bin").read_bytes(), b"native")
        self.assertEqual((self.root / "lua/native.lua").read_bytes(), b"function native() end\n")
        self.assertEqual(self.lifecycle.stops, 1)
        self.assertEqual(self.lifecycle.starts, 1)

    def test_restart_failure_restores_every_unmanaged_file(self):
        self.lifecycle.fail_once = True
        with self.assertRaisesRegex(tx.TransactionError, "INSTALL_FAILED_RESTORED"):
            self.install()
        self.assertTrue(self.lifecycle.running)
        self.assertEqual((self.root / "lua/orphan.lua").read_bytes(), b"orphaned bytes")
        self.assertEqual((self.root / "files/fake/user_dynamic.bin").read_bytes(),
                         b"unmanaged existing bytes")
        self.assertFalse((self.root / "lua/user_dynamic.lua").exists())
        self.assertFalse((self.state / "transaction").exists())

    def test_recover_after_interrupted_restart(self):
        self.lifecycle.crash_once = True
        with self.assertRaises(KeyboardInterrupt):
            self.install()
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "RESTORED")
        self.assertEqual((self.root / "lua/orphan.lua").read_bytes(), b"orphaned bytes")
        self.assertEqual((self.root / "files/fake/user_dynamic.bin").read_bytes(),
                         b"unmanaged existing bytes")

    def test_upstream_tracked_file_change_refuses_before_stop(self):
        (self.root / "lua/native.lua").write_bytes(b"changed")
        with self.assertRaisesRegex(tx.TransactionError, "Git-tracked resource changed"):
            self.install()
        self.assertEqual(self.lifecycle.stops, 0)

    def test_conflicting_upstream_filename_refuses(self):
        with self.assertRaisesRegex(tx.TransactionError, "upstream/additional resource collision"):
            self.install({"lua/native.lua": b"foreign"})
        self.assertEqual(self.lifecycle.stops, 0)

    def test_symlinked_orphan_refuses_before_stop(self):
        (self.root / "lua/orphan.lua").unlink()
        (self.root / "lua/orphan.lua").symlink_to(self.root / "lua/native.lua")
        with self.assertRaisesRegex(tx.TransactionError, "unsafe current runtime resource"):
            self.install()
        self.assertEqual(self.lifecycle.stops, 0)

    def removal_plan(self):
        from extra_resources_reconcile import make_remove_plan
        config = Path(self.temp.name) / "config.xml"
        config.write_text("<opnsense><saved/></opnsense>\n")
        plan = make_remove_plan(self.root, self.state / "installed.json", config)
        return plan, config

    def trial_route(self, *, fail=False, crash=False, old_page="voice"):
        old_owner = {"id": "a"*32, "page": old_page, "candidate": "b"*64}
        new_owner = {"id": "c"*32, "page": "strategies", "candidate": "b"*64}
        self.lifecycle.current_common_owner = dict(old_owner)
        self.lifecycle.assert_remove_trial_admitted = lambda: None
        self.lifecycle.capture_previous_native_common_apply = (
            lambda: dict(self.lifecycle.current_common_owner))
        def actual_native_gui_compiler_and_start():
            # A new, future production adapter must use shared GUI Apply;
            # this fixture only models its required file-visibility boundary.
            self.assertFalse((self.root / "lua/orphan.lua").exists())
            self.assertFalse((self.root / "files/fake/user_dynamic.bin").exists())
            self.assertEqual((self.root / "lua/native.lua").read_bytes(),
                             b"function native() end\n")
            self.assertEqual((self.root / "files/fake/native.bin").read_bytes(), b"native")
            tx.pin_remove_trial(self.root, self.state, owner=old_owner,
                                binding={"owner": new_owner, "seal_sha256": "e"*64},
                                attest=lambda: True)
            if crash:
                raise KeyboardInterrupt("simulated abrupt interruption")
            if fail:
                raise RuntimeError("existing GUI Apply candidate failed")
            self.lifecycle.start()
            self.lifecycle.current_common_owner = dict(new_owner)
            return new_owner["id"]
        self.lifecycle.start_trial_native_common_apply = actual_native_gui_compiler_and_start
        def verify_committed(owner, binding):
            if (self.lifecycle.current_common_owner != owner or
                    binding != {"owner": new_owner, "seal_sha256":"e"*64}):
                raise tx.TransactionError("foreign committed fixture binding")
        self.lifecycle.verify_remove_committed_binding = verify_committed

        def restore_original_native_common_owner(witness):
            self.assertEqual(witness, old_owner)
            # This is a mock of the future original-owner restoration route,
            # not a production common Apply executor. Resource bytes must
            # already be back before that route is allowed to restart.
            self.assertEqual((self.root / "lua/orphan.lua").read_bytes(),
                             b"orphaned bytes")
            self.assertEqual((self.root / "files/fake/user_dynamic.bin").read_bytes(),
                             b"unmanaged existing bytes")
            self.lifecycle.native_restore_calls = (
                getattr(self.lifecycle, "native_restore_calls", 0) + 1
            )
            self.lifecycle.current_common_owner = dict(old_owner)
            self.lifecycle.start()
        self.lifecycle.restore_previous_native_common_apply = restore_original_native_common_owner

    def interrupted_pre_stop_trial(self):
        """Simulate power loss after PREPARED durability, before any Stop."""
        plan, config = self.removal_plan()
        self.trial_route()
        old_capture = self.lifecycle.capture_previous_native_common_apply
        calls = 0
        def crash_at_recheck():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise KeyboardInterrupt("power loss before original Stop")
            return old_capture()
        self.lifecycle.capture_previous_native_common_apply = crash_at_recheck
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        journal = self.state / "transaction/journal.json"
        self.assertEqual(json.loads(journal.read_text())["phase"], "prepared")
        return journal

    def test_remove_prepared_cold_recovery_proves_unmodified_live_owner(self):
        journal = self.interrupted_pre_stop_trial()
        original = self.inode_metadata(self.root / "lua/orphan.lua")
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "RESTORED")
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertEqual(self.lifecycle.starts, 0)
        self.assertEqual(self.inode_metadata(self.root / "lua/orphan.lua"), original)
        self.assertFalse(journal.exists())

    def test_remove_prepared_cold_recovery_refuses_stopped_owner(self):
        journal = self.interrupted_pre_stop_trial()
        self.lifecycle.running = False
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue(journal.exists())
        self.assertEqual(self.lifecycle.stops, 0)

    def test_remove_prepared_cold_recovery_refuses_foreign_native_owner(self):
        journal = self.interrupted_pre_stop_trial()
        self.lifecycle.capture_previous_native_common_apply = lambda: {
            "id": "c"*32, "page": "voice", "candidate": "b"*64}
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue(journal.exists())
        self.assertEqual(self.lifecycle.stops, 0)

    def test_remove_prepared_cold_recovery_refuses_same_byte_foreign_inode(self):
        journal = self.interrupted_pre_stop_trial()
        original = self.root / "lua/orphan.lua"
        replacement = original.with_name("replacement.tmp")
        replacement.write_bytes(original.read_bytes())
        os.replace(replacement, original)
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue(journal.exists())
        self.assertEqual(self.lifecycle.stops, 0)

    def test_remove_prepared_cold_recovery_refuses_metadata_drift(self):
        self.state.mkdir(parents=True, exist_ok=True)
        installed = self.state / "installed.json"
        installed.write_text(json.dumps({
            "schema": 1, "files": {
                "lua/orphan.lua": tx.sha256(b"orphaned bytes"),
            }
        }))
        journal = self.interrupted_pre_stop_trial()
        installed.write_text(json.dumps({"schema": 1, "files": {}}))
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue(journal.exists())
        self.assertEqual(self.lifecycle.stops, 0)

    def test_remove_requires_exact_native_gui_apply_before_any_stop(self):
        plan, config = self.removal_plan()
        with self.assertRaisesRegex(tx.TransactionError, "native common Apply trial route"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertTrue((self.root / "lua/orphan.lua").exists())
        self.assertFalse((self.state / "transaction").exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())

    def test_remove_refuses_missing_original_owner_rollback_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        del self.lifecycle.restore_previous_native_common_apply
        with self.assertRaisesRegex(tx.TransactionError, "native common Apply rollback route"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertTrue((self.root / "lua/orphan.lua").exists())
        self.assertFalse((self.state / "transaction").exists())

    def test_remove_requires_previous_owner_witness_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        del self.lifecycle.capture_previous_native_common_apply
        with self.assertRaisesRegex(tx.TransactionError, "previous-owner witness route"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertFalse((self.state / "transaction").exists())

    def test_remove_rejects_changed_previous_owner_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        calls = 0
        def changed_owner():
            nonlocal calls
            calls += 1
            return {"id": ("a" if calls == 1 else "c")*32,
                    "page": "voice", "candidate": "b"*64}
        self.lifecycle.capture_previous_native_common_apply = changed_owner
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertTrue((self.root / "lua/orphan.lua").exists())
        self.assertTrue((self.state / "transaction/journal.json").exists())

    def test_remove_invalid_previous_owner_fails_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        self.lifecycle.capture_previous_native_common_apply = lambda: {
            "id": "invalid", "page": "voice", "candidate": "b"*64}
        with self.assertRaisesRegex(tx.TransactionError, "invalid previous native common owner"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertFalse((self.state / "transaction").exists())

    def test_remove_bound_owner_refused_before_stop(self):
        # Actual journal policy, not a stub that pretends common-apply
        # accepts immutable owners. The resource lifecycle is a fixture.
        sys.path.insert(0, str(SRC / "backend"))
        from shared_apply_operation import SharedApplyOperation, native_lifecycle_gate
        plan, config = self.removal_plan()
        self.trial_route()
        owner = self.lifecycle.current_common_owner
        detail = {**owner, "base": owner["candidate"], "changed_fields": []}
        pin = {"schema": 1, "generation": owner["id"],
               "root_sha256": "c" * 64, "seal_sha256": "d" * 64,
               "candidate_sha256": owner["candidate"]}
        store = SharedApplyOperation(Path(self.temp.name) / "shared-apply")
        store._persist_record({"schema": 1, "phase": "committed",
                               "detail": detail, "manifest": pin})
        wal = store.root / "operation.json"
        def exact_image(path):
            body = path.read_bytes()
            return body, self.inode_metadata(path), path.stat().st_ctime_ns
        original_wal = exact_image(wal)
        originals = {name: exact_image(self.root / name)
                     for name in ("lua/orphan.lua", "files/fake/user_dynamic.bin")}
        original_config = exact_image(config)
        def admission():
            gate = native_lifecycle_gate("common-apply", root=store.root)
            self.assertEqual(gate["reason"], "immutable-root-preflight-required")
            if not gate["safe_to_mutate"]:
                raise tx.TransactionError(gate["reason"])
        self.lifecycle.assert_remove_trial_admitted = admission
        with self.assertRaisesRegex(tx.TransactionError, "immutable-root-preflight-required"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual((self.lifecycle.stops, self.lifecycle.starts), (0, 0))
        self.assertTrue(self.lifecycle.running)
        self.assertEqual(exact_image(wal), original_wal)
        self.assertEqual(exact_image(config), original_config)
        self.assertEqual({name: exact_image(self.root / name)
                          for name in originals}, originals)
        self.assertFalse((self.state / "transaction").exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())

    def test_remove_refuses_missing_trial_admission_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        del self.lifecycle.assert_remove_trial_admitted
        with self.assertRaisesRegex(tx.TransactionError, "trial admission route"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual((self.lifecycle.stops, self.lifecycle.starts), (0, 0))
        self.assertFalse((self.state / "transaction").exists())

    def test_remove_admission_rechecked_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        calls = []
        def admission():
            calls.append(True)
            if len(calls) == 2:
                raise tx.TransactionError("admission changed")
        self.lifecycle.assert_remove_trial_admitted = admission
        with self.assertRaisesRegex(tx.TransactionError, "admission changed"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(len(calls), 2)
        self.assertEqual((self.lifecycle.stops, self.lifecycle.starts), (0, 0))
        self.assertTrue(self.lifecycle.running)
        self.assertFalse((self.state / "transaction").exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())

    def test_quarantined_trial_attests_exact_head_and_original_inodes(self):
        plan, config = self.removal_plan()
        self.trial_route()
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config,
                acceptance_fault="interrupt-after-quarantine")
        witness = tx.attest_quarantined_remove_trial(self.root, self.state)
        self.assertEqual(witness["owner"], self.lifecycle.current_common_owner)
        self.assertEqual(set(witness["upstream"]), {"lua/native.lua", "files/fake/native.bin"})
        q = self.root / tx.QUARANTINE_NAME
        journal_path = self.state / "transaction/journal.json"
        original = journal_path.read_bytes()
        source = q / "lua/orphan.lua"
        foreign = self.root / "lua/foreign.lua"
        foreign.write_bytes(b"foreign")
        with self.assertRaisesRegex(tx.TransactionError, "exact upstream"):
            tx.attest_quarantined_remove_trial(self.root, self.state)
        foreign.unlink()
        for phase in ("stopping", "publishing", "committing"):
            data = json.loads(original)
            data["phase"] = phase
            journal_path.write_text(json.dumps(data))
            with self.assertRaisesRegex(tx.TransactionError, "restarting journal"):
                tx.attest_quarantined_remove_trial(self.root, self.state)
        journal_path.write_bytes(original)
        self.assertEqual(tx.attest_quarantined_remove_trial(self.root, self.state), witness)
        replacement = source.with_name("replacement.tmp")
        replacement.write_bytes(source.read_bytes())
        os.replace(replacement, source)
        with self.assertRaisesRegex(tx.TransactionError, "quarantine inode changed"):
            tx.attest_quarantined_remove_trial(self.root, self.state)
        self.assertTrue(journal_path.exists())
        self.assertFalse(self.lifecycle.running)
        self.assertEqual(self.lifecycle.starts, 0)


    def test_auto_remove_inode_return_keeps_original_journal_and_resumes(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config)
        original=tx.begin_remove_rollback(self.root,self.state)
        journal_path=self.state/"transaction/journal.json"
        pinned=journal_path.read_bytes()
        q=self.root/tx.QUARANTINE_NAME
        old_inodes={name:(q/name).stat().st_ino for name in original["locations"]}
        with self.assertRaisesRegex(tx.TransactionError,"restored-tree proof"):
            tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:False)
        self.assertEqual(tx.attest_remove_rollback_resources(self.root,self.state),original)
        move=os.replace
        calls=[]
        def interrupted(src,dst):
            move(src,dst)
            calls.append((src,dst))
            if len(calls)==1:
                raise KeyboardInterrupt()
        with patch.object(tx.os,"replace",side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:True)
        split=tx.attest_remove_rollback_resources(self.root,self.state)
        self.assertEqual(set(split["locations"].values()),{"live","quarantine"})
        with self.assertRaises(tx.TransactionError):
            tx.attest_auto_remove_returned_resources(self.root,self.state)
        self.assertEqual(journal_path.read_bytes(),pinned)
        with self.assertRaisesRegex(tx.TransactionError,"witness changed"):
            tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:True)
        returned=tx._return_auto_remove_inodes(self.root,self.state,split,attest=lambda:True)
        self.assertEqual(set(returned["locations"].values()),{"live"})
        self.assertEqual({name:(self.root/name).stat().st_ino for name in old_inodes},old_inodes)
        self.assertEqual(journal_path.read_bytes(),pinned)
        self.assertEqual(tx._return_auto_remove_inodes(self.root,self.state,returned,attest=lambda:True),returned)
        with patch.object(tx,"_restore_remove",side_effect=AssertionError("read-only rename")), \
                patch.object(tx,"_sync_dir",side_effect=AssertionError("read-only sync")):
            self.assertEqual(tx.attest_auto_remove_returned_resources(self.root,self.state),returned)
        self.assertFalse(self.lifecycle.running)
        self.assertEqual(self.lifecycle.starts,0)
        self.assertTrue(q.is_dir())
        metadata=self.state/"installed.json"
        raw=metadata.read_bytes() if metadata.exists() else None
        metadata.write_bytes(b"foreign")
        with self.assertRaisesRegex(tx.TransactionError,"metadata"):
            tx._return_auto_remove_inodes(self.root,self.state,returned,attest=lambda:True)
        if raw is None:
            metadata.unlink()
        else:
            metadata.write_bytes(raw)
        self.assertEqual(journal_path.read_bytes(),pinned)

    def test_auto_remove_recover_cannot_fall_through(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config)
        original=tx.begin_remove_rollback(self.root,self.state)
        returned=tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:True)
        old=returned["owner"]; trial=returned["journal"]["trial_binding"]["owner"]
        fresh=next(ch*32 for ch in "abc" if ch*32 not in (old["id"],trial["id"]))
        owner={"id":fresh,"page":"strategies","candidate":old["candidate"]}
        pending={"phase":"auto-remove-recovery-epoch-finalizing","detail":owner,
            "manifest":{"seal_sha256":"a"*64},"auto_remove_recovery":{}}
        terminal={k:v for k,v in pending.items() if k!="auto_remove_recovery"}
        terminal["phase"]="committed"
        def digest(value):
            return tx.sha256((json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode())
        pin={"owner":owner,"seal_sha256":"a"*64,"pending_wal_sha256":digest(pending),
            "committed_wal_sha256":digest(terminal),"pending_record":pending}
        witness=tx._pin_auto_remove_recovery_handoff(self.root,self.state,pin=pin,attest=lambda:True)
        work=self.state/"transaction"
        raw=(work/"journal.json").read_bytes()
        for result in ("NOT_APPLICABLE","RESTORED","unknown"):
            calls=[]
            def refuse(old):
                calls.append(old)
                return result
            self.lifecycle.recover_auto_remove_native_common_apply=refuse
            with self.assertRaises(tx.TransactionError):
                tx.recover(self.root,self.state,self.lifecycle)
            self.assertEqual(calls,[witness["owner"]])
            self.assertEqual((work/"journal.json").read_bytes(),raw)
            self.assertEqual(self.lifecycle.starts,0)
        def finish(old):
            self.assertEqual(old,witness["owner"])
            return tx._finish_auto_remove_recovery_handoff(self.root,self.state,
                witness=witness,attest=lambda:True)
        self.lifecycle.recover_auto_remove_native_common_apply=finish
        self.assertEqual(tx.recover(self.root,self.state,self.lifecycle),"RESTORED")
        self.assertFalse(work.exists())
        self.assertEqual(self.lifecycle.starts,0)

    def test_auto_remove_returned_resource_completion(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config)
        original=tx.begin_remove_rollback(self.root,self.state)
        returned=tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:True)
        old=returned["owner"]
        trial=returned["journal"]["trial_binding"]["owner"]
        fresh=next(ch*32 for ch in "abc" if ch*32 not in (old["id"],trial["id"]))
        owner={"id":fresh,"page":"strategies","candidate":old["candidate"]}
        # Resource-only fixture: full WAL schema is qualified by native coordinator tests.
        pending={"phase":"auto-remove-recovery-epoch-finalizing","detail":owner,
                 "manifest":{"seal_sha256":"a"*64},"auto_remove_recovery":{}}
        terminal={key:value for key,value in pending.items() if key!="auto_remove_recovery"}
        terminal["phase"]="committed"
        def digest(value):
            return tx.sha256((json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode())
        pin={"owner":owner,"seal_sha256":"a"*64,"pending_wal_sha256":digest(pending),
             "committed_wal_sha256":digest(terminal),"pending_record":pending}
        for bad in ({**pin,"pending_record":{**pending,"phase":"committed"}},
                    {**pin,"pending_wal_sha256":"0"*64},
                    {**pin,"committed_wal_sha256":"0"*64},
                    {**pin,"pending_record":{**pending,"large":"x"*8192}}):
            with self.assertRaises(tx.TransactionError):
                tx._pin_auto_remove_recovery_handoff(self.root,self.state,pin=bad,attest=lambda:True)
        witness=tx._pin_auto_remove_recovery_handoff(self.root,self.state,pin=pin,attest=lambda:True)
        work=self.state/"transaction"
        journal=(work/"journal.json").read_bytes()
        metadata=self.state/"installed.json"
        raw=metadata.read_bytes() if metadata.exists() else None
        inodes={name:tx._remove_inode(self.root/name) for name in witness["locations"]}
        q=self.root/tx.QUARANTINE_NAME
        retired=self.state/(".retired-remove-"+fresh)
        def finish(attest=lambda:True):
            return tx._finish_auto_remove_recovery_handoff(self.root,self.state,
                witness=witness,attest=attest)
        with self.assertRaises(tx.TransactionError):
            finish(lambda:False)
        self.assertTrue(q.is_dir())
        retired.mkdir()
        with self.assertRaises(tx.TransactionError):
            finish()
        retired.rmdir()
        with patch.object(tx.os,"replace",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                finish()
        self.assertFalse(q.exists())
        self.assertEqual((work/"journal.json").read_bytes(),journal)
        self.assertEqual(tx.attest_auto_remove_returned_resources(self.root,self.state),witness)
        self.assertEqual(finish(),"RESTORED")
        self.assertFalse(work.exists())
        self.assertFalse(retired.exists())
        self.assertEqual({name:tx._remove_inode(self.root/name) for name in inodes},inodes)
        self.assertEqual(metadata.read_bytes() if metadata.exists() else None,raw)
        self.assertFalse(self.lifecycle.running)
        self.assertEqual(self.lifecycle.starts,0)
        with self.assertRaises(tx.TransactionError):
            finish()

    def test_auto_remove_cold_successor_pin(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config)
        original=tx.begin_remove_rollback(self.root,self.state)
        returned=tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:True)
        old=returned["owner"]
        trial=returned["journal"]["trial_binding"]["owner"]
        fresh=next(ch*32 for ch in "abc" if ch*32 not in (old["id"],trial["id"]))
        owner={"id":fresh,"page":"strategies","candidate":old["candidate"]}
        # Resource-only fixture: full WAL schema is qualified by native coordinator tests.
        pending={"phase":"auto-remove-recovery-epoch-finalizing","detail":owner,
                 "manifest":{"seal_sha256":"a"*64},"auto_remove_recovery":{}}
        terminal={key:value for key,value in pending.items() if key!="auto_remove_recovery"}
        terminal["phase"]="committed"
        def digest(value):
            return tx.sha256((json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode())
        pin={"owner":owner,"seal_sha256":"a"*64,"pending_wal_sha256":digest(pending),
             "committed_wal_sha256":digest(terminal),"pending_record":pending}
        for bad in ({**pin,"pending_record":{**pending,"phase":"committed"}},
                    {**pin,"pending_wal_sha256":"0"*64},
                    {**pin,"committed_wal_sha256":"0"*64},
                    {**pin,"pending_record":{**pending,"large":"x"*8192}}):
            with self.assertRaises(tx.TransactionError):
                tx._pin_auto_remove_recovery_handoff(self.root,self.state,pin=bad,attest=lambda:True)
        witness=tx._pin_auto_remove_recovery_handoff(self.root,self.state,pin=pin,attest=lambda:True)
        work=self.state/"transaction"
        path=work/"journal.json"
        original_bytes=path.read_bytes()
        next_id=next(ch*32 for ch in "def" if ch*32 not in (old["id"],trial["id"],fresh))
        selected={"owner":{"id":next_id,"page":"strategies","candidate":old["candidate"]},
                  "seal_sha256":"b"*64,"prior_wal_sha256":pin["committed_wal_sha256"],
                  "retired_tree_sha256":"c"*64,"managed":[["managed/hostlist-youtube.txt","d"*64],
                    ["managed/hostlist-user.txt","e"*64]]}
        def select(value=selected,attest=lambda:True):
            return tx._pin_auto_remove_cold_successor(self.root,self.state,pin=value,attest=attest)
        for bad in ({**selected,"prior_wal_sha256":"0"*64},
                    {**selected,"owner":owner},{**selected,"managed":[]},
                    {**selected,"seal_sha256":"invalid"}):
            with self.assertRaises(tx.TransactionError):
                select(bad)
        with self.assertRaises(tx.TransactionError):
            select(attest=lambda:False)
        self.assertEqual(path.read_bytes(),original_bytes)
        # Cut after publication but before its readback: exact retry only.
        calls=[]
        def interrupted():
            calls.append(1)
            if len(calls)>1:
                raise KeyboardInterrupt()
            return True
        with self.assertRaises(KeyboardInterrupt):
            select(attest=interrupted)
        pinned=path.read_bytes()
        with patch.object(tx,"_json_write",side_effect=AssertionError("repeated write")):
            result=select()
        self.assertEqual(result,{**witness,"journal":{**witness["journal"],
            "auto_remove_cold_successor":selected}})
        self.assertEqual(path.read_bytes(),pinned)
        with self.assertRaises(tx.TransactionError):
            select({**selected,"seal_sha256":"f"*64})
        with self.assertRaises(tx.TransactionError):
            tx._finish_auto_remove_recovery_handoff(self.root,self.state,
                witness=result,attest=lambda:True)
        with self.assertRaisesRegex(tx.TransactionError,"AUTO_REMOVE_RECOVERY_HANDOFF_PENDING"):
            tx.recover(self.root,self.state,self.lifecycle)
        self.assertEqual(path.read_bytes(),pinned)
        self.assertEqual(self.lifecycle.starts,0)
        self.assertFalse(self.lifecycle.running)


    def test_auto_remove_cold_completed_archive(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config)
        original=tx.begin_remove_rollback(self.root,self.state)
        returned=tx._return_auto_remove_inodes(self.root,self.state,original,attest=lambda:True)
        old=returned["owner"]
        trial=returned["journal"]["trial_binding"]["owner"]
        ids=[ch*32 for ch in "0123456789abcdef" if ch*32 not in (old["id"],trial["id"])]
        owner=lambda ident: {"id":ident,"page":"strategies","candidate":old["candidate"]}
        def digest(value):
            return tx.sha256((json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode())
        def handoff(pending,marker,strip):
            terminal={key:value for key,value in pending.items() if key not in strip}
            terminal["phase"]="committed"
            return {"owner":pending["detail"],"seal_sha256":marker,
                "pending_wal_sha256":digest(pending),"committed_wal_sha256":digest(terminal),
                "pending_record":pending}
        recovery={"phase":"auto-remove-recovery-epoch-finalizing","detail":owner(ids[0]),
            "manifest":{"seal_sha256":"a"*64},"auto_remove_recovery":{}}
        origin=handoff(recovery,"a"*64,("auto_remove_recovery",))
        tx._pin_auto_remove_recovery_handoff(self.root,self.state,pin=origin,attest=lambda:True)
        def select(ident,prior):
            return {"owner":owner(ident),"seal_sha256":"b"*64,
                "prior_wal_sha256":prior["committed_wal_sha256"],"retired_tree_sha256":"c"*64,
                "managed":[["managed/hostlist-youtube.txt","d"*64],["managed/hostlist-user.txt","e"*64]]}
        def outcome(selected,prior,success):
            value={"phase":"auto-remove-cold-epoch-finalizing" if success else "auto-remove-cold-failed",
                "detail":selected["owner"],"manifest":{"seal_sha256":selected["seal_sha256"]},
                "previous":prior["pending_record"]["detail"],
                "previous_manifest":prior["pending_record"]["manifest"],
                "auto_remove_cold_successor":selected,
                "auto_remove_cold_activation":{"launch_claimed":True}}
            if success:
                value["auto_remove_cold_staged"]={}
            return value
        first=select(ids[1],origin)
        tx._pin_auto_remove_cold_successor(self.root,self.state,pin=first,attest=lambda:True)
        failed=outcome(first,origin,False)
        second=select(ids[2],origin)
        tx._pin_auto_remove_cold_retry(self.root,self.state,failed=failed,pin=second,attest=lambda:True)
        strip=("auto_remove_cold_successor","auto_remove_cold_activation","auto_remove_cold_staged")
        final=handoff(outcome(second,origin,True),"b"*64,strip)
        before=tx._pin_auto_remove_cold_handoff(self.root,self.state,pin=final,attest=lambda:True)
        cycle={"handoff":final,"failures":[failed]}
        fresh=select(ids[3],final)
        path=self.state/"transaction/journal.json"
        raw=path.read_bytes()
        original_config=config.read_bytes()
        metadata=self.state/"installed.json"
        installed=metadata.read_bytes() if metadata.exists() else None
        inodes={name:tx._remove_inode(self.root/name) for name in before["locations"]}
        def advance(completed=cycle,pin=fresh,attest=lambda:True):
            return tx._pin_auto_remove_cold_after_terminal(self.root,self.state,
                completed=completed,pin=pin,attest=attest)
        for bad in (old["id"],trial["id"],*ids[:3]):
            with self.assertRaises(tx.TransactionError):
                advance(pin=select(bad,final))
        for bad in ({**cycle,"failures":[]},{**cycle,"handoff":{**final,"committed_wal_sha256":"0"*64}}):
            with self.assertRaises(tx.TransactionError):
                advance(completed=bad)
        with self.assertRaises(tx.TransactionError):
            advance(pin=select(ids[3],origin))
        with self.assertRaises(tx.TransactionError):
            advance(attest=lambda:False)
        with patch.object(tx,"_json_write",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                advance()
        self.assertEqual(path.read_bytes(),raw)
        # Interruption after durable archive and selection: exact retry, no write.
        calls=[]
        def interrupted():
            calls.append(1)
            if len(calls)>1:
                raise KeyboardInterrupt()
            return True
        with self.assertRaises(KeyboardInterrupt):
            advance(attest=interrupted)
        pinned=path.read_bytes()
        with patch.object(tx,"_json_write",side_effect=AssertionError("repeated write")):
            after=advance()
        self.assertEqual(after["journal"]["auto_remove_cold_completed"],[cycle])
        self.assertEqual(after["journal"]["auto_remove_handoff"],origin)
        self.assertEqual(after["journal"]["auto_remove_cold_successor"],fresh)
        self.assertNotIn("auto_remove_cold_failures",after["journal"])
        self.assertNotIn("auto_remove_cold_handoff",after["journal"])
        with self.assertRaises(tx.TransactionError):
            advance(pin=select(ids[4],final))
        self.assertEqual(path.read_bytes(),pinned)
        # A second successful cycle retains all earlier consumed identities.
        final2=handoff(outcome(fresh,final,True),"b"*64,strip)
        tx._pin_auto_remove_cold_handoff(self.root,self.state,pin=final2,attest=lambda:True)
        cycle2={"handoff":final2,"failures":[]}
        for bad in ids[:4]:
            with self.assertRaises(tx.TransactionError):
                advance(cycle2,select(bad,final2))
        newest=advance(cycle2,select(ids[4],final2))
        self.assertEqual(newest["journal"]["auto_remove_cold_completed"],[cycle,cycle2])
        self.assertEqual(tx.attest_auto_remove_returned_resources(self.root,self.state),newest)
        # A mutated archive is never accepted by the ordinary resource reader.
        corrupt=json.loads(path.read_bytes())
        corrupt["auto_remove_cold_completed"][0]["failures"].append(failed)
        tx._json_write(path,corrupt)
        with self.assertRaises(tx.TransactionError):
            tx.attest_auto_remove_returned_resources(self.root,self.state)
        tx._json_write(path,newest["journal"])
        self.assertEqual({name:tx._remove_inode(self.root/name) for name in inodes},inodes)
        self.assertEqual(config.read_bytes(),original_config)
        self.assertEqual(metadata.read_bytes() if metadata.exists() else None,installed)
        self.assertFalse(self.lifecycle.running)
        self.assertEqual(self.lifecycle.starts,0)
        with self.assertRaisesRegex(tx.TransactionError,"AUTO_REMOVE_RECOVERY_HANDOFF_PENDING"):
            tx.recover(self.root,self.state,self.lifecycle)

    def test_pinned_remove_rollback_resumes_partial_inode_return(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config)
        original = tx.attest_quarantined_remove_trial(self.root,self.state)
        q = self.root / tx.QUARANTINE_NAME
        journal_path = self.state / "transaction/journal.json"
        rollback = tx.begin_remove_rollback(self.root,self.state)
        self.assertEqual(rollback["journal"],{**original["journal"],"rollback_intent":True})
        self.assertEqual(set(rollback["locations"].values()),{"quarantine"})
        pinned = journal_path.read_bytes()
        self.assertEqual(tx.begin_remove_rollback(self.root,self.state),rollback)
        self.assertEqual(journal_path.read_bytes(),pinned)
        with self.assertRaisesRegex(tx.TransactionError,"restarting journal"):
            tx.attest_quarantined_remove_trial(self.root,self.state)
        data = rollback["journal"]
        with self.assertRaisesRegex(tx.TransactionError,"rollback already selected"):
            tx._write_remove_phase(self.state/"transaction","committing",data["previous"],
                data["source_commit"],data["native_owner"],data["original_inodes"],
                new_owner=data["trial_binding"]["owner"],trial_binding=data["trial_binding"])
        self.assertEqual(journal_path.read_bytes(),pinned)
        # Real reverse rename prefix, with actual original file inode.
        name="lua/orphan.lua"
        target=self.root/name
        inode=(q/name).stat().st_ino
        os.replace(q/name,target)
        split=tx.attest_remove_rollback_resources(self.root,self.state)
        self.assertEqual(split["locations"][name],"live")
        self.assertEqual(split["locations"]["files/fake/user_dynamic.bin"],"quarantine")
        with self.assertRaisesRegex(tx.TransactionError,"location mismatch"):
            tx.attest_remove_rollback_resources(self.root,self.state,restored=True)
        self.assertEqual(tx.recover(self.root,self.state,self.lifecycle),"RESTORED")
        self.assertEqual(target.stat().st_ino,inode)
        self.assertEqual(self.lifecycle.current_common_owner,original["owner"])
        self.assertFalse(journal_path.exists())

    def test_rollback_rejects_foreign_or_missing_original_before_native_action(self):
        for fault in ("foreign","missing","copy","duplicate"):
            with self.subTest(fault=fault):
                plan,config=self.removal_plan()
                self.trial_route(crash=True)
                with self.assertRaises(KeyboardInterrupt):
                    tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                        self.root,self.state,self.lifecycle,config=config)
                tx.begin_remove_rollback(self.root,self.state)
                journal=self.state/"transaction/journal.json"
                before=journal.read_bytes()
                q=self.root/tx.QUARANTINE_NAME
                source=q/"lua/orphan.lua"
                target=self.root/"lua/orphan.lua"
                original=source.read_bytes()
                # Move original inode aside without destroying it so each
                # negative fixture can then use genuine recovery.
                hold=self.root/"original-hold"
                foreign=self.root/"lua/foreign.lua"
                if fault=="foreign": foreign.write_bytes(b"foreign")
                elif fault=="duplicate": target.write_bytes(original)
                else:
                    os.replace(source,hold)
                    if fault=="copy": source.write_bytes(original)
                stops,starts=self.lifecycle.stops,self.lifecycle.starts
                with self.assertRaisesRegex(tx.TransactionError,"RESTORE_FAILED"):
                    tx.recover(self.root,self.state,self.lifecycle)
                self.assertEqual(journal.read_bytes(),before)
                self.assertEqual((self.lifecycle.stops,self.lifecycle.starts),(stops,starts))
                if fault=="foreign": foreign.unlink()
                elif fault=="duplicate": target.unlink()
                else:
                    if source.exists(): source.unlink()
                    os.replace(hold,source)
                self.assertEqual(tx.recover(self.root,self.state,self.lifecycle),"RESTORED")

    def test_remove_trial_binding_once_and_exact_saved_config(self):
        plan, config = self.removal_plan()
        self.trial_route()
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root, self.state,
                self.lifecycle, config=config, acceptance_fault="interrupt-after-quarantine")
        old = self.lifecycle.current_common_owner
        journal = self.state / "transaction/journal.json"
        before = journal.read_bytes()
        binding = {"owner": {"id": "c"*32, "page": "strategies", "candidate": old["candidate"]},
                   "seal_sha256": "e"*64}
        for bad in (
            {**binding, "owner": {**binding["owner"], "id": old["id"]}},
            {**binding, "owner": {**binding["owner"], "candidate": "f"*64}},
            {**binding, "owner": {**binding["owner"], "page": "voice"}},
            {**binding, "seal_sha256": "invalid"},
        ):
            with self.assertRaises(tx.TransactionError):
                tx.pin_remove_trial(self.root, self.state, owner=old, binding=bad,
                                    attest=lambda: True)
            self.assertEqual(journal.read_bytes(), before)
        with self.assertRaisesRegex(tx.TransactionError, "admission refused"):
            tx.pin_remove_trial(self.root, self.state, owner=old, binding=binding,
                                attest=lambda: False)
        self.assertEqual(journal.read_bytes(), before)
        self.assertEqual(tx.pin_remove_trial(self.root, self.state, owner=old, binding=binding,
                                             attest=lambda: True), binding)
        pinned = journal.read_bytes()
        for other in (binding, {**binding, "owner": {**binding["owner"], "id": "d"*32}}):
            with self.assertRaisesRegex(tx.TransactionError, "admission refused"):
                tx.pin_remove_trial(self.root, self.state, owner=old, binding=other,
                                    attest=lambda: True)
            self.assertEqual(journal.read_bytes(), pinned)
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "RESTORED")
        self.assertEqual(self.lifecycle.current_common_owner, old)

    def test_remove_foreign_success_receipt_or_owner_never_commits(self):
        for mismatch in ("receipt", "owner"):
            with self.subTest(mismatch=mismatch):
                plan, config = self.removal_plan()
                self.trial_route()
                original = self.lifecycle.start_trial_native_common_apply
                def foreign():
                    result = original()
                    if mismatch == "owner":
                        self.lifecycle.current_common_owner["id"] = "d"*32
                        return result
                    return "d"*32
                self.lifecycle.start_trial_native_common_apply = foreign
                with self.assertRaisesRegex(tx.TransactionError, "REMOVE_FAILED_RESTORED"):
                    tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                                                self.root, self.state, self.lifecycle,
                                                config=config)
                self.assertEqual(self.lifecycle.current_common_owner["id"], "a"*32)
                self.assertTrue((self.root / "lua/orphan.lua").is_file())
                self.assertFalse((self.state / "transaction").exists())

    def test_remove_native_trial_exact_upstream_success(self):
        plan, config = self.removal_plan()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "installed.json").write_text(json.dumps({
            "schema": 1, "files": {
                "files/fake/user_dynamic.bin": tx.sha256(b"unmanaged existing bytes")
            }
        }))
        plan, config = self.removal_plan()
        self.trial_route()
        result = tx.remove_with_native_trial(
            plan["witness"]["inventory_sha256"], self.root,
            self.state, self.lifecycle, config=config)
        self.assertEqual(result["status"], "REMOVED")
        self.assertEqual(result["removed"], 2)
        self.assertEqual(self.lifecycle.stops, 1)
        self.assertEqual(self.lifecycle.starts, 1)
        self.assertFalse((self.state / "installed.json").exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())
        self.assertFalse((self.state / "transaction").exists())
        self.assertFalse((self.root / "lua/orphan.lua").exists())
        self.assertFalse((self.root / "files/fake/user_dynamic.bin").exists())

    def test_remove_forced_live_failure_returns_old_native_owner(self):
        self.set_distinct_resource_metadata()
        plan, config = self.removal_plan()
        self.trial_route()
        original = {name: self.inode_metadata(self.root / name) for name
                    in ("lua/orphan.lua", "files/fake/user_dynamic.bin")}
        with self.assertRaisesRegex(tx.TransactionError, "REMOVE_FAILED_RESTORED"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root, self.state,
                self.lifecycle, config=config,
                acceptance_fault="fail-after-quarantine")
        self.assertEqual(self.lifecycle.native_restore_calls, 1)
        self.assertEqual(self.lifecycle.current_common_owner["id"], "a"*32)
        for name, identity in original.items():
            self.assertEqual(self.inode_metadata(self.root / name), identity)
        self.assertFalse((self.state / "transaction").exists())

    def test_remove_owner_interrupt_uses_same_cold_recovery(self):
        plan, config = self.removal_plan()
        self.trial_route()
        with self.assertRaisesRegex(KeyboardInterrupt, "INTERRUPTED"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root, self.state,
                self.lifecycle, config=config,
                acceptance_fault="interrupt-after-quarantine")
        journal = self.state / "transaction/journal.json"
        self.assertEqual(json.loads(journal.read_text())["phase"], "restarting")
        self.assertFalse(self.lifecycle.running)
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "RESTORED")
        self.assertEqual(self.lifecycle.current_common_owner["id"], "a"*32)
        self.assertTrue(self.lifecycle.running)
        self.assertFalse(journal.exists())

    def test_auto_remove_early_rollback_preserves_original_inode_and_selection(self):
        plan, config = self.removal_plan()
        self.trial_route()
        self.lifecycle.current_common_owner["page"] = "strategies"
        old = copy.deepcopy(self.lifecycle.current_common_owner)
        original = (self.root / "lua/orphan.lua").stat()
        with self.assertRaisesRegex(KeyboardInterrupt, "INTERRUPTED"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root, self.state,
                self.lifecycle, config=config,
                acceptance_fault="interrupt-after-quarantine")
        record = {"phase":"committed","detail":old,
                  "manifest":{"schema":2,"seal_sha256":"a"*64}}
        before = tx._pin_auto_remove_early_base(
            self.root,self.state,record=record,attest=lambda:True)
        journal = self.state / "transaction/journal.json"
        self.assertEqual(json.loads(journal.read_text()),before["journal"])
        self.assertFalse((self.root / "lua/orphan.lua").exists())
        returned = tx._return_auto_remove_inodes(
            self.root,self.state,before,attest=lambda:True)
        self.assertEqual((self.root / "lua/orphan.lua").stat().st_ino,original.st_ino)
        self.assertEqual(tx._pin_auto_remove_early_base(
            self.root,self.state,record=record,attest=lambda:True),returned)
        pin = {"owner":{**old,"id":"d"*32},"seal_sha256":"5"*64,
               "prior_wal_sha256":before["journal"]["auto_remove_early_base"]["wal_sha256"],
               "retired_tree_sha256":"6"*64,
               "managed":[["managed/hostlist-youtube.txt","1"*64],
                          ["managed/hostlist-user.txt","2"*64]]}
        selected = tx._pin_auto_remove_cold_successor(
            self.root,self.state,pin=pin,attest=lambda:True)
        self.assertEqual(tx._pin_auto_remove_cold_successor(
            self.root,self.state,pin=pin,attest=lambda:True),selected)
        self.assertEqual(json.loads(journal.read_text()),selected["journal"])
        self.assertFalse(self.lifecycle.running)

    def test_remove_owner_commit_interrupt_after_real_inode_unlink(self):
        """R4 uses a real first committed unlink, not patched cleanup."""
        plan, config = self.removal_plan()
        self.trial_route()
        with self.assertRaisesRegex(KeyboardInterrupt, "AFTER_FIRST_COMMITTED_INODE"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root, self.state,
                self.lifecycle, config=config,
                acceptance_fault="interrupt-after-first-committed-inode")
        journal = self.state / "transaction/journal.json"
        receipt = json.loads(journal.read_text())
        self.assertEqual(receipt["phase"], "committing")
        self.assertEqual(receipt["new_native_owner"]["id"], "c"*32)
        self.assertEqual(receipt["trial_binding"]["owner"], receipt["new_native_owner"])
        q = self.root / tx.QUARANTINE_NAME
        self.assertFalse((q / "files/fake/user_dynamic.bin").exists())
        self.assertTrue((q / "lua/orphan.lua").is_file())
        self.assertFalse((self.state / "installed.json").exists())
        self.assertTrue(self.lifecycle.running)
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "REMOVED")
        self.assertEqual(self.lifecycle.current_common_owner["id"], "c"*32)
        self.assertFalse(journal.exists())
        self.assertFalse(q.exists())
        self.assertEqual(getattr(self.lifecycle, "native_restore_calls", 0), 0)

    def test_auto_remove_committing_cold_successor_preserves_forward_decision(self):
        plan, config = self.removal_plan()
        self.trial_route(old_page="strategies")
        with self.assertRaisesRegex(KeyboardInterrupt,"AFTER_FIRST_COMMITTED_INODE"):
            tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                self.root,self.state,self.lifecycle,config=config,
                acceptance_fault="interrupt-after-first-committed-inode")
        work=self.state/"transaction"
        initial=tx.attest_auto_remove_forward_resources(self.root,self.state,initial=True)
        journal=initial["journal"]
        old,new=journal["native_owner"],journal["new_native_owner"]
        record={"phase":"committed","detail":{**new,"base":new["candidate"],"changed_fields":[]},
                "previous":old,"manifest":{"schema":2,"seal_sha256":journal["trial_binding"]["seal_sha256"]},
                "previous_manifest":{"schema":2}}
        pinned=tx._pin_auto_remove_forward_base(self.root,self.state,record=record,attest=lambda:True)
        self.assertEqual(pinned["journal"]["phase"],"committing")
        self.assertNotIn("rollback_intent",pinned["journal"])
        selected={"owner":{**new,"id":"d"*32},"seal_sha256":"5"*64,
            "prior_wal_sha256":pinned["journal"]["auto_remove_forward_base"]["wal_sha256"],
            "retired_tree_sha256":"6"*64,
            "managed":[["managed/hostlist-youtube.txt","1"*64],["managed/hostlist-user.txt","2"*64]]}
        witness=tx._pin_auto_remove_cold_successor(self.root,self.state,pin=selected,attest=lambda:True)
        pending={"phase":"auto-remove-cold-epoch-finalizing","detail":selected["owner"],
            "manifest":{"seal_sha256":selected["seal_sha256"]},
            "auto_remove_cold_successor":selected,"auto_remove_cold_activation":{"launch_claimed":True},
            "auto_remove_cold_staged":{}}
        terminal={k:v for k,v in pending.items() if k not in
            ("auto_remove_cold_successor","auto_remove_cold_activation","auto_remove_cold_staged")}
        terminal["phase"]="committed"
        def digest(value):
            return tx.sha256((json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode())
        handoff={"owner":selected["owner"],"seal_sha256":selected["seal_sha256"],
                 "pending_wal_sha256":digest(pending),"committed_wal_sha256":digest(terminal),
                 "pending_record":pending}
        witness=tx._pin_auto_remove_cold_handoff(self.root,self.state,pin=handoff,attest=lambda:True)
        with self.assertRaises(tx.TransactionError):
            tx._return_auto_remove_inodes(self.root,self.state,witness,attest=lambda:True)
        def finish(owner):
            self.assertEqual(owner,old)
            return tx._finish_auto_remove_recovery_handoff(self.root,self.state,
                witness=witness,attest=lambda:True,_cold=True)
        self.lifecycle.recover_committing_auto_remove_native_common_apply=finish
        self.assertEqual(tx.recover(self.root,self.state,self.lifecycle),"REMOVED")
        self.assertFalse(work.exists())
        self.assertFalse((self.root/"lua/orphan.lua").exists())
        self.assertFalse((self.state/"installed.json").exists())
        self.assertEqual(config.read_text(),"<opnsense><saved/></opnsense>\n")

    def committed_remove_cut(self):
        """Run real fixture through new-owner commit, crash during inode deletion."""
        plan, config = self.removal_plan()
        self.trial_route()
        def cut_mid_cleanup(root, previous):
            q = root / tx.QUARANTINE_NAME
            (q / "lua/orphan.lua").unlink()
            raise KeyboardInterrupt("power cut after first inode unlinked")
        with patch.object(tx, "_clear_quarantine", cut_mid_cleanup):
            with self.assertRaises(KeyboardInterrupt):
                tx.remove_with_native_trial(
                    plan["witness"]["inventory_sha256"], self.root, self.state,
                    self.lifecycle, config=config)
        journal = self.state / "transaction/journal.json"
        data = json.loads(journal.read_text())
        self.assertEqual(data["phase"], "committing")
        self.assertEqual(data["new_native_owner"]["id"], "c"*32)
        self.assertFalse((self.root / "lua/orphan.lua").exists())
        return journal

    def test_remove_cold_commit_after_partial_deletion_finishes_forward(self):
        journal = self.committed_remove_cut()
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "REMOVED")
        self.assertEqual(self.lifecycle.current_common_owner["id"], "c"*32)
        self.assertFalse(journal.exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())
        self.assertFalse((self.root / "files/fake/user_dynamic.bin").exists())

    def test_remove_cold_commit_reboots_only_original_committed_new_owner(self):
        journal = self.committed_remove_cut()
        self.lifecycle.running = False
        original_starts = self.lifecycle.starts
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "REMOVED")
        self.assertEqual(self.lifecycle.starts, original_starts + 1)
        self.assertTrue(self.lifecycle.running)
        self.assertEqual(self.lifecycle.current_common_owner["id"], "c"*32)
        self.assertFalse(journal.exists())

    def test_remove_committing_write_receipt_lost_finishes_forward_not_rollback(self):
        plan, config = self.removal_plan()
        self.trial_route()
        write = tx._write_remove_phase
        def lost_receipt(*args, **kwargs):
            write(*args, **kwargs)
            if args[1] == "committing":
                raise OSError("simulated lost commit receipt after publication")
        with patch.object(tx, "_write_remove_phase", side_effect=lost_receipt):
            result = tx.remove_with_native_trial(plan["witness"]["inventory_sha256"],
                                                 self.root, self.state, self.lifecycle,
                                                 config=config)
        self.assertEqual(result["status"], "REMOVED")
        self.assertEqual(self.lifecycle.current_common_owner["id"], "c"*32)
        self.assertEqual(getattr(self.lifecycle, "native_restore_calls", 0), 0)
        self.assertFalse((self.state / "transaction").exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())

    def test_remove_committing_refuses_foreign_stopped_owner_before_start(self):
        journal = self.committed_remove_cut()
        self.lifecycle.running = False
        self.lifecycle.current_common_owner = {"id":"d"*32,"page":"strategies","candidate":"b"*64}
        starts = self.lifecycle.starts
        before = journal.read_bytes()
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertEqual(self.lifecycle.starts, starts)
        self.assertEqual(journal.read_bytes(), before)

    def test_remove_committing_refuses_corrupt_binding_before_cleanup(self):
        journal = self.committed_remove_cut()
        data = json.loads(journal.read_text())
        data["trial_binding"]["owner"]["id"] = "d"*32
        journal.write_text(json.dumps(data))
        before = journal.read_bytes()
        with self.assertRaisesRegex(tx.TransactionError, "trial owner mismatch"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertEqual(journal.read_bytes(), before)
        self.assertTrue((self.root / tx.QUARANTINE_NAME / "files/fake/user_dynamic.bin").is_file())

    def test_remove_committing_refuses_foreign_owner_without_destroying_evidence(self):
        journal = self.committed_remove_cut()
        self.lifecycle.current_common_owner = {
            "id": "d"*32, "page": "voice", "candidate": "b"*64}
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue(journal.exists())
        self.assertTrue((self.root / tx.QUARANTINE_NAME /
                         "files/fake/user_dynamic.bin").is_file())

    def test_remove_rejects_illegal_acceptance_fault_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route()
        with self.assertRaisesRegex(tx.TransactionError, "invalid owner-acceptance"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root, self.state,
                self.lifecycle, config=config, acceptance_fault="skip-checks")
        self.assertEqual(self.lifecycle.stops, 0)

    @staticmethod
    def inode_metadata(path):
        observed = path.lstat()
        return (observed.st_dev, observed.st_ino, observed.st_uid,
                observed.st_gid, stat.S_IMODE(observed.st_mode),
                observed.st_mtime_ns)

    def set_distinct_resource_metadata(self):
        for name, mode, timestamp in (
            ("lua/orphan.lua", 0o640, 1680000000123456789),
            ("files/fake/user_dynamic.bin", 0o600, 1690000000234567890),
        ):
            path = self.root / name
            os.chmod(path, mode)
            os.utime(path, ns=(timestamp, timestamp))

    def test_remove_native_gui_apply_failure_restores_every_byte(self):
        self.set_distinct_resource_metadata()
        plan, config = self.removal_plan()
        self.trial_route(fail=True)
        previous = {name: ((self.root / name).read_bytes(),
                           self.inode_metadata(self.root / name))
                    for name in ("lua/orphan.lua", "files/fake/user_dynamic.bin")}
        with self.assertRaisesRegex(tx.TransactionError, "REMOVE_FAILED_RESTORED"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertTrue(self.lifecycle.running)
        self.assertEqual(self.lifecycle.stops, 1)
        self.assertEqual(self.lifecycle.starts, 1)
        self.assertEqual(self.lifecycle.native_restore_calls, 1)
        for name, (data, metadata) in previous.items():
            self.assertEqual((self.root / name).read_bytes(), data)
            self.assertEqual(self.inode_metadata(self.root / name), metadata)
        self.assertFalse((self.state / "transaction").exists())
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())

    def test_remove_cold_prepared_recovery_skips_legacy_stop(self):
        plan,config=self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"],self.root,
                self.state,self.lifecycle,config=config)
        self.assertFalse(self.lifecycle.running)
        stops=self.lifecycle.stops
        observed=[]
        def prepared(owner):
            observed.append(owner)
            return True
        self.lifecycle.recover_prepared_native_common_apply=prepared
        self.assertEqual(tx.recover(self.root,self.state,self.lifecycle),"RESTORED")
        self.assertEqual(self.lifecycle.stops,stops)
        self.assertEqual(observed,[{"id":"a"*32,"page":"voice","candidate":"b"*64}])
        self.assertTrue(self.lifecycle.running)
        self.assertFalse((self.state/"transaction").exists())

    def test_remove_cold_prepared_refusal_keeps_original_journal(self):
        plan,config=self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"],self.root,
                self.state,self.lifecycle,config=config)
        before=self.lifecycle.stops
        def refuse(owner):
            raise tx.TransactionError("foreign prepared common journal")
        self.lifecycle.recover_prepared_native_common_apply=refuse
        with self.assertRaisesRegex(tx.TransactionError,"RESTORE_FAILED"):
            tx.recover(self.root,self.state,self.lifecycle)
        self.assertEqual(self.lifecycle.stops,before)
        self.assertTrue((self.state/"transaction/journal.json").exists())
        self.assertFalse((self.root/"lua/orphan.lua").exists())

    def test_remove_hard_interrupt_retains_recoverable_journal(self):
        self.set_distinct_resource_metadata()
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        original = {name: self.inode_metadata(self.root / name)
                    for name in ("lua/orphan.lua", "files/fake/user_dynamic.bin")}
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        journal = self.state / "transaction/journal.json"
        self.assertTrue(journal.is_file())
        state = json.loads(journal.read_text())
        self.assertEqual(state["native_owner"], {
            "id": "a"*32, "page": "voice", "candidate": "b"*64})
        self.assertEqual(set(state["original_inodes"]), set(original))
        self.assertTrue((self.root / tx.QUARANTINE_NAME).is_dir())
        self.assertFalse((self.root / "lua/orphan.lua").exists())
        self.assertEqual(tx.recover(self.root, self.state, self.lifecycle), "RESTORED")
        self.assertEqual(self.lifecycle.stops, 1)
        self.assertTrue((self.root / "lua/orphan.lua").is_file())
        self.assertTrue((self.root / "files/fake/user_dynamic.bin").is_file())
        for name, metadata in original.items():
            self.assertEqual(self.inode_metadata(self.root / name), metadata)
        self.assertFalse((self.root / tx.QUARANTINE_NAME).exists())
        self.assertTrue(self.lifecycle.running)

    def test_remove_missing_quarantined_inode_refuses_fake_byte_rollback(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        original = self.root / tx.QUARANTINE_NAME / "lua/orphan.lua"
        original.unlink()  # backup bytes remain, but metadata/inode are lost
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue((self.state / "transaction/journal.json").exists())
        self.assertTrue((self.state / "transaction/backup/lua/orphan.lua").is_file())
        self.assertFalse(self.lifecycle.running)

    def test_remove_replaced_identical_bytes_inode_fails_closed(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        original = self.root / tx.QUARANTINE_NAME / "lua/orphan.lua"
        body = original.read_bytes()
        replacement = original.with_name("replacement.tmp")
        replacement.write_bytes(body)
        os.replace(replacement, original)  # same SHA256, guaranteed different inode
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertTrue((self.state / "transaction/journal.json").exists())
        self.assertFalse(self.lifecycle.running)

    def test_remove_missing_original_inode_witness_refuses_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        journal = self.state / "transaction/journal.json"
        record = json.loads(journal.read_text())
        record.pop("original_inodes")
        journal.write_text(json.dumps(record))
        stops = self.lifecycle.stops
        with self.assertRaisesRegex(tx.TransactionError, "original Remove inode witnesses"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertEqual(self.lifecycle.stops, stops)
        self.assertTrue(journal.exists())

    def test_interrupted_remove_refuses_unqualified_recovery_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        # Once native common Apply is possible, it is not safe to fall back
        # to a general Start, even if extra files are recoverable.
        del self.lifecycle.restore_previous_native_common_apply
        stopped_before = self.lifecycle.stops
        with self.assertRaisesRegex(tx.TransactionError, "RESTORE_FAILED"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertEqual(self.lifecycle.stops, stopped_before)
        self.assertTrue((self.state / "transaction/journal.json").is_file())
        self.assertFalse((self.root / "lua/orphan.lua").exists())

    def test_remove_tampered_owner_blocks_recovery_before_stop(self):
        plan, config = self.removal_plan()
        self.trial_route(crash=True)
        with self.assertRaises(KeyboardInterrupt):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        journal = self.state / "transaction/journal.json"
        record = json.loads(journal.read_text())
        record["native_owner"]["candidate"] = "invalid"
        journal.write_text(json.dumps(record))
        stopped = self.lifecycle.stops
        with self.assertRaisesRegex(tx.TransactionError, "invalid previous native common owner"):
            tx.recover(self.root, self.state, self.lifecycle)
        self.assertEqual(stopped, self.lifecycle.stops)
        self.assertTrue(journal.exists())

    def test_remove_stale_confirm_refuses_without_mutation(self):
        plan, config = self.removal_plan()
        self.trial_route()
        config.write_text("<opnsense><changed/></opnsense>\n")
        with self.assertRaisesRegex(tx.TransactionError, "stale"):
            tx.remove_with_native_trial(
                plan["witness"]["inventory_sha256"], self.root,
                self.state, self.lifecycle, config=config)
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertTrue((self.root / "lua/orphan.lua").exists())
        self.assertFalse((self.state / "transaction").exists())

    def test_remove_no_extras_does_not_restart(self):
        (self.root / "lua/orphan.lua").unlink()
        (self.root / "files/fake/user_dynamic.bin").unlink()
        plan, config = self.removal_plan()
        # No-resource no-op needs no trial/rollback callback and no Stop.
        result = tx.remove_with_native_trial(
            plan["witness"]["inventory_sha256"], self.root,
            self.state, self.lifecycle, config=config)
        self.assertEqual(result["status"], "NO_EXTRA_RESOURCES")
        self.assertEqual(self.lifecycle.stops, 0)
        self.assertEqual(self.lifecycle.starts, 0)
        self.assertFalse((self.state / "transaction").exists())

    def test_second_install_still_restarts_with_exact_files(self):
        self.install()
        old_pid = self.lifecycle.pid
        second = self.install()
        self.assertEqual(second["removed"], 0)
        self.assertNotEqual(self.lifecycle.pid, old_pid)
        self.assertFalse((self.root / "lua/orphan.lua").exists())

if __name__ == "__main__":
    unittest.main()
