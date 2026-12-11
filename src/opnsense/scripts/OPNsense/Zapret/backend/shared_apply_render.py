#!/usr/bin/env python3
"""Render the ONE native OPNsense Zapret template from detached Config XML.

The shared runtime generator must never consume live zapret.conf for a Voice
candidate prepared from browser XML. The official native Python template
engine supports a target_root_directory and set_config(Config(candidate).get()).
No Config singleton, template reload, IPFW or running service is touched.

Production CLI accepts ONLY an operation ID; the private staging root is
fixed. A future FD9 worker creates/seals candidate.xml in that workspace,
and the existing shell orchestrator consumes this output. Nothing here
writes or promotes OPNsense's actual /conf/config.xml.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import sys
import xml.etree.ElementTree as ET

WORK_ROOT = Path("/var/db/zapret2/shared-work")
OPERATION = re.compile(r"^[a-f0-9]{32}$")
MAX_XML = 16 * 1024 * 1024
MODULE = "OPNsense/Zapret"
TARGETS = {
    "zapret.conf": "/usr/local/etc/zapret2/zapret.conf",
    "hostlist.txt": "/usr/local/etc/zapret2/hostlist.txt",
    "hostlist-exclude.txt": "/usr/local/etc/zapret2/hostlist-exclude.txt",
}


class NativeDetachedRenderError(RuntimeError):
    pass


def regular(path: Path, uid: int, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    if directory:
        valid = stat.S_ISDIR(info.st_mode)
    else:
        valid = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or info.st_uid != uid or info.st_mode & 0o077:
        raise NativeDetachedRenderError("unsafe native detached candidate path")
    if not directory and info.st_size > MAX_XML:
        raise NativeDetachedRenderError("oversized detached Config")
    return info


def render_detached(
    candidate: Path, target_root: Path, *,
    template_factory=None, config_factory=None, owner: int | None = None
) -> list[Path]:
    """Render exactly the installed Zapret +TARGETS, in a fresh private root.

    Test callers may inject the native module facades; production uses the
    OPNsense modules and reads the complete detached XML through OPNsense's
    standard Python Config parser. No user-supplied template names or paths.
    """
    candidate, target_root = Path(candidate), Path(target_root)
    uid = os.geteuid() if owner is None else owner
    regular(candidate.parent, uid, directory=True)
    regular(candidate, uid)
    if target_root.parent != candidate.parent or target_root.name != "templates":
        raise NativeDetachedRenderError("template target outside single operation")
    if target_root.exists() or target_root.is_symlink():
        raise NativeDetachedRenderError("shared detached template root not empty")
    try:
        # No external DTDs or XML entities. A valid native Config is always
        # the complete <opnsense> document, not a Zapret subtree fragment.
        raw = candidate.read_bytes()
        if not raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise NativeDetachedRenderError("unsafe detached Config document")
        document = ET.fromstring(raw)
        if document.tag != "opnsense" or len(document.findall("OPNsense")) != 1 or \
           len(document.findall("./OPNsense/Zapret")) != 1:
            raise NativeDetachedRenderError("detached native Config lacks one Zapret mount")
    except (ET.ParseError, UnicodeError, OSError) as error:
        raise NativeDetachedRenderError("invalid detached native Config") from error

    if template_factory is None or config_factory is None:
        # The same installed modules that configd template reload uses.
        # Script execution from /usr/local/opnsense/scripts is not otherwise
        # guaranteed to include /usr/local/opnsense/service in sys.path.
        sys.path.insert(0, "/usr/local/opnsense/service")
        from modules import config, template
        template_factory = template.Template
        config_factory = config.Config

    target_root.mkdir(mode=0o700)
    mode = os.umask(0o077)
    try:
        tmpl = template_factory(target_root_directory=str(target_root))
        configured = tmpl.list_module(MODULE)
        if not isinstance(configured, dict) or configured.get("+TARGETS") != TARGETS:
            raise NativeDetachedRenderError("unexpected Zapret native template targets")
        tmpl.set_config(config_factory(str(candidate)).get())
        filenames = tmpl.generate(MODULE)
        expected = {
            target_root / rel.lstrip("/") for rel in TARGETS.values()
        }
        if not isinstance(filenames, list) or set(map(Path, filenames)) != expected:
            raise NativeDetachedRenderError("native template output set differs from Zapret +TARGETS")
        for item in expected:
            regular(item, uid)
            # Ensure no symlink appeared in the generated target path.
            pointer = item.parent
            while pointer != target_root:
                regular(pointer, uid, directory=True)
                pointer = pointer.parent
        return sorted(expected)
    finally:
        os.umask(mode)


def observe_rendered_images(candidate: Path, raw: bytes, uid: int, *,
                            template_factory=None, config_factory=None,
                            helpers_factory=None) -> dict[str, bytes]:
    """Use the installed native template environment without its file writer.

    Only the three fixed Zapret targets are allowed. The caller must attest
    the source and compare a second complete observation; no FD9, scratch
    files or Config mutation is allowed. No template syntax is duplicated.
    """
    from copy import deepcopy
    from neutral_shared_apply_source_gate import _read
    if _read(candidate, uid, MAX_XML) != raw:
        raise NativeDetachedRenderError("read-only Config source changed")
    if template_factory is None and config_factory is None and helpers_factory is None:
        sys.path.insert(0, "/usr/local/opnsense/service")
        try:
            from modules import config, template
            from modules.addons.template_helpers import Helpers
        finally:
            sys.path.pop(0)
        template_factory, config_factory, helpers_factory = template.Template, config.Config, Helpers
    if not all(callable(value) for value in (template_factory, config_factory, helpers_factory)):
        raise NativeDetachedRenderError("native read-only template capability unavailable")
    tmpl = template_factory()
    configured = tmpl.list_module(MODULE)
    if not isinstance(configured, dict) or configured.get("+TARGETS") != TARGETS:
        raise NativeDetachedRenderError("unexpected Zapret native template targets")
    data = config_factory(str(candidate)).get()
    tmpl.set_config(data)
    env = tmpl._j2_env
    if env.bytecode_cache is not None:
        raise NativeDetachedRenderError("native template bytecode writer unavailable in read-only mode")
    images = {}
    for name in TARGETS:
        settings = deepcopy(tmpl._config)
        settings['TARGET_FILTERS'] = {}
        env.globals['helpers'] = helpers_factory(settings)
        page = env.get_template(MODULE.replace('.', '/') + '/' + name)
        text = page.render(settings)
        # Match the native _generate trailing newline policy. It applies
        # only to nontrivial output with a source-final LF or CR.
        if len(text) > 1 and not text.endswith('\n'):
            source, _, _ = env.loader.get_source(env, page.name)
            if source.endswith(('\n', '\r')):
                text += '\n'
        images[name] = text.encode('utf-8')
        if len(images[name]) > MAX_XML:
            raise NativeDetachedRenderError("oversized read-only template image")
    if not images['zapret.conf'] or _read(candidate, uid, MAX_XML) != raw:
        raise NativeDetachedRenderError("read-only Config source changed")
    return images


def canonical_rendered_images(saved_xml: bytes, *, owner_xml: bytes | None = None,
                              template_factory=None, config_factory=None) -> dict[str, bytes]:
    """Reproduce native outputs from already attested XML images, in scratch only.

    The caller owns FD9/Config and authenticates any immutable owner image.
    Cached shared-work templates are not inputs or authority. With an owner,
    require all three generated outputs to agree, not only zapret.conf.
    No live-file write, lock acquisition, snapshot or transition is authorized.
    """
    import tempfile

    def render(image: bytes) -> dict[str, bytes]:
        if type(image) is not bytes or not 0 < len(image) <= MAX_XML:
            raise NativeDetachedRenderError("invalid canonical Config image")
        with tempfile.TemporaryDirectory(prefix="zapret-render-") as directory:
            root = Path(directory)
            candidate = root / "candidate.xml"
            fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as writer:
                writer.write(image)
            output = root / "templates"
            render_detached(candidate, output, template_factory=template_factory,
                            config_factory=config_factory)
            images = {name: (output / path.lstrip("/")).read_bytes()
                      for name, path in TARGETS.items()}
            if not images["zapret.conf"]:
                raise NativeDetachedRenderError("empty canonical rendered Config")
            return images

    saved = render(saved_xml)
    if owner_xml is not None and render(owner_xml) != saved:
        raise NativeDetachedRenderError("saved and immutable owner templates differ")
    return saved


def _publish_canonical_config(directory: Path, images: dict[str, bytes], *,
                              owner: int, attest) -> str:
    """Selective publication of ONE derived Config, not an XML/list writer.

    Import-only filesystem seam. The native wrapper supplies the fixed
    directory and the original inherited FD9/FD4 checks. Reuse the original
    fsynced same-directory CAS; do not modify any other generated target.
    A failure after rename is uncertain: never publish a Lab snapshot from
    this result, never attempt to roll back Config or blindly retry.
    """
    from auto_detect_destination_commit import _target, _target_identity, _replace, MAX_TARGET

    if (type(images) is not dict or set(images) != set(TARGETS) or
            any(type(data) is not bytes or len(data) > MAX_TARGET for data in images.values()) or
            not images['zapret.conf'] or not callable(attest)):
        raise NativeDetachedRenderError('canonical publication input refused')
    for data in images.values():
        data.decode('utf-8')
    directory = Path(directory)
    target = directory / 'zapret.conf'
    expected = images['zapret.conf']

    def parent_identity():
        info = directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != owner or info.st_mode & 0o022):
            raise NativeDetachedRenderError('untrusted canonical target directory')
        return info.st_dev, info.st_ino, info.st_uid, info.st_gid, info.st_mode

    def observe(name):
        path = directory / name
        try:
            path.lstat()
        except FileNotFoundError:
            if name == 'zapret.conf':
                raise NativeDetachedRenderError('original rendered Config missing') from None
            return None
        data, info = _target(path, owner)
        return data, _target_identity(info)

    def observe_all():
        if parent_identity() != parent:
            raise NativeDetachedRenderError('canonical target directory changed')
        result = {name: observe(name) for name in TARGETS}
        if parent_identity() != parent:
            raise NativeDetachedRenderError('canonical target directory changed')
        return result

    def guard():
        if attest() is not True:
            raise NativeDetachedRenderError('canonical publication authority refused')

    guard()
    parent = parent_identity()
    if any(directory.glob('.auto-detect-*.tmp')):
        raise NativeDetachedRenderError('unresolved original atomic scratch')
    before = observe_all()
    guard()
    if observe_all() != before:
        raise NativeDetachedRenderError('canonical publication preimage changed')
    current, identity = before['zapret.conf']
    if current == expected:
        return 'already-canonical'

    installed = None

    def checkpoint(stage, path, data, info):
        nonlocal installed
        guard()
        observed = observe_all()
        if any(observed[name] != before[name] for name in TARGETS if name != 'zapret.conf'):
            raise NativeDetachedRenderError('canonical publication list drift')
        if stage == 'ready':
            if observed['zapret.conf'] != before['zapret.conf']:
                raise NativeDetachedRenderError('canonical publication preimage changed')
        elif stage == 'installed':
            if (path != target or data != expected or
                    observed['zapret.conf'] != (expected, _target_identity(info))):
                raise NativeDetachedRenderError('canonical publication readback refused')
            installed = observed
        else:
            raise NativeDetachedRenderError('unknown canonical publication checkpoint')

    _replace(target, current, expected, owner, stage_fn=checkpoint,
             expected_identity=identity)
    guard()
    if installed is None or observe_all() != installed:
        raise NativeDetachedRenderError('canonical publication final readback refused')
    return 'canonicalized'


def publish_canonical_config_locked(images: dict[str, bytes], *, attest) -> str:
    """Native derived Config only; no lock acquisition or snapshot authority."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock

    def locked_attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        qualified = attest()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        require_lifecycle_lock()
        return qualified

    return _publish_canonical_config(Path(TARGETS['zapret.conf']).parent, images,
                                     owner=0, attest=locked_attest)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] != "render" or not OPERATION.fullmatch(argv[2]):
        print("usage: shared_apply_render.py render OPERATION_ID", file=sys.stderr)
        return 64
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()
        regular(WORK_ROOT, 0, directory=True)
        work = WORK_ROOT / argv[2]
        regular(work, 0, directory=True)
        output = render_detached(work / "candidate.xml", work / "templates", owner=0)
        for item in output:
            print(item)
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print("ERROR: common detached template refused: " + str(error), file=sys.stderr)
        return 69
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
