#!/usr/bin/env python3
"""Common Apply durable phases and existing lifecycle guard, without kernel changes."""
import sys
import json
import hashlib
from contextlib import ExitStack
import subprocess
from unittest.mock import patch
import tempfile
from pathlib import Path
import unittest

BACKEND=Path(__file__).resolve().parents[1]/"src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0,str(BACKEND))
from shared_apply_operation import SharedApplyOperation,SharedOperationError,committed_owner,native_lifecycle_gate,native_committed_owner_witness,native_remove_rollback_pair,native_remove_trial_context,native_remove_prepared_trial

def detail(ident="1"*32):
    return {"id":ident,"page":"voice","base":"a"*64,
            "candidate":"b"*64,"changed_fields":[
                "voice.telegram.enabled","hostlist.telegramips"]}

def trivial_post():
    import hashlib
    return {
        name: {"status": "present", "device": 1, "inode": index + 1,
               "ctime_ns": 1, "mtime_ns": 1, "size": 0,
               "sha256": hashlib.sha256(b"").hexdigest()}
        for index, name in enumerate(("youtube", "user", "auto"))
    }

class TestJournal(unittest.TestCase):

    def test_managed_learning_config_terminal_keeps_both_original_owners(self):
        import copy
        import os
        import stat
        from managed_inode_barrier import _payload
        from neutral_shared_apply_source_gate import LearningSingleEditPreimage
        from shared_apply_operation import (
            MANAGED_WRITING, MANAGED_CONFIG_SAVING, _managed_learning_intent,
            _managed_config_ready, _managed_learning_terminal_pair, _validate_record,
        )
        prior = dict(id="a"*32,page="strategies",base="b"*64,
                     candidate="c"*64,changed_fields=[])
        detail = dict(id="d"*32,page="strategies",base=prior["candidate"],
                      candidate="e"*64,changed_fields=["hostlist.youtubedomains"])
        def manifest(owner, seal):
            return dict(schema=2,generation=owner["id"],candidate_sha256=owner["candidate"],
                        root_sha256="f"*64,seal_sha256=seal)
        prepared = dict(schema=1,phase="prepared",detail=detail,previous=prior,
                        manifest=manifest(detail,"1"*64),previous_manifest=manifest(prior,"2"*64))
        mode = stat.S_IFREG | 0o600
        def identity(inode, ctime=1, mtime=1, size=7, filemode=mode, links=1):
            return [1,inode,ctime,mtime,size,filemode,os.geteuid(),os.getegid(),links]
        edit = LearningSingleEditPreimage(prior["id"],prior["candidate"],"2"*64,
            detail["id"],detail["candidate"],"1"*64,"3"*64,"4"*64,
            (("managed/hostlist-youtube.txt","5"*64),("managed/hostlist-user.txt","6"*64)),
            (("user","7"*64),("youtube","8"*64)),"hostlist-youtube.txt","5"*64,"9"*64,
            tuple(identity(11)),tuple(identity(12)))
        row = _managed_learning_intent(prepared,edit,running_sha256="0"*64,
                    epoch_sha256="a"*64,ack_anchor=(2,"b"*64))
        token = ".auto-detect-"+"a"*32+".tmp"
        row.update(ready=dict(device=1,inode=13,mtime_ns=2,size=7,sha256=edit.after_sha256,temp=token),
                   barrier=dict(directory=identity(14,filemode=stat.S_IFDIR|0o700,links=2),
                                record=identity(15),sha256=hashlib.sha256(_payload(token)).hexdigest()),
                   installed=identity(13,ctime=3,mtime=2))
        installed = dict(prepared,phase=MANAGED_WRITING,managed=row)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            parent=Path(folder)
            store=SharedApplyOperation(parent/"journal")
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            pins=stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            store._persist_record(installed)
            def checkpoint(saved, attest, **kw):
                return store._checkpoint_managed_config(store.read(),saved=saved,attest=attest,
                            shared_work_parent=parent,**kw)
            # Original generic PHP/CLI transport still cannot enter this scope.
            self.assertFalse(_managed_config_ready(installed))
            with self.assertRaises(SharedOperationError):
                checkpoint(False,lambda:True)
            for saved, attest in ((False,lambda:False),(True,lambda:True)):
                with self.assertRaises(SharedOperationError):
                    checkpoint(saved,attest,managed_learning=True)
                self.assertEqual(store.read(),installed)
            pending=checkpoint(False,lambda:store.read()==installed,managed_learning=True)
            self.assertEqual(pending,dict(installed,phase=MANAGED_CONFIG_SAVING))
            self.assertIsNone(committed_owner(pending))
            self.assertFalse(store.advisory()["safe_to_mutate"])
            with self.assertRaises(SharedOperationError):
                checkpoint(True,lambda:True)
            with self.assertRaises(SharedOperationError):
                checkpoint(True,lambda:False,managed_learning=True)
            self.assertEqual(store.read(),pending)
            terminal=checkpoint(True,lambda:store.read()==pending,managed_learning=True)
            self.assertEqual(store.read(),terminal)
            self.assertEqual(terminal["phase"],"committed")
            self.assertNotIn("managed",terminal)
            self.assertEqual(terminal["managed_learning_terminal"],row)
            logical, physical, observed_edit, anchor = _managed_learning_terminal_pair(terminal)
            self.assertEqual(logical,(detail,prepared["manifest"]))
            self.assertEqual(physical,(prior,prepared["previous_manifest"]))
            self.assertEqual(observed_edit,edit)
            self.assertEqual(anchor,(2,"b"*64))
            self.assertGreaterEqual(pins.call_count,4)
            # Unconverted legacy readers/actuators must refuse, never guess
            # a physical owner from the newly committed Config identity.
            with self.assertRaises(SharedOperationError):
                committed_owner(terminal)
            # Public read-only Inspect must report the existing paired-owner
            # refusal, without weakening the native owner's mutation fence.
            from contextlib import redirect_stdout
            from io import StringIO
            import voice_live_inspect as inspector
            expected_inspection = dict(state="inspection-error", can_activate=False,
                remedy="manual-inspection", source="native-common",
                condition="managed-learning-owner-pair-required")
            original_bytes = (store.root / "operation.json").read_bytes()
            output = StringIO()
            with patch.object(inspector, "SharedApplyOperation", return_value=store), \
                    patch.object(inspector, "examine_shared", side_effect=AssertionError("unqualified runtime observation")), \
                    redirect_stdout(output):
                self.assertEqual(inspector.main(["voice_live_inspect.py"]), 3)
            self.assertEqual(json.loads(output.getvalue()), expected_inspection)
            self.assertEqual((store.root / "operation.json").read_bytes(), original_bytes)
            with self.assertRaises(SharedOperationError):
                native_committed_owner_witness(store.root)
            with self.assertRaises(SharedOperationError):
                store.advance("prepared",dict(detail,id="f"*32,base=detail["candidate"]))
            self.assertEqual(store.read(),terminal)
            self.assertFalse(store.advisory()["safe_to_mutate"])
            for action in (None,"common-apply","strategy-lab-native","strategy-lab-launch",
                           "common-existing-unbound-auto","common-recover-saved"):
                self.assertFalse(native_lifecycle_gate(action,root=store.root)["safe_to_mutate"])
            self.assertEqual(set(store.root.iterdir()),{store.root/"operation.json"})
            for mutate in (
                lambda x:x.update(phase="restored"),
                lambda x:x.update(first_running_sha256="1"*64),
                lambda x:x["managed_learning_terminal"].pop("installed"),
                lambda x:x["managed_learning_terminal"]["learning"].update(ack_sequence=True),
                lambda x:x["previous_manifest"].update(generation=detail["id"]),
                lambda x:x["detail"].update(base="0"*64),
            ):
                bad=copy.deepcopy(terminal)
                mutate(bad)
                with self.assertRaises(SharedOperationError):
                    _validate_record(bad)
                # Even a corrupted in-memory receipt must not be given the
                # more specific validated-pair explanation by Inspect.
                output = StringIO()
                with patch.object(inspector, "SharedApplyOperation") as read, redirect_stdout(output):
                    read.return_value.read.return_value = bad
                    self.assertEqual(inspector.main(["voice_live_inspect.py"]), 3)
                self.assertEqual(json.loads(output.getvalue()), dict(
                    state="inspection-error", can_activate=False,
                    remedy="manual-inspection", error="SharedOperationError"))
            self.assertEqual(store.read(),terminal)
            self.assertEqual((store.root / "operation.json").read_bytes(), original_bytes)


    def test_voice_detached_refusal_diagnostics_allowlist(self):
        import neutral_schema3_saved_wan_preimage as native
        from shared_apply_operation import _voice_detached_refusal_code
        self.assertEqual(_voice_detached_refusal_code(SharedOperationError(
            "bound prepare detached plan scope refused")), "plan-scope")
        self.assertEqual(_voice_detached_refusal_code(ValueError(
            "ORIGINAL_CONFIG_PREIMAGE_MISMATCH")), "receipt-mismatch")
        self.assertEqual(_voice_detached_refusal_code(ValueError(
            "VOICE_PREFLIGHT_model-validation")), "php-model-validation")
        for raw in (b"secret", b"ERROR: native shared Config refused before save: "
                    b"Native OPNsense model rejected the shared Apply candidate PRIVATE",
                    b"ERROR: native shared Config refused before save: "
                    b"Native changed-field leaf refused\n"
                    b"ERROR: native shared Config refused before save: "
                    b"Candidate changes a foreign field\n", b"a"*16385):
            self.assertEqual(native._voice_preflight_failure(raw), "child-refused")
        argv = (native._PHP, native._CONFIG, "preflight", "a"*32, "voice")
        red = subprocess.CompletedProcess(argv, 69, b"", b"ERROR: native shared Config refused before save: "
                                         b"Native OPNsense model rejected the shared Apply candidate\n")
        with patch.object(native.subprocess, "run", return_value=red):
            with self.assertRaisesRegex(native.SavedWanPreimageRefused, "^VOICE_PREFLIGHT_model-validation$"):
                native._native_call(argv)
            with self.assertRaisesRegex(native.SavedWanPreimageRefused, "^NATIVE_ORIGINAL_PROBE_REFUSED$"):
                native._native_call((*argv[:-1],"strategies"))
        with patch.object(native.subprocess, "run", side_effect=subprocess.TimeoutExpired(argv,12)):
            with self.assertRaisesRegex(native.SavedWanPreimageRefused, "^VOICE_PREFLIGHT_child-timeout$"):
                native._native_call(argv)
        for msg in ("arbitrary user data", "VOICE_PREFLIGHT_model-validation-private"):
            self.assertEqual(_voice_detached_refusal_code(ValueError(msg)), "unclassified")

    def test_published_wal_inode_is_synced_after_rename_and_directory(self):
        import os
        import stat
        import shared_apply_operation as journal
        real_sync, real_replace = os.fsync, os.replace
        for fault in ("none", "final-sync", "foreign-inode"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                store = SharedApplyOperation(Path(folder)/"journal")
                target = store.root / "operation.json"
                events = []
                written = {}
                def replace(src, dst):
                    self.assertEqual(dst, target)
                    original = src.stat()
                    written["inode"] = (original.st_dev, original.st_ino)
                    real_replace(src, dst)
                    events.append("rename")
                def sync(fd):
                    info = os.fstat(fd)
                    if stat.S_ISDIR(info.st_mode):
                        events.append("directory")
                        if fault == "foreign-inode":
                            substitute = store.root / "foreign"
                            substitute.write_bytes(target.read_bytes())
                            substitute.chmod(0o600)
                            real_replace(substitute, target)
                    elif target.exists():
                        events.append("published")
                        self.assertEqual((info.st_dev,info.st_ino),written["inode"])
                        self.assertEqual((target.stat().st_dev,target.stat().st_ino),written["inode"])
                        if fault == "final-sync":
                            raise OSError("test final fsync failure")
                    else:
                        events.append("temporary")
                    real_sync(fd)
                with patch.object(journal.os,"replace",side_effect=replace), \
                     patch.object(journal.os,"fsync",side_effect=sync):
                    if fault == "none":
                        record = store.advance("prepared",detail())
                        self.assertEqual(events,["temporary","rename","directory","published"])
                        self.assertEqual(store.read(),record)
                    else:
                        with self.assertRaises((OSError,SharedOperationError)):
                            store.advance("prepared",detail())
                        self.assertEqual(events,["temporary","rename","directory"] +
                                         (["published"] if fault=="final-sync" else []))
                # An uncertain published result must not remove or rewrite
                # the checkpoint; original recovery still owns its outcome.
                self.assertEqual(store.read()["phase"],"prepared")
                self.assertEqual(set(os.listdir(store.root)),{"operation.json"})

    def test_found_config_publication_preserves_changed_prior_wal(self):
        """An uncertain pre-rename outcome must not destroy the observed WAL."""
        import os
        import stat
        import shared_apply_operation as journal
        real_sync, real_replace = os.fsync, os.replace
        d = {"id": "e" * 32, "page": "strategies", "base": "a" * 64,
             "candidate": "b" * 64, "changed_fields": []}
        plan = json.dumps({"page": "strategies", "result": "prepared",
            "dependencies": d["base"],
            "found_intent": {"config_revision": d["base"], "commit_authorized": False},
            "found_batch": {name: {"before": "", "after": "", "before_status": "present"}
                            for name in ("youtube", "user", "auto")}}).encode()
        for phase in ("found-config-saving", "found-config-saved"):
            for fault in ("same-bytes-new-inode", "changed-bytes", "removed", "extra-entry"):
                with self.subTest(phase=phase, fault=fault), tempfile.TemporaryDirectory() as folder:
                    store = SharedApplyOperation(Path(folder) / "journal")
                    store.prepare_found(d, plan, lambda *_: True)
                    store.advance_found_files("found-files-writing", d, plan, lambda *_: True)
                    store.advance_found_files("found-files-written", d, plan, lambda *_: True,
                                              post_images=trivial_post())
                    if phase == "found-config-saved":
                        store.advance_found_config("found-config-saving", d, plan, lambda *_: True)
                    target = store.root / "operation.json"
                    old = target.read_bytes()
                    pending = store.root / ("." + d["id"] + ".pending")
                    observed = []
                    def sync(fd):
                        real_sync(fd)
                        st = os.fstat(fd)
                        if (not observed and stat.S_ISREG(st.st_mode) and pending.exists()
                                and pending.stat().st_ino == st.st_ino):
                            if fault == "same-bytes-new-inode":
                                foreign = store.root / "foreign"
                                foreign.write_bytes(old)
                                foreign.chmod(0o600)
                                real_replace(foreign, target)
                            elif fault == "changed-bytes":
                                target.write_bytes(old + b" ")
                            elif fault == "removed":
                                target.unlink()
                            else:
                                (store.root / "foreign").write_bytes(b"keep")
                            observed.append((target.read_bytes(), target.stat().st_ino)
                                            if target.exists() else None)
                    with patch.object(journal.os, "fsync", side_effect=sync):
                        with self.assertRaisesRegex(SharedOperationError, "prior common Apply record changed"):
                            store.advance_found_config(phase, d, plan, lambda *_: True)
                    self.assertEqual(len(observed), 1)
                    self.assertEqual((target.read_bytes(), target.stat().st_ino)
                                     if target.exists() else None, observed[0])
                    self.assertTrue(pending.is_file())
                    self.assertEqual(json.loads(pending.read_bytes())["phase"], phase)
                    if fault == "extra-entry":
                        self.assertEqual((store.root / "foreign").read_bytes(), b"keep")
                    with self.assertRaises(SharedOperationError):
                        store.read()

    def test_wal_rechecks_prior_after_pending_byte_verification(self):
        """A change during pending verification must not be overwritten."""
        import os
        import time
        import shared_apply_operation as journal
        real_pread = os.pread
        expected = {"prior-new-inode":"prior-inode", "prior-same-size":"prior-times",
                    "prior-size":"prior-metadata", "prior-ctime":"prior-ctime",
                    "prior-utime":"prior-times", "extra-entry":"namespace"}
        for fault in ("none", *expected):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                store = SharedApplyOperation(Path(folder) / "journal")
                d = detail()
                store.advance("prepared", d)
                target = store.root / "operation.json"
                pending = store.root / ("." + d["id"] + ".pending")
                old = target.read_bytes()
                observed = []

                def pread(fd, size, offset):
                    raw = real_pread(fd, size, offset)
                    if (fault != "none" and not observed and pending.exists() and
                            os.fstat(fd).st_ino == pending.stat().st_ino):
                        # Inject a real filesystem mutation after the writer's
                        # byte read, not during the earlier temporary fsync.
                        previous = target.stat()
                        # Make actual timestamps distinguishable even if a
                        # fast temporary filesystem coalesces adjacent writes.
                        time.sleep(0.01)
                        if fault == "prior-new-inode":
                            foreign = store.root / "foreign"
                            foreign.write_bytes(old)
                            foreign.chmod(0o600)
                            os.replace(foreign, target)
                        elif fault == "prior-same-size":
                            changed = old.replace(b'"schema":1', b'"schema":2', 1)
                            self.assertNotEqual(changed, old)
                            self.assertEqual(len(changed), len(old))
                            target.write_bytes(changed)
                        elif fault == "prior-size":
                            target.write_bytes(old + b" ")
                        elif fault == "prior-ctime":
                            target.chmod(0o600)
                            self.assertEqual(target.stat().st_mtime_ns, previous.st_mtime_ns)
                            self.assertNotEqual(target.stat().st_ctime_ns, previous.st_ctime_ns)
                        elif fault == "prior-utime":
                            os.utime(target, ns=(previous.st_atime_ns, previous.st_mtime_ns + 2_000_000_000))
                        else:
                            (store.root / "foreign").write_bytes(b"keep")
                        observed.append((target.read_bytes(), target.stat().st_ino))
                    return raw

                with patch.object(journal.os, "pread", side_effect=pread):
                    if fault == "none":
                        self.assertEqual(store.advance("activating", d)["phase"], "activating")
                    else:
                        with self.assertRaisesRegex(SharedOperationError,
                            r"^prior common Apply record changed before publication:" + expected[fault] + r"$"):
                            store.advance("activating", d)
                if fault != "none":
                    self.assertEqual(len(observed), 1)
                    self.assertEqual((target.read_bytes(), target.stat().st_ino), observed[0])
                    self.assertEqual(json.loads(pending.read_bytes())["phase"], "activating")
                    if fault == "extra-entry":
                        self.assertEqual((store.root / "foreign").read_bytes(), b"keep")
                    with self.assertRaises(SharedOperationError):
                        store.read()
                else:
                    self.assertEqual(store.read()["phase"], "activating")

    def test_found_config_publication_refuses_same_inode_changed_writer_bytes(self):
        """A durable receipt must describe the actual bytes, not just its inode."""
        import os
        import stat
        import shared_apply_operation as journal
        real_sync = os.fsync
        d = {"id": "e" * 32, "page": "strategies", "base": "a" * 64,
             "candidate": "b" * 64, "changed_fields": []}
        plan = json.dumps({"page": "strategies", "result": "prepared",
            "dependencies": d["base"],
            "found_intent": {"config_revision": d["base"], "commit_authorized": False},
            "found_batch": {name: {"before": "", "after": "", "before_status": "present"}
                            for name in ("youtube", "user", "auto")}}).encode()
        for phase in ("prepared", "found-config-saving", "found-config-saved"):
            for fault in ("temporary-sync", "directory-sync", "published-sync", "none"):
                with self.subTest(phase=phase, fault=fault), tempfile.TemporaryDirectory() as folder:
                    store = SharedApplyOperation(Path(folder) / "journal")
                    if phase != "prepared":
                        store.prepare_found(d, plan, lambda *_: True)
                        store.advance_found_files("found-files-writing", d, plan, lambda *_: True)
                        store.advance_found_files("found-files-written", d, plan, lambda *_: True,
                                                  post_images=trivial_post())
                        if phase == "found-config-saved":
                            store.advance_found_config("found-config-saving", d, plan, lambda *_: True)
                    def publish():
                        if phase == "prepared":
                            return store.advance("prepared", detail(d["id"]))
                        return store.advance_found_config(phase, d, plan, lambda *_: True)
                    target = store.root / "operation.json"
                    pending = store.root / ("." + d["id"] + ".pending")
                    old = (target.read_bytes(), target.stat().st_ino) if target.exists() else None
                    observed = []
                    def sync(fd):
                        real_sync(fd)
                        st = os.fstat(fd)
                        stage = ("directory-sync" if stat.S_ISDIR(st.st_mode) else
                                 "temporary-sync" if pending.exists() else "published-sync")
                        if fault == stage and not observed:
                            path = pending if stage == "temporary-sync" else target
                            before = path.read_bytes()
                            inode = path.stat().st_ino
                            changed = before.replace(b'"schema":1', b'"schema":2', 1)
                            self.assertNotEqual(before, changed)
                            self.assertEqual(len(before), len(changed))
                            # In-place overwrite; no replacement inode, same length/mode.
                            path.write_bytes(changed)
                            self.assertEqual(path.stat().st_ino, inode)
                            observed.append((path, changed, inode))
                    with patch.object(journal.os, "fsync", side_effect=sync):
                        if fault == "none":
                            result = publish()
                            self.assertEqual(store.read(), result)
                        else:
                            with self.assertRaisesRegex(SharedOperationError, "common Apply writer image changed"):
                                publish()
                    if fault != "none":
                        self.assertEqual(len(observed), 1)
                        path, changed, inode = observed[0]
                        self.assertEqual((path.read_bytes(), path.stat().st_ino), (changed, inode))
                        if fault == "temporary-sync":
                            self.assertEqual((target.read_bytes(), target.stat().st_ino) if target.exists() else None, old)
                        with self.assertRaises(SharedOperationError):
                            store.read()

    def test_bound_inert_saved_state_requires_saved_config_and_exact_physical_owner(self):
        import os
        from unittest.mock import Mock
        import shared_apply_operation as journal
        prior = {"id":"a"*32,"page":"strategies","base":"b"*64,
                 "candidate":"c"*64,"changed_fields":["general.enabled"]}
        pin = {"schema":1,"generation":prior["id"],"candidate_sha256":prior["candidate"],
               "root_sha256":"f"*64,"seal_sha256":"1"*64}
        record = {"schema":1,"phase":"committed","detail":prior,"manifest":pin}
        for case in ("off","on-stopped","on-running","off-running","config-drift",
                     "mode-drift","runtime-unknown","changed-journal","raced-config"):
            with self.subTest(case=case), ExitStack() as stack:
                enabled = case not in ("off","off-running")
                state = "running" if case in ("on-running","off-running") else (
                    "unknown" if case=="runtime-unknown" else "stopped")
                saved = json.dumps({"result":"committed","snapshot":prior["candidate"],
                                   "enabled":"1" if enabled else "0"}).encode()+b"\n"
                foreign = json.dumps({"result":"committed","snapshot":"0"*64,
                                     "enabled":"1" if enabled else "0"}).encode()+b"\n"
                stack.enter_context(patch.object(journal.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                store = stack.enter_context(patch.object(journal,"SharedApplyOperation")).return_value
                store.read.return_value=record
                if case=="changed-journal":
                    store.read.side_effect=[record,None]
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=json.dumps({"service":{"enabled":enabled,
                    "target_mode":"auto" if case=="mode-drift" else "list"}}).encode()))
                native = stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_call",
                    return_value=foreign if case=="config-drift" else saved))
                if case=="raced-config":
                    native.side_effect=[saved,foreign]
                stack.enter_context(patch.object(journal,"native_bound_start_preflight",return_value=state))
                if case in ("off","on-stopped","on-running"):
                    self.assertEqual(journal.native_bound_inert_saved_state(prior["id"],"strategies"),
                        "off-stopped" if case=="off" else case)
                else:
                    with self.assertRaises(SharedOperationError):
                        journal.native_bound_inert_saved_state(prior["id"],"strategies")
                store._persist_record.assert_not_called()

    def test_restored_inert_runtime_failure_belongs_to_selected_predecessor(self):
        import shared_apply_operation as journal
        prior = {"id":"a"*32,"page":"strategies","base":"b"*64,
                 "candidate":"c"*64,"changed_fields":["general.enabled"]}
        failed = {"id":"d"*32,"page":"strategies","base":prior["candidate"],
                  "candidate":"e"*64,"changed_fields":["strategy.trafficargs"]}
        def pin(d):
            return {"schema":1,"generation":d["id"],"candidate_sha256":d["candidate"],
                    "root_sha256":"f"*64,"seal_sha256":"1"*64}
        restored = {"schema":1,"phase":"restored","detail":failed,"previous":prior,
                    "manifest":pin(failed),"previous_manifest":pin(prior)}
        with tempfile.TemporaryDirectory() as root:
            store = SharedApplyOperation(Path(root)/"journal")
            store._persist_record(restored)
            self.assertTrue(journal.restored_inert_owner(restored))
            with self.assertRaises(SharedOperationError):
                store.record_runtime_exit(failed["id"])
            actual = store.record_runtime_exit(prior["id"])
            self.assertEqual(actual["failure"]["operation_id"],prior["id"])
            self.assertEqual(actual["failure"]["code"],"ENGINE_EXIT_AFTER_READY")
            self.assertEqual(committed_owner(actual),prior)
            self.assertEqual(journal.committed_manifest(actual),pin(prior))
            self.assertTrue(journal.restored_inert_owner(actual))
            self.assertTrue(journal._bound_inert_failure_scope(actual))
            self.assertEqual(store.record_runtime_exit(prior["id"]),actual)
            wrong = {**actual,"failure":{**actual["failure"],"operation_id":failed["id"]}}
            with self.assertRaises(SharedOperationError):
                store._persist_record(wrong)
            with self.assertRaises(SharedOperationError):
                store._persist_record({**actual,"previous_manifest":{**pin(prior),"schema":2}})
            with self.assertRaises(SharedOperationError):
                store.clear_runtime_exit(failed["id"])
            self.assertEqual(store.read(),actual)
            self.assertEqual(store.clear_runtime_exit(prior["id"]),restored)
            self.assertEqual(store.read(),restored)




    def test_restored_voice_lineage_runtime_failure_and_exact_page(self):
        import shared_apply_operation as journal
        import os
        for page, prior_page in (("voice","strategies"), ("voice","voice"), ("strategies","voice")):
            with self.subTest(page=page, prior=prior_page), tempfile.TemporaryDirectory() as folder:
                prior = {"id":"a"*32,"page":prior_page,"base":"b"*64,
                         "candidate":"c"*64,"changed_fields":["general.enabled"] if prior_page == "strategies"
                         else ["voice.telegram.enabled"]}
                failed = {"id":"d"*32,"page":page,"base":prior["candidate"],
                          "candidate":"e"*64,"changed_fields":["strategy.trafficargs"] if page == "strategies"
                          else ["voice.telegram.enabled"]}
                def pin(d):
                    return {"schema":1,"generation":d["id"],"candidate_sha256":d["candidate"],
                            "root_sha256":"f"*64,"seal_sha256":"1"*64}
                restored = {"schema":1,"phase":"restored","detail":failed,"previous":prior,
                            "manifest":pin(failed),"previous_manifest":pin(prior)}
                store = SharedApplyOperation(Path(folder)/"journal")
                store._persist_record(restored)
                self.assertTrue(journal.restored_inert_owner(restored))
                self.assertTrue(journal._bound_inert_failure_scope(restored))
                with self.assertRaises(SharedOperationError):
                    store.record_runtime_exit(failed["id"])
                actual = store.record_runtime_exit(prior["id"])
                self.assertEqual(actual["failure"]["operation_id"],prior["id"])
                self.assertEqual(store.clear_runtime_exit(prior["id"]),restored)
                wrong_page = "strategies" if prior_page == "voice" else "voice"
                with ExitStack() as stack:
                    stack.enter_context(patch.object(journal.sys,"platform","freebsd15"))
                    stack.enter_context(patch.object(os,"geteuid",return_value=0))
                    stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                    stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                    root = stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root"))
                    with self.assertRaises(SharedOperationError):
                        journal.native_bound_inert_saved_state(prior["id"],wrong_page)
                    with self.assertRaises(SharedOperationError):
                        journal.native_bound_inert_exit_gate(prior["id"],wrong_page,101,102)
                    root.assert_not_called()
                for bad in ({**failed,"candidate":prior["candidate"],"changed_fields":[]},
                            {**failed,"base":"0"*64}, {**failed,"page":"foreign"}):
                    self.assertFalse(journal.restored_inert_owner({**restored,"detail":bad}))

    def test_found_staged_temp_inode_requires_two_durable_owner_steps(self):
        with tempfile.TemporaryDirectory() as root:
            store = SharedApplyOperation(Path(root) / "journal")
            d = {"id": "a" * 32, "page": "strategies", "base": "b" * 64,
                 "candidate": "c" * 64, "changed_fields": []}
            changes = {"youtube": ("example.com\\n", "new.example.com\\n"),
                       "user": ("example.org\\n", "new.example.org\\n"),
                       "auto": ("", "")}
            rows = {k: {"before": before, "after": after, "before_status": "present"}
                    for k, (before, after) in changes.items()}
            plan = json.dumps({"page": "strategies", "result": "prepared",
                               "dependencies": d["base"], "found_batch": rows,
                               "found_intent": {"config_revision": d["base"],
                                                "commit_authorized": False}}).encode()
            store.prepare_found(d, plan, lambda _: True)
            store.advance_found_files("found-files-writing", d, plan,
                                      lambda *_: True)
            self.assertEqual(store.read()["found"]["stages"], {})
            make_pin = lambda name, inode: {
                "device": 13, "inode": inode, "mtime_ns": 900,
                "size": len(rows[name]["after"].encode()),
                "sha256": hashlib.sha256(rows[name]["after"].encode()).hexdigest()}
            yp, up = make_pin("youtube", 20), make_pin("user", 21)
            with self.assertRaisesRegex(SharedOperationError, "source reordered"):
                store.advance_found_stage(d, plan, "user", "ready", up,
                                          lambda *_: True)
            with self.assertRaisesRegex(SharedOperationError, "not ready"):
                store.advance_found_stage(d, plan, "youtube", "installed", yp,
                                          lambda *_: True)
            before = (store.root / "operation.json").read_bytes()
            with self.assertRaisesRegex(SharedOperationError, "witness refused"):
                store.advance_found_stage(d, plan, "youtube", "ready", yp,
                                          lambda *_: False)
            self.assertEqual((store.root / "operation.json").read_bytes(), before)
            for name, pin in (("youtube", yp), ("user", up)):
                store.advance_found_stage(d, plan, name, "ready", pin,
                                          lambda phase, raw, n, p:
                                              phase == "ready" and n == name and p == pin)
                self.assertEqual(store.read()["found"]["stages"][name]["state"], "ready")
                with self.assertRaisesRegex(SharedOperationError, "not ready"):
                    other_pin = {**pin, "inode": pin["inode"] + 90}
                    store.advance_found_stage(d, plan, name, "installed", other_pin,
                                              lambda *_: True)
                store.advance_found_stage(d, plan, name, "installed", pin,
                                          lambda *_: True)
            self.assertEqual(set(store.read()["found"]["stages"]), {"youtube", "user"})
            with self.assertRaisesRegex(SharedOperationError, "original staged found"):
                store.advance_found_stage(d, plan, "auto", "ready", yp,
                                          lambda *_: True)
            self.assertFalse(native_lifecycle_gate("common-apply", root=store.root)["safe_to_mutate"])
            post = trivial_post()
            post["youtube"].update(device=yp["device"], inode=yp["inode"],
                                   mtime_ns=yp["mtime_ns"], size=yp["size"],
                                   sha256=yp["sha256"])
            post["user"].update(device=up["device"], inode=up["inode"],
                                mtime_ns=up["mtime_ns"], size=up["size"],
                                sha256=up["sha256"])
            store.advance_found_files("found-files-written", d, plan,
                                      lambda *_: True, post_images=post)
            self.assertEqual(store.read()["phase"], "found-files-written")
            self.assertEqual(store.read()["found"]["stages"]["youtube"]["state"], "installed")

    def test_found_prepared_pristine_recovery_reuses_one_journal_and_old_owner(self):
        import hashlib
        with tempfile.TemporaryDirectory() as root:
            journal = SharedApplyOperation(Path(root) / "journal")
            previous = detail("a" * 32)
            for phase in ("prepared", "activating", "activated",
                          "config-saved", "committed"):
                journal.advance(phase, previous)
            d = {"id": "b" * 32, "page": "strategies",
                 "base": previous["candidate"], "candidate": "c" * 64,
                 "changed_fields": ["hostlist.youtubedomains"]}
            plan = json.dumps({
                "result": "prepared", "page": "strategies",
                "dependencies": d["base"],
                "changed_fields": d["changed_fields"],
                "found_intent": {"config_revision": d["base"],
                                 "commit_authorized": False},
                "found_batch": {"youtube": {}, "user": {}, "auto": {}}
            }).encode()
            journal.prepare_found(d, plan, lambda _: True)
            before = (journal.root / "operation.json").read_bytes()
            calls = []
            with self.assertRaisesRegex(SharedOperationError, "runtime refused"):
                journal.finish_found_prepared_pristine(
                    d["id"], plan,
                    lambda raw, old: calls.append((raw, old)) or False)
            self.assertEqual(calls, [(plan, previous)])
            self.assertEqual(before, (journal.root / "operation.json").read_bytes())
            with self.assertRaisesRegex(SharedOperationError, "phase/plan mismatch"):
                journal.finish_found_prepared_pristine(
                    d["id"], plan + b" ", lambda *_: True)
            with self.assertRaisesRegex(SharedOperationError, "phase/plan mismatch"):
                journal.finish_found_prepared_pristine(
                    "f" * 32, plan, lambda *_: True)
            self.assertFalse(native_lifecycle_gate("common-apply", root=journal.root)["safe_to_mutate"])
            result = journal.finish_found_prepared_pristine(
                d["id"], plan, lambda raw, old: raw == plan and old == previous)
            self.assertEqual(result["phase"], "restored")
            self.assertEqual(result["previous"], previous)
            self.assertNotIn("found", result)
            self.assertEqual(journal.read(), result)
            self.assertEqual(committed_owner(result), previous)
            self.assertTrue(native_lifecycle_gate("common-apply", root=journal.root)["safe_to_mutate"])
            self.assertEqual((journal.root / "operation.json").stat().st_mode & 0o777, 0o600)
            with self.assertRaisesRegex(SharedOperationError, "phase/plan mismatch"):
                journal.finish_found_prepared_pristine(
                    d["id"], plan, lambda *_: True)
            self.assertEqual(journal.read(), result)

    def test_found_prepared_pristine_refuses_later_phases_and_modified_plan(self):
        with tempfile.TemporaryDirectory() as root:
            journal = SharedApplyOperation(Path(root) / "journal")
            d = {"id": "b" * 32, "page": "strategies",
                 "base": "a" * 64, "candidate": "c" * 64, "changed_fields": []}
            original = {
                "result": "prepared", "page": "strategies",
                "dependencies": d["base"], "changed_fields": [],
                "found_intent": {"config_revision": d["base"],
                                 "commit_authorized": False},
                "found_batch": {"youtube": {}, "user": {}, "auto": {}}
            }
            plan = json.dumps(original).encode()
            journal.prepare_found(d, plan, lambda _: True)
            invalid = dict(original, changed_fields=["hostlist.userdomains"])
            # Changing the plan also changes its SHA; reject before trusting
            # any source fields or running the attestation callback.
            with self.assertRaisesRegex(SharedOperationError, "phase/plan mismatch"):
                journal.finish_found_prepared_pristine(
                    d["id"], json.dumps(invalid).encode(),
                    lambda *_: True)
            # Source remains untouched in the journal after refusal.
            self.assertEqual(journal.read()["phase"], "prepared")
            journal.advance_found_files(
                "found-files-writing", d, plan, lambda *_: True)
            before = (journal.root / "operation.json").read_bytes()
            with self.assertRaisesRegex(SharedOperationError, "phase/plan mismatch"):
                journal.finish_found_prepared_pristine(
                    d["id"], plan, lambda *_: True)
            self.assertEqual((journal.root / "operation.json").read_bytes(), before)
            self.assertFalse(native_lifecycle_gate("common-apply", root=journal.root)["safe_to_mutate"])

    def test_found_prepared_pristine_first_install_retains_no_previous_owner(self):
        with tempfile.TemporaryDirectory() as root:
            journal = SharedApplyOperation(Path(root) / "journal")
            d = {"id": "b" * 32, "page": "strategies",
                 "base": "a" * 64, "candidate": "c" * 64, "changed_fields": []}
            plan = json.dumps({
                "result": "prepared", "page": "strategies",
                "dependencies": d["base"], "changed_fields": [],
                "found_intent": {"config_revision": d["base"],
                                 "commit_authorized": False},
                "found_batch": {"youtube": {}, "user": {}, "auto": {}}
            }).encode()
            journal.prepare_found(d, plan, lambda _: True)
            witnessed = []
            completed = journal.finish_found_prepared_pristine(
                d["id"], plan, lambda raw, previous:
                    witnessed.append(previous) is None and previous is None)
            self.assertEqual(witnessed, [None])
            self.assertEqual(completed["phase"], "restored")
            self.assertNotIn("previous", completed)
            self.assertIsNone(committed_owner(completed))

    def test_found_config_wal_pre_save_and_post_save_is_strictly_nonterminal(self):
        import hashlib
        with tempfile.TemporaryDirectory() as temporary:
            store = SharedApplyOperation(Path(temporary) / "shared-apply")
            detail_found = {"id": "e" * 32, "page": "strategies",
                            "base": "a" * 64, "candidate": "b" * 64,
                            "changed_fields": []}
            plan = json.dumps({
                "page": "strategies", "result": "prepared",
                "dependencies": detail_found["base"],
                "found_intent": {"config_revision": detail_found["base"],
                                 "commit_authorized": False},
                "found_batch": {name: {"before": "", "after": "", "before_status": "present"}
                                for name in ("youtube", "user", "auto")}
            }, separators=(",", ":")).encode()
            store.prepare_found(detail_found, plan, lambda _: True)
            store.advance_found_files("found-files-writing", detail_found,
                                      plan, lambda *_: True)
            store.advance_found_files("found-files-written", detail_found,
                                      plan, lambda *_: True, post_images=trivial_post())
            sequence = []
            for phase in ("found-config-saving", "found-config-saved"):
                record_before = (store.root / "operation.json").read_bytes()
                with self.assertRaisesRegex(SharedOperationError, "witness refused"):
                    store.advance_found_config(phase, detail_found, plan,
                                               lambda *_: False)
                self.assertEqual((store.root / "operation.json").read_bytes(),
                                 record_before)
                with self.assertRaisesRegex(SharedOperationError, "state/plan mismatch"):
                    store.advance_found_config(phase, detail_found, plan + b" ",
                                               lambda *_: True)
                persisted = store.advance_found_config(
                    phase, detail_found, plan,
                    lambda p, raw: (sequence.append(p) or raw == plan))
                self.assertEqual(store.read(), persisted)
                self.assertEqual(persisted["phase"], phase)
                self.assertEqual(persisted["found"]["plan_sha256"],
                                 hashlib.sha256(plan).hexdigest())
                self.assertEqual((store.root / "operation.json").stat().st_mode & 0o777, 0o600)
                self.assertFalse(native_lifecycle_gate("common-apply", root=store.root)["safe_to_mutate"])
                for illegal in ("committed", "restored", "requires-review",
                                "config-saved", "activated"):
                    with self.assertRaisesRegex(
                            SharedOperationError, "found files require original durable"):
                        store.advance(illegal, detail_found)
            self.assertEqual(sequence, ["found-config-saving", "found-config-saved"])
            with self.assertRaisesRegex(SharedOperationError, "state/plan mismatch"):
                store.advance_found_config(
                    "found-config-saving", detail_found, plan, lambda *_: True)
            with self.assertRaisesRegex(SharedOperationError, "prepared-only"):
                store.recover_prepared(detail_found["id"], lambda: True)
            self.assertEqual(store.read()["phase"], "found-config-saved")

    def test_found_config_attempt_refused_before_files_written(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SharedApplyOperation(Path(temporary) / "shared-apply")
            d = {"id": "d" * 32, "page": "strategies",
                 "base": "a" * 64, "candidate": "b" * 64,
                 "changed_fields": []}
            plan = json.dumps({
                "page": "strategies", "result": "prepared",
                "dependencies": d["base"],
                "found_intent": {"config_revision": d["base"],
                                 "commit_authorized": False},
                "found_batch": {"youtube": {}, "user": {}, "auto": {}}
            }).encode()
            store.prepare_found(d, plan, lambda _: True)
            before = (store.root / "operation.json").read_bytes()
            with self.assertRaisesRegex(SharedOperationError, "state/plan mismatch"):
                store.advance_found_config("found-config-saving", d, plan,
                                           lambda *_: True)
            self.assertEqual((store.root / "operation.json").read_bytes(), before)
            with self.assertRaisesRegex(SharedOperationError, "missing original intent"):
                store._persist_record(
                    {"schema": 1, "phase": "found-config-saving", "detail": d})
            self.assertEqual((store.root / "operation.json").read_bytes(), before)
            with self.assertRaisesRegex(SharedOperationError, "invalid original found Config"):
                store.advance_found_config("committed", d, plan, lambda *_: True)

    def test_found_physical_write_intent_is_fsynced_before_any_file_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = SharedApplyOperation(Path(tmp) / "shared-apply")
            d = {"id": "c" * 32, "page": "strategies", "base": "a" * 64,
                 "candidate": "b" * 64, "changed_fields": []}
            plan = json.dumps({
                "page": "strategies", "result": "prepared",
                "dependencies": d["base"],
                "found_intent": {"config_revision": d["base"],
                                 "commit_authorized": False},
                "found_batch": {name: {"before": "", "after": "", "before_status": "present"}
                                for name in ("youtube", "user", "auto")},
            }).encode()
            journal.prepare_found(d, plan, lambda b: b == plan)
            steps = []
            for phase in ("found-files-writing", "found-files-written"):
                with self.assertRaisesRegex(SharedOperationError, "witness refused"):
                    journal.advance_found_files(
                        phase, d, plan, lambda *_: False,
                        post_images=trivial_post() if phase == "found-files-written" else None)
                with self.assertRaisesRegex(SharedOperationError, "state/plan mismatch"):
                    journal.advance_found_files(phase, d, plan + b"\n",
                                                lambda *_: True)
                record = journal.advance_found_files(
                    phase, d, plan,
                    lambda p, raw: (steps.append(p) or raw == plan),
                    post_images=trivial_post() if phase == "found-files-written" else None)
                self.assertEqual(record["phase"], phase)
                self.assertEqual(journal.read(), record)
                self.assertEqual(
                    (journal.root / "operation.json").stat().st_mode & 0o777,
                    0o600)
                self.assertFalse(native_lifecycle_gate(
                    "common-apply", root=journal.root)["safe_to_mutate"])
                for legacy in ("activated", "restored", "config-saved", "committed"):
                    with self.assertRaises(SharedOperationError):
                        journal.advance(legacy, d)
            self.assertEqual(steps, ["found-files-writing", "found-files-written"])
            with self.assertRaisesRegex(SharedOperationError, "state/plan mismatch"):
                journal.advance_found_files(
                    "found-files-writing", d, plan, lambda *_: True)
            with self.assertRaisesRegex(SharedOperationError, "prepared-only"):
                journal.recover_prepared(d["id"], lambda: True)

    def test_found_file_phase_cannot_be_forged_from_ordinary_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = SharedApplyOperation(Path(tmp) / "shared-apply")
            old = detail("f" * 32)
            journal.advance("prepared", old)
            before = (journal.root / "operation.json").read_bytes()
            with self.assertRaises(SharedOperationError):
                journal.advance_found_files(
                    "found-files-writing", old, b'{"plan":1}', lambda *_: True)
            self.assertEqual((journal.root / "operation.json").read_bytes(), before)
            forged = json.loads(before)
            forged["phase"] = "found-files-writing"
            with self.assertRaisesRegex(SharedOperationError, "missing original intent"):
                journal._persist_record(forged)
            self.assertEqual((journal.root / "operation.json").read_bytes(), before)

    def test_found_intent_is_one_durable_original_record_not_ordinary_apply(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "shared-apply")
            old = detail("a" * 32)
            for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                store.advance(phase, old)
            found = {"id": "b" * 32, "page": "strategies",
                     "base": old["candidate"], "candidate": "c" * 64,
                     "changed_fields": []}
            body = json.dumps({"page": "strategies", "result": "prepared",
                "dependencies": found["base"],
                "found_intent": {"config_revision": found["base"],
                                 "commit_authorized": False},
                "found_batch": {"youtube": {}, "user": {}, "auto": {}}
            }, separators=(",", ":")).encode()
            called = []
            prepared = store.prepare_found(
                found, body, lambda content: (called.append(content) or True))
            self.assertEqual(called, [body])
            self.assertEqual(prepared["phase"], "prepared")
            self.assertEqual(prepared["previous"], old)
            self.assertEqual(prepared["found"], {
                "schema": 1, "kind": "sealed-five-editor-three-file-intent",
                "plan_sha256": hashlib.sha256(body).hexdigest(),
                "sources": ["youtube", "user", "auto"]})
            physical = (store.root / "operation.json").read_bytes()
            self.assertEqual(store.read(), prepared)
            self.assertEqual((store.root / "operation.json").stat().st_mode & 0o777, 0o600)
            self.assertFalse(native_lifecycle_gate("common-apply", root=store.root)["safe_to_mutate"])
            for phase in ("activating", "restored", "config-saved", "committed"):
                with self.assertRaises(SharedOperationError):
                    store.advance(phase, found)
                self.assertEqual((store.root / "operation.json").read_bytes(), physical)
            with self.assertRaisesRegex(SharedOperationError, "prepared-only"):
                store.recover_prepared(found["id"], lambda: True)
            self.assertEqual(store.read(), prepared)

    def test_found_prepared_refuses_unsealed_or_nonterminal_reuse_without_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "shared-apply")
            found = {"id": "c" * 32, "page": "strategies",
                     "base": "a" * 64, "candidate": "b" * 64,
                     "changed_fields": []}
            base_plan = {"page": "strategies", "result": "prepared",
                         "dependencies": found["base"],
                         "found_intent": {"config_revision": found["base"],
                                          "commit_authorized": False},
                         "found_batch": {"youtube": {}, "user": {}, "auto": {}}}
            def raw(x):
                return json.dumps(x).encode()
            for changed in (
                {"page": "voice"},
                {"found_batch": {"youtube": {}, "auto": {}, "user": {}}},
                {"found_intent": {"config_revision": found["base"],
                                  "commit_authorized": True}},
                {"dependencies": "f" * 64},
                {"found_batch": {}},
            ):
                with self.subTest(changed=changed):
                    with self.assertRaisesRegex(SharedOperationError, "unqualified"):
                        store.prepare_found(found, raw({**base_plan, **changed}),
                                            lambda _: True)
            with self.assertRaisesRegex(SharedOperationError, "unverified"):
                store.prepare_found(found, raw(base_plan), lambda _: False)
            self.assertFalse(store.root.exists())
            good = store.prepare_found(found, raw(base_plan), lambda _: True)
            before = (store.root / "operation.json").read_bytes()
            with self.assertRaisesRegex(SharedOperationError, "unfinished"):
                store.prepare_found({**found, "id": "d" * 32},
                                    raw(base_plan), lambda _: True)
            self.assertEqual((store.root / "operation.json").read_bytes(), before)
            record = json.loads(before)
            record["found"]["plan_sha256"] = "bad"
            (store.root / "operation.json").write_text(json.dumps(record))
            with self.assertRaisesRegex(SharedOperationError, "invalid sealed found"):
                store.read()

    # Retired private Telegram PoC migration/rollback test matrix was removed
    # by owner decision. Only active shared Apply durability is exercised here.

    def test_reviewed_native_only_proved_auto_transition_may_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "shared-apply")
            old = {"id": "a" * 32, "page": "strategies", "base": "e" * 64,
                   "candidate": "c" * 64, "changed_fields": []}
            fresh = {"id": "b" * 32, "page": "strategies",
                     "base": old["candidate"], "candidate": "d" * 64,
                     "changed_fields": ["hostlist.mode"]}
            for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                store.advance(phase, old)
            for phase in ("prepared", "activating", "activated", "requires-review"):
                store.advance(phase, fresh)
            before = store.read()
            self.assertEqual(store.reviewed_native_detail(), fresh)
            with self.assertRaises(SharedOperationError):
                store.advance("committed", fresh)  # generic bypass remains banned
            for ident, proof in (("f" * 32, lambda: True),
                                 (fresh["id"], lambda: False),
                                 (fresh["id"], None)):
                with self.assertRaises(SharedOperationError):
                    store.finish_reviewed_native(ident, proof)
                self.assertEqual(store.read(), before)
            proof = store.finish_reviewed_native(fresh["id"], lambda: True)
            self.assertEqual(proof["phase"], "committed")
            self.assertEqual(committed_owner(proof), fresh)
            self.assertEqual(proof["previous"], old)
            with self.assertRaises(SharedOperationError):
                store.reviewed_native_detail()
        for kind in ("unrelated-field", "wrong-base", "unchanged",
                     "wrong-page", "first-install"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                store = SharedApplyOperation(Path(tmp) / "shared-apply")
                old = {"id": "a" * 32, "page": "strategies", "base": "e" * 64,
                       "candidate": "c" * 64, "changed_fields": []}
                fresh = {"id": "b" * 32, "page": "strategies",
                         "base": old["candidate"], "candidate": "d" * 64,
                         "changed_fields": ["hostlist.mode"]}
                if kind != "first-install":
                    for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                        store.advance(phase, old)
                if kind == "unrelated-field":
                    fresh["changed_fields"] = ["hostlist.userdomains"]
                elif kind == "wrong-base":
                    fresh["base"] = "f" * 64
                elif kind == "unchanged":
                    fresh["candidate"] = fresh["base"]
                elif kind == "wrong-page":
                    fresh["page"] = "voice"
                for phase in ("prepared", "activating", "requires-review"):
                    store.advance(phase, fresh)
                before = store.read()
                with self.assertRaises(SharedOperationError):
                    store.finish_reviewed_native(fresh["id"], lambda: True)
                self.assertEqual(store.read(), before)

    def test_original_epoch_must_complete_before_terminal_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "shared-apply")
            current = detail("e" * 32)
            for phase in ("prepared", "activating", "activated"):
                store.advance(phase, current)
            with self.assertRaises(SharedOperationError):
                store.advance("epoch-finalizing", detail("f" * 32))
            store.advance("epoch-finalizing", current)
            self.assertIsNone(committed_owner(store.read()))
            with self.assertRaises(SharedOperationError):
                store.advance("prepared", detail("f" * 32))
            with self.assertRaises(SharedOperationError):
                store.advance("activated", current)
            store.advance("requires-review", current)
            self.assertIsNone(committed_owner(store.read()))
            with self.assertRaises(SharedOperationError):
                store.advance("committed", current)
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "shared-apply")
            current = detail("c" * 32)
            for phase in ("prepared", "activating", "activated",
                          "epoch-finalizing", "committed"):
                store.advance(phase, current)
            self.assertEqual(committed_owner(store.read()), current)
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedApplyOperation(Path(tmp) / "shared-apply")
            current = detail("a" * 32)
            for phase in ("prepared", "activating", "activated", "config-saved"):
                store.advance(phase, current)
            with self.assertRaises(SharedOperationError):
                store.advance("epoch-finalizing", current)

    def test_retired_telegram_predecessor_api_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            j=SharedApplyOperation(Path(tmp)/"shared-apply")
            for phase in ("legacy-quiescing", "legacy-marker-retired",
                          "legacy-common-committing", "legacy-rollback-marker"):
                with self.assertRaises(SharedOperationError):
                    j.advance(phase, detail())
            self.assertFalse(hasattr(j, "prepare_legacy_predecessor"))
            self.assertFalse(hasattr(j, "begin_legacy_quiesce"))
            self.assertFalse(j.root.exists())
            cli=BACKEND/"shared_apply_operation.py"
            result=subprocess.run([sys.executable,str(cli),"arm-legacy",
                                   "1"*32,"a"*64,"b"*64,"-"],
                                  capture_output=True,text=True,check=False)
            self.assertEqual(64,result.returncode)
            j.advance("prepared",detail())
            target=j.root/"operation.json"
            record=json.loads(target.read_text())
            record["legacy_predecessor"]="c"*64
            target.write_text(json.dumps(record))
            with self.assertRaisesRegex(SharedOperationError,"invalid common Apply record"):
                j.read()

    def test_remove_prepared_cold_recovery_has_exact_old_journal_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SharedApplyOperation(root/"shared-apply")
            old = detail("a"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase, old)
            state = root/"extra-resources"
            (state/"transaction").mkdir(parents=True)
            journal = state/"transaction/journal.json"
            resource = {"schema":1,"mode":"remove","phase":"restarting",
                        "previous":{"lua/extra.lua":"e"*64},"incoming":{},
                        "source_commit":"f"*40,
                        "native_owner":{"id":old["id"],"page":old["page"],
                                        "candidate":old["candidate"]}}
            journal.write_text(json.dumps(resource))
            self.assertIsNone(native_remove_prepared_trial(store.root,state))
            new = {"id":"b"*32,"page":"strategies",
                   "base":old["candidate"],"candidate":old["candidate"],
                   "changed_fields":[]}
            store.advance("prepared",new)
            self.assertEqual(native_remove_prepared_trial(store.root,state),
                             {"id":new["id"],"phase":"prepared","old":resource["native_owner"]})
            store.advance("activating",new)
            self.assertEqual(native_remove_prepared_trial(store.root,state),
                             {"id":new["id"],"phase":"activating",
                              "old":resource["native_owner"]})
            store.advance("activated",new)
            self.assertEqual(native_remove_prepared_trial(store.root,state),
                             {"id":new["id"],"phase":"activated",
                              "old":resource["native_owner"]})
            before = (store.root/"operation.json").read_bytes()
            for bad in ("stopping","publishing","completed"):
                resource["phase"] = bad
                journal.write_text(json.dumps(resource))
                with self.assertRaisesRegex(SharedOperationError,"no quarantined"):
                    native_remove_prepared_trial(store.root,state)
            resource["phase"]="restarting"
            resource["native_owner"]["id"]="c"*32
            journal.write_text(json.dumps(resource))
            with self.assertRaisesRegex(SharedOperationError,"foreign or changed"):
                native_remove_prepared_trial(store.root,state)
            resource["native_owner"]["id"]=old["id"]
            journal.write_text(json.dumps(resource))
            self.assertEqual((store.root/"operation.json").read_bytes(),before)
            store.finish_activated_restore(new["id"],old["id"],lambda:True)
            self.assertIsNone(native_remove_prepared_trial(store.root,state))

    def test_remove_config_saved_can_restore_only_unchanged_old_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SharedApplyOperation(root/"shared-apply")
            old = detail("a"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase,old)
            state = root/"extra-resources"
            (state/"transaction").mkdir(parents=True)
            resource = {
                "schema":1,"mode":"remove","phase":"restarting",
                "previous":{"lua/custom.lua":"e"*64},"incoming":{},
                "source_commit":"f"*40,
                "native_owner":{"id":old["id"],"page":old["page"],
                                "candidate":old["candidate"]},
            }
            path = state/"transaction/journal.json"
            path.write_text(json.dumps(resource))
            trial = {"id":"b"*32,"page":"strategies",
                     "base":old["candidate"],"candidate":old["candidate"],
                     "changed_fields":[]}
            for phase in ("prepared","activating","activated","config-saved"):
                store.advance(phase,trial)
            self.assertEqual(native_remove_prepared_trial(store.root,state)["phase"],
                             "config-saved")
            self.assertTrue(native_lifecycle_gate(
                "common-recover-saved",root=store.root)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate(
                "common-recover-activated",root=store.root)["safe_to_mutate"])
            # Generic journal writer remains forbidden to roll back a saved
            # ordinary Apply; only the Remove-specific verified method works.
            with self.assertRaisesRegex(SharedOperationError,"illegal"):
                store.advance("restored",trial)
            with self.assertRaisesRegex(SharedOperationError,"predecessor"):
                store.finish_saved_remove_restore(trial["id"],"c"*32,lambda:True,state)
            with self.assertRaisesRegex(SharedOperationError,"attested"):
                store.finish_saved_remove_restore(trial["id"],old["id"],lambda:False,state)
            self.assertEqual(store.read()["phase"],"config-saved")
            for bad_phase in ("stopping","publishing","completed"):
                resource["phase"]=bad_phase
                path.write_text(json.dumps(resource))
                with self.assertRaisesRegex(SharedOperationError,"no quarantined"):
                    store.finish_saved_remove_restore(trial["id"],old["id"],lambda:True,state)
            resource["phase"]="restarting"
            resource["native_owner"]["id"]="c"*32
            path.write_text(json.dumps(resource))
            with self.assertRaisesRegex(SharedOperationError,"foreign"):
                store.finish_saved_remove_restore(trial["id"],old["id"],lambda:True,state)
            resource["native_owner"]["id"]=old["id"]
            path.write_text(json.dumps(resource))
            attests=[]
            restored=store.finish_saved_remove_restore(
                trial["id"],old["id"],lambda: (attests.append("old-live") or True),state)
            self.assertEqual(["old-live"],attests)
            self.assertEqual(restored["phase"],"restored")
            self.assertEqual(old,committed_owner(restored))
            with self.assertRaisesRegex(SharedOperationError,"config-saved"):
                store.finish_saved_remove_restore(trial["id"],old["id"],lambda:True,state)
            with self.assertRaisesRegex(SharedOperationError,"saved-only"):
                store.finish_saved(trial["id"],lambda:True)

    def test_remove_config_saved_refuses_modified_strategies_or_voice(self):
        for changed in (["strategy.tcp"],[],):
            with self.subTest(changed=changed):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp)
                    j=SharedApplyOperation(root/"shared-apply")
                    old=detail("a"*32)
                    for phase in ("prepared","activating","activated","config-saved","committed"):
                        j.advance(phase,old)
                    state=root/"extra-resources"
                    (state/"transaction").mkdir(parents=True)
                    resource={"schema":1,"mode":"remove","phase":"restarting",
                         "previous":{"lua/extra.lua":"e"*64},"incoming":{},
                         "source_commit":"f"*40,
                         "native_owner":{"id":old["id"],"page":old["page"],
                                         "candidate":old["candidate"]}}
                    (state/"transaction/journal.json").write_text(json.dumps(resource))
                    new={"id":"b"*32,"page":"strategies",
                         "base":old["candidate"],
                         "candidate":("d"*64 if not changed else old["candidate"]),
                         "changed_fields":changed}
                    for phase in ("prepared","activating","activated","config-saved"):
                        j.advance(phase,new)
                    with self.assertRaisesRegex(SharedOperationError,"foreign or changed"):
                        j.finish_saved_remove_restore(new["id"],old["id"],lambda:True,state)
                    self.assertEqual(j.read()["phase"],"config-saved")

    def test_remove_saved_finish_cli_refuses_non_fd9_authority(self):
        result=subprocess.run(
            [sys.executable,str(BACKEND/"shared_apply_operation.py"),
             "finish-remove-saved","a"*32,"b"*32],
            capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,69)
        self.assertNotIn("Traceback",result.stderr)

    def test_native_trial_requires_existing_pinned_old_owner_and_restart_phase(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SharedApplyOperation(root/"shared-apply")
            old = detail("a"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase, old)
            state = root/"extra-resources"
            (state/"transaction").mkdir(parents=True)
            trial_journal = state/"transaction/journal.json"
            transaction = {"schema":1,"mode":"remove","phase":"restarting",
                "previous":{"lua/custom.lua":"e"*64},"incoming":{},
                "source_commit":"f"*40,
                "native_owner":{"id":old["id"],"page":old["page"],
                                "candidate":old["candidate"]}}
            trial_journal.write_text(json.dumps(transaction))
            self.assertEqual(native_remove_trial_context(store.root,state),
                             transaction["native_owner"])
            for phase in ("stopping","publishing","completed"):
                transaction["phase"] = phase
                trial_journal.write_text(json.dumps(transaction))
                with self.assertRaisesRegex(SharedOperationError,"no prepared"):
                    native_remove_trial_context(store.root,state)
            transaction["phase"] = "restarting"
            transaction["native_owner"]["id"] = "f"*32
            trial_journal.write_text(json.dumps(transaction))
            with self.assertRaisesRegex(SharedOperationError,"previous common owner"):
                native_remove_trial_context(store.root,state)
            transaction["native_owner"]["id"] = old["id"]
            trial_journal.write_text(json.dumps(transaction))
            next_detail = {"id":"c"*32,"page":"strategies",
                           "base":old["candidate"],"candidate":old["candidate"],
                           "changed_fields":[]}
            store.advance("prepared",next_detail)
            with self.assertRaisesRegex(SharedOperationError,"previous common owner"):
                native_remove_trial_context(store.root,state)

    def test_inert_remove_rollback_witness_requires_original_pin(self):
        import os
        import shared_apply_operation as journal
        from unittest.mock import Mock
        sys.path.insert(0,str(BACKEND.parent))
        import extra_resources_transaction as resources
        old,op,base,seal="a"*32,"b"*32,"c"*64,"d"*64
        detail={"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        prior={**detail,"id":old}
        owner={k:prior[k] for k in ("id","page","candidate")}
        resource={"owner":owner,"upstream":{"lua/native.lua":"e"*64},
                  "journal":{"phase":"restarting","native_owner":owner,"trial_binding":{
                     "owner":{k:detail[k] for k in ("id","page","candidate")},"seal_sha256":seal}}}
        digest=hashlib.sha256(json.dumps(resource,sort_keys=True,separators=(",",":"),
                              ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
        rollback={**resource,"journal":{**resource["journal"],"rollback_intent":True},
                  "locations":{"lua/extra.lua":"quarantine"}}
        record={"schema":1,"phase":"activated","detail":detail,"previous":prior,
            "manifest":{"schema":1,"seal_sha256":seal},"previous_manifest":{"schema":1},
            "stopped_predecessor":{"enabled":True,"remove_trial_sha256":digest,"running_sha256":"f"*64}}
        for case in ("ok","prepared-unbound","committed","restored","pin-drift","foreign-owner",
                     "foreign-seal","resource-race","missing-lock","changed-config"):
            with self.subTest(case=case), ExitStack() as stack:
                current=record
                observed=rollback
                if case=="prepared-unbound":
                    current={k:v for k,v in record.items() if k not in ("manifest","stopped_predecessor")}
                    current["phase"]="prepared"
                elif case in ("committed","restored"):
                    current={k:v for k,v in record.items() if k!="stopped_predecessor"}
                    current["phase"]=case
                elif case=="pin-drift":
                    current={**record,"stopped_predecessor":{**record["stopped_predecessor"],"remove_trial_sha256":"9"*64}}
                elif case=="foreign-owner": observed={**rollback,"owner":{**owner,"id":"9"*32}}
                elif case=="changed-config": current={**record,"detail":{**detail,"candidate":"9"*64}}
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"0" if case=="missing-lock" else "1"}))
                stack.enter_context(patch.object(journal.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(journal.os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=Mock(read=Mock(return_value=current))))
                stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",
                    return_value=observed,side_effect=[observed,{**observed,"locations":{"lua/extra.lua":"live"}}] if case=="resource-race" else None))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch.object(journal,"_native_remove_seal_digest",return_value="9"*64 if case=="foreign-seal" else seal))
                if case in ("ok","prepared-unbound","committed","restored"):
                    self.assertEqual(journal.native_attest_inert_remove_rollback(current),
                                     {"resource":observed,"sha256":digest})
                else:
                    with self.assertRaises(SharedOperationError):
                        journal.native_attest_inert_remove_rollback(current)

    def test_inert_remove_start_pair_requires_restored_wal_and_inodes(self):
        import os
        from unittest.mock import Mock
        import shared_apply_operation as journal
        sys.path.insert(0,str(BACKEND.parent))
        import extra_resources_transaction as resources
        owner={"id":"a"*32,"page":"strategies","candidate":"b"*64}
        resource={"trial_binding":{},"rollback_intent":True}
        restored={"owner":owner,"journal":resource,"locations":{"lua/extra.lua":"live"}}
        for case in ("ok","bound-trial","inode-refused","wrong-provenance","race"):
            with self.subTest(case=case), ExitStack() as stack:
                record={"phase":"restored","manifest":{"schema":1},"restored_remove_sha256":"c"*64}
                proof={"state":"trial" if case=="bound-trial" else "old","old":owner,
                       "trial":"d"*32 if case=="bound-trial" else None}
                store=Mock(read=Mock(return_value=record))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(sys,"platform","freebsd15"))
                stack.enter_context(patch.object(os,"geteuid",return_value=0))
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(journal,"native_remove_rollback_pair",return_value=proof))
                stack.enter_context(patch.object(resources,"_safe_state"))
                stack.enter_context(patch.object(resources,"_load_journal",return_value=resource))
                inodes=stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",
                    return_value=restored))
                if case=="inode-refused": inodes.side_effect=ValueError("not live")
                if case=="race": inodes.side_effect=[restored,{**restored,"locations":{}}]
                witness=stack.enter_context(patch.object(journal,"native_attest_inert_remove_rollback",
                    return_value={"resource":{} if case=="wrong-provenance" else restored}))
                if case=="ok":
                    self.assertEqual(journal.native_remove_start_pair(),proof)
                    witness.assert_called_once_with(record,restored=True)
                    self.assertEqual(inodes.call_count,2)
                else:
                    with self.assertRaises((ValueError,journal.SharedOperationError)):
                        journal.native_remove_start_pair()
                    if case=="bound-trial": inodes.assert_not_called()

    def test_inert_remove_resource_recovery_dispatch(self):
        import os
        from unittest.mock import Mock
        import shared_apply_operation as journal
        import auto_detect_effective_known as effective
        import neutral_schema3_quiescent_preimage as gate
        sys.path.insert(0,str(BACKEND.parent))
        import extra_resources_transaction as resources
        old,op,base,pin="a"*32,"b"*32,"c"*64,"d"*64
        detail={"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        prior={**detail,"id":old}
        owner={k:prior[k] for k in ("id","page","candidate")}
        def manifest(d):
            return {"schema":1,"generation":d["id"],"candidate_sha256":d["candidate"],
                    "root_sha256":"e"*64,"seal_sha256":"f"*64}
        bound={"schema":1,"phase":"activated","detail":detail,"previous":prior,
            "manifest":manifest(detail),"previous_manifest":manifest(prior),
            "stopped_predecessor":{"enabled":True,"remove_trial_sha256":pin,"running_sha256":"9"*64}}
        rj={"mode":"remove","phase":"restarting","incoming":{},"previous":{"lua/extra.lua":"e"*64},
            "native_owner":owner,"trial_binding":{"owner":{k:detail[k] for k in owner},"seal_sha256":"f"*64},
            "rollback_intent":True}
        for case in ("pending","committed-live","committed-cold","stop-refused","wrong-receipt",
                     "old","legacy","unbound-prepared","unbound-refused","restored-cold","restored-running","wrong-old"):
            with self.subTest(case=case), ExitStack() as stack:
                current=dict(bound)
                if case.startswith("committed") or case=="stop-refused":
                    current.pop("stopped_predecessor")
                    current["phase"]="committed"
                elif case=="old":
                    current={"schema":1,"phase":"committed","detail":prior,"manifest":manifest(prior)}
                elif case=="legacy":
                    current={k:v for k,v in current.items() if k not in ("manifest","previous_manifest","stopped_predecessor")}
                elif case in ("unbound-prepared", "unbound-refused"):
                    current.pop("manifest")
                    current.pop("stopped_predecessor")
                    current["phase"]="prepared"
                elif case.startswith("restored"):
                    current.pop("stopped_predecessor")
                    current.update(phase="restored",restored_remove_sha256=pin)
                expected={k:v for k,v in current.items() if k!="stopped_predecessor"}
                expected.update(phase="restored",restored_remove_sha256=pin)
                if case=="unbound-prepared": expected["manifest"]=manifest(detail)
                journal._validate_record(current)
                store=Mock(read=Mock(return_value=current))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(sys,"platform","freebsd15"))
                stack.enter_context(patch.object(os,"geteuid",return_value=0))
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(resources,"_safe_state"))
                stack.enter_context(patch.object(resources,"_load_journal",return_value=rj))
                original={"owner":owner,"locations":{"lua/extra.lua":"live" if case=="restored-running" else "quarantine"}}
                proof={"resource":original,"sha256":pin}
                witness=stack.enter_context(patch.object(journal,"native_attest_inert_remove_rollback",return_value=proof))
                stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",return_value=original))
                stack.enter_context(patch.object(journal,"_attest_restored_inert_layout"))
                stack.enter_context(patch.object(gate,"_empty_kernel"))
                stack.enter_context(patch.object(gate,"_observe_idle_producer"))
                zero=stack.enter_context(patch.object(gate,"_zero_processes"))
                if case=="restored-running": zero.side_effect=gate.QuiescentPreimageRefused("running")
                physical=stack.enter_context(patch.object(journal,"native_bound_inert_saved_state",
                    return_value="on-running" if case=="restored-running" else "on-stopped"))
                if case in ("committed-live","stop-refused"):
                    physical.side_effect=["on-running","on-stopped"]
                stop=stack.enter_context(patch.object(gate,"_run_bound_restore_joined",
                    return_value=subprocess.CompletedProcess([],70 if case=="stop-refused" else 0,b"",b"")))
                def rebind(trial):
                    self.assertEqual(trial,op)
                    if case=="unbound-refused":
                        raise effective.EffectiveKnownRefused("incomplete root")
                    resumed={**current,"manifest":manifest(detail)}
                    store.read.return_value=resumed
                    return resumed
                resume=stack.enter_context(patch("neutral_shared_apply_source_gate.native_resume_inert_remove_prepared_fd9",
                    side_effect=rebind))
                def finish(trial):
                    self.assertEqual(trial,op)
                    store.read.return_value=expected
                    return {"result":"committed" if case=="wrong-receipt" else "restored","id":op}
                joined=stack.enter_context(patch.object(effective,"native_inert_remove_recover_original_fd9",side_effect=finish))
                def run(): return effective.native_dispatch_inert_remove_recovery_fd9(
                    "9"*32 if case=="wrong-old" else old,"strategies",base)
                if case in ("stop-refused","wrong-receipt","unbound-refused","wrong-old"):
                    with self.assertRaises(effective.EffectiveKnownRefused): run()
                    if case!="wrong-receipt": joined.assert_not_called()
                else:
                    self.assertEqual(run(),"legacy" if case=="legacy" else "not-needed" if case=="old" else "restored")
                    self.assertEqual(joined.call_count,int(case in ("pending","committed-live","committed-cold","unbound-prepared")))
                    if case=="restored-running":
                        witness.assert_any_call(current,restored=True)
                self.assertEqual(stop.call_count,int(case in ("committed-live","stop-refused")))
                self.assertEqual(resume.call_count,int(case in ("unbound-prepared","unbound-refused")))

    def test_inert_remove_original_fd9_php_join(self):
        import os
        from unittest.mock import Mock, MagicMock
        import shared_apply_operation as journal
        import auto_detect_effective_known as effective
        import neutral_schema3_quiescent_preimage as gate
        old,op,base,pin="a"*32,"b"*32,"c"*64,"d"*64
        detail={"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        record={"schema":1,"phase":"committed","detail":detail,"previous":{**detail,"id":old},
                "manifest":{"schema":1},"previous_manifest":{"schema":1}}
        resource={"sha256":pin,"resource":{}}
        idle=((1,2,0,"e"*64),(1,3,0,"f"*64))
        for case in ("cold","idle","pending","wrong-pin","resource-race","queue-race",
                     "child-error","wrong-receipt","wrong-wal","post-resource-race"):
            with self.subTest(case=case), ExitStack() as stack:
                current=dict(record)
                if case in ("pending","wrong-pin"):
                    current.update(phase="activated",stopped_predecessor={"enabled":True,
                        "running_sha256":"9"*64,"remove_trial_sha256":pin if case=="pending" else "0"*64})
                restored={k:v for k,v in current.items() if k!="stopped_predecessor"}
                restored.update(phase="restored",restored_remove_sha256=pin)
                store=Mock(read=Mock(return_value=current))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(sys,"platform","freebsd15"))
                stack.enter_context(patch.object(os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                proof=stack.enter_context(patch.object(journal,"native_attest_inert_remove_rollback",return_value=resource))
                if case=="resource-race":
                    proof.side_effect=[resource,{"sha256":"9"*64,"resource":{}}]
                if case=="post-resource-race":
                    proof.side_effect=[resource,resource,{"sha256":"9"*64,"resource":{}}]
                queued=case in ("idle","queue-race")
                stack.enter_context(patch.object(gate,"_observe_idle_producer",return_value=idle if queued else None))
                queue=MagicMock(root=gate.PRODUCER_ROOT,uid=0,locked_fd=7)
                receipts=Mock(root=gate.EPOCH_ROOT)
                stack.enter_context(patch("auto_detect_post_drop._original_epoch_queue",return_value=(queue,receipts)))
                stack.enter_context(patch.object(gate,"_verify_idle_producer",return_value=()
                    if case=="queue-race" else idle))
                def child(args,*,budget,pass_fds,capture_output):
                    self.assertEqual(args[2:5],["inert-remove-recover",op,"strategies"])
                    self.assertEqual(pass_fds,(9,7) if queued else (9,))
                    self.assertEqual(args[5:],["--queue-fd=7"] if queued else [])
                    if case!="wrong-wal": store.read.return_value=restored
                    return subprocess.CompletedProcess(args,70 if case=="child-error" else 0,
                        json.dumps({"result":"committed" if case=="wrong-receipt" else "restored","id":op}).encode(),b"")
                join=stack.enter_context(patch.object(gate,"_run_bound_restore_joined",side_effect=child))
                if case in ("cold","idle","pending"):
                    self.assertEqual(effective.native_inert_remove_recover_original_fd9(op),{"result":"restored","id":op})
                    join.assert_called_once()
                    self.assertEqual(store.read(),restored)
                else:
                    with self.assertRaises(effective.EffectiveKnownRefused):
                        effective.native_inert_remove_recover_original_fd9(op)
                    if case in ("wrong-pin","resource-race","queue-race"):
                        join.assert_not_called()
                if queued: queue.exclusive.assert_called_once_with(existing_only=True)
                else: queue.exclusive.assert_not_called()

    def test_bound_remove_cold_restore_provenance(self):
        import os
        from unittest.mock import Mock
        import shared_apply_operation as journal
        prior = {"id":"a"*32,"page":"strategies","base":"b"*64,
                 "candidate":"c"*64,"changed_fields":["general.enabled"]}
        trial = {"id":"d"*32,"page":"strategies","base":prior["candidate"],
                 "candidate":prior["candidate"],"changed_fields":[]}
        def pin(d):
            return {"schema":1,"generation":d["id"],"candidate_sha256":d["candidate"],
                    "root_sha256":"e"*64,"seal_sha256":"f"*64}
        bound = {"schema":1,"phase":"committed","detail":trial,"previous":prior,
                 "manifest":pin(trial),"previous_manifest":pin(prior)}
        proof = {"resource":{"locations":{"lua/extra.lua":"quarantine"}},"sha256":"8"*64}
        restored = {**bound,"phase":"restored","restored_remove_sha256":proof["sha256"]}
        for case in ("prepared","activating","activated","config-saved","committed",
                     "wrong-config","missing-pin","resource-race","foreign-tree","kernel-refused"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                store = SharedApplyOperation(Path(folder)/"wal", owner=0)
                uid, secure = os.geteuid(), journal._secure
                stack.enter_context(patch.object(journal,"DEFAULT_ROOT",store.root))
                stack.enter_context(patch.object(journal,"_secure",side_effect=lambda path,*,directory,owner:
                    secure(path,directory=directory,owner=uid)))
                stack.enter_context(patch.object(journal.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(journal.os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                witness = stack.enter_context(patch.object(journal,"native_attest_inert_remove_rollback",return_value=proof))
                layout = stack.enter_context(patch.object(journal,"_attest_restored_inert_layout",
                    return_value=("1"*64,None,None,"1"*64)))
                stack.enter_context(patch("neutral_schema3_previous_physical._full_prior_tree",
                    return_value="9"*64 if case=="foreign-tree" else "1"*64))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._zero_processes"))
                kernel = stack.enter_context(patch("neutral_schema3_quiescent_preimage._empty_kernel",return_value="empty"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._cold_locked_producer",return_value=(None,None)))
                stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock"))
                stack.enter_context(patch("auto_detect_destination_commit._attest_managed_unchanged_found_locked"))
                stack.enter_context(patch("shared_apply_seal.verify_seal",return_value={"sha256":{"release":"2"*64}}))
                # Mock only the inherited Config fsync, not the actual WAL writer.
                real_sync = os.fsync
                config_sync = False
                def sync(fd):
                    nonlocal config_sync
                    if fd == 4 and not config_sync:
                        config_sync = True
                    else:
                        real_sync(fd)
                current = dict(bound)
                if case in ("prepared","activating","activated","config-saved"):
                    current["phase"] = case
                    if case != "prepared":
                        current["stopped_predecessor"] = {"enabled":True,"remove_trial_sha256":proof["sha256"]}
                        if case != "activating":
                            current["stopped_predecessor"]["running_sha256"] = "7"*64
                if case=="missing-pin":
                    current["phase"]="activated"
                store._persist_record(current)
                original = (store.root/"operation.json").read_bytes()
                if case=="resource-race":
                    witness.side_effect=[proof,{**proof,"sha256":"9"*64}]
                if case=="kernel-refused":
                    kernel.side_effect=SharedOperationError("foreign kernel")
                with patch.object(journal.os,"fsync",side_effect=sync):
                    if case in ("prepared","activating","activated","config-saved","committed"):
                        self.assertEqual(store._finish_bound_remove_restore_locked(current,config_fd=4,
                            config_digest=trial["base"]),restored)
                        self.assertTrue(config_sync)
                        self.assertEqual(store.read(),restored)
                        self.assertEqual(committed_owner(restored),prior)
                        self.assertTrue(journal.restored_inert_owner(restored))
                        layout.assert_called_with(restored)
                    else:
                        with self.assertRaises(SharedOperationError):
                            store._finish_bound_remove_restore_locked(current,config_fd=4,
                                config_digest="9"*64 if case=="wrong-config" else trial["base"])
                        self.assertEqual((store.root/"operation.json").read_bytes(),original)
        with tempfile.TemporaryDirectory() as folder:
            store = SharedApplyOperation(Path(folder)/"wal")
            for bad in ({**restored,"phase":"committed"},
                        {**restored,"restored_remove_sha256":"invalid"},
                        {**restored,"detail":{**trial,"candidate":"9"*64,"changed_fields":["general.enabled"]},
                         "manifest":pin({**trial,"candidate":"9"*64})}):
                with self.assertRaises(SharedOperationError):
                    store._persist_record(bad)
            store._persist_record(restored)
            failure = store.record_runtime_exit(prior["id"])
            self.assertEqual(failure["restored_remove_sha256"],proof["sha256"])
            self.assertEqual(store.clear_runtime_exit(prior["id"]),restored)

    def test_restored_remove_layout_distinct_release_only_with_provenance(self):
        import shared_apply_operation as journal
        from voice_live_inspect import COMMON_ACTIVE
        from unittest.mock import Mock
        prior = {"id":"a"*32,"page":"strategies","base":"b"*64,
                 "candidate":"c"*64,"changed_fields":["general.enabled"]}
        trial = {**prior,"id":"d"*32,"base":prior["candidate"],"changed_fields":[]}
        def pin(d):
            return {"schema":1,"generation":d["id"],"candidate_sha256":d["candidate"],
                    "root_sha256":"e"*64,"seal_sha256":"f"*64}
        ordinary = {"schema":1,"phase":"restored","detail":trial,"previous":prior,
                    "manifest":pin(trial),"previous_manifest":pin(prior)}
        remove = {**ordinary,"restored_remove_sha256":"8"*64}
        for case in ("ordinary","remove","disabled","mode-drift","residue"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                active = Path(folder)/"active"
                stack.enter_context(patch("voice_live_inspect.COMMON_ACTIVE",active))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                roots = [{"service":{"enabled":True,"target_mode":"list"}},
                         {"service":{"enabled":case!="disabled","target_mode":"all" if case=="mode-drift" else "list"}}]
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    side_effect=[json.dumps(root) for root in roots]))
                stack.enter_context(patch("auto_detect_minute.inspect_inert_release",return_value="inactive"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._present",return_value=False))
                stack.enter_context(patch("shared_apply_seal.verify_seal",
                    side_effect=[{"sha256":{"release":x*64}} for x in ("1","2")]))
                trees = ("1"*64,"2"*64 if case=="residue" else None,None,"1"*64)
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._cold_recovery_trees",return_value=trees))
                if case=="remove":
                    self.assertEqual(journal._attest_restored_inert_layout(remove),trees)
                else:
                    with self.assertRaises(SharedOperationError):
                        journal._attest_restored_inert_layout(ordinary if case=="ordinary" else remove)

    def test_remove_stopped_checkpoint_exact_proof_and_fences(self):
        import shared_apply_operation as journal
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            import os
            uid = os.geteuid()
            store = SharedApplyOperation(root / "wal", owner=0)
            secure = journal._secure
            base = "c"*64
            old = {"id":"a"*32,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
            trial = {**old,"id":"b"*32}
            def pin(d):
                return {"schema":1,"generation":d["id"],"root_sha256":"d"*64,
                        "seal_sha256":"e"*64,"candidate_sha256":base}
            prepared = {"schema":1,"phase":"prepared","detail":trial,"previous":old,
                        "manifest":pin(trial),"previous_manifest":pin(old)}
            with patch.object(journal,"DEFAULT_ROOT",store.root), patch.object(journal,"_secure",side_effect=lambda path,*,directory,owner: secure(path,directory=directory,owner=uid)), patch("voice_ipfw_adapter.require_lifecycle_lock"), patch("neutral_root_stage.verify_original_operation_pins"), patch.object(journal,"native_attest_inert_remove_pending",return_value="f"*64) as proof:
                store._persist_record(prepared)
                original = (store.root/"operation.json").read_bytes()
                for options in ({"stopped_enabled":True},
                                {"stopped_enabled":False,"stopped_remove_sha256":"f"*64},
                                {"stopped_enabled":True,"stopped_remove_sha256":"9"*64},
                                {"stopped_enabled":True,"stopped_remove_sha256":"invalid"}):
                    with self.assertRaises(SharedOperationError):
                        store._advance_bound_ordinary("activating",prepared,lambda:True,**options)
                    self.assertEqual((store.root/"operation.json").read_bytes(),original)
                proof.side_effect=["f"*64,"9"*64]
                with self.assertRaisesRegex(SharedOperationError,"resource witness changed"):
                    store._advance_bound_ordinary("activating",prepared,lambda:True,
                        stopped_enabled=True,stopped_remove_sha256="f"*64)
                self.assertEqual((store.root/"operation.json").read_bytes(),original)
                proof.side_effect=None
                activating = store._advance_bound_ordinary("activating",prepared,lambda:True,
                        stopped_enabled=True,stopped_remove_sha256="f"*64)
                self.assertEqual(activating["stopped_predecessor"],{
                    "enabled":True,"remove_trial_sha256":"f"*64})
                self.assertEqual(store.read(),activating)
                # The marker is not an authority for a generic completion.
                for phase in ("restored","requires-review","restore-failed"):
                    with self.assertRaisesRegex(SharedOperationError,"dedicated completion/recovery"):
                        store._advance_bound_ordinary(phase,activating,lambda:True)
                    self.assertEqual(store.read(),activating)
                activated = store._advance_bound_ordinary("activated",activating,lambda:True,
                                    stopped_running_sha256="1"*64)
                self.assertEqual(activated["stopped_predecessor"],{
                    **activating["stopped_predecessor"],"running_sha256":"1"*64})
                with self.assertRaisesRegex(SharedOperationError,"dedicated completion/recovery"):
                    store._advance_bound_ordinary("config-saved",activated,lambda:True)
                self.assertEqual(store.read(),activated)
                for bad_fd in (3,9,True):
                    with self.assertRaises(SharedOperationError):
                        store._advance_bound_ordinary("config-saved",activated,lambda:True,
                                                      stopped_remove_config_fd=bad_fd)
                    self.assertEqual(store.read(),activated)
                with patch("auto_detect_original_lock_handoff.assert_inherited_config_fd") as locked:
                    saved = store._advance_bound_ordinary("config-saved",activated,lambda:True,
                                                           stopped_remove_config_fd=4)
                    self.assertEqual(saved,{**activated,"phase":"config-saved"})
                    with self.assertRaises(SharedOperationError):
                        store._advance_bound_ordinary("committed",saved,lambda:True)
                    final = store._advance_bound_ordinary("committed",saved,lambda:True,
                                                           stopped_remove_config_fd=4)
                    self.assertEqual(final,{**prepared,"phase":"committed"})
                    self.assertEqual(locked.call_count,4)
                for marker in ({"enabled":True},{"enabled":False,"remove_trial_sha256":"f"*64},
                               {"enabled":True,"remove_trial_sha256":"invalid"}):
                    with self.assertRaises(SharedOperationError):
                        store._persist_record({**activating,"stopped_predecessor":marker})
                    self.assertEqual(store.read(),final)

    def test_bound_remove_recovery_requires_exact_trial_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SharedApplyOperation(root / "shared-apply")
            old = {**detail("a"*32), "page": "strategies"}
            trial = {"id":"c"*32, "page":"strategies", "base":old["candidate"],
                     "candidate":old["candidate"], "changed_fields":[]}
            def pin(d):
                return {"schema":1, "generation":d["id"], "root_sha256":"d"*64,
                        "seal_sha256":"e"*64, "candidate_sha256":d["candidate"]}
            state = root / "extra-resources"
            (state / "transaction").mkdir(parents=True)
            journal = state / "transaction/journal.json"
            resource = {"schema":1, "mode":"remove", "phase":"restarting",
                        "previous":{"lua/extra.lua":"f"*64}, "incoming":{},
                        "source_commit":"d"*40, "native_owner": {
                            k:old[k] for k in ("id", "page", "candidate")}}
            binding = {"owner": {k:trial[k] for k in ("id", "page", "candidate")},
                       "seal_sha256":"e"*64}
            record = {"schema":1, "phase":"prepared", "detail":trial,
                      "previous":old, "previous_manifest":pin(old), "manifest":pin(trial)}
            for phase in ("prepared", "committed"):
                record["phase"] = phase
                store._persist_record(record)
                check = native_remove_prepared_trial if phase == "prepared" else native_remove_rollback_pair
                journal.write_text(json.dumps(resource))
                with self.assertRaisesRegex(SharedOperationError, "requires exact resource binding"):
                    check(store.root, state)
                journal.write_text(json.dumps({**resource, "trial_binding":{
                    **binding, "owner":{**binding["owner"], "id":"b"*32}}}))
                with self.assertRaisesRegex(SharedOperationError, "foreign native Remove trial"):
                    check(store.root, state)
                journal.write_text(json.dumps({**resource, "trial_binding":{
                    **binding, "seal_sha256":"f"*64}}))
                with self.assertRaisesRegex(SharedOperationError, "foreign native Remove trial"):
                    check(store.root, state)
                journal.write_text(json.dumps({**resource, "trial_binding":binding}))
                result = check(store.root, state)
                self.assertEqual(result["id" if phase == "prepared" else "trial"], trial["id"])
                self.assertEqual(store.read(), record)

    def test_bound_auto_remove_prepared_pins_resource_before_original_wal(self):
        import copy
        import os
        import shared_apply_operation as op
        import shared_apply_seal as seal
        import shared_apply_render as render
        import auto_detect_original_lock_handoff as locks
        import neutral_root_stage as roots
        import neutral_schema3_saved_wan_preimage as native
        import voice_ipfw_adapter as ipfw
        sys.path.insert(0,str(BACKEND.parent))
        import extra_resources_transaction as resources

        for case in ("ok", "missing-lock-scope", "already-pinned", "resource-race",
                     "sealed-refusal", "wrong-pin", "pinned-resource-race"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                root = Path(tmp)
                store = SharedApplyOperation(root / "wal")
                old = {**detail("a"*32), "page":"strategies", "base":"b"*64, "changed_fields":[]}
                new = {"id":"c"*32, "page":"strategies", "base":old["candidate"],
                       "candidate":old["candidate"], "changed_fields":[]}
                owner = {key:old[key] for key in ("id","page","candidate")}
                binding = {"owner":{key:new[key] for key in ("id","page","candidate")},
                           "seal_sha256":"e"*64}
                oldpin = {"schema":2, "generation":old["id"], "root_sha256":"d"*64,
                          "seal_sha256":"f"*64, "candidate_sha256":old["candidate"]}
                predecessor = {"schema":1,"phase":"committed","detail":old,"manifest":oldpin}
                store._persist_record(predecessor)
                state = root / "resources"
                (state / "transaction").mkdir(parents=True)
                journal = state / "transaction/journal.json"
                resource = {"schema":1,"mode":"remove","phase":"restarting",
                            "previous":{"lua/extra.lua":"1"*64},"incoming":{},
                            "source_commit":"2"*40,"native_owner":owner}
                if case == "already-pinned":
                    resource["trial_binding"] = binding
                journal.write_text(json.dumps(resource))
                config = root / "config.xml"
                work = root / "work" / new["id"]
                work.mkdir(parents=True)
                candidate = work / "candidate.xml"
                config.write_bytes(b"<config/>")
                candidate.write_bytes(config.read_bytes())
                # Translate only the two test XML inodes and Config parent
                # to the native root ownership expected by this gate.
                # All byte/descriptor, WAL and fsync operations remain real.
                real_lstat, real_fstat = Path.lstat, os.fstat
                xml_inodes = {(p.stat().st_dev,p.stat().st_ino) for p in (config,candidate)}
                class RootStat:
                    st_uid = st_gid = 0
                    def __init__(self, value):
                        self.value = value
                    def __getattr__(self, name):
                        return getattr(self.value, name)
                def lstat(path, *args, **kwargs):
                    info = real_lstat(path,*args,**kwargs)
                    return RootStat(info) if path in (config,root,candidate) else info
                def fstat(fd):
                    info = real_fstat(fd)
                    return RootStat(info) if (info.st_dev,info.st_ino) in xml_inodes else info
                context = op.native_remove_trial_context
                prepared = op.native_remove_prepared_trial
                raw_seal = {"sha256":{"release":"3"*64},"id":new["id"]}
                observations = []
                pin_calls = []
                def resource_observe(*args):
                    observations.append(1)
                    result = {"owner":owner,"journal":json.loads(journal.read_text()),
                              "upstream":{"lua/upstream.lua":"4"*64}}
                    if case == "resource-race" and len(observations) > 1:
                        result["upstream"]["lua/other.lua"] = "5"*64
                    if case == "pinned-resource-race" and pin_calls:
                        result["upstream"]["lua/other.lua"] = "5"*64
                    return copy.deepcopy(result)
                def pin_trial(operation):
                    self.assertEqual(operation,new["id"])
                    self.assertEqual(store.read(),predecessor)
                    value = json.loads(journal.read_text())
                    self.assertNotIn("trial_binding",value)
                    pin_calls.append(operation)
                    value["trial_binding"] = ({**binding,"seal_sha256":"6"*64}
                                              if case == "wrong-pin" else binding)
                    journal.write_text(json.dumps(value))
                def sealed(operation):
                    self.assertEqual(operation,new["id"])
                    if case == "sealed-refusal":
                        raise SharedOperationError("sealed predecessor differs")
                for mod,name,value in (
                    (op.sys,"platform","freebsd15"), (os,"geteuid",lambda:0),
                    (op,"SharedApplyOperation",lambda *a,**kw:store),
                    (op,"native_bound_saved_start_sealed_gate",sealed),
                    (op,"native_remove_trial_context",lambda:context(store.root,state)),
                    (op,"native_remove_prepared_trial",lambda:prepared(store.root,state)),
                    (op,"native_pin_remove_trial",pin_trial),
                    (op,"_native_remove_seal_digest",lambda operation:binding["seal_sha256"]),
                    (resources,"attest_quarantined_remove_trial",resource_observe),
                    (roots,"verify_original_operation_pins",lambda **kw:None),
                    (ipfw,"require_lifecycle_lock",lambda:None),
                    (seal,"WORK",work.parent), (seal,"verify_seal",lambda *a,**kw:raw_seal),
                    (render,"regular",lambda path,*a,**kw:RootStat(real_lstat(path))),
                    (locks,"CONFIG_PATH",config), (native,"_native_preflight",lambda *a:{
                        "base":old["candidate"],"candidate":old["candidate"],
                        "enabled":"1","fields":[]}),
                    (Path,"lstat",lstat), (os,"fstat",fstat)):
                    stack.enter_context(patch.object(mod,name,value))
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"0" if case == "missing-lock-scope" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"1"}))
                expected = {"schema":1,"phase":"prepared","detail":new,
                            "previous":old,"previous_manifest":oldpin}
                if case == "ok":
                    self.assertEqual(op.native_bound_auto_remove_record_prepared(new["id"]),expected)
                    self.assertEqual(store.read(),expected)
                    self.assertEqual(json.loads(journal.read_text())["trial_binding"],binding)
                    self.assertEqual(pin_calls,[new["id"]])
                    with self.assertRaises(SharedOperationError):
                        op.native_bound_auto_remove_record_prepared(new["id"])
                    self.assertEqual(pin_calls,[new["id"]])
                else:
                    with self.assertRaises(SharedOperationError):
                        op.native_bound_auto_remove_record_prepared(new["id"])
                    self.assertEqual(store.read(),predecessor)
                    self.assertEqual(len(pin_calls),1 if case in ("wrong-pin","pinned-resource-race") else 0)
                self.assertEqual(config.read_bytes(),b"<config/>")

    def test_remove_binding_cli_refuses_non_native_owner(self):
        for command in (["remove-pin-trial", "a"*32],
                        ["remove-verify-committed", "a"*32, "b"*64]):
            result = subprocess.run([sys.executable, str(BACKEND / "shared_apply_operation.py"),
                                     *command], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 69)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)

    def test_exact_committed_remove_rollback_reinstates_predecessor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SharedApplyOperation(root/"shared-apply")
            old = detail("a"*32)
            for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                store.advance(phase, old)
            new = {"id": "c"*32, "page": "strategies",
                   "base": old["candidate"], "candidate": old["candidate"],
                   "changed_fields": []}
            for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                store.advance(phase, new)
            txwork = root/"extra-resources"/"transaction"
            txwork.mkdir(parents=True)
            (txwork/"journal.json").write_text(json.dumps({
                "schema": 1, "mode": "remove", "phase": "restarting",
                "previous": {"lua/orphan.lua": "f"*64}, "incoming": {}, "source_commit": "d"*40,
                "native_owner": {"id":old["id"], "page":old["page"],
                                 "candidate":old["candidate"]},
            }))
            evidence = native_remove_rollback_pair(store.root, root/"extra-resources")
            self.assertEqual(evidence["state"], "trial")
            self.assertEqual(evidence["trial"], new["id"])
            before = (store.root/"operation.json").read_bytes()
            for new_id, old_id, attested in (
                ("e"*32, old["id"], True),
                (new["id"], "f"*32, True),
                (new["id"], old["id"], False),
            ):
                with self.assertRaises(SharedOperationError):
                    store.revert_committed_remove(new_id, old_id, lambda:attested)
                self.assertEqual(before, (store.root/"operation.json").read_bytes())
            store.revert_committed_remove(new["id"], old["id"], lambda:True)
            self.assertEqual(store.read()["phase"], "restored")
            self.assertEqual(committed_owner(store.read()), old)
            self.assertTrue(native_lifecycle_gate("strategy-lab-native", root=store.root)["safe_to_mutate"])
            self.assertEqual(native_remove_rollback_pair(
                store.root, root/"extra-resources")["state"], "old")
            with self.assertRaises(SharedOperationError):
                store.revert_committed_remove(new["id"], old["id"], lambda:True)

    def test_remove_rollback_refuses_foreign_owner_and_modified_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = SharedApplyOperation(root/"shared-apply")
            old = detail("a"*32)
            for phase in ("prepared", "activating", "activated", "config-saved", "committed"):
                store.advance(phase, old)
            txwork = root/"extra-resources"/"transaction"
            txwork.mkdir(parents=True)
            item = {"schema":1, "mode":"remove", "phase":"restarting",
                    "previous":{"lua/orphan.lua":"f"*64}, "incoming":{}, "source_commit":"d"*40,
                    "native_owner":{"id":"e"*32,"page":old["page"],
                                    "candidate":old["candidate"]}}
            journal = txwork/"journal.json"
            journal.write_text(json.dumps(item))
            with self.assertRaises(SharedOperationError):
                native_remove_rollback_pair(store.root, root/"extra-resources")
            item["native_owner"]["id"] = old["id"]
            journal.write_text(json.dumps(item))
            self.assertEqual(native_remove_rollback_pair(
                store.root, root/"extra-resources")["state"], "old")
            trial = {"id":"c"*32, "page":"strategies", "base":old["candidate"],
                     "candidate":"f"*64, "changed_fields":[]}
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase, trial)
            with self.assertRaisesRegex(SharedOperationError, "unchanged Config mismatch"):
                native_remove_rollback_pair(store.root, root/"extra-resources")
            with self.assertRaises(SharedOperationError):
                store.revert_committed_remove(trial["id"],old["id"],lambda:True)
            item["mode"] = "install"
            journal.write_text(json.dumps(item))
            with self.assertRaisesRegex(SharedOperationError, "pending Remove"):
                native_remove_rollback_pair(store.root, root/"extra-resources")

    def test_owner_witness_uses_only_terminal_journal(self):
        with tempfile.TemporaryDirectory() as folder:
            j = SharedApplyOperation(Path(folder)/"shared-apply")
            first = detail()
            with self.assertRaises(SharedOperationError):
                native_committed_owner_witness(j.root)
            j.advance("prepared", first)
            with self.assertRaises(SharedOperationError):
                native_committed_owner_witness(j.root)
            for phase in ("activating", "activated", "config-saved", "committed"):
                j.advance(phase, first)
            self.assertEqual(native_committed_owner_witness(j.root),
                             {"id": first["id"], "page": first["page"],
                              "candidate": first["candidate"]})
            second = detail("2"*32)
            j.advance("prepared", second)
            with self.assertRaises(SharedOperationError):
                native_committed_owner_witness(j.root)
            j.advance("restored", second)
            self.assertEqual(native_committed_owner_witness(j.root)["id"],
                             first["id"])
            (j.root/"operation.json").write_text("broken")
            with self.assertRaises(SharedOperationError):
                native_committed_owner_witness(j.root)

    def test_bound_start_preflight_requires_exact_committed_runtime(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from shared_apply_operation import native_bound_start_preflight

        old = detail()
        pin = {"schema": 2, "generation": old["id"], "root_sha256": "c" * 64,
               "seal_sha256": "d" * 64, "candidate_sha256": old["candidate"]}
        record = {"schema": 1, "phase": "committed", "detail": old, "manifest": pin}
        store = Mock(read=Mock(return_value=record))
        config = (json.dumps({"result": "committed", "snapshot": old["candidate"],
                              "enabled": "1"}) + "\n").encode()
        state = {"state": "stopped", "source": "native-common",
                 "config_digest": old["candidate"]}
        running = SimpleNamespace(pid=42, started="engine birth")
        proof = SimpleNamespace(operation_id=old["id"], generation=old["id"],
                                owner_candidate_sha256=old["candidate"], owner=running)
        with ExitStack() as stack:
            def seam(name, **kw):
                return stack.enter_context(patch(name, **kw))

            seam("shared_apply_operation.SharedApplyOperation", return_value=store)
            lock = seam("voice_ipfw_adapter.require_lifecycle_lock")
            seam("neutral_root_stage.verify_original_operation_pins")
            saved = seam("neutral_schema3_saved_wan_preimage._native_call", return_value=config)
            wan = seam("neutral_schema3_saved_wan_preimage._native_wan", return_value="lo0")
            engine = seam("neutral_shared_apply_source_gate._s10_native_bound_engine_readback",
                          return_value={"engine_version": "v1.0.7", "engine_sha256": "e" * 64})
            seam("neutral_shared_apply_source_gate._read_pinned_effective", return_value=("effective", True))
            seam("neutral_shared_apply_source_gate._read", return_value=b'{"capture":{"wan":"lo0"}}')
            tree = seam("neutral_schema3_previous_physical._full_prior_tree", return_value="tree")
            seam("neutral_schema3_previous_physical._running_native", return_value=running)
            vnode = seam("neutral_schema3_previous_physical._running_executable_identity",
                         return_value=(1, 2, "engine"))
            kernel = seam("neutral_schema3_quiescent_preimage._empty_kernel", return_value="empty")
            processes = seam("neutral_schema3_quiescent_preimage._zero_processes")
            retired = seam("neutral_schema3_quiescent_preimage._retired_ready")
            scope = seam("voice_ipfw_adapter.shared_release_manifest",
                         return_value={"rule_base": 19000, "rule_max": 19099})
            runtime = seam("voice_live_inspect.examine_shared", return_value=state)
            seam("auto_detect_owner.attest_learning_stopped_generation", return_value=proof)
            seam("auto_detect_owner.attest_learning_running_generation", return_value=proof)

            def start():
                return native_bound_start_preflight(old["id"], old["page"])

            self.assertEqual(start(), "stopped")
            self.assertEqual(retired.call_count, 2)
            vnode.assert_not_called()
            retired.reset_mock()
            runtime.return_value = {**state, "state": "ready"}
            self.assertEqual(start(), "running")
            self.assertEqual(vnode.call_count, 2)
            retired.assert_not_called()
            runtime.return_value = state

            for boundary, stage in ((lock, "owner"), (saved, "config"), (engine, "engine"),
                                    (tree, "release"), (wan, "wan"), (kernel, "firewall"),
                                    (processes, "runtime"), (retired, "epoch")):
                with self.subTest(stage=stage):
                    boundary.side_effect = RuntimeError("private detail")
                    with self.assertRaisesRegex(SharedOperationError, f"^bound-start-preflight:{stage}$"):
                        start()
                    boundary.side_effect = None
            scope.return_value = {"rule_base": 19000, "rule_max": 19010}
            with self.assertRaisesRegex(SharedOperationError, "bound-start-preflight:firewall"):
                start()
            scope.return_value["rule_max"] = 19099
            tree.side_effect = ["tree", "changed tree"]
            with self.assertRaisesRegex(SharedOperationError, "bound-start-preflight:owner"):
                start()
            store._persist_record.assert_not_called()

    def test_bound_successor_prepare_is_detached_only(self):
        import os
        from shared_apply_operation import native_bound_prepare_gate
        from shared_apply_render import regular

        old = detail("1" * 32)
        op = "2" * 32
        pin = {"schema": 1, "generation": old["id"], "root_sha256": "c" * 64,
               "seal_sha256": "d" * 64, "candidate_sha256": old["candidate"]}
        record = {"schema": 1, "phase": "committed", "detail": old, "manifest": pin}
        plan = {"result": "prepared", "page": "strategies", "dependencies": old["candidate"],
                "candidate": {"general": {"enabled": "1"}, "hostlist": {"mode": "list"}}}
        uid = os.geteuid()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            work = root / "work"
            work.mkdir(mode=0o700)
            candidate = work / op
            candidate.mkdir(mode=0o700)
            xml = candidate / "candidate.xml"
            xml.write_bytes(b"detached XML")
            xml.chmod(0o600)
            plan_file = candidate / "plan.json"
            plan_file.write_text(json.dumps(plan))
            plan_file.chmod(0o600)
            store = SharedApplyOperation(root / "journal", owner=uid)
            store._persist_record(record)
            original = (store.root / "operation.json").read_bytes()
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch("shared_apply_operation.sys.platform", "freebsd15"))
            stack.enter_context(patch("shared_apply_operation.os.geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_seal.WORK", work))
            stack.enter_context(patch("shared_apply_render.regular", side_effect=
                lambda path, owner, **kw: regular(path, uid, **kw)))
            pins = stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            native_bound_prepare_gate(op)
            self.assertEqual(pins.call_count, 2)
            # A genuine three-source Found plan is still only a detached
            # build input. Reuse real batch SHA/identity/domain validation.
            rows = {name: {
                "before": "", "after": "example.org\n" if name == "auto" else "",
                "before_status": "present",
                "before_revision": hashlib.sha256(b"present\0").hexdigest(),
                "before_device": 1, "before_inode": index + 1,
                "before_ctime_ns": 1, "before_mtime_ns": 1, "before_size": 0}
                for index, name in enumerate(("youtube", "user", "auto"))}
            found = {**plan, "changed_fields": [],
                     "found_intent": {"config_revision": plan["dependencies"],
                                      "commit_authorized": False},
                     "found_batch": rows}
            for mode in ("list", "all", {"list": {"selected": "1"},
                                         "auto": {"selected": "0"}}):
                with self.subTest(found_mode=mode):
                    valid_found = {**found, "candidate": {
                        **plan["candidate"], "hostlist": {"mode": mode}}}
                    plan_file.write_text(json.dumps(valid_found))
                    native_bound_prepare_gate(op)
                    self.assertEqual(json.loads(plan_file.read_bytes()), valid_found)
                    self.assertEqual((store.root / "operation.json").read_bytes(), original)
                    self.assertEqual(set(candidate.iterdir()), {xml, plan_file})
                    self.assertFalse(native_lifecycle_gate("common-apply", root=store.root)["safe_to_mutate"])
            disabled = {**found, "candidate": {"general": {"enabled": "0"},
                                               "hostlist": {"mode": "list"}}}
            plan_file.write_text(json.dumps(disabled))
            native_bound_prepare_gate(op)
            self.assertEqual(json.loads(plan_file.read_bytes()), disabled)
            self.assertEqual((store.root / "operation.json").read_bytes(), original)
            self.assertEqual(set(candidate.iterdir()), {xml, plan_file})
            self.assertFalse(native_lifecycle_gate("common-apply", root=store.root)["safe_to_mutate"])
            for malformed in (
                    {k: v for k, v in disabled.items() if k not in ("found_batch", "found_intent")},
                    {k: v for k, v in disabled.items() if k != "found_batch"},
                    {k: v for k, v in disabled.items() if k != "found_intent"},
                    {**disabled, "candidate": {"general": {"enabled": 0}, "hostlist": {"mode": "list"}}},
                    {**disabled, "candidate": {"general": {"enabled": "0"}, "hostlist": {"mode": "auto"}}},
                    {k: v for k, v in found.items() if k != "found_batch"},
                    {k: v for k, v in found.items() if k != "found_intent"},
                    {**found, "found_intent": {**found["found_intent"], "config_revision": "0" * 64}},
                    {**found, "found_intent": {**found["found_intent"], "commit_authorized": True}},
                    {**found, "found_intent": {**found["found_intent"], "commit_authorized": 0}},
                    {**found, "found_batch": {}},
                    {**found, "found_batch": {**rows, "foreign": {}}},
                    {**found, "found_batch": {**rows, "auto": {**rows["auto"], "before_revision": "0" * 64}}},
                    {**found, "found_batch": {**rows, "auto": {**rows["auto"], "before_inode": 1.0}}},
                    {**found, "changed_fields": None},
                    {**found, "candidate": {"general": {"enabled": "1"}, "hostlist": {"mode": "auto"}}}):
                with self.subTest(malformed_found=malformed):
                    plan_file.write_text(json.dumps(malformed))
                    with self.assertRaises(SharedOperationError):
                        native_bound_prepare_gate(op)
                    self.assertEqual((store.root / "operation.json").read_bytes(), original)
            plan_file.write_text(json.dumps(plan))
            # A list-only edit preserves the native, unedited OptionField
            # dictionary in the actual PHP plan. Labels are not authority.
            for selected_mode in ("all", "list"):
                for on, off in ((1, 0), (True, False), ("1", "0")):
                    with self.subTest(mode=selected_mode, selected=on):
                        options = {name: {"value": "display " + name,
                                          "selected": on if name == selected_mode else off}
                                   for name in ("all", "list", "auto")}
                        native_plan = {**plan, "candidate": {
                            **plan["candidate"], "hostlist": {"mode": options}}}
                        plan_file.write_text(json.dumps(native_plan))
                        native_bound_prepare_gate(op)
            for options in (
                    {},
                    {"list": {"selected": 0}},
                    {"all": {"selected": 1}, "list": {"selected": 1}},
                    {"list": {"selected": 1}, "auto": {"selected": 1}},
                    {"list": {"selected": 0}, "auto": {"selected": 1}},
                    {"list": {"value": "List"}},
                    {"list": {"selected": 2}},
                    {"list": {"selected": 1.0}},
                    {"list": {"selected": "true"}},
                    {"list": {"selected": None}},
                    {"list": 1},
                    {"list": {"selected": 1}, "foreign": {"selected": 0}},
                    {"foreign": {"selected": 1}},
                    [{"list": {"selected": 1}}]):
                with self.subTest(invalid_mode=options):
                    native_plan = {**plan, "candidate": {
                        **plan["candidate"], "hostlist": {"mode": options}}}
                    plan_file.write_text(json.dumps(native_plan))
                    with self.assertRaises(SharedOperationError):
                        native_bound_prepare_gate(op)
            plan_file.write_text(json.dumps(plan))
            self.assertFalse(native_lifecycle_gate("common-apply", root=store.root)["safe_to_mutate"])
            for patch_plan in ({"dependencies": "0" * 64}, {"found_intent": {}},
                               {"candidate": {"general": {"enabled": "1"}, "hostlist": {"mode": "auto"}}},
                               {"candidate": []}, {"page": "voice"}):
                with self.subTest(plan=patch_plan):
                    plan_file.write_text(json.dumps({**plan, **patch_plan}))
                    with self.assertRaises(SharedOperationError):
                        native_bound_prepare_gate(op)
            plan_file.write_text(json.dumps(plan))
            for bad in (old["id"], "invalid"):
                with self.assertRaises(SharedOperationError):
                    native_bound_prepare_gate(bad)
            residue = candidate / "release"
            residue.mkdir()
            with self.assertRaises(SharedOperationError):
                native_bound_prepare_gate(op)
            residue.rmdir()
            xml.unlink()
            xml.symlink_to(plan_file)
            with self.assertRaises(RuntimeError):
                native_bound_prepare_gate(op)
            xml.unlink()
            xml.write_bytes(b"detached XML")
            xml.chmod(0o600)
            pins.side_effect = RuntimeError("foreign original pin")
            with self.assertRaises(RuntimeError):
                native_bound_prepare_gate(op)
            pins.side_effect = None
            for phase in ("activated", "restored"):
                store._persist_record({**record, "phase": phase})
                with self.assertRaises(SharedOperationError):
                    native_bound_prepare_gate(op)
            store._persist_record(record)
            self.assertEqual((store.root / "operation.json").read_bytes(), original)
            self.assertEqual(set(candidate.iterdir()), {xml, plan_file})
            self.assertEqual(xml.read_bytes(), b"detached XML")
            self.assertEqual(json.loads(plan_file.read_bytes()), plan)

    def test_bound_running_learning_prepare_is_detached_only(self):
        """The real build gate may accept a mode-only candidate, never write WAL."""
        import os
        from shared_apply_operation import native_bound_prepare_gate
        from shared_apply_render import regular
        from neutral_schema3_saved_wan_preimage import SavedWanPreimageRefused
        old = {**detail("1" * 32), "page": "strategies"}
        op = "2" * 32
        base, wanted = old["candidate"], "e" * 64
        pin = {"schema": 1, "generation": old["id"], "root_sha256": "c" * 64,
               "seal_sha256": "d" * 64, "candidate_sha256": base}
        record = {"schema": 1, "phase": "committed", "detail": old, "manifest": pin}
        plan = {"result": "prepared", "page": "strategies", "dependencies": base,
                "changed_fields": ["hostlist.mode"],
                "candidate": {"general": {"enabled": "1"}, "hostlist": {"mode": "auto"}}}
        receipt = {"result": "prepared", "snapshot": wanted, "enabled": "1",
                   "changes": 1, "base": base, "candidate": wanted, "fields": ["hostlist.mode"]}
        uid = os.geteuid()
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            work = root / "work"
            work.mkdir(mode=0o700)
            candidate = work / op
            candidate.mkdir(mode=0o700)
            xml = candidate / "candidate.xml"
            xml.write_bytes(b"detached XML")
            xml.chmod(0o600)
            plan_file = candidate / "plan.json"
            plan_file.write_text(json.dumps(plan))
            plan_file.chmod(0o600)
            store = SharedApplyOperation(root / "journal", owner=uid)
            store._persist_record(record)
            before = (store.root / "operation.json").read_bytes()
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch("shared_apply_operation.sys.platform", "freebsd15"))
            stack.enter_context(patch("shared_apply_operation.os.geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_seal.WORK", work))
            stack.enter_context(patch("shared_apply_render.regular", side_effect=
                lambda path, owner, **kw: regular(path, uid, **kw)))
            stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            owner = stack.enter_context(patch("shared_apply_operation.native_bound_list_running_gate",
                                              return_value=record))
            stack.enter_context(patch("shared_apply_operation.native_bound_list_stopped_gate",
                                      return_value=record))
            preflight = stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_preflight",
                                                 return_value=receipt))
            writer = stack.enter_context(patch.object(store, "_persist_record"))

            def detached():
                native_bound_prepare_gate(op, running_off=True)
                self.assertEqual((store.root / "operation.json").read_bytes(), before)
                self.assertEqual(set(candidate.iterdir()), {xml, plan_file})
                writer.assert_not_called()

            detached()
            self.assertEqual(owner.call_count, 2)
            self.assertEqual(preflight.call_count, 2)
            preflight.assert_called_with(op, "strategies")
            # Only the existing running Strategies detached route is widened.
            for opts in ({}, {"stopped_inert": True}, {"running_voice": True}):
                with self.subTest(route=opts), self.assertRaises((SharedOperationError, SavedWanPreimageRefused)):
                    native_bound_prepare_gate(op, **opts)
            for delta in ({"changed_fields": []}, {"changed_fields": ["hostlist.mode", "general.waninterface"]},
                          {"dependencies": "0" * 64}, {"page": "voice"},
                          {"candidate": {"general": {"enabled": "0"}, "hostlist": {"mode": "auto"}}},
                          {"found_intent": {}}, {"found_batch": {}},
                          {"candidate": {"general": {"enabled": "1"}, "hostlist": {"mode": {
                              "list": {"selected": 1}, "auto": {"selected": 1}}}}}):
                with self.subTest(delta=delta):
                    plan_file.write_text(json.dumps({**plan, **delta}))
                    with self.assertRaises((SharedOperationError, SavedWanPreimageRefused)):
                        detached()
            # Real original Found preview, including its exact source rows.
            # Equal bytes are validation only; one changed source is refused.
            rows = {name: {"before": "", "after": "", "before_status": "present",
                "before_revision": hashlib.sha256(b"present\0").hexdigest(),
                "before_device": 1, "before_inode": i + 1, "before_ctime_ns": 1,
                "before_mtime_ns": 1, "before_size": 0}
                for i, name in enumerate(("youtube", "user", "auto"))}
            preview = {**plan, "found_intent": {"config_revision": base, "commit_authorized": False},
                       "found_batch": rows}
            plan_file.write_text(json.dumps(preview))
            detached()
            for name in rows:
                changed = {**rows, name: {**rows[name], "after": "example.org\n"}}
                plan_file.write_text(json.dumps({**preview, "found_batch": changed}))
                with self.subTest(found_write=name), self.assertRaises(SharedOperationError):
                    detached()
            # Accept the actual selected native OptionField shape as well.
            plan_file.write_text(json.dumps({**plan, "candidate": {**plan["candidate"],
                "hostlist": {"mode": {"list": {"selected": "0"}, "auto": {"selected": "1"}}}}}))
            detached()
            plan_file.write_text(json.dumps(plan))
            for drift in ({"base": "0" * 64}, {"candidate": base, "snapshot": base},
                          {"fields": ["general.waninterface"]}, {"enabled": "0"}):
                preflight.return_value = {**receipt, **drift}
                with self.subTest(receipt=drift), self.assertRaises((SharedOperationError, SavedWanPreimageRefused)):
                    detached()
            preflight.return_value = receipt
            preflight.side_effect = [receipt, {**receipt, "candidate": "f" * 64, "snapshot": "f" * 64}]
            with self.assertRaises(SharedOperationError):
                detached()
            preflight.side_effect = None
            owner.side_effect = [record, {**record, "phase": "restored"}]
            with self.assertRaises(SharedOperationError):
                detached()
            writer.assert_not_called()
            self.assertEqual((store.root / "operation.json").read_bytes(), before)
            self.assertEqual(set(candidate.iterdir()), {xml, plan_file})

    def test_bound_voice_running_stage_is_page_scoped_read_only(self):
        import os
        from shared_apply_operation import native_bound_list_running_gate
        from shared_apply_render import regular
        from neutral_schema3_saved_wan_preimage import SavedWanPreimageRefused

        uid = os.geteuid()
        op = "2" * 32
        for prior_page in ("strategies", "voice"):
            with self.subTest(prior_page=prior_page), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                old = detail("1" * 32)
                if prior_page == "strategies":
                    old = {**old, "page": prior_page, "changed_fields": ["general.enabled"]}
                pin = {"schema": 1, "generation": old["id"], "root_sha256": "c" * 64,
                       "seal_sha256": "d" * 64, "candidate_sha256": old["candidate"]}
                record = {"schema": 1, "phase": "committed", "detail": old, "manifest": pin}
                root = Path(tmp)
                work = root / "work"
                work.mkdir(mode=0o700)
                candidate = work / op
                candidate.mkdir(mode=0o700)
                xml = candidate / "candidate.xml"
                xml.write_bytes(b"detached XML")
                xml.chmod(0o600)
                plan_file = candidate / "plan.json"
                fields = ["voice.telegram.enabled"]
                plan = {"result": "prepared", "page": "voice", "dependencies": old["candidate"],
                        "changed_fields": fields,
                        "candidate": {"general": {"enabled": "1"}, "hostlist": {"mode": "list"}}}
                plan_file.write_text(json.dumps(plan))
                plan_file.chmod(0o600)
                store = SharedApplyOperation(root / "journal", owner=uid)
                store._persist_record(record)
                original = (store.root / "operation.json").read_bytes()
                stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
                stack.enter_context(patch("shared_apply_operation.sys.platform", "freebsd15"))
                stack.enter_context(patch("shared_apply_operation.os.geteuid", return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("shared_apply_seal.WORK", work))
                stack.enter_context(patch("shared_apply_render.regular", side_effect=
                    lambda path, owner, **kw: regular(path, uid, **kw)))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=json.dumps({"service":{"enabled":True,"target_mode":"list"}})))
                start = stack.enter_context(patch("shared_apply_operation.native_bound_start_preflight",
                    return_value="running"))
                receipt = {"result":"prepared", "snapshot":"e"*64, "candidate":"e"*64,
                           "base":old["candidate"], "enabled":"1", "fields":fields, "changes":1}
                php = stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_preflight",
                    return_value=receipt))
                self.assertEqual(native_bound_list_running_gate(op, page="voice"), record)
                self.assertTrue(all(call.args == (old["id"], prior_page) for call in start.call_args_list))
                self.assertEqual(php.call_count, 2)
                self.assertTrue(all(call.args == (op, "voice") for call in php.call_args_list))
                with self.assertRaises(SharedOperationError):
                    native_bound_list_running_gate(op)  # Existing selector stays Strategies-only.
                for delta in ({"page":"strategies"}, {"changed_fields":[]}, {"changed_fields":fields*2},
                              {"found_intent":None}, {"found_batch":{}}, {"dependencies":"0"*64},
                              {"candidate":{"general":{"enabled":"0"},"hostlist":{"mode":"list"}}},
                              {"candidate":{"general":{"enabled":"1"},"hostlist":{"mode":"auto"}}}):
                    with self.subTest(delta=delta):
                        plan_file.write_text(json.dumps({**plan, **delta}))
                        with self.assertRaises(SharedOperationError):
                            native_bound_list_running_gate(op, page="voice")
                plan_file.write_text(json.dumps(plan))
                for delta in ({"base":"0"*64}, {"snapshot":"0"*64}, {"fields":["general.enabled"]},
                              {"enabled":"0"}, {"changes":2}, {"extra":True}):
                    php.return_value = {**receipt, **delta}
                    with self.assertRaises(SavedWanPreimageRefused):
                        native_bound_list_running_gate(op, page="voice")
                php.return_value = {**receipt, "candidate":old["candidate"]}
                with self.assertRaises(SharedOperationError):
                    native_bound_list_running_gate(op, page="voice")
                php.return_value = receipt
                start.return_value = "stopped"
                with self.assertRaises(SharedOperationError):
                    native_bound_list_running_gate(op, page="voice")
                start.return_value = "running"
                return_fields = ["strategy.trafficargs"]
                return_plan = {**plan, "page":"strategies", "changed_fields":return_fields}
                plan_file.write_text(json.dumps(return_plan))
                php.return_value = {**receipt,"fields":return_fields}
                if prior_page == "voice":
                    self.assertEqual(native_bound_list_running_gate(op, page="strategies-after-voice"), record)
                    self.assertEqual(php.call_args.args,(op,"strategies"))
                else:
                    with self.assertRaises(SharedOperationError):
                        native_bound_list_running_gate(op, page="strategies-after-voice")
                plan_file.write_text(json.dumps(plan))
                self.assertEqual((store.root / "operation.json").read_bytes(), original)
                self.assertEqual(set(candidate.iterdir()), {xml, plan_file})
                self.assertEqual(xml.read_bytes(), b"detached XML")
                self.assertEqual(json.loads(plan_file.read_bytes()), plan)

    def test_s14_stopped_explicit_disable_readonly_gate(self):
        """Explicit OFF is SAVE_ONLY; detached ON and foreign lineage stay fenced."""
        import os
        from shared_apply_operation import native_bound_stopped_gui_gate

        uid = os.geteuid()
        for label, page, old_on, new_on, changed, sealed, expected in (
                ("off-off", "strategies", False, "0", [], True, 1),
                ("explicit-disable", "strategies", True, "0", ["general.enabled"], True, 1),
                ("detached-on", "strategies", True, "0", ["general.enabled"], False, None),
                ("missing-intent", "strategies", True, "0", [], True, None),
                ("enabled-successor", "strategies", True, "1", ["general.enabled"], True, None),
                ("voice-lineage", "voice", True, "0", ["general.enabled"], True, None)):
            with self.subTest(case=label), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                prior = dict(id="a"*32, page=page, base="b"*64,
                             candidate="c"*64, changed_fields=[])
                pin = dict(schema=1, generation=prior["id"], root_sha256="d"*64,
                           seal_sha256="e"*64, candidate_sha256=prior["candidate"])
                record = dict(schema=1, phase="committed", detail=prior, manifest=pin)
                store = SharedApplyOperation(root / "wal", owner=uid)
                store._persist_record(record)
                wal = store.root / "operation.json"
                plan_root = root / "work"
                operation = "f"*32
                work = plan_root / operation
                work.mkdir(parents=True)
                plan = dict(page="strategies", result="prepared", dependencies=prior["candidate"],
                            candidate={"general": {"enabled": new_on}, "hostlist": {"mode": "list"}},
                            changed_fields=changed, found_intent={"commit_authorized": False,
                            "config_revision": prior["candidate"]}, found_batch={})
                plan_file = work / "plan.json"
                raw = json.dumps(plan).encode()
                plan_file.write_bytes(raw)
                before = (wal.read_bytes(), wal.stat().st_ino, plan_file.read_bytes(),
                          plan_file.stat().st_ino)
                with ExitStack() as stack:
                    def seam(name, **kwargs):
                        return stack.enter_context(patch(name, **kwargs))
                    seam("shared_apply_operation.sys.platform", new="freebsd15")
                    seam("shared_apply_operation.os.geteuid", return_value=0)
                    seam("shared_apply_operation.SharedApplyOperation", return_value=store)
                    seam("shared_apply_seal.WORK", new=plan_root)
                    seam("voice_ipfw_adapter.require_lifecycle_lock")
                    seam("neutral_root_stage.verify_original_operation_pins")
                    seam("neutral_root_stage._verify_original_pinned_root", return_value=json.dumps(
                        {"service": {"enabled": old_on, "target_mode": "list"}}).encode())
                    seam("auto_detect_minute.inspect_inert_release", return_value="inactive")
                    seam("voice_live_inspect.examine_shared", return_value={"state": "stopped",
                        "source": "native-common", "config_digest": prior["candidate"]})
                    seam("neutral_schema3_quiescent_preimage._zero_processes")
                    seam("neutral_schema3_quiescent_preimage._safe_empty_directory")
                    seam("neutral_schema3_previous_physical._full_prior_tree", return_value="tree")
                    seam("neutral_schema3_quiescent_preimage._empty_kernel", return_value="kernel")
                    seam("shared_apply_seal.verify_seal", return_value={"sha256": {
                        "plan.json": hashlib.sha256(raw).hexdigest()}})
                    seam("auto_detect_destination_commit._qualified_shared_found_batch")
                    try:
                        if expected is None:
                            with self.assertRaises(SharedOperationError):
                                native_bound_stopped_gui_gate(operation if sealed else None)
                        else:
                            self.assertEqual(native_bound_stopped_gui_gate(operation), expected)
                    finally:
                        self.assertEqual((wal.read_bytes(), wal.stat().st_ino, plan_file.read_bytes(),
                                          plan_file.stat().st_ino), before)
                        self.assertEqual(store.read(), record)

    def test_retired_gui_stage_requires_completed_original_p2a_no_repair(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import Mock, MagicMock
        from shared_apply_operation import native_bound_stopped_gui_gate

        old = detail()
        record = {"schema": 1, "phase": "committed", "detail": old,
                  "manifest": {"schema": 2, "generation": old["id"],
                      "root_sha256": "c" * 64, "seal_sha256": "d" * 64,
                      "candidate_sha256": old["candidate"]}}
        proof = SimpleNamespace(operation_id=old["id"], generation=old["id"],
                     owner_candidate_sha256=old["candidate"], owner=object())
        stopped = {"state": "stopped", "source": "native-common",
                   "config_digest": old["candidate"]}
        store = Mock(read=Mock(return_value=record))
        queue = MagicMock()
        receipts = MagicMock()
        receipts._generation.return_value = Path("/no-real-epoch")
        with ExitStack() as stack:
            def seam(name, **kw):
                return stack.enter_context(patch(name, **kw))
            seam("shared_apply_operation.sys.platform", new="freebsd15")
            seam("shared_apply_operation.os.geteuid", return_value=0)
            seam("shared_apply_operation.SharedApplyOperation", return_value=store)
            seam("voice_ipfw_adapter.require_lifecycle_lock")
            seam("neutral_root_stage.verify_original_operation_pins")
            root = seam("neutral_root_stage._verify_original_pinned_root",
                return_value=b'{"service":{"enabled":true,"target_mode":"auto"}}')
            state = seam("voice_live_inspect.examine_shared", return_value=stopped)
            seam("neutral_schema3_quiescent_preimage._zero_processes")
            empty = seam("neutral_schema3_quiescent_preimage._safe_empty_directory")
            seam("neutral_schema3_previous_physical._full_prior_tree", return_value="tree")
            seam("neutral_schema3_quiescent_preimage._empty_kernel", return_value="kernel")
            seam("pwd.getpwnam", return_value=SimpleNamespace(pw_gid=1001))
            seam("auto_detect_queue.DurableInbox", return_value=queue)
            seam("auto_detect_epoch_receipts.EpochReceipts", return_value=receipts)
            seam("auto_detect_epoch_receipts._read", return_value=b"ready")
            attest = seam("auto_detect_owner.attest_learning_stopped_generation", return_value=proof)
            retirement = seam("auto_detect_learning_retirement.retired_learning_stopped", return_value=True)
            seam("neutral_schema3_quiescent_preimage._verify_idle_producer", return_value=("idle",))
            self.assertEqual(native_bound_stopped_gui_gate(), 2)
            self.assertEqual(queue.exclusive.call_count, 2)
            for call in queue.exclusive.call_args_list:
                self.assertEqual(call.kwargs, {"existing_only": True})
            for call in retirement.call_args_list:
                self.assertIs(call.kwargs["repair"], False)
            empty.assert_not_called()
            retirement.reset_mock()
            state.return_value = {**stopped, "state": "ready"}
            with self.assertRaises(SharedOperationError):
                native_bound_stopped_gui_gate()
            retirement.assert_not_called()
            state.return_value = stopped
            retirement.return_value = False
            with self.assertRaises(SharedOperationError):
                native_bound_stopped_gui_gate()
            retirement.return_value = True
            attest.return_value = SimpleNamespace(**{**vars(proof), "generation": "0"*32})
            with self.assertRaises(SharedOperationError):
                native_bound_stopped_gui_gate()
            attest.return_value = proof
            root.return_value = b'{"service":{"enabled":false,"target_mode":"list"}}'
            with self.assertRaises(SharedOperationError):
                native_bound_stopped_gui_gate()
            store._persist_record.assert_not_called()
            # Reuse only the real previous pin after a terminal rollback;
            # even a valid abandoned root cannot become the old owner.
            from shared_apply_operation import restored_retired_found_owner
            abandoned = {"id": "2"*32, "page": "strategies",
                         "base": old["candidate"], "candidate": "e"*64,
                         "changed_fields": ["general.enabled"]}
            abandoned_pin = {**record["manifest"], "schema": 1,
                             "generation": abandoned["id"],
                             "candidate_sha256": abandoned["candidate"]}
            restored = {"schema": 1, "phase": "restored", "detail": abandoned,
                        "previous": old, "previous_manifest": record["manifest"],
                        "manifest": abandoned_pin}
            store.read.return_value = restored
            root.return_value = b'{"service":{"enabled":true,"target_mode":"auto"}}'
            self.assertTrue(restored_retired_found_owner(restored))
            self.assertEqual(native_bound_stopped_gui_gate(), 2)
            self.assertEqual(root.call_args.kwargs["detail"], old)
            self.assertEqual(root.call_args.kwargs["binding"], record["manifest"])
            self.assertEqual(attest.call_args.kwargs, {"restored_record": restored})
            unbound = {k: v for k, v in restored.items() if k != "manifest"}
            store.read.return_value = unbound
            self.assertEqual(native_bound_stopped_gui_gate(), 2)
            for forbidden in (old["id"], abandoned["id"]):
                with self.assertRaises(SharedOperationError):
                    native_bound_stopped_gui_gate(forbidden)
            store.read.return_value = {**restored,
                "detail": {**abandoned, "base": "f"*64}}
            with self.assertRaises(SharedOperationError):
                native_bound_stopped_gui_gate()
            store._persist_record.assert_not_called()

    def test_native_gate_uses_only_trusted_shared_apply_owner(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            shared=root/"shared-apply"
            j=SharedApplyOperation(shared)
            for abandoned in ("voice-cutover", "voice-ipfw",
                              "voice-cutover-legacy-whole-receipt"):
                (root/abandoned).write_text("retired-old-evidence")
            self.assertTrue(native_lifecycle_gate(root=shared)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate("common-existing-unbound-auto",root=shared)["safe_to_mutate"])
            self.assertFalse(shared.exists())
            d1=detail()
            self.assertTrue(native_lifecycle_gate(root=shared)["safe_to_mutate"])
            j.advance("prepared",d1)
            self.assertFalse(native_lifecycle_gate("common-existing-unbound-auto",root=shared)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate("strategy-lab-native",root=shared)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate(root=shared)["safe_to_mutate"])
            j.advance("activating",d1)
            self.assertFalse(native_lifecycle_gate(root=shared)["safe_to_mutate"])
            self.assertTrue(native_lifecycle_gate("common-recover-activating",root=shared)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate("common-recover-saved",root=shared)["safe_to_mutate"])
            j.advance("activated",d1)
            self.assertTrue(native_lifecycle_gate("common-recover-activated",root=shared)["safe_to_mutate"])
            j.advance("config-saved",d1)
            self.assertTrue(native_lifecycle_gate("common-recover-saved",root=shared)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate("common-apply",root=shared)["safe_to_mutate"])
            j.advance("committed",d1)
            self.assertFalse(native_lifecycle_gate(root=shared)["safe_to_mutate"])
            self.assertTrue(native_lifecycle_gate("common-apply",root=shared)["safe_to_mutate"])
            self.assertTrue(native_lifecycle_gate("strategy-lab-native",root=shared)["safe_to_mutate"])
            self.assertTrue(native_lifecycle_gate("common-existing-unbound-auto",root=shared)["safe_to_mutate"])
            unbound = j.read()
            # Exact current immutable-root record must never use the old route.
            pin = {"schema": 1, "generation": d1["id"], "root_sha256": "a"*64,
                   "seal_sha256": "b"*64, "candidate_sha256": d1["candidate"]}
            j._persist_record({**unbound, "manifest": pin})
            self.assertFalse(native_lifecycle_gate("common-existing-unbound-auto",root=shared)["safe_to_mutate"])
            j._persist_record(unbound)
            self.assertFalse(native_lifecycle_gate(root=shared)["safe_to_mutate"])
            with self.assertRaises(SharedOperationError):
                native_lifecycle_gate("legacy-skip",root=shared)
            (shared/"operation.json").write_text("untrusted")
            with self.assertRaises(SharedOperationError):
                native_lifecycle_gate("common-apply",root=shared)

    def test_production_service_uses_shared_gate_without_old_cutover(self):
        service=(BACKEND.parent/"zapret_service.sh").read_text()
        gate=service.split("preflight_shared_apply_journal()\n{",1)[1].split("\n}\n",1)[0]
        self.assertIn("shared_apply_operation.py",gate)
        self.assertIn('native-gate "$@"',gate)
        self.assertNotIn("voice_cutover_guard.py",gate)
        self.assertNotIn("voice-cutover",gate)
        cli=BACKEND/"shared_apply_operation.py"
        for arguments,expected in ((["native-gate"],69),
                                   (["native-gate","common-apply"],69),
                                   (["native-gate","bogus"],64)):
            result=subprocess.run([sys.executable,str(cli),*arguments],
                                  capture_output=True,text=True,check=False)
            self.assertEqual(expected,result.returncode, result.stderr)
            self.assertNotIn("Traceback",result.stderr)

    def test_reviewed_legacy_only_exact_first_voice_with_witness(self):
        with tempfile.TemporaryDirectory() as d:
            j=SharedApplyOperation(Path(d)/"shared-apply")
            item=detail()
            with self.assertRaises(SharedOperationError):
                j.reviewed_legacy_detail()
            for phase in ("prepared","activating","requires-review"):
                j.advance(phase,item)
            self.assertEqual(item,j.reviewed_legacy_detail())
            self.assertTrue(native_lifecycle_gate(
                "common-recover-reviewed-legacy",root=j.root)["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate("common-apply",root=j.root)["safe_to_mutate"])
            evidence=(j.root/"operation.json").read_bytes()
            for ident,proof in (("2"*32,lambda:True),(item["id"],lambda:False)):
                with self.assertRaises(SharedOperationError):
                    j.finish_reviewed_legacy(ident,proof)
                self.assertEqual(evidence,(j.root/"operation.json").read_bytes())
            self.assertEqual("restored",
                             j.finish_reviewed_legacy(item["id"],lambda:True)["phase"])
            self.assertTrue(native_lifecycle_gate("common-apply",root=j.root)["safe_to_mutate"])
            with self.assertRaises(SharedOperationError):
                j.finish_reviewed_legacy(item["id"],lambda:True)
        with tempfile.TemporaryDirectory() as d:
            j=SharedApplyOperation(Path(d)/"shared-apply")
            original=detail("a"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                j.advance(phase,original)
            second=detail("b"*32)
            for phase in ("prepared","activating","requires-review"):
                j.advance(phase,second)
            with self.assertRaises(SharedOperationError):
                j.reviewed_legacy_detail()
            self.assertEqual("requires-review",j.read()["phase"])

    def test_missing_state_stays_readonly(self):
        with tempfile.TemporaryDirectory() as d:
            j=SharedApplyOperation(Path(d)/"shared-apply")
            self.assertTrue(j.advisory()["safe_to_mutate"])
            self.assertFalse(j.root.exists())

    def test_phase_chain_durable_guard_terminal_new_operation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            j=SharedApplyOperation(root/"shared-apply")
            for phase in ("prepared","activating","activated","config-saved"):
                j.advance(phase,detail())
                snapshot=(j.root/"operation.json").read_bytes()
                guard=native_lifecycle_gate(root=root/"shared-apply")
                self.assertEqual(("blocked","shared-apply-pending",phase),
                                 (guard["state"],guard["reason"],guard["phase"]))
                self.assertEqual(snapshot,(j.root/"operation.json").read_bytes())
                self.assertEqual(0o700,j.root.stat().st_mode & 0o777)
                self.assertEqual(0o600,(j.root/"operation.json").stat().st_mode & 0o777)
            j.advance("committed",detail())
            self.assertTrue(j.advisory()["safe_to_mutate"])
            self.assertEqual("shared-runtime-owned",
                             native_lifecycle_gate(root=root/"shared-apply")["reason"])
            self.assertTrue(native_lifecycle_gate("common-apply", root=root/"shared-apply")["safe_to_mutate"])
            with self.assertRaises(SharedOperationError):
                j.advance("prepared",detail())
            j.advance("prepared",detail("2"*32))
            self.assertFalse(j.advisory()["safe_to_mutate"])

    def test_rollback_uncertainty_and_replay_refusal(self):
        samples=(
            ("prepared","activating","activated","restored"),
            ("prepared","activating","requires-review"),
            ("prepared","activating","activated","restore-failed"),
            ("prepared","activating","activated","config-saved","requires-review"),
        )
        for phases in samples:
            with self.subTest(phases=phases),tempfile.TemporaryDirectory() as d:
                j=SharedApplyOperation(Path(d)/"shared-apply")
                for p in phases:j.advance(p,detail())
                self.assertEqual(phases[-1]=="restored",j.advisory()["safe_to_mutate"])
                with self.assertRaises(SharedOperationError):
                    j.advance("activated",detail())

    def test_inspect_cli_has_no_root_override_and_requires_freebsd_fd9(self):
        cli=BACKEND/"shared_apply_operation.py"
        result=subprocess.run([sys.executable,str(cli),"inspect"],
                              text=True,capture_output=True,check=False)
        self.assertEqual(69,result.returncode)
        invalid=subprocess.run([sys.executable,str(cli),"inspect","/tmp/other"],
                               capture_output=True,check=False)
        self.assertEqual(64,invalid.returncode)
        safe_recovery=subprocess.run(
            [sys.executable,str(cli),"recover-prepared","1"*32],
            capture_output=True,text=True,check=False,
        )
        self.assertEqual(69,safe_recovery.returncode,
                         "recovery must refuse missing FreeBSD FD9 instead of crashing")
        self.assertNotIn("Traceback",safe_recovery.stderr)

    def test_running_learning_prepared_durable_pin_and_pristine_abort(self):
        """One actual WAL, no launch and no old phase can consume the new proof."""
        import copy
        import stat
        from io import StringIO
        from contextlib import redirect_stdout
        import shared_apply_operation as journal
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken,
            DetachedLearningProducerPreimage, LockedRunningLearningPreimage)
        from auto_detect_learning_gc import completed_history_digest

        prior = dict(id="a"*32,page="strategies",base="b"*64,
                     candidate="c"*64,changed_fields=[])
        wanted = dict(id="d"*32,page="strategies",base=prior["candidate"],
                      candidate="e"*64,changed_fields=["hostlist.mode"])
        def binding(row, schema):
            return dict(schema=schema,generation=row["id"],candidate_sha256=row["candidate"],
                        root_sha256="f"*64,seal_sha256="1"*64)
        before = dict(schema=1,phase="prepared",detail=wanted,previous=prior,
                      manifest=binding(wanted,2),previous_manifest=binding(prior,1))
        owner = LockedRunningPredecessor(wanted["id"],prior["id"],"f"*64,
            prior["candidate"],"2"*64,PriorRunningToken(123,"child birth",456,
                "monitor birth","3"*64),None,executable_identity=(1,2,3,4,5,6,7,8,9,"4"*64))
        root_id = (1,10,stat.S_IFDIR|0o700,0,0,2,10,11)
        pending_id = (1,11,stat.S_IFDIR|0o700,0,0,2,10,11)
        lock_id = (1,12,stat.S_IFREG|0o600,0,0,1,10,11)
        empty = hashlib.sha256(b"").hexdigest()
        rows = ((1,13,0,empty),(1,14,0,empty))
        no_history = ("absent",None,0,completed_history_digest(()))
        for producer, history in (
                (DetachedLearningProducerPreimage(("absent",),None),no_history),
                (DetachedLearningProducerPreimage(("empty",root_id),None),
                 ("empty",root_id,0,completed_history_digest(()))),
                (DetachedLearningProducerPreimage(("idle",root_id,pending_id,lock_id),rows),
                 ("completed",(1,20,stat.S_IFDIR|0o700,0,0,3,10,11),1,"5"*64))):
            with self.subTest(layout=producer.layout[0]), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                root=Path(folder)
                store=SharedApplyOperation(root/"journal")
                store._persist_record(before)
                proof=LockedRunningLearningPreimage(owner,producer)
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                pins=stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                def checkpoint(attest, **kw):
                    return store._checkpoint_running_learning_prepared(before,proof,history,attest,
                            config_fd=4,shared_work_parent=root,**kw)
                raw=(store.root/"operation.json").read_bytes()
                for invalid in (lambda:False,lambda:(proof,no_history) if history!=no_history else None):
                    with self.assertRaises(SharedOperationError):
                        checkpoint(invalid)
                    self.assertEqual((store.root/"operation.json").read_bytes(),raw)
                if producer.layout[0] == "idle":
                    # A lost receipt after the one fsynced write must not
                    # trigger a replay or be mistaken for an unpinned owner.
                    original_persist=store._persist_record
                    def lose_reply(record):
                        original_persist(record)
                        raise OSError("test lost pre-cut WAL reply")
                    with patch.object(store,"_persist_record",side_effect=lose_reply):
                        with self.assertRaises(OSError):
                            checkpoint(lambda:(proof,history))
                    prepared=SharedApplyOperation(store.root).read()
                else:
                    prepared=checkpoint(lambda:(proof,history))
                self.assertEqual(prepared["phase"],"prepared")
                self.assertEqual(prepared["running_predecessor"],
                    journal._running_learning_prepared_pin(before,proof,history))
                self.assertIsNone(committed_owner(prepared))
                self.assertEqual(SharedApplyOperation(store.root).read(),prepared)
                self.assertEqual(set(store.root.iterdir()),{store.root/"operation.json"})
                for action in (None,"common-apply","common-recover-activating","strategy-lab-native"):
                    self.assertFalse(native_lifecycle_gate(action,root=store.root)["safe_to_mutate"])
                for mutate in (
                        lambda x:x.update(phase="activating"),
                        lambda x:x.update(phase="activated"),
                        lambda x:x.update(phase="committed"),
                        lambda x:x["detail"].update(changed_fields=[]),
                        lambda x:x["manifest"].update(schema=1),
                        lambda x:x["running_predecessor"].update(previous_id=wanted["id"]),
                        lambda x:x["running_predecessor"]["producer"].update(rows=[]),
                        lambda x:x["running_predecessor"]["history"].__setitem__(2,129),
                        lambda x:x["running_predecessor"].update(launch_claimed=True)):
                    bad=copy.deepcopy(prepared); mutate(bad)
                    with self.assertRaises(SharedOperationError):
                        journal._validate_record(bad)
                with self.assertRaises(SharedOperationError):
                    store._advance_bound_ordinary("activating",prepared,lambda:True,
                        shared_work_parent=root)
                with self.assertRaises(SharedOperationError):
                    store.advance("activating",wanted)
                with self.assertRaises(SharedOperationError):
                    checkpoint(lambda:(proof,history))
                with self.assertRaises(SharedOperationError):
                    journal._running_predecessor_pin(before,proof)
                # The actual original inspect dispatcher selects only the
                # existing pristine PREPARED recovery, never a RUNNING actuator.
                output=StringIO()
                with patch.object(journal,"SharedApplyOperation",return_value=store), \
                        patch("sys.platform","freebsd15"),patch("os.geteuid",return_value=0), \
                        redirect_stdout(output):
                    self.assertEqual(journal.main(["shared_apply_operation.py","inspect"]),0)
                self.assertEqual(output.getvalue(),"prepared "+wanted["id"]+" strategies\n")
                with self.assertRaises(SharedOperationError):
                    store.recover_prepared(wanted["id"],lambda:False,shared_work_parent=root)
                self.assertEqual(store.read(),prepared)
                restored=store.recover_prepared(wanted["id"],lambda:True,shared_work_parent=root)
                self.assertEqual(restored,{**before,"phase":"restored"})
                self.assertEqual(committed_owner(restored),prior)
                self.assertEqual(journal.committed_manifest(restored),before["previous_manifest"])
                self.assertEqual(set(store.root.iterdir()),{store.root/"operation.json"})
                self.assertGreaterEqual(pins.call_count,4)

    def test_prepared_only_recovery_attests_before_terminal_record(self):
        with tempfile.TemporaryDirectory() as folder:
            journal=SharedApplyOperation(Path(folder)/"shared-apply")
            d=detail()
            journal.advance("prepared",d)
            attempts=[]
            def witness():
                attempts.append("verified")
                return True
            journal.recover_prepared(d["id"],witness)
            self.assertEqual(["verified"],attempts)
            self.assertEqual("restored",journal.read()["phase"])
            with self.assertRaisesRegex(SharedOperationError,"prepared-only"):
                journal.recover_prepared(d["id"],witness)
        with tempfile.TemporaryDirectory() as folder:
            journal=SharedApplyOperation(Path(folder)/"shared-apply")
            d=detail()
            journal.advance("prepared",d)
            with self.assertRaisesRegex(SharedOperationError,"attestation"):
                journal.recover_prepared(d["id"],lambda: False)
            self.assertEqual("prepared",journal.read()["phase"])
            journal.advance("activating",d)
            with self.assertRaisesRegex(SharedOperationError,"prepared-only"):
                journal.recover_prepared(d["id"],lambda: True)
            self.assertEqual("activating",journal.read()["phase"])

    def test_previous_committed_owner_survives_prepared_power_cut_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            store=SharedApplyOperation(root/"shared-apply")
            initial=detail("a"*32)
            next_owner=detail("b"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase,initial)
            self.assertEqual(initial,committed_owner(store.read()))
            prepared=store.advance("prepared",next_owner)
            self.assertEqual(initial,prepared["previous"])
            self.assertEqual("shared-apply-pending",
                             native_lifecycle_gate(root=root/"shared-apply")["reason"])
            restored=store.recover_prepared(next_owner["id"],lambda: True)
            self.assertEqual(initial,restored["previous"])
            self.assertEqual(initial,committed_owner(store.read()))
            old=native_lifecycle_gate(root=root/"shared-apply")
            self.assertEqual("shared-runtime-owned",old["reason"])
            self.assertFalse(old["safe_to_mutate"])
            self.assertTrue(native_lifecycle_gate("common-apply", root=root/"shared-apply")["safe_to_mutate"])
            with self.assertRaisesRegex(SharedOperationError,"predecessor ID"):
                store.advance("prepared",initial)
            third=detail("c"*32)
            carry=store.advance("prepared",third)
            self.assertEqual(initial,carry["previous"])

    def test_previous_common_owner_remains_during_safe_pre_save_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            store=SharedApplyOperation(Path(temp)/"shared-apply")
            first=detail("a"*32)
            second=detail("b"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase,first)
            for phase in ("prepared","activating","activated","restored"):
                store.advance(phase,second)
            self.assertEqual(first,committed_owner(store.read()))
            self.assertEqual(first,store.read()["previous"])
            self.assertTrue(store.advisory()["safe_to_mutate"])

    def test_untrusted_predecessor_proof_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            store=SharedApplyOperation(root/"shared-apply")
            store.advance("prepared",detail("b"*32))
            import json
            path=store.root/"operation.json"
            record=json.loads(path.read_text())
            record["previous"]=detail("b"*32)
            path.write_text(json.dumps(record))
            with self.assertRaises(SharedOperationError):
                native_lifecycle_gate(root=root/"shared-apply")

    def test_pristine_activating_recovery_requires_previous_owner_and_attestation(self):
        with tempfile.TemporaryDirectory() as folder:
            j=SharedApplyOperation(Path(folder)/"shared-apply")
            previous=detail("a"*32)
            candidate=detail("b"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                j.advance(phase,previous)
            j.advance("prepared",candidate)
            j.advance("activating",candidate)
            with self.assertRaisesRegex(SharedOperationError,"pristine"):
                j.recover_activating_pristine(candidate["id"],"c"*32,lambda: True)
            with self.assertRaisesRegex(SharedOperationError,"attestation"):
                j.recover_activating_pristine(candidate["id"],previous["id"],lambda: False)
            self.assertEqual("activating",j.read()["phase"])
            restored=j.recover_activating_pristine(
                candidate["id"],previous["id"],lambda: True)
            self.assertEqual(previous,restored["previous"])
            self.assertEqual(previous,committed_owner(restored))
            with self.assertRaisesRegex(SharedOperationError,"pristine"):
                j.recover_activating_pristine(candidate["id"],previous["id"],lambda: True)
        with tempfile.TemporaryDirectory() as folder:
            j=SharedApplyOperation(Path(folder)/"shared-apply")
            d=detail("c"*32)
            j.advance("prepared",d)
            j.advance("activating",d)
            with self.assertRaisesRegex(SharedOperationError,"pristine"):
                j.recover_activating_pristine(d["id"],"a"*32,lambda: True)
            self.assertEqual("activating",j.read()["phase"])

    def test_cold_activated_completion_requires_predecessor_and_attestation(self):
        with tempfile.TemporaryDirectory() as folder:
            store=SharedApplyOperation(Path(folder)/"shared-apply")
            old=detail("a"*32); new=detail("b"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase,old)
            for phase in ("prepared","activating","activated"):
                store.advance(phase,new)
            with self.assertRaisesRegex(SharedOperationError,"activated rollback"):
                store.finish_activated_restore(new["id"],"c"*32,lambda: True)
            with self.assertRaisesRegex(SharedOperationError,"attestation"):
                store.finish_activated_restore(new["id"],old["id"],lambda: False)
            self.assertEqual("activated",store.read()["phase"])
            restored=store.finish_activated_restore(new["id"],old["id"],lambda: True)
            self.assertEqual("restored",restored["phase"])
            self.assertEqual(old,committed_owner(restored))
            with self.assertRaisesRegex(SharedOperationError,"activated rollback"):
                store.finish_activated_restore(new["id"],old["id"],lambda: True)
        with tempfile.TemporaryDirectory() as folder:
            store=SharedApplyOperation(Path(folder)/"shared-apply")
            d=detail()
            for phase in ("prepared","activating","activated"):
                store.advance(phase,d)
            with self.assertRaisesRegex(SharedOperationError,"activated rollback"):
                store.finish_activated_restore(d["id"],"a"*32,lambda: True)

    def test_installed_activating_completion_requires_exact_previous(self):
        with tempfile.TemporaryDirectory() as folder:
            store=SharedApplyOperation(Path(folder)/"shared-apply")
            previous=detail("a"*32)
            new=detail("b"*32)
            for phase in ("prepared","activating","activated","config-saved","committed"):
                store.advance(phase,previous)
            store.advance("prepared",new)
            store.advance("activating",new)
            with self.assertRaisesRegex(SharedOperationError,"activating rollback"):
                store.finish_activating_installed_restore(new["id"],"c"*32,lambda: True)
            with self.assertRaisesRegex(SharedOperationError,"attestation"):
                store.finish_activating_installed_restore(new["id"],previous["id"],lambda: False)
            self.assertEqual("activating",store.read()["phase"])
            restored=store.finish_activating_installed_restore(new["id"],previous["id"],lambda: True)
            self.assertEqual(previous,committed_owner(restored))
            self.assertEqual("restored",restored["phase"])
            with self.assertRaisesRegex(SharedOperationError,"activating rollback"):
                store.finish_activating_installed_restore(new["id"],previous["id"],lambda: True)

    def test_installed_activating_cli_refuses_missing_freebsd_fd9(self):
        result=subprocess.run(
            [sys.executable,str(BACKEND/"shared_apply_operation.py"),
             "finish-activating","a"*32,"b"*32],
            capture_output=True,text=True,check=False)
        self.assertEqual(69,result.returncode)
        self.assertNotIn("Traceback",result.stderr)

    def test_activated_cli_refuses_missing_freebsd_fd9(self):
        result=subprocess.run([sys.executable,str(BACKEND/"shared_apply_operation.py"),
                               "finish-activated","a"*32,"b"*32],
                              capture_output=True,text=True,check=False)
        self.assertEqual(69,result.returncode)
        self.assertNotIn("Traceback",result.stderr)

    def test_post_save_recovery_only_after_attested_runtime_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            j=SharedApplyOperation(root/"shared-apply")
            d=detail("4"*32)
            for phase in ("prepared","activating","activated","config-saved"):
                j.advance(phase,d)
            self.assertFalse(native_lifecycle_gate(root=root/"shared-apply")["safe_to_mutate"])
            self.assertFalse(native_lifecycle_gate("common-apply", root=root/"shared-apply")["safe_to_mutate"])
            self.assertTrue(native_lifecycle_gate("common-recover-saved", root=root/"shared-apply")["safe_to_mutate"])
            with self.assertRaisesRegex(SharedOperationError,"attestation"):
                j.finish_saved(d["id"],lambda: False)
            self.assertEqual("config-saved",j.read()["phase"])
            completed=j.finish_saved(d["id"],lambda: True)
            self.assertEqual("committed",completed["phase"])
            with self.assertRaisesRegex(SharedOperationError,"saved-only"):
                j.finish_saved(d["id"],lambda: True)
        with tempfile.TemporaryDirectory() as folder:
            j=SharedApplyOperation(Path(folder)/"shared-apply")
            d=detail()
            for phase in ("prepared","activating","activated"):
                j.advance(phase,d)
            with self.assertRaisesRegex(SharedOperationError,"saved-only"):
                j.finish_saved(d["id"],lambda: True)
            self.assertEqual("activated",j.read()["phase"])

    def test_activating_cli_refuses_unprivileged_or_missing_fd9(self):
        cli=BACKEND/"shared_apply_operation.py"
        result=subprocess.run([sys.executable,str(cli),"recover-activating",
                               "a"*32,"b"*32],
                              capture_output=True,text=True,check=False)
        self.assertEqual(69,result.returncode)
        self.assertNotIn("Traceback",result.stderr)

    def test_saved_finish_cli_refuses_unprivileged_or_missing_fd9(self):
        cli=BACKEND/"shared_apply_operation.py"
        result=subprocess.run([sys.executable,str(cli),"finish-saved","4"*32],
                              capture_output=True,text=True,check=False)
        self.assertEqual(69,result.returncode)
        self.assertNotIn("Traceback",result.stderr)

    def test_invalid_identity_fields_and_reordered_phase(self):
        with tempfile.TemporaryDirectory() as d:
            j=SharedApplyOperation(Path(d)/"shared-apply")
            good=detail()
            for bad in (
                {**good,"id":"wrong"},
                {**good,"page":"unknown"},
                {**good,"base":"bad"},
                {**good,"changed_fields":["hostlist.telegramips"]*2},
                {**good,"changed_fields":["../../etc/passwd"]},
            ):
                with self.assertRaises(SharedOperationError):
                    j.advance("prepared",bad)
            self.assertFalse(j.root.exists())
            j.advance("prepared",good)
            for phase,values in (("committed",good),
                                 ("activated",good),
                                 ("activating",detail("3"*32))):
                with self.assertRaises(SharedOperationError):
                    j.advance(phase,values)
            self.assertEqual("prepared",j.read()["phase"])

    def test_symlink_orphan_corruption_and_foreign_file_block(self):
        for issue in ("orphan","root-link","file-link","bad-json","extra","bad-mode"):
            with self.subTest(issue=issue),tempfile.TemporaryDirectory() as d:
                root=Path(d); j=SharedApplyOperation(root/"shared-apply")
                if issue=="root-link":
                    target=root/"other"; target.mkdir()
                    j.root.symlink_to(target)
                else:
                    # The writer itself creates the trusted root. Creating
                    # an empty root first intentionally represents a crash.
                    if issue in ("file-link","extra","bad-mode"):
                        j.advance("prepared",detail())
                    else:
                        j.root.mkdir(mode=0o700)
                    if issue=="file-link":
                        (j.root/"operation.json").unlink()
                        (j.root/"operation.json").symlink_to(root/"unknown")
                    elif issue=="bad-json":
                        (j.root/"operation.json").write_text("{bad")
                    elif issue=="extra":
                        (j.root/"tmp").write_text("unexpected")
                    elif issue=="bad-mode":
                        j.root.chmod(0o755)
                with self.assertRaises(SharedOperationError):
                    native_lifecycle_gate(root=root/"shared-apply")

    def test_cli_refuses_nonfreebsd_or_missing_fd9(self):
        cli=BACKEND/"shared_apply_operation.py"
        p=subprocess.run([sys.executable,str(cli),"record","prepared",
                          "1"*32,"voice","a"*64,"b"*64,"hostlist.telegramips"],
                         text=True,capture_output=True,check=False)
        self.assertEqual(69,p.returncode)

    def test_existing_service_routes_record_under_fd9(self):
        service=(BACKEND.parent/"zapret_service.sh").read_text()
        self.assertIn("shared_apply_record_service()",service)
        self.assertIn("shared-apply-record)",service)
        self.assertIn("service_with_lifecycle_lock",service)
        guard=service.split("if ! ",1)[0] if False else service.split(
            "# Do not permit ANY legacy lifecycle action",1)[1].split(
            'service_dispatch "$@"',1)[0]
        self.assertNotIn("shared-apply-record",guard)

if __name__=="__main__":
    unittest.main(verbosity=2)
