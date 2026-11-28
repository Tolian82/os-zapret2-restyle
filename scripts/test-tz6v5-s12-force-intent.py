#!/usr/bin/env python3
"""S12-B2b source-only force intent: never a signal or public --force."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

BACKEND = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
from shared_apply_operation import (SharedApplyOperation, SharedOperationError,
                                   _validate_record, native_lifecycle_gate,
                                   native_committed_owner_witness)


def original():
    ident = "a" * 32
    detail = {"id": ident, "page": "strategies", "base": "b" * 64,
              "candidate": "c" * 64, "changed_fields": []}
    return {"schema": 1, "phase": "committed", "detail": detail,
            "manifest": {"schema": 2, "generation": ident, "root_sha256": "d" * 64,
                         "seal_sha256": "e" * 64, "candidate_sha256": "c" * 64}}


def intent():
    return {"schema": 1, "stage": "intent", "operation_id": "a" * 32,
            "candidate_sha256": "c" * 64, "pid": 23456,
            "started": "Sat Nov 28 22:00:01 2026",
            "argv_sha256": "f" * 64, "epoch_sha256": "1" * 64,
            "observed_at": "2026-11-28T19:00:04Z"}


class ForceIntentTests(unittest.TestCase):
    def test_single_original_journal_fsynced_record(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SharedApplyOperation(Path(directory) / "journal")
            before = original()
            store._persist_record(before)
            old_bytes = (store.root / "operation.json").read_bytes()
            record = {**before, "stop_force": intent()}
            store._persist_record(record)
            self.assertEqual(store.read(), record)
            self.assertNotEqual((store.root / "operation.json").read_bytes(), old_bytes)
            self.assertEqual({p.name for p in store.root.iterdir()}, {"operation.json"})

    def test_unsafe_or_ambiguous_intent_refused(self):
        valid = {**original(), "stop_force": intent()}
        self.assertEqual(_validate_record(valid), valid)
        for name, value in [
            ("pid", True), ("pid", 1), ("pid", -1), ("pid", 10**9),
            ("operation_id", "b" * 32), ("candidate_sha256", "d" * 64),
            ("started", "bad" + chr(10) + "process"), ("started", "x" * 81),
            ("argv_sha256", "a" * 63), ("epoch_sha256", "not-sha"),
            ("stage", "signal-authorized"), ("observed_at", "bad")
        ]:
            with self.subTest(name=name, value=value):
                changed = deepcopy(valid)
                changed["stop_force"][name] = value
                with self.assertRaises(SharedOperationError):
                    _validate_record(changed)
        for fn in [
            lambda x: x.update(phase="restored"),
            lambda x: x.update(phase="activating"),
            lambda x: x["manifest"].update(schema=1),
            lambda x: x.update(found={}),
            lambda x: x.update(failure={}),
            lambda x: x["stop_force"].update(extra=True),
            lambda x: x["stop_force"].pop("epoch_sha256"),
        ]:
            changed = deepcopy(valid)
            fn(changed)
            with self.assertRaises(SharedOperationError):
                _validate_record(changed)

    def test_incomplete_force_intent_blocks_new_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SharedApplyOperation(Path(directory) / "journal")
            initial = {**original(), "stop_force": intent()}
            store._persist_record(initial)
            for action in (None, "common-apply", "strategy-lab-native",
                           "common-existing-unbound-auto", "common-recover-saved"):
                with self.subTest(action=action):
                    result = native_lifecycle_gate(action, root=store.root)
                    self.assertEqual(result["reason"], "original-stop-force-incomplete")
                    self.assertFalse(result["safe_to_mutate"])
            with self.assertRaisesRegex(SharedOperationError, "requires recovery"):
                native_committed_owner_witness(store.root)
            replacement = dict(initial["detail"])
            replacement.update(id="d" * 32, base="c" * 64, candidate="e" * 64)
            with self.assertRaisesRegex(SharedOperationError, "blocks Apply advance"):
                store.advance("prepared", replacement)
            self.assertEqual(store.read(), initial)

    def test_incomplete_force_never_projects_terminal_status(self):
        from voice_live_inspect import examine_shared
        record = {**original(), "stop_force": intent()}
        def forbidden(*args, **kwargs):
            self.fail("pending force must not probe as a terminal owner")
        result = examine_shared(record, bundle_verify=forbidden,
                                runtime_probe=forbidden)
        self.assertEqual(result["state"], "interrupted")
        self.assertEqual(result["condition"], "original-stop-force-incomplete")
        self.assertFalse(result["can_activate"])

    def test_cleanup_checkpoint_blocks_new_owner_and_terminal_projection(self):
        from voice_live_inspect import examine_shared
        cleanup = dict(intent(), stage="cleanup", seal_sha256="e" * 64)
        initial = {**original(), "stop_cleanup": cleanup}
        self.assertEqual(_validate_record(initial), initial)
        for bad in (dict(cleanup, seal_sha256="f" * 64),
                    dict(cleanup, stage="intent"), dict(cleanup, pid=True)):
            with self.assertRaises(SharedOperationError):
                _validate_record({**original(), "stop_cleanup": bad})
        with self.assertRaises(SharedOperationError):
            _validate_record({**initial, "stop_force": intent()})
        with tempfile.TemporaryDirectory() as directory:
            store = SharedApplyOperation(Path(directory) / "journal")
            store._persist_record(initial)
            self.assertEqual(native_lifecycle_gate("common-apply", root=store.root)["reason"],
                             "original-stop-cleanup-incomplete")
            with self.assertRaises(SharedOperationError):
                native_committed_owner_witness(store.root)
            with self.assertRaises(SharedOperationError):
                store.advance("prepared", dict(initial["detail"], id="d" * 32))
            self.assertEqual(examine_shared(store.read())["state"], "interrupted")
            self.assertEqual(store.read(), initial)
            self.assertEqual({p.name for p in store.root.iterdir()}, {"operation.json"})

    def test_no_off_platform_private_writer(self):
        if sys.platform.startswith("freebsd"):
            self.skipTest("Separate disposable native gate")
        with tempfile.TemporaryDirectory() as directory:
            store = SharedApplyOperation(Path(directory) / "journal")
            store._persist_record(original())
            original_bytes = (store.root / "operation.json").read_bytes()
            with self.assertRaisesRegex(SharedOperationError, "FD9 private"):
                store.record_bound_auto_force_intent("a" * 32)
            self.assertEqual((store.root / "operation.json").read_bytes(), original_bytes)


if __name__ == "__main__":
    unittest.main()
