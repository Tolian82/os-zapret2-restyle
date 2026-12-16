#!/usr/bin/env python3
"""Original FD9 quiescent preimage for bound All/List/Auto Apply (read-only).

Reuse the installed retirement verifier, never retire, repair, initialize
a producer, remove PID files, load IPFW or advance the journal here.
A stopped old owner and a genuinely empty first-install scope are distinct.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import os
from pathlib import Path
import stat
import subprocess

from auto_detect_owner import _run, GenerationRefused, MAP_NAME
from auto_detect_minute import inspect_inert_release, MinuteRefused
from auto_detect_storage import ROOT as PRODUCER_ROOT
from auto_detect_epoch_receipts import ROOT as EPOCH_ROOT
from neutral_effective_diff import EffectiveSnapshot
from neutral_native_parity import NativeParity
from neutral_root_bound_preflight import _attest_bound_candidate, BoundRootRefused
from neutral_schema3_previous_physical import _full_prior_tree, PreviousPhysicalRefused
from neutral_schema3_saved_wan_preimage import (
    _attest_saved_wan, _native_call, _native_preflight, _native_wan,
    _qualified_config, SavedWanPreimageReceipt, SavedWanPreimageRefused,
    _DEVICE, _WAN_STATE_MARKERS,
)
from shared_apply_operation import (
    SharedApplyOperation, SharedOperationError, DEFAULT_ROOT, MANAGED_WRITING,
    MANAGED_CONFIG_SAVING,
)
from shared_apply_seal import WORK, SharedBundleError
from voice_ipfw_adapter import (
    FreeBSDIPFWAdapter, shared_release_manifest, require_lifecycle_lock,
)
from voice_firewall_transaction import verify_prior_state, VoiceFirewallError
from voice_live_inspect import (
    COMMON_ACTIVE, CHILD_PID, MONITOR_PID, CHILD_EXEC, MONITOR_EXEC,
    _ipfw_kernel_confirmed_absent,
)

SCRIPT = Path("/usr/local/opnsense/scripts/OPNsense/Zapret")
DAEMON_PID = Path("/var/run/zapret2-supervisor-daemon.pid")


class QuiescentPreimageRefused(ValueError):
    """Private nonauthorizing refusal."""


@dataclass(frozen=True)
class QuiescentPreimage:
    generation: str
    root_sha256: str
    previous_generation: str | None
    previous_release_sha256: str | None
    config_base_sha256: str
    config_candidate_sha256: str
    verified_wan_device: str | None
    old_state: str
    kernel_state: str
    retirement_state: str
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    promotion_allowed: bool = False
    original_executor_recheck_required: bool = True
    retired_ready_sha256: str | None = None
    idle_producer: tuple | None = None


def _present(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _safe_empty_directory(path: Path, uid: int) -> None:
    """No previous data, not even an empty foreign/symlink directory."""
    if not _present(path):
        return
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or
            info.st_mode & 0o022 or any(path.iterdir())):
        raise QuiescentPreimageRefused("QUIESCENT_RESIDUAL_DIRECTORY")


def _zero_processes(pidfiles: tuple[Path, ...], *, runner=subprocess.run) -> None:
    # Reuse original P2c's bounded native ps reader, not kill(0) failure.
    if any(_present(path) for path in pidfiles):
        raise QuiescentPreimageRefused("QUIESCENT_RESIDUAL_PIDFILE")
    raw = _run(runner, ["/bin/ps", "-A", "-ww", "-o", "pid=", "-o", "command="])
    seen = set()
    for line in raw.splitlines():
        row = line.split()
        if not row or not row[0].isdigit():
            raise QuiescentPreimageRefused("QUIESCENT_PROCESS_CENSUS_INVALID")
        pid = int(row[0])
        if pid in seen or (len(row) < 2 and pid not in (0, 1)):
            raise QuiescentPreimageRefused("QUIESCENT_PROCESS_CENSUS_INVALID")
        seen.add(pid)
        if len(row) < 2:
            continue
        command = row[1:]
        if (command[0] in (CHILD_EXEC, MONITOR_EXEC) or
                (command[0] == "/bin/sh" and MONITOR_EXEC in command[1:2]) or
                (command[0] in ("daemon:", "daemon", "/usr/sbin/daemon") and
                 any(token in (CHILD_EXEC, MONITOR_EXEC, "dvtws2",
                               "supervisor_loop.sh") or
                     token.startswith(("dvtws2[", "supervisor_loop.sh[",
                                       CHILD_EXEC + "[", MONITOR_EXEC + "["))
                     for token in command[1:]))):
            raise QuiescentPreimageRefused("QUIESCENT_ORPHAN_PROCESS")
    if not seen or any(_present(path) for path in pidfiles):
        raise QuiescentPreimageRefused("QUIESCENT_PROCESS_CENSUS_CHANGED")


def _empty_kernel(release: Path) -> str:
    # Candidate manifest validates the actual native source. The original
    # cold-kernel classifier requires both modules absent + exact errno 71.
    # Otherwise verify the *whole* current allocated ordinary/Voice interval
    # and all managed active/stage tables using the existing read-only adapter.
    desired = shared_release_manifest(release)
    if (desired["rule_base"] != 19000 or
            desired["rule_max"] not in (19010, 19099)):
        raise QuiescentPreimageRefused("QUIESCENT_IPFW_SCOPE_INVALID")
    if _ipfw_kernel_confirmed_absent():
        return "native-kernel-absent"
    empty = {"rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}}
    adapter = FreeBSDIPFWAdapter(19000, 19099)
    verify_prior_state(adapter, empty, desired)
    return "native-managed-kernel-empty"


def _cold_files(active: Path, backups: Path, producer: Path, epochs: Path,
                uid: int) -> None:
    # A missing journal predecessor alone is not a first-install proof.
    # Accept only absent/pristine empty roots, not migration/orphan residue.
    for path in (active, backups, producer, epochs):
        _safe_empty_directory(path, uid)
    parent = active.parent
    info = parent.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or
            info.st_mode & 0o022):
        raise QuiescentPreimageRefused("QUIESCENT_ACTIVE_PARENT_UNTRUSTED")
    for item in parent.iterdir():
        if item.name.startswith((f".{active.name}.stage.", f".{active.name}.old.")):
            raise QuiescentPreimageRefused("QUIESCENT_ATOMIC_RESIDUE")


def _retired_ready(producer: Path, uid: int) -> None:
    # The existing P2a exclusive() may CREATE a missing worker.lock.
    # Require the original lock already present; do not initialize anything
    # while merely attesting a retired generation.
    lock = producer / "worker.lock"
    info = lock.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or
            info.st_gid != uid or stat.S_IMODE(info.st_mode) != 0o600 or
            info.st_nlink != 1):
        raise QuiescentPreimageRefused("QUIESCENT_EXISTING_P2_LOCK_REQUIRED")
    response = _native_call((
        str(SCRIPT / "python_runtime.sh"),
        str(SCRIPT / "backend/auto_detect_minute.py"), "--retired-ready"))
    if response != b"auto-detect-retire=ready\n":
        raise QuiescentPreimageRefused("QUIESCENT_ORIGINAL_RETIREMENT_INCOMPLETE")


def _retired_ready_digest(epochs: Path, generation: str, uid: int) -> str:
    from hashlib import sha256
    from auto_detect_epoch_receipts import EpochReceipts, _directory, _read
    from auto_detect_learning_retirement import RETIRE_DIR, READY

    archive = EpochReceipts(epochs, owner_uid=uid)._generation(
        generation, create=False) / RETIRE_DIR
    _directory(archive, uid)
    return sha256(_read(archive / READY, uid)).hexdigest()


def _verify_retired_history(record: dict, queue, receipts, expected: str) -> None:
    """Reuse the original historical ACK/archive verifier after promotion."""
    from auto_detect_learning_gc import qualified_completed_learning
    from shared_apply_operation import DIGEST
    if (record.get("previous_manifest", {}).get("schema") != 2 or
            type(expected) is not str or not DIGEST.fullmatch(expected)):
        raise QuiescentPreimageRefused("BOUND_RETIRED_HISTORY_REQUIRED")
    prior = record["previous"]
    qualified_completed_learning(
        receipts, queue, prior["id"], expected_candidate=prior["candidate"],
        expected_ready_sha256=expected)


def _verify_idle_producer(queue, receipts) -> tuple:
    """Exact idle original root after retirement or with an inert owner.

    Caller already holds P2a, has qualified the inert or retired owner.
    No new files, no read of mutable archive paths.
    """
    from auto_detect_learning_retirement import _image
    queue._verify()
    if (not queue._held or queue.segments() or
            set(os.listdir(queue.root)) != {"pending", "worker.lock", "inbox.txt", "debug.log"}):
        raise QuiescentPreimageRefused("BOUND_RETIRED_IDLE_LAYOUT_CHANGED")
    rows = []
    for path in (queue.inbox, queue.root / "debug.log"):
        image, _, data = _image(path, receipts, queue)
        if data:
            raise QuiescentPreimageRefused("BOUND_RETIRED_IDLE_DATA_CHANGED")
        rows.append(tuple(image))
    return tuple(rows)


def _observe_idle_producer(producer: Path, uid: int) -> tuple | None:
    """Before Config locking only: allow absent or exact idle original root."""
    if not _present(producer):
        return None
    info = producer.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or
            info.st_mode & 0o022):
        raise QuiescentPreimageRefused("BOUND_IDLE_PRODUCER_UNTRUSTED")
    if not any(producer.iterdir()):
        _safe_empty_directory(producer, uid)
        return None
    from auto_detect_post_drop import _original_epoch_queue
    queue, receipts = _original_epoch_queue()
    if queue.root != producer or queue.uid != uid:
        raise QuiescentPreimageRefused("BOUND_IDLE_ORIGINAL_SCOPE_REQUIRED")
    with queue.exclusive(existing_only=True):
        return _verify_idle_producer(queue, receipts)


def _verify_prior_idle_inode_identity(queue, expected: tuple) -> None:
    """A later learning launch may append, never replace original idle inodes."""
    for path, row in zip((queue.inbox, queue.root / "debug.log"), expected):
        info = path.lstat()
        if (info.st_dev, info.st_ino) != tuple(row[:2]):
            raise QuiescentPreimageRefused("BOUND_PRIOR_IDLE_INODE_CHANGED")


def _first_learning_candidate_wan(record: dict, *, parent: Path, owner_uid: int,
                                  config_fd: int | None = None, inert: bool = False) -> str:
    """First enabled Auto or explicit inert All/List uses the sealed candidate WAN.

    The original PHP preflight/FD4 witness attests the logical Config
    candidate. This only reuses the original physical interface resolver
    against that exact sealed XML, with no second Config lock or save.
    """
    from shared_apply_seal import ID

    if (type(inert) is not bool or type(record) is not dict or
            record.get("phase") not in ("prepared", "activating") or
            any(key in record for key in ("previous", "previous_manifest", "found")) or
            record.get("manifest", {}).get("schema") != (1 if inert else 2) or
            not ID.fullmatch(record["detail"]["id"]) or
            record["detail"]["base"] == record["detail"]["candidate"]):
        raise QuiescentPreimageRefused("FIRST_LEARNING_WAN_SCOPE_REQUIRED")
    return _sealed_candidate_wan(record, parent=parent, owner_uid=owner_uid,
                                 config_fd=config_fd, inert=inert)


def _sealed_candidate_wan(record: dict, *, parent: Path, owner_uid: int,
                          config_fd: int | None, inert: bool) -> str:
    """Shared read-only resolver; admission belongs to the calling gate."""
    import hashlib
    from config_projection_opnsense import xml_snapshot
    from auto_detect_owner import _secure_bytes
    from shared_apply_seal import verify_seal, FILES
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    work = parent / record["detail"]["id"]

    def observe():
        require_lifecycle_lock()
        if config_fd is not None:
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        seal = verify_seal(work, owner=owner_uid)
        raw = _secure_bytes(work / "candidate.xml", FILES["candidate.xml"], owner_uid)
        if hashlib.sha256(raw).hexdigest() != seal["sha256"]["candidate.xml"]:
            raise QuiescentPreimageRefused("FIRST_LEARNING_WAN_SOURCE_CHANGED")
        nodes = xml_snapshot(raw)
        logical = nodes["general"].get("waninterface", "").strip()
        if (nodes["general"].get("enabled") != "1" or
                nodes["hostlist"].get("mode") not in (("all", "list") if inert else ("auto",)) or
                not logical or not _DEVICE.fullmatch(logical) or len(logical) > 32 or
                logical in _WAN_STATE_MARKERS):
            raise QuiescentPreimageRefused("FIRST_LEARNING_WAN_CANDIDATE_REQUIRED")
        return seal, logical

    first = observe()
    reply = subprocess.run(("/bin/sh", "-c",
        '. /usr/local/opnsense/scripts/OPNsense/Zapret/backend/common.sh; '
        '. /usr/local/opnsense/scripts/OPNsense/Zapret/backend/config.sh; '
        'config_resolve_interface "$1"', "s10-first-candidate-wan", first[1]),
        stdin=subprocess.DEVNULL, capture_output=True, timeout=12, check=False,
        close_fds=True, pass_fds=(),
        env={"LC_ALL": "C", "PATH": "/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin"})
    if (reply.returncode != 0 or type(reply.stdout) is not bytes or
            not 0 < len(reply.stdout) <= 65 or not reply.stdout.endswith(b"\n")):
        raise QuiescentPreimageRefused("FIRST_LEARNING_WAN_RESOLVER_REFUSED")
    device = reply.stdout[:-1].decode("ascii")
    if (not _DEVICE.fullmatch(device) or device in _WAN_STATE_MARKERS or
            observe() != first):
        raise QuiescentPreimageRefused("FIRST_LEARNING_WAN_SOURCE_CHANGED")
    return device


def _running_inert_changed_wan_locked(record: dict, *, config_fd: int) -> str:
    """Resolve the enabled RUNNING schema1 candidate, not the saved predecessor.

    The original FD9/FD4 and durable linked operation must be held. This is
    read-only, not a physical or Config authority. Reuse the same sealed
    XML resolver as first install; the complete existing RUNNING cutover
    attestation remains mandatory on both sides of this observation.
    """
    import sys
    from shared_apply_seal import ID
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_operation import _validate_running_predecessor

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(record) is not dict or record.get("phase") != "activating" or
            "running_predecessor" not in record or
            any(key in record for key in ("found", "stopped_predecessor")) or
            record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1):
        raise QuiescentPreimageRefused("S13_RUNNING_WAN_CANDIDATE_SCOPE")
    detail, prior = record["detail"], record["previous"]
    if (detail["page"] != "strategies" or prior["page"] != "strategies" or
            not ID.fullmatch(detail["id"]) or not ID.fullmatch(prior["id"]) or
            detail["id"] == prior["id"] or detail["base"] == detail["candidate"] or
            prior["candidate"] != detail["base"] or
            "general.waninterface" not in detail["changed_fields"]):
        raise QuiescentPreimageRefused("S13_RUNNING_WAN_CANDIDATE_SCOPE")
    _validate_running_predecessor(record)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise QuiescentPreimageRefused("S13_RUNNING_WAN_CANDIDATE_DRIFT")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)

    attest()
    device = _sealed_candidate_wan(record, parent=WORK, owner_uid=0,
                                  config_fd=config_fd, inert=True)
    _require_candidate_wan_address(device)
    attest()
    return device


def _stopped_changed_candidate_wan(record: dict, *, parent: Path, capture: str,
                                   config_fd: int | None) -> str:
    """Resolve the enabled STOPPED candidate; caller owns exact stopped scope.

    No old WAN readiness requirement: restoring a STOPPED predecessor does
    not launch it. Both callers independently attest the original seals,
    Config image and zero-process/kernel state around this observation.
    """
    detail = record["detail"]
    if (detail["page"] != "strategies" or detail["base"] == detail["candidate"] or
            "general.waninterface" not in detail["changed_fields"]):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_WAN_CHANGED")
    device = _sealed_candidate_wan(record, parent=parent, owner_uid=0,
                                  config_fd=config_fd, inert=True)
    if device != capture:
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_WAN_CHANGED")
    try:
        _require_candidate_wan_address(device)
    except QuiescentPreimageRefused:
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_WAN_ADDRESS_UNAVAILABLE") from None
    return device


def _require_candidate_wan_address(device: str) -> None:
    """Read-only IP presence check; callers supply independently resolved WAN."""
    if (type(device) is not str or not _DEVICE.fullmatch(device) or
            device in _WAN_STATE_MARKERS):
        raise QuiescentPreimageRefused("S13_RUNNING_WAN_ADDRESS_UNAVAILABLE")
    # The common resolver proves existence/assignment, not address readiness.
    # This changed ordinary WAN requires an actual IP, including IPv6-only
    # TUN/OPT. Do not query or relock PHP; no descriptor escapes to ifconfig.
    import ipaddress
    reply = subprocess.run(("/sbin/ifconfig", device), stdin=subprocess.DEVNULL,
        capture_output=True, timeout=5, check=False, close_fds=True, pass_fds=(),
        env={"LC_ALL": "C", "PATH": "/sbin:/bin:/usr/sbin:/usr/bin"})
    if (reply.returncode != 0 or reply.stderr or type(reply.stdout) is not bytes or
            not 0 < len(reply.stdout) <= 65536):
        raise QuiescentPreimageRefused("S13_RUNNING_WAN_ADDRESS_UNAVAILABLE")
    addresses = []
    for line in reply.stdout.decode("ascii").splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0] not in ("inet", "inet6"):
            continue
        try:
            address = ipaddress.ip_address(fields[1].split("%", 1)[0])
        except ValueError:
            raise QuiescentPreimageRefused("S13_RUNNING_WAN_ADDRESS_UNAVAILABLE") from None
        if address.version != (4 if fields[0] == "inet" else 6):
            raise QuiescentPreimageRefused("S13_RUNNING_WAN_ADDRESS_UNAVAILABLE")
        if not address.is_unspecified and not address.is_multicast:
            addresses.append(address)
    if not addresses:
        raise QuiescentPreimageRefused("S13_RUNNING_WAN_ADDRESS_UNAVAILABLE")


def _attest_stopped_found_prepared_locked(record: dict, *, config_fd: int,
                                         config_digest: str) -> QuiescentPreimage:
    """Private STOPPED+ON Found PREPARED observation, not a Start permit.

    The existing semantic continuation owns P2 and verifies the Found CAS.
    Reuse the original inert stopped observer and inherited Config FD4;
    never reacquire P2, mutate a file, or advance the journal here.
    """
    return _observe_stopped_found_preimage_locked(record, config_fd=config_fd,
        config_digest=config_digest, prefix=False)


def _attest_stopped_found_prefix_locked(record: dict, *, config_fd: int,
                                       config_digest: str) -> QuiescentPreimage:
    """Re-attest the exact durable pre-write pin, with no mutation authority.

    This is still a read-only observation under the caller's original
    FD9/Config/P2 scope, before any file stage or physical activation.
    """
    return _observe_stopped_found_preimage_locked(record, config_fd=config_fd,
        config_digest=config_digest, prefix=True)


def _attest_stopped_found_file_locked(record: dict, *, config_fd: int,
                                      config_digest: str, recovery: bool = False) -> QuiescentPreimage:
    """Recheck the exact inert owner; recovery does not require candidate IP."""
    return _observe_stopped_found_preimage_locked(record, config_fd=config_fd,
        config_digest=config_digest, prefix=True, file_phase=True, recovery=recovery)


@dataclass(frozen=True)
class _StoppedFoundInstalledTreeEvidence:
    historical_preimage: QuiescentPreimage
    installed_release_sha256: str
    authorization: str = "NONE"
    observed_kernel_state: str | None = None


def _attest_stopped_found_installed_tree_locked(record: dict, *, config_fd: int,
                                                config_digest: str) -> _StoppedFoundInstalledTreeEvidence:
    """Read-only tree evidence after a spent attempt; never restore or launch.

    This is restricted to an exact installed candidate and its original old
    backup, with no live process or changed kernel. The distinct evidence
    type cannot be consumed as an ordinary inert preimage and does not qualify
    Found postimages or authorize physical recovery.
    """
    return _observe_stopped_found_preimage_locked(record, config_fd=config_fd,
        config_digest=config_digest, prefix=True, file_phase=True, installed_tree=True,
        recovery=True)


def _attest_stopped_found_installed_restore_intent_locked(record: dict, *, config_fd: int,
                                                          config_digest: str) -> _StoppedFoundInstalledTreeEvidence:
    """Re-observe the installed layout after the original durable rollback intent.

    This is not a recovery selector: a later invocation cannot replay the
    physical action merely because this nonterminal record remains present.
    """
    return _observe_stopped_found_preimage_locked(record, config_fd=config_fd,
        config_digest=config_digest, prefix=True, file_phase=True, installed_tree=True,
        restore_intent=True, recovery=True)


def _observe_stopped_found_preimage_locked(record: dict, *, config_fd: int,
                                            config_digest: str, prefix: bool,
                                            file_phase: bool = False,
                                            installed_tree: bool = False,
                                            restore_intent: bool = False,
                                            recovery: bool = False) -> QuiescentPreimage | _StoppedFoundInstalledTreeEvidence:
    import json
    import sys
    from auto_detect_destination_commit import _attest_bound_inert_found_predecessor
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_shared_apply_source_gate import transferred_saved_config_fd4, _read, MAX_XML
    from shared_apply_operation import (_validate_record, _stopped_found_preimage_pin,
        _stopped_found_prepared_image, FOUND_FILE_PHASES, FOUND_RESTORING)
    from shared_apply_seal import _stat

    keys = {"schema", "phase", "detail", "previous", "manifest", "previous_manifest", "found"}
    # Only an installed, inert candidate may reconcile an uncertain save
    # against the distinct prior Config; ordinary file/forward readers stay fenced.
    saving = (installed_tree and not restore_intent and recovery and
              type(record) is dict and record.get("phase") == "found-config-saving")
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or type(record) is not dict or
            type(recovery) is not bool or (recovery and not (prefix and file_phase)) or
            set(record) != (keys | {"stopped_predecessor"} if prefix else keys) or
            record["phase"] not in ({"activating", FOUND_RESTORING} | FOUND_FILE_PHASES |
                ({"found-config-saving"} if saving else set())
                if file_phase and prefix else {"activating" if prefix else "prepared"})):
        raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_SCOPE")
    _validate_record(record)
    if installed_tree and (not prefix or not file_phase or
            (saving and record["detail"]["base"] == record["detail"]["candidate"]) or
            (not saving and record["phase"] != (FOUND_RESTORING if restore_intent else "found-files-written")) or
            (restore_intent and record["found"].get("restoring") != {}) or
            record["stopped_predecessor"].get("found_launch_claimed") is not True):
        raise QuiescentPreimageRefused("STOPPED_FOUND_INSTALLED_TREE_SCOPE")
    detail, prior = record["detail"], record["previous"]
    pin, old_pin = record["manifest"], record["previous_manifest"]
    if (pin["schema"] != 1 or old_pin["schema"] != 1 or
            detail["page"] != "strategies" or prior["page"] != "strategies" or
            detail["base"] != config_digest or prior["candidate"] != config_digest or
            record["found"].get("runtime_mode") != "1" or
            ((detail["base"] == detail["candidate"]) != (detail["changed_fields"] == []))):
        raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_OWNER_SCOPE")
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    old_work, work = WORK / prior["id"], WORK / detail["id"]
    old_release, release = old_work / "release", work / "release"
    name = COMMON_ACTIVE.name
    backup_root = COMMON_ACTIVE.with_name("runtime-v2-backups")

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_WAL_CHANGED")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        old, new = (json.loads(_verify_original_pinned_root(detail=d, binding=p,
                    parent=WORK, owner_uid=0))["service"]
                    for d, p in ((prior, old_pin), (detail, pin)))
        if (type(old["enabled"]) is not bool or new["enabled"] is not True or
                old["target_mode"] not in ("all", "list") or
                new["target_mode"] not in ("all", "list") or
                (not old["enabled"] and (detail["base"] == detail["candidate"] or
                    "general.enabled" not in detail["changed_fields"])) or
                inspect_inert_release(release, owner_uid=0) != "inactive"):
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_INERT_SCOPE")
        # Compare the same inherited descriptor, never call PHP preflight
        # while Config is held. The original prior sealed XML is the source.
        config = transferred_saved_config_fd4(
            _read(old_work / "candidate.xml", 0, MAX_XML), config_fd)
        _stat(COMMON_ACTIVE.parent, 0, directory=True)
        if _present(backup_root):
            _stat(backup_root, 0, directory=True)
        backup = backup_root / f"{name}-{detail['id']}"
        if (any(p.name.startswith((f".{name}.stage.", f".{name}.old.",
                                   f"{name}.rollback-old."))
                for p in COMMON_ACTIVE.parent.iterdir()) or
                (not installed_tree and _present(backup)) or
                _present(backup_root / f"{name}-{detail['id']}-aborted-stage")):
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_ATOMIC_RESIDUE")
        if any((m["rule_base"], m["rule_max"]) != (19000, 19099)
               for m in (shared_release_manifest(old_release), shared_release_manifest(release))):
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_KERNEL_SCOPE")
        if installed_tree:
            if not _present(backup) or not _present(COMMON_ACTIVE):
                raise QuiescentPreimageRefused("STOPPED_FOUND_INSTALLED_TREE_REQUIRED")
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            tree = _full_prior_tree(old_work, backup, 0)
            candidate_tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
            if tree == candidate_tree:
                raise QuiescentPreimageRefused("STOPPED_FOUND_INSTALLED_TREE_AMBIGUOUS")
            if inspect_inert_release(old_release, owner_uid=0) != "inactive":
                raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_INERT_SCOPE")
            _safe_empty_directory(PRODUCER_ROOT, 0)
            kernel = _empty_kernel(old_release)
        else:
            tree, kernel = _attest_bound_inert_found_predecessor(record)
            candidate_tree = None
        if _empty_kernel(release) != kernel:
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_KERNEL_CHANGED")
        # The canonical actuator may load IPFW after consuming the launch
        # claim. An empty loaded kernel can represent the same STOPPED owner,
        # but only for recovery and only with the safe native default policy.
        # Keep the actual observation for the repeated census below.
        historical_absent = (prefix and recovery and
            record["stopped_predecessor"].get("found_launch_claimed") is True and
            record["stopped_predecessor"]["found_preimage"]["kernel_state"] == "native-kernel-absent")
        if historical_absent and kernel == "native-managed-kernel-empty":
            if _run(subprocess.run, ["/sbin/sysctl", "-n",
                    "net.inet.ip.fw.default_to_accept"]) != "1\n":
                raise QuiescentPreimageRefused("STOPPED_FOUND_RECOVERY_IPFW_POLICY")
        wan = _sealed_candidate_wan(record, parent=WORK, owner_uid=0,
                                    config_fd=config_fd, inert=True)
        # Restore only to the same pinned inert owner. IP availability is a
        # forward Start prerequisite, not a prerequisite for returning to STOPPED.
        # The resolved device and full original preimage remain pinned below.
        if not recovery:
            _require_candidate_wan_address(wan)
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        if (store.read() != record or transferred_saved_config_fd4(
                _read(old_work / "candidate.xml", 0, MAX_XML), config_fd) != config):
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_CONFIG_CHANGED")
        return QuiescentPreimage(detail["id"], pin["root_sha256"], prior["id"], tree,
            detail["base"], detail["candidate"], wan, "committed-stopped", kernel,
            "inert-no-producer-data"), config, candidate_tree

    first = observe()
    if observe() != first:
        raise QuiescentPreimageRefused("STOPPED_FOUND_PREPARED_OBSERVATION_CHANGED")
    observed = first[0]
    proof = observed
    if prefix:
        # Reconstruct only the immutable PREPARED image used by the original
        # hash domain, never an alternative journal or a new operation.
        prepared = _stopped_found_prepared_image(record)
        # A consumed attempt does not change the preimage hash domain or
        # authorize a replay. The full current WAL is checked by observe().
        marker = {k: v for k, v in record["stopped_predecessor"].items()
                  if k not in ("found_launch_claimed", "activated_sha256")}
        # Compare the complete historical pin, projecting only the one
        # qualified kernel transition. No WAL rewrite or renewed claim.
        if (recovery and record["stopped_predecessor"].get("found_launch_claimed") is True and
                marker["found_preimage"]["kernel_state"] == "native-kernel-absent" and
                observed.kernel_state == "native-managed-kernel-empty"):
            proof = replace(observed, kernel_state="native-kernel-absent")
        if _stopped_found_preimage_pin(prepared, proof) != marker:
            raise QuiescentPreimageRefused("STOPPED_FOUND_PREWRITE_PIN_CHANGED")
    if installed_tree:
        return _StoppedFoundInstalledTreeEvidence(proof, first[2],
            observed_kernel_state=observed.kernel_state)
    return proof


def _attest_quiescent(*, generation: str, native: NativeParity,
                      effective: EffectiveSnapshot, enabled: bool,
                      parent: Path, journal_root: Path, owner_uid: int,
                      active: Path, backups: Path, producer: Path, epochs: Path,
                      pidfiles: tuple[Path, ...],
                      runner=subprocess.run) -> QuiescentPreimage:
    try:
        store = SharedApplyOperation(journal_root, owner=owner_uid)
        before = store.read()
        if (type(enabled) is not bool or type(native) is not NativeParity or
                native.mode not in ("all", "list", "auto") or
                type(before) is not dict or before.get("phase") != "prepared" or
                "found" in before or type(before.get("manifest")) is not dict or
                type(before.get("detail")) is not dict or
                before["detail"].get("id") != generation):
            raise QuiescentPreimageRefused("QUIESCENT_ORIGINAL_BOUND_REQUIRED")
        schema3 = native.mode == "auto" and enabled
        if before["manifest"].get("schema") != (2 if schema3 else 1):
            raise QuiescentPreimageRefused("QUIESCENT_BOUND_MODE_MISMATCH")
        from shared_apply_operation import _running_auto_retired_projection, _qualify_running_auto_linked_preimage
        from neutral_schema3_previous_physical import _recovery_prior_tree
        recovery = _running_auto_retired_projection(before)
        detail = before["detail"]
        old = before.get("previous")
        def prior_tree():
            return (_recovery_prior_tree(before, parent / old["id"], active, owner_uid)
                    if recovery else _full_prior_tree(parent / old["id"], active, owner_uid))
        if old is not None and old["candidate"] != detail["base"]:
            raise QuiescentPreimageRefused("QUIESCENT_PREVIOUS_BASE_MISMATCH")
        args = dict(generation=generation, native=native, effective=effective,
                    enabled=enabled, parent=parent, journal_root=journal_root,
                    owner_uid=owner_uid)
        def observe():
            retired_digest = idle_producer = None
            _zero_processes(pidfiles, runner=runner)
            if old is None:
                root = _attest_bound_candidate(**args, mode=native.mode, schema3=schema3)
                _cold_files(active, backups, producer, epochs, owner_uid)
                if any(item.name != generation for item in parent.iterdir()):
                    raise QuiescentPreimageRefused("QUIESCENT_OLD_WORK_RESIDUE")
                config = _qualified_config(
                    _native_preflight(generation, detail["page"]), detail, enabled)
                wan = (_first_learning_candidate_wan(before, parent=parent, owner_uid=owner_uid,
                           **({} if schema3 else {"inert": True})) if enabled else None)
                old_hash = None
                old_state, retirement = "first-install-empty", "no-prior-data"
            else:
                # Ordinary changed-WAN START has no live predecessor. The
                # PREPARED proof must name the same candidate device that
                # the inherited FD4 guard will later reattest, not the
                # saved old selection. Other routes keep saved-WAN semantics.
                changed_stopped_wan = (
                    enabled and native.mode in ("all", "list") and
                    before["manifest"].get("schema") == 1 and
                    before.get("previous_manifest", {}).get("schema") == 1 and
                    detail["page"] == "strategies" and old["page"] == "strategies" and
                    detail["base"] != detail["candidate"] and
                    "general.waninterface" in detail["changed_fields"])
                saved = _attest_saved_wan(**args, stopped_candidate_wan=True) if changed_stopped_wan else _attest_saved_wan(**args)
                if (type(saved) is not SavedWanPreimageReceipt or
                        saved.generation != generation or
                        saved.previous_state != "stopped" or
                        saved.previous_generation != old["id"] or
                        saved.config_base_sha256 != old["candidate"] or
                        saved.root_sha256 != before["manifest"]["root_sha256"] or
                        saved.authorization != "NONE" or
                        saved.physical_transition_allowed or saved.promotion_allowed):
                    raise QuiescentPreimageRefused("QUIESCENT_STOPPED_OWNER_REQUIRED")
                root = saved
                config = (saved.config_base_sha256, saved.config_candidate_sha256)
                wan = saved.verified_wan_device
                old_hash = prior_tree()
                if _present(active / MAP_NAME):
                    bound_learning = before.get("previous_manifest", {}).get("schema") == 2
                    if bound_learning:
                        retired_digest = _retired_ready_digest(epochs, old["id"], owner_uid)
                    _retired_ready(producer, owner_uid)
                    if bound_learning:
                        idle_producer = _observe_idle_producer(producer, owner_uid)
                        if (idle_producer is None or _retired_ready_digest(
                                epochs, old["id"], owner_uid) != retired_digest):
                            raise QuiescentPreimageRefused("QUIESCENT_RETIREMENT_READY_CHANGED")
                    retirement = "original-epoch-ack-retired"
                else:
                    # Original inert classifier rejects native auto flags
                    # without the matching map. Do not infer an empty queue
                    # from List mode: require no unexplained producer bytes.
                    if inspect_inert_release(active, owner_uid=owner_uid) != "inactive":
                        raise QuiescentPreimageRefused("QUIESCENT_INERT_OWNER_INVALID")
                    idle_producer = _observe_idle_producer(producer, owner_uid)
                    retirement = ("inert-no-producer-data" if idle_producer is None else
                                  "inert-idle-producer")
                old_state = "committed-stopped"
            kernel = _empty_kernel(parent / generation / "release")
            _zero_processes(pidfiles, runner=runner)
            if old is None:
                _cold_files(active, backups, producer, epochs, owner_uid)
                if any(item.name != generation for item in parent.iterdir()):
                    raise QuiescentPreimageRefused("QUIESCENT_OLD_WORK_RESIDUE")
            else:
                if prior_tree() != old_hash:
                    raise QuiescentPreimageRefused("QUIESCENT_ACTIVE_TREE_CHANGED")
            if ((enabled and (type(wan) is not str or not _DEVICE.fullmatch(wan) or
                              wan in _WAN_STATE_MARKERS)) or
                    (not enabled and wan is not None) or
                    root.root_sha256 != before["manifest"]["root_sha256"] or
                    config[:2] != (detail["base"], detail["candidate"]) or
                    store.read() != before):
                raise QuiescentPreimageRefused("QUIESCENT_ORIGINAL_PROOF_CHANGED")
            return QuiescentPreimage(generation, root.root_sha256,
                None if old is None else old["id"], old_hash,
                config[0], config[1], wan, old_state, kernel, retirement,
                retired_ready_sha256=retired_digest, idle_producer=idle_producer)
        first = observe()
        if (observe() != first or
                _attest_bound_candidate(**args, mode=native.mode, schema3=schema3).root_sha256 !=
                first.root_sha256 or store.read() != before):
            raise QuiescentPreimageRefused("QUIESCENT_PREIMAGE_RACED")
        if recovery:
            _qualify_running_auto_linked_preimage(before, first)
        return first
    except (QuiescentPreimageRefused, SavedWanPreimageRefused,
            BoundRootRefused, PreviousPhysicalRefused, SharedOperationError,
            SharedBundleError, VoiceFirewallError, GenerationRefused,
            MinuteRefused, OSError, TypeError, KeyError, ValueError, RuntimeError,
            subprocess.SubprocessError):
        raise QuiescentPreimageRefused("ORIGINAL_QUIESCENT_PREIMAGE_REFUSED") from None


@dataclass(frozen=True)
class StagedBoundRuntimeReceipt:
    generation: str
    root_sha256: str
    config_base_sha256: str
    release_sha256: str
    backup_sha256: str | None
    running: object
    kernel_state: str
    observed_config_sha256: str | None = None
    pretraffic_sha256: str | None = None
    retired_ready_sha256: str | None = None
    idle_producer: tuple | None = None


@dataclass(frozen=True)
class _StoppedFoundStagedEvidence:
    """In-flight joined readback, not a launch, Config or recovery permit."""
    runtime: StagedBoundRuntimeReceipt
    running_sha256: str
    authorization: str = "NONE"


def _attest_stopped_found_staged_locked(record: dict, *, preimage: QuiescentPreimage,
                                         config_fd: int, config_digest: str,
                                         destination_fd: int, config_stage: str | None = None) -> _StoppedFoundStagedEvidence:
    """Observe an already staged STOPPED+ON Found attempt under original P2.

    This is not a new caller of the physical actuator. Require the exact
    in-flight preimage and spent claim, not a reconstructed cold preimage.
    The ordinary staged/activated writer continues to refuse joined records.
    """
    if (type(destination_fd) is not int or destination_fd < 3 or
            destination_fd in (config_fd, 9)):
        raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_P2_SCOPE")
    return _observe_bound_quiescent_staged_under_fd9(record, preimage=preimage,
        config_fd=config_fd, config_digest=config_digest, _stopped_found_fd=destination_fd,
        _stopped_found_config_stage=config_stage)


@dataclass(frozen=True)
class _StoppedFoundRollbackEvidence:
    """In-flight candidate observation for rollback only; never forward staged evidence."""
    runtime: StagedBoundRuntimeReceipt
    process_identity: str | tuple | None
    authorization: str = "NONE"


def _attest_stopped_found_rollback_locked(record: dict, *, preimage: QuiescentPreimage,
                                           config_fd: int, config_digest: str,
                                           destination_fd: int) -> _StoppedFoundRollbackEvidence:
    """Qualify the same claimed installed candidate, including partial launch.

    No process or firewall mutation. Do not equate missing WAN address,
    missing pidfiles or a failed process observation with a restored owner.
    """
    if (type(destination_fd) is not int or destination_fd < 3 or
            destination_fd in (config_fd, 9)):
        raise QuiescentPreimageRefused("STOPPED_FOUND_ROLLBACK_P2_SCOPE")
    return _observe_bound_quiescent_staged_under_fd9(record, preimage=preimage,
        config_fd=config_fd, config_digest=config_digest,
        _stopped_found_fd=destination_fd, _stopped_found_rollback=True)


def attest_bound_quiescent_staged_under_fd9(record: dict, *, preimage: QuiescentPreimage,
                                            config_fd: int, config_digest: str,
                                            queue_fd: int | None = None,
                                            saved: bool = False,
                                            _auto_remove_recovery: bool = False,
                                            _auto_remove_cold: bool = False) -> StagedBoundRuntimeReceipt:
    """Original ordinary staged reader; joined Found stays fenced."""
    return _observe_bound_quiescent_staged_under_fd9(record, preimage=preimage,
        config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd, saved=saved,
        _auto_remove_recovery=_auto_remove_recovery, _auto_remove_cold=_auto_remove_cold)


def _observe_bound_quiescent_staged_under_fd9(record: dict, *, preimage: QuiescentPreimage,
                                            config_fd: int, config_digest: str,
                                            queue_fd: int | None = None,
                                            saved: bool = False,
                                            _auto_remove_recovery: bool = False,
                                            _auto_remove_cold: bool = False,
                                            _stopped_found_fd: int | None = None,
                                            _stopped_found_rollback: bool = False,
                                            _stopped_found_config_stage: str | None = None
                                            ) -> StagedBoundRuntimeReceipt | _StoppedFoundStagedEvidence | _StoppedFoundRollbackEvidence:
    """Reversible physical readback before Config::save, not cold recovery.

    Use the original in-flight quiescent preimage, not a reconstruction
    of the old state after installation. Inert and learning candidates
    from an empty or stopped predecessor qualify here, including an exact
    bound retired learning predecessor. Learning or retired history borrows
    the original queue acquired BEFORE Config, not a second flock.
    No PHP calls, process signals, IPFW writes or journal mutations.
    """
    import sys
    import json
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import (
        verify_original_operation_pins, _verify_original_pinned_root, _original_plan_matches)
    from neutral_schema3_previous_physical import _running_native
    from voice_firewall_transaction import verify_staged_state
    from shared_apply_seal import _stat
    from auto_detect_owner import attest_bound_learning_staged_generation
    from auto_detect_post_drop import (_original_epoch_queue, _qualified_learning_sources,
        _auto_remove_recovery_pretraffic_history, _auto_remove_cold_pretraffic_history)
    from shared_apply_operation import (AUTO_REMOVE_COLD_POSTINSTALL_PHASES, AUTO_REMOVE_COLD_STAGED_PHASES,
        _auto_remove_cold_preimage, AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES,
        AUTO_REMOVE_RECOVERY_ACTIVATED, AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,
        _auto_remove_recovery_preimage)

    try:
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(record) is not dict or type(preimage) is not QuiescentPreimage or
                type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
                type(saved) is not bool or type(_auto_remove_recovery) is not bool or
                type(_auto_remove_cold) is not bool or (_auto_remove_cold and _auto_remove_recovery) or
                type(_stopped_found_rollback) is not bool or
                (_stopped_found_rollback and _stopped_found_fd is None) or
                _stopped_found_config_stage not in (None, "confirm", "saved", "final") or
                (_stopped_found_config_stage is not None and
                 (_stopped_found_fd is None or _stopped_found_rollback))):
            raise QuiescentPreimageRefused("BOUND_STAGED_NATIVE_SCOPE_REQUIRED")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
        joined = _stopped_found_fd is not None
        config_stage = _stopped_found_config_stage
        phases = (({None: "found-files-written", "confirm": "found-config-saving",
                    "saved": "found-config-saved", "final": "found-config-saved"}[config_stage],) if joined else
                  AUTO_REMOVE_COLD_POSTINSTALL_PHASES if _auto_remove_cold else
                  AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES if _auto_remove_recovery else ("activating","activated"))
        saving_rollback = (joined and _stopped_found_rollback and
            record["phase"] == "found-config-saving" and
            record["detail"]["base"] != record["detail"]["candidate"])
        if (store.read() != record or (record["phase"] not in phases and not saving_rollback) or
                ("found" in record) != joined or record.get("manifest", {}).get("schema") not in (1, 2) or
                record.get("previous_manifest", {}).get("schema", 1) not in (1, 2) or
                (saved and record["phase"] != "activated")):
            raise QuiescentPreimageRefused("BOUND_STAGED_ORDINARY_REQUIRED")
        detail, pin = record["detail"], record["manifest"]
        learning = pin["schema"] == 2
        retired = record.get("previous_manifest", {}).get("schema") == 2
        prior_idle = preimage.idle_producer
        if joined:
            from auto_detect_destination_commit import (
                _assert_inherited_destination_fd, _read_native_found_wal_context,
                _attest_found_after_locked, _qualified_shared_found_batch)
            from auto_detect_gui_hostlist import AUTO_LOCK
            from neutral_shared_apply_source_gate import transferred_saved_config_fd4, _read, MAX_XML
            from shared_apply_operation import _stopped_found_prepared_image, _stopped_found_preimage_pin
            observed_digest = detail["base"] if config_stage is None else detail["candidate"]
            marker = {k: v for k, v in record.get("stopped_predecessor", {}).items()
                      if k != "activated_sha256"}
            if (saved or _auto_remove_cold or _auto_remove_recovery or config_fd != 4 or
                    queue_fd is not None or type(_stopped_found_fd) is not int or
                    _stopped_found_fd < 3 or _stopped_found_fd in (config_fd, 9) or
                    learning or retired or config_digest != observed_digest or
                    marker != {
                        **_stopped_found_preimage_pin(_stopped_found_prepared_image(record), preimage),
                        "found_launch_claimed": True}):
                raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_SCOPE")
            _assert_inherited_destination_fd(_stopped_found_fd, AUTO_LOCK, 0)
            found_store, current, _raw, rows, targets, attest = _read_native_found_wal_context(
                detail["id"], config_fd, running=False, stopped=True)
            if (current != record or not any(row[0] != row[1] for row in
                    _qualified_shared_found_batch(rows).values())):
                raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_INTENT_CHANGED")

            def joined_source():
                _assert_inherited_destination_fd(_stopped_found_fd, AUTO_LOCK, 0)
                if (found_store.read() != record or store.read() != record or attest() is not True or
                        not _attest_found_after_locked(rows, targets, record, uid=0)):
                    raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_POSTIMAGE_CHANGED")
                config_owner = record["previous"]["id"] if config_stage is None else detail["id"]
                config = transferred_saved_config_fd4(
                    _read(WORK / config_owner / "candidate.xml", 0, MAX_XML), config_fd)
                wan = _sealed_candidate_wan(record, parent=WORK, owner_uid=0,
                                            config_fd=config_fd, inert=True)
                if not _stopped_found_rollback:
                    _require_candidate_wan_address(wan)
                if config_stage is not None:
                    from neutral_schema3_saved_wan_preimage import _native_wan_locked
                    if _native_wan_locked(config_fd) != wan:
                        raise QuiescentPreimageRefused("STOPPED_FOUND_SAVED_WAN_CHANGED")
                if (wan != preimage.verified_wan_device or store.read() != record or
                        attest() is not True or not _attest_found_after_locked(rows, targets, record, uid=0)):
                    raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_SOURCE_CHANGED")
                _assert_inherited_destination_fd(_stopped_found_fd, AUTO_LOCK, 0)
                return config, wan
        if _auto_remove_recovery and (saved or config_fd != 4 or queue_fd != 3 or
                not learning or not retired or
                record["auto_remove_recovery"]["activation"].get("launch_claimed") is not True or
                _auto_remove_recovery_preimage(record) != preimage):
            raise QuiescentPreimageRefused("AUTO_REMOVE_RECOVERY_STAGED_PREIMAGE_REQUIRED")
        if _auto_remove_cold and (saved or config_fd != 4 or queue_fd != 3 or
                not learning or not retired or
                record["auto_remove_cold_activation"].get("launch_claimed") is not True or
                _auto_remove_cold_preimage(record) != preimage):
            raise QuiescentPreimageRefused("AUTO_REMOVE_COLD_STAGED_PREIMAGE_REQUIRED")
        if "linked_learning" in record:
            from shared_apply_operation import _linked_learning_preimage
            if _linked_learning_preimage(record) != preimage:
                raise QuiescentPreimageRefused("S13_CHANGED_AUTO_STAGED_DURABLE_PREIMAGE_CHANGED")
        if "stopped_predecessor" in record:
            from shared_apply_operation import _stopped_idle_producer_digest
            pinned_idle = record["stopped_predecessor"].get("idle_producer_sha256")
            if pinned_idle != (None if prior_idle is None else
                               _stopped_idle_producer_digest(prior_idle)):
                raise QuiescentPreimageRefused("S13_STOPPED_STAGED_IDLE_PIN_CHANGED")
            if record["stopped_predecessor"].get("retired_ready_sha256") != preimage.retired_ready_sha256:
                raise QuiescentPreimageRefused("S13_STOPPED_STAGED_RETIRED_PIN_CHANGED")
        needs_queue = learning or retired or prior_idle is not None
        if ((needs_queue and (type(queue_fd) is not int or queue_fd < 3 or
                              queue_fd in (9, config_fd))) or
                (not needs_queue and queue_fd is not None)):
            raise QuiescentPreimageRefused("BOUND_STAGED_ORIGINAL_QUEUE_SCOPE_REQUIRED")
        prior = record.get("previous")
        old_id = None if prior is None else prior["id"]
        if (preimage.generation != detail["id"] or preimage.root_sha256 != pin["root_sha256"] or
                preimage.config_base_sha256 != detail["base"] or
                config_digest != detail["candidate" if saved or config_stage is not None else "base"] or
                preimage.config_candidate_sha256 != detail["candidate"] or
                preimage.previous_generation != old_id or preimage.authorization != "NONE" or
                preimage.physical_transition_allowed or preimage.promotion_allowed or
                preimage.original_executor_recheck_required is not True or
                preimage.kernel_state not in ("native-kernel-absent", "native-managed-kernel-empty") or
                (prior is None and (preimage.old_state != "first-install-empty" or
                                    preimage.retirement_state != "no-prior-data" or
                                    preimage.previous_release_sha256 is not None or
                                    prior_idle is not None)) or
                (prior is not None and (preimage.old_state != (
                                            "auto-remove-cold-stopped" if _auto_remove_cold else
                                            "auto-remove-recovery-stopped" if _auto_remove_recovery else "committed-stopped") or
                                        preimage.retirement_state != (
                                            "original-auto-remove-cold-epoch-retired" if _auto_remove_cold else
                                            "original-auto-remove-two-epochs-retired" if _auto_remove_recovery else
                                            ("original-epoch-ack-retired" if retired else
                                             ("inert-idle-producer" if prior_idle is not None else
                                              "inert-no-producer-data"))) or
                                        prior["candidate"] != detail["base"])) or
                (retired != (preimage.retired_ready_sha256 is not None)) or
                (retired and prior_idle is None) or
                (prior_idle is not None and (type(prior_idle) is not tuple or
                                             len(prior_idle) != 2 or
                                             any(type(row) is not tuple or len(row) != 4
                                                 for row in prior_idle)))):
            raise QuiescentPreimageRefused("BOUND_STAGED_PREIMAGE_CHANGED")
        work = WORK / detail["id"]
        release = work / "release"
        name = COMMON_ACTIVE.name
        backup = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{detail['id']}"
        stage = COMMON_ACTIVE.parent / f".{name}.stage.{detail['id']}"
        parked = COMMON_ACTIVE.parent / f".{name}.old.{detail['id']}"

        def observe():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != record:
                raise QuiescentPreimageRefused("BOUND_STAGED_OWNER_CHANGED")
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
            if joined:
                source_before = joined_source()
                if (any(p.name.startswith((f".{name}.stage.", f".{name}.old.",
                                           f"{name}.rollback-old.")) for p in COMMON_ACTIVE.parent.iterdir()) or
                        _present(backup.with_name(backup.name + "-aborted-stage"))):
                    raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_RESIDUE")
            if _auto_remove_recovery or _auto_remove_cold:
                from auto_detect_owner import _secure_bytes
                from neutral_shared_apply_source_gate import transferred_saved_config_fd4
                from neutral_schema3_saved_wan_preimage import _native_wan_locked
                xml = _secure_bytes(work / "candidate.xml", 16777216, 0)
                if (transferred_saved_config_fd4(xml,config_fd)[0] != xml or
                        _native_wan_locked(config_fd) != preimage.verified_wan_device):
                    raise QuiescentPreimageRefused("AUTO_REMOVE_RECOVERY_STAGED_CONFIG_WAN_CHANGED")
            root = json.loads(_verify_original_pinned_root(
                detail=detail, binding=pin, parent=WORK, owner_uid=0))
            service = root["service"]
            enabled = preimage.verified_wan_device is not None
            if (root["schema"] != pin["schema"] or root["generation"] != detail["id"] or
                    service["enabled"] is not enabled or
                    service["target_mode"] not in ("all", "list", "auto") or
                    learning != (enabled and service["target_mode"] == "auto") or
                    (not learning and inspect_inert_release(release, owner_uid=0) != "inactive")):
                raise QuiescentPreimageRefused("BOUND_STAGED_ROOT_MODE_CHANGED")
            _stat(COMMON_ACTIVE.parent, 0, directory=True)
            _stat(backup.parent, 0, directory=True)
            tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
            if _present(stage) or _present(parked):
                raise QuiescentPreimageRefused("BOUND_STAGED_ATOMIC_RESIDUE")
            old_tree = None
            if prior is None:
                # The pristine gate also allows an empty active directory.
                _safe_empty_directory(backup, 0)
            else:
                old_work = WORK / prior["id"]
                if (not _original_plan_matches(parent=WORK, generation=prior["id"],
                                               journal={"detail": prior}, owner_uid=0) or
                        (not retired and
                         inspect_inert_release(old_work / "release", owner_uid=0) != "inactive")):
                    raise QuiescentPreimageRefused("BOUND_STAGED_PREVIOUS_SOURCE_CHANGED")
                from shared_apply_operation import _running_auto_retired_projection
                from neutral_schema3_previous_physical import _recovery_prior_tree
                if _auto_remove_recovery or _auto_remove_cold:
                    # Historical pretraffic verifier below also rechecks the
                    # sealed projection, both archives and exact backup layout.
                    from shared_apply_seal import _release_hash
                    old_tree = _release_hash(backup, 0)
                else:
                    old_tree = (_recovery_prior_tree(record, old_work, backup, 0)
                                if _running_auto_retired_projection(record)
                                else _full_prior_tree(old_work, backup, 0))
                if old_tree != preimage.previous_release_sha256:
                    raise QuiescentPreimageRefused("BOUND_STAGED_BACKUP_CHANGED")
                if joined and (tree == old_tree or any(
                        (m["rule_base"], m["rule_max"]) != (19000, 19099) for m in
                        (shared_release_manifest(old_work / "release"), shared_release_manifest(release)))):
                    raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_TREE_SCOPE")
            idle = None
            if not learning:
                if prior_idle is not None:
                    queue, receipts = _original_epoch_queue()
                    with queue.inherited_exclusive(queue_fd):
                        if retired:
                            _verify_retired_history(record, queue, receipts, preimage.retired_ready_sha256)
                        idle = _verify_idle_producer(queue, receipts)
                        if idle != prior_idle:
                            raise QuiescentPreimageRefused("BOUND_STAGED_IDLE_PRODUCER_CHANGED")
                else:
                    _safe_empty_directory(PRODUCER_ROOT, 0)
            process = pretraffic = None
            if enabled:
                if _stopped_found_rollback:
                    # Classify only explicit, complete native owner shapes. A
                    # failed full observation must not fall through to a weaker
                    # process identity or infer absence from a stale pidfile.
                    from neutral_schema3_previous_physical import _running_native_engine_only
                    child, monitor, daemon = (_present(p) for p in
                        (CHILD_PID, MONITOR_PID, DAEMON_PID))
                    if not (child or monitor or daemon):
                        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                    elif child and not monitor and not daemon:
                        process = _running_native_engine_only(release, owner_uid=0,
                            child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID,
                            daemon_pidfile=DAEMON_PID)
                    elif child and monitor:
                        process = _running_native(release, owner_uid=0,
                            child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
                    else:
                        raise QuiescentPreimageRefused("STOPPED_FOUND_ROLLBACK_PROCESS_RESIDUE")
                else:
                    process = _running_native(release, owner_uid=0,
                                              child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
                desired = shared_release_manifest(release)
                if desired["rule_base"] != 19000 or desired["rule_max"] not in (19010, 19099):
                    raise QuiescentPreimageRefused("BOUND_STAGED_KERNEL_SCOPE_INVALID")
                empty = {"rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}}
                # Stopped prior has an empty physical kernel, even when its
                # sealed manifest describes previously enabled Voice rules.
                if _stopped_found_rollback:
                    # Only the complete old empty kernel or the complete
                    # reversible staged candidate is qualified. A mixed or
                    # unreadable image stays refused, not "already stopped".
                    try:
                        kernel = _empty_kernel(release)
                    except VoiceFirewallError:
                        verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
                        kernel = "native-managed-kernel-staged"
                elif config_stage == "saved":
                    from voice_firewall_transaction import plan_postcommit_cleanup
                    plan_postcommit_cleanup(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
                    kernel = "native-managed-kernel-saved"
                elif config_stage == "final":
                    from voice_firewall_transaction import verify_prior_state
                    verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), desired, desired)
                    kernel = "native-managed-kernel-final"
                else:
                    verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
                    kernel = "native-managed-kernel-staged"
                if learning:
                    def attest():
                        return attest_bound_learning_staged_generation(record, config_fd)

                    proof = attest()
                    if (proof.generation != detail["id"] or proof.operation_id != detail["id"] or
                            proof.owner_candidate_sha256 != detail["candidate"] or
                            (proof.owner.pid, proof.owner.started) != (process.pid, process.started)):
                        raise QuiescentPreimageRefused("BOUND_STAGED_LEARNING_OWNER_CHANGED")
                    _, names = _qualified_learning_sources(proof.learning, PRODUCER_ROOT)
                    if _auto_remove_recovery and _auto_remove_recovery_pretraffic_history(
                            record, work, queue_fd, names, preparing=False) != preimage.retired_ready_sha256:
                        raise QuiescentPreimageRefused("AUTO_REMOVE_RECOVERY_STAGED_HISTORY_CHANGED")
                    if _auto_remove_cold and _auto_remove_cold_pretraffic_history(
                            record,work,queue_fd,names,preparing=False) != preimage.retired_ready_sha256:
                        raise QuiescentPreimageRefused("AUTO_REMOVE_COLD_STAGED_HISTORY_CHANGED")
                    queue, receipts = _original_epoch_queue(names)
                    with queue.inherited_exclusive(queue_fd):
                        if retired and not (_auto_remove_recovery or _auto_remove_cold):
                            _verify_retired_history(
                                record, queue, receipts, preimage.retired_ready_sha256)
                        pretraffic = receipts.verify_learning_running_pretraffic(
                            proof, queue, workspace=work, attest=attest)
                        if prior_idle is not None:
                            _verify_prior_idle_inode_identity(queue, prior_idle)
            else:
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                kernel = _empty_kernel(release)
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != record:
                raise QuiescentPreimageRefused("BOUND_STAGED_OWNER_CHANGED")
            if _auto_remove_recovery and record["phase"] in (
                    AUTO_REMOVE_RECOVERY_ACTIVATED,AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING):
                pins = record["auto_remove_recovery"]["staged"]
                if (pins["release_sha256"] != tree or pins["pretraffic_sha256"] != pretraffic or
                        pins["running_sha256"] != _first_running_digest(release,process,config_fd=config_fd)):
                    raise QuiescentPreimageRefused("AUTO_REMOVE_RECOVERY_STAGED_DURABLE_PIN_CHANGED")
            if _auto_remove_cold and record["phase"] in AUTO_REMOVE_COLD_STAGED_PHASES:
                pins = record["auto_remove_cold_staged"]
                if (pins["release_sha256"] != tree or pins["pretraffic_sha256"] != pretraffic or
                        pins["running_sha256"] != _first_running_digest(release,process,config_fd=config_fd)):
                    raise QuiescentPreimageRefused("AUTO_REMOVE_COLD_STAGED_DURABLE_PIN_CHANGED")
            receipt = StagedBoundRuntimeReceipt(detail["id"], pin["root_sha256"], detail["base"],
                                             tree, old_tree, process, kernel,
                                             config_digest, pretraffic,
                                             preimage.retired_ready_sha256, idle)
            if joined:
                if _stopped_found_rollback:
                    from neutral_schema3_previous_physical import (
                        CandidateEngineOnlyToken, _running_native_engine_only, _running_executable_identity)
                    from neutral_shared_apply_source_gate import _s10_native_bound_engine_readback
                    if process is None:
                        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                        identity = None
                    elif type(process) is CandidateEngineOnlyToken:
                        engine = _s10_native_bound_engine_readback()
                        identity = _running_executable_identity(process.pid, engine["engine_sha256"],
                            executable=Path(CHILD_EXEC), runner=subprocess.run)
                        if (_running_native_engine_only(release, owner_uid=0,
                                child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID,
                                daemon_pidfile=DAEMON_PID) != process or
                                _s10_native_bound_engine_readback() != engine):
                            raise QuiescentPreimageRefused("STOPPED_FOUND_ROLLBACK_ENGINE_CHANGED")
                    else:
                        identity = _first_running_digest(release, process, config_fd=config_fd)
                        if saving_rollback:
                            from auto_detect_destination_commit import _stopped_found_activation_digest
                            if (_stopped_found_activation_digest(_StoppedFoundStagedEvidence(receipt, identity)) !=
                                    record["stopped_predecessor"]["activated_sha256"]):
                                raise QuiescentPreimageRefused("STOPPED_FOUND_CONFIG_ROLLBACK_ACTIVATION_CHANGED")
                    evidence = _StoppedFoundRollbackEvidence(receipt, identity)
                else:
                    evidence = _StoppedFoundStagedEvidence(receipt,
                        _first_running_digest(release, process, config_fd=config_fd))
                    if config_stage is not None:
                        from auto_detect_destination_commit import _stopped_found_activation_digest
                        if _stopped_found_activation_digest(evidence) != record["stopped_predecessor"]["activated_sha256"]:
                            raise QuiescentPreimageRefused("STOPPED_FOUND_CONFIG_ACTIVATION_CHANGED")
                if (joined_source() != source_before or store.read() != record):
                    raise QuiescentPreimageRefused("STOPPED_FOUND_STAGED_SOURCE_CHANGED")
                return evidence, source_before
            return receipt

        first = observe()
        if observe() != first:
            raise QuiescentPreimageRefused("BOUND_STAGED_WITNESS_CHANGED")
        return first[0] if joined else first
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError,
            subprocess.SubprocessError):
        raise QuiescentPreimageRefused("BOUND_STAGED_PHYSICAL_ATTEST_REFUSED") from None


def _cold_recovery_trees(active: Path, generation: str, old_hash: str,
                         new_hash: str, *, phase: str, restored: bool,
                         owner_uid: int) -> tuple:
    """Read the existing atomic transaction paths before any recovery mutation.

    Both original seals have already qualified. Permit only an exact old
    or new active tree, a complete new stage and at most one exact old
    hold/backup. Never create, rename or remove anything here.
    """
    from shared_apply_seal import _stat, _release_hash

    _stat(active.parent, owner_uid, directory=True)
    name = active.name
    backup_root = active.with_name("runtime-v2-backups")
    if _present(backup_root):
        _stat(backup_root, owner_uid, directory=True)
    stage = active.parent / f".{name}.stage.{generation}"
    parked = active.parent / f".{name}.old.{generation}"
    backup = backup_root / f"{name}-{generation}"

    def read(path, allowed):
        if not _present(path):
            return None
        digest = _release_hash(path, owner_uid)
        if digest not in allowed:
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_ARTIFACT_CHANGED")
        return digest

    active_sha = read(active, (old_hash, new_hash))
    stage_sha = read(stage, (new_hash,))
    parked_sha = read(parked, (old_hash,))
    backup_sha = read(backup, (old_hash,))
    if parked_sha is not None and backup_sha is not None:
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_DUPLICATE_PRIOR")
    if restored:
        if active_sha != old_hash:
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_OLD_TREE_REQUIRED")
    elif active_sha is None:
        if (phase != "activating" or stage_sha is None or
                (parked_sha is None and backup_sha is None)):
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_RENAME_GAP_INVALID")
    elif active_sha != old_hash:
        if backup_sha is None or stage_sha is not None or parked_sha is not None:
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_INSTALLED_TREE_INVALID")
    return active_sha, stage_sha, parked_sha, backup_sha


def _observe_cold_retired_predecessor(record: dict) -> tuple:
    """Read-only cold recovery proof for an already retired learning owner.

    Called before any Config lock is retained. Borrow only the existing
    P2a lock; never create a queue, finalize an epoch or reclaim history.
    The original historical verifier checks the sealed prior generation,
    full terminal ACK chain and every archived source inode and byte.
    """
    from auto_detect_post_drop import _original_epoch_queue

    prior = record["previous"]
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise QuiescentPreimageRefused("BOUND_COLD_RETIRED_SCOPE_REQUIRED")
    with queue.exclusive(existing_only=True):
        ready = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
        _verify_retired_history(record, queue, receipts, ready)
        idle = _verify_idle_producer(queue, receipts)
        if _retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != ready:
            raise QuiescentPreimageRefused("BOUND_COLD_RETIRED_READY_CHANGED")
        return ready, idle


def _cold_rollback_config_image(record: dict, saved: dict) -> tuple:
    """Bind the old saved-model receipt to the sealed successor plan.

    The enclosing original FD9 recovery observes the complete physical
    state twice. Each read uses the same existing PHP Config owner, with
    no retained FD4 and no additional writer. An equal-image ACTIVATED
    is ambiguous: it must not enter automatic pre-save rollback.
    """
    import json
    from neutral_schema3_saved_wan_preimage import _qualify_ordinary_cold_config

    detail = record["detail"]
    raw = _native_call((
        "/usr/local/bin/php", str(SCRIPT / "shared_apply_config.php"),
        "ordinary-cold", detail["id"], detail["page"]))
    if not raw.endswith(b"\n") or raw.count(b"\n") != 1:
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_CONFIG_RECEIPT_INVALID")
    image, digest, enabled = _qualify_ordinary_cold_config(json.loads(raw), record)
    if (digest != saved["snapshot"] or enabled != saved["enabled"] or
            image not in ("base-image", "base-equals-candidate") or
            (image == "base-equals-candidate" and record["phase"] != "activating")):
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_CONFIG_OUTCOME_UNCERTAIN")
    return image, digest, enabled


def _cold_locked_producer(record: dict, queue_fd: int | None, *,
                          config_fd: int | None = None) -> tuple:
    """Observe the original producer without acquiring P2a after Config."""
    from auto_detect_post_drop import _original_epoch_queue

    # A RUNNING pin must never be treated as a legacy empty directory
    # after reboot, even if the original producer was lost.
    if "running_predecessor" in record and (
            "idle_producer_sha256" in record["running_predecessor"] or queue_fd is not None):
        from neutral_schema3_previous_physical import _attest_running_cutover_producer_locked
        if config_fd is None:
            raise QuiescentPreimageRefused("RUNNING_COLD_IDLE_CONFIG_SCOPE")
        return None, _attest_running_cutover_producer_locked(
            record, config_fd=config_fd, queue_fd=queue_fd)
    retired = record.get("previous_manifest", {}).get("schema") == 2
    stopped = "stopped_predecessor" in record
    pinned_idle = None
    if stopped:
        from shared_apply_operation import _validate_stopped_predecessor
        _validate_stopped_predecessor(record)
        pinned_idle = record["stopped_predecessor"].get("idle_producer_sha256")
        if (pinned_idle is None) != (queue_fd is None):
            raise QuiescentPreimageRefused("S13_STOPPED_IDLE_QUEUE_SCOPE_REQUIRED")
    if queue_fd is None:
        if retired:
            raise QuiescentPreimageRefused("BOUND_COLD_RETIRED_QUEUE_REQUIRED")
        _safe_empty_directory(PRODUCER_ROOT, 0)
        return None, None
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise QuiescentPreimageRefused("BOUND_COLD_RETIRED_SCOPE_REQUIRED")
    with queue.inherited_exclusive(queue_fd):
        ready = None
        if retired:
            ready = _retired_ready_digest(EPOCH_ROOT, record["previous"]["id"], 0)
            if stopped and ready != record["stopped_predecessor"]["retired_ready_sha256"]:
                raise QuiescentPreimageRefused("S13_STOPPED_RETIRED_READY_PIN_CHANGED")
            _verify_retired_history(record, queue, receipts, ready)
        idle = _verify_idle_producer(queue, receipts)
        if stopped:
            from shared_apply_operation import _stopped_idle_producer_digest
            if _stopped_idle_producer_digest(idle) != pinned_idle:
                raise QuiescentPreimageRefused("S13_STOPPED_IDLE_PRODUCER_PIN_CHANGED")
        if retired and _retired_ready_digest(EPOCH_ROOT, record["previous"]["id"], 0) != ready:
            raise QuiescentPreimageRefused("BOUND_COLD_RETIRED_READY_CHANGED")
        return (ready, idle) if retired else None, idle


def _observe_remove_saved_kernel(record: dict, release: Path) -> tuple:
    """A config-saved trial may have started its original stage cleanup.

    The caller has already attested the exact durable Remove rollback
    intent, installed candidate and cold process census. Only the original
    full committed image (possibly with exact remaining empty stages) or
    the exact original Stop cleanup suffix may be observed.
    """
    from voice_firewall_transaction import plan_postcommit_cleanup, plan_original_stop_cleanup
    if record["phase"] != "config-saved":
        raise QuiescentPreimageRefused("S13_REMOVE_SAVED_KERNEL_PHASE")
    empty, desired = _first_inert_staged_manifests(record, release)
    reader = FreeBSDIPFWAdapter(19000, 19099)
    try:
        steps = plan_postcommit_cleanup(reader, empty, desired)
    except VoiceFirewallError:
        prior, pending = plan_original_stop_cleanup(reader, desired)
        return ("stop-suffix", prior, pending)
    return ("saved-image", tuple((kind, name, tuple(values)) for kind, name, values in steps))


def attest_inert_bound_cold_recovery(record: dict, *, restored: bool,
                                     config_fd: int | None = None,
                                     config_digest: str | None = None,
                                     queue_fd: int | None = None,
                                     running_cold: bool = False,
                                     remove_rollback: bool = False,
                                     remove_forward: bool = False) -> None:
    """Qualify the existing original ordinary cold recovery route.

    Forward Remove borrows only the pristine old-tree observation under
    original FD9/FD4, not the resource rollback authority or recovery phases.

    Explicit running_cold is only the original locked RUNNING WAL route:
    both sealed All/List releases and EMPTY physical kernel are required.
    Never project a RUNNING predecessor into a STOPPED journal.


    Before the shell's existing parked/pristine/installed recovery, require
    exact pinned work, saved predecessor Config and no live process.
    An inert candidate may follow a pinned, fully retired learning owner
    only with the original archived ACK and empty producer proof. The
    original shell alone restores native staged IPFW and rename artifacts.
    Before terminal WAL restore require the whole old tree and empty
    kernel. Bind the old saved model to the candidate's original plan;
    an ambiguous equal-image ACTIVATED remains fenced. Learning
    candidates and Found remain outside this route.
    """
    from neutral_root_stage import (
        verify_original_operation_pins, _original_plan_matches, _verify_original_pinned_root)
    from shared_apply_seal import verify_seal
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    import json
    import sys

    require_lifecycle_lock()
    locked = config_fd is not None
    if ((locked and (not sys.platform.startswith("freebsd") or
                     os.geteuid() != 0 or type(config_fd) is not int or
                     config_fd < 3 or config_fd == 9 or
                     (queue_fd is not None and (type(queue_fd) is not int or
                      queue_fd < 3 or queue_fd in (9, config_fd))))) or
            (not locked and (config_digest is not None or queue_fd is not None))):
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_LOCK_SCOPE_INVALID")
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    phases = (("prepared", "activating", "activated", "config-saved", "committed")
              if remove_rollback else ("activating", "activated", "config-saved")
              if running_cold else ("activating", "activated"))
    if (type(running_cold) is not bool or type(remove_rollback) is not bool or
            type(remove_forward) is not bool or
            (remove_forward and (running_cold or remove_rollback or not restored or
                                 not locked or config_fd != 4)) or
            (running_cold and not locked) or
            (remove_rollback and (running_cold or not locked or config_fd != 4)) or
            type(restored) is not bool or type(record) is not dict or
            store.read() != record or record.get("phase") not in phases or "found" in record or
            ("running_predecessor" in record) != running_cold or
            record.get("manifest", {}).get("schema") != 1 or
            ("previous_manifest" in record and
             record["previous_manifest"]["schema"] not in (1, 2)) or
            type(record.get("previous")) is not dict or
            record["previous"]["candidate"] != record["detail"]["base"]):
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_OWNER_REQUIRED")

    marker = record.get("stopped_predecessor", {})
    resource = None
    if remove_rollback:
        from shared_apply_operation import native_attest_inert_remove_rollback
        if (record.get("previous_manifest", {}).get("schema") != 1 or
                (record["phase"] in ("activating", "activated", "config-saved") and
                 "remove_trial_sha256" not in marker)):
            raise QuiescentPreimageRefused("S13_REMOVE_COLD_PIN_REQUIRED")
        resource = native_attest_inert_remove_rollback(record)
    elif remove_forward:
        from shared_apply_operation import (_validate_stopped_predecessor,
                                            native_attest_inert_remove_pending)
        if (record["phase"] != "activating" or type(marker) is not dict or
                "remove_trial_sha256" not in marker or
                record.get("previous_manifest", {}).get("schema") != 1):
            raise QuiescentPreimageRefused("S13_REMOVE_FORWARD_COLD_SCOPE_REQUIRED")
        _validate_stopped_predecessor(record)
        resource = marker["remove_trial_sha256"]
        if native_attest_inert_remove_pending(record) != resource:
            raise QuiescentPreimageRefused("S13_REMOVE_FORWARD_COLD_RESOURCE_CHANGED")
    elif "remove_trial_sha256" in marker:
        raise QuiescentPreimageRefused("S13_REMOVE_COLD_EXPLICIT_SCOPE_REQUIRED")
    if running_cold:
        from shared_apply_operation import _validate_running_predecessor
        _validate_running_predecessor(record)
        if ("idle_producer_sha256" in record["running_predecessor"]) != (queue_fd is not None):
            raise QuiescentPreimageRefused("RUNNING_COLD_IDLE_QUEUE_SCOPE")

    def check_config_lock():
        if locked:
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            detail = record["detail"]
            if remove_rollback:
                if (config_digest != detail["base"] or config_digest != detail["candidate"] or
                        detail["changed_fields"] != [] or
                        native_attest_inert_remove_rollback(record) != resource):
                    raise QuiescentPreimageRefused("S13_REMOVE_COLD_CONFIG_OR_RESOURCE_CHANGED")
            elif remove_forward:
                if (config_digest != detail["base"] or config_digest != detail["candidate"] or
                        detail["changed_fields"] != [] or
                        native_attest_inert_remove_pending(record) != resource):
                    raise QuiescentPreimageRefused("S13_REMOVE_FORWARD_COLD_RESOURCE_CHANGED")
            elif running_cold:
                equal = detail["base"] == detail["candidate"]
                if ((equal and (detail["changed_fields"] != [] or
                                (restored and record["phase"] != "activating"))) or
                        (not equal and config_digest == detail["base"] and record["phase"] == "config-saved") or
                        (not equal and config_digest == detail["candidate"] and
                         (restored or record["phase"] not in ("activated", "config-saved"))) or
                        config_digest not in (detail["base"], detail["candidate"])):
                    raise QuiescentPreimageRefused("RUNNING_COLD_CONFIG_OUTCOME_UNCERTAIN")
            elif (config_digest != detail["base"] or
                    (detail["base"] == detail["candidate"] and record["phase"] != "activating")):
                raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_CONFIG_OUTCOME_UNCERTAIN")

    check_config_lock()

    def observe():
        require_lifecycle_lock()
        check_config_lock()
        if store.read() != record:
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_JOURNAL_CHANGED")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        old, new = record["previous"], record["detail"]
        old_work, new_work = WORK / old["id"], WORK / new["id"]
        seals = []
        retired = record.get("previous_manifest", {}).get("schema") == 2
        for detail, work in ((old, old_work), (new, new_work)):
            seals.append(verify_seal(work, owner=0))
            if not _original_plan_matches(
                    parent=WORK, generation=detail["id"],
                    journal={"detail": detail}, owner_uid=0):
                raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_SOURCE_CHANGED")
            if detail == old and retired:
                # The full historical verifier below qualifies the exact
                # schema3 map/epoch against this already pinned release.
                continue
            if inspect_inert_release(work / "release", owner_uid=0) != "inactive":
                raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_SOURCE_CHANGED")
        if running_cold or remove_rollback or remove_forward:
            old_root = json.loads(_verify_original_pinned_root(
                detail=old, binding=record["previous_manifest"], parent=WORK, owner_uid=0))
            new_root = json.loads(_verify_original_pinned_root(
                detail=new, binding=record["manifest"], parent=WORK, owner_uid=0))
            if (running_cold and old["candidate"] == new["candidate"] and
                    (new["changed_fields"] != [] or new_root["service"]["enabled"] is not True or
                     seals[0]["sha256"]["release"] != seals[1]["sha256"]["release"])):
                raise QuiescentPreimageRefused("RUNNING_COLD_UNCHANGED_RESTART_SCOPE")
            if (old_root["service"]["enabled"] is not True or
                    type(new_root["service"]["enabled"]) is not bool or
                    any(root["service"]["target_mode"] not in ("all", "list")
                        for root in (old_root, new_root)) or
                    (running_cold and seals[0]["sha256"]["release"] != record["running_predecessor"]["release_sha256"])):
                raise QuiescentPreimageRefused("RUNNING_COLD_PIN_CHANGED")
            if (remove_rollback or remove_forward) and (new_root["service"]["enabled"] is not True or
                    old_root["service"]["target_mode"] != new_root["service"]["target_mode"]):
                raise QuiescentPreimageRefused("S13_REMOVE_COLD_MODE_CHANGED")
            from auto_detect_destination_commit import (
                exclusive_destination_lock, _attest_managed_unchanged_found_locked)
            from auto_detect_gui_hostlist import AUTO_LOCK
            with exclusive_destination_lock(AUTO_LOCK, 0):
                _attest_managed_unchanged_found_locked(new_work, seals[1], 0)
            _reject_cold_recovery_residue(COMMON_ACTIVE)
            name = COMMON_ACTIVE.name
            allowed = {f".{name}.stage.{new['id']}", f".{name}.old.{new['id']}"}
            if any(item.name.startswith((f".{name}.stage.", f".{name}.old.",
                                          f"{name}.rollback-old.")) and item.name not in allowed
                   for item in COMMON_ACTIVE.parent.iterdir()):
                raise QuiescentPreimageRefused("RUNNING_COLD_FOREIGN_ATOMIC_RESIDUE")
            from shared_apply_seal import _release_hash
            archived = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{new['id']}-aborted-stage"
            if _present(archived) and (_release_hash(archived, 0) != seals[1]["sha256"]["release"] or
                    _present(COMMON_ACTIVE.parent / f".{name}.stage.{new['id']}") or
                    config_digest != new["base"]):
                raise QuiescentPreimageRefused("RUNNING_COLD_ARCHIVED_STAGE_CHANGED")
        saved_raw = saved = None
        if not locked:
            saved_raw = _native_call((
                "/usr/local/bin/php", str(SCRIPT / "shared_apply_config.php"),
                "saved", old["id"], old["page"]))
            saved = json.loads(saved_raw)
            if (type(saved) is not dict or set(saved) != {"result", "snapshot", "enabled"} or
                    saved["result"] != "committed" or saved["snapshot"] != old["candidate"] or
                    saved["enabled"] not in ("0", "1")):
                raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_CONFIG_CHANGED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        if locked:
            if running_cold and queue_fd is not None:
                retired_receipt, idle = _cold_locked_producer(record, queue_fd, config_fd=config_fd)
            else:
                retired_receipt, idle = _cold_locked_producer(record, queue_fd)
        else:
            retired_receipt = _observe_cold_retired_predecessor(record) if retired else None
            idle = (retired_receipt[1] if retired else
                    _observe_idle_producer(PRODUCER_ROOT, 0))
        # Refuse damaged/foreign stage, hold, backup and active trees before
        # the existing shell may mutate IPFW or rename anything. Repeat the
        # same read at terminal completion, not a separate recovery ledger.
        trees = _cold_recovery_trees(
            COMMON_ACTIVE, new["id"], seals[0]["sha256"]["release"],
            seals[1]["sha256"]["release"], phase=record["phase"],
            restored=restored, owner_uid=0)
        kernel = active_hash = None
        if remove_forward:
            old_hash, new_hash = (seal["sha256"]["release"] for seal in seals)
            if trees != (old_hash, None, None, None) or _present(archived):
                raise QuiescentPreimageRefused("S13_REMOVE_FORWARD_COLD_NOT_PRISTINE")
            if any((shared_release_manifest(work / "release")["rule_base"],
                    shared_release_manifest(work / "release")["rule_max"]) != (19000, 19099)
                   for work in (old_work, new_work)):
                raise QuiescentPreimageRefused("S13_REMOVE_FORWARD_COLD_KERNEL_SCOPE")
            if _empty_kernel(old_work / "release") != _empty_kernel(new_work / "release"):
                raise QuiescentPreimageRefused("S13_REMOVE_FORWARD_COLD_KERNEL_CHANGED")
        if remove_rollback:
            old_hash, new_hash = (seal["sha256"]["release"] for seal in seals)
            if record["phase"] == "prepared" and trees != (old_hash, None, None, None):
                raise QuiescentPreimageRefused("S13_REMOVE_PREPARED_NOT_PRISTINE")
            if any((shared_release_manifest(work / "release")["rule_base"],
                    shared_release_manifest(work / "release")["rule_max"]) != (19000, 19099)
                   for work in (old_work, new_work)):
                raise QuiescentPreimageRefused("S13_REMOVE_COLD_KERNEL_SCOPE")
            # Before touching a cold tree, the kernel must be EMPTY or the
            # exact reversible candidate from EMPTY in its installed layout.
            try:
                kernel = (_empty_kernel(old_work / "release"), _empty_kernel(new_work / "release"))
            except VoiceFirewallError:
                if (restored or record["phase"] not in ("activating", "activated", "config-saved") or
                        trees != (new_hash, None, None, old_hash)):
                    raise
                if record["phase"] == "config-saved":
                    kernel = _observe_remove_saved_kernel(record, new_work / "release")
                else:
                    from voice_firewall_transaction import verify_staged_state
                    empty, desired = _first_inert_staged_manifests(record, new_work / "release")
                    verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
                    kernel = "native-managed-kernel-staged"
        if running_cold:
            # Never infer the prior RUNNING kernel from a sealed manifest.
            # Both manifests must observe the full ordinary interval empty.
            if any(shared_release_manifest(work / "release")["rule_max"] != 19099
                   for work in (old_work, new_work)):
                raise QuiescentPreimageRefused("RUNNING_COLD_KERNEL_SCOPE")
            kernel = (_empty_kernel(old_work / "release"), _empty_kernel(new_work / "release"))
            if (config_digest == new["candidate"] and
                    (new["base"] != new["candidate"] or record["phase"] != "activating") and trees != (
                    seals[1]["sha256"]["release"], None, None, seals[0]["sha256"]["release"])):
                raise QuiescentPreimageRefused("RUNNING_COLD_SAVED_TREE_REQUIRED")
        if restored:
            active_hash = _full_prior_tree(old_work, COMMON_ACTIVE, 0)
            if active_hash != trees[0]:
                raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_ACTIVE_TREE_CHANGED")
            if not running_cold:
                kernel = _empty_kernel(old_work / "release")
        config_image = (config_digest if locked else _cold_rollback_config_image(record, saved))
        check_config_lock()
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        if store.read() != record:
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_JOURNAL_CHANGED")
        return seals, saved_raw, active_hash, kernel, idle, trees, retired_receipt, config_image

    if observe() != observe():
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_PREIMAGE_CHANGED")


def _run_bound_restore_joined(command, *, budget: float, capture_output: bool = False,
                              pass_fds: tuple[int, ...], input_data: bytes | None = None,
                              environment: dict[str, str] | None = None,
                              text_mode: bool = False) -> subprocess.CompletedProcess:
    """Deadline refuses success but cannot kill a physical shell/PHP parent.

    Both commands are synchronous, with no detached descendants. Wait for
    their completion even after timeout or interrupted receipt; never use
    subprocess.run(timeout=...), which kills only the direct child. This
    protects the original parent-owned FD9/P2a/Config locks on managed failures.
    """
    import time

    if text_mode and input_data is not None:
        raise ValueError("joined native byte input cannot use text mode")
    started = time.monotonic()
    output = subprocess.PIPE if capture_output else subprocess.DEVNULL
    with subprocess.Popen(command, stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL, stdout=output,
                          stderr=output, pass_fds=pass_fds, close_fds=True,
                          **({"env": environment} if environment is not None else {}),
                          **({"text": True} if text_mode else {})) as child:
        try:
            stdout, stderr = child.communicate(input=input_data, timeout=budget)
        except BaseException:
            # communicate(timeout) does NOT kill the child. Do not close
            # descriptors or unwind the original lock before joining it.
            child.communicate()
            raise
        if time.monotonic() - started >= budget:
            raise subprocess.TimeoutExpired(command, budget)
        return subprocess.CompletedProcess(command, child.returncode, stdout, stderr)


def _reject_cold_recovery_residue(active: Path) -> None:
    """A PID-scoped interrupted recovery is not an original operation-ID gap."""
    import re

    name = re.escape(active.name)
    if any(re.fullmatch(r"\." + name + r"\.(?:stage|old)\.[0-9]{1,10}|" +
                        name + r"\.rollback-old\.[0-9]+", item.name)
           for item in active.parent.iterdir()):
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_RESIDUE")



def _install_auto_remove_restore_tree_locked(record: dict, *, config_fd: int,
                                             queue_fd: int, attest) -> dict:
    """Reuse the original atomic installer after its original locked guard.

    Import-only physical segment. The caller must be the dedicated Remove
    coordinator and supply a fresh native Config/epoch/Found/FD/IPFW proof
    at each boundary, not a caller-controlled CLI flag. No WAL completion,
    resource return, new epoch, Start, or Config save occurs here.
    """
    import hashlib
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_origin_map import _capture_file
    from shared_apply_operation import (
        AUTO_REMOVE_RESTORING, native_read_auto_remove_restore_checkpoint)
    from shared_apply_seal import (
        MAX_BYTES, _stat, _hash_file, _release_hash, _retired_remove_restore_paths,
        _attest_retired_remove_restore_layout, _sync_retired_remove_tree)

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or not callable(attest) or
            type(record) is not dict or record.get("phase") != AUTO_REMOVE_RESTORING):
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_LOCK_SCOPE")
    detail = record["detail"]
    operation = detail["id"]
    old, trial = WORK / record["previous"]["id"], WORK / operation
    active = COMMON_ACTIVE
    marker = record["auto_remove_restore"]
    token, prior, source, stage, parked, archive = _retired_remove_restore_paths(record, active)
    inherited = (9, queue_fd, config_fd)

    def guard():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if native_read_auto_remove_restore_checkpoint(operation) != record:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_OWNER_CHANGED")
        if attest() is not True:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_NATIVE_REFUSED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        _empty_kernel(old / "release")
        _empty_kernel(trial / "release")
        if native_read_auto_remove_restore_checkpoint(operation) != record:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_OWNER_CHANGED")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)

    def observe():
        guard()
        return _attest_retired_remove_restore_layout(record, old, trial, active, owner=0)

    def run(script, *args, expected):
        command = ("/bin/sh", "-c", script, "zapret-auto-remove-restore",
                   str(SCRIPT / "backend/common.sh"), str(SCRIPT / "backend/atomic.sh"),
                   *(str(arg) for arg in args))
        try:
            reply = _run_bound_restore_joined(command, pass_fds=inherited,
                                              budget=60, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_OUTCOME_UNCERTAIN") from None
        if reply.returncode != 0 or reply.stdout != expected:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_OUTCOME_UNCERTAIN")

    state = observe()
    if observe() != state:
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_LAYOUT_CHANGED")
    if state == "pristine":
        # Materialize a deterministic detached SOURCE, not the live tree.
        # Original sealed backup remains immutable. An interrupted or
        # partial source is retained and refuses recovery; never overwrite it.
        source.mkdir(mode=0o700)
        run('. "$1"; . "$2"; atomic_copy_tree "$3" "$4"', prior, source, expected=b"")
        if _release_hash(source, 0) != marker["previous_tree_sha256"]:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_SOURCE_COPY_CHANGED")
        for relative, before, after in marker["managed_postimages"]:
            target = source / relative
            data = _capture_file(active / relative, limit=MAX_BYTES, owner_uid=0)
            if (hashlib.sha256(data).hexdigest() != after or
                    _hash_file(target, 0, MAX_BYTES) != before):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_POSTIMAGE_CHANGED")
            if before == after:
                continue
            info = _stat(target, 0)
            fd = os.open(target, os.O_WRONLY | os.O_NOFOLLOW)
            try:
                actual = os.fstat(fd)
                if (actual.st_dev, actual.st_ino) != (info.st_dev, info.st_ino):
                    raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_SOURCE_INODE_CHANGED")
                os.ftruncate(fd, 0)
                with os.fdopen(fd, "wb", closefd=False) as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                os.close(fd)
            if _hash_file(target, 0, MAX_BYTES) != after:
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_SOURCE_READBACK")
        if _release_hash(source, 0) != marker["restored_tree_sha256"]:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_SOURCE_CHANGED")
        _sync_retired_remove_tree(source, owner=0)
        state = "source-ready"
    if observe() != state:
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_LAYOUT_CHANGED")
    if state != "installed":
        # Every retry starts from one of the independently hash-qualified
        # complete original atomic layouts. No PID-named backup or replay
        # of an uncertain shell result. The current trial tree, even if
        # parked, is retained as the exact retired archive.
        _sync_retired_remove_tree(source, owner=0)
        if observe() != state:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_LAYOUT_CHANGED")
        if state == "source-ready":
            run('. "$1"; . "$2"; atomic_install_tree "$3" "$4" "$5" "$6"',
                source, active, archive.parent, token, expected=(str(archive)+"\n").encode())
        else:
            old_source = {"staged":active, "parked":parked, "backed-up":archive}[state]
            run('. "$1"; . "$2"; atomic_resume_tree "$3" "$4" "$5" "$6" "$7" "$8"',
                source, old_source, active, archive.parent, token, state,
                expected=(str(archive)+"\n").encode())
    if observe() != "installed":
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_INSTALLED_CHANGED")
    for tree in (active, archive, source):
        _sync_retired_remove_tree(tree, owner=0)
    # Sync the actual destination parent as well as the backup directory.
    if observe() != "installed":
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_INSTALLED_CHANGED")
    return {"operation_id":operation, "state":"installed",
            "restore_token":token, "restored_tree_sha256":marker["restored_tree_sha256"],
            "retired_trial_tree_sha256":marker["trial_tree_sha256"]}



def native_install_auto_remove_restore_locked(operation: str, witness: str, *,
                                              config_fd: int | None, queue_fd: int,
                                              verify_only: bool = False) -> dict:
    """Original Config-held physical recovery of a durably retired trial.

    Both historical epoch receipts are genuine, but neither is a live or
    committed owner. The actual pending WAL selects the physical trial
    location. Hold original P2a/Config/target locks across the complete
    read-only ACK/Found requalification and the joined atomic installer.
    Fsync the original tree-restored WAL before returning resource inodes.
    Do not complete RESTORED, clear the resource journal, save Config or Start.
    """
    import hashlib
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_learning_gc import qualified_completed_learning, _proof
    from auto_detect_learning_retirement import retired_learning_stopped
    from auto_detect_fd import _probe_original_inode
    from auto_detect_cursor_chain import CursorChain
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_destination_commit import DestinationCommit, _target, _file_identity
    from auto_detect_gui_hostlist import AUTO_HOSTLIST, AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS
    from neutral_root_stage import verify_original_operation_pins
    from auto_detect_origin_map import verify_learning_start_successor
    from shared_apply_operation import (
        OP_ID, DIGEST, AUTO_REMOVE_RESTORING, AUTO_REMOVE_TREE_RESTORED,
        AUTO_REMOVE_RECOVERY_ACTIVATING,
        _config_observation_witness, native_read_auto_remove_restore_checkpoint,
        _native_finish_auto_remove_tree_restore_locked, native_attest_auto_remove_rollback,
        _native_auto_remove_verification_scope, _attest_auto_remove_returned_history)
    from shared_apply_seal import (
        verify_seal, _retired_remove_restore_paths, _attest_retired_remove_restore_layout,
        _project_learning_tree)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (
        _return_auto_remove_inodes, attest_auto_remove_returned_resources)

    after_config_handoff = config_fd is None
    if (type(verify_only) is not bool or not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            (not verify_only if after_config_handoff else
             (type(config_fd) is not int or config_fd != 4)) or
            type(queue_fd) is not int or queue_fd != 3):
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_NATIVE_SCOPE")
    require_lifecycle_lock()
    if not after_config_handoff:
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    actual = None
    if verify_only:
        actual, record = _native_auto_remove_verification_scope(operation)
    else:
        record = native_read_auto_remove_restore_checkpoint(operation, allow_tree_restored=True)
    if after_config_handoff and (actual == record or
            actual["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATING or
            actual["auto_remove_recovery"]["activation"].get("launch_claimed") is not True):
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_HANDOFF_CLAIM_REQUIRED")
    if verify_only and record["phase"] != AUTO_REMOVE_TREE_RESTORED:
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORED_READONLY_PHASE")
    detail, prior = record["detail"], record["previous"]
    marker = record["auto_remove_restore"]
    old, trial = WORK / prior["id"], WORK / operation
    active = COMMON_ACTIVE
    _, _, _, _, parked, archive = _retired_remove_restore_paths(record, active)
    plan_sha = verify_seal(trial, owner=0)["sha256"]["plan.json"]
    if _config_observation_witness(detail, plan_sha, detail["candidate"]) != witness:
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_CONFIG_WITNESS")
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_QUEUE_SCOPE")
    expected_idle = tuple(tuple(row) for row in marker["idle_producer"])
    targets = {"auto":AUTO_HOSTLIST}
    targets.update({name:OWNED_ROOT / (name + ".txt") for name in KNOWN_HOSTLISTS})
    writer = DestinationCommit(receipts, queue, targets, AUTO_LOCK)

    def scope():
        require_lifecycle_lock()
        if not after_config_handoff:
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if ((verify_only and _native_auto_remove_verification_scope(operation)!=(actual,record)) or
                (not verify_only and native_read_auto_remove_restore_checkpoint(operation,
                    allow_tree_restored=True)!=record)):
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_WAL_CHANGED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))

    with queue.inherited_exclusive(queue_fd), writer.exclusive_targets():
        def observe():
            scope()
            verify_original_operation_pins(record=actual if verify_only else record, parent=WORK, owner_uid=0)
            verify_learning_start_successor(old, trial, detail["candidate"])
            if verify_seal(trial, owner=0)["sha256"]["plan.json"] != plan_sha:
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_PLAN_CHANGED")
            _empty_kernel(old / "release")
            _empty_kernel(trial / "release")
            if _verify_idle_producer(queue, receipts) != expected_idle:
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_IDLE_CHANGED")
            _verify_retired_history(record, queue, receipts, marker["previous_ready_sha256"])
            qualified_completed_learning(receipts, queue, operation,
                expected_candidate=detail["candidate"], expected_ready_sha256=marker["trial_ready_sha256"])
            proof = _proof(receipts, operation)
            if (proof.generation != operation or proof.operation_id != operation or
                    proof.owner_candidate_sha256 != detail["candidate"]):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_EPOCH_CHANGED")
            state = _attest_retired_remove_restore_layout(record, old, trial, active, owner=0)
            physical_trial = (parked if state == "parked" else archive
                              if state in ("backed-up","installed") else active)
            tip = CursorChain(receipts, queue).learning_tip(
                proof, trial, reclaim_unsealed=False, _projection_targets=writer.targets)
            if (tip["cycle"] != 0 or tip["root"].parent.name != operation or
                    tip["sequence"] > 512 or tip["slot"] is not None or tip["intent"] is not None or
                    tip.get("debug_cut_pending") is not None or
                    len(tip["acked_plans"]) != tip["sequence"] or queue.segments()):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_ACK_INCOMPLETE")
            tree, _, _ = _project_learning_tree(trial, physical_trial, tip["acked_plans"],
                owner=0, _retired_logical_active=Path("/usr/local/etc/zapret2/runtime-v2"))
            if tree != marker["trial_tree_sha256"]:
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_ACK_TREE_CHANGED")
            expected_found = {}
            for plan in tip["acked_plans"]:
                for name, row in plan["writes"].items():
                    if name not in writer.targets:
                        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_FOREIGN_FOUND")
                    expected_found[name] = row["after"]
            pins = []
            for name, path in writer.targets.items():
                data, st = _target(path, 0)
                digest = hashlib.sha256(data).hexdigest()
                if name in expected_found and digest != expected_found[name]:
                    raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_FOUND_CHANGED")
                pins.append((name, _file_identity(st), digest))
            if (_retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != marker["previous_ready_sha256"] or
                    _retired_ready_digest(EPOCH_ROOT, operation, 0) != marker["trial_ready_sha256"] or
                    _proof(receipts, operation) != proof or
                    _verify_idle_producer(queue, receipts) != expected_idle or
                    _attest_retired_remove_restore_layout(record, old, trial, active, owner=0) != state):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_EVIDENCE_CHANGED")
            scope()
            return proof, tip["sequence"], tip["previous_ack_sha256"], tuple(pins)

        original = observe()
        if observe() != original:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_PREIMAGE_CHANGED")

        # Use the original read-only retirement checker and its global FD
        # census, anchored to actual pending WAL + genuine historical proof.
        # Never construct a fake committed owner, repair, ACK or reacquire P2a.
        def attest_history():
            scope()
            proof = _proof(receipts, operation)
            if (proof != original[0] or
                    _retired_ready_digest(EPOCH_ROOT, operation, 0) != marker["trial_ready_sha256"]):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_HISTORY_CHANGED")
            return proof

        def inspect(path, device, inode, *, owner, writer_gid):
            return _probe_original_inode(path, device, inode, owner=owner, writer_gid=writer_gid,
                                        attest_owner=lambda:attest_history().owner == owner)

        def drained():
            if not retired_learning_stopped(receipts, queue, original[0], trial,
                    attest=attest_history, inspect=inspect, repair=False):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_FD_INCOMPLETE")

        def guard():
            return observe() == original

        drained()
        if record["phase"] == AUTO_REMOVE_RESTORING:
            result = _install_auto_remove_restore_tree_locked(record, config_fd=config_fd,
                queue_fd=queue_fd, attest=guard)
            drained()
            if (result.get("state") != "installed" or not guard() or
                    _attest_retired_remove_restore_layout(record, old, trial, active, owner=0) != "installed"):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORE_READBACK")
            # No reverse resource rename before the same original WAL fsync.
            record = _native_finish_auto_remove_tree_restore_locked(record,
                config_fd=config_fd, queue_fd=queue_fd, attest=guard)
        if (record["phase"] != AUTO_REMOVE_TREE_RESTORED or not guard() or
                _attest_retired_remove_restore_layout(record, old, trial, active, owner=0) != "installed"):
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_TREE_RESTORED_REQUIRED")
        resource = (_attest_auto_remove_returned_history(actual,record)
                    if verify_only and actual!=record else
                    native_attest_auto_remove_rollback(record,restore_checkpoint=True))
        if verify_only:
            # Fresh candidate build is strictly read-only. Even a partially
            # returned inode set must refuse, never repair through this gate.
            returned = attest_auto_remove_returned_resources(Path("/usr/local/etc/zapret2"),
                Path("/var/db/zapret2-restyle/extra-resources"))
            if (resource != returned or set(returned["locations"].values()) != {"live"} or
                    not guard() or attest_auto_remove_returned_resources(
                        Path("/usr/local/etc/zapret2"),
                        Path("/var/db/zapret2-restyle/extra-resources")) != returned):
                raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESTORED_READONLY_CHANGED")
            return {"result":"resources-qualified", "id":operation}
        returned = _return_auto_remove_inodes(Path("/usr/local/etc/zapret2"),
            Path("/var/db/zapret2-restyle/extra-resources"), resource, attest=guard)
        drained()
        if (set(returned["locations"].values()) != {"live"} or not guard() or
                native_attest_auto_remove_rollback(record, restore_checkpoint=True) != returned):
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RESOURCE_RETURN_CHANGED")
        return {"result":"resources-restored", "id":operation}


def native_auto_remove_cold_retired_ready(*, queue_fd: int) -> None:
    """Original actuator after FD4 handoff; prove the claimed stopped image."""
    import sys
    from shared_apply_operation import (
        AUTO_REMOVE_COLD_ACTIVATING, _native_read_auto_remove_cold_prepared_fd9,
        _auto_remove_cold_preimage)
    from shared_apply_seal import _release_hash
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(queue_fd) is not int or queue_fd != 3):
        raise QuiescentPreimageRefused("AUTO_REMOVE_COLD_RETIRED_READY_SCOPE")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if (type(actual) is not dict or actual["phase"] != AUTO_REMOVE_COLD_ACTIVATING or
            actual["auto_remove_cold_activation"].get("launch_claimed") is not True):
        raise QuiescentPreimageRefused("AUTO_REMOVE_COLD_RETIRED_READY_CLAIM_REQUIRED")
    proof = _auto_remove_cold_preimage(actual)
    def observe():
        require_lifecycle_lock()
        if (_native_read_auto_remove_cold_prepared_fd9(proof.generation,
                config_digest=proof.config_base_sha256,activating=True) != actual or
                _cold_locked_producer(actual,queue_fd) != (
                    (proof.retired_ready_sha256,proof.idle_producer),proof.idle_producer) or
                _release_hash(COMMON_ACTIVE,0) != proof.previous_release_sha256 or
                _empty_kernel(WORK/proof.previous_generation/"release") != proof.kernel_state or
                _empty_kernel(WORK/proof.generation/"release") != proof.kernel_state or
                store.read() != actual):
            raise QuiescentPreimageRefused("AUTO_REMOVE_COLD_RETIRED_READY_CHANGED")
    observe()
    observe()


def native_auto_remove_recovery_retired_ready(*, queue_fd: int) -> None:
    """Original actuator's stopped preflight after its Config FD4 closes.

    The durable claim proves the earlier Config-held gate consumed the
    attempt. Repeat the same complete historical read-only proof under
    original FD9/P2a; never acquire Config, repair, or issue another claim.
    """
    import sys
    from shared_apply_operation import (
        AUTO_REMOVE_RECOVERY_ACTIVATING, _native_read_auto_remove_recovery_pristine,
        _auto_remove_recovery_preimage, _config_observation_witness)
    from shared_apply_seal import verify_seal
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(queue_fd) is not int or queue_fd != 3):
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RETIRED_READY_SCOPE")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if (type(actual) is not dict or actual["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATING or
            actual["auto_remove_recovery"]["activation"].get("launch_claimed") is not True):
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RETIRED_READY_CLAIM_REQUIRED")
    fresh = actual["detail"]["id"]
    preimage = _auto_remove_recovery_preimage(actual)
    history = actual["auto_remove_recovery"]["restored_record"]
    trial = history["detail"]["id"]
    def observe():
        require_lifecycle_lock()
        if _native_read_auto_remove_recovery_pristine(fresh,
                phase=AUTO_REMOVE_RECOVERY_ACTIVATING) != actual:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RETIRED_READY_WAL_CHANGED")
        trial_seal = verify_seal(WORK/trial,owner=0)
        witness = _config_observation_witness(history["detail"],
            trial_seal["sha256"]["plan.json"],actual["detail"]["candidate"])
        if native_install_auto_remove_restore_locked(trial,witness,
                config_fd=None,queue_fd=queue_fd,verify_only=True) != {
                    "result":"resources-qualified","id":trial}:
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RETIRED_READY_HISTORY_CHANGED")
        if (_empty_kernel(WORK/fresh/"release") != preimage.kernel_state or
                _empty_kernel(WORK/history["previous"]["id"]/"release") != preimage.kernel_state or
                verify_seal(WORK/trial,owner=0) != trial_seal or store.read() != actual):
            raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RETIRED_READY_EVIDENCE_CHANGED")
        return trial_seal
    first = observe()
    if observe() != first:
        raise QuiescentPreimageRefused("S13_AUTO_REMOVE_RETIRED_READY_RACED")


def _restore_bound_parked_cold_locked(record: dict, *, config_fd: int,
                                      config_digest: str, queue_fd: int | None,
                                      running_cold: bool = False,
                                      remove_rollback: bool = False) -> bool:
    """Original ACTIVATING rename gap, with retained exact old and new trees.

    Only a missing active tree, complete new stage, exactly one old
    hold/backup and an empty physical kernel qualify. Copy the old sealed
    release using the existing atomic installer; consume neither artifact.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_seal import verify_seal

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if _present(COMMON_ACTIVE):
        return False
    if record["phase"] != "activating":
        raise QuiescentPreimageRefused("BOUND_COLD_PARKED_PHASE_INVALID")
    old, new = record["previous"], record["detail"]
    old_work, new_work = WORK / old["id"], WORK / new["id"]
    old_hash = verify_seal(old_work, owner=0)["sha256"]["release"]
    new_hash = verify_seal(new_work, owner=0)["sha256"]["release"]

    def exact():
        attest_inert_bound_cold_recovery(
            record, restored=False, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd, running_cold=running_cold,
            **({"remove_rollback": True} if remove_rollback else {}))
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        trees = _cold_recovery_trees(
            COMMON_ACTIVE, new["id"], old_hash, new_hash, phase="activating",
            restored=False, owner_uid=0)
        if trees not in ((None, new_hash, old_hash, None),
                         (None, new_hash, None, old_hash)):
            raise QuiescentPreimageRefused("BOUND_COLD_PARKED_ARTIFACTS_INVALID")
        kernel = _empty_kernel(old_work / "release")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return trees, kernel

    before = exact()
    if exact() != before:
        raise QuiescentPreimageRefused("BOUND_COLD_PARKED_PREIMAGE_CHANGED")
    inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
    try:
        result = _run_bound_restore_joined(
            ("/bin/sh", "-c", '. "$1"; . "$2"; atomic_install_tree "$3" "$4" "$5"',
             "zapret-bound-parked", str(SCRIPT / "backend/common.sh"),
             str(SCRIPT / "backend/atomic.sh"), str(old_work / "release"),
             str(COMMON_ACTIVE), str(COMMON_ACTIVE.with_name("runtime-v2-backups"))),
            pass_fds=inherited, budget=20)
    except (OSError, subprocess.SubprocessError):
        raise QuiescentPreimageRefused("BOUND_COLD_PARKED_RESTORE_OUTCOME_UNCERTAIN") from None
    if result.returncode != 0:
        raise QuiescentPreimageRefused("BOUND_COLD_PARKED_RESTORE_FAILED")
    attest_inert_bound_cold_recovery(
        record, restored=True, config_fd=config_fd,
        config_digest=config_digest, queue_fd=queue_fd, running_cold=running_cold,
            **({"remove_rollback": True} if remove_rollback else {}))
    _reject_cold_recovery_residue(COMMON_ACTIVE)
    after = _cold_recovery_trees(
        COMMON_ACTIVE, new["id"], old_hash, new_hash, phase="activating",
        restored=True, owner_uid=0)
    if after != (old_hash, *before[0][1:]):
        raise QuiescentPreimageRefused("BOUND_COLD_PARKED_EVIDENCE_CHANGED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    return True


def _restore_bound_installed_cold_locked(record: dict, *, config_fd: int,
                                         config_digest: str, queue_fd: int | None,
                                         running_cold: bool = False,
                                         remove_rollback: bool = False) -> bool:
    """Restore an exact installed inert candidate over a cold predecessor.

    Only an empty kernel or the exact staged candidate from EMPTY qualifies.
    A stopped prior's sealed rule manifest is not its physical kernel image.
    Reuse the original IPFW rollback and atomic installer; retain backups.
    Unknown/running-prior staged images and rename gaps remain fenced here.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import _verify_original_pinned_root
    from shared_apply_seal import verify_seal, _release_hash
    from voice_firewall_transaction import verify_staged_state, rollback_uncommitted
    import json

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if not _present(COMMON_ACTIVE):
        return False
    old, new = record["previous"], record["detail"]
    old_work, new_work = WORK / old["id"], WORK / new["id"]
    old_hash = verify_seal(old_work, owner=0)["sha256"]["release"]
    new_hash = verify_seal(new_work, owner=0)["sha256"]["release"]
    active_hash = _release_hash(COMMON_ACTIVE, 0)
    if active_hash == old_hash:
        return False
    if active_hash != new_hash:
        raise QuiescentPreimageRefused("BOUND_COLD_INSTALLED_TREE_CHANGED")

    def exact():
        attest_inert_bound_cold_recovery(
            record, restored=False, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd, running_cold=running_cold,
            **({"remove_rollback": True} if remove_rollback else {}))
        if _cold_recovery_trees(
                COMMON_ACTIVE, new["id"], old_hash, new_hash, phase=record["phase"],
                restored=False, owner_uid=0) != (new_hash, None, None, old_hash):
            raise QuiescentPreimageRefused("BOUND_COLD_INSTALLED_BACKUP_REQUIRED")
        # Do not retry across an unexplained PID-named recovery rename gap.
        _reject_cold_recovery_residue(COMMON_ACTIVE)

    exact()
    release = new_work / "release"
    root = json.loads(_verify_original_pinned_root(
        detail=new, binding=record["manifest"], parent=WORK, owner_uid=0))
    desired = shared_release_manifest(release)
    if desired["rule_base"] != 19000 or desired["rule_max"] not in (19010, 19099):
        raise QuiescentPreimageRefused("BOUND_COLD_INSTALLED_KERNEL_SCOPE_INVALID")
    empty = {"rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}}
    if running_cold:
        # Never authorize the STOPPED-specific staged-from-empty rollback
        # of IPFW for a previous RUNNING owner.
        _empty_kernel(old_work / "release")
        _empty_kernel(release)
    elif not _ipfw_kernel_confirmed_absent():
        reader = FreeBSDIPFWAdapter(19000, 19099)
        try:
            verify_prior_state(reader, empty, desired)
        except VoiceFirewallError:
            if root["service"]["enabled"] is not True:
                raise QuiescentPreimageRefused("BOUND_COLD_DISABLED_STAGED_KERNEL")
            verify_staged_state(reader, empty, desired)
            exact()
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            # The original rollback rechecks exact staged rules/tables
            # itself before its first mutation, then verifies EMPTY.
            rollback_uncommitted(
                FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
    _empty_kernel(release)
    exact()
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
    try:
        result = _run_bound_restore_joined(
            ("/bin/sh", "-c", '. "$1"; . "$2"; atomic_install_tree "$3" "$4" "$5"',
             "zapret-bound-installed", str(SCRIPT / "backend/common.sh"),
             str(SCRIPT / "backend/atomic.sh"), str(old_work / "release"),
             str(COMMON_ACTIVE), str(COMMON_ACTIVE.with_name("runtime-v2-backups"))),
            pass_fds=inherited, budget=20)
    except (OSError, subprocess.SubprocessError):
        raise QuiescentPreimageRefused("BOUND_COLD_INSTALLED_RESTORE_OUTCOME_UNCERTAIN") from None
    if result.returncode != 0:
        raise QuiescentPreimageRefused("BOUND_COLD_INSTALLED_RESTORE_FAILED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    return True


def _retire_running_rollback_residue_locked(record: dict, *, config_fd: int,
                                           config_digest: str, stopped: bool = False,
                                           queue_fd: int | None = None,
                                           remove_rollback: bool = False) -> None:
    """Finish only a proved cold RUNNING rollback before closing its WAL.

    Parked old tree goes to its original deterministic backup. The complete
    abandoned stage is retained beside that backup, not recursively deleted.
    Each rename is separately durable and recoverable under the SAME WAL.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_seal import _stat, _release_hash, verify_seal

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    ordinary_scope = (record.get("phase") in ("activating", "activated") and
            ("stopped_predecessor" in record) == stopped and
            ("running_predecessor" in record) != stopped and
            (stopped or ("idle_producer_sha256" in record.get("running_predecessor", {})) ==
             (queue_fd is not None)))
    remove_scope = (remove_rollback is True and stopped is True and
            record.get("phase") in ("activating", "activated", "config-saved", "committed") and
            "running_predecessor" not in record)
    if (type(remove_rollback) is not bool or
            not (remove_scope if remove_rollback else ordinary_scope) or
            config_digest != record["detail"]["base"]):
        raise QuiescentPreimageRefused("RUNNING_ROLLBACK_RESIDUE_SCOPE")
    generation = record["detail"]["id"]
    active = COMMON_ACTIVE
    backups = active.with_name("runtime-v2-backups")
    stage = active.parent / f".{active.name}.stage.{generation}"
    parked = active.parent / f".{active.name}.old.{generation}"
    backup = backups / f"{active.name}-{generation}"
    aborted_stage = backups / f"{active.name}-{generation}-aborted-stage"
    old_hash = verify_seal(WORK / record["previous"]["id"], owner=0)["sha256"]["release"]
    new_hash = verify_seal(WORK / generation, owner=0)["sha256"]["release"]

    def observe():
        attest_inert_bound_cold_recovery(record, restored=True, config_fd=config_fd,
            config_digest=config_digest, running_cold=not stopped, queue_fd=queue_fd,
            **({"remove_rollback": True} if remove_rollback else {}))
        _stat(active.parent, 0, directory=True)
        if _present(backups):
            _stat(backups, 0, directory=True)
        if any(item.name.startswith((f".{active.name}.stage.", f".{active.name}.old.",
                                      f"{active.name}.rollback-old.")) and item not in (stage, parked)
               for item in active.parent.iterdir()):
            raise QuiescentPreimageRefused("RUNNING_ROLLBACK_FOREIGN_RESIDUE")
        trees = _cold_recovery_trees(active, generation, old_hash, new_hash,
            phase=record["phase"], restored=True, owner_uid=0)
        archived = _release_hash(aborted_stage, 0) if _present(aborted_stage) else None
        if archived is not None and (archived != new_hash or trees[1] is not None):
            raise QuiescentPreimageRefused("RUNNING_ROLLBACK_STAGE_ARCHIVE_CHANGED")
        if (trees[1] is not None or trees[2] is not None) and not _present(backups):
            raise QuiescentPreimageRefused("RUNNING_ROLLBACK_BACKUP_PARENT_MISSING")
        return trees, archived

    def sync_parents():
        # Both entries must survive a cold reboot before the terminal WAL.
        for directory in (backups, active.parent):
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    first = observe()
    if observe() != first:
        raise QuiescentPreimageRefused("RUNNING_ROLLBACK_RESIDUE_CHANGED")
    trees, archived = first
    if trees[2] is not None:
        if trees[3] is not None or _present(backup):
            raise QuiescentPreimageRefused("RUNNING_ROLLBACK_BACKUP_COLLISION")
        os.rename(parked, backup)
        sync_parents()
        first = ((old_hash, trees[1], None, old_hash), archived)
        if observe() != first:
            raise QuiescentPreimageRefused("RUNNING_ROLLBACK_PARK_READBACK")
    if first[0][1] is not None:
        if _present(aborted_stage) or observe() != first:
            raise QuiescentPreimageRefused("RUNNING_ROLLBACK_STAGE_COLLISION")
        os.rename(stage, aborted_stage)
        sync_parents()
        first = ((old_hash, None, None, first[0][3]), new_hash)
    # Retry after rename but before fsync must also establish durability.
    if _present(backups):
        sync_parents()
    if observe() != first or first[0][1:3] != (None, None):
        raise QuiescentPreimageRefused("RUNNING_ROLLBACK_RESIDUE_READBACK")


def _remove_bound_pristine_stage_locked(record: dict, *, config_fd: int,
                                       queue_fd: int | None) -> bool:
    """Remove only the exact uninstalled stage, under original FD9/FD4.

    Caller already proved the fully restored old tree and empty kernel
    twice. Parked/backup recovery artifacts are deliberately preserved.
    Reuse the original atomic shell helper, never a new tree installer.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_seal import verify_seal

    if record["phase"] != "activating":
        return False
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    generation = record["detail"]["id"]
    name = COMMON_ACTIVE.name
    stage = COMMON_ACTIVE.parent / f".{name}.stage.{generation}"
    parked = COMMON_ACTIVE.parent / f".{name}.old.{generation}"
    backup = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{generation}"
    if not _present(stage) or _present(parked) or _present(backup):
        return False
    old_work = WORK / record["previous"]["id"]
    new_work = WORK / generation
    old_hash = verify_seal(old_work, owner=0)["sha256"]["release"]
    new_hash = verify_seal(new_work, owner=0)["sha256"]["release"]
    trees = _cold_recovery_trees(COMMON_ACTIVE, generation, old_hash, new_hash,
                                 phase="activating", restored=True, owner_uid=0)
    if trees != (old_hash, new_hash, None, None):
        raise QuiescentPreimageRefused("BOUND_COLD_PRISTINE_STAGE_CHANGED")
    if SharedApplyOperation(DEFAULT_ROOT, owner=0).read() != record:
        raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_JOURNAL_CHANGED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
    try:
        result = _run_bound_restore_joined(
            ("/bin/sh", "-c", '. "$1"; atomic_remove_tree "$2"',
             "zapret-bound-pristine", str(SCRIPT / "backend/atomic.sh"), str(stage)),
            pass_fds=inherited, budget=20)
    except (OSError, subprocess.SubprocessError):
        raise QuiescentPreimageRefused("BOUND_COLD_PRISTINE_STAGE_OUTCOME_UNCERTAIN") from None
    if result.returncode != 0 or _present(stage):
        raise QuiescentPreimageRefused("BOUND_COLD_PRISTINE_STAGE_REMOVE_FAILED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    return True


def _finish_managed_learning_recovery_locked(store, record: dict, *, config_fd: int,
                                             queue_fd: int, saved_image: str | None = None) -> dict:
    """Original live same-epoch recovery; no cold Stop or new Config writer."""
    import sys
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _restore_bound_managed_file_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_original_lock_handoff import (
        CONFIG_PATH, assert_inherited_config_fd, inherited_original_locks)
    from auto_detect_owner import attest_managed_learning_predecessor
    from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS, read_owned
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_shared_apply_source_gate import (
        _managed_learning_ack_anchor_locked, _native_managed_running_digest,
        _learning_owned_source_pins, _native_checkpoint_managed_learning_config_fd9)
    from shared_apply_operation import _validate_record, _managed_learning_receipt, _config_save_witness
    from shared_apply_seal import verify_seal, _stat

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(record) is not dict or store.read() != record or
            type(config_fd) is not int or type(queue_fd) is not int or
            min(config_fd, queue_fd) < 3 or config_fd == queue_fd or 9 in (config_fd, queue_fd)):
        raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _validate_record(record)
    row, detail = record["managed"], record["detail"]
    if ("learning" not in row or detail["base"] == detail["candidate"] or
            (saved_image is None and record["phase"] != MANAGED_WRITING) or
            (saved_image is not None and (record["phase"] != MANAGED_CONFIG_SAVING or
                saved_image not in (detail["base"], detail["candidate"])))):
        raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_IMAGE_REQUIRED")
    if saved_image == detail["candidate"]:
        if "restore" in row:
            raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_ROLLBACK_STARTED")
        witness = _config_save_witness(detail, verify_seal(WORK / detail["id"], owner=0)["sha256"]["plan.json"])
        if store.read() != record:
            raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_OWNER_CHANGED")
        result = _native_checkpoint_managed_learning_config_fd9(detail["id"], witness,
            config_fd=config_fd, queue_fd=queue_fd, saved=True)
        expected = {**record, "phase": "committed", "managed_learning_terminal": row}
        expected.pop("managed")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if result != expected or store.read() != result:
            raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_READBACK_REQUIRED")
        return result

    edit = _managed_learning_receipt(record)
    anchor = (row["learning"]["ack_sequence"], row["learning"]["ack_sha256"])
    scope = {"recover_base": True} if saved_image is not None else {}
    proof, epoch = attest_managed_learning_predecessor(record, config_fd, **scope)
    if (epoch != row["learning"]["epoch_sha256"] or
            (proof.operation_id, proof.generation, proof.owner_candidate_sha256) !=
            (edit.physical_generation, edit.physical_generation, edit.physical_candidate_sha256)):
        raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_EPOCH_CHANGED")
    queue, receipts = _original_epoch_queue(tuple(Path(path).name for _, _, path in proof.learning))
    workspace = WORK / edit.physical_generation
    active = COMMON_ACTIVE
    backup = active.with_name("runtime-v2-backups") / f"{active.name}-{detail['id']}"

    def owned():
        data = read_owned(OWNED_ROOT, owner_uid=0)
        if (type(data) is not dict or set(data) != set(KNOWN_HOSTLISTS) or
                any(type(value) is not str for value in data.values())):
            raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_P1_REQUIRED")
        result = {name: data[name].encode("utf-8") for name in KNOWN_HOSTLISTS}
        if _learning_owned_source_pins(result) != edit.owned_source_sha256:
            raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_P1_CHANGED")
        return result

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        current = store.read()
        # The original rollback may durably add exactly one restore pin.
        # No phase substitution, replacement intent or new owner is accepted.
        if (type(current) is not dict or set(current) != set(record) or
                {k:v for k,v in current.items() if k != "managed"} !=
                {k:v for k,v in record.items() if k != "managed"} or
                type(current["managed"]) is not dict or
                any(current["managed"].get(k) != v for k,v in row.items()) or
                set(current["managed"]) - set(row) not in (set(), {"restore"})):
            return False
        _validate_record(current)
        _stat(active.parent, 0, directory=True)
        if _present(backup.parent):
            _stat(backup.parent, 0, directory=True)
        if (_present(backup) or any(item.name.startswith((f".{active.name}.stage.",
                f".{active.name}.old.", f"{active.name}.rollback-old.")) for item in active.parent.iterdir())):
            raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_TREE_TRANSACTION_PRESENT")
        return (attest_managed_learning_predecessor(current, config_fd, **scope) == (proof, epoch) and
                _managed_learning_ack_anchor_locked(queue, receipts, proof, workspace,
                    queue_fd=queue_fd, epoch=epoch) == anchor and
                _native_managed_running_digest(workspace / "release", config_fd) == row["running_sha256"] and
                _learning_owned_source_pins(owned()) == edit.owned_source_sha256 and store.read() == current)

    with inherited_original_locks(queue, queue_fd, config_fd, CONFIG_PATH, owner_uid=0):
        with exclusive_destination_lock(AUTO_LOCK, 0, existing_only=True):
            if not attest():
                raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_OWNER_CHANGED")
            if saved_image is not None:
                os.fsync(config_fd)
            result = _restore_bound_managed_file_locked(store, record, parent=WORK,
                active=active, attest=attest, saved_base=saved_image, learning_owned=owned)
    expected = {**record, "phase": "restored"}
    expected.pop("managed")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if result != expected or store.read() != result:
        raise QuiescentPreimageRefused("MANAGED_LEARNING_RECOVERY_READBACK_REQUIRED")
    return result


def _finish_managed_recovery_locked(store, record: dict, *, config_fd: int,
                                    queue_fd: int | None, saved_image: str | None = None) -> dict:
    """Reconcile one managed file with the original Config and producer locked."""
    if "learning" in record.get("managed", {}):
        return _finish_managed_learning_recovery_locked(store, record, config_fd=config_fd,
            queue_fd=queue_fd, saved_image=saved_image)
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _restore_bound_managed_file_locked,
        _attest_bound_managed_installed_locked,
    )
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_shared_apply_source_gate import _native_managed_running_digest
    from shared_apply_seal import _stat

    previous = WORK / record["previous"]["id"] / "release"
    candidate = WORK / record["detail"]["id"] / "release"
    active = COMMON_ACTIVE
    prefix = active.name
    backup = active.with_name("runtime-v2-backups") / f"{prefix}-{record['detail']['id']}"
    pidfiles = (CHILD_PID, MONITOR_PID, DAEMON_PID)
    # A pre-save interruption can leave the exact original engine running.
    # Select the physical witness from the process state, not the Config phase.
    running = any(_present(path) for path in pidfiles)
    expected_running = record["managed"].get("running_sha256")
    if running and expected_running is None:
        raise QuiescentPreimageRefused("MANAGED_RECOVERY_RUNNING_OWNER_REQUIRED")

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        _stat(active.parent, 0, directory=True)
        if _present(backup.parent):
            _stat(backup.parent, 0, directory=True)
        # A managed CAS owns no directory staging or atomic tree backups.
        if (_present(backup) or any(item.name.startswith((
                f".{prefix}.stage.", f".{prefix}.old.", f"{prefix}.rollback-old."))
                for item in active.parent.iterdir())):
            raise QuiescentPreimageRefused("MANAGED_COLD_TREE_TRANSACTION_PRESENT")
        if any(inspect_inert_release(path, owner_uid=0) != "inactive"
               for path in (previous, candidate)):
            raise QuiescentPreimageRefused("MANAGED_COLD_INERT_OWNER_REQUIRED")
        producer = _cold_locked_producer(record, queue_fd)
        if running:
            runtime = _native_managed_running_digest(previous, config_fd)
            if runtime != expected_running:
                raise QuiescentPreimageRefused("MANAGED_RECOVERY_RUNNING_OWNER_CHANGED")
        else:
            _zero_processes(pidfiles)
            runtime = _empty_kernel(previous)
            _zero_processes(pidfiles)
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return runtime, producer

    first = observe()

    def attest():
        return observe() == first

    with exclusive_destination_lock(AUTO_LOCK, 0):
        if saved_image is not None:
            # Persist the observed XML while its original lock is still held.
            os.fsync(config_fd)
        if saved_image == record["detail"]["candidate"]:
            def installed():
                _attest_bound_managed_installed_locked(store, record, parent=WORK, active=active)
                return attest()

            return store._checkpoint_managed_config(record, saved=True, attest=installed,
                                                    shared_work_parent=WORK)
        return _restore_bound_managed_file_locked(store, record, parent=WORK,
            active=active, attest=attest, saved_base=saved_image)


def _first_running_digest(release: Path, running, *, config_fd: int) -> str:
    """Pin the observed original process and TEXT vnode, not merely its argv."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_previous_physical import (
        PriorRunningToken, _running_native, _running_executable_identity)
    from neutral_shared_apply_source_gate import (
        _s10_native_bound_engine_readback, _managed_running_digest)

    if type(running) is not PriorRunningToken:
        raise QuiescentPreimageRefused("FIRST_BOUND_RUNNING_TOKEN_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)

    def process():
        return _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                               monitor_pidfile=MONITOR_PID)

    if process() != running:
        raise QuiescentPreimageRefused("FIRST_BOUND_RUNNING_OWNER_CHANGED")
    engine = _s10_native_bound_engine_readback()
    executable = _running_executable_identity(running.pid, engine["engine_sha256"],
        executable=Path(CHILD_EXEC), runner=subprocess.run)
    if process() != running or _s10_native_bound_engine_readback() != engine:
        raise QuiescentPreimageRefused("FIRST_BOUND_RUNNING_OWNER_CHANGED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    require_lifecycle_lock()
    return _managed_running_digest(running, executable)


def _first_inert_staged_manifests(record: dict, release: Path) -> tuple:
    """The only admitted nonempty kernel is the original reversible candidate."""
    import json
    from neutral_root_stage import _verify_original_pinned_root

    root = json.loads(_verify_original_pinned_root(
        detail=record["detail"], binding=record["manifest"], parent=WORK, owner_uid=0))
    if root["service"]["enabled"] is not True:
        raise QuiescentPreimageRefused("FIRST_BOUND_DISABLED_STAGED_KERNEL")
    desired = shared_release_manifest(release)
    if desired["rule_base"] != 19000 or desired["rule_max"] not in (19010, 19099):
        raise QuiescentPreimageRefused("FIRST_BOUND_KERNEL_SCOPE_INVALID")
    return {"rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}}, desired


def _first_inert_kernel_state(record: dict, release: Path, *, installed: bool) -> str:
    from voice_firewall_transaction import verify_staged_state

    try:
        return _empty_kernel(release)
    except VoiceFirewallError:
        if not installed:
            raise
        empty, desired = _first_inert_staged_manifests(record, release)
        verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
        return "native-managed-kernel-staged"


def _rollback_first_inert_kernel(record: dict, release: Path, *, config_fd: int,
                                 first: tuple, observe) -> tuple:
    """Reuse the original reversible rollback before removing any tree."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_firewall_transaction import rollback_uncommitted

    live, stage, kernel = first[:3]
    if (kernel != "native-managed-kernel-staged" or live is None or
            live[0] != "candidate" or stage is not None):
        raise QuiescentPreimageRefused("FIRST_BOUND_STAGED_LAYOUT_REQUIRED")
    empty, desired = _first_inert_staged_manifests(record, release)
    if observe() != first:
        raise QuiescentPreimageRefused("FIRST_BOUND_STAGED_KERNEL_CHANGED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    rollback_uncommitted(
        FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
    restored = observe()
    if (restored[:2] != first[:2] or restored[3:] != first[3:] or restored[2] not in
            ("native-kernel-absent", "native-managed-kernel-empty")):
        raise QuiescentPreimageRefused("FIRST_BOUND_KERNEL_RESTORE_UNCERTAIN")
    return restored


def _first_enabled_queue_scope(record: dict, queue_fd: int | None, config_fd: int) -> bool:
    schema = record.get("manifest", {}).get("schema")
    return ((schema == 1 and queue_fd is None) or
            (schema == 2 and type(queue_fd) is int and queue_fd >= 3 and
             queue_fd not in (9, config_fd)))


def _first_learning_base_zero_locked(store, record: dict, *, config_fd: int,
                                     config_digest: str, queue_fd: int,
                                     stopped: bool) -> tuple:
    """WAL-pinned zero cut, including every original N inode and pending queue."""
    import hashlib
    import json
    import pwd
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import (_capture, _learning_release_sources,
        _qualified_learning_sources, _original_epoch_queue, match_zero_cut, _zero_cut_provenance)
    from auto_detect_storage import ENGINE_USER
    from auto_detect_epoch_receipts import _read
    from auto_detect_fd import FDState, _probe_attested_original_inode
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root

    detail = record["detail"]
    if (record["phase"] != "activated" or record.get("manifest", {}).get("schema") != 2 or
            "previous" in record or "previous_manifest" in record or "found" in record or
            config_digest != detail["base"] or detail["base"] == detail["candidate"] or
            not _first_enabled_queue_scope(record, queue_fd, config_fd) or
            type(stopped) is not bool):
        raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_SCOPE_REQUIRED")
    work = WORK / detail["id"]
    release = work / "release"
    workspace, candidate, sources = _learning_release_sources(release)
    if workspace != work or candidate != detail["candidate"]:
        raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_SOURCE_CHANGED")
    _, names = _qualified_learning_sources(sources, PRODUCER_ROOT)
    queue, receipts = _original_epoch_queue(names)
    identity = pwd.getpwnam(ENGINE_USER)
    if queue.root != PRODUCER_ROOT or receipts.root != EPOCH_ROOT:
        raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_ROOT_CHANGED")

    def locked_scope():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_OWNER_CHANGED")
        if stopped:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        return True

    def scope():
        locked_scope()
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=record["manifest"], parent=WORK, owner_uid=0))
        if (root["service"]["enabled"] is not True or root["service"]["target_mode"] != "auto" or
                _learning_release_sources(release) != (workspace, candidate, sources)):
            raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_ROOT_CHANGED")
        return locked_scope()

    def capture():
        scope()
        paths = tuple(PRODUCER_ROOT / name for name in ("inbox.txt", "debug.log", *names))
        def source_pins():
            return tuple((st.st_dev, st.st_ino, st.st_nlink, st.st_size,
                          st.st_mtime_ns, st.st_ctime_ns, st.st_mode, st.st_uid, st.st_gid)
                         for st in (path.lstat() for path in paths))
        before = source_pins()
        with queue.inherited_exclusive(queue_fd):
            folder = receipts._generation(detail["id"], create=False)
            if (set(os.listdir(EPOCH_ROOT)) != {detail["id"]} or
                    set(os.listdir(folder)) != {"pretraffic.json"} or queue.segments()):
                raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_EPOCH_CHANGED")
            path = folder / "pretraffic.json"
            a = path.lstat()
            raw = _read(path, 0)
            b = path.lstat()
            def pin(st):
                return (st.st_dev, st.st_ino, st.st_nlink, st.st_size,
                        st.st_mtime_ns, st.st_ctime_ns, st.st_uid, st.st_mode)
            if pin(a) != pin(b) or hashlib.sha256(raw).hexdigest() != record.get("first_pretraffic_sha256"):
                raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_SEED_CHANGED")
        producer = _capture(PRODUCER_ROOT, root_uid=0, root_gid=0,
            engine_uid=identity.pw_uid, engine_gid=identity.pw_gid,
            learning_names=names, queue_fd=queue_fd)
        match_zero_cut(record, sources, producer, raw,
            _zero_cut_provenance(workspace, sources, producer))
        after = source_pins()
        if (before != after or any(row[3] != 0 for row in after) or
                tuple(row[:3] for row in after) != producer.identities):
            raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_SOURCE_CHANGED")
        scope()
        return producer, pin(a), raw, after

    first = capture()
    if stopped:
        # No ACK, no deletion, no forged historical epoch.  The existing
        # global P2b inspector runs with the exact original zero-cut scope.
        # The individual original P2b scan pins the target inode and size/mtime.
        # Reattest the original locks/WAL and stopped census around each scan;
        # full zero data, seed and all source metadata are compared across
        # the entire sweep, rather than rehashing all N files for each of N scans.
        for name, (dev, ino, _) in zip(("inbox.txt", "debug.log", *names), first[0].identities):
            if _probe_attested_original_inode(PRODUCER_ROOT / name, dev, ino,
                    writer_gid=identity.pw_gid, attest_owner=locked_scope) is not FDState.DRAINED:
                raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_FD_NOT_DRAINED")
    if capture() != first:
        raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_CHANGED")
    return first


def _first_inert_recovery_layout(record: dict, *, config_fd: int,
                                 config_digest: str, queue_fd: int | None, store,
                                 saved: bool = False, running_base: bool = False,
                                 first_learning_launch: bool = False,
                                 first_learning_base: bool = False) -> tuple:
    """Observe first inert recovery or strictly prelaunch first learning layout.

    The latter is NOT a recovery authorization: only empty runtime/epoch,
    the prepared zero-cut producer under the borrowed P2a and ACTIVATING.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import verify_original_operation_pins, _original_plan_matches
    from shared_apply_seal import verify_seal, _release_hash, _stat

    detail = record["detail"]
    if (type(saved) is not bool or type(running_base) is not bool or
            type(first_learning_launch) is not bool or type(first_learning_base) is not bool or
            (first_learning_base and (saved or first_learning_launch or
                record["phase"] != "activated" or
                not _first_enabled_queue_scope(record, queue_fd, config_fd))) or
            (first_learning_launch and (saved or running_base or
                record["phase"] != "activating" or detail["base"] == detail["candidate"] or
                not _first_enabled_queue_scope(record, queue_fd, config_fd))) or
            (running_base and (saved or record["phase"] != "activated" or
                              "first_running_sha256" not in record)) or
            record["phase"] not in (("activated", "config-saved") if saved else ("activating", "activated")) or
            "previous" in record or "previous_manifest" in record or "found" in record or
            record.get("manifest", {}).get("schema") != (2 if first_learning_launch or first_learning_base else 1) or
            config_digest != detail["candidate" if saved else "base"] or
            (not (first_learning_launch or first_learning_base) and queue_fd is not None) or
            ((saved or record["phase"] == "activated") and detail["base"] == detail["candidate"])):
        raise QuiescentPreimageRefused("FIRST_BOUND_PRISTINE_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if store.read() != record:
        raise QuiescentPreimageRefused("FIRST_BOUND_PRISTINE_OWNER_CHANGED")
    work = WORK / detail["id"]
    release = work / "release"
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if (not _original_plan_matches(parent=WORK, generation=detail["id"],
            journal={"detail": detail}, owner_uid=0) or
            (not (first_learning_launch or first_learning_base) and
             inspect_inert_release(release, owner_uid=0) != "inactive")):
        raise QuiescentPreimageRefused("FIRST_BOUND_PRISTINE_SOURCE_CHANGED")
    producer = None
    if first_learning_launch:
        import json
        import pwd
        from neutral_root_stage import _verify_original_pinned_root
        from auto_detect_post_drop import (_learning_release_sources, _qualified_learning_sources,
            _learning_pretraffic_owner, _capture)
        from auto_detect_storage import ENGINE_USER
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=record["manifest"], parent=WORK, owner_uid=0))
        if root["service"]["enabled"] is not True or root["service"]["target_mode"] != "auto":
            raise QuiescentPreimageRefused("FIRST_LEARNING_LAUNCH_MODE_REQUIRED")
        workspace, candidate, sources = _learning_release_sources(release)
        if (workspace != work or candidate != detail["candidate"] or
                _learning_pretraffic_owner(workspace, candidate, queue_fd) != (record, None)):
            raise QuiescentPreimageRefused("FIRST_LEARNING_LAUNCH_OWNER_REQUIRED")
        _, names = _qualified_learning_sources(sources, PRODUCER_ROOT)
        identity = pwd.getpwnam(ENGINE_USER)

        def capture():
            return _capture(PRODUCER_ROOT, root_uid=0, root_gid=0,
                engine_uid=identity.pw_uid, engine_gid=identity.pw_gid,
                learning_names=names, queue_fd=queue_fd)

        producer = capture()
    if first_learning_base:
        def zero():
            return _first_learning_base_zero_locked(store, record, config_fd=config_fd,
                config_digest=config_digest, queue_fd=queue_fd, stopped=not running_base)
        producer = zero()
    running = False
    if saved or running_base:
        import json
        from neutral_root_stage import _verify_original_pinned_root
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=record["manifest"], parent=WORK, owner_uid=0))
        enabled = root["service"]["enabled"]
        if (type(enabled) is not bool or enabled != ("first_running_sha256" in record) or
                (running_base and not enabled)):
            raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_RUNNING_PIN_REQUIRED")
        if enabled and root["service"]["target_mode"] not in (("auto",) if first_learning_base else ("all", "list")):
            raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_INERT_MODE_REQUIRED")
        running = enabled
    wanted = verify_seal(work, owner=0)["sha256"]["release"]
    active = COMMON_ACTIVE
    parent, name = active.parent, active.name
    stage = parent / f".{name}.stage.{detail['id']}"
    _stat(parent, 0, directory=True)
    _safe_empty_directory(active.with_name("runtime-v2-backups"), 0)
    if not first_learning_base:
        _safe_empty_directory(EPOCH_ROOT, 0)
    if not (first_learning_launch or first_learning_base):
        _safe_empty_directory(PRODUCER_ROOT, 0)
    if (any(item.name != detail["id"] for item in WORK.iterdir()) or
            any(item != stage and item.name.startswith((f".{name}.stage.", f".{name}.old."))
                for item in parent.iterdir())):
        raise QuiescentPreimageRefused("FIRST_BOUND_PRISTINE_WORK_RESIDUE")
    _reject_cold_recovery_residue(active)

    def image(path):
        if not _present(path):
            return None
        info = _stat(path, 0, directory=True)
        if path == active and not any(path.iterdir()):
            return ("empty", info.st_dev, info.st_ino)
        if _release_hash(path, 0) != wanted:
            raise QuiescentPreimageRefused("FIRST_BOUND_TREE_CHANGED")
        return ("candidate", info.st_dev, info.st_ino)

    pidfiles = (CHILD_PID, MONITOR_PID, DAEMON_PID)
    if not running:
        _zero_processes(pidfiles)
    first = image(active), image(stage)
    live, staged = first
    if (first_learning_launch and (staged is not None or
            (live is not None and live[0] != "empty"))):
        raise QuiescentPreimageRefused("FIRST_LEARNING_LAUNCH_NOT_PRISTINE")
    if (staged is not None and (record["phase"] != "activating" or
            (live is not None and live[0] != "empty"))):
        raise QuiescentPreimageRefused("FIRST_BOUND_TREE_LAYOUT_REFUSED")
    if saved or running_base:
        if live is None or live[0] != "candidate" or staged is not None:
            raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_INSTALLED_REQUIRED")
        kernel = (_first_saved_running_kernel(record, release, config_fd=config_fd)
                  if running else _empty_kernel(release))
    else:
        kernel = _first_inert_kernel_state(record, release,
            installed=live is not None and live[0] == "candidate" and staged is None)
    if not running:
        _zero_processes(pidfiles)
    if (image(active), image(stage)) != first:
        raise QuiescentPreimageRefused("FIRST_BOUND_TREE_CHANGED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if store.read() != record:
        raise QuiescentPreimageRefused("FIRST_BOUND_PRISTINE_OWNER_CHANGED")
    if first_learning_launch:
        if (capture() != producer or _learning_release_sources(release) !=
                (workspace, candidate, sources) or
                _learning_pretraffic_owner(workspace, candidate, queue_fd) != (record, None)):
            raise QuiescentPreimageRefused("FIRST_LEARNING_LAUNCH_PRODUCER_CHANGED")
        _safe_empty_directory(EPOCH_ROOT, 0)
        return live, staged, kernel, producer
    if first_learning_base:
        if zero() != producer:
            raise QuiescentPreimageRefused("FIRST_LEARNING_BASE_ZERO_CHANGED")
        return live, staged, kernel, producer
    return live, staged, kernel


def _attest_first_running_base_locked(store, record: dict, *, config_fd: int,
                                      config_digest: str, queue_fd: int | None = None) -> tuple:
    """Read-only base-image proof; never grants permission to signal a PID."""
    def observe():
        return _first_inert_recovery_layout(record, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd, store=store, running_base=True,
            first_learning_base=queue_fd is not None)

    first = observe()
    if observe() != first or store.read() != record:
        raise QuiescentPreimageRefused("FIRST_BOUND_RUNNING_BASE_CHANGED")
    return first


def _first_running_base_scope_locked(operation: str, base: str, *, config_fd: int, queue_fd: int | None = None):
    """One original, pinned ACTIVATED owner and inherited native locks."""
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import OP_ID, DIGEST

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(base) is not str or not DIGEST.fullmatch(base) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activated" or
            record["detail"]["id"] != operation or
            record["detail"]["base"] != base or base == record["detail"]["candidate"] or
            "previous" in record or "previous_manifest" in record or "found" in record or
            not _first_enabled_queue_scope(record, queue_fd, config_fd) or
            (queue_fd is not None and not DIGEST.fullmatch(str(record.get("first_pretraffic_sha256", "")))) or
            (type(record.get("first_running_sha256")) is not str or
             not DIGEST.fullmatch(record["first_running_sha256"]))):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_OWNER_REQUIRED")
    return store, record


