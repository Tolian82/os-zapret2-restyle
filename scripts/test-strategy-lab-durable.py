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

class ColdCommittedObserverTests(unittest.TestCase):
    """Exercise the existing native cold dispatcher, not a physical acceptance test."""

    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        import strategy_lab_durable as durable
        self.durable = durable
        self.owner = {'id': '1' * 32, 'page': 'strategies', 'candidate': '2' * 64}
        self.record = {'phase': 'committed', 'detail': self.owner}
        self.store = Mock()
        self.store.read.return_value = self.record
        self.pin = Mock(return_value=None)
        self.gate = Mock(return_value={'safe_to_mutate': True})
        self.bound = Mock(return_value='stopped')
        self.tree, self.residue, self.zero, self.kernel, self.lock = (Mock() for _ in range(5))
        self.scope = Mock()
        self.semantic = Mock(return_value=snap('STOPPED'))
        self.saved = Mock(return_value=SimpleNamespace(returncode=0, stderr=b'', stdout=_bytes({
            'result': 'committed', 'snapshot': self.owner['candidate'], 'enabled': '0'})))
        modules = {
            'shared_apply_operation': SimpleNamespace(SharedApplyOperation=Mock(return_value=self.store),
                committed_owner=Mock(return_value=self.owner), committed_manifest=self.pin,
                native_lifecycle_gate=self.gate, native_bound_start_preflight=self.bound),
            'shared_apply_seal': SimpleNamespace(WORK=Path('/fixture/work')),
            'neutral_schema3_previous_physical': SimpleNamespace(_full_prior_tree=self.tree),
            'neutral_schema3_quiescent_preimage': SimpleNamespace(CHILD_PID='child', MONITOR_PID='monitor',
                DAEMON_PID='daemon', _zero_processes=self.zero, _empty_kernel=self.kernel,
                _reject_cold_recovery_residue=self.residue),
            'voice_live_inspect': SimpleNamespace(COMMON_ACTIVE=Path('/fixture/active')),
            'voice_ipfw_adapter': SimpleNamespace(require_lifecycle_lock=self.lock),
        }
        for p in (patch.dict(sys.modules, modules),
                  patch.object(durable, '_native_cold_scope', self.scope),
                  patch.object(durable, '_native_cold_semantics', self.semantic),
                  patch.object(durable.subprocess, 'run', self.saved)):
            p.start()
            self.addCleanup(p.stop)

    def observe(self):
        return self.durable.native_cold_stopped_evidence()

    def test_unbound_committed_uses_original_observers_without_auto_preflight(self):
        work = Path('/fixture/work') / self.owner['id']
        self.assertEqual(self.observe(), self.semantic.return_value)
        self.gate.assert_called_once_with('strategy-lab-native')
        self.tree.assert_called_once_with(work, Path('/fixture/active'), 0)
        self.saved.assert_called_once_with(['/usr/local/bin/php',
            '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php',
            'saved', self.owner['id'], 'strategies'], capture_output=True,
            timeout=12, check=False, pass_fds=(9,))
        self.residue.assert_called_once_with(Path('/fixture/active'))
        self.zero.assert_called_once_with(('child', 'monitor', 'daemon'))
        self.kernel.assert_called_once_with(work / 'release')
        self.bound.assert_not_called()
        self.lock.assert_called_once_with()
        self.assertEqual(self.store.read.call_count, 2)

    def test_noncommitted_or_incomplete_wal_never_probes_physical_owner(self):
        for record in (None, {**self.record, 'phase': 'restored'},
                       *({**self.record, key: {}} for key in ('stop_force', 'stop_cleanup', 'found', 'failure'))):
            with self.subTest(record=record), self.assertRaisesRegex(DurableError, 'cold-common-owner-required'):
                self.store.read.return_value = record
                self.observe()
        for observer in (self.gate, self.tree, self.saved, self.residue, self.zero, self.kernel, self.bound, self.semantic):
            observer.assert_not_called()

    def test_unbound_refuses_saved_config_mismatch_and_gate_refusal(self):
        self.gate.return_value = {'safe_to_mutate': False}
        with self.assertRaisesRegex(DurableError, 'cold-common-gate'):
            self.observe()
        self.tree.assert_not_called()
        self.saved.assert_not_called()
        self.gate.return_value = {'safe_to_mutate': True}
        self.saved.return_value.stdout = _bytes({'result': 'committed', 'snapshot': '3' * 64, 'enabled': '0'})
        with self.assertRaisesRegex(DurableError, 'cold-saved-config'):
            self.observe()
        self.residue.assert_not_called()
        self.zero.assert_not_called()
        self.kernel.assert_not_called()
        self.semantic.assert_not_called()

    def test_bound_preflight_failure_cannot_fall_back_to_unbound(self):
        self.pin.return_value = {'schema': 1}
        self.bound.return_value = 'running'
        with self.assertRaisesRegex(DurableError, 'cold-bound-owner-not-stopped'):
            self.observe()
        self.bound.assert_called_once_with(self.owner['id'], 'strategies')
        for observer in (self.gate, self.tree, self.saved, self.residue, self.zero, self.kernel, self.semantic):
            observer.assert_not_called()

    def test_unbound_wal_drift_refuses_final_observation(self):
        self.store.read.side_effect = [self.record, {**self.record, 'phase': 'restored'}]
        with self.assertRaisesRegex(DurableError, 'cold-journal-drift'):
            self.observe()
        self.semantic.assert_called_once_with()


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

    def test_retention_both_namespaces_reserves_incoming_slot(self):
        for kind in ('automated', 'circular'):
            for i in range(3):
                job = 'job.Ret' + str(i)
                first = self.publish(kind, job, state='STOPPED')
                self.finish(first, kind, job)
                path = self.store._jobdir(kind, job) / 'lifecycle-restoration.json'
                os.utime(path, ns=(1000000000 + i, 1000000000 + i))
        self.store.prune_resolved('automated', limit=2)
        self.assertEqual(sorted(p.name for p in (self.store.root/'automated').iterdir()),
                         ['job.Ret2'])
        self.assertEqual(sorted(p.name for p in (self.store.root/'circular').iterdir()),
                         ['job.Ret1', 'job.Ret2'])
        self.assertEqual(self.store.pending(), [])
        first = self.publish('automated', 'job.Next', state='STOPPED')
        self.finish(first, 'automated', 'job.Next')
        self.assertEqual(len(list((self.store.root/'automated').iterdir())), 2)

    def test_retention_pending_or_corrupt_never_removes_history(self):
        first = self.publish(state='STOPPED')
        self.finish(first)
        old = self.store._jobdir('automated', 'job.ABCD')
        before = {p.name: p.read_bytes() for p in old.iterdir()}
        self.publish('circular', 'job.Wait', state='STOPPED')
        with self.assertRaises(DurableError):
            self.store.prune_resolved('automated', limit=1)
        self.assertEqual(before, {p.name: p.read_bytes() for p in old.iterdir()})
        self.assertEqual(self.store.pending(), [('circular', 'job.Wait')])
        self.finish(snap('STOPPED'), 'circular', 'job.Wait')
        path = old/'lifecycle-restoration.json'
        proof = json.loads(path.read_text())
        proof['lab_origin_sha256'] = '0'*64
        self.write(path, proof)
        with self.assertRaises(DurableError):
            self.store.prune_resolved('automated', limit=1)
        self.assertTrue(old.is_dir())

    def test_retention_interrupted_detach_and_foreign_artifacts(self):
        from unittest.mock import patch
        first = self.publish(state='STOPPED')
        self.finish(first)
        old = self.store._jobdir('automated', 'job.ABCD')
        with patch.object(self.store, '_finish_retired_group', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.store.prune_resolved('automated', limit=1)
        staged = self.store.root/'.retention'/'automated'/'job.ABCD'
        self.assertFalse(old.exists())
        self.assertTrue(staged.is_dir())
        self.assertEqual(self.store.pending(), [])
        (staged/'lifecycle-final.json').unlink()
        self.store.prune_resolved('automated', limit=1)
        self.assertFalse(staged.exists())
        first = self.publish(state='STOPPED')
        self.finish(first)
        old = self.store._jobdir('automated', 'job.ABCD')
        (old/'foreign').write_text('preserve')
        self.store.prune_resolved('automated', limit=1)
        self.assertEqual((old/'foreign').read_text(), 'preserve')
        self.assertEqual(self.store.pending(), [])

    def test_before_any_job(self):
        self.assertEqual(self.store.pending(),[])

    def test_kernel_boot_identity(self):
        from types import SimpleNamespace
        from strategy_lab_durable import kernel_boot_id
        def run(result):
            def runner(argv, **kwargs):
                self.assertEqual(argv, ['/sbin/sysctl', '-b', 'kern.boot_id'])
                return result
            return runner
        raw = bytes(range(16))
        self.assertEqual(kernel_boot_id(run(SimpleNamespace(returncode=0, stdout=raw,
                                                            stderr=b''))), raw.hex())
        for rc, out, err in ((1, raw, b''), (0, raw, b'error'), (0, raw[:15], b''),
                             (0, raw + b'\n', b''), (0, bytes(16), b''),
                             (0, 'x'*16, b'')):
            with self.subTest(rc=rc, out=out, err=err), self.assertRaises(DurableError):
                kernel_boot_id(run(SimpleNamespace(returncode=rc, stdout=out, stderr=err)))

    def test_cold_stopped_both_namespaces_and_partial_final(self):
        context = {'kernel_boot_id':'1'*32, 'common_journal_sha256':'a'*64}
        current = {**context, 'kernel_boot_id':'2'*32}
        final = snap('STOPPED')
        for kind in ('automated', 'circular'):
            with self.subTest(kind=kind):
                self.store = DurableStore(self.home/(kind+'-cold'), uid=os.getuid())
                self.write(self.source, {**final, **context})
                self.store.capture(kind, 'job.ABCD', self.source)
                self.source.unlink()
                folder = self.store.root/kind/'job.ABCD'
                before = (folder/'lifecycle-snapshot.json').read_bytes()
                if kind == 'circular':
                    self.write(folder/'lifecycle-final.json', final)
                self.assertTrue(self.store.complete_cold_stopped(lambda: current, lambda: final))
                self.assertEqual(self.store.pending(), [])
                done = json.loads((folder/'lifecycle-restoration.json').read_bytes())
                self.assertEqual(done['cold_recovery_boot_id'], current['kernel_boot_id'])
                self.assertEqual(done['initial_state'], 'STOPPED')
                self.assertEqual((folder/'lifecycle-snapshot.json').read_bytes(), before)
                self.assertFalse((folder/'lifecycle-start-intent.json').exists())
                self.assertFalse((folder/'lifecycle-stop-intent.json').exists())
                self.assertFalse(self.store.complete_cold_stopped(self.fail, self.fail))

    def test_cold_stopped_refusals_preserve_pending(self):
        original = {'kernel_boot_id':'1'*32, 'common_journal_sha256':'a'*64}
        current = {**original, 'kernel_boot_id':'2'*32}
        final = snap('STOPPED')
        cases = [
            ('legacy', final, current, None),
            ('same-boot', {**final, **original}, original, None),
            ('no-common-owner', {**final, **original, 'common_journal_sha256':None}, current, None),
            ('changed-journal', {**final, **original}, {**current, 'common_journal_sha256':'b'*64}, None),
            ('running', {**snap(), **original}, current, None),
            ('changed-config', {**final, **original}, current, {**final, 'effective_config_hash':'c'*64}),
            ('changed-args', {**final, **original}, current, {**final, 'runtime_args_hash':'c'*64}),
            ('engine-present', {**final, **original}, current, snap()),
            ('kernel-residue', {**final, **original}, current, {**final, 'normal_firewall_hash':'b'*64}),
        ]
        for name, initial, now, observed in cases:
            with self.subTest(name=name):
                self.store = DurableStore(self.home/name, uid=os.getuid())
                self.write(self.source, initial)
                self.store.capture('automated', 'job.ABCD', self.source)
                folder = self.store.root/'automated'/'job.ABCD'
                def files():
                    return {p.name:(p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                            for p in folder.iterdir()}
                before = files()
                with self.assertRaises(DurableError):
                    self.store.complete_cold_stopped(lambda: now,
                        self.fail if observed is None else lambda: observed)
                self.assertEqual(files(), before)
                self.assertEqual(self.store.pending(), [('automated', 'job.ABCD')])

    def test_cold_context_recheck_and_failed_observer(self):
        context = {'kernel_boot_id':'1'*32, 'common_journal_sha256':'a'*64}
        current = {**context, 'kernel_boot_id':'2'*32}
        final = snap('STOPPED')
        self.write(self.source, {**final, **context})
        self.store.capture('automated', 'job.ABCD', self.source)
        folder = self.store.root/'automated'/'job.ABCD'
        def residue():
            raise DurableError('cold-lab-residue')
        with self.assertRaises(DurableError):
            self.store.complete_cold_stopped(lambda: current, residue)
        observations = iter((current, {**current, 'common_journal_sha256':'b'*64}))
        with self.assertRaises(DurableError):
            self.store.complete_cold_stopped(lambda: next(observations), lambda: final)
        self.assertEqual(set(p.name for p in folder.iterdir()), {'lifecycle-snapshot.json'})
        self.assertEqual(self.store.pending(), [('automated', 'job.ABCD')])

    def test_cold_metadata_and_same_boot_fence(self):
        from unittest.mock import patch
        from strategy_lab_durable import _require_same_boot
        context = {'kernel_boot_id':'1'*32, 'common_journal_sha256':'a'*64}
        for bad in ({'kernel_boot_id':'1'*32}, {**context, 'kernel_boot_id':'0'*32},
                    {**context, 'common_journal_sha256':'broken'}):
            self.write(self.source, {**snap('STOPPED'), **bad})
            with self.assertRaises(DurableError):
                self.store.capture('automated', 'job.ABCD', self.source)
        initial = {**snap('STOPPED'), **context}
        with patch('strategy_lab_durable.kernel_boot_id', return_value='2'*32):
            with self.assertRaises(DurableError):
                _require_same_boot(initial)
        with patch('strategy_lab_durable.kernel_boot_id', return_value='1'*32):
            _require_same_boot(initial)
        self.write(self.source, initial)
        self.store.capture('automated', 'job.ABCD', self.source)
        self.write(self.end, snap('STOPPED'))
        self.write(self.done, {**receipt(initial), 'cold_recovery_boot_id':'2'*32})
        with self.assertRaises(DurableError):
            self.store.complete('automated', 'job.ABCD', self.end, self.done)
        self.assertEqual(self.store.pending(), [('automated', 'job.ABCD')])

    def cold_running_fixture(self, kind='automated', linked=True, state='RUNNING'):
        original = {'kernel_boot_id':'1'*32, 'common_journal_sha256':'a'*64}
        current = {**original, 'kernel_boot_id':'2'*32}
        first = {**snap(state, linked), **original}
        self.write(self.source, first)
        self.store.capture(kind, 'job.ABCD', self.source)
        self.source.unlink()
        folder = self.store.root/kind/'job.ABCD'
        stopped = snap('STOPPED')
        return first, current, stopped, folder

    def test_cold_terminal_retirement_preserves_intent_and_leaves_start_separate(self):
        for kind in ('automated', 'circular'):
            with self.subTest(kind=kind):
                self.store = DurableStore(self.home/(kind+'-retire'), uid=os.getuid())
                first, current, stopped, folder = self.cold_running_fixture(kind)
                self.store.authorize(kind, 'job.ABCD', 'stop')
                before = {p.name:p.read_bytes() for p in folder.iterdir()}
                calls = []
                observed = lambda: ('1'*32, stopped)
                self.assertTrue(self.store.repair_cold_retirement(lambda: current,
                    observed, lambda: calls.append('repair'), observed))
                self.assertEqual(calls, ['repair'])
                self.assertEqual(before, {p.name:p.read_bytes() for p in folder.iterdir()})
                self.assertEqual(self.store.pending(), [(kind, 'job.ABCD')])
                self.assertEqual(self.store.authorize_cold_running(lambda: current, observed), '1'*32)
                with self.assertRaises(DurableError):
                    self.store.repair_cold_retirement(lambda: current, self.fail, self.fail, self.fail)

    def test_cold_terminal_retirement_admission_refusals(self):
        for name in ('same-boot','no-stop','start-attempted','journal-drift','foreign-owner',
                     'config-drift','args-drift','running','partial-final','context-drift'):
            with self.subTest(name=name):
                self.store = DurableStore(self.home/name, uid=os.getuid())
                first, current, stopped, folder = self.cold_running_fixture()
                if name != 'no-stop': self.store.authorize('automated', 'job.ABCD', 'stop')
                if name == 'start-attempted': self.store.authorize('automated', 'job.ABCD', 'start')
                if name == 'same-boot': current['kernel_boot_id'] = first['kernel_boot_id']
                if name == 'journal-drift': current['common_journal_sha256'] = 'b'*64
                if name == 'config-drift': stopped['effective_config_hash'] = 'c'*64
                if name == 'args-drift': stopped['runtime_args_hash'] = 'c'*64
                if name == 'running': stopped = snap('RUNNING')
                if name == 'partial-final': self.write(folder/'lifecycle-final.json', stopped)
                owner = '9'*32 if name == 'foreign-owner' else '1'*32
                observations = iter((current, {**current, 'common_journal_sha256':'c'*64}))
                reader = (lambda: next(observations)) if name == 'context-drift' else lambda: current
                before = {p.name:p.read_bytes() for p in folder.iterdir()}
                with self.assertRaises(DurableError):
                    self.store.repair_cold_retirement(reader, lambda: (owner, stopped), self.fail, self.fail)
                self.assertEqual(before, {p.name:p.read_bytes() for p in folder.iterdir()})

    def test_cold_terminal_retirement_failure_and_readback_drift(self):
        for name in ('repair-refusal', 'retired-drift', 'context-drift'):
            with self.subTest(name=name):
                self.store = DurableStore(self.home/name, uid=os.getuid())
                first, current, stopped, folder = self.cold_running_fixture()
                self.store.authorize('automated', 'job.ABCD', 'stop')
                before = {p.name:p.read_bytes() for p in folder.iterdir()}
                def repair():
                    if name == 'repair-refusal': raise DurableError('archive-refused')
                    if name == 'context-drift': current['common_journal_sha256'] = 'b'*64
                observed = lambda: ('1'*32, stopped)
                # Return a distinct object to model readback change, not mutation of initial input.
                retired = lambda: ('1'*32, {**stopped, 'runtime_args_hash':'c'*64}) if name == 'retired-drift' else observed()
                reader = lambda: current.copy()
                with self.assertRaises(DurableError):
                    self.store.repair_cold_retirement(reader, observed, repair, retired)
                self.assertEqual(before, {p.name:p.read_bytes() for p in folder.iterdir()})
                self.assertEqual(self.store.pending(), [('automated', 'job.ABCD')])

    def test_cold_terminal_executor_selects_only_original_archive_route(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from strategy_lab_durable import native_cold_terminal_repair
        for acked, action in ((False, '--retire-terminal-only'),
                              (True, '--retire-acked-terminal')):
            with self.subTest(acked=acked):
                for rc, out, err in ((0, b'auto-detect-retire=idle\n', b''),
                                     (0, b'auto-detect-retire=processed\n', b''),
                                     (69, b'', b''), (0, b'auto-detect-retire=idle\n', b'warning')):
                    with patch('strategy_lab_durable._native_cold_scope') as scope, \
                         patch('strategy_lab_durable.subprocess.run', return_value=
                               SimpleNamespace(returncode=rc, stdout=out, stderr=err)) as runner:
                        if rc == 0 and out == b'auto-detect-retire=idle\n' and not err:
                            native_cold_terminal_repair(acked_terminal=acked)
                            self.assertEqual(scope.call_count, 2)
                        else:
                            with self.assertRaises(DurableError):
                                native_cold_terminal_repair(acked_terminal=acked)
                            self.assertEqual(scope.call_count, 1)
                        runner.assert_called_once()
                        self.assertEqual(runner.call_args.args[0][-1], action)
                        self.assertEqual(runner.call_args.kwargs['pass_fds'], (9,))

    def test_cold_terminal_retirement_no_pending_is_noop(self):
        self.assertFalse(self.store.repair_cold_retirement(self.fail, self.fail, self.fail, self.fail))

    def test_cold_boot_route_selects_without_action_authority(self):
        self.assertEqual(self.store.cold_boot_route(self.fail), 'none')
        first, current, stopped, folder = self.cold_running_fixture()
        with self.assertRaises(DurableError):
            self.store.cold_boot_route(lambda: current)
        self.store.authorize('automated', 'job.ABCD', 'stop')
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        self.assertEqual(self.store.cold_boot_route(lambda: current), 'running-start')
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})
        with self.assertRaises(DurableError):
            self.store.cold_boot_route(lambda: {**current, 'kernel_boot_id': first['kernel_boot_id']})
        with self.assertRaises(DurableError):
            self.store.cold_boot_route(lambda: {**current, 'common_journal_sha256': 'c'*64})
        self.store.authorize_cold_running(lambda: current, lambda: ('1'*32, stopped))
        self.assertEqual(self.store.cold_boot_route(lambda: current), 'running-receipt')
        self.store = DurableStore(self.home/'stopped-route', uid=os.getuid())
        self.cold_running_fixture(linked=False, state='STOPPED')
        self.assertEqual(self.store.cold_boot_route(self.fail), 'stopped')

    def test_cold_nonauto_running_single_start_and_same_owner_receipt(self):
        owner = {'id': '1'*32, 'page': 'strategies', 'candidate': '2'*64}
        first = {**snap(), 'nonauto_owner': owner,
                 'kernel_boot_id': '1'*32, 'common_journal_sha256': 'a'*64}
        current = {'kernel_boot_id':'2'*32, 'common_journal_sha256':'a'*64}
        self.write(self.source, first)
        self.store.capture('automated', 'job.ABCD', self.source)
        with self.assertRaises(DurableError):
            self.store.cold_boot_route(lambda: current)
        self.store.authorize('automated', 'job.ABCD', 'stop')
        self.assertEqual(self.store.cold_boot_route(lambda: current), 'running-nonauto-start')
        stopped = snap('STOPPED')
        self.assertEqual(self.store.authorize_cold_running(lambda: current,
                         lambda: (owner['id'], stopped), nonauto=True), owner['id'])
        self.assertEqual(self.store.cold_boot_route(lambda: current), 'running-nonauto-receipt')
        with self.assertRaises(DurableError):
            self.store.authorize_cold_running(lambda: current, self.fail, nonauto=True)
        final = {**snap(), 'nonauto_owner': owner}
        with self.assertRaises(DurableError):
            self.store.complete_cold_running(lambda: {**current, 'common_journal_sha256':'b'*64},
                lambda: (owner['id'], final), nonauto=True)
        with self.assertRaises(DurableError):
            self.store.complete_cold_running(lambda: current,
                lambda: ('3'*32, final), nonauto=True)
        self.assertTrue(self.store.complete_cold_running(lambda: current,
                         lambda: (owner['id'], final), nonauto=True))
        self.assertEqual(self.store.pending(), [])

    def test_cold_running_single_start_then_complete_both_namespaces(self):
        for kind in ('automated','circular'):
            with self.subTest(kind=kind):
                self.store = DurableStore(self.home/(kind+'-running'), uid=os.getuid())
                first, current, stopped, folder = self.cold_running_fixture(kind)
                self.store.authorize(kind, 'job.ABCD', 'stop')
                read = lambda: ('1'*32, stopped)
                self.assertEqual(self.store.authorize_cold_running(lambda: current, read), '1'*32)
                before = {p.name:p.read_bytes() for p in folder.iterdir()}
                with self.assertRaises(DurableError):
                    self.store.authorize_cold_running(lambda: current, self.fail)
                self.assertEqual(before, {p.name:p.read_bytes() for p in folder.iterdir()})
                after = restored(first)
                after.pop('kernel_boot_id'); after.pop('common_journal_sha256')
                new = {**current, 'common_journal_sha256':'b'*64}
                self.assertTrue(self.store.complete_cold_running(lambda: new, lambda: ('6'*32, after)))
                self.assertEqual(self.store.pending(), [])
                done = json.loads((folder/'lifecycle-restoration.json').read_bytes())
                self.assertEqual(done['cold_recovery_boot_id'], '2'*32)
                self.assertEqual(done['final_state'], 'RUNNING')
                self.assertEqual(before['lifecycle-start-intent.json'],
                                 (folder/'lifecycle-start-intent.json').read_bytes())
                self.assertIsNone(self.store.authorize_cold_running(self.fail, self.fail))
                self.assertFalse(self.store.complete_cold_running(self.fail, self.fail))

    def test_cold_running_admission_refusals(self):
        for name in ('same-boot','no-stop','start-attempted','journal-drift','config-drift',
                     'args-drift','foreign-owner','residue','final-present','context-drift'):
            with self.subTest(name=name):
                self.store = DurableStore(self.home/name, uid=os.getuid())
                first, current, stopped, folder = self.cold_running_fixture()
                if name != 'no-stop':
                    self.store.authorize('automated','job.ABCD','stop')
                if name == 'start-attempted':
                    self.store.authorize('automated','job.ABCD','start')
                if name == 'same-boot': current['kernel_boot_id'] = first['kernel_boot_id']
                if name == 'journal-drift': current['common_journal_sha256'] = 'b'*64
                if name == 'config-drift': stopped['effective_config_hash'] = 'c'*64
                if name == 'args-drift': stopped['runtime_args_hash'] = 'c'*64
                owner = '9'*32 if name == 'foreign-owner' else '1'*32
                def evidence():
                    if name == 'residue': raise DurableError('residue')
                    return owner, stopped
                if name == 'final-present': self.write(folder/'lifecycle-final.json', stopped)
                observations = iter((current, {**current,'common_journal_sha256':'c'*64}))
                reader = (lambda: next(observations)) if name == 'context-drift' else lambda: current
                before = {p.name:(p.stat().st_ino,p.stat().st_mtime_ns,p.read_bytes()) for p in folder.iterdir()}
                with self.assertRaises(DurableError):
                    self.store.authorize_cold_running(reader, evidence)
                self.assertEqual(before, {p.name:(p.stat().st_ino,p.stat().st_mtime_ns,p.read_bytes()) for p in folder.iterdir()})
                self.assertEqual(self.store.pending(), [('automated','job.ABCD')])

    def test_cold_running_after_attempt_no_replay_and_no_false_receipt(self):
        for name in ('same-owner','wrong-predecessor','wrong-candidate','wrong-args',
                     'wrong-config','wrong-firewall','not-running','journal-not-changed',
                     'wrong-live-owner','no-start-intent','partial-final-drift'):
            with self.subTest(name=name):
                self.store = DurableStore(self.home/name, uid=os.getuid())
                first, current, stopped, folder = self.cold_running_fixture()
                self.store.authorize('automated','job.ABCD','stop')
                if name != 'no-start-intent': self.store.authorize('automated','job.ABCD','start')
                after = restored(first)
                after.pop('kernel_boot_id'); after.pop('common_journal_sha256')
                if name == 'same-owner': after = {k:v for k,v in first.items() if k not in current}
                if name == 'wrong-predecessor': after['bound_auto']['previous_id'] = '9'*32
                if name == 'wrong-candidate': after['bound_auto']['candidate_sha256'] = '9'*64
                if name == 'wrong-args': after['bound_auto']['canonical_args_sha256'] = '9'*64
                if name == 'wrong-config': after['effective_config_hash'] = '9'*64
                if name == 'wrong-firewall': after['normal_firewall_hash'] = '9'*64
                if name == 'not-running': after = stopped
                if name != 'journal-not-changed': current['common_journal_sha256'] = 'b'*64
                owner = '9'*32 if name == 'wrong-live-owner' else '6'*32
                if name == 'partial-final-drift': self.write(folder/'lifecycle-final.json', stopped)
                before = {p.name:p.read_bytes() for p in folder.iterdir()}
                with self.assertRaises(DurableError):
                    self.store.complete_cold_running(lambda: current, lambda: (owner, after))
                self.assertEqual(before, {p.name:p.read_bytes() for p in folder.iterdir()})
                self.assertEqual(self.store.pending(), [('automated','job.ABCD')])
                if name != 'no-start-intent':
                    with self.assertRaises(DurableError):
                        self.store.authorize_cold_running(lambda: current, self.fail)

    def test_cold_running_receipt_requires_start_intent_on_readback(self):
        first, current, stopped, folder = self.cold_running_fixture()
        self.store.authorize('automated','job.ABCD','stop')
        self.store.authorize_cold_running(lambda: current, lambda: ('1'*32, stopped))
        current['common_journal_sha256'] = 'b'*64
        after = restored(first)
        after.pop('kernel_boot_id'); after.pop('common_journal_sha256')
        self.write(folder/'lifecycle-final.json', after)
        self.assertTrue(self.store.complete_cold_running(lambda: current, lambda: ('6'*32, after)))
        (folder/'lifecycle-start-intent.json').unlink()
        with self.assertRaises(DurableError):
            self.store.pending()

    def test_cold_running_rejects_unbound_and_stopped(self):
        for name, state in (('unbound', 'RUNNING'), ('stopped','STOPPED')):
            self.store = DurableStore(self.home/name, uid=os.getuid())
            first, current, stopped, folder = self.cold_running_fixture(linked=False, state=state)
            with self.assertRaises(DurableError):
                self.store.authorize_cold_running(lambda: current, self.fail)
            with self.assertRaises(DurableError):
                self.store.complete_cold_running(lambda: current, self.fail)
            self.assertEqual(self.store.pending(), [('automated','job.ABCD')])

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

    def test_capture_durability_boundaries_fail_before_stop_authority(self):
        """Actual filesystem capture; interrupt every publication barrier once.

        No product hook, no native physical mutation. A refused capture cannot
        return the Stage10 success required by the existing Stop dispatcher.
        Once rename succeeds, preserve the unresolved record for re-attestation
        instead of deleting it or pretending that an action took place.
        """
        import stat
        from unittest.mock import patch

        original = snap(linked=True)
        self.write(self.source, original)
        real_fsync, real_replace = os.fsync, os.replace
        for kind in ('automated', 'circular'):
            for failure in ('root-sync', 'namespace-sync', 'job-sync',
                            'file-fsync', 'rename', 'record-dir-sync',
                            'record-readback', 'capture-readback'):
                with self.subTest(kind=kind, failure=failure):
                    store = DurableStore(self.home / (kind + '-' + failure), uid=os.getuid())
                    folder = store.root / kind / 'job.ABCD'
                    snapshot = folder / 'lifecycle-snapshot.json'
                    real_sync, real_file, real_verify = store._sync, store._file, store.verify
                    fired = []
                    def fail():
                        fired.append(failure)
                        raise OSError('injected-' + failure)

                    def sync(path):
                        if ((failure == 'root-sync' and path == store.root.parent) or
                            (failure == 'namespace-sync' and path == store.root) or
                            (failure == 'job-sync' and path == folder.parent) or
                            (failure == 'record-dir-sync' and path == folder)):
                            fail()
                        return real_sync(path)

                    def fsync(fd):
                        if failure == 'file-fsync' and stat.S_ISREG(os.fstat(fd).st_mode):
                            fail()
                        return real_fsync(fd)

                    def replace(source, target):
                        if failure == 'rename' and Path(target) == snapshot:
                            fail()
                        return real_replace(source, target)

                    def read(path):
                        if failure == 'record-readback' and path == snapshot:
                            fail()
                        return real_file(path)

                    def verify(*args):
                        if failure == 'capture-readback':
                            fail()
                        return real_verify(*args)

                    with patch.object(store, '_sync', side_effect=sync), \
                         patch('strategy_lab_durable.os.fsync', side_effect=fsync), \
                         patch('strategy_lab_durable.os.replace', side_effect=replace), \
                         patch.object(store, '_file', side_effect=read), \
                         patch.object(store, 'verify', side_effect=verify):
                        with self.assertRaisesRegex(OSError, 'injected-' + failure):
                            store.capture(kind, 'job.ABCD', self.source)
                    self.assertEqual(fired, [failure])
                    self.assertEqual(self.source.read_bytes(), _bytes(original))
                    # Inspect with a new store after removing the injected failure.
                    # Neither Stop nor Start intent nor a completion is invented.
                    observed = DurableStore(store.root, uid=os.getuid())
                    for name in ('lifecycle-stop-intent.json', 'lifecycle-start-intent.json',
                                 'lifecycle-final.json', 'lifecycle-restoration.json'):
                        self.assertFalse((folder / name).exists())
                    self.assertFalse(any(folder.glob('.lab-durable-*')))
                    if failure in ('record-dir-sync', 'record-readback', 'capture-readback'):
                        self.assertEqual(observed.pending(), [(kind, 'job.ABCD')])
                        self.assertEqual(observed.read_pending(kind, 'job.ABCD'), _bytes(original))
                        before = snapshot.read_bytes()
                        with self.assertRaises(DurableError):
                            observed.capture(kind, 'job.ABCD', self.source)
                        self.assertEqual(snapshot.read_bytes(), before)
                    else:
                        self.assertFalse(snapshot.exists())
                        self.assertEqual(observed.pending(), [])
                        with self.assertRaises(DurableError):
                            observed.authorize(kind, 'job.ABCD', 'stop')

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

class BoundInertLabAdmissionTests(unittest.TestCase):
    def test_exact_native_state_and_scope(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        import strategy_lab_durable as d
        owner = {'id': '1' * 32, 'page': 'strategies', 'candidate': '2' * 64}
        record = {'phase': 'committed', 'detail': owner, 'manifest': {'schema': 1}}
        model = {'hostlist': {'mode': 'list'}, 'general': {'enabled': '1'}}
        class ProjectionError(ValueError):
            pass
        start = Mock(return_value='running')
        stopped = Mock(return_value=1)
        legacy = Mock(return_value={'safe_to_mutate': True})
        modules = {
            'config_projection_opnsense': SimpleNamespace(xml_snapshot=lambda _: model,
                NativeProjectionError=ProjectionError),
            'shared_apply_operation': SimpleNamespace(
                committed_owner=lambda r: r['detail'],
                committed_manifest=lambda r: r.get('manifest'),
                native_lifecycle_gate=legacy, native_bound_start_preflight=start,
                native_bound_stopped_gui_gate=stopped),
        }
        with patch.dict(sys.modules, modules), patch.object(d, '_native_cold_scope'):
            self.assertEqual(d._native_nonauto_preflight(record, b'saved', expected='either'), owner)
            self.assertEqual(d._native_nonauto_preflight(record, b'saved', expected='running'), owner)
            self.assertTrue(d._nonauto_running_scope(record, owner, b'saved'))
            with self.assertRaisesRegex(DurableError, 'nonauto-enabled-preflight'):
                d._native_nonauto_preflight(record, b'saved')
            start.return_value = 'stopped'
            self.assertEqual(d._native_nonauto_preflight(record, b'saved'), owner)
            with self.assertRaisesRegex(DurableError, 'nonauto-enabled-preflight'):
                d._native_nonauto_preflight(record, b'saved', expected='running')
            start.return_value = 'unknown'
            with self.assertRaises(DurableError):
                d._native_nonauto_preflight(record, b'saved', expected='either')
            start.return_value = 'running'
            owner['page'] = 'voice'
            self.assertFalse(d._nonauto_running_scope(record, owner, b'saved'))
            with self.assertRaises(DurableError):
                d._native_nonauto_preflight(record, b'saved', expected='either')
            owner['page'] = 'strategies'
            model['general']['enabled'] = '0'
            self.assertFalse(d._nonauto_running_scope(record, owner, b'saved'))
            self.assertEqual(d._native_nonauto_preflight(record, b'saved'), owner)
            with self.assertRaises(DurableError):
                d._native_nonauto_preflight(record, b'saved', expected='running')
            model['general']['enabled'] = '1'
            record['failure'] = {}
            with self.assertRaises(DurableError):
                d._native_nonauto_preflight(record, b'saved', expected='either')
            record.pop('failure')
            record['manifest']['schema'] = 2
            with self.assertRaises(DurableError):
                d._native_nonauto_preflight(record, b'saved', expected='either')
            legacy.assert_not_called()


if __name__=='__main__':
    unittest.main()
