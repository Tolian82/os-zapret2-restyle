#!/usr/bin/env python3
"""Seal the ONE detached Config/plan/release bundle before shared FD9 Apply.

This is an integrity witness within the existing shared-work operation, NOT
another transaction log, persistence owner, or runtime service. Production CLI
accepts only one operation ID and requires the original FreeBSD root FD9.

A sealed bundle cannot be altered/reused unnoticed between candidate build,
runtime activation and native Config save. Unknown files, symlinks, hardlinks,
foreign owners, nonregular objects and interrupted seal writes fail closed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import sys

from shared_apply_operation import _secure, SharedOperationError

WORK = Path("/var/db/zapret2/shared-work")
ID = re.compile(r"^[a-f0-9]{32}$")
SEAL = "bundle-seal.json"
TMP = ".bundle-seal.pending"
FILES = {"candidate.xml": 16 * 1024 * 1024, "plan.json": 4 * 1024 * 1024}
MAX_FILES = 4096
MAX_BYTES = 256 * 1024 * 1024


class SharedBundleError(RuntimeError):
    pass


def _stat(path: Path, owner: int, directory: bool = False) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise SharedBundleError("missing shared bundle resource") from exc
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or info.st_uid != owner or info.st_mode & 0o022 or (
        not directory and info.st_nlink != 1
    ):
        raise SharedBundleError("untrusted shared bundle owner, type or mode")
    return info


def _hash_file(path: Path, owner: int, maximum: int) -> str:
    info = _stat(path, owner)
    if info.st_size > maximum:
        raise SharedBundleError("shared bundle file size exceeded")
    digest = hashlib.sha256()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        pinned = os.fstat(fd)
        if (pinned.st_dev, pinned.st_ino, pinned.st_size) != (
            info.st_dev, info.st_ino, info.st_size
        ):
            raise SharedBundleError("shared bundle file replaced during read")
        remaining = maximum + 1
        while True:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            if remaining <= 0:
                raise SharedBundleError("shared bundle file grew during read")
            digest.update(chunk)
        after = os.fstat(fd)
        if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != (
            pinned.st_dev, pinned.st_ino, pinned.st_size, pinned.st_mtime_ns
        ):
            raise SharedBundleError("shared bundle changed during hashing")
    finally:
        os.close(fd)
    return digest.hexdigest()


def _release_hash(release: Path, owner: int, *, replacement: tuple[str, str, str] | None = None,
                  replacements: tuple[tuple[str, str, str], ...] = (),
                  _inventory: dict | None = None) -> str:
    _stat(release, owner, directory=True)
    if replacement is not None:
        if replacements:
            raise SharedBundleError("conflicting release projections")
        replacements = (replacement,)
    projected = {name: (before, after) for name, before, after in replacements}
    if len(projected) != len(replacements):
        raise SharedBundleError("duplicate release projection target")
    count, total = 0, 0
    proof = hashlib.sha256()
    # Strict traversal: no symlinks, special files or path escape possible.
    for root, dirs, files in os.walk(release, topdown=True, followlinks=False):
        path = Path(root)
        _stat(path, owner, directory=True)
        dirs.sort()
        files.sort()
        for directory in dirs:
            child = path / directory
            _stat(child, owner, directory=True)
            name = child.relative_to(release).as_posix()
            proof.update(("D\0" + name + "\n").encode())
            count += 1
            if _inventory is not None:
                if count > MAX_FILES:
                    raise SharedBundleError("diagnostic inventory exceeds limit")
                _inventory[name] = ("directory", None)
        for filename in files:
            child = path / filename
            info = _stat(child, owner)
            count += 1
            total += info.st_size
            if count > MAX_FILES or total > MAX_BYTES:
                raise SharedBundleError("shared release exceeds bounded inventory")
            name = child.relative_to(release).as_posix()
            sha = _hash_file(child, owner, MAX_BYTES)
            if name in projected:
                before, after = projected.pop(name)
                if sha != before:
                    raise SharedBundleError("release projection preimage changed")
                sha = after
            proof.update(("F\0" + name + "\0" + sha + "\n").encode())
            if _inventory is not None:
                _inventory[name] = ("file", sha)
    if projected:
        raise SharedBundleError("release projection target missing")
    if count == 0:
        raise SharedBundleError("empty shared candidate release")
    return proof.hexdigest()


def _release_difference_counts(sealed: Path, active: Path, owner: int,
                               expected: str, observed: str) -> dict:
    """Diagnostic aggregate only; never returns authorization or private names."""
    old, new = {}, {}
    if (_release_hash(sealed, owner, _inventory=old) != expected or
            _release_hash(active, owner, _inventory=new) != observed):
        raise SharedBundleError("diagnostic snapshot changed")
    common = old.keys() & new.keys()
    return {
        "added": len(new.keys() - old.keys()),
        "removed": len(old.keys() - new.keys()),
        "type_changed": sum(old[name][0] != new[name][0] for name in common),
        "content_changed": sum(old[name][0] == new[name][0] == "file" and
                               old[name][1] != new[name][1] for name in common),
    }


def fingerprint(work: Path, *, owner: int | None = None) -> dict:
    owner = os.geteuid() if owner is None else owner
    work = Path(work)
    if not ID.fullmatch(work.name):
        raise SharedBundleError("invalid shared work operation ID")
    _stat(work.parent, owner, directory=True)
    _stat(work, owner, directory=True)
    hashes = {name: _hash_file(work / name, owner, limit)
              for name, limit in FILES.items()}
    hashes["release"] = _release_hash(work / "release", owner)
    return {"schema": 1, "id": work.name, "sha256": hashes}


def _check_seal_root(work: Path, owner: int) -> None:
    _stat(work, owner, directory=True)
    if (work / TMP).exists() or (work / TMP).is_symlink():
        raise SharedBundleError("interrupted shared bundle seal must be reviewed")


def create_seal(work: Path, *, owner: int | None = None) -> dict:
    owner = os.geteuid() if owner is None else owner
    _check_seal_root(work, owner)
    if (work / SEAL).exists() or (work / SEAL).is_symlink():
        raise SharedBundleError("shared bundle is already sealed")
    manifest = fingerprint(work, owner=owner)
    raw = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    target = work / TMP
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "wb", closefd=False) as writer:
            writer.write(raw)
            writer.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    os.rename(target, work / SEAL)
    dfd = os.open(work, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                  getattr(os, "O_NOFOLLOW", 0))
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return manifest


def verify_seal(work: Path, *, owner: int | None = None) -> dict:
    owner = os.geteuid() if owner is None else owner
    _check_seal_root(work, owner)
    target = work / SEAL
    if _stat(target, owner).st_size > 1024:
        raise SharedBundleError("oversized shared bundle seal")
    fd = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        content = os.read(fd, 1025)
    finally:
        os.close(fd)
    if len(content) > 1024:
        raise SharedBundleError("oversized shared bundle seal")
    try:
        observed = json.loads(content)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise SharedBundleError("corrupt shared bundle seal") from exc
    expected = fingerprint(work, owner=owner)
    if not isinstance(observed, dict) or set(observed) != set(expected) or \
       not hmac.compare_digest(
           json.dumps(observed, sort_keys=True),
           json.dumps(expected, sort_keys=True)
       ):
        raise SharedBundleError("shared Config/release bundle changed after seal")
    return expected



def _project_retired_remove_predecessor(previous: Path, trial: Path, active: Path,
                                        qualified_trial_sha256: str, *, owner: int) -> tuple:
    """Derive the old tree plus ONLY the already ACK-qualified managed postimages.

    Caller must independently prove original FD9, trial lineage, complete
    retirement and the current Found/ACK projection. This is read-only;
    never use a caller-supplied digest as independent ownership evidence.
    The original backup and both sealed bundles are retained unchanged.
    """
    if (type(previous) is not type(trial) or not isinstance(previous, Path) or
            not isinstance(active, Path) or previous.parent != trial.parent or
            previous == trial or not ID.fullmatch(previous.name) or
            not ID.fullmatch(trial.name) or type(owner) is not int or
            type(qualified_trial_sha256) is not str or
            not re.fullmatch(r"[a-f0-9]{64}", qualified_trial_sha256)):
        raise SharedBundleError("Remove retired projection scope refused")
    backup = active.with_name("runtime-v2-backups") / f"{active.name}-{trial.name}"
    paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")

    def observe():
        old_seal = verify_seal(previous, owner=owner)
        new_seal = verify_seal(trial, owner=owner)
        old_hash = old_seal["sha256"]["release"]
        _stat(active.parent, owner, directory=True)
        _stat(backup.parent, owner, directory=True)
        if (_release_hash(backup, owner) != old_hash or
                _release_hash(active, owner) != qualified_trial_sha256):
            raise SharedBundleError("Remove retired original tree changed")
        replacements = []
        for name in paths:
            before = _hash_file(previous / "release" / name, owner, MAX_BYTES)
            if _hash_file(trial / "release" / name, owner, MAX_BYTES) != before:
                raise SharedBundleError("Remove retired managed base changed")
            after = _hash_file(active / name, owner, MAX_BYTES)
            replacements.append((name, before, after))
        replacements = tuple(replacements)
        if (_release_hash(trial / "release", owner, replacements=replacements) !=
                qualified_trial_sha256):
            raise SharedBundleError("Remove retired foreign postimage")
        projected = _release_hash(previous / "release", owner, replacements=replacements)
        if (verify_seal(previous, owner=owner) != old_seal or
                verify_seal(trial, owner=owner) != new_seal or
                _release_hash(backup, owner) != old_hash or
                _release_hash(active, owner) != qualified_trial_sha256):
            raise SharedBundleError("Remove retired projection raced")
        return old_hash, projected, replacements

    first = observe()
    if observe() != first:
        raise SharedBundleError("Remove retired projection changed")
    return first



def _retired_remove_restore_paths(record: dict, active: Path) -> tuple:
    """Derive one restore namespace from the durable original trial, not PID."""
    from shared_apply_operation import _validate_record, AUTO_REMOVE_RESTORE_PHASES
    _validate_record(record)
    if record["phase"] not in AUTO_REMOVE_RESTORE_PHASES or not isinstance(active, Path):
        raise SharedBundleError("Remove restore path scope refused")
    trial = record["detail"]["id"]
    marker = record["auto_remove_restore"]
    token = hashlib.sha256(
        b"original-auto-remove-restore-v1\0" + trial.encode("ascii") +
        bytes.fromhex(marker["resource_scope_sha256"])).hexdigest()[:32]
    if token in (trial, record["previous"]["id"]):
        raise SharedBundleError("Remove restore token collision")
    backups = active.with_name("runtime-v2-backups")
    return (token, backups / f"{active.name}-{trial}",
            backups / f"{active.name}-{token}-source",
            active.parent / f".{active.name}.stage.{token}",
            active.parent / f".{active.name}.old.{token}",
            backups / f"{active.name}-{token}")


def _attest_retired_remove_restore_layout(record: dict, previous: Path,
                                          trial: Path, active: Path, *, owner: int,
                                          recovery_record: dict | None = None) -> str:
    """Read the exact atomic rollback topology; no tree creation or deletion.

    The pending WAL already pins the original FD9/P1/retirement preimage.
    All three digests must independently reconstruct from both sealed
    bundles and the two permitted managed postimages. Foreign/incomplete
    copies and unrecognized rename combinations are never repair permits.
    """
    from shared_apply_operation import (_validate_record, AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES)
    _validate_record(record)
    recovery_work = recovery_backup = None
    if recovery_record is not None:
        _validate_record(recovery_record)
        if (recovery_record["phase"] not in AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES or
                recovery_record["auto_remove_recovery"]["restored_record"] != record):
            raise SharedBundleError("Remove recovery installed lineage changed")
        fresh = recovery_record["detail"]["id"]
        recovery_work = previous.parent / fresh
        recovery_backup = active.with_name("runtime-v2-backups") / f"{active.name}-{fresh}"
    token, prior, source, stage, parked, archive = _retired_remove_restore_paths(record, active)
    marker = record["auto_remove_restore"]
    old_sha = marker["previous_tree_sha256"]
    trial_sha = marker["trial_tree_sha256"]
    restored_sha = marker["restored_tree_sha256"]
    replacements = tuple(tuple(row) for row in marker["managed_postimages"])
    if (previous.name != record["previous"]["id"] or trial.name != record["detail"]["id"] or
            previous.parent != trial.parent or previous == trial or trial_sha == restored_sha):
        raise SharedBundleError("Remove restore lineage changed")

    def observe():
        old_seal = verify_seal(previous, owner=owner)
        new_seal = verify_seal(trial, owner=owner)
        if (old_seal["sha256"]["release"] != old_sha or
                _release_hash(previous / "release", owner, replacements=replacements) != restored_sha or
                _release_hash(trial / "release", owner, replacements=replacements) != trial_sha):
            raise SharedBundleError("Remove restore sealed projection changed")
        _stat(active.parent, owner, directory=True)
        _stat(prior.parent, owner, directory=True)
        if _release_hash(prior, owner) != old_sha:
            raise SharedBundleError("Remove restore original backup changed")
        name = active.name
        if any(path.name.startswith((f".{name}.stage.", f".{name}.old.",
                                      f"{name}.rollback-old.")) and path not in (stage, parked)
               for path in active.parent.iterdir()):
            raise SharedBundleError("Remove restore foreign atomic residue")

        def digest(path):
            try:
                path.lstat()
            except FileNotFoundError:
                return None
            return _release_hash(path, owner)

        # After the original atomic Start install, the restored image is
        # retained at the fresh generation's exact backup, not at ACTIVE.
        # Neither path nor digest is supplied by the caller.
        live_seal = None
        if recovery_work is not None:
            live_seal = verify_seal(recovery_work, owner=owner)
            if (live_seal["id"] != recovery_work.name or
                    digest(active) != live_seal["sha256"]["release"]):
                raise SharedBundleError("Remove recovery active candidate changed")
        layout = tuple(digest(path) for path in (
            source, active if recovery_backup is None else recovery_backup, stage, parked, archive))
        expected = {
            (None, trial_sha, None, None, None): "pristine",
            (restored_sha, trial_sha, None, None, None): "source-ready",
            (restored_sha, trial_sha, restored_sha, None, None): "staged",
            (restored_sha, None, restored_sha, trial_sha, None): "parked",
            (restored_sha, None, restored_sha, None, trial_sha): "backed-up",
            (restored_sha, restored_sha, None, None, trial_sha): "installed",
        }
        from shared_apply_operation import AUTO_REMOVE_TREE_RESTORED
        if (layout not in expected or
                (record["phase"] == AUTO_REMOVE_TREE_RESTORED and expected[layout] != "installed")):
            raise SharedBundleError("Remove restore atomic layout refused")
        if recovery_record is not None and expected[layout] != "installed":
            raise SharedBundleError("Remove recovery installed backup required")
        return expected[layout], layout, old_seal, new_seal, live_seal

    first = observe()
    if observe() != first:
        raise SharedBundleError("Remove restore atomic layout changed")
    return first[0]


def _sync_retired_remove_tree(tree: Path, *, owner: int) -> None:
    """Sync the actual files and directories, never a renamed-away inode."""
    def sync(path, directory=False):
        before = _stat(path, owner, directory=directory)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW |
                     (os.O_DIRECTORY if directory else 0))
        try:
            actual = os.fstat(fd)
            if (actual.st_dev, actual.st_ino) != (before.st_dev, before.st_ino):
                raise SharedBundleError("Remove restore sync inode changed")
            os.fsync(fd)
            after = _stat(path, owner, directory=directory)
            if (after.st_dev, after.st_ino) != (actual.st_dev, actual.st_ino):
                raise SharedBundleError("Remove restore sync name changed")
        finally:
            os.close(fd)

    for root, dirs, names in os.walk(tree, topdown=False, followlinks=False):
        directory = Path(root)
        for name in names:
            sync(directory / name)
        for name in dirs:
            _stat(directory / name, owner, directory=True)
        sync(directory, directory=True)
    sync(tree.parent, directory=True)


def _project_acked_learning_tree(work: Path, active: Path, plans: tuple, *,
                                 owner: int) -> str:
    """Compare a full tree to an ordered, already-qualified P1 ACK chain.

    Import-only integrity primitive. It does NOT validate ACK authority,
    supply a native owner, authorize Start, or handle a partial plan/rollover.
    The caller must separately prove complete original cycle-zero history
    under the original FD9/P2a/Config/target locks. Do not pass GUI input.
    Only the two existing managed HOSTLIST files may differ from the seal.
    """
    digest, _, _ = _project_learning_tree(work, active, plans, owner=owner)
    return digest


def _managed_learning_boundary_digest(edit, epoch, anchor):
    from dataclasses import asdict
    return hashlib.sha256(json.dumps(dict(edit=asdict(edit), epoch=epoch, anchor=anchor),
        sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def _project_managed_learning_tree(work: Path, active: Path, tip: dict, *,
                                   owner: int, edit, epoch: str, anchor: tuple,
                                   pending: dict | None = None, checkpointed: bool = False,
                                   prepared: bool = False):
    """Project one original managed CAS across qualified ACKs and cursor anchors.

    A rolled-over anchor is produced only by the original locked cursor swap
    after full readback. It carries two managed hashes, not a second journal.
    Caller authenticates the original cursor anchor and immutable WAL pair.
    An optional ONE open, separately qualified plan is not an ACK and never
    grants commit/cleanup permission. Its live prefix is checked by the
    existing partial projection against the managed-adjusted ACK history.
    For a separately reattested source intent without destination effects,
    prepared=True projects only the closed ACK prefix.
    """
    from neutral_shared_apply_source_gate import LearningSingleEditPreimage

    def digest(value):
        return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    if (type(edit) is not LearningSingleEditPreimage or edit.authorization != "NONE" or
            edit.physical_transition_allowed is not False or work.name != edit.physical_generation or
            not ID.fullmatch(edit.logical_generation) or edit.logical_generation == work.name or
            not digest(epoch) or type(anchor) is not tuple or len(anchor) != 2 or
            type(anchor[0]) is not int or not 0 <= anchor[0] <= 512 or not digest(anchor[1]) or
            type(tip) is not dict or type(tip.get("cycle")) is not int or tip["cycle"] < 0 or
            type(prepared) is not bool or type(checkpointed) is not bool or
            (prepared and (pending is not None or checkpointed)) or
            (checkpointed and pending is None) or
            (pending is not None and type(pending) is not dict) or
            (pending is None and not prepared and (tip.get("slot") is not None or tip.get("intent") is not None)) or
            ((pending is not None or prepared) and (
             tip.get("slot") is None or type(tip.get("intent")) is not dict or
             tip["intent"].get("kind") != "original-learning-cycle-prepared" or
             tip["intent"].get("sequence") != tip.get("sequence") or
             tip["intent"].get("cycle") != tip["cycle"])) or
            tip.get("debug_cut_pending") is not None or tip.get("epoch_sha256") != epoch or
            type(tip.get("sequence")) is not int or not 0 <= tip["sequence"] <= 512 or
            type(tip.get("acked_plans")) is not tuple or type(tip.get("acked_sha256")) is not tuple or
            len(tip["acked_plans"]) != tip["sequence"] or len(tip["acked_sha256"]) != tip["sequence"] or
            not all(digest(value) for value in tip["acked_sha256"])):
        raise SharedBundleError("invalid managed learning ACK boundary")
    base = tip.get("managed_projection")
    if tip["cycle"] == 0:
        if (base is not None or anchor[0] > tip["sequence"] or
                (epoch, *tip["acked_sha256"])[anchor[0]] != anchor[1]):
            raise SharedBundleError("invalid managed learning ACK boundary")
        first_ack = epoch
        kwargs = dict(_managed_boundary=(anchor[0], edit))
    else:
        if (type(base) is not dict or set(base) != {"boundary_sha256", "tree_sha256", "postimages", "ack_sha256"} or
                base["ack_sha256"] != tip.get("projection_anchor_ack_sha256") or
                base["boundary_sha256"] != _managed_learning_boundary_digest(edit, epoch, anchor) or
                not digest(base["tree_sha256"]) or not digest(tip.get("projection_anchor_ack_sha256"))):
            raise SharedBundleError("invalid managed learning rollover boundary")
        first_ack = tip["projection_anchor_ack_sha256"]
        kwargs = dict(_managed_projection_base=base)
    if ((first_ack, *tip["acked_sha256"])[-1] != tip.get("previous_ack_sha256") or
            len(set((first_ack, *tip["acked_sha256"]))) != tip["sequence"] + 1):
        raise SharedBundleError("invalid managed learning ACK continuation")
    successor = work.with_name(edit.logical_generation)
    def sealed():
        prior, logical = verify_seal(work, owner=owner), verify_seal(successor, owner=owner)
        if (_hash_file(work / SEAL, owner, 1024) != edit.physical_seal_sha256 or
                _hash_file(successor / SEAL, owner, 1024) != edit.logical_seal_sha256 or
                edit.name not in ("hostlist-youtube.txt", "hostlist-user.txt") or
                _hash_file(successor / "release" / "managed" / edit.name, owner, MAX_BYTES) != edit.after_sha256):
            raise SharedBundleError("managed learning sealed boundary changed")
        return prior, logical
    pins = sealed()
    result, installed, remaining = _project_learning_tree(
        work, active, tip["acked_plans"], owner=owner, pending=pending, checkpointed=checkpointed, **kwargs)
    if sealed() != pins:
        raise SharedBundleError("managed learning boundary seals raced")
    if pending is None:
        return result
    return dict(tree_sha256=result, installed_live=installed,
                remaining_live=remaining, checkpointed=checkpointed,
                commit_authorized=False, ack_authorized=False)


def _fold_managed_learning_tree(work, active, tip, *, owner, edit, epoch, anchor):
    """Compact the already validated history in the existing next cursor anchor."""
    tree = _project_managed_learning_tree(work, active, tip, owner=owner,
        edit=edit, epoch=epoch, anchor=anchor)
    postimages = {name: _hash_file(active / ("managed/hostlist-" + name + ".txt"), owner, MAX_BYTES)
                  for name in ("youtube", "user")}
    base = dict(boundary_sha256=_managed_learning_boundary_digest(edit, epoch, anchor),
                tree_sha256=tree, postimages=postimages, ack_sha256=tip["previous_ack_sha256"])
    # Verify the compact form itself against the exact sealed and active tree.
    if _project_learning_tree(work, active, (), owner=owner, _managed_projection_base=base)[0] != tree:
        raise SharedBundleError("managed learning rollover tree changed")
    return base


def _project_partial_learning_tree(work: Path, active: Path, plans: tuple,
                                   pending: dict, *, owner: int,
                                   checkpointed: bool = False) -> dict:
    """Read-only active-tree projection with ONE separately qualified open P1.

    The caller must authenticate the ACK prefix, the open original intent,
    original source/P1/Found plan and checkpoint (if any), under original
    FD9/P2a/Config/target locks. This checks only the managed tree, not the
    Found prefix, source bytes, physical ACK, or permission to resume P1.
    Never treat a pending plan as an acknowledged plan or a Start grant.
    """
    if type(pending) is not dict:
        raise SharedBundleError("invalid pending learning projection")
    digest, installed, remaining = _project_learning_tree(
        work, active, plans, owner=owner, pending=pending,
        checkpointed=checkpointed)
    return dict(tree_sha256=digest, installed_live=installed,
                remaining_live=remaining, checkpointed=checkpointed,
                commit_authorized=False, ack_authorized=False)


def _project_learning_tree(work: Path, active: Path, plans: tuple, *, owner: int,
                           pending: dict | None = None, checkpointed: bool = False,
                           _retired_logical_active: Path | None = None,
                           _managed_boundary: tuple | None = None,
                           _managed_projection_base: dict | None = None):
    # Historical Remove compares the archived physical trial against plans
    # which still name the ORIGINAL live paths. No pending plan may use it.
    if _retired_logical_active is not None and (
            pending is not None or checkpointed or
            _retired_logical_active != Path("/usr/local/etc/zapret2/runtime-v2")):
        raise SharedBundleError("invalid retired ACK projection scope")
    logical_active = active if _retired_logical_active is None else _retired_logical_active
    if type(plans) is not tuple or len(plans) > 512:
        raise SharedBundleError("invalid ACK projection history")
    if (type(checkpointed) is not bool or
            (pending is None and checkpointed) or
            (pending is not None and (len(plans) == 512 or
             type(pending) is not dict or pending.get("schema") != 3 or
             type(pending.get("live")) is not dict))):
        raise SharedBundleError("invalid pending learning projection")
    seal = verify_seal(work, owner=owner)
    release = work / "release"
    allowed = {name: "managed/hostlist-" + name + ".txt"
               for name in ("youtube", "user")}
    originals = {}
    current = {}
    def apply_managed_boundary():
        _, edit = _managed_boundary
        for path in allowed.values():
            if path not in originals:
                originals[path] = _hash_file(release / path, owner, MAX_BYTES)
                current[path] = originals[path]
        if tuple((path, current[path]) for path in allowed.values()) != edit.acked_postimages:
            raise SharedBundleError("managed learning ACK postimages changed")
        def projected():
            return _release_hash(release, owner, replacements=tuple(
                (path, originals[path], current[path]) for path in sorted(originals)))
        path = "managed/" + edit.name
        if (path not in current or current[path] != edit.before_sha256 or
                edit.before_sha256 == edit.after_sha256 or projected() != edit.before_tree_sha256):
            raise SharedBundleError("managed learning before-tree changed")
        current[path] = edit.after_sha256
        if projected() != edit.after_tree_sha256:
            raise SharedBundleError("managed learning after-tree changed")

    if _managed_projection_base is not None:
        base = _managed_projection_base
        images = base.get("postimages") if type(base) is dict else None
        if (_managed_boundary is not None or _retired_logical_active is not None or
                type(images) is not dict or set(images) != set(allowed) or
                any(type(v) is not str or re.fullmatch(r"[0-9a-f]{64}", v) is None for v in images.values())):
            raise SharedBundleError("invalid managed learning rollover postimages")
        for name, path in allowed.items():
            originals[path] = _hash_file(release / path, owner, MAX_BYTES)
            current[path] = images[name]
        if _release_hash(release, owner, replacements=tuple(
                (path, originals[path], current[path]) for path in sorted(originals))) != base.get("tree_sha256"):
            raise SharedBundleError("managed learning rollover base tree changed")

    if _managed_boundary is not None and _retired_logical_active is not None:
        raise SharedBundleError("invalid managed learning boundary projection scope")
    for index, plan in enumerate(plans):
        if _managed_boundary is not None and index == _managed_boundary[0]:
            apply_managed_boundary()
        if type(plan) is not dict or type(plan.get("live", {})) is not dict:
            raise SharedBundleError("invalid ACK projection plan")
        live = plan.get("live", {})
        if set(live) - set(allowed):
            raise SharedBundleError("foreign ACK projection target")
        for name, row in live.items():
            path = allowed[name]
            if (type(row) is not dict or row.get("path") != str(logical_active / path) or
                    any(type(row.get(key)) is not str or
                        re.fullmatch(r"[0-9a-f]{64}", row[key]) is None
                        for key in ("before", "after")) or
                    row["before"] == row["after"]):
                raise SharedBundleError("invalid ACK projection postimage")
            if path not in originals:
                originals[path] = _hash_file(release / path, owner, MAX_BYTES)
                current[path] = originals[path]
            if row["before"] != current[path]:
                raise SharedBundleError("ACK projection chain discontinuity")
            current[path] = row["after"]
    if _managed_boundary is not None and len(plans) == _managed_boundary[0]:
        apply_managed_boundary()
    # A pending plan is NOT another ACK. Its before image must continue
    # the full ACK chain even when the physical write has not happened.
    pins = {}
    installed = []
    remaining = []
    if pending is not None:
        from auto_detect_destination_commit import _file_identity
        _stat(active, owner, directory=True)
        _stat(active / "managed", owner, directory=True)
        live = pending["live"]
        if set(live) - set(allowed):
            raise SharedBundleError("foreign pending learning target")
        for name, row in sorted(live.items()):
            path = allowed[name]
            fields = ("before_device", "before_inode", "before_ctime_ns",
                      "before_mtime_ns", "before_size")
            if (type(row) is not dict or row.get("path") != str(active / path) or
                    any(type(row.get(k)) is not str or
                        re.fullmatch(r"[0-9a-f]{64}", row[k]) is None
                        for k in ("before", "after")) or
                    row["before"] == row["after"] or
                    any(type(row.get(k)) is not int or row[k] < 0 for k in fields) or
                    row["before_inode"] == 0):
                raise SharedBundleError("invalid pending learning postimage")
            if path not in originals:
                originals[path] = _hash_file(release / path, owner, MAX_BYTES)
                current[path] = originals[path]
            if row["before"] != current[path]:
                raise SharedBundleError("pending learning chain discontinuity")
            target = active / path
            identity = _file_identity(_stat(target, owner))
            observed = _hash_file(target, owner, MAX_BYTES)
            if _file_identity(_stat(target, owner)) != identity:
                raise SharedBundleError("pending learning target changed during read")
            pins[path] = (identity, observed)
            if observed == row["before"]:
                if checkpointed or identity != tuple(row[k] for k in fields):
                    raise SharedBundleError("pending learning preimage not original")
                remaining.append(name)
            elif observed == row["after"]:
                # Original DestinationCommit writes live targets in sorted
                # order, AFTER all Found. A non-prefix live state refuses.
                if remaining:
                    raise SharedBundleError("pending learning write order changed")
                installed.append(name)
                current[path] = observed
            else:
                raise SharedBundleError("foreign pending learning image")
    replacements = tuple((path, originals[path], current[path])
                         for path in sorted(originals))
    expected = _release_hash(release, owner, replacements=replacements)
    first = _release_hash(active, owner)
    if first != expected or _release_hash(active, owner) != first:
        raise SharedBundleError("active tree differs from ACK projection")
    if (verify_seal(work, owner=owner) != seal or
            _release_hash(release, owner, replacements=replacements) != expected):
        raise SharedBundleError("ACK projection sealed source changed")
    if pending is not None:
        _stat(active, owner, directory=True)
        _stat(active / "managed", owner, directory=True)
        for path, (identity, observed) in pins.items():
            target = active / path
            if (_file_identity(_stat(target, owner)) != identity or
                    _hash_file(target, owner, MAX_BYTES) != observed or
                    _file_identity(_stat(target, owner)) != identity):
                raise SharedBundleError("pending learning target changed after projection")
    return expected, tuple(installed), tuple(remaining)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("seal", "verify") or \
       not ID.fullmatch(argv[2]):
        return 64
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()
        _secure(WORK, directory=True, owner=0)
        work = WORK / argv[2]
        if argv[1] == "seal":
            create_seal(work, owner=0)
        else:
            verify_seal(work, owner=0)
    except (SharedOperationError, SharedBundleError, OSError, ValueError) as exc:
        print("ERROR: shared release integrity refused: " + str(exc),
              file=sys.stderr)
        return 69
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