def native_guard_first_running_base_shell_locked(operation: str, base: str, *,
                                                 config_fd: int = 4, queue_fd: int | None = None) -> tuple[int, int]:
    """Read-only owner/PID birth and reversible IPFW preflight before Stop."""
    from neutral_schema3_previous_physical import _running_native

    store, record = _first_running_base_scope_locked(operation, base, config_fd=config_fd, queue_fd=queue_fd)
    first = _attest_first_running_base_locked(store, record,
        config_fd=config_fd, config_digest=base, queue_fd=queue_fd)
    if (first[0] is None or first[0][0] != "candidate" or first[1] is not None or
            type(first[2]) is not tuple or first[2][0] not in
            ("native-managed-kernel-staged", "native-managed-kernel-final")):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_PHYSICAL_SCOPE_REQUIRED")
    release = WORK / operation / "release"
    running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                              monitor_pidfile=MONITOR_PID)
    if (_first_running_digest(release, running, config_fd=config_fd) !=
            record["first_running_sha256"] or store.read() != record):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_PROCESS_CHANGED")
    return running.pid, running.monitor_pid


def _first_running_base_stopped_kernel(record: dict, kernel: str) -> bool:
    """Accept empty IPFW only if the sealed first candidate requests no IPFW."""
    if kernel == "native-managed-kernel-staged":
        return True
    if kernel not in ("native-kernel-absent", "native-managed-kernel-empty"):
        return False
    _, desired = _first_inert_staged_manifests(
        record, WORK / record["detail"]["id"] / "release")
    return desired["rules"] == {} and desired["tables"] == {}


