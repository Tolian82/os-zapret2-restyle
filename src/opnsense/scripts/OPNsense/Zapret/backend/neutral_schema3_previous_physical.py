#!/usr/bin/env python3
"""TZ6v5 S10b2b2b3b2a: full previous active tree + live PID/birth/argv.

Import-only read-only conjunction of EXISTING root FD9 saved Config/WAN,
previous native-common engine/IPFW inspection, sealed release fingerprint,
and original P2c exact kernel argv/owner-birth checks. No journal advance,
no new process scanner/lock/writer, no SIGSTOP or IPFW mutation.

Deliberately no stopped/cold owner authority: existing stopped native P2c
retirement/epoch proof and a first-install no-kernel attestor remain required.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neutral_shared_apply_source_gate import LearningSingleEditPreimage
import subprocess

from auto_detect_fd import OwnerToken, _START, _owner_snapshot
from auto_detect_owner import (
    _pid, _run, _snapshot, _freebsd_argv, _secure_bytes,
    _exact_common_supervisor_argv, GenerationRefused, MAX_ARGS,
)
from neutral_effective_diff import EffectiveSnapshot
from neutral_native_parity import NativeParity
from neutral_schema3_saved_wan_preimage import (
    _attest_saved_wan, SavedWanPreimageReceipt, SavedWanPreimageRefused,
)
from shared_apply_operation import (
    SharedApplyOperation, SharedOperationError, DEFAULT_ROOT,
)
from shared_apply_seal import (
    WORK, SharedBundleError, verify_seal, _release_hash, _release_difference_counts,
)
from voice_ipfw_adapter import require_lifecycle_lock
from voice_live_inspect import (
    COMMON_ACTIVE, CHILD_PID, MONITOR_PID, CHILD_EXEC, MONITOR_EXEC,
)

# One existing exact root, two canonical process + kernel syscall readers.
MAX_NATIVE_CENSUS = 131072


class PreviousPhysicalRefused(ValueError):
    """Private fixed refusal, never prints native arguments, Config or PID."""


@dataclass(frozen=True)
class PriorRunningToken:
    pid: int
    started: str
    monitor_pid: int
    monitor_started: str
    argv_sha256: str


@dataclass(frozen=True)
class CandidateEngineOnlyToken:
    """Private engine-only observation before the common supervisor starts."""
    pid: int
    started: str
    argv_sha256: str


@dataclass(frozen=True)
class CompletePriorPreimage:
    generation: str
    root_sha256: str
    previous_generation: str
    old_release_sha256: str
    active_release_sha256: str
    saved_config_base_sha256: str
    resolved_wan_device: str | None
    prior_pid: int
    prior_birth: str
    supervisor_pid: int
    supervisor_birth: str
    original_kernel_argv_sha256: str
    status: str = "ORIGINAL_SCHEMA3_PREPARED_PRIOR_FULL_RUNNING_READ_ONLY"
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    promotion_allowed: bool = False
    stopped_epoch_pending: bool = True
    retired_observer_ack_pending: bool = True
    original_kernel_executable_inode_pending: bool = True
    first_install_native_cold_pending: bool = True
    final_fd9_recheck_required: bool = True


def _full_prior_tree(previous_work: Path, active: Path,
                     owner_uid: int) -> str:
    """Original full bundle seal + same bounded root-private tree hasher.

    This is stronger than the original Status subset comparison. Require
    exactly the same relative names, directories and every file's SHA.
    Do not trust a shell cmp of mutable filename subsets or a GUI manifest.
    """
    seal = verify_seal(previous_work, owner=owner_uid)
    if (type(seal) is not dict or seal.get("schema") != 1 or
            type(seal.get("sha256")) is not dict or
            type(seal["sha256"].get("release")) is not str):
        raise PreviousPhysicalRefused("PREVIOUS_FULL_SEAL_INVALID")
    expected = seal["sha256"]["release"]
    active_digest = _release_hash(active, owner_uid)
    if active_digest != expected:
        # Diagnostic only. Failure to collect metadata never changes the refusal.
        try:
            counts = _release_difference_counts(previous_work / "release", active,
                                                owner_uid, expected, active_digest)
            print("PREVIOUS_TREE_DIAG " + json.dumps(counts, sort_keys=True), file=sys.stderr)
        except (OSError, ValueError, RuntimeError):
            try:
                print("PREVIOUS_TREE_DIAG unavailable", file=sys.stderr)
            except OSError:
                pass
        raise PreviousPhysicalRefused("PREVIOUS_FULL_ACTIVE_TREE_CHANGED")
    return active_digest


def _prepared_prior_tree(record: dict, previous_work: Path, active: Path,
                         owner_uid: int, learning_preview=None) -> tuple[str, str]:
    """Keep the old immutable seal distinct from an ACK-projected live tree.

    Only the original native pre-Config caller supplies the projector. A
    read-only projection is not a locked CAS/Restart witness; the existing
    final locked equality check deliberately continues to refuse this delta.
    """
    from auto_detect_original_lock_handoff import _prepared_preview_scope

    try:
        digest = _full_prior_tree(previous_work, active, owner_uid)
        return digest, digest
    except PreviousPhysicalRefused as exc:
        if (str(exc) != "PREVIOUS_FULL_ACTIVE_TREE_CHANGED" or
                not callable(learning_preview) or not _prepared_preview_scope(record) or
                previous_work.name != record["previous"]["id"]):
            raise
    seal = verify_seal(previous_work, owner=owner_uid)
    observed = _release_hash(active, owner_uid)
    try:
        projected = learning_preview(record)
    except (OSError, ValueError, RuntimeError) as exc:
        raise PreviousPhysicalRefused("PREVIOUS_ACK_TREE_NOT_ATTESTED") from exc
    if (type(projected) is not str or projected != observed or
            verify_seal(previous_work, owner=owner_uid) != seal or
            _release_hash(active, owner_uid) != observed):
        raise PreviousPhysicalRefused("PREVIOUS_ACK_TREE_CHANGED")
    return seal["sha256"]["release"], observed


def _recovery_prior_tree(record: dict, previous_work: Path, active: Path,
                         owner_uid: int) -> str:
    """Read the exact ACK-qualified retired full tree, never arbitrary drift."""
    from shared_apply_operation import _validate_record, _running_auto_retired_projection
    from auto_detect_origin_map import verify_learning_recovery_successor
    _validate_record(record)
    if (not _running_auto_retired_projection(record) or
            previous_work.name != record["previous"]["id"] or owner_uid != os.geteuid()):
        raise PreviousPhysicalRefused("RECOVERY_PRIOR_TREE_SCOPE")
    expected = record["running_auto_origin"]["retired_tree_sha256"]
    projected = verify_learning_recovery_successor(record, previous_work.parent)
    observed = _release_hash(active, owner_uid)
    if (observed != expected or
            verify_learning_recovery_successor(record, previous_work.parent) != projected or
            _release_hash(active, owner_uid) != observed):
        raise PreviousPhysicalRefused("RECOVERY_PRIOR_TREE_CHANGED")
    return observed


def _native_common_process_census(runner, *, supervisor_absent: bool = False) -> tuple:
    """One bounded native census for live and post-ready exited owners."""
    census = _run(runner, ["/bin/ps", "-A", "-ww", "-o", "pid=", "-o", "command="])
    if len(census) > MAX_NATIVE_CENSUS:
        raise PreviousPhysicalRefused("PREVIOUS_CENSUS_OVERSIZE")
    engines, monitors, seen = [], [], set()
    for line in census.splitlines():
        tokens = line.split()
        if not tokens or not tokens[0].isdigit():
            raise PreviousPhysicalRefused("PREVIOUS_CENSUS_INVALID")
        pid = int(tokens[0])
        if pid in seen or (len(tokens) < 2 and pid not in (0, 1)):
            raise PreviousPhysicalRefused("PREVIOUS_CENSUS_INVALID")
        seen.add(pid)
        if len(tokens) < 2:
            continue
        executable = tokens[1]
        if (supervisor_absent and executable in ("daemon:", "daemon", "/usr/sbin/daemon") and
                any(token in (MONITOR_EXEC, "supervisor_loop.sh") or
                    token.startswith((MONITOR_EXEC + "[", "supervisor_loop.sh["))
                    for token in tokens[2:])):
            raise PreviousPhysicalRefused("CANDIDATE_SUPERVISOR_DAEMON_PRESENT")
        if executable == CHILD_EXEC:
            engines.append(pid)
        if executable == MONITOR_EXEC or (
                len(tokens) > 2 and executable == "/bin/sh" and tokens[2] == MONITOR_EXEC):
            monitors.append(pid)
    if not seen:
        raise PreviousPhysicalRefused("PREVIOUS_CENSUS_INVALID")
    return engines, monitors, seen


def _exited_native_callback(child: int, monitor: int, *, child_pidfile: Path,
                            monitor_pidfile: Path, runner=subprocess.run,
                            argv_reader=None) -> tuple:
    """Actual live original monitor pinned to an absent, unreused child."""
    if argv_reader is None:
        argv_reader = _freebsd_argv
    if (type(child) is not int or type(monitor) is not int or
            not 1 < child < (1 << 31) or not 1 < monitor < (1 << 31) or child == monitor):
        raise PreviousPhysicalRefused("EXITED_CALLBACK_PID_INVALID")

    def observe():
        from neutral_schema3_quiescent_preimage import _present
        if _pid(monitor_pidfile, 0) != monitor:
            raise PreviousPhysicalRefused("EXITED_CALLBACK_MONITOR_CHANGED")
        if _present(child_pidfile) and _pid(child_pidfile, 0) != child:
            raise PreviousPhysicalRefused("EXITED_CALLBACK_CHILD_CHANGED")
        birth, shown = _snapshot(runner, monitor)
        argv = argv_reader(monitor)
        if (not _START.fullmatch(birth) or not shown or shown[-1] != str(child) or
                not _exact_common_supervisor_argv(shown, child_pidfile, child) or
                type(argv) is not list or not argv or argv[-1] != str(child) or
                not _exact_common_supervisor_argv(argv, child_pidfile, child)):
            raise PreviousPhysicalRefused("EXITED_CALLBACK_MONITOR_IDENTITY")
        engines, monitors, seen = _native_common_process_census(runner)
        if engines or monitors != [monitor] or child in seen:
            raise PreviousPhysicalRefused("EXITED_CALLBACK_PROCESS_CENSUS")
        return birth, tuple(argv)

    first = observe()
    if observe() != first:
        raise PreviousPhysicalRefused("EXITED_CALLBACK_MONITOR_RACED")
    return first


def _expected_native_child_argv(release: Path, owner_uid: int) -> list[str]:
    original_argv = _secure_bytes(release / "dvtws.args", MAX_ARGS, owner_uid)
    try:
        return [CHILD_EXEC] + original_argv.decode("utf-8").split() + [
            "--sockarg=0x200", "--user=nobody"]
    except (ValueError, UnicodeError):
        raise PreviousPhysicalRefused("PREVIOUS_SEALED_ARGV_INVALID") from None


def _running_native_engine_only(release: Path, *, owner_uid: int,
                                child_pidfile: Path, monitor_pidfile: Path,
                                daemon_pidfile: Path, runner=subprocess.run,
                                argv_reader=None) -> CandidateEngineOnlyToken:
    """Exact candidate child before supervisor creation; read-only rollback scope.

    Never accept a missing/foreign child pidfile, incomplete supervisor
    residue or a second engine. The caller separately attests the text
    vnode, original sealed tree, WAL, Config, Found and IPFW.
    """
    from neutral_schema3_quiescent_preimage import _present
    if argv_reader is None:
        argv_reader = _freebsd_argv

    def observe():
        if _present(monitor_pidfile) or _present(daemon_pidfile):
            raise PreviousPhysicalRefused("CANDIDATE_SUPERVISOR_PIDFILE_PRESENT")
        pid = _pid(child_pidfile, owner_uid)
        birth, shown = _snapshot(runner, pid)
        if (not 1 < pid < (1 << 31) or not _START.fullmatch(birth) or
                not shown or shown[0] != CHILD_EXEC):
            raise PreviousPhysicalRefused("CANDIDATE_ENGINE_IDENTITY_INVALID")
        argv = argv_reader(pid)
        if type(argv) is not list or argv != _expected_native_child_argv(release, owner_uid):
            raise PreviousPhysicalRefused("CANDIDATE_ENGINE_ARGV_MISMATCH")
        engines, monitors, _ = _native_common_process_census(runner, supervisor_absent=True)
        if engines != [pid] or monitors:
            raise PreviousPhysicalRefused("CANDIDATE_ENGINE_ONLY_CENSUS")
        if (not _owner_snapshot(OwnerToken(pid, birth, CHILD_EXEC), runner) or
                _pid(child_pidfile, owner_uid) != pid or
                _present(monitor_pidfile) or _present(daemon_pidfile)):
            raise PreviousPhysicalRefused("CANDIDATE_ENGINE_ONLY_RACED")
        digest = sha256(json.dumps(argv, ensure_ascii=False,
            separators=(",", ":")).encode("utf-8")).hexdigest()
        return CandidateEngineOnlyToken(pid, birth, digest)

    first = observe()
    if observe() != first:
        raise PreviousPhysicalRefused("CANDIDATE_ENGINE_ONLY_RACED")
    return first


def _running_native(previous_release: Path, *,
                    owner_uid: int, child_pidfile: Path,
                    monitor_pidfile: Path,
                    runner=subprocess.run, argv_reader=None) -> PriorRunningToken:
    """Reuse original P2c owner-birth, kernel argv and monitor contracts.

    Does not check old epoch ACK; does not authorize stop/transition.
    """
    if argv_reader is None:
        argv_reader = _freebsd_argv
    pid = _pid(child_pidfile, owner_uid)
    monitor = _pid(monitor_pidfile, owner_uid)
    if pid == monitor:
        raise PreviousPhysicalRefused("PREVIOUS_PROCESS_PID_COLLISION")
    birth, shown = _snapshot(runner, pid)
    monitor_birth, monitor_shown = _snapshot(runner, monitor)
    if (not _START.fullmatch(birth) or
            not _START.fullmatch(monitor_birth) or
            not shown or shown[0] != CHILD_EXEC or
            not _exact_common_supervisor_argv(monitor_shown, child_pidfile, pid)):
        raise PreviousPhysicalRefused("PREVIOUS_PROCESS_IDENTITY_INVALID")
    expected = _expected_native_child_argv(previous_release, owner_uid)
    first = argv_reader(pid)
    if type(first) is not list or first != expected:
        raise PreviousPhysicalRefused("PREVIOUS_KERNEL_ARGV_MISMATCH")
    # Reuse the original full native census rather than trusting pidfile alone.
    engines, monitors, _ = _native_common_process_census(runner)
    if engines != [pid] or monitors != [monitor]:
        raise PreviousPhysicalRefused("PREVIOUS_FOREIGN_PROCESS_CENSUS")
    token = OwnerToken(pid, birth, CHILD_EXEC)
    if (not _owner_snapshot(token, runner) or
            (_pid(child_pidfile, owner_uid),
             _pid(monitor_pidfile, owner_uid)) != (pid, monitor)):
        raise PreviousPhysicalRefused("PREVIOUS_PID_BIRTH_RACED")
    later_birth, later_shown = _snapshot(runner, pid)
    later_monitor_birth, later_monitor_shown = _snapshot(runner, monitor)
    second = argv_reader(pid)
    if (later_birth != birth or later_shown != shown or
            later_monitor_birth != monitor_birth or
            later_monitor_shown != monitor_shown or second != first):
        raise PreviousPhysicalRefused("PREVIOUS_PROCESS_EPOCH_CHANGED")
    digest = sha256(
        json.dumps(first, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return PriorRunningToken(pid, birth, monitor, monitor_birth, digest)


def _attest_previous_physical(*, generation: str,
                             native: NativeParity,
                             effective: EffectiveSnapshot, enabled: bool,
                             parent: Path, journal_root: Path, owner_uid: int,
                             active: Path, child_pidfile: Path,
                             monitor_pidfile: Path,
                             runner=subprocess.run, argv_reader=None,
                             learning_preview=None
                             ) -> CompletePriorPreimage:
    """Read-only original FD9 preimage; never a physical phase grant."""
    try:
        store = SharedApplyOperation(journal_root, owner=owner_uid)
        before = store.read()
        if (type(before) is not dict or
                before.get("phase") != "prepared" or
                type(before.get("manifest")) is not dict or
                before["manifest"].get("schema") not in (1, 2) or
                type(before.get("previous")) is not dict or
                type(before.get("detail")) is not dict or
                before["detail"]["id"] != generation or
                before["previous"]["id"] == generation or
                before["previous"]["candidate"] != before["detail"]["base"]):
            raise PreviousPhysicalRefused("PREVIOUS_ORIGINAL_BOUND_REQUIRED")
        previous = before["previous"]
        prior_work = parent / previous["id"]
        args = dict(generation=generation, native=native, effective=effective,
                    enabled=enabled, parent=parent, journal_root=journal_root,
                    owner_uid=owner_uid)
        saved = _attest_saved_wan(**args)
        if (type(saved) is not SavedWanPreimageReceipt or
                saved.authorization != "NONE" or
                saved.physical_transition_allowed or saved.promotion_allowed or
                saved.generation != generation or
                saved.previous_generation != previous["id"] or
                saved.previous_state != "ready" or
                saved.config_base_sha256 != previous["candidate"]):
            # A stopped old owner requires the existing immutable native
            # epoch/P2c retirement attestation. A missing owner is NOT cold.
            raise PreviousPhysicalRefused("PREVIOUS_RUNNING_OWNER_REQUIRED")
        original_tree = _prepared_prior_tree(before, prior_work, active, owner_uid, learning_preview)
        first = _running_native(
            prior_work / "release", owner_uid=owner_uid,
            child_pidfile=child_pidfile, monitor_pidfile=monitor_pidfile,
            runner=runner, argv_reader=argv_reader)
        if store.read() != before:
            raise PreviousPhysicalRefused("PREVIOUS_ORIGINAL_JOURNAL_RACED")
        saved_again = _attest_saved_wan(**args)
        again_tree = _prepared_prior_tree(before, prior_work, active, owner_uid, learning_preview)
        second = _running_native(
            prior_work / "release", owner_uid=owner_uid,
            child_pidfile=child_pidfile, monitor_pidfile=monitor_pidfile,
            runner=runner, argv_reader=argv_reader)
        if (saved != saved_again or original_tree != again_tree or
                first != second or store.read() != before):
            raise PreviousPhysicalRefused("PREVIOUS_NATIVE_PREIMAGE_CHANGED")
        return CompletePriorPreimage(
            generation=generation, root_sha256=saved.root_sha256,
            previous_generation=previous["id"],
            old_release_sha256=original_tree[0],
            active_release_sha256=again_tree[1],
            saved_config_base_sha256=saved.config_base_sha256,
            resolved_wan_device=saved.verified_wan_device,
            prior_pid=first.pid, prior_birth=first.started,
            supervisor_pid=first.monitor_pid,
            supervisor_birth=first.monitor_started,
            original_kernel_argv_sha256=first.argv_sha256)
    except (PreviousPhysicalRefused, SavedWanPreimageRefused,
            GenerationRefused, SharedOperationError, SharedBundleError,
            OSError, TypeError, KeyError, UnicodeError,
            subprocess.SubprocessError, ValueError):
        raise PreviousPhysicalRefused("PREVIOUS_PHYSICAL_ATTEST_REFUSED") from None


def attest_previous_physical_under_fd9(*, generation: str,
                                      native: NativeParity,
                                      effective: EffectiveSnapshot,
                                      enabled: bool) -> CompletePriorPreimage:
    """Fixed original production paths + existing root lock FD9; no CLI."""
    try:
        require_lifecycle_lock()
    except (OSError, RuntimeError, ValueError):
        raise PreviousPhysicalRefused("PREVIOUS_ORIGINAL_FD9_REQUIRED") from None
    from auto_detect_original_lock_handoff import preview_native_prepared_learning_tree
    return _attest_previous_physical(
        generation=generation, native=native, effective=effective,
        enabled=enabled, parent=WORK, journal_root=DEFAULT_ROOT, owner_uid=0,
        active=COMMON_ACTIVE, child_pidfile=CHILD_PID,
        monitor_pidfile=MONITOR_PID, learning_preview=preview_native_prepared_learning_tree)


def _running_executable_identity(pid: int, expected_sha256: str, *,
                                 executable: Path, runner) -> tuple:
    """Bind FreeBSD's executable TEXT vnode to the exact installed bytes.

    fstat -n -p PID FILE filters by device/inode, not by the process title.
    Require the TEXT row (not merely an open descriptor or mmap), and check
    its numeric vnode fields against an O_NOFOLLOW descriptor of FILE.
    The caller brackets this read with its existing PID/birth/argv checks.
    """
    import re
    import stat

    if (type(pid) is not int or not 1 < pid < (1 << 31) or
            type(expected_sha256) is not str or
            re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None or
            not executable.is_absolute() or executable.resolve() != executable):
        raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_INPUT_INVALID")

    def identity(info):
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or
                info.st_nlink != 1 or info.st_mode & 0o022 or
                not info.st_mode & 0o111 or not 0 < info.st_size <= 128 * 1024 * 1024):
            raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_UNSAFE")
        return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
                info.st_gid, info.st_nlink, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns)

    fd = os.open(executable, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = identity(os.fstat(fd))
        if identity(executable.lstat()) != before:
            raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_PATH_CHANGED")

        def text_vnode():
            raw = _run(runner, ["/usr/bin/fstat", "-n", "-p", str(pid), str(executable)])
            lines = raw.splitlines()
            if not lines or lines[0].split() != [
                    "USER", "CMD", "PID", "FD", "DEV", "INUM", "MODE", "SZ|DV", "R/W", "NAME"]:
                raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_FSTAT_HEADER")
            rows = [line.split() for line in lines[1:]]
            matches = [row for row in rows if len(row) >= 4 and row[3] == "text"]
            if len(matches) != 1:
                raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_TEXT_REQUIRED")
            row = matches[0]
            if (len(row) not in (9, 10) or row[2] != str(pid) or
                    row[-1] != str(executable) or
                    (len(row) == 10 and row[8] != "r") or
                    re.fullmatch(r"(?:0x[0-9a-f]+|0)", row[4]) is None or
                    re.fullmatch(r"[0-9]+", row[5]) is None or
                    re.fullmatch(r"[0-7]+", row[6]) is None or
                    re.fullmatch(r"[0-9]+", row[7]) is None or
                    (int(row[4], 16), int(row[5]), int(row[6], 8), int(row[7])) !=
                    (before[0], before[1], before[2], before[6])):
                raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_TEXT_CHANGED")
            return tuple(row)

        first = text_vnode()
        digest = sha256()
        count = 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            count += len(chunk)
            if count > before[6]:
                raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_SIZE_CHANGED")
            digest.update(chunk)
        if (count != before[6] or digest.hexdigest() != expected_sha256 or
                text_vnode() != first or identity(os.fstat(fd)) != before or
                identity(executable.lstat()) != before):
            raise PreviousPhysicalRefused("BOUND_RUNNING_EXECUTABLE_CHANGED")
        return (*before, expected_sha256)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class LockedRunningPredecessor:
    generation: str
    previous_generation: str
    previous_root_sha256: str
    config_base_sha256: str
    release_sha256: str
    running: PriorRunningToken
    epoch_sha256: str | None
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    executable_identity: tuple | None = None
    managed_preimages: tuple | None = None
    learning_single_edit: LearningSingleEditPreimage | None = None


def attest_bound_running_predecessor_under_fd9(
        record: dict, *, preimage: CompletePriorPreimage,
        config_fd: int, config_digest: str,
        queue_fd: int | None = None,
        learning_cutover: bool = False) -> LockedRunningPredecessor:
    """Recheck the earlier running preimage under the original Config lock.

    Private ordinary PREPARED only. Never call the earlier PHP preflight
    while holding Config; never acquire P2a or grant physical transition.
    Legacy unpinned predecessors remain outside this qualified scope.
    """
    import sys
    from auto_detect_original_lock_handoff import (CONFIG_PATH, assert_inherited_config_fd,
        _prepared_preview_scope, prepared_learning_observation_locked)
    from auto_detect_owner import attest_prepared_ordinary_learning_predecessor
    from auto_detect_minute import inspect_inert_release
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from voice_ipfw_adapter import FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import verify_prior_state

    try:
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(record) is not dict or type(preimage) is not CompletePriorPreimage or
                type(config_fd) is not int or config_fd < 3 or config_fd == 9):
            raise PreviousPhysicalRefused("BOUND_RUNNING_NATIVE_SCOPE_REQUIRED")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
        claimed = (learning_cutover is True and record.get("phase") == "activating" and
                   record.get("running_predecessor", {}).get("schema") == 2)
        if claimed:
            from shared_apply_operation import _validate_running_learning_checkpoint
            _validate_running_learning_checkpoint(record)
        if (store.read() != record or (not claimed and record.get("phase") != "prepared") or
                "found" in record or type(record.get("manifest")) is not dict or
                type(record.get("previous_manifest")) is not dict or
                type(record.get("previous")) is not dict):
            raise PreviousPhysicalRefused("BOUND_RUNNING_PREPARED_REQUIRED")
        detail, prior = record["detail"], record["previous"]
        pin, old_pin = record["manifest"], record["previous_manifest"]
        learning_locked = queue_fd is not None
        if (type(learning_cutover) is not bool or (learning_cutover and (
                learning_locked or pin["schema"] != 2 or old_pin["schema"] != 1 or
                detail["page"] != "strategies" or prior["page"] != "strategies" or
                detail["changed_fields"] != ["hostlist.mode"] or
                detail["base"] == detail["candidate"] or
                type(preimage.resolved_wan_device) is not str))):
            raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_CUTOVER_SCOPE")
        if learning_locked and (type(queue_fd) is not int or queue_fd < 3 or
                queue_fd in (9, config_fd) or not _prepared_preview_scope(record)):
            raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_LOCK_SCOPE")
        if (pin["schema"] not in (1, 2) or old_pin["schema"] not in (1, 2) or
                prior["id"] == detail["id"] or
                config_digest != detail["base"] or config_digest != prior["candidate"] or
                preimage.generation != detail["id"] or
                preimage.previous_generation != prior["id"] or
                preimage.root_sha256 != pin["root_sha256"] or
                preimage.saved_config_base_sha256 != config_digest or
                (preimage.old_release_sha256 != preimage.active_release_sha256 and not learning_locked) or
                preimage.authorization != "NONE" or preimage.physical_transition_allowed or
                preimage.promotion_allowed or preimage.final_fd9_recheck_required is not True):
            raise PreviousPhysicalRefused("BOUND_RUNNING_PREIMAGE_CHANGED")
        expected = PriorRunningToken(
            preimage.prior_pid, preimage.prior_birth, preimage.supervisor_pid,
            preimage.supervisor_birth, preimage.original_kernel_argv_sha256)
        work = WORK / prior["id"]
        release = work / "release"

        def observe():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != record:
                raise PreviousPhysicalRefused("BOUND_RUNNING_JOURNAL_CHANGED")
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
            root = json.loads(_verify_original_pinned_root(
                detail=prior, binding=old_pin, parent=WORK, owner_uid=0))
            service = root["service"]
            learning = old_pin["schema"] == 2
            if (root["schema"] != old_pin["schema"] or root["generation"] != prior["id"] or
                    service["enabled"] is not True or
                    service["target_mode"] not in ("all", "list", "auto") or
                    learning != (service["target_mode"] == "auto")):
                raise PreviousPhysicalRefused("BOUND_RUNNING_PRIOR_MODE_CHANGED")
            if learning_locked:
                with prepared_learning_observation_locked(record, queue_fd=queue_fd,
                                                           config_fd=config_fd) as (acked, _):
                    sealed, tree = _prepared_prior_tree(record, work, COMMON_ACTIVE, 0,
                                                         learning_preview=lambda _: acked)
                    if (sealed != preimage.old_release_sha256 or acked != tree or
                            tree != preimage.active_release_sha256):
                        raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_TREE_CHANGED")
            else:
                tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
            running = _running_native(release, owner_uid=0,
                                      child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
            if tree != preimage.active_release_sha256 or running != expected:
                raise PreviousPhysicalRefused("BOUND_RUNNING_PRIOR_PHYSICAL_CHANGED")
            manifest = shared_release_manifest(release)
            if manifest["rule_base"] != 19000 or manifest["rule_max"] not in (19010, 19099):
                raise PreviousPhysicalRefused("BOUND_RUNNING_KERNEL_SCOPE_INVALID")
            desired = manifest
            if learning_cutover:
                # The old image must still be physically intact and both
                # generations must qualify for the same original transaction.
                # Never turn an interrupted install into permission to stop.
                from neutral_schema3_quiescent_preimage import (
                    _present, _reject_cold_recovery_residue)
                from neutral_schema3_saved_wan_preimage import _native_wan_locked
                successor = WORK / detail["id"] / "release"
                candidate = json.loads(_verify_original_pinned_root(
                    detail=detail, binding=pin, parent=WORK, owner_uid=0))
                if (candidate["schema"] != 2 or candidate["generation"] != detail["id"] or
                        candidate["service"]["enabled"] is not True or
                        candidate["service"]["target_mode"] != "auto" or
                        service["target_mode"] not in ("all", "list")):
                    raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_CANDIDATE_SCOPE")
                _reject_cold_recovery_residue(COMMON_ACTIVE)
                name = COMMON_ACTIVE.name
                if any(_present(path) for path in (
                        COMMON_ACTIVE.parent / ("." + name + ".stage." + detail["id"]),
                        COMMON_ACTIVE.parent / ("." + name + ".old." + detail["id"]),
                        COMMON_ACTIVE.with_name("runtime-v2-backups") / (name + "-" + detail["id"]))):
                    raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_ATOMIC_RESIDUE")
                wan = _native_wan_locked(config_fd)
                if (wan != preimage.resolved_wan_device or
                        any(json.loads(_secure_bytes(item / "voice-plan.json", 1048576, 0))
                            ["capture"]["wan"] != wan for item in (release, successor))):
                    raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_WAN_CHANGED")
                if _run(subprocess.run, ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n":
                    raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_IPFW_POLICY")
                desired = shared_release_manifest(successor)
                if (desired["rule_base"], desired["rule_max"]) != (19000, 19099):
                    raise PreviousPhysicalRefused("BOUND_RUNNING_LEARNING_KERNEL_SCOPE")
            verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), manifest, desired)
            epoch_sha = None
            if learning:
                proof, epoch_sha = attest_prepared_ordinary_learning_predecessor(record, config_fd)
                if (proof.operation_id != prior["id"] or proof.generation != prior["id"] or
                        proof.owner_candidate_sha256 != config_digest or
                        (proof.owner.pid, proof.owner.started) != (running.pid, running.started) or
                        type(epoch_sha) is not str or len(epoch_sha) != 64 or
                        any(c not in "0123456789abcdef" for c in epoch_sha)):
                    raise PreviousPhysicalRefused("BOUND_RUNNING_PRIOR_EPOCH_CHANGED")
            elif inspect_inert_release(release, owner_uid=0) != "inactive":
                raise PreviousPhysicalRefused("BOUND_RUNNING_PRIOR_INERT_REQUIRED")
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != record:
                raise PreviousPhysicalRefused("BOUND_RUNNING_JOURNAL_CHANGED")
            return LockedRunningPredecessor(
                detail["id"], prior["id"], old_pin["root_sha256"], config_digest,
                tree, running, epoch_sha)

        first = observe()
        if observe() != first:
            raise PreviousPhysicalRefused("BOUND_RUNNING_PRIOR_WITNESS_CHANGED")
        return first
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError,
            subprocess.SubprocessError):
        raise PreviousPhysicalRefused("BOUND_RUNNING_PREDECESSOR_REFUSED") from None


@dataclass(frozen=True)
class RunningBoundCutoverReceipt:
    generation: str
    root_sha256: str
    config_base_sha256: str
    release_sha256: str
    backup_sha256: str
    enabled: bool
    running: PriorRunningToken | CandidateEngineOnlyToken | None
    executable_identity: tuple | None
    kernel_state: str


@dataclass(frozen=True)
class DetachedLearningProducerPreimage:
    """Original producer layout before a possible learning cutover; no authority."""
    layout: tuple
    rows: tuple | None


@dataclass(frozen=True)
class LockedRunningLearningPreimage:
    """Keep the physical owner and producer observations together, read-only.

    Do not extend the ordinary LockedRunningPredecessor serialization: it
    is already bound by existing durable proof digests.
    """
    owner: LockedRunningPredecessor
    producer: DetachedLearningProducerPreimage


def _learning_producer_layout(root: Path, queue_fd: int | None) -> tuple:
    """Capture stable identities, not atime, of original producer namespace."""
    def identity(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
                info.st_gid, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)

    def directory(path):
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or
                info.st_mode & 0o022):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_PRODUCER_DIRECTORY")
        return identity(info)

    try:
        root_identity = directory(root)
    except FileNotFoundError:
        if queue_fd is not None:
            raise PreviousPhysicalRefused("RUNNING_LEARNING_PRODUCER_ABSENT") from None
        return ("absent",)
    if queue_fd is None:
        # The existing empty-directory check remains the authority for
        # emptiness. Bracket it with these exact namespace identities.
        return ("empty", root_identity)
    pending = directory(root / "pending")
    held = os.fstat(queue_fd)
    named = (root / "worker.lock").lstat()
    if (not stat.S_ISREG(named.st_mode) or named.st_uid != 0 or
            named.st_nlink != 1 or stat.S_IMODE(named.st_mode) != 0o600 or
            identity(named) != identity(held)):
        raise PreviousPhysicalRefused("RUNNING_LEARNING_PRODUCER_LOCK_CHANGED")
    return ("idle", root_identity, pending, identity(named))


def _attest_running_cutover_producer_locked(record: dict, *, config_fd: int,
                                             queue_fd: int | None,
                                             detached_learning: bool = False) -> tuple | DetachedLearningProducerPreimage | None:
    """Observe the original idle P2a scope; never acquire P2a under FD4.

    The absent/empty layout remains the legacy branch. A pinned idle root
    must use the exact inherited original lock and both original inodes,
    not a recreated empty producer or a retired learning receipt.
    """
    from neutral_schema3_quiescent_preimage import (
        _safe_empty_directory, _verify_idle_producer, PRODUCER_ROOT, EPOCH_ROOT)
    from shared_apply_operation import _running_idle_producer_digest, _running_bound_page_scope, DIGEST
    from auto_detect_post_drop import _original_epoch_queue

    if not _running_bound_page_scope(record) or type(detached_learning) is not bool:
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_IDLE_PAGE_SCOPE")
    claimed = (detached_learning and record.get("phase") == "activating" and
               type(record.get("running_predecessor")) is dict and
               record["running_predecessor"].get("schema") == 2)
    expected_producer = None
    if claimed:
        from shared_apply_operation import _validate_running_learning_checkpoint
        _validate_running_learning_checkpoint(record)
        expected_producer = record["running_predecessor"]["producer"]
        rows = expected_producer["rows"]
        marker = None if rows is None else _running_idle_producer_digest(tuple(tuple(row) for row in rows))
    elif detached_learning:
        # Only PREPARED can use the earlier projected idle observation.
        # ACTIVATING must use the actual durable marker and exact inodes.
        detail, prior = record["detail"], record["previous"]
        if (record.get("phase") != "prepared" or "found" in record or
                record.get("manifest", {}).get("schema") != 2 or
                record.get("previous_manifest", {}).get("schema") != 1 or
                detail.get("page") != "strategies" or prior.get("page") != "strategies" or
                detail.get("changed_fields") != ["hostlist.mode"] or
                detail.get("base") == detail.get("candidate") or
                prior.get("candidate") != detail.get("base") or
                type(record.get("running_predecessor")) is not dict or
                set(record["running_predecessor"]) - {"idle_producer_sha256"}):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_IDLE_PREPARED_SCOPE")
    if not claimed:
        marker = record["running_predecessor"].get("idle_producer_sha256")

    def checked(layout, rows):
        if claimed and json.loads(json.dumps({"layout": layout, "rows": rows})) != expected_producer:
            raise PreviousPhysicalRefused("RUNNING_LEARNING_CLAIM_PRODUCER_CHANGED")
        return DetachedLearningProducerPreimage(layout, rows)

    if marker is None:
        if queue_fd is not None:
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_IDLE_QUEUE_SCOPE")
        layout = _learning_producer_layout(PRODUCER_ROOT, None) if detached_learning else None
        _safe_empty_directory(PRODUCER_ROOT, 0)
        if detached_learning:
            if _learning_producer_layout(PRODUCER_ROOT, None) != layout:
                raise PreviousPhysicalRefused("RUNNING_LEARNING_PRODUCER_LAYOUT_CHANGED")
            return checked(layout, None)
        return None
    if (type(marker) is not str or not DIGEST.fullmatch(marker) or
            type(queue_fd) is not int or queue_fd < 3 or queue_fd in (9, config_fd) or
            record.get("manifest", {}).get("schema") != (2 if detached_learning else 1) or
            record.get("previous_manifest", {}).get("schema") != 1):
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_IDLE_QUEUE_SCOPE")
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_IDLE_ORIGINAL_SCOPE")
    with queue.inherited_exclusive(queue_fd):
        layout = _learning_producer_layout(PRODUCER_ROOT, queue_fd) if detached_learning else None
        idle = _verify_idle_producer(queue, receipts)
        if _running_idle_producer_digest(idle) != marker:
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_IDLE_PIN_CHANGED")
        if detached_learning:
            if _learning_producer_layout(PRODUCER_ROOT, queue_fd) != layout:
                raise PreviousPhysicalRefused("RUNNING_LEARNING_PRODUCER_LAYOUT_CHANGED")
            return checked(layout, idle)
        return idle


def observe_running_learning_history_locked(record: dict, queue_fd: int | None) -> tuple:
    """Use only the original history reader and already borrowed P2a."""
    from auto_detect_epoch_receipts import EpochReceipts
    from auto_detect_learning_gc import observe_completed_learning_history
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, EPOCH_ROOT

    exclude = (record["detail"]["id"], record["previous"]["id"])
    if queue_fd is None:
        return observe_completed_learning_history(
            EpochReceipts(EPOCH_ROOT, owner_uid=0), None, exclude=exclude)
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise PreviousPhysicalRefused("RUNNING_LEARNING_HISTORY_SCOPE")
    with queue.inherited_exclusive(queue_fd):
        return observe_completed_learning_history(receipts, queue, exclude=exclude)


def _learning_child_digest(result: tuple) -> str:
    child, executable = result
    if type(child) is not CandidateEngineOnlyToken or type(executable) is not tuple or not executable:
        raise PreviousPhysicalRefused("RUNNING_LEARNING_D16_CHILD_SCOPE")
    return sha256(json.dumps((child.pid, child.started, child.argv_sha256, executable),
        ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")).hexdigest()


def attest_running_learning_install_locked(record: dict, *, config_fd: int,
                                            witness: str, stage: str,
                                            queue_fd: int | None = None):
    """D15 and private D16 pretraffic: old, quiescent, or restored image.

    No producer creation or launch authority. Old kernel and completed
    epochs remain intact. A live D16 requires a single unsupervised engine
    and the same zero-byte seed. All later physical stages stay fenced.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_minute import inspect_inert_release
    from auto_detect_origin_map import verify_learning_promotion
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_quiescent_preimage import (
        _cold_recovery_trees, _reject_cold_recovery_residue, _present, _zero_processes, DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from neutral_shared_apply_source_gate import _s10_native_bound_engine_readback
    from shared_apply_operation import (_validate_record, _validate_running_learning_checkpoint,
        _config_observation_witness, _running_learning_prepared_pin)
    from voice_ipfw_adapter import FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import verify_prior_state

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd != 3)) or
            type(record) is not dict or record.get("phase") != "activating" or
            record.get("running_predecessor", {}).get("schema") != 2 or
            stage not in ("before", "prelaunch", "restored", "d16-claim",
                          "d16-pretraffic", "d16-seeded", "d16-live", "d16-cleaned",
                          "bootstrap-ready", "bootstrap-pristine")):
        raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _validate_record(record)
    _validate_running_learning_checkpoint(record)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    detail, prior = record["detail"], record["previous"]
    pin, old_pin = record["manifest"], record["previous_manifest"]
    marker = record["running_predecessor"]
    d16 = marker.get("d16", {}).get("state")
    allowed = {None: ("before", "prelaunch", "restored"),
               "claimed": ("d16-claim", "d16-pretraffic", "d16-seeded"),
               "seeded": ("d16-seeded",), "launching": ("d16-seeded", "d16-live"),
               "launched": ("d16-live",), "stopping": ("d16-live", "d16-seeded"),
               "drained": ("d16-seeded",), "cleaning": ("d16-seeded", "d16-cleaned"),
               "cleaned": ("prelaunch", "restored")}
    bootstrap = marker.get("bootstrap")
    if bootstrap is not None:
        boot_state = bootstrap["state"]
        boot_stages = {**allowed, None: ("bootstrap-ready",), "cleaned": ("d16-cleaned",)}
        if ((boot_state == "ready" and (stage not in boot_stages[d16] or queue_fd != 3)) or
                (boot_state == "closing" and (stage != ("d16-cleaned" if d16 == "cleaned" else "bootstrap-ready") or queue_fd != 3)) or
                boot_state == "erasing" or
                (boot_state in ("claimed", "provisioning") and (stage != "bootstrap-pristine" or queue_fd is not None)) or
                (boot_state in ("cancelled", "closed") and (stage not in ("prelaunch", "restored") or queue_fd is not None))):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_BOOTSTRAP_STAGE_SCOPE")
    elif stage not in allowed[d16]:
        raise PreviousPhysicalRefused("RUNNING_LEARNING_D16_STAGE_SCOPE")
    installed = stage not in ("before", "restored")
    old_work, work = WORK / prior["id"], WORK / detail["id"]
    old_release, release = old_work / "release", work / "release"
    name = COMMON_ACTIVE.name
    archived = COMMON_ACTIVE.with_name("runtime-v2-backups") / (name + "-" + detail["id"] + "-aborted-stage")

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_OWNER_CHANGED")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        old_root, root = (json.loads(_verify_original_pinned_root(
            detail=row, binding=binding, parent=WORK, owner_uid=0))
            for row, binding in ((prior, old_pin), (detail, pin)))
        if (old_root["schema"] != 1 or old_root["generation"] != prior["id"] or
                root["schema"] != 2 or root["generation"] != detail["id"] or
                old_root["service"]["enabled"] is not True or root["service"]["enabled"] is not True or
                old_root["service"]["target_mode"] not in ("all", "list") or
                root["service"]["target_mode"] != "auto" or
                inspect_inert_release(old_release, owner_uid=0) != "inactive"):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_MODE")
        verify_learning_promotion(work, detail["candidate"])
        old_seal, seal = verify_seal(old_work, owner=0), verify_seal(work, owner=0)
        old_sha, new_sha = old_seal["sha256"]["release"], seal["sha256"]["release"]
        if (old_sha != marker["release_sha256"] or old_sha == new_sha or
                witness != _config_observation_witness(detail, seal["sha256"]["plan.json"], detail["base"])):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_CONFIG_OR_SEAL")
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        trees = _cold_recovery_trees(COMMON_ACTIVE, detail["id"], old_sha, new_sha,
            phase="activating", restored=not installed, owner_uid=0)
        expected = ((new_sha, None, None, old_sha) if installed else
                    (old_sha, None, None, None))
        if trees != expected or _present(archived):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_TREE")
        if bootstrap is not None:
            from auto_detect_owner import _observe_managed_config_image
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT
            config_image = _observe_managed_config_image(prior, old_pin, config_fd)
            parent = PRODUCER_ROOT.parent.lstat()
            if (config_image[1] != bootstrap["config_raw_sha256"] or
                    list((parent.st_dev, parent.st_ino, parent.st_mode, parent.st_uid, parent.st_gid)) != bootstrap["parent"]):
                raise PreviousPhysicalRefused("RUNNING_LEARNING_BOOTSTRAP_CONFIG_OR_PARENT_CHANGED")
        if bootstrap is not None and bootstrap["state"] == "closed":
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _safe_empty_directory
            layout = _learning_producer_layout(PRODUCER_ROOT, None)
            _safe_empty_directory(PRODUCER_ROOT, 0)
            history = observe_running_learning_history_locked(record, None)
            if (json.loads(json.dumps(layout)) != bootstrap["closed_layout"] or
                    _learning_producer_layout(PRODUCER_ROOT, None) != layout or
                    json.loads(json.dumps(history)) != marker.get("d16", {}).get("history", marker["history"])):
                raise PreviousPhysicalRefused("RUNNING_LEARNING_BOOTSTRAP_CLOSED_CHANGED")
            producer = DetachedLearningProducerPreimage(layout, None)
        elif bootstrap is not None and bootstrap["state"] in ("ready", "closing") and stage in ("bootstrap-ready", "d16-claim"):
            from auto_detect_post_drop import _original_epoch_queue
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, EPOCH_ROOT, _verify_idle_producer
            queue, receipts = _original_epoch_queue()
            if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
                raise PreviousPhysicalRefused("RUNNING_LEARNING_BOOTSTRAP_ORIGINAL_SCOPE")
            with queue.inherited_exclusive(queue_fd):
                parent = PRODUCER_ROOT.parent.lstat()
                layout = _learning_producer_layout(PRODUCER_ROOT, queue_fd)
                rows = _verify_idle_producer(queue, receipts)
                producer = DetachedLearningProducerPreimage(layout, rows)
                if (list((parent.st_dev, parent.st_ino, parent.st_mode, parent.st_uid, parent.st_gid)) != bootstrap["parent"] or
                        json.loads(json.dumps({"layout": layout, "rows": rows})) != bootstrap["producer"] or
                        _learning_producer_layout(PRODUCER_ROOT, queue_fd) != layout):
                    raise PreviousPhysicalRefused("RUNNING_LEARNING_BOOTSTRAP_BASE_CHANGED")
            history = observe_running_learning_history_locked(record, queue_fd)
            if json.loads(json.dumps(history)) != marker["history"]:
                raise PreviousPhysicalRefused("RUNNING_LEARNING_BOOTSTRAP_HISTORY_CHANGED")
        elif stage in ("d16-pretraffic", "d16-seeded", "d16-live", "d16-cleaned") or d16 == "cleaned":
            from auto_detect_post_drop import observe_running_learning_d16_producer_locked
            producer = observe_running_learning_d16_producer_locked(record, queue_fd=queue_fd,
                stage="cleaned" if d16 == "cleaned" else stage[4:])
            history = producer.history
        else:
            producer = _attest_running_cutover_producer_locked(record, config_fd=config_fd,
                queue_fd=queue_fd, detached_learning=True)
            history = observe_running_learning_history_locked(record, queue_fd)
            if json.loads(json.dumps(history)) != marker["history"]:
                raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_HISTORY")
        wan = _native_wan_locked(config_fd)
        if (not isinstance(wan, str) or any(json.loads(_secure_bytes(item / "voice-plan.json",
                1048576, 0))["capture"]["wan"] != wan for item in (old_release, release)) or
                _run(subprocess.run, ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n"):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_WAN_OR_POLICY")
        old_manifest, new_manifest = shared_release_manifest(old_release), shared_release_manifest(release)
        if ((old_manifest["rule_base"], old_manifest["rule_max"]) not in ((19000, 19010), (19000, 19099)) or
                (new_manifest["rule_base"], new_manifest["rule_max"]) != (19000, 19099)):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_KERNEL_SCOPE")
        verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), old_manifest, new_manifest)
        engine = _s10_native_bound_engine_readback()
        if stage == "d16-live":
            process_args = dict(owner_uid=0, child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID,
                                daemon_pidfile=DAEMON_PID)
            child = _running_native_engine_only(release, **process_args)
            text = _running_executable_identity(child.pid, engine["engine_sha256"],
                executable=Path(CHILD_EXEC), runner=subprocess.run)
            result = (child, text)
            if (_running_native_engine_only(release, **process_args) != child or
                    (d16 != "launching" and _learning_child_digest(result) != marker["d16"]["child_sha256"])):
                raise PreviousPhysicalRefused("RUNNING_LEARNING_D16_CHILD_CHANGED")
        elif installed:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            result = RunningBoundCutoverReceipt(detail["id"], pin["root_sha256"], detail["base"],
                new_sha, old_sha, True, None, None, "native-managed-kernel-prior-quiescent")
        else:
            running = _running_native(old_release, owner_uid=0, child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
            executable = _running_executable_identity(running.pid, engine["engine_sha256"],
                executable=Path(CHILD_EXEC), runner=subprocess.run)
            result = LockedRunningPredecessor(detail["id"], prior["id"], old_pin["root_sha256"],
                detail["base"], old_sha, running, None, executable_identity=executable)
            if stage == "before":
                # Pure canonical serialization, not a projected native owner.
                original = {key: value for key, value in record.items() if key != "running_predecessor"}
                actual = _running_learning_prepared_pin({**original, "phase": "prepared"},
                    LockedRunningLearningPreimage(result, producer), history)
                if {**actual, "state": "running-learning-activating"} != marker:
                    raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_PREIMAGE")
            if _running_native(old_release, owner_uid=0, child_pidfile=CHILD_PID,
                               monitor_pidfile=MONITOR_PID) != running:
                raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_PROCESS_CHANGED")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (store.read() != record or _s10_native_bound_engine_readback() != engine or
                (bootstrap is not None and _observe_managed_config_image(prior, old_pin, config_fd) != config_image)):
            raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_WITNESS_CHANGED")
        return result, producer, history, wan, engine

    first = observe()
    if observe() != first:
        raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_WITNESS_CHANGED")
    return first if stage.startswith(("d16-", "bootstrap-")) else first[0]


