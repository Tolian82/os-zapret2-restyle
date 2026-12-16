#!/usr/bin/env python3
"""#1052: one short original configd minute, using the existing P2a/P2k8p owner.

Ordinary release: inert. Qualified native schema-2 RUNNING generation:
one original queue -> locked OPNsense Config/P1 -> durable v2 checkpoint/ACK.
Neither this entry nor its source tests install cron or launch/stop dvtws2.
"""
from __future__ import annotations

import os
import json
from pathlib import Path
import stat
import sys

from auto_detect_owner import (
    MAP_NAME, MAX_ARGS, GenerationProof, GenerationRefused,
    _secure_bytes, attest_running_generation, attest_stopped_generation,
    attest_retiring_predecessor,
    LearningGenerationProof, attest_learning_running_generation, PendingAutoLearningScope,
)
from auto_detect_storage import RAW_PATH, DEBUG_PATH
from auto_detect_original_lock_handoff import (
    run_native_original_v2_cycle_once, OriginalLockRefused,
)
from auto_detect_epoch_receipts import EpochReceipts, ReceiptRefused
from auto_detect_original_v2_source import qualified_current_source
from auto_detect_queue import DurableInbox
from auto_detect_storage import ROOT as QUEUE_ROOT, ENGINE_USER
from voice_live_inspect import COMMON_ACTIVE
from voice_ipfw_adapter import require_lifecycle_lock


class MinuteRefused(RuntimeError):
    """Do not modify/acknowledge any raw or durable pending event."""


def _entry_present(path: Path) -> bool:
    """Include dangling symlinks, which Path.exists() alone would miss."""
    return path.exists() or path.is_symlink()


def _safe_directory(path: Path, uid: int) -> None:
    try:
        parent = path.parent.lstat()
        entry = path.lstat()
    except OSError as exc:
        raise MinuteRefused('native_release_directory_unavailable') from exc
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != uid or
            parent.st_mode & 0o022 or not stat.S_ISDIR(entry.st_mode) or
            entry.st_uid != uid or entry.st_mode & 0o022):
        raise MinuteRefused('unsafe_original_release_directory')


def inspect_inert_release(active: Path, *, owner_uid: int) -> str:
    """Read the original release; never create a root, lock or inbox.

    This result is only permission to do NOTHING; it is not a worker owner,
    schema-2 approval or a readiness signal for native recording.
    """
    if (not isinstance(active, Path) or not active.is_absolute() or
            type(owner_uid) is not int or owner_uid < 0):
        raise MinuteRefused('invalid_original_release_reference')
    if not _entry_present(active):
        return 'inactive'
    _safe_directory(active, owner_uid)
    args = active / 'dvtws.args'
    generation = active / MAP_NAME
    if not _entry_present(args):
        if _entry_present(generation):
            raise MinuteRefused('orphan_native_generation')
        return 'inactive'
    try:
        raw = _secure_bytes(args, MAX_ARGS, owner_uid)
        tokens = raw.decode('utf-8').split()
    except (OSError, ValueError, UnicodeError, TypeError) as exc:
        raise MinuteRefused('untrusted_original_native_argv') from exc
    if not tokens or not tokens[0].startswith('--port=') or '\x00' in raw.decode('utf-8'):
        raise MinuteRefused('invalid_original_native_argv')
    # A native auto argv is NOT a sufficient authority. Callers must next
    # obtain a real terminal original P2c owner and the same P2a/Config path.
    # This inspector is deliberately *only* the unchanged inert classifier.
    if any(token.startswith('--hostlist-auto') for token in tokens):
        raise MinuteRefused('native_observer_worker_ack_not_authorized')
    if _entry_present(generation):
        raise MinuteRefused('unexpected_native_generation_without_observer')
    return 'inactive'


