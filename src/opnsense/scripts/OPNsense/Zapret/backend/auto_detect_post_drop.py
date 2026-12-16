#!/usr/bin/env python3
"""#1052 P2: single original-FD9 sealed observer/producer and PID gates.

The existing configd/service FD9 owner authorizes a source-bound schema-2
candidate, verifies the native raw/debug layout before starting the ONE
engine, seals immutable pretraffic identities and restores exact producer
inode ownership after the engine drops credentials but before IPFW divert.
No second start route, collector, Config writer, ACK or daemon.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import re
from pathlib import Path
import pwd
import stat
import subprocess
import sys
from typing import Callable

from auto_detect_fd import OwnerToken, _owner_snapshot
from auto_detect_debug_window import _read_exact, DebugWindowRefused
from auto_detect_queue import DurableInbox, QueueSafetyError
from auto_detect_storage import (
    ROOT, RAW_PATH, DEBUG_PATH, ENGINE_USER,
    ROOT_MODE, FILE_MODE, PENDING_MODE, _parent,
    _learning_names, StorageRefused,
)

class PostDropRefused(RuntimeError):
    """A changed original inode/process prevents IPFW activation."""


@dataclass(frozen=True)
class OriginalProducer:
    root: Path
    root_uid: int
    root_gid: int
    engine_uid: int
    engine_gid: int
    # One ordered identity per actual original producer file, never raw data.
    identities: tuple[tuple[int, int, int], ...]
    # Additional learning files are structural-only until original FD9
    # runtime seal, multiple-inbox receipts, and ACK are connected.
    learning_names: tuple[str, ...] = ()


def _check_layout(root: Path, root_uid: int, root_gid: int, engine_gid: int,
                  learning_names: tuple[str, ...] = ()) -> None:
    try:
        names = _learning_names(learning_names)
    except StorageRefused as exc:
        raise PostDropRefused("unsafe_original_learning_source_names") from exc
    try:
        info = root.lstat()
        pending = (root / "pending").lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != root_uid or
                info.st_gid != engine_gid or
                stat.S_IMODE(info.st_mode) != ROOT_MODE or
                not stat.S_ISDIR(pending.st_mode) or pending.st_uid != root_uid or
                pending.st_gid != root_gid or
                stat.S_IMODE(pending.st_mode) != PENDING_MODE or
                set(os.listdir(root)) -
                ({"pending", "inbox.txt", "debug.log", "worker.lock"} | set(names))):
            raise PostDropRefused("unsafe_original_producer_layout")
        lock = root / "worker.lock"
        if lock.exists() or lock.is_symlink():
            st = lock.lstat()
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != root_uid or
                    st.st_gid != root_gid or st.st_nlink != 1 or
                    stat.S_IMODE(st.st_mode) != 0o600):
                raise PostDropRefused("unsafe_original_producer_lock")
    except (OSError, ValueError) as exc:
        raise PostDropRefused("original_producer_layout_unavailable") from exc


def _identity(path: Path, *, uid: tuple[int, ...], gid: int,
              expected: tuple[int, int, int] | None = None) -> tuple[int, int, int]:
    try:
        entry = path.lstat()
    except OSError as exc:
        raise PostDropRefused("original_producer_entry_unavailable") from exc
    inode = (entry.st_dev, entry.st_ino, entry.st_nlink)
    if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or
            stat.S_IMODE(entry.st_mode) != FILE_MODE or
            entry.st_uid not in uid or entry.st_gid != gid or
            (expected is not None and inode != expected)):
        raise PostDropRefused("original_producer_inode_drift")
    return inode


def _capture(root: Path, *, root_uid: int, root_gid: int, engine_uid: int,
             engine_gid: int, learning_names: tuple[str, ...] = (),
             queue_fd: int | None = None) -> OriginalProducer:
    """Testable scoped precursor. Does not change either producer file."""
    if (not isinstance(root, Path) or not root.is_absolute() or
            type(root_uid) is not int or root_uid < 0 or
            type(root_gid) is not int or root_gid < 0 or
            type(engine_uid) is not int or engine_uid <= 0 or
            type(engine_gid) is not int or engine_gid <= 0 or
            root_uid == engine_uid):
        raise PostDropRefused("unqualified_original_producer_identity")
    # The original P2a queue flock is the ONLY serialization owner for
    # prelaunch raw/old-inode state. The FD9 caller retains its independent
    # common Apply lock; this short nested P2a lock is not a new worker.
    # Neither a nonempty prior native debug history nor foreign-generation
    # pending may be inherited by a new original shared-FD9 observer.
    try:
        _check_layout(root, root_uid, root_gid, engine_gid, learning_names)
        queue = DurableInbox(root, owner_uid=root_uid, writer_gid=engine_gid)
        # An in-flight bound Apply holds P2a BEFORE Config. Borrow that
        # exact OFD, rather than opening/locking worker.lock a second time.
        with (queue.exclusive() if queue_fd is None else queue.inherited_exclusive(queue_fd)):
            _check_layout(root, root_uid, root_gid, engine_gid, learning_names)
            if queue.segments():
                raise PostDropRefused("unprocessed_original_pending_prelaunch")
            identities = []
            for name in ("inbox.txt", "debug.log", *learning_names):
                path = root / name
                stat_before, bytes_before = _read_exact(
                    path, owner_uid=root_uid, writer_gid=engine_gid)
                identity = _identity(path, uid=(root_uid,), gid=engine_gid)
                if bytes_before or stat_before.st_size or identity != (
                        stat_before.st_dev, stat_before.st_ino, stat_before.st_nlink):
                    raise PostDropRefused("nonempty_or_changed_original_pretraffic_inode")
                identities.append(identity)
            if identities[0][:2] == identities[1][:2]:
                raise PostDropRefused("aliased_original_raw_and_debug")
            if len({ident[:2] for ident in identities}) != len(identities):
                raise PostDropRefused("aliased_original_producer_inode")
            _check_layout(root, root_uid, root_gid, engine_gid, learning_names)
            return OriginalProducer(root, root_uid, root_gid,
                                    engine_uid, engine_gid, tuple(identities),
                                    learning_names)
    except (QueueSafetyError, DebugWindowRefused, OSError) as exc:
        raise PostDropRefused("original_pretraffic_queue_or_inode_unavailable") from exc


PROVENANCE_FIELDS = ("release_seal_sha256", "original_args_sha256",
                     "final_args_sha256", "native_map_sha256",
                     "source_map_sha256", "witness_sha256")


def match_zero_cut(record, sources, producer, seed_raw, provenance, *,
                   historical=False, linked_start=False, running_learning=False):
    """Exact first-owner or in-flight failed linked Start pretraffic proof.

    `producer` MUST be obtained via the existing auto_detect_post_drop._capture
    while borrowing the original P2a descriptor. The caller must independently
    verify original locks, record, root/seal and physical runtime before/after.
    This comparator never reads a mutable file or invents a running owner.
    """
    def refuse():
        raise ValueError('linked_learning_zero_cut_not_exact' if linked_start else
                         'first_learning_zero_cut_not_exact')

    if (type(historical) is not bool or type(linked_start) is not bool or
            type(running_learning) is not bool or (running_learning and (historical or linked_start)) or
            type(record) is not dict or type(seed_raw) is not bytes or
            record.get('manifest', {}).get('schema') != 2):
        refuse()
    from shared_apply_operation import (_running_auto_recovery_attempt, _validate_record,
        AUTO_REMOVE_COLD_ACTIVATING)
    cold = linked_start and record.get("phase") == AUTO_REMOVE_COLD_ACTIVATING
    linked = linked_start and "linked_learning" in record
    changed = linked and not _running_auto_recovery_attempt(record)
    if running_learning:
        _validate_record(record)
        d16 = record.get("running_predecessor", {}).get("d16", {})
        if (record.get("phase") != "activating" or
                record.get("running_predecessor", {}).get("schema") != 2 or
                d16.get("state") not in ("claimed", "seeded", "launching", "launched", "stopping",
                                         "drained", "cleaning") or
                (d16["state"] != "claimed" and hashlib.sha256(seed_raw).hexdigest() != d16["seed_sha256"])):
            refuse()
    elif linked:
        from shared_apply_operation import _validate_linked_learning
        _validate_linked_learning(record)
        if (historical or record["phase"] not in ("activating", "activated") or
                (record["phase"] == "activated" and hashlib.sha256(seed_raw).hexdigest() !=
                 record["linked_learning"]["pretraffic_sha256"])):
            refuse()
    elif cold:
        _validate_record(record)
        if historical or record["auto_remove_cold_activation"].get("launch_claimed") is not True:
            refuse()
    elif linked_start:
        # Only the joined failure coordinator may use this exact scope. The
        # caller independently checks both immutable pins, old STOPPED,
        # unchanged Config, absence of writers and in-flight preimage.
        if (historical or record.get('phase') != 'activating' or
                set(record) != {'schema', 'phase', 'detail', 'previous', 'manifest', 'previous_manifest'} or
                record['previous_manifest'].get('schema') != 2 or
                record['detail']['page'] != 'strategies' or
                record['detail']['changed_fields'] != [] or
                record['previous']['id'] == record['detail']['id'] or
                record['previous']['candidate'] != record['detail']['candidate']):
            refuse()
    elif (record.get('phase') != ('restored' if historical else 'activated') or
            any(k in record for k in ('previous', 'previous_manifest', 'found')) or
            any(type(record.get(k)) is not str or
                not re.fullmatch(r'[0-9a-f]{64}', record[k])
                for k in ('first_running_sha256', 'first_pretraffic_sha256')) or
            hashlib.sha256(seed_raw).hexdigest() != record['first_pretraffic_sha256']):
        refuse()
    detail = record['detail']
    generation = detail['id']
    candidate = detail['candidate']
    if (not re.fullmatch(r'[0-9a-f]{32}', generation) or
            not re.fullmatch(r'[0-9a-f]{64}', candidate) or
            (detail['base'] == candidate) != (linked_start and not changed) or
            type(sources) is not tuple or not 1 <= len(sources) <= 255):
        refuse()
    import json
    seed = json.loads(seed_raw)
    if (type(provenance) is not dict or set(provenance) != set(PROVENANCE_FIELDS) or
            any(type(v) is not str or not re.fullmatch(r'[0-9a-f]{64}', v)
                for v in provenance.values())):
        refuse()
    if (type(seed) is not dict or set(seed) != (set(PROVENANCE_FIELDS) |
            {'schema', 'kind', 'generation', 'owner_candidate_sha256',
             'files', 'learning', 'ack_authorized'}) or
            (json.dumps(seed, sort_keys=True, separators=(',', ':')) + '\n').encode() != seed_raw or
            any(seed[k] != v for k, v in provenance.items()) or
            type(seed.get('schema')) is not int or
            seed['schema'] != 3 or seed.get('kind') != 'original-fd9-learning-pretraffic-zero' or
            seed.get('generation') != generation or
            seed.get('owner_candidate_sha256') != candidate or
            seed.get('ack_authorized') is not False):
        refuse()
    names = tuple(Path(path).name for _, _, path in sources)
    if (any(type(number) is not int or not 1 <= number <= 255 or
            path != str(producer.root / f'learning-{generation}-{number}.txt')
            for number, _, path in sources) or
            names != producer.learning_names or
            len(set(names)) != len(names) or
            len(producer.identities) != 2 + len(names) or
            len(set(row[:2] for row in producer.identities)) != len(producer.identities) or
            any(type(row) is not tuple or len(row) != 3 or
                any(type(value) is not int for value in row) or
                row[0] < 0 or row[1] <= 0 or row[2] != 1
                for row in producer.identities)):
        refuse()
    expected_files = [dict(name=name, device=dev, inode=ino, nlink=links)
                      for name, (dev, ino, links) in
                      zip(('inbox.txt', 'debug.log', *names), producer.identities)]
    expected_learning = [dict(native_number=number, hostlist=hostlist, path=path,
                              device=dev, inode=ino, offset=0,
                              prefix_sha256=hashlib.sha256(b'').hexdigest())
                         for (number, hostlist, path), (dev, ino, _) in
                         zip(sources, producer.identities[2:])]
    # Strict JSON equality also rules out booleans substituting for integers.
    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':'))
    if (canonical(seed.get('files')) != canonical(expected_files) or
            canonical(seed.get('learning')) != canonical(expected_learning)):
        refuse()
    return seed_raw


def _zero_cut_provenance(workspace, sources, producer):
    """Recompute original pretraffic provenance from exact sealed input and inodes."""
    from auto_detect_epoch_receipts import _canonical
    from auto_detect_origin_map import ORIGIN_FILE
    from auto_detect_owner import _secure_bytes, MAX_ARGS, MAX_MAP
    from shared_apply_seal import verify_seal

    release = workspace / "release"
    def digest(raw):
        return hashlib.sha256(raw).hexdigest()
    return {
        "release_seal_sha256": digest(_canonical(verify_seal(workspace, owner=0))),
        "original_args_sha256": digest(_secure_bytes(release / "dvtws.original.args", MAX_ARGS, 0)),
        "final_args_sha256": digest(_secure_bytes(release / "dvtws.args", MAX_ARGS, 0)),
        "native_map_sha256": digest(_secure_bytes(release / "auto-detect-generation.json", MAX_MAP, 0)),
        "source_map_sha256": digest(_secure_bytes(release / ORIGIN_FILE, MAX_MAP, 0)),
        "witness_sha256": digest(_witness_line_learning(producer, sources).encode()),
    }


def _reattest(witness: OriginalProducer, owner_alive: Callable[[], bool]) -> tuple[str, ...]:
    """Repair only original *open inodes* after real engine credential drop.

    Both paths are verified before the first fchown, so an unsafe debug file
    cannot cause a partial 'successful' repair of the raw inbox. FDs use
    O_NOFOLLOW and are never created/replaced. Abort before IPFW on any drift.
    """
    if not isinstance(witness, OriginalProducer) or not callable(owner_alive):
        raise PostDropRefused("missing_original_fd9_witness")
    root = witness.root
    try:
        names = _learning_names(witness.learning_names)
    except StorageRefused as exc:
        raise PostDropRefused("untrusted_original_learning_witness") from exc
    if len(witness.identities) != 2 + len(names):
        raise PostDropRefused("incomplete_original_producer_witness")
    _check_layout(root, witness.root_uid, witness.root_gid,
                  witness.engine_gid, names)
    paths = tuple(root / name for name in ("inbox.txt", "debug.log", *names))
    for path, prior in zip(paths, witness.identities):
        _identity(path, uid=(witness.root_uid, witness.engine_uid),
                  gid=witness.engine_gid, expected=prior)
    if owner_alive() is not True:
        raise PostDropRefused("original_engine_owner_changed")
    changed = []
    for path, prior in zip(paths, witness.identities):
        if owner_alive() is not True:
            raise PostDropRefused("original_engine_owner_changed")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as exc:
            raise PostDropRefused("original_producer_fd_unavailable") from exc
        try:
            before = os.fstat(fd)
            if ((before.st_dev, before.st_ino, before.st_nlink) != prior or
                    not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or
                    stat.S_IMODE(before.st_mode) != FILE_MODE or
                    before.st_gid != witness.engine_gid or
                    before.st_uid not in (witness.root_uid, witness.engine_uid)):
                raise PostDropRefused("original_producer_open_inode_drift")
            # Upstream dvtws2 --user=nobody may chown its hostlist on startup.
            # Repair the very same open inode, never pathname-following chown.
            if before.st_uid == witness.engine_uid:
                os.fchown(fd, witness.root_uid, witness.engine_gid)
                changed.append(path.name)
            after = os.fstat(fd)
            if ((after.st_dev, after.st_ino, after.st_nlink) != prior or
                    after.st_uid != witness.root_uid or
                    after.st_gid != witness.engine_gid or
                    stat.S_IMODE(after.st_mode) != FILE_MODE):
                raise PostDropRefused("original_producer_reownership_failed")
        except OSError as exc:
            raise PostDropRefused("original_producer_reownership_failed") from exc
        finally:
            os.close(fd)
        _identity(path, uid=(witness.root_uid,), gid=witness.engine_gid,
                  expected=prior)
    _check_layout(root, witness.root_uid, witness.root_gid,
                  witness.engine_gid, names)
    for path, prior in zip(paths, witness.identities):
        _identity(path, uid=(witness.root_uid,), gid=witness.engine_gid,
                  expected=prior)
    if owner_alive() is not True:
        raise PostDropRefused("original_engine_owner_changed")
    return tuple(changed)


def native_capture_before_launch() -> OriginalProducer:
    """Original FD9-only pretraffic proof: empty exact physical inodes."""
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise PostDropRefused("native_root_fd9_only")
    try:
        nobody = pwd.getpwnam(ENGINE_USER)
        if nobody.pw_uid <= 0 or nobody.pw_gid <= 0:
            raise PostDropRefused("unqualified_original_engine_user")
        _parent(ROOT, 0)
        return _capture(ROOT, root_uid=0, root_gid=0, engine_uid=nobody.pw_uid,
                        engine_gid=nobody.pw_gid)
    except (OSError, KeyError, ValueError) as exc:
        raise PostDropRefused("original_producer_native_identity_unavailable") from exc


def native_restore_before_ipfw(witness: OriginalProducer, owner: OwnerToken,
                               *, runner=subprocess.run) -> tuple[str, ...]:
    """Original FD9-only post-drop call. Requires exact original PID/birth/exe.

    Passing an arbitrary alive=True flag cannot invoke the native entry.
    Never call outside the original single-process shared Apply under FD9.
    """
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not isinstance(owner, OwnerToken) or not isinstance(witness, OriginalProducer) or
            witness.root != ROOT or witness.root_uid != 0 or witness.root_gid != 0 or
            not owner.executable.startswith("/") or owner.pid <= 1):
        raise PostDropRefused("native_original_fd9_owner_required")
    try:
        return _reattest(witness, lambda: _owner_snapshot(owner, runner))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise PostDropRefused("native_original_process_unavailable") from exc


def native_authorize_original_release(release: Path) -> None:
    """Read-only authorization of the exact original sealed schema-2 candidate.

    Called by both pre-journal release preflight and installed runtime launch
    under the ORIGINAL FD9. A syntactically valid --hostlist-auto alone is not
    an authorization: the same root-owned sealed workspace, native source
    profiles, candidate digest and final argv must all agree. No producer
    file, Config, journal or process is changed here.
    """
    import json
    from auto_detect_owner import MAP_NAME, MAX_ARGS, MAX_MAP, _secure_bytes, _valid_map
    from auto_detect_origin_map import verify_original_promotion
    from shared_apply_seal import WORK, verify_seal
    from voice_live_inspect import COMMON_ACTIVE

    owner_uid = os.geteuid()  # Production CLI permits only FreeBSD uid 0 + FD9.
    if not isinstance(release, Path) or not release.is_absolute():
        raise PostDropRefused("invalid_original_observer_release")
    if (release != COMMON_ACTIVE and
            (release.name != "release" or release.parent.parent != WORK or
             re.fullmatch(r"[a-f0-9]{32}", release.parent.name) is None)):
        raise PostDropRefused("observer_release_outside_original_owner")
    directory = release.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or
            directory.st_uid != owner_uid or directory.st_mode & 0o022):
        raise PostDropRefused("untrusted_original_observer_release_directory")
    raw = _secure_bytes(release / MAP_NAME, MAX_MAP, owner_uid)
    argv = _secure_bytes(release / "dvtws.args", MAX_ARGS, owner_uid)
    try:
        mapping = json.loads(raw)
    except (ValueError, TypeError, UnicodeError) as exc:
        raise PostDropRefused("corrupt_original_observer_generation") from exc
    if (not isinstance(mapping, dict) or
            not isinstance(mapping.get("generation"), str) or
            not re.fullmatch(r"[a-f0-9]{32}", mapping["generation"]) or
            not isinstance(mapping.get("owner_candidate_sha256"), str) or
            not re.fullmatch(r"[a-f0-9]{64}", mapping["owner_candidate_sha256"])):
        raise PostDropRefused("unqualified_original_observer_generation")
    operation = mapping["generation"]
    digest = mapping["owner_candidate_sha256"]
    work = WORK / operation
    if release not in (work / "release", COMMON_ACTIVE):
        raise PostDropRefused("observer_release_outside_original_owner")
    # Verify the immutable candidate bundle before comparing this release;
    # live ACTIVE_DIR is an exact copy only after the existing atomic install.
    verify_seal(work, owner=owner_uid)
    expected = verify_original_promotion(work, digest)
    _valid_map(raw, {"id": operation, "candidate": digest}, argv)
    if (expected["generation"] != operation or
            expected["final_args_sha256"] != mapping["final_args_sha256"] or
            _secure_bytes(work / "release" / MAP_NAME, MAX_MAP, owner_uid) != raw or
            _secure_bytes(work / "release" / "dvtws.args", MAX_ARGS, owner_uid) != argv):
        raise PostDropRefused("original_observer_differs_from_sealed_candidate")
    # The valid map and original source are prerequisites to the ORIGINAL
    # pretraffic/epoch proof, not a bypass around that later proof.


def native_prepare_original_producer() -> None:
    """Create/verify original native producer before launch, under FD9 only.

    A retained raw/debug/pending from any prior generation is never reset
    or reassigned. The original capture/seal-epoch gate separately demands
    genuine empty, distinct inodes before any new observer starts.
    """
    from auto_detect_storage import prepare_native
    prepare_native()


# Route the sole original FD9 through the existing immutable
# pretraffic -> committed process epoch. Release authorization is read-only
# and never by itself permits launch, receipt ACK or native file deletion.
def _original_epoch_queue(learning_names: tuple[str, ...] = ()):
    from auto_detect_epoch_receipts import EpochReceipts
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise PostDropRefused("native_root_fd9_epoch_only")
    _parent(ROOT, 0)
    native_user = pwd.getpwnam(ENGINE_USER)
    if native_user.pw_uid <= 0 or native_user.pw_gid <= 0:
        raise PostDropRefused("unqualified_original_epoch_engine")
    _check_layout(ROOT, 0, 0, native_user.pw_gid, learning_names)
    return (DurableInbox(ROOT, owner_uid=0, writer_gid=native_user.pw_gid),
            EpochReceipts(writer_gid=native_user.pw_gid))


def native_seal_original_epoch(generation: str, candidate: str) -> None:
    from auto_detect_epoch_receipts import HEX32, HEX64
    from shared_apply_seal import WORK
    if (not isinstance(generation, str) or not HEX32.fullmatch(generation)
            or not isinstance(candidate, str) or not HEX64.fullmatch(candidate)):
        raise PostDropRefused("invalid_original_epoch_candidate")
    queue, receipts = _original_epoch_queue()
    with queue.exclusive():
        receipts.seal_pretraffic(
            queue, workspace=WORK / generation, candidate_sha256=candidate)


def native_finish_original_epoch(generation: str, *, reviewed: bool = False) -> None:
    from auto_detect_epoch_receipts import HEX32
    from auto_detect_owner import (attest_epoch_finalizing_generation,
                                   attest_reviewed_native_generation)
    if not isinstance(generation, str) or not HEX32.fullmatch(generation):
        raise PostDropRefused("invalid_original_epoch_generation")
    # The reviewed rescue uses the SAME original queue/pretraffic receipt,
    # never a new epoch or a different owning generation. It is deliberately
    # separate from the ordinary first Apply and from the public minute gate.
    attester = (attest_reviewed_native_generation if reviewed
                else attest_epoch_finalizing_generation)
    proof = attester(generation)
    if proof.generation != generation or proof.operation_id != generation:
        raise PostDropRefused("precommit_original_owner_differs")
    queue, receipts = _original_epoch_queue()
    with queue.exclusive():
        receipts.finish_running(
            proof, queue, attest=lambda: attester(generation))




# TZ6v4: the SAME original FD9 owner now has a schema3-native command
# surface. Nothing invokes these verbs from common Apply/launcher yet.
# The writer and minute/ACK paths remain deliberately schema2-only until
# multi-inbox P2 proves managed-before-native transfer and retirement.
def _learning_release_sources(
    release: Path, *, work_parent: Path | None = None,
) -> tuple[Path, str, tuple[tuple[int, str, str], ...]]:
    """Attest the exact sealed original candidate and optional active copy.

    Root-only FreeBSD/FD9 is enforced by original_fd9_command, *not* by a
    supplied release pathname. A fresh generation must be root-sealed,
    match the original source/argv and have a reproducible approved N-map.
    """
    from auto_detect_owner import (
        _secure_bytes, _valid_learning_active, MAP_NAME, MAX_ARGS, MAX_MAP,
    )
    from auto_detect_origin_map import ORIGIN_FILE, verify_learning_promotion
    from shared_apply_seal import WORK, verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    import json

    uid = os.geteuid()
    if (not isinstance(release, Path) or not release.is_absolute() or
            release.is_symlink() or not release.is_dir() or
            release.stat().st_uid != uid or release.stat().st_mode & 0o022):
        raise PostDropRefused("learning_untrusted_release_directory")
    raw_map = _secure_bytes(release / MAP_NAME, MAX_MAP, uid)
    try:
        mapping = json.loads(raw_map)
        generation = mapping["generation"]
        candidate = mapping["owner_candidate_sha256"]
    except (ValueError, TypeError, KeyError, UnicodeError) as exc:
        raise PostDropRefused("learning_untrusted_generation_map") from exc
    if (not isinstance(generation, str) or
            not re.fullmatch(r"[0-9a-f]{32}", generation) or
            not isinstance(candidate, str) or
            not re.fullmatch(r"[0-9a-f]{64}", candidate)):
        raise PostDropRefused("learning_unqualified_operation")
    workspace = (WORK if work_parent is None else work_parent) / generation
    sealed = workspace / "release"
    if release not in ((sealed, COMMON_ACTIVE) if work_parent is None else (sealed,)):
        raise PostDropRefused("learning_release_outside_original_owner")
    verify_seal(workspace, owner=uid)
    expected = verify_learning_promotion(workspace, candidate)
    if json.loads(raw_map) != expected:
        raise PostDropRefused("learning_active_map_not_same_sealed_candidate")
    for name, limit in (
        (MAP_NAME, MAX_MAP),
        ("dvtws.args", MAX_ARGS),
        ("dvtws.original.args", MAX_ARGS),
        (ORIGIN_FILE, MAX_MAP),
        ("dvtws.args.global-policy.json", 16384),
    ):
        if name == "dvtws.args.global-policy.json":
            has_active = (release / name).exists() or (release / name).is_symlink()
            has_sealed = (sealed / name).exists() or (sealed / name).is_symlink()
            if has_active != has_sealed:
                raise PostDropRefused("learning_active_exclusion_policy_drift")
            if not has_active:
                continue
        if _secure_bytes(release / name, limit, uid) != _secure_bytes(
                sealed / name, limit, uid):
            raise PostDropRefused("learning_active_release_not_same_sealed_candidate")
    source = json.loads(_secure_bytes(release / ORIGIN_FILE, MAX_MAP, uid))
    approved = _valid_learning_active(
        raw_map, {"id": generation, "candidate": candidate}, source,
        _secure_bytes(release / "dvtws.original.args", MAX_ARGS, uid),
        _secure_bytes(release / "dvtws.args", MAX_ARGS, uid))
    native_generation, _ = _qualified_learning_sources(approved, ROOT)
    if native_generation != generation:
        raise PostDropRefused("learning_source_foreign_generation")
    return workspace, candidate, approved


def native_prepare_learning_producer(release: Path, *, queue_fd: int | None = None) -> None:
    """Prepare linked Auto inboxes only after original stopped retirement.

    First bound activation prepared inboxes before Config FD4. A linked
    stopped successor must borrow FD3, attest completed previous retirement,
    then create fresh N-inboxes under the original P2a owner.
    """
    from auto_detect_storage import prepare_native_learning
    from shared_apply_operation import SharedApplyOperation
    from voice_live_inspect import COMMON_ACTIVE

    workspace, candidate, sources = _learning_release_sources(release)
    _, names = _qualified_learning_sources(sources, ROOT)
    record = SharedApplyOperation(owner=0).read()
    if queue_fd is None:
        if (type(record) is dict and record.get("manifest", {}).get("schema") == 2
                and "previous" in record):
            raise PostDropRefused("bound_learning_prepare_requires_inherited_queue")
        prepare_native_learning(names)
        return
    if (release != COMMON_ACTIVE or type(queue_fd) is not int or queue_fd != 3 or
            type(record) is not dict or record.get("manifest", {}).get("schema") != 2):
        raise PostDropRefused("bound_learning_prepare_scope_required")
    if "previous" not in record:
        raise PostDropRefused("bound_learning_prepare_scope_required")
    # Before any new inode, authenticate the completed predecessor twice
    # against the exact base-only root and its original terminal archive.
    before = _learning_pretraffic_owner(
        workspace, candidate, queue_fd, learning_names=names, preparing=True)
    if _learning_pretraffic_owner(
            workspace, candidate, queue_fd, learning_names=names, preparing=True) != before:
        raise PostDropRefused("bound_learning_prepare_preimage_changed")
    prepare_native_learning(names)
    if (_learning_release_sources(release) != (workspace, candidate, sources) or
            _learning_pretraffic_owner(
                workspace, candidate, queue_fd, learning_names=names) != before):
        raise PostDropRefused("bound_learning_prepare_postimage_changed")


@dataclass(frozen=True)
class RunningLearningD16Observation:
    producer: OriginalProducer
    layout: tuple
    history: tuple
    file_pins: tuple
    seed_raw: bytes | None = None
    seed_identity: tuple | None = None


def _d16_directory_pin(path: Path) -> tuple:
    st = path.lstat()
    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
            st.st_nlink, st.st_mtime_ns, st.st_ctime_ns)


def _d16_file_pin(st) -> tuple:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
            st.st_mode, st.st_nlink, st.st_uid, st.st_gid)


def _d16_file_pins_digest(pins: tuple) -> str:
    import json
    return hashlib.sha256(json.dumps(pins, separators=(",", ":"),
        ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()


def _d16_drop_digest(pins: tuple) -> str:
    # fchown on the original open files changes ctime. Only the joined
    # post-drop observation may bridge that interval. Keep mtime, length,
    # links, identity, final ownership and permissions, then pin ctime again.
    return _d16_file_pins_digest(tuple(row[:4] + row[5:] for row in pins))


def observe_running_learning_d16_producer_locked(record: dict, *, queue_fd: int,
                                                   stage: str) -> RunningLearningD16Observation:
    """Private D16 producer/epoch half of the joined D15 physical observer.

    Never creates a file, acquires a second lock, authorizes traffic or
    projects a marked record to an ordinary schema1/schema2 owner.
    """
    import json
    from auto_detect_epoch_receipts import _directory, _read
    from auto_detect_learning_gc import (observe_completed_learning_history,
        verify_preserved_learning_history)
    from auto_detect_learning_retirement import _image
    from neutral_schema3_previous_physical import _learning_producer_layout
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, EPOCH_ROOT
    from shared_apply_operation import SharedApplyOperation, _validate_record
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(queue_fd) is not int or queue_fd != 3 or type(record) is not dict or
            record.get("phase") != "activating" or
            record.get("running_predecessor", {}).get("schema") != 2):
        raise PostDropRefused("running_learning_d16_producer_scope")
    require_lifecycle_lock()
    _validate_record(record)
    marker = record["running_predecessor"]
    d16 = marker.get("d16", {})
    allowed = {"pretraffic": ("claimed",),
               "seeded": ("claimed", "seeded", "launching", "stopping", "drained", "cleaning"),
               "live": ("launching", "launched", "stopping"), "cleaned": ("cleaning", "cleaned")}
    if stage not in allowed or d16.get("state") not in allowed[stage]:
        raise PostDropRefused("running_learning_d16_stage_scope")
    store = SharedApplyOperation(owner=0)
    if store.read() != record:
        raise PostDropRefused("running_learning_d16_owner_changed")
    op, prior = record["detail"]["id"], record["previous"]["id"]
    work, candidate, sources = _learning_release_sources(WORK / op / "release")
    if work != WORK / op or candidate != record["detail"]["candidate"]:
        raise PostDropRefused("running_learning_d16_source_changed")
    _, names = _qualified_learning_sources(sources, ROOT)
    if stage == "cleaned":
        names = ()
    queue, receipts = _original_epoch_queue(names)
    if queue.root != PRODUCER_ROOT or receipts.root != EPOCH_ROOT or queue.uid != 0:
        raise PostDropRefused("running_learning_d16_original_queue_scope")
    engine = pwd.getpwnam(ENGINE_USER)
    expected_base = marker.get("bootstrap", {}).get("producer", marker["producer"])
    expected_layout = expected_base["layout"]
    expected_history = marker["history"]
    history = (expected_history[0], None if expected_history[1] is None else
               tuple(expected_history[1]), *expected_history[2:])
    def serialize(value):
        return json.loads(json.dumps(value))
    def observe():
        layout = _learning_producer_layout(ROOT, queue_fd)
        if (layout[0] != "idle" or list(layout[1][:6]) != expected_layout[1][:6] or
                serialize(layout[2:]) != expected_layout[2:]):
            raise PostDropRefused("running_learning_d16_idle_namespace_changed")
        paths = tuple(ROOT / name for name in ("inbox.txt", "debug.log", *names))
        file_pins = tuple(_d16_file_pin(path.lstat()) for path in paths)
        producer = _capture(ROOT, root_uid=0, root_gid=0, engine_uid=engine.pw_uid,
                            engine_gid=engine.pw_gid, learning_names=names, queue_fd=queue_fd)
        if (tuple((p[0], p[1], p[6]) for p in file_pins) != producer.identities or any(p[2] for p in file_pins)):
            raise PostDropRefused("running_learning_d16_file_pin_changed")
        if stage == "live" and d16["state"] == "launching":
            if _d16_drop_digest(file_pins) != d16["drop_sha256"]:
                raise PostDropRefused("running_learning_d16_postdrop_file_changed")
        elif d16["state"] != "claimed" and (
                _d16_file_pins_digest(file_pins[:2]) != d16["base_sha256"] or
                (stage != "cleaned" and _d16_file_pins_digest(file_pins) != d16["producer_sha256"])):
            raise PostDropRefused("running_learning_d16_durable_file_pin_changed")
        with queue.inherited_exclusive(queue_fd):
            base = tuple(tuple(_image(ROOT / name, receipts, queue)[0])
                         for name in ("inbox.txt", "debug.log"))
            if serialize(base) != expected_base["rows"]:
                raise PostDropRefused("running_learning_d16_base_changed")
            seed_raw, seed_identity = None, None
            if stage in ("seeded", "live"):
                folder = EPOCH_ROOT / op
                _directory(folder, 0)
                seed = folder / "pretraffic.json"
                seed_identity = (_d16_directory_pin(folder), _d16_file_pin(seed.lstat()))
                seed_raw = _read(seed, 0)
                match_zero_cut(record, sources, producer, seed_raw,
                    _zero_cut_provenance(work, sources, producer), running_learning=True)
                if d16["state"] != "claimed" and (hashlib.sha256(seed_raw).hexdigest() !=
                        d16["seed_sha256"] or serialize(seed_identity) != d16["seed_identity"]):
                    raise PostDropRefused("running_learning_d16_seed_pin_changed")
                observed_history = verify_preserved_learning_history(receipts, queue,
                    candidate=op, prior=prior, expected=history, seed_raw=seed_raw)
                if (_d16_directory_pin(folder), _d16_file_pin(seed.lstat())) != seed_identity:
                    raise PostDropRefused("running_learning_d16_seed_changed")
                if d16["state"] != "claimed" and (
                        _d16_file_pins_digest(layout) != d16["seed_layout_sha256"] or
                        _d16_file_pins_digest(observed_history) != d16["seed_history_sha256"]):
                    raise PostDropRefused("running_learning_d16_seed_namespace_changed")
            elif stage == "pretraffic":
                observed_history = verify_preserved_learning_history(receipts, queue,
                    candidate=op, prior=prior, expected=history)
            else:
                observed_history = observe_completed_learning_history(receipts, queue,
                    exclude=(op, prior))
                if (observed_history[0] != history[0] or observed_history[2:] != history[2:] or
                        (observed_history[1] is not None if history[1] is None else
                         observed_history[1] is None or observed_history[1][:6] != history[1][:6])):
                    raise PostDropRefused("running_learning_d16_cleaned_history_changed")
                if d16["state"] == "cleaned" and (serialize(layout) != d16["producer_layout"] or
                        serialize(observed_history) != d16["history"]):
                    raise PostDropRefused("running_learning_d16_cleaned_pin_changed")
        if (_learning_producer_layout(ROOT, queue_fd) != layout or store.read() != record or
                tuple(_d16_file_pin(path.lstat()) for path in paths) != file_pins or
                _learning_release_sources(WORK / op / "release") != (work, candidate, sources)):
            raise PostDropRefused("running_learning_d16_observation_changed")
        return RunningLearningD16Observation(producer, layout, observed_history, file_pins, seed_raw, seed_identity)
    first = observe()
    if observe() != first:
        raise PostDropRefused("running_learning_d16_observation_changed")
    return first


def _auto_remove_recovery_pretraffic_history(record: dict, workspace: Path, queue_fd: int,
                                             learning_names: tuple[str, ...], *, preparing: bool) -> str:
    """Read-only post-install continuation of the original locked preimage.

    FD4 is intentionally closed by the original shell actuator; no Config
    access or new lock order here. Retain the historical checkpoint in the
    actual WAL. The original P2a queue and target-lock order are unchanged.
    This is not a physical launch entry point.
    """
    from shared_apply_operation import (
        SharedApplyOperation, AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES, AUTO_REMOVE_RECOVERY_ACTIVATING,
        _validate_record, _auto_remove_recovery_preimage, _attest_auto_remove_returned_history)
    from shared_apply_seal import WORK, _attest_retired_remove_restore_layout
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _retired_ready_digest, _verify_idle_producer,
        _verify_prior_idle_inode_identity, _verify_retired_history)
    from auto_detect_learning_gc import qualified_completed_learning, _proof
    from auto_detect_cursor_chain import CursorChain
    from auto_detect_destination_commit import DestinationCommit, _target, _file_identity
    from auto_detect_gui_hostlist import AUTO_HOSTLIST, AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS
    from shared_apply_seal import _retired_remove_restore_paths, _project_learning_tree
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    _validate_record(record)
    if (record["phase"] not in AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES or
            (preparing and record["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATING) or
            type(queue_fd) is not int or queue_fd != 3 or type(preparing) is not bool or
            workspace != WORK / record["detail"]["id"] or not learning_names):
        raise PostDropRefused("remove_recovery_pretraffic_scope")
    preimage = _auto_remove_recovery_preimage(record)
    history = record["auto_remove_recovery"]["restored_record"]
    marker = history["auto_remove_restore"]
    prior, trial = history["previous"], history["detail"]
    old, retired = WORK / prior["id"], WORK / trial["id"]
    store = SharedApplyOperation(owner=0)
    queue, receipts = _original_epoch_queue(() if preparing else learning_names)
    targets = {"auto":AUTO_HOSTLIST}
    targets.update({name:OWNED_ROOT / (name + ".txt") for name in KNOWN_HOSTLISTS})
    writer = DestinationCommit(receipts, queue, targets, AUTO_LOCK)
    _, _, _, _, _, archive = _retired_remove_restore_paths(history, COMMON_ACTIVE)

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise PostDropRefused("remove_recovery_pretraffic_wal_changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        resource = _attest_auto_remove_returned_history(record, history)
        if _attest_retired_remove_restore_layout(history, old, retired, COMMON_ACTIVE,
                owner=0, recovery_record=record) != "installed":
            raise PostDropRefused("remove_recovery_pretraffic_backup_changed")
        if preparing:
            if _verify_idle_producer(queue, receipts) != preimage.idle_producer:
                raise PostDropRefused("remove_recovery_pretraffic_idle_changed")
        else:
            _verify_prior_idle_inode_identity(queue, preimage.idle_producer)
        _verify_retired_history(history, queue, receipts, marker["previous_ready_sha256"])
        qualified_completed_learning(receipts, queue, trial["id"],
            expected_candidate=trial["candidate"], expected_ready_sha256=marker["trial_ready_sha256"])
        proof = _proof(receipts, trial["id"])
        tip = CursorChain(receipts, queue).learning_tip(
            proof, retired, reclaim_unsealed=False, _projection_targets=writer.targets)
        if (proof.generation != trial["id"] or proof.operation_id != trial["id"] or
                proof.owner_candidate_sha256 != trial["candidate"] or
                tip["cycle"] != 0 or tip["root"].parent.name != trial["id"] or
                tip["sequence"] > 512 or tip["slot"] is not None or tip["intent"] is not None or
                tip.get("debug_cut_pending") is not None or
                len(tip["acked_plans"]) != tip["sequence"] or queue.segments()):
            raise PostDropRefused("remove_recovery_pretraffic_ack_changed")
        tree, _, _ = _project_learning_tree(retired, archive, tip["acked_plans"],
            owner=0, _retired_logical_active=COMMON_ACTIVE)
        if tree != marker["trial_tree_sha256"]:
            raise PostDropRefused("remove_recovery_pretraffic_trial_changed")
        expected = {}
        for plan in tip["acked_plans"]:
            for name, row in plan["writes"].items():
                if name not in writer.targets:
                    raise PostDropRefused("remove_recovery_pretraffic_foreign_found")
                expected[name] = row["after"]
        pins = []
        for name, path in writer.targets.items():
            data, st = _target(path, 0)
            digest = hashlib.sha256(data).hexdigest()
            if name in expected and digest != expected[name]:
                raise PostDropRefused("remove_recovery_pretraffic_found_changed")
            pins.append((name, _file_identity(st), digest))
        if (_retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != marker["previous_ready_sha256"] or
                _retired_ready_digest(EPOCH_ROOT, trial["id"], 0) != marker["trial_ready_sha256"] or
                store.read() != record):
            raise PostDropRefused("remove_recovery_pretraffic_history_changed")
        return resource, proof, tip["sequence"], tip["previous_ack_sha256"], tuple(pins)

    with queue.inherited_exclusive(queue_fd), writer.exclusive_targets():
        first = observe()
        if observe() != first:
            raise PostDropRefused("remove_recovery_pretraffic_evidence_raced")
    return preimage.retired_ready_sha256


def _auto_remove_cold_pretraffic_history(record: dict, workspace: Path, queue_fd: int,
                                         learning_names: tuple[str, ...], *, preparing: bool) -> str:
    """Claimed cold successor after tree installation; never open Config."""
    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_COLD_ACTIVATING,
        AUTO_REMOVE_COLD_POSTINSTALL_PHASES, _auto_remove_cold_preimage,
        _native_read_auto_remove_recovery_handoff_fd9)
    from neutral_root_stage import verify_original_operation_pins
    from auto_detect_origin_map import verify_learning_retired_successor
    from neutral_schema3_quiescent_preimage import (
        _present, _verify_retired_history, _verify_idle_producer, _verify_prior_idle_inode_identity)
    from shared_apply_seal import WORK, _release_hash, verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    proof = _auto_remove_cold_preimage(record)
    if (record["phase"] not in AUTO_REMOVE_COLD_POSTINSTALL_PHASES or
            (preparing and record["phase"] != AUTO_REMOVE_COLD_ACTIVATING) or
            type(preparing) is not bool or type(queue_fd) is not int or queue_fd != 3 or
            record["auto_remove_cold_activation"].get("launch_claimed") is not True or
            workspace != WORK/proof.generation or not learning_names):
        raise PostDropRefused("remove_cold_pretraffic_scope")
    store = SharedApplyOperation(owner=0)
    prior = WORK/proof.previous_generation
    backup = COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{COMMON_ACTIVE.name}-{proof.generation}"
    stage = COMMON_ACTIVE.parent/f".{COMMON_ACTIVE.name}.stage.{proof.generation}"
    parked = COMMON_ACTIVE.parent/f".{COMMON_ACTIVE.name}.old.{proof.generation}"
    queue, receipts = _original_epoch_queue(() if preparing else learning_names)
    def observe():
        require_lifecycle_lock()
        lineage = _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=proof.config_base_sha256,cold_prepared=True)
        if lineage[0] != record or store.read() != record:
            raise PostDropRefused("remove_cold_pretraffic_wal_changed")
        verify_original_operation_pins(record=record,parent=WORK,owner_uid=0)
        verify_original_operation_pins(record=lineage[1],parent=WORK,owner_uid=0)
        managed = verify_learning_retired_successor(prior,workspace,
            proof.config_base_sha256,proof.config_candidate_sha256,proof.previous_release_sha256)
        if (managed != tuple(tuple(row) for row in record["auto_remove_cold_successor"]["managed"]) or
                _release_hash(backup,0) != proof.previous_release_sha256 or
                _release_hash(COMMON_ACTIVE,0) != verify_seal(workspace,owner=0)["sha256"]["release"] or
                _present(stage) or _present(parked)):
            raise PostDropRefused("remove_cold_pretraffic_tree_changed")
        _verify_retired_history(record,queue,receipts,proof.retired_ready_sha256)
        if preparing:
            if _verify_idle_producer(queue,receipts) != proof.idle_producer:
                raise PostDropRefused("remove_cold_pretraffic_idle_changed")
        else:
            _verify_prior_idle_inode_identity(queue,proof.idle_producer)
        if queue.segments() or _native_read_auto_remove_recovery_handoff_fd9(
                config_digest=proof.config_base_sha256,cold_prepared=True) != lineage or store.read() != record:
            raise PostDropRefused("remove_cold_pretraffic_history_changed")
        return lineage,managed
    with queue.inherited_exclusive(queue_fd):
        first = observe()
        if observe() != first:
            raise PostDropRefused("remove_cold_pretraffic_evidence_raced")
    return proof.retired_ready_sha256


def _learning_pretraffic_owner(workspace: Path, candidate: str, queue_fd: int | None,
                              *, learning_names: tuple[str, ...] = (),
                              preparing: bool = False) -> tuple[dict, str | None] | None:
    """Verify original bound pretraffic under the inherited P2a lock."""
    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_RECOVERY_ACTIVATING,
        AUTO_REMOVE_COLD_ACTIVATING)
    from shared_apply_seal import WORK
    from neutral_root_stage import verify_original_operation_pins
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    bound = type(record) is dict and record.get("manifest", {}).get("schema") == 2
    if queue_fd is None:
        if bound:
            raise PostDropRefused("bound_learning_requires_inherited_queue")
        return None
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(queue_fd) is not int or queue_fd < 3 or queue_fd in (4, 9) or
            not bound or record["phase"] not in ("activating", AUTO_REMOVE_RECOVERY_ACTIVATING,AUTO_REMOVE_COLD_ACTIVATING) or "found" in record or
            workspace != WORK / record["detail"]["id"] or
            candidate != record["detail"]["candidate"] or
            (preparing and ("previous" not in record or not learning_names))):
        raise PostDropRefused("bound_learning_queue_scope_required")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if record["phase"] == AUTO_REMOVE_COLD_ACTIVATING:
        retired = _auto_remove_cold_pretraffic_history(record,workspace,queue_fd,learning_names,preparing=preparing)
        if store.read() != record:
            raise PostDropRefused("bound_learning_queue_owner_changed")
        return record,retired
    if record["phase"] == AUTO_REMOVE_RECOVERY_ACTIVATING:
        if queue_fd != 3 or not learning_names:
            raise PostDropRefused("remove_recovery_pretraffic_scope")
        try:
            retired = _auto_remove_recovery_pretraffic_history(
                record, workspace, queue_fd, learning_names, preparing=preparing)
        except (OSError, ValueError, RuntimeError) as exc:
            raise PostDropRefused("remove_recovery_pretraffic_history_unverified") from exc
        if store.read() != record:
            raise PostDropRefused("bound_learning_queue_owner_changed")
        return record, retired
    retired = None
    if "previous" in record:
        from auto_detect_origin_map import (verify_learning_start_successor, verify_learning_changed_successor,
            verify_learning_recovery_successor)
        from shared_apply_operation import (_linked_learning_preimage, _running_auto_recovery_attempt,
            _running_auto_retired_projection)
        from neutral_schema3_quiescent_preimage import (
            EPOCH_ROOT, _retired_ready_digest, _verify_retired_history,
            _verify_idle_producer, _verify_prior_idle_inode_identity,
        )

        detail, prior = record["detail"], record["previous"]
        linked = "linked_learning" in record
        recovery = _running_auto_recovery_attempt(record)
        changed = linked and not recovery
        if recovery and not linked:
            raise PostDropRefused("recovery_linked_learning_scope_required")
        if (record.get("previous_manifest", {}).get("schema") != 2 or
                prior.get("id") == detail["id"] or
                detail["page"] != "strategies" or not learning_names or
                (not changed and (prior.get("candidate") != candidate or
                    detail["base"] != candidate or detail["changed_fields"] != []))):
            raise PostDropRefused("bound_learning_start_predecessor_required")
        try:
            preimage = _linked_learning_preimage(record) if linked else None
            if linked and queue_fd != 3:
                raise PostDropRefused("linked_learning_queue_scope")
            if _running_auto_retired_projection(record):
                verify_learning_recovery_successor(record, WORK)
            elif changed:
                if queue_fd != 3:
                    raise PostDropRefused("changed_linked_learning_queue_scope")
                verify_learning_changed_successor(WORK / prior["id"], workspace,
                                                  prior["candidate"], candidate)
            else:
                verify_learning_start_successor(WORK / prior["id"], workspace, candidate)
            queue, receipts = _original_epoch_queue(() if preparing else learning_names)
            with queue.inherited_exclusive(queue_fd):
                if preparing:
                    idle = _verify_idle_producer(queue, receipts)
                    if linked and idle != preimage.idle_producer:
                        raise PostDropRefused("changed_linked_learning_idle_changed")
                elif linked:
                    _verify_prior_idle_inode_identity(queue, preimage.idle_producer)
                retired = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
                if linked and retired != preimage.retired_ready_sha256:
                    raise PostDropRefused("changed_linked_learning_retired_pin_changed")
                _verify_retired_history(record, queue, receipts, retired)
                if _retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != retired:
                    raise PostDropRefused("bound_learning_start_retirement_changed")
        except (OSError, ValueError, RuntimeError) as exc:
            raise PostDropRefused("bound_learning_start_retirement_unverified") from exc
    if store.read() != record:
        raise PostDropRefused("bound_learning_queue_owner_changed")
    return record, retired


def native_capture_learning_before_launch(release: Path, *, queue_fd: int | None = None) -> str:
    """Exact original P2a zero-cut witness for every learning native file."""
    from voice_live_inspect import COMMON_ACTIVE
    workspace, candidate, sources = _learning_release_sources(release)
    if queue_fd is not None and release != COMMON_ACTIVE:
        raise PostDropRefused("bound_learning_active_release_required")
    _, names = _qualified_learning_sources(sources, ROOT)
    if queue_fd is not None:
        # Preserve first-bound pretraffic unchanged. Only a durable linked
        # successor may create fresh inboxes before the SAME native capture.
        from shared_apply_operation import SharedApplyOperation
        record = SharedApplyOperation(owner=0).read()
        if type(record) is dict and "previous" in record:
            native_prepare_learning_producer(release, queue_fd=queue_fd)
    owner = _learning_pretraffic_owner(workspace, candidate, queue_fd, learning_names=names)
    _parent(ROOT, 0)
    identity = pwd.getpwnam(ENGINE_USER)
    if identity.pw_uid <= 0 or identity.pw_gid <= 0:
        raise PostDropRefused("learning_engine_identity_missing")
    witness = _capture(
        ROOT, root_uid=0, root_gid=0,
        engine_uid=identity.pw_uid, engine_gid=identity.pw_gid,
        learning_names=names, queue_fd=queue_fd)
    if (_learning_release_sources(release) != (workspace, candidate, sources) or
            _learning_pretraffic_owner(workspace, candidate, queue_fd, learning_names=names) != owner):
        raise PostDropRefused("bound_learning_capture_owner_changed")
    return _witness_line_learning(witness, sources)


def native_seal_learning_epoch(
    generation: str, candidate: str, wire: str, *, queue_fd: int | None = None,
) -> None:
    from auto_detect_epoch_receipts import HEX32, HEX64
    from voice_live_inspect import COMMON_ACTIVE
    if (not isinstance(generation, str) or not HEX32.fullmatch(generation) or
            not isinstance(candidate, str) or not HEX64.fullmatch(candidate) or
            not isinstance(wire, str)):
        raise PostDropRefused("learning_invalid_pretraffic_request")
    workspace, observed_candidate, sources = _learning_release_sources(
        COMMON_ACTIVE)
    if (workspace.name != generation or observed_candidate != candidate):
        raise PostDropRefused("learning_epoch_candidate_not_original")
    _, names = _qualified_learning_sources(sources, ROOT)
    queue, receipts = _original_epoch_queue(names)
    identity = pwd.getpwnam(ENGINE_USER)
    owner = _learning_pretraffic_owner(workspace, candidate, queue_fd, learning_names=names)

    def same_owner() -> bool:
        return (_learning_release_sources(COMMON_ACTIVE) == (
            workspace, candidate, sources) and
            _learning_pretraffic_owner(workspace, candidate, queue_fd, learning_names=names) == owner)
    with (queue.exclusive() if queue_fd is None else queue.inherited_exclusive(queue_fd)):
        receipts.seal_learning_pretraffic(
            queue, workspace=workspace, candidate_sha256=candidate,
            wire=wire, root_gid=0, engine_uid=identity.pw_uid,
            attest=same_owner)


def native_restore_learning_before_ipfw(
    wire: str, pid_text: str, executable: str,
    generation: str, candidate: str,
) -> None:
    from voice_live_inspect import COMMON_ACTIVE
    workspace, observed_candidate, sources = _learning_release_sources(
        COMMON_ACTIVE)
    if (workspace.name != generation or observed_candidate != candidate):
        raise PostDropRefused("learning_postdrop_not_same_candidate")
    witness = _witness_read_learning(wire, sources)
    owner = _original_owner_from_pid(pid_text, executable)
    native_restore_before_ipfw(witness, owner)
    if _learning_release_sources(COMMON_ACTIVE) != (
            workspace, candidate, sources):
        raise PostDropRefused("learning_postdrop_owner_changed")


def native_finish_first_bound_learning_epoch_locked(record: dict, *, config_fd: int,
                                                     config_digest: str, queue_fd: int) -> dict:
    """Finish the original first Auto epoch using borrowed FD9/P2a/FD4."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import attest_learning_epoch_finalizing_generation
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import _full_prior_tree, _running_native
    from shared_apply_operation import SharedApplyOperation, _first_running_pin_matches, DIGEST
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import verify_prior_state
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(record) is not dict or record.get("phase") != "epoch-finalizing" or
            "previous" in record or "previous_manifest" in record or "found" in record or
            record.get("manifest", {}).get("schema") != 2 or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            type(queue_fd) is not int or queue_fd < 3 or queue_fd in (9, config_fd) or
            any(type(record.get(key)) is not str or not DIGEST.fullmatch(record[key])
                for key in ("first_running_sha256", "first_pretraffic_sha256"))):
        raise PostDropRefused("first_bound_epoch_scope_required")
    detail = record["detail"]
    if config_digest != detail["candidate"]:
        raise PostDropRefused("first_bound_epoch_config_changed")
    store = SharedApplyOperation(owner=0)
    work = WORK / detail["id"]
    release = work / "release"

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise PostDropRefused("first_bound_epoch_owner_changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        _full_prior_tree(work, COMMON_ACTIVE, 0)
        proof = attest_learning_epoch_finalizing_generation(detail["id"])
        running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                  monitor_pidfile=MONITOR_PID)
        if (proof.operation_id != detail["id"] or proof.generation != detail["id"] or
                proof.owner_candidate_sha256 != config_digest or
                (proof.owner.pid, proof.owner.started) != (running.pid, running.started) or
                not _first_running_pin_matches(record, running, config_fd,
                    pretraffic_sha256=record["first_pretraffic_sha256"])):
            raise PostDropRefused("first_bound_epoch_running_changed")
        desired = shared_release_manifest(release)
        if desired["rule_base"] != 19000 or desired["rule_max"] not in (19010, 19099):
            raise PostDropRefused("first_bound_epoch_kernel_scope_invalid")
        verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), desired, desired)
        if store.read() != record:
            raise PostDropRefused("first_bound_epoch_owner_changed")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return proof

    proof = attest()
    workspace, candidate, sources = _learning_release_sources(COMMON_ACTIVE)
    if (workspace != work or candidate != config_digest or sources != proof.learning):
        raise PostDropRefused("first_bound_epoch_source_changed")
    _, names = _qualified_learning_sources(sources, ROOT)
    queue, receipts = _original_epoch_queue(names)
    with queue.inherited_exclusive(queue_fd):
        os.fsync(config_fd)
        data = receipts.finish_learning_running(proof, queue, workspace=work,
            attest=attest, expected_pretraffic_sha256=record["first_pretraffic_sha256"])
        if (data.get("pretraffic_sha256") != record["first_pretraffic_sha256"] or
                receipts.verify_learning_stopped_epoch(proof, workspace=work) != data or
                attest() != proof):
            raise PostDropRefused("first_bound_epoch_readback_changed")
        return data


