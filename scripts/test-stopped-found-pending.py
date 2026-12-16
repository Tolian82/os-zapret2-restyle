#!/usr/bin/env python3
"""Local-only pending-selector regression. Real private WAL; simulated native identity/FD9.
No device, native Config, network, process lifecycle or IPFW mutations.
"""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/Zapret/backend'
sys.path.insert(0, str(BACKEND))
import shared_apply_operation as journal
import auto_detect_effective_known as effective
import voice_ipfw_adapter as ipfw
from neutral_schema3_quiescent_preimage import QuiescentPreimage

OP = 'b'*32
PHASES = ('activating', 'found-files-writing', 'found-files-written',
          'found-config-saving', 'found-config-saved', 'found-restoring')
KINDS = ('native-kernel-absent','native-managed-kernel-empty')


def fixture(root, kind, phase):
    store = journal.SharedApplyOperation(root)
    prior = dict(id='d'*32,page='strategies',base='e'*64,candidate='a'*64,changed_fields=[])
    detail = dict(id=OP,page='strategies',base=prior['candidate'],candidate='c'*64,changed_fields=['general.enabled'])
    def pin(owner, digest):
        return dict(schema=1,generation=owner['id'],root_sha256=digest,seal_sha256='1'*64,candidate_sha256=owner['candidate'])
    raw = json.dumps(dict(page='strategies',result='prepared',dependencies=detail['base'],changed_fields=detail['changed_fields'],found_intent=dict(config_revision=detail['base'],commit_authorized=False),found_batch={name:dict(before='',after='',before_status='present') for name in ('youtube','user','auto')})).encode()
    prepared = store.prepare_found(detail,raw,lambda _: True,runtime_mode='1')
    prepared = store._persist_record({**prepared,'previous':prior,'manifest':pin(detail,'2'*64),'previous_manifest':pin(prior,'3'*64)})
    proof = QuiescentPreimage(OP,'2'*64,prior['id'],'4'*64,detail['base'],detail['candidate'],'fixture0','committed-stopped',kind,'inert-no-producer-data')
    record = {**prepared,'phase':phase,'stopped_predecessor':journal._stopped_found_preimage_pin(prepared,proof)}
    if phase != 'activating':
        record['found'] = {**record['found'], 'stages': {}}
    if phase == 'found-restoring':
        record['found']['restoring'] = {}
    if phase in ('found-files-written','found-config-saving','found-config-saved','found-restoring'):
        record['found'] = {**record['found'],'post':{name:dict(status='present',device=1,inode=i+1,ctime_ns=1,mtime_ns=1,size=0,sha256=hashlib.sha256(b'').hexdigest()) for i,name in enumerate(('youtube','user','auto'))}}
        record['stopped_predecessor']['found_launch_claimed'] = True
    if phase in ('found-config-saving','found-config-saved'):
        record['stopped_predecessor']['activated_sha256'] = '8'*64
    store._persist_record(record)
    return store, record, proof


def snapshot(store):
    path = store.root / 'operation.json'
    st = path.stat()
    return path.read_bytes(), st.st_ino, st.st_mtime_ns, st.st_ctime_ns


