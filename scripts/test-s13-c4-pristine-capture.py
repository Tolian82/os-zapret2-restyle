#!/usr/bin/env python3
"""Pristine Stage10 proof: portable coordinator/authority and native G05/G03."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = Path('/usr/local/opnsense/scripts/OPNsense/Zapret')
CHECKOUT = ROOT / 'src/opnsense/scripts/OPNsense/Zapret'
NATIVE = (sys.argv[1:] in (['--native'], ['--prepare-boot'], ['--verify-boot']) or
          (len(sys.argv) == 3 and sys.argv[1] in ('--prepare-nonauto-boot', '--verify-nonauto-boot')))
sys.path.insert(0, str((INSTALLED if NATIVE else CHECKOUT) / 'backend'))
import strategy_lab_durable as durable


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.store = durable.DurableStore(self.home / 'durable', uid=os.geteuid())
        self.kind, self.job = 'automated', 'job.ABCD'
        self.identity = 'a' * 64
        self.context = {'kernel_boot_id': 'b' * 32, 'common_journal_sha256': None}
        self.config = b'old config\n'
        self.image = b'canonical\n'
        self.before = (b'saved', None, b'schema', 'empty-kernel', 'list-inodes')
        self.hook = lambda: None
        self.calls = []

    def semantic(self):
        return {'schema': 1, 'source': 'zapret_service', 'state': 'STOPPED',
                'child_running': False, 'supervisor_running': False,
                'runtime_args_hash': 'missing', 'normal_firewall_hash': 'empty',
                'bound_auto': None, 'effective_config_hash': hashlib.sha256(self.config).hexdigest()}

    def render(self, saved, *, owner_xml):
        self.assertEqual((saved, owner_xml), self.before[:2])
        self.calls.append('render')
        return {'zapret.conf': self.image}

    def publish(self, images, *, attest):
        self.assertFalse(self.store.pending())
        self.assertTrue(attest())
        self.calls.append('publish')
        self.hook()
        self.config = images['zapret.conf']
        return 'canonicalized'

    def capture(self):
        return durable._capture_canonical_stopped(self.store, self.kind, self.job,
            observe=lambda: self.before, semantics=self.semantic, context=lambda: self.context.copy(),
            render=self.render, publish=self.publish, pristine_identity=self.identity)

    def test_nonauto_owner_selection_and_original_preflight(self):
        import strategy_lab_durable as durable
        from unittest.mock import Mock
        from types import SimpleNamespace
        owner = {'id': 'a' * 32, 'page': 'strategies', 'candidate': 'b' * 64}
        record = {'phase': 'committed', 'detail': owner}
        native = SimpleNamespace(committed_owner=lambda r: r['detail'],
            committed_manifest=lambda r: r.get('manifest'),
            native_lifecycle_gate=Mock(return_value={'safe_to_mutate': True}),
            native_bound_stopped_gui_gate=Mock(return_value=1),
            native_bound_start_preflight=Mock(return_value='stopped'))
        class ProjectionError(ValueError):
            pass
        def project(raw):
            if raw == b'unknown':
                raise ProjectionError()
            mode, enabled = raw.decode().split(':')
            return {'hostlist': {'mode': mode}, 'general': {'enabled': enabled}}
        projection = SimpleNamespace(xml_snapshot=project, NativeProjectionError=ProjectionError)
        with patch.dict(sys.modules, {'shared_apply_operation': native,
                                      'config_projection_opnsense': projection}), \
             patch.object(durable, '_native_cold_scope'):
            self.assertEqual(durable._native_nonauto_preflight(record, b'list:1'), owner)
            bound = {**record, 'manifest': {'schema': 1}}
            self.assertEqual(durable._native_nonauto_preflight(bound, b'all:0'), owner)
            self.assertEqual(durable._native_nonauto_preflight(bound, b'list:1'), owner)
            native.native_lifecycle_gate.assert_called_once_with('strategy-lab-native')
            native.native_bound_stopped_gui_gate.assert_called_once_with()
            native.native_bound_start_preflight.assert_called_once_with(owner['id'], 'strategies')
            for row, raw in ((record, b'auto:1'), (record, b'unknown'),
                             ({**record, 'manifest': {'schema': 2}}, b'list:1'),
                             ({**record, 'phase': 'restored'}, b'list:1'),
                             ({**record, 'stop_cleanup': {}}, b'list:1'),
                             ({**record, 'found': {}}, b'list:0')):
                with self.subTest(row=row, raw=raw):
                    self.assertIsNone(durable._nonauto_stopped_owner(row, raw))
            native.native_bound_start_preflight.return_value = 'running'
            with self.assertRaisesRegex(durable.DurableError, 'nonauto-enabled-preflight'):
                durable._native_nonauto_preflight(bound, b'all:1')

    def test_native_proof_sealed_after_canonical_publication(self):
        raw = self.capture()
        self.assertEqual(self.calls, ['render', 'publish'])
        self.assertEqual(self.store.read_pending(self.kind, self.job), raw)
        self.assertEqual(json.loads(raw), {**self.semantic(), **self.context,
                                         'pristine_config_sha256': self.identity})

    def test_legacy_capture_cannot_mint_pristine_proof(self):
        source = self.home / 'source.json'
        source.write_bytes(durable._bytes({**self.semantic(), **self.context,
                                           'pristine_config_sha256': self.identity}))
        with self.assertRaisesRegex(durable.DurableError, 'reserved-snapshot-fields'):
            self.store.capture(self.kind, self.job, source)
        self.assertFalse(self.store.pending())
        self.assertFalse(self.store.root.exists())

    def test_pristine_proof_cannot_be_used_with_common_owner(self):
        self.context['common_journal_sha256'] = 'c' * 64
        with self.assertRaisesRegex(durable.DurableError, 'pristine-capture-context'):
            self.capture()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.store.pending())

    def test_pristine_proof_validation_rejects_wrong_scope(self):
        initial = {**self.semantic(), **self.context, 'pristine_config_sha256': self.identity}
        for change in ({'pristine_config_sha256': None}, {'pristine_config_sha256': 'x' * 64},
                       {'common_journal_sha256': 'c' * 64}, {'runtime_args_hash': 'c' * 64},
                       {'state': 'RUNNING'}, {'source': 'legacy-status'}, {'bound_auto': {}}):
            with self.subTest(change=change), self.assertRaises(durable.DurableError):
                durable._valid_snapshot({**initial, **change})

    def test_context_or_list_drift_does_not_publish_snapshot(self):
        for hook in (lambda: self.context.update(common_journal_sha256='e' * 64),
                     lambda: setattr(self, 'before', self.before[:-1] + ('foreign',))):
            with self.subTest(hook=hook):
                self.context['common_journal_sha256'] = None
                self.hook = hook
                with self.assertRaises(durable.DurableError):
                    self.capture()
                self.assertFalse(self.store.pending())

    def test_post_publication_failure_preserves_durable_obligation(self):
        original = self.store._capture
        def changed(*args, **kw):
            original(*args, **kw)
            self.before = self.before[:-1] + ('foreign',)
        with patch.object(self.store, '_capture', side_effect=changed), self.assertRaises(durable.DurableError):
            self.capture()
        self.assertIsNotNone(self.store.read_pending(self.kind, self.job))

    def test_no_owner_snapshot_does_not_yet_admit_cold_completion(self):
        self.capture()
        next_boot = {**self.context, 'kernel_boot_id': 'd' * 32}
        with self.assertRaisesRegex(durable.DurableError, 'cold-journal-drift'):
            self.store.complete_cold_stopped(lambda: next_boot, self.semantic)
        self.assertIsNotNone(self.store.read_pending(self.kind, self.job))

    def test_cold_pristine_completes_both_namespaces_and_partial_final(self):
        for kind in ('automated', 'circular'):
            with self.subTest(kind=kind):
                self.store = durable.DurableStore(self.home / kind, uid=os.geteuid())
                self.kind = kind
                self.capture()
                raw = self.store.read_pending(kind, self.job)
                folder = self.store.root / kind / self.job
                before = (folder / 'lifecycle-snapshot.json').read_bytes()
                if kind == 'circular':
                    (folder / 'lifecycle-final.json').write_bytes(durable._bytes(self.semantic()))
                current = {**self.context, 'kernel_boot_id': 'd' * 32}
                with patch.object(self, 'semantic', wraps=self.semantic) as observed:
                    self.assertTrue(self.store.complete_cold_stopped(lambda: current,
                        lambda: self.fail('bound observer invoked'),
                        pristine_reader=lambda: (self.identity, self.semantic())))
                    self.assertEqual(observed.call_count, 2)
                self.assertFalse(self.store.pending())
                receipt = json.loads((folder / 'lifecycle-restoration.json').read_bytes())
                self.assertEqual(receipt['cold_recovery_boot_id'], current['kernel_boot_id'])
                self.assertEqual(receipt['cold_pristine_config_sha256'], self.identity)
                self.assertEqual(receipt['lab_origin_sha256'], hashlib.sha256(raw).hexdigest())
                self.assertEqual(before, (folder / 'lifecycle-snapshot.json').read_bytes())
                self.assertFalse(self.store.complete_cold_stopped(lambda: current, self.semantic,
                    pristine_reader=lambda: (self.identity, self.semantic())))

    def test_cold_pristine_drift_and_same_boot_preserve_pending(self):
        self.capture()
        original = self.store.read_pending(self.kind, self.job)
        current = {**self.context, 'kernel_boot_id': 'd' * 32}
        good = lambda: (self.identity, self.semantic())
        for ctx, reader in ((self.context, good),
                            ({**current, 'common_journal_sha256': 'c' * 64}, good),
                            (current, lambda: ('e' * 64, self.semantic())),
                            (current, lambda: (self.identity, {**self.semantic(), 'effective_config_hash': 'e' * 64})),
                            (current, lambda: (self.identity, {**self.semantic(), 'child_running': True}))):
            with self.subTest(ctx=ctx), self.assertRaises(durable.DurableError):
                self.store.complete_cold_stopped(lambda: ctx, self.semantic, pristine_reader=reader)
            self.assertEqual(self.store.read_pending(self.kind, self.job), original)
        with patch.object(self, 'semantic', side_effect=[self.semantic(), {**self.semantic(), 'runtime_args_hash': 'e' * 64}]), self.assertRaisesRegex(durable.DurableError, 'cold-pristine-evidence-drift'):
            self.store.complete_cold_stopped(lambda: current, self.semantic, pristine_reader=good)
        self.assertEqual(self.store.read_pending(self.kind, self.job), original)
        self.assertFalse((self.store.root / self.kind / self.job / 'lifecycle-final.json').exists())

    def test_legacy_null_wal_never_accepts_pristine_reader(self):
        source = self.home / 'legacy.json'
        source.write_bytes(durable._bytes({**self.semantic(), **self.context}))
        self.store.capture(self.kind, self.job, source)
        current = {**self.context, 'kernel_boot_id': 'd' * 32}
        with self.assertRaisesRegex(durable.DurableError, 'cold-journal-drift'):
            self.store.complete_cold_stopped(lambda: current, self.semantic,
                pristine_reader=lambda: self.fail('legacy observer invoked'))
        self.assertTrue(self.store.pending())

    def test_ordinary_completion_cannot_mint_cold_pristine_receipt(self):
        self.capture()
        final = self.home / 'final.json'
        final.write_bytes(durable._bytes(self.semantic()))
        receipt = self.home / 'receipt.json'
        receipt.write_bytes(durable._bytes({'cold_pristine_config_sha256': self.identity}))
        with self.assertRaisesRegex(durable.DurableError, 'reserved-cold-receipt-field'):
            self.store.complete(self.kind, self.job, final, receipt)
        self.assertTrue(self.store.pending())

    def test_cold_receipt_must_bind_the_initial_pristine_identity(self):
        self.capture()
        current = {**self.context, 'kernel_boot_id': 'd' * 32}
        self.store.complete_cold_stopped(lambda: current, self.semantic,
            pristine_reader=lambda: (self.identity, self.semantic()))
        folder = self.store.root / self.kind / self.job
        path = folder / 'lifecycle-restoration.json'
        valid = json.loads(path.read_bytes())
        for change in ({'cold_pristine_config_sha256': 'e' * 64},
                       {'cold_pristine_config_sha256': None},
                       {'cold_recovery_boot_id': self.context['kernel_boot_id']}):
            path.write_bytes(durable._bytes({**valid, **change}))
            with self.assertRaisesRegex(durable.DurableError, 'invalid-restoration-receipt'):
                self.store.pending()
        invalid = dict(valid)
        invalid.pop('cold_pristine_config_sha256')
        path.write_bytes(durable._bytes(invalid))
        with self.assertRaisesRegex(durable.DurableError, 'invalid-restoration-receipt'):
            self.store.pending()
        path.write_bytes(durable._bytes(valid))
        self.assertFalse(self.store.pending())

    def test_same_boot_completion_uses_original_receipt(self):
        self.capture()
        final = self.home / 'final.json'
        final.write_bytes(durable._bytes(self.semantic()))
        receipt = self.home / 'receipt.json'
        receipt.write_bytes(durable._bytes({'verified': True, 'source': 'zapret_service',
            'initial_state': 'STOPPED', 'final_state': 'STOPPED', 'strategy_unchanged': True,
            'temporary_runtime_clean': True}))
        self.store.complete(self.kind, self.job, final, receipt)
        self.assertFalse(self.store.pending())


def need(ok, token):
    if not ok:
        raise durable.DurableError(token)


def native_probe():
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_operation import DEFAULT_ROOT, SharedApplyOperation
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, EPOCH_ROOT, _safe_empty_directory
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from shared_apply_render import TARGETS, canonical_rendered_images
    from config_projection_opnsense import cold_saved_config_identity
    need(sys.platform.startswith('freebsd') and os.geteuid() == 0 and
         os.environ.get('GITHUB_ACTIONS') == 'true' and
         os.environ.get('ZAPRET2_NATIVE_BUILD_CI') == '1' and
         os.environ.get('ZAPRET2_G08_NATIVE_PRESTART') == '1' and
         re.fullmatch(r'[0-9a-f]{40}', os.environ.get('ZAPRET2_NATIVE_PROJECT_SHA', '')) is not None,
         'DISPOSABLE_G08_NATIVE_SCOPE_REQUIRED')
    require_lifecycle_lock()
    for name in ('backend/strategy_lab_durable.py', 'backend/config_projection_opnsense.py',
                 'backend/shared_apply_render.py', 'shared_apply_config.php', 'strategy_lab/lifecycle.sh'):
        need((INSTALLED / name).read_bytes() == (CHECKOUT / name).read_bytes(),
             'PRISTINE_CAPTURE_INSTALLED_SOURCE_DRIFT')
    store = durable.DurableStore()
    common = SharedApplyOperation(owner=0)
    need(not store.pending() and common.read() is None, 'PRISTINE_CAPTURE_FIXTURE_OWNER')
    config = Path('/conf/config.xml')
    schema = Path('/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml')
    target = Path(TARGETS['zapret.conf'])
    saved, model = config.read_bytes(), schema.read_bytes()
    import xml.etree.ElementTree as ET
    version = ET.fromstring(saved).find('./OPNsense/Zapret').get('version')
    declared = ET.fromstring(model).findtext('version')
    category = ('INITIAL_ZERO' if version == '0.0.0' else 'DECLARED' if version == declared
                else 'ABSENT' if version is None else 'OTHER')
    print('S13_C4_PRISTINE_CAPTURE_MODEL_VERSION=' + category, flush=True)
    _safe_empty_directory(schema.parent / 'Migrations', 0)
    identity = cold_saved_config_identity(saved, model, pristine_zero_version=True)
    print('S13_C4_PRISTINE_CAPTURE_CHECKPOINT=CONFIG_IDENTITY_ATTESTED', flush=True)
    canonical = canonical_rendered_images(saved)['zapret.conf']
    paths = (DEFAULT_ROOT, WORK, PRODUCER_ROOT, EPOCH_ROOT, COMMON_ACTIVE,
             COMMON_ACTIVE.with_name('runtime-v2-backups'), config, schema,
             Path(TARGETS['hostlist.txt']), Path(TARGETS['hostlist-exclude.txt']))

    def image(path):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISDIR(info.st_mode):
            data = tuple(sorted(item.name for item in path.iterdir()))
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            data = path.read_bytes()
        else:
            raise durable.DurableError('PRISTINE_CAPTURE_UNEXPECTED_ARTIFACT')
        return (info.st_dev, info.st_ino, info.st_uid, info.st_gid,
                info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, data)

    def firewall():
        result = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
        return result.returncode, result.stdout, result.stderr

    before = tuple(image(path) for path in paths)
    old_rendered = image(target)
    old_firewall = firewall()
    need(old_rendered is not None, 'PRISTINE_CAPTURE_RENDERED_MISSING')
    initial = durable._native_cold_semantics()
    context = durable.native_capture_context()
    need(initial['state'] == 'STOPPED' and context['common_journal_sha256'] is None,
         'PRISTINE_CAPTURE_INITIAL_STATE')
    job = 'job.C4PRIS' + os.environ['ZAPRET2_NATIVE_PROJECT_SHA'][:12]
    runner = ['/usr/local/bin/python3', str(INSTALLED / 'backend/strategy_lab_durable.py')]
    with tempfile.TemporaryDirectory(prefix='c4-pristine-capture-', dir='/var/tmp') as directory:
        folder = Path(directory)
        forged = folder / 'forged.json'
        forged.write_bytes(durable._bytes({**initial, **context, 'pristine_config_sha256': identity}))
        forged.chmod(0o600)
        for args in (['capture', 'automated', job, str(forged)],
                     ['capture-pristine-stopped-locked', 'automated', job]):
            result = subprocess.run([*runner, *args], pass_fds=(9,), capture_output=True, timeout=30, check=False)
            need(result.returncode == 69 and not result.stdout and not store.pending() and
                 tuple(image(path) for path in paths) == before and image(target) == old_rendered,
                 'PRISTINE_CAPTURE_NEGATIVE_MUTATED')
        print('S13_C4_PRISTINE_CAPTURE_NEGATIVES=PASS_FORGED_PROOF_AND_MISSING_FD4', flush=True)
        script = r'''
set -eu
SCRIPT_DIR=/usr/local/opnsense/scripts/OPNsense/Zapret
STRATEGY_LAB_JQ=/usr/local/bin/jq
STRATEGY_LAB_DURABLE_OWNER=1
STRATEGY_LAB_LIFECYCLE_OWNER=1
JOB_ID="$1"
JOB_DIR="$2"
export STRATEGY_LAB_DURABLE_OWNER STRATEGY_LAB_LIFECYCLE_OWNER JOB_ID JOB_DIR
strategy_lab_status_file(){ printf '%s/status.json\n' "$JOB_DIR"; }
strategy_lab_set_json_field(){
    [ "$1" = "$JOB_ID" ] && [ "$2" = lifecycle_snapshot ] || return 1
    cp "$3" "$JOB_DIR/status-projection.json"
}
. "$SCRIPT_DIR/strategy_lab/lifecycle.sh"
strategy_lab_capture_initial_service_state
[ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = STOPPED ]
[ "$STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE" = zapret_service ]
'''
        print('S13_C4_PRISTINE_CAPTURE_CHECKPOINT=PRODUCT_INVOKED', flush=True)
        result = subprocess.run(['/bin/sh', '-c', script, 'c4-pristine', job, directory],
                                pass_fds=(9,), capture_output=True, check=False)
        need(result.returncode == 0, 'PRISTINE_CAPTURE_PRODUCT_REFUSED')
        projection = folder / 'lifecycle-snapshot.json'
        gui = folder / 'status-projection.json'
        need(projection.is_file() and gui.is_file(), 'PRISTINE_CAPTURE_PROJECTION_MISSING')
        raw = projection.read_bytes()
        need(raw == gui.read_bytes() == store.read_pending('automated', job),
             'PRISTINE_CAPTURE_DURABLE_READBACK')
    final = durable._native_cold_semantics()
    need(json.loads(raw) == {**final, **context, 'pristine_config_sha256': identity} and
         final['effective_config_hash'] == hashlib.sha256(canonical).hexdigest() and
         {k: v for k, v in initial.items() if k != 'effective_config_hash'} ==
         {k: v for k, v in final.items() if k != 'effective_config_hash'} and
         tuple(image(path) for path in paths) == before and firewall() == old_firewall and
         common.read() is None and durable.native_capture_context() == context,
         'PRISTINE_CAPTURE_POSTIMAGE_DRIFT')
    new_rendered = image(target)
    need(new_rendered is not None and new_rendered[-1] == canonical and
         (new_rendered == old_rendered if old_rendered[-1] == canonical else
          new_rendered[1] != old_rendered[1]), 'PRISTINE_CAPTURE_CAS_READBACK')
    require_lifecycle_lock()
    print('S13_C4_PRISTINE_CAPTURE_NATIVE=PASS_ORIGINAL_STAGE10_FD9_FD4_NO_COMMON', flush=True)
    print('S13_C4_PRISTINE_CAPTURE_RENDER=' + ('NOOP' if new_rendered == old_rendered else 'SELECTIVE_CAS'), flush=True)
    print('S13_C4_PRISTINE_CAPTURE_READBACK=PASS_SNAPSHOT_PROJECTION_XML_LISTS_IPFW', flush=True)



def native_boot_scope():
    from voice_ipfw_adapter import require_lifecycle_lock
    need(sys.platform.startswith('freebsd') and os.geteuid() == 0 and
         os.environ.get('GITHUB_ACTIONS') == 'true' and
         os.environ.get('ZAPRET2_NATIVE_BUILD_CI') == '1' and
         os.environ.get('ZAPRET2_G08_NATIVE_PRESTART') == '1' and
         re.fullmatch(r'[0-9a-f]{40}', os.environ.get('ZAPRET2_NATIVE_PROJECT_SHA', '')) is not None,
         'DISPOSABLE_G08_NATIVE_SCOPE_REQUIRED')
    require_lifecycle_lock()
    return 'job.C4PRIS' + os.environ['ZAPRET2_NATIVE_PROJECT_SHA'][:12]


def native_prepare_boot():
    job = native_boot_scope()
    store = durable.DurableStore()
    raw = store.read_pending('automated', job)
    need(raw is not None, 'PRISTINE_COLD_INITIAL_MISSING')
    initial = durable._object(raw)
    need(initial['kernel_boot_id'] == durable.kernel_boot_id() and
         initial['common_journal_sha256'] is None and 'pristine_config_sha256' in initial,
         'PRISTINE_COLD_INITIAL_SCOPE')
    folder = store.root / 'automated' / job
    runner = ['/usr/local/bin/python3', str(INSTALLED / 'backend/strategy_lab_durable.py')]
    for args in (['complete-cold-stopped'], ['complete-cold-pristine-locked', 'automated', job]):
        result = subprocess.run([*runner, *args], pass_fds=(9,), capture_output=True, check=False)
        need(result.returncode == 69 and not result.stdout and
             store.read_pending('automated', job) == raw and
             not (folder / 'lifecycle-final.json').exists() and
             not (folder / 'lifecycle-restoration.json').exists(), 'PRISTINE_COLD_NEGATIVE_MUTATED')
    # Passive, private test witness only. The installed boot hook must be the
    # sole producer of the actual restoration receipt; verifier never repairs.
    witness = store.root.parent / 's13-c4-pristine-preboot.json'
    data = durable._bytes({'schema': 1, 'source_sha': os.environ['ZAPRET2_NATIVE_PROJECT_SHA'],
        'origin_sha256': hashlib.sha256(raw).hexdigest(), 'job': job,
        'kernel_boot_id': initial['kernel_boot_id']})
    store._write(witness, data)
    print('S13_C4_PRISTINE_COLD_NEGATIVES=PASS_SAME_BOOT_AND_MISSING_FD4', flush=True)
    print('S13_C4_PRISTINE_COLD_PREPARED=PASS_ACTUAL_STAGE10_PENDING', flush=True)


def native_verify_boot():
    from shared_apply_operation import SharedApplyOperation
    from config_projection_opnsense import cold_saved_config_identity
    from shared_apply_render import TARGETS, canonical_rendered_images
    job = native_boot_scope()
    store = durable.DurableStore()
    initial, raw = store._snapshot('automated', job)
    witness = durable._object(store._file(store.root.parent / 's13-c4-pristine-preboot.json'))
    need(witness == {'schema': 1, 'source_sha': os.environ['ZAPRET2_NATIVE_PROJECT_SHA'],
        'origin_sha256': hashlib.sha256(raw).hexdigest(), 'job': job,
        'kernel_boot_id': initial['kernel_boot_id']}, 'PRISTINE_COLD_WITNESS_DRIFT')
    boot = durable.kernel_boot_id()
    need(boot != initial['kernel_boot_id'], 'PRISTINE_COLD_SAME_KERNEL')
    print('S13_C4_PRISTINE_COLD_DISTINCT_KERNEL=PASS', flush=True)
    saved = Path('/conf/config.xml').read_bytes()
    schema = Path('/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml').read_bytes()
    identity = cold_saved_config_identity(saved, schema, pristine_zero_version=True)
    print('S13_C4_PRISTINE_COLD_CONFIG_IDENTITY=' +
          ('MATCH' if identity == initial['pristine_config_sha256'] else 'DRIFT'), flush=True)
    current = durable._native_cold_semantics()
    print('S13_C4_PRISTINE_COLD_SEMANTICS=' +
          ('MATCH' if durable._same_semantics(initial, current) else 'DRIFT'), flush=True)
    need(identity == initial['pristine_config_sha256'] and
         canonical_rendered_images(saved)['zapret.conf'] == Path(TARGETS['zapret.conf']).read_bytes(),
         'PRISTINE_COLD_CONFIG_OR_RENDER_DRIFT')
    need(not store.pending(), 'PRISTINE_COLD_BOOT_RECEIPT_MISSING')
    folder = store.root / 'automated' / job
    final = durable._object(store._file(folder / 'lifecycle-final.json'))
    receipt = durable._object(store._file(folder / 'lifecycle-restoration.json'))
    need(receipt.get('cold_recovery_boot_id') == boot and
         receipt.get('cold_pristine_config_sha256') == identity and
         store._resolved('automated', job, initial, raw, final, receipt) and
         final == current and SharedApplyOperation(owner=0).read() is None and
         not store._check_intents('automated', job, initial, raw, folder),
         'PRISTINE_COLD_BOOT_RECEIPT_DRIFT')
    print('S13_C4_PRISTINE_COLD_NATIVE=PASS_REAL_BOOT_HOOK_NO_COMMON_STOPPED', flush=True)
    print('S13_C4_PRISTINE_COLD_NO_ORDINARY_START=PASS_NO_COMMON_OR_INTENTS', flush=True)


def native_nonauto_boot(scope, *, prepare):
    """One real committed owner, actual Stage10, then passive boot verification."""
    from shared_apply_operation import SharedApplyOperation, committed_manifest, native_lifecycle_gate
    from shared_apply_seal import WORK
    from shared_apply_render import TARGETS, canonical_rendered_images
    need(scope in ('unbound', 'bound', 'unbound-running'), 'NONAUTO_FIXTURE_SCOPE')
    running = scope == 'unbound-running'
    expected_state = 'RUNNING' if running else 'STOPPED'
    job = native_boot_scope().replace('C4PRIS', 'C4NON')
    store = durable.DurableStore()
    record = SharedApplyOperation(owner=0).read()
    config = Path('/conf/config.xml')
    saved = config.read_bytes()
    owner = durable._nonauto_stopped_owner(record, saved)
    pin = committed_manifest(record)
    need(owner is not None and (pin is None if scope in ('unbound', 'unbound-running') else
         type(pin) is dict and pin.get('schema') == 1), 'NONAUTO_GENUINE_OWNER_REQUIRED')
    target = Path(TARGETS['zapret.conf'])
    canonical = canonical_rendered_images(saved, owner_xml=(WORK / owner['id'] / 'candidate.xml').read_bytes())['zapret.conf']
    context = durable.native_capture_context()
    semantic = durable._native_cold_semantics()
    need(semantic['state'] == expected_state and semantic['bound_auto'] is None, 'NONAUTO_STOPPED_REQUIRED')
    witness = store.root.parent / 's13-c4-nonauto-preboot.json'
    if prepare:
        for name in ('backend/strategy_lab_durable.py', 'backend/shared_apply_operation.py',
                     'shared_apply_config.php', 'strategy_lab/lifecycle.sh', 'zapret_service.sh'):
            need((INSTALLED / name).read_bytes() == (CHECKOUT / name).read_bytes(), 'NONAUTO_INSTALLED_SOURCE_DRIFT')
        need(not store.pending() and native_lifecycle_gate('strategy-lab-launch')['safe_to_mutate'] is True,
             'NONAUTO_LAB_LAUNCH_REFUSED')
        if scope == 'bound':
            need(native_lifecycle_gate('strategy-lab-native')['safe_to_mutate'] is False,
                 'NONAUTO_TRANSITION_GATE_WAS_RELAXED')
        # Only the disposable derived Config is deliberately stale. Old
        # Stage10 would publish that stale hash instead of canonicalizing.
        target.write_bytes(canonical + b'\n# disposable C4 stale derived Config\n')
        journal = Path('/var/db/zapret2/shared-apply/operation.json')
        lists = [Path(TARGETS[k]) for k in ('hostlist.txt', 'hostlist-exclude.txt')]
        def list_image(path):
            if not path.exists():
                return None
            info = path.lstat()
            return info.st_dev, info.st_ino, info.st_ctime_ns, path.read_bytes()
        protected = (journal.read_bytes(), tuple(map(list_image, lists)))
        def firewall():
            result = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
            return result.returncode, result.stdout, result.stderr
        rules = firewall()
        with tempfile.TemporaryDirectory(prefix='c4-nonauto-', dir='/var/tmp') as folder:
            script = r'''
set -eu
SCRIPT_DIR=/usr/local/opnsense/scripts/OPNsense/Zapret
STRATEGY_LAB_JQ=/usr/local/bin/jq
STRATEGY_LAB_DURABLE_OWNER=1
STRATEGY_LAB_LIFECYCLE_OWNER=1
JOB_ID="$1"
JOB_DIR="$2"
export STRATEGY_LAB_DURABLE_OWNER STRATEGY_LAB_LIFECYCLE_OWNER JOB_ID JOB_DIR
strategy_lab_status_file(){ printf '%s/status.json\n' "$JOB_DIR"; }
strategy_lab_set_json_field(){
    [ "$1" = "$JOB_ID" ] && [ "$2" = lifecycle_snapshot ] || return 1
    cp "$3" "$JOB_DIR/status-projection.json"
}
. "$SCRIPT_DIR/strategy_lab/lifecycle.sh"
strategy_lab_capture_initial_service_state
[ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = "$3" ]
[ "$STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE" = zapret_service ]
'''
            result = subprocess.run(['/bin/sh', '-c', script, 'c4-nonauto', job, folder, expected_state],
                                    pass_fds=(9,), capture_output=True, check=False)
            need(result.returncode == 0, 'NONAUTO_ACTUAL_STAGE10_REFUSED')
            raw = store.read_pending('automated', job)
            need(raw is not None and raw == (Path(folder) / 'lifecycle-snapshot.json').read_bytes() ==
                 (Path(folder) / 'status-projection.json').read_bytes(), 'NONAUTO_STAGE10_READBACK')
        final = durable._native_cold_semantics()
        expected = {**final, **context}
        if running:
            expected['nonauto_owner'] = {k: owner[k] for k in ('id','page','candidate')}
        need(json.loads(raw) == expected and target.read_bytes() == canonical and
             final['effective_config_hash'] == durable._hash(canonical) and
             {k: v for k, v in final.items() if k != 'effective_config_hash'} ==
             {k: v for k, v in semantic.items() if k != 'effective_config_hash'} and
             config.read_bytes() == saved and protected == (journal.read_bytes(), tuple(map(list_image, lists))) and
             firewall() == rules and durable.native_capture_context() == context,
             'NONAUTO_STAGE10_PROTECTED_STATE_DRIFT')
        if running:
            # Same original Stage20, under the same inherited FD9.
            script = script[:script.index('strategy_lab_capture_initial_service_state\n')] + 'strategy_lab_stop_normal_service\n'
            with tempfile.TemporaryDirectory(prefix='c4-nonauto-stop-', dir='/var/tmp') as folder:
                (Path(folder)/'lifecycle-snapshot.json').write_bytes(raw)
                stop = subprocess.run(['/bin/sh','-c',script,'c4-nonauto',job,folder,expected_state],
                    pass_fds=(9,), capture_output=True, check=False)
                need(stop.returncode == 0, 'NONAUTO_ACTUAL_STOP_REFUSED')
            need(durable._native_cold_semantics()['state'] == 'STOPPED' and
                 store.pending_context()['pending']['intents'] == ['stop'] and
                 durable.native_capture_context() == context, 'NONAUTO_STOP_PREIMAGE')
        store._write(witness, durable._bytes({'scope': scope, 'job': job,
            'source_sha': os.environ['ZAPRET2_NATIVE_PROJECT_SHA'], 'origin': durable._hash(raw)}))
        print('S13_C4_NONAUTO_STAGE10=PASS_' + scope.upper(), flush=True)
        return
    initial, raw = store._snapshot('automated', job)
    need(durable._object(store._file(witness)) == {'scope': scope, 'job': job,
         'source_sha': os.environ['ZAPRET2_NATIVE_PROJECT_SHA'], 'origin': durable._hash(raw)},
         'NONAUTO_PREBOOT_WITNESS_DRIFT')
    folder = store._jobdir('automated', job)
    need(context['kernel_boot_id'] != initial['kernel_boot_id'] and
         context['common_journal_sha256'] == initial['common_journal_sha256'] and
         not store.pending() and target.read_bytes() == canonical, 'NONAUTO_BOOT_HOOK_UNVERIFIED')
    final = durable._object(store._file(folder / 'lifecycle-final.json'))
    receipt = durable._object(store._file(folder / 'lifecycle-restoration.json'))
    observed = {**semantic, **({'nonauto_owner': {k: owner[k] for k in ('id','page','candidate')}} if running else {})}
    need(final == observed and receipt.get('cold_recovery_boot_id') == context['kernel_boot_id'] and
         store._resolved('automated', job, initial, raw, final, receipt) and
         store._check_intents('automated', job, initial, raw, folder) == ({'stop','start'} if running else set()), 'NONAUTO_BOOT_RECEIPT_DRIFT')
    print('S13_C4_NONAUTO_COLD=PASS_REAL_BOOT_' + scope.upper(), flush=True)


if __name__ == '__main__':
    if NATIVE:
        try:
            if sys.argv[1] in ('--prepare-nonauto-boot', '--verify-nonauto-boot'):
                native_nonauto_boot(sys.argv[2], prepare=sys.argv[1] == '--prepare-nonauto-boot')
            elif sys.argv[1] == '--native':
                native_probe()
            elif sys.argv[1] == '--prepare-boot':
                native_prepare_boot()
            else:
                native_verify_boot()
        except Exception as error:
            token = str(error)
            token = token if re.fullmatch(r'[A-Za-z0-9_:.-]{1,80}', token) else 'REDACTED'
            print('S13_C4_PRISTINE_CAPTURE_REFUSED=' + type(error).__name__ + ':' + token,
                  file=sys.stderr, flush=True)
            sys.exit(69)
    else:
        unittest.main(verbosity=2)