def native_guard_first_running_base_stopped_shell_locked(operation: str, base: str, *,
                                                         config_fd: int = 4, queue_fd: int | None = None) -> None:
    """Post-Stop process census and original staged-kernel evidence, no WAL."""
    store, record = _first_running_base_scope_locked(operation, base, config_fd=config_fd, queue_fd=queue_fd)
    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))

    def observe():
        return _first_inert_recovery_layout(record, config_fd=config_fd,
            config_digest=base, queue_fd=queue_fd, store=store,
            first_learning_base=queue_fd is not None)

    first = observe()
    if (first[0] is None or first[0][0] != "candidate" or first[1] is not None or
            not _first_running_base_stopped_kernel(record, first[2]) or
            observe() != first or store.read() != record):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_STOPPED_CHANGED")
    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))


def _stop_first_running_base_joined_locked(store, record: dict, *,
                                           config_fd: int, config_digest: str,
                                           queue_fd: int | None = None) -> None:
    """Join original Stop before any IPFW/tree/WAL rollback under FD9/FD4."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    first = _attest_first_running_base_locked(store, record,
        config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd)
    if (first[0] is None or first[0][0] != "candidate" or first[1] is not None or
            type(first[2]) is not tuple or first[2][0] not in
            ("native-managed-kernel-staged", "native-managed-kernel-final")):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_STOP_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if store.read() != record:
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_JOURNAL_CHANGED")
    try:
        command = (str(SCRIPT / "zapret_service.sh"),
            "shared-apply-first-running-base-physical", record["detail"]["id"], config_digest)
        descriptors = (9, config_fd)
        if queue_fd is not None:
            if queue_fd != 3:
                raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_QUEUE_FD_REQUIRED")
            command += ("--inherited-queue",)
            descriptors += (queue_fd,)
        reply = _run_bound_restore_joined(command, pass_fds=descriptors,
            budget=60, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_STOP_UNCERTAIN") from None
    if (reply.returncode != 0 or type(reply.stdout) is not bytes or
            reply.stdout != b"first-running-base-physical=stopped\n"):
        _relay_first_recovery_trace(reply.stderr)
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_STOP_UNCONFIRMED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    observed = _first_inert_recovery_layout(record, config_fd=config_fd,
        config_digest=config_digest, queue_fd=queue_fd, store=store,
        first_learning_base=queue_fd is not None)
    if (observed[:2] != first[:2] or observed[3:] != first[3:] or
            not _first_running_base_stopped_kernel(record, observed[2]) or
            store.read() != record):
        raise QuiescentPreimageRefused("FIRST_RUNNING_BASE_POST_STOP_CHANGED")

def _relay_first_recovery_trace(raw: bytes) -> None:
    """Relay only existing finite source-location markers from joined children."""
    import re
    import sys
    if type(raw) is not bytes or len(raw) > 8192:
        return
    for line in raw.split(b"\n")[:-1][:64]:
        if re.fullmatch(rb"S10_MANAGED_TRACE=(?:M(?:0[1-9]|1[0-4])|P0[1-3]):[1-9][0-9]{0,4}", line):
            try:
                print(line.decode("ascii"), file=sys.stderr, flush=True)
            except (OSError, ValueError):
                return


def _first_enabled_checkpoint(stage: str) -> None:
    """Finite non-authorizing diagnostics; never print native data."""
    import sys
    if stage not in {f"D{i:02d}" for i in range(3, 31)}:
        return
    try:
        print("S10_FIRST_TRACE=" + stage, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def _relay_first_enabled_trace(raw: bytes) -> None:
    if type(raw) is not bytes or len(raw) > 8192:
        return
    # Incomplete lines, raw stderr, argv and exception messages are not forwarded.
    for line in raw.split(b"\n")[:-1][:64]:
        if line in {f"S10_FIRST_TRACE=D{i:02d}".encode() for i in range(3, 31)}:
            _first_enabled_checkpoint(line[-3:].decode("ascii"))


def native_guard_first_enabled_shell_locked(operation: str, candidate: str,
                                            wan: str, *, config_fd: int = 4,
                                            queue_fd: int | None = None) -> None:
    """Read-only FD9/FD4 gate before the single original shell actuator."""
    import json
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_saved_wan_preimage import _native_wan_locked, _DEVICE
    from shared_apply_operation import OP_ID, DIGEST

    _first_enabled_checkpoint("D27")
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(candidate) is not str or not DIGEST.fullmatch(candidate) or
            type(wan) is not str or not _DEVICE.fullmatch(wan) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("FIRST_ENABLED_SHELL_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _first_enabled_checkpoint("D28")
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            record["detail"]["id"] != operation or record["detail"]["candidate"] != candidate or
            record["detail"]["base"] == candidate or
            "previous" in record or "previous_manifest" in record or "found" in record or
            not _first_enabled_queue_scope(record, queue_fd, config_fd)):
        raise QuiescentPreimageRefused("FIRST_ENABLED_SHELL_OWNER_REQUIRED")
    learning = record["manifest"]["schema"] == 2
    root = json.loads(_verify_original_pinned_root(
        detail=record["detail"], binding=record["manifest"], parent=WORK, owner_uid=0))
    if (root["service"]["enabled"] is not True or
            root["service"]["target_mode"] not in (("auto",) if learning else ("all", "list"))):
        raise QuiescentPreimageRefused("FIRST_ENABLED_SHELL_MODE_REQUIRED")

    def observe():
        result = _first_inert_recovery_layout(record, config_fd=config_fd,
            config_digest=record["detail"]["base"], queue_fd=queue_fd, store=store,
            first_learning_launch=learning)
        _first_enabled_checkpoint("D29")
        if (result[0] is not None or result[1] is not None or
                result[2] not in ("native-kernel-absent", "native-managed-kernel-empty") or
                _first_learning_candidate_wan(record, parent=WORK, owner_uid=0,
                    config_fd=config_fd, **({} if learning else {"inert": True})) != wan):
            raise QuiescentPreimageRefused("FIRST_ENABLED_SHELL_PREIMAGE_CHANGED")
        _first_enabled_checkpoint("D30")
        return result

    first = observe()
    if observe() != first or store.read() != record:
        raise QuiescentPreimageRefused("FIRST_ENABLED_SHELL_PREIMAGE_CHANGED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    require_lifecycle_lock()


def native_install_first_enabled_bound_locked(record: dict, *, preimage: QuiescentPreimage,
                                              config_fd: int, config_digest: str,
                                              queue_fd: int | None = None) -> tuple:
    """Invoke original apply_runtime_activate exactly once, then attest ACTIVATED."""
    import json
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_saved_wan_preimage import _native_wan_locked, _DEVICE
    from shared_apply_seal import _stat

    _first_enabled_checkpoint("D06")
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(record) is not dict or record.get("phase") != "activating" or
            type(preimage) is not QuiescentPreimage or
            "previous" in record or "previous_manifest" in record or "found" in record or
            not _first_enabled_queue_scope(record, queue_fd, config_fd) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_SCOPE_REQUIRED")
    detail, pin = record["detail"], record["manifest"]
    learning = pin["schema"] == 2
    wan = preimage.verified_wan_device
    if (config_digest != detail["base"] or detail["base"] == detail["candidate"] or
            type(wan) is not str or not _DEVICE.fullmatch(wan) or
            preimage != QuiescentPreimage(detail["id"], pin["root_sha256"], None, None,
                detail["base"], detail["candidate"], wan, "first-install-empty",
                preimage.kernel_state, "no-prior-data") or
            preimage.kernel_state not in ("native-kernel-absent", "native-managed-kernel-empty")):
        raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_PREIMAGE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _first_enabled_checkpoint("D07")
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    active = COMMON_ACTIVE
    work = WORK / detail["id"]

    def observe():
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=pin, parent=WORK, owner_uid=0))
        _first_enabled_checkpoint("D08")
        if (root["service"]["enabled"] is not True or
                root["service"]["target_mode"] not in (("auto",) if learning else ("all", "list")) or
                _first_learning_candidate_wan(record, parent=WORK, owner_uid=0,
                    config_fd=config_fd, **({} if learning else {"inert": True})) != wan):
            raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_MODE_CHANGED")
        _first_enabled_checkpoint("D09")
        layout = _first_inert_recovery_layout(record, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd, store=store,
            first_learning_launch=learning)
        _first_enabled_checkpoint("D10")
        return layout

    first = observe()
    live, stage, kernel = first[:3]
    if (kernel != preimage.kernel_state or stage is not None or
            (live is not None and live[0] != "empty") or observe() != first):
        raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_LAYOUT_CHANGED")
    if live is not None:
        info = _stat(active, 0, directory=True)
        if ("empty", info.st_dev, info.st_ino) != live or observe() != first:
            raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_EMPTY_CHANGED")
        os.rmdir(active)
        parentfd = os.open(active.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parentfd)
        finally:
            os.close(parentfd)
    if observe() != (None, None, kernel, *first[3:]):
        raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_LAYOUT_CHANGED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _first_enabled_checkpoint("D11")
    command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
               "shared-apply-first-enabled-physical", detail["id"], detail["candidate"], wan)
    if learning:
        # PHP maps the same borrowed original OFD to FD3; never substitute
        # a new lock or allow a different descriptor number into the shell.
        if queue_fd != 3:
            raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_QUEUE_FD_REQUIRED")
        command += ("--inherited-queue",)
    reply = _run_bound_restore_joined(command,
        pass_fds=(9, config_fd, queue_fd) if learning else (9, config_fd),
        budget=120, capture_output=True)
    _relay_first_enabled_trace(reply.stderr)
    if (reply.returncode != 0 or
            reply.stdout != b"first-enabled-physical=activated\n"):
        if (not learning and reply.returncode == 70 and reply.stdout == b"" and
                store.read() == record):
            from shared_apply_operation import _first_inert_physical_diagnostic
            if _first_inert_physical_diagnostic(reply.stderr) is not None:
                store._record_first_inert_physical_failure_locked(record, reply.stderr,
                                                                   config_fd=config_fd)
        raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_OUTCOME_UNCERTAIN")
    _first_enabled_checkpoint("D21")
    # No optimistic success. The original writer independently verifies the
    # full active tree, one engine/supervisor and reversible staged IPFW.
    _first_enabled_checkpoint("D22")
    result, receipt = store._record_native_bound_activated(
        record, preimage=preimage, config_fd=config_fd, config_digest=config_digest,
        queue_fd=queue_fd)
    if (result["phase"] != "activated" or store.read() != result or
            "first_running_sha256" not in result or receipt.running is None or
            learning != (receipt.pretraffic_sha256 is not None) or
            (learning and result.get("first_pretraffic_sha256") != receipt.pretraffic_sha256) or
            receipt.kernel_state != "native-managed-kernel-staged"):
        raise QuiescentPreimageRefused("FIRST_ENABLED_INSTALL_READBACK_CHANGED")
    _first_enabled_checkpoint("D23")
    return result, receipt


def native_guard_stopped_bound_shell_locked(operation: str, candidate: str,
                                            enabled: str, *, config_fd: int = 4,
                                            queue_fd: int | None = None) -> QuiescentPreimage:
    """Re-observe the exact STOPPED inert predecessor under the original FD9/FD4.

    Private physical prerequisite only. The original PHP Config coordinator
    must independently qualify the saved base and the candidate plan.
    Neither a first install nor a previously RUNNING WAL may use this gate.
    """
    import json
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_saved_wan_preimage import _native_wan_locked, _DEVICE
    from shared_apply_operation import (OP_ID, DIGEST, _validate_stopped_predecessor,
                                        native_attest_inert_remove_pending)
    from shared_apply_seal import verify_seal
    from auto_detect_owner import _secure_bytes
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _attest_managed_unchanged_found_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(candidate) is not str or not DIGEST.fullmatch(candidate) or
            enabled not in ("0", "1") or type(config_fd) is not int or
            config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or set(record) != {
            "schema", "phase", "detail", "previous", "manifest", "previous_manifest", "stopped_predecessor"} or
            record["phase"] != "activating" or
            record["stopped_predecessor"].get("enabled") is not (enabled == "1") or
            record["manifest"]["schema"] != 1 or record["previous_manifest"]["schema"] not in (1, 2)):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_OWNER_REQUIRED")
    _validate_stopped_predecessor(record)
    detail, prior = record["detail"], record["previous"]
    retired = record["previous_manifest"]["schema"] == 2
    remove_pin = record["stopped_predecessor"].get("remove_trial_sha256")
    if (detail["id"] != operation or detail["candidate"] != candidate or
            (remove_pin is None and (detail["base"] == candidate or not detail["changed_fields"])) or
            (remove_pin is not None and (detail["base"] != candidate or detail["changed_fields"] != [] or
                                         enabled != "1" or retired)) or
            prior["id"] == operation or prior["candidate"] != detail["base"] or
            detail["page"] != "strategies" or prior["page"] != "strategies"):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_CONFIG_REQUIRED")
    work, old_work = WORK / operation, WORK / prior["id"]

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (store.read() != record or
                (remove_pin is not None and native_attest_inert_remove_pending(record) != remove_pin)):
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_OWNER_CHANGED")
        # Existing complete cold proof: both pins, actual old tree, empty
        # kernel/census, original Config lock and no unowned producer bytes.
        attest_inert_bound_cold_recovery(record, restored=True, config_fd=config_fd,
            config_digest=detail["base"], queue_fd=queue_fd,
            **({} if remove_pin is None else {"remove_forward": True}))
        roots = [json.loads(_verify_original_pinned_root(detail=d, binding=p,
                    parent=WORK, owner_uid=0))
                 for d, p in ((prior, record["previous_manifest"]),
                              (detail, record["manifest"]))]
        if (type(roots[0]["service"]["enabled"]) is not bool or
                (retired and (roots[0]["service"]["target_mode"] != "auto" or
                              roots[0]["service"]["enabled"] is not True)) or
                (not retired and roots[0]["service"]["target_mode"] not in ("all", "list")) or
                (remove_pin is not None and roots[0]["service"]["enabled"] is not True) or
                roots[1]["service"]["target_mode"] not in ("all", "list") or
                roots[1]["service"]["enabled"] is not (enabled == "1")):
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_MODE_CHANGED")
        old_seal, seal = verify_seal(old_work, owner=0), verify_seal(work, owner=0)
        old_hash, new_hash = old_seal["sha256"]["release"], seal["sha256"]["release"]
        with exclusive_destination_lock(AUTO_LOCK, 0):
            _attest_managed_unchanged_found_locked(work, seal, 0)
        name = COMMON_ACTIVE.name
        # A fresh physical activation may not resume any rename prefix.
        # The existing recovery route, not another activation, owns residue.
        if (any(item.name.startswith((f".{name}.stage.", f".{name}.old.",
                                      f"{name}.rollback-old."))
                for item in COMMON_ACTIVE.parent.iterdir()) or
                _present(COMMON_ACTIVE.with_name("runtime-v2-backups") /
                         f"{name}-{operation}-aborted-stage") or
                _cold_recovery_trees(COMMON_ACTIVE, operation, old_hash, new_hash,
                    phase="activating", restored=True, owner_uid=0) !=
                    (old_hash, None, None, None)):
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_RESIDUE")
        if any((shared_release_manifest(w / "release")["rule_base"],
                shared_release_manifest(w / "release")["rule_max"]) != (19000, 19099)
               for w in (old_work, work)):
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_KERNEL_SCOPE")
        kernel = _empty_kernel(work / "release")
        if _empty_kernel(old_work / "release") != kernel:
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_KERNEL_CHANGED")
        wan = None
        if enabled == "1":
            capture = json.loads(_secure_bytes(work / "release/voice-plan.json", 1048576, 0))["capture"]
            if "general.waninterface" in detail["changed_fields"]:
                wan = _stopped_changed_candidate_wan(record, parent=WORK,
                    capture=capture["wan"], config_fd=config_fd)
            else:
                wan = _native_wan_locked(config_fd)
                if (not _DEVICE.fullmatch(wan) or wan in _WAN_STATE_MARKERS or
                        capture["wan"] != wan):
                    raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_WAN_CHANGED")
        retired_receipt, idle = _cold_locked_producer(record, queue_fd)
        # Keep the existing cold recovery receipt (digest, idle rows)
        # separate from the scalar digest in the stopped preimage.
        ready = record["stopped_predecessor"]["retired_ready_sha256"] if retired else None
        if retired_receipt != ((ready, idle) if retired else None):
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_RETIRED_RECEIPT_CHANGED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        if (store.read() != record or
                (remove_pin is not None and native_attest_inert_remove_pending(record) != remove_pin)):
            raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_OWNER_CHANGED")
        return QuiescentPreimage(operation, record["manifest"]["root_sha256"],
            prior["id"], old_hash, detail["base"], candidate, wan, "committed-stopped",
            kernel, "original-epoch-ack-retired" if retired else
            ("inert-idle-producer" if idle is not None else "inert-no-producer-data"),
            retired_ready_sha256=ready, idle_producer=idle)

    first = observe()
    if observe() != first or store.read() != record:
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_PREIMAGE_RACED")
    return first


def native_install_stopped_bound_locked(record: dict, *, preimage: QuiescentPreimage,
                                        config_fd: int, config_digest: str,
                                        queue_fd: int | None = None) -> tuple:
    """Join the existing physical actuator once, retaining the old sealed owner.

    No Config save or terminal success here. The original coordinator must
    retain the exact receipt and complete or recover this WAL transaction.
    """
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(record) is not dict or record.get("phase") != "activating" or
            type(preimage) is not QuiescentPreimage or
            type(config_fd) is not int or config_fd != 4 or
            config_digest != record["detail"]["base"]):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    detail = record["detail"]
    enabled = "1" if preimage.verified_wan_device is not None else "0"
    queue_options = {} if queue_fd is None else {"queue_fd": queue_fd}
    if (store.read() != record or native_guard_stopped_bound_shell_locked(
            detail["id"], detail["candidate"], enabled, config_fd=config_fd, **queue_options) != preimage or
            store.read() != record):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_PREIMAGE_REQUIRED")
    command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
               "shared-apply-stopped-bound-physical", detail["id"], detail["candidate"], enabled)
    if queue_fd is not None:
        command += ("--inherited-queue",)
    inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
    reply = _run_bound_restore_joined(command, pass_fds=inherited,
                                      budget=120, capture_output=True)
    if reply.returncode != 0 or reply.stdout != b"stopped-bound-physical=activated\n":
        import re
        # Preserve the specific original actuator failure across the outer
        # wrapper's generic exception line. No raw stderr or receipt content.
        explicit = []
        if type(reply.stderr) is bytes and len(reply.stderr) <= 8192:
            for line in reply.stderr.split(b"\n")[:-1][:64]:
                if re.fullmatch(rb"S13_STOPPED_TRACE=(?:[A-Z]{2}[0-9]{2}|[A-Z]{2}L[1-9][0-9]{0,4})", line):
                    if re.fullmatch(rb"S13_STOPPED_TRACE=SX(?:0[0-4]|1[4-9]|2[0-3])", line):
                        explicit.append(line)
                    elif not line.startswith(b"S13_STOPPED_TRACE=SX"):
                        print(line.decode("ascii"), file=sys.stderr)
        marker = (b"S13_STOPPED_TRACE=SX05" if reply.returncode == 0 else
                  explicit[0] if len(explicit) == 1 else b"S13_STOPPED_TRACE=SX00")
        print(marker.decode("ascii"), file=sys.stderr)
        if (reply.returncode == 70 and enabled == "1" and
                "remove_trial_sha256" not in record["stopped_predecessor"]):
            from shared_apply_operation import _stopped_physical_diagnostic
            stage_marker = marker.decode("ascii").split("=", 1)[1]
            diagnostic = _stopped_physical_diagnostic(reply.stderr, stage_marker)
            if diagnostic is not None:
                rc, code = diagnostic
                print(f"S13_STOPPED_DIAGNOSTIC={stage_marker}:{rc}:{code or '-'}", file=sys.stderr)
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_OUTCOME_UNCERTAIN")
    result, receipt = store._record_native_bound_activated(record, preimage=preimage,
        config_fd=config_fd, config_digest=config_digest, **queue_options)
    if type(receipt) is not StagedBoundRuntimeReceipt or (receipt.running is not None) != (enabled == "1"):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_RECEIPT_REQUIRED")
    expected_marker = dict(record["stopped_predecessor"])
    if enabled == "1":
        expected_marker["running_sha256"] = _first_running_digest(
            WORK / detail["id"] / "release", receipt.running, config_fd=config_fd)
    if (result != {**record, "phase":"activated", "stopped_predecessor":expected_marker} or
            store.read() != result or
            receipt.backup_sha256 != preimage.previous_release_sha256 or
            receipt.pretraffic_sha256 is not None or
            receipt.idle_producer != preimage.idle_producer or
            (enabled == "1" and receipt.kernel_state != "native-managed-kernel-staged") or
            (enabled == "0" and receipt.kernel_state != preimage.kernel_state)):
        raise QuiescentPreimageRefused("S13_STOPPED_INSTALL_READBACK_REQUIRED")
    return result, receipt


def native_write_stopped_bound_handoff_locked(operation: str, witness: str, stream, *,
                                              config_fd: int, queue_fd: int | None = None) -> dict:
    """Consume only the original FD9 parent's exact canonical preimage."""
    import json
    from dataclasses import asdict, fields
    from shared_apply_operation import _config_save_witness
    from shared_apply_seal import verify_seal
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            "stopped_predecessor" not in record or record["detail"]["id"] != operation):
        raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_OWNER_REQUIRED")
    detail = record["detail"]
    if witness != _config_save_witness(detail, verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]):
        raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_CONFIG_REQUIRED")
    raw = stream.read(4097)
    if len(raw) > 4096 or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_WIRE_INVALID")
    data = json.loads(raw)
    if type(data) is not dict or set(data) != {field.name for field in fields(QuiescentPreimage)}:
        raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_WIRE_INVALID")
    if data["idle_producer"] is not None:
        from shared_apply_operation import _stopped_idle_producer_digest
        rows = data["idle_producer"]
        if type(rows) is not list or any(type(row) is not list for row in rows):
            raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_IDLE_WIRE_INVALID")
        data["idle_producer"] = tuple(tuple(row) for row in rows)
        if _stopped_idle_producer_digest(data["idle_producer"]) != record["stopped_predecessor"].get("idle_producer_sha256"):
            raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_IDLE_PIN_CHANGED")
    preimage = QuiescentPreimage(**data)
    if ((json.dumps(asdict(preimage), sort_keys=True, separators=(",", ":"),
                   ensure_ascii=True, allow_nan=False) + "\n").encode("ascii") != raw or
            store.read() != record):
        raise QuiescentPreimageRefused("S13_STOPPED_HANDOFF_WIRE_CHANGED")
    result, _ = native_install_stopped_bound_locked(record, preimage=preimage,
        config_fd=config_fd, config_digest=detail["base"],
        **({} if queue_fd is None else {"queue_fd": queue_fd}))
    return result


