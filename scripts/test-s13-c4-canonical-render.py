import os
import hashlib
import re
import sys
import stat
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
INSTALLED = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/backend")
NATIVE = (sys.argv[1:] == ["--native"] or
          (len(sys.argv) == 4 and sys.argv[1] == "--native-publish-locked"))
sys.path.insert(0, str(INSTALLED if NATIVE else BACKEND))
from shared_apply_render import (canonical_rendered_images, NativeDetachedRenderError,
                                 TARGETS, MAX_XML, _publish_canonical_config,
                                 publish_canonical_config_locked)


class Config:
    def __init__(self, filename):
        self.path = Path(filename)
    def get(self):
        return ET.parse(self.path).getroot().find('OPNsense/Zapret')


class Template:
    roots = []
    def __init__(self, target_root_directory):
        self.root = Path(target_root_directory)
        self.roots.append(self.root)
    def list_module(self, module):
        return {'+TARGETS': TARGETS}
    def set_config(self, settings):
        self.settings = settings
    def generate(self, module):
        paths = []
        for name, relative in TARGETS.items():
            target = self.root / relative.lstrip('/')
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            target.write_text(self.settings.findtext(name, default=''))
            target.chmod(0o600)
            paths.append(str(target))
        return paths


def image(conf='conf', host='list', exclude='exclude', metadata='old'):
    return (f'<opnsense><revision>{metadata}</revision><OPNsense><Zapret>'
            f'<zapret.conf>{conf}</zapret.conf><hostlist.txt>{host}</hostlist.txt>'
            f'<hostlist-exclude.txt>{exclude}</hostlist-exclude.txt>'
            '</Zapret></OPNsense></opnsense>').encode()


def native_config_owner(file_info, parent_info):
    # Same fixed native Config owner contract as assert_inherited_config_fd:
    # OPNsense 26.7 may use its dedicated Config UID instead of root.
    if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_mode & 0o022 or
            not stat.S_ISREG(file_info.st_mode) or file_info.st_mode & 0o022 or
            file_info.st_nlink != 1 or file_info.st_uid != parent_info.st_uid or
            file_info.st_gid != 0 or parent_info.st_gid != 0):
        raise RuntimeError("NATIVE_CONFIG_OWNER_UNQUALIFIED")
    return file_info.st_uid


