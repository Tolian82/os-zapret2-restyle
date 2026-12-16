#!/usr/bin/env python3
"""#1052 P2: protected native raw/debug producer layout, not a collector.

Only the existing original shared-FD9 launch path invokes prepare_native()
before the ONE native engine starts; the existing post-drop worker verifies
its exact original inodes. The unprivileged engine may open the two files
but may not create/unlink root-owned queue entries or access pending.
No reset, Config mutation, alternate daemon or second worker is permitted.
"""
from __future__ import annotations

import os
from pathlib import Path
import pwd
import re
import stat
import sys

ROOT = Path("/var/db/zapret2-auto-detect")
RAW_PATH = ROOT / "inbox.txt"
DEBUG_PATH = ROOT / "debug.log"
ROOT_MODE = 0o710
FILE_MODE = 0o660
PENDING_MODE = 0o700
ENGINE_USER = "nobody"
LEARNING_NAME = re.compile(r"learning-([0-9a-f]{32})-([1-9][0-9]{0,2})\.txt\Z")


class StorageRefused(RuntimeError):
    """A missing, unsafe or partially provisioned producer layout."""


def _secure(path: Path, *, directory: bool, uid: int, gid: int,
            mode: int, links: int | None = None) -> os.stat_result:
    info = path.lstat()
    correct = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (not correct or info.st_uid != uid or info.st_gid != gid
            or stat.S_IMODE(info.st_mode) != mode
            or (links is not None and info.st_nlink != links)):
        raise StorageRefused("unsafe_native_producer_artifact")
    return info


def _sync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW |
                 getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _parent(root: Path, uid: int) -> None:
    info = root.parent.lstat()
    # Traversable but never writable by the dropped engine or other users.
    # This MUST NOT be the original private /var/db/zapret2 parent (0700).
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid
            or info.st_mode & 0o022 or not info.st_mode & 0o001):
        raise StorageRefused("producer_parent_not_safe_and_traversable")


def _entry(root: Path, name: str, *, directory: bool, uid: int,
           gid: int, mode: int, fresh_only: bool = False) -> None:
    path = root / name
    try:
        if directory:
            path.mkdir(mode=0o700)
        else:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY |
                         os.O_NOFOLLOW, 0o600)
            try:
                os.fchown(fd, uid, gid)
                os.fchmod(fd, mode)
                os.fsync(fd)
            finally:
                os.close(fd)
    except FileExistsError:
        if fresh_only:
            raise StorageRefused("fresh_learning_inbox_already_exists") from None
        pass  # Never repair an untrusted existing object by chmod/chown.
    else:
        if directory:
            os.chown(path, uid, gid, follow_symlinks=False)
            path.chmod(mode)
        _sync(root)
    _secure(path, directory=directory, uid=uid, gid=gid, mode=mode,
            links=None if directory else 1)



def _learning_names(names: tuple[str, ...]) -> tuple[str, ...]:
    """Qualify only generator-owned per-profile paths, before any write."""
    if type(names) is not tuple or len(names) > 255:
        raise StorageRefused("unqualified_native_learning_inbox_set")
    numbers = []
    generations = set()
    for name in names:
        found = LEARNING_NAME.fullmatch(name) if type(name) is str else None
        if found is None or int(found[2]) > 255:
            raise StorageRefused("unqualified_native_learning_inbox_name")
        generations.add(found[1])
        numbers.append(int(found[2]))
    if (len(generations) > 1 or
            len(set(numbers)) != len(numbers) or
            (bool(numbers) and
             numbers != list(range(numbers[0], numbers[0] + len(numbers))))):
        raise StorageRefused("ambiguous_native_learning_inbox_sequence")
    return names