def _stopped_bound_config_scope(operation: str, witness: str, *, config_fd: int,
                                remove_forward: bool = False):
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import OP_ID, DIGEST, _config_observation_witness, _validate_stopped_predecessor
    from shared_apply_seal import verify_seal

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or config_fd != 4):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or "stopped_predecessor" not in record or
            record["detail"]["id"] != operation):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_OWNER_REQUIRED")
    _validate_stopped_predecessor(record)
    detail = record["detail"]
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    images = [image for image in (detail["base"], detail["candidate"])
              if _config_observation_witness(detail, plan, image) == witness]
    remove_pin = record["stopped_predecessor"].get("remove_trial_sha256")
    if remove_pin is not None:
        from shared_apply_operation import native_attest_inert_remove_pending
        # Same Config is deliberately ambiguous in generic recovery. Only
        # the live in-flight Remove confirmation may select the new owner.
        if (remove_forward is not True or record["phase"] != "activated" or
                images != [detail["base"], detail["base"]] or
                native_attest_inert_remove_pending(record) != remove_pin or store.read() != record):
            raise QuiescentPreimageRefused("S13_REMOVE_CONFIG_FORWARD_REFUSED")
        return store, record, detail["base"]
    if len(images) != 1 or store.read() != record:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_IMAGE_REQUIRED")
    return store, record, images[0]