class CanonicalTests(unittest.TestCase):
    def render(self, saved, owner=None, template=Template):
        return canonical_rendered_images(saved, owner_xml=owner,
                template_factory=template, config_factory=Config)

    def tearDown(self):
        self.assertTrue(all(not root.exists() for root in Template.roots))
        Template.roots.clear()

    def test_native_config_owner_is_not_assumed_root(self):
        parent = dict(st_mode=stat.S_IFDIR | 0o750, st_uid=789, st_gid=0)
        file = dict(st_mode=stat.S_IFREG | 0o640, st_uid=789, st_gid=0, st_nlink=1)
        self.assertEqual(native_config_owner(SimpleNamespace(**file), SimpleNamespace(**parent)), 789)
        for change in ({"st_uid": 0}, {"st_gid": 1}, {"st_nlink": 2},
                       {"st_mode": stat.S_IFLNK | 0o777}, {"st_mode": stat.S_IFREG | 0o660}):
            with self.subTest(file=change), self.assertRaisesRegex(RuntimeError, "OWNER_UNQUALIFIED"):
                native_config_owner(SimpleNamespace(**(file | change)), SimpleNamespace(**parent))
        for change in ({"st_uid": 0}, {"st_gid": 1}, {"st_mode": stat.S_IFDIR | 0o770},
                       {"st_mode": stat.S_IFLNK | 0o777}):
            with self.subTest(parent=change), self.assertRaisesRegex(RuntimeError, "OWNER_UNQUALIFIED"):
                native_config_owner(SimpleNamespace(**file), SimpleNamespace(**(parent | change)))

    def test_unbound_blank_lists(self):
        self.assertEqual(self.render(image(host='', exclude='')),
                         {'zapret.conf': b'conf', 'hostlist.txt': b'', 'hostlist-exclude.txt': b''})

    def test_bound_different_xml_metadata_same_native_outputs(self):
        self.assertEqual(self.render(image(metadata='current'), image()),
                         {'zapret.conf': b'conf', 'hostlist.txt': b'list', 'hostlist-exclude.txt': b'exclude'})
        self.assertEqual(len(Template.roots), 2)
        self.assertNotEqual(*Template.roots)

    def test_reject_each_foreign_rendered_target(self):
        for foreign in (image(conf='foreign'), image(host='foreign'), image(exclude='foreign')):
            with self.subTest(foreign=foreign), self.assertRaisesRegex(NativeDetachedRenderError, 'templates differ'):
                self.render(image(), foreign)

    def test_bad_saved_or_owner_xml_refused(self):
        for bad in (b'', b'<opnsense/>', b'<!DOCTYPE opnsense>'+image(), b'x'*(MAX_XML+1), 'str'):
            with self.subTest(kind=type(bad)), self.assertRaises(NativeDetachedRenderError):
                self.render(bad)
            with self.subTest(owner=type(bad)), self.assertRaises(NativeDetachedRenderError):
                self.render(image(), bad)

    def test_empty_rendered_config_refused(self):
        with self.assertRaisesRegex(NativeDetachedRenderError, 'empty canonical'):
            self.render(image(conf=''))

    def test_foreign_target_refused(self):
        class Foreign(Template):
            def list_module(self, module):
                return {'+TARGETS': {**TARGETS, 'foreign': '/etc/rc.conf'}}
        with self.assertRaisesRegex(NativeDetachedRenderError, 'targets'):
            self.render(image(), template=Foreign)

    def test_no_cached_template_or_live_paths_consulted(self):
        with tempfile.TemporaryDirectory() as directory:
            live = Path(directory) / 'zapret.conf'
            live.write_bytes(b'foreign')
            before = live.stat()
            self.assertEqual(self.render(image(), image())['zapret.conf'], b'conf')
            self.assertEqual(live.read_bytes(), b'foreign')
            self.assertEqual(before.st_ino, live.stat().st_ino)
            self.assertEqual(before.st_mtime_ns, live.stat().st_mtime_ns)

    def test_failed_generation_cleans_scratch(self):
        class Failed(Template):
            def generate(self, module):
                super().generate(module)
                return []
        with self.assertRaisesRegex(NativeDetachedRenderError, 'output set'):
            self.render(image(), template=Failed)


class CanonicalPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.uid = os.geteuid()
        self.images = {'zapret.conf': b'canonical\n', 'hostlist.txt': b'new rendered list\n',
                       'hostlist-exclude.txt': b'new rendered exclusion\n'}
        for name, data in {'zapret.conf': b'stale\n', 'hostlist.txt': b'custom list\n',
                           'hostlist-exclude.txt': b'custom exclusion\n'}.items():
            (self.root / name).write_bytes(data)
            (self.root / name).chmod(0o640)
        self.calls = 0

    def attest(self):
        self.calls += 1
        return True

    def publish(self, attest=None):
        return _publish_canonical_config(self.root, self.images, owner=self.uid,
                                         attest=attest or self.attest)

    def image(self, name):
        from auto_detect_destination_commit import _target, _target_identity
        data, info = _target(self.root / name, self.uid)
        return data, _target_identity(info)

    def test_selective_atomic_publication_preserves_both_list_inodes(self):
        old = self.image('zapret.conf')
        lists = [self.image(name) for name in ('hostlist.txt', 'hostlist-exclude.txt')]
        self.assertEqual(self.publish(), 'canonicalized')
        new = self.image('zapret.conf')
        self.assertEqual(new[0], self.images['zapret.conf'])
        self.assertNotEqual(old[1][1], new[1][1])
        self.assertEqual(old[1][5:8], new[1][5:8])
        self.assertEqual(lists, [self.image(name) for name in ('hostlist.txt', 'hostlist-exclude.txt')])
        self.assertGreaterEqual(self.calls, 5)
        self.assertEqual(set(os.listdir(self.root)), set(TARGETS))

    def test_already_canonical_is_noop_including_metadata(self):
        self.publish()
        before = {name: self.image(name) for name in TARGETS}
        self.assertEqual(self.publish(), 'already-canonical')
        self.assertEqual(before, {name: self.image(name) for name in TARGETS})

    def test_blank_owner_can_have_absent_list_files(self):
        for name in ('hostlist.txt', 'hostlist-exclude.txt'):
            (self.root / name).unlink()
        self.assertEqual(self.publish(), 'canonicalized')
        self.assertEqual(set(os.listdir(self.root)), {'zapret.conf'})

    def test_missing_original_config_never_creates_it(self):
        (self.root / 'zapret.conf').unlink()
        with self.assertRaisesRegex(NativeDetachedRenderError, 'missing'):
            self.publish()
        self.assertFalse((self.root / 'zapret.conf').exists())

    def test_bad_image_set_and_empty_config_refused(self):
        old = self.image('zapret.conf')
        for bad in ({'zapret.conf': b'new'}, {**self.images, 'zapret.conf': b''},
                    {**self.images, 'foreign': b'x'}, {**self.images, 'hostlist.txt': b'\xff'}):
            with self.subTest(bad=bad), self.assertRaises((NativeDetachedRenderError, UnicodeError)):
                _publish_canonical_config(self.root, bad, owner=self.uid, attest=self.attest)
        self.assertEqual(self.image('zapret.conf'), old)
        self.assertEqual(self.calls, 0)

    def test_authority_refusal_before_any_write(self):
        old = self.image('zapret.conf')
        with self.assertRaisesRegex(NativeDetachedRenderError, 'authority refused'):
            self.publish(lambda: False)
        self.assertEqual(self.image('zapret.conf'), old)
        self.assertEqual(set(os.listdir(self.root)), set(TARGETS))

    def test_symlink_and_hardlink_refused(self):
        from auto_detect_destination_commit import DestinationRefused
        victim = self.root / 'foreign'
        victim.write_bytes(b'foreign')
        old = self.image('zapret.conf')
        for link in ('symlink', 'hardlink'):
            target = self.root / 'hostlist.txt'
            target.unlink()
            if link == 'symlink':
                target.symlink_to(victim)
            else:
                os.link(victim, target)
            with self.subTest(link=link), self.assertRaises(DestinationRefused):
                self.publish()
            self.assertEqual(self.image('zapret.conf'), old)
            self.assertEqual(victim.read_bytes(), b'foreign')

    def test_staged_list_drift_refuses_before_config_rename(self):
        old = self.image('zapret.conf')
        def drift():
            self.calls += 1
            if self.calls == 3:
                (self.root / 'hostlist.txt').write_bytes(b'foreign edit\n')
            return True
        with self.assertRaisesRegex(NativeDetachedRenderError, 'list drift'):
            self.publish(drift)
        self.assertEqual(self.image('zapret.conf'), old)
        self.assertEqual((self.root / 'hostlist.txt').read_bytes(), b'foreign edit\n')
        self.assertEqual(set(os.listdir(self.root)), set(TARGETS))

    def test_staged_config_drift_does_not_overwrite_foreign_inode(self):
        def drift():
            self.calls += 1
            if self.calls == 3:
                path = self.root / 'foreign'
                path.write_bytes(b'foreign config\n')
                os.replace(path, self.root / 'zapret.conf')
            return True
        with self.assertRaisesRegex(NativeDetachedRenderError, 'preimage changed'):
            self.publish(drift)
        self.assertEqual((self.root / 'zapret.conf').read_bytes(), b'foreign config\n')
        self.assertEqual(set(os.listdir(self.root)), set(TARGETS))

    def test_postrename_failure_is_uncertain_not_rollback(self):
        def refuse():
            self.calls += 1
            return self.calls != 4
        with self.assertRaisesRegex(NativeDetachedRenderError, 'authority refused'):
            self.publish(refuse)
        self.assertEqual((self.root / 'zapret.conf').read_bytes(), self.images['zapret.conf'])
        self.assertEqual((self.root / 'hostlist.txt').read_bytes(), b'custom list\n')
        self.assertEqual(set(os.listdir(self.root)), set(TARGETS))

    def test_native_wrapper_checks_fd9_and_fd4_around_each_attestation(self):
        import shared_apply_render as renderer
        calls = []
        config = Path('/conf/config.xml')
        def fd9():
            calls.append('fd9')
        def fd4(fd, path, *, owner_uid):
            self.assertEqual((fd, path, owner_uid), (4, config, None))
            calls.append('fd4')
        def owner_attest():
            calls.append('owner')
            return True
        modules = {'auto_detect_original_lock_handoff': SimpleNamespace(
                       CONFIG_PATH=config, assert_inherited_config_fd=fd4),
                   'voice_ipfw_adapter': SimpleNamespace(require_lifecycle_lock=fd9)}
        targets = {name: str(self.root / name) for name in TARGETS}
        with patch.dict(sys.modules, modules), patch.object(renderer, 'TARGETS', targets):
            # Native wrapper uses uid 0. Exercise its contract without native
            # root by redirecting only the import-only filesystem seam here.
            def local_publish(directory, images, *, owner, attest):
                self.assertEqual(owner, 0)
                self.assertEqual(directory, self.root)
                return _publish_canonical_config(directory, images, owner=self.uid, attest=attest)
            with patch.object(renderer, '_publish_canonical_config', side_effect=local_publish):
                self.assertEqual(publish_canonical_config_locked(self.images, attest=owner_attest), 'canonicalized')
        self.assertEqual(calls, ['fd9', 'fd4', 'owner', 'fd4', 'fd9'] * 5)

    def test_missing_original_fd4_prevents_native_wrapper_mutation(self):
        import shared_apply_render as renderer
        def refused(*args, **kwargs):
            raise RuntimeError('missing original FD4')
        modules = {'auto_detect_original_lock_handoff': SimpleNamespace(
                       CONFIG_PATH=Path('/conf/config.xml'), assert_inherited_config_fd=refused),
                   'voice_ipfw_adapter': SimpleNamespace(require_lifecycle_lock=lambda: None)}
        old = self.image('zapret.conf')
        with patch.dict(sys.modules, modules), patch.object(renderer, 'TARGETS', {
                name: str(self.root / name) for name in TARGETS}):
            # Lock assertion occurs before any read or write of target files.
            with self.assertRaisesRegex(RuntimeError, 'missing original FD4'):
                publish_canonical_config_locked(self.images, attest=self.attest)
        self.assertEqual(old, self.image('zapret.conf'))
        self.assertEqual(self.calls, 0)

    def test_unresolved_scratch_is_not_removed(self):
        scratch = self.root / '.auto-detect-unknown.tmp'
        scratch.write_bytes(b'retain evidence')
        old = self.image('zapret.conf')
        with self.assertRaisesRegex(NativeDetachedRenderError, 'unresolved original atomic scratch'):
            self.publish()
        self.assertEqual(scratch.read_bytes(), b'retain evidence')
        self.assertEqual(self.image('zapret.conf'), old)