def _discard_exact_learning_zero_cut_files(*, producer_root, epoch_root, folder, seed,
        op, paths, pins, raw, seed_pin, producer_pin, epoch_pin, folder_pin,
        owner, file_pin, dir_pin, uid):
    """Existing descriptor-relative exact zero-cut eraser; callers attest all writers."""
    from auto_detect_epoch_receipts import _read
    # All content and writer proof precede the first mutation. Operate on
    # fixed child names through verified directory descriptors; never
    # follow links or unlink base, lock, old archive or unknown entries.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    from contextlib import ExitStack
    with ExitStack() as stack:
        def opened(path, expected):
            fd = os.open(path, flags)
            stack.callback(os.close, fd)
            if dir_pin(os.fstat(fd)) != expected or dir_pin(path.lstat()) != expected:
                raise PostDropRefused("linked_zero_cleanup_directory_changed")
            return fd
        producer_fd = opened(producer_root, producer_pin)
        epoch_fd = opened(epoch_root, epoch_pin)
        folder_fd = opened(folder, folder_pin)
        for path, pin in zip(paths[2:], pins[2:]):
            owner()
            if file_pin(os.stat(path.name, dir_fd=producer_fd, follow_symlinks=False)) != pin:
                raise PostDropRefused("linked_zero_cleanup_inode_changed")
            os.unlink(path.name, dir_fd=producer_fd)
        os.fsync(producer_fd)
        owner()
        if (file_pin(os.stat(seed.name, dir_fd=folder_fd, follow_symlinks=False)) != seed_pin or
                _read(seed, uid) != raw or set(os.listdir(folder_fd)) != {seed.name}):
            raise PostDropRefused("linked_zero_cleanup_seed_changed")
        os.unlink(seed.name, dir_fd=folder_fd)
        os.fsync(folder_fd)
        if (os.listdir(folder_fd) or dir_pin(os.stat(op, dir_fd=epoch_fd,
                follow_symlinks=False)) != folder_pin):
            raise PostDropRefused("linked_zero_cleanup_epoch_changed")
        os.rmdir(op, dir_fd=epoch_fd)
        os.fsync(epoch_fd)