def native_minute_once(args: list[str]) -> int:
    """The only exposed configd entry, never an ad-hoc standalone worker."""
    if args:
        return 64
    if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
        print('auto-detect-minute-refused=native-root-only', file=sys.stderr)
        return 69
    try:
        # No native queue, Config/P1 or engine process evidence may be
        # accessed by configd outside the sole original held FD9. The
        # service wrapper owns it; no second lock is taken here.
        require_lifecycle_lock()
        # Reuse the original P2k8j read-only refusal for malformed release,
        # dangling generation, foreign auto knob and normal inactive start.
        try:
            state = inspect_inert_release(COMMON_ACTIVE, owner_uid=0)
        except MinuteRefused as exc:
            if str(exc) != 'native_observer_worker_ack_not_authorized':
                raise
            # Only the canonical committed shared owner and exact running
            # native argv can turn the refusal into a qualified worker.
            # A forged map, a stale process, and preview-only generation
            # all fail BEFORE P2a queue/Config/target access.
            mapping = json.loads(_secure_bytes(COMMON_ACTIVE / MAP_NAME, 1048576, 0))
            learning = mapping.get("schema") == 3
            proof = (attest_learning_running_generation() if learning
                     else attest_running_generation())
            if learning:
                if (not isinstance(proof, LearningGenerationProof) or
                        proof.operation_id != proof.generation or
                        any(Path(path).parent != QUEUE_ROOT for _, _, path in proof.learning)):
                    raise MinuteRefused('unqualified_original_learning_generation')
                changed = run_native_original_v2_cycle_once(learning=True)
                if type(changed) is not bool:
                    raise MinuteRefused('original_learning_completion_not_boolean')
                print('auto-detect-minute=' + ('processed' if changed else 'idle'))
                return 0
            if (not isinstance(proof, GenerationProof) or
                    proof.operation_id != proof.generation or
                    proof.raw_path != str(RAW_PATH) or
                    proof.debug_path != str(DEBUG_PATH) or
                    proof.owner.pid <= 1):
                raise MinuteRefused('unqualified_original_running_generation')
            # This is the already established ONE queue -> PHP Config-held
            # model/P1 -> v2 checkpoint -> durable P2a ACK. No alternative
            # parser, Config writer, worker, delay or process action.
            changed = run_native_original_v2_cycle_once()
            if type(changed) is not bool:
                raise MinuteRefused('original_v2_completion_not_boolean')
            print('auto-detect-minute=' + ('processed' if changed else 'idle'))
            return 0
        if state != 'inactive':
            raise MinuteRefused('unqualified_worker_state')
    except (MinuteRefused, OriginalLockRefused, GenerationRefused,
            OSError, ValueError, TypeError, RuntimeError) as exc:
        # No private argv/Config/hostname/FD gets logged. Fail closed:
        # the original pending and queue are left to their durable owner.
        print('auto-detect-minute-refused=' + type(exc).__name__, file=sys.stderr)
        return 69
    print('auto-detect-minute=inactive')
    return 0



def native_retire_preflight() -> int:
    """Original FD9's last running-owner epoch proof BEFORE explicit Stop."""
    if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
        return 69
    try:
        require_lifecycle_lock()
        # The existing original P2c attesters have DIFFERENT schema2 and
        # schema3 receipts. A learning generation must never be interpreted
        # as a single-observer raw source during explicit Stop preflight.
        mapping = json.loads(_secure_bytes(COMMON_ACTIVE / MAP_NAME, 1048576, 0))
        if type(mapping) is not dict or type(mapping.get("schema")) is not int:
            raise MinuteRefused("retirement_original_schema_unqualified")
        schema = mapping["schema"]
        if schema not in (2, 3):
            raise MinuteRefused("retirement_original_schema_unsupported")
        import pwd
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        if gid <= 0:
            raise MinuteRefused("invalid_original_engine_gid")
        queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        if schema == 3:
            # The native running owner, full original generation map and
            # immutable pretraffic/epoch are independently re-attested under
            # the SAME FD9 and queue lock. No native file is rotated, ACKed
            # or removed. A distinct receipt deliberately does NOT authorize
            # the old schema2 post-Stop/Boot handoff.
            from auto_detect_cursor_chain import CursorChain
            from shared_apply_seal import WORK
            proof = attest_learning_running_generation()
            if (not isinstance(proof, LearningGenerationProof) or
                    proof.operation_id != proof.generation or
                    any(Path(path).parent != QUEUE_ROOT
                        for _, _, path in proof.learning)):
                raise MinuteRefused("unqualified_learning_stop_owner")
            with queue.exclusive():
                chain = CursorChain(receipts, queue)
                chain.learning_epoch(proof, WORK / proof.operation_id)
                if attest_learning_running_generation() != proof:
                    raise MinuteRefused("learning_owner_changed_before_stop")
            print('auto-detect-retire=original-learning-running-attested')
            return 0
        proof = attest_running_generation()
        with queue.exclusive():
            qualified_current_source(proof, queue)
            drifted = receipts.verify_stop_only_epoch(
                proof, queue, attest=attest_running_generation)
            if drifted:
                # Stop is an explicit operator action. Do not block stopping
                # a genuinely owned engine on ps wall-time drift. Never
                # change epoch.json or grant minute/ACK from this exception.
                print('auto-detect-retire-warning=owner-birth-clock-drift',
                      file=sys.stderr)
            if attest_running_generation() != proof:
                raise MinuteRefused("old_owner_changed_before_stop")
        print('auto-detect-retire=original-running-attested')
        return 0
    except (MinuteRefused, OriginalLockRefused, GenerationRefused,
            ReceiptRefused, OSError, ValueError, RuntimeError, KeyError) as exc:
        print('auto-detect-retire-refused=' + type(exc).__name__, file=sys.stderr)
        return 69


