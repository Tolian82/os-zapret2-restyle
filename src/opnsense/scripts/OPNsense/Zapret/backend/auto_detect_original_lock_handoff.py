#!/usr/bin/env python3
"""#1052 P2k8p: single original P2a -> PHP Config-held P1 -> v2 ACK.

The same ORIGINAL queue open-file description survives PHP/Python inheritance.
The original native Config::lock owns the only Model snapshot and root P1.
Legacy one-intent Config/ACK functions are REMOVED, not left dormant.
No second worker/Config writer, second lifecycle lock or old-generation replay.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from auto_detect_queue import DurableInbox, QueueSafetyError
from auto_detect_storage import ROOT as QUEUE_ROOT
from auto_detect_destination_commit import DestinationCommit, DestinationRefused
from auto_detect_fd import (probe_pending_fd, probe_stopped_pending_fd,
                            probe_stopped_learning_pending_fd)
from auto_detect_owner import (GenerationProof, PendingAutoLearningScope,
                               attest_running_generation, attest_stopped_generation)
from auto_detect_epoch_receipts import EpochReceipts, ReceiptRefused
from auto_detect_gui_hostlist import AUTO_HOSTLIST, AUTO_LOCK
from auto_detect_owned_sources import OWNED_ROOT
from auto_detect_cursor_chain import CursorChain, CursorChainRefused, _checkpoint
from auto_detect_original_v2_prepare import (prepare_original_v2_locked,
                                             OriginalV2PrepareRefused)
from auto_detect_original_v2_model import (commit_with_original_v2_model,
                                           V2OriginalConfigRefused)
from auto_detect_original_v2_source import qualified_current_source

PENDING_NAME = re.compile(r'[0-9a-f]{32}-[0-9a-f]{32}\.txt\Z')

PHP_CONFIG = Path('/usr/local/opnsense/scripts/OPNsense/Zapret/auto_detect_config_snapshot.php')
CONFIG_PATH = Path('/conf/config.xml')


class OriginalLockRefused(RuntimeError):
    """Refuse the batch without deleting pending or exposing domain content."""


# The only extra information on an original failure is a bounded type,
# source location and fixed reason for ONE disposable native CI VM.
# It cannot authorize Config, process ownership, ACK or any file mutation.
_S13_CI_KEYS = (
    ("GITHUB_ACTIONS", "true"),
    ("ZAPRET2_NATIVE_BUILD_CI", "1"),
    ("ZAPRET2_STAGE2_REAL_CLEAN_INSTALL", "1"),
    # Original service_action() deliberately STRIPS schema3 test/traffic
    # authorization flags. Diagnosis must never reintroduce them.
    ("ZAPRET2_S13_C3_TYPED_DIAGNOSTIC", "1"),
)
_S13_CHILD_MARKER = re.compile(
    rb"S13C3PHPFAIL:(?:v2|cursor|original|queue|receipt|destination|"
    rb"runtime|value|os|type|key|unknown):"
    rb"(?:v2|cursor|bridge|queue|receipt|destination|owner|history|fd|unknown):"
    rb"[0-9]{1,5}:[a-z_]{3,85}\n\Z"
)


def _s13_ci_diag_enabled() -> bool:
    # Mode 1: legacy CI-only per-phase extra lstat observations.
    # Mode 2: ONLY classify the two already-read original checkpoint
    # snapshots; never probe metadata between phases. Neither mode grants
    # P1, Config, ACK, process, IPFW or any write authority.
    return (sys.platform.startswith("freebsd") and os.geteuid() == 0 and
            all(os.environ.get(k) == v for k, v in _S13_CI_KEYS[:-1]) and
            os.environ.get("ZAPRET2_S13_C3_TYPED_DIAGNOSTIC") in ("1", "2"))


def _s13_ci_child_failure(exc: BaseException) -> str | None:
    if not _s13_ci_diag_enabled():
        return None
    kinds = {
        "V2OriginalConfigRefused": "v2",
        "CursorChainRefused": "cursor",
        "OriginalLockRefused": "original",
        "QueueSafetyError": "queue",
        "ReceiptRefused": "receipt",
        "DestinationRefused": "destination",
        "RuntimeError": "runtime",
        "ValueError": "value",
        "OSError": "os",
        "TypeError": "type",
        "KeyError": "key",
    }
    kind = kinds.get(type(exc).__name__, "unknown")
    sources = {
        "auto_detect_original_v2_model.py": "v2",
        "auto_detect_cursor_chain.py": "cursor",
        "auto_detect_original_lock_handoff.py": "bridge",
        "auto_detect_queue.py": "queue",
        "auto_detect_epoch_receipts.py": "receipt",
        "auto_detect_destination_commit.py": "destination",
        "auto_detect_owner.py": "owner",
        "auto_detect_original_history.py": "history",
        "auto_detect_fd.py": "fd",
    }
    location, line = "unknown", 0
    trace = exc.__traceback__
    while trace is not None:
        tag = sources.get(Path(trace.tb_frame.f_code.co_filename).name)
        if tag is not None and 0 < trace.tb_lineno <= 99999:
            location, line = tag, trace.tb_lineno
        trace = trace.tb_next
    value = str(exc)
    fixed_prefixes = ("learning_", "original_", "native_", "cursor_", "unsafe_",
                      "stopped_", "destination_", "invalid_", "untrusted_",
                      "writer_", "foreign_", "missing_", "old_", "queue_")
    reason = (value if len(value) <= 85 and
              re.fullmatch("[a-z_]{3,85}", value) and
              value.startswith(fixed_prefixes) else "unclassified")
    return f"S13C3PY:{kind}:{location}:{line}:{reason}\n"


def assert_inherited_config_fd(fd: int, path: Path, *, owner_uid: int | None = 0) -> None:
    """Prove same original locked Config inode/open description, not a token."""
    if (type(fd) is not int or fd < 3 or not Path(path).is_absolute() or
            (owner_uid is None and Path(path) != CONFIG_PATH)):
        # The original OPNsense Config is allowed a *non-root* native
        # uid only at its one hard-coded Config path, never any test path
        # or worker directory. OPNsense itself supplied the descriptor.
        raise OriginalLockRefused('invalid_original_config_fd')
    try:
        path = Path(path)
        named = path.lstat()
        held = os.fstat(fd)
        parent = path.parent.lstat()
        # OPNsense 26.7 native Config and /conf are *not* necessarily owned
        # by UID 0 (actual guest ownership can be UID 789, root group).
        # Distinguish its original Config-file owner from the separately
        # root-only queue. Never hard-code an appliance-specific UID.
        if owner_uid is None:
            valid_owner = (named.st_uid == held.st_uid == parent.st_uid and
                           named.st_gid == held.st_gid == parent.st_gid == 0)
        else:
            valid_owner = (named.st_uid == held.st_uid == parent.st_uid
                           == owner_uid)
        if (not stat.S_ISDIR(parent.st_mode) or
                parent.st_mode & 0o022 or
                not stat.S_ISREG(named.st_mode) or
                not stat.S_ISREG(held.st_mode) or
                not valid_owner or
                named.st_nlink != 1 or held.st_nlink != 1 or
                named.st_mode & 0o022 or
                (held.st_dev, held.st_ino) != (named.st_dev, named.st_ino) or
                stat.S_IMODE(held.st_mode) != stat.S_IMODE(named.st_mode)):
            raise OriginalLockRefused('unsafe_original_config_inode')
        separate = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(separate, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                fcntl.flock(separate, fcntl.LOCK_UN)
                raise OriginalLockRefused('original_config_unlocked')
        finally:
            os.close(separate)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OriginalLockRefused('foreign_config_open_description') from None
    except OSError as exc:
        raise OriginalLockRefused('original_config_lock_unavailable') from exc


@contextmanager
def inherited_original_locks(queue: DurableInbox, queue_fd: int, config_fd: int,
                             config_path: Path, *, owner_uid: int = 0):
    """Adopt existing original locks in queue -> Config -> GUI order."""
    with queue.inherited_exclusive(queue_fd):
        # Queue/inbox/pending remain strictly ROOT-owned. Only the fixed
        # original OPNsense Config path may use its native Config account:
        # its file, descriptor and parent must share a UID and root GID.
        config_owner = None if Path(config_path) == CONFIG_PATH else owner_uid
        assert_inherited_config_fd(config_fd, config_path, owner_uid=config_owner)
        yield
        assert_inherited_config_fd(config_fd, config_path, owner_uid=config_owner)


def _original_completion_locked(queue: DurableInbox, pending: Path, *,
                                php_bin: str, php_script: Path,
                                timeout: int, retired: bool = False,
                                learning: bool = False,
                                stopped_learning: bool = False,
                                preview_stop: bool = False,
                                running_preview: str = "",
                                _pending_auto_scope: PendingAutoLearningScope | None = None) -> dict:
    """One genuine PHP Config-held completion while ORIGINAL queue FD is held.

    The caller owns queue.exclusive(); this function MUST NOT take a second
    flock or return an ACK permission. The existing PHP and child still verify
    both original inherited queue and Config open-file descriptions.
    """
    if (not isinstance(queue, DurableInbox) or not queue._held or
            not isinstance(pending, Path) or pending.parent != queue.pending or
            not (re.fullmatch(r"[0-9a-f]{32}", pending.name) if learning
                 else PENDING_NAME.fullmatch(pending.name)) or
            (learning and retired) or
            (stopped_learning and (retired or not learning)) or
            type(preview_stop) is not bool or (preview_stop and not stopped_learning) or
            type(running_preview) is not str or
            running_preview not in ("", "locked", "detached", "prepared", "stop-partial", "stop-exited") or
            (running_preview and (not learning or retired or stopped_learning or
                                  preview_stop or _pending_auto_scope is not None)) or
            (_pending_auto_scope is not None and (
                type(_pending_auto_scope) is not PendingAutoLearningScope or
                not stopped_learning or preview_stop or
                _pending_auto_scope.generation != pending.name)) or
            type(timeout) is not int or not 1 <= timeout <= 120 or
            not isinstance(php_bin, str) or not php_bin or
            not isinstance(php_script, Path) or not php_script.is_absolute()):
        raise OriginalLockRefused('invalid_original_pending_cycle')
    if not learning and pending not in queue.segments():
        raise OriginalLockRefused('original_pending_missing')
    original_fd = queue.locked_fd
    lifecycle = (retired or learning) and running_preview != "detached"
    if lifecycle:
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()
    if _pending_auto_scope is not None:
        prior = _pending_auto_scope.require_empty_ipfw()
    try:
        result = subprocess.run(
            [php_bin, str(php_script),
             'commit-pending-auto-learning-with-fds' if _pending_auto_scope is not None else
             'preview-prepared-learning-with-fds' if running_preview == 'prepared' else
             'preview-stop-partial-learning-with-fds' if running_preview == 'stop-partial' else
             'preview-stop-exited-learning-with-fds' if running_preview == 'stop-exited' else
             'observe-running-learning-with-fds' if running_preview == 'detached' else
             'preview-running-learning-with-fds' if running_preview == 'locked' else
             'preview-stopped-learning-with-fds' if preview_stop else
             'commit-stopped-learning-with-fds' if stopped_learning else
             'commit-learning-with-fds' if learning else
             'commit-retired-with-fds' if retired else 'commit-with-fds',
             str(original_fd), pending.name] + (
                 [_pending_auto_scope.wal_sha256] if _pending_auto_scope is not None else []),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            pass_fds=(original_fd, 9) if lifecycle else (original_fd,),
            timeout=timeout, check=False, close_fds=True)
    except subprocess.TimeoutExpired as exc:
        # A PHP parent has an independently bounded native Config/P1 child.
        # Distinguish its deadline from transport failures for operator Stop
        # evidence. Do not log private Config, argv, stderr or child output.
        raise OriginalLockRefused('original_config_child_deadline') from exc
    except OSError as exc:
        raise OriginalLockRefused('original_config_owner_unavailable') from exc
    if result.returncode != 0:
        if result.returncode == 69:
            # Only expose an exact bounded diagnostic in the disposable VM.
            # The original refusal/status and pending retention are unchanged.
            if (_s13_ci_diag_enabled() and
                    _S13_CHILD_MARKER.fullmatch(result.stdout or b"")):
                print("S13_C3_NATIVE_ORIGINAL_CHILD_GUARD=" +
                      result.stdout.decode("ascii").strip().split(":", 1)[1],
                      file=sys.stderr, flush=True)
            raise OriginalLockRefused('original_config_child_rc69')
        raise OriginalLockRefused('original_config_child_refused')
    if not result.stdout or len(result.stdout) > 16384:
        raise OriginalLockRefused('original_config_child_receipt_unavailable')
    try:
        response = json.loads(result.stdout)
    except (UnicodeError, ValueError) as exc:
        raise OriginalLockRefused('invalid_original_owner_result') from exc
    if preview_stop or running_preview:
        kind = ("original-learning-stop-preview" if preview_stop else
                "original-learning-stop-phase-preview" if running_preview.startswith("stop-") else
                "original-learning-prepared-preview" if running_preview == "prepared" else
                "original-learning-running-preview")
        if (type(response) is not dict or set(response) != {
                "kind", "generation", "tree_sha256", "ack_authorized"} or
                response["kind"] != kind or
                response["generation"] != pending.name or
                type(response["tree_sha256"]) is not str or
                not re.fullmatch(r"[a-f0-9]{64}", response["tree_sha256"]) or
                response["ack_authorized"] is not False):
            raise OriginalLockRefused("unqualified_original_stop_preview" if preview_stop else
                                      "unqualified_original_running_preview")
        return response
    if (not isinstance(response, dict) or
            response.get('kind') != ('original-learning-minute-completed' if learning
                                     else 'destination-and-cursor-committed') or
            (learning and (type(response.get('processed')) is not bool or
                           response.get('generation') != pending.name)) or
            response.get('ack_authorized') is not False):
        raise OriginalLockRefused('unqualified_original_owner_result')
    if _pending_auto_scope is not None and _pending_auto_scope.require_empty_ipfw() != prior:
        raise OriginalLockRefused('pending_auto_learning_owner_raced')
    return response  # returned child receipt, NOT ACK permission


def _original_v2_cycle_locked(queue: DurableInbox, writer: DestinationCommit, *,
                              php_bin: str, php_script: Path, timeout: int,
                              attest=attest_running_generation,
                              inspect=probe_pending_fd,
                              retired: bool = False) -> bool:
    """One P2a open-file description: prepare -> PHP child -> v2 ACK.

    After physical unlink with a completed checkpoint, recover ONLY the ACK;
    original PHP/Config must not run again for that same immutable intent.
    P2c/P2b attesters may be injected only by source test callers.
    Production uses the original fixed P2c/P2b and source paths.
    """
    if (not isinstance(writer, DestinationCommit) or
            writer.queue is not queue or writer.receipts.uid != queue.uid or
            writer.receipts.writer_gid != queue.writer_gid or
            not isinstance(queue, DurableInbox) or not queue._held or
            not callable(attest) or not callable(inspect)):
        raise OriginalLockRefused("original_v2_queue_config_owner_required")
    try:
        proof = qualified_current_source(attest(), queue)
        chain = CursorChain(writer.receipts, queue)
        # Crash window: the original P2a unlink succeeded but the cursor
        # ACK receipt was not fsynced. The immutable Config/P1 checkpoint
        # is already complete; do NOT replay PHP/Config or a later raw batch.
        # Recover only that original ACK with the same live P2c/FD9 owner.
        if not queue.segments():
            chain.ensure_capacity(proof, attest=attest)
            prior = chain.tip(proof)
            if prior.open_intent is not None:
                if prior.open_folder is None:
                    raise OriginalLockRefused("missing_original_open_cursor_folder")
                absent = queue.pending / prior.open_intent["pending_name"]
                if absent.exists() or absent.is_symlink():
                    raise OriginalLockRefused("missing_pending_identity_not_proven")
                verified = _checkpoint(
                    prior.open_folder, prior.open_intent,
                    writer.receipts.uid, targets=writer.targets)
                if verified is None or attest() != proof:
                    raise OriginalLockRefused("missing_pending_without_original_checkpoint")
                if not chain.acknowledge(
                    proof, absent, verified[0], writer,
                    attest=attest, inspect=inspect):
                    raise OriginalLockRefused("original_post_unlink_ack_not_durable")
                return True
        pending = prepare_original_v2_locked(
            queue, writer.receipts, attest=attest, inspect=inspect,
            inspect_debug=inspect)
        if pending is None:
            return False
        tip = chain.tip(proof)
        if (tip.open_intent is None or
                tip.open_intent["pending_name"] != pending.name or
                attest() != proof):
            raise OriginalLockRefused("original_v2_intent_or_owner_changed")
        result = _original_completion_locked(
            queue, pending, php_bin=php_bin,
            php_script=php_script, timeout=timeout, retired=retired)
        if attest() != proof:
            raise OriginalLockRefused("original_owner_changed_after_config_child")
        if not chain.acknowledge(
            proof, pending, result, writer, attest=attest, inspect=inspect):
            # A completed Config/P1 checkpoint is NOT a completed physical
            # ACK. If old FD/inode changed during the final race, retain
            # pending and report a refusal rather than a false idle minute.
            raise OriginalLockRefused("original_physical_ack_not_durable")
        return True
    except (CursorChainRefused, OriginalV2PrepareRefused, DestinationRefused,
            ReceiptRefused, OSError, ValueError, TypeError, KeyError) as exc:
        raise OriginalLockRefused("original_v2_transaction_or_ack_unavailable") from exc


def run_native_original_v2_cycle_once(*, retired: bool = False,
                                      learning: bool = False,
                                      stopped_learning: bool = False,
                                      _pending_auto_scope: PendingAutoLearningScope | None = None) -> bool:
    """One original FD9 service-owned native minute, with no new worker."""
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise OriginalLockRefused("original_native_fd9_required")
    # Defense in depth: do not trust that only the registered configd
    # wrapper can import this function. Require the actual held lock
    # BEFORE opening P2a raw/pending or Config.
    from voice_ipfw_adapter import require_lifecycle_lock
    try:
        require_lifecycle_lock()
    except RuntimeError as exc:
        raise OriginalLockRefused("original_native_fd9_not_held") from exc
    if _pending_auto_scope is not None and (
            type(_pending_auto_scope) is not PendingAutoLearningScope or
            not learning or not stopped_learning or retired):
        raise OriginalLockRefused('pending_auto_learning_mode_refused')
    import pwd
    from auto_detect_storage import ENGINE_USER
    try:
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        if gid <= 0:
            raise OriginalLockRefused("original_writer_gid_not_qualified")
        queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        writer = DestinationCommit(
            receipts, queue,
            {"auto": AUTO_HOSTLIST,
             "youtube": OWNED_ROOT / "youtube.txt",
             "user": OWNED_ROOT / "user.txt"}, AUTO_LOCK)
        with queue.exclusive():
            if stopped_learning and (not learning or retired):
                raise OriginalLockRefused("stopped_learning_requires_original_mode")
            if learning:
                if retired:
                    raise OriginalLockRefused("learning_minute_cannot_be_retired_raw")
                from auto_detect_owner import (
                    attest_learning_running_generation,
                    attest_learning_stopped_generation,
                )
                proof = (_pending_auto_scope.require_empty_ipfw() if _pending_auto_scope is not None
                         else attest_learning_stopped_generation() if stopped_learning
                         else attest_learning_running_generation())
                response = _original_completion_locked(
                    queue, queue.pending / proof.generation,
                    php_bin="/usr/local/bin/php", php_script=PHP_CONFIG,
                    timeout=25, learning=True,
                    stopped_learning=stopped_learning, _pending_auto_scope=_pending_auto_scope)
                return response["processed"]
            return _original_v2_cycle_locked(
                queue, writer, php_bin="/usr/local/bin/php",
                php_script=PHP_CONFIG, timeout=25,
                attest=attest_stopped_generation if retired else attest_running_generation,
                inspect=probe_stopped_pending_fd if retired else probe_pending_fd,
                retired=retired)
    except (KeyError, OSError, QueueSafetyError) as exc:
        raise OriginalLockRefused("original_native_v2_source_unavailable") from exc



def preview_native_stopped_learning_cleanup(operation: str) -> str:
    """Original locked P1 preflight, read-only; never execute P1/ACK."""
    from voice_ipfw_adapter import require_lifecycle_lock
    from auto_detect_owner import attest_learning_stopped_generation
    from auto_detect_storage import ENGINE_USER
    import pwd
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise OriginalLockRefused("original_stop_preview_scope_required")
    require_lifecycle_lock()
    proof = attest_learning_stopped_generation()
    if proof.operation_id != operation or proof.generation != operation:
        raise OriginalLockRefused("original_stop_preview_owner_changed")
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise OriginalLockRefused("original_stop_preview_gid_invalid")
    queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
    with queue.exclusive(existing_only=True):
        result = _original_completion_locked(
            queue, queue.pending / operation, php_bin="/usr/local/bin/php",
            php_script=PHP_CONFIG, timeout=25, learning=True,
            stopped_learning=True, preview_stop=True)
        if attest_learning_stopped_generation() != proof:
            raise OriginalLockRefused("original_stop_preview_owner_changed")
    require_lifecycle_lock()
    return result["tree_sha256"]


def _original_stopping_learning_phase_proof(operation: str, phase: str):
    """Stop phase and sealed epoch form an original read-only projection source.

    An historical LearningGenerationProof alone is NOT owner authority:
    require the original partial/exited PID/birth/argv/epoch witness under FD9,
    committed WAL and no Force on every observation.
    """
    import hashlib
    import pwd
    from auto_detect_learning_gc import _proof
    from auto_detect_epoch_receipts import _read
    from auto_detect_owner import (
        attest_learning_stop_continuation, attest_learning_stop_finalization)
    from auto_detect_storage import ENGINE_USER
    from shared_apply_operation import SharedApplyOperation
    from voice_ipfw_adapter import require_lifecycle_lock

    if (phase not in ("partial", "exited") or
            type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation) or
            not sys.platform.startswith("freebsd") or os.geteuid() != 0):
        raise OriginalLockRefused("original_stopping_preview_scope_required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "committed" or
            record.get("manifest", {}).get("schema") != 2 or
            record.get("detail", {}).get("id") != operation or
            record.get("detail", {}).get("page") != "strategies" or
            {"found", "failure", "stop_force"} & record.keys() or
            (phase == "partial" and "stop_cleanup" in record)):
        raise OriginalLockRefused("original_stopping_preview_owner_required")
    witness = (attest_learning_stop_continuation(operation) if phase == "partial"
               else attest_learning_stop_finalization(operation))
    if "stop_cleanup" in record and any(
            record["stop_cleanup"].get(key) != getattr(witness, key)
            for key in ("operation_id", "candidate_sha256", "pid", "started",
                        "argv_sha256", "epoch_sha256")):
        raise OriginalLockRefused("original_stopping_preview_checkpoint_changed")
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise OriginalLockRefused("original_stopping_preview_gid_invalid")
    receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
    full = _proof(receipts, operation)
    epoch_path = receipts._generation(operation, create=False) / "epoch.json"
    epoch_raw = _read(epoch_path, 0)
    if not epoch_raw.endswith(b"\n"):
        raise OriginalLockRefused("original_stopping_preview_epoch_unsealed")
    epoch_digest = hashlib.sha256(epoch_raw[:-1]).hexdigest()
    if ((full.operation_id, full.generation, full.owner_candidate_sha256,
         full.owner.pid, full.owner.started, full.final_args_sha256, epoch_digest) !=
            (operation, operation, witness.candidate_sha256, witness.pid,
             witness.started, witness.argv_sha256, witness.epoch_sha256) or
            store.read() != record):
        raise OriginalLockRefused("original_stopping_preview_epoch_changed")
    require_lifecycle_lock()
    return full


def preview_native_stop_phase_acked_tree(operation: str, *, phase: str) -> str:
    """Original FD9 -> P2a -> Config FD4 -> target-lock full ACK read-only proof."""
    from voice_ipfw_adapter import require_lifecycle_lock
    from auto_detect_storage import ENGINE_USER
    import pwd
    if (phase not in ("partial", "exited") or type(operation) is not str or
            not re.fullmatch(r"[a-f0-9]{32}", operation) or
            not sys.platform.startswith("freebsd") or os.geteuid() != 0):
        raise OriginalLockRefused("original_stop_phase_preview_scope_required")
    require_lifecycle_lock()
    proof = _original_stopping_learning_phase_proof(operation, phase)
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise OriginalLockRefused("original_stop_phase_preview_gid_invalid")
    queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
    with queue.exclusive(existing_only=True):
        response = _original_completion_locked(
            queue, queue.pending / operation, php_bin="/usr/local/bin/php",
            php_script=PHP_CONFIG, timeout=25, learning=True,
            running_preview="stop-" + phase)
        if _original_stopping_learning_phase_proof(operation, phase) != proof:
            raise OriginalLockRefused("original_stop_phase_preview_owner_changed")
    require_lifecycle_lock()
    return response["tree_sha256"]


def _running_preview_owner(operation: str, *, detached: bool):
    """Exact terminal learning owner; detached observation has no FD9 grant."""
    from auto_detect_owner import (_attest_core, attest_learning_running_generation,
                                   LearningGenerationProof)
    from shared_apply_operation import DEFAULT_ROOT, SharedApplyOperation, _managed_learning_terminal_pair
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(detached) is not bool or type(operation) is not str or
            not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise OriginalLockRefused("original_running_preview_scope_required")
    if not detached:
        require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "committed" or
            record.get("manifest", {}).get("schema") != 2 or
            {"found", "failure", "stop_force", "stop_cleanup"} & record.keys()):
        raise OriginalLockRefused("original_running_preview_owner_required")
    managed = "managed_learning_terminal" in record
    if managed:
        if detached:
            raise OriginalLockRefused("original_managed_terminal_preview_fd9_required")
        _, (physical, _), _, _ = _managed_learning_terminal_pair(record)
    else:
        physical = record["detail"]
    if physical["id"] != operation:
        raise OriginalLockRefused("original_running_preview_owner_required")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    proof = (_attest_core(journal=DEFAULT_ROOT, work_root=WORK, active=COMMON_ACTIVE,
                          child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID,
                          runner=subprocess.run, owner_uid=0, learning_schema3=True,
                          **({"managed_terminal_record": record} if managed else {}))
             if detached or managed else attest_learning_running_generation())
    if (type(proof) is not LearningGenerationProof or
            (proof.operation_id, proof.generation, proof.owner_candidate_sha256) !=
            (operation, operation, physical["candidate"]) or
            store.read() != record):
        raise OriginalLockRefused("original_running_preview_owner_changed")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if not detached:
        require_lifecycle_lock()
    return proof


def preview_native_running_learning_tree(operation: str, *, detached: bool) -> str:
    """Original P2a -> Config FD4 -> target-lock preview, never P1/ACK.

    Direct Reload retains its original FD9; reload --check never acquires or
    forwards it. A result is a tree observation only, not a signal permit.
    """
    from auto_detect_post_drop import _original_epoch_queue
    proof = _running_preview_owner(operation, detached=detached)
    names = tuple(Path(path).name for _, _, path in proof.learning)
    queue, _ = _original_epoch_queue(names)
    with queue.exclusive(existing_only=True):
        result = _original_completion_locked(
            queue, queue.pending / operation, php_bin="/usr/local/bin/php",
            php_script=PHP_CONFIG, timeout=25, learning=True,
            running_preview="detached" if detached else "locked")
        if _running_preview_owner(operation, detached=detached) != proof:
            raise OriginalLockRefused("original_running_preview_owner_changed")
    if _running_preview_owner(operation, detached=detached) != proof:
        raise OriginalLockRefused("original_running_preview_owner_changed")
    return result["tree_sha256"]


def _prepared_preview_scope(record: dict) -> bool:
    """Only a manual known-list edit on an ordinary bound Auto predecessor."""
    if (type(record) is not dict or set(record) != {"schema", "phase", "detail",
            "previous", "manifest", "previous_manifest"} or record["phase"] != "prepared"):
        return False
    try:
        detail, prior = record["detail"], record["previous"]
        fields = detail["changed_fields"]
        return (record["manifest"]["schema"] == record["previous_manifest"]["schema"] == 2 and
            detail["page"] == prior["page"] == "strategies" and
            detail["id"] != prior["id"] and detail["base"] == prior["candidate"] and
            detail["base"] != detail["candidate"] and type(fields) is list and bool(fields) and
            all(type(field) is str and field in ("hostlist.youtubedomains", "hostlist.userdomains")
                for field in fields) and len(fields) == len(set(fields)))
    except (KeyError, TypeError):
        return False


def _prepared_preview_owner(record: dict, *, config_fd: int | None = None):
    """Private FD9 observation, with the original Config FD inside the child.

    Never turn PREPARED into a terminal worker/ACK owner. The parent only
    selects the original queue; the Config-held child verifies the epoch.
    """
    from auto_detect_owner import (_attest_core, LearningGenerationProof,
        attest_prepared_ordinary_learning_predecessor)
    from shared_apply_operation import DEFAULT_ROOT, SharedApplyOperation
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not _prepared_preview_scope(record)):
        raise OriginalLockRefused("original_prepared_preview_scope_required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if store.read() != record:
        raise OriginalLockRefused("original_prepared_preview_owner_changed")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if config_fd is None:
        proof = _attest_core(journal=DEFAULT_ROOT, work_root=WORK, active=COMMON_ACTIVE,
            child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID, runner=subprocess.run,
            owner_uid=0, learning_schema3=True, pending_ordinary_record=record)
    else:
        proof, _ = attest_prepared_ordinary_learning_predecessor(record, config_fd)
    prior = record["previous"]
    if (type(proof) is not LearningGenerationProof or
            (proof.operation_id, proof.generation, proof.owner_candidate_sha256) !=
            (prior["id"], prior["id"], prior["candidate"]) or store.read() != record):
        raise OriginalLockRefused("original_prepared_preview_owner_changed")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    require_lifecycle_lock()
    if store.read() != record:
        raise OriginalLockRefused("original_prepared_preview_owner_changed")
    return proof


def preview_native_prepared_learning_tree(record: dict) -> str:
    """Original FD9 -> existing P2a -> Config FD4 -> target-lock observation.

    Called before an ordinary Config handoff; never nest the PHP Config lock.
    No queue creation, P1 changes, ACK, signal or Config save.
    """
    from auto_detect_post_drop import _original_epoch_queue
    proof = _prepared_preview_owner(record)
    names = tuple(Path(path).name for _, _, path in proof.learning)
    queue, _ = _original_epoch_queue(names)
    with queue.exclusive(existing_only=True):
        result = _original_completion_locked(queue, queue.pending / proof.generation,
            php_bin="/usr/local/bin/php", php_script=PHP_CONFIG, timeout=25,
            learning=True, running_preview="prepared")
        if _prepared_preview_owner(record) != proof:
            raise OriginalLockRefused("original_prepared_preview_owner_changed")
    if _prepared_preview_owner(record) != proof:
        raise OriginalLockRefused("original_prepared_preview_owner_changed")
    return result["tree_sha256"]


@contextmanager
def prepared_learning_observation_locked(record: dict, *, queue_fd: int, config_fd: int):
    """Re-use the original inherited P2a/Config and existing target lock.

    This is the Config-held half of the same PREPARED read-side bridge.
    No nested PHP, new queue lock, P1 write, ACK or lifecycle authorization.
    The caller may compare compiled CAS bytes while these locks are held.
    """
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_original_v2_model import preview_original_acked_learning_tree_locked
    from auto_detect_owned_sources import KNOWN_HOSTLISTS, read_owned
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    if (type(queue_fd) is not int or type(config_fd) is not int or
            min(queue_fd, config_fd) < 3 or queue_fd == config_fd or
            9 in (queue_fd, config_fd) or not _prepared_preview_scope(record)):
        raise OriginalLockRefused("original_prepared_locked_scope_required")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    proof = _prepared_preview_owner(record, config_fd=config_fd)
    names = tuple(Path(path).name for _, _, path in proof.learning)
    queue, receipts = _original_epoch_queue(names)
    with inherited_original_locks(queue, queue_fd, config_fd, CONFIG_PATH, owner_uid=0):
        writer = DestinationCommit(receipts, queue, {"auto": AUTO_HOSTLIST,
            "youtube": OWNED_ROOT / "youtube.txt", "user": OWNED_ROOT / "user.txt"}, AUTO_LOCK)

        def attest():
            require_lifecycle_lock()
            return _prepared_preview_owner(record, config_fd=config_fd)

        def snapshot():
            if attest() != proof:
                raise OriginalLockRefused("original_prepared_locked_owner_changed")
            tree = preview_original_acked_learning_tree_locked(writer, proof,
                WORK / proof.operation_id, config_fd=config_fd, config_path=CONFIG_PATH,
                attest=attest)
            sources = read_owned(OWNED_ROOT, owner_uid=0)
            if (type(tree) is not str or re.fullmatch(r"[a-f0-9]{64}", tree) is None or
                    type(sources) is not dict or set(sources) != set(KNOWN_HOSTLISTS) or
                    any(type(value) is not str for value in sources.values()) or attest() != proof):
                raise OriginalLockRefused("original_prepared_locked_snapshot_changed")
            return tree, {name: sources[name].encode("utf-8") for name in KNOWN_HOSTLISTS}

        with writer.exclusive_targets(existing_only=True):
            before = snapshot()
            # Never expose the mutable comparison baseline to the caller.
            yield before[0], dict(before[1])
            if snapshot() != before:
                raise OriginalLockRefused("original_prepared_locked_snapshot_changed")
    require_lifecycle_lock()
    if _prepared_preview_owner(record, config_fd=config_fd) != proof:
        raise OriginalLockRefused("original_prepared_locked_owner_changed")


# The 4-MiB per-manual fields, preserved 1-MiB exclusions, JSON metadata and
# escaping need a separate *finite* original PHP->Python FD payload budget.
# This is NOT a configd argv, HTTP POST or mutable system/PHP memory limit.
MAX_ORIGINAL_MODEL_WIRE = 16 << 20


def read_bounded_original_model(reader=os.read) -> bytes:
    chunks = []
    total = 0
    while True:
        piece = reader(0, min(65536, MAX_ORIGINAL_MODEL_WIRE + 1 - total))
        if not piece:
            break
        total += len(piece)
        if total > MAX_ORIGINAL_MODEL_WIRE:
            raise OriginalLockRefused("oversized_original_model")
        chunks.append(piece)
    return b"".join(chunks)


def _native_fd_child(pending_name: str, payload: dict, *,
                     retired: bool = False, learning: bool = False,
                     stopped_learning: bool = False,
                     preview_stop: bool = False,
                     running_preview: str = "",
                     _pending_auto_wal_sha256: str | None = None) -> dict:
    """Original PHP Config child with BOTH verified inherited lock descriptors."""
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not (re.fullmatch(r"[0-9a-f]{32}", pending_name) if learning
                 else PENDING_NAME.fullmatch(pending_name)) or
            (learning and retired) or
            (stopped_learning and (not learning or retired)) or
            type(preview_stop) is not bool or (preview_stop and not stopped_learning) or
            type(running_preview) is not str or
            running_preview not in ("", "locked", "detached", "prepared", "stop-partial", "stop-exited") or
            (running_preview and (not learning or retired or stopped_learning or
                                  preview_stop or _pending_auto_wal_sha256 is not None)) or
            (_pending_auto_wal_sha256 is not None and (
                not stopped_learning or preview_stop or
                type(_pending_auto_wal_sha256) is not str or
                not re.fullmatch(r'[0-9a-f]{64}', _pending_auto_wal_sha256))) or
            not isinstance(payload, dict) or
            set(payload) != {"manual_hostlists", "global_exclude",
                             "config_snapshot_sha256"} or
            not re.fullmatch("[0-9a-f]{64}",
                             str(payload["config_snapshot_sha256"]))):
        raise OriginalLockRefused("original_native_fd9_and_model_required")
    import pwd
    from auto_detect_storage import ENGINE_USER
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise OriginalLockRefused("unqualified_original_writer_gid")
    queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
    pending = queue.pending / pending_name
    with inherited_original_locks(queue, 3, 4, CONFIG_PATH, owner_uid=0):
        if not learning and pending not in queue.segments():
            raise OriginalLockRefused("original_pending_not_in_queue")
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        writer = DestinationCommit(
            receipts, queue,
            {"auto": AUTO_HOSTLIST,
             "youtube": OWNED_ROOT / "youtube.txt",
             "user": OWNED_ROOT / "user.txt"}, AUTO_LOCK)
        if learning:
            from auto_detect_owner import (
                attest_learning_running_generation,
                attest_learning_stopped_generation, WORK,
            )
            from auto_detect_original_v2_model import process_original_learning_cycle
            if running_preview:
                from auto_detect_original_v2_model import (
                    preview_original_acked_learning_tree_locked,
                    observe_original_acked_learning_tree_locked)
                from shared_apply_operation import SharedApplyOperation, _managed_learning_terminal_pair
                record = SharedApplyOperation(owner=0).read()
                detached = running_preview == "detached"
                stop_phase = running_preview in ("stop-partial", "stop-exited")
                managed = type(record) is dict and "managed_learning_terminal" in record
                if managed:
                    if running_preview != "locked" or stop_phase:
                        raise OriginalLockRefused("original_managed_terminal_preview_fd9_required")
                    from auto_detect_owner import attest_managed_learning_terminal
                    (logical, _), (physical, _), _, _ = _managed_learning_terminal_pair(record)
                    if physical["id"] != pending_name:
                        raise OriginalLockRefused("original_running_preview_owner_changed")
                def attest():
                    if SharedApplyOperation(owner=0).read() != record:
                        raise OriginalLockRefused("original_running_preview_owner_changed")
                    if stop_phase:
                        return _original_stopping_learning_phase_proof(
                            pending_name, running_preview[5:])
                    if running_preview == "prepared":
                        return _prepared_preview_owner(record, config_fd=4)
                    if managed:
                        proof, _ = attest_managed_learning_terminal(record, 4)
                        return proof
                    return _running_preview_owner(pending_name, detached=detached)
                proof = attest()
                if proof.generation != pending_name:
                    raise OriginalLockRefused("original_running_preview_owner_changed")
                if payload["config_snapshot_sha256"] != (logical["candidate"] if managed else proof.owner_candidate_sha256):
                    raise OriginalLockRefused("original_running_preview_config_changed")
                project = (observe_original_acked_learning_tree_locked if detached else
                           preview_original_acked_learning_tree_locked)
                with writer.exclusive_targets(existing_only=True):
                    tree = project(writer, proof, WORK / proof.operation_id,
                                   config_fd=4, config_path=CONFIG_PATH, attest=attest,
                                   **({"managed_terminal_record": record} if managed else {}))
                    if attest() != proof:
                        raise OriginalLockRefused("original_running_preview_owner_changed")
                return dict(kind=("original-learning-stop-phase-preview" if stop_phase else
                                  "original-learning-prepared-preview" if running_preview == "prepared" else
                                  "original-learning-running-preview"), generation=proof.generation,
                            tree_sha256=tree, ack_authorized=False)
            pending_scope = (PendingAutoLearningScope(pending_name, _pending_auto_wal_sha256)
                             if _pending_auto_wal_sha256 is not None else None)
            learning_attest = (pending_scope if pending_scope is not None else
                               attest_learning_stopped_generation if stopped_learning
                               else attest_learning_running_generation)
            proof = (pending_scope.require_empty_ipfw() if pending_scope is not None
                     else learning_attest())
            if proof.generation != pending_name:
                raise OriginalLockRefused("learning_original_generation_changed_in_child")
            if preview_stop:
                from auto_detect_original_v2_model import _preflight_original_stopped_learning_resume_locked
                from shared_apply_seal import _release_hash
                from voice_live_inspect import COMMON_ACTIVE
                from shared_apply_operation import SharedApplyOperation
                record = SharedApplyOperation(owner=0).read()
                if (type(record) is not dict or "stop_cleanup" not in record or
                        record.get("detail", {}).get("id") != proof.operation_id):
                    raise OriginalLockRefused("original_stop_preview_cleanup_required")
                with writer.exclusive_targets():
                    def observe():
                        before = _release_hash(COMMON_ACTIVE, 0)
                        route = _preflight_original_stopped_learning_resume_locked(
                            writer, proof, WORK / proof.operation_id, config_fd=4,
                            config_path=CONFIG_PATH, owned_root=OWNED_ROOT,
                            manual_hostlists=payload["manual_hostlists"],
                            global_exclude=payload["global_exclude"],
                            attest=learning_attest, inspect=probe_stopped_learning_pending_fd,
                            psl=None)
                        if (before != _release_hash(COMMON_ACTIVE, 0) or
                                learning_attest() != proof or
                                SharedApplyOperation(owner=0).read() != record):
                            raise OriginalLockRefused("original_stop_preview_raced")
                        return route, before
                    first = observe()
                return dict(kind="original-learning-stop-preview", generation=proof.generation,
                            tree_sha256=first[1], ack_authorized=False)
            if pending_scope is not None:
                from functools import partial
                learning_inspect = partial(probe_stopped_learning_pending_fd,
                                           _pending_auto_scope=pending_scope)
            else:
                learning_inspect = probe_stopped_learning_pending_fd if stopped_learning else probe_pending_fd
            processed = process_original_learning_cycle(
                writer, proof, WORK / proof.operation_id, config_fd=4,
                config_path=CONFIG_PATH, owned_root=OWNED_ROOT,
                manual_hostlists=payload["manual_hostlists"],
                global_exclude=payload["global_exclude"],
                attest=learning_attest,
                inspect=learning_inspect, stopped=stopped_learning)
            if pending_scope is not None and pending_scope.require_empty_ipfw() != proof:
                raise OriginalLockRefused('pending_auto_learning_child_owner_raced')
            return dict(kind="original-learning-minute-completed", processed=processed,
                        generation=proof.generation, ack_authorized=False)
        completion = commit_with_original_v2_model(
            writer, pending, owned_root=OWNED_ROOT,
            manual_hostlists=payload["manual_hostlists"],
            global_exclude=payload["global_exclude"],
            attest=attest_stopped_generation if retired else attest_running_generation,
            inspect=probe_stopped_pending_fd if retired else probe_pending_fd,
            running_live=not retired)
        if completion.get("ack_authorized") is not False:
            raise OriginalLockRefused("original_v2_checkpoint_not_authorization")
        return completion


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    pending_auto = len(argv) == 3 and argv[0] == "commit-pending-auto-learning-fds"
    ordinary = len(argv) == 2 and argv[0] in (
        "commit-fds", "commit-retired-fds", "commit-learning-fds",
        "commit-stopped-learning-fds", "preview-stopped-learning-fds",
        "preview-running-learning-fds", "observe-running-learning-fds",
        "preview-prepared-learning-fds", "preview-stop-partial-learning-fds",
        "preview-stop-exited-learning-fds")
    if (not (pending_auto or ordinary) or
            (pending_auto and not re.fullmatch(r"[0-9a-f]{64}", argv[2])) or
            not sys.platform.startswith("freebsd") or os.geteuid() != 0):
        return 64
    try:
        response = _native_fd_child(argv[1], json.loads(read_bounded_original_model()),
                                    retired=argv[0] == "commit-retired-fds",
                                    learning=argv[0] in (
                                        "commit-learning-fds",
                                        "commit-stopped-learning-fds",
                                        "preview-stopped-learning-fds", "commit-pending-auto-learning-fds",
                                        "preview-running-learning-fds", "observe-running-learning-fds",
                                        "preview-prepared-learning-fds",
                                        "preview-stop-partial-learning-fds",
                                        "preview-stop-exited-learning-fds"),
                                    stopped_learning=argv[0] in (
                                        "commit-stopped-learning-fds", "preview-stopped-learning-fds",
                                        "commit-pending-auto-learning-fds"),
                                    preview_stop=argv[0] == "preview-stopped-learning-fds",
                                    running_preview={"preview-running-learning-fds": "locked",
                                        "observe-running-learning-fds": "detached",
                                        "preview-prepared-learning-fds": "prepared",
                                        "preview-stop-partial-learning-fds": "stop-partial",
                                        "preview-stop-exited-learning-fds": "stop-exited"}.get(argv[0], ""),
                                    _pending_auto_wal_sha256=argv[2] if pending_auto else None)
        print(json.dumps(response, sort_keys=True, separators=(",", ":")))
        return 0
    except (OriginalLockRefused, V2OriginalConfigRefused,
            CursorChainRefused, OriginalV2PrepareRefused,
            QueueSafetyError, ValueError, OSError, TypeError, KeyError,
            RuntimeError) as exc:
        marker = _s13_ci_child_failure(exc)
        if marker is not None:
            # Original PHP validates a fixed grammar; production remains
            # silent on this failure, without the exception's contents.
            sys.stdout.write(marker)
        return 69


if __name__ == "__main__":
    raise SystemExit(main())