def native_discard_running_learning_d16_zero_cut_locked(record: dict, *, witness: str,
                                                        config_fd: int, queue_fd: int):
    """Discard only an exact zero-byte seed with all original producers drained.

    All-PID census and the same original physical guard precede deletion.
    A lost or partial cleanup remains the original ACTIVATING obligation.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_fd import FDState, _probe_attested_original_inode
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _zero_processes, DAEMON_PID
    from shared_apply_operation import SharedApplyOperation, _validate_record
    from voice_ipfw_adapter import require_lifecycle_lock
    from voice_live_inspect import CHILD_PID, MONITOR_PID

    _validate_record(record)
    if (record.get("running_predecessor", {}).get("d16", {}).get("state") != "cleaning" or
            type(config_fd) is not int or config_fd != 4 or type(queue_fd) is not int or queue_fd != 3):
        raise PostDropRefused("running_learning_d16_cleanup_scope")
    store = SharedApplyOperation(owner=0)
    def owner():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise PostDropRefused("running_learning_d16_cleanup_owner_changed")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        return True
    def observe():
        owner()
        return attest_running_learning_install_locked(record, config_fd=config_fd,
            witness=witness, queue_fd=queue_fd, stage="d16-seeded")
    first = observe()
    captured = first[1]
    producer = captured.producer
    op = record["detail"]["id"]
    folder = EPOCH_ROOT / op
    seed = folder / "pretraffic.json"
    paths = tuple(ROOT / name for name in ("inbox.txt", "debug.log", *producer.learning_names))
    pins = tuple(_d16_file_pin(path.lstat()) for path in paths)
    if (pins != captured.file_pins or tuple((p[0], p[1], p[6]) for p in pins) != producer.identities or any(p[2] for p in pins)):
        raise PostDropRefused("running_learning_d16_cleanup_inode_changed")
    def still_seeded():
        return observe() == first
    for path, pin in zip(paths, pins):
        if _probe_attested_original_inode(path, pin[0], pin[1], writer_gid=producer.engine_gid,
                attest_owner=owner) is not FDState.DRAINED:
            raise PostDropRefused("running_learning_d16_cleanup_fd_not_drained")
    if not still_seeded() or tuple(_d16_file_pin(path.lstat()) for path in paths) != pins:
        raise PostDropRefused("running_learning_d16_cleanup_observation_changed")
    def dir_pin(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid)
    queue, _ = _original_epoch_queue(producer.learning_names)
    with queue.inherited_exclusive(queue_fd):
        _discard_exact_learning_zero_cut_files(producer_root=ROOT, epoch_root=EPOCH_ROOT,
            folder=folder, seed=seed, op=op, paths=paths, pins=pins, raw=captured.seed_raw,
            seed_pin=captured.seed_identity[1], producer_pin=captured.layout[1][:5],
            epoch_pin=captured.history[1][:5], folder_pin=captured.seed_identity[0][:5],
            owner=owner, file_pin=_d16_file_pin, dir_pin=dir_pin, uid=0)
        # If and only if D16 created the previously absent history root,
        # restore its absence. Existing empty/completed roots stay intact.
        if record["running_predecessor"]["history"][0] == "absent":
            owner()
            if (_d16_directory_pin(EPOCH_ROOT)[:5] != captured.history[1][:5] or
                    list(EPOCH_ROOT.iterdir())):
                raise PostDropRefused("running_learning_d16_cleanup_history_root_changed")
            parent_fd = os.open(EPOCH_ROOT.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if dir_pin(os.stat(EPOCH_ROOT.name, dir_fd=parent_fd,
                        follow_symlinks=False)) != captured.history[1][:5]:
                    raise PostDropRefused("running_learning_d16_cleanup_history_root_changed")
                os.rmdir(EPOCH_ROOT.name, dir_fd=parent_fd)
                os.fsync(parent_fd)
            finally:
                os.close(parent_fd)
    owner()
    return attest_running_learning_install_locked(record, config_fd=config_fd,
        witness=witness, queue_fd=queue_fd, stage="d16-cleaned")


def native_discard_linked_zero_cut_locked(record: dict, preimage, *,
                                          config_fd: int, queue_fd: int) -> None:
    """Discard only the exact empty failed successor cohort after joined rollback.

    The caller must have a genuine failed actuator receipt, not a lost or
    ambiguous reply. No nonempty data, foreign inode, unknown FD, partial
    creation, completed epoch or rename residue may qualify. The old producer
    directory, base inodes and worker.lock are never moved or removed.
    Interrupted cleanup remains ACTIVATING for review; no automatic retry.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_epoch_receipts import ROOT as EPOCH_ROOT, _directory, _read
    from auto_detect_fd import FDState, _probe_attested_original_inode
    from auto_detect_learning_retirement import _image
    from auto_detect_origin_map import (verify_learning_start_successor, verify_learning_changed_successor,
        verify_learning_recovery_successor, verify_learning_retired_successor)
    from auto_detect_owner import _secure_bytes
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import _full_prior_tree, _recovery_prior_tree
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _present, _zero_processes, _empty_kernel,
        _reject_cold_recovery_residue, _verify_retired_history, DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_operation import (SharedApplyOperation, OP_ID, DIGEST,
        _linked_learning_preimage, _changed_auto_plan_scope, _changed_auto_model_scope,
        _running_auto_recovery_attempt, _running_auto_retired_projection,
        AUTO_REMOVE_COLD_ACTIVATING, _auto_remove_cold_preimage,
        _native_read_auto_remove_recovery_handoff_fd9)
    from shared_apply_seal import WORK, _release_hash
    from voice_ipfw_adapter import require_lifecycle_lock
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID

    cold = type(record) is dict and record.get("phase") == AUTO_REMOVE_COLD_ACTIVATING
    linked = type(record) is dict and "linked_learning" in record
    recovery = _running_auto_recovery_attempt(record)
    changed = linked and not recovery
    keys = {"schema","phase","detail","previous","manifest","previous_manifest"}
    if linked:
        keys.add("linked_learning")
        if "running_auto_origin" in record:
            keys.add("running_auto_origin")
    if cold:
        keys.update(("auto_remove_cold_successor","auto_remove_cold_activation"))
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(preimage) is not QuiescentPreimage or type(record) is not dict or
            set(record) != keys or
            record["phase"] not in ((AUTO_REMOVE_COLD_ACTIVATING,) if cold else
                ("activating","activated") if changed else ("activating",)) or
            record["manifest"].get("schema") != 2 or
            record["previous_manifest"].get("schema") != 2):
        raise PostDropRefused("linked_zero_cleanup_scope_required")
    detail, prior = record["detail"], record["previous"]
    op, previous, candidate = detail["id"], prior["id"], detail["candidate"]
    retired, idle = preimage.retired_ready_sha256, preimage.idle_producer
    if (not OP_ID.fullmatch(op) or not OP_ID.fullmatch(previous) or op == previous or
            not DIGEST.fullmatch(candidate) or prior["candidate"] != detail["base"] or
            detail["page"] != "strategies" or
            (linked and _linked_learning_preimage(record) != preimage) or
            (cold and (record["auto_remove_cold_activation"].get("launch_claimed") is not True or
                       _auto_remove_cold_preimage(record) != preimage)) or
            (not changed and (detail["base"] != candidate or detail["changed_fields"] != [])) or
            type(retired) is not str or not DIGEST.fullmatch(retired) or
            type(idle) is not tuple or len(idle) != 2 or
            any(type(row) is not tuple or len(row) != 4 for row in idle) or
            preimage != QuiescentPreimage(op, record["manifest"]["root_sha256"], previous,
                preimage.previous_release_sha256, detail["base"], candidate, preimage.verified_wan_device,
                "auto-remove-cold-stopped" if cold else "committed-stopped", preimage.kernel_state,
                "original-auto-remove-cold-epoch-retired" if cold else "original-epoch-ack-retired",
                retired_ready_sha256=retired, idle_producer=idle)):
        raise PostDropRefused("linked_zero_cleanup_preimage_required")
    store = SharedApplyOperation(owner=0)
    old, work = WORK / previous, WORK / op
    folder = EPOCH_ROOT / op
    seed = folder / "pretraffic.json"
    name = COMMON_ACTIVE.name
    artifacts = (COMMON_ACTIVE.parent / f".{name}.stage.{op}",
                 COMMON_ACTIVE.parent / f".{name}.old.{op}",
                 COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{op}")

    def owner():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise PostDropRefused("linked_zero_cleanup_owner_changed")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        return True

    def scope():
        owner()
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        xml = _secure_bytes(work / "candidate.xml", 16777216, 0)
        if cold:
            from neutral_shared_apply_source_gate import transferred_saved_config_fd4
            if (_native_read_auto_remove_recovery_handoff_fd9(config_digest=candidate,
                    config_fd=config_fd,cold_prepared=True)[0] != record or
                    verify_learning_retired_successor(old,work,detail["base"],candidate,
                        preimage.previous_release_sha256) != tuple(tuple(row) for row in
                            record["auto_remove_cold_successor"]["managed"]) or
                    transferred_saved_config_fd4(xml,config_fd)[0] != xml):
                raise PostDropRefused("cold_zero_cleanup_lineage_changed")
        elif changed:
            import json
            if _running_auto_retired_projection(record):
                verify_learning_recovery_successor(record, WORK)
            else:
                verify_learning_changed_successor(old, work, detail["base"], candidate)
            value = _changed_auto_plan_scope(json.loads(_secure_bytes(work / "plan.json", 4*1024*1024,0)), detail["base"])
            info = os.fstat(config_fd)
            if not 0 < info.st_size <= 16777216:
                raise PostDropRefused("linked_zero_cleanup_config_changed")
            live = os.pread(config_fd, info.st_size + 1,0)
            def pin(st):
                return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            if len(live) != info.st_size or pin(os.fstat(config_fd)) != pin(info):
                raise PostDropRefused("linked_zero_cleanup_config_changed")
            _changed_auto_model_scope(live, xml, value)
        else:
            if recovery:
                verify_learning_recovery_successor(record, WORK)
                from neutral_shared_apply_source_gate import transferred_saved_config_fd4
                try:
                    transferred_saved_config_fd4(xml, config_fd)
                except (OSError, ValueError) as error:
                    raise PostDropRefused("linked_zero_cleanup_config_changed") from error
            else:
                verify_learning_start_successor(old, work, candidate)
                if (os.pread(config_fd, len(xml) + 1, 0) != xml or
                        os.fstat(config_fd).st_size != len(xml)):
                    raise PostDropRefused("linked_zero_cleanup_config_changed")
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        if (any(_present(path) for path in artifacts) or
                (_release_hash(COMMON_ACTIVE,0) if cold else
                 _recovery_prior_tree(record, old, COMMON_ACTIVE, 0) if _running_auto_retired_projection(record)
                 else _full_prior_tree(old, COMMON_ACTIVE, 0)) != preimage.previous_release_sha256 or
                _empty_kernel(old / "release") != preimage.kernel_state or
                _empty_kernel(work / "release") != preimage.kernel_state or
                _native_wan_locked(config_fd) != preimage.verified_wan_device):
            raise PostDropRefused("linked_zero_cleanup_stopped_image_changed")
        return owner()

    scope()
    workspace, saved, sources = _learning_release_sources(work / "release")
    if workspace != work or saved != candidate:
        raise PostDropRefused("linked_zero_cleanup_source_changed")
    _, names = _qualified_learning_sources(sources, ROOT)
    engine = pwd.getpwnam(ENGINE_USER)
    queue, receipts = _original_epoch_queue(names)

    def file_pin(st):
        return (st.st_dev, st.st_ino, st.st_nlink, st.st_size, st.st_mtime_ns,
                st.st_ctime_ns, st.st_uid, st.st_gid, st.st_mode)

    def dir_pin(st):
        return (st.st_dev, st.st_ino, st.st_uid, st.st_gid, st.st_mode)

    with queue.inherited_exclusive(queue_fd):
        def reown_drained_zero_cut():
            """Finish a killed upstream --user=nobody credential drop safely.

            Normal successful launch reowns in native_restore_before_ipfw.
            The original five-second stability failure skips that call.
            Only the exact fsynced pretraffic seed can identify the former
            owner of these *empty* inodes, and a global all-PID fstat must
            prove each inode drained before the first fchown.
            """
            from auto_detect_fd import _command, _all_rows
            from contextlib import ExitStack
            import json
            scope()
            _verify_retired_history(record, queue, receipts, retired)
            _directory(EPOCH_ROOT, 0)
            _directory(folder, 0)
            if set(os.listdir(folder)) != {"pretraffic.json"}:
                raise PostDropRefused("linked_zero_reown_seed_only_required")
            paths = tuple(ROOT / n for n in ("inbox.txt", "debug.log", *names))
            raw = _read(seed, 0)
            try:
                rows = json.loads(raw)["files"]
                expected = tuple(path.name for path in paths)
                if (type(rows) is not list or len(rows) != len(expected) or
                        any(type(row) is not dict or
                            set(row) != {"name", "device", "inode", "nlink"} or
                            row["name"] != name or
                            any(type(row[key]) is not int or row[key] <= 0
                                for key in ("device", "inode", "nlink")) or
                            row["nlink"] != 1
                            for row, name in zip(rows, expected))):
                    raise ValueError("untrusted_zero_seed_files")
                identities = tuple((row["device"], row["inode"], row["nlink"])
                                   for row in rows)
                witness = OriginalProducer(ROOT, 0, 0, engine.pw_uid,
                                           engine.pw_gid, identities, names)
                # Reconstruct the original physical witness from immutable
                # seed+source, never from a guessed PID or current filename.
                match_zero_cut(record, sources, witness, raw,
                    _zero_cut_provenance(work, sources, witness), linked_start=True)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise PostDropRefused("linked_zero_reown_untrusted_seed") from exc

            with ExitStack() as stack:
                fds = []
                before = []
                flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
                for path, identity in zip(paths, identities):
                    fd = os.open(path, flags)
                    stack.callback(os.close, fd)
                    named, opened = path.lstat(), os.fstat(fd)
                    if (not stat.S_ISREG(named.st_mode) or
                            not stat.S_ISREG(opened.st_mode) or
                            (named.st_dev, named.st_ino, named.st_nlink) != identity or
                            (opened.st_dev, opened.st_ino, opened.st_nlink) != identity or
                            named.st_uid not in (0, engine.pw_uid) or
                            opened.st_uid != named.st_uid or
                            named.st_gid != engine.pw_gid or
                            opened.st_gid != engine.pw_gid or
                            stat.S_IMODE(named.st_mode) != FILE_MODE or
                            stat.S_IMODE(opened.st_mode) != FILE_MODE or
                            opened.st_size != 0 or named.st_size != 0 or
                            os.pread(fd, 1, 0) != b""):
                        raise PostDropRefused("linked_zero_reown_inode_not_empty")
                    fds.append(fd)
                    before.append(file_pin(opened))
                # Before mutation: all paths and open FDs stable, no other
                # process holds even a read-only reference or mmap. Do NOT
                # relax the public root-owned FD attester for this exception.
                for path, fd, initial in zip(paths, fds, before):
                    owner()
                    evidence = _command(
                        ["/usr/bin/fstat", "-n", "-v", "-m", str(path)],
                        subprocess.run)
                    state = _all_rows(evidence, initial[0], initial[1],
                                      inspector_pid=os.getpid(), inspector_fd=fd)
                    if state is not FDState.DRAINED:
                        raise PostDropRefused("linked_zero_reown_fd_not_drained")
                if (not all(file_pin(os.fstat(fd)) == initial and
                            file_pin(path.lstat()) == initial and
                            os.pread(fd, 1, 0) == b""
                            for path, fd, initial in zip(paths, fds, before)) or
                        _read(seed, 0) != raw):
                    raise PostDropRefused("linked_zero_reown_snapshot_changed")
                scope()
                _verify_retired_history(record, queue, receipts, retired)
                # Nothing is renamed, removed, or created. Reown precisely
                # these already-pinned inodes in the existing original path.
                for path, fd, initial in zip(paths, fds, before):
                    owner()
                    if (file_pin(os.fstat(fd)) != initial or
                            file_pin(path.lstat()) != initial):
                        raise PostDropRefused("linked_zero_reown_inode_changed")
                    if initial[6] == engine.pw_uid:
                        os.fchown(fd, 0, engine.pw_gid)
                        os.fsync(fd)
                    result = os.fstat(fd)
                    if ((result.st_dev, result.st_ino, result.st_nlink) !=
                            (initial[0], initial[1], initial[2]) or
                            result.st_size != 0 or result.st_uid != 0 or
                            result.st_gid != engine.pw_gid or
                            stat.S_IMODE(result.st_mode) != FILE_MODE or
                            (path.lstat().st_dev, path.lstat().st_ino) !=
                            (initial[0], initial[1])):
                        raise PostDropRefused("linked_zero_reown_postimage_changed")
                owner()
                if _read(seed, 0) != raw:
                    raise PostDropRefused("linked_zero_reown_seed_changed")

        # A normal post-drop or already-owned zero cut needs no fchown.
        # A killed child may have legitimately chowned debug and N to its
        # configured nobody UID. The helper additionally handles a partial
        # prior reown without trusting intermediate unjournalled state.
        reown_drained_zero_cut()

        def observe():
            scope()
            _verify_retired_history(record, queue, receipts, retired)
            _directory(EPOCH_ROOT, 0)
            _directory(folder, 0)
            if set(os.listdir(folder)) != {"pretraffic.json"}:
                raise PostDropRefused("linked_zero_cleanup_seed_only_required")
            original = _capture(ROOT, root_uid=0, root_gid=0,
                engine_uid=engine.pw_uid, engine_gid=engine.pw_gid,
                learning_names=names, queue_fd=queue_fd)
            paths = tuple(ROOT / n for n in ("inbox.txt", "debug.log", *names))
            base = tuple(tuple(_image(p, receipts, queue)[0]) for p in paths[:2])
            if base != idle or queue.segments():
                raise PostDropRefused("linked_zero_cleanup_base_changed")
            raw = _read(seed, 0)
            match_zero_cut(record, sources, original, raw,
                _zero_cut_provenance(work, sources, original), linked_start=True)
            pins = tuple(file_pin(p.lstat()) for p in paths)
            if (tuple(p[:3] for p in pins) != original.identities or
                    any(p[3] != 0 for p in pins) or _read(seed, 0) != raw):
                raise PostDropRefused("linked_zero_cleanup_inode_changed")
            return (paths, pins, raw, file_pin(seed.lstat()),
                    dir_pin(ROOT.lstat()), dir_pin(EPOCH_ROOT.lstat()), dir_pin(folder.lstat()))

        before = observe()
        paths, pins, raw, seed_pin, producer_pin, epoch_pin, folder_pin = before
        for path, pin in zip(paths, pins):
            if _probe_attested_original_inode(path, pin[0], pin[1],
                    writer_gid=engine.pw_gid, attest_owner=owner) is not FDState.DRAINED:
                raise PostDropRefused("linked_zero_cleanup_fd_not_drained")
        if observe() != before:
            raise PostDropRefused("linked_zero_cleanup_observation_changed")
        _discard_exact_learning_zero_cut_files(producer_root=ROOT, epoch_root=EPOCH_ROOT,
            folder=folder, seed=seed, op=op, paths=paths, pins=pins, raw=raw, seed_pin=seed_pin,
            producer_pin=producer_pin, epoch_pin=epoch_pin, folder_pin=folder_pin,
            owner=owner, file_pin=file_pin, dir_pin=dir_pin, uid=0)
        scope()
        _verify_retired_history(record, queue, receipts, retired)
        if tuple(tuple(_image(p, receipts, queue)[0]) for p in paths[:2]) != idle:
            raise PostDropRefused("linked_zero_cleanup_base_changed")


def native_finish_linked_bound_learning_epoch_locked(record: dict, *, config_fd: int,
                                                      config_digest: str, queue_fd: int,
                                                      preimage, activated_receipt) -> dict:
    """Finalize one unchanged or durably pinned changed linked successor.

    Only the joined coordinator may call this after the existing staged and
    saved checkpoints and IPFW commit. No new WAL, queue, or epoch writer.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import attest_learning_epoch_finalizing_generation
    from auto_detect_origin_map import (verify_learning_start_successor, verify_learning_changed_successor,
        verify_learning_recovery_successor)
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import _full_prior_tree, _running_native, _recovery_prior_tree
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, StagedBoundRuntimeReceipt, _verify_retired_history,
        _verify_prior_idle_inode_identity)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_operation import (SharedApplyOperation, DIGEST, OP_ID,
        _linked_learning_preimage, _linked_learning_pins_match, _running_auto_recovery_attempt,
        _running_auto_retired_projection)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import verify_prior_state
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID

    linked = type(record) is dict and "linked_learning" in record
    recovery = _running_auto_recovery_attempt(record)
    changed = linked and not recovery
    keys = {"schema", "phase", "detail", "previous", "manifest", "previous_manifest"}
    if linked:
        keys.add("linked_learning")
        if "running_auto_origin" in record:
            keys.add("running_auto_origin")
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(record) is not dict or set(record) != keys or
            record["phase"] != "epoch-finalizing" or
            record["manifest"].get("schema") != 2 or
            record["previous_manifest"].get("schema") != 2 or
            type(preimage) is not QuiescentPreimage or
            type(activated_receipt) is not StagedBoundRuntimeReceipt):
        raise PostDropRefused("linked_bound_epoch_scope_required")
    detail, prior, pin = record["detail"], record["previous"], record["manifest"]
    running = activated_receipt.running
    seed = activated_receipt.pretraffic_sha256
    retired = preimage.retired_ready_sha256
    idle = preimage.idle_producer
    base = detail["base"]
    if (type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            detail["candidate"] != config_digest or prior["candidate"] != base or
            detail["page"] != "strategies" or
            (not changed and (base != config_digest or detail["changed_fields"] != [])) or
            (linked and (_linked_learning_preimage(record) != preimage or
                not _linked_learning_pins_match(record, running, config_fd, pretraffic_sha256=seed))) or
            not OP_ID.fullmatch(detail["id"]) or not OP_ID.fullmatch(prior["id"]) or
            prior["id"] == detail["id"] or
            type(seed) is not str or not DIGEST.fullmatch(seed) or
            type(retired) is not str or not DIGEST.fullmatch(retired) or
            type(idle) is not tuple or len(idle) != 2 or
            any(type(row) is not tuple or len(row) != 4 for row in idle) or
            preimage != QuiescentPreimage(detail["id"], pin["root_sha256"], prior["id"],
                preimage.previous_release_sha256, base, config_digest,
                preimage.verified_wan_device, "committed-stopped", preimage.kernel_state,
                "original-epoch-ack-retired", retired_ready_sha256=retired, idle_producer=idle) or
            preimage.kernel_state not in ("native-kernel-absent", "native-managed-kernel-empty") or
            type(preimage.verified_wan_device) is not str or not preimage.verified_wan_device or
            type(preimage.previous_release_sha256) is not str or
            not DIGEST.fullmatch(preimage.previous_release_sha256) or
            running is None or activated_receipt.generation != detail["id"] or
            activated_receipt.root_sha256 != pin["root_sha256"] or
            activated_receipt.config_base_sha256 != base or
            activated_receipt.observed_config_sha256 != base or
            activated_receipt.backup_sha256 != preimage.previous_release_sha256 or
            activated_receipt.kernel_state != "native-managed-kernel-staged" or
            activated_receipt.retired_ready_sha256 != retired or
            activated_receipt.idle_producer is not None):
        raise PostDropRefused("linked_bound_epoch_inflight_proof_required")
    store = SharedApplyOperation(owner=0)
    work, old = WORK / detail["id"], WORK / prior["id"]
    release = work / "release"
    backup = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{COMMON_ACTIVE.name}-{detail['id']}"

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise PostDropRefused("linked_bound_epoch_owner_changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        if _running_auto_retired_projection(record):
            verify_learning_recovery_successor(record, WORK)
        elif changed:
            verify_learning_changed_successor(old, work, base, config_digest)
        else:
            verify_learning_start_successor(old, work, config_digest)
        if (_full_prior_tree(work, COMMON_ACTIVE, 0) != activated_receipt.release_sha256 or
                (_recovery_prior_tree(record, old, backup, 0) if _running_auto_retired_projection(record)
                 else _full_prior_tree(old, backup, 0)) != preimage.previous_release_sha256 or
                _native_wan_locked(config_fd) != preimage.verified_wan_device):
            raise PostDropRefused("linked_bound_epoch_release_changed")
        proof = attest_learning_epoch_finalizing_generation(detail["id"])
        current = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                  monitor_pidfile=MONITOR_PID)
        if (current != running or proof.operation_id != detail["id"] or
                proof.generation != detail["id"] or proof.owner_candidate_sha256 != config_digest or
                (proof.owner.pid, proof.owner.started) != (current.pid, current.started) or
                not _linked_learning_pins_match(record, current, config_fd, pretraffic_sha256=seed)):
            raise PostDropRefused("linked_bound_epoch_running_changed")
        desired = shared_release_manifest(release)
        if desired["rule_base"] != 19000 or desired["rule_max"] != 19099:
            raise PostDropRefused("linked_bound_epoch_kernel_scope_invalid")
        verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), desired, desired)
        if store.read() != record:
            raise PostDropRefused("linked_bound_epoch_owner_changed")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return proof

    proof = attest()
    workspace, candidate, sources = _learning_release_sources(COMMON_ACTIVE)
    if (workspace != work or candidate != config_digest or sources != proof.learning):
        raise PostDropRefused("linked_bound_epoch_source_changed")
    _, names = _qualified_learning_sources(sources, ROOT)
    queue, receipts = _original_epoch_queue(names)
    with queue.inherited_exclusive(queue_fd):
        def attest_with_history():
            _verify_retired_history(record, queue, receipts, retired)
            _verify_prior_idle_inode_identity(queue, idle)
            return attest()

        if attest_with_history() != proof:
            raise PostDropRefused("linked_bound_epoch_history_changed")
        os.fsync(config_fd)
        data = receipts.finish_learning_running(proof, queue, workspace=work,
            attest=attest_with_history, expected_pretraffic_sha256=seed)
        if (data.get("pretraffic_sha256") != seed or
                receipts.verify_learning_stopped_epoch(proof, workspace=work) != data or
                attest_with_history() != proof):
            raise PostDropRefused("linked_bound_epoch_readback_changed")
        return data


def native_finish_auto_remove_recovery_epoch_locked(record: dict, *, config_fd: int,
                                                    config_digest: str, queue_fd: int) -> dict:
    """Finish only the exact pending recovery epoch; no terminal promotion."""
    return _native_auto_remove_recovery_epoch_locked(record,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=False)


def native_attest_auto_remove_recovery_running_locked(record: dict, *, config_fd: int,
                                                       config_digest: str, queue_fd: int) -> dict:
    """Read-only final RUNNING evidence; the pending WAL remains authoritative.

    Neither an absent epoch nor unfinished IPFW cleanup is repaired here.
    No publication of a committed owner, resource completion, or launch.
    """
    return _native_auto_remove_recovery_epoch_locked(record,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=True)


def _attest_auto_remove_recovery_committed_locked(terminal: dict, *, pending: dict,
                                                    config_fd: int, config_digest: str,
                                                    queue_fd: int) -> dict:
    """Immediate readback of actual committed owner; no staged authority."""
    return _native_auto_remove_recovery_epoch_locked(pending,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=True,committed=terminal)


def _attest_auto_remove_recovery_stopped_locked(terminal: dict, *, pending: dict,
                                                  config_fd: int, config_digest: str,
                                                  queue_fd: int) -> dict:
    """Original committed STOPPED receipt and empty kernel, no Start permit."""
    return _native_auto_remove_recovery_epoch_locked(pending,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=True,committed=terminal,stopped=True)


def native_finish_auto_remove_cold_epoch_locked(record: dict, *, config_fd: int,
                                                config_digest: str, queue_fd: int) -> dict:
    """Finish the exact cold pending epoch with the original epoch writer."""
    return _native_auto_remove_recovery_epoch_locked(record,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=False,_cold=True)


def native_attest_auto_remove_cold_running_locked(record: dict, *, config_fd: int,
                                                  config_digest: str, queue_fd: int) -> dict:
    """Independent read-only RUNNING proof; resource obligation remains."""
    return _native_auto_remove_recovery_epoch_locked(record,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=True,_cold=True)


def _attest_auto_remove_cold_committed_locked(terminal: dict, *, pending: dict,
                                               config_fd: int, config_digest: str, queue_fd: int) -> dict:
    """Read actual terminal RUNNING; no staged or resource writer authority."""
    return _native_auto_remove_recovery_epoch_locked(pending,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=True,committed=terminal,_cold=True)


def _attest_auto_remove_cold_stopped_locked(terminal: dict, *, pending: dict,
                                             config_fd: int, config_digest: str,
                                             queue_fd: int) -> dict:
    """Read-only committed cold successor; no resource completion authority."""
    return _native_auto_remove_recovery_epoch_locked(pending,config_fd=config_fd,
        config_digest=config_digest,queue_fd=queue_fd,verify_only=True,
        committed=terminal,stopped=True,_cold=True)


def _native_auto_remove_recovery_epoch_locked(record: dict, *, config_fd: int,
                                              config_digest: str, queue_fd: int,
                                              verify_only: bool, committed: dict | None = None,
                                              stopped: bool = False, _cold: bool = False) -> dict:
    """Shared original finalization and independent read-only evidence.

    Original FD9/FD3/FD4 remain held. Retry accepts only the same durable
    process and seed, exact partial IPFW cleanup, and identical existing
    epoch bytes. The original epoch writer is the sole writer.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import (attest_bound_learning_staged_generation,
        attest_learning_running_generation, attest_learning_stopped_generation, _secure_bytes)
    from neutral_shared_apply_source_gate import transferred_saved_config_fd4
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import _full_prior_tree, _running_native
    from neutral_schema3_quiescent_preimage import (_first_running_digest,
        _verify_prior_idle_inode_identity, _zero_processes, _empty_kernel, DAEMON_PID)
    from auto_detect_debug_window import _read_exact
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,
        _auto_remove_recovery_preimage, _attest_auto_remove_returned_history,
        _auto_remove_recovery_terminal, AUTO_REMOVE_COLD_EPOCH_FINALIZING,
        _auto_remove_cold_preimage, _auto_remove_cold_terminal, _native_read_auto_remove_recovery_handoff_fd9)
    from shared_apply_seal import WORK, _attest_retired_remove_restore_layout, _release_hash
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import plan_postcommit_cleanup, cleanup_committed, verify_prior_state
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(verify_only) is not bool or type(_cold) is not bool or
            type(record) is not dict or record.get("phase") != (
                AUTO_REMOVE_COLD_EPOCH_FINALIZING if _cold else AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING) or
            config_digest != record["detail"]["candidate"]):
        raise PostDropRefused("remove_recovery_epoch_scope_required")
    if type(stopped) is not bool or (stopped and (committed is None or not verify_only)):
        raise PostDropRefused("remove_recovery_stopped_scope_required")
    if committed is not None and (not verify_only or
            type(committed) is not dict or committed != (
                _auto_remove_cold_terminal(record) if _cold else _auto_remove_recovery_terminal(record))):
        raise PostDropRefused("remove_recovery_committed_scope_required")
    actual = record if committed is None else committed
    preimage = _auto_remove_cold_preimage(record) if _cold else _auto_remove_recovery_preimage(record)
    marker = record.get("auto_remove_recovery")
    history = None if _cold else marker["restored_record"]
    pins = record["auto_remove_cold_staged"] if _cold else marker["staged"]
    work = WORK / record["detail"]["id"]
    release = work / "release"
    old = WORK / preimage.previous_generation
    trial = None if _cold else WORK / history["detail"]["id"]
    store = SharedApplyOperation(owner=0)
    empty = {"rule_base":19000,"rule_max":19099,"rules":{},"tables":{}}
    final_kernel = verify_only

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != actual:
            raise PostDropRefused("remove_recovery_epoch_owner_changed")
        verify_original_operation_pins(record=actual,parent=WORK,owner_uid=0)
        xml = _secure_bytes(work/"candidate.xml",16777216,0)
        if (transferred_saved_config_fd4(xml,config_fd)[0] != xml or
                _native_wan_locked(config_fd) != preimage.verified_wan_device or
                _full_prior_tree(work,COMMON_ACTIVE,0) != pins["release_sha256"] or
                (not _cold and _attest_retired_remove_restore_layout(history,old,trial,COMMON_ACTIVE,
                    owner=0,recovery_record=record) != "installed")):
            raise PostDropRefused("remove_recovery_epoch_image_changed")
        if committed is None:
            if _cold:
                if _native_read_auto_remove_recovery_handoff_fd9(config_digest=config_digest,
                        config_fd=config_fd,cold_prepared=True)[0] != record:
                    raise PostDropRefused("remove_cold_epoch_resource_changed")
            else:
                _attest_auto_remove_returned_history(record,history)
            proof = attest_bound_learning_staged_generation(record,config_fd)
        else:
            if _cold:
                from auto_detect_origin_map import verify_learning_retired_successor
                backup = COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{COMMON_ACTIVE.name}-{preimage.generation}"
                if (_release_hash(backup,0) != preimage.previous_release_sha256 or
                        verify_learning_retired_successor(old,work,config_digest,config_digest,
                            preimage.previous_release_sha256) != tuple(tuple(row) for row in
                                record["auto_remove_cold_successor"]["managed"])):
                    raise PostDropRefused("remove_cold_committed_backup_changed")
            # A committed STOPPED image is historical evidence only. Keep
            # the same cold predecessor backup checks as the RUNNING path.
            if stopped:
                _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
                proof = attest_learning_stopped_generation()
            else:
                # The caller independently checks the exact resource pin.
                proof = attest_learning_running_generation()
        if (proof.generation != preimage.generation or proof.operation_id != preimage.generation or
                proof.owner_candidate_sha256 != config_digest):
            raise PostDropRefused("remove_recovery_epoch_owner_changed")
        if not stopped:
            running = _running_native(release,owner_uid=0,child_pidfile=CHILD_PID,monitor_pidfile=MONITOR_PID)
            if ((proof.owner.pid,proof.owner.started) != (running.pid,running.started) or
                    _first_running_digest(release,running,config_fd=config_fd) != pins["running_sha256"]):
                raise PostDropRefused("remove_recovery_epoch_process_changed")
        desired = shared_release_manifest(release)
        if desired["rule_base"] != 19000 or desired["rule_max"] != 19099:
            raise PostDropRefused("remove_recovery_epoch_kernel_scope")
        if stopped:
            if _empty_kernel(release) not in ("native-kernel-absent","native-managed-kernel-empty"):
                raise PostDropRefused("remove_recovery_stopped_kernel_scope")
            _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
        else:
            adapter = FreeBSDIPFWAdapter(19000,19099)
            if final_kernel:
                verify_prior_state(adapter,desired,desired)
            else:
                plan_postcommit_cleanup(adapter,empty,desired)
        if store.read() != actual:
            raise PostDropRefused("remove_recovery_epoch_owner_changed")
        return proof

    proof = attest()
    workspace,candidate,sources = _learning_release_sources(COMMON_ACTIVE)
    if workspace != work or candidate != config_digest or sources != proof.learning:
        raise PostDropRefused("remove_recovery_epoch_source_changed")
    _,names = _qualified_learning_sources(sources,ROOT)

    def verify_history():
        if committed is None:
            history_reader = _auto_remove_cold_pretraffic_history if _cold else _auto_remove_recovery_pretraffic_history
            if history_reader(record,work,queue_fd,names,preparing=False) != preimage.retired_ready_sha256:
                raise PostDropRefused("remove_recovery_epoch_history_changed")

    verify_history()
    queue,receipts = _original_epoch_queue(names)
    with queue.inherited_exclusive(queue_fd):
        if stopped:
            # Preserve all old producer data. Do not reuse the live-seed
            # attester with a historical PID or pretend retirement is done.
            folder = receipts._generation(proof.generation,create=False)
            def stopped_image():
                if attest() != proof:
                    raise PostDropRefused("remove_recovery_stopped_owner_raced")
                queue._verify()
                if queue.segments() or set(os.listdir(folder)) != {"pretraffic.json","epoch.json"}:
                    raise PostDropRefused("remove_recovery_stopped_cursor_scope")
                epoch = receipts.verify_learning_stopped_epoch(proof,workspace=work)
                if (epoch["generation"] != proof.generation or
                        epoch["pretraffic_sha256"] != pins["pretraffic_sha256"]):
                    raise PostDropRefused("remove_recovery_stopped_epoch_changed")
                _verify_prior_idle_inode_identity(queue,preimage.idle_producer)
                paths = (queue.inbox,queue.root/"debug.log",*(Path(path) for _,_,path in proof.learning))
                rows = epoch["files"]
                if len(rows) != len(paths):
                    raise PostDropRefused("remove_recovery_stopped_producer_scope")
                snapshots = []
                for path,row in zip(paths,rows):
                    st,body = _read_exact(path,owner_uid=0,writer_gid=queue.writer_gid)
                    if (path.name != row["name"] or (st.st_dev,st.st_ino,st.st_nlink) !=
                            (row["device"],row["inode"],row["nlink"])):
                        raise PostDropRefused("remove_recovery_stopped_producer_changed")
                    snapshots.append((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,
                                      hashlib.sha256(body).hexdigest()))
                if (attest() != proof or queue.segments() or
                        receipts.verify_learning_stopped_epoch(proof,workspace=work) != epoch):
                    raise PostDropRefused("remove_recovery_stopped_evidence_raced")
                return epoch,tuple(snapshots)
            first = stopped_image()
            if stopped_image() != first or attest() != proof or store.read() != actual:
                raise PostDropRefused("remove_recovery_stopped_evidence_changed")
            return first[0]
        def attest_seed():
            _verify_prior_idle_inode_identity(queue,preimage.idle_producer)
            return attest()
        folder,expected = receipts._attest_learning_running_seed(
            proof,queue,workspace=work,attest=attest_seed)
        if expected["pretraffic_sha256"] != pins["pretraffic_sha256"]:
            raise PostDropRefused("remove_recovery_epoch_seed_changed")
        epoch_path = folder/"epoch.json"
        present = epoch_path.exists() or epoch_path.is_symlink()
        if verify_only and not present:
            raise PostDropRefused("remove_recovery_epoch_missing_final_receipt")
        if present and receipts.verify_learning_stopped_epoch(proof,workspace=work) != expected:
            raise PostDropRefused("remove_recovery_epoch_existing_receipt_changed")
        if attest_seed() != proof:
            raise PostDropRefused("remove_recovery_epoch_process_raced")
        if verify_only:
            data = expected
        else:
            os.fsync(config_fd)
            cleanup_committed(FreeBSDIPFWAdapter(19000,19099,allow_mutations=True),
                empty,shared_release_manifest(release))
            final_kernel = True
            data = receipts.finish_learning_running(proof,queue,workspace=work,
                attest=attest_seed,expected_pretraffic_sha256=pins["pretraffic_sha256"])
        if (data != expected or receipts.verify_learning_stopped_epoch(proof,workspace=work) != data or
                attest_seed() != proof):
            raise PostDropRefused("remove_recovery_epoch_readback_changed")
    verify_history()
    if attest() != proof or store.read() != actual:
        raise PostDropRefused("remove_recovery_epoch_final_evidence_changed")
    return data