# Test-only transport: obtain the existing OPNsense Config lock in its native
# PHP owner, pass its actual descriptor as FD4 and join before unlock. It
# neither saves XML nor creates a new lock file or production CLI action.
NATIVE_PUBLISH_PHP = r'''
require_once '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_lock.php';
\OPNsense\Zapret\Native\SharedApplyLifecycleLock::assertHeld();
$path = '/conf/config.xml';
if (hash_file('sha256', $path) !== $argv[3] ||
    @simplexml_load_file($path, \SimpleXMLElement::class, LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING) === false) {
    exit(69);
}
require_once 'script/load_phalcon.php';
$config = \OPNsense\Core\Config::getInstance();
$config->lock();
try {
    if (hash_file('sha256', $path) !== $argv[3]) {
        exit(69);
    }
    $ref = new \ReflectionObject($config);
    $handle = $ref->getProperty('config_file_handle')->getValue($config);
    $fd9 = fopen('php://fd/9', 'rb');
    $queue = fopen('php://fd/' . $argv[2], 'r+b');
    if (!is_resource($handle) || !is_resource($fd9) || !is_resource($queue) ||
        $ref->getProperty('config_file')->getValue($config) !== $path) {
        throw new \RuntimeException('native test lock descriptors unavailable');
    }
    $pipes = [];
    $proc = proc_open(['/usr/local/bin/python3', $argv[1], '--native-publish-locked', $argv[3], $argv[4]],
        [0=>['file','/dev/null','r'], 1=>STDOUT, 2=>STDERR, 3=>$queue, 4=>$handle, 9=>$fd9], $pipes);
    if (!is_resource($proc)) {
        throw new \RuntimeException('native test child unavailable');
    }
    $result = proc_close($proc);
    if (hash_file('sha256', $path) !== $argv[3]) {
        $result = 69;
    }
} finally {
    $config->unlock();
}
exit($result);
'''