def _stopped_bound_pins(record: dict, *, config_fd: int, queue_fd: int | None = None) -> tuple:
    """Read both exact sealed releases, producer, unchanged Found and rename layout."""
    import json
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from shared_apply_seal import verify_seal, _release_hash
    from auto_detect_destination_commit import exclusive_destination_lock, _attest_managed_unchanged_found_locked
    from auto_detect_gui_hostlist import AUTO_LOCK

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    if store.read() != record:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_OWNER_CHANGED")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    old, new = record["previous"], record["detail"]
    old_work, work = WORK / old["id"], WORK / new["id"]
    roots = [json.loads(_verify_original_pinned_root(detail=d, binding=p, parent=WORK, owner_uid=0))
             for d, p in ((old, record["previous_manifest"]), (new, record["manifest"]))]
    retired = record["previous_manifest"]["schema"] == 2
    if (type(roots[0]["service"]["enabled"]) is not bool or
            (retired and (roots[0]["service"]["target_mode"] != "auto" or
                          roots[0]["service"]["enabled"] is not True)) or
            (not retired and (roots[0]["service"]["target_mode"] not in ("all", "list") or
                              inspect_inert_release(old_work / "release", owner_uid=0) != "inactive")) or
            roots[1]["service"]["target_mode"] not in ("all", "list") or
            roots[1]["service"]["enabled"] is not record["stopped_predecessor"]["enabled"] or
            inspect_inert_release(work / "release", owner_uid=0) != "inactive"):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_MODE_CHANGED")
    old_seal, seal = verify_seal(old_work, owner=0), verify_seal(work, owner=0)
    with exclusive_destination_lock(AUTO_LOCK, 0):
        _attest_managed_unchanged_found_locked(work, seal, 0)
    _cold_locked_producer(record, queue_fd)
    name = COMMON_ACTIVE.name
    allowed = {f".{name}.stage.{new['id']}", f".{name}.old.{new['id']}"}
    if any(item.name.startswith((f".{name}.stage.", f".{name}.old.", f"{name}.rollback-old."))
           and item.name not in allowed for item in COMMON_ACTIVE.parent.iterdir()):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_FOREIGN_RESIDUE")
    old_hash, new_hash = old_seal["sha256"]["release"], seal["sha256"]["release"]
    trees = _cold_recovery_trees(COMMON_ACTIVE, new["id"], old_hash, new_hash,
        phase=record["phase"], restored=False, owner_uid=0)
    archived = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{new['id']}-aborted-stage"
    if _present(archived) and (_release_hash(archived, 0) != new_hash or trees[1] is not None):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_ARCHIVED_STAGE_CHANGED")
    if any((shared_release_manifest(w / "release")["rule_base"],
            shared_release_manifest(w / "release")["rule_max"]) != (19000, 19099)
           for w in (old_work, work)):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_KERNEL_SCOPE")
    if store.read() != record:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_OWNER_CHANGED")
    return old_hash, new_hash, trees