def native_guard_running_learning_install_shell_locked(operation: str, witness: str, action: str,
                                                        *, config_fd: int = 4,
                                                        queue_fd: int | None = None) -> str:
    """Guard the existing private shell D15 functions with the actual WAL."""
    from shared_apply_operation import OP_ID, DIGEST
    if (type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or action not in ("prepare", "restore")):
        raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_SHELL_SCOPE")
    record = SharedApplyOperation(DEFAULT_ROOT, owner=0).read()
    if type(record) is not dict or record.get("detail", {}).get("id") != operation:
        raise PreviousPhysicalRefused("RUNNING_LEARNING_D15_SHELL_OWNER")
    attest_running_learning_install_locked(record, config_fd=config_fd, witness=witness,
        stage="before" if action == "prepare" else "prelaunch", queue_fd=queue_fd)
    return record["detail"]["candidate"]


def attest_running_bound_cutover_locked(record: dict, *, config_fd: int,
                                        config_digest: str, stage: str,
                                        queue_fd: int | None = None):
    """Ordinary original physical image; never admits a changed Found plan."""
    return _observe_running_bound_cutover_locked(record, config_fd=config_fd,
        config_digest=config_digest, stage=stage, queue_fd=queue_fd,
        found_prelaunch=False)


def _attest_running_found_prelaunch_locked(record: dict, *, config_fd: int,
                                          config_digest: str, queue_fd: int | None = None):
    """Physical half of joined D15→D16 proof, not a launch or CAS permit.

    Only the original destination writer calls this under its held P2
    scope. The writer separately attests the exact preimages, each
    attributed stage and all postimages. Do not reacquire P2 here.
    """
    return _observe_running_bound_cutover_locked(record, config_fd=config_fd,
        config_digest=config_digest, stage="prelaunch", queue_fd=queue_fd,
        found_prelaunch=True)