def native_publish_locked(config_digest, wal_digest):
    """Use actual FD9 -> borrowed P2a FD3 -> native FD4, no nested PHP."""
    import subprocess
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_learning_gc import qualified_completed_learning
    from auto_detect_owner import attest_learning_stopped_generation
    from shared_apply_operation import SharedApplyOperation, committed_owner, committed_manifest
    from shared_apply_seal import WORK, verify_seal
    from neutral_root_stage import verify_original_operation_pins
    from neutral_shared_apply_source_gate import _read
    from neutral_schema3_previous_physical import _full_prior_tree
    from neutral_schema3_quiescent_preimage import (_zero_processes, _empty_kernel,
        _verify_idle_producer, CHILD_PID, MONITOR_PID, DAEMON_PID)
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_render import publish_canonical_config_locked
    import strategy_lab_durable as durable

    def need(ok, reason):
        if not ok:
            raise RuntimeError(reason)

    need(sys.platform.startswith('freebsd') and os.geteuid() == 0 and
         os.environ.get('GITHUB_ACTIONS') == 'true' and
         os.environ.get('ZAPRET2_NATIVE_BUILD_CI') == '1' and
         os.environ.get('ZAPRET2_S13_C4_COLD_STOPPED_VM') == '1' and
         re.fullmatch(r'[0-9a-f]{40}', os.environ.get('ZAPRET2_NATIVE_PROJECT_SHA', '')) and
         all(re.fullmatch(r'[0-9a-f]{64}', value) for value in (config_digest, wal_digest)),
         'DISPOSABLE_NATIVE_PUBLISH_SCOPE_REQUIRED')
    require_lifecycle_lock()
    assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    need(type(record) is dict and record.get('phase') == 'committed' and
         not {'stop_force', 'stop_cleanup', 'found', 'failure'} & record.keys(),
         'PUBLISH_ORIGINAL_OWNER_REQUIRED')
    owner, pin = committed_owner(record), committed_manifest(record)
    need(type(owner) is dict and owner.get('page') == 'strategies' and
         type(pin) is dict and pin.get('schema') == 2, 'PUBLISH_BOUND_AUTO_REQUIRED')
    work = WORK / owner['id']
    wal = Path('/var/db/zapret2/shared-apply/operation.json')
    queue, receipts = _original_epoch_queue()

    def snapshot():
        require_lifecycle_lock()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        need(store.read() == record and not durable.DurableStore().pending(), 'PUBLISH_WAL_OR_LAB_DRIFT')
        saved = _read(CONFIG_PATH, native_config_owner(CONFIG_PATH.lstat(), CONFIG_PATH.parent.lstat()), MAX_XML)
        need(hashlib.sha256(saved).hexdigest() == config_digest and
             hashlib.sha256(_read(wal, 0, MAX_XML)).hexdigest() == wal_digest, 'PUBLISH_CONFIG_OR_WAL_DRIFT')
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        candidate = _read(work / 'candidate.xml', 0, MAX_XML)
        need(hashlib.sha256(candidate).hexdigest() ==
             verify_seal(work, owner=0)['sha256']['candidate.xml'], 'PUBLISH_CANDIDATE_DRIFT')
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        kernel = _empty_kernel(work / 'release')
        full = _full_prior_tree(work, COMMON_ACTIVE, 0)
        proof = attest_learning_stopped_generation()
        retired = qualified_completed_learning(receipts, queue, owner['id'],
                                              expected_candidate=owner['candidate'])
        idle = _verify_idle_producer(queue, receipts)
        fw = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
        need(fw.returncode == 0 and not fw.stderr, 'PUBLISH_IPFW_OBSERVATION_FAILED')
        require_lifecycle_lock()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        return saved, candidate, kernel, full, proof, retired, idle, fw.stdout

    with queue.inherited_exclusive(3):
        before = snapshot()
        images = canonical_rendered_images(before[0], owner_xml=before[1])
        def attest():
            return snapshot() == before
        need(publish_canonical_config_locked(images, attest=attest) == 'canonicalized',
             'PUBLISH_STALE_CONFIG_NOT_REPLACED')
        need(publish_canonical_config_locked(images, attest=attest) == 'already-canonical',
             'PUBLISH_CANONICAL_NOOP_REFUSED')
    print('S13_C4_CANONICAL_PUBLISH_NATIVE=PASS_ORIGINAL_FD9_FD3_FD4_SELECTIVE_CAS', flush=True)