# Refusal diagnostics are not authorization: only source-defined constant codes
# may leave the original FD9 retirement worker. Never print a raw exception.
_SAFE_LEARNING_RETIRE_GUARDS = frozenset((
    "stopped_original_fd9_owner_required",
    "stopped_original_root_required",
    "stopped_learning_source_changed",
    "stopped_learning_source_fd_not_drained",
    "stopped_learning_source_fd_busy",
    "stopped_learning_source_fd_unknown",
    "stopped_learning_unacknowledged_source",
    "stopped_learning_final_tip_untrusted",
    "stopped_learning_native_stream_unretired",
    "stopped_learning_foreign_producer_entry",
    "stopped_learning_corrupt_terminal_intent",
    "stopped_learning_terminal_plan_changed",
    "stopped_learning_terminal_cursor_not_ack",
    "stopped_learning_orphan_terminal_ready",
    "stopped_learning_legacy_inbox_not_empty",
    "stopped_learning_terminal_bytes_not_acked",
    "stopped_learning_owner_changed_before_terminal",
    "stopped_learning_new_debug_not_empty",
    "stopped_learning_native_archive_alias",
    "stopped_learning_debug_temp_alias",
    "stopped_learning_original_source_missing",
    "stopped_learning_original_owner_changed",
    "stopped_learning_cross_device_archive",
    "stopped_learning_debug_replacement_missing",
    "stopped_learning_debug_not_replaced",
    "stopped_learning_debug_old_inode_reused",
    "stopped_learning_native_not_retired",
    "stopped_learning_owner_changed_after_rename",
    "stopped_learning_unconsumed_debug_temporary",
    "stopped_learning_foreign_archive_entry",
    "stopped_learning_original_inbox_changed",
    "stopped_learning_old_native_name_remains",
    "stopped_learning_new_debug_missing",
    "stopped_learning_owner_changed_before_ready",
    "stopped_learning_ready_drift",
))


def learning_retirement_guard(exc: BaseException) -> str | None:
    from auto_detect_learning_retirement import LearningRetirementRefused
    if type(exc) is not LearningRetirementRefused:
        return None
    reason = str(exc)
    return reason if reason in _SAFE_LEARNING_RETIRE_GUARDS else "unknown"


# Failure attribution, NOT a permission: expose ONLY literal source-defined
# OriginalLockRefused categories from the original FD9/P2a/Config bridge.
# Child stderr/stdout, Config, domain and dynamic exception text stay private.
_SAFE_ORIGINAL_LOCK_GUARDS = frozenset((
    "invalid_original_config_fd",
    "unsafe_original_config_inode",
    "original_config_unlocked",
    "foreign_config_open_description",
    "original_config_lock_unavailable",
    "invalid_original_pending_cycle",
    "original_pending_missing",
    "original_config_child_deadline",
    "original_config_owner_unavailable",
    "original_config_child_rc69",
    "original_config_child_refused",
    "original_config_child_receipt_unavailable",
    "invalid_original_owner_result",
    "unqualified_original_owner_result",
    "original_v2_queue_config_owner_required",
    "missing_original_open_cursor_folder",
    "missing_pending_identity_not_proven",
    "missing_pending_without_original_checkpoint",
    "original_post_unlink_ack_not_durable",
    "original_v2_intent_or_owner_changed",
    "original_owner_changed_after_config_child",
    "original_physical_ack_not_durable",
    "original_v2_transaction_or_ack_unavailable",
    "original_native_fd9_required",
    "original_native_fd9_not_held",
    "original_writer_gid_not_qualified",
    "stopped_learning_requires_original_mode",
    "learning_minute_cannot_be_retired_raw",
    "original_native_v2_source_unavailable",
    "oversized_original_model",
    "original_native_fd9_and_model_required",
    "unqualified_original_writer_gid",
    "original_pending_not_in_queue",
    "learning_original_generation_changed_in_child",
    "original_v2_checkpoint_not_authorization",
))