def _stopped_bound_installed(record: dict, *, config_fd: int, cold_allowed: bool,
                             queue_fd: int | None = None) -> tuple:
    """Qualify the installed candidate, exact backup and pinned running process."""
    from neutral_schema3_previous_physical import _running_native
    from voice_firewall_transaction import plan_postcommit_cleanup

    old_hash, new_hash, trees = _stopped_bound_pins(record, config_fd=config_fd,
        **({} if queue_fd is None else {"queue_fd": queue_fd}))
    if trees != (new_hash, None, None, old_hash):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_INSTALLED_TREE_REQUIRED")
    name = COMMON_ACTIVE.name
    if _present(COMMON_ACTIVE.with_name("runtime-v2-backups") /
                f"{name}-{record['detail']['id']}-aborted-stage"):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_ABORTED_STAGE_PRESENT")
    marker = record["stopped_predecessor"]
    release = WORK / record["detail"]["id"] / "release"
    if not marker["enabled"] or cold_allowed:
        try:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            kernel = _empty_kernel(release)
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        except (QuiescentPreimageRefused, VoiceFirewallError):
            if not marker["enabled"]:
                raise
        else:
            return trees, ("cold", kernel)
    if not marker["enabled"] or record["phase"] not in ("activated", "config-saved"):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_RUNNING_REQUIRED")
    running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                              monitor_pidfile=MONITOR_PID)
    digest = _first_running_digest(release, running, config_fd=config_fd)
    if digest != marker["running_sha256"]:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_RUNNING_CHANGED")
    empty, desired = _first_inert_staged_manifests(record, release)
    reader = FreeBSDIPFWAdapter(19000, 19099)
    steps = plan_postcommit_cleanup(reader, empty, desired,
                                    require_rollback=record["phase"] == "activated")
    if not steps:
        verify_prior_state(reader, desired, desired)
    if _first_running_digest(release, running, config_fd=config_fd) != digest:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_RUNNING_CHANGED")
    return trees, ("running", digest, tuple((kind, name, tuple(sorted(entries)))
                                            for kind, name, entries in steps))


