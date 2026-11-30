import os
import hashlib
import re
import sys
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
INSTALLED = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/backend")
NATIVE = sys.argv[1:] == ["--native"]
sys.path.insert(0, str(INSTALLED if NATIVE else BACKEND))
from shared_apply_render import canonical_rendered_images, NativeDetachedRenderError, TARGETS, MAX_XML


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


class CanonicalTests(unittest.TestCase):
    def render(self, saved, owner=None, template=Template):
        return canonical_rendered_images(saved, owner_xml=owner,
                template_factory=template, config_factory=Config)

    def tearDown(self):
        self.assertTrue(all(not root.exists() for root in Template.roots))
        Template.roots.clear()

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


def native_probe():
    """Real installed renderer; original FD9 and exact committed STOPPED fixture.

    This does not authorize a product capture, or regenerate live templates.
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
        data = _read(path, 0, MAX_XML, allow_empty=True)
        after = path.lstat()
        identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                               st.st_ctime_ns, st.st_uid, st.st_mode, st.st_nlink)
        need(identity(before) == identity(after), "OBSERVED_FILE_DRIFT")
        return identity(after), data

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


if __name__ == '__main__':
    if NATIVE:
        native_probe()
    else:
        unittest.main(verbosity=2)