def native_finish_learning_epoch(generation: str) -> None:
    """Finish original schema3 receipt only after real shared Apply PID gate."""
    from auto_detect_epoch_receipts import HEX32
    from auto_detect_owner import attest_learning_epoch_finalizing_generation
    from voice_live_inspect import COMMON_ACTIVE
    if not isinstance(generation, str) or not HEX32.fullmatch(generation):
        raise PostDropRefused("learning_invalid_running_generation")
    attester = attest_learning_epoch_finalizing_generation
    proof = attester(generation)
    from shared_apply_operation import SharedApplyOperation, _first_running_pin_scope
    record = SharedApplyOperation(owner=0).read()
    if (record is not None and record["detail"]["id"] == generation and
            _first_running_pin_scope(record) and record["manifest"]["schema"] == 2):
        # A bound first Auto generation must not bypass its durable pair or
        # acquire another queue lock through the legacy FD9-only command.
        raise PostDropRefused("first_bound_epoch_requires_original_config_queue")
    workspace, candidate, sources = _learning_release_sources(COMMON_ACTIVE)
    if (proof.operation_id != generation or
            workspace.name != generation or
            proof.owner_candidate_sha256 != candidate or
            proof.learning != sources):
        raise PostDropRefused("learning_running_owner_not_same_generation")
    _, names = _qualified_learning_sources(sources, ROOT)
    queue, receipts = _original_epoch_queue(names)
    with queue.exclusive():
        receipts.finish_learning_running(
            proof, queue, workspace=workspace,
            attest=lambda: attester(generation))