class PendingRecovery(unittest.TestCase):
    def invoke(self, store, args, *, native=True, lock_failure=False, uid=0):
        out, err = io.StringIO(), io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.object(journal, 'SharedApplyOperation', return_value=store))
            stack.enter_context(patch.object(ipfw, 'require_lifecycle_lock', side_effect=RuntimeError('test FD9 refusal') if lock_failure else None))
            stack.enter_context(patch.object(journal.sys,'platform','freebsd15' if native else 'linux'))
            stack.enter_context(patch.object(journal.os,'geteuid',return_value=uid))
            with redirect_stdout(out), redirect_stderr(err):
                rc = journal.main(['shared_apply_operation.py',*args])
        return rc,out.getvalue(),err.getvalue()

    def test_pending_all_phases(self):
        for kind in KINDS:
            for phase in PHASES:
                with self.subTest(kind=kind,phase=phase), tempfile.TemporaryDirectory() as folder:
                    store, record, proof = fixture(Path(folder)/'wal',kind,phase)
                    before = snapshot(store)
                    self.assertEqual(journal._read_stopped_found_preimage(store.read()),proof)
                    self.assertEqual(self.invoke(store,['found-pending'])[:2],(0,OP+'\n'))
                    self.assertEqual(snapshot(store),before)
                    self.assertEqual(store.read(),record)

    def test_corrupted_preimage(self):
        with tempfile.TemporaryDirectory() as folder:
            store, record, _ = fixture(Path(folder)/'wal',KINDS[0],PHASES[0])
            record['stopped_predecessor']['found_preimage_sha256']='9'*64
            store._persist_record(record)
            before=snapshot(store)
            self.assertEqual(self.invoke(store,['found-pending'])[:2],(69,''))
            self.assertEqual(snapshot(store),before)

    def test_native_fences(self):
        for kwargs in ({'native':False},{'uid':65534},{'lock_failure':True}):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as folder:
                store, _, _=fixture(Path(folder)/'wal',KINDS[0],PHASES[0])
                before=snapshot(store)
                self.assertEqual(self.invoke(store,['found-pending'],**kwargs)[:2],(69,''))
                self.assertEqual(snapshot(store),before)

    def test_general_gates_still_refuse(self):
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                store, record, _=fixture(Path(folder)/'wal',kind,PHASES[2])
                before=snapshot(store)
                for args in (['inspect'],['inspect','--running-auto-recovery']):
                    self.assertEqual(self.invoke(store,args)[:2],(69,''))
                status=journal.native_lifecycle_gate('common-apply',root=store.root)
                self.assertEqual(status['reason'],'bound-stopped-found-recovery-required')
                self.assertFalse(status['safe_to_mutate'])
                self.assertIsNone(journal.committed_owner(record))
                self.assertEqual(snapshot(store),before)

    def test_changed_observation_refuses_id(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as folder:
            store, record, _ = fixture(Path(folder)/'wal',KINDS[1],PHASES[0])
            before = snapshot(store)
            observed = Mock(wraps=store)
            observed.read.side_effect = [record, {**record, 'phase':'found-files-writing'}]
            self.assertEqual(self.invoke(observed,['found-pending'])[:2],(69,''))
            self.assertEqual(snapshot(store),before)

    def test_existing_recovery_parent_delegates_once(self):
        for phase in PHASES:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as folder:
                store, _, _=fixture(Path(folder)/'wal',KINDS[1],phase)
                before=snapshot(store)
                with ExitStack() as stack:
                    stack.enter_context(patch.object(journal,'SharedApplyOperation',return_value=store))
                    stack.enter_context(patch.object(ipfw,'require_lifecycle_lock'))
                    stack.enter_context(patch.object(journal.sys,'platform','freebsd15'))
                    stack.enter_context(patch.object(journal.os,'geteuid',return_value=0))
                    child=stack.enter_context(patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],0)))
                    queue=stack.enter_context(patch('auto_detect_queue.DurableInbox'))
                    self.assertEqual(effective.native_found_recover_original_fd9(OP),0)
                    child.assert_called_once_with(['/usr/local/bin/php','/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php','found-bound-recover',OP,'strategies'],stdin=subprocess.DEVNULL,pass_fds=(9,),check=False,close_fds=True)
                    queue.assert_not_called()
                self.assertEqual(snapshot(store),before)

    def test_no_found_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            store=journal.SharedApplyOperation(Path(folder)/'wal')
            self.assertEqual(self.invoke(store,['found-pending'])[:2],(0,''))
            self.assertFalse(store.root.exists())

if __name__ == '__main__': unittest.main(verbosity=2)