def _prepare(root: Path, *, uid: int, engine_gid: int,
             learning_inboxes: tuple[str, ...] = ()) -> None:
    """Internal testable primitive. The only production root is ROOT.

    The current native launcher still calls this with NO learning inboxes;
    this bounded extension is inert until the approved FD9 generation map
    is connected to the same prelaunch owner and P2 pipeline.
    """
    if (root == root.parent or not root.is_absolute()
            or not isinstance(engine_gid, int) or engine_gid < 0):
        raise StorageRefused("invalid_producer_location_or_group")
    names = _learning_names(learning_inboxes)
    _parent(root, uid)
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        # A newly created 0700 directory must get the engine's group before
        # granting group execute; no broad directory listing or group write.
        os.chown(root, uid, engine_gid, follow_symlinks=False)
        root.chmod(ROOT_MODE)
        _sync(root.parent)
    _secure(root, directory=True, uid=uid, gid=engine_gid, mode=ROOT_MODE)
    allowed = {"pending", "inbox.txt", "debug.log", "worker.lock"} | set(names)
    # A different generation's existing inbox is a foreign object. Refuse
    # BEFORE creating even one newly named file in this original root.
    if set(os.listdir(root)) - allowed:
        raise StorageRefused("foreign_native_producer_entry")
    _entry(root, "pending", directory=True, uid=uid,
           gid=uid, mode=PENDING_MODE)
    for name in ("inbox.txt", "debug.log", *names):
        _entry(root, name, directory=False, uid=uid,
               gid=engine_gid, mode=FILE_MODE)
    # Unknown objects are preserved, but never silently accepted.
    # pending contents are owned by the future durable queue.
    if set(os.listdir(root)) - allowed:
        raise StorageRefused("foreign_native_producer_entry")
    lock = root / "worker.lock"
    if lock.exists() or lock.is_symlink():
        _secure(lock, directory=False, uid=uid, gid=uid,
                mode=0o600, links=1)
    _sync(root)


def _pristine_base_pin(root: Path, *, uid: int, engine_gid: int) -> tuple:
    """Qualify only reversible absent/empty base, before any inode creation."""
    _parent(root, uid)
    parent = root.parent.lstat()
    parent_pin = (parent.st_dev, parent.st_ino, parent.st_mode, parent.st_uid, parent.st_gid)
    try:
        info = root.lstat()
    except FileNotFoundError:
        return parent_pin, ("absent",)
    _secure(root, directory=True, uid=uid, gid=engine_gid, mode=ROOT_MODE)
    if list(root.iterdir()):
        raise StorageRefused("pristine_learning_base_not_empty")
    def pin(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
                st.st_nlink, st.st_mtime_ns, st.st_ctime_ns)
    layout = ("empty", pin(info))
    if pin(root.lstat()) != layout[1]:
        raise StorageRefused("pristine_learning_base_changed")
    return parent_pin, layout


def _prepare_pristine_learning_base(root: Path, *, uid: int, engine_gid: int,
                                    expected: tuple) -> None:
    """Private fresh base writer; caller owns a durable claim before FD4.

    Never accept a partially provisioned base or replace an existing empty
    directory. The sole original DurableInbox opens worker.lock afterwards.
    A partial failure remains the caller's WAL obligation, not a retry.
    """
    if _pristine_base_pin(root, uid=uid, engine_gid=engine_gid) != expected:
        raise StorageRefused("pristine_learning_base_preimage_changed")
    if expected[1][0] == "absent":
        root.mkdir(mode=0o700)  # EEXIST is not permission to reuse a new root.
        os.chown(root, uid, engine_gid, follow_symlinks=False)
        root.chmod(ROOT_MODE)
        _sync(root.parent)
    info = _secure(root, directory=True, uid=uid, gid=engine_gid, mode=ROOT_MODE)
    root_id = (info.st_dev, info.st_ino)
    if expected[1][0] == "empty" and root_id != expected[1][1][:2]:
        raise StorageRefused("pristine_learning_base_root_changed")
    def same_root():
        p = root.parent.lstat()
        st = _secure(root, directory=True, uid=uid, gid=engine_gid, mode=ROOT_MODE)
        if ((p.st_dev, p.st_ino, p.st_mode, p.st_uid, p.st_gid) != expected[0] or
                (st.st_dev, st.st_ino) != root_id):
            raise StorageRefused("pristine_learning_base_root_changed")
    for name in ("pending", "inbox.txt", "debug.log"):
        same_root()
        _entry(root, name, directory=name == "pending", uid=uid,
               gid=uid if name == "pending" else engine_gid,
               mode=PENDING_MODE if name == "pending" else FILE_MODE, fresh_only=True)
    same_root()
    if set(os.listdir(root)) != {"pending", "inbox.txt", "debug.log"}:
        raise StorageRefused("pristine_learning_base_foreign_entry")
    _sync(root)