def original_lock_guard(exc: BaseException) -> str | None:
    if type(exc) is not OriginalLockRefused:
        return None
    reason = str(exc)
    return reason if reason in _SAFE_ORIGINAL_LOCK_GUARDS else "unknown"


def native_retire_once(*, terminal_only: bool = False,
                       acked_terminal: bool = False,
                       _pending_auto_scope: PendingAutoLearningScope | None = None) -> int:
    """One old-owner post-Stop Config/P1/ACK, never a cron restart gate.

    Caller must have removed the single old engine and original monitor.
    Existing immutable pretraffic/epoch + journal remain the only old-owner
    identity. No old PID is treated as a new engine or live signal target.
    """
    if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
        return 69
    try:
        require_lifecycle_lock()
        if acked_terminal and not terminal_only:
            raise MinuteRefused("retirement_acked_terminal_requires_terminal_only")
        if _pending_auto_scope is not None and (
                type(_pending_auto_scope) is not PendingAutoLearningScope or
                terminal_only or acked_terminal):
            raise MinuteRefused("pending_auto_retirement_mode_refused")
        # The original post-Stop command has ONE owner, ONE FD9 and ONE
        # PHP Config/P1 completion. Native schema3 may use the very same
        # transaction for actual stopped N/debug events, but it must never
        # claim terminal retirement until the N-source inode replacement
        # and Boot-ready receipt are fully implemented.
        mapping_path = COMMON_ACTIVE / MAP_NAME
        if _entry_present(mapping_path):
            mapping = json.loads(_secure_bytes(mapping_path, 1048576, 0))
            if (type(mapping) is not dict or
                    type(mapping.get("schema")) is not int or
                    mapping["schema"] not in (2, 3)):
                raise MinuteRefused("retirement_original_schema_unqualified")
            if mapping["schema"] == 3:
                from auto_detect_owner import attest_learning_stopped_generation
                attest = (attest_learning_stopped_generation if _pending_auto_scope is None
                          else _pending_auto_scope.require_empty_ipfw)
                stopped_proof = attest()
                if (not isinstance(stopped_proof, LearningGenerationProof) or
                        stopped_proof.operation_id != stopped_proof.generation):
                    raise MinuteRefused("retirement_original_learning_owner_unqualified")
                from auto_detect_learning_retirement import retired_learning_stopped
                from auto_detect_fd import probe_stopped_learning_pending_fd
                from functools import partial
                inspect = (probe_stopped_learning_pending_fd if _pending_auto_scope is None
                           else partial(probe_stopped_learning_pending_fd,
                                        _pending_auto_scope=_pending_auto_scope))
                from shared_apply_seal import WORK
                import pwd
                gid = pwd.getpwnam(ENGINE_USER).pw_gid
                if gid <= 0:
                    raise MinuteRefused("retirement_original_learning_gid_unqualified")
                queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
                receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
                if terminal_only or _pending_auto_scope is not None:
                    # Cold archive-only or exact pending cleanup path may not initialize a missing
                    # original P2a lock or an epoch.
                    info = (QUEUE_ROOT / "worker.lock").lstat()
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or
                            info.st_gid != 0 or stat.S_IMODE(info.st_mode) != 0o600 or
                            info.st_nlink != 1):
                        raise MinuteRefused("retirement_original_existing_lock_required")
                with (queue.exclusive(existing_only=True)
                      if terminal_only or _pending_auto_scope is not None else queue.exclusive()):
                    folder = receipts._generation(
                        stopped_proof.generation, create=False)
                    # An immutable terminal intent may have been published
                    # before a power loss. NEVER parse a now-missing old N
                    # through the ordinary source/P1 worker again.
                    recovering = ((folder / "learning-retirement" /
                                   "intent.json").exists() or
                                  (folder / "learning-retirement" /
                                   "intent.json").is_symlink())
                    if acked_terminal and not recovering:
                        # No open/unsealed slot, pending ACK or debug cut
                        # may enter this path. The original terminal plan
                        # itself then checks exact ACK offsets/digests and
                        # drained original inodes before publishing intent.
                        from auto_detect_learning_retirement import _tip
                        _tip(receipts, queue, stopped_proof,
                             WORK / stopped_proof.generation, repair=False)
                    if recovering or acked_terminal:
                        finished = retired_learning_stopped(
                            receipts, queue, stopped_proof,
                            WORK / stopped_proof.generation,
                            attest=attest, inspect=inspect,
                            repair=True)
                        if not finished or (_pending_auto_scope is not None and attest() != stopped_proof):
                            raise MinuteRefused("retirement_original_learning_incomplete")
                        print("auto-detect-retire=idle")
                        return 0
                    if terminal_only:
                        raise MinuteRefused("retirement_original_terminal_intent_required")
                scope = ({} if _pending_auto_scope is None else
                         {"_pending_auto_scope": _pending_auto_scope})
                processed = run_native_original_v2_cycle_once(
                    learning=True, stopped_learning=True, **scope)
                if (type(processed) is not bool or attest() != stopped_proof):
                    raise MinuteRefused("retirement_original_learning_owner_raced")
                if processed:
                    print("auto-detect-retire=processed")
                    return 0
                # Terminal N/debug retirement is permitted only after the
                # SAME dynamic native cursor tip has zero open/partial WAL,
                # every byte is ACKed, and every old inode is P2b DRAINED.
                with (queue.exclusive(existing_only=True) if _pending_auto_scope is not None
                      else queue.exclusive()):
                    finished = retired_learning_stopped(
                        receipts, queue, stopped_proof,
                        WORK / stopped_proof.generation,
                        attest=attest, inspect=inspect,
                        repair=True)
                    if not finished or (_pending_auto_scope is not None and attest() != stopped_proof):
                        raise MinuteRefused("retirement_original_learning_incomplete")
                print("auto-detect-retire=idle")
                return 0
        if terminal_only or _pending_auto_scope is not None:
            raise MinuteRefused("retirement_original_terminal_schema3_required")
        proof = attest_stopped_generation()
        if not isinstance(proof, GenerationProof):
            raise MinuteRefused('missing_old_generation_proof')
        import pwd
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        if gid <= 0:
            raise MinuteRefused('invalid_stopped_writer_gid')
        queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        # A crash AFTER the one durable retirement plan but BEFORE all
        # pathname renames must finish those renames FIRST; never run the
        # original pending preparer over a half-retired source tree.
        with queue.exclusive():
            folder, _ = receipts._epoch(proof)
            retirement_exists = ((folder / 'retired.json').exists() or
                                 (folder / 'retired.json').is_symlink())
            if retirement_exists:
                receipts.retire_stopped(proof, queue,
                                        attest=attest_stopped_generation)
                if not receipts.verify_retired(proof, queue):
                    raise MinuteRefused('old_retirement_incomplete')
                print('auto-detect-retire=idle')
                return 0
        changed = run_native_original_v2_cycle_once(retired=True)
        if type(changed) is not bool or attest_stopped_generation() != proof:
            raise MinuteRefused('old_generation_changed_during_retirement')
        if changed:
            print('auto-detect-retire=processed')
            return 0
        # Native raw is now empty, every original pending was ACKed, and
        # there are no old open cursor intents. Move the exact old inodes
        # into their existing epoch and provision only fresh empty paths.
        with queue.exclusive():
            receipts.retire_stopped(proof, queue,
                                    attest=attest_stopped_generation)
            if not receipts.verify_retired(proof, queue):
                raise MinuteRefused('old_retirement_incomplete')
        print('auto-detect-retire=idle')
        return 0
    except (MinuteRefused, OriginalLockRefused, GenerationRefused,
            ReceiptRefused, OSError, ValueError, RuntimeError, KeyError) as exc:
        guard = learning_retirement_guard(exc)
        if guard is not None:
            print('auto-detect-retire-guard=' + guard, file=sys.stderr)
        original_guard = original_lock_guard(exc)
        if original_guard is not None:
            print('auto-detect-retire-original-guard=' + original_guard,
                  file=sys.stderr)
        print('auto-detect-retire-refused=' + type(exc).__name__, file=sys.stderr)
        return 69



