#!/usr/bin/env python3
"""TZ6v2 original P2 destination owner: reversible 3-source file write tests.

The original file-batch tests call the private already-locked helper with
disposable files. Portable S14 admission/recovery tests loaded below model
Native FD9 and physical observers explicitly; they are not Native acceptance.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND = (Path(__file__).resolve().parents[1] / "src/opnsense/scripts"
           / "OPNsense/Zapret/backend")
sys.path.insert(0, str(BACKEND))

from auto_detect_gui_hostlist import _create
import auto_detect_destination_commit as destination
from shared_apply_operation import SharedApplyOperation, SharedOperationError
from shared_apply_found_stage import FoundStageRefused, qualify_readonly
from auto_detect_destination_commit import (
    DestinationRefused, SHARED_FOUND_NAMES, _locked_shared_found_replace,
    _locked_shared_found_apply_journal,
    _replace, _plan_shared_found_under_original_locks,
    _shared_found_assert_missing,
    shared_apply_found_files_original_fd9,
)


def sha(data: bytes) -> str:
    return hashlib.sha256(b"present\0" + data).hexdigest()


class OriginalFoundFileBatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="original-fd9-found-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.root.chmod(0o700)
        self.uid = os.geteuid()
        self.targets = {
            name: self.root / (name + ".txt") for name in SHARED_FOUND_NAMES
        }
        self.old = {"youtube": "example.com\n", "user": "example.org\n",
                    "auto": ""}
        self.new = {"youtube": "example.com\nfresh.com\n", "user": "",
                    "auto": "shared.org\n"}
        for name, path in self.targets.items():
            path.write_text(self.old[name])
            path.chmod(0o600)

    def plan(self, new=None):
        new = self.new if new is None else new
        rows = {}
        for name, path in self.targets.items():
            before = self.old[name].encode()
            st = path.lstat()
            rows[name] = {
                "before": before.decode(), "after": new[name],
                "before_status": "present",
                "before_revision": sha(before),
                "before_device": st.st_dev, "before_inode": st.st_ino,
                "before_ctime_ns": st.st_ctime_ns,
                "before_mtime_ns": st.st_mtime_ns, "before_size": st.st_size,
            }
        return rows

    def test_original_p2_descriptor_is_borrowed_by_joined_child(self):
        # Actual kernel flock and joined shell->Python child. No native
        # runtime, privileged files or mocked descriptor operations.
        from neutral_schema3_quiescent_preimage import _run_bound_restore_joined
        path = self.root / "original-p2.lock"
        path.touch(mode=0o600)
        child = ("import os,sys; from pathlib import Path; "
                 "sys.path.insert(0,sys.argv[1]); "
                 "from auto_detect_destination_commit import "
                 "_assert_inherited_destination_fd; "
                 "_assert_inherited_destination_fd(int(sys.argv[3]),"
                 "Path(sys.argv[2]),os.geteuid())")
        def joined(fd):
            return _run_bound_restore_joined(("/bin/sh","-c",'exec "$@"',"p2-child",
                sys.executable,"-c",child,str(BACKEND),str(path),str(fd)),
                pass_fds=(fd,),budget=10,capture_output=True)
        lock = destination.exclusive_destination_lock
        with lock(path,self.uid) as inherited:
            self.assertIs(type(inherited),int)
            self.assertEqual(joined(inherited).returncode,0)
            foreign = os.open(path,os.O_RDONLY)
            try:
                self.assertNotEqual(joined(foreign).returncode,0)
                with self.assertRaisesRegex(DestinationRefused,"foreign_gui_open_description"):
                    destination._assert_inherited_destination_fd(foreign,path,self.uid)
            finally:
                os.close(foreign)
            other = self.root / "foreign-p2.lock"
            other.touch(mode=0o600)
            foreign = os.open(other,os.O_RDONLY)
            try:
                self.assertNotEqual(joined(foreign).returncode,0)
            finally:
                os.close(foreign)
            # Child success and refusal did not unlock the original parent.
            with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                with lock(path,self.uid):
                    self.fail("second P2 acquired")
            self.assertEqual(joined(inherited).returncode,0)
        unlocked = os.open(path,os.O_RDONLY)
        try:
            self.assertNotEqual(joined(unlocked).returncode,0)
            with self.assertRaisesRegex(DestinationRefused,"inherited_gui_was_not_locked"):
                destination._assert_inherited_destination_fd(unlocked,path,self.uid)
        finally:
            os.close(unlocked)
        with lock(path,self.uid) as inherited:
            self.assertEqual(joined(inherited).returncode,0)
            path.rename(self.root / "parked-lock")
            path.touch(mode=0o600)
            self.assertNotEqual(joined(inherited).returncode,0)

    def test_original_d15_joined_actuator_keeps_p2_until_terminal(self):
        from contextlib import ExitStack, contextmanager, redirect_stdout
        from dataclasses import replace
        from io import StringIO
        import subprocess
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken, RunningBoundCutoverReceipt)
        from shared_apply_operation import _config_observation_witness, committed_owner
        import auto_detect_effective_known as effective
        real_lock = destination.exclusive_destination_lock
        real_borrow = destination._assert_inherited_destination_fd
        real_files = destination._attest_found_restored_locked
        real_restore = destination._restore_found_preimages_locked
        real_sync = os.fsync

        for changed in (True, False):
            with self.subTest(changed_config=changed), ExitStack() as stack:
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                rows = self.plan()
                prior = dict(id="d"*32,page="strategies",base="e"*64,candidate="a"*64,changed_fields=[])
                detail = dict(id="b"*32,page="strategies",base=prior["candidate"],
                    candidate="c"*64 if changed else prior["candidate"],
                    changed_fields=["hostlist.youtubedomains"] if changed else [])
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=detail["changed_fields"],found_intent=dict(
                        config_revision=detail["base"],commit_authorized=False),found_batch=rows)).encode()
                def pin(owner, root):
                    return dict(schema=1,generation=owner["id"],root_sha256=root,
                        seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                store = SharedApplyOperation(self.root / ("actuator-" + str(changed)),owner=self.uid)
                prepared = store.prepare_found(detail,raw,lambda _: True,runtime_mode="1")
                prepared = store._persist_record({**prepared,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                running = PriorRunningToken(101,"child",102,"monitor","4"*64)
                proof = LockedRunningPredecessor(detail["id"],prior["id"],"3"*64,detail["base"],
                    "5"*64,running,None,executable_identity=(1,2,33261,0,0,1,100,4,5,"6"*64))
                quiescent = RunningBoundCutoverReceipt(detail["id"],"2"*64,detail["base"],
                    "8"*64,"5"*64,True,None,None,"native-managed-kernel-prior-quiescent")
                replacement = replace(proof,running=replace(running,pid=201,started="replacement"))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=b'{"service":{"enabled":true,"target_mode":"list"}}'))
                active = store._begin_running_found_files(prepared,raw,config_fd=4,
                    config_digest=detail["base"],observe=lambda: (proof,None))
                if changed:
                    _locked_shared_found_apply_journal(rows,self.targets,store=store,
                        detail=detail,plan_bytes=raw,uid=self.uid,attest=lambda *_: True,
                        bound_attest=lambda current: store.read()==current)
                    self.assertEqual(store.read()["phase"],"found-files-written")
                witness = _config_observation_witness(detail,active["found"]["plan_sha256"],detail["base"])
                p2 = self.root / ("actuator-p2-" + str(changed))
                config_path = self.root / ("actuator-config-" + str(changed))
                config_path.write_bytes(b"original config fixture")
                config = stack.enter_context(config_path.open("r+b"))
                # FD4 is the native shell ABI. Reserve it in the fixture
                # so the WAL's own fsync can never be confused with Config.
                try:
                    os.fstat(4)
                except OSError:
                    stack.enter_context(config_path.open("r+b"))
                os.fstat(4)
                locks, acquisitions, children = [], [], []
                restored_runtime = False
                @contextmanager
                def lock(path,uid,**kwargs):
                    self.assertFalse(locks,"recursive P2")
                    self.assertEqual((path,uid),(p2,0))
                    with real_lock(path,self.uid,**kwargs) as fd:
                        acquisitions.append(fd)
                        locks.append(fd)
                        try:
                            yield fd
                        finally:
                            locks.pop()
                def borrow(fd,path,uid):
                    self.assertEqual((path,uid),(p2,0))
                    self.assertEqual(len(locks),1)
                    return real_borrow(fd,path,self.uid)
                def context(*args,**kwargs):
                    self.assertTrue(kwargs["running"])
                    return store,store.read(),raw,rows,self.targets,lambda:True
                def local_files(batch,targets,current,*,uid):
                    self.assertEqual((len(locks),uid),(1,0))
                    return real_files(batch,targets,current,uid=self.uid)
                def local_restore(*args,**kwargs):
                    self.assertEqual((len(locks),kwargs["uid"]),(1,0))
                    return real_restore(*args,**{**kwargs,"uid":self.uid})
                def physical(current,**kwargs):
                    self.assertEqual((len(locks),current,kwargs["found_prelaunch"]),(1,store.read(),True))
                    if restored_runtime:
                        if kwargs["stage"] != "rollback-restored":
                            raise DestinationRefused("old runtime already restored")
                        return replacement
                    if kwargs["stage"] == "rollback-restored":
                        raise DestinationRefused("old runtime not restored")
                    self.assertEqual(kwargs["stage"],"rollback-quiescent")
                    return quiescent
                def sync(fd):
                    if fd == 4:
                        self.assertEqual(len(locks),1)
                        return real_sync(config.fileno())
                    return real_sync(fd)
                stack.enter_context(patch("auto_detect_gui_hostlist.AUTO_LOCK",p2))
                stack.enter_context(patch.object(destination,"exclusive_destination_lock",side_effect=lock))
                stack.enter_context(patch.object(destination,"_assert_inherited_destination_fd",side_effect=borrow))
                stack.enter_context(patch.object(destination,"_read_native_found_wal_context",side_effect=context))
                stack.enter_context(patch.object(destination,"_attest_found_restored_locked",side_effect=local_files))
                stack.enter_context(patch.object(destination,"_restore_found_preimages_locked",side_effect=local_restore))
                stack.enter_context(patch("neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                    side_effect=physical))
                stack.enter_context(patch("neutral_shared_apply_source_gate._read",
                    return_value=b'{"capture":{"wan":"wan"}}'))
                wan = stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked",
                    return_value="wan"))
                stack.enter_context(patch("shared_apply_operation.os.fsync",side_effect=sync))
                def child(command,*,pass_fds,budget,capture_output):
                    nonlocal restored_runtime
                    self.assertEqual(len(locks),1)
                    self.assertEqual(command[2:5],("shared-apply-running-bound-restore-physical",detail["id"],witness))
                    borrowed = int(command[5][-1])
                    self.assertIn(borrowed,range(5,9))
                    self.assertEqual(pass_fds,(9,4,borrowed))
                    self.assertEqual((budget,capture_output),(120,True))
                    real_borrow(borrowed,p2,self.uid)
                    with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                        with real_lock(p2,self.uid):
                            self.fail("child can acquire second P2")
                    output = StringIO()
                    with redirect_stdout(output):
                        rc = effective.main(["guard-running-bound-restore-shell",*command[3:]])
                    self.assertEqual((rc,output.getvalue()),(0,"running-bound-restore-shell=quiescent\n"))
                    children.append(command)
                    if len(children)==1:
                        # Changed Config case loses the reply AFTER physical
                        # restoration; unchanged case failed before restore.
                        restored_runtime = changed
                        return subprocess.CompletedProcess(command,70,b"",b"failure")
                    restored_runtime = True
                    return subprocess.CompletedProcess(command,0,b"running-bound-physical=restored\n",b"")
                joined = stack.enter_context(patch("neutral_schema3_quiescent_preimage._run_bound_restore_joined",
                    side_effect=child))
                def run(image=witness):
                    return destination._run_running_found_quiescent_restore_locked(detail["id"],image,config_fd=4)
                before = store.read()
                with self.assertRaisesRegex(DestinationRefused,"restore_base_scope"):
                    run("9"*64)
                wan.return_value="opt1"
                with self.assertRaisesRegex(DestinationRefused,"restore_wan_changed"):
                    run()
                wan.return_value="wan"
                self.assertEqual(store.read(),before)
                joined.assert_not_called()
                with self.assertRaisesRegex(DestinationRefused,"restore_outcome_uncertain"):
                    run()
                self.assertEqual(joined.call_count,1)
                pending=store.read()
                self.assertEqual(pending["phase"],"found-restoring")
                self.assertEqual(pending["running_predecessor"],active["running_predecessor"])
                self.assert_old()
                self.assertEqual(locks,[])
                # A lost receipt with a fully restored physical owner must
                # finish from readback, not relaunch. Only the actually
                # quiescent case may retry the original actuator.
                if changed:
                    good_replacement = replacement
                    replacement = replace(replacement,release_sha256="7"*64)
                    with self.assertRaises((DestinationRefused,SharedOperationError)):
                        run()
                    self.assertEqual((store.read(),joined.call_count),(pending,1))
                    replacement = good_replacement
                    # A terminal write refusal is not an actuator retry.
                    with patch.object(store,"_finish_running_found_rollback",
                                      side_effect=SharedOperationError("terminal write refused")):
                        with self.assertRaisesRegex(SharedOperationError,"terminal write refused"):
                            run()
                    self.assertEqual((store.read(),joined.call_count),(pending,1))
                before_acquisitions=len(acquisitions)
                result=run()
                self.assertEqual(len(acquisitions),before_acquisitions+1)
                self.assertEqual((joined.call_count,locks),(1 if changed else 2,[]))
                self.assertEqual(result,{**{k:v for k,v in pending.items()
                    if k not in ("found","running_predecessor")},"phase":"restored"})
                self.assertEqual(store.read(),result)
                self.assertEqual(committed_owner(result),prior)
                self.assertEqual(config_path.read_bytes(),b"original config fixture")
                self.assert_old()
                with real_lock(p2,self.uid):
                    pass

    def test_joined_running_found_forward_coordinator(self):
        # Actual original WAL/CAS and P2; only platform observation and
        # shell process execution substituted. Invoke actual private CLI.
        from contextlib import ExitStack, contextmanager, redirect_stdout
        from io import StringIO
        from dataclasses import replace
        import subprocess
        import auto_detect_effective_known as effective
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken, RunningBoundCutoverReceipt,
            CandidateEngineOnlyToken)
        from shared_apply_operation import _config_observation_witness, native_lifecycle_gate
        real_lock = destination.exclusive_destination_lock
        real_borrow = destination._assert_inherited_destination_fd
        real_after = destination._attest_found_after_locked
        for fault in ("none", "save-handshake", "save-reply-lost", "policy", "prepare-reply", "launch-reply", "staged-drift",
                      "rollback-staged-running", "rollback-staged-quiet", "rollback-prior-running",
                      "rollback-prior-quiet", "rollback-prior-engine-only", "rollback-staged-engine-only",
                      "rollback-foreign", "rollback-lost", "rollback-lied"):
            with self.subTest(fault=fault), ExitStack() as stack:
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                rows = self.plan()
                prior = dict(id="d"*32,page="strategies",base="e"*64,candidate="a"*64,changed_fields=[])
                detail = dict(id="b"*32,page="strategies",base=prior["candidate"],
                    candidate="c"*64,changed_fields=["hostlist.youtubedomains"])
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=detail["changed_fields"],found_intent=dict(
                        config_revision=detail["base"],commit_authorized=False),found_batch=rows)).encode()
                def pin(owner, root):
                    return dict(schema=1,generation=owner["id"],root_sha256=root,
                        seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                store = SharedApplyOperation(self.root / ("forward-" + fault),owner=self.uid)
                prepared = store.prepare_found(detail,raw,lambda _: True,runtime_mode="1")
                prepared = store._persist_record({**prepared,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                running = PriorRunningToken(101,"child",102,"monitor","4"*64)
                proof = LockedRunningPredecessor(detail["id"],prior["id"],"3"*64,detail["base"],
                    "5"*64,running,None,executable_identity=(1,2,33261,0,0,1,100,4,5,"6"*64))
                quiescent = RunningBoundCutoverReceipt(detail["id"],"2"*64,detail["base"],
                    "8"*64,"5"*64,True,None,None,"native-managed-kernel-prior-quiescent")
                staged = replace(quiescent,running=replace(running,pid=201,started="replacement"),
                    executable_identity=proof.executable_identity,kernel_state="native-managed-kernel-staged")
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=b'{"service":{"enabled":true,"target_mode":"list"}}'))
                active = store._begin_running_found_files(prepared,raw,config_fd=4,
                    config_digest=detail["base"],observe=lambda: (proof,None))
                witness = _config_observation_witness(detail,active["found"]["plan_sha256"],detail["base"])
                p2 = self.root / ("forward-p2-" + fault)
                locks, acquisitions, events = [], [], []
                physical_state = "old"
                replacement = replace(proof,running=replace(running,pid=301,started="restored"))
                real_restore = destination._restore_found_preimages_locked
                real_restored = destination._attest_found_restored_locked
                config_path = self.root / ("config-" + fault)
                config_path.write_bytes(b"original config fixture")
                config_file = stack.enter_context(config_path.open("r+b"))
                real_sync = os.fsync
                def sync(fd):
                    if fd == 4:
                        self.assertEqual(len(locks),1)
                        return real_sync(config_file.fileno())
                    return real_sync(fd)
                stack.enter_context(patch("shared_apply_operation.os.fsync",side_effect=sync))
                def restore_files(*args,**kwargs):
                    self.assertEqual((len(locks),physical_state),(1,"quiet"))
                    events.append("restore-files")
                    return real_restore(*args,**{**kwargs,"uid":self.uid})
                stack.enter_context(patch.object(destination,"_restore_found_preimages_locked",side_effect=restore_files))
                stack.enter_context(patch.object(destination,"_attest_found_restored_locked",
                    side_effect=lambda batch,targets,record,uid: real_restored(batch,targets,record,uid=self.uid)))
                @contextmanager
                def lock(path,uid,**kwargs):
                    self.assertFalse(locks,"recursive P2")
                    with real_lock(path,self.uid,**kwargs) as fd:
                        acquisitions.append(fd); locks.append(fd)
                        try: yield fd
                        finally: locks.pop()
                def borrow(fd,path,uid):
                    self.assertEqual((path,uid,len(locks)),(p2,0,1))
                    return real_borrow(fd,path,self.uid)
                def context(*args,**kwargs):
                    self.assertTrue(kwargs["running"])
                    return store,store.read(),raw,rows,self.targets,lambda:True
                def preimages(verified,targets,**kwargs):
                    self.assertEqual(len(locks),1)
                    for name,row in verified.items():
                        now,st = destination._target(targets[name],self.uid)
                        self.assertEqual((now,(st.st_dev,st.st_ino,st.st_ctime_ns,st.st_mtime_ns,st.st_size)),(row[0],row[2]))
                def observe(current,**kwargs):
                    self.assertEqual((len(locks),current,kwargs["found_prelaunch"]),(1,store.read(),True))
                    phase = kwargs["stage"]
                    if phase == "rollback-intact":
                        if physical_state != "old": raise DestinationRefused("old owner lost")
                        return proof
                    if phase == "prelaunch":
                        self.assertEqual(physical_state,"quiet")
                        return quiescent
                    if phase == "rollback-candidate":
                        if fault == "rollback-foreign": raise DestinationRefused("foreign kernel")
                        if physical_state == "quiet": return replace(quiescent,kernel_state="native-managed-kernel-prior")
                        prior_kernel = "-prior-" in fault
                        quiet = fault.endswith("-quiet")
                        return replace(staged,
                            kernel_state="native-managed-kernel-prior" if prior_kernel else staged.kernel_state,
                            running=(None if quiet else CandidateEngineOnlyToken(staged.running.pid,
                                "Sat Dec 12 20:00:00 2026",staged.running.argv_sha256)
                                if fault.endswith("-engine-only") else staged.running),
                            executable_identity=None if quiet else staged.executable_identity)
                    if phase == "rollback-quiescent":
                        if physical_state != "quiet": raise DestinationRefused("candidate still live")
                        return quiescent
                    if phase == "rollback-restored":
                        self.assertEqual(physical_state,"restored")
                        return replacement
                    self.assertEqual((phase,physical_state),("staged","staged"))
                    if fault == "staged-drift": raise DestinationRefused("staged drift")
                    return staged
                def write(s, record, body, batch, targets, attest, *, before_save, bound_attest):
                    self.assertIsNone(before_save)
                    self.assertEqual((len(locks),physical_state),(1,"quiet")); events.append("files")
                    return _locked_shared_found_apply_journal(batch,targets,store=s,
                        detail=record["detail"],plan_bytes=body,uid=self.uid,
                        attest=lambda *_: attest(),bound_attest=bound_attest)
                stack.enter_context(patch("auto_detect_gui_hostlist.AUTO_LOCK",p2))
                stack.enter_context(patch.object(destination,"exclusive_destination_lock",side_effect=lock))
                stack.enter_context(patch.object(destination,"_assert_inherited_destination_fd",side_effect=borrow))
                stack.enter_context(patch.object(destination,"_read_native_found_wal_context",side_effect=context))
                stack.enter_context(patch("auto_detect_effective_known._verify_planned_preimages_locked",side_effect=preimages))
                stack.enter_context(patch.object(destination,"_write_shared_found_files_locked",side_effect=write))
                stack.enter_context(patch.object(destination,"_attest_found_after_locked",
                    side_effect=lambda batch,targets,record,uid: real_after(batch,targets,record,uid=self.uid)))
                stack.enter_context(patch("auto_detect_owned_sources.read_owned",
                    side_effect=lambda *a,**k: {name:self.targets[name].read_text() for name in ("youtube","user")}))
                stack.enter_context(patch("neutral_schema3_previous_physical._observe_running_bound_cutover_locked",side_effect=observe))
                stack.enter_context(patch("neutral_shared_apply_source_gate._read",return_value=b'{"capture":{"wan":"wan"}}'))
                stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked",return_value="wan"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._sealed_candidate_wan",return_value="wan"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._require_candidate_wan_address"))
                stack.enter_context(patch("auto_detect_owner._run",return_value="0\n" if fault=="policy" else "1\n"))
                def child(command,*,pass_fds,budget,capture_output):
                    nonlocal physical_state
                    self.assertEqual((len(locks),command[3:5]),(1,(detail["id"],witness)))
                    fd = int(command[5][-1]); self.assertIn(fd,range(5,9))
                    self.assertEqual(pass_fds,(9,4,fd)); real_borrow(fd,p2,self.uid)
                    with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                        with real_lock(p2,self.uid): self.fail("second P2")
                    if command[2] == "shared-apply-running-bound-restore-physical":
                        output = StringIO()
                        if command[5].startswith("--found-quiesce-fd="):
                            self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                            with redirect_stdout(output):
                                rc = effective.main(["guard-running-found-quiesce-shell",detail["id"],witness,f"--found-fd={fd}"])
                            if fault == "rollback-foreign":
                                self.assertEqual((rc,output.getvalue()),(69,""))
                                return subprocess.CompletedProcess(command,69,b"",b"")
                            self.assertEqual(rc,0)
                            kernel = "prior" if "-prior-" in fault else "staged"
                            process = ("quiet" if fault.endswith("-quiet") else
                                f"engine-only:{staged.running.pid}:Sat Dec 12 20:00:00 2026"
                                if fault.endswith("-engine-only") else "running")
                            self.assertEqual(output.getvalue(),f"running-bound-found-quiesce={kernel}:{process}\n")
                            events.append("quiesce")
                            if fault != "rollback-lied": physical_state = "quiet"
                            if fault == "rollback-lost": return subprocess.CompletedProcess(command,70,b"",b"")
                            return subprocess.CompletedProcess(command,0,b"running-bound-found-physical=quiescent\n",b"")
                        self.assertEqual(command[5],f"--found-fd={fd}")
                        self.assert_old()
                        with redirect_stdout(output):
                            rc = effective.main(["guard-running-bound-restore-shell",detail["id"],witness,f"--found-fd={fd}"])
                        self.assertEqual((rc,output.getvalue()),(0,"running-bound-restore-shell=quiescent\n"))
                        events.append("restore-runtime"); physical_state="restored"
                        return subprocess.CompletedProcess(command,0,b"running-bound-physical=restored\n",b"")
                    self.assertEqual(command[2],"shared-apply-running-bound-physical")
                    prepare = command[5].startswith("--found-prepare-fd=")
                    verb = "guard-running-found-prepare-shell" if prepare else "claim-running-found-launch-shell"
                    output = StringIO()
                    with redirect_stdout(output):
                        rc = effective.main([verb,detail["id"],witness,f"--found-fd={fd}"])
                    if fault=="policy":
                        self.assertEqual((rc,output.getvalue()),(69,""))
                        return subprocess.CompletedProcess(command,69,b"",b"")
                    self.assertEqual((rc,output.getvalue()),(0,"running-bound-found-shell="+
                        ("prepared:" if prepare else "claimed:")+detail["candidate"]+"\n"))
                    if prepare:
                        events.append("prepare"); physical_state="quiet"
                        if fault=="prepare-reply": return subprocess.CompletedProcess(command,70,b"",b"")
                        return subprocess.CompletedProcess(command,0,b"running-bound-found-physical=prepared\n",b"")
                    events.append("launch"); physical_state="staged"
                    if fault=="launch-reply": return subprocess.CompletedProcess(command,70,b"",b"")
                    return subprocess.CompletedProcess(command,0,b"running-bound-found-physical=staged\n",b"")
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._run_bound_restore_joined",side_effect=child))
                def callback():
                    self.assertEqual(len(locks),1)
                    self.assertEqual(store.read()["phase"],"found-config-saving")
                    self.assertEqual(events,["prepare","files","launch"])
                    with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                        with real_lock(p2,self.uid): self.fail("P2 lost before native save")
                    events.append("save-callback")
                    if fault == "save-reply-lost": raise RuntimeError("save reply lost")
                def run():
                    return destination._run_running_found_activation_locked(detail["id"],witness,config_fd=4,
                        before_save=callback if fault.startswith("save-") else None)
                if fault in ("none","save-handshake") or fault.startswith("rollback-"):
                    record, receipt = run(); self.assertEqual((record,receipt),(store.read(),staged))
                elif fault == "save-reply-lost":
                    with self.assertRaisesRegex(RuntimeError,"save reply lost"): run()
                else:
                    with self.assertRaises(DestinationRefused): run()
                self.assertEqual(len(acquisitions),1); self.assertEqual(locks,[])
                if fault.startswith("save-"):
                    self.assertEqual(events,["prepare","files","launch","save-callback"])
                    self.assertEqual(store.read()["phase"],"found-config-saving")
                    self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                    with self.assertRaisesRegex(DestinationRefused,"activation_scope"): run()
                    self.assertEqual(events,["prepare","files","launch","save-callback"])
                    if fault == "save-reply-lost":
                        # Parent failed BEFORE changing Config. Only a fresh
                        # distinct base observation authorizes rollback.
                        from shared_apply_operation import _config_observation_witness
                        saved_witness = _config_observation_witness(detail,store.read()["found"]["plan_sha256"],detail["candidate"])
                        with self.assertRaisesRegex(DestinationRefused,"restore_base_scope"):
                            destination._run_running_found_quiescent_restore_locked(detail["id"],saved_witness,config_fd=4)
                        self.assertEqual(effective.recover_native_running_found_locked(
                            detail["id"],detail["base"],config_fd=4),{"result":"restored"})
                        self.assert_old()
                        self.assertEqual(events,["prepare","files","launch","save-callback","quiesce","restore-files","restore-runtime"])
                        self.assertEqual(config_path.read_bytes(),b"original config fixture")
                elif fault in ("policy","prepare-reply"):
                    self.assertEqual(store.read(),active); self.assert_old()
                    self.assertEqual(events,[] if fault=="policy" else ["prepare"])
                else:
                    self.assertEqual(events,["prepare","files","launch"])
                    self.assertEqual(store.read()["phase"],"found-files-written")
                    self.assertIs(store.read()["running_predecessor"]["found_launch_claimed"],True)
                    self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                    with self.assertRaisesRegex(DestinationRefused,"activation_scope"): run()
                    self.assertEqual(events,["prepare","files","launch"])
                if fault != "save-reply-lost":
                    self.assertFalse(native_lifecycle_gate(None,root=store.root)["safe_to_mutate"])
                if fault.startswith("rollback-"):
                    before = store.read()
                    wal_bytes = (store.root / "operation.json").read_bytes()
                    # WAN readiness of the rejected candidate is irrelevant to rollback.
                    with patch("neutral_schema3_quiescent_preimage._require_candidate_wan_address",
                               side_effect=AssertionError("rollback requires candidate WAN")):
                        def rollback():
                            return effective.recover_native_running_found_locked(detail["id"],detail["base"],config_fd=4)
                        if fault in ("rollback-foreign","rollback-lost","rollback-lied"):
                            with self.assertRaises(DestinationRefused): rollback()
                            self.assertEqual(store.read(),before)
                            self.assertEqual((store.root / "operation.json").read_bytes(),wal_bytes)
                            self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                            self.assertNotIn("restore-files",events)
                            self.assertNotIn("restore-runtime",events)
                        else:
                            self.assertEqual(rollback(),{"result":"restored"})
                            self.assert_old()
                            self.assertEqual(events,["prepare","files","launch","quiesce","restore-files","restore-runtime"])
                            self.assertNotIn("running_predecessor",store.read())
                            self.assertNotIn("found",store.read())
                    self.assertEqual(len(acquisitions),2)
                    self.assertEqual(locks,[])
                    self.assertEqual(config_path.read_bytes(),b"original config fixture")
                with real_lock(p2,self.uid): pass

    def test_running_found_config_checkpoints_retain_both_obligations(self):
        """Real file CAS, WAL and P2; Config/FreeBSD are fixture adapters."""
        from contextlib import ExitStack
        from dataclasses import replace
        from copy import deepcopy
        import runpy
        from shared_apply_operation import _config_observation_witness, _validate_record, native_lifecycle_gate
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken, RunningBoundCutoverReceipt)
        import voice_firewall_transaction as fw
        fixture = runpy.run_path(str(Path(__file__).with_name("test-voice-firewall-transaction.py")))
        real_lock = destination.exclusive_destination_lock
        real_borrow = destination._assert_inherited_destination_fd
        for changed in (True, False):
            with self.subTest(changed=changed), ExitStack() as stack:
                for name, path in self.targets.items(): path.write_text(self.old[name])
                rows = self.plan()
                prior = dict(id="d"*32,page="strategies",base="e"*64,candidate="a"*64,changed_fields=[])
                detail = dict(id="b"*32,page="strategies",base=prior["candidate"],
                    candidate="c"*64 if changed else prior["candidate"],
                    changed_fields=["hostlist.youtubedomains"] if changed else [])
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=detail["changed_fields"],found_intent=dict(
                        config_revision=detail["base"],commit_authorized=False),found_batch=rows)).encode()
                def pin(owner, root):
                    return dict(schema=1,generation=owner["id"],root_sha256=root,
                        seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                store = SharedApplyOperation(self.root / ("config-joined-"+str(changed)),owner=self.uid)
                prepared = store.prepare_found(detail,raw,lambda _: True,runtime_mode="1")
                prepared = store._persist_record({**prepared,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                running = PriorRunningToken(101,"child",102,"monitor","4"*64)
                exe = (1,2,33261,0,0,1,100,4,5,"6"*64)
                proof = LockedRunningPredecessor(detail["id"],prior["id"],"3"*64,detail["base"],
                    "5"*64,running,None,executable_identity=exe)
                quiet = RunningBoundCutoverReceipt(detail["id"],"2"*64,detail["base"],"8"*64,
                    "5"*64,True,None,None,"native-managed-kernel-prior-quiescent")
                staged = replace(quiet,running=replace(running,pid=201,started="replacement"),
                    executable_identity=exe,kernel_state="native-managed-kernel-staged")
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=b'{"service":{"enabled":true,"target_mode":"list"}}'))
                active = store._begin_running_found_files(prepared,raw,config_fd=4,
                    config_digest=detail["base"],observe=lambda:(proof,None))
                base_witness = _config_observation_witness(detail,active["found"]["plan_sha256"],detail["base"])
                saved_witness = _config_observation_witness(detail,active["found"]["plan_sha256"],detail["candidate"])
                p2 = self.root / ("config-p2-"+str(changed))
                cfg = self.root / ("config-image-"+str(changed))
                cfg.write_bytes(detail["base"].encode())
                old = fixture["fixture"](("telegram","91.108.0.0/16"),maximum=19099)
                new = fixture["fixture"](("telegram","91.108.4.0/22"),maximum=19099)
                foreign = {19140:["allow","ip","from","any","to","any"]}
                live = fixture["FakeIPFW"]({**old["rules"],**foreign},old["tables"])
                fw.apply_transaction(live,old,new)
                stack.enter_context(patch("auto_detect_gui_hostlist.AUTO_LOCK",p2))
                stack.enter_context(patch.object(destination,"_assert_inherited_destination_fd",
                    side_effect=lambda fd,path,uid: real_borrow(fd,path,self.uid)))
                stack.enter_context(patch.object(destination,"exclusive_destination_lock",
                    side_effect=AssertionError("recursive P2")))
                stack.enter_context(patch.object(destination,"_read_native_found_wal_context",
                    side_effect=lambda *a,**k:(store,store.read(),raw,rows,self.targets,lambda:True)))
                real_after = destination._attest_found_after_locked
                stack.enter_context(patch.object(destination,"_attest_found_after_locked",
                    side_effect=lambda batch,targets,record,uid: real_after(batch,targets,record,uid=self.uid)))
                stack.enter_context(patch("neutral_shared_apply_source_gate._read",return_value=b'{"capture":{"wan":"wan"}}'))
                stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked",return_value="wan"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._sealed_candidate_wan",return_value="wan"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._require_candidate_wan_address"))
                stack.enter_context(patch("voice_ipfw_adapter.shared_release_manifest",
                    side_effect=lambda path:old if path.parent.name==prior["id"] else new))
                stack.enter_context(patch("voice_ipfw_adapter.FreeBSDIPFWAdapter",return_value=live))
                current_process = [staged]
                def physical(record,*,config_fd,config_digest,stage,queue_fd,found_prelaunch):
                    self.assertTrue(found_prelaunch)
                    self.assertEqual(record,store.read())
                    self.assertEqual(cfg.read_bytes(),config_digest.encode())
                    if stage=="staged": fw.verify_staged_state(live,old,new)
                    elif stage=="saved": fw.plan_postcommit_cleanup(live,old,new)
                    elif stage=="final": fw.verify_prior_state(live,new,new)
                    else: self.fail(stage)
                    return replace(current_process[0],kernel_state="native-managed-kernel-"+stage)
                stack.enter_context(patch("neutral_schema3_previous_physical._observe_running_bound_cutover_locked",side_effect=physical))
                sync_real = os.fsync
                with cfg.open("r+b") as cf:
                    stack.enter_context(patch("shared_apply_operation.os.fsync",side_effect=lambda fd:
                        sync_real(cf.fileno() if fd==4 else fd)))
                    with real_lock(p2,self.uid) as fd:
                        # Keep the actual P2 OFD; reserve a descriptor distinct from FD4/9.
                        import fcntl
                        borrowed = fcntl.fcntl(fd,fcntl.F_DUPFD_CLOEXEC,10)
                        try:
                            _locked_shared_found_apply_journal(rows,self.targets,store=store,
                                detail=detail,plan_bytes=raw,uid=self.uid,attest=lambda *_:True,
                                bound_attest=lambda _:True)
                            written=store.read()
                            with self.assertRaises(DestinationRefused):
                                destination._begin_running_found_config_locked(detail["id"],base_witness,
                                    config_fd=4,destination_fd=borrowed)
                            claimed=store._claim_running_found_launch(written,raw,config_fd=4,
                                config_digest=detail["base"],first=quiet,observe=lambda _:quiet)
                            begin=lambda: destination._begin_running_found_config_locked(detail["id"],base_witness,
                                config_fd=4,destination_fd=borrowed)
                            saving=begin()
                            self.assertEqual(saving["phase"],"found-config-saving")
                            self.assertEqual(saving["found"],claimed["found"])
                            self.assertFalse(native_lifecycle_gate(None,root=store.root)["safe_to_mutate"])
                            with self.assertRaises(DestinationRefused): begin()
                            with self.assertRaises(SharedOperationError):
                                store.advance_found_config("found-config-saved",detail,raw,lambda *_:True,bound_attest=lambda _:True)
                            with self.assertRaises(SharedOperationError):
                                store.record_found_rollback(saving,raw,bound_attest=lambda _:True)
                            bad=deepcopy(saving); bad["running_predecessor"].pop("activated_sha256")
                            with self.assertRaises(SharedOperationError): _validate_record(bad)
                            bad=deepcopy(saving); bad["running_predecessor"].pop("found_launch_claimed")
                            with self.assertRaises(SharedOperationError): _validate_record(bad)
                            self.assertEqual(store.read(),saving)
                            # Simulated sole Config writer, not a production save.
                            before=cfg.stat()
                            if changed: cfg.write_bytes(detail["candidate"].encode())
                            else: self.assertEqual(cfg.stat().st_mtime_ns,before.st_mtime_ns)
                        finally: os.close(borrowed)
                    # New P2 after Config relock. No recursive acquisition.
                    with real_lock(p2,self.uid) as fd:
                        borrowed=fcntl.fcntl(fd,fcntl.F_DUPFD_CLOEXEC,10)
                        try:
                            finish=lambda witness=saved_witness, in_flight=True, confirm_only=False: destination._finish_running_found_config_locked(
                                detail["id"],witness,config_fd=4,destination_fd=borrowed,
                                confirm_in_flight=in_flight,confirm_only=confirm_only)
                            with self.assertRaisesRegex(DestinationRefused,"config_finish_scope"):
                                finish(in_flight=False)
                            self.assertEqual(store.read(),saving)
                            if changed:
                                with self.assertRaises(DestinationRefused): finish(base_witness)
                            current_process[0]=replace(staged,running=replace(staged.running,started="other"))
                            with self.assertRaisesRegex(DestinationRefused,"staged_pin_changed"): finish()
                            current_process[0]=staged
                            self.assertEqual(store.read(),saving)
                            with patch.object(destination,"_attest_found_after_locked",return_value=False):
                                with self.assertRaisesRegex(DestinationRefused,"staged_postimage_changed"):
                                    finish()
                            self.assertEqual(store.read(),saving)
                            # Native Config worker confirms in-flight first;
                            # the original terminal finisher runs separately.
                            with self.assertRaises(DestinationRefused): finish(in_flight=False,confirm_only=True)
                            saved=finish(confirm_only=True)
                            self.assertEqual(store.read(),saved)
                            fw.verify_staged_state(live,old,new)
                            with self.assertRaises(DestinationRefused): finish(confirm_only=True)
                            live.failure="destroy_table"
                            with self.assertRaisesRegex(OSError,"simulated failure"): finish(in_flight=False)
                            self.assertEqual(store.read(),saved)
                            self.assertEqual(saved["phase"],"found-config-saved")
                            self.assertEqual(saved["found"],saving["found"])
                            self.assertEqual(saved["running_predecessor"],saving["running_predecessor"])
                            self.assertFalse(native_lifecycle_gate(None,root=store.root)["safe_to_mutate"])
                            live.failure=None
                            persist = store._persist_record
                            def fail_terminal(record):
                                if record["phase"]=="committed": raise RuntimeError("terminal WAL refused")
                                return persist(record)
                            with patch.object(store,"_persist_record",side_effect=fail_terminal):
                                with self.assertRaisesRegex(RuntimeError,"terminal WAL refused"):
                                    finish(in_flight=False)
                            self.assertEqual(store.read(),saved)
                            self.assertEqual(live.tables,new["tables"])
                            # Cleanup completed before the terminal WAL write
                            # failed. Resume from saved without a second launch.
                            committed=finish(in_flight=False)
                            self.assertEqual(committed["phase"],"committed")
                            self.assertNotIn("found",committed); self.assertNotIn("running_predecessor",committed)
                            self.assertEqual(store.read(),committed)
                            self.assertEqual(live.rules,{**new["rules"],**foreign})
                            self.assertEqual(live.tables,new["tables"])
                            self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                            self.assertEqual(cfg.read_bytes(),detail["candidate"].encode())
                            with self.assertRaises(DestinationRefused): finish()
                        finally: os.close(borrowed)

    def test_lossless_php_uint64_native_identity_preserves_preimage_pin(self):
        # Python native st_dev/st_ino can exceed PHP_INT_MAX on FreeBSD.
        # The root PHP response must preserve exact decimal digits, not
        # float-round and thereby weaken the original P2 preimage check.
        qualified = destination._qualified_shared_found_batch
        oversized = (1 << 63) + 12345
        identity_keys = ("before_device", "before_inode",
                         "before_ctime_ns", "before_mtime_ns")
        for key in identity_keys:
            with self.subTest(field=key):
                rows = self.plan()
                rows["youtube"][key] = oversized
                original = qualified(rows)
                rows["youtube"][key] = str(oversized)
                transported = qualified(json.loads(json.dumps(rows)))
                self.assertEqual(transported, original)
                self.assertEqual(transported["youtube"][2][
                    ("before_device", "before_inode", "before_ctime_ns",
                     "before_mtime_ns", "before_size").index(key)], oversized)
                for malformed in (float(oversized), str(1 << 64),
                                  "0" + str(oversized), "123", -1, True):
                    rows["youtube"][key] = malformed
                    with self.assertRaisesRegex(
                            DestinationRefused, "shared_found_candidate_shape"):
                        qualified(rows)
        # The real file's physical stat must still match the decoded pin:
        # accepted JSON shape is not permission to adopt foreign inode data.
        rows = self.plan()
        rows["youtube"]["before_device"] = str(oversized)
        with self.assertRaisesRegex(
                DestinationRefused, "shared_found_preimage_changed"):
            self.apply(rows)
        self.assert_old()

    def apply(self, plan=None, **kwargs):
        return _locked_shared_found_replace(
            self.plan() if plan is None else plan, self.targets,
            uid=self.uid, **kwargs)

    def assert_old(self):
        self.assertEqual(
            {name: path.read_text() for name, path in self.targets.items()},
            self.old)


    def journaled(self, *, rows=None, witness=None, runtime_mode=None, **kwargs):
        rows = self.plan() if rows is None else rows
        d = {"id": "b" * 32, "page": "strategies",
             "base": "a" * 64, "candidate": "c" * 64,
             "changed_fields": []}
        body = json.dumps({
            "page": "strategies", "result": "prepared",
            "dependencies": d["base"], "changed_fields": [],
            "found_intent": {"config_revision": d["base"],
                             "commit_authorized": False},
            "found_batch": rows,
        }, separators=(",", ":")).encode()
        journal = SharedApplyOperation(self.root / "shared-apply",
                                       owner=self.uid)
        journal.prepare_found(d, body, lambda _: True, runtime_mode=runtime_mode)
        callback = (lambda phase, raw: raw == body) if witness is None else witness
        return journal, d, body, lambda: _locked_shared_found_apply_journal(
            rows, self.targets, store=journal, detail=d,
            plan_bytes=body, uid=self.uid, attest=callback, **kwargs)


    def test_each_changed_file_is_durable_ready_before_rename(self):
        journal, _, _, apply = self.journaled()
        import auto_detect_destination_commit as destination
        from unittest.mock import patch
        rename = destination.os.replace
        seen = []

        def guarded_rename(source, target):
            if Path(target) in self.targets.values():
                name = next(n for n, p in self.targets.items() if p == Path(target))
                staged = journal.read()["found"]["stages"].get(name)
                self.assertIsNotNone(staged)
                self.assertEqual(staged["state"], "ready")
                tmp_stat = Path(source).lstat()
                self.assertEqual((staged["pin"]["device"], staged["pin"]["inode"]),
                                 (tmp_stat.st_dev, tmp_stat.st_ino))
                seen.append(name)
            return rename(source, target)

        with patch.object(destination.os, "replace", side_effect=guarded_rename):
            receipt = apply()
        self.assertEqual(receipt["journal_phase"], "found-files-written")
        self.assertEqual(seen, ["youtube", "user", "auto"])
        staged = journal.read()["found"]["stages"]
        self.assertEqual(set(staged), set(seen))
        self.assertTrue(all(row["state"] == "installed" for row in staged.values()))

    def test_stage_ready_durable_failure_protects_first_destination(self):
        journal, _, _, apply = self.journaled()
        original_advance = journal.advance_found_stage
        seen = []

        def fail_after_file_stage(detail, raw, name, phase, pin, attest):
            seen.append((name, phase))
            if phase == "ready":
                raise OSError("simulated stage WAL fsync")
            return original_advance(detail, raw, name, phase, pin, attest)

        journal.advance_found_stage = fail_after_file_stage
        with self.assertRaisesRegex(OSError, "simulated stage WAL fsync"):
            apply()
        self.assertEqual(seen, [("youtube", "ready")])
        self.assert_old()
        self.assertEqual(journal.read()["phase"], "found-files-writing")

    def test_stage_identity_drift_after_ready_leaves_original_destination(self):
        journal, _, _, apply = self.journaled()
        original_advance = journal.advance_found_stage
        target = self.targets["youtube"]
        original_identity = destination._file_identity(target.lstat())
        replacement = self.root / "replacement.tmp"
        replacement.write_text(self.new["youtube"])
        replacement.chmod(0o600)
        observed = {}

        def advance_then_drift(detail, raw, name, phase, pin, attest):
            original_advance(detail, raw, name, phase, pin, attest)
            if name == "youtube" and phase == "ready":
                temp = target.with_name(pin["temp"])
                replacement.replace(temp)
                observed["path"] = temp
                observed["identity"] = destination._file_identity(temp.lstat())

        journal.advance_found_stage = advance_then_drift
        with self.assertRaises(DestinationRefused):
            apply()
        self.assert_old()
        self.assertEqual(destination._file_identity(target.lstat()), original_identity)
        self.assertEqual(destination._file_identity(observed["path"].lstat()),
                         observed["identity"])
        current = journal.read()
        self.assertEqual(current["phase"], "found-files-writing")
        stage = current["found"]["stages"]["youtube"]
        self.assertEqual(stage["state"], "ready")
        self.assertNotEqual(stage["pin"]["inode"], observed["identity"][1])

    def test_stage_installed_fsync_failure_keeps_ambiguous_wal(self):
        journal, _, _, apply = self.journaled()
        original_advance = journal.advance_found_stage

        def fail_post_rename(detail, raw, name, phase, pin, attest):
            if name == "youtube" and phase == "installed":
                raise OSError("simulated postrename WAL fsync")
            return original_advance(detail, raw, name, phase, pin, attest)

        journal.advance_found_stage = fail_post_rename
        with self.assertRaisesRegex(OSError, "simulated postrename WAL fsync"):
            apply()
        # Physical rename has happened, but WRITTEN is never asserted.
        self.assertEqual(journal.read()["phase"], "found-files-writing")
        self.assertEqual(journal.read()["found"]["stages"]["youtube"]["state"], "ready")
        self.assertEqual(self.targets["youtube"].read_text(), self.new["youtube"])

    def test_journal_original_wal_before_first_three_file_write(self):
        journal, detail, raw, apply = self.journaled()
        receipt = apply()
        self.assertEqual(receipt["journal_phase"], "found-files-written")
        self.assertFalse(receipt["config_committed"])
        self.assertFalse(receipt["commit_authorized"])
        self.assertEqual(journal.read()["phase"], "found-files-written")
        pins = journal.read()["found"]["post"]
        # The original FD9 journal canonicalizes JSON dict keys alphabetically.
        self.assertEqual(set(pins), set(SHARED_FOUND_NAMES))
        for name, path in self.targets.items():
            st = path.lstat()
            self.assertEqual((pins[name]["device"], pins[name]["inode"],
                              pins[name]["ctime_ns"], pins[name]["mtime_ns"]),
                             (st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns))
        self.assertEqual({name: path.read_text()
                          for name, path in self.targets.items()}, self.new)
        with self.assertRaises(SharedOperationError):
            journal.advance("committed", detail)
        with self.assertRaises(SharedOperationError):
            journal.advance("restored", detail)
        with self.assertRaises(DestinationRefused):
            apply()

    def test_original_journal_refuses_same_bytes_different_inode_after_write(self):
        # After writer-captured pins but before its durable WRITTEN record,
        # replacing a name with identical bytes is NOT valid provenance.
        journal, _, _, apply = self.journaled()
        native_target = self.targets["youtube"]
        original_target = __import__("auto_detect_destination_commit")
        original_qualified = original_target._qualified_shared_found_batch
        call = [0]
        def after_cas(rows):
            call[0] += 1
            if call[0] > 2:
                temp = native_target.with_name("foreign-same-bytes.tmp")
                temp.write_bytes(native_target.read_bytes())
                temp.chmod(0o600)
                os.replace(temp, native_target)
            return original_qualified(rows)
        from unittest.mock import patch
        with patch.object(original_target, "_qualified_shared_found_batch",
                          side_effect=after_cas):
            with self.assertRaisesRegex(
                    DestinationRefused, "shared_found_writer_postimage_changed"):
                apply()
        self.assertEqual(journal.read()["phase"], "found-files-writing")
        self.assertFalse(journal.advisory()["safe_to_mutate"])

    def test_journal_fsync_failure_before_first_write_preserves_files(self):
        journal, _, _, apply = self.journaled()
        journal._persist_record = lambda _: (_ for _ in ()).throw(
            OSError("simulated original journal fsync refusal"))
        with self.assertRaises(OSError):
            apply()
        self.assert_old()

    def recover(self, journal, body, attest=lambda: True):
        return destination._recover_found_preimages_locked(
            json.loads(body)["found_batch"], self.targets, store=journal,
            record=journal.read(), plan_bytes=body, uid=self.uid, attest=attest)

    def restore_files_only(self, journal, body, attest=lambda: True):
        return destination._restore_found_preimages_locked(
            json.loads(body)["found_batch"], self.targets, store=journal,
            record=journal.read(), plan_bytes=body, uid=self.uid, attest=attest)

    def test_file_rollback_checkpoint_stays_nonterminal_until_existing_finish(self):
        journal, _, body, apply = self.journaled(runtime_mode="1")
        apply()
        pending = self.restore_files_only(journal, body)
        self.assert_old()
        self.assertEqual(pending, journal.read())
        self.assertEqual(pending["phase"], "found-restoring")
        self.assertEqual(set(pending["found"]["restoring"]), set(SHARED_FOUND_NAMES))
        self.assertFalse(journal.advisory()["safe_to_mutate"])
        # A second recovery observation must not replace any restored file.
        image = {name: destination._target_identity(path.stat())
                 for name, path in self.targets.items()}
        self.assertEqual(self.restore_files_only(journal, body), pending)
        self.assertEqual({name: destination._target_identity(path.stat())
                          for name, path in self.targets.items()}, image)
        self.assertEqual(self.recover(journal, body)["phase"], "restored")
        self.assertNotIn("found", journal.read())
        self.assertEqual({name: destination._target_identity(path.stat())
                          for name, path in self.targets.items()}, image)

    def test_file_rollback_checkpoint_refuses_foreign_replacement_before_finish(self):
        journal, _, body, apply = self.journaled()
        apply()
        pending = self.restore_files_only(journal, body)
        # A same-byte but foreign inode after rollback is not a completion.
        foreign = self.root / "foreign-restored"
        foreign.write_text(self.old["user"])
        foreign.chmod(0o600)
        foreign.replace(self.targets["user"])
        image = {name: destination._target_identity(path.stat())
                 for name, path in self.targets.items()}
        with self.assertRaisesRegex(DestinationRefused, "foreign_found_source_image"):
            self.recover(journal, body)
        self.assertEqual(journal.read(), pending)
        self.assertFalse(journal.advisory()["safe_to_mutate"])
        self.assertEqual({name: destination._target_identity(path.stat())
                          for name, path in self.targets.items()}, image)

    def test_running_found_original_wal_retains_both_obligations(self):
        from contextlib import ExitStack
        from copy import deepcopy
        from shared_apply_operation import _validate_record, native_lifecycle_gate
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken)

        actual_destination_lock = destination.exclusive_destination_lock
        for changed in (True, False):
            with self.subTest(changed_config=changed), ExitStack() as stack:
                # Real file writes and original atomic WAL, disposable only.
                # Native lock, root and physical observations are mocked;
                # this is not admission of a native RUNNING transaction.
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                rows = self.plan()
                prior = dict(id="d"*32, page="strategies", base="e"*64,
                             candidate="a"*64, changed_fields=[])
                d = dict(id="b"*32, page="strategies", base=prior["candidate"],
                         candidate="c"*64 if changed else prior["candidate"],
                         changed_fields=["hostlist.youtubedomains"] if changed else [])
                body = json.dumps(dict(page="strategies", result="prepared",
                    dependencies=d["base"], changed_fields=d["changed_fields"],
                    found_intent=dict(config_revision=d["base"], commit_authorized=False),
                    found_batch=rows)).encode()
                def pin(owner, root):
                    return dict(schema=1, generation=owner["id"], root_sha256=root,
                        seal_sha256="1"*64, candidate_sha256=owner["candidate"])
                store = SharedApplyOperation(self.root / ("mixed-" + str(changed)), owner=self.uid)
                prepared = store.prepare_found(d, body, lambda _: True, runtime_mode="1")
                prepared = store._persist_record({**prepared, "previous": prior,
                    "manifest": pin(d,"2"*64), "previous_manifest": pin(prior,"3"*64)})
                running = PriorRunningToken(101,"child",102,"monitor","4"*64)
                proof = LockedRunningPredecessor(d["id"],prior["id"],"3"*64,
                    d["base"],"5"*64,running,None,
                    executable_identity=(1,2,33261,0,0,1,100,4,5,"6"*64))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=b'{"service":{"enabled":true,"target_mode":"list"}}'))
                original = (store.root / "operation.json").read_bytes()
                from dataclasses import replace
                with self.assertRaises(SharedOperationError):
                    calls = iter(((proof,None),(replace(proof,release_sha256="7"*64),None)))
                    store._begin_running_found_files(prepared,body,config_fd=4,
                        config_digest=d["base"],observe=lambda: next(calls))
                self.assertEqual((store.root / "operation.json").read_bytes(),original)
                # Exercise the actual joined preparation continuation
                # with native observations substituted, real files/WAL.
                import neutral_shared_apply_source_gate as gate
                from neutral_effective_diff import EffectiveSnapshot, EffectiveDecision
                from contextlib import ExitStack as LocalStack
                source = gate.SourceGateReceipt("list","1"*64,(),
                    effective=EffectiveSnapshot("2"*64,"3"*64,(),(),0),
                    requested_enabled=True)
                witness = gate.FoundPreparedSourceReceipt(source,prepared["found"]["plan_sha256"],
                    d["base"],d["candidate"])
                semantic = gate.FoundSemanticReceipt(d["id"],prior["id"],"2"*64,"3"*64,
                    witness.plan_sha256,"ready",True,EffectiveDecision("RESTART_REQUIRED",(),()),False)
                def continue_semantic(w, fd, *, config_digest, continue_locked):
                    self.assertEqual((w,fd,config_digest),(witness,4,d["base"]))
                    return continue_locked(semantic,store,prepared,body,rows,self.targets,lambda:True)
                def check_preimages(verified, targets, **kwargs):
                    for name, row in verified.items():
                        now, st = destination._target(targets[name],self.uid)
                        self.assertEqual((now,(st.st_dev,st.st_ino,st.st_ctime_ns,
                            st.st_mtime_ns,st.st_size)),(row[0],row[2]))
                with LocalStack() as joined:
                    joined.enter_context(patch.object(gate,"_with_native_found_prepared_semantic",
                        side_effect=continue_semantic))
                    joined.enter_context(patch("auto_detect_effective_known._verify_planned_preimages_locked",
                        side_effect=check_preimages))
                    native = joined.enter_context(patch(
                        "neutral_schema3_previous_physical._attest_running_found_prepared_locked",
                        return_value=(proof,None)))
                    joined.enter_context(patch.object(destination,"exclusive_destination_lock",
                        side_effect=AssertionError("recursive P2")))
                    native.side_effect = RuntimeError("foreign executable")
                    with self.assertRaisesRegex(RuntimeError,"foreign executable"):
                        gate._begin_native_running_found_prepared_fd9(witness,4,config_digest=d["base"])
                    self.assertEqual(store.read(),prepared)
                    self.assert_old()
                    # Compare the outer proof with every observation by the
                    # original writer, before any durable transition. A/B/B
                    # used to pin B and refuse only at the final readback.
                    drift = (
                        ("release", (replace(proof, release_sha256="7"*64), None)),
                        ("birth", (replace(proof, running=replace(running, started="changed")), None)),
                        ("idle", (proof, "8"*64)),
                    )
                    for label, different in drift:
                        for when in (1, 2):
                            with self.subTest(drift=label, observation=when):
                                # Isolate each negative case so a RED write
                                # cannot contaminate the subsequent cases.
                                original_store = store
                                try:
                                    store = SharedApplyOperation(self.root / (
                                        f"drift-{changed}-{label}-{when}"), owner=self.uid)
                                    store._persist_record(prepared)
                                    self.assertEqual((store.root / "operation.json").read_bytes(),original)
                                    native.side_effect = [(proof,None)]*when + [different]*4
                                    with self.assertRaises((SharedOperationError, gate.OriginalSourceGateRefused)):
                                        gate._begin_native_running_found_prepared_fd9(witness,4,config_digest=d["base"])
                                    self.assertEqual((store.root / "operation.json").read_bytes(),original)
                                    self.assertEqual(store.read(),prepared)
                                    self.assert_old()
                                finally:
                                    store = original_store
                    native.side_effect = None
                    active, actual = gate._begin_native_running_found_prepared_fd9(
                        witness,4,config_digest=d["base"])
                    self.assertEqual(actual,proof)
                    self.assertGreaterEqual(native.call_count,4)
                self.assertEqual(active["phase"],"activating")
                self.assertEqual(active["found"],prepared["found"])
                self.assertEqual(store.read(),active)
                marker = active["running_predecessor"]
                for key, value in (("runtime_mode","0"),("plan_sha256","x"*64)):
                    malformed = deepcopy(active)
                    malformed["found"][key] = value
                    with self.assertRaises(SharedOperationError):
                        _validate_record(malformed)
                for phase in ("activated","config-saved","committed","restored"):
                    with self.assertRaises(SharedOperationError):
                        _validate_record({**active,"phase":phase})
                for action in (None,"common-apply","common-recover-activating",
                               "strategy-lab-launch"):
                    self.assertFalse(native_lifecycle_gate(action,root=store.root)["safe_to_mutate"])
                def bound(record):
                    return store.read() == record and record["running_predecessor"] == marker
                with self.assertRaises(DestinationRefused):
                    _locked_shared_found_apply_journal(rows,self.targets,store=store,
                        detail=d,plan_bytes=body,uid=self.uid,attest=lambda *_: True)
                self.assertEqual(store.read(),active)
                # Interrupted after the durable RUNNING pin, but before
                # the first file intent. No staged inode may be invented.
                prefix = SharedApplyOperation(self.root / ("prefix-" + str(changed)), owner=self.uid)
                prefix._persist_record(active)
                prefix_bytes = (prefix.root / "operation.json").read_bytes()
                before_files = {name: destination._file_identity(path.stat())
                                for name, path in self.targets.items()}
                def prefix_bound(current):
                    return prefix.read() == current and current["running_predecessor"] == marker
                def rollback_prefix(current, targets=None, witness=prefix_bound):
                    return destination._restore_found_preimages_locked(rows,
                        self.targets if targets is None else targets, store=prefix,
                        record=current, plan_bytes=body, uid=self.uid,
                        attest=lambda: True, bound_attest=witness)
                for invalid_witness in (None, lambda _: False):
                    with self.assertRaises((DestinationRefused, SharedOperationError)):
                        rollback_prefix(active, witness=invalid_witness)
                    self.assertEqual((prefix.root / "operation.json").read_bytes(),prefix_bytes)
                foreign = self.root / ("foreign-" + str(changed))
                foreign.write_text(self.old["youtube"])
                foreign.chmod(0o600)
                with self.subTest(prefix_foreign=True):
                    with self.assertRaisesRegex(DestinationRefused,"foreign_found_source_image"):
                        rollback_prefix(active, targets={**self.targets,"youtube":foreign})
                self.assertEqual((prefix.root / "operation.json").read_bytes(),prefix_bytes)
                checkpoint = rollback_prefix(active)
                self.assertEqual(checkpoint["phase"],"found-restoring")
                self.assertEqual(checkpoint["found"]["stages"],{})
                self.assertEqual(checkpoint["found"]["restoring"],{})
                self.assertEqual(checkpoint["running_predecessor"],marker)
                self.assertEqual(rollback_prefix(checkpoint),checkpoint)
                self.assertEqual({name: destination._file_identity(path.stat())
                                  for name, path in self.targets.items()},before_files)
                self.assert_old()
                with self.assertRaisesRegex(SharedOperationError,"runtime restoration"):
                    prefix.record_found_rollback(checkpoint,body,complete=True,bound_attest=prefix_bound)
                self.assertEqual(prefix.read(),checkpoint)
                self.assertFalse(prefix.advisory()["safe_to_mutate"])
                # The actual private coordinator must retain one P2 lock
                # through both runtime and unchanged-file observations.
                from contextlib import contextmanager
                intact_store = SharedApplyOperation(self.root / ("intact-" + str(changed)), owner=self.uid)
                intact_store._persist_record(active)
                intact_bytes = (intact_store.root / "operation.json").read_bytes()
                held = []
                @contextmanager
                def intact_lock(*args):
                    self.assertFalse(held)
                    held.append(True)
                    try:
                        yield
                    finally:
                        held.pop()
                def observe_intact(current, **kwargs):
                    self.assertEqual(held,[True])
                    self.assertEqual(current,intact_store.read())
                    return proof
                def context(*args, **kwargs):
                    self.assertTrue(kwargs["running"])
                    return intact_store,intact_store.read(),body,rows,self.targets,lambda:True
                from auto_detect_effective_known import _verify_planned_preimages_locked as actual_preimages
                actual_restore = destination._restore_found_preimages_locked
                def local_preimages(verified, targets, *, owned_root, owner_uid):
                    self.assertEqual((held,owner_uid),([True],0))
                    return actual_preimages(verified,targets,owned_root=self.root,owner_uid=self.uid)
                def local_restore(*args, **kwargs):
                    self.assertEqual((held,kwargs["uid"]),([True],0))
                    return actual_restore(*args,**{**kwargs,"uid":self.uid})
                with ExitStack() as joined:
                    joined.enter_context(patch("auto_detect_effective_known._verify_planned_preimages_locked",side_effect=local_preimages))
                    joined.enter_context(patch.object(destination,"_restore_found_preimages_locked",side_effect=local_restore))
                    joined.enter_context(patch.object(destination,"_read_native_found_wal_context",side_effect=context))
                    joined.enter_context(patch.object(destination,"exclusive_destination_lock",side_effect=intact_lock))
                    joined.enter_context(patch("auto_detect_effective_known.read_owned",
                        side_effect=lambda *a,**k: {name:self.targets[name].read_text() for name in ("youtube","user")}))
                    observed_intact = joined.enter_context(patch(
                        "neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                        side_effect=observe_intact))
                    def restore_intact():
                        return destination._restore_running_found_intact_locked(d["id"],
                            config_fd=4,config_digest=d["base"])
                    observed_intact.side_effect = [proof,replace(proof,release_sha256="7"*64)]
                    with self.assertRaises((DestinationRefused,SharedOperationError)):
                        restore_intact()
                    self.assertEqual((intact_store.root / "operation.json").read_bytes(),intact_bytes)
                    observed_intact.side_effect = RuntimeError("foreign process")
                    with self.assertRaisesRegex(RuntimeError,"foreign process"):
                        restore_intact()
                    self.assertEqual((intact_store.root / "operation.json").read_bytes(),intact_bytes)
                    observed_intact.side_effect = observe_intact
                    with patch.object(destination,"_read_native_found_wal_context",return_value=(
                            intact_store,active,body,rows,{**self.targets,"youtube":foreign},lambda:True)):
                        with self.assertRaises((DestinationRefused,RuntimeError,ValueError)):
                            restore_intact()
                    self.assertEqual((intact_store.root / "operation.json").read_bytes(),intact_bytes)
                    result = restore_intact()
                    self.assertEqual(result["phase"],"found-restoring")
                    self.assertEqual(result["running_predecessor"],marker)
                    self.assertEqual(restore_intact(),result)
                    self.assertFalse(intact_store.advisory()["safe_to_mutate"])
                    self.assertEqual(held,[])
                    self.assertEqual({name: destination._file_identity(path.stat())
                                      for name, path in self.targets.items()},before_files)
                # Join the actual private prelaunch coordinator to the
                # real disposable WAL/CAS. Only native root paths and
                # physical observations are substituted, never the WAL.
                from contextlib import contextmanager
                from neutral_schema3_previous_physical import RunningBoundCutoverReceipt
                locks = []
                @contextmanager
                def lock(*args):
                    self.assertFalse(locks)
                    locks.append(True)
                    try:
                        yield
                    finally:
                        locks.pop()
                physical_receipt = RunningBoundCutoverReceipt(d["id"],"2"*64,
                    d["base"],"8"*64,"5"*64,True,None,None,
                    "native-managed-kernel-prior-quiescent")
                def physical(current, **kwargs):
                    self.assertEqual(locks,[True])
                    self.assertEqual(current,store.read())
                    return physical_receipt
                def preimages(verified, targets, **kwargs):
                    self.assertEqual(locks,[True])
                    for name, row in verified.items():
                        now, st = destination._target(targets[name],self.uid)
                        # Same five-field before-image as the canonical
                        # original P2 batch, not the extended security pin.
                        identity = (st.st_dev, st.st_ino, st.st_ctime_ns,
                                    st.st_mtime_ns, st.st_size)
                        if (now != row[0] or identity != row[2]):
                            raise DestinationRefused("test_preimage_drift")
                def write(s, record, raw, batch, targets, attest, *, before_save, bound_attest):
                    self.assertIsNone(before_save)
                    self.assertEqual(locks,[True])
                    return _locked_shared_found_apply_journal(batch,targets,store=s,
                        detail=record["detail"],plan_bytes=raw,uid=self.uid,
                        attest=lambda *_: attest(),bound_attest=bound_attest)
                after = destination._attest_found_after_locked
                stack.enter_context(patch.object(destination,"_read_native_found_wal_context",
                    return_value=(store,active,body,rows,self.targets,lambda:True)))
                stack.enter_context(patch.object(destination,"exclusive_destination_lock",side_effect=lock))
                observed = stack.enter_context(patch(
                    "neutral_schema3_previous_physical._attest_running_found_prelaunch_locked",
                    side_effect=physical))
                stack.enter_context(patch("auto_detect_effective_known._verify_planned_preimages_locked",
                    side_effect=preimages))
                writer = stack.enter_context(patch.object(destination,"_write_shared_found_files_locked",
                    side_effect=write))
                stack.enter_context(patch.object(destination,"_attest_found_after_locked",
                    side_effect=lambda batch,targets,record,uid: after(batch,targets,record,uid=self.uid)))
                stack.enter_context(patch("auto_detect_owned_sources.read_owned",
                    side_effect=lambda *a,**k: {name:self.targets[name].read_text()
                                               for name in ("youtube","user")}))
                observed.side_effect = RuntimeError("foreign kernel")
                with self.assertRaisesRegex(RuntimeError,"foreign kernel"):
                    destination._write_running_found_prelaunch_locked(d["id"],
                        config_fd=4,config_digest=d["base"])
                self.assertEqual(store.read(),active)
                self.assert_old()
                writer.assert_not_called()
                self.assertEqual(locks,[])
                observed.side_effect = physical
                # One real P2 OFD across the three-file write and the D16
                # read-only handoff. Only native physical/root paths are
                # substituted. A second acquisition must never be attempted.
                import fcntl
                from shared_apply_operation import _config_observation_witness
                launch_lock = self.root / ("launch-p2-" + str(changed))
                real_borrow = destination._assert_inherited_destination_fd
                def borrow(fd, path, uid):
                    self.assertEqual((locks,path,uid),([True],launch_lock,0))
                    return real_borrow(fd,path,self.uid)
                with actual_destination_lock(launch_lock,self.uid) as fd, ExitStack() as launch:
                    borrowed = fcntl.fcntl(fd,fcntl.F_DUPFD_CLOEXEC,10)
                    launch.callback(os.close,borrowed)
                    locks.append(True)
                    launch.callback(locks.pop)
                    launch.enter_context(patch("auto_detect_gui_hostlist.AUTO_LOCK",launch_lock))
                    launch.enter_context(patch.object(destination,"_assert_inherited_destination_fd",side_effect=borrow))
                    launch.enter_context(patch.object(destination,"exclusive_destination_lock",
                        side_effect=AssertionError("recursive P2")))
                    launch.enter_context(patch("neutral_shared_apply_source_gate._read",
                        return_value=b'{"capture":{"wan":"wan"}}'))
                    wan = launch.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked",
                        return_value="wan"))
                    launch_wan = launch.enter_context(patch(
                        "neutral_schema3_quiescent_preimage._sealed_candidate_wan",return_value="wan"))
                    launch_ip = launch.enter_context(patch(
                        "neutral_schema3_quiescent_preimage._require_candidate_wan_address"))
                    config_witness = _config_observation_witness(d,active["found"]["plan_sha256"],d["base"])
                    def launch_context(*args, **kwargs):
                        self.assertTrue(kwargs["running"])
                        return store,store.read(),body,rows,self.targets,lambda:True
                    def guard(witness=config_witness, gui_fd=borrowed):
                        return destination._guard_running_found_prelaunch_locked(d["id"],witness,
                            config_fd=4,destination_fd=gui_fd)
                    with patch.object(destination,"_read_native_found_wal_context",side_effect=launch_context):
                        with self.assertRaisesRegex(DestinationRefused,"launch_base_scope"):
                            guard()
                        receipt = destination._write_running_found_prelaunch_locked(d["id"],
                            config_fd=4,config_digest=d["base"],destination_fd=borrowed)
                        written = store.read()
                        wal_bytes = (store.root / "operation.json").read_bytes()
                        pins = {name: destination._file_identity(path.stat()) for name,path in self.targets.items()}
                        self.assertEqual(guard(),(written,physical_receipt))
                        with self.assertRaisesRegex(DestinationRefused,"launch_base_scope"):
                            guard("0"*64)
                        with self.assertRaisesRegex(DestinationRefused,"launch_gui_fd_scope"):
                            guard(gui_fd=4)
                        foreign_open = os.open(launch_lock,os.O_RDONLY)
                        try:
                            foreign_fd = fcntl.fcntl(foreign_open,fcntl.F_DUPFD_CLOEXEC,10)
                            try:
                                with self.assertRaisesRegex(DestinationRefused,"foreign_gui_open_description"):
                                    guard(gui_fd=foreign_fd)
                            finally:
                                os.close(foreign_fd)
                        finally:
                            os.close(foreign_open)
                        # A different inode containing old bytes cannot be
                        # confused with the attributed committed postimage.
                        with patch.object(destination,"_read_native_found_wal_context",
                                return_value=(store,written,body,rows,
                                    {**self.targets,"youtube":foreign},lambda:True)):
                            with self.assertRaises(DestinationRefused):
                                guard()
                        with patch.object(destination,"_attest_found_after_locked",return_value=False):
                            with self.assertRaisesRegex(DestinationRefused,"launch_postimage_changed"):
                                guard()
                        wan.return_value = "other"
                        with self.assertRaisesRegex(DestinationRefused,"launch_physical_refused"):
                            guard()
                        wan.return_value = "wan"
                        observed.side_effect = [physical_receipt,replace(physical_receipt,release_sha256="7"*64)]
                        with self.assertRaises(SharedOperationError):
                            guard()
                        observed.side_effect = physical
                        self.assertEqual(guard(),(written,physical_receipt))
                        def claim():
                            return destination._claim_running_found_launch_locked(d["id"],config_witness,
                                config_fd=4,destination_fd=borrowed)
                        # A staged receipt without a durable D16 claim cannot
                        # become a later Config-save authorization.
                        with self.assertRaisesRegex(DestinationRefused,"staged_base_scope"):
                            destination._attest_running_found_staged_locked(d["id"],config_witness,
                                config_fd=4,destination_fd=borrowed)
                        launch_wan.return_value = "other"
                        with self.assertRaisesRegex(DestinationRefused,"launch_physical_refused"):
                            claim()
                        launch_wan.return_value = "wan"
                        launch_ip.side_effect = RuntimeError("candidate WAN lost IP")
                        with self.assertRaisesRegex(RuntimeError,"lost IP"):
                            claim()
                        launch_ip.side_effect = None
                        self.assertEqual((store.root / "operation.json").read_bytes(),wal_bytes)
                        expected = {**written,"running_predecessor":{
                            **marker,"found_launch_claimed":True}}
                        for bad in (False,1,"true"):
                            invalid = deepcopy(expected)
                            invalid["running_predecessor"]["found_launch_claimed"] = bad
                            with self.assertRaises(SharedOperationError):
                                _validate_record(invalid)
                        invalid = deepcopy(active)
                        invalid["running_predecessor"]["found_launch_claimed"] = True
                        with self.assertRaises(SharedOperationError):
                            _validate_record(invalid)
                        if changed:
                            self.assertEqual(claim(),(expected,physical_receipt))
                        else:
                            # Simulate lost receipt after the actual durable
                            # claim. An ordinary retry is still refused.
                            persist = store._persist_found_checkpoint
                            def lost_reply(*args):
                                persist(*args)
                                raise OSError("lost launch claim receipt")
                            with patch.object(store,"_persist_found_checkpoint",side_effect=lost_reply):
                                with self.assertRaisesRegex(OSError,"lost launch claim receipt"):
                                    claim()
                        self.assertEqual(store.read(),expected)
                        written = expected
                        marker = expected["running_predecessor"]
                        wal_bytes = (store.root / "operation.json").read_bytes()
                        for retry in (claim,guard):
                            with self.assertRaisesRegex(DestinationRefused,"launch_base_scope"):
                                retry()
                        self.assertFalse(native_lifecycle_gate(None,root=store.root)["safe_to_mutate"])
                        # D20 readback must join the exact staged native
                        # owner to the same Found postimages and original P2.
                        staged = replace(physical_receipt, running=proof.running,
                            executable_identity=proof.executable_identity,
                            kernel_state="native-managed-kernel-staged")
                        def observe_staged(current, **kwargs):
                            self.assertEqual((locks,current),([True],store.read()))
                            self.assertEqual(kwargs,dict(config_fd=4,config_digest=d["base"],
                                stage="staged",queue_fd=None,found_prelaunch=True))
                            return staged
                        with ExitStack() as stage_checks:
                            staged_observer = stage_checks.enter_context(patch(
                                "neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                                side_effect=observe_staged))
                            resolved = stage_checks.enter_context(patch(
                                "neutral_schema3_quiescent_preimage._sealed_candidate_wan",return_value="wan"))
                            address = stage_checks.enter_context(patch(
                                "neutral_schema3_quiescent_preimage._require_candidate_wan_address"))
                            def staged_guard(witness=config_witness, gui_fd=borrowed):
                                return destination._attest_running_found_staged_locked(d["id"],witness,
                                    config_fd=4,destination_fd=gui_fd)
                            self.assertEqual(staged_guard(),(written,staged))
                            with self.assertRaisesRegex(DestinationRefused,"staged_base_scope"):
                                staged_guard("0"*64)
                            with self.assertRaisesRegex(DestinationRefused,"staged_gui_fd_scope"):
                                staged_guard(gui_fd=4)
                            with patch.object(destination,"_attest_found_after_locked",return_value=False):
                                with self.assertRaisesRegex(DestinationRefused,"staged_postimage_changed"):
                                    staged_guard()
                            for bad in (physical_receipt,replace(staged,running=None),
                                        replace(staged,executable_identity=None),
                                        replace(staged,backup_sha256="7"*64)):
                                staged_observer.side_effect = None
                                staged_observer.return_value = bad
                                with self.assertRaisesRegex(DestinationRefused,"staged_physical_refused"):
                                    staged_guard()
                            staged_observer.side_effect = observe_staged
                            for wan_reader in (wan,resolved):
                                wan_reader.return_value = "other"
                                with self.assertRaisesRegex(DestinationRefused,"staged_physical_refused"):
                                    staged_guard()
                                wan_reader.return_value = "wan"
                            address.side_effect = RuntimeError("candidate WAN lost IP")
                            with self.assertRaisesRegex(RuntimeError,"lost IP"):
                                staged_guard()
                            address.side_effect = None
                            staged_observer.side_effect = [staged,replace(staged,release_sha256="7"*64)]
                            with self.assertRaises(SharedOperationError):
                                staged_guard()
                            staged_observer.side_effect = observe_staged
                            self.assertEqual(staged_guard(),(written,staged))
                        self.assertEqual((store.root / "operation.json").read_bytes(),wal_bytes)
                        self.assertEqual({name: destination._file_identity(path.stat())
                                          for name,path in self.targets.items()},pins)
                        with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                            with actual_destination_lock(launch_lock,self.uid):
                                self.fail("parent P2 released")
                self.assertEqual(locks,[])
                self.assertEqual(writer.call_count,1)
                self.assertGreater(observed.call_count,3)
                self.assertEqual(receipt["journal_phase"],"found-files-written")
                written = store.read()
                self.assertEqual(written["running_predecessor"],marker)
                self.assertEqual(set(written["found"]["post"]),set(SHARED_FOUND_NAMES))
                with self.assertRaises(SharedOperationError):
                    store.advance_found_config("found-config-saving",d,body,
                        lambda *_: True,bound_attest=bound)
                with self.assertRaisesRegex(DestinationRefused,"runtime_recovery_required"):
                    destination._recover_found_preimages_locked(rows,self.targets,store=store,
                        record=written,plan_bytes=body,uid=self.uid,attest=lambda: True,bound_attest=bound)
                self.assertEqual(store.read(),written)
                self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                # Actual quiescent coordinator: the file writer has staged
                # all three sources; no old/new engine may be live. Only
                # physical edges and native owner UID are fixture substitutes.
                def quiescent_context(*args, **kwargs):
                    self.assertTrue(kwargs["running"])
                    return store,store.read(),body,rows,self.targets,lambda:True
                actual_restore = destination._restore_found_preimages_locked
                def local_restore_quiescent(*args, **kwargs):
                    self.assertEqual((locks,kwargs["uid"]),([True],0))
                    return actual_restore(*args,**{**kwargs,"uid":self.uid})
                def quiescent_physical(current, **kwargs):
                    self.assertEqual((locks,kwargs["stage"],kwargs["found_prelaunch"]),
                        ([True],"rollback-quiescent",True))
                    return physical(current,**kwargs)
                with ExitStack() as quiescent:
                    quiescent.enter_context(patch.object(destination,"_read_native_found_wal_context",
                        side_effect=quiescent_context))
                    quiescent.enter_context(patch.object(destination,"_restore_found_preimages_locked",
                        side_effect=local_restore_quiescent))
                    physical_observation = quiescent.enter_context(patch(
                        "neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                        side_effect=quiescent_physical))
                    before_wal = (store.root / "operation.json").read_bytes()
                    def restore_quiescent():
                        return destination._restore_running_found_quiescent_locked(d["id"],
                            config_fd=4,config_digest=d["base"])
                    physical_observation.side_effect = RuntimeError("orphan process")
                    with self.assertRaisesRegex(RuntimeError,"orphan process"):
                        restore_quiescent()
                    self.assertEqual((store.root / "operation.json").read_bytes(),before_wal)
                    physical_observation.side_effect = [physical_receipt,
                        replace(physical_receipt,release_sha256="9"*64)]
                    with self.assertRaises((DestinationRefused,SharedOperationError)):
                        restore_quiescent()
                    self.assertEqual((store.root / "operation.json").read_bytes(),before_wal)
                    self.assertEqual({name:path.read_text() for name,path in self.targets.items()},self.new)
                    physical_observation.side_effect = quiescent_physical
                    restored = restore_quiescent()
                    self.assertEqual(restore_quiescent(),restored)
                    self.assertEqual(locks,[])
                self.assert_old()
                self.assertEqual(restored["phase"],"found-restoring")
                self.assertEqual(restored["running_predecessor"],marker)
                self.assertEqual(store.read(),restored)
                # The completed file half and restored physical half must
                # be proved together, without clearing either obligation.
                restored_bytes = (store.root / "operation.json").read_bytes()
                actual_files = destination._attest_found_restored_locked if hasattr(
                    destination,"_attest_found_restored_locked") else None
                def local_files(batch, targets, current, *, uid):
                    self.assertEqual((locks,uid),([True],0))
                    return actual_files(batch,targets,current,uid=self.uid)
                # Guard the original D15 actuator using the actual parent
                # P2 OFD; only native paths, Config and process/kernel edges
                # are substituted. The guard must NOT recursively flock.
                from shared_apply_operation import _config_observation_witness
                config_witness = _config_observation_witness(d,restored["found"]["plan_sha256"],d["base"])
                p2_path = self.root / ("d15-p2-" + str(changed))
                real_assert = getattr(destination,"_assert_inherited_destination_fd",None)
                with actual_destination_lock(p2_path,self.uid) as p2_fd, ExitStack() as guard:
                    self.assertIs(type(p2_fd),int)
                    cfg_fd = 100  # native Config observation is substituted here
                    guard.enter_context(patch("auto_detect_gui_hostlist.AUTO_LOCK",p2_path))
                    guard.enter_context(patch.object(destination,"_assert_inherited_destination_fd",
                        side_effect=lambda fd,path,uid: real_assert(fd,path,self.uid)))
                    guard.enter_context(patch.object(destination,"_read_native_found_wal_context",
                        side_effect=quiescent_context))
                    guard.enter_context(patch.object(destination,"_attest_found_restored_locked",
                        side_effect=local_files))
                    guard.enter_context(patch.object(destination,"exclusive_destination_lock",
                        side_effect=AssertionError("recursive P2")))
                    observed = guard.enter_context(patch(
                        "neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                        side_effect=quiescent_physical))
                    guard.enter_context(patch("neutral_shared_apply_source_gate._read",
                        return_value=b'{"capture":{"wan":"wan"}}'))
                    wan = guard.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked",
                        return_value="wan"))
                    locks.append(True)
                    try:
                        def qualify(witness=config_witness,fd=p2_fd):
                            return destination._guard_running_found_quiescent_restore_locked(d["id"],witness,
                                config_fd=cfg_fd,destination_fd=fd)
                        self.assertEqual(qualify(),(restored,physical_receipt))
                        with self.assertRaisesRegex(DestinationRefused,"restore_base_scope"):
                            qualify("9"*64)
                        with self.assertRaisesRegex(DestinationRefused,"gui_fd_scope"):
                            qualify(fd=cfg_fd)
                        separate = os.open(p2_path,os.O_RDONLY)
                        try:
                            with self.assertRaisesRegex(DestinationRefused,"foreign_gui_open_description"):
                                qualify(fd=separate)
                        finally:
                            os.close(separate)
                        wan.return_value = "opt1"
                        with self.assertRaisesRegex(DestinationRefused,"quiescent_refused"):
                            qualify()
                        wan.return_value = "wan"
                        observed.side_effect = [physical_receipt,replace(physical_receipt,release_sha256="9"*64)]
                        with self.assertRaises((DestinationRefused,SharedOperationError)):
                            qualify()
                        observed.side_effect = quiescent_physical
                        with patch.object(destination,"_read_native_found_wal_context",return_value=(
                                store,restored,body,rows,{**self.targets,"youtube":foreign},lambda:True)):
                            with self.assertRaises((DestinationRefused,SharedOperationError)):
                                qualify()
                        self.assertEqual(qualify(),(restored,physical_receipt))
                        with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                            with actual_destination_lock(p2_path,self.uid):
                                self.fail("guard released parent's P2")
                    finally:
                        locks.pop()
                self.assertEqual((store.root / "operation.json").read_bytes(),restored_bytes)
                replacement = replace(proof,running=replace(running,pid=201,started="replacement"))
                def observe_restored(current, **kwargs):
                    self.assertEqual((locks,kwargs["stage"],kwargs["found_prelaunch"]),
                        ([True],"rollback-restored",True))
                    self.assertEqual(store.read(),current)
                    return replacement
                with ExitStack() as joined_restored:
                    joined_restored.enter_context(patch.object(destination,"_read_native_found_wal_context",
                        side_effect=quiescent_context))
                    joined_restored.enter_context(patch.object(destination,"_attest_found_restored_locked",
                        side_effect=local_files,create=True))
                    physical_restored = joined_restored.enter_context(patch(
                        "neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                        side_effect=observe_restored))
                    def observe_joined():
                        return destination._attest_running_found_restored_locked(d["id"],
                            config_fd=4,config_digest=d["base"])
                    self.assertEqual(observe_joined(),(restored,replacement))
                    physical_restored.side_effect = [replacement,proof]
                    with self.assertRaises((DestinationRefused,SharedOperationError)):
                        observe_joined()
                    physical_restored.side_effect = observe_restored
                    with patch.object(destination,"_read_native_found_wal_context",return_value=(
                            store,restored,body,rows,{**self.targets,"youtube":foreign},lambda:True)):
                        with self.assertRaises((DestinationRefused,SharedOperationError)):
                            observe_joined()
                    # Even a same-transaction temporary inode prevents a
                    # completed-file receipt until it has been cleaned up.
                    temp = self.targets["youtube"].with_name(restored["found"]["stages"]["youtube"]["pin"]["temp"])
                    temp.write_text(self.new["youtube"])
                    temp.chmod(0o600)
                    try:
                        with self.assertRaises((DestinationRefused,SharedOperationError)):
                            observe_joined()
                    finally:
                        temp.unlink()
                    self.assertEqual(observe_joined(),(restored,replacement))
                    self.assertEqual(locks,[])
                self.assertEqual((store.root / "operation.json").read_bytes(),restored_bytes)
                self.assert_old()
                with self.assertRaisesRegex(SharedOperationError,"runtime restoration"):
                    store.record_found_rollback(restored,body,complete=True,bound_attest=bound)
                self.assertEqual(store.read(),restored)
                self.assertFalse(store.advisory()["safe_to_mutate"])
                self.assertEqual(set(store.root.iterdir()),{store.root/"operation.json"})
                # Finalization is a separate private continuation, not a
                # permission exported by the read-only joined observer.
                config_path = self.root / ("config-" + str(changed))
                config_path.write_bytes(b"original config fixture")
                with config_path.open("r+b") as config, ExitStack() as finish:
                    fd = config.fileno()
                    finish.enter_context(patch.object(destination,"_read_native_found_wal_context",
                        side_effect=quiescent_context))
                    finish.enter_context(patch.object(destination,"_attest_found_restored_locked",
                        side_effect=local_files))
                    observed = finish.enter_context(patch(
                        "neutral_schema3_previous_physical._observe_running_bound_cutover_locked",
                        side_effect=observe_restored))
                    def terminal(image=d["base"]):
                        return destination._finish_running_found_restored_locked(d["id"],
                            config_fd=fd,config_digest=image)
                    with self.assertRaises((DestinationRefused,SharedOperationError)):
                        terminal("8"*64)
                    self.assertEqual((store.root / "operation.json").read_bytes(),restored_bytes)
                    observed.side_effect = [replacement,proof]
                    with self.assertRaises((DestinationRefused,SharedOperationError)):
                        terminal()
                    self.assertEqual((store.root / "operation.json").read_bytes(),restored_bytes)
                    observed.side_effect = observe_restored
                    real_sync = os.fsync
                    def broken_sync(descriptor):
                        if descriptor == fd:
                            self.assertEqual(locks,[True])
                            raise OSError("config sync failed")
                        return real_sync(descriptor)
                    with patch("shared_apply_operation.os.fsync",side_effect=broken_sync):
                        with self.assertRaisesRegex(OSError,"config sync failed"):
                            terminal()
                    self.assertEqual((store.root / "operation.json").read_bytes(),restored_bytes)
                    with patch.object(destination,"_read_native_found_wal_context",return_value=(
                            store,restored,body,rows,{**self.targets,"youtube":foreign},lambda:True)):
                        with self.assertRaises((DestinationRefused,SharedOperationError)):
                            terminal()
                    self.assertEqual((store.root / "operation.json").read_bytes(),restored_bytes)
                    def guarded_sync(descriptor):
                        self.assertEqual(locks,[True])
                        return real_sync(descriptor)
                    with patch("shared_apply_operation.os.fsync",side_effect=guarded_sync) as sync:
                        result = terminal()
                        self.assertIn(unittest.mock.call(fd),sync.call_args_list)
                    self.assertEqual(locks,[])
                    self.assertEqual(result,{**{k:v for k,v in restored.items()
                        if k not in ("found","running_predecessor")},"phase":"restored"})
                    self.assertEqual(store.read(),result)
                    from shared_apply_operation import committed_owner, committed_manifest
                    self.assertEqual(committed_owner(result),prior)
                    self.assertEqual(committed_manifest(result),prepared["previous_manifest"])
                    self.assertEqual(config_path.read_bytes(),b"original config fixture")
                    self.assert_old()

    def test_journal_rollback_resumes_after_partial_write_and_rollback_crash(self):
        journal, _, body, apply = self.journaled()
        rename = os.replace

        def second_fails(temp, target):
            if target == self.targets["user"]:
                raise OSError("file 2 pre-rename")
            rename(temp, target)

        with patch.object(destination.os, "replace", side_effect=second_fails):
            with self.assertRaisesRegex(OSError, "file 2 pre-rename"):
                apply()
        self.assertEqual(journal.read()["phase"], "found-files-writing")
        self.assertFalse(journal.advisory()["safe_to_mutate"])
        self.assertEqual(self.targets["youtube"].read_text(), self.new["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])

        def crash_after_rollback_rename(temp, target):
            rename(temp, target)
            if target == self.targets["youtube"]:
                raise OSError("rollback interrupted after rename")

        with patch.object(destination.os, "replace", side_effect=crash_after_rollback_rename):
            with self.assertRaisesRegex(OSError, "rollback interrupted"):
                self.recover(journal, body)
        self.assertEqual(journal.read()["phase"], "found-restoring")
        self.assertEqual(self.recover(journal, body)["phase"], "restored")
        self.assert_old()

    def test_original_file_rename_fault_matrix(self):
        """Real three-file WAL/CAS: every forward and reverse rename boundary."""
        native_replace = os.replace
        cases = [(direction, name, edge)
                 for direction in ("forward", "rollback")
                 for name in SHARED_FOUND_NAMES for edge in ("before", "after")]
        for direction, name, edge in cases:
            with self.subTest(direction=direction, source=name, edge=edge):
                # Separate journal directory per fault, not a second writer.
                for key, path in self.targets.items():
                    path.write_text(self.old[key])
                case_root = self.root / (direction + "-" + name + "-" + edge)
                case_root.mkdir(mode=0o700)
                rows = self.plan()
                detail = dict(id="b"*32, page="strategies", base="a"*64,
                              candidate="a"*64, changed_fields=[])
                raw = json.dumps(dict(page="strategies", result="prepared",
                    dependencies=detail["base"], changed_fields=[],
                    found_intent=dict(config_revision=detail["base"],
                                      commit_authorized=False), found_batch=rows)).encode()
                store = SharedApplyOperation(case_root / "wal", owner=self.uid)
                store.prepare_found(detail, raw, lambda _: True, runtime_mode="0")
                observed = []
                def fault(src, dst):
                    if Path(dst) != self.targets[name]:
                        return native_replace(src, dst)
                    observed.append((direction, name, edge))
                    if edge == "after":
                        native_replace(src, dst)
                    raise OSError("injected file rename boundary")
                def write():
                    return _locked_shared_found_apply_journal(rows, self.targets,
                        store=store, detail=detail, plan_bytes=raw, uid=self.uid,
                        attest=lambda _, content: content == raw)
                with destination.exclusive_destination_lock(case_root / "p2.lock", self.uid):
                    if direction == "rollback":
                        write()
                    with patch.object(destination.os, "replace", side_effect=fault):
                        with self.assertRaisesRegex(OSError, "injected file rename boundary"):
                            write() if direction == "forward" else self.restore_files_only(store, raw)
                    self.assertEqual(observed, [(direction, name, edge)])
                    current = store.read()
                    self.assertEqual(current["phase"], "found-files-writing" if direction == "forward"
                                     else "found-restoring")
                    self.assertFalse(store.advisory()["safe_to_mutate"])
                    pending = self.restore_files_only(store, raw)
                    self.assertEqual(pending["phase"], "found-restoring")
                    self.assert_old()
                    exact = {key: (path.read_bytes(), destination._target_identity(path.stat()))
                             for key, path in self.targets.items()}
                    self.assertEqual(self.restore_files_only(store, raw), pending)
                    self.assertEqual(self.recover(store, raw)["phase"], "restored")
                    self.assertEqual({key: (path.read_bytes(), destination._target_identity(path.stat()))
                                      for key, path in self.targets.items()}, exact)
                    self.assertFalse(any(path.name.startswith(".auto-detect-")
                                         for path in self.root.iterdir()))

    def test_recovery_refuses_all_writes_on_same_byte_source_substitution(self):
        journal, _, body, apply = self.journaled()
        apply()
        foreign = self.root / "foreign"
        foreign.write_text(self.new["user"])
        foreign.replace(self.targets["user"])
        with self.assertRaisesRegex(DestinationRefused, "foreign_found_source"):
            self.recover(journal, body)
        self.assertEqual(journal.read()["phase"], "found-files-written")
        self.assertEqual(self.targets["youtube"].read_text(), self.new["youtube"])

    def test_uncertain_config_save_follows_proven_base_or_candidate(self):
        import auto_detect_effective_known as effective
        import voice_live_inspect as runtime

        for unchanged in (True, False):
            with self.subTest(config_unchanged=unchanged):
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                journal, detail, body, apply = self.journaled(runtime_mode="1")
                apply()
                journal.advance_found_config("found-config-saving", detail, body,
                                             lambda *_: True)
                record = journal.read()
                context = (journal, record, body, json.loads(body)["found_batch"],
                           self.targets, lambda: True)
                fd = os.open(self.root / "native-config", os.O_RDWR | os.O_CREAT, 0o600)
                try:
                    with (patch.object(destination, "_native_found_wal_context", return_value=context),
                          patch.object(effective, "AUTO_LOCK", self.root / "p2.lock"),
                          patch.object(effective, "read_owned", return_value={}),
                          patch.object(runtime, "examine_pending_found_previous",
                                       return_value={"state": "stopped", "id": "d" * 32})):
                        with self.assertRaisesRegex(effective.EffectiveKnownRefused,
                                                    "found_candidate_config_not_saved"):
                            effective.advance_native_found_locked(
                                "recover-found-locked", detail["id"], "e" * 64, config_fd=fd)
                        self.assertEqual(journal.read(), record)
                        digest = detail["base"] if unchanged else detail["candidate"]
                        if unchanged:
                            receipt = effective.advance_native_found_locked(
                                "recover-found-locked", detail["id"], digest, config_fd=fd)
                        else:
                            # Cold candidate bytes alone MUST NOT promote an
                            # uncertain save to a confirmed WAL checkpoint.
                            with self.assertRaisesRegex(
                                    effective.EffectiveKnownRefused,
                                    "found_config_save_candidate_uncertain_requires_review"):
                                effective.advance_native_found_locked(
                                    "recover-found-locked", detail["id"], digest,
                                    config_fd=fd)
                            self.assertEqual(journal.read(), record)
                            self.assertFalse(journal.advisory()["safe_to_mutate"])
                            # Only the *original returning* PHP save/readback
                            # path is allowed to issue this separate confirm.
                            receipt = effective.advance_native_found_locked(
                                "confirm-found-save-locked", detail["id"],
                                digest, config_fd=fd)
                finally:
                    os.close(fd)
                if unchanged:
                    self.assertEqual(receipt, {"result": "restored"})
                    self.assert_old()
                else:
                    self.assertEqual(receipt, {"result": "found-config-saved", "mode": "1"})
                    self.assertFalse(journal.advisory()["safe_to_mutate"])
                    self.assertEqual({name: path.read_text()
                                      for name, path in self.targets.items()}, self.new)
                (journal.root / "operation.json").unlink()
                journal.root.rmdir()

    def test_recovery_removes_only_its_interrupted_link_once_create(self):
        self.targets["auto"].unlink()
        rows, _ = self.proposed(draft={"youtube": self.new["youtube"], "user": self.new["user"],
                                        "auto": self.new["auto"]}, baseline=self.missing_base())
        journal, _, body, apply = self.journaled(rows=rows)
        link = os.link
        ready_link = []

        def interrupted_link(temp, target, **kwargs):
            result = link(temp, target, **kwargs)
            if target == self.targets["auto"]:
                ready_link.append(temp)
            return result

        # Emulate process death after link, before the original temp unlink.
        unlink = Path.unlink

        def skip_temp_unlink(path, *args, **kwargs):
            if path in ready_link:
                raise OSError("crashed before temp unlink")
            return unlink(path, *args, **kwargs)

        with patch.object(destination.os, "link", side_effect=interrupted_link):
            with patch.object(Path, "unlink", skip_temp_unlink):
                with self.assertRaisesRegex(OSError, "crashed before temp unlink"):
                    apply()
        self.assertEqual(self.targets["auto"].lstat().st_nlink, 2)
        self.assertEqual(self.recover(journal, body)["phase"], "restored")
        self.assertFalse(self.targets["auto"].exists())
        self.assertFalse(ready_link[0].exists())

    def test_journal_postwrite_witness_refusal_leaves_nonterminal_physical_after(self):
        journal, _, _, apply = self.journaled(
            witness=lambda phase, raw:
                phase == "found-files-writing" or phase.startswith("found-stage-"))
        with self.assertRaisesRegex(SharedOperationError, "witness refused"):
            apply()
        self.assertEqual(journal.read()["phase"], "found-files-writing")
        self.assertEqual({name: path.read_text()
                          for name, path in self.targets.items()}, self.new)

    def test_journal_missing_shared_auto_create_and_crash_boundary(self):
        self.targets["auto"].unlink()
        self.old["auto"] = ""
        baseline = self.missing_base()
        rows, _ = self.proposed(
            baseline=baseline, draft=dict(self.old, auto="shared.org\n"))
        journal, _, _, apply = self.journaled(rows=rows)
        receipt = apply()
        self.assertEqual(receipt["files"]["auto"]["before_status"], "missing")
        self.assertTrue(receipt["files"]["auto"]["changed"])
        self.assertEqual(self.targets["auto"].read_text(), "shared.org\n")
        self.assertEqual(journal.read()["phase"], "found-files-written")

    def test_complete_three_source_apply_has_only_files_receipt(self):
        applied = self.apply()
        self.assertEqual(applied["result"], "files-applied-under-original-transaction")
        self.assertEqual(
            {name: path.read_text() for name, path in self.targets.items()},
            self.new)
        self.assertFalse(applied["config_committed"])
        self.assertFalse(applied["commit_authorized"])
        self.assertEqual(list(applied["files"]), list(SHARED_FOUND_NAMES))

    def test_preflight_checks_all_sources_before_first_replace(self):
        rows = self.plan()
        self.targets["user"].write_text("background.org\n")
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_preimage_changed"):
            self.apply(rows)
        self.assertEqual(self.targets["youtube"].read_text(), self.old["youtube"])
        self.assertEqual(self.targets["auto"].read_text(), self.old["auto"])
        self.assertEqual(self.targets["user"].read_text(), "background.org\n")

    def test_inode_swap_even_identical_bytes_refuses(self):
        rows = self.plan()
        path = self.targets["user"]
        path.rename(self.root / "old-user.txt")
        path.write_text(self.old["user"])
        path.chmod(0o600)
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_preimage_changed"):
            self.apply(rows)
        self.assertEqual(self.targets["youtube"].read_text(), self.old["youtube"])

    def test_symlink_target_refuses_before_any_write(self):
        rows = self.plan()
        path = self.targets["auto"]
        path.unlink()
        path.symlink_to(self.root / "missing-foreign")
        with self.assertRaises(DestinationRefused):
            self.apply(rows)
        self.assert_old_others()

    def assert_old_others(self):
        self.assertEqual(self.targets["youtube"].read_text(), self.old["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])

    def test_canonical_positive_only_and_revision_required(self):
        for change in (
            lambda r: r["youtube"].update(after="!example.com\n"),
            lambda r: r["youtube"].update(after="^example.com\n"),
            lambda r: r["youtube"].update(after="two.example.com\nexample.org\n"),
            lambda r: r["user"].update(before_revision="0" * 64),
            lambda r: r["auto"].update(before_inode=0),
            lambda r: r["auto"].update(after="example.unknownsuffix\n"),
        ):
            with self.subTest(change=repr(change)):
                rows = self.plan()
                change(rows)
                with self.assertRaises((DestinationRefused, ValueError)):
                    self.apply(rows)
                self.assert_old()

    def test_after_first_write_fault_compensates_old_bytes(self):
        counter = [0]
        def abort_on_second(path, before, after, uid):
            counter[0] += 1
            if counter[0] == 2:
                raise OSError("test-only before rename")
            return _replace(path, before, after, uid)

        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_restored_after_failure"):
            self.apply(replace_fn=abort_on_second)
        self.assert_old()
        self.assertEqual(counter[0], 3)

    def test_after_second_physical_write_without_pin_requires_review(self):
        counter = [0]
        def abort_after_second(path, before, after, uid):
            counter[0] += 1
            _replace(path, before, after, uid)
            if counter[0] == 2:
                raise OSError("test-only after durable replace")

        # The second writer returned no inode witness after its rename.
        # Even though bytes match AFTER, compensation must not overwrite
        # a potentially foreign inode or claim safely restored.
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_requires_review"):
            self.apply(replace_fn=abort_after_second)
        self.assertEqual(self.targets["youtube"].read_text(), self.new["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.new["user"])
        self.assertEqual(self.targets["auto"].read_text(), self.old["auto"])

    def test_atomic_replace_refuses_same_inode_same_bytes_change_during_temp_fsync(self):
        # Reproduce a foreign in-place write after initial _target() but
        # BEFORE os.replace(temp, target). A device/inode-only CAS misses it.
        from unittest.mock import patch
        import auto_detect_destination_commit as destination
        target = self.targets["youtube"]
        old = target.read_bytes()
        native_fsync = destination.os.fsync
        touched = [False]
        def change_during_temp(fd):
            result = native_fsync(fd)
            if not touched[0]:
                st = target.lstat()
                os.utime(target, ns=(st.st_atime_ns,
                                     st.st_mtime_ns + 2_000_000_000))
                touched[0] = True
            return result
        with patch.object(destination.os, "fsync",
                          side_effect=change_during_temp):
            with self.assertRaisesRegex(
                    DestinationRefused, "destination_conflict_with_gui"):
                _replace(target, old, self.new["youtube"].encode(), self.uid)
        self.assertTrue(touched[0])
        self.assertEqual(target.read_bytes(), old)
        self.assertFalse(any(
            child.name.startswith(".auto-detect-") for child in self.root.iterdir()))

    def test_later_source_same_bytes_foreign_touch_before_rename_refused(self):
        # Replacing YouTube takes time. An out-of-lock in-place writer
        # touches User but leaves its bytes/ino unchanged before User's CAS.
        user = self.targets["user"]
        original = user.read_bytes()
        changed = [False]
        def touch_user_after_youtube(path, before, after, uid):
            _replace(path, before, after, uid)
            if path == self.targets["youtube"]:
                st = user.lstat()
                os.utime(user, ns=(st.st_atime_ns,
                                   st.st_mtime_ns + 2_000_000_000))
                changed[0] = True
        with self.assertRaisesRegex(
                DestinationRefused, "shared_found_requires_review"):
            self.apply(replace_fn=touch_user_after_youtube)
        self.assertTrue(changed[0])
        self.assertEqual(user.read_bytes(), original)
        self.assertEqual(self.targets["youtube"].read_text(),
                         self.old["youtube"])
        self.assertEqual(self.targets["auto"].read_text(),
                         self.old["auto"])

    def test_rollback_rejects_same_inode_same_bytes_timestamp_change(self):
        # A foreign in-place writer may leave EXACTLY the same bytes and inode
        # but change ctime/mtime. A dev+inode-only rollback would overwrite it.
        youtube = self.targets["youtube"]
        def modify_first_after_write(path, before, after, uid):
            if path == self.targets["user"]:
                st = youtube.lstat()
                os.utime(youtube, ns=(st.st_atime_ns,
                                      st.st_mtime_ns + 2_000_000_000))
                raise OSError("foreign in-place touch before second rename")
            return _replace(path, before, after, uid)
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_requires_review"):
            self.apply(replace_fn=modify_first_after_write)
        self.assertEqual(youtube.read_text(), self.new["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])
        self.assertEqual(self.targets["auto"].read_text(), self.old["auto"])

    def test_untouched_same_byte_inode_swap_never_reports_compensated(self):
        # Three-source CAS must attest an untouched source's ORIGINAL inode,
        # not record a foreign inode as a qualified post-image. Even if prior
        # changed files were compensated, a foreign unchanged file remains.
        new = dict(self.new, auto=self.old["auto"])
        rows = self.plan(new)
        unchanged = self.targets["auto"]
        foreign_pin = [None]
        def replace_and_swap(path, before, after, uid):
            result = _replace(path, before, after, uid)
            if path == self.targets["youtube"]:
                candidate = self.root / "foreign-equal-auto.tmp"
                candidate.write_bytes(unchanged.read_bytes())
                candidate.chmod(0o600)
                os.replace(candidate, unchanged)
                st = unchanged.lstat()
                foreign_pin[0] = (st.st_dev, st.st_ino)
            return result
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_requires_review"):
            self.apply(plan=rows, replace_fn=replace_and_swap)
        self.assertIsNotNone(foreign_pin[0])
        st = unchanged.lstat()
        self.assertEqual(foreign_pin[0], (st.st_dev, st.st_ino))
        self.assertEqual(unchanged.read_text(), self.old["auto"])
        self.assertEqual(self.targets["youtube"].read_text(), self.old["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])

    def test_rollback_refuses_same_byte_foreign_inode(self):
        calls = [0]
        youtube = self.targets["youtube"]
        def swap_then_fail(path, before, after, uid):
            calls[0] += 1
            if calls[0] == 2:
                temp = self.root / "foreign-twin.tmp"
                temp.write_bytes(youtube.read_bytes())
                temp.chmod(0o600)
                os.replace(temp, youtube)
                raise OSError("second writer not started")
            return _replace(path, before, after, uid)
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_requires_review"):
            self.apply(replace_fn=swap_then_fail)
        self.assertEqual(youtube.read_text(), self.new["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])

    def test_compensation_failure_requires_review_and_never_claims_success(self):
        counter = [0]
        def fail_rollback(path, before, after, uid):
            counter[0] += 1
            if counter[0] in (2, 3):
                raise OSError("test-only write/rollback fault")
            return _replace(path, before, after, uid)

        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_requires_review"):
            self.apply(replace_fn=fail_rollback)
        self.assertEqual(self.targets["youtube"].read_text(),
                         self.new["youtube"])
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])

    def test_all_noop_keeps_exact_original_inodes(self):
        same = dict(self.old)
        inodes = {name: path.lstat().st_ino for name, path in self.targets.items()}
        result = self.apply(plan=self.plan(new=same))
        self.assertFalse(any(x["changed"] for x in result["files"].values()))
        self.assertEqual(
            {name: path.lstat().st_ino for name, path in self.targets.items()}, inodes)

    def base_records(self):
        return {
            name: {"status": "populated" if value else "empty",
                   "content": value, "revision": sha(value.encode())}
            for name, value in self.old.items()
        }

    def proposed(self, *, draft=None, baseline=None, manual=None, exclude=""):
        return _plan_shared_found_under_original_locks(
            self.base_records() if baseline is None else baseline,
            dict(self.old) if draft is None else draft,
            {"youtube": "", "user": ""} if manual is None else manual,
            exclude, self.targets, uid=self.uid)

    def test_rebased_user_deletion_keeps_concurrent_minute_addition(self):
        # User removes a seen root; the one-minute writer added another.
        self.targets["youtube"].write_text("example.com\nexample.net\n")
        drafts = dict(self.old, youtube="")
        rows, preview = self.proposed(draft=drafts)
        self.assertTrue(preview["sources"]["youtube"]["rebased"])
        self.assertEqual(rows["youtube"]["before"], "example.com\nexample.net\n")
        self.assertEqual(rows["youtube"]["after"], "example.net\n")
        self.apply(plan=rows)
        self.assertEqual(self.targets["youtube"].read_text(), "example.net\n")
        self.assertEqual(self.targets["user"].read_text(), self.old["user"])

    def test_two_tab_stale_base_rebases_against_first_tab_commit(self):
        first = dict(self.old, youtube="example.com\nfirst.net\n")
        rows, _ = self.proposed(draft=first)
        self.apply(plan=rows)
        second = dict(self.old, youtube="example.com\nsecond.net\n")
        rows, preview = self.proposed(draft=second)
        self.assertTrue(preview["sources"]["youtube"]["rebased"])
        self.assertEqual(rows["youtube"]["after"],
                         "example.com\nfirst.net\nsecond.net\n")
        self.apply(plan=rows)
        self.assertEqual(self.targets["youtube"].read_text(),
                         "example.com\nfirst.net\nsecond.net\n")

    def test_drift_after_preparation_refuses_all_writes(self):
        rows, _ = self.proposed(draft=dict(self.old, youtube="example.com\nnew.net\n"))
        self.targets["user"].write_text("example.org\nlate.net\n")
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_preimage_changed"):
            self.apply(plan=rows)
        self.assertEqual(self.targets["youtube"].read_text(), self.old["youtube"])
        self.assertEqual(self.targets["user"].read_text(), "example.org\nlate.net\n")

    def test_cross_known_provenance_conflict_does_not_mutate(self):
        with self.assertRaisesRegex(DestinationRefused,
                                    "ambiguous_known_source_provenance"):
            self.proposed(draft=dict(self.old,
                               youtube="example.com\nexample.org\n"))
        self.assert_old()

    def test_invalid_draft_and_uninitialized_owned_base_refuse(self):
        with self.assertRaisesRegex(DestinationRefused, "invalid_draft_line"):
            self.proposed(draft=dict(self.old, auto="!bad.example.com"))
        baseline = self.base_records()
        baseline["youtube"] = {
            "status": "uninitialized", "revision": None, "content": ""}
        with self.assertRaisesRegex(DestinationRefused,
                                    "owned_source_not_initialized"):
            self.proposed(baseline=baseline)
        self.assert_old()

    def missing_base(self):
        baseline = self.base_records()
        baseline["auto"] = {"status": "missing", "content": "",
                            "revision": hashlib.sha256(b"missing\0").hexdigest()}
        return baseline

    def test_missing_shared_auto_unmodified_stays_missing(self):
        self.targets["auto"].unlink()
        rows, preview = self.proposed(baseline=self.missing_base())
        self.assertEqual(rows["auto"]["before_status"], "missing")
        self.assertEqual(rows["auto"]["before_inode"], 0)
        self.assertFalse(preview["sources"]["auto"]["would_change_current"])
        receipt = self.apply(plan=rows)
        self.assertFalse(receipt["files"]["auto"]["changed"])
        self.assertFalse(self.targets["auto"].exists())
        self.assert_old_others()

    def test_missing_shared_auto_changed_is_durably_created_once(self):
        self.targets["auto"].unlink()
        rows, _ = self.proposed(
            baseline=self.missing_base(),
            draft=dict(self.old, auto="shared.org\n"))
        result = self.apply(plan=rows)
        self.assertEqual(result["files"]["auto"]["before_status"], "missing")
        self.assertTrue(result["files"]["auto"]["changed"])
        self.assertEqual(self.targets["auto"].read_text(), "shared.org\n")
        self.assertFalse(result["config_committed"])
        self.assertFalse(result["commit_authorized"])
        self.assert_old_others()

    def test_missing_shared_auto_rejects_occupied_and_symlink_target(self):
        for mode in ("occupied", "symlink"):
            with self.subTest(mode=mode):
                self.targets["auto"].unlink()
                rows, _ = self.proposed(
                    baseline=self.missing_base(),
                    draft=dict(self.old, auto="shared.org\n"))
                if mode == "occupied":
                    self.targets["auto"].write_text("foreign.org\n")
                else:
                    self.targets["auto"].symlink_to(self.root / "foreign-target")
                with self.assertRaisesRegex(
                        DestinationRefused, "shared_found_expected_missing"):
                    self.apply(plan=rows)
                self.assert_old_others()

    def test_missing_shared_auto_create_failure_before_link_restores_known(self):
        self.targets["auto"].unlink()
        rows, _ = self.proposed(
            baseline=self.missing_base(),
            draft=dict(self.old, youtube="example.com\nfresh.net\n",
                       auto="shared.org\n"))
        def fail_before_link(path, data, uid):
            raise OSError("injected before link")
        with self.assertRaisesRegex(
                DestinationRefused, "shared_found_restored_after_failure"):
            self.apply(plan=rows, create_fn=fail_before_link)
        self.assertFalse(self.targets["auto"].exists())
        self.assert_old_others()

    def test_missing_shared_auto_postlink_unknown_requires_review(self):
        self.targets["auto"].unlink()
        rows, _ = self.proposed(
            baseline=self.missing_base(),
            draft=dict(self.old, auto="shared.org\n"))
        def fail_after_link(path, data, uid):
            _create(path, data, uid)
            raise OSError("injected after link and fsync")
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_requires_review"):
            self.apply(plan=rows, create_fn=fail_after_link)
        self.assertEqual(self.targets["auto"].read_text(), "shared.org\n")
        self.assert_old_others()

    def test_missing_shared_auto_shape_must_not_forge_known_ownership(self):
        rows = self.plan()
        rows["youtube"]["before_status"] = "missing"
        rows["youtube"]["before_inode"] = 0
        with self.assertRaisesRegex(DestinationRefused,
                                    "shared_found_candidate_revision"):
            self.apply(plan=rows)
        self.assert_old()

    def root_stage_payload(self, *, drafts=None, base=None):
        known = self.old
        raw = self.base_records() if base is None else base
        # PHP's real multipart schema binds status/revision/content in this
        # exact order; the older local planner fixtures use a different
        # dict insertion order. Mirror the genuine wire contract here.
        source = {
            name: {"status": raw[name]["status"],
                   "revision": raw[name]["revision"],
                   "content": raw[name]["content"]}
            for name in SHARED_FOUND_NAMES
        }
        draft = known if drafts is None else drafts
        return {
            "schema_version": 1, "kind": "tz6v2-found-root-stage",
            "config_revision": "a" * 64,
            "found_intent": {
                "schema_version": 1, "kind": "tz6v2-found-intent",
                "sources": {
                    name: {"base": source[name], "draft": draft[name]}
                    for name in SHARED_FOUND_NAMES
                },
                "config_revision": "a" * 64,
                "cross_source_validated": False,
                "commit_authorized": False,
            },
            "manual": {"youtube": "", "user": ""},
            "global_exclude": "",
        }

    def test_original_root_stage_qualifies_sealable_batch_without_any_write(self):
        payload = self.root_stage_payload(drafts=dict(
            self.old, youtube="example.com\nfresh.net\n", user=""))
        before = {name: path.read_bytes() for name, path in self.targets.items()}
        result = qualify_readonly(payload, self.targets,
                                  {name: self.old[name] for name in ("youtube", "user")},
                                  uid=self.uid)
        self.assertEqual(result["kind"], "tz6v2-found-readonly-candidate")
        self.assertTrue(result["cross_source_validated"])
        self.assertFalse(result["commit_authorized"])
        self.assertFalse(result["config_committed"])
        self.assertEqual(list(result["found_batch"]), list(SHARED_FOUND_NAMES))
        self.assertEqual(result["found_batch"]["youtube"]["after"],
                         "example.com\nfresh.net\n")
        self.assertEqual(result["found_batch"]["user"]["after"], "")
        self.assertEqual(before, {
            name: path.read_bytes() for name, path in self.targets.items()
        })
        self.assertFalse((self.root / "operation.json").exists())

    def test_original_root_stage_three_way_keeps_independent_minute_find(self):
        payload = self.root_stage_payload(
            drafts=dict(self.old, youtube=""))
        self.targets["youtube"].write_text("example.com\nlater.net\n")
        result = qualify_readonly(payload, self.targets,
                                  {"youtube": "example.com\nlater.net\n",
                                   "user": self.old["user"]}, uid=self.uid)
        self.assertEqual(result["found_batch"]["youtube"]["before"],
                         "example.com\nlater.net\n")
        self.assertEqual(result["found_batch"]["youtube"]["after"],
                         "later.net\n")
        # Preview cannot mutate the owner; actual CAS will recheck identity.
        self.assertEqual(self.targets["youtube"].read_text(),
                         "example.com\nlater.net\n")

    def test_original_root_stage_rejects_forged_or_incomplete_intent(self):
        owner = {"youtube": self.old["youtube"], "user": self.old["user"]}
        for tamper in (
            lambda p: p["found_intent"].update(commit_authorized=True),
            lambda p: p["found_intent"].update(cross_source_validated=True),
            lambda p: p.update(config_revision="b" * 64),
            lambda p: p["found_intent"]["sources"]["youtube"].update(draft="!invalid.org"),
            lambda p: p["found_intent"]["sources"]["youtube"]["base"].update(revision="0" * 64),
            lambda p: p["manual"].update(evil="foreign"),
            lambda p: p["found_intent"]["sources"].update(evil={}),
        ):
            payload = self.root_stage_payload()
            tamper(payload)
            with self.subTest(tamper=repr(tamper)):
                with self.assertRaises((FoundStageRefused, DestinationRefused)):
                    qualify_readonly(payload, self.targets, owner, uid=self.uid)
        with self.assertRaisesRegex(FoundStageRefused, "original_known_owner_changed"):
            qualify_readonly(self.root_stage_payload(), self.targets,
                             {"youtube": "foreign.net\n",
                              "user": self.old["user"]}, uid=self.uid)
        self.assert_old()

    @unittest.skipIf(sys.platform.startswith("freebsd") and os.geteuid() == 0,
                     "A native root requires a real FD9 parent, not a fixture")
    def test_retired_bound_recovery_hands_same_existing_queue_to_original_php(self):
        from types import SimpleNamespace
        from auto_detect_effective_known import native_found_recover_original_fd9
        from auto_detect_queue import DurableInbox, QueueSafetyError
        import fcntl

        producer = self.root / "producer"
        producer.mkdir(mode=0o700)
        (producer / "pending").mkdir(mode=0o700)
        queue = DurableInbox(producer, owner_uid=self.uid)
        queue.inbox.write_bytes(b"")
        queue.inbox.chmod(0o600)
        operation = "a" * 32
        record = {"detail": {"id": operation, "page": "strategies"},
                  "found": {}, "manifest": {"schema": 1}, "previous_manifest": {"schema": 2},
                  "phase": "found-config-saving"}
        store = SimpleNamespace(read=lambda: record)
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            expected = ("found-bound-recover" if "previous_manifest" in record and
                        record["phase"] != "prepared" else "found-recover")
            self.assertEqual(args[2:5], [expected, operation, "strategies"])
            if "previous_manifest" in record:
                self.assertEqual(kwargs["pass_fds"], (queue.locked_fd, 9))
                self.assertEqual(args[5], "--queue-fd=" + str(queue.locked_fd))
                self.assertEqual(os.fstat(queue.locked_fd).st_ino, pin)
                foreign = os.open(queue.lock, os.O_RDONLY)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(foreign, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(foreign)
            else:
                self.assertFalse(queue._held)
                self.assertEqual(kwargs["pass_fds"], (9,))
                self.assertEqual(len(args), 5)
            return SimpleNamespace(returncode=70)

        with patch("sys.platform", "freebsd15"), patch("os.geteuid", return_value=0), \
                patch("pwd.getpwnam", return_value=SimpleNamespace(pw_gid=65534)), \
                patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                patch("shared_apply_operation.SharedApplyOperation", return_value=store), \
                patch("auto_detect_queue.DurableInbox", return_value=queue), \
                patch("subprocess.run", side_effect=run):
            with self.assertRaises(FileNotFoundError):
                native_found_recover_original_fd9(operation)
            self.assertFalse(queue.lock.exists())
            with queue.exclusive():
                pin = queue.lock.stat().st_ino
                with self.assertRaises(QueueSafetyError):
                    native_found_recover_original_fd9(operation)
            self.assertEqual(calls, [])
            self.assertEqual(native_found_recover_original_fd9(operation), 70)
            self.assertFalse(queue._held)
            record["phase"] = "found-config-saved"
            self.assertEqual(native_found_recover_original_fd9(operation), 70)
            self.assertFalse(queue._held)
            record["phase"] = "prepared"
            self.assertEqual(native_found_recover_original_fd9(operation), 70)
            saved_pin = record.pop("manifest")
            self.assertEqual(native_found_recover_original_fd9(operation), 70)
            record["manifest"] = saved_pin
            record["phase"] = "found-config-saving"
            record.pop("previous_manifest")
            self.assertEqual(native_found_recover_original_fd9(operation), 70)
            self.assertEqual(len(calls), 5)
            with self.assertRaises(RuntimeError):
                native_found_recover_original_fd9("b" * 32)
            self.assertEqual(len(calls), 5)

    def test_s14_stopped_found_prewrite_prefix(self):
        """Original WAL pre-write binding; ordinary consumers cannot proceed."""
        from contextlib import ExitStack, redirect_stdout, redirect_stderr
        from dataclasses import replace
        from io import StringIO
        import neutral_shared_apply_source_gate as gate
        import shared_apply_operation as journal
        from neutral_effective_diff import EffectiveSnapshot, EffectiveDecision
        from neutral_schema3_quiescent_preimage import QuiescentPreimage
        for label in ("same-on", "changed-on", "explicit-enable", "foreign-proof",
                      "drift", "unchanged", "cas-drift", "disabled", "wal-error",
                      "joined-save", "joined-absent-kernel"):
            with self.subTest(case=label), ExitStack() as stack:
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                rows = self.plan(self.old if label == "unchanged" else None)
                prior = dict(id="d"*32,page="strategies",base="e"*64,candidate="a"*64,changed_fields=[])
                changed = label in ("changed-on", "explicit-enable", "joined-save", "joined-absent-kernel")
                fields = ["general.enabled"] if label == "explicit-enable" else (
                    ["general.waninterface"] if changed else [])
                detail = dict(id="b"*32,page="strategies",base=prior["candidate"],
                              candidate="c"*64 if changed else prior["candidate"],changed_fields=fields)
                def pin(owner, digest):
                    return dict(schema=1,generation=owner["id"],root_sha256=digest,
                                seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=fields,found_intent=dict(config_revision=detail["base"],
                    commit_authorized=False),found_batch=rows)).encode()
                store = SharedApplyOperation(self.root / label,owner=self.uid)
                before = store.prepare_found(detail,raw,lambda _:True,runtime_mode="1")
                before = store._persist_record({**before,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                proof = QuiescentPreimage(detail["id"],"2"*64,prior["id"],"4"*64,
                    detail["base"],detail["candidate"],"wan0","committed-stopped",
                    "native-managed-kernel-empty","inert-no-producer-data")
                if label == "joined-absent-kernel":
                    proof = replace(proof,kernel_state="native-kernel-absent")
                source = gate.SourceGateReceipt("list","1"*64,(),
                    effective=EffectiveSnapshot("2"*64,"3"*64,(),(),0),requested_enabled=True)
                witness = gate.FoundPreparedSourceReceipt(source,before["found"]["plan_sha256"],
                    detail["base"],detail["candidate"])
                semantic = gate.FoundSemanticReceipt(detail["id"],prior["id"],"2"*64,"3"*64,
                    witness.plan_sha256,"stopped",True,EffectiveDecision("RESTART_REQUIRED",(),()),False,
                    previous_stopped_preimage=proof)
                if label == "foreign-proof":
                    semantic = replace(semantic,previous_stopped_preimage=replace(proof,authorization="START"))
                if label == "disabled":
                    semantic = replace(semantic,candidate_enabled=False)
                lock_path = self.root / (label+".lock")
                def continue_semantic(w, fd, *, config_digest, continue_locked, borrow_destination=False):
                    self.assertEqual((w,fd,config_digest),(witness,4,detail["base"]))
                    with destination.exclusive_destination_lock(lock_path,self.uid) as held:
                        return continue_locked(semantic,store,before,raw,rows,self.targets,lambda:True,
                            **({"destination_fd":held} if borrow_destination else {}))
                def cas(verified, targets, **kwargs):
                    with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                        with destination.exclusive_destination_lock(lock_path,self.uid):
                            self.fail("second P2 acquired")
                    for name, row in verified.items():
                        data, st = destination._target(targets[name],self.uid)
                        self.assertEqual((data,(st.st_dev,st.st_ino,st.st_ctime_ns,st.st_mtime_ns,st.st_size)),
                                         (row[0],row[2]))
                    if label == "cas-drift":
                        raise DestinationRefused("fixture CAS drift")
                stack.enter_context(patch.object(gate,"_with_native_found_prepared_semantic",side_effect=continue_semantic))
                stack.enter_context(patch("auto_detect_effective_known._verify_planned_preimages_locked",side_effect=cas))
                native = stack.enter_context(patch("neutral_schema3_quiescent_preimage._attest_stopped_found_prepared_locked",return_value=proof))
                if label == "drift":
                    native.side_effect = [proof,replace(proof,previous_release_sha256="5"*64)]
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",side_effect=lambda **kw:
                    json.dumps({"service":{"enabled":not (label=="explicit-enable" and kw["detail"]==prior),
                        "target_mode":"list"}}).encode()))
                wal = store.root / "operation.json"
                original = wal.read_bytes(),wal.stat().st_ino
                files = {n:(p.read_bytes(),p.stat().st_ino) for n,p in self.targets.items()}
                if label == "wal-error":
                    stack.enter_context(patch.object(store,"_persist_record",side_effect=OSError("injected WAL failure")))
                if label.startswith("joined-"):
                    calls = []
                    def activate(op, *, preimage, config_fd, config_digest, destination_fd, before_save):
                        self.assertEqual((op,preimage,config_fd,config_digest),
                            (detail["id"],proof,4,detail["base"]))
                        self.assertEqual(journal._read_stopped_found_preimage(store.read()),proof)
                        destination._assert_inherited_destination_fd(destination_fd,lock_path,self.uid)
                        with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                            with destination.exclusive_destination_lock(lock_path,self.uid):
                                self.fail("second P2 acquired")
                        before_save()
                        return store.read(),proof
                    with patch.object(destination,"_run_stopped_found_activation_locked",side_effect=activate) as run:
                        record,got = gate._begin_native_stopped_found_prepared_fd9(witness,4,
                            config_digest=detail["base"],before_save=lambda:calls.append(1))
                        self.assertEqual((record,got),(store.read(),proof))
                        self.assertEqual(calls,[1])
                        run.assert_called_once()
                    with destination.exclusive_destination_lock(lock_path,self.uid):
                        pass # original P2 released before fresh Config scope
                    continue
                if label not in ("same-on", "changed-on", "explicit-enable"):
                    with self.assertRaises((SharedOperationError,gate.OriginalSourceGateRefused,DestinationRefused)):
                        gate._begin_native_stopped_found_prepared_fd9(witness,4,config_digest=detail["base"])
                    self.assertEqual(store.read(),before)
                    self.assertEqual((wal.read_bytes(),wal.stat().st_ino),original)
                else:
                    record, got = gate._begin_native_stopped_found_prepared_fd9(witness,4,config_digest=detail["base"])
                    self.assertEqual(got,proof)
                    self.assertEqual(record,{**before,"phase":"activating",
                        "stopped_predecessor":journal._stopped_found_preimage_pin(before,proof)})
                    self.assertEqual(store.read(),record)
                    # A second native PHP child must recover the exact original
                    # observation from the SAME durable WAL, not live inference.
                    reopened = SharedApplyOperation(store.root,owner=self.uid).read()
                    self.assertEqual(journal._read_stopped_found_preimage(reopened),proof)
                    for field,value in (("release_sha256","9"*64), ("wan_device","wan1"),
                                        ("kernel_state","native-kernel-absent")):
                        altered = {**reopened,"stopped_predecessor":{
                            **reopened["stopped_predecessor"],"found_preimage":{
                                **reopened["stopped_predecessor"]["found_preimage"],field:value}}}
                        with self.assertRaises(SharedOperationError):
                            journal._read_stopped_found_preimage(altered)
                    self.assertNotEqual(wal.stat().st_ino,original[1])
                    self.assertFalse(store.advisory()["safe_to_mutate"])
                    self.assertIsNone(journal.committed_owner(record))
                    with self.assertRaises(SharedOperationError):
                        journal._validate_stopped_predecessor(record)
                    for invalid in ({**record,"phase":"found-files-writing"},
                                    {**record,"stopped_predecessor":{"enabled":True}},
                                    {**record,"stopped_predecessor":{**record["stopped_predecessor"],"running_sha256":"5"*64}}):
                        with self.assertRaises(SharedOperationError):
                            journal._validate_record(invalid)
                    after = wal.read_bytes(),wal.stat().st_ino
                    for action in (lambda:store.advance("activated",detail),
                            lambda:store.advance_found_files("found-files-writing",detail,raw,lambda *_:True,bound_attest=lambda _:True),
                            lambda:store.record_found_rollback(record,raw,bound_attest=lambda _:True)):
                        with self.assertRaises(SharedOperationError):
                            action()
                    # The complete ordinary writer and rollback entrypoints
                    # must reject the private prefix BEFORE touching a file.
                    with patch.object(destination, "_locked_shared_found_replace",
                                      side_effect=AssertionError("ordinary writer entered")) as writer:
                        with self.assertRaisesRegex(DestinationRefused, "missing_original_prepared_intent"):
                            _locked_shared_found_apply_journal(rows, self.targets,
                                store=store, detail=detail, plan_bytes=raw, uid=self.uid,
                                attest=lambda *_: True, bound_attest=lambda _: True)
                        writer.assert_not_called()
                    with patch.object(destination, "_replace",
                                      side_effect=AssertionError("ordinary rollback entered")) as writer:
                        with self.assertRaisesRegex(DestinationRefused, "rollback_phase_refused"):
                            destination._recover_found_preimages_locked(rows, self.targets,
                                store=store, record=record, plan_bytes=raw, uid=self.uid,
                                attest=lambda: True, bound_attest=lambda _: True)
                        writer.assert_not_called()
                    with patch.object(journal,"SharedApplyOperation",return_value=store):
                        self.assertFalse(journal.native_lifecycle_gate("common-recover-activating")["safe_to_mutate"])
                        for command in ("inspect","found-pending"):
                            with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()):
                                self.assertNotEqual(journal.main(["journal",command]),0)
                            self.assertEqual(out.getvalue(),"")
                    with patch.object(journal,"SharedApplyOperation",return_value=store), \
                         patch("sys.platform",new="freebsd15"),patch("os.geteuid",return_value=0):
                        with self.assertRaises(DestinationRefused):
                            destination._native_found_wal_context(detail["id"],4)
                    self.assertEqual((wal.read_bytes(),wal.stat().st_ino),after)
                self.assertEqual({n:(p.read_bytes(),p.stat().st_ino) for n,p in self.targets.items()},files)

    def test_s14_stopped_found_joined_file_write_and_restore(self):
        """Private STOPPED writer borrows P2; faults retain the joined obligation."""
        from contextlib import ExitStack, redirect_stdout, redirect_stderr
        from dataclasses import replace
        from io import StringIO
        import auto_detect_effective_known as effective
        import shared_apply_operation as journal
        from neutral_schema3_quiescent_preimage import QuiescentPreimage
        real_write = destination._locked_shared_found_apply_journal
        real_restore = destination._restore_found_preimages_locked
        real_after = destination._attest_found_after_locked
        real_restored = destination._attest_found_restored_locked
        real_cas = effective._verify_planned_preimages_locked
        real_fd = destination._assert_inherited_destination_fd
        real_replace = os.replace
        real_link = os.link
        real_sync = destination._sync
        base_auto = self.targets["auto"]
        for label in ("success", "before-rename", "after-rename", "proof-drift", "prefix-restore",
                      "post-wal-drift", "post-inode-drift", "claim", "claim-lost-reply",
                      "claim-file-drift", "claim-proof-drift", "claim-post-file-drift",
                      "claim-post-proof-drift", "claim-post-owner-drift", "claim-staged", "claim-config",
                      "claim-config-lost-intent", "claim-config-lost-saved", "claim-config-cleanup-retry",
                      "claim-config-equal", "claim-config-rollback", "claim-config-rollback-equal", "claim-installed",
                      "claim-installed-lost-reply", "claim-installed-intent-lost",
                      "claim-installed-live", "claim-installed-live-lost-quiesce",
                      "claim-installed-live-drift", "claim-installed-live-config", "claim-installed-live-config-lost",
                      "claim-installed-foreign-post", "claim-installed-foreign-tree",
                      "prefix-missing-auto", "success-missing-auto", "link-lost-missing-auto",
                      "unlink-lost-missing-auto", "rollback-rename-lost", "wan-lost-restore",
                      "claim-installed-missing-auto-lost-reply", "activation-success",
                      "activation-lost-reply", "activation-absent-kernel", "activation-foreign-reply",
                      "activation-config", "activation-config-lost-reply"):
            with self.subTest(case=label), ExitStack() as stack:
                missing = "missing-auto" in label
                self.targets["auto"] = base_auto
                if missing:
                    # Production Auto and known-list files can have distinct
                    # parents. Syncing the known directory cannot prove Auto.
                    auto_parent = self.root / (label + "-auto-directory")
                    auto_parent.mkdir(mode=0o700)
                    self.targets["auto"] = auto_parent / "auto.txt"
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                    path.chmod(0o600)
                if missing:
                    self.targets["auto"].unlink()
                    rows, _ = self.proposed(baseline=self.missing_base(), draft=self.new)
                    self.assertEqual(rows["auto"]["before_status"], "missing")
                else:
                    rows = self.plan()
                expected_old = {n: (None if missing and n == "auto" else value)
                                for n, value in self.old.items()}
                def image():
                    return {n: (None if not p.exists() else p.read_text())
                            for n, p in self.targets.items()}
                def snapshot():
                    return {n: (None if not p.exists() else
                                (p.read_bytes(), destination._target_identity(p.stat())))
                            for n, p in self.targets.items()}
                self.assertEqual(image(), expected_old)
                prior = dict(id="d"*32,page="strategies",base="e"*64,candidate="a"*64,changed_fields=[])
                detail = dict(id="b"*32,page="strategies",base="a"*64,candidate="c"*64,
                              changed_fields=["general.enabled"])
                if label in ("claim-config-equal", "claim-config-rollback-equal"):
                    detail = {**detail,"candidate":detail["base"],"changed_fields":[]}
                def pin(owner, digest):
                    return dict(schema=1,generation=owner["id"],root_sha256=digest,
                                seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=detail["changed_fields"],found_intent=dict(config_revision=detail["base"],
                    commit_authorized=False),found_batch=rows)).encode()
                store = SharedApplyOperation(self.root / label,owner=self.uid)
                prepared = store.prepare_found(detail,raw,lambda _:True,runtime_mode="1")
                prepared = store._persist_record({**prepared,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                proof = QuiescentPreimage(detail["id"],"2"*64,prior["id"],"4"*64,
                    detail["base"],detail["candidate"],"wan0","committed-stopped",
                    "native-managed-kernel-empty","inert-no-producer-data")
                if label == "activation-absent-kernel":
                    proof = replace(proof,kernel_state="native-kernel-absent")
                marker = journal._stopped_found_preimage_pin(prepared,proof)
                original = store._persist_record({**prepared,"phase":"activating",
                                                  "stopped_predecessor":marker})
                path = self.root / (label+".lock")
                def seam(name, **kwargs):
                    return stack.enter_context(patch(name, **kwargs))
                def context(operation, config_fd, *, running, stopped=False):
                    self.assertEqual((operation,config_fd,running,stopped),(detail["id"],4,False,True))
                    return store,store.read(),raw,rows,self.targets,lambda:True
                seam("auto_detect_destination_commit._read_native_found_wal_context",side_effect=context)
                seam("auto_detect_gui_hostlist.AUTO_LOCK",new=path)
                seam("auto_detect_destination_commit._assert_inherited_destination_fd",side_effect=
                     lambda fd, p, owner:real_fd(fd,p,self.uid))
                seam("voice_ipfw_adapter.require_lifecycle_lock")
                seam("neutral_root_stage.verify_original_operation_pins")
                observer = seam("neutral_schema3_quiescent_preimage._attest_stopped_found_file_locked",
                                return_value=proof)
                # Native uid and seal/Config/physical observation seams only;
                # use the real original file CAS, WAL, fsync, rename and P2.
                def owned(*args, **kwargs):
                    return {n:self.targets[n].read_text() for n in ("youtube","user")}
                seam("auto_detect_owned_sources.read_owned",side_effect=owned)
                seam("auto_detect_effective_known.read_owned",side_effect=owned)
                seam("auto_detect_effective_known._verify_planned_preimages_locked",side_effect=
                     lambda verified, targets, **kw:real_cas(verified,targets,owned_root=self.root,owner_uid=self.uid))
                seam("auto_detect_destination_commit._locked_shared_found_apply_journal",side_effect=
                     lambda *a, **kw:real_write(*a,**{**kw,"uid":self.uid}))
                seam("auto_detect_destination_commit._restore_found_preimages_locked",side_effect=
                     lambda *a, **kw:real_restore(*a,**{**kw,"uid":self.uid}))
                seam("auto_detect_destination_commit._attest_found_after_locked",side_effect=
                     lambda *a, **kw:real_after(*a,uid=self.uid))
                seam("auto_detect_destination_commit._attest_found_restored_locked",side_effect=
                     lambda *a, **kw:real_restored(*a,uid=self.uid))
                before = snapshot()
                with destination.exclusive_destination_lock(path,self.uid) as fd:
                    def write():
                        return destination._write_stopped_found_prelaunch_locked(detail["id"],
                            config_fd=4,config_digest=detail["base"],destination_fd=fd)
                    def restore():
                        return destination._restore_stopped_found_prelaunch_locked(detail["id"],
                            config_fd=4,config_digest=detail["base"],destination_fd=fd)
                    if label.startswith("activation-"):
                        import subprocess
                        from dataclasses import asdict
                        from io import BytesIO
                        from types import SimpleNamespace
                        import neutral_schema3_quiescent_preimage as quiescent
                        from neutral_schema3_previous_physical import PriorRunningToken
                        witness = journal._config_observation_witness(detail,original["found"]["plan_sha256"],detail["base"])
                        running = PriorRunningToken(123,"birth",456,"monitor-birth","9"*64)
                        evidence = quiescent._StoppedFoundStagedEvidence(
                            quiescent.StagedBoundRuntimeReceipt(detail["id"],"2"*64,detail["base"],
                                "5"*64,"4"*64,running,"native-managed-kernel-staged",detail["base"]),"8"*64)
                        launches = []
                        saves = []
                        def child(command, **kw):
                            borrowed = kw["pass_fds"][-1]
                            self.assertIn(borrowed,range(5,9))
                            self.assertEqual(kw["pass_fds"],(9,4,borrowed))
                            self.assertEqual(command[2:],("shared-apply-stopped-bound-physical",detail["id"],witness,f"--found-fd={borrowed}"))
                            self.assertEqual(json.loads(kw["input_data"]),asdict(proof))
                            self.assertEqual(image(),self.new)
                            cold = proof.kernel_state == "native-kernel-absent"
                            def guard(token=witness, data=kw["input_data"], *, absent=cold, policy="1\n"):
                                with (patch("sys.stdin",new=SimpleNamespace(buffer=BytesIO(data))),
                                      patch("auto_detect_owner._run",return_value=policy) as sysctl,
                                      patch("voice_live_inspect._ipfw_kernel_confirmed_absent",return_value=absent) as classifier,
                                      redirect_stdout(StringIO()) as out,redirect_stderr(StringIO())):
                                    rc=effective.main(["claim-stopped-found-launch-shell",detail["id"],token,f"--found-fd={borrowed}"])
                                if json.loads(data)["kernel_state"] == "native-kernel-absent":
                                    classifier.assert_called_once_with()
                                    sysctl.assert_not_called()
                                return rc,out.getvalue()
                            self.assertEqual(guard(token="f"*64),(69,""))
                            self.assertEqual(guard(data=json.dumps(asdict(replace(proof,verified_wan_device="wan1"))).encode()),(69,""))
                            before_guard = store.read()
                            self.assertEqual(guard(absent=False) if cold else guard(policy="0\n"),(69,""))
                            self.assertEqual(store.read(),before_guard)
                            fake = replace(proof,kernel_state="native-managed-kernel-empty" if cold else "native-kernel-absent")
                            self.assertEqual(guard(data=json.dumps(asdict(fake)).encode(),absent=True),(69,""))
                            self.assertEqual(store.read(),before_guard)
                            self.assertEqual(guard(policy="unavailable" if cold else "1\n"),(0,"stopped-bound-found-shell=claimed:"+detail["candidate"]+"\n"))
                            self.assertEqual(guard(),(69,""))
                            self.assertIs(store.read()["stopped_predecessor"]["found_launch_claimed"],True)
                            launches.append(1)
                            if label == "activation-lost-reply":
                                raise subprocess.TimeoutExpired(command,kw["budget"])
                            return subprocess.CompletedProcess(command,0,
                                b"unexpected\n" if label == "activation-foreign-reply" else b"stopped-bound-found-physical=staged\n",b"")
                        seam("neutral_schema3_quiescent_preimage._run_bound_restore_joined",side_effect=child)
                        def staged(record,**kw):
                            self.assertEqual(record,store.read())
                            self.assertIs(record["stopped_predecessor"]["found_launch_claimed"],True)
                            self.assertEqual(kw["preimage"],proof)
                            self.assertEqual(kw["config_digest"],detail["base"])
                            self.assertEqual(len(launches),1)
                            return evidence
                        staged_read = seam("neutral_schema3_quiescent_preimage._attest_stopped_found_staged_locked",side_effect=staged)
                        def save():
                            self.assertEqual(store.read()["phase"],"found-config-saving")
                            self.assertEqual(image(),self.new)
                            real_fd(fd,path,self.uid)
                            saves.append(1)
                            if label == "activation-config-lost-reply":
                                raise OSError("save reply lost")
                        def activate():
                            return destination._run_stopped_found_activation_locked(detail["id"],
                                preimage=proof,config_fd=4,config_digest=detail["base"],destination_fd=fd,
                                before_save=save if label.startswith("activation-config") else None)
                        if label in ("activation-success", "activation-config", "activation-absent-kernel"):
                            record,result = activate()
                            self.assertEqual(record,store.read())
                            self.assertEqual(result,evidence)
                            if label in ("activation-success", "activation-absent-kernel"):
                                staged_read.assert_called_once()
                        elif label == "activation-config-lost-reply":
                            with self.assertRaisesRegex(OSError,"save reply lost"):
                                activate()
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                activate()
                            staged_read.assert_not_called()
                        self.assertEqual(len(launches),1)
                        self.assertEqual(store.read()["phase"],"found-config-saving" if label.startswith("activation-config") else "found-files-written")
                        self.assertIs(store.read()["stopped_predecessor"]["found_launch_claimed"],True)
                        self.assertEqual(journal._read_stopped_found_preimage(store.read()),proof)
                        self.assertFalse(store.advisory()["safe_to_mutate"])
                        self.assertEqual(image(),self.new)
                        with self.assertRaises((ValueError,RuntimeError)):
                            activate()
                        self.assertEqual(len(launches),1)
                        self.assertEqual(len(saves),1 if label.startswith("activation-config") else 0)
                        continue
                    if label == "prefix-restore":
                        # A restore-only observation must never be accepted by
                        # the original forward file writer, even with exact pins.
                        restore_bound = destination._StoppedFoundRestoreFileWitness(
                            store,original,lambda:True,config_fd=4,
                            config_digest=detail["base"],destination_fd=fd)
                        self.assertTrue(restore_bound(original))
                        with self.assertRaisesRegex(SharedOperationError,"cannot advance forward"):
                            store.advance_found_files("found-files-writing",detail,raw,
                                lambda *_:True,bound_attest=restore_bound)
                        self.assertEqual(store.read(),original)
                        self.assertEqual(snapshot(),before)
                    if label == "proof-drift":
                        observer.return_value = replace(proof,verified_wan_device="wan1")
                        with self.assertRaisesRegex(DestinationRefused,"owner_changed"):
                            write()
                        self.assertEqual(store.read(),original)
                        self.assertEqual({n:(p.read_bytes(),destination._target_identity(p.stat()))
                                          for n,p in self.targets.items()},before)
                        continue
                    if label in ("post-wal-drift", "post-inode-drift"):
                        # Inject a foreign change at the last postimage observation.
                        # No successful receipt or terminal WAL is admissible.
                        calls = []
                        def changed_post(*args, **kwargs):
                            calls.append(1)
                            if len(calls) == 2 and label == "post-inode-drift":
                                path = self.targets["user"]
                                substitute = self.root / "foreign-post"
                                substitute.write_bytes(path.read_bytes())
                                os.replace(substitute, path)
                            result = real_after(*args, uid=self.uid)
                            if len(calls) == 2 and label == "post-wal-drift":
                                current = store.read()
                                store._persist_record({**current, "stopped_predecessor": {
                                    **current["stopped_predecessor"], "found_preimage_sha256": "f"*64}})
                            return result
                        with patch.object(destination, "_attest_found_after_locked", side_effect=changed_post):
                            with self.assertRaisesRegex(DestinationRefused,
                                    "postimage_refused|postimage_changed|foreign_found_source_image"):
                                write()
                        self.assertEqual(len(calls), 2)
                        self.assertEqual(store.read()["phase"], "found-files-written")
                        self.assertFalse(store.advisory()["safe_to_mutate"])
                        self.assertEqual({n:p.read_text() for n,p in self.targets.items()}, self.new)
                        self.assertEqual(store.read()["stopped_predecessor"]["found_preimage_sha256"],
                            "f"*64 if label == "post-wal-drift" else marker["found_preimage_sha256"])
                        continue
                    if label in ("before-rename","after-rename"):
                        def fault(src,dst):
                            if Path(dst) != self.targets["user"]:
                                return real_replace(src,dst)
                            if label == "after-rename":
                                real_replace(src,dst)
                            raise OSError("joined rename fault")
                        with patch.object(destination.os,"replace",side_effect=fault):
                            with self.assertRaisesRegex(OSError,"joined rename fault"):
                                write()
                        self.assertEqual(store.read()["phase"],"found-files-writing")
                    elif label == "link-lost-missing-auto":
                        def fault(src, dst, *args, **kwargs):
                            result = real_link(src, dst, *args, **kwargs)
                            if Path(dst) == self.targets["auto"]:
                                raise OSError("joined link acknowledgement lost")
                            return result
                        with patch.object(destination.os, "link", side_effect=fault):
                            with self.assertRaisesRegex(OSError, "joined link acknowledgement lost"):
                                write()
                        self.assertEqual(store.read()["phase"], "found-files-writing")
                        self.assertEqual(image(), self.new)
                    elif label in ("success", "success-missing-auto", "unlink-lost-missing-auto",
                                   "rollback-rename-lost", "wan-lost-restore") or label.startswith("claim"):
                        self.assertEqual(write()["journal_phase"],"found-files-written")
                        self.assertEqual({n:p.read_text() for n,p in self.targets.items()},self.new)
                    if label.startswith("claim"):
                        def claim():
                            return destination._claim_stopped_found_prelaunch_locked(detail["id"],
                                config_fd=4,config_digest=detail["base"],destination_fd=fd)
                        written = store.read()
                        wal = store.root / "operation.json"
                        before_wal = wal.read_bytes(), wal.stat().st_ino
                        if label == "claim-file-drift":
                            path = self.targets["user"]
                            foreign = self.root / "claim-foreign"
                            foreign.write_bytes(path.read_bytes())
                            os.replace(foreign,path)
                        if label == "claim-proof-drift":
                            observer.return_value = replace(proof,verified_wan_device="wan1")
                        exact = {n:(p.read_bytes(),destination._target_identity(p.stat()))
                                 for n,p in self.targets.items()}
                        if label in ("claim-file-drift", "claim-proof-drift"):
                            with self.assertRaises((DestinationRefused,SharedOperationError)):
                                claim()
                            self.assertEqual((wal.read_bytes(),wal.stat().st_ino),before_wal)
                            self.assertEqual(store.read(),written)
                            self.assertEqual({n:(p.read_bytes(),destination._target_identity(p.stat()))
                                              for n,p in self.targets.items()},exact)
                            continue
                        expected_claim = {**written,"stopped_predecessor":{
                            **marker,"found_launch_claimed":True}}
                        if label == "claim-lost-reply":
                            persist = store._persist_record
                            def lost(record):
                                result = persist(record)
                                if record == expected_claim:
                                    raise OSError("claim acknowledgement lost")
                                return result
                            with patch.object(store,"_persist_record",side_effect=lost):
                                with self.assertRaisesRegex(OSError,"claim acknowledgement lost"):
                                    claim()
                        elif label.startswith("claim-post-"):
                            persist = store._persist_record
                            def drift(record):
                                result = persist(record)
                                if record == expected_claim:
                                    if label == "claim-post-file-drift":
                                        target = self.targets["user"]
                                        substitute = self.root / "foreign-post-claim"
                                        substitute.write_bytes(target.read_bytes())
                                        os.replace(substitute, target)
                                    elif label == "claim-post-proof-drift":
                                        observer.return_value = replace(proof, verified_wan_device="wan1")
                                    else:
                                        persist({**record, "stopped_predecessor": {
                                            **record["stopped_predecessor"],
                                            "found_preimage_sha256": "f"*64}})
                                return result
                            with patch.object(store,"_persist_record",side_effect=drift):
                                with self.assertRaises((DestinationRefused, SharedOperationError)):
                                    claim()
                            current = store.read()
                            self.assertEqual(current["phase"], "found-files-written")
                            self.assertIs(current["stopped_predecessor"]["found_launch_claimed"], True)
                            self.assertFalse(store.advisory()["safe_to_mutate"])
                            self.assertEqual(image(), self.new)
                            if label == "claim-post-file-drift":
                                self.assertNotEqual(snapshot()["user"][1], exact["user"][1])
                            if label == "claim-post-owner-drift":
                                self.assertEqual(current["stopped_predecessor"]["found_preimage_sha256"], "f"*64)
                            else:
                                self.assertEqual(current, expected_claim)
                            captured = (wal.read_bytes(), wal.stat().st_ino, snapshot())
                            with self.assertRaises((DestinationRefused, SharedOperationError)):
                                claim()
                            self.assertEqual((wal.read_bytes(), wal.stat().st_ino, snapshot()), captured)
                            continue
                        else:
                            self.assertEqual(claim(),expected_claim)
                        self.assertEqual(store.read(),expected_claim)
                        claimed_wal = wal.read_bytes(),wal.stat().st_ino
                        with self.assertRaises((DestinationRefused,SharedOperationError)):
                            claim()
                        self.assertEqual((wal.read_bytes(),wal.stat().st_ino),claimed_wal)
                        self.assertEqual({n:(p.read_bytes(),destination._target_identity(p.stat()))
                                          for n,p in self.targets.items()},exact)
                        self.assertFalse(store.advisory()["safe_to_mutate"])
                        self.assertIsNone(journal.committed_owner(expected_claim))
                        with patch.object(journal,"SharedApplyOperation",return_value=store):
                            self.assertFalse(journal.native_lifecycle_gate("common-recover-activating")["safe_to_mutate"])
                            for command in ("inspect","found-pending"):
                                with redirect_stdout(StringIO()) as out,redirect_stderr(StringIO()):
                                    self.assertNotEqual(journal.main(["journal",command]),0)
                                self.assertEqual(out.getvalue(),"")
                        with self.assertRaises(SharedOperationError):
                            store._claim_stopped_found_launch(expected_claim,raw,bound_attest=lambda _:True)
                        self.assertEqual((wal.read_bytes(),wal.stat().st_ino),claimed_wal)
                        if label == "claim-staged" or label.startswith("claim-config"):
                            # The joined post-activation reader must preserve the WAL
                            # and borrow the original real P2. Native process/IPFW
                            # observations are seams, not installed acceptance.
                            import neutral_schema3_quiescent_preimage as quiescent
                            from neutral_schema3_previous_physical import PriorRunningToken
                            from types import SimpleNamespace
                            from shared_apply_seal import _stat
                            active = self.root / (label+"-staged-runtime")
                            backup = active.with_name("runtime-v2-backups") / (active.name+"-"+detail["id"])
                            active.mkdir(); backup.mkdir(parents=True,exist_ok=True)
                            manifest = {"rule_base":19000,"rule_max":19099,"rules":{},"tables":{}}
                            process = PriorRunningToken(123,"birth",456,"monitor-birth","9"*64)
                            seam("sys.platform",new="freebsd15")
                            seam("neutral_schema3_quiescent_preimage.os.geteuid",return_value=0)
                            seam("neutral_schema3_quiescent_preimage.SharedApplyOperation",return_value=store)
                            seam("neutral_schema3_quiescent_preimage.require_lifecycle_lock")
                            seam("auto_detect_original_lock_handoff.assert_inherited_config_fd")
                            seam("neutral_schema3_quiescent_preimage.COMMON_ACTIVE",new=active)
                            seam("neutral_root_stage._verify_original_pinned_root",side_effect=lambda **kw:
                                 json.dumps({"schema":1,"generation":kw["detail"]["id"],
                                 "service":{"enabled":True,"target_mode":"list"}}).encode())
                            seam("neutral_root_stage._original_plan_matches",return_value=True)
                            seam("shared_apply_seal._stat",side_effect=lambda p,uid,**kw:_stat(p,self.uid,**kw))
                            tree = seam("neutral_schema3_quiescent_preimage._full_prior_tree",
                                 side_effect=lambda w,target,uid:"4"*64 if target==backup else "5"*64)
                            seam("neutral_schema3_quiescent_preimage.inspect_inert_release",return_value="inactive")
                            seam("neutral_schema3_quiescent_preimage._safe_empty_directory")
                            seam("neutral_schema3_quiescent_preimage.shared_release_manifest",return_value=manifest)
                            seam("neutral_schema3_quiescent_preimage.FreeBSDIPFWAdapter",return_value=SimpleNamespace())
                            kernel = seam("voice_firewall_transaction.verify_staged_state")
                            native = seam("neutral_schema3_previous_physical._running_native",return_value=process)
                            executable = seam("neutral_schema3_quiescent_preimage._first_running_digest",return_value="8"*64)
                            xml = seam("neutral_shared_apply_source_gate._read",return_value=b"original xml")
                            cfg = seam("neutral_shared_apply_source_gate.transferred_saved_config_fd4",return_value=(b"xml",(1,2),None))
                            wan = seam("neutral_schema3_quiescent_preimage._sealed_candidate_wan",return_value="wan0")
                            seam("neutral_schema3_quiescent_preimage._require_candidate_wan_address")
                            args = dict(preimage=proof,config_fd=4,config_digest=detail["base"])
                            def staged(**kwargs):
                                return quiescent._attest_stopped_found_staged_locked(expected_claim,
                                    **(args | {"destination_fd":fd} | kwargs))
                            def refused(**kwargs):
                                with self.assertRaises((ValueError,RuntimeError)):
                                    staged(**kwargs)
                            with self.assertRaises(quiescent.QuiescentPreimageRefused):
                                quiescent.attest_bound_quiescent_staged_under_fd9(expected_claim,**args)
                            result = staged()
                            self.assertEqual(result.authorization,"NONE")
                            self.assertEqual(result.runtime.running,process)
                            self.assertEqual(result.runtime.backup_sha256,"4"*64)
                            self.assertEqual(result.running_sha256,"8"*64)
                            self.assertEqual(result.runtime.kernel_state,"native-managed-kernel-staged")
                            if label.startswith("claim-config"):
                                base_xml = b"original xml"
                                candidate_xml = base_xml if detail["base"] == detail["candidate"] else b"candidate xml"
                                saved_xml = [base_xml]
                                xml.side_effect=lambda path,*a: candidate_xml if Path(path).parent.name==detail["id"] else base_xml
                                def read_saved(expected, config_fd):
                                    if expected != saved_xml[0] or config_fd != 4:
                                        raise ValueError("Config image mismatch")
                                    return (saved_xml[0],(1,2),None)
                                cfg.side_effect=read_saved
                                base_witness = journal._config_observation_witness(detail,
                                    expected_claim["found"]["plan_sha256"], detail["base"])
                                saved_witness = journal._config_observation_witness(detail,
                                    expected_claim["found"]["plan_sha256"], detail["candidate"])
                                args = dict(preimage=proof,config_fd=4,destination_fd=fd)
                                def begin(witness=base_witness):
                                    return destination._begin_stopped_found_config_locked(detail["id"],
                                        witness, expected_receipt=result, **args)
                                def finish(witness=saved_witness, **kw):
                                    if label != "claim-config" or witness != saved_witness:
                                        return destination._finish_stopped_found_config_locked(detail["id"],
                                            witness, **args, **kw)
                                    # The original PHP child has exited before
                                    # Config is relocked. Simulate that P2 gap
                                    # using real kernel locks, not a second fake lock.
                                    import fcntl
                                    from contextlib import contextmanager
                                    real_lock = destination.exclusive_destination_lock
                                    @contextmanager
                                    def new_lock(p,uid,**opts):
                                        with real_lock(p,self.uid,**opts) as inherited:
                                            # Native FD4/FD9 are occupied; the local
                                            # Config/FD9 seam leaves those slots free.
                                            other = fcntl.fcntl(inherited,fcntl.F_DUPFD_CLOEXEC,10)
                                            try:
                                                yield other
                                            finally:
                                                os.close(other)
                                    action = "confirm" if kw.get("confirm_in_flight") else "finish"
                                    fcntl.flock(fd,fcntl.LOCK_UN)
                                    try:
                                        with patch.object(effective,"AUTO_LOCK",path), \
                                             patch.object(effective,"exclusive_destination_lock",side_effect=new_lock):
                                            # Actual new child selector and retained WAL readback.
                                            reply = effective._continue_native_stopped_found_locked(detail["id"],
                                                detail["candidate"],config_fd=4,action=action)
                                            self.assertEqual(reply,{"result": "found-config-saved" if action=="confirm"
                                                else "committed","mode":"1"})
                                            return store.read()
                                    finally:
                                        fcntl.flock(fd,fcntl.LOCK_EX | fcntl.LOCK_NB)
                                seam("neutral_schema3_saved_wan_preimage._native_wan_locked",return_value="wan0")
                                seam("voice_firewall_transaction.plan_postcommit_cleanup",return_value=[])
                                seam("voice_firewall_transaction.verify_prior_state")
                                cleanup = seam("voice_firewall_transaction.cleanup_committed")
                                seam("voice_ipfw_adapter.FreeBSDIPFWAdapter",return_value=SimpleNamespace())
                                seam("voice_ipfw_adapter.shared_release_manifest",return_value=manifest)
                                sync = os.fsync
                                seam("auto_detect_destination_commit.os.fsync",side_effect=lambda n: None if n==4 else sync(n))
                                if base_witness != saved_witness:
                                    with self.assertRaises((DestinationRefused,SharedOperationError,effective.EffectiveKnownRefused)):
                                        begin(saved_witness)
                                if label == "claim-config-lost-intent":
                                    persist = store._persist_record
                                    def lose_intent(record):
                                        value = persist(record)
                                        if record["phase"] == "found-config-saving":
                                            raise OSError("save intent reply lost")
                                        return value
                                    with patch.object(store,"_persist_record",side_effect=lose_intent):
                                        with self.assertRaisesRegex(OSError,"save intent reply lost"):
                                            begin()
                                    saving = store.read()
                                else:
                                    saving = begin()
                                self.assertEqual(saving["phase"],"found-config-saving")
                                self.assertEqual(saving["found"],expected_claim["found"])
                                self.assertIn("activated_sha256",saving["stopped_predecessor"])
                                self.assertFalse(store.advisory()["safe_to_mutate"])
                                for call in (begin,finish,lambda:store.record_found_rollback(saving,raw)):
                                    with self.assertRaises((DestinationRefused,SharedOperationError,effective.EffectiveKnownRefused)):
                                        call()
                                self.assertEqual(store.read(),saving)
                                cleanup.assert_not_called()
                                if label.startswith("claim-config-rollback"):
                                    from voice_firewall_transaction import VoiceFirewallError
                                    child, monitor, daemon = (active / n for n in ("child.pid", "monitor.pid", "daemon.pid"))
                                    seam("neutral_schema3_quiescent_preimage.CHILD_PID",new=child)
                                    seam("neutral_schema3_quiescent_preimage.MONITOR_PID",new=monitor)
                                    seam("neutral_schema3_quiescent_preimage.DAEMON_PID",new=daemon)
                                    child.touch(); monitor.touch()
                                    empty = seam("neutral_schema3_quiescent_preimage._empty_kernel",side_effect=VoiceFirewallError("staged"))
                                    seam("neutral_schema3_quiescent_preimage._zero_processes")
                                    def recover():
                                        return quiescent._attest_stopped_found_rollback_locked(saving,
                                            preimage=proof,config_fd=4,config_digest=detail["base"],destination_fd=fd)
                                    if label.endswith("equal"):
                                        with self.assertRaises((ValueError,RuntimeError)):
                                            recover()
                                        self.assertEqual(store.read(),saving)
                                        continue
                                    self.assertEqual(recover().runtime.running,process)
                                    executable.return_value="7"*64
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        recover()
                                    executable.return_value="8"*64
                                    saved_xml[0]=candidate_xml
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        recover()
                                    saved_xml[0]=base_xml
                                    child.unlink(); monitor.unlink()
                                    empty.side_effect=None; empty.return_value="native-managed-kernel-empty"
                                    self.assertIsNone(recover().runtime.running)
                                    self.assertEqual(store.read(),saving)
                                    continue
                                if label == "claim-config-lost-intent":
                                    # No Config call was authorised by a lost intent reply.
                                    self.assertEqual(store.read(),saving)
                                    continue
                                if base_xml != candidate_xml:
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        finish(confirm_in_flight=True,confirm_only=True)
                                    self.assertEqual(store.read(),saving)
                                saved_xml[0]=candidate_xml
                                executable.return_value="7"*64
                                with self.assertRaises((ValueError,RuntimeError)):
                                    finish(confirm_in_flight=True,confirm_only=True)
                                self.assertEqual(store.read(),saving)
                                executable.return_value="8"*64
                                cfg.side_effect=ValueError("saved Config identity refused")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    finish(confirm_in_flight=True,confirm_only=True)
                                self.assertEqual(store.read(),saving)
                                cfg.side_effect=read_saved
                                if label == "claim-config-lost-saved":
                                    persist = store._persist_record
                                    def lose_saved(record):
                                        value = persist(record)
                                        if record["phase"] == "found-config-saved":
                                            raise OSError("saved reply lost")
                                        return value
                                    with patch.object(store,"_persist_record",side_effect=lose_saved):
                                        with self.assertRaisesRegex(OSError,"saved reply lost"):
                                            finish(confirm_in_flight=True,confirm_only=True)
                                    saved = store.read()
                                else:
                                    saved = finish(confirm_in_flight=True,confirm_only=True)
                                self.assertEqual(saved["phase"],"found-config-saved")
                                cleanup.assert_not_called()
                                self.assertEqual(store.read(),saved)
                                self.assertFalse(store.advisory()["safe_to_mutate"])
                                if label == "claim-config-cleanup-retry":
                                    cleanup.side_effect=OSError("cleanup reply lost")
                                    with self.assertRaisesRegex(OSError,"cleanup reply lost"):
                                        finish()
                                    self.assertEqual(store.read(),saved)
                                    cleanup.side_effect=None
                                    cleanup.reset_mock()
                                committed = finish()
                                self.assertEqual(committed["phase"],"committed")
                                self.assertNotIn("found",committed)
                                self.assertNotIn("stopped_predecessor",committed)
                                self.assertEqual(store.read(),committed)
                                cleanup.assert_called_once()
                                self.assertEqual(cleanup.call_args.args[1], {"rule_base":19000,"rule_max":19099,"rules":{},"tables":{}})
                                self.assertEqual(cleanup.call_args.args[2],manifest)
                                self.assertEqual(image(),self.new)
                                with self.assertRaises((DestinationRefused,SharedOperationError,effective.EffectiveKnownRefused)):
                                    finish()
                                cleanup.assert_called_once()
                                continue
                            # Rollback must prove the same claimed candidate even
                            # after WAN IP loss. Reuse the native owner readers:
                            # complete supervisor, engine-only, or proven absence.
                            from neutral_schema3_previous_physical import CandidateEngineOnlyToken
                            from voice_firewall_transaction import VoiceFirewallError
                            child, monitor, daemon = (active / n for n in ("child.pid", "monitor.pid", "daemon.pid"))
                            engine_only = CandidateEngineOnlyToken(123,"birth","9"*64)
                            def rollback(**kwargs):
                                return quiescent._attest_stopped_found_rollback_locked(expected_claim,
                                    **(args | {"destination_fd":fd} | kwargs))
                            with ExitStack() as rollback_stack:
                                def mock(name, **kwargs):
                                    return rollback_stack.enter_context(patch(name, **kwargs))
                                mock("neutral_schema3_quiescent_preimage.CHILD_PID",new=child)
                                mock("neutral_schema3_quiescent_preimage.MONITOR_PID",new=monitor)
                                mock("neutral_schema3_quiescent_preimage.DAEMON_PID",new=daemon)
                                address = mock("neutral_schema3_quiescent_preimage._require_candidate_wan_address",
                                    side_effect=quiescent.QuiescentPreimageRefused("no address"))
                                empty = mock("neutral_schema3_quiescent_preimage._empty_kernel",
                                    side_effect=VoiceFirewallError("staged"))
                                quiet = mock("neutral_schema3_quiescent_preimage._zero_processes")
                                partial = mock("neutral_schema3_previous_physical._running_native_engine_only",
                                    return_value=engine_only)
                                engine = mock("neutral_shared_apply_source_gate._s10_native_bound_engine_readback",
                                    return_value={"engine_sha256":"e"*64})
                                vnode = mock("neutral_schema3_previous_physical._running_executable_identity",
                                    return_value=(1,2,"e"*64))
                                child.touch(); monitor.touch(); daemon.touch()
                                result = rollback()
                                self.assertIs(type(result),quiescent._StoppedFoundRollbackEvidence)
                                self.assertEqual((result.authorization,result.runtime.running,
                                    result.runtime.kernel_state,result.process_identity),
                                    ("NONE",process,"native-managed-kernel-staged","8"*64))
                                address.assert_not_called()
                                # Exercise the actual guard's native readback and
                                # bounded inherited preimage input (not a token).
                                from dataclasses import asdict
                                from io import BytesIO
                                import fcntl
                                borrowed = fd if 5 <= fd <= 8 else fcntl.fcntl(fd,fcntl.F_DUPFD_CLOEXEC,5)
                                try:
                                    self.assertIn(borrowed,range(5,9))
                                    wire=json.dumps(asdict(proof)).encode()
                                    witness=journal._config_observation_witness(detail,expected_claim["found"]["plan_sha256"],detail["base"])
                                    def guard(data=wire, token=witness):
                                        with (patch("sys.stdin",new=SimpleNamespace(buffer=BytesIO(data))),
                                              patch("auto_detect_owner._run",return_value="1\n"),
                                              redirect_stdout(StringIO()) as out,redirect_stderr(StringIO())):
                                            rc=effective.main(["guard-stopped-found-quiesce-shell",detail["id"],token,f"--found-fd={borrowed}"])
                                        return rc,out.getvalue()
                                    self.assertEqual(guard(),(0,"stopped-bound-found-quiesce=staged:running\n"))
                                    self.assertEqual(guard(token="f"*64),(69,""))
                                    self.assertEqual(guard(json.dumps(asdict(replace(proof,verified_wan_device="wan1"))).encode()),(69,""))
                                    self.assertEqual(guard(b"x"*4097),(69,""))
                                finally:
                                    if borrowed!=fd: os.close(borrowed)
                                refused() # The same missing address still blocks forward readback.
                                native.side_effect=ValueError("foreign supervised owner")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                native.side_effect=None
                                partial.assert_not_called()
                                child.unlink()
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                child.touch()
                                monitor.unlink(); daemon.unlink()
                                result = rollback()
                                self.assertEqual((result.runtime.running,result.process_identity),
                                    (engine_only,(1,2,"e"*64)))
                                partial.side_effect=ValueError("foreign child")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                partial.side_effect=None
                                vnode.side_effect=ValueError("foreign executable")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                vnode.side_effect=None
                                child.unlink()
                                result = rollback()
                                self.assertEqual((result.runtime.running,result.runtime.kernel_state,
                                    result.process_identity),(None,"native-managed-kernel-staged",None))
                                empty.side_effect=None; empty.return_value="native-managed-kernel-empty"
                                result = rollback()
                                self.assertEqual((result.runtime.running,result.runtime.kernel_state,
                                    result.process_identity),(None,"native-managed-kernel-empty",None))
                                quiet.assert_called()
                                quiet.side_effect=ValueError("orphan process")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                quiet.side_effect=None
                                empty.side_effect=VoiceFirewallError("foreign kernel")
                                kernel.side_effect=VoiceFirewallError("not staged")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                kernel.side_effect=None
                                wan.return_value="wan1"
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback()
                                wan.return_value="wan0"
                                with self.assertRaises((ValueError,RuntimeError)):
                                    rollback(destination_fd=4)
                                self.assertEqual(store.read(),expected_claim)
                                self.assertEqual((wal.read_bytes(),wal.stat().st_ino),claimed_wal)
                            refused(destination_fd=4)
                            wrong_fd=os.open(path,os.O_RDONLY)
                            try:
                                refused(destination_fd=wrong_fd)
                            finally:
                                os.close(wrong_fd)
                            refused(preimage=replace(proof,verified_wan_device="wan1"))
                            refused(config_digest=detail["candidate"])
                            wan.return_value="wan1"; refused(); wan.return_value="wan0"
                            cfg.side_effect=ValueError("saved config changed"); refused(); cfg.side_effect=None
                            native.side_effect=ValueError("no process"); refused(); native.side_effect=None
                            kernel.side_effect=ValueError("kernel changed"); refused(); kernel.side_effect=None
                            tree.side_effect=lambda w,target,uid:"3"*64; refused()
                            tree.side_effect=lambda w,target,uid:"4"*64 if target==backup else "5"*64
                            executable.side_effect=["8"*64,"7"*64]; refused(); executable.side_effect=None
                            residue=active.parent/("."+active.name+".old.foreign")
                            residue.mkdir(); refused(); residue.rmdir()
                            def drift(*a,**kw):
                                foreign=self.root/"staged-foreign-post"
                                foreign.write_bytes(self.targets["user"].read_bytes())
                                os.replace(foreign,self.targets["user"])
                            kernel.side_effect=drift
                            refused()
                            kernel.side_effect=None
                            refused()
                            self.assertEqual(store.read(),expected_claim)
                            self.assertEqual((wal.read_bytes(),wal.stat().st_ino),claimed_wal)
                            self.assertFalse(store.advisory()["safe_to_mutate"])
                            continue
                        # A consumed attempt alone is NOT proof of a launch. A
                        # changed physical owner cannot enter the inert rollback.
                        observer.return_value = replace(proof,verified_wan_device="wan1")
                        with self.assertRaisesRegex(DestinationRefused,"owner_changed"):
                            restore()
                        self.assertEqual((wal.read_bytes(),wal.stat().st_ino),claimed_wal)
                        observer.return_value = proof
                        marker = expected_claim["stopped_predecessor"]
                        for wrong in (False, 1, None):
                            with self.assertRaises(SharedOperationError):
                                journal._validate_record({**expected_claim,"stopped_predecessor":{
                                    **marker,"found_launch_claimed":wrong}})
                        with self.assertRaises(SharedOperationError):
                            journal._validate_record({**original,"stopped_predecessor":marker})
                        if label.startswith("claim-installed"):
                            import neutral_schema3_quiescent_preimage as quiescent
                            import subprocess
                            from neutral_schema3_quiescent_preimage import _StoppedFoundInstalledTreeEvidence
                            active = self.root / (label+"-runtime-v2")
                            # Production paths are fixed; the fixture redirects only those paths.
                            backup = active.with_name("runtime-v2-backups") / (active.name+"-"+detail["id"])
                            active.mkdir(); backup.mkdir(parents=True,exist_ok=True)
                            (active / "image").write_bytes(b"new")
                            (backup / "image").write_bytes(b"old")
                            old_inode = (backup / "image").stat().st_ino
                            evidence = _StoppedFoundInstalledTreeEvidence(proof,"5"*64)
                            joined_live = label.startswith("claim-installed-live")
                            live = [joined_live]
                            quiesced = []
                            if joined_live:
                                from neutral_schema3_quiescent_preimage import StagedBoundRuntimeReceipt,_StoppedFoundRollbackEvidence
                                from neutral_schema3_previous_physical import PriorRunningToken
                                from dataclasses import asdict
                                running=PriorRunningToken(123,"birth",456,"monitor-birth","9"*64)
                                def observe_candidate(current, *, preimage, config_fd,config_digest,destination_fd):
                                    self.assertEqual(current,store.read())
                                    self.assertEqual(preimage,proof)
                                    self.assertEqual((config_fd,config_digest),(4,detail["base"]))
                                    real_fd(destination_fd,path,self.uid)
                                    return _StoppedFoundRollbackEvidence(StagedBoundRuntimeReceipt(detail["id"],
                                        "2"*64,detail["base"],"5"*64,"4"*64,running if live[0] else None,
                                        "native-managed-kernel-staged" if live[0] else "native-managed-kernel-empty",
                                        detail["base"]),"8"*64 if live[0] else None)
                                seam("neutral_schema3_quiescent_preimage._attest_stopped_found_rollback_locked",side_effect=observe_candidate)
                            if label.startswith("claim-installed-live-config"):
                                from neutral_schema3_quiescent_preimage import _StoppedFoundStagedEvidence
                                staged_evidence = _StoppedFoundStagedEvidence(StagedBoundRuntimeReceipt(detail["id"],
                                    "2"*64,detail["base"],"5"*64,"4"*64,running,
                                    "native-managed-kernel-staged",detail["base"]),"8"*64)
                                seam("neutral_schema3_quiescent_preimage._attest_stopped_found_staged_locked",return_value=staged_evidence)
                                witness = journal._config_observation_witness(detail,expected_claim["found"]["plan_sha256"],detail["base"])
                                expected_claim = destination._begin_stopped_found_config_locked(detail["id"],witness,
                                    preimage=proof,config_fd=4,destination_fd=fd,expected_receipt=staged_evidence)
                                self.assertEqual(expected_claim["phase"],"found-config-saving")
                            def observe_installed(current, **kw):
                                self.assertEqual(current,store.read())
                                if (live[0] or (active / "image").read_bytes() != b"new" or
                                        not backup.exists() or (backup / "image").read_bytes() != b"old"):
                                    raise ValueError("foreign tree")
                                return evidence
                            def observe_inert(current, **kw):
                                if backup.exists() or (active / "image").read_bytes() != b"old":
                                    raise ValueError("not original tree")
                                return proof
                            observer.side_effect = observe_inert
                            seam("neutral_schema3_quiescent_preimage.COMMON_ACTIVE",new=active)
                            seam("neutral_schema3_quiescent_preimage.SCRIPT",new=BACKEND.parent)
                            seam("neutral_schema3_quiescent_preimage._attest_stopped_found_installed_tree_locked",
                                 side_effect=observe_installed)
                            # New intent reader is not mocked in the pre-fix run if absent;
                            # the test must fail at the missing transaction entrypoint.
                            if hasattr(quiescent,"_attest_stopped_found_installed_restore_intent_locked"):
                                seam("neutral_schema3_quiescent_preimage._attest_stopped_found_installed_restore_intent_locked",
                                     side_effect=observe_installed)
                            children=[]
                            real_child=quiescent._run_bound_restore_joined
                            def child(command, *, pass_fds, **kw):
                                self.assertEqual(pass_fds[:2],(9,4))
                                real_fd(pass_fds[2],path,self.uid)
                                if joined_live and command[2]=="shared-apply-stopped-bound-restore-physical":
                                    self.assertEqual(store.read(),expected_claim)
                                    self.assertEqual(json.loads(kw["input_data"]),asdict(proof))
                                    self.assertEqual(command[-1],f"--found-quiesce-fd={pass_fds[2]}")
                                    self.assertEqual(image(),self.new)
                                    self.assertTrue(live[0]);quiesced.append(command)
                                    if label!="claim-installed-live-drift": live[0]=False
                                    if label in ("claim-installed-live-lost-quiesce", "claim-installed-live-config-lost"):
                                        raise subprocess.TimeoutExpired(command,kw["budget"])
                                    return subprocess.CompletedProcess(command,0,b"stopped-bound-found-physical=quiescent\n",b"")
                                self.assertEqual(store.read()["phase"],"found-restoring")
                                self.assertEqual(store.read()["found"]["restoring"],{})
                                self.assertEqual(store.read()["stopped_predecessor"],expected_claim["stopped_predecessor"])
                                self.assertEqual({n:p.read_text() for n,p in self.targets.items()},self.new)
                                children.append(command)
                                # Real original atomic shell; native FD9/Config seams are
                                # substituted, but the original disposable P2 stays borrowed.
                                result=real_child(command,pass_fds=(pass_fds[2],),**kw)
                                if label in ("claim-installed-lost-reply", "claim-installed-missing-auto-lost-reply"):
                                    raise subprocess.TimeoutExpired(command,kw["budget"])
                                return result
                            seam("neutral_schema3_quiescent_preimage._run_bound_restore_joined",side_effect=child)
                            def restore_installed():
                                if joined_live:
                                    return destination._restore_stopped_found_candidate_locked(detail["id"],preimage=proof,
                                        config_fd=4,config_digest=detail["base"],destination_fd=fd)
                                return destination._restore_stopped_found_installed_locked(detail["id"],
                                    config_fd=4,config_digest=detail["base"],destination_fd=fd)
                            if label in ("claim-installed-live-lost-quiesce","claim-installed-live-drift", "claim-installed-live-config-lost"):
                                with self.assertRaises((ValueError,RuntimeError)):
                                    restore_installed()
                                self.assertEqual(store.read(),expected_claim)
                                self.assertEqual(image(),self.new)
                                self.assertEqual(len(children),0)
                                self.assertEqual(len(quiesced),1)
                                if label=="claim-installed-live-drift":
                                    self.assertTrue(live[0]); continue
                                # Fresh exact observation sees quiet candidate;
                                # no repeated physical action after lost reply.
                            if label=="claim-installed-foreign-post":
                                foreign=self.root / "foreign-installed-post"
                                foreign.write_bytes(self.targets["user"].read_bytes())
                                os.replace(foreign,self.targets["user"])
                            if label=="claim-installed-foreign-tree":
                                (backup / "image").write_bytes(b"foreign")
                            if label in ("claim-installed-foreign-post","claim-installed-foreign-tree"):
                                with self.assertRaises((ValueError,RuntimeError)):
                                    restore_installed()
                                self.assertEqual(store.read(),expected_claim)
                                self.assertEqual(children,[])
                                self.assertEqual((active / "image").read_bytes(),b"new")
                                continue
                            if label=="claim-installed-intent-lost":
                                persist=store._persist_record
                                def lost_intent(record):
                                    value=persist(record)
                                    if record["phase"]=="found-restoring":
                                        raise OSError("restore intent lost")
                                    return value
                                with patch.object(store,"_persist_record",side_effect=lost_intent):
                                    with self.assertRaisesRegex(OSError,"restore intent lost"):
                                        restore_installed()
                                self.assertEqual(store.read()["phase"],"found-restoring")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    restore_installed()
                                self.assertEqual(children,[])
                                self.assertEqual((active / "image").read_bytes(),b"new")
                                continue
                            if label in ("claim-installed-lost-reply", "claim-installed-missing-auto-lost-reply"):
                                with self.assertRaises((ValueError,RuntimeError)):
                                    restore_installed()
                                self.assertEqual(store.read()["phase"],"found-restoring")
                                self.assertEqual({n:p.read_text() for n,p in self.targets.items()},self.new)
                            terminal=restore_installed()
                            self.assertEqual(terminal["phase"],"restored")
                            self.assertEqual(journal.committed_owner(terminal),prior)
                            self.assertEqual(image(), expected_old)
                            self.assertEqual((active / "image").read_bytes(),b"old")
                            self.assertEqual((active / "image").stat().st_ino,old_inode)
                            self.assertFalse(backup.exists())
                            self.assertEqual(len(children),1)
                            if joined_live: self.assertEqual(len(quiesced),1)
                            if missing:
                                self.assertFalse(self.targets["auto"].exists())
                                self.assertFalse(self.targets["auto"].is_symlink())
                                self.assertFalse(any(p.name.startswith((".auto-hostlist-", ".auto-detect-"))
                                                     for parent in {self.root, self.targets["auto"].parent}
                                                     for p in parent.iterdir()))
                            continue
                    pending = store.read()
                    self.assertEqual(pending["stopped_predecessor"],marker)
                    self.assertFalse(store.advisory()["safe_to_mutate"])
                    self.assertEqual(journal._stopped_found_prepared_image(pending),prepared)
                    with self.assertRaises(SharedOperationError):
                        store.advance_found_config("found-config-saving",detail,raw,lambda *_:True,
                                                   bound_attest=lambda _:True)
                    with self.assertRaisesRegex(DestinationRefused,"rollback_phase_refused"):
                        destination._recover_found_preimages_locked(rows,self.targets,store=store,
                            record=pending,plan_bytes=raw,uid=self.uid,attest=lambda:True,
                            bound_attest=lambda _:True)
                    with self.assertRaises(SharedOperationError):
                        store.record_found_rollback(pending,raw,bound_attest=lambda _:True)
                    self.assertEqual(store.read(),pending)
                    if label == "unlink-lost-missing-auto":
                        real_unlink = Path.unlink
                        unlinks = []
                        def fault(item, *args, **kwargs):
                            result = real_unlink(item, *args, **kwargs)
                            if item == self.targets["auto"]:
                                unlinks.append(item)
                                raise OSError("joined unlink acknowledgement lost")
                            return result
                        with patch.object(Path, "unlink", new=fault):
                            with self.assertRaisesRegex(OSError, "joined unlink acknowledgement lost"):
                                restore()
                        self.assertEqual(unlinks, [self.targets["auto"]])
                        self.assertEqual(store.read()["phase"], "found-restoring")
                        self.assertFalse(self.targets["auto"].exists())
                        self.assertFalse(store.advisory()["safe_to_mutate"])
                    if label == "rollback-rename-lost":
                        renames = []
                        def fault(src, dst):
                            result = real_replace(src, dst)
                            if Path(dst) == self.targets["youtube"]:
                                renames.append(Path(dst))
                                raise OSError("joined rollback rename acknowledgement lost")
                            return result
                        with patch.object(destination.os, "replace", side_effect=fault):
                            with self.assertRaisesRegex(OSError, "joined rollback rename acknowledgement lost"):
                                restore()
                        self.assertEqual(renames, [self.targets["youtube"]])
                        self.assertEqual(store.read()["phase"], "found-restoring")
                        self.assertEqual(image(), expected_old)
                    if label == "wan-lost-restore":
                        def unavailable(current, *, config_fd, config_digest, recovery=False):
                            if not recovery:
                                raise ValueError("WAN address unavailable")
                            return proof
                        observer.side_effect = unavailable
                        old_wal = store.read()
                        old_image = snapshot()
                        with self.assertRaisesRegex(ValueError,"WAN address unavailable"):
                            destination._claim_stopped_found_prelaunch_locked(detail["id"],
                                config_fd=4,config_digest=detail["base"],destination_fd=fd)
                        self.assertEqual(store.read(),old_wal)
                        self.assertEqual(snapshot(),old_image)
                        recovery_bound = destination._StoppedFoundRestoreFileWitness(
                            store,old_wal,lambda:True,config_fd=4,
                            config_digest=detail["base"],destination_fd=fd)
                        recovery_bound.qualify_written(old_wal,raw,rows,self.targets,uid=self.uid)
                        with self.assertRaises(SharedOperationError):
                            store._claim_stopped_found_launch(old_wal,raw,bound_attest=recovery_bound)
                        self.assertEqual(store.read(),old_wal)
                        self.assertEqual(snapshot(),old_image)
                    # Lost terminal WAL write: restoration itself is durable,
                    # generic completion is forbidden; repeat does not replace files.
                    finish = store._finish_stopped_found_prelaunch_rollback
                    syncs = []
                    def observe_sync(parent):
                        syncs.append(parent)
                        return real_sync(parent)
                    with (patch.object(store,"_finish_stopped_found_prelaunch_rollback",
                                       side_effect=OSError("terminal WAL fault")),
                          patch.object(destination,"_sync",side_effect=observe_sync)):
                        with self.assertRaisesRegex(OSError,"terminal WAL fault"):
                            restore()
                    if label in ("unlink-lost-missing-auto", "rollback-rename-lost"):
                        parent = self.targets["auto" if missing else "youtube"].parent
                        self.assertIn(parent, syncs,
                            "resumed restoration must sync the directory even if the name is already restored")
                    restoring = store.read()
                    self.assertEqual(restoring["phase"],"found-restoring")
                    self.assertEqual(restoring["stopped_predecessor"],marker)
                    self.assertEqual(image(), expected_old)
                    exact = snapshot()
                    self.assertFalse(store.advisory()["safe_to_mutate"])
                    with self.assertRaisesRegex(SharedOperationError,"joined restoration"):
                        store.record_found_rollback(restoring,raw,complete=True,bound_attest=lambda _:True)
                    with self.assertRaises(SharedOperationError):
                        finish(restoring,raw,bound_attest=lambda _:True)
                    if label in ("unlink-lost-missing-auto", "rollback-rename-lost"):
                        wal = store.root / "operation.json"
                        wal_exact = wal.read_bytes(), destination._target_identity(wal.stat())
                        parent = self.targets["auto" if missing else "youtube"].parent
                        def sync_fault(path):
                            if path == parent:
                                raise OSError("restored directory sync failed")
                            return real_sync(path)
                        with patch.object(destination,"_sync",side_effect=sync_fault):
                            with self.assertRaisesRegex(OSError,"restored directory sync failed"):
                                restore()
                        self.assertEqual((wal.read_bytes(),destination._target_identity(wal.stat())),wal_exact)
                        self.assertEqual(store.read(),restoring)
                        self.assertEqual(snapshot(),exact)
                    terminal = restore()
                    self.assertEqual(terminal,{**{k:v for k,v in restoring.items()
                        if k not in ("found","stopped_predecessor")},"phase":"restored"})
                    self.assertEqual(store.read(),terminal)
                    self.assertEqual(journal.committed_owner(terminal),prior)
                    self.assertEqual(snapshot(), exact)
                    if missing:
                        self.assertFalse(self.targets["auto"].exists())
                        self.assertFalse(self.targets["auto"].is_symlink())
                        self.assertFalse(any(p.name.startswith((".auto-hostlist-", ".auto-detect-"))
                                             for parent in {self.root, self.targets["auto"].parent}
                                             for p in parent.iterdir()))
                    with self.assertRaisesRegex(DestinationRefused,"gui_writer_busy"):
                        with destination.exclusive_destination_lock(path,self.uid):
                            self.fail("original P2 released")
                self.assertGreater(observer.call_count,1)

    def test_s14_stopped_found_prepared_physical_preimage(self):
        """Original inert preimage, no activation or Config/Found/WAL mutation."""
        from contextlib import ExitStack
        import shutil
        import neutral_schema3_quiescent_preimage as quiescent
        import neutral_shared_apply_source_gate as gate
        import shared_apply_seal as seal
        real_stat, real_hash, real_read = seal._stat, seal._release_hash, gate._read
        for label, old_on, new_on, fields, same, reason in (
                ("same-on", True, True, [], True, None),
                ("changed-on", True, True, ["general.waninterface"], False, None),
                ("explicit-enable", False, True, ["general.enabled"], False, None),
                ("missing-enable", False, True, [], True, "INERT_SCOPE"),
                ("disabled-candidate", True, False, ["general.enabled"], False, "INERT_SCOPE"),
                ("foreign-tree", True, True, [], True, "PREVIOUS_FULL_ACTIVE_TREE_CHANGED"),
                ("rename-residue", True, True, [], True, "ATOMIC_RESIDUE"),
                ("backup-residue", True, True, [], True, "ATOMIC_RESIDUE"),
                ("producer-residue", True, True, [], True, "RESIDUAL_DIRECTORY"),
                ("kernel-drift", True, True, [], True, "KERNEL_CHANGED"),
                ("config-drift", True, True, [], True, "CONFIG_FD4_CHANGED"),
                ("wan-drift", True, True, [], True, "OBSERVATION_CHANGED"),
                ("live-process", True, True, [], True, "PROCESS_PRESENT")):
            with self.subTest(case=label), ExitStack() as stack:
                root = self.root / label
                root.mkdir()
                prior = dict(id="d"*32,page="strategies",base="e"*64,candidate="a"*64,changed_fields=[])
                detail = dict(id="b"*32,page="strategies",base=prior["candidate"],
                              candidate=prior["candidate"] if same else "c"*64,changed_fields=fields)
                def pin(owner, digest):
                    return dict(schema=1,generation=owner["id"],root_sha256=digest,
                                seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                rows = self.plan()
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=fields,found_intent=dict(config_revision=detail["base"],
                    commit_authorized=False),found_batch=rows)).encode()
                store = SharedApplyOperation(root / "wal",owner=self.uid)
                before = store.prepare_found(detail,raw,lambda _:True,runtime_mode="1")
                before = store._persist_record({**before,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                work = root / "work"
                old, new = work / prior["id"] / "release", work / detail["id"] / "release"
                xml = b"<opnsense><OPNsense><Zapret/></OPNsense></opnsense>"
                for path, data in ((old,b"prior"),(new,b"candidate")):
                    path.mkdir(parents=True)
                    (path / "fixture").write_bytes(data)
                    (path.parent / "candidate.xml").write_bytes(xml)
                old_hash, new_hash = real_hash(old,self.uid), real_hash(new,self.uid)
                active = root / "runtime-v2"
                shutil.copytree(old,active)
                if label == "foreign-tree":
                    (active / "fixture").write_bytes(b"foreign")
                if label == "rename-residue":
                    (root / ".runtime-v2.stage.foreign").mkdir()
                if label == "backup-residue":
                    (root / "runtime-v2-backups" / (active.name + "-" + detail["id"])).mkdir(parents=True)
                producer = root / "producer"
                producer.mkdir()
                if label == "producer-residue":
                    (producer / "unexpected").write_bytes(b"unknown")
                cfg = root / "config"
                cfg.write_bytes(xml if label != "config-drift" else b"changed")
                def seam(name, **kwargs):
                    return stack.enter_context(patch(name, **kwargs))
                seam("sys.platform",new="freebsd15")
                seam("neutral_schema3_quiescent_preimage.os.geteuid",return_value=0)
                seam("neutral_schema3_quiescent_preimage.SharedApplyOperation",return_value=store)
                seam("neutral_schema3_quiescent_preimage.require_lifecycle_lock")
                seam("voice_ipfw_adapter.require_lifecycle_lock")
                seam("auto_detect_original_lock_handoff.assert_inherited_config_fd")
                seam("neutral_root_stage.verify_original_operation_pins")
                seam("neutral_root_stage._verify_original_pinned_root",side_effect=lambda **kw:
                    json.dumps({"service":{"enabled":old_on if kw["detail"]==prior else new_on,
                    "target_mode":"list"}}).encode())
                seam("neutral_schema3_quiescent_preimage.WORK",new=work)
                seam("shared_apply_seal.WORK",new=work)
                seam("neutral_schema3_quiescent_preimage.COMMON_ACTIVE",new=active)
                seam("voice_live_inspect.COMMON_ACTIVE",new=active)
                seam("neutral_schema3_quiescent_preimage.PRODUCER_ROOT",new=producer)
                seam("shared_apply_seal._stat",side_effect=lambda p,owner,directory=False:
                    real_stat(p,self.uid,directory=directory))
                seam("neutral_schema3_previous_physical._release_hash",side_effect=lambda p,owner,**kw:
                    real_hash(p,self.uid,**kw))
                seam("neutral_schema3_previous_physical.verify_seal",side_effect=lambda p,owner:
                    {"schema":1,"sha256":{"release": old_hash if p==old.parent else new_hash}})
                seam("neutral_shared_apply_source_gate._read",side_effect=lambda p,uid,maximum,**kw:
                    b"model fixture" if p.name=="Zapret.xml" else real_read(p,self.uid,maximum,**kw))
                seam("neutral_shared_apply_source_gate._stat",side_effect=lambda p,owner,directory=False:
                    real_stat(p,self.uid,directory=directory))
                seam("neutral_shared_apply_source_gate._transferred_saved_config_identity",return_value=False)
                seam("neutral_schema3_quiescent_preimage.inspect_inert_release",return_value="inactive")
                seam("auto_detect_minute.inspect_inert_release",return_value="inactive")
                seam("neutral_schema3_quiescent_preimage.shared_release_manifest",return_value=
                    {"rule_base":19000,"rule_max":19099})
                seam("neutral_schema3_quiescent_preimage._empty_kernel",side_effect=lambda p:
                    "foreign" if label=="kernel-drift" and p==new else "native-managed-kernel-empty")
                seam("neutral_schema3_quiescent_preimage._zero_processes",side_effect=
                    quiescent.QuiescentPreimageRefused("PROCESS_PRESENT") if label=="live-process" else None)
                seam("neutral_schema3_quiescent_preimage._sealed_candidate_wan",side_effect=
                    ["wan0","wan1"] if label=="wan-drift" else None,return_value="wan0")
                seam("neutral_schema3_quiescent_preimage._require_candidate_wan_address")
                # Non-root emulation substitutes only the expected owner for the
                # local producer; actual lstat, type, mode and contents are checked.
                empty = quiescent._safe_empty_directory
                seam("neutral_schema3_quiescent_preimage._safe_empty_directory",side_effect=lambda p,uid:
                    empty(p,self.uid))
                def snapshot():
                    return {str(p):(p.read_bytes(),p.stat().st_ino) for p in root.rglob("*") if p.is_file()}
                p2 = root / "p2.lock"
                with destination.exclusive_destination_lock(p2,self.uid):
                    initial = snapshot()
                    with cfg.open("rb") as fd, ExitStack() as descriptor:
                        # Map the actual read-only Config fd to the original
                        # native interface, preserving any unrelated fd4.
                        if fd.fileno() != 4:
                            try:
                                saved_fd = os.dup(4)
                            except OSError:
                                saved_fd = None
                            os.dup2(fd.fileno(),4)
                            def restore_fd4():
                                if saved_fd is None:
                                    os.close(4)
                                else:
                                    os.dup2(saved_fd,4)
                                    os.close(saved_fd)
                            descriptor.callback(restore_fd4)
                        def call():
                            return quiescent._attest_stopped_found_prepared_locked(before,
                                config_fd=4,config_digest=detail["base"])
                        if reason is None:
                            proof = call()
                            self.assertIs(type(proof),quiescent.QuiescentPreimage)
                            self.assertEqual((proof.previous_release_sha256,proof.old_state,
                                proof.config_base_sha256,proof.config_candidate_sha256,
                                proof.verified_wan_device,proof.authorization),
                                (old_hash,"committed-stopped",detail["base"],detail["candidate"],"wan0","NONE"))
                            self.assertFalse(proof.physical_transition_allowed)
                            self.assertFalse(proof.promotion_allowed)
                        else:
                            with self.assertRaisesRegex((ValueError,RuntimeError),reason):
                                call()
                    self.assertEqual(snapshot(),initial)
                    self.assertEqual(store.read(),before)
                    if reason is None:
                        # Re-attest the same physical preimage after the original
                        # WAL prefix. No file write or launch may follow here.
                        from shared_apply_operation import _stopped_found_preimage_pin
                        from dataclasses import replace
                        prefix = store._persist_record({**before, "phase": "activating",
                            "stopped_predecessor": _stopped_found_preimage_pin(before, proof)})
                        prefix_snapshot = snapshot()
                        with cfg.open("rb") as fd, ExitStack() as descriptor:
                            if fd.fileno() != 4:
                                try:
                                    saved_fd = os.dup(4)
                                except OSError:
                                    saved_fd = None
                                os.dup2(fd.fileno(),4)
                                def restore_fd4():
                                    if saved_fd is None:
                                        os.close(4)
                                    else:
                                        os.dup2(saved_fd,4)
                                        os.close(saved_fd)
                                descriptor.callback(restore_fd4)
                            def recheck(record=prefix):
                                return quiescent._attest_stopped_found_prefix_locked(record,
                                    config_fd=4,config_digest=detail["base"])
                            self.assertEqual(recheck(),proof)
                            with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"SCOPE"):
                                recheck(before)
                            with patch.object(quiescent,"_sealed_candidate_wan",return_value="wan1"):
                                with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"PIN_CHANGED"):
                                    recheck()
                            self.assertEqual(snapshot(),prefix_snapshot)
                            self.assertEqual(store.read(),prefix)
                            # Read-only physical proof remains exact even after
                            # the original WAL has recorded its file intent.
                            for phase, extra in (("found-files-writing",{"stages":{}}),
                                                 ("found-restoring",{"stages":{},"restoring":{}})):
                                current = store._persist_record({**prefix,"phase":phase,
                                    "found":{**prefix["found"],**extra}})
                                state = snapshot()
                                self.assertEqual(quiescent._attest_stopped_found_file_locked(current,
                                    config_fd=4,config_digest=detail["base"]),proof)
                                # Recovery to the already-proven inert owner must not
                                # depend on a working IP on the candidate WAN. Forward
                                # preparation and claims still need an address.
                                with patch.object(quiescent,"_require_candidate_wan_address",side_effect=
                                        quiescent.QuiescentPreimageRefused("WAN_ADDRESS_UNAVAILABLE")):
                                    with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"WAN_ADDRESS_UNAVAILABLE"):
                                        quiescent._attest_stopped_found_file_locked(current,
                                            config_fd=4,config_digest=detail["base"])
                                    self.assertEqual(quiescent._attest_stopped_found_file_locked(current,
                                        config_fd=4,config_digest=detail["base"],recovery=True),proof)
                                    with patch.object(quiescent,"_sealed_candidate_wan",return_value="wan1"):
                                        with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"PIN_CHANGED"):
                                            quiescent._attest_stopped_found_file_locked(current,
                                                config_fd=4,config_digest=detail["base"],recovery=True)
                                with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"SCOPE"):
                                    recheck(current)
                                with patch.object(quiescent,"_sealed_candidate_wan",return_value="wan1"):
                                    with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"PIN_CHANGED"):
                                        quiescent._attest_stopped_found_file_locked(current,
                                            config_fd=4,config_digest=detail["base"])
                                self.assertEqual(snapshot(),state)
                                self.assertEqual(store.read(),current)
                            # The read-only physical observer must also work
                            # after a consumed attempt. This fixture supplies
                            # a structurally valid WAL receipt only; actual
                            # Found postimages are qualified by the joined
                            # writer/claim test, never by this observer.
                            post = {}
                            for key,path in self.targets.items():
                                info = path.stat()
                                post[key] = dict(status="present",device=info.st_dev,
                                    inode=info.st_ino,ctime_ns=info.st_ctime_ns,
                                    mtime_ns=info.st_mtime_ns,size=info.st_size,
                                    sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                            claimed = store._persist_record({**prefix,"phase":"found-restoring",
                                "found":{**prefix["found"],"stages":{},"post":post,"restoring":{}},
                                "stopped_predecessor":{**prefix["stopped_predecessor"],
                                    "found_launch_claimed":True}})
                            claimed_state = snapshot()
                            self.assertEqual(quiescent._attest_stopped_found_file_locked(claimed,
                                config_fd=4,config_digest=detail["base"]),proof)
                            with patch.object(quiescent,"_sealed_candidate_wan",return_value="wan1"):
                                with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"PIN_CHANGED"):
                                    quiescent._attest_stopped_found_file_locked(claimed,
                                        config_fd=4,config_digest=detail["base"])
                            self.assertEqual(snapshot(),claimed_state)
                            self.assertEqual(store.read(),claimed)
                            # A spent attempt does not authorize file-only rollback
                            # after a physical tree change. Use real disposable
                            # directories, not a substituted tree comparison.
                            def claimed_observation():
                                return quiescent._attest_stopped_found_file_locked(claimed,
                                    config_fd=4,config_digest=detail["base"])
                            def refuse_unchanged(reason):
                                state = snapshot()
                                with self.assertRaisesRegex((ValueError,RuntimeError),reason):
                                    claimed_observation()
                                self.assertEqual(snapshot(),state)
                                self.assertEqual(store.read(),claimed)
                            displaced = root / "displaced-original"
                            active.rename(displaced)
                            shutil.copytree(new,active)
                            refuse_unchanged("PREVIOUS_FULL_ACTIVE_TREE_CHANGED")
                            (active / "fixture").write_bytes(b"foreign")
                            refuse_unchanged("PREVIOUS_FULL_ACTIVE_TREE_CHANGED")
                            shutil.rmtree(active)
                            displaced.rename(active)
                            # Even an exact old active tree is insufficient if
                            # there is an outstanding operation-owned backup.
                            backup = root / "runtime-v2-backups" / (active.name + "-" + detail["id"])
                            backup.parent.mkdir()
                            shutil.copytree(old,backup)
                            refuse_unchanged("ATOMIC_RESIDUE")
                            shutil.rmtree(backup.parent)
                            self.assertEqual(claimed_observation(),proof)
                            self.assertEqual(snapshot(),claimed_state)
                            # Read-only installed-tree evidence: a consumed
                            # attempt with an exact new active tree and exact
                            # old backup, never ordinary file-only recovery.
                            written = store._persist_record({**claimed,
                                "phase":"found-files-written", "found":{k:v for k,v in
                                claimed["found"].items() if k != "restoring"}})
                            def installed_observation(record=written):
                                return quiescent._attest_stopped_found_installed_tree_locked(record,
                                    config_fd=4,config_digest=detail["base"])
                            def installed_refusal(reason, record=written):
                                state = snapshot()
                                with self.assertRaisesRegex((ValueError,RuntimeError),reason):
                                    installed_observation(record)
                                self.assertEqual(snapshot(),state)
                                self.assertEqual(store.read(),written)
                            installed_refusal("SCOPE",claimed)
                            installed_refusal("SCOPE",prefix)
                            installed_refusal("SCOPE",{**written,"stopped_predecessor":
                                prefix["stopped_predecessor"]})
                            installed_refusal("INSTALLED_TREE")
                            active.rename(displaced)
                            shutil.copytree(new,active)
                            installed_refusal("INSTALLED_TREE")
                            backup.parent.mkdir()
                            shutil.copytree(old,backup)
                            state = snapshot()
                            evidence = installed_observation()
                            self.assertIs(type(evidence),quiescent._StoppedFoundInstalledTreeEvidence)
                            self.assertEqual((evidence.historical_preimage,evidence.installed_release_sha256,
                                              evidence.authorization),(proof,new_hash,"NONE"))
                            with patch.object(quiescent,"_require_candidate_wan_address",side_effect=
                                    quiescent.QuiescentPreimageRefused("WAN_ADDRESS_UNAVAILABLE")):
                                self.assertEqual(installed_observation(),evidence)
                            self.assertEqual(snapshot(),state)
                            self.assertEqual(store.read(),written)
                            # An uncertain save may restore only the distinct prior
                            # image. Here the original Config reader and the installed
                            # tree comparison operate on actual disposable bytes.
                            saving = store._persist_record({**written, "phase":"found-config-saving",
                                "stopped_predecessor":{**written["stopped_predecessor"],"activated_sha256":"8"*64}})
                            if same:
                                with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"SCOPE"):
                                    installed_observation(saving)
                            else:
                                self.assertEqual(installed_observation(saving),evidence)
                                with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"SCOPE"):
                                    quiescent._attest_stopped_found_file_locked(saving,
                                        config_fd=4,config_digest=detail["base"],recovery=True)
                                changed_xml = b"<opnsense><OPNsense><Zapret><general/></Zapret></OPNsense></opnsense>"
                                cfg.write_bytes(changed_xml)
                                with self.assertRaisesRegex((ValueError,RuntimeError),"CONFIG_FD4_CHANGED"):
                                    installed_observation(saving)
                                self.assertEqual(store.read(),saving)
                                cfg.write_bytes(xml)
                                recovering = store._persist_record({**saving,"phase":"found-restoring",
                                    "found":{**saving["found"],"restoring":{}}})
                                self.assertEqual(quiescent._attest_stopped_found_installed_restore_intent_locked(
                                    recovering,config_fd=4,config_digest=detail["base"]),evidence)
                                self.assertEqual(recovering["stopped_predecessor"],saving["stopped_predecessor"])
                            store._persist_record(written)
                            # The post-intent reader must independently qualify the
                            # exact same layout without widening the original reader.
                            intent = store._persist_record(claimed)
                            intent_state = snapshot()
                            self.assertEqual(quiescent._attest_stopped_found_installed_restore_intent_locked(
                                intent,config_fd=4,config_digest=detail["base"]),evidence)
                            with patch.object(quiescent,"_require_candidate_wan_address",side_effect=
                                    quiescent.QuiescentPreimageRefused("WAN_ADDRESS_UNAVAILABLE")):
                                self.assertEqual(quiescent._attest_stopped_found_installed_restore_intent_locked(
                                    intent,config_fd=4,config_digest=detail["base"]),evidence)
                            with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"SCOPE"):
                                quiescent._attest_stopped_found_installed_tree_locked(intent,
                                    config_fd=4,config_digest=detail["base"])
                            with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"SCOPE"):
                                quiescent._attest_stopped_found_installed_restore_intent_locked(written,
                                    config_fd=4,config_digest=detail["base"])
                            self.assertEqual(snapshot(),intent_state)
                            self.assertEqual(store.read(),intent)
                            store._persist_record(written)
                            (backup / "fixture").write_bytes(b"foreign")
                            installed_refusal("PREVIOUS_FULL_ACTIVE_TREE_CHANGED")
                            (backup / "fixture").write_bytes(b"prior")
                            stage = root / (".runtime-v2.stage." + detail["id"])
                            shutil.copytree(new,stage)
                            installed_refusal("ATOMIC_RESIDUE")
                            shutil.rmtree(stage)
                            aborted = backup.with_name(backup.name + "-aborted-stage")
                            shutil.copytree(new,aborted)
                            installed_refusal("ATOMIC_RESIDUE")
                            shutil.rmtree(aborted)
                            with patch.object(quiescent,"_empty_kernel",side_effect=lambda p:
                                    "foreign" if p==new else "native-managed-kernel-empty"):
                                installed_refusal("KERNEL_CHANGED")
                            with patch.object(quiescent,"_zero_processes",side_effect=
                                    quiescent.QuiescentPreimageRefused("PROCESS_PRESENT")):
                                installed_refusal("PROCESS_PRESENT")
                            with patch.object(quiescent,"_sealed_candidate_wan",return_value="wan1"):
                                installed_refusal("PIN_CHANGED")
                            shutil.rmtree(active)
                            displaced.rename(active)
                            shutil.rmtree(backup.parent)
                            store._persist_record(prefix)
                            forged = store._persist_record({**prefix,"stopped_predecessor":
                                _stopped_found_preimage_pin(before,replace(proof,verified_wan_device="wan1"))})
                            forged_snapshot = snapshot()
                            with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"PIN_CHANGED"):
                                recheck(forged)
                            self.assertEqual(snapshot(),forged_snapshot)
                            self.assertEqual(store.read(),forged)
                            with self.assertRaisesRegex(quiescent.QuiescentPreimageRefused,"WAL_CHANGED"):
                                recheck()

    def test_s14_explicit_disable_terminal_saved_owner(self):
        """Saved OFF terminal proof with real local WAL, files, P2 and trees."""
        from contextlib import ExitStack
        import shutil
        import auto_detect_effective_known as effective
        import shared_apply_seal as seal
        from neutral_schema3_previous_physical import FinalBoundRuntimeReceipt
        from neutral_schema3_quiescent_preimage import QuiescentPreimageRefused
        real_after = destination._attest_found_after_locked
        real_stat, real_hash = seal._stat, seal._release_hash
        for label, old_on, new_on, page, fields, same, expected in (
                ("off-off", False, False, "strategies", [], True, None),
                ("explicit-disable", True, False, "strategies", ["general.enabled"], False, None),
                ("missing-intent", True, False, "strategies", [], False, "inert_root_required"),
                ("equal-digest", True, False, "strategies", ["general.enabled"], True, "inert_root_required"),
                ("voice-lineage", True, False, "voice", ["general.enabled"], False, "inert_root_required"),
                ("enabled-candidate", True, True, "strategies", ["general.enabled"], False, "inert_root_required"),
                ("kernel-drift", True, False, "strategies", ["general.enabled"], False, "kernel_changed"),
                ("foreign-tree", True, False, "strategies", ["general.enabled"], False, "ARTIFACT_CHANGED"),
                ("saving-equal", False, False, "strategies", [], True, "finish_scope_refused"),
                ("saving-installed", True, False, "strategies", ["general.enabled"], False, "unsaved_tree_changed"),
                ("saved-base", True, False, "strategies", ["general.enabled"], False, "finish_scope_refused"),
                ("saved-foreign", True, False, "strategies", ["general.enabled"], False, "finish_scope_refused")):
            with self.subTest(case=label), ExitStack() as stack:
                for name, path in self.targets.items():
                    path.write_text(self.old[name])
                rows = self.plan()
                root = self.root / label
                root.mkdir()
                prior = dict(id="d"*32,page=page,base="e"*64,candidate="a"*64,changed_fields=[])
                detail = dict(id="b"*32,page="strategies",base=prior["candidate"],
                              candidate=prior["candidate"] if same else "c"*64,changed_fields=fields)
                def pin(owner, digest):
                    return dict(schema=1,generation=owner["id"],root_sha256=digest,
                                seal_sha256="1"*64,candidate_sha256=owner["candidate"])
                raw = json.dumps(dict(page="strategies",result="prepared",dependencies=detail["base"],
                    changed_fields=fields,found_intent=dict(config_revision=detail["base"],
                    commit_authorized=False),found_batch=rows)).encode()
                store = SharedApplyOperation(root / "wal",owner=self.uid)
                prepared = store.prepare_found(detail,raw,lambda _:True,runtime_mode="0")
                prepared = store._persist_record({**prepared,"previous":prior,
                    "manifest":pin(detail,"2"*64),"previous_manifest":pin(prior,"3"*64)})
                def seam(name, **kwargs):
                    return stack.enter_context(patch(name, **kwargs))
                seam("voice_ipfw_adapter.require_lifecycle_lock")
                seam("neutral_root_stage.verify_original_operation_pins")
                seam("auto_detect_original_lock_handoff.assert_inherited_config_fd")
                work = root / "work"
                old, new = work / prior["id"] / "release", work / detail["id"] / "release"
                for path, data in ((old,b"prior"),(new,b"candidate")):
                    path.mkdir(parents=True)
                    (path / "fixture").write_bytes(data)
                old_hash, new_hash = real_hash(old,self.uid), real_hash(new,self.uid)
                active = root / "runtime-v2"
                backup = root / "runtime-v2-backups" / (active.name + "-" + detail["id"])
                backup.parent.mkdir()
                shutil.copytree(old,backup)
                shutil.copytree(new,active)
                if label == "foreign-tree":
                    (backup / "fixture").write_bytes(b"foreign")
                seam("shared_apply_seal.WORK",new=work)
                seam("shared_apply_seal._stat",side_effect=lambda p,owner,directory=False:
                    real_stat(p,self.uid,directory=directory))
                seam("shared_apply_seal._release_hash",side_effect=lambda p,owner,**kw:
                    real_hash(p,self.uid,**kw))
                seam("shared_apply_seal.verify_seal",side_effect=lambda p,owner:
                    {"sha256":{"release": old_hash if p==old.parent else new_hash}})
                seam("neutral_root_stage._verify_original_pinned_root",side_effect=lambda **kw:
                    json.dumps({"service":{"enabled":old_on if kw["detail"]==prior else new_on,
                    "target_mode":"list"}}).encode())
                seam("auto_detect_minute.inspect_inert_release",return_value="inactive")
                seam("neutral_schema3_quiescent_preimage.COMMON_ACTIVE",new=active)
                seam("neutral_schema3_quiescent_preimage._zero_processes")
                seam("neutral_schema3_quiescent_preimage._safe_empty_directory")
                seam("neutral_schema3_quiescent_preimage._empty_kernel",side_effect=lambda p:
                    "foreign" if label=="kernel-drift" and p==new else "empty")
                child = seam("neutral_schema3_quiescent_preimage._run_bound_restore_joined",
                             side_effect=AssertionError("installed tree must not be reinstalled"))
                final = seam("neutral_schema3_previous_physical.attest_bound_candidate_final_under_fd9",
                    return_value=FinalBoundRuntimeReceipt(detail["id"],"2"*64,detail["candidate"],
                        new_hash,None,None,"empty"))
                seam("auto_detect_effective_known.AUTO_LOCK",new=root / "p2.lock")
                seam("auto_detect_effective_known.read_owned",return_value={})
                seam("auto_detect_destination_commit._attest_found_after_locked",side_effect=
                     lambda batch,targets,record,uid:real_after(batch,targets,record,uid=self.uid))
                with destination.exclusive_destination_lock(root / "p2.lock",self.uid):
                    _locked_shared_found_apply_journal(rows,self.targets,store=store,detail=detail,
                        plan_bytes=raw,uid=self.uid,attest=lambda *_:True,bound_attest=lambda _:True)
                    store.advance_found_config("found-config-saving",detail,raw,lambda *_:True,
                                               bound_attest=lambda _:True)
                    if not label.startswith("saving-"):
                        store.advance_found_config("found-config-saved",detail,raw,lambda *_:True,
                                                   bound_attest=lambda _:True)
                record = store.read()
                seam("auto_detect_destination_commit._native_found_wal_context",return_value=
                    (store,record,raw,rows,self.targets,lambda:True))
                cfg = root / "config"
                digest = (detail["base"] if label == "saved-base" else
                          "f"*64 if label == "saved-foreign" else detail["candidate"])
                cfg.write_bytes(digest.encode())
                def physical_bytes():
                    return {str(p): (p.read_bytes(), p.stat().st_ino)
                            for tree in (active, backup) for p in tree.rglob("*") if p.is_file()}
                before_trees = physical_bytes()
                wal = store.root / "operation.json"
                before = wal.read_bytes(), wal.stat().st_ino
                files = {n:(p.read_bytes(),p.stat().st_ino) for n,p in self.targets.items()}
                with cfg.open("r+b") as fd:
                    def run():
                        return effective.finish_native_bound_stopped_found_locked(detail["id"],
                            digest,config_fd=fd.fileno())
                    if expected is not None:
                        error = QuiescentPreimageRefused if label == "foreign-tree" else effective.EffectiveKnownRefused
                        with self.assertRaisesRegex(error,expected):
                            run()
                        self.assertEqual((wal.read_bytes(),wal.stat().st_ino),before)
                        self.assertEqual(store.read(),record)
                        final.assert_not_called()
                        self.assertEqual(physical_bytes(),before_trees)
                    else:
                        self.assertEqual(run(),{"result":"committed","mode":"0"})
                        self.assertEqual(store.read(),{**{k:v for k,v in record.items() if k!="found"},
                                                       "phase":"committed"})
                        self.assertTrue(final.called)
                child.assert_not_called()
                self.assertEqual(cfg.read_bytes(),digest.encode())
                self.assertEqual({n:(p.read_bytes(),p.stat().st_ino) for n,p in self.targets.items()},files)

    def test_bound_found_recovery_chooses_locked_image_without_fallback(self):
        from types import SimpleNamespace
        from auto_detect_effective_known import recover_native_bound_found_locked
        op, base, candidate = "a" * 32, "b" * 64, "c" * 64
        rec = {"detail": {"id": op, "base": base, "candidate": candidate},
               "manifest": {"schema": 1}, "previous_manifest": {"schema": 2},
               "found": {"runtime_mode": "0"}, "phase": "found-config-saving"}
        store = SimpleNamespace(read=lambda: rec)
        with patch("shared_apply_operation.SharedApplyOperation",return_value=store), \
             patch("auto_detect_destination_commit._native_found_wal_context",
                   return_value=(store, rec, None, None, None, lambda: True)), \
             patch("auto_detect_effective_known.finish_native_bound_stopped_found_locked",
                   return_value={"result": "committed", "mode": "0"}) as finish, \
             patch("auto_detect_effective_known.advance_native_found_locked",
                   return_value={"result": "restored"}) as rollback:
            def run(digest, queue_fd=3):
                return recover_native_bound_found_locked(op, digest, config_fd=4, queue_fd=queue_fd)
            self.assertEqual(run(candidate)["result"], "committed")
            finish.assert_called_once_with(op, candidate, config_fd=4, queue_fd=3)
            rollback.assert_not_called()
            self.assertEqual(run(base)["result"], "restored")
            rollback.assert_called_once_with("recover-found-locked", op, base, config_fd=4, queue_fd=3)
            for digest, fd in (("d"*64, 3), (candidate, None), (base, None)):
                with self.assertRaises(RuntimeError):
                    run(digest, fd)
            rec["phase"] = "found-config-saved"
            with self.assertRaises(RuntimeError):
                run(base)
            self.assertEqual(run(candidate)["result"], "committed")
            finish.side_effect = RuntimeError("physical proof refused")
            with self.assertRaises(RuntimeError):
                run(candidate)
            self.assertEqual(rollback.call_count, 1)

    def test_public_original_fd9_entry_refuses_non_native(self):
        with self.assertRaisesRegex(DestinationRefused,
                                    "original_native_fd9_required"):
            shared_apply_found_files_original_fd9("a" * 32, -1)


def load_tests(loader, tests, pattern):
    """Keep the portable S14 admission/recovery regressions in the Found gate."""
    from runpy import run_path

    for filename, classes in (
        ("test-stopped-found-public-route.py", ("Admission", "ShellRoute")),
        ("test-stopped-found-pending.py", ("PendingRecovery",)),
    ):
        namespace = run_path(str(Path(__file__).with_name(filename)))
        for name in classes:
            tests.addTests(loader.loadTestsFromTestCase(namespace[name]))
    return tests


if __name__ == "__main__":
    unittest.main()