def native_finish_stopped_bound_config_locked(operation: str, witness: str, *,
                                              config_fd: int, recovery: bool = False,
                                              queue_fd: int | None = None) -> dict:
    """Original PHP relock/actual image, no replay of Config::save.

    The saved candidate may finish cold only in recovery, not during the
    public Apply success path. Base recovery never starts the old engine.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_firewall_transaction import cleanup_committed
    store, record, image = _stopped_bound_config_scope(operation, witness, config_fd=config_fd,
                                                        remove_forward=not recovery)
    queue_options = {} if queue_fd is None else {"queue_fd": queue_fd}
    detail = record["detail"]
    remove_pin = record["stopped_predecessor"].get("remove_trial_sha256")
    if remove_pin is not None and (recovery or record["phase"] != "activated" or
            detail["base"] != detail["candidate"] or image != detail["base"]):
        raise QuiescentPreimageRefused("S13_REMOVE_CONFIG_FORWARD_REFUSED")
    if image == detail["base"] and remove_pin is None:
        if not recovery or record["phase"] not in ("activating", "activated"):
            raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_BASE_REFUSED")
        return _finish_stopped_bound_base_locked(store, record, witness, config_fd=config_fd, **queue_options)
    if record["phase"] not in ("activated", "config-saved"):
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_SAVED_PHASE_REQUIRED")
    def observe(current):
        if remove_pin is not None:
            from shared_apply_operation import native_attest_inert_remove_pending
            if native_attest_inert_remove_pending(current) != remove_pin:
                raise QuiescentPreimageRefused("S13_REMOVE_CONFIG_RESOURCE_CHANGED")
        installed = _stopped_bound_installed(current, config_fd=config_fd, cold_allowed=recovery, **queue_options)
        if remove_pin is not None:
            if (installed[1][0] != "running" or
                    native_attest_inert_remove_pending(current) != remove_pin):
                raise QuiescentPreimageRefused("S13_REMOVE_CONFIG_LIVE_TRIAL_REQUIRED")
        return installed
    finish_options = {} if remove_pin is None else {"stopped_remove_config_fd":config_fd}
    first = observe(record)
    if observe(record) != first:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_PREIMAGE_CHANGED")
    os.fsync(config_fd)
    current = record
    if current["phase"] == "activated":
        current = store._advance_bound_ordinary("config-saved", record, lambda: observe(record) == first,
                                                **finish_options)
        if current != {**record, "phase":"config-saved"} or store.read() != current:
            raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_SAVED_READBACK")
    if observe(current) != first:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_SAVED_CHANGED")
    if first[1][0] == "running":
        empty, desired = _first_inert_staged_manifests(current, WORK / operation / "release")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        cleanup_committed(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
        final = (first[0], ("running", first[1][1], ()))
    else:
        final = first
    result = store._advance_bound_ordinary("committed", current, lambda: observe(current) == final,
                                          **finish_options)
    expected = {k:v for k,v in current.items() if k != "stopped_predecessor"}
    expected["phase"] = "committed"
    if result != expected or store.read() != result:
        raise QuiescentPreimageRefused("S13_STOPPED_CONFIG_COMMITTED_READBACK")
    return result


def native_guard_stopped_bound_restore_shell_locked(operation: str, witness: str, *, config_fd: int = 4,
                                                   queue_fd: int | None = None) -> None:
    """Only the pinned live candidate of an ACTIVATED unsaved transaction may stop."""
    from voice_firewall_transaction import verify_staged_state
    store, record, image = _stopped_bound_config_scope(operation, witness, config_fd=config_fd)
    if (image != record["detail"]["base"] or record["phase"] != "activated" or
            not record["stopped_predecessor"]["enabled"]):
        raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_SCOPE")
    def observe():
        proof = _stopped_bound_installed(record, config_fd=config_fd, cold_allowed=False,
            **({} if queue_fd is None else {"queue_fd": queue_fd}))
        if proof[1][0] != "running":
            raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_RUNNING_REQUIRED")
        empty, desired = _first_inert_staged_manifests(record, WORK / operation / "release")
        verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
        return proof
    first = observe()
    if observe() != first or store.read() != record:
        raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_PREIMAGE_CHANGED")


def _finish_stopped_bound_base_locked(store, record: dict, witness: str, *, config_fd: int,
                                      queue_fd: int | None = None) -> dict:
    """Restore the old STOPPED tree and empty physical kernel, never launch it."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_firewall_transaction import verify_staged_state, rollback_uncommitted

    queue_options = {} if queue_fd is None else {"queue_fd": queue_fd}
    detail = record["detail"]
    base, operation = detail["base"], detail["id"]
    old_hash, new_hash, trees = _stopped_bound_pins(record, config_fd=config_fd, **queue_options)
    try:
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    except QuiescentPreimageRefused:
        native_guard_stopped_bound_restore_shell_locked(operation, witness, config_fd=config_fd, **queue_options)
        command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
                   "shared-apply-stopped-bound-restore-physical", operation, witness)
        if queue_fd is not None:
            command += ("--inherited-queue",)
        inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
        reply = _run_bound_restore_joined(command, pass_fds=inherited,
                                          budget=120, capture_output=True)
        if reply.returncode != 0 or reply.stdout != b"stopped-bound-physical=restored\n":
            raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_OUTCOME_UNCERTAIN")
    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    # A same-release Config-only change can still have installed rules
    # from EMPTY. Qualify and unwind those rules even if the trees hash equal.
    if old_hash == new_hash and trees == (new_hash, None, None, old_hash):
        release = WORK / operation / "release"
        try:
            _empty_kernel(release)
        except VoiceFirewallError:
            empty, desired = _first_inert_staged_manifests(record, release)
            verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
            if _stopped_bound_pins(record, config_fd=config_fd, **queue_options) != (old_hash,new_hash,trees):
                raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_TREE_CHANGED")
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            rollback_uncommitted(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
    attest_inert_bound_cold_recovery(record, restored=False, config_fd=config_fd, config_digest=base, **queue_options)
    if not _restore_bound_parked_cold_locked(record, config_fd=config_fd, config_digest=base, queue_fd=queue_fd):
        _restore_bound_installed_cold_locked(record, config_fd=config_fd, config_digest=base, queue_fd=queue_fd)
    attest_inert_bound_cold_recovery(record, restored=True, config_fd=config_fd, config_digest=base, **queue_options)
    _retire_running_rollback_residue_locked(record, config_fd=config_fd, config_digest=base, stopped=True, **queue_options)
    def exact():
        attest_inert_bound_cold_recovery(record, restored=True, config_fd=config_fd, config_digest=base, **queue_options)
        _, _, final = _stopped_bound_pins(record, config_fd=config_fd, **queue_options)
        if final[0] != old_hash or final[1:3] != (None,None):
            raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_RESIDUE")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return True
    os.fsync(config_fd)
    result = store._advance_bound_ordinary("restored", record, exact)
    expected = {k:v for k,v in record.items() if k != "stopped_predecessor"}
    expected["phase"] = "restored"
    if result != expected or store.read() != result:
        raise QuiescentPreimageRefused("S13_STOPPED_ROLLBACK_READBACK")
    return result


def _inert_remove_pending_stop_scope_locked(operation: str, witness: str, *,
                                            config_fd: int, queue_fd: int | None):
    """No generic pending Stop: re-prove exact Remove rollback + locked Config."""
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import (
        OP_ID, DIGEST, _config_observation_witness, native_attest_inert_remove_rollback)
    from shared_apply_seal import verify_seal
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            type(config_fd) is not int or config_fd != 4 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd < 3 or queue_fd in (4, 9)))):
        raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") not in ("activated", "config-saved") or
            record["detail"]["id"] != operation or
            record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1):
        raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_OWNER_REQUIRED")
    detail = record["detail"]
    base = detail["base"]
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    resource = native_attest_inert_remove_rollback(record)
    if (detail["changed_fields"] != [] or detail["candidate"] != base or
            _config_observation_witness(detail, plan, base) != witness or
            record.get("stopped_predecessor", {}).get("remove_trial_sha256") != resource["sha256"] or
            store.read() != record):
        raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_WITNESS_REQUIRED")
    return store, record, resource


def native_guard_inert_remove_pending_stop_locked(operation: str, witness: str, *,
                                                   config_fd: int = 4,
                                                   queue_fd: int | None = None) -> tuple[int, int]:
    """Only the pinned live pending trial may reach the existing Stop helper."""
    import json
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_previous_physical import _running_native
    from shared_apply_operation import native_attest_inert_remove_rollback
    store, record, resource = _inert_remove_pending_stop_scope_locked(
        operation, witness, config_fd=config_fd, queue_fd=queue_fd)
    release = WORK / operation / "release"

    def observe():
        current = _inert_remove_pending_stop_scope_locked(
            operation, witness, config_fd=config_fd, queue_fd=queue_fd)
        if current[1:] != (record, resource):
            raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_CHANGED")
        roots = [json.loads(_verify_original_pinned_root(detail=record[dk], binding=record[pk],
                    parent=WORK, owner_uid=0))
                 for dk, pk in (("previous", "previous_manifest"), ("detail", "manifest"))]
        if (any(r["service"]["enabled"] is not True or r["service"]["target_mode"] not in ("all", "list")
                for r in roots) or roots[0]["service"]["target_mode"] != roots[1]["service"]["target_mode"]):
            raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_MODE_CHANGED")
        proof = _stopped_bound_installed(record, config_fd=config_fd, cold_allowed=False, queue_fd=queue_fd)
        if proof[1][0] != "running":
            raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_RUNNING_REQUIRED")
        running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                  monitor_pidfile=MONITOR_PID)
        if (_first_running_digest(release, running, config_fd=config_fd) !=
                record["stopped_predecessor"]["running_sha256"] or store.read() != record or
                native_attest_inert_remove_rollback(record) != resource):
            raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_PROCESS_CHANGED")
        return proof, running
    first = observe()
    if observe() != first:
        raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_RACED")
    return first[1].pid, first[1].monitor_pid


def native_guard_inert_remove_pending_stopped_locked(operation: str, witness: str, *,
                                                      config_fd: int = 4,
                                                      queue_fd: int | None = None) -> None:
    """Re-attest original pending owner and zero processes after real Stop."""
    from shared_apply_operation import native_attest_inert_remove_rollback
    store, record, resource = _inert_remove_pending_stop_scope_locked(
        operation, witness, config_fd=config_fd, queue_fd=queue_fd)
    attest_inert_bound_cold_recovery(record, restored=False, config_fd=config_fd,
        config_digest=record["detail"]["base"], queue_fd=queue_fd, remove_rollback=True)
    if store.read() != record or native_attest_inert_remove_rollback(record) != resource:
        raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOPPED_CHANGED")
    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))


def native_finish_inert_remove_cold_locked(operation: str, witness: str, *,
                                          config_fd: int,
                                          queue_fd: int | None = None) -> dict:
    """Original Remove rollback coordinator; never start a process.

    The private caller must own setup.lock/FD9 and the original PHP FD4.
    Only the durable pre-COMMITTING resource rollback selects the old
    owner for an equal saved Config. Reuse the existing parked/installed
    atomic tree recovery and scoped reversible IPFW machinery.
    """
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import (
        OP_ID, DIGEST, _config_observation_witness, native_attest_inert_remove_rollback)
    from shared_apply_seal import verify_seal
    from voice_firewall_transaction import verify_staged_state, rollback_uncommitted

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            type(config_fd) is not int or config_fd != 4):
        raise QuiescentPreimageRefused("S13_REMOVE_COLD_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record["detail"]["id"] != operation or
            record["phase"] not in ("prepared", "activating", "activated", "config-saved", "committed") or
            record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1):
        raise QuiescentPreimageRefused("S13_REMOVE_COLD_OWNER_REQUIRED")
    detail = record["detail"]
    base = detail["base"]
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    if (base != detail["candidate"] or detail["changed_fields"] != [] or
            _config_observation_witness(detail, plan, base) != witness):
        raise QuiescentPreimageRefused("S13_REMOVE_COLD_CONFIG_WITNESS_REQUIRED")
    resource = native_attest_inert_remove_rollback(record)
    options = dict(config_fd=config_fd, config_digest=base, queue_fd=queue_fd,
                   remove_rollback=True)

    def attest(restored):
        if store.read() != record or native_attest_inert_remove_rollback(record) != resource:
            raise QuiescentPreimageRefused("S13_REMOVE_COLD_RESOURCE_CHANGED")
        attest_inert_bound_cold_recovery(record, restored=restored, **options)
        if store.read() != record or native_attest_inert_remove_rollback(record) != resource:
            raise QuiescentPreimageRefused("S13_REMOVE_COLD_RESOURCE_CHANGED")

    try:
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    except QuiescentPreimageRefused:
        # Only the exact complete pending live trial may use the existing
        # process-only Stop boundary. Partial/foreign process census refuses.
        native_guard_inert_remove_pending_stop_locked(operation, witness,
            config_fd=config_fd, queue_fd=queue_fd)
        command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
                   "shared-apply-inert-remove-stop-physical", operation, witness)
        if queue_fd is not None:
            command += ("--inherited-queue",)
        inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
        reply = _run_bound_restore_joined(command, pass_fds=inherited,
                                          budget=120, capture_output=True)
        if reply.returncode != 0 or reply.stdout != b"inert-remove-pending-physical=stopped\n":
            raise QuiescentPreimageRefused("S13_REMOVE_PENDING_STOP_OUTCOME_UNCERTAIN")
        native_guard_inert_remove_pending_stopped_locked(operation, witness,
            config_fd=config_fd, queue_fd=queue_fd)
    attest(False)
    if record["phase"] != "prepared":
        old_hash = verify_seal(WORK / record["previous"]["id"], owner=0)["sha256"]["release"]
        new_hash = verify_seal(WORK / operation, owner=0)["sha256"]["release"]
        trees = _cold_recovery_trees(COMMON_ACTIVE, operation, old_hash, new_hash,
            phase=record["phase"], restored=False, owner_uid=0)
        # A saved checkpoint may have already deleted some/all forward
        # stage tables. Complete ONLY that exact cleanup, then reuse the
        # original Stop suffix actuator, under the durable Remove intent.
        if record["phase"] == "config-saved" and trees == (new_hash, None, None, old_hash):
            release = WORK / operation / "release"
            try:
                _empty_kernel(release)
            except VoiceFirewallError:
                from voice_firewall_transaction import cleanup_committed, resume_original_stop_cleanup
                state = _observe_remove_saved_kernel(record, release)
                attest(False)
                if _observe_remove_saved_kernel(record, release) != state:
                    raise QuiescentPreimageRefused("S13_REMOVE_SAVED_KERNEL_CHANGED")
                empty, desired = _first_inert_staged_manifests(record, release)
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                adapter = FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True)
                if state[0] == "saved-image":
                    cleanup_committed(adapter, empty, desired)
                attest(False)
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                resume_original_stop_cleanup(adapter, desired)
                _empty_kernel(release)
                attest(False)
        # Equal release hashes do not mean the kernel was never activated.
        if record["phase"] != "config-saved" and old_hash == new_hash and trees == (new_hash, None, None, old_hash):
            release = WORK / operation / "release"
            try:
                _empty_kernel(release)
            except VoiceFirewallError:
                if record["phase"] == "committed":
                    raise
                empty, desired = _first_inert_staged_manifests(record, release)
                verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
                attest(False)
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                rollback_uncommitted(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True),
                                     empty, desired)
                _empty_kernel(release)
        if not _restore_bound_parked_cold_locked(record, **options):
            _restore_bound_installed_cold_locked(record, **options)
        attest(True)
        _retire_running_rollback_residue_locked(record, stopped=True, **options)
    attest(True)
    return store._finish_bound_remove_restore_locked(record, config_fd=config_fd,
        config_digest=base, queue_fd=queue_fd)