# P2k8i: the two half-calls are a *single* original-FD9 shell operation.
# No new lock, Config parser, queue owner or on-disk witness is introduced.
# The compact witness crosses launcher_start_once as an exact positional
# argument, never through a detached daemon or a public worker.
_WITNESS = re.compile(r"^p2k8i:([0-9]+):([0-9]+):([0-9]+):([0-9]+):([0-9]+):([0-9]+)$")


def _witness_line(witness: OriginalProducer) -> str:
    if (not isinstance(witness, OriginalProducer) or
            witness.learning_names or len(witness.identities) != 2):
        raise PostDropRefused("legacy_fd9_witness_cannot_encode_learning_inboxes")
    a, b = witness.identities
    return "p2k8i:" + ":".join(str(v) for v in (*a, *b))


def _witness_read(line: str) -> OriginalProducer:
    if not isinstance(line, str) or len(line) > 192:
        raise PostDropRefused("invalid_original_fd9_prelaunch_witness")
    found = _WITNESS.fullmatch(line)
    if found is None:
        raise PostDropRefused("invalid_original_fd9_prelaunch_witness")
    values = tuple(int(x) for x in found.groups())
    if any(n > (1 << 64) - 1 for n in values) or values[2] != 1 or values[5] != 1:
        raise PostDropRefused("invalid_original_fd9_prelaunch_witness")
    # Do not call native_capture_before_launch() again here: the verified
    # upstream credential drop legitimately chowns inbox.txt to nobody.
    # _reattest() immediately checks both protected named/open inodes against
    # this original prelaunch witness and rejects every other UID.
    _parent(ROOT, 0)
    native_user = pwd.getpwnam(ENGINE_USER)
    if native_user.pw_uid <= 0 or native_user.pw_gid <= 0:
        raise PostDropRefused("unqualified_original_engine_user")
    return OriginalProducer(
        ROOT, 0, 0, native_user.pw_uid, native_user.pw_gid,
        (values[:3], values[3:]),
    )



