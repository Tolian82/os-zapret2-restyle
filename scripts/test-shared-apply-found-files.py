#!/usr/bin/env python3
"""TZ6v2 original P2 destination owner: reversible 3-source file write tests.

No new CLI, no Config writer, no service, no FD9 fake. These unit tests call
only the private already-locked helper with disposable root-owned files. The
public original-FD9 entry refuses on non-native hosts.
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


if __name__ == "__main__":
    unittest.main()