def prepare_inherited_learning_inboxes(queue, names: tuple[str, ...]) -> None:
    """Expand ONLY the existing idle producer under its already held P2a.

    Never recreate a base inode, lock, pending or root. A partial failure
    remains the caller's durable D16 obligation, not a repeatable prepare.
    """
    from auto_detect_queue import DurableInbox
    names = _learning_names(names)
    if (not isinstance(queue, DurableInbox) or not queue._held or
            queue.writer_gid is None or not names):
        raise StorageRefused("inherited_learning_idle_scope_required")
    queue._verify()
    root = queue.root
    base = {"pending", "worker.lock", "inbox.txt", "debug.log"}
    if queue.segments() or set(os.listdir(root)) != base:
        raise StorageRefused("inherited_learning_idle_layout_changed")
    def pin(name):
        st = (root / name).lstat()
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
                st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    _secure(root / "pending", directory=True, uid=queue.uid, gid=queue.uid, mode=PENDING_MODE)
    lock = _secure(root / "worker.lock", directory=False, uid=queue.uid,
                   gid=queue.uid, mode=0o600, links=1)
    held = os.fstat(queue.locked_fd)
    if (lock.st_dev, lock.st_ino) != (held.st_dev, held.st_ino):
        raise StorageRefused("inherited_learning_idle_lock_changed")
    for name in ("inbox.txt", "debug.log"):
        _secure(root / name, directory=False, uid=queue.uid, gid=queue.writer_gid,
                mode=FILE_MODE, links=1)
    def root_pin():
        st = _secure(root, directory=True, uid=queue.uid, gid=queue.writer_gid, mode=ROOT_MODE)
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid, st.st_nlink)
    original_root = root_pin()
    prior = tuple(pin(name) for name in sorted(base))
    if any((root / name).lstat().st_size for name in ("inbox.txt", "debug.log")):
        raise StorageRefused("inherited_learning_idle_data_changed")
    for name in names:
        if root_pin() != original_root:
            raise StorageRefused("inherited_learning_idle_root_changed")
        _entry(root, name, directory=False, uid=queue.uid,
               gid=queue.writer_gid, mode=FILE_MODE, fresh_only=True)
    if (root_pin() != original_root or set(os.listdir(root)) != base | set(names) or queue.segments() or
            tuple(pin(name) for name in sorted(base)) != prior):
        raise StorageRefused("inherited_learning_idle_postimage_changed")
    _sync(root)


def prepare_native() -> None:
    """Original-FD9 launcher-only primitive, never a standalone CLI."""
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise StorageRefused("native_root_freebsd_only")
    # NEVER use the generic nobody account as a separate process owner.
    # This group is only for existing dvtws2 open(2) access to exact files.
    identity = pwd.getpwnam(ENGINE_USER)
    if identity.pw_gid <= 0:
        raise StorageRefused("native_engine_group_unqualified")
    _prepare(ROOT, uid=0, engine_gid=identity.pw_gid)




def prepare_native_learning(names: tuple[str, ...]) -> None:
    """Original FD9-only N-inbox preparation after SEALED source-map proof.

    This does not independently authorize a generation: the caller must
    already have attested the original sealed candidate and mapped these
    exact names to qualified native learning profiles. It uses precisely
    the existing producer root and P2a layout, never a second queue.
    """
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise StorageRefused("learning_native_root_freebsd_only")
    validated = _learning_names(names)
    if not validated:
        raise StorageRefused("empty_learning_native_producer_set")
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    identity = pwd.getpwnam(ENGINE_USER)
    if identity.pw_uid <= 0 or identity.pw_gid <= 0:
        raise StorageRefused("learning_native_engine_group_unqualified")
    _prepare(ROOT, uid=0, engine_gid=identity.pw_gid,
             learning_inboxes=validated)


def main() -> None:
    raise SystemExit("P2g is an import-only storage primitive; no native CLI enabled")


if __name__ == "__main__":
    main()