def _attest_running_found_prepared_locked(record: dict, *, config_fd: int,
                                         config_digest: str, queue_fd: int | None = None,
                                         idle_pin: str | None = None):
    """Observe the old owner before the joined WAL records activation.

    Caller already owns original P2 and verifies the sealed Found preimages.
    Reuse the same native process, executable, tree and IPFW observer.
    This is not a Stop or runtime promotion permission.
    """
    return _observe_running_bound_cutover_locked(record, config_fd=config_fd,
        config_digest=config_digest, stage="prepared", queue_fd=queue_fd,
        found_prelaunch=True, idle_pin=idle_pin)


def _observe_running_bound_cutover_locked(record: dict, *, config_fd: int,
                                          config_digest: str, stage: str,
                                          queue_fd: int | None, found_prelaunch: bool,
                                          idle_pin: str | None = None):
    """Shared original read-only physical observer; no lifecycle authority."""
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_minute import inspect_inert_release
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_quiescent_preimage import (
        _zero_processes, _present, _reject_cold_recovery_residue, DAEMON_PID)
    from neutral_shared_apply_source_gate import _s10_native_bound_engine_readback
    from shared_apply_operation import (
        _validate_record, _validate_running_predecessor, _running_predecessor_pin)
    from voice_ipfw_adapter import FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import (
        verify_prior_state, verify_staged_state, plan_postcommit_cleanup, VoiceFirewallError)
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _attest_managed_unchanged_found_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK

    found_prepared = found_prelaunch is True and stage == "prepared"
    found_intact = found_prelaunch is True and stage == "rollback-intact"
    found_quiescent = found_prelaunch is True and stage == "rollback-quiescent"
    found_restored = found_prelaunch is True and stage == "rollback-restored"
    found_staged = found_prelaunch is True and stage == "staged"
    found_candidate_rollback = found_prelaunch is True and stage == "rollback-candidate"
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            type(record) is not dict or
            ("running_predecessor" in record) != (not found_prepared) or
            (not found_prepared and record["running_predecessor"].get("schema") != 1) or
            type(found_prelaunch) is not bool or ("found" in record) != found_prelaunch or
            (found_prelaunch and stage not in ("prepared", "prelaunch", "rollback-intact",
                                               "rollback-quiescent", "rollback-restored", "staged", "rollback-candidate",
                                               "saved", "final")) or
            (not found_prelaunch and stage in ("rollback-intact", "rollback-quiescent",
                                                "rollback-restored", "rollback-candidate")) or
            (not found_prepared and (stage == "prepared" or idle_pin is not None)) or
            stage not in ("prepared", "before", "prelaunch", "staged", "restored", "saved", "final",
                          "rollback-intact", "rollback-quiescent", "rollback-restored", "rollback-candidate") or
            record.get("phase") not in {
                "prepared": ("prepared",),
                "rollback-intact": ("activating", "found-restoring"),
                "rollback-restored": ("found-restoring",),
                "rollback-candidate": ("found-files-written", "found-config-saving"),
                "rollback-quiescent": ("activating", "found-files-writing", "found-files-written",
                                       "found-config-saving", "found-restoring"),
                "before": ("activating",),
                "prelaunch": (("activating", "found-files-writing", "found-files-written")
                              if found_prelaunch else ("activating",)),
                "restored": ("activating", "activated"),
                "staged": (("found-files-written", "found-config-saving") if found_prelaunch
                           else ("activating", "activated")),
                "saved": (("found-config-saved",) if found_prelaunch else ("config-saved",)),
                "final": (("found-config-saved",) if found_prelaunch else ("config-saved",)),
            }[stage]):
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if found_prepared:
        _validate_record(record)
        if (set(record) != {"schema", "phase", "detail", "previous", "manifest",
                            "previous_manifest", "found"} or
                record["manifest"]["schema"] != 1 or record["previous_manifest"]["schema"] != 1 or
                record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
                record["found"].get("runtime_mode") != "1" or
                ((record["detail"]["base"] == record["detail"]["candidate"]) !=
                 (record["detail"]["changed_fields"] == []))):
            raise PreviousPhysicalRefused("RUNNING_FOUND_PREPARED_SCOPE")
        producer_scope = {**record, "running_predecessor": (
            {} if idle_pin is None else {"idle_producer_sha256": idle_pin})}
    else:
        _validate_running_predecessor(record)
        if found_prelaunch and stage in ("prelaunch", "staged", "saved", "final"):
            claimed = record["running_predecessor"].get("found_launch_claimed") is True
            if claimed != (stage != "prelaunch"):
                raise PreviousPhysicalRefused("RUNNING_FOUND_LAUNCH_CLAIM_SCOPE")
        if found_candidate_rollback and record["running_predecessor"].get("found_launch_claimed") is not True:
            raise PreviousPhysicalRefused("RUNNING_FOUND_LAUNCH_CLAIM_SCOPE")
        if found_quiescent or found_restored or found_staged or found_candidate_rollback or (found_prelaunch and stage in ("saved", "final")):
            # These observations prove only the physical half.
            # The caller must attest the corresponding file identities under P2.
            _validate_record(record)
        if found_intact:
            # This route proves the original owner is still intact, not
            # an owner that was relaunched after Stop. The caller must
            # separately attest every untouched Found preimage under P2.
            _validate_record(record)
            if (record["found"].get("stages") or record["found"].get("restoring") or
                    "post" in record["found"]):
                raise PreviousPhysicalRefused("RUNNING_FOUND_INTACT_FILE_STAGE")
        producer_scope = record
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    detail, prior = record["detail"], record["previous"]
    pin, old_pin = record["manifest"], record["previous_manifest"]
    if (found_prelaunch and record["phase"] == "found-config-saving" and
            stage in ("rollback-candidate", "rollback-quiescent") and
            detail["base"] == detail["candidate"]):
        raise PreviousPhysicalRefused("RUNNING_FOUND_CONFIG_IMAGE_AMBIGUOUS")
    allowed = (detail["candidate"],) if stage in ("saved", "final") else (
        (detail["base"], detail["candidate"]) if stage == "staged" and
        record["phase"] == "activated" else
        (detail["candidate"],) if found_prelaunch and stage == "staged" and
        record["phase"] == "found-config-saving" else (detail["base"],))
    if store.read() != record or config_digest not in allowed:
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_OWNER_REQUIRED")
    old_work, work = WORK / prior["id"], WORK / detail["id"]
    old_release, release = old_work / "release", work / "release"
    name = COMMON_ACTIVE.name
    backup = COMMON_ACTIVE.with_name("runtime-v2-backups") / (name + "-" + detail["id"])
    parked = COMMON_ACTIVE.parent / ("." + name + ".old." + detail["id"])
    pending = COMMON_ACTIVE.parent / ("." + name + ".stage." + detail["id"])

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_OWNER_CHANGED")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        old_root = json.loads(_verify_original_pinned_root(
            detail=prior, binding=old_pin, parent=WORK, owner_uid=0))
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=pin, parent=WORK, owner_uid=0))
        enabled = root["service"]["enabled"]
        # Use the module-level seal verifier for BOTH changed and unchanged
        # Config: an import inside this branch would shadow it in observe().
        if detail["base"] == detail["candidate"]:
            if (detail["changed_fields"] != [] or enabled is not True or
                    (not found_prelaunch and
                     verify_seal(work, owner=0)["sha256"]["release"] !=
                     verify_seal(old_work, owner=0)["sha256"]["release"])):
                raise PreviousPhysicalRefused("RUNNING_CUTOVER_UNCHANGED_RESTART_SCOPE")
        if (type(enabled) is not bool or old_root["service"]["enabled"] is not True or
                (found_prelaunch and enabled is not True) or
                old_root["service"]["target_mode"] not in ("all", "list") or
                root["service"]["target_mode"] not in ("all", "list") or
                (detail["page"] == "voice" and (enabled is not True or
                    root["service"]["target_mode"] != old_root["service"]["target_mode"])) or
                inspect_inert_release(old_release, owner_uid=0) != "inactive" or
                inspect_inert_release(release, owner_uid=0) != "inactive"):
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_INERT_REQUIRED")
        # Original P2a is inherited, never acquired under Config.
        idle = _attest_running_cutover_producer_locked(producer_scope, config_fd=config_fd,
                                                       queue_fd=queue_fd)
        if not found_prelaunch:
            with exclusive_destination_lock(AUTO_LOCK, 0):
                _attest_managed_unchanged_found_locked(work, verify_seal(work, owner=0), 0)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        if _present(parked) or _present(pending):
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_ATOMIC_RESIDUE")
        engine = _s10_native_bound_engine_readback()
        old_manifest = shared_release_manifest(old_release)
        new_manifest = shared_release_manifest(release) if enabled else {
            "rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}}
        if any((m["rule_base"], m["rule_max"]) != (19000, 19099)
               for m in (old_manifest, new_manifest)):
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_KERNEL_SCOPE")
        reader = FreeBSDIPFWAdapter(19000, 19099)
        if stage in ("prelaunch", "staged", "saved", "final", "rollback-quiescent", "rollback-candidate"):
            tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
            old_tree = _full_prior_tree(old_work, backup, 0)
            if old_tree != record["running_predecessor"]["release_sha256"]:
                raise PreviousPhysicalRefused("RUNNING_CUTOVER_BACKUP_CHANGED")
            if stage in ("prelaunch", "rollback-quiescent"):
                if (enabled is not True or detail["page"] != "strategies" or
                        prior["page"] != "strategies"):
                    raise PreviousPhysicalRefused("RUNNING_CUTOVER_PRELAUNCH_SCOPE")
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                # D17 has not staged anything yet. Include the candidate's
                # table names in the prior-state verification so a foreign
                # future table cannot become authorized by this receipt.
                verify_prior_state(reader, old_manifest, new_manifest)
            elif found_candidate_rollback:
                # Only one of the original complete kernel images is
                # sufficient. A damaged/partial image is not cleanup authority.
                try:
                    verify_prior_state(reader, old_manifest, new_manifest)
                    rollback_kernel = "native-managed-kernel-prior"
                except VoiceFirewallError:
                    verify_staged_state(reader, old_manifest, new_manifest)
                    rollback_kernel = "native-managed-kernel-staged"
            elif stage == "staged":
                verify_staged_state(reader, old_manifest, new_manifest)
            elif stage == "saved":
                plan_postcommit_cleanup(reader, old_manifest, new_manifest)
            else:
                verify_prior_state(reader, new_manifest, new_manifest)
            running = executable = None
            if found_candidate_rollback and not any(_present(path) for path in
                    (CHILD_PID, MONITOR_PID, DAEMON_PID)):
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            elif (found_candidate_rollback and _present(CHILD_PID) and
                    not _present(MONITOR_PID) and not _present(DAEMON_PID)):
                running = _running_native_engine_only(release, owner_uid=0,
                    child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID, daemon_pidfile=DAEMON_PID)
                executable = _running_executable_identity(running.pid, engine["engine_sha256"],
                    executable=Path(CHILD_EXEC), runner=subprocess.run)
            elif stage not in ("prelaunch", "rollback-quiescent"):
                if enabled:
                    running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                              monitor_pidfile=MONITOR_PID)
                    executable = _running_executable_identity(running.pid, engine["engine_sha256"],
                        executable=Path(CHILD_EXEC), runner=subprocess.run)
                else:
                    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            result = RunningBoundCutoverReceipt(detail["id"], pin["root_sha256"],
                detail["base"], tree, old_tree, enabled, running, executable,
                {"prelaunch": "native-managed-kernel-prior-quiescent",
                 "rollback-quiescent": "native-managed-kernel-prior-quiescent",
                 "staged": "native-managed-kernel-staged",
                 "saved": "native-managed-kernel-saved",
                 "final": "native-managed-kernel-final",
                 "rollback-candidate": rollback_kernel if found_candidate_rollback else None}[stage])
        else:
            if _present(backup):
                raise PreviousPhysicalRefused("RUNNING_CUTOVER_BACKUP_RESIDUE")
            tree = _full_prior_tree(old_work, COMMON_ACTIVE, 0)
            running = _running_native(old_release, owner_uid=0, child_pidfile=CHILD_PID,
                                      monitor_pidfile=MONITOR_PID)
            executable = _running_executable_identity(running.pid, engine["engine_sha256"],
                executable=Path(CHILD_EXEC), runner=subprocess.run)
            verify_prior_state(reader, old_manifest,
                               new_manifest if found_prepared or found_intact or found_restored
                               else old_manifest)
            result = LockedRunningPredecessor(detail["id"], prior["id"],
                old_pin["root_sha256"], config_digest, tree, running, None,
                executable_identity=executable)
            if found_prepared:
                # Independently validate the full typed proof before the
                # original writer can pin it. No marker is persisted here.
                _running_predecessor_pin(record, result, idle_producer=idle)
            elif (tree != record["running_predecessor"]["release_sha256"] or
                    (stage in ("before", "rollback-intact") and
                     _running_predecessor_pin(record, result, idle_producer=idle) !=
                     record["running_predecessor"])):
                raise PreviousPhysicalRefused("RUNNING_CUTOVER_PREIMAGE_CHANGED")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (store.read() != record or _s10_native_bound_engine_readback() != engine or
                _attest_running_cutover_producer_locked(producer_scope, config_fd=config_fd,
                    queue_fd=queue_fd) != idle):
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_WITNESS_CHANGED")
        return (result, idle) if found_prepared else result

    first = observe()
    if observe() != first:
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_WITNESS_CHANGED")
    return first