# TZ6v4: versioned, complete post-drop evidence across the same original
# launch argument. The existing six-u64 p2k8i wire stays LEGACY-ONLY and
# cannot silently truncate N learning inodes. These codecs are NOT new CLI
# operations: the actual FD9 entrypoint must first verify a sealed schema3
# map, resolve the expected tuples, and seal a matching original epoch.
_LEARNING_WITNESS = re.compile(
    r"^p2k8i3:([0-9a-f]{32}):([1-9][0-9]{0,2}):([0-9a-f]{64}):([0-9:]+)$")
_MAX_LEARNING_WITNESS = 16384
_U64_MAX = (1 << 64) - 1


def _qualified_learning_sources(
    sources: tuple[tuple[int, str, str], ...], root: Path,
) -> tuple[str, tuple[str, ...]]:
    """Only an independently attested native-number/hostlist/path map fits.

    The caller must obtain these tuples from _valid_learning_proposal (and
    later the sealed active schema3 owner), not by trusting debug or argv
    guesses. The codec checks exact paths and numbering but cannot by
    itself authorize that caller or a new runtime.
    """
    if (type(sources) is not tuple or not 1 <= len(sources) <= 255 or
            not isinstance(root, Path) or not root.is_absolute()):
        raise PostDropRefused("unqualified_learning_fd9_source_set")
    names = []
    for row in sources:
        if (type(row) is not tuple or len(row) != 3 or
                type(row[0]) is not int or not 1 <= row[0] <= 255 or
                type(row[1]) is not str or not
                re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", row[1]) or
                type(row[2]) is not str):
            raise PostDropRefused("unqualified_learning_fd9_profile")
        path = Path(row[2])
        if (not path.is_absolute() or path.parent != root or
                path.name != f"learning-{path.name[9:41]}-{row[0]}.txt"):
            raise PostDropRefused("unqualified_learning_fd9_path")
        names.append(path.name)
    try:
        _learning_names(tuple(names))
    except StorageRefused as exc:
        raise PostDropRefused("unqualified_learning_fd9_names") from exc
    generation = names[0][9:41]
    if any(name[9:41] != generation for name in names):
        raise PostDropRefused("mixed_learning_fd9_generations")
    return generation, tuple(names)