def native_retired_ready(*, queue_fd: int | None = None,
                         _pending_auto_scope: PendingAutoLearningScope | None = None) -> int:
    """Pure read-only old-epoch retirement proof before replacing ACTIVE_DIR.

    Both terminal committed and one prepared/activating *predecessor* are
    allowed, but no LIVE old or NEW engine, and no source mutation.
    The activation caller can borrow its original P2a open description.
    """
    if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
        return 69
    fd_refusals = set()
    try:
        require_lifecycle_lock()
        if _pending_auto_scope is not None and (
                type(_pending_auto_scope) is not PendingAutoLearningScope or queue_fd is not None):
            raise MinuteRefused("pending_auto_retired_ready_scope_refused")
        if queue_fd is not None and (type(queue_fd) is not int or queue_fd < 3 or queue_fd in (4, 9)):
            raise MinuteRefused("invalid_retired_ready_queue_fd")
        mapping_path = COMMON_ACTIVE / MAP_NAME
        if _entry_present(mapping_path):
            mapping = json.loads(_secure_bytes(mapping_path, 1048576, 0))
            if (type(mapping) is not dict or
                    type(mapping.get("schema")) is not int or
                    mapping["schema"] not in (2, 3)):
                raise MinuteRefused("retired_ready_unknown_original_schema")
            if mapping["schema"] == 3:
                from auto_detect_owner import attest_retiring_learning_predecessor
                from auto_detect_learning_retirement import retired_learning_stopped
                from auto_detect_fd import probe_retiring_learning_pending_fd
                from shared_apply_seal import WORK
                import pwd
                gid = pwd.getpwnam(ENGINE_USER).pw_gid
                if gid <= 0:
                    raise MinuteRefused("retired_ready_learning_gid_unqualified")
                retired_scope = None
                retired_record = None
                if queue_fd is not None:
                    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_RECOVERY_PHASES,
                        AUTO_REMOVE_COLD_PHASES)
                    current = SharedApplyOperation(owner=0).read()
                    if type(current) is dict and current["phase"] in AUTO_REMOVE_COLD_PHASES:
                        from neutral_schema3_quiescent_preimage import native_auto_remove_cold_retired_ready
                        native_auto_remove_cold_retired_ready(queue_fd=queue_fd)
                        print("auto-detect-retire=ready")
                        return 0
                    if type(current) is dict and current["phase"] in AUTO_REMOVE_RECOVERY_PHASES:
                        from neutral_schema3_quiescent_preimage import native_auto_remove_recovery_retired_ready
                        native_auto_remove_recovery_retired_ready(queue_fd=queue_fd)
                        print("auto-detect-retire=ready")
                        return 0
                    if type(current) is dict and "running_auto_origin" in current:
                        from auto_detect_owner import RetiredRunningAutoScope
                        if queue_fd != 3:
                            raise MinuteRefused("retired_running_auto_original_queue_required")
                        retired_scope = RetiredRunningAutoScope.from_record(current, activating=True)
                        retired_record = current
                attest = (retired_scope.require_empty_ipfw if retired_scope is not None else
                          attest_retiring_learning_predecessor if _pending_auto_scope is None
                          else _pending_auto_scope.require_empty_ipfw)
                proof = attest()
                workspace = WORK / proof.generation
                queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
                receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
                lock = (queue.exclusive(existing_only=True) if _pending_auto_scope is not None else
                        queue.exclusive() if queue_fd is None else queue.inherited_exclusive(queue_fd))
                with lock:
                    if queue_fd is not None:
                        from neutral_schema3_previous_physical import _full_prior_tree, _recovery_prior_tree
                        def prior_tree():
                            if retired_record is not None:
                                return _recovery_prior_tree(retired_record, workspace, COMMON_ACTIVE, 0)
                            return _full_prior_tree(workspace, COMMON_ACTIVE, 0)
                        tree = prior_tree()
                    def inspect_retired(*args, **kwargs):
                        if retired_scope is not None:
                            from auto_detect_fd import _probe_original_inode
                            return _probe_original_inode(*args, **kwargs,
                                attest_owner=lambda: attest().owner == proof.owner,
                                refusal=fd_refusals.add)
                        if _pending_auto_scope is not None:
                            from auto_detect_fd import probe_stopped_learning_pending_fd
                            return probe_stopped_learning_pending_fd(
                                *args, **kwargs, _pending_auto_scope=_pending_auto_scope)
                        return probe_retiring_learning_pending_fd(
                            *args, **kwargs, refusal=fd_refusals.add)
                    if (not retired_learning_stopped(
                            receipts, queue, proof, workspace,
                            attest=attest, inspect=inspect_retired,
                            repair=False) or attest() != proof):
                        raise MinuteRefused("retired_ready_learning_not_terminal")
                    if retired_record is not None:
                        from neutral_schema3_quiescent_preimage import (
                            EPOCH_ROOT, _retired_ready_digest, _verify_retired_history,
                            _verify_idle_producer)
                        marker = retired_record["running_auto_origin"]
                        ready = _retired_ready_digest(EPOCH_ROOT, proof.generation, 0)
                        _verify_retired_history(retired_record, queue, receipts, ready)
                        if (ready != marker["retired_ready_sha256"] or
                                _verify_idle_producer(queue, receipts) != tuple(tuple(row) for row in marker["idle_producer"]) or
                                _retired_ready_digest(EPOCH_ROOT, proof.generation, 0) != ready or
                                retired_scope.read_record() != retired_record or attest() != proof):
                            raise MinuteRefused("retired_running_auto_pretraffic_changed")
                    if queue_fd is not None and prior_tree() != tree:
                        raise MinuteRefused("retired_ready_learning_tree_changed")
                if _pending_auto_scope is not None:
                    # Do not nest the original P2a lock. Reuse the full
                    # ACK/Found projection only after the retirement lock exits.
                    from shared_apply_operation import _native_bound_terminal_acked_tree
                    _native_bound_terminal_acked_tree(
                        proof.generation, proof.owner_candidate_sha256,
                        workspace, COMMON_ACTIVE, 0,
                        _pending_auto_scope=_pending_auto_scope)
                    if attest() != proof:
                        raise MinuteRefused("pending_auto_retired_ready_owner_raced")
                print("auto-detect-retire=ready")
                return 0
        if _pending_auto_scope is not None:
            raise MinuteRefused("pending_auto_retired_ready_schema3_required")
        if queue_fd is not None:
            raise MinuteRefused("inherited_queue_requires_retired_learning_owner")
        previous = attest_retiring_predecessor()
        import pwd
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        if gid <= 0:
            raise MinuteRefused('invalid_retired_engine_gid')
        queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        with queue.exclusive():
            if (not receipts.verify_retired(previous, queue) or
                    attest_retiring_predecessor() != previous):
                raise MinuteRefused('old_original_retirement_not_complete')
        print('auto-detect-retire=ready')
        return 0
    except (MinuteRefused, OriginalLockRefused, GenerationRefused,
            ReceiptRefused, OSError, ValueError, RuntimeError, KeyError) as exc:
        # Reuse the existing fixed-code allowlist even when configd does
        # not inherit the disposable runner environment.
        for code in sorted(fd_refusals & {"fd-open", "fd-inode-pre", "fd-group", "fd-owner-pre", "fd-owner-post", "fd-census-rc", "fd-census-stderr", "fd-census-size", "fd-census-empty", "fd-census-header", "fd-census-row", "fd-census-identity", "fd-inode-post", "fd-path-post", "fd-timeout", "fd-exception", "fd-busy"}):
            print("auto-detect-retire-fd=" + code, file=sys.stderr)
        guard = learning_retirement_guard(exc)
        if guard is not None:
            print('auto-detect-retire-guard=' + guard, file=sys.stderr)
        print('auto-detect-retire-refused=' + type(exc).__name__, file=sys.stderr)
        if os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1":
            node = exc
            for depth in range(3):
                if node is None:
                    break
                reason = str(node)
                if (not reason or len(reason) > 80 or
                        any(not (c.isascii() and (c.isalnum() or c == "_")) for c in reason)):
                    reason = "REDACTED"
                print(f"S11_RETIRE_CAUSE={depth}:{type(node).__name__}:{reason}",
                      file=sys.stderr, flush=True)
                node = node.__cause__
        return 69


if __name__ == '__main__':
    args = sys.argv[1:]
    if args == ['--pre-retire']:
        raise SystemExit(native_retire_preflight())
    if args == ['--retire-once']:
        raise SystemExit(native_retire_once())
    if args == ['--retire-terminal-only']:
        raise SystemExit(native_retire_once(terminal_only=True))
    if args == ['--retire-acked-terminal']:
        raise SystemExit(native_retire_once(terminal_only=True, acked_terminal=True))
    if args == ['--retired-ready']:
        raise SystemExit(native_retired_ready())
    if args == ['--retired-ready', '--inherited-queue']:
        raise SystemExit(native_retired_ready(queue_fd=3))
    raise SystemExit(native_minute_once(args))
