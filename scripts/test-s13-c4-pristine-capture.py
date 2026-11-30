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
NATIVE = sys.argv[1:] == ['--native']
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


if __name__ == '__main__':
    if NATIVE:
        try:
            native_probe()
        except Exception as error:
            token = str(error)
            token = token if re.fullmatch(r'[A-Za-z0-9_:.-]{1,80}', token) else 'REDACTED'
            print('S13_C4_PRISTINE_CAPTURE_REFUSED=' + type(error).__name__ + ':' + token,
                  file=sys.stderr, flush=True)
            sys.exit(69)
    else:
        unittest.main(verbosity=2)