def _learning_source_digest(sources: tuple[tuple[int, str, str], ...]) -> str:
    # Pin attribution as well as native paths; changing hostlist while
    # keeping the same inode names must invalidate the FD9 witness.
    canonical = "\x00".join(
        f"{number}: {hostlist}: {path}" for number, hostlist, path in sources)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _learning_identity_values(identities: tuple[tuple[int, int, int], ...],
                              count: int) -> tuple[int, ...]:
    if (type(identities) is not tuple or len(identities) != count + 2 or
            len(identities) > 257):
        raise PostDropRefused("incomplete_learning_fd9_inode_set")
    values = []
    seen = set()
    for item in identities:
        if (type(item) is not tuple or len(item) != 3 or
                any(type(n) is not int or n < 0 or n > _U64_MAX for n in item) or
                item[1] == 0 or item[2] != 1 or item[:2] in seen):
            raise PostDropRefused("unqualified_learning_fd9_inode")
        seen.add(item[:2])
        values.extend(item)
    return tuple(values)


def _witness_line_learning(
    witness: OriginalProducer, sources: tuple[tuple[int, str, str], ...],
) -> str:
    """Encode the FULL original producer inode set; never drop N identities."""
    if not isinstance(witness, OriginalProducer):
        raise PostDropRefused("missing_learning_fd9_capture")
    generation, names = _qualified_learning_sources(sources, witness.root)
    if witness.learning_names != names:
        raise PostDropRefused("learning_fd9_capture_not_source_bound")
    values = _learning_identity_values(witness.identities, len(names))
    digest = _learning_source_digest(sources)
    line = f"p2k8i3:{generation}:{len(names)}:{digest}:" + ":".join(map(str, values))
    if len(line) > _MAX_LEARNING_WITNESS:
        raise PostDropRefused("learning_fd9_wire_exceeds_limit")
    return line