def native_probe():
    """Real installed renderer; original FD9 and exact committed STOPPED fixture.

    The separate FD4 child below qualifies selective publication only.
    Neither probe authorizes product Stage10 capture.
    """
    def need(ok, reason):
        if not ok:
            raise RuntimeError(reason)

    need(sys.platform.startswith("freebsd") and os.geteuid() == 0 and
         os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_S13_C4_COLD_STOPPED_VM") == "1" and
         re.fullmatch(r"[0-9a-f]{40}", os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")),
         "DISPOSABLE_NATIVE_SCOPE_REQUIRED")
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_operation import (SharedApplyOperation, committed_owner,
                                        committed_manifest, native_bound_start_preflight)
    from shared_apply_seal import WORK, verify_seal
    from neutral_root_stage import verify_original_operation_pins
    from neutral_shared_apply_source_gate import _read

    require_lifecycle_lock()
    need(_read(INSTALLED / "shared_apply_render.py", 0, MAX_XML) ==
         (BACKEND / "shared_apply_render.py").read_bytes(), "INSTALLED_RENDER_SOURCE_DRIFT")
    store = SharedApplyOperation(owner=0)
    record = store.read()
    need(type(record) is dict and record.get("phase") == "committed" and
         not {"stop_force", "stop_cleanup", "failure", "found"} & record.keys(),
         "ORIGINAL_COMMITTED_OWNER_REQUIRED")
    owner, pin = committed_owner(record), committed_manifest(record)
    need(type(owner) is dict and owner.get("page") == "strategies" and
         type(pin) is dict and pin.get("schema") == 2, "ORIGINAL_AUTO_OWNER_REQUIRED")
    need(native_bound_start_preflight(owner["id"], owner["page"]) == "stopped",
         "ORIGINAL_STOPPED_OWNER_REQUIRED")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    work = WORK / owner["id"]
    candidate = _read(work / "candidate.xml", 0, MAX_XML)
    need(hashlib.sha256(candidate).hexdigest() ==
         verify_seal(work, owner=0)["sha256"]["candidate.xml"], "CANDIDATE_IMAGE_DRIFT")
    saved_path = Path("/conf/config.xml")
    journal_path = Path("/var/db/zapret2/shared-apply/operation.json")

    def observe(path):
        try:
            before = path.lstat()
        except FileNotFoundError:
            return None
        # Only the one fixed saved Config path may use the native Config UID.
        # The WAL and every generated target still require root ownership.
        try:
            parent = path.parent.lstat() if path == saved_path else None
            uid = native_config_owner(before, parent) if parent is not None else 0
            data = _read(path, uid, MAX_XML, allow_empty=True)
            after = path.lstat()
            identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                                   st.st_ctime_ns, st.st_uid, st.st_gid, st.st_mode, st.st_nlink)
            need(identity(before) == identity(after), "OBSERVED_FILE_DRIFT")
            if parent is not None:
                parent_after = path.parent.lstat()
                need(identity(parent) == identity(parent_after) and
                     native_config_owner(after, parent_after) == uid, "NATIVE_CONFIG_PARENT_DRIFT")
            return identity(after), data
        except (OSError, RuntimeError, ValueError) as error:
            raise RuntimeError("NATIVE_OBSERVER_REFUSED=" + path.name) from error

    paths = [saved_path, journal_path, *(Path(p) for p in TARGETS.values())]
    before = {path: observe(path) for path in paths}
    need(before[saved_path] is not None and before[journal_path] is not None,
         "ORIGINAL_CONFIG_OR_WAL_MISSING")
    images = canonical_rendered_images(before[saved_path][1], owner_xml=candidate)
    need(set(images) == set(TARGETS) and bool(images["zapret.conf"]), "NATIVE_TARGET_SET")
    require_lifecycle_lock()
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    need(store.read() == record and _read(work / "candidate.xml", 0, MAX_XML) == candidate and
         native_bound_start_preflight(owner["id"], owner["page"]) == "stopped" and
         {path: observe(path) for path in paths} == before, "NATIVE_PREIMAGE_CHANGED")
    print("S13_C4_CANONICAL_RENDER_NATIVE=PASS_AUTHENTICATED_THREE_TARGETS_NO_LIVE_WRITE", flush=True)

    import subprocess
    from auto_detect_post_drop import _original_epoch_queue
    target = Path(TARGETS['zapret.conf'])
    need(before[target] is not None and before[target][1] != images['zapret.conf'],
         'PUBLISH_FIXTURE_NOT_STALE')
    queue, receipts = _original_epoch_queue()
    with queue.exclusive(existing_only=True):
        result = subprocess.run(['/usr/local/bin/php', '-r', NATIVE_PUBLISH_PHP, '--',
            str(Path(__file__).resolve()), str(queue.locked_fd),
            hashlib.sha256(before[saved_path][1]).hexdigest(),
            hashlib.sha256(before[journal_path][1]).hexdigest()],
            pass_fds=(9, queue.locked_fd), capture_output=True, check=False)
        if result.returncode != 0:
            print('S13_C4_CANONICAL_PUBLISH_CHILD_RC=' + str(result.returncode), flush=True)
            for line in result.stderr.splitlines():
                if re.fullmatch(rb'S13_C4_CANONICAL_PUBLISH_REFUSED=[A-Za-z0-9_:.-]{1,120}', line):
                    print(line.decode('ascii'), flush=True)
        need(result.returncode == 0 and
             result.stdout == b'S13_C4_CANONICAL_PUBLISH_NATIVE=PASS_ORIGINAL_FD9_FD3_FD4_SELECTIVE_CAS\n',
             'PUBLISH_NATIVE_FD4_CHILD_REFUSED')
    after = {path: observe(path) for path in paths}
    need(all(after[path] == before[path] for path in paths if path != target) and
         after[target] is not None and after[target][1] == images['zapret.conf'] and
         after[target][0][1] != before[target][0][1] and
         native_bound_start_preflight(owner['id'], owner['page']) == 'stopped' and
         store.read() == record, 'PUBLISH_NATIVE_NON_TARGET_DRIFT')
    print(result.stdout.decode('ascii').strip(), flush=True)
    print('S13_C4_CANONICAL_PUBLISH_READBACK=PASS_XML_WAL_LIST_INODES_AND_STOPPED_OWNER', flush=True)


if __name__ == '__main__':
    if NATIVE and sys.argv[1] == '--native-publish-locked':
        try:
            native_publish_locked(sys.argv[2], sys.argv[3])
        except Exception as error:
            message = str(error)
            token = message if re.fullmatch(r'[A-Za-z0-9_:.-]{1,80}', message) else 'REDACTED'
            print('S13_C4_CANONICAL_PUBLISH_REFUSED=' + type(error).__name__ + ':' + token,
                  file=sys.stderr, flush=True)
            sys.exit(69)
    elif NATIVE:
        native_probe()
    else:
        unittest.main(verbosity=2)
