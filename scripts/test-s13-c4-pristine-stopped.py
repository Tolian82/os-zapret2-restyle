#!/usr/bin/env python3
"""C4 no-Common absence observer: portable negatives and disposable native FD4."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = Path('/usr/local/opnsense/scripts/OPNsense/Zapret')
CHECKOUT = ROOT / 'src/opnsense/scripts/OPNsense/Zapret'
NATIVE = sys.argv[1:] in (['--native'], ['--native-locked'], ['--native-no-fd4'])
sys.path.insert(0, str((INSTALLED if NATIVE else CHECKOUT) / 'backend'))
import strategy_lab_durable as durable
import strategy_lab_cleanup_evidence as cleanup


class Store:
    record = None

    def read(self):
        return self.record


class FilesFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.active = self.root / 'etc/zapret2/runtime-v2'
        self.active.parent.mkdir(parents=True)
        self.db = self.root / 'var/db'
        self.db.mkdir(parents=True)
        self.backups = self.active.with_name('runtime-v2-backups')
        self.producer = self.db / 'zapret2-auto-detect'
        self.epochs = self.db / 'zapret2/auto-detect-epochs'
        self.work = self.db / 'zapret2/shared-work'
        self.store = Store()

    def probe(self):
        return durable._pristine_owner_files(self.store, self.active, self.backups,
            self.producer, self.epochs, self.work, uid=os.geteuid())

class PristineFiles(FilesFixture):
    def test_absence_does_not_create_any_root(self):
        before = sorted(self.root.rglob('*'))
        self.assertEqual(self.probe(), self.probe())
        self.assertEqual(before, sorted(self.root.rglob('*')))

    def test_existing_empty_roots_not_removed(self):
        for path in (self.active, self.backups, self.producer, self.epochs, self.work):
            path.mkdir(parents=True)
        before = sorted(self.root.rglob('*'))
        self.assertEqual(self.probe(), self.probe())
        self.assertEqual(before, sorted(self.root.rglob('*')))

    def test_wal_or_any_old_root_refuses_without_cleanup(self):
        self.store.record = {'phase': 'committed'}
        with self.assertRaises(durable.DurableError):
            self.probe()
        self.store.record = None
        for path in (self.active, self.backups, self.producer, self.epochs, self.work):
            with self.subTest(root=path.name):
                path.mkdir(parents=True, exist_ok=True)
                marker = path / 'retained'
                marker.write_bytes(b'old evidence')
                with self.assertRaises(ValueError):
                    self.probe()
                self.assertEqual(marker.read_bytes(), b'old evidence')
                marker.unlink()

    def test_interrupted_atomic_names_refuse(self):
        for name in ('.runtime-v2.stage.123', '.runtime-v2.old.123', 'runtime-v2.rollback-old.123'):
            with self.subTest(name=name):
                path = self.active.parent / name
                path.mkdir()
                with self.assertRaises((ValueError, durable.DurableError)):
                    self.probe()
                self.assertTrue(path.is_dir())
                path.rmdir()

    def test_parent_and_leaf_symlinks_refuse(self):
        foreign = self.root / 'foreign'
        foreign.mkdir()
        self.active.symlink_to(foreign, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.probe()
        self.active.unlink()
        self.work.parent.symlink_to(foreign, target_is_directory=True)
        with self.assertRaises(durable.DurableError):
            self.probe()
        self.assertTrue(self.work.parent.is_symlink())
        self.assertEqual(list(foreign.iterdir()), [])

    def test_insecure_empty_root_refuses(self):
        self.producer.mkdir()
        self.producer.chmod(0o777)
        with self.assertRaises(ValueError):
            self.probe()
        self.assertEqual(stat.S_IMODE(self.producer.stat().st_mode), 0o777)


class LockedObserver(FilesFixture):
    def setUp(self):
        super().setUp()
        self.config = self.root / 'conf/config.xml'
        self.config.parent.mkdir()
        self.config.write_bytes(b'<saved/>')
        self.general = {'enabled': '0', 'divertport': '7777'}
        self.live = {'schema': 1, 'source': 'zapret_service', 'state': 'STOPPED',
                     'child_running': False, 'supervisor_running': False,
                     'runtime_args_hash': 'missing', 'normal_firewall_hash': 'empty',
                     'effective_config_hash': 'b' * 64, 'bound_auto': None}
        self.calls = []
        self.no_fd4 = False
        self.kernel_absent = False
        self.foreign = False
        self.socket = cleanup.Evidence.ABSENT
        self.drift = False
        self.process = False

    def locked_probe(self):
        def fd4(fd, path, *, owner_uid):
            self.assertEqual((fd, path, owner_uid), (4, self.config, None))
            self.calls.append('fd4')
            if self.no_fd4:
                raise durable.DurableError('missing FD4')

        def prior(adapter, previous, desired):
            self.calls.append('ipfw')
            self.assertEqual(adapter, (19000, 19099))
            self.assertEqual(previous, desired)
            self.assertEqual(previous, {'rule_base': 19000, 'rule_max': 19099,
                                        'rules': {}, 'tables': {}})
            if self.foreign:
                raise durable.DurableError('foreign owned rule/table')

        def sockets(*, owned_ports):
            self.calls.append('pcb')
            self.assertEqual(owned_ports, cleanup.LAB_PORTS | {989, 7777})
            return self.socket

        def zero(paths):
            self.calls.append('ps')
            if self.process:
                raise durable.DurableError('orphan process')

        def semantics():
            if self.drift:
                self.config.write_bytes(b'<different/>')
            return self.live.copy()

        import neutral_schema3_quiescent_preimage as quiescent
        module = SimpleNamespace(_cold_files=quiescent._cold_files,
            _safe_empty_directory=quiescent._safe_empty_directory,
            PRODUCER_ROOT=self.producer, EPOCH_ROOT=self.epochs,
            CHILD_PID=Path('/child'), MONITOR_PID=Path('/monitor'), DAEMON_PID=Path('/daemon'),
            _zero_processes=zero)
        modules = {
            'neutral_schema3_quiescent_preimage': module,
            'auto_detect_original_lock_handoff': SimpleNamespace(CONFIG_PATH=self.config,
                                                                assert_inherited_config_fd=fd4),
            'config_projection_opnsense': SimpleNamespace(xml_snapshot=lambda raw: {'general': self.general}),
            'neutral_shared_apply_source_gate': SimpleNamespace(_read=lambda path, uid, limit: path.read_bytes()),
            'shared_apply_operation': SimpleNamespace(SharedApplyOperation=lambda **kw: self.store),
            'shared_apply_render': SimpleNamespace(MAX_XML=16777216),
            'shared_apply_seal': SimpleNamespace(WORK=self.work),
            'voice_firewall_transaction': SimpleNamespace(verify_prior_state=prior),
            'voice_ipfw_adapter': SimpleNamespace(FreeBSDIPFWAdapter=lambda a, b: (a, b)),
            'voice_live_inspect': SimpleNamespace(COMMON_ACTIVE=self.active,
                                                 _ipfw_kernel_confirmed_absent=lambda: self.kernel_absent),
        }
        # The production wrapper fixes uid 0. Only this filesystem seam is
        # redirected for the non-root portable runner.
        original = durable._pristine_owner_files
        local_uid = os.geteuid()
        def local_files(*args, uid):
            self.assertEqual(uid, 0)
            self.calls.append('files')
            return original(*args, uid=local_uid)
        with patch.dict(sys.modules, modules), patch.object(sys, 'platform', 'freebsd15'), \
             patch.object(os, 'geteuid', return_value=0), \
             patch.object(durable, '_pristine_owner_files', side_effect=local_files), \
             patch.object(durable, '_native_cold_scope', side_effect=lambda: self.calls.append('fd9')), \
             patch.object(durable, '_native_cold_semantics', side_effect=semantics), \
             patch.object(cleanup, 'socket_evidence', side_effect=sockets):
            return durable.native_pristine_stopped_evidence_locked()

    def test_native_scope_observes_twice_without_creating_owner(self):
        before = sorted(self.root.rglob('*'))
        result = self.locked_probe()
        self.assertEqual(result, {'schema': 1, 'owner': 'absent',
            'saved_xml_sha256': hashlib.sha256(b'<saved/>').hexdigest(),
            'kernel': 'native-managed-kernel-empty', 'semantics': self.live})
        self.assertEqual(self.calls[:2], ['fd9', 'fd4'])
        self.assertEqual(self.calls.count('pcb'), 2)
        self.assertEqual(self.calls.count('ipfw'), 2)
        self.assertEqual(before, sorted(self.root.rglob('*')))

    def test_unloaded_kernel_never_loads_ipfw(self):
        self.kernel_absent = True
        self.assertEqual(self.locked_probe()['kernel'], 'native-kernel-absent')
        self.assertNotIn('ipfw', self.calls)
        self.assertEqual(self.calls.count('pcb'), 2)

    def test_no_fd4_refuses_before_files_or_native_observation(self):
        self.no_fd4 = True
        with self.assertRaisesRegex(durable.DurableError, 'missing FD4'):
            self.locked_probe()
        self.assertEqual(self.calls, ['fd9', 'fd4'])

    def test_owned_rule_or_process_refuses(self):
        self.foreign = True
        with self.assertRaisesRegex(durable.DurableError, 'foreign owned'):
            self.locked_probe()
        self.foreign = False
        self.process = True
        with self.assertRaisesRegex(durable.DurableError, 'orphan process'):
            self.locked_probe()

    def test_unknown_or_present_divert_refuses(self):
        for state in (cleanup.Evidence.PRESENT, cleanup.Evidence.UNKNOWN):
            self.socket = state
            with self.subTest(state=state), self.assertRaisesRegex(durable.DurableError, 'divert-residue'):
                self.locked_probe()

    def test_enabled_and_invalid_port_refuse(self):
        self.general['enabled'] = '1'
        with self.assertRaisesRegex(durable.DurableError, 'disabled-required'):
            self.locked_probe()
        self.general['enabled'] = '0'
        self.general['divertport'] = '65536'
        with self.assertRaisesRegex(durable.DurableError, 'port-invalid'):
            self.locked_probe()

    def test_old_args_and_config_drift_refuse(self):
        self.live['runtime_args_hash'] = 'a' * 64
        with self.assertRaisesRegex(durable.DurableError, 'semantic-owner'):
            self.locked_probe()
        self.live['runtime_args_hash'] = 'missing'
        self.drift = True
        with self.assertRaisesRegex(durable.DurableError, 'preimage-drift'):
            self.locked_probe()


NATIVE_PHP = r'''
require_once '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_lock.php';
\OPNsense\Zapret\Native\SharedApplyLifecycleLock::assertHeld();
$path = '/conf/config.xml';
if (@simplexml_load_file($path, \SimpleXMLElement::class, LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING) === false) {
    exit(69);
}
require_once 'script/load_phalcon.php';
$config = \OPNsense\Core\Config::getInstance();
$config->lock();
try {
    $ref = new \ReflectionObject($config);
    $handle = $ref->getProperty('config_file_handle')->getValue($config);
    $fd9 = fopen('php://fd/9', 'rb');
    if (!is_resource($handle) || !is_resource($fd9) ||
        $ref->getProperty('config_file')->getValue($config) !== $path) {
        throw new \RuntimeException('native test lock descriptors unavailable');
    }
    $pipes = [];
    $proc = proc_open(['/usr/local/bin/python3', $argv[1], '--native-locked'],
        [0=>['file','/dev/null','r'], 1=>STDOUT, 2=>STDERR, 4=>$handle, 9=>$fd9], $pipes);
    if (!is_resource($proc)) {
        throw new \RuntimeException('native test child unavailable');
    }
    $result = proc_close($proc);
} finally {
    $config->unlock();
}
exit($result);
'''


def native_scope():
    from voice_ipfw_adapter import require_lifecycle_lock
    if not (sys.platform.startswith('freebsd') and os.geteuid() == 0 and
            os.environ.get('GITHUB_ACTIONS') == 'true' and
            os.environ.get('ZAPRET2_NATIVE_BUILD_CI') == '1' and
            os.environ.get('ZAPRET2_G08_NATIVE_PRESTART') == '1' and
            re.fullmatch(r'[0-9a-f]{40}', os.environ.get('ZAPRET2_NATIVE_PROJECT_SHA', ''))):
        raise durable.DurableError('DISPOSABLE_G08_NATIVE_SCOPE_REQUIRED')
    require_lifecycle_lock()


def native_child(expect_missing):
    from auto_detect_original_lock_handoff import OriginalLockRefused
    native_scope()
    try:
        result = durable.native_pristine_stopped_evidence_locked()
    except OriginalLockRefused:
        if expect_missing:
            print('S13_C4_PRISTINE_NO_FD4=PASS_REFUSED', flush=True)
            return 69
        raise
    if expect_missing:
        raise durable.DurableError('MISSING_FD4_ACCEPTED')
    if (result.get('owner') != 'absent' or result.get('semantics', {}).get('state') != 'STOPPED' or
            result.get('saved_xml_sha256') != hashlib.sha256(Path('/conf/config.xml').read_bytes()).hexdigest()):
        raise durable.DurableError('PRISTINE_NATIVE_EVIDENCE_REFUSED')
    print('S13_C4_PRISTINE_NATIVE=PASS_ORIGINAL_FD9_FD4_NO_COMMON_OWNER', flush=True)
    return 0


def native_probe():
    native_scope()
    from shared_apply_operation import DEFAULT_ROOT, SharedApplyOperation
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, EPOCH_ROOT
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from shared_apply_render import TARGETS
    for name in ('strategy_lab_durable.py', 'strategy_lab_cleanup_evidence.py'):
        if (INSTALLED / 'backend' / name).read_bytes() != (CHECKOUT / 'backend' / name).read_bytes():
            raise durable.DurableError('PRISTINE_INSTALLED_SOURCE_DRIFT')
    paths = (DEFAULT_ROOT, WORK, PRODUCER_ROOT, EPOCH_ROOT, COMMON_ACTIVE,
             COMMON_ACTIVE.with_name('runtime-v2-backups'), durable.ROOT,
             Path('/conf/config.xml'), *(Path(path) for path in TARGETS.values()))

    def observe():
        images = []
        for path in paths:
            try:
                info = path.lstat()
            except FileNotFoundError:
                images.append(None)
                continue
            if stat.S_ISDIR(info.st_mode):
                data = tuple(sorted(item.name for item in path.iterdir()))
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                data = hashlib.sha256(path.read_bytes()).digest()
            else:
                raise durable.DurableError('PRISTINE_UNEXPECTED_NATIVE_ARTIFACT')
            images.append((info.st_dev, info.st_ino, info.st_uid, info.st_gid,
                           info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, data))
        return images

    before = observe()
    if SharedApplyOperation(owner=0).read() is not None or durable.DurableStore().pending():
        raise durable.DurableError('PRISTINE_FIXTURE_NOT_UNOWNED')
    negative = subprocess.run(['/usr/local/bin/python3', str(Path(__file__).resolve()), '--native-no-fd4'],
        pass_fds=(9,), capture_output=True, check=False)
    if (negative.returncode != 69 or
            negative.stdout != b'S13_C4_PRISTINE_NO_FD4=PASS_REFUSED\n' or observe() != before):
        raise durable.DurableError('PRISTINE_MISSING_FD4_PROOF_REFUSED')
    result = subprocess.run(['/usr/local/bin/php', '-r', NATIVE_PHP, '--', str(Path(__file__).resolve())],
        pass_fds=(9,), capture_output=True, check=False)
    if result.returncode or result.stdout != b'S13_C4_PRISTINE_NATIVE=PASS_ORIGINAL_FD9_FD4_NO_COMMON_OWNER\n':
        # Forward fixed categories only, never raw Config or child arguments.
        for line in result.stderr.splitlines():
            if re.fullmatch(rb'S13_C4_PRISTINE_REFUSED=[A-Za-z0-9_:.-]{1,120}', line):
                print(line.decode('ascii'), file=sys.stderr, flush=True)
        raise durable.DurableError('PRISTINE_NATIVE_FD4_CHILD_REFUSED')
    if observe() != before or SharedApplyOperation(owner=0).read() is not None or durable.DurableStore().pending():
        raise durable.DurableError('PRISTINE_NATIVE_MUTATED_EVIDENCE')
    print(negative.stdout.decode('ascii').strip(), flush=True)
    print(result.stdout.decode('ascii').strip(), flush=True)
    print('S13_C4_PRISTINE_READBACK=PASS_NO_WAL_QUEUE_RUNTIME_OR_SNAPSHOT_CREATION', flush=True)


if __name__ == '__main__':
    if NATIVE:
        try:
            if sys.argv[1] == '--native':
                native_probe()
            else:
                sys.exit(native_child(sys.argv[1] == '--native-no-fd4'))
        except Exception as error:
            token = str(error)
            token = token if re.fullmatch(r'[A-Za-z0-9_:.-]{1,80}', token) else 'REDACTED'
            print('S13_C4_PRISTINE_REFUSED=' + type(error).__name__ + ':' + token,
                  file=sys.stderr, flush=True)
            sys.exit(69)
    else:
        unittest.main(verbosity=2)