def _witness_decode_learning(
    line: str, sources: tuple[tuple[int, str, str], ...], *,
    root: Path, root_uid: int, root_gid: int,
    engine_uid: int, engine_gid: int,
) -> OriginalProducer:
    """Refuse missing, extra, reordered or cross-generation prelaunch inodes.

    The names are obtained separately from the sealed native profile map.
    This primitive performs NO file repair; _reattest reopens every path
    and verifies each inode under the original process/FD9 authority.
    """
    generation, names = _qualified_learning_sources(sources, root)
    if (type(line) is not str or len(line) > _MAX_LEARNING_WITNESS):
        raise PostDropRefused("invalid_learning_fd9_witness")
    found = _LEARNING_WITNESS.fullmatch(line)
    if (found is None or found[1] != generation or
            int(found[2]) != len(names) or str(int(found[2])) != found[2] or
            found[3] != _learning_source_digest(sources)):
        raise PostDropRefused("learning_fd9_witness_generation_or_count")
    tokens = found[4].split(":")
    if len(tokens) != 3 * (len(names) + 2) or any(
            not token or len(token) > 20 or
            str(int(token)) != token for token in tokens):
        raise PostDropRefused("learning_fd9_witness_inode_count")
    values = tuple(int(token) for token in tokens)
    identities = tuple(tuple(values[i:i + 3])
                       for i in range(0, len(values), 3))
    _learning_identity_values(identities, len(names))
    if (type(root_uid) is not int or type(root_gid) is not int or
            type(engine_uid) is not int or type(engine_gid) is not int or
            root_uid < 0 or root_gid < 0 or engine_uid <= 0 or
            engine_gid <= 0 or root_uid == engine_uid):
        raise PostDropRefused("invalid_learning_fd9_engine_identity")
    return OriginalProducer(root, root_uid, root_gid, engine_uid, engine_gid,
                            identities, names)


def _witness_read_learning(
    line: str, sources: tuple[tuple[int, str, str], ...],
) -> OriginalProducer:
    """Native FD9-only companion to the sealed, schema3 qualified map."""
    _parent(ROOT, 0)
    native_user = pwd.getpwnam(ENGINE_USER)
    if native_user.pw_uid <= 0 or native_user.pw_gid <= 0:
        raise PostDropRefused("unqualified_original_engine_user")
    return _witness_decode_learning(
        line, sources, root=ROOT, root_uid=0, root_gid=0,
        engine_uid=native_user.pw_uid, engine_gid=native_user.pw_gid)



def _original_owner_from_pid(pid_text: str, executable: str) -> OwnerToken:
    if (not isinstance(pid_text, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", pid_text)
            or not isinstance(executable, str) or not executable.startswith("/")
            or not executable.endswith("/dvtws2") or "\x00" in executable or
            any(c.isspace() for c in executable)):
        raise PostDropRefused("invalid_original_launcher_identity")
    pid = int(pid_text)
    try:
        reply = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(pid), "-o", "lstart=", "-o", "command="],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PostDropRefused("original_launcher_process_unavailable") from exc
    if reply.returncode or reply.stderr or len(reply.stdout) > 131072:
        raise PostDropRefused("original_launcher_process_unavailable")
    lines = reply.stdout.strip().splitlines()
    if len(lines) != 1:
        raise PostDropRefused("original_launcher_process_unavailable")
    fields = lines[0].split(maxsplit=5)
    if len(fields) != 6:
        raise PostDropRefused("original_launcher_process_unavailable")
    started = " ".join(fields[:5])
    token = OwnerToken(pid, started, executable)
    if not _owner_snapshot(token, subprocess.run):
        raise PostDropRefused("original_launcher_owner_changed")
    return token


def original_fd9_command(args: list[str]) -> int:
    """Restricted internal CLI, only from inherited original held FD9.

    A source-verified promoted release may pass the read-only authorize
    gate, but the original pretraffic/queue and post-drop process proof are
    still mandatory before the engine can be connected to IPFW.
    """
    shapes = {"authorize": 2, "prepare": 1, "capture": 1,
              "restore": 4, "seal-epoch": 3, "finish-epoch": 2,
              "finish-reviewed-epoch": 2,
              "authorize-learning": 2, "prepare-learning": 2,
              "capture-learning": 2, "seal-learning-epoch": 4,
              "restore-learning": 6, "finish-learning-epoch": 2}
    borrowed = bool(args and args[-1] == "--inherited-queue")
    if borrowed:
        if args[0] not in ("capture-learning", "seal-learning-epoch"):
            return 64
        args = args[:-1]
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not args or len(args) != shapes.get(args[0], -1)):
        return 64
    queue_fd = 3 if borrowed else None
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()  # REAL original same-OFD held FD9, no new lock.
        if args[0] == "authorize":
            native_authorize_original_release(Path(args[1]))
            print("original-fd9-observer=authorized")
        elif args[0] == "prepare":
            native_prepare_original_producer()
            print("original-fd9-producer=prepared")
        elif args[0] == "capture":
            print(_witness_line(native_capture_before_launch()))
        elif args[0] == "restore":
            # Caller already started the single original engine. A false
            # witness, missing original FD9 or replaced process refuses.
            witness = _witness_read(args[1])
            owner = _original_owner_from_pid(args[2], args[3])
            native_restore_before_ipfw(witness, owner)
            print("original-fd9-postdrop=attested")
        elif args[0] == "seal-epoch":
            native_seal_original_epoch(args[1], args[2])
            print("original-fd9-pretraffic=sealed")
        elif args[0] == "finish-reviewed-epoch":
            native_finish_original_epoch(args[1], reviewed=True)
            print("original-fd9-reviewed-epoch=attested")
        elif args[0] == "authorize-learning":
            _learning_release_sources(Path(args[1]))
            print("original-fd9-learning-release=authorized")
        elif args[0] == "prepare-learning":
            native_prepare_learning_producer(Path(args[1]))
            print("original-fd9-learning-producer=prepared")
        elif args[0] == "capture-learning":
            print(native_capture_learning_before_launch(Path(args[1]), queue_fd=queue_fd))
        elif args[0] == "seal-learning-epoch":
            native_seal_learning_epoch(args[1], args[2], args[3], queue_fd=queue_fd)
            print("original-fd9-learning-pretraffic=sealed")
        elif args[0] == "restore-learning":
            native_restore_learning_before_ipfw(
                args[1], args[2], args[3], args[4], args[5])
            print("original-fd9-learning-postdrop=attested")
        elif args[0] == "finish-learning-epoch":
            native_finish_learning_epoch(args[1])
            print("original-fd9-learning-running-epoch=attested")
        else:
            native_finish_original_epoch(args[1])
            print("original-fd9-running-epoch=attested")
        return 0
    except Exception as exc:
        # Catch the original FD9 adapter's refusal as well as process errors.
        # Do not print a traceback, raw argv or any private Config/hostlist.
        # No raw domain, process argv or private witness leaks in diagnostics.
        print("original-fd9-postdrop-refused=" + type(exc).__name__,
              file=sys.stderr)
        return 69


if __name__ == "__main__":
    raise SystemExit(original_fd9_command(sys.argv[1:]))
