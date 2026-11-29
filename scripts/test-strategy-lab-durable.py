import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
import sys
HERE = Path(__file__).resolve().parent
REPOSITORY_ROOT = HERE.parent
SOURCE = REPOSITORY_ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
if SOURCE.is_dir():
    sys.path.insert(0, str(SOURCE))
from strategy_lab_durable import DurableStore, DurableError, _bytes, persistent_fs


def snap(state='RUNNING', linked=False):
    data={'schema':1,'source':'zapret_service','state':state,
          'child_running':state=='RUNNING','supervisor_running':state=='RUNNING',
          'runtime_args_hash':'e'*64,'effective_config_hash':'a'*64,
          'normal_firewall_hash':'b'*64 if state=='RUNNING' else 'empty',
          'bound_auto':None}
    if linked:
        data['bound_auto']={'schema':1,'owner_id':'1'*32, 'previous_id':None,
          'candidate_sha256':'2'*64,'canonical_args_sha256':'3'*64,
          'original_args_sha256':'4'*64,'learning_roles_sha256':'5'*64,'learning_count':2}
    return data


def restored(before):
    after=copy.deepcopy(before)
    if before['bound_auto']:
        after['runtime_args_hash']='f'*64
        after['bound_auto']['owner_id']='6'*32
        after['bound_auto']['previous_id']=before['bound_auto']['owner_id']
    return after


def receipt(initial):
    return {'verified':True,'source':initial['source'],
        'initial_state':initial['state'],'final_state':initial['state'],
        'strategy_unchanged':True,'temporary_runtime_clean':True}

class DurableTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.store=DurableStore(self.home/'durable',uid=os.getuid())
        self.source=self.home/'source.json'
        self.end=self.home/'final.json'
        self.done=self.home/'restoration.json'

    def write(self,path,obj):
        path.write_bytes(_bytes(obj))
        path.chmod(0o600)

    def publish(self,kind='automated',job='job.ABCD',state='RUNNING',linked=False):
        original=snap(state,linked)
        self.write(self.source,original)
        self.store.capture(kind,job,self.source)
        self.assertTrue(self.store.verify(kind,job,self.source))
        self.assertEqual(self.store.pending(),[(kind,job)])
        return original

    def finish(self,initial,kind='automated',job='job.ABCD'):
        self.write(self.end,restored(initial))
        self.write(self.done,receipt(initial))
        self.store.complete(kind,job,self.end,self.done)
        self.assertEqual(self.store.pending(),[])

    def test_before_any_job(self):
        self.assertEqual(self.store.pending(),[])

    def test_pending_context_exact_and_readonly(self):
        import hashlib
        self.assertEqual(self.store.pending_context(), {'schema':1,'pending':None})
        self.assertFalse(self.store.root.exists())
        for kind, state in (('automated','RUNNING'), ('circular','STOPPED')):
            with self.subTest(kind=kind,state=state):
                self.store=DurableStore(self.home/(kind+'-context'),uid=os.getuid())
                initial=self.publish(kind=kind,state=state)
                self.source.unlink()
                folder=self.store.root/kind/'job.ABCD'
                def evidence():
                    return {p.name:(p.stat().st_ino,p.stat().st_mtime_ns,p.read_bytes())
                            for p in folder.iterdir()}
                expected={'kind':kind,'job':'job.ABCD','initial_state':state,
                          'origin_sha256':hashlib.sha256(_bytes(initial)).hexdigest(),
                          'intents':[]}
                def check():
                    before=evidence()
                    self.assertEqual(self.store.pending_context(),{'schema':1,'pending':expected})
                    self.assertEqual(evidence(),before)
                check()
                if state=='RUNNING':
                    self.store.authorize(kind,'job.ABCD','stop')
                    expected['intents']=['stop']
                    check()
                    self.store.authorize(kind,'job.ABCD','start')
                    expected['intents']=['stop','start']
                    check()
                    with self.assertRaises(DurableError):
                        self.store.authorize(kind,'job.ABCD','start')
                self.finish(initial,kind)
                self.assertEqual(self.store.pending_context(),{'schema':1,'pending':None})

    def test_pending_context_corrupt_or_foreign_refused(self):
        self.publish()
        folder=self.store.root/'automated'/'job.ABCD'
        target=folder/'lifecycle-snapshot.json'
        raw=target.read_bytes()
        target.write_bytes(b'broken')
        with self.assertRaises(DurableError):
            self.store.pending_context()
        target.write_bytes(raw)
        other=self.store._jobdir('circular','job.EFGH',create=True)
        document=json.loads(raw)
        document.update(lab_job_id='job.EFGH',lab_kind='circular')
        self.write(other/'lifecycle-snapshot.json',document)
        with self.assertRaises(DurableError):
            self.store.pending_context()
        (other/'lifecycle-snapshot.json').unlink()
        (other/'foreign').write_text('unexpected')
        with self.assertRaises(DurableError):
            self.store.pending_context()

    def test_ordinary_and_circular(self):
        for kind in ('automated','circular'):
            with self.subTest(kind=kind):
                self.store=DurableStore(self.home/(kind+'-root'),uid=os.getuid())
                first=self.publish(kind=kind,linked=True)
                self.finish(first,kind)

    def test_stopped_no_start_required(self):
        first=self.publish(state='STOPPED')
        self.finish(first)

    def test_cross_namespace_serialization(self):
        first=self.publish()
        self.write(self.source,snap('STOPPED'))
        with self.assertRaises(DurableError):
            self.store.capture('circular','job.XYZ12',self.source)
        self.write(self.source,first)
        self.finish(first)
        self.store.capture('circular','job.XYZ12',self.source)
        self.assertEqual(self.store.pending(),[('circular','job.XYZ12')])

    def test_mutated_projection_refused(self):
        self.publish()
        self.write(self.source,snap('STOPPED'))
        with self.assertRaises(DurableError):
            self.store.verify('automated','job.ABCD',self.source)

    def test_semantic_drift_refused(self):
        first=self.publish(linked=True)
        bad=restored(first)
        bad['bound_auto']['candidate_sha256']='0'*64
        self.write(self.end,bad)
        self.write(self.done,receipt(first))
        with self.assertRaises(DurableError):
            self.store.complete('automated','job.ABCD',self.end,self.done)
        self.assertEqual(self.store.pending(),[('automated','job.ABCD')])

    def test_unverified_receipt_refused(self):
        first=self.publish()
        self.write(self.end,first)
        bad=receipt(first)
        bad['verified']=False
        self.write(self.done,bad)
        with self.assertRaises(DurableError):
            self.store.complete('automated','job.ABCD',self.end,self.done)

    def test_resolved_corruption_refused(self):
        first=self.publish()
        self.finish(first)
        folder=self.store.root/'automated'/'job.ABCD'
        f=folder/'lifecycle-restoration.json'
        r=json.loads(f.read_text());r['lab_origin_sha256']='0'*64
        f.write_bytes(_bytes(r))
        with self.assertRaises(DurableError):
            self.store.pending()

    def test_symlink_and_hardlink_refused(self):
        first=self.publish()
        folder=self.store.root/'automated'/'job.ABCD'
        file=folder/'lifecycle-snapshot.json'
        link=folder/'another.json'
        os.link(file,link)
        with self.assertRaises(DurableError):
            self.store.pending()
        link.unlink()
        file.unlink()
        file.symlink_to(self.source)
        with self.assertRaises(DurableError):
            self.store.pending()

    def test_precommit_orphan_not_a_mutation(self):
        root=self.store._jobdir('automated','job.ABCD',create=True)
        self.assertEqual(self.store.pending(),[])
        p=root/'.lab-durable-recovery'
        p.write_text('partial');p.chmod(0o600)
        self.assertEqual(self.store.pending(),[])
        (root/'untrusted').write_text('x')
        with self.assertRaises(DurableError):
            self.store.pending()

    def test_partial_final_resume(self):
        first=self.publish()
        self.write(self.end,first)
        self.write(self.done,receipt(first))
        folder=self.store.root/'automated'/'job.ABCD'
        (folder/'lifecycle-final.json').write_bytes(_bytes(first))
        (folder/'lifecycle-final.json').chmod(0o600)
        self.store.complete('automated','job.ABCD',self.end,self.done)
        self.assertEqual(self.store.pending(),[])

    def test_mount_qualification(self):
        root=Path('/var/db/zapret2-restyle/strategy-lab')
        self.assertTrue(persistent_fs('/dev/ada0p2 / ufs rw 1 1\n',root))
        self.assertTrue(persistent_fs('/dev/ada0p2 / ufs rw 1 1\nzroot/ROOT /var zfs rw 0 0',root))
        self.assertFalse(persistent_fs('/dev/ada0p2 / ufs rw 1 1\ntmpfs /var/db tmpfs rw 0 0',root))
        self.assertFalse(persistent_fs('/dev/ada0p2 / ufs rw 1 1\ntmpfs /var/db/zapret2-restyle/strategy-lab tmpfs rw 0 0',root))
        self.assertFalse(persistent_fs(''))

    def test_reserved_authority_fields_refused(self):
        original=snap()
        original['lab_job_id']='job.FORGED'
        self.write(self.source,original)
        with self.assertRaises(DurableError):
            self.store.capture('automated','job.ABCD',self.source)
        self.assertEqual(self.store.pending(),[])

    def test_read_pending_after_projection_disappears(self):
        first=self.publish()
        self.source.unlink()
        self.assertEqual(json.loads(self.store.read_pending('automated','job.ABCD')),first)
        with self.assertRaises(DurableError):
            self.store.read_pending('circular','job.ABCD')
        self.finish(first)
        self.assertIsNone(self.store.read_pending('automated','job.ABCD'))

    def test_single_use_stop_start_intents(self):
        first=self.publish(linked=True)
        with self.assertRaises(DurableError):
            self.store.authorize('automated','job.ABCD','start')
        self.store.authorize('automated','job.ABCD','stop')
        with self.assertRaises(DurableError):
            self.store.authorize('automated','job.ABCD','stop')
        self.store.authorize('automated','job.ABCD','start')
        # New process/store object, no volatile state: same durable fence.
        new=DurableStore(self.store.root,uid=os.getuid())
        with self.assertRaises(DurableError):
            new.authorize('automated','job.ABCD','start')
        self.finish(first)

    def test_stopped_never_authorizes_mutation(self):
        first=self.publish(state='STOPPED')
        for action in ('start','stop'):
            with self.assertRaises(DurableError):
                self.store.authorize('automated','job.ABCD',action)
        self.finish(first)

    def test_corrupt_intent_refused(self):
        self.publish()
        self.store.authorize('automated','job.ABCD','stop')
        p=self.store.root/'automated'/'job.ABCD'/'lifecycle-stop-intent.json'
        p.write_bytes(b'{"action":"stop"}\n')
        with self.assertRaises(DurableError):
            self.store.pending()

    def test_same_raw_args_do_not_hide_foreign_bound_owner(self):
        first=self.publish(linked=True)
        bad=restored(first)
        bad['runtime_args_hash']=first['runtime_args_hash']
        bad['bound_auto']['candidate_sha256']='0'*64
        self.write(self.end,bad)
        self.write(self.done,receipt(first))
        with self.assertRaises(DurableError):
            self.store.complete('automated','job.ABCD',self.end,self.done)

    def test_readonly_and_nested_mount_refused(self):
        root=Path('/var/db/zapret2-restyle/strategy-lab')
        self.assertFalse(persistent_fs('/dev/ada0p2 / ufs ro 1 1',root))
        self.assertFalse(persistent_fs('/dev/ada0p2 / ufs rw 1 1\ntmpfs '+str(root)+'/automated tmpfs rw 0 0',root))

    def test_unsafe_job_rejected(self):
        self.write(self.source,snap())
        for job in ('../etc','job.x','job.ABCD/../../','other.ABCD'):
            with self.assertRaises(DurableError):
                self.store.capture('automated',job,self.source)

if __name__=='__main__':
    unittest.main()
