#!/usr/bin/env python3
"""S05b2b2: original early-start receipt, no fabricated native wait status."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))

from component_inventory import classify
from shared_apply_operation import SharedApplyOperation, SharedOperationError
from status_error_original import read_qualified_failure


def detail(ident="a" * 32):
    return {"id": ident, "page": "strategies", "base": "b" * 64,
            "candidate": "c" * 64, "changed_fields": ["general.enabled"]}


def facts(runtime="INCOMPLETE", manifest="stale"):
    return classify({"plugin": "installed", "engine": "valid",
                     "config": "initialized", "manifest": manifest,
                     "runtime": runtime})


class EarlyOriginal(unittest.TestCase):
    def setup_owner(self, root, phase="requires-review"):
        store = SharedApplyOperation(root, owner=os.geteuid())
        owner = detail()
        store.advance("prepared", owner)
        store.advance("activating", owner)
        if phase != "activating":
            store.advance(phase, owner)
        return store, owner

    def test_authentic_original_operation_only_and_no_child_rc(self):
        for cause in ("no-live-pid", "stability-unverified"):
            with self.subTest(cause=cause), tempfile.TemporaryDirectory() as tmp:
                store, owner = self.setup_owner(Path(tmp) / "journal")
                before = store.read()
                got = store.record_early_start_failure(owner["id"], cause)
                self.assertEqual(got["phase"], "requires-review")
                self.assertIs(got["failure"]["exit_status"], None)
                self.assertEqual(got["failure"]["cause"], cause)
                self.assertEqual(got["failure"]["code"], "ENGINE_START_UNVERIFIED")
                self.assertEqual(store.record_early_start_failure(owner["id"], cause), got)
                written = (store.root / "operation.json").read_bytes()
                event = read_qualified_failure(facts(), reader=store.read)
                self.assertEqual((store.root / "operation.json").read_bytes(), written)
                self.assertEqual(event["stage"], "engine-start")
                self.assertEqual(event["code"], "ENGINE_START_UNVERIFIED")
                self.assertEqual(event["timestamp"], got["failure"]["observed_at"])
                self.assertEqual(event["operation_id"], owner["id"])
                for field in ("generation", "exit_status", "runtime_before",
                              "stderr_excerpt"):
                    self.assertIsNone(event[field])
                digest = hashlib.sha256(json.dumps(got["failure"], sort_keys=True,
                    separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()
                self.assertEqual(event["log_ref"],
                                 "original-shared-apply-journal:" + owner["id"] + ":" + digest)
                public = json.dumps(event)
                for secret in (owner["base"], owner["candidate"], "general.enabled"):
                    self.assertNotIn(secret, public)
                self.assertNotEqual(before, got)
                # Existing S05b2a MUST inspect the committed journal for
                # STOPPED/valid; the early requires-review record must still
                # produce no late-exit event (without modifying the file).
                for runtime, manifest in (("RUNNING", "stale"),
                                          ("FOREIGN_OR_UNVERIFIED", "stale"),
                                          ("INCOMPLETE", "valid")):
                    self.assertIsNone(read_qualified_failure(
                        facts(runtime, manifest), reader=lambda: self.fail("unsafe journal read")))
                self.assertIsNone(read_qualified_failure(
                    facts("STOPPED", "valid"), reader=store.read))
                self.assertEqual((store.root / "operation.json").read_bytes(), written)

    def test_engine_stderr_bound_to_original_event(self):
        for page, cause in (("strategies", "no-live-pid"), ("voice", "stability-unverified")):
            with self.subTest(page=page), tempfile.TemporaryDirectory() as tmp:
                store = SharedApplyOperation(Path(tmp) / "journal", owner=os.geteuid())
                owner = detail()
                owner["page"] = page
                for phase in ("prepared", "activating", "requires-review"):
                    store.advance(phase, owner)
                path = store.root / "operation.json"
                before = path.read_bytes()
                for bad in ("invalid-argument", "out-of-memory\nsecret", "", 1):
                    with self.assertRaises(SharedOperationError):
                        store.record_early_start_failure(owner["id"], cause, stderr_code=bad)
                    self.assertEqual(before, path.read_bytes())
                code = "divert4-address-in-use"
                record = store.record_early_start_failure(owner["id"], cause, stderr_code=code)
                self.assertEqual(record, store.read())
                saved = path.read_bytes()
                event = read_qualified_failure(facts(), reader=store.read)
                self.assertEqual(event["stderr_excerpt"], "bind (DIVERT4): Address already in use")
                self.assertEqual(event["stage"], "engine-start")
                self.assertEqual(event["operation_id"], owner["id"])
                self.assertIsNone(event["exit_status"])
                self.assertEqual(event["runtime_after"], "INCOMPLETE")
                digest = hashlib.sha256(json.dumps(record["failure"], sort_keys=True,
                    separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()
                self.assertEqual(event["log_ref"],
                    "original-shared-apply-journal:" + owner["id"] + ":" + digest)
                self.assertEqual(store.record_early_start_failure(owner["id"], cause,
                                                                 stderr_code=code), record)
                for other in (None, "out-of-memory"):
                    with self.assertRaises(SharedOperationError):
                        store.record_early_start_failure(owner["id"], cause, stderr_code=other)
                for bad in (None, "invalid-argument", 1):
                    forged = store.read()
                    forged["failure"]["stderr_code"] = bad
                    with self.assertRaises(SharedOperationError):
                        read_qualified_failure(facts(), reader=lambda: forged)
                forged = store.read()
                forged["failure"].update(code="IPFW_ATTACH_FAILED", action="ipfw-attach",
                                          cause="rule-add-rejected")
                with self.assertRaises(SharedOperationError):
                    read_qualified_failure(facts(), reader=lambda: forged)
                self.assertEqual(saved, path.read_bytes())

    def test_ordinary_apply_public_failure_matches_wal(self):
        from status_error_original import ordinary_apply_failure_payload
        for page in ("strategies", "voice"):
            for cause, stderr, stage, code, excerpt in (
                ("no-live-pid", "divert4-address-in-use", "D16", "ENGINE_START_NO_LIVE_PID",
                 "bind (DIVERT4): Address already in use"),
                ("stability-unverified", None, "D16", "ENGINE_START_STABILITY_UNVERIFIED", None),
                ("rule-add-rejected", "invalid-argument", "D17", "IPFW_ATTACH_FAILED",
                 "ipfw: getsockopt(IP_FW_XADD): Invalid argument"),
            ):
                with self.subTest(page=page, cause=cause), tempfile.TemporaryDirectory() as tmp:
                    store = SharedApplyOperation(Path(tmp) / "journal", owner=os.geteuid())
                    owner = detail()
                    owner["page"] = page
                    for phase in ("prepared", "activating", "requires-review"):
                        store.advance(phase, owner)
                    writer = store.record_ipfw_attach_failure if stage == "D17" else store.record_early_start_failure
                    record = writer(owner["id"], cause, stderr_code=stderr)
                    path = store.root / "operation.json"
                    snapshot = path.read_bytes()
                    diagnostic = ordinary_apply_failure_payload(owner["id"], page, cause, reader=store.read)
                    status = read_qualified_failure(facts(), reader=store.read)
                    self.assertEqual(diagnostic, {
                        "schema": 1, "action": "voice-apply" if page == "voice" else "apply",
                        "operation_id": owner["id"], "code": code, "stage": stage, "exit_status": 70,
                        "runtime_before": "UNKNOWN", "runtime_after": "UNKNOWN", "active_generation": None,
                        "verification": "uncertain", "stderr_excerpt": excerpt, "log_ref": status["log_ref"],
                    })
                    self.assertIsNone(record["failure"]["exit_status"])
                    for ident, other_page, other_cause in (
                        ("f" * 32, page, cause), (owner["id"], "voice" if page == "strategies" else "strategies", cause),
                        (owner["id"], page, "no-live-pid" if cause != "no-live-pid" else "rule-add-rejected"),
                    ):
                        with self.assertRaises(ValueError):
                            ordinary_apply_failure_payload(ident, other_page, other_cause, reader=store.read)
                    reads = iter((record, None))
                    with self.assertRaises(ValueError):
                        ordinary_apply_failure_payload(owner["id"], page, cause, reader=lambda: next(reads))
                    self.assertEqual(snapshot, path.read_bytes())

    def test_first_inert_pending_failure_scope_and_projection(self):
        from shared_apply_operation import _validate_record, _first_inert_physical_diagnostic
        from status_error_original import ordinary_apply_failure_payload
        owner = detail()
        pin = {"schema": 1, "generation": owner["id"], "root_sha256": "d"*64,
               "seal_sha256": "e"*64, "candidate_sha256": owner["candidate"]}
        for stage, cause, code, action, rc in (
            ("D16", "no-live-pid", "ENGINE_START_UNVERIFIED", "engine-start", 70),
            ("D16", "stability-unverified", "ENGINE_START_UNVERIFIED", "engine-start", 1),
            ("D17", "rule-add-rejected", "IPFW_ATTACH_FAILED", "ipfw-attach", 1)):
            raw = f"S10_FIRST_TRACE={stage}\nS10_FIRST_DIAGNOSTIC={stage}:{rc}:{cause}:-\n".encode()
            self.assertEqual(_first_inert_physical_diagnostic(raw), (stage, cause, None))
            for bad in (raw[:-1], raw + raw, raw.replace(b":-", b":private"),
                        raw.replace(b"S10_FIRST_TRACE=", b"OTHER="),
                        raw.replace(b":-", b":x\nsecret")):
                self.assertIsNone(_first_inert_physical_diagnostic(bad))
            event = {"schema": 1, "code": code, "action": action, "operation_id": owner["id"],
                     "observed_at": "2026-12-07T08:00:00Z", "exit_status": None, "cause": cause}
            record = {"schema": 1, "phase": "activating", "detail": owner,
                      "manifest": pin, "failure": event}
            self.assertEqual(_validate_record(record), record)
            projection = ordinary_apply_failure_payload(owner["id"], "strategies", cause, reader=lambda: record)
            self.assertEqual(projection["stage"], stage)
            self.assertEqual(projection["verification"], "uncertain")
            self.assertEqual(projection["runtime_after"], "UNKNOWN")
            self.assertEqual(read_qualified_failure(facts(), reader=lambda: record)["log_ref"], projection["log_ref"])
            for bad in ({**record, "manifest": {**pin, "schema": 2}},
                        {**record, "detail": {**owner, "page": "voice"}},
                        {**record, "phase": "activated"},
                        {**record, "previous": detail("f"*32)},
                        {**record, "failure": {**event, "exit_status": 1}}):
                with self.assertRaises(SharedOperationError):
                    _validate_record(bad)
            with self.assertRaises(ValueError):
                ordinary_apply_failure_payload("f"*32, "strategies", cause, reader=lambda: record)
            reads = iter((record, None))
            with self.assertRaises(ValueError):
                ordinary_apply_failure_payload(owner["id"], "strategies", cause, reader=lambda: next(reads))

    def test_first_inert_writer_and_recovery_keep_original_phase(self):
        from unittest.mock import patch
        from shared_apply_operation import DEFAULT_ROOT
        owner = detail()
        pin = {"schema": 1, "generation": owner["id"], "root_sha256": "d"*64,
               "seal_sha256": "e"*64, "candidate_sha256": owner["candidate"]}
        before = {"schema": 1, "phase": "activating", "detail": owner, "manifest": pin}
        raw = b"S10_FIRST_TRACE=D16\nS10_FIRST_DIAGNOSTIC=D16:70:no-live-pid:-\n"
        store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
        state = [before]
        def persist(value):
            state[0] = value
            return value
        with patch.object(sys, "platform", "freebsd"), patch.object(os, "geteuid", return_value=0), \
                patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"), \
                patch("neutral_root_stage.verify_original_operation_pins"), \
                patch.object(store, "read", side_effect=lambda: state[0]), \
                patch.object(store, "_persist_record", side_effect=persist) as writer:
            for bad, fd in ((raw+raw, 4), (raw, 5), (raw[:-1], 4)):
                with self.assertRaises(SharedOperationError):
                    store._record_first_inert_physical_failure_locked(before, bad, config_fd=fd)
            writer.assert_not_called()
            pending = store._record_first_inert_physical_failure_locked(before, raw, config_fd=4)
            self.assertEqual(pending["phase"], "activating")
            self.assertEqual(pending["failure"]["cause"], "no-live-pid")
            self.assertEqual({k:v for k,v in pending.items() if k != "failure"}, before)
            for phase in ("activated", "requires-review", "restore-failed"):
                with self.assertRaises(SharedOperationError):
                    store._advance_bound_ordinary(phase, pending, lambda: True)
            with self.assertRaises(SharedOperationError):
                store._advance_bound_ordinary("restored", pending, lambda: False)
            self.assertEqual(writer.call_count, 1)
            self.assertEqual(state[0], pending)
            result = store._advance_bound_ordinary("restored", pending, lambda: True)
            self.assertEqual(result, {**before, "phase": "restored"})
            self.assertEqual(writer.call_count, 2)

    def test_first_inert_recovery_cli_exact_readback(self):
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from unittest.mock import patch
        from shared_apply_operation import main
        owner = detail()
        pin = {"schema": 1, "generation": owner["id"], "root_sha256": "d"*64,
               "seal_sha256": "e"*64, "candidate_sha256": owner["candidate"]}
        before = {"schema": 1, "phase": "activating", "detail": owner, "manifest": pin}
        pending = {**before, "failure": {"schema": 1, "code": "ENGINE_START_UNVERIFIED",
            "action": "engine-start", "operation_id": owner["id"],
            "observed_at": "2026-12-07T08:00:00Z", "exit_status": None, "cause": "no-live-pid"}}
        restored = {**before, "phase": "restored"}
        for start, result, readback, rc in (
            (pending, restored, restored, 0),
            (before, restored, restored, 0),
            (pending, {**restored, "failure": pending["failure"]}, restored, 69),
            (pending, {**restored, "phase": "committed"}, restored, 69),
            (pending, restored, {**restored, "manifest": {**pin, "root_sha256": "f"*64}}, 69),
            (pending, {**restored, "detail": detail("f"*32)}, restored, 69)):
            with self.subTest(rc=rc, result=result), \
                    patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                    patch.object(SharedApplyOperation, "read", side_effect=[start, readback]), \
                    patch("neutral_schema3_quiescent_preimage.native_finish_bound_cold_restore",
                          return_value=result) as recover:
                out, err = StringIO(), StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    actual = main(["shared_apply_operation.py", "recover-first-activating", owner["id"]])
                self.assertEqual(actual, rc)
                recover.assert_called_once_with(start)
                self.assertEqual(out.getvalue(), "first-activating-restored=" + owner["id"] + "\n" if rc == 0 else "")

    def test_stale_owner_wrong_phase_cause_and_conflict_are_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, owner = self.setup_owner(Path(tmp) / "journal", "activating")
            snapshot = (store.root / "operation.json").read_bytes()
            for ident, cause in ((owner["id"], "injected-secret"),
                                 ("f" * 32, "no-live-pid"),
                                 (owner["id"], "no-live-pid")):
                with self.assertRaises(SharedOperationError):
                    store.record_early_start_failure(ident, cause)
                self.assertEqual((store.root / "operation.json").read_bytes(), snapshot)
            store.advance("requires-review", owner)
            store.record_early_start_failure(owner["id"], "no-live-pid")
            first = (store.root / "operation.json").read_bytes()
            with self.assertRaises(SharedOperationError):
                store.record_early_start_failure(owner["id"], "stability-unverified")
            self.assertEqual((store.root / "operation.json").read_bytes(), first)
            # Tamper attempts must not be silently projected or persisted.
            for bad in ({"cause": "unknown"}, {"exit_status": 42},
                        {"code": "ENGINE_EXIT_EARLY"},
                        {"private_ip": "1.2.3.4"}):
                forged = store.read()
                forged["failure"].update(bad)
                with self.assertRaises(SharedOperationError):
                    read_qualified_failure(facts(), reader=lambda: forged)

    def test_ipfw_qualified_original_and_legacy_event_refusal(self):
        for page in ("strategies", "voice"):
            with self.subTest(page=page), tempfile.TemporaryDirectory() as tmp:
                store = SharedApplyOperation(Path(tmp) / "journal", owner=os.geteuid())
                owner = detail()
                owner["page"] = page
                for phase in ("prepared", "activating", "requires-review"):
                    store.advance(phase, owner)
                event = store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected")
                self.assertEqual(event["failure"]["code"], "IPFW_ATTACH_FAILED")
                self.assertIsNone(event["failure"]["exit_status"])
                self.assertEqual(store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected"), event)
                original = (store.root / "operation.json").read_bytes()
                projected = read_qualified_failure(facts(), reader=store.read)
                self.assertEqual(projected["stage"], "ipfw-attach")
                self.assertEqual(projected["code"], "IPFW_ATTACH_FAILED")
                self.assertEqual(projected["operation_id"], owner["id"])
                self.assertEqual(projected["action"], "voice-apply" if page == "voice" else "apply")
                self.assertIsNone(projected["exit_status"])
                self.assertIsNone(projected["stderr_excerpt"])
                digest = hashlib.sha256(json.dumps(event["failure"], sort_keys=True,
                    separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()
                self.assertEqual(projected["log_ref"],
                                 "original-shared-apply-journal:" + owner["id"] + ":" + digest)
                self.assertEqual(original, (store.root / "operation.json").read_bytes())
                for ident, cause in ((owner["id"], "IPFW stderr private"), ("f" * 32, "rule-add-rejected")):
                    with self.assertRaises(SharedOperationError):
                        store.record_ipfw_attach_failure(ident, cause)
                    self.assertEqual(original, (store.root / "operation.json").read_bytes())
                with self.assertRaises(SharedOperationError):
                    store.record_early_start_failure(owner["id"], "no-live-pid")
                for bad in ({"action": "engine-start"}, {"cause": "secret"},
                            {"exit_status": 75}, {"private_ip": "192.0.2.1"}):
                    forged = store.read()
                    forged["failure"].update(bad)
                    with self.assertRaises(SharedOperationError):
                        read_qualified_failure(facts(), reader=lambda: forged)
                for runtime, manifest in (("RUNNING", "stale"), ("INCOMPLETE", "valid")):
                    self.assertIsNone(read_qualified_failure(
                        facts(runtime, manifest), reader=lambda: self.fail("unsafe reader")))

    def test_ipfw_stderr_bound_to_original_event(self):
        for page in ("strategies", "voice"):
            with self.subTest(page=page), tempfile.TemporaryDirectory() as tmp:
                store = SharedApplyOperation(Path(tmp) / "journal", owner=os.geteuid())
                owner = detail()
                owner["page"] = page
                for phase in ("prepared", "activating", "requires-review"):
                    store.advance(phase, owner)
                path = store.root / "operation.json"
                before = path.read_bytes()
                for bad in ("private.example", "invalid-argument\nsecret", "", 1):
                    with self.assertRaises(SharedOperationError):
                        store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected",
                                                         stderr_code=bad)
                    self.assertEqual(before, path.read_bytes())
                code = "invalid-argument"
                record = store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected",
                                                          stderr_code=code)
                self.assertEqual(record["failure"]["stderr_code"], code)
                self.assertEqual(record, store.read())
                saved = path.read_bytes()
                event = read_qualified_failure(facts(), reader=store.read)
                self.assertEqual(event["stderr_excerpt"],
                                 "ipfw: getsockopt(IP_FW_XADD): Invalid argument")
                self.assertEqual(event["operation_id"], owner["id"])
                self.assertIsNone(event["exit_status"])
                digest = hashlib.sha256(json.dumps(record["failure"], sort_keys=True,
                    separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()
                self.assertEqual(event["log_ref"],
                                 "original-shared-apply-journal:" + owner["id"] + ":" + digest)
                self.assertEqual(store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected",
                                                                  stderr_code=code), record)
                for other in (None, "permission-denied"):
                    with self.assertRaises(SharedOperationError):
                        store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected",
                                                         stderr_code=other)
                for bad in (None, "private.example", 1):
                    forged = store.read()
                    forged["failure"]["stderr_code"] = bad
                    with self.assertRaises(SharedOperationError):
                        read_qualified_failure(facts(), reader=lambda: forged)
                forged = store.read()
                forged["failure"].update(code="ENGINE_START_UNVERIFIED",
                                          action="engine-start", cause="no-live-pid")
                with self.assertRaises(SharedOperationError):
                    read_qualified_failure(facts(), reader=lambda: forged)
                self.assertEqual(saved, path.read_bytes())

    def test_ipfw_receipt_refuses_unverified_phase(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, owner = self.setup_owner(Path(tmp) / "journal", "activating")
            before = (store.root / "operation.json").read_bytes()
            with self.assertRaises(SharedOperationError):
                store.record_ipfw_attach_failure(owner["id"], "rule-add-rejected")
            self.assertEqual(before, (store.root / "operation.json").read_bytes())

    def test_prior_unextended_error_and_late_exit_unaffected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, owner = self.setup_owner(Path(tmp) / "journal")
            self.assertEqual(read_qualified_failure(facts(), reader=store.read)["code"],
                             "APPLY_REQUIRES_REVIEW")
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "journal", owner=os.geteuid())
            owner = detail()
            for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                store.advance(phase, owner)
            old = store.record_runtime_exit(owner["id"])
            self.assertEqual(old["failure"]["code"], "ENGINE_EXIT_AFTER_READY")
            self.assertIs(old["failure"]["exit_status"], None)
            with self.assertRaises(SharedOperationError):
                store.record_early_start_failure(owner["id"], "no-live-pid")


if __name__ == "__main__":
    unittest.main(verbosity=2)