def native_install_first_disabled_bound_locked(record: dict, *, preimage: QuiescentPreimage,
                                               config_fd: int, config_digest: str) -> tuple:
    """Install only a first disabled bound release under the original locks.

    Reuse atomic_install_tree. No launcher, firewall operation, Config save,
    new WAL or fallback. Retain the original ACTIVATING on uncertain install.
    """
    import json
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import _verify_original_pinned_root
    from shared_apply_seal import _stat

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(record) is not dict or record.get("phase") != "activating" or
            type(preimage) is not QuiescentPreimage or
            "previous" in record or "previous_manifest" in record or "found" in record or
            record.get("manifest", {}).get("schema") != 1 or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_SCOPE_REQUIRED")
    detail, pin = record["detail"], record["manifest"]
    if (config_digest != detail["base"] or detail["base"] == detail["candidate"] or
            preimage != QuiescentPreimage(detail["id"], pin["root_sha256"], None, None,
                detail["base"], detail["candidate"], None, "first-install-empty",
                preimage.kernel_state, "no-prior-data") or
            preimage.kernel_state not in ("native-kernel-absent", "native-managed-kernel-empty")):
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_PREIMAGE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    work = WORK / detail["id"]
    active = COMMON_ACTIVE
    backup = active.with_name("runtime-v2-backups")

    def observe():
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=pin, parent=WORK, owner_uid=0))
        if root["service"]["enabled"] is not False:
            raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_MODE_REQUIRED")
        observed = _first_inert_recovery_layout(record, config_fd=config_fd,
            config_digest=config_digest, queue_fd=None, store=store)
        if observed[2] != preimage.kernel_state:
            raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_KERNEL_CHANGED")
        return observed

    first = observe()
    live, stage, kernel = first
    if (stage is not None or (live is not None and live[0] != "empty") or
            observe() != first):
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_LAYOUT_CHANGED")
    if live is not None:
        # Empty and absent are the admitted first-install preimages. Avoid
        # producing a fictitious predecessor backup from an empty directory.
        info = _stat(active, 0, directory=True)
        if ("empty", info.st_dev, info.st_ino) != live or observe() != first:
            raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_EMPTY_CHANGED")
        os.rmdir(active)  # never recursively delete even one unexpected file
        directory = os.open(active.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    if observe() != (None, None, kernel):
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_LAYOUT_CHANGED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    reply = _run_bound_restore_joined(
        ("/bin/sh", "-c", '. "$1"; . "$2"; atomic_install_tree "$3" "$4" "$5" "$6"',
         "zapret-first-disabled", str(SCRIPT / "backend/common.sh"),
         str(SCRIPT / "backend/atomic.sh"), str(work / "release"), str(active), str(backup), detail["id"]),
        pass_fds=(9, config_fd), budget=60, capture_output=True)
    if reply.returncode != 0 or reply.stdout != b"\n":
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_OUTCOME_UNCERTAIN")
    installed = observe()
    if (installed[0] is None or installed[0][0] != "candidate" or installed[1] is not None or
            observe() != installed):
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_READBACK_CHANGED")
    # Original writer independently attests the same installed tree and
    # process/kernel state before advancing the existing WAL.
    result, receipt = store._record_native_bound_activated(record, preimage=preimage,
        config_fd=config_fd, config_digest=config_digest)
    if result != {**record, "phase": "activated"} or store.read() != result:
        raise QuiescentPreimageRefused("FIRST_DISABLED_INSTALL_READBACK_CHANGED")
    return result, receipt


def native_write_first_enabled_handoff_locked(operation: str, witness: str, stream, *,
                                              config_fd: int,
                                              queue_fd: int | None = None) -> dict:
    """Consume one original first-enabled PREPARED witness under PHP FD4."""
    import json
    import sys
    from dataclasses import asdict, fields
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import DIGEST, OP_ID, _config_save_witness, _first_running_pin_matches
    from shared_apply_seal import verify_seal

    _first_enabled_checkpoint("D03")
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _first_enabled_checkpoint("D04")
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            record["detail"]["id"] != operation or
            "previous" in record or "previous_manifest" in record or "found" in record or
            not _first_enabled_queue_scope(record, queue_fd, config_fd)):
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_OWNER_REQUIRED")
    learning = record["manifest"]["schema"] == 2
    detail = record["detail"]
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    if (witness != _config_save_witness(detail, plan) or
            detail["base"] == detail["candidate"]):
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_CONFIG_CHANGED")
    raw = stream.read(4097)
    if (len(raw) > 4096 or not raw.endswith(b"\n") or raw.count(b"\n") != 1):
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_WIRE_INVALID")
    parsed = json.loads(raw)
    if (type(parsed) is not dict or
            set(parsed) != {field.name for field in fields(QuiescentPreimage)}):
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_WIRE_INVALID")
    preimage = QuiescentPreimage(**parsed)
    exact = (json.dumps(asdict(preimage), sort_keys=True, separators=(",", ":"),
                        ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    if exact != raw or store.read() != record:
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_WIRE_CHANGED")
    _first_enabled_checkpoint("D05")
    result, receipt = native_install_first_enabled_bound_locked(
        record, preimage=preimage, config_fd=config_fd, config_digest=detail["base"],
        queue_fd=queue_fd)
    pinned = result.get("first_running_sha256") if type(result) is dict else None
    expected = {**record, "phase": "activated", "first_running_sha256": pinned}
    if learning and type(result) is dict:
        seed = result.get("first_pretraffic_sha256")
        if type(seed) is not str or not DIGEST.fullmatch(seed):
            raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_PRETRAFFIC_REQUIRED")
        expected["first_pretraffic_sha256"] = seed
    if (type(pinned) is not str or not DIGEST.fullmatch(pinned) or
            result != expected or
            store.read() != result or type(receipt) is not StagedBoundRuntimeReceipt or
            receipt.running is None or learning != (receipt.pretraffic_sha256 is not None) or
            receipt.kernel_state != "native-managed-kernel-staged" or
            not _first_running_pin_matches(result, receipt.running, config_fd,
                                           pretraffic_sha256=receipt.pretraffic_sha256)):
        raise QuiescentPreimageRefused("FIRST_ENABLED_HANDOFF_READBACK_REQUIRED")
    _first_enabled_checkpoint("D24")
    return {"result": "first-enabled-activated", "id": operation}


def native_write_first_disabled_handoff_locked(operation: str, witness: str, stream, *,
                                               config_fd: int) -> dict:
    """Original FD4 child consumes its FD9 parent's exact first cold proof."""
    import json
    import sys
    from dataclasses import asdict, fields
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import DIGEST, OP_ID, _config_save_witness
    from shared_apply_seal import verify_seal

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            record["detail"]["id"] != operation or
            "previous" in record or "previous_manifest" in record or "found" in record or
            record.get("manifest", {}).get("schema") != 1):
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_OWNER_REQUIRED")
    detail = record["detail"]
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    if (witness != _config_save_witness(detail, plan) or
            detail["base"] == detail["candidate"]):
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_CONFIG_CHANGED")
    raw = stream.read(4097)
    if (len(raw) > 4096 or not raw.endswith(b"\n") or raw.count(b"\n") != 1):
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_WIRE_INVALID")
    parsed = json.loads(raw)
    if (type(parsed) is not dict or
            set(parsed) != {field.name for field in fields(QuiescentPreimage)}):
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_WIRE_INVALID")
    preimage = QuiescentPreimage(**parsed)
    exact = (json.dumps(asdict(preimage), sort_keys=True, separators=(",", ":"),
                        ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    if exact != raw or store.read() != record:
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_WIRE_CHANGED")
    result, receipt = native_install_first_disabled_bound_locked(
        record, preimage=preimage, config_fd=config_fd, config_digest=detail["base"])
    if (result != {**record, "phase": "activated"} or
            store.read() != result or type(receipt) is not StagedBoundRuntimeReceipt or
            receipt.running is not None or receipt.pretraffic_sha256 is not None):
        raise QuiescentPreimageRefused("FIRST_DISABLED_HANDOFF_READBACK_REQUIRED")
    return {"result": "first-disabled-activated", "id": operation}


def _finish_first_pristine_locked(store, record: dict, *, config_fd: int,
                                  config_digest: str, queue_fd: int | None) -> dict:
    """Restore first cold tree with exact base and reversible kernel."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    def observe():
        return _first_inert_recovery_layout(record, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd, store=store,
            first_learning_base=queue_fd is not None)

    first = observe()
    if observe() != first:
        raise QuiescentPreimageRefused("FIRST_BOUND_TREE_CHANGED")
    if first[2] == "native-managed-kernel-staged":
        first = _rollback_first_inert_kernel(record,
            WORK / record["detail"]["id"] / "release", config_fd=config_fd,
            first=first, observe=observe)
    live, staged, kernel = first[:3]
    target = None
    if staged is not None:
        target = COMMON_ACTIVE.parent / f".{COMMON_ACTIVE.name}.stage.{record['detail']['id']}"
    elif live is not None and live[0] == "candidate":
        target = COMMON_ACTIVE
    if target is not None:
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if observe() != first:
            raise QuiescentPreimageRefused("FIRST_BOUND_TREE_CHANGED")
        try:
            reply = _run_bound_restore_joined(
                ("/bin/sh", "-c", '. "$1"; atomic_remove_tree "$2"',
                 "zapret-first-cold", str(SCRIPT / "backend/atomic.sh"), str(target)),
                pass_fds=(9, config_fd), budget=20)
        except (OSError, subprocess.SubprocessError):
            raise QuiescentPreimageRefused("FIRST_BOUND_TREE_REMOVE_UNCERTAIN") from None
        if reply.returncode != 0 or _present(target):
            raise QuiescentPreimageRefused("FIRST_BOUND_TREE_REMOVE_FAILED")

    # Persist the removal (including a resumed already-absent tree) before WAL.
    directory_fd = os.open(COMMON_ACTIVE.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)

    def exact():
        observed = observe()
        expected_live = None if target == COMMON_ACTIVE else live
        return observed == (expected_live, None, kernel, *first[3:]) and observe() == observed

    result = store._advance_bound_ordinary("restored", record, exact)
    expected = {**record, "phase": "restored"}
    expected.pop("failure", None)  # Only after the original exact recovery.
    if result != expected or store.read() != result:
        raise QuiescentPreimageRefused("FIRST_BOUND_PRISTINE_READBACK_REQUIRED")
    return result


def _first_saved_running_kernel(record: dict, release: Path, *, config_fd: int) -> tuple:
    """Observe the pinned running candidate and only its known IPFW stages."""
    from neutral_schema3_previous_physical import _running_native
    from voice_firewall_transaction import plan_postcommit_cleanup

    pinned = record.get("first_running_sha256")
    if pinned is None:
        raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_RUNNING_PIN_REQUIRED")
    running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                              monitor_pidfile=MONITOR_PID)
    if _first_running_digest(release, running, config_fd=config_fd) != pinned:
        raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_RUNNING_CHANGED")
    empty, desired = _first_inert_staged_manifests(record, release)
    reader = FreeBSDIPFWAdapter(19000, 19099)
    # Even if ALL stages vanished, ACTIVATED still needs rollback evidence.
    steps = plan_postcommit_cleanup(reader, empty, desired,
                                    require_rollback=record["phase"] == "activated")
    if not steps:
        verify_prior_state(reader, desired, desired)
    if _first_running_digest(release, running, config_fd=config_fd) != pinned:
        raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_RUNNING_CHANGED")
    return ("native-managed-kernel-staged" if steps else "native-managed-kernel-final",
            pinned, tuple((kind, name, tuple(sorted(entries))) for kind, name, entries in steps))


def _finish_first_saved_locked(store, record: dict, *, config_fd: int,
                               config_digest: str) -> dict:
    """Recover a distinct saved first inert candidate, without engine actions."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_firewall_transaction import cleanup_committed

    def observe(current):
        return _first_inert_recovery_layout(current, config_fd=config_fd,
            config_digest=config_digest, queue_fd=None, store=store, saved=True)

    first = observe(record)
    if observe(record) != first:
        raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_IMAGE_CHANGED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    os.fsync(config_fd)
    current = record
    if current["phase"] == "activated":
        current = store._advance_bound_ordinary("config-saved", current,
            lambda: observe(record) == first and observe(record) == first)
        if current != {**record, "phase": "config-saved"} or store.read() != current:
            raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_READBACK_REQUIRED")
    kernel = first[2]
    if type(kernel) is tuple and kernel[0] == "native-managed-kernel-staged":
        if current["phase"] != "config-saved" or observe(current) != first:
            raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_IMAGE_CHANGED")
        empty, desired = _first_inert_staged_manifests(current,
            WORK / current["detail"]["id"] / "release")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        cleanup_committed(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
        final = (first[0], first[1], ("native-managed-kernel-final", kernel[1], ()))
    else:
        final = first
    result = store._advance_bound_ordinary("committed", current,
        lambda: observe(current) == final and observe(current) == final)
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if result != {**record, "phase": "committed"} or store.read() != result:
        raise QuiescentPreimageRefused("FIRST_BOUND_SAVED_READBACK_REQUIRED")
    return result


def _finish_first_learning_saved_locked(store, record: dict, *, config_fd: int,
                                        config_digest: str, queue_fd: int) -> dict:
    """Resume the original first Auto saved image without restarting its owner."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import (attest_bound_learning_staged_generation,
                                  attest_learning_epoch_finalizing_generation)
    from auto_detect_post_drop import (_learning_release_sources, _qualified_learning_sources,
                                      _original_epoch_queue,
                                      native_finish_first_bound_learning_epoch_locked)
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import _stat
    from voice_firewall_transaction import cleanup_committed, verify_staged_state

    detail = record["detail"]
    if (record["phase"] not in ("activated", "epoch-finalizing") or
            "previous" in record or "previous_manifest" in record or "found" in record or
            record.get("manifest", {}).get("schema") != 2 or
            config_digest != detail["candidate"] or detail["base"] == config_digest):
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    work = WORK / detail["id"]
    release = work / "release"
    workspace, candidate, sources = _learning_release_sources(COMMON_ACTIVE)
    if workspace != work or candidate != config_digest:
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_SOURCE_CHANGED")
    _, names = _qualified_learning_sources(sources, PRODUCER_ROOT)
    queue, receipts = _original_epoch_queue(names)

    def observe(current):
        def attest():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != current:
                raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_OWNER_CHANGED")
            verify_original_operation_pins(record=current, parent=WORK, owner_uid=0)
            _stat(COMMON_ACTIVE.parent, 0, directory=True)
            _safe_empty_directory(COMMON_ACTIVE.with_name("runtime-v2-backups"), 0)
            _stat(EPOCH_ROOT, 0, directory=True)
            _reject_cold_recovery_residue(COMMON_ACTIVE)
            if (any(item.name != detail["id"] for item in WORK.iterdir()) or
                    set(item.name for item in EPOCH_ROOT.iterdir()) != {detail["id"]} or
                    any(item.name.startswith((f".{COMMON_ACTIVE.name}.stage.",
                        f".{COMMON_ACTIVE.name}.old.")) for item in COMMON_ACTIVE.parent.iterdir())):
                raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_RESIDUE")
            if _learning_release_sources(COMMON_ACTIVE) != (work, candidate, sources):
                raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_SOURCE_CHANGED")
            proof = (attest_bound_learning_staged_generation(current, config_fd)
                     if current["phase"] == "activated" else
                     attest_learning_epoch_finalizing_generation(detail["id"]))
            if (proof.operation_id != detail["id"] or proof.generation != detail["id"] or
                    proof.owner_candidate_sha256 != config_digest or proof.learning != sources):
                raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_PROOF_CHANGED")
            return proof

        proof = attest()
        tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
        kernel = _first_saved_running_kernel(current, release, config_fd=config_fd)
        if current["phase"] == "activated":
            empty, desired = _first_inert_staged_manifests(current, release)
            verify_staged_state(FreeBSDIPFWAdapter(19000, 19099), empty, desired)
        with queue.inherited_exclusive(queue_fd):
            _, data = receipts._attest_learning_running_seed(proof, queue, workspace=work,
                attest=attest, unfinished=current["phase"] == "activated")
            if data["pretraffic_sha256"] != current.get("first_pretraffic_sha256"):
                raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_SEED_CHANGED")
            if (current["phase"] == "epoch-finalizing" and
                    _present(EPOCH_ROOT / detail["id"] / "epoch.json") and
                    (kernel[0] != "native-managed-kernel-final" or
                     receipts.verify_learning_stopped_epoch(proof, workspace=work) != data)):
                raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_EPOCH_CHANGED")
        if (_full_prior_tree(work, COMMON_ACTIVE, 0) != tree or attest() != proof or
                _first_saved_running_kernel(current, release, config_fd=config_fd) != kernel):
            raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_WITNESS_CHANGED")
        return tree, kernel, data

    first = observe(record)
    if observe(record) != first:
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_WITNESS_CHANGED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    os.fsync(config_fd)
    current = record
    if current["phase"] == "activated":
        current = store._advance_bound_ordinary("epoch-finalizing", record,
            lambda: observe(record) == first)
        if current != {**record, "phase": "epoch-finalizing"} or store.read() != current:
            raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_READBACK_REQUIRED")
    if observe(current) != first:
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_WITNESS_CHANGED")
    tree, kernel, data = first
    if kernel[0] == "native-managed-kernel-staged":
        empty, desired = _first_inert_staged_manifests(current, release)
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        cleanup_committed(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
    final = (tree, ("native-managed-kernel-final", kernel[1], ()), data)
    if observe(current) != final:
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_FINAL_CHANGED")
    epoch = native_finish_first_bound_learning_epoch_locked(current, config_fd=config_fd,
        config_digest=config_digest, queue_fd=queue_fd)
    if epoch != data:
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_EPOCH_CHANGED")
    result = store._advance_bound_ordinary("committed", current,
        lambda: observe(current) == final and observe(current) == final)
    if result != {**record, "phase": "committed"} or store.read() != result:
        raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_READBACK_REQUIRED")
    return result


def finish_first_config_recovery_locked(operation: str, witness_sha256: str, *,
                                         config_fd: int, queue_fd: int | None = None) -> dict:
    """Classify the exact sealed plan and saved image under original FD4."""
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import DIGEST, OP_ID, _config_observation_witness
    from shared_apply_seal import verify_seal

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness_sha256) is not str or not DIGEST.fullmatch(witness_sha256) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd < 3 or
                                       queue_fd in (9, config_fd)))):
        raise QuiescentPreimageRefused("FIRST_BOUND_CONFIG_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record["detail"]["id"] != operation or
            "previous" in record or "previous_manifest" in record or "found" in record or
            record.get("manifest", {}).get("schema") not in (1, 2)):
        raise QuiescentPreimageRefused("FIRST_BOUND_CONFIG_OWNER_REQUIRED")
    learning = record["manifest"]["schema"] == 2
    if (record["phase"] not in (("activated", "epoch-finalizing") if learning else
                               ("activated", "config-saved")) or
            learning != (queue_fd is not None)):
        raise QuiescentPreimageRefused("FIRST_BOUND_CONFIG_OWNER_REQUIRED")
    detail = record["detail"]
    base, candidate = detail["base"], detail["candidate"]
    if base == candidate:
        raise QuiescentPreimageRefused("FIRST_BOUND_CONFIG_AMBIGUOUS_IMAGE")
    plan_sha = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    if witness_sha256 == _config_observation_witness(detail, plan_sha, candidate):
        if learning:
            _finish_first_learning_saved_locked(store, record, config_fd=config_fd,
                config_digest=candidate, queue_fd=queue_fd)
        else:
            _finish_first_saved_locked(store, record, config_fd=config_fd, config_digest=candidate)
        return {"result": "original-first-config-committed", "id": operation}
    if (record["phase"] == "activated" and
            witness_sha256 == _config_observation_witness(detail, plan_sha, base)):
        if "first_running_sha256" in record:
            # A previous interrupted Stop can already be process-free; never
            # send another signal in that case. Otherwise qualify the exact
            # original running owner and join its physical Stop under FD9/FD4.
            try:
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            except QuiescentPreimageRefused:
                if learning:
                    _stop_first_running_base_joined_locked(store, record,
                        config_fd=config_fd, config_digest=base, queue_fd=queue_fd)
                else:
                    _stop_first_running_base_joined_locked(store, record,
                        config_fd=config_fd, config_digest=base)
        if learning:
            _finish_first_pristine_locked(store, record, config_fd=config_fd,
                config_digest=base, queue_fd=queue_fd)
            return {"result": "original-bound-cold-restored", "id": operation}
        return finish_bound_cold_restore_locked(operation, base, config_fd=config_fd)
    raise QuiescentPreimageRefused("FIRST_BOUND_CONFIG_IMAGE_REFUSED")


def finish_bound_cold_restore_locked(operation: str, config_digest: str, *,
                                     config_fd: int, queue_fd: int | None = None) -> dict:
    """Original PHP owns the native Config lock through the restored fsync."""
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import DIGEST, OP_ID

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd < 3 or
                                       queue_fd in (9, config_fd)))):
        raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_NATIVE_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (type(record) is not dict or record["detail"]["id"] != operation or
            record["phase"] not in ("activating", "activated", MANAGED_WRITING) or
            "running_predecessor" in record or "stopped_predecessor" in record or
            "found" in record or (record.get("manifest", {}).get("schema") != 1 and not (
                record["phase"] == MANAGED_WRITING and
                "learning" in record.get("managed", {}) and queue_fd is not None)) or
            record["detail"]["base"] != config_digest):
        raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_ORIGINAL_OWNER_REQUIRED")
    if "previous" not in record:
        _finish_first_pristine_locked(store, record, config_fd=config_fd,
                                     config_digest=config_digest, queue_fd=queue_fd)
        return {"result": "original-bound-cold-restored", "id": operation}
    if record["previous"]["candidate"] != config_digest:
        raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_ORIGINAL_OWNER_REQUIRED")

    def exact():
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        if not _restore_bound_parked_cold_locked(
                record, config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd):
            _restore_bound_installed_cold_locked(
                record, config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd)
        attest_inert_bound_cold_recovery(
            record, restored=True, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd)
        if _remove_bound_pristine_stage_locked(record, config_fd=config_fd, queue_fd=queue_fd):
            # The exact stage removal is the only physical mutation here.
            # Prove the old tree, Config, producer and kernel again before WAL.
            attest_inert_bound_cold_recovery(
                record, restored=True, config_fd=config_fd,
                config_digest=config_digest, queue_fd=queue_fd)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return True

    expected = {**record, "phase": "restored"}
    if record["phase"] == MANAGED_WRITING:
        expected.pop("managed")
        result = _finish_managed_recovery_locked(store, record, config_fd=config_fd,
                                                queue_fd=queue_fd)
    else:
        result = store._advance_bound_ordinary("restored", record, exact)
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if result != expected or store.read() != result:
        raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_READBACK_REQUIRED")
    return {"result": "original-bound-cold-restored", "id": operation}


def finish_managed_config_recovery_locked(operation: str, witness_sha256: str, *,
                                           config_fd: int, queue_fd: int | None = None) -> dict:
    """Recover only from the exact persisted Model observed by the FD4 owner."""
    import sys
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import DIGEST, OP_ID, _config_observation_witness
    from shared_apply_seal import verify_seal

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness_sha256) is not str or not DIGEST.fullmatch(witness_sha256) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd < 3 or
                                       queue_fd in (9, config_fd)))):
        raise QuiescentPreimageRefused("MANAGED_CONFIG_RECOVERY_NATIVE_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    record = store.read()
    if (record is None or record["phase"] != MANAGED_CONFIG_SAVING or
            record["detail"]["id"] != operation):
        raise QuiescentPreimageRefused("MANAGED_CONFIG_RECOVERY_OWNER_REQUIRED")
    detail = record["detail"]
    base, candidate = detail["base"], detail["candidate"]
    if base == candidate:
        raise QuiescentPreimageRefused("MANAGED_CONFIG_RECOVERY_AMBIGUOUS_IMAGE")
    plan_sha = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    images = {_config_observation_witness(detail, plan_sha, image): image
              for image in (base, candidate)}
    image = images.get(witness_sha256)
    from shared_apply_operation import _managed_config_ready
    learning = "learning" in record.get("managed", {})
    if (image is None or (learning and queue_fd is None) or
            (image == candidate and not learning and not _managed_config_ready(record))):
        raise QuiescentPreimageRefused("MANAGED_CONFIG_RECOVERY_IMAGE_REFUSED")

    phase = "committed" if image == candidate else "restored"
    result = _finish_managed_recovery_locked(store, record, config_fd=config_fd,
                                            queue_fd=queue_fd, saved_image=image)
    expected = {**record, "phase": phase}
    expected.pop("managed")
    if learning and phase == "committed":
        expected["managed_learning_terminal"] = record["managed"]
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if result != expected or store.read() != result:
        raise QuiescentPreimageRefused("MANAGED_CONFIG_RECOVERY_READBACK_REQUIRED")
    return {"result": "original-managed-config-" + phase, "id": operation}


def native_finish_bound_cold_restore(record: dict) -> dict:
    """Existing FD9 caller -> original P2a if present -> PHP Config -> WAL."""
    import json
    import sys
    from auto_detect_post_drop import (_original_epoch_queue, _learning_release_sources,
                                      _qualified_learning_sources)

    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_NATIVE_SCOPE_REQUIRED")
    require_lifecycle_lock()
    store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
    first_learning = (type(record) is dict and record.get("manifest", {}).get("schema") == 2 and
        record.get("phase") in ("activated", "epoch-finalizing") and
        "previous" not in record and "previous_manifest" not in record and "found" not in record and
        "first_running_sha256" in record and "first_pretraffic_sha256" in record)
    managed_learning = (type(record) is dict and
        record.get("phase") in (MANAGED_WRITING, MANAGED_CONFIG_SAVING) and
        record.get("manifest", {}).get("schema") == 2 and
        record.get("previous_manifest", {}).get("schema") == 2 and
        type(record.get("managed")) is dict and "learning" in record["managed"] and
        "previous" in record)
    if (type(record) is not dict or store.read() != record or
            (not first_learning and (
            record.get("phase") not in ("activating", "activated", "config-saved", MANAGED_WRITING, MANAGED_CONFIG_SAVING) or
            "found" in record or (record.get("manifest", {}).get("schema") != 1 and not managed_learning) or
            (record["phase"] == "config-saved" and "previous" in record) or
            ("previous" in record and record["previous"]["candidate"] != record["detail"]["base"]) or
            ("previous" not in record and (record["phase"] not in ("activating", "activated", "config-saved") or
                                           "previous_manifest" in record))))):
        raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_ORIGINAL_OWNER_REQUIRED")
    detail = record["detail"]
    recover_save = record["phase"] == MANAGED_CONFIG_SAVING
    first_save = first_learning or ("previous" not in record and
                                    record["phase"] in ("activated", "config-saved"))
    action = ("ordinary-first-recover" if first_save else
              "managed-save-recover" if recover_save else "ordinary-restore-finish")
    command = ["/usr/local/bin/php", str(SCRIPT / "shared_apply_config.php"),
               action, detail["id"], detail["page"]]

    def invoke(fd=None):
        require_lifecycle_lock()
        if store.read() != record:
            raise QuiescentPreimageRefused("BOUND_COLD_RECOVERY_JOURNAL_CHANGED")
        args = command if fd is None else command + ["--queue-fd=" + str(fd)]
        try:
            reply = _run_bound_restore_joined(args, capture_output=True,
                                                pass_fds=(9,) if fd is None else (fd, 9),
                                                budget=90)
        except subprocess.SubprocessError:
            # Child may already have fsynced restored. Do not retry or
            # guess a terminal outcome from missing transport evidence.
            raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_NATIVE_OUTCOME_UNCERTAIN") from None
        if (reply.returncode != 0 or type(reply.stdout) is not bytes or
                len(reply.stdout) > 4096 or reply.stdout.count(b"\n") != 1 or
                not reply.stdout.endswith(b"\n")):
            if first_save:
                _relay_first_recovery_trace(reply.stderr)
            raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_NATIVE_RECEIPT_REQUIRED")
        receipt = json.loads(reply.stdout)
        phase = "restored"
        if ((recover_save and receipt == {"result": "original-managed-config-committed", "id": detail["id"]}) or
                (first_save and receipt == {"result": "original-first-config-committed", "id": detail["id"]})):
            phase = "committed"
        else:
            restored = "original-managed-config-restored" if recover_save else "original-bound-cold-restored"
            if (receipt != {"result": restored, "id": detail["id"]} or
                    record["phase"] in ("config-saved", "epoch-finalizing")):
                raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_NATIVE_RECEIPT_REQUIRED")
        result = store.read()
        expected = {**record, "phase": phase}
        expected.pop("managed", None)
        if managed_learning and phase == "committed":
            if "restore" in record["managed"]:
                raise QuiescentPreimageRefused("BOUND_MANAGED_RECOVERY_ROLLBACK_STARTED")
            expected["managed_learning_terminal"] = record["managed"]
        if phase == "restored":
            from shared_apply_operation import _first_inert_pending_failure_scope
            if _first_inert_pending_failure_scope(record):
                expected.pop("failure", None)
        if result != expected:
            raise QuiescentPreimageRefused("BOUND_COLD_RESTORE_READBACK_REQUIRED")
        return result

    if first_learning or managed_learning:
        # A managed CAS retains the old physical generation. Borrow that
        # generation's original P2a, never the new logical Config owner's.
        source = record["previous"] if managed_learning else detail
        if managed_learning:
            from neutral_root_stage import verify_original_operation_pins
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        work, candidate, sources = _learning_release_sources(WORK / source["id"] / "release")
        if work != WORK / source["id"] or candidate != source["candidate"]:
            raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_SOURCE_CHANGED")
        generation, names = _qualified_learning_sources(sources, PRODUCER_ROOT)
        if managed_learning and generation != source["id"]:
            raise QuiescentPreimageRefused("BOUND_MANAGED_RECOVERY_SOURCE_CHANGED")
        queue, receipts = _original_epoch_queue(names)
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise QuiescentPreimageRefused("FIRST_LEARNING_SAVED_QUEUE_CHANGED")
        with queue.exclusive(existing_only=True):
            if managed_learning:
                verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
            return invoke(queue.locked_fd)
    retired = record.get("previous_manifest", {}).get("schema") == 2
    if "previous" not in record:
        _safe_empty_directory(PRODUCER_ROOT, 0)
        return invoke()
    if _present(PRODUCER_ROOT):
        info = PRODUCER_ROOT.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022):
            raise QuiescentPreimageRefused("BOUND_IDLE_PRODUCER_UNTRUSTED")
    if retired or (_present(PRODUCER_ROOT) and any(PRODUCER_ROOT.iterdir())):
        queue, receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise QuiescentPreimageRefused("BOUND_COLD_RETIRED_SCOPE_REQUIRED")
        with queue.exclusive(existing_only=True):
            return invoke(queue.locked_fd)
    _safe_empty_directory(PRODUCER_ROOT, 0)
    return invoke()


def attest_quiescent_under_fd9(*, generation: str, native: NativeParity,
                              effective: EffectiveSnapshot, enabled: bool
                              ) -> QuiescentPreimage:
    """Only original root FD9, fixed installed paths; never a transition API."""
    try:
        require_lifecycle_lock()
    except (RuntimeError, OSError, ValueError):
        raise QuiescentPreimageRefused("QUIESCENT_ORIGINAL_FD9_REQUIRED") from None
    return _attest_quiescent(generation=generation, native=native,
        effective=effective, enabled=enabled, parent=WORK,
        journal_root=DEFAULT_ROOT, owner_uid=0, active=COMMON_ACTIVE,
        backups=COMMON_ACTIVE.with_name("runtime-v2-backups"),
        producer=PRODUCER_ROOT, epochs=EPOCH_ROOT,
        pidfiles=(CHILD_PID, MONITOR_PID, DAEMON_PID))