def native_guard_running_bound_shell_locked(operation: str, candidate: str,
                                            mode: str, *, config_fd: int = 4,
                                            queue_fd: int | None = None) -> None:
    """Reattest the exact durable RUNNING checkpoint before original Stop."""
    from shared_apply_operation import OP_ID, DIGEST
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    if (type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(candidate) is not str or not DIGEST.fullmatch(candidate) or mode not in ("0", "1")):
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_SHELL_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            "running_predecessor" not in record or
            record["detail"]["id"] != operation or record["detail"]["candidate"] != candidate):
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_SHELL_OWNER")
    root = json.loads(_verify_original_pinned_root(detail=record["detail"],
        binding=record["manifest"], parent=WORK, owner_uid=0))
    if root["service"]["enabled"] is not (mode == "1"):
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_SHELL_MODE")
    if _run(subprocess.run, ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n":
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_IPFW_POLICY")
    def before():
        return attest_running_bound_cutover_locked(record, config_fd=config_fd,
            config_digest=record["detail"]["base"], stage="before",
            **({} if queue_fd is None else {"queue_fd": queue_fd}))

    if mode == "1" and "general.waninterface" in record["detail"]["changed_fields"]:
        from neutral_schema3_quiescent_preimage import _running_inert_changed_wan_locked
        # Preserve rollback eligibility of the exact OLD selected interface.
        # Independently resolve the sealed NEW Config; no second Config lock
        # or read of an uncommitted dropdown. Both capture pins must agree.
        first = before()
        prior = record["previous"]["id"]
        old_capture = json.loads(_secure_bytes(WORK / prior / "release" / "voice-plan.json",
                                              1048576, 0))["capture"]
        new_capture = json.loads(_secure_bytes(WORK / operation / "release" / "voice-plan.json",
                                              1048576, 0))["capture"]
        old_wan = _native_wan_locked(config_fd)
        new_wan = _running_inert_changed_wan_locked(record, config_fd=config_fd)
        if (old_wan != old_capture["wan"] or new_wan != new_capture["wan"] or
                _native_wan_locked(config_fd) != old_wan or
                _running_inert_changed_wan_locked(record, config_fd=config_fd) != new_wan or
                before() != first):
            raise PreviousPhysicalRefused("RUNNING_CUTOVER_WAN_CHANGED")
    else:
        if mode == "1":
            capture = json.loads(_secure_bytes(WORK / operation / "release" / "voice-plan.json",
                                              1048576, 0))["capture"]
            if _native_wan_locked(config_fd) != capture["wan"]:
                raise PreviousPhysicalRefused("RUNNING_CUTOVER_WAN_CHANGED")
        before()
    if store.read() != record:
        raise PreviousPhysicalRefused("RUNNING_CUTOVER_SHELL_OWNER")


@dataclass(frozen=True)
class FinalBoundRuntimeReceipt:
    generation: str
    root_sha256: str
    config_sha256: str
    release_sha256: str
    running: PriorRunningToken | None
    epoch_sha256: str | None
    kernel_state: str
    pretraffic_sha256: str | None = None
    retired_ready_sha256: str | None = None
    idle_producer: tuple | None = None
    authorization: str = "NONE"
    physical_transition_allowed: bool = False


def attest_bound_candidate_final_under_fd9(record: dict, *, config_fd: int,
                                           config_digest: str, enabled: bool,
                                           runtime_mode: str,
                                           retired_ready_sha256: str | None = None,
                                           queue_fd: int | None = None,
                                           expected_idle_producer: tuple | None = None) -> FinalBoundRuntimeReceipt:
    """Final installed candidate proof, not a phase writer or activation permit.

    The original Config owner supplies its fresh saved digest while holding
    inherited FD4; no nested PHP or queue acquisition. FD9 excludes the
    minute owner. Require the exact final kernel, never verify-cleanup or
    a staged rollback state. Learning requires the real finalized epoch
    and its current original producer inodes; appends do not change identity.
    """
    import pwd
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_epoch_receipts import EpochReceipts, _canonical
    from auto_detect_owner import attest_learning_epoch_finalizing_generation
    from auto_detect_storage import ROOT as PRODUCER, ENGINE_USER, FILE_MODE, _secure
    from auto_detect_queue import DurableInbox
    from auto_detect_minute import inspect_inert_release
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_quiescent_preimage import (
        _zero_processes, _empty_kernel, _safe_empty_directory, DAEMON_PID,
        _verify_retired_history, _verify_idle_producer)
    from auto_detect_post_drop import _original_epoch_queue, _qualified_learning_sources
    from voice_ipfw_adapter import FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import verify_prior_state

    try:
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(record) is not dict or type(config_fd) is not int or
                config_fd < 3 or config_fd == 9 or type(enabled) is not bool or
                runtime_mode not in ("0", "1") or (runtime_mode == "1" and not enabled)):
            raise PreviousPhysicalRefused("BOUND_FINAL_NATIVE_SCOPE_REQUIRED")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
        if store.read() != record or type(record.get("manifest")) is not dict:
            raise PreviousPhysicalRefused("BOUND_FINAL_OWNER_REQUIRED")
        detail, pin = record["detail"], record["manifest"]
        learning = pin["schema"] == 2
        retired = record.get("previous_manifest", {}).get("schema") == 2
        needs_queue = retired or expected_idle_producer is not None
        if (retired != (retired_ready_sha256 is not None) or
                (learning and expected_idle_producer is not None) or
                (retired and not learning and expected_idle_producer is None) or
                (needs_queue and (type(queue_fd) is not int or queue_fd < 3 or
                                  queue_fd in (9, config_fd))) or
                (not needs_queue and queue_fd is not None)):
            raise PreviousPhysicalRefused("BOUND_FINAL_RETIRED_QUEUE_REQUIRED")
        stopped_found = (
            record["phase"] == "found-config-saved" and pin["schema"] == 1 and
            record.get("previous_manifest", {}).get("schema") in (1, 2) and
            record.get("found", {}).get("runtime_mode") == "0" and
            not enabled and runtime_mode == "0")
        if (pin["schema"] not in (1, 2) or config_digest != detail["candidate"] or
                (not stopped_found and
                 record["phase"] != ("epoch-finalizing" if learning else "config-saved")) or
                (learning and runtime_mode != "1") or
                ("found" in record and record["found"].get("runtime_mode") != runtime_mode) or
                ("found" not in record and enabled != (runtime_mode == "1"))):
            raise PreviousPhysicalRefused("BOUND_FINAL_PHASE_CONFIG_MISMATCH")
        work = WORK / detail["id"]
        release = work / "release"

        def observe():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != record:
                raise PreviousPhysicalRefused("BOUND_FINAL_OWNER_CHANGED")
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
            root = json.loads(_verify_original_pinned_root(
                detail=detail, binding=pin, parent=WORK, owner_uid=0))
            service = root["service"]
            if (root["schema"] != pin["schema"] or root["generation"] != detail["id"] or
                    service["enabled"] is not enabled or
                    service["target_mode"] not in ("all", "list", "auto") or
                    learning != (service["target_mode"] == "auto" and enabled)):
                raise PreviousPhysicalRefused("BOUND_FINAL_ROOT_MODE_CHANGED")
            tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
            process = epoch_digest = pretraffic_digest = idle = None
            if expected_idle_producer is not None:
                queue, receipts = _original_epoch_queue()
                with queue.inherited_exclusive(queue_fd):
                    if retired:
                        _verify_retired_history(record, queue, receipts, retired_ready_sha256)
                    idle = _verify_idle_producer(queue, receipts)
                    if idle != expected_idle_producer:
                        raise PreviousPhysicalRefused("BOUND_FINAL_IDLE_PRODUCER_CHANGED")
            elif not learning:
                _safe_empty_directory(PRODUCER, 0)
            if runtime_mode == "1":
                process = _running_native(release, owner_uid=0,
                                          child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
                manifest = shared_release_manifest(release)
                if manifest["rule_base"] != 19000 or manifest["rule_max"] not in (19010, 19099):
                    raise PreviousPhysicalRefused("BOUND_FINAL_KERNEL_SCOPE_INVALID")
                # Even a sealed legacy-width release must have no residual
                # rules anywhere in the existing allocated 19000..19099 scope.
                verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), manifest, manifest)
                kernel = "native-managed-kernel-final"
                if learning:
                    proof = attest_learning_epoch_finalizing_generation(detail["id"])
                    if (proof.operation_id != detail["id"] or proof.generation != detail["id"] or
                            proof.owner_candidate_sha256 != config_digest or
                            (proof.owner.pid, proof.owner.started) != (process.pid, process.started)):
                        raise PreviousPhysicalRefused("BOUND_FINAL_LEARNING_OWNER_CHANGED")
                    epoch = EpochReceipts(owner_uid=0).verify_learning_stopped_epoch(
                        proof, workspace=work)
                    if retired:
                        _, names = _qualified_learning_sources(proof.learning, PRODUCER)
                        queue, receipts = _original_epoch_queue(names)
                        with queue.inherited_exclusive(queue_fd):
                            _verify_retired_history(record, queue, receipts, retired_ready_sha256)
                    gid = pwd.getpwnam(ENGINE_USER).pw_gid
                    queue = DurableInbox(PRODUCER, owner_uid=0, writer_gid=gid)
                    queue._verify()  # read-only, FD9 excludes original minute ingress
                    _safe_empty_directory(queue.pending, 0)
                    for row in epoch["files"]:
                        info = _secure(PRODUCER / row["name"], directory=False,
                                       uid=0, gid=gid, mode=FILE_MODE, links=1)
                        if (info.st_dev, info.st_ino, info.st_nlink) != (
                                row["device"], row["inode"], row["nlink"]):
                            raise PreviousPhysicalRefused("BOUND_FINAL_LEARNING_INODE_CHANGED")
                    epoch_digest = sha256(_canonical(epoch)).hexdigest()
                    pretraffic_digest = epoch["pretraffic_sha256"]
                elif inspect_inert_release(release, owner_uid=0) != "inactive":
                    raise PreviousPhysicalRefused("BOUND_FINAL_INERT_RELEASE_REQUIRED")
            else:
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                if inspect_inert_release(release, owner_uid=0) != "inactive":
                    raise PreviousPhysicalRefused("BOUND_FINAL_INERT_RELEASE_REQUIRED")
                kernel = _empty_kernel(release)
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != record:
                raise PreviousPhysicalRefused("BOUND_FINAL_OWNER_CHANGED")
            return FinalBoundRuntimeReceipt(detail["id"], pin["root_sha256"], config_digest,
                                            tree, process, epoch_digest, kernel, pretraffic_digest,
                                            retired_ready_sha256, idle)

        first = observe()
        if observe() != first:
            raise PreviousPhysicalRefused("BOUND_FINAL_PHYSICAL_WITNESS_CHANGED")
        return first
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError,
            subprocess.SubprocessError):
        raise PreviousPhysicalRefused("BOUND_FINAL_PHYSICAL_ATTEST_REFUSED") from None
