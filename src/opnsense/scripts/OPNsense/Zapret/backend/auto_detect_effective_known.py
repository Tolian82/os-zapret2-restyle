#!/usr/bin/env python3
"""#1052 P3: compose effective known HOSTLISTs from manual and owned sources.

The real managed-target builder is the only product caller. A complete
sealed auto-owned snapshot is read under the existing destination flock.
Missing storage does not create any file or change the original manual build.
No native observer, writer, Config mutation, hot reload, or ACK is enabled.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys

from auto_detect_destination_commit import (
    DestinationRefused, SHARED_FOUND_NAMES, _qualified_shared_found_batch, _edit,
    _shared_found_assert_missing, _target, _replace,
    exclusive_destination_lock,
)
from auto_detect_gui_hostlist import AUTO_LOCK, AUTO_HOSTLIST
from auto_detect_owned_sources import (KNOWN_HOSTLISTS, OWNED_ROOT, read_owned,
                                       OwnedSourcesRefused)
from domain_policy import (normalize, _list_entries, _covers, DomainPolicyError,
                           AutoDomainPolicyError, MAX_INPUT_BYTES)


class EffectiveKnownRefused(RuntimeError):
    """Reject partial provenance or unsafe output rather than lose manual rows."""


class SavedStartPhysicalRestored(EffectiveKnownRefused):
    """An allowlisted actuator cause with independently restored prior state."""

    def __init__(self, stage: str, activation_exit_status: int, cause: str, *,
                 receipt: dict | None = None):
        super().__init__("S11_NATIVE_SAVED_START_PRISTINE_RESTORED")
        self.stage = stage
        self.activation_exit_status = activation_exit_status
        self.cause = cause
        self.receipt = receipt


def compose_known(manual: dict[str, str], owned: dict[str, str]) -> dict[str, str]:
    """Preserve manual modifiers and order; append only uncovered plain rows."""
    if (not isinstance(manual, dict) or not isinstance(owned, dict) or
            set(manual) != set(KNOWN_HOSTLISTS) or
            set(owned) != set(KNOWN_HOSTLISTS) or
            any(type(v) is not str for v in (*manual.values(), *owned.values()))):
        raise EffectiveKnownRefused('incomplete_known_hostlist_components')
    entries = {}
    negatives = []
    for name in KNOWN_HOSTLISTS:
        original = manual[name]
        normal = normalize(original, name)['normalized']
        canonical = normal + ('\n' if normal else '')
        if original != canonical:
            raise EffectiveKnownRefused('noncanonical_managed_hostlist')
        entries[name] = _list_entries(original, name)
        negatives.extend(row for row in entries[name] if row[1])
    result = {}
    for name in KNOWN_HOSTLISTS:
        manual_hosts = {row[0] for row in entries[name]}
        lines = manual[name].splitlines()
        for row in _list_entries(owned[name], name):
            host, excluded, exact = row
            if excluded or exact:
                raise EffectiveKnownRefused('noncanonical_automatic_hostlist')
            if host in manual_hosts or any(_covers(host, neg) for neg in negatives):
                continue
            if host not in lines:
                lines.append(host)
        effective = '\n'.join(lines) + ('\n' if lines else '')
        if len(effective.encode('utf-8')) > MAX_INPUT_BYTES:
            raise EffectiveKnownRefused('effective_hostlist_too_large')
        result[name] = effective
    return result



def inspect_live_known_readonly(
    manual: dict[str, str], *,
    active: Path = Path("/usr/local/etc/zapret2/runtime-v2"),
    owned_root: Path = OWNED_ROOT,
    owner_uid: int = 0,
    attest=None,
) -> dict:
    """TZ6V2-07: read-only, SAME-generation live known-file witness.

    The eventual minute caller MUST already hold original FD9 -> Config ->
    P2, and MUST obtain manual from that locked native Config Model. The
    default attester independently verifies owner, PID/birth, executable,
    full kernel argv, sealed generation, and original journal. This helper
    does not acquire authority, replace files, checkpoint or ACK pending.
    No read-side result may authorize a later write without rechecking its
    physical inode images inside the original destination transaction.
    """
    from auto_detect_owner import (
        GenerationProof, LearningGenerationProof, MAX_ARGS,
        attest_running_generation,
    )

    attest = attest_running_generation if attest is None else attest
    if not callable(attest):
        raise EffectiveKnownRefused("invalid_live_owner_attester")
    before_owner = attest()
    if not isinstance(before_owner, (GenerationProof, LearningGenerationProof)):
        raise EffectiveKnownRefused("live_owner_not_attested")

    active = Path(active)
    if not active.is_absolute() or not Path(owned_root).is_absolute():
        raise EffectiveKnownRefused("relative_live_known_root")
    args, _ = _target(active / "dvtws.args", owner_uid)
    if (len(args) > MAX_ARGS or
            hashlib.sha256(args).hexdigest() != before_owner.final_args_sha256):
        raise EffectiveKnownRefused("live_argv_not_original_generation")
    try:
        tokens = args.decode("utf-8").split()
    except UnicodeError as exc:
        raise EffectiveKnownRefused("invalid_live_argv_encoding") from exc
    selectors = [value[len("--hostlist="):] for value in tokens
                 if value.startswith("--hostlist=")]
    if len(selectors) > 256 or not all(selectors):
        raise EffectiveKnownRefused("invalid_live_hostlist_selectors")

    actual_paths = {
        name: active / "managed" / ("hostlist-" + name + ".txt")
        for name in KNOWN_HOSTLISTS
    }
    used = set(selectors)
    # Shared auto lives at its independent direct runtime path, and is
    # intentionally not a known managed source.
    allowed = {str(path) for path in actual_paths.values()} | {
        str(AUTO_HOSTLIST)
    }
    if used - allowed:
        raise EffectiveKnownRefused("foreign_live_hostlist_selector")
    if isinstance(before_owner, LearningGenerationProof):
        # The original exact kernel-argv owner attests the generator's
        # complete schema3 source/native map first. Only hostlists
        # authorized by that map may claim a corresponding working file.
        mapped = {name for _number, name, _path in before_owner.learning}
    else:
        mapped = {name for _number, status, name in before_owner.profiles
                  if status == "known-hostlist"}
    if (not mapped.issubset(set(KNOWN_HOSTLISTS)) or
            {name for name, path in actual_paths.items()
             if str(path) in used} != mapped):
        raise EffectiveKnownRefused("native_profile_managed_selector_mismatch")

    owned = read_owned(Path(owned_root), owner_uid=owner_uid)
    if owned is None:
        raise EffectiveKnownRefused("unqualified_live_known_owned_snapshot")
    expected = compose_known(manual, owned)
    files = {}
    for name in KNOWN_HOSTLISTS:
        path = actual_paths[name]
        actual, st = _target(path, owner_uid)
        files[name] = {
            "path": str(path),
            "source_sha256": hashlib.sha256(owned[name].encode("utf-8")).hexdigest(),
            "expected_sha256": hashlib.sha256(expected[name].encode("utf-8")).hexdigest(),
            "actual_sha256": hashlib.sha256(actual).hexdigest(),
            "physical": [st.st_dev, st.st_ino, st.st_ctime_ns,
                         st.st_mtime_ns, st.st_size],
            "aligned": actual == expected[name].encode("utf-8"),
        }

    # A drifted process or replaced file between snapshot and result is NOT
    # a stable before-image for any future write. No signals or services.
    for name in KNOWN_HOSTLISTS:
        actual, st = _target(actual_paths[name], owner_uid)
        pin = files[name]
        if (hashlib.sha256(actual).hexdigest() != pin["actual_sha256"] or
                [st.st_dev, st.st_ino, st.st_ctime_ns,
                 st.st_mtime_ns, st.st_size] != pin["physical"]):
            raise EffectiveKnownRefused("live_known_changed_during_inspection")
    if attest() != before_owner:
        raise EffectiveKnownRefused("live_owner_changed_during_inspection")
    return {
        "status": "read-only-active-known-witness",
        "owner_schema": 3 if isinstance(before_owner, LearningGenerationProof) else 2,
        "generation": before_owner.generation,
        "operation": before_owner.operation_id,
        "pid": before_owner.owner.pid,
        "started": before_owner.owner.started,
        "referenced_known": sorted(mapped),
        "files": files,
        "aligned": all(files[name]["aligned"] for name in KNOWN_HOSTLISTS),
        "commit_authorized": False,
        "ack_authorized": False,
    }


def preview_live_known_after_readonly(
    manual: dict[str, str], effects: dict, *,
    active: Path = Path("/usr/local/etc/zapret2/runtime-v2"),
    owned_root: Path = OWNED_ROOT,
    owner_uid: int = 0,
    attest=None,
) -> dict:
    """TZ6V2-07 P2: calculate exact future active managed-file images.

    Call ONLY inside the original FD9 -> native Config -> P2 critical
    section, from the original Model's locked manual snapshot. Do not use
    this returned preview as authorization to write: the original minute
    destination WAL must still seal the BEFORE physical inodes, AFTER
    hashes, owner epoch, per-file CAS/recovery and the final checkpoint.
    """
    if (not isinstance(effects, dict) or
            set(effects) - {"auto", *KNOWN_HOSTLISTS} or
            any(not isinstance(change, dict) or
                set(change) != {"add", "remove"} or
                not isinstance(change["add"], list) or
                not isinstance(change["remove"], list) or
                (name == "auto" and change["remove"])
                for name, change in effects.items())):
        raise EffectiveKnownRefused("unqualified_live_known_effects")

    witness = inspect_live_known_readonly(
        manual, active=active, owned_root=owned_root,
        owner_uid=owner_uid, attest=attest)
    # Schema2 observer can only relocate existing known-owned rows.
    # Schema3's FULL original generator + FD9 + same-PID owner is the only
    # mode allowed to propose NEW known Found additions in this preview.
    # The eventual writer must still CAS the existing original WAL slot.
    if (witness["owner_schema"] != 3 and
            any(name in KNOWN_HOSTLISTS and change["add"]
                for name, change in effects.items())):
        raise EffectiveKnownRefused("unqualified_live_known_effects")
    if not witness["aligned"]:
        raise EffectiveKnownRefused("live_known_preimage_not_aligned")

    owned = read_owned(Path(owned_root), owner_uid=owner_uid)
    if owned is None:
        raise EffectiveKnownRefused("missing_live_owned_source")
    prospective = {}
    for name in KNOWN_HOSTLISTS:
        original = owned[name].encode("utf-8")
        if hashlib.sha256(original).hexdigest() != witness["files"][name]["source_sha256"]:
            raise EffectiveKnownRefused("live_owned_source_changed_during_preview")
        edits = effects.get(name, {"add": [], "remove": []})
        modified = _edit(original, edits["add"], edits["remove"])
        prospective[name] = modified.decode("utf-8")
    after = compose_known(manual, prospective)

    records = {}
    changed = []
    for name in KNOWN_HOSTLISTS:
        previous = witness["files"][name]
        digest = hashlib.sha256(after[name].encode("utf-8")).hexdigest()
        records[name] = {
            "path": previous["path"],
            "before_sha256": previous["actual_sha256"],
            "after_sha256": digest,
            "source_before_sha256": previous["source_sha256"],
            "source_after_sha256": hashlib.sha256(
                prospective[name].encode("utf-8")).hexdigest(),
            "before_physical": previous["physical"],
            "changed": digest != previous["actual_sha256"],
        }
        if records[name]["changed"]:
            changed.append(name)
    # Between two P2-locked observations an external non-cooperating writer
    # may have changed a file. The preview must not imply a stable image.
    for name in KNOWN_HOSTLISTS:
        value, st = _target(Path(records[name]["path"]), owner_uid)
        pin = records[name]
        if (hashlib.sha256(value).hexdigest() != pin["before_sha256"] or
                [st.st_dev, st.st_ino, st.st_ctime_ns,
                 st.st_mtime_ns, st.st_size] != pin["before_physical"]):
            raise EffectiveKnownRefused("live_known_physical_preview_drift")
    if attest is None:
        from auto_detect_owner import attest_running_generation
        attest = attest_running_generation
    from auto_detect_owner import GenerationProof, LearningGenerationProof
    final_owner = attest()
    if (not isinstance(final_owner, (GenerationProof, LearningGenerationProof)) or
            (3 if isinstance(final_owner, LearningGenerationProof) else 2)
            != witness["owner_schema"] or
            final_owner.owner.pid != witness["pid"] or
            final_owner.owner.started != witness["started"] or
            final_owner.operation_id != witness["operation"] or
            final_owner.generation != witness["generation"]):
        raise EffectiveKnownRefused("live_known_preview_owner_drift")
    return {
        "status": "read-only-live-after-images",
        "owner_schema": witness["owner_schema"],
        "generation": witness["generation"],
        "operation": witness["operation"],
        "pid": witness["pid"],
        "started": witness["started"],
        "changed": changed,
        "files": records,
        "commit_authorized": False,
        "ack_authorized": False,
    }


def compose_stage(youtube: Path, user: Path, *,
                  root: Path = OWNED_ROOT, lock: Path = AUTO_LOCK,
                  owner_uid: int = 0) -> dict:
    """Edit only detached staging outputs, never Config or private sources.

    A failed second replace rejects the entire detached release; it is not
    published by the original builder on any nonzero result.
    """
    paths = {'youtube': Path(youtube), 'user': Path(user)}
    if any(not path.is_absolute() for path in paths.values()) or len(set(paths.values())) != 2:
        raise EffectiveKnownRefused('unsafe_staging_paths')
    root = Path(root)
    if not root.exists() and not root.is_symlink():
        if read_owned(root, owner_uid=owner_uid) is not None:
            raise EffectiveKnownRefused('unqualified_source_absence')
        return {'status': 'uninitialized', 'changed': []}
    with exclusive_destination_lock(Path(lock), owner_uid):
        owned = read_owned(root, owner_uid=owner_uid)
        if owned is None:
            raise EffectiveKnownRefused('source_disappeared_under_lock')
        before = {name: _target(path, owner_uid)[0] for name, path in paths.items()}
        try:
            manual = {name: before[name].decode('utf-8') for name in paths}
        except UnicodeError as exc:
            raise EffectiveKnownRefused('invalid_managed_hostlist_encoding') from exc
        merged = compose_known(manual, owned)
        changed = []
        for name in KNOWN_HOSTLISTS:
            content = merged[name].encode('utf-8')
            if before[name] != content:
                _replace(paths[name], before[name], content, owner_uid)
                changed.append(name)
        return {'status': 'composed', 'changed': changed}



def _verify_planned_preimages_locked(verified: dict, targets: dict, *,
                                      owned_root: Path, owner_uid: int) -> None:
    """One P2-locked physical witness shared by detached build and Apply gate."""
    current = read_owned(Path(owned_root), owner_uid=owner_uid)
    if current is None:
        raise EffectiveKnownRefused("planned_known_owner_uninitialized")
    for name in SHARED_FOUND_NAMES:
        before, _after, identity, status = verified[name]
        path = targets[name]
        if status == "missing":
            if name != "auto":
                raise EffectiveKnownRefused("planned_known_missing")
            _shared_found_assert_missing(path, owner_uid)
        else:
            content, st = _target(path, owner_uid)
            observed = (st.st_dev, st.st_ino, st.st_ctime_ns,
                        st.st_mtime_ns, st.st_size)
            if content != before or observed != identity:
                raise EffectiveKnownRefused("planned_preimage_drift")
        if name in KNOWN_HOSTLISTS and current[name].encode() != before:
            raise EffectiveKnownRefused("planned_known_owner_drift")


def verify_planned_preimages(rows: dict, *, targets: dict,
                             owned_root: Path = OWNED_ROOT,
                             lock: Path = AUTO_LOCK, owner_uid: int = 0) -> dict:
    """Read-only post-seal check; not a lock held through later activation.

    A minute write between detached build and FD9 executor must be detected.
    This DOES NOT authorize commit or solve the Config+three-file crash window.
    """
    if (not isinstance(targets, dict) or
            list(targets) != list(SHARED_FOUND_NAMES) or
            any(not isinstance(targets[name], Path) or
                    not targets[name].is_absolute() for name in SHARED_FOUND_NAMES) or
            targets["youtube"] != Path(owned_root) / "youtube.txt" or
            targets["user"] != Path(owned_root) / "user.txt"):
        raise EffectiveKnownRefused("unsafe_planned_known_root")
    verified = _qualified_shared_found_batch(rows)
    with exclusive_destination_lock(Path(lock), owner_uid):
        _verify_planned_preimages_locked(
            verified, targets, owned_root=Path(owned_root), owner_uid=owner_uid)
    return {"status": "planned-preimages-current", "commit_authorized": False}


def compose_stage_planned(
    youtube: Path, user: Path, rows: dict, *, targets: dict,
    owned_root: Path = OWNED_ROOT, lock: Path = AUTO_LOCK,
    owner_uid: int = 0,
) -> dict:
    """Bind one original FD9 P1 after-image to the DETACHED runtime only.

    The minute writer and this operation share the existing P2 destination
    lock. A change after the earlier Config/P1 stage means REFUSE and rebuild
    a fresh request, never use old positives or overwrite a new discovery.
    Nothing in the live owner, native Config, IPFW or original journal moves.
    This is not the later all-resource commit or a successful Apply.
    """
    paths = {"youtube": Path(youtube), "user": Path(user)}
    if (list(targets) != list(SHARED_FOUND_NAMES) or
            any(not isinstance(targets[name], Path) or
                not targets[name].is_absolute() for name in SHARED_FOUND_NAMES) or
            any(not p.is_absolute() for p in paths.values()) or
            len(set(paths.values())) != 2 or
            targets["youtube"] != Path(owned_root) / "youtube.txt" or
            targets["user"] != Path(owned_root) / "user.txt"):
        raise EffectiveKnownRefused("unsafe_planned_known_root")
    verified = _qualified_shared_found_batch(rows)
    with exclusive_destination_lock(Path(lock), owner_uid):
        _verify_planned_preimages_locked(
            verified, targets, owned_root=Path(owned_root), owner_uid=owner_uid)
        staged = {name: _target(path, owner_uid)[0] for name, path in paths.items()}
        try:
            manual = {name: staged[name].decode("utf-8") for name in paths}
        except UnicodeError as exc:
            raise EffectiveKnownRefused("invalid_planned_managed_encoding") from exc
        prospective = {
            name: verified[name][1].decode("utf-8")
            for name in KNOWN_HOSTLISTS
        }
        merged = compose_known(manual, prospective)
        changed = []
        for name in KNOWN_HOSTLISTS:
            data = merged[name].encode("utf-8")
            if staged[name] != data:
                _replace(paths[name], staged[name], data, owner_uid)
                changed.append(name)
        # "auto" after is authenticated in rows but cannot become the live
        # shared destination until the ORIGINAL joint Config/file transaction.
        return {"status": "planned-detached", "changed": changed,
                "auto_live_committed": False, "config_committed": False}


def compose_native_planned(youtube: Path, user: Path, operation: str) -> dict:
    """Only the original FD9 native shared candidate may request this mode."""
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not isinstance(operation, str) or
            not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise EffectiveKnownRefused("native_original_fd9_required")
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_seal import WORK, _stat

    require_lifecycle_lock()
    work = WORK / operation
    _stat(WORK, 0, directory=True)
    _stat(work, 0, directory=True)
    expected = work / "release" / "managed" / ".input"
    if (Path(youtube) != expected / "hostlist-youtube.out" or
            Path(user) != expected / "hostlist-user.out"):
        raise EffectiveKnownRefused("foreign_detached_stage")
    raw, _ = _target(work / "plan.json", 0)
    if len(raw) > 4 * 1024 * 1024:
        raise EffectiveKnownRefused("oversized_planned_bundle")
    try:
        plan = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise EffectiveKnownRefused("invalid_planned_bundle") from exc
    if (not isinstance(plan, dict) or plan.get("page") != "strategies" or
            plan.get("result") != "prepared" or
            not isinstance(plan.get("found_intent"), dict) or
            plan["found_intent"].get("commit_authorized") is not False or
            not isinstance(plan.get("found_batch"), dict)):
        raise EffectiveKnownRefused("unqualified_planned_bundle")
    return compose_stage_planned(
        Path(youtube), Path(user), plan["found_batch"],
        targets={"youtube": OWNED_ROOT / "youtube.txt",
                 "user": OWNED_ROOT / "user.txt",
                 "auto": AUTO_HOSTLIST},
    )


def verify_native_planned(operation: str) -> dict:
    """Post-seal native FD9 gate, before ANY original lifecycle mutation."""
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not isinstance(operation, str) or
            not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise EffectiveKnownRefused("native_original_fd9_required")
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_seal import WORK, _stat, verify_seal

    require_lifecycle_lock()
    work = WORK / operation
    _stat(WORK, 0, directory=True)
    _stat(work, 0, directory=True)
    # All bytes of the original private plan AND detached release must still
    # match the original shared Apply seal before comparing live sources.
    verify_seal(work, owner=0)
    raw, _ = _target(work / "plan.json", 0)
    if len(raw) > 4 * 1024 * 1024:
        raise EffectiveKnownRefused("oversized_planned_bundle")
    try:
        plan = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise EffectiveKnownRefused("invalid_planned_bundle") from exc
    if (not isinstance(plan, dict) or plan.get("page") != "strategies" or
            plan.get("result") != "prepared" or
            not isinstance(plan.get("found_intent"), dict) or
            plan["found_intent"].get("commit_authorized") is not False or
            not isinstance(plan.get("found_batch"), dict)):
        raise EffectiveKnownRefused("unqualified_planned_bundle")
    return verify_planned_preimages(
        plan["found_batch"],
        targets={"youtube": OWNED_ROOT / "youtube.txt",
                 "user": OWNED_ROOT / "user.txt",
                 "auto": AUTO_HOSTLIST},
    )




def prepare_native_found_intent(
        operation: str, config_fd: int, candidate_digest: str, *,
        runtime_mode: str | None = None, base_digest: str | None = None,
        stopped_only: bool = False, running_only: bool = False) -> dict:
    """Original Config -> P2 -> existing journal, before any file mutation.

    Production PHP passes the freshly locked base digest, not a copied
    plan dependency. The existing native PREPARED-only fixture may omit it.
    The private bound writer requires the fresh digest and a stopped owner.
    No runtime or Config save is authorized by PREPARED.
    """
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not isinstance(operation, str) or
            not re.fullmatch(r"[a-f0-9]{32}", operation) or
            type(config_fd) is not int or config_fd < 3 or
            not isinstance(candidate_digest, str) or
            not re.fullmatch(r"[a-f0-9]{64}", candidate_digest) or
            (base_digest is not None and
             (type(base_digest) is not str or
              not re.fullmatch(r"[a-f0-9]{64}", base_digest))) or
            type(stopped_only) is not bool or type(running_only) is not bool or
            (stopped_only and running_only) or
            (running_only and (config_fd != 4 or base_digest is None or runtime_mode != "1")) or
            (stopped_only and (base_digest is None or runtime_mode not in ("0", "1")))):
        raise EffectiveKnownRefused("native_original_config_fd9_required")
    import hashlib
    from auto_detect_original_lock_handoff import (
        CONFIG_PATH, assert_inherited_config_fd)
    from shared_apply_seal import WORK, _stat, verify_seal
    from shared_apply_operation import SharedApplyOperation, committed_owner, committed_manifest
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    _stat(WORK, 0, directory=True)
    work = WORK / operation
    _stat(work, 0, directory=True)
    signed = verify_seal(work, owner=0)
    raw, _ = _target(work / "plan.json", 0)
    if (len(raw) > 4 * 1024 * 1024 or
            hashlib.sha256(raw).hexdigest() !=
            signed.get("sha256", {}).get("plan.json")):
        raise EffectiveKnownRefused("native_found_sealed_plan_changed")
    try:
        plan = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise EffectiveKnownRefused("native_found_plan_invalid") from exc
    if (not isinstance(plan, dict) or plan.get("page") != "strategies" or
            plan.get("result") != "prepared" or
            not isinstance(plan.get("dependencies"), str) or
            not re.fullmatch(r"[a-f0-9]{64}", plan["dependencies"]) or
            not isinstance(plan.get("found_intent"), dict) or
            plan["found_intent"].get("config_revision") != plan["dependencies"] or
            plan["found_intent"].get("commit_authorized") is not False or
            not isinstance(plan.get("found_batch"), dict) or
            not isinstance(plan.get("changed_fields"), list)):
        raise EffectiveKnownRefused("native_found_plan_not_qualified")
    if base_digest is not None and base_digest != plan["dependencies"]:
        raise EffectiveKnownRefused("native_found_base_config_changed")
    detail = {"id": operation, "page": "strategies",
              "base": plan["dependencies"], "candidate": candidate_digest,
              "changed_fields": plan["changed_fields"]}
    verified = _qualified_shared_found_batch(plan["found_batch"])
    targets = {"youtube": OWNED_ROOT / "youtube.txt",
               "user": OWNED_ROOT / "user.txt",
               "auto": AUTO_HOSTLIST}
    # The invoking PHP owner holds the original Config lock for the WHOLE
    # call. P2 is acquired AFTER Config, then held THROUGH original journal
    # fsync, preventing minute writers from changing physical preimages.
    store = SharedApplyOperation(owner=0)
    with exclusive_destination_lock(AUTO_LOCK, 0):
        _verify_planned_preimages_locked(
            verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
        if runtime_mode is not None:
            from voice_live_inspect import examine_shared
            current = store.read()
            previous = committed_owner(current)
            if previous is None or previous["candidate"] != detail["base"]:
                raise EffectiveKnownRefused("native_found_predecessor_unverified")
            prior = examine_shared(current)
            if running_only and (previous.get("page") != "strategies" or
                    (committed_manifest(current) or {}).get("schema") != 1 or
                    not any(row[0] != row[1] for row in verified.values())):
                raise EffectiveKnownRefused("native_running_found_predecessor_unverified")
            states = (("ready",) if running_only else
                      ("stopped",) if stopped_only else ("ready", "stopped"))
            if prior is None or prior.get("state") not in states:
                raise EffectiveKnownRefused("native_found_predecessor_unverified")

        def original_witness(attested: bytes) -> bool:
            if attested != raw:
                return False
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            verify_seal(work, owner=0)
            _verify_planned_preimages_locked(
                verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            return True

        record = store.prepare_found(
            detail, raw, original_witness, runtime_mode=runtime_mode)
        _verify_planned_preimages_locked(
            verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    return {"result": "original-found-intent-durable",
            "phase": record["phase"],
            "commit_authorized": False,
            "restore_authorized": False}


def begin_native_bound_found_save_locked(
        operation: str, config_fd: int, candidate_digest: str, *,
        base_digest: str, runtime_mode: str, source_fd: int,
        before_save, queue_fd: int | None = None, running: bool = False,
        stopped: bool = False) -> dict:
    """Private original PHP begin boundary, not a CLI or activation permit.

    The original Config owner must still hold FD4 and supply the fresh
    pre-serialization Model digest. P2a, if required, is owned by its
    parent BEFORE Config and remains held across save and readback.
    Read the retained original generator frame on a separate pipe, not
    the before-save handshake stdin. Only the existing original WAL/CAS
    writes below. RUNNING uses the same original private Config handshake;
    the public recovery and Apply selectors are still separate admission gates.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_destination_commit import (
        _bound_found_queue_scope, shared_apply_bound_found_files_original_fd9)
    from neutral_shared_apply_source_gate import read_inherited_original_source, decode_pipe
    from shared_apply_operation import SharedApplyOperation, committed_owner, committed_manifest
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation) or
            any(type(value) is not str or not re.fullmatch(r"[a-f0-9]{64}", value)
                for value in (base_digest, candidate_digest)) or
            runtime_mode not in ("0", "1") or not callable(before_save) or
            type(running) is not bool or type(stopped) is not bool or (running and stopped) or
            ((running or stopped) and (runtime_mode != "1" or config_fd != 4 or queue_fd is not None)) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            type(source_fd) is not int or source_fd < 3 or source_fd in (config_fd, 9) or
            (queue_fd is not None and
             (type(queue_fd) is not int or queue_fd < 3 or
              queue_fd in (config_fd, source_fd, 9)))):
        raise EffectiveKnownRefused("bound_found_original_save_transport_refused")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    current = store.read()
    previous = committed_owner(current)
    pin = committed_manifest(current)
    if (previous is None or previous["candidate"] != base_digest or
            previous["id"] == operation or
            ((running or stopped) and ((pin or {}).get("schema") != 1 or previous.get("page") != "strategies")) or
            ((pin is not None and pin["schema"] == 2) != (queue_fd is not None))):
        raise EffectiveKnownRefused("bound_found_original_save_predecessor_refused")
    # Authenticate the inherited open description BEFORE any PREPARED
    # mutation. Exiting this scope never unlocks the parent's P2a.
    with _bound_found_queue_scope(queue_fd):
        raw = read_inherited_original_source(source_fd)
        if store.read() != current:
            raise EffectiveKnownRefused("bound_found_original_save_owner_changed")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if running or stopped:
            # The joined active candidate scope supports the inert empty
            # producer only; never obtain P2a under the Config lock.
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _safe_empty_directory
            if decode_pipe(raw)["mode"] not in (b"all", b"list"):
                raise EffectiveKnownRefused("running_found_original_mode_refused")
            _safe_empty_directory(PRODUCER_ROOT, 0)
        prepare_native_found_intent(
            operation, config_fd, candidate_digest, runtime_mode=runtime_mode,
            base_digest=base_digest, **({"running_only": True} if running else {"stopped_only": True}))
    if stopped:
        from neutral_shared_apply_source_gate import (
            native_bind_found_prepared_fd9, _begin_native_stopped_found_prepared_fd9)
        witness, _ = native_bind_found_prepared_fd9(
            operation, raw, config_fd, config_digest=base_digest)
        saving, _ = _begin_native_stopped_found_prepared_fd9(witness, config_fd,
            config_digest=base_digest, before_save=before_save)
        return saving
    if running:
        from neutral_shared_apply_source_gate import (
            native_bind_found_prepared_fd9, _begin_native_running_found_prepared_fd9)
        from auto_detect_destination_commit import _run_running_found_activation_locked
        from shared_apply_operation import _config_observation_witness
        witness, _ = native_bind_found_prepared_fd9(
            operation, raw, config_fd, config_digest=base_digest)
        record, _ = _begin_native_running_found_prepared_fd9(
            witness, config_fd, config_digest=base_digest)
        if store.read() != record:
            raise EffectiveKnownRefused("running_found_original_owner_changed")
        proof = _config_observation_witness(record["detail"], record["found"]["plan_sha256"], base_digest)
        saving, _ = _run_running_found_activation_locked(operation, proof,
            config_fd=config_fd, before_save=before_save)
        return saving
    # The existing writer re-adopts (does not reacquire) that SAME P2a,
    # binds the exact raw source to PREPARED, and holds P2 through ready.
    return shared_apply_bound_found_files_original_fd9(
        operation, config_fd, raw_pipe=raw, config_digest=base_digest,
        before_save=before_save, queue_fd=queue_fd)


def classify_planned_file_images(
    rows: dict, *, targets: dict, owned_root: Path = OWNED_ROOT,
    lock: Path = AUTO_LOCK, owner_uid: int = 0,
    journal_phase: str | None = None,
    post_images: dict | None = None,
    staged_images: dict | None = None,
) -> dict:
    """READ ONLY image evidence from the original sealed three-source plan.

    The optional original FD9 ready/installed staged inode witnesses can
    attribute a physical after-image, not authorize rollback/replay.
    Merely identical bytes never prove writer ownership; Config, runtime,
    lifecycle and journal remain untouched.
    """
    if (not isinstance(targets, dict) or
            list(targets) != list(SHARED_FOUND_NAMES) or
            any(not isinstance(targets[name], Path) or
                    not targets[name].is_absolute() for name in SHARED_FOUND_NAMES) or
            len(set(targets.values())) != len(SHARED_FOUND_NAMES) or
            targets["youtube"] != Path(owned_root) / "youtube.txt" or
            targets["user"] != Path(owned_root) / "user.txt"):
        raise EffectiveKnownRefused("unsafe_cold_found_targets")
    verified = _qualified_shared_found_batch(rows)
    with exclusive_destination_lock(Path(lock), owner_uid):
        current = read_owned(Path(owned_root), owner_uid=owner_uid)
        if current is None:
            raise EffectiveKnownRefused("cold_found_owner_uninitialized")
        states = {}
        for name in SHARED_FOUND_NAMES:
            before, after, identity, initial_status = verified[name]
            path = targets[name]
            try:
                observed, st = _target(path, owner_uid)
            except DestinationRefused as exc:
                if (name == "auto" and initial_status == "missing" and
                        isinstance(exc.__cause__, FileNotFoundError)):
                    _shared_found_assert_missing(path, owner_uid)
                    states[name] = "before"
                    continue
                raise
            if name in KNOWN_HOSTLISTS and current[name].encode("utf-8") != observed:
                raise EffectiveKnownRefused("cold_found_owner_mismatch")
            physical = (st.st_dev, st.st_ino, st.st_ctime_ns,
                        st.st_mtime_ns, st.st_size)
            if initial_status == "present" and observed == before and physical == identity:
                states[name] = "before"
            elif observed == after and after != before:
                states[name] = "after-image"
            else:
                # Same-byte inode replacements and foreign content are NOT
                # evidence of the original writer or a valid rollback.
                raise EffectiveKnownRefused("cold_found_unknown_image")
        # Source-only cold proof of the SAME original per-file FD9 ready /
        # installed WAL. Validate actual file inode + mtime + SHA while the
        # original P2 lock remains held. A ready temp may have disappeared
        # after a crash; absence is NOT permission to re-create/rollback it.
        stage_evidence = None
        if staged_images is not None:
            from shared_apply_operation import (
                _validate_found_stages, SharedOperationError)
            try:
                _validate_found_stages(staged_images)
            except SharedOperationError as exc:
                raise EffectiveKnownRefused("cold_found_invalid_staged_wal") from exc
            if journal_phase not in (
                    "found-files-writing", "found-files-written",
                    "found-config-saving", "found-config-saved"):
                raise EffectiveKnownRefused("cold_found_stage_outside_writing")
            changed = [
                name for name in SHARED_FOUND_NAMES
                if verified[name][0] != verified[name][1]]
            if any(name not in changed for name in staged_images):
                raise EffectiveKnownRefused("cold_found_stage_unchanged_source")
            stage_evidence = {}
            # The original writer changes sources in fixed canonical order.
            # No later stage can exist without all earlier ones installed.
            for index, name in enumerate(changed):
                stage = staged_images.get(name)
                if stage is None:
                    if name in staged_images:
                        raise EffectiveKnownRefused("cold_found_staged_null")
                    if journal_phase != "found-files-writing":
                        raise EffectiveKnownRefused("cold_found_incomplete_staged_wal")
                    if states[name] != "before":
                        raise EffectiveKnownRefused("cold_found_unstaged_after_image")
                    stage_evidence[name] = "not-started"
                    continue
                if any(staged_images.get(previous, {}).get("state") != "installed"
                       for previous in changed[:index]):
                    raise EffectiveKnownRefused("cold_found_staged_out_of_order")
                pin = stage["pin"]
                expected_bytes = verified[name][1]
                if (pin["size"] != len(expected_bytes) or
                        pin["sha256"] != hashlib.sha256(expected_bytes).hexdigest()):
                    raise EffectiveKnownRefused("cold_found_staged_plan_mismatch")
                if stage["state"] == "installed" or states[name] == "after-image":
                    if states[name] != "after-image":
                        raise EffectiveKnownRefused("cold_found_installed_not_present")
                    observed, st = _target(targets[name], owner_uid)
                    identity = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
                    pinned = tuple(pin[key] for key in
                                   ("device", "inode", "mtime_ns", "size"))
                    if identity != pinned or hashlib.sha256(observed).hexdigest() != pin["sha256"]:
                        raise EffectiveKnownRefused("cold_found_staged_inode_changed")
                    stage_evidence[name] = ("installed-after" if stage["state"] == "installed"
                                            else "ready-but-after")
                elif stage["state"] == "ready" and states[name] == "before":
                    stage_evidence[name] = "ready-but-before"
                else:
                    raise EffectiveKnownRefused("cold_found_unqualified_staged_state")
            for name in SHARED_FOUND_NAMES:
                if name not in changed:
                    stage_evidence[name] = "unchanged-before"
                    if states[name] != "before":
                        raise EffectiveKnownRefused("cold_found_untouched_source_drift")
            if journal_phase in (
                    "found-files-written", "found-config-saving", "found-config-saved"):
                if (set(staged_images) != set(changed) or
                        any(stage["state"] != "installed"
                            for stage in staged_images.values()) or
                        post_images is None):
                    raise EffectiveKnownRefused("cold_found_complete_staged_proof_required")
        # The physical inode/time attestation is distinct from a byte match.
        # A cold foreign writer with identical content must be refused.
        if post_images is not None:
            from shared_apply_operation import _validate_found_post, SharedOperationError
            try:
                _validate_found_post(post_images)
            except SharedOperationError as exc:
                raise EffectiveKnownRefused("cold_found_untrusted_post_pins") from exc
            for name in SHARED_FOUND_NAMES:
                pin = post_images[name]
                if pin["status"] == "missing":
                    _shared_found_assert_missing(targets[name], owner_uid)
                    continue
                data, st = _target(targets[name], owner_uid)
                identity = (st.st_dev, st.st_ino, st.st_ctime_ns,
                            st.st_mtime_ns, st.st_size)
                expected = tuple(pin[key] for key in
                                 ("device", "inode", "ctime_ns", "mtime_ns", "size"))
                if (identity != expected or
                        hashlib.sha256(data).hexdigest() != pin["sha256"]):
                    raise EffectiveKnownRefused("cold_found_postimage_inode_changed")
        # Evaluate phase/physical consistency under this SAME destination
        # lock. No matching bytes alone prove which writer made them.
        if journal_phase is not None:
            if journal_phase not in (
                    "prepared", "found-files-writing", "found-files-written",
                    "found-config-saving", "found-config-saved"):
                raise EffectiveKnownRefused("cold_found_unknown_journal_phase")
            if journal_phase == "prepared" and any(
                    state != "before" for state in states.values()):
                raise EffectiveKnownRefused("cold_found_unexpected_prepared_image")
            if journal_phase in ("found-files-written", "found-config-saving",
                                 "found-config-saved"):
                for name in SHARED_FOUND_NAMES:
                    old, new, _, _ = verified[name]
                    if states[name] != ("after-image" if new != old else "before"):
                        raise EffectiveKnownRefused("cold_found_written_phase_diverged")
    receipt = {
        "result": "read-only-cold-image-classification",
        "image": ("all-before" if all(s == "before" for s in states.values())
                  else "contains-unattributed-after"),
        "states": states,
        "commit_authorized": False,
        "restore_authorized": False,
    }
    if stage_evidence is not None:
        receipt["stage_evidence"] = stage_evidence
    return receipt



def recover_native_found_prepared_pristine(
        operation: str, *, config_fd: int, config_digest: str,
        queue_fd: int | None = None) -> dict:
    """Original FD9/Config/P2 cold PREPARED closure for a proven predecessor.

    IMPORT ONLY: the future existing PHP Config::lock owner must supply the
    fresh WHOLE native Model digest while it holds the exact inherited fd4.
    This function is deliberately NOT a CLI, configd or GUI action. It
    performs one existing-journal fsync and NO Config/file/runtime/IPFW write.
    First-install without a physically proven previous owner stays pending.
    A later WAL phase is never recoverable via this pristine-only path.
    """
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not isinstance(operation, str) or
            not re.fullmatch(r"[a-f0-9]{32}", operation) or
            type(config_fd) is not int or config_fd < 3 or
            not isinstance(config_digest, str) or
            not re.fullmatch(r"[a-f0-9]{64}", config_digest)):
        raise EffectiveKnownRefused("native_found_pristine_original_owner_required")
    from auto_detect_original_lock_handoff import (
        CONFIG_PATH, assert_inherited_config_fd)
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_seal import WORK, _stat, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock
    from voice_live_inspect import examine_pending_found_previous

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    pending = store.read()
    if (pending is None or pending["phase"] != "prepared" or
            "found" not in pending or pending["detail"]["id"] != operation or
            pending["detail"]["page"] != "strategies" or
            pending["detail"]["base"] != config_digest):
        raise EffectiveKnownRefused("native_found_pristine_phase_or_config_drift")
    predecessor = pending.get("previous")
    if predecessor is None or predecessor["candidate"] != config_digest:
        # No predecessor is NOT proof that no foreign process/IPFW exists.
        raise EffectiveKnownRefused("native_found_pristine_predecessor_unproven")
    _stat(WORK, 0, directory=True)
    work = WORK / operation
    _stat(work, 0, directory=True)
    seal = verify_seal(work, owner=0)
    raw, plan_stat = _target(work / "plan.json", 0)
    # The seal authenticates bytes, not a pathname's inode. Pin the actual
    # original file identity as well as the immutable plan hash.
    plan_pin = (plan_stat.st_dev, plan_stat.st_ino, plan_stat.st_ctime_ns,
                plan_stat.st_mtime_ns, plan_stat.st_size)
    if (len(raw) > 4 * 1024 * 1024 or
            hashlib.sha256(raw).hexdigest() !=
            pending["found"]["plan_sha256"] or
            hashlib.sha256(raw).hexdigest() !=
            seal.get("sha256", {}).get("plan.json")):
        raise EffectiveKnownRefused("native_found_pristine_seal_changed")
    try:
        plan = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise EffectiveKnownRefused("native_found_pristine_plan_invalid") from exc
    if (not isinstance(plan, dict) or plan.get("page") != "strategies" or
            plan.get("result") != "prepared" or
            plan.get("dependencies") != config_digest or
            plan.get("changed_fields") != pending["detail"]["changed_fields"] or
            not isinstance(plan.get("found_intent"), dict) or
            plan["found_intent"].get("config_revision") != config_digest or
            plan["found_intent"].get("commit_authorized") is not False):
        raise EffectiveKnownRefused("native_found_pristine_plan_not_qualified")
    verified = _qualified_shared_found_batch(plan.get("found_batch"))
    targets = {"youtube": OWNED_ROOT / "youtube.txt",
               "user": OWNED_ROOT / "user.txt", "auto": AUTO_HOSTLIST}

    from auto_detect_destination_commit import (
        _bound_found_queue_scope, _attest_bound_found_predecessor)
    from auto_detect_epoch_receipts import EpochReceipts
    from neutral_schema3_quiescent_preimage import _verify_idle_producer
    retired = pending.get("previous_manifest", {}).get("schema") == 2
    if retired != (queue_fd is not None) or (retired and (
            pending["found"].get("runtime_mode") != "0" or
            ("manifest" in pending and pending["manifest"]["schema"] != 1))):
        raise EffectiveKnownRefused("native_found_pristine_queue_scope_refused")
    # An incomplete root staging operation is evidence, not authority.
    # Do not repair, remove or bind it during a pristine recovery.
    from neutral_root_stage import ROOT_NAME, PENDING_NAME
    def check_unbound():
        if retired and "manifest" not in pending:
            for name in (ROOT_NAME, PENDING_NAME):
                path = work / name
                if path.exists() or path.is_symlink():
                    raise EffectiveKnownRefused("native_found_pristine_unbound_root_requires_review")

    # FD9 -> inherited P2a (if learning) -> native Config -> P2.
    # Preserve the exact historical owner and idle producer throughout.
    with _bound_found_queue_scope(queue_fd) as queue, exclusive_destination_lock(AUTO_LOCK, 0):
        def observe_previous():
            check_unbound()
            result = examine_pending_found_previous(pending)
            if retired:
                physical = _attest_bound_found_predecessor(pending, config_fd, queue)
                idle = _verify_idle_producer(queue, EpochReceipts(
                    owner_uid=0, writer_gid=queue.writer_gid))
                if result["state"] != "stopped":
                    raise EffectiveKnownRefused("native_found_pristine_retired_not_stopped")
                return result, physical, idle
            return result, None, None
        def attest_original(unchanged_plan: bytes, old: dict | None) -> bool:
            if unchanged_plan != raw or old != predecessor:
                return False
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != pending:
                return False
            # Another self-consistent seal is NOT the original sealed
            # transaction: refuse before the journal becomes RESTORED.
            if verify_seal(work, owner=0) != seal:
                return False
            current_raw, current_stat = _target(work / "plan.json", 0)
            if (current_raw != raw or
                    (current_stat.st_dev, current_stat.st_ino,
                     current_stat.st_ctime_ns, current_stat.st_mtime_ns,
                     current_stat.st_size) != plan_pin):
                return False
            _verify_planned_preimages_locked(
                verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            prior_again = observe_previous()
            return (prior_again[0]["id"] == predecessor["id"] and
                    prior_again[0]["state"] in ("ready", "stopped") and
                    prior_again == observed)

        _verify_planned_preimages_locked(
            verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
        observed = observe_previous()
        if (observed[0]["id"] != predecessor["id"] or
                observed[0]["state"] not in ("ready", "stopped")):
            raise EffectiveKnownRefused("native_found_pristine_runtime_unproven")
        completed = store.finish_found_prepared_pristine(
            operation, raw, attest_original)
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    return {"result": "original-found-prepared-pristine-restored",
            "phase": completed["phase"],
            "previous_id": predecessor["id"], "runtime_state": observed[0]["state"],
            "config_saved": False, "files_written": False,
            "service_restarted": False}



def classify_native_planned(operation: str, *, config_fd: int | None = None) -> dict:
    """No new Config owner: original FD9, original journal and sealed plan."""
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not isinstance(operation, str) or
            not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise EffectiveKnownRefused("native_original_fd9_required")
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_seal import WORK, _stat, verify_seal
    from shared_apply_operation import (SharedApplyOperation, FOUND_FILE_PHASES,
                                        FOUND_CONFIG_PHASES)
    import hashlib

    require_lifecycle_lock()
    if config_fd is not None:
        from auto_detect_original_lock_handoff import (
            CONFIG_PATH, assert_inherited_config_fd)
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (record is None or record["phase"] not in (
            "prepared", *FOUND_FILE_PHASES, *FOUND_CONFIG_PHASES) or
            "found" not in record or
            record["detail"]["id"] != operation or
            record["detail"]["page"] != "strategies"):
        raise EffectiveKnownRefused("cold_found_not_original_pending_operation")
    work = WORK / operation
    _stat(WORK, 0, directory=True)
    _stat(work, 0, directory=True)
    verify_seal(work, owner=0)
    raw, _ = _target(work / "plan.json", 0)
    if (len(raw) > 4 * 1024 * 1024 or
            hashlib.sha256(raw).hexdigest() != record["found"]["plan_sha256"]):
        raise EffectiveKnownRefused("cold_found_original_plan_changed")
    try:
        plan = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise EffectiveKnownRefused("invalid_cold_found_plan") from exc
    if (not isinstance(plan, dict) or plan.get("page") != "strategies" or
            plan.get("result") != "prepared" or
            plan.get("dependencies") != record["detail"]["base"] or
            plan.get("changed_fields") != record["detail"]["changed_fields"] or
            not isinstance(plan.get("found_intent"), dict) or
            plan["found_intent"].get("config_revision") != record["detail"]["base"] or
            plan["found_intent"].get("commit_authorized") is not False or
            not isinstance(plan.get("found_batch"), dict)):
        raise EffectiveKnownRefused("unqualified_cold_found_plan")
    evidence = classify_planned_file_images(
        plan["found_batch"],
        targets={"youtube": OWNED_ROOT / "youtube.txt",
                 "user": OWNED_ROOT / "user.txt",
                 "auto": AUTO_HOSTLIST},
        journal_phase=record["phase"],
        post_images=record["found"].get("post"),
        staged_images=record["found"].get("stages"),
    )
    if config_fd is not None:
        # Still under the inherited original FD9 and Config lock, observe
        # only the already-sealed PREVIOUS common runtime and its exact IPFW.
        # A healthy old owner is information, NEVER an authorization.
        from voice_live_inspect import examine_pending_found_previous
        previous_runtime = examine_pending_found_previous(record)
        # The minute collector may have updated a source while we inspected
        # the old engine. Require exactly the same current P2 images again.
        # This is diagnostic; no one may later use its receipt to skip a
        # fresh lock-held preimage check before writing.
        again = classify_planned_file_images(
            plan["found_batch"],
            targets={"youtube": OWNED_ROOT / "youtube.txt",
                     "user": OWNED_ROOT / "user.txt",
                     "auto": AUTO_HOSTLIST},
            journal_phase=record["phase"],
            post_images=record["found"].get("post"),
            staged_images=record["found"].get("stages"))
        if again != evidence or store.read() != record:
            raise EffectiveKnownRefused("cold_found_changed_during_runtime_read")
        # Native Config remains pinned by original fd4 and original FD9.
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return {**evidence, "journal_phase": record["phase"],
                "previous_runtime": previous_runtime}
    return {**evidence, "journal_phase": record["phase"]}


def finish_native_bound_stopped_found_locked(operation: str, digest: str, *,
                                             config_fd: int,
                                             queue_fd: int | None = None) -> dict:
    """Original disabled two-bound Found promotion; no Config or engine writer.

    The original found-config-saved WAL is the durable promotion intent.
    Preserve all three P1 post-image pins until terminal readback. Unknown
    or interrupted partial trees stay nonterminal; never repair them here.
    """
    import subprocess
    from auto_detect_destination_commit import (
        _native_found_wal_context, _bound_found_native_witness,
        _attest_found_after_locked, _bound_found_queue_scope,
        _attest_bound_found_predecessor)
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_minute import inspect_inert_release
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_previous_physical import (
        FinalBoundRuntimeReceipt, attest_bound_candidate_final_under_fd9)
    from neutral_schema3_quiescent_preimage import (
        _cold_recovery_trees, _reject_cold_recovery_residue, _run_bound_restore_joined,
        _zero_processes, _safe_empty_directory, _empty_kernel,
        _verify_idle_producer, _verify_retired_history,
        CHILD_PID, MONITOR_PID, DAEMON_PID, PRODUCER_ROOT, COMMON_ACTIVE, SCRIPT)
    from shared_apply_seal import WORK, verify_seal, _stat
    from voice_ipfw_adapter import require_lifecycle_lock
    from auto_detect_epoch_receipts import EpochReceipts, _read
    from auto_detect_learning_retirement import RETIRE_DIR, READY

    store, record, raw, rows, targets, attest = _native_found_wal_context(
        operation, config_fd)
    detail = record["detail"]
    prior = record.get("previous")
    prior_schema = record.get("previous_manifest", {}).get("schema")
    retired = prior_schema == 2
    if (record["phase"] not in ("found-config-saving", "found-config-saved") or
            record.get("manifest", {}).get("schema") != 1 or
            prior_schema not in (1, 2) or
            (retired != (queue_fd is not None)) or
            type(prior) is not dict or prior["candidate"] != detail["base"] or
            digest != detail["candidate"] or
            record["found"].get("runtime_mode") != "0" or
            (record["phase"] == "found-config-saving" and
             detail["base"] == detail["candidate"])):
        raise EffectiveKnownRefused("bound_stopped_found_finish_scope_refused")
    active = COMMON_ACTIVE
    old_work, new_work = WORK / prior["id"], WORK / detail["id"]
    backup_root = active.with_name("runtime-v2-backups")
    backup = backup_root / (active.name + "-" + detail["id"])
    old_hash = verify_seal(old_work, owner=0)["sha256"]["release"]
    new_hash = verify_seal(new_work, owner=0)["sha256"]["release"]
    if old_hash == new_hash:
        raise EffectiveKnownRefused("bound_stopped_found_ambiguous_tree")
    pristine = (old_hash, None, None, None)
    staged = (old_hash, new_hash, None, None)
    parked = (None, new_hash, old_hash, None)
    backed_up = (None, new_hash, None, old_hash)
    installed = (new_hash, None, None, old_hash)
    interrupted = {staged: "staged", parked: "parked", backed_up: "backed-up"}
    # An original retired owner requires its P2a inherited BEFORE PHP
    # acquired native Config. No new queue lock under this Config/P2 scope.
    with _bound_found_queue_scope(queue_fd) as queue, exclusive_destination_lock(AUTO_LOCK, store.owner):
        witness = _bound_found_native_witness(store, record, attest)

        def retired_history(current):
            if not retired:
                return None
            if queue is None or not queue._held or current.get("previous") != prior:
                raise EffectiveKnownRefused("bound_stopped_found_original_retirement_required")
            receipts = EpochReceipts(owner_uid=0, writer_gid=queue.writer_gid)
            ready = (receipts._generation(prior["id"], create=False) /
                     RETIRE_DIR / READY)
            raw_ready = _read(ready, 0)
            ready_hash = hashlib.sha256(raw_ready).hexdigest()
            # Historical ACK/archive is independently checkable after the
            # old physical tree moves to park or backup; unlike live-owner
            # proof it does not assume old tree is still ACTIVE_DIR.
            _verify_retired_history(current, queue, receipts, ready_hash)
            idle = _verify_idle_producer(queue, receipts)
            if (_read(ready, 0) != raw_ready or
                    _verify_idle_producer(queue, receipts) != idle or
                    store.read() != current):
                raise EffectiveKnownRefused("bound_stopped_found_retirement_changed")
            return ready_hash, idle

        def pinned_after(current):
            return (witness is not None and witness(current) and
                    read_owned(OWNED_ROOT, owner_uid=store.owner) is not None and
                    _attest_found_after_locked(rows, targets, current, uid=store.owner))

        def observe(current):
            store._attest_bound_found_checkpoint(current, pinned_after)
            for key, d, work in (("previous_manifest", prior, old_work),
                                 ("manifest", detail, new_work)):
                root = json.loads(_verify_original_pinned_root(
                    detail=d, binding=current[key], parent=WORK, owner_uid=0))
                if key == "previous_manifest" and retired:
                    if (root["service"]["enabled"] is not True or
                            root["service"]["target_mode"] != "auto"):
                        raise EffectiveKnownRefused("bound_stopped_found_old_auto_root_required")
                elif (not (root["service"]["enabled"] is False or
                           (key == "previous_manifest" and prior_schema == 1 and
                            prior["page"] == detail["page"] == "strategies" and
                            detail["base"] != detail["candidate"] and
                            "general.enabled" in detail["changed_fields"] and
                            root["service"]["enabled"] is True)) or
                        root["service"]["target_mode"] not in ("all", "list") or
                        inspect_inert_release(work / "release", owner_uid=0) != "inactive"):
                    raise EffectiveKnownRefused("bound_stopped_found_inert_root_required")
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            if not retired:
                _safe_empty_directory(PRODUCER_ROOT, 0)
            history = retired_history(current)
            _reject_cold_recovery_residue(active)
            trees = _cold_recovery_trees(
                active, detail["id"], old_hash, new_hash, phase="activating",
                restored=False, owner_uid=0)
            if trees not in (pristine, installed, *interrupted):
                raise EffectiveKnownRefused("bound_stopped_found_unknown_tree_requires_review")
            kernels = (_empty_kernel(old_work / "release"), _empty_kernel(new_work / "release"))
            if kernels[0] != kernels[1]:
                raise EffectiveKnownRefused("bound_stopped_found_kernel_changed")
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            store._attest_bound_found_checkpoint(current, pinned_after)
            return trees, kernels, history

        before = observe(record)
        if observe(record) != before:
            raise EffectiveKnownRefused("bound_stopped_found_preimage_changed")
        if retired and before[0] == pristine:
            # Before the very first rename, also require the ORIGINAL old
            # stopped Auto owner with native birth/epoch/P2b proof, not
            # merely a matching historical checksum. Later crash recovery
            # relies on anchored READY/ACK and exact physical park/backup.
            old_proof = _attest_bound_found_predecessor(record, config_fd, queue)
            if (len(old_proof) != 4 or old_proof[3] != before[2][0] or
                    old_proof[0] != old_hash or old_proof[1] != before[1][0]):
                raise EffectiveKnownRefused("bound_stopped_found_old_retired_owner_changed")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        os.fsync(config_fd)
        if record["phase"] == "found-config-saving":
            # A distinct locked Config after-image and exact original P1
            # post-images qualify recovery, not a claim save returned.
            if before[0] != pristine:
                raise EffectiveKnownRefused("bound_stopped_found_unsaved_tree_changed")
            record = store.advance_found_config(
                "found-config-saved", detail, raw,
                lambda phase, plan: observe(record) == before,
                bound_attest=pinned_after)
        if before[0] != installed:
            if observe(record) != before:
                raise EffectiveKnownRefused("bound_stopped_found_install_preimage_changed")
            if before[0] == pristine:
                command = (
                    "/bin/sh", "-c", '. "$1"; . "$2"; atomic_install_tree "$3" "$4" "$5" "$6"',
                    "zapret-bound-stopped-found", str(SCRIPT / "backend/common.sh"),
                    str(SCRIPT / "backend/atomic.sh"), str(new_work / "release"),
                    str(active), str(backup_root), detail["id"])
            else:
                command = (
                    "/bin/sh", "-c", '. "$1"; . "$2"; atomic_resume_tree "$3" "$4" "$5" "$6" "$7" "$8"',
                    "zapret-bound-stopped-resume", str(SCRIPT / "backend/common.sh"),
                    str(SCRIPT / "backend/atomic.sh"), str(new_work / "release"),
                    str(old_work / "release"), str(active), str(backup_root),
                    detail["id"], interrupted[before[0]])
            try:
                reply = _run_bound_restore_joined(
                    command, pass_fds=(9, config_fd), budget=60, capture_output=True)
            except (OSError, subprocess.SubprocessError):
                raise EffectiveKnownRefused("bound_stopped_found_install_outcome_uncertain") from None
            if reply.returncode != 0 or reply.stdout != (str(backup) + "\n").encode():
                raise EffectiveKnownRefused("bound_stopped_found_install_outcome_uncertain")
        expected = (installed, before[1], before[2])
        if observe(record) != expected:
            raise EffectiveKnownRefused("bound_stopped_found_installed_tree_changed")

        # The original atomic shell copies the candidate. Sync the actual
        # installed and parked trees and their parent directories before
        # the original terminal WAL, then requalify every source and pin.
        def sync_path(path, directory=False):
            info = _stat(path, 0, directory=directory)
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW |
                         (os.O_DIRECTORY if directory else 0))
            try:
                opened = os.fstat(fd)
                if (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino):
                    raise EffectiveKnownRefused("bound_stopped_found_sync_inode_changed")
                os.fsync(fd)
            finally:
                os.close(fd)

        for tree in (active, backup):
            for root, dirs, names in os.walk(tree, topdown=False, followlinks=False):
                directory = Path(root)
                for name in names:
                    sync_path(directory / name)
                for name in dirs:
                    _stat(directory / name, 0, directory=True)
                sync_path(directory, directory=True)
        sync_path(backup_root, directory=True)
        sync_path(active.parent, directory=True)

        def terminal_witness(current):
            if observe(current) != expected:
                return False
            receipt = attest_bound_candidate_final_under_fd9(
                current, config_fd=config_fd, config_digest=digest,
                enabled=False, runtime_mode="0",
                retired_ready_sha256=before[2][0] if retired else None,
                expected_idle_producer=before[2][1] if retired else None,
                queue_fd=queue_fd)
            return (type(receipt) is FinalBoundRuntimeReceipt and
                    receipt.generation == detail["id"] and
                    receipt.root_sha256 == current["manifest"]["root_sha256"] and
                    receipt.config_sha256 == digest and
                    receipt.release_sha256 == new_hash and receipt.running is None and
                    receipt.epoch_sha256 is None and receipt.kernel_state == expected[1][0] and
                    receipt.retired_ready_sha256 == (
                        before[2][0] if retired else None) and
                    receipt.idle_producer == (
                        before[2][1] if retired else None) and
                    receipt.authorization == "NONE" and
                    receipt.physical_transition_allowed is False and
                    observe(current) == expected)

        result = {**record, "phase": "committed"}
        result.pop("found")
        result = store._persist_found_checkpoint(record, result, terminal_witness)
        if store.read() != result:
            raise EffectiveKnownRefused("bound_stopped_found_terminal_readback_changed")
        return {"result": "committed", "mode": "0"}


def advance_native_found_locked(action: str, operation: str, digest: str,
                                *, config_fd: int, queue_fd: int | None = None) -> dict:
    from auto_detect_destination_commit import (
        _attest_found_after_locked, _native_found_wal_context,
        _recover_found_preimages_locked, _bound_found_native_witness,
        _attest_bound_found_predecessor, _bound_found_queue_scope,
    )
    from shared_apply_operation import FOUND_RESTORING, FOUND_ROLLBACK_FROM
    from voice_live_inspect import examine_pending_found_previous

    store, record, raw, rows, targets, attest = _native_found_wal_context(
        operation, config_fd)
    detail = record["detail"]
    phase = record["phase"]
    if queue_fd is not None and (
            action not in ("recover-found-locked", "confirm-found-save-locked") or
            (phase != "prepared" and "manifest" not in record) or
            record.get("previous_manifest", {}).get("schema") != 2):
        raise EffectiveKnownRefused("bound_found_original_queue_scope_refused")
    if action == "recover-found-locked" and phase == "prepared":
        return recover_native_found_prepared_pristine(
            operation, config_fd=config_fd, config_digest=digest, queue_fd=queue_fd)
    with _bound_found_queue_scope(queue_fd) as queue, exclusive_destination_lock(AUTO_LOCK, store.owner):
        original_bound = _bound_found_native_witness(store, record, attest)
        bound_attest = None
        if original_bound is not None:
            if action not in ("recover-found-locked", "confirm-found-save-locked"):
                raise EffectiveKnownRefused("bound_found_runtime_witness_required")
            physical = _attest_bound_found_predecessor(record, config_fd, queue)

            def bound_attest(current):
                return (original_bound(current) and
                        _attest_bound_found_predecessor(current, config_fd, queue) == physical)

            store._attest_bound_found_checkpoint(record, bound_attest)
        if read_owned(OWNED_ROOT, owner_uid=store.owner) is None:
            raise EffectiveKnownRefused("found_source_owner_unavailable")
        if action == "recover-found-locked" and digest == detail["base"] and (
                phase in FOUND_ROLLBACK_FROM | {FOUND_RESTORING}):
            prior = examine_pending_found_previous(record)
            if prior["state"] not in ("ready", "stopped"):
                raise EffectiveKnownRefused("found_rollback_predecessor_unverified")
            result = _recover_found_preimages_locked(
                rows, targets, store=store, record=record, plan_bytes=raw, uid=store.owner,
                attest=lambda: attest() and examine_pending_found_previous(record) == prior,
                bound_attest=bound_attest)
            return {"result": result["phase"]}

        if digest != detail["candidate"]:
            raise EffectiveKnownRefused("found_candidate_config_not_saved")

        def after_images() -> bool:
            return attest() and _attest_found_after_locked(
                rows, targets, record, uid=store.owner)

        if action in ("confirm-found-save-locked", "recover-found-locked"):
            if phase == "found-config-saving":
                # A cold candidate-image match does NOT prove that OUR
                # Config::save returned, even with all three pinned HOSTLISTs.
                # Only the original in-flight PHP save/readback handoff may
                # durably confirm this phase. Preserve the uncertain WAL
                # without claiming success or triggering any runtime change.
                if action == "recover-found-locked":
                    raise EffectiveKnownRefused(
                        "found_config_save_candidate_uncertain_requires_review")
                # Config::save flushes but does not fsync the native Config
                # handle. The freshly loaded Model still describes these bytes.
                os.fsync(config_fd)
                record = store.advance_found_config(
                    "found-config-saved", detail, raw,
                    lambda next_phase, plan: after_images(),
                    bound_attest=bound_attest)
            elif (action != "recover-found-locked" or phase != "found-config-saved" or
                  not after_images()):
                raise EffectiveKnownRefused("found_recovery_phase_or_files_unknown")
            if bound_attest is not None and action == "recover-found-locked":
                # Never hand a saved bound transaction to the unbound
                # legacy executor. Its pending evidence remains intact.
                raise EffectiveKnownRefused("bound_found_runtime_witness_required")
            return {"result": record["phase"], "mode": record["found"]["runtime_mode"]}

        if bound_attest is not None:
            # File/Config reconciliation is not permission to invoke the
            # old unbound runtime route. The original bound runtime witness
            # is required before any of these phases may advance.
            raise EffectiveKnownRefused("bound_found_runtime_witness_required")
        next_phase = action.removeprefix("found-runtime-")
        if next_phase == "activating":
            prior = examine_pending_found_previous(record)
            if prior["state"] not in ("ready", "stopped"):
                raise EffectiveKnownRefused("found_runtime_predecessor_unverified")
        record = store.advance_found_runtime(next_phase, record, raw, after_images)
        return {"result": record["phase"]}


def _continue_native_stopped_found_locked(operation: str, digest: str, *,
                                          config_fd: int, action: str) -> dict:
    """Original fresh Config scope for joined STOPPED Found, no cold save proof.

    Use the original retained historical observation and the existing typed
    physical/file/WAL continuations. Never infer it from the installed tree.
    No new Config writer; no fallback after a failed physical action.
    """
    from auto_detect_destination_commit import (
        _read_native_found_wal_context, _finish_stopped_found_config_locked,
        _restore_stopped_found_candidate_locked, _restore_stopped_found_prelaunch_locked,
        _StoppedFoundRestoreFileWitness)
    from shared_apply_operation import _read_stopped_found_preimage, _config_observation_witness
    if type(config_fd) is not int or config_fd != 4 or action not in ("confirm", "finish", "recover"):
        raise EffectiveKnownRefused("stopped_found_native_continuation_scope")
    # Verify the original native FD9/Config owner before taking P2, then
    # re-read the exact same WAL while the actual original P2 is held.
    store, record, _, _, _, attest = _read_native_found_wal_context(
        operation, config_fd, running=False, stopped=True)
    with exclusive_destination_lock(AUTO_LOCK, 0, existing_only=True) as fd:
        detail, phase = record["detail"], record["phase"]
        preimage = _read_stopped_found_preimage(record)
        marker = record["stopped_predecessor"]
        if store.read() != record or attest() is not True:
            raise EffectiveKnownRefused("stopped_found_native_continuation_owner_changed")
        if action in ("confirm", "finish") or (action == "recover" and phase == "found-config-saved"):
            expected = "found-config-saving" if action == "confirm" else "found-config-saved"
            if phase != expected or digest != detail["candidate"] or marker.get("found_launch_claimed") is not True:
                raise EffectiveKnownRefused("stopped_found_native_config_image_refused")
            proof = _config_observation_witness(detail, record["found"]["plan_sha256"], digest)
            result = _finish_stopped_found_config_locked(operation, proof, preimage=preimage,
                config_fd=config_fd, destination_fd=fd, confirm_in_flight=action == "confirm",
                confirm_only=action == "confirm")
            terminal = "found-config-saved" if action == "confirm" else "committed"
            reply = {"result": terminal, "mode": "1"}
        else:
            if (action != "recover" or digest != detail["base"] or
                    phase not in ("activating", "found-files-writing", "found-files-written",
                                  "found-config-saving", "found-restoring") or
                    (phase == "found-config-saving" and detail["base"] == detail["candidate"])):
                raise EffectiveKnownRefused("stopped_found_native_recovery_image_refused")
            claimed = marker.get("found_launch_claimed") is True
            intact = False
            if claimed and phase == "found-files-written":
                # A spent claim is not evidence that installation occurred.
                # Select the old file-only route only on the original intact
                # preimage proof under this same Config/P2 and WAL. The
                # candidate route retains its independent physical proof.
                witness = _StoppedFoundRestoreFileWitness(store, record, attest,
                    config_fd=config_fd, config_digest=digest, destination_fd=fd)
                try:
                    intact = witness(record) is True
                except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                    intact = False
                if store.read() != record or attest() is not True:
                    raise EffectiveKnownRefused("stopped_found_native_continuation_owner_changed")
            # Catch only a refusal of read-only observation above. A failed
            # file or physical rollback never selects another writer.
            if claimed and not intact:
                result = _restore_stopped_found_candidate_locked(operation, preimage=preimage,
                    config_fd=config_fd, config_digest=digest, destination_fd=fd)
            else:
                result = _restore_stopped_found_prelaunch_locked(operation,
                    config_fd=config_fd, config_digest=digest, destination_fd=fd)
            terminal, reply = "restored", {"result": "restored"}
        if result["phase"] != terminal or store.read() != result:
            raise EffectiveKnownRefused("stopped_found_native_continuation_readback_refused")
        return reply


def confirm_native_running_found_locked(operation: str, digest: str, *, config_fd: int) -> dict:
    """Fresh original Config relock after the in-flight PHP save scope.

    This is not cold candidate-equality recovery. Only the original PHP
    worker's second callback invokes this action. Cleanup stays separate.
    """
    from auto_detect_destination_commit import (
        _read_native_found_wal_context, _finish_running_found_config_locked)
    from shared_apply_operation import _config_observation_witness
    if type(config_fd) is not int or config_fd != 4:
        raise EffectiveKnownRefused("running_found_confirm_fd_scope")
    store, record, _, _, _, attest = _read_native_found_wal_context(
        operation, config_fd, running=True)
    if (record["phase"] != "found-config-saving" or
            digest != record["detail"]["candidate"] or not attest() or store.read() != record):
        raise EffectiveKnownRefused("running_found_confirm_image_refused")
    proof = _config_observation_witness(record["detail"], record["found"]["plan_sha256"], digest)
    with exclusive_destination_lock(AUTO_LOCK, 0) as fd:
        result = _finish_running_found_config_locked(operation, proof, config_fd=config_fd,
            destination_fd=fd, confirm_in_flight=True, confirm_only=True)
        if result["phase"] != "found-config-saved" or store.read() != result:
            raise EffectiveKnownRefused("running_found_confirm_readback_refused")
    return {"result": "found-config-saved", "mode": "1"}


def finish_native_running_found_locked(operation: str, digest: str, *, config_fd: int) -> dict:
    """Resume only the durable saved checkpoint, never confirm cold saving."""
    from auto_detect_destination_commit import (
        _read_native_found_wal_context, _finish_running_found_config_locked)
    from shared_apply_operation import _config_observation_witness
    if type(config_fd) is not int or config_fd != 4:
        raise EffectiveKnownRefused("running_found_finish_fd_scope")
    store, record, _, _, _, attest = _read_native_found_wal_context(
        operation, config_fd, running=True)
    if (record["phase"] != "found-config-saved" or
            digest != record["detail"]["candidate"] or not attest() or store.read() != record):
        raise EffectiveKnownRefused("running_found_finish_image_refused")
    proof = _config_observation_witness(record["detail"], record["found"]["plan_sha256"], digest)
    with exclusive_destination_lock(AUTO_LOCK, 0) as fd:
        result = _finish_running_found_config_locked(operation, proof, config_fd=config_fd,
            destination_fd=fd)
        if result["phase"] != "committed" or store.read() != result:
            raise EffectiveKnownRefused("running_found_finish_readback_refused")
    return {"result": "committed", "mode": "1"}


def recover_native_running_found_locked(operation: str, digest: str, *, config_fd: int) -> dict:
    """Select qualified joined recovery under the original fresh Config lock.

    A read-only intact proof may select the old, never stopped owner. No
    exception after the first mutation is a permit to select another route.
    Unknown/partial physical images remain protected by the original WAL.
    """
    from auto_detect_destination_commit import (
        _read_native_found_wal_context, _restore_running_found_intact_locked,
        _finish_running_found_restored_locked, _run_running_found_quiescent_restore_locked)
    from neutral_schema3_previous_physical import (
        LockedRunningPredecessor, _observe_running_bound_cutover_locked)
    from shared_apply_operation import _config_observation_witness, _validate_record
    if type(config_fd) is not int or config_fd != 4:
        raise EffectiveKnownRefused("running_found_recovery_fd_scope")
    store, record, raw, rows, targets, attest = _read_native_found_wal_context(
        operation, config_fd, running=True)
    _validate_record(record)
    detail, phase = record["detail"], record["phase"]
    if ("idle_producer_sha256" in record["running_predecessor"] or
            store.read() != record or not attest()):
        raise EffectiveKnownRefused("running_found_recovery_owner_refused")
    if phase == "found-config-saved":
        return finish_native_running_found_locked(operation, digest, config_fd=config_fd)
    if (phase not in ("activating", "found-files-writing", "found-files-written",
                      "found-config-saving", "found-restoring") or digest != detail["base"] or
            (phase == "found-config-saving" and digest == detail["candidate"])):
        raise EffectiveKnownRefused("running_found_recovery_image_refused")
    proof = _config_observation_witness(detail, record["found"]["plan_sha256"], digest)
    intact = False
    if (phase in ("activating", "found-restoring") and not record["found"].get("stages") and
            not record["found"].get("restoring") and "post" not in record["found"]):
        # Observe only: never catch an error from a rollback writer and
        # use it as permission for a second physical action.
        with exclusive_destination_lock(AUTO_LOCK, 0):
            try:
                _verify_planned_preimages_locked(_qualified_shared_found_batch(rows), targets,
                    owned_root=OWNED_ROOT, owner_uid=0)
                prior = _observe_running_bound_cutover_locked(record, config_fd=config_fd,
                    config_digest=digest, stage="rollback-intact", queue_fd=None,
                    found_prelaunch=True)
                intact = type(prior) is LockedRunningPredecessor
            except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                intact = False
            if store.read() != record or not attest():
                raise EffectiveKnownRefused("running_found_recovery_owner_changed")
    if intact:
        _restore_running_found_intact_locked(operation, config_fd=config_fd, config_digest=digest)
        result = _finish_running_found_restored_locked(operation, config_fd=config_fd,
            config_digest=digest)
    else:
        result = _run_running_found_quiescent_restore_locked(operation, proof, config_fd=config_fd)
    if result["phase"] != "restored" or store.read() != result:
        raise EffectiveKnownRefused("running_found_recovery_readback_refused")
    return {"result": "restored"}


def recover_native_bound_found_locked(operation: str, digest: str, *,
                                       config_fd: int, queue_fd: int | None = None) -> dict:
    """One original locked Config image chooses forward or rollback.

    A saved/partially installed bound successor never reaches the legacy
    actuator. There is no fallback on a failed physical proof.
    """
    from auto_detect_destination_commit import _native_found_wal_context
    from shared_apply_operation import FOUND_ROLLBACK_FROM, FOUND_RESTORING, SharedApplyOperation
    selected = SharedApplyOperation(owner=0).read()
    if type(selected) is dict and "running_predecessor" in selected:
        if queue_fd is not None or "found" not in selected:
            raise EffectiveKnownRefused("running_found_recovery_scope_refused")
        return recover_native_running_found_locked(operation, digest, config_fd=config_fd)
    if type(selected) is dict and "stopped_predecessor" in selected:
        if queue_fd is not None or "found" not in selected:
            raise EffectiveKnownRefused("stopped_found_recovery_scope_refused")
        return _continue_native_stopped_found_locked(operation, digest,
            config_fd=config_fd, action="recover")
    store, record, _, _, _, attest = _native_found_wal_context(operation, config_fd)
    detail, phase = record["detail"], record["phase"]
    retired = record.get("previous_manifest", {}).get("schema") == 2
    if (record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") not in (1, 2) or
            record["found"].get("runtime_mode") != "0" or
            retired != (queue_fd is not None) or
            not attest() or store.read() != record):
        raise EffectiveKnownRefused("bound_found_recovery_scope_refused")
    if (phase in ("found-config-saving", "found-config-saved") and
            digest == detail["candidate"] and
            (phase == "found-config-saved" or detail["base"] != digest)):
        return finish_native_bound_stopped_found_locked(
            operation, digest, config_fd=config_fd, queue_fd=queue_fd)
    if (phase in FOUND_ROLLBACK_FROM | {FOUND_RESTORING} and
            digest == detail["base"]):
        return advance_native_found_locked("recover-found-locked", operation,
            digest, config_fd=config_fd, queue_fd=queue_fd)
    raise EffectiveKnownRefused("bound_found_recovery_image_refused")


def native_bound_retired_found_save_original_fd9(operation: str) -> int:
    """Original FD9 borrowed P2a -> original PHP Config -> P1/Config.

    This private source-FIFO handoff has NO public Apply, Stop or activation
    authority. Before starting PHP, require a genuinely completed old
    schema2 retirement with exact immutable epoch ACK/archive and drained
    historical FDs. A partial/UNKNOWN owner leaves WAL/P1/Config untouched.
    The PHP child rechecks the same old owner and P2a open description
    before writing, then returns only a nonterminal Config-save receipt.
    """
    import pwd
    import stat
    import subprocess
    from auto_detect_owner import attest_learning_stopped_generation
    from auto_detect_learning_retirement import (
        retired_learning_stopped, RETIRE_DIR, READY)
    from auto_detect_epoch_receipts import EpochReceipts, _read
    from auto_detect_queue import DurableInbox
    from auto_detect_storage import ROOT as QUEUE_ROOT, ENGINE_USER
    from auto_detect_fd import _probe_original_inode
    from shared_apply_operation import (
        SharedApplyOperation, committed_manifest, committed_owner,
        restored_retired_found_owner)
    from shared_apply_seal import WORK, verify_seal
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import _full_prior_tree
    from neutral_schema3_quiescent_preimage import (
        _empty_kernel, _zero_processes, _verify_idle_producer,
        CHILD_PID, MONITOR_PID, DAEMON_PID)
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation) or
            not stat.S_ISFIFO(os.fstat(0).st_mode)):
        raise EffectiveKnownRefused("bound_retired_original_fd9_fifo_required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    old = committed_owner(record)
    pin = committed_manifest(record)
    restored = restored_retired_found_owner(record)
    if (type(record) is not dict or
            (record.get("phase") != "committed" and not restored) or
            type(pin) is not dict or pin.get("schema") != 2 or
            type(old) is not dict or operation in (old["id"], record["detail"]["id"]) or
            "found" in record or "failure" in record):
        raise EffectiveKnownRefused("bound_retired_terminal_schema2_required")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    candidate = WORK / operation
    sealed = verify_seal(candidate, owner=0)
    raw = (candidate / "plan.json").read_bytes()
    if (len(raw) > 4 * 1024 * 1024 or
            hashlib.sha256(raw).hexdigest() != sealed["sha256"]["plan.json"]):
        raise EffectiveKnownRefused("bound_retired_candidate_plan_changed")
    plan = json.loads(raw)
    if (type(plan) is not dict or plan.get("page") != "strategies" or
            plan.get("result") != "prepared" or
            plan.get("dependencies") != old["candidate"] or
            plan.get("candidate", {}).get("general", {}).get("enabled") != "0" or
            type(plan.get("found_intent")) is not dict or
            plan["found_intent"].get("commit_authorized") is not False or
            plan["found_intent"].get("config_revision") != old["candidate"] or
            type(plan.get("found_batch")) is not dict):
        raise EffectiveKnownRefused("bound_retired_found_candidate_required")
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise EffectiveKnownRefused("bound_retired_original_queue_gid_required")
    queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
    receipts = EpochReceipts(owner_uid=0, writer_gid=gid)

    with queue.exclusive(existing_only=True):
        def attest():
            require_lifecycle_lock()
            if store.read() != record:
                raise EffectiveKnownRefused("bound_retired_owner_changed")
            return (attest_learning_stopped_generation(restored_record=record)
                    if restored else attest_learning_stopped_generation())

        def inspect(path, device, inode, *, owner, writer_gid):
            return _probe_original_inode(
                path, device, inode, owner=owner, writer_gid=writer_gid,
                attest_owner=lambda: attest().owner == owner)

        def snapshot():
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
            proof = attest()
            if (proof.operation_id != old["id"] or proof.generation != old["id"] or
                    proof.owner_candidate_sha256 != old["candidate"]):
                raise EffectiveKnownRefused("bound_retired_historical_owner_changed")
            ready = (receipts._generation(proof.generation, create=False) /
                     RETIRE_DIR / READY)
            ready_bytes = _read(ready, 0)
            if not retired_learning_stopped(
                    receipts, queue, proof, WORK / old["id"],
                    attest=attest, inspect=inspect, repair=False):
                raise EffectiveKnownRefused("bound_retired_ack_archive_incomplete")
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            state = (_full_prior_tree(WORK / old["id"], COMMON_ACTIVE, 0),
                     _empty_kernel(WORK / old["id"] / "release"),
                     _verify_idle_producer(queue, receipts),
                     hashlib.sha256(ready_bytes).hexdigest())
            if _read(ready, 0) != ready_bytes or attest() != proof or store.read() != record:
                raise EffectiveKnownRefused("bound_retired_epoch_proof_changed")
            return state

        before = snapshot()
        if snapshot() != before or verify_seal(candidate, owner=0) != sealed:
            raise EffectiveKnownRefused("bound_retired_pre_php_proof_changed")
        # Original parent owns FD9 + P2a first; PHP gets FD3 inherited by
        # open-description, acquires native Config FD4 only afterwards and
        # transfers the exact original source FIFO as FD5 to the existing
        # save/confirm child. No timeout/kill: parent keeps P2a until join.
        command = (
            "/usr/local/bin/php",
            "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
            "found-bound-save", operation, "strategies", "0",
            "--queue-fd=" + str(queue.locked_fd))
        result = subprocess.run(
            command, stdin=sys.stdin.buffer, stdout=subprocess.PIPE,
            pass_fds=(9, queue.locked_fd), check=False, close_fds=True)
        if result.returncode not in (0, 64, 69, 70) or len(result.stdout) > 16384:
            return 70
        if result.stdout:
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
        return result.returncode


def native_bound_retired_found_finish_original_fd9(operation: str) -> int:
    """Retired-old bound finalizer: same original FD9 and P2a -> PHP FD4.

    The original saved WAL/Config/P1 is the ONLY promotion intent. Never
    synthesize old Active from a PID, launch an engine, or guess a missing
    archive/ACK. PHP and its original physical finisher join before P2a
    is released, even when no terminal receipt can be accepted.
    """
    import pwd
    import subprocess
    from auto_detect_queue import DurableInbox
    from auto_detect_storage import ROOT as QUEUE_ROOT, ENGINE_USER
    from shared_apply_operation import SharedApplyOperation
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise EffectiveKnownRefused("bound_retired_finish_original_fd9_required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or
            record.get("phase") not in ("found-config-saving", "found-config-saved") or
            record.get("detail", {}).get("id") != operation or
            record.get("previous_manifest", {}).get("schema") != 2 or
            record.get("manifest", {}).get("schema") != 1 or
            "found" not in record):
        raise EffectiveKnownRefused("bound_retired_finish_original_wal_required")
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise EffectiveKnownRefused("bound_retired_finish_original_queue_gid_required")
    queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
    with queue.exclusive(existing_only=True):
        if store.read() != record:
            raise EffectiveKnownRefused("bound_retired_finish_owner_changed")
        result = subprocess.run(
            ("/usr/local/bin/php",
             "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
             "found-bound-finish", operation, "strategies",
             "--queue-fd=" + str(queue.locked_fd)),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            pass_fds=(9, queue.locked_fd), check=False, close_fds=True)
        if result.returncode not in (0, 64, 69, 70) or len(result.stdout) > 16384:
            return 70
        if result.stdout:
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
        return result.returncode


def native_found_recover_original_fd9(operation: str) -> int:
    """One existing PHP Config recovery, with P2a BEFORE Config when required."""
    import pwd
    import subprocess
    from auto_detect_queue import DurableInbox
    from auto_detect_storage import ROOT as QUEUE_ROOT, ENGINE_USER
    from shared_apply_operation import SharedApplyOperation, FOUND_ROLLBACK_FROM, FOUND_RESTORING
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not re.fullmatch(r"[a-f0-9]{32}", operation)):
        raise EffectiveKnownRefused("native_found_recovery_fd9_required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or "found" not in record or
            record["detail"]["id"] != operation or record["detail"]["page"] != "strategies"):
        raise EffectiveKnownRefused("native_found_recovery_owner_required")
    bound = record.get("manifest", {}).get("schema") == 1 and (
        record.get("previous_manifest", {}).get("schema") in (1, 2))
    retired = record.get("previous_manifest", {}).get("schema") == 2
    # A PREPARED record may precede candidate root binding; the original
    # locked pristine verifier proves the old epoch and all three preimages.
    if retired and not bound and (record["phase"] != "prepared" or "manifest" in record):
        raise EffectiveKnownRefused("bound_retired_found_recovery_pin_refused")
    command = ["/usr/local/bin/php",
               "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
               "found-bound-recover" if bound and record["phase"] != "prepared" else "found-recover",
               operation, "strategies"]

    def invoke(fd=None):
        require_lifecycle_lock()
        if store.read() != record:
            raise EffectiveKnownRefused("native_found_recovery_owner_changed")
        args = command if fd is None else command + ["--queue-fd=" + str(fd)]
        result = subprocess.run(args, stdin=subprocess.DEVNULL,
                                pass_fds=(9,) if fd is None else (fd, 9),
                                check=False, close_fds=True)
        return result.returncode if result.returncode in (0, 64, 69, 70) else 70

    if retired:
        if record["phase"] not in FOUND_ROLLBACK_FROM | {FOUND_RESTORING, "found-config-saved", "prepared"}:
            raise EffectiveKnownRefused("bound_retired_found_recovery_phase_refused")
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        if gid <= 0:
            raise EffectiveKnownRefused("native_found_recovery_queue_gid_unqualified")
        queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
        with queue.exclusive(existing_only=True):
            return invoke(queue.locked_fd)
    return invoke()


def _native_inert_recover_original_fd9(operation: str, *, running: bool) -> dict:
    """Original inert recovery: borrow existing P2a BEFORE PHP Config.

    The durable marker selects the exact idle scope, never just presence
    of a producer directory. No recreation, replay of save or second FD9.
    """
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, _verify_idle_producer, _retired_ready_digest,
        _verify_retired_history, PRODUCER_ROOT, EPOCH_ROOT)
    from auto_detect_post_drop import _original_epoch_queue
    from shared_apply_operation import (
        SharedApplyOperation, _validate_stopped_predecessor, _stopped_idle_producer_digest,
        _validate_running_predecessor, _running_idle_producer_digest, OP_ID)
    from voice_ipfw_adapter import require_lifecycle_lock
    scope = "RUNNING" if running else "STOPPED"
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_NATIVE_REQUIRED")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    key = "running_predecessor" if running else "stopped_predecessor"
    if (type(record) is not dict or key not in record or
            record["detail"]["id"] != operation):
        raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_OWNER_REQUIRED")
    validate = _validate_running_predecessor if running else _validate_stopped_predecessor
    digest = _running_idle_producer_digest if running else _stopped_idle_producer_digest
    validate(record)
    marker = record[key]
    pin = marker.get("idle_producer_sha256")
    retired_ready = marker.get("retired_ready_sha256") if not running else None
    command = ["/usr/local/bin/php",
               "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
               "running-bound-recover" if running else "stopped-bound-recover", operation,
               record["detail"]["page"] if running else "strategies"]

    def invoke(fd=None):
        require_lifecycle_lock()
        if store.read() != record:
            raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_OWNER_CHANGED")
        args = command if fd is None else command + [f"--queue-fd={fd}"]
        result = _run_bound_restore_joined(args, budget=180,
            pass_fds=(9,) if fd is None else (9, fd), capture_output=True)
        if result.returncode != 0 or not 0 < len(result.stdout) <= 4096:
            raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_OUTCOME_UNCERTAIN")
        reply = json.loads(result.stdout)
        phase = reply.get("result") if type(reply) is dict else None
        if (phase not in ("committed", "restored") or
                reply != {"result": phase, "id": operation} or
                (phase == "committed" and record["phase"] == "activating") or
                (phase == "restored" and record["phase"] == "config-saved")):
            raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_RECEIPT_REQUIRED")
        expected = {k:v for k,v in record.items() if k != key}
        expected["phase"] = phase
        require_lifecycle_lock()
        if store.read() != expected:
            raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_READBACK_REQUIRED")
        return reply

    if pin is None:
        return invoke()
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_QUEUE_REQUIRED")
    with queue.exclusive(existing_only=True):
        def retired_history():
            if retired_ready is not None:
                if _retired_ready_digest(EPOCH_ROOT, record["previous"]["id"], 0) != retired_ready:
                    raise EffectiveKnownRefused("S13_STOPPED_RECOVERY_RETIRED_CHANGED")
                _verify_retired_history(record, queue, receipts, retired_ready)
                if _retired_ready_digest(EPOCH_ROOT, record["previous"]["id"], 0) != retired_ready:
                    raise EffectiveKnownRefused("S13_STOPPED_RECOVERY_RETIRED_CHANGED")
        retired_history()
        before = _verify_idle_producer(queue, receipts)
        if digest(before) != pin:
            raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_IDLE_CHANGED")
        result = invoke(queue.locked_fd)
        retired_history()
        if _verify_idle_producer(queue, receipts) != before:
            raise EffectiveKnownRefused(f"S13_{scope}_RECOVERY_IDLE_CHANGED")
        return result



def native_auto_remove_restore_tree_original_fd9(operation: str, *, verify_only: bool = False) -> dict:
    """Join original queue -> PHP Config -> tree and inode return, still nonterminal."""
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, _verify_idle_producer, PRODUCER_ROOT, EPOCH_ROOT)
    from auto_detect_post_drop import _original_epoch_queue
    from shared_apply_operation import (
        OP_ID, AUTO_REMOVE_TREE_RESTORED, native_read_auto_remove_restore_checkpoint,
        native_attest_auto_remove_rollback, _native_auto_remove_verification_scope,
        _attest_auto_remove_returned_history)
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(verify_only) is not bool or not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_TREE_NATIVE_REQUIRED")
    require_lifecycle_lock()
    actual=None
    if verify_only:
        actual,record=_native_auto_remove_verification_scope(operation)
    else:
        record=native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True)
    idle = tuple(tuple(row) for row in record["auto_remove_restore"]["idle_producer"])
    expected = {**record,"phase":AUTO_REMOVE_TREE_RESTORED}
    if verify_only and record != expected:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_TREE_VERIFY_PHASE_REQUIRED")
    result = "resources-qualified" if verify_only else "resources-restored"
    action = "auto-remove-verify-restored" if verify_only else "auto-remove-restore-tree"
    def matches(history):
        if verify_only:
            return _native_auto_remove_verification_scope(operation)==(actual,history)
        return native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True)==history
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_TREE_QUEUE_REQUIRED")
    with queue.exclusive(existing_only=True):
        if (queue.locked_fd != 3 or _verify_idle_producer(queue, receipts) != idle or
                not matches(record)):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_TREE_PREIMAGE_CHANGED")
        command = ["/usr/local/bin/php",
            "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
            action, operation, "strategies", "--queue-fd=3"]
        reply = _run_bound_restore_joined(command, budget=180,
            pass_fds=(9,3), capture_output=True)
        if (reply.returncode != 0 or reply.stdout !=
                (json.dumps({"result":result,"id":operation},separators=(",",":"))+"\n").encode() or
                not matches(expected) or
                _verify_idle_producer(queue, receipts) != idle):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_TREE_OUTCOME_UNCERTAIN")
        resource = (_attest_auto_remove_returned_history(actual,expected)
                    if verify_only and actual!=expected else
                    native_attest_auto_remove_rollback(expected,restore_checkpoint=True))
        if (set(resource["locations"].values()) != {"live"} or not matches(expected)):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RESOURCE_RETURN_REQUIRED")
    require_lifecycle_lock()
    return {"result":result,"id":operation}


def native_inert_remove_recover_original_fd9(operation: str) -> dict:
    """Private cold Remove route; borrow original P2a BEFORE PHP Config.

    This does not stop or start a service. The resource journal must
    already have selected rollback. For common COMMITTED or PREPARED
    there may be no stopped marker; qualify the actual idle producer,
    never create it or guess an absent archived owner.
    """
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, _observe_idle_producer, _verify_idle_producer,
        PRODUCER_ROOT, EPOCH_ROOT)
    from auto_detect_post_drop import _original_epoch_queue
    from shared_apply_operation import (
        SharedApplyOperation, OP_ID, _stopped_idle_producer_digest,
        native_attest_inert_remove_rollback)
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_NATIVE_REQUIRED")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record["detail"]["id"] != operation or
            record["phase"] not in ("prepared", "activating", "activated", "config-saved", "committed") or
            record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1):
        raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_OWNER_REQUIRED")
    resource = native_attest_inert_remove_rollback(record)
    marker = record.get("stopped_predecessor")
    if record["phase"] in ("activating", "activated", "config-saved") and (
            marker is None or marker.get("remove_trial_sha256") != resource["sha256"]):
        raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_PIN_REQUIRED")
    expected = {k:v for k,v in record.items() if k != "stopped_predecessor"}
    expected.update(phase="restored", restored_remove_sha256=resource["sha256"])
    idle = _observe_idle_producer(PRODUCER_ROOT, 0)
    if marker is not None and marker.get("idle_producer_sha256") != (
            None if idle is None else _stopped_idle_producer_digest(idle)):
        raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_IDLE_CHANGED")
    command = ["/usr/local/bin/php",
               "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
               "inert-remove-recover", operation, "strategies"]

    def invoke(fd=None):
        require_lifecycle_lock()
        if store.read() != record or native_attest_inert_remove_rollback(record) != resource:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_OWNER_CHANGED")
        args = command if fd is None else command + [f"--queue-fd={fd}"]
        result = _run_bound_restore_joined(args, budget=180,
            pass_fds=(9,) if fd is None else (9, fd), capture_output=True)
        if result.returncode != 0 or not 0 < len(result.stdout) <= 4096:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_OUTCOME_UNCERTAIN")
        reply = json.loads(result.stdout)
        if reply != {"result":"restored", "id":operation}:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_RECEIPT_REQUIRED")
        require_lifecycle_lock()
        if store.read() != expected or native_attest_inert_remove_rollback(expected) != resource:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_READBACK_REQUIRED")
        return reply

    if idle is None:
        reply = invoke()
        if _observe_idle_producer(PRODUCER_ROOT, 0) is not None:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_IDLE_CHANGED")
        return reply
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_QUEUE_REQUIRED")
    with queue.exclusive(existing_only=True):
        if _verify_idle_producer(queue, receipts) != idle:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_IDLE_CHANGED")
        reply = invoke(queue.locked_fd)
        if _verify_idle_producer(queue, receipts) != idle:
            raise EffectiveKnownRefused("S13_REMOVE_RECOVERY_IDLE_CHANGED")
        return reply


def native_dispatch_inert_remove_recovery_fd9(old_id: str, page: str, candidate: str) -> str:
    """Private resource recovery selection under the already held setup/FD9.

    Legacy, untouched old owner, pending bound trial and completed bound
    rollback are distinct. Never fall through to a legacy actuator for an
    immutable trial. The resource worker returns original inodes only
    after this route has verified the common owner restoration.
    """
    from shared_apply_operation import (
        SharedApplyOperation, OP_ID, DIGEST, committed_owner,
        native_attest_inert_remove_rollback, native_bound_inert_saved_state,
        _attest_restored_inert_layout)
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, _zero_processes, _empty_kernel,
        _observe_idle_producer, CHILD_PID, MONITOR_PID, DAEMON_PID,
        PRODUCER_ROOT)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            not OP_ID.fullmatch(old_id) or page not in ("strategies", "voice") or
            not DIGEST.fullmatch(candidate) or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_NATIVE_REQUIRED")
    require_lifecycle_lock()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (
        _load_journal, _safe_state, _validate_native_owner, attest_remove_rollback_resources)
    state = Path("/var/db/zapret2-restyle/extra-resources")
    runtime = Path("/usr/local/etc/zapret2")
    _safe_state(state)
    journal = _load_journal(state / "transaction")
    old = {"id":old_id, "page":page, "candidate":candidate}
    if (journal.get("mode") != "remove" or journal.get("phase") != "restarting" or
            journal.get("incoming") != {} or not journal.get("previous") or
            _validate_native_owner(journal.get("native_owner")) != old):
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_RESOURCE_REQUIRED")
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if type(record) is not dict:
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_OWNER_REQUIRED")
    bound = "manifest" in record or "previous_manifest" in record
    if not bound:
        return "legacy"
    if record.get("phase") == "committed" and all(
            (committed_owner(record) or {}).get(k) == v for k,v in old.items()):
        # Binding may precede the common PREPARED write. No common trial
        # took ownership. The existing resource worker still proves Stop.
        if record.get("manifest", {}).get("schema") != 1 or page != "strategies":
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_OLD_SCOPE")
        if "trial_binding" in journal:
            attest_remove_rollback_resources(runtime, state)
        if store.read() != record:
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_OWNER_CHANGED")
        return "not-needed"
    if page != "strategies" or record.get("previous_manifest", {}).get("schema") != 1:
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_BOUND_SCOPE")
    resource = native_attest_inert_remove_rollback(record)
    if resource["resource"]["owner"] != old:
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_PREDECESSOR_CHANGED")
    if "manifest" not in record:
        if record["phase"] != "prepared":
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_UNBOUND_PREPARED")
        from neutral_shared_apply_source_gate import native_resume_inert_remove_prepared_fd9
        bound = native_resume_inert_remove_prepared_fd9(record["detail"]["id"])
        if (type(bound) is not dict or {k:v for k,v in bound.items() if k != "manifest"} != record or
                bound.get("manifest", {}).get("schema") != 1 or store.read() != bound or
                native_attest_inert_remove_rollback(bound) != resource):
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_RESUME_CHANGED")
        record = bound
    elif record["manifest"].get("schema") != 1:
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_BOUND_SCOPE")
    trial = record["detail"]["id"]
    if record["phase"] == "restored":
        if record.get("restored_remove_sha256") != resource["sha256"]:
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_RESTORED_PIN")
        # A previous recovery can have restored the old WAL but not yet
        # returned all inodes. An already-running predecessor is legal only
        # after the exact original resources have been returned.
        try:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        except ValueError:
            native_attest_inert_remove_rollback(record, restored=True)
            if native_bound_inert_saved_state(old_id, page) != "on-running":
                raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_RESTORED_RUNTIME")
        else:
            _attest_restored_inert_layout(record)
            _empty_kernel(WORK / old_id / "release")
            _observe_idle_producer(PRODUCER_ROOT, 0)
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        if store.read() != record or native_attest_inert_remove_rollback(record) != resource:
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_RESTORED_CHANGED")
        return "restored"
    if record["phase"] == "committed":
        # The committed trial has its own ordinary terminal Stop route.
        # Do not signal a pending or partially identified process here.
        physical = native_bound_inert_saved_state(trial, "strategies")
        if physical == "on-running":
            if (set(resource["resource"]["locations"].values()) != {"quarantine"} or
                    store.read() != record or native_attest_inert_remove_rollback(record) != resource):
                raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_COMMITTED_CHANGED")
            reply = _run_bound_restore_joined(
                ("/bin/sh", "/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh",
                 "strategy-lab-stop"), pass_fds=(9,), budget=120, capture_output=True)
            if reply.returncode != 0:
                raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_COMMITTED_STOP_UNCERTAIN")
        elif physical != "on-stopped":
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_COMMITTED_RUNTIME")
        if (native_bound_inert_saved_state(trial, "strategies") != "on-stopped" or
                store.read() != record or native_attest_inert_remove_rollback(record) != resource):
            raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_COMMITTED_STOP_CHANGED")
    elif record["phase"] not in ("prepared", "activating", "activated", "config-saved"):
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_PHASE")
    if native_inert_remove_recover_original_fd9(trial) != {"result":"restored", "id":trial}:
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_RECEIPT")
    expected = {k:v for k,v in record.items() if k != "stopped_predecessor"}
    expected.update(phase="restored", restored_remove_sha256=resource["sha256"])
    if store.read() != expected or native_attest_inert_remove_rollback(expected) != resource:
        raise EffectiveKnownRefused("S13_REMOVE_DISPATCH_READBACK")
    return "restored"


def native_stopped_recover_original_fd9(operation: str) -> dict:
    return _native_inert_recover_original_fd9(operation, running=False)


def native_running_recover_original_fd9(operation: str) -> dict:
    return _native_inert_recover_original_fd9(operation, running=True)


def _managed_refusal_trace(error: BaseException) -> None:
    """Report bounded source locations only, including suppressed exception context."""
    modules = {
        "neutral_shared_apply_source_gate": "M01",
        "neutral_schema3_previous_physical": "M02",
        "auto_detect_destination_commit": "M03",
        "shared_apply_operation": "M04",
        "auto_detect_original_lock_handoff": "M05",
        "voice_ipfw_adapter": "M06",
        "voice_firewall_transaction": "M07",
        "auto_detect_owner": "M08",
        "neutral_root_stage": "M09",
        "shared_apply_seal": "M10",
        "neutral_schema3_quiescent_preimage": "M11",
        "auto_detect_owned_sources": "M12",
        "auto_detect_minute": "M13",
        "extra_resources_upstream_guard": "M14",
    }
    seen = set()
    emitted = set()
    try:
        while error is not None and id(error) not in seen and len(seen) < 8:
            seen.add(id(error))
            tb = error.__traceback__
            for _ in range(128):
                if tb is None:
                    break
                module = modules.get(tb.tb_frame.f_globals.get("__name__"))
                line = tb.tb_lineno
                if module is not None and 0 < line <= 99999 and (module, line) not in emitted:
                    print(f"S10_MANAGED_TRACE={module}:{line}", file=sys.stderr, flush=True)
                    emitted.add((module, line))
                    if len(emitted) >= 32:
                        return
                tb = tb.tb_next
            # A deliberate 'raise ... from None' must not hide the source
            # location from this private diagnostic; never print its text.
            error = error.__cause__ or error.__context__
    except (OSError, ValueError, TypeError):
        pass


def _native_auto_remove_cold_start_preimage_locked(operation: str, config_digest: str,
                                                  *, config_fd: int, queue_fd: int,
                                                  activating: bool = False, failed: bool = False) -> tuple:
    """Nonauthorizing S11 preimage of the exact bound cold Remove successor.

    Original FD9, inherited P2a FD3 and Config FD4 only. The historical
    terminal tree is not the old immutable release: P1 may have updated
    the two managed lists. Use the already durable ACK-qualified tree pin.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import _secure_bytes
    from neutral_shared_apply_source_gate import transferred_saved_config_fd4
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _cold_locked_producer, _zero_processes, _empty_kernel,
        _sealed_candidate_wan, CHILD_PID, MONITOR_PID, DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_operation import (
        SharedApplyOperation, OP_ID, DIGEST, native_read_auto_remove_cold_prepared,
        _native_read_auto_remove_cold_prepared_fd9, _auto_remove_cold_preimage)
    from shared_apply_seal import WORK, _release_hash
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or type(activating) is not bool or
            type(failed) is not bool or (failed and activating)):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    def read_pristine():
        if failed:
            return _native_read_auto_remove_cold_prepared_fd9(
                operation,config_digest=config_digest,failed=True)
        if activating:
            return _native_read_auto_remove_cold_prepared_fd9(
                operation,config_digest=config_digest,activating=True)
        return native_read_auto_remove_cold_prepared(operation)

    before = read_pristine()
    if (before["detail"]["base"] != config_digest or
            before["detail"]["candidate"] != config_digest or
            before.get("manifest", {}).get("schema") != 2 or store.read() != before):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_BOUND_REQUIRED")
    pin = before["auto_remove_cold_successor"]
    old, new = WORK / before["previous"]["id"], WORK / operation

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if read_pristine() != before:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_WAL_CHANGED")
        xml = _secure_bytes(new / "candidate.xml", 16777216, 0)
        config = transferred_saved_config_fd4(xml, config_fd)
        if config[0] != xml:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_CONFIG_CHANGED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        retired, idle = _cold_locked_producer(before, queue_fd)
        if (type(retired) is not tuple or len(retired) != 2 or
                type(retired[0]) is not str or not DIGEST.fullmatch(retired[0]) or
                retired[1] != idle or type(idle) is not tuple or len(idle) != 2):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_RETIREMENT_CHANGED")
        tree = _release_hash(COMMON_ACTIVE, 0)
        if tree != pin["retired_tree_sha256"]:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_TREE_CHANGED")
        kernel = _empty_kernel(old / "release")
        if (kernel not in ("native-kernel-absent","native-managed-kernel-empty") or
                _empty_kernel(new / "release") != kernel):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_KERNEL_CHANGED")
        wan = _native_wan_locked(config_fd)
        if (type(wan) is not str or not wan or
                _sealed_candidate_wan(before, parent=WORK, owner_uid=0,
                    config_fd=config_fd, inert=False) != wan):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_WAN_CHANGED")
        if (read_pristine() != before or
                _secure_bytes(new / "candidate.xml", 16777216, 0) != xml or
                transferred_saved_config_fd4(xml, config_fd) != config or
                _release_hash(COMMON_ACTIVE, 0) != tree or store.read() != before):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_EVIDENCE_CHANGED")
        return config, retired, idle, tree, kernel, wan

    first = observe()
    if observe() != first:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_START_PREIMAGE_CHANGED")
    _, retired, idle, tree, kernel, wan = first
    preimage = QuiescentPreimage(
        operation, before["manifest"]["root_sha256"], before["previous"]["id"],
        tree, config_digest, config_digest, wan, "auto-remove-cold-stopped", kernel,
        "original-auto-remove-cold-epoch-retired",
        retired_ready_sha256=retired[0], idle_producer=idle)
    if (activating or failed) and _auto_remove_cold_preimage(before) != preimage:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_DURABLE_PREIMAGE_CHANGED")
    return before,preimage


def _native_begin_auto_remove_cold_start_locked(operation: str, config_digest: str,
                                               *, config_fd: int, queue_fd: int) -> tuple:
    """Original single WAL writer; no launch or ordinary transition."""
    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_COLD_ACTIVATING,
        _validate_record, _auto_remove_cold_preimage)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    def observe(activating=False):
        return _native_auto_remove_cold_start_preimage_locked(operation,config_digest,
            config_fd=config_fd,queue_fd=queue_fd,activating=activating)
    if type(actual) is dict and actual["phase"] == AUTO_REMOVE_COLD_ACTIVATING:
        if actual["auto_remove_cold_activation"].get("launch_claimed") is True:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ATTEMPT_ALREADY_CLAIMED")
        result = observe(True)
        if result[0] != actual or store.read() != actual:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ACTIVATING_RACED")
        return result
    before,preimage = observe()
    if actual != before:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_PREPARED_RACED")
    result = {**before,"phase":AUTO_REMOVE_COLD_ACTIVATING,
        "auto_remove_cold_activation":{"wan":preimage.verified_wan_device,
            "kernel":preimage.kernel_state,"retired_ready_sha256":preimage.retired_ready_sha256,
            "idle_producer":[list(row) for row in preimage.idle_producer]}}
    _validate_record(result)
    if (_auto_remove_cold_preimage(result) != preimage or
            observe() != (before,preimage) or store.read() != before):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ACTIVATING_PREIMAGE_RACED")
    require_lifecycle_lock()
    if store._persist_record(result) != result or store.read() != result:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ACTIVATING_WRITE_UNCERTAIN")
    if observe(True) != (result,preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ACTIVATING_READBACK_CHANGED")
    return result,preimage


def _native_claim_auto_remove_cold_start_locked(operation: str, config_digest: str, wan: str,
                                               *, config_fd: int, queue_fd: int) -> tuple:
    """Consume one attempt under original locks; uncertainty forbids replay."""
    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_COLD_ACTIVATING,
        _validate_record, _auto_remove_cold_preimage)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if (type(actual) is not dict or actual["phase"] != AUTO_REMOVE_COLD_ACTIVATING or
            actual["auto_remove_cold_activation"].get("launch_claimed") is True):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ATTEMPT_ALREADY_CLAIMED")
    def observe():
        return _native_auto_remove_cold_start_preimage_locked(operation,config_digest,
            config_fd=config_fd,queue_fd=queue_fd,activating=True)
    before,preimage = observe()
    if (before != actual or type(wan) is not str or wan != preimage.verified_wan_device):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ATTEMPT_SCOPE")
    result = {**before,"auto_remove_cold_activation":{
        **before["auto_remove_cold_activation"],"launch_claimed":True}}
    _validate_record(result)
    if (_auto_remove_cold_preimage(result) != preimage or
            observe() != (before,preimage) or store.read() != before):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ATTEMPT_RACED")
    require_lifecycle_lock()
    if store._persist_record(result) != result or store.read() != result:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ATTEMPT_WRITE_UNCERTAIN")
    if observe() != (result,preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_ATTEMPT_READBACK_CHANGED")
    return result,preimage


def _native_auto_remove_recovery_start_preimage_locked(operation: str, config_digest: str,
                                                      *, config_fd: int, queue_fd: int,
                                                      activating: bool = False) -> tuple:
    """Private, nonauthorizing S11 preimage for a bound Remove recovery.

    The original two-epoch attester runs under the already inherited FD3/FD4.
    The actual fresh WAL remains authority; the historical trial is not a
    committed owner. Do not advance, install, create an epoch or call Start.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import _secure_bytes
    from neutral_shared_apply_source_gate import transferred_saved_config_fd4
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, native_install_auto_remove_restore_locked,
        _empty_kernel, _zero_processes, CHILD_PID, MONITOR_PID, DAEMON_PID,
        _sealed_candidate_wan)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_operation import (
        SharedApplyOperation, OP_ID, DIGEST, native_read_auto_remove_recovery_prepared,
        _config_observation_witness, _attest_auto_remove_returned_history,
        AUTO_REMOVE_RECOVERY_ACTIVATING, _native_read_auto_remove_recovery_pristine,
        _auto_remove_recovery_preimage)
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or type(activating) is not bool):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    def read_pristine():
        if activating:
            return _native_read_auto_remove_recovery_pristine(operation, phase=AUTO_REMOVE_RECOVERY_ACTIVATING)
        return native_read_auto_remove_recovery_prepared(operation)

    before = read_pristine()
    if (before["detail"]["base"] != config_digest or
            before["detail"]["candidate"] != config_digest or
            before.get("manifest", {}).get("schema") != 2 or store.read() != before):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_BOUND_REQUIRED")
    history = before["auto_remove_recovery"]["restored_record"]
    marker = history["auto_remove_restore"]
    trial = history["detail"]["id"]
    old, new = WORK / before["previous"]["id"], WORK / operation

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if read_pristine() != before:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_WAL_CHANGED")
        trial_seal = verify_seal(WORK / trial, owner=0)
        witness = _config_observation_witness(history["detail"],
            trial_seal["sha256"]["plan.json"], config_digest)
        xml = _secure_bytes(new / "candidate.xml", 16777216, 0)
        # Keep the exact saved-byte contract of the detached recovery build
        # and S10 bind. Do not silently extend Boot metadata tolerance here.
        try:
            config = transferred_saved_config_fd4(xml, config_fd)
        except (OSError, ValueError) as error:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_CONFIG_CHANGED") from error
        if config[0] != xml:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_CONFIG_CHANGED")
        receipt = native_install_auto_remove_restore_locked(trial, witness,
            config_fd=config_fd, queue_fd=queue_fd, verify_only=True)
        if receipt != {"result": "resources-qualified", "id": trial}:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_HISTORY_CHANGED")
        resource = _attest_auto_remove_returned_history(before, history)
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        kernel = _empty_kernel(old / "release")
        if _empty_kernel(new / "release") != kernel:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_KERNEL_CHANGED")
        wan = _native_wan_locked(config_fd)
        if (type(wan) is not str or not wan or
                _sealed_candidate_wan(before, parent=WORK, owner_uid=0,
                    config_fd=config_fd, inert=False) != wan):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_WAN_CHANGED")
        if (read_pristine() != before or
                verify_seal(WORK / trial, owner=0) != trial_seal or
                _secure_bytes(new / "candidate.xml", 16777216, 0) != xml or
                transferred_saved_config_fd4(xml, config_fd) != config or
                store.read() != before):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_EVIDENCE_CHANGED")
        return config, trial_seal, resource, kernel, wan

    first = observe()
    if observe() != first:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_START_PREIMAGE_CHANGED")
    # Use the S11 immutable receipt shape, but keep a dedicated stopped
    # state and retirement tag: ordinary S11 must not accept this proof.
    preimage = QuiescentPreimage(
        operation, before["manifest"]["root_sha256"], before["previous"]["id"],
        marker["restored_tree_sha256"], config_digest, config_digest, first[4],
        "auto-remove-recovery-stopped", first[3], "original-auto-remove-two-epochs-retired",
        retired_ready_sha256=marker["previous_ready_sha256"],
        idle_producer=tuple(tuple(row) for row in marker["idle_producer"]))
    if activating and _auto_remove_recovery_preimage(before) != preimage:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_DURABLE_PREIMAGE_CHANGED")
    return before, preimage


def _native_begin_auto_remove_recovery_start_locked(operation: str, config_digest: str,
                                                    *, config_fd: int, queue_fd: int) -> tuple:
    """Persist only the dedicated original-WAL activation intent.

    Reentry is read-only and allowed only while the whole restored image
    remains pristine. No physical actuator or ordinary NEXT route is enabled.
    Lost post-write evidence leaves ACTIVATING, never a terminal owner.
    """
    from shared_apply_operation import (
        SharedApplyOperation, AUTO_REMOVE_RECOVERY_ACTIVATING,
        _auto_remove_recovery_preimage, _validate_record)
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if type(actual) is dict and actual["phase"] == AUTO_REMOVE_RECOVERY_ACTIVATING:
        if "launch_claimed" in actual["auto_remove_recovery"]["activation"]:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ATTEMPT_ALREADY_CLAIMED")
        result = _native_auto_remove_recovery_start_preimage_locked(
            operation, config_digest, config_fd=config_fd, queue_fd=queue_fd, activating=True)
        if result[0] != actual or store.read() != actual:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ACTIVATING_RACED")
        return result

    def observe():
        return _native_auto_remove_recovery_start_preimage_locked(
            operation, config_digest, config_fd=config_fd, queue_fd=queue_fd)

    before, preimage = observe()
    if actual != before:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_PREPARED_RACED")
    marker = before["auto_remove_recovery"]
    result = {**before, "phase": AUTO_REMOVE_RECOVERY_ACTIVATING,
        "auto_remove_recovery": {**marker, "activation": {
            "wan": preimage.verified_wan_device, "kernel": preimage.kernel_state}}}
    _validate_record(result)
    if _auto_remove_recovery_preimage(result) != preimage:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ACTIVATING_PIN_CHANGED")
    verify_original_operation_pins(record=result, parent=WORK, owner_uid=0)
    if observe() != (before, preimage) or store.read() != before:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ACTIVATING_PREIMAGE_RACED")
    require_lifecycle_lock()
    if store._persist_record(result) != result or store.read() != result:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ACTIVATING_WRITE_UNCERTAIN")
    if _native_auto_remove_recovery_start_preimage_locked(
            operation, config_digest, config_fd=config_fd, queue_fd=queue_fd,
            activating=True) != (result, preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ACTIVATING_READBACK_CHANGED")
    return result, preimage


def _native_claim_auto_remove_recovery_start_locked(operation: str, config_digest: str, wan: str,
                                                     *, config_fd: int, queue_fd: int) -> tuple:
    """Consume the single original physical attempt before releasing FD4.

    Only the original joined shell guard may eventually use this claim.
    It cannot be replayed, even if an interrupted or failed attempt leaves
    a pristine physical image. No actuator is invoked here.
    """
    from shared_apply_operation import (
        SharedApplyOperation, AUTO_REMOVE_RECOVERY_ACTIVATING,
        _validate_record, _auto_remove_recovery_preimage)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if (type(actual) is not dict or actual["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATING or
            "launch_claimed" in actual["auto_remove_recovery"]["activation"]):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ATTEMPT_ALREADY_CLAIMED")
    def observe():
        return _native_auto_remove_recovery_start_preimage_locked(
            operation,config_digest,config_fd=config_fd,queue_fd=queue_fd,activating=True)
    before, preimage = observe()
    if (before != actual or type(wan) is not str or wan != preimage.verified_wan_device or
            "launch_claimed" in before["auto_remove_recovery"]["activation"]):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ATTEMPT_SCOPE")
    marker = before["auto_remove_recovery"]
    result = {**before,"auto_remove_recovery":{**marker,
        "activation":{**marker["activation"],"launch_claimed":True}}}
    _validate_record(result)
    if (_auto_remove_recovery_preimage(result) != preimage or
            observe() != (before,preimage) or store.read() != before):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ATTEMPT_RACED")
    require_lifecycle_lock()
    if store._persist_record(result) != result or store.read() != result:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ATTEMPT_WRITE_UNCERTAIN")
    if observe() != (result,preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_ATTEMPT_READBACK_CHANGED")
    return result,preimage


def _native_auto_remove_cold_failed_launch_locked(record: dict, preimage, *,
                                                   config_fd: int, queue_fd: int) -> dict:
    """Only a joined explicit failure with exact drained STOPPED preimage.

    Preserve the consumed claim and resource correlation. Never grant a
    repeat physical attempt, promote the old owner, or finish resources.
    """
    from shared_apply_operation import (SharedApplyOperation, AUTO_REMOVE_COLD_ACTIVATING,
        AUTO_REMOVE_COLD_FAILED, _auto_remove_cold_preimage,
        _native_read_auto_remove_recovery_handoff_fd9, _validate_record)
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present, _reject_cold_recovery_residue
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import native_discard_linked_zero_cut_locked
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if type(config_fd) is not int or config_fd != 4 or type(queue_fd) is not int or queue_fd != 3:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_FAILURE_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or record.get("phase") != AUTO_REMOVE_COLD_ACTIVATING or
            record["auto_remove_cold_activation"].get("launch_claimed") is not True or
            store.read() != record or _auto_remove_cold_preimage(record) != preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_FAILURE_SCOPE")
    detail = record["detail"]
    def lineage():
        return _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=detail["candidate"],config_fd=config_fd,cold_prepared=True)
    first = lineage()
    if first[0] != record or "auto_remove_cold_handoff" in first[2]["journal"]:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_FAILURE_LINEAGE")
    if _present(EPOCH_ROOT/detail["id"]):
        native_discard_linked_zero_cut_locked(record,preimage,config_fd=config_fd,queue_fd=queue_fd)
    def observe(expected, *, failed=False):
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        current = lineage()
        if (current != (expected,*first[1:]) or
                _native_auto_remove_cold_start_preimage_locked(detail["id"],detail["candidate"],
                    config_fd=config_fd,queue_fd=queue_fd,
                    **({"failed":True} if failed else {"activating":True})) != (expected,preimage) or
                store.read() != expected or lineage() != current):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_FAILURE_PREIMAGE_CHANGED")
    observe(record)
    result = {**record,"phase":AUTO_REMOVE_COLD_FAILED}
    _validate_record(result)
    os.fsync(config_fd)
    observe(record)
    if store._persist_record(result) != result or store.read() != result:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_FAILURE_WRITE_UNCERTAIN")
    observe(result,failed=True)
    return result


def _native_execute_auto_remove_cold_start_locked(operation: str, config_digest: str, *,
                                                       config_fd: int, queue_fd: int) -> tuple:
    """Join the one original actuator; return only a private ACTIVATED proof.

    The shell guard consumes the claim under borrowed FD9/FD3/FD4.
    A malformed, missing or timed-out receipt never authorizes cleanup.
    Only an exact joined failure permits drained zero-cut recovery; no
    receipt authorizes replay, RESTORED, resource completion or ordinary Start.
    The original resource coordinator is not admitted until epoch/terminal
    reconciliation and failed-attempt recovery are complete.
    """
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, StagedBoundRuntimeReceipt, SCRIPT)
    from shared_apply_operation import (
        SharedApplyOperation, AUTO_REMOVE_COLD_PREPARED, AUTO_REMOVE_COLD_ACTIVATING,
        AUTO_REMOVE_COLD_ACTIVATED, _auto_remove_cold_preimage)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(actual) is not dict or actual["phase"] not in (
                AUTO_REMOVE_COLD_PREPARED,AUTO_REMOVE_COLD_ACTIVATING) or
            actual["detail"]["id"] != operation or actual["detail"]["candidate"] != config_digest or
            "launch_claimed" in actual.get("auto_remove_cold_activation",{})):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_EXECUTE_SCOPE")
    record, preimage = _native_begin_auto_remove_cold_start_locked(
        operation,config_digest,config_fd=config_fd,queue_fd=queue_fd)
    if (record["phase"] != AUTO_REMOVE_COLD_ACTIVATING or
            "launch_claimed" in record["auto_remove_cold_activation"] or
            _auto_remove_cold_preimage(record) != preimage or
            store.read() != record):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_EXECUTE_SCOPE")
    if _native_auto_remove_cold_start_preimage_locked(
            operation,config_digest,config_fd=config_fd,queue_fd=queue_fd,
            activating=True) != (record,preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_EXECUTE_PREIMAGE_CHANGED")
    claimed = {**record,"auto_remove_cold_activation":{
        **record["auto_remove_cold_activation"],"launch_claimed":True}}
    command = ("/bin/sh",str(SCRIPT/"zapret_service.sh"),
        "shared-apply-auto-remove-cold-physical",operation,config_digest,
        preimage.verified_wan_device,"--inherited-queue")
    reply = _run_bound_restore_joined(command,pass_fds=(9,config_fd,queue_fd),
        budget=120,capture_output=True)
    if reply.returncode == 70 and store.read() == claimed and (
            re.fullmatch(rb"saved-start-physical=failed:D16:(1|70):(no-live-pid|stability-unverified)\n",reply.stdout) or
            re.fullmatch(rb"saved-start-physical=failed:D17:1:rule-add-rejected\n",reply.stdout) or
            reply.stdout == b"saved-start-physical=failed\n"):
        _native_auto_remove_cold_failed_launch_locked(claimed,preimage,
            config_fd=config_fd,queue_fd=queue_fd)
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_FAILED_RETAINED")
    if (reply.returncode != 0 or reply.stdout != b"saved-start-physical=activated\n" or
            store.read() != claimed):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_PHYSICAL_OUTCOME_PENDING")
    result, receipt = store._record_native_auto_remove_cold_activated(claimed,
        preimage=preimage,config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
    if (type(result) is not dict or result["phase"] != AUTO_REMOVE_COLD_ACTIVATED or
            _auto_remove_cold_preimage(result) != preimage or
            store.read() != result or type(receipt) is not StagedBoundRuntimeReceipt or
            result != {**claimed,"phase":AUTO_REMOVE_COLD_ACTIVATED,
                "auto_remove_cold_staged":result["auto_remove_cold_staged"]} or
            receipt.pretraffic_sha256 != result["auto_remove_cold_staged"]["pretraffic_sha256"] or
            receipt.release_sha256 != result["auto_remove_cold_staged"]["release_sha256"]):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_COLD_EXECUTE_READBACK_CHANGED")
    return result,receipt


def _native_execute_auto_remove_recovery_start_locked(operation: str, config_digest: str, *,
                                                       config_fd: int, queue_fd: int) -> tuple:
    """Join the one original actuator; return only a private ACTIVATED proof.

    The shell guard consumes the claim under borrowed FD9/FD3/FD4.
    A nonzero, malformed, missing or timed-out receipt never authorizes
    replay, cleanup, RESTORED, resource completion, or ordinary Start.
    The original resource coordinator is not admitted until epoch/terminal
    reconciliation and failed-attempt recovery are complete.
    """
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, StagedBoundRuntimeReceipt, SCRIPT)
    from shared_apply_operation import (
        SharedApplyOperation, AUTO_REMOVE_RECOVERY_PREPARED, AUTO_REMOVE_RECOVERY_ACTIVATING,
        AUTO_REMOVE_RECOVERY_ACTIVATED, _auto_remove_recovery_preimage)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(actual) is not dict or actual["phase"] not in (
                AUTO_REMOVE_RECOVERY_PREPARED,AUTO_REMOVE_RECOVERY_ACTIVATING) or
            actual["detail"]["id"] != operation or actual["detail"]["candidate"] != config_digest or
            "launch_claimed" in actual["auto_remove_recovery"].get("activation",{})):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_EXECUTE_SCOPE")
    record, preimage = _native_begin_auto_remove_recovery_start_locked(
        operation,config_digest,config_fd=config_fd,queue_fd=queue_fd)
    if (record["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATING or
            "launch_claimed" in record["auto_remove_recovery"]["activation"] or
            _auto_remove_recovery_preimage(record) != preimage or
            store.read() != record):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_EXECUTE_SCOPE")
    if _native_auto_remove_recovery_start_preimage_locked(
            operation,config_digest,config_fd=config_fd,queue_fd=queue_fd,
            activating=True) != (record,preimage):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_EXECUTE_PREIMAGE_CHANGED")
    marker = record["auto_remove_recovery"]
    claimed = {**record,"auto_remove_recovery":{**marker,
        "activation":{**marker["activation"],"launch_claimed":True}}}
    command = ("/bin/sh",str(SCRIPT/"zapret_service.sh"),
        "shared-apply-auto-remove-recovery-physical",operation,config_digest,
        preimage.verified_wan_device,"--inherited-queue")
    reply = _run_bound_restore_joined(command,pass_fds=(9,config_fd,queue_fd),
        budget=120,capture_output=True)
    if (reply.returncode != 0 or reply.stdout != b"saved-start-physical=activated\n" or
            store.read() != claimed):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_PHYSICAL_OUTCOME_PENDING")
    result, receipt = store._record_native_auto_remove_recovery_activated(claimed,
        preimage=preimage,config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
    if (type(result) is not dict or result["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATED or
            _auto_remove_recovery_preimage(result) != preimage or
            store.read() != result or type(receipt) is not StagedBoundRuntimeReceipt or
            result != {**claimed,"phase":AUTO_REMOVE_RECOVERY_ACTIVATED,
                "auto_remove_recovery":{**claimed["auto_remove_recovery"],
                    "staged":result["auto_remove_recovery"]["staged"]}} or
            receipt.pretraffic_sha256 != result["auto_remove_recovery"]["staged"]["pretraffic_sha256"] or
            receipt.release_sha256 != result["auto_remove_recovery"]["staged"]["release_sha256"]):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_EXECUTE_READBACK_CHANGED")
    return result,receipt


def native_dispatch_auto_remove_recovery_fd9(old_id: str, page: str, candidate: str) -> str:
    """Select the original resource rollback owner before generic recovery.

    NOT_APPLICABLE is reserved for the legacy/inert family without any
    Auto obligation. The bound Auto path never falls through to that
    family's Stop, reverse rename or previous-ID Start.
    """
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined, SCRIPT
    from shared_apply_operation import (SharedApplyOperation, DEFAULT_ROOT, OP_ID, DIGEST,
        AUTO_REMOVE_RESTORE_PHASES, AUTO_REMOVE_RECOVERY_PHASES, AUTO_REMOVE_COLD_PHASES,
        AUTO_REMOVE_RESTORING, native_attest_auto_remove_rollback,
        native_begin_auto_remove_retired_restore,committed_owner,committed_manifest,
        _auto_remove_early_restored,_native_early_auto_remove_stopped_fd9,_remove_trial_binding)
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") == "1" or
            type(old_id) is not str or not OP_ID.fullmatch(old_id) or
            page not in ("strategies","voice") or
            type(candidate) is not str or not DIGEST.fullmatch(candidate)):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_SCOPE")
    require_lifecycle_lock()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (attest_remove_rollback_resources,
        attest_auto_remove_returned_resources, _load_journal, _safe_state,
        _pin_auto_remove_early_base,_return_auto_remove_inodes)
    root = Path("/usr/local/etc/zapret2")
    state = Path("/var/db/zapret2-restyle/extra-resources")
    old = {"id":old_id,"page":page,"candidate":candidate}
    store = SharedApplyOperation(owner=0)
    record = store.read()
    _safe_state(state)
    journal = _load_journal(state/"transaction")
    obligation = bool({"auto_remove_handoff","auto_remove_cold_successor",
        "auto_remove_cold_handoff","auto_remove_cold_failures","auto_remove_cold_completed"} & journal.keys())
    early = "auto_remove_early_base" in journal
    if (store.root != DEFAULT_ROOT or store.owner != 0 or type(record) is not dict or
            journal.get("native_owner") not in (None,old) or store.read()!=record):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_OWNER")
    phase = record["phase"]
    selected = phase in (AUTO_REMOVE_RESTORE_PHASES | AUTO_REMOVE_RECOVERY_PHASES | AUTO_REMOVE_COLD_PHASES)
    auto = record.get("manifest",{}).get("schema") == 2 or record.get("previous_manifest",{}).get("schema") == 2
    if journal.get("phase")=="committing":
        return _native_dispatch_auto_remove_forward_fd9(old,record,journal,auto=auto)
    if not (obligation or early or selected or auto):
        if "trial_binding" in journal or journal.get("rollback_intent") is True:
            witness = attest_remove_rollback_resources(root,state)
            if witness["owner"]!=old or witness["journal"]!=journal or store.read()!=record:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_OWNER")
        return "NOT_APPLICABLE"
    if page != "strategies":
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_PAGE")
    if not (obligation or selected) and (early or phase in ("prepared","activating","restored") or
            (phase=="committed" and record["detail"]["id"]==old_id)):
        # PREPARED and pristine ACTIVATING are closed by the existing
        # rollback-only checkpoint, under original P2a then PHP Config.
        if phase in ("prepared","activating"):
            if early:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_PENDING_BASE")
            from auto_detect_post_drop import _original_epoch_queue
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT,EPOCH_ROOT
            args = {"_unbound":True} if "manifest" not in record else {}
            witness = native_attest_auto_remove_rollback(record,**args)
            if witness["owner"]!=old or witness["journal"]!=journal:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_PRISTINE_OWNER")
            queue,receipts = _original_epoch_queue()
            if queue.root!=PRODUCER_ROOT or queue.uid!=0 or receipts.root!=EPOCH_ROOT:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_PRISTINE_QUEUE")
            trial = record["detail"]["id"]
            expected = {**record,"phase":"restored"}
            with queue.exclusive(existing_only=True):
                if queue.locked_fd!=3 or store.read()!=record or native_attest_auto_remove_rollback(record,**args)!=witness:
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_PRISTINE_CHANGED")
                reply = _run_bound_restore_joined(("/usr/local/bin/php",
                    "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
                    "auto-remove-pristine-rollback",trial,"strategies","--queue-fd=3"),
                    pass_fds=(9,3),budget=180,capture_output=True)
                if (reply.returncode!=0 or reply.stdout!=(json.dumps(
                        {"result":"restored","id":trial},separators=(",",":"))+"\n").encode() or
                        store.read()!=expected or native_attest_auto_remove_rollback(expected,**args)!=witness):
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_PRISTINE_RECEIPT")
            record = expected
        if record["phase"]=="restored" and not _auto_remove_early_restored(record):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_RESTORED_SCOPE")
        owner = committed_owner(record)
        if (owner is None or {key:owner[key] for key in old}!=old or
                committed_manifest(record).get("schema")!=2):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_OWNER")
        if early and journal["auto_remove_early_base"]["record"]!=record:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_BASE_CHANGED")
        original = attest_remove_rollback_resources(root,state,**({} if early else {"_early":True}))
        if original["journal"]!=journal or original["owner"]!=old:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_RESOURCE_OWNER")
        from neutral_schema3_quiescent_preimage import EPOCH_ROOT,_present,_reject_cold_recovery_residue
        from voice_live_inspect import COMMON_ACTIVE
        trial = journal.get("trial_binding")
        def pristine_trial():
            _reject_cold_recovery_residue(COMMON_ACTIVE)
            if trial is not None:
                _remove_trial_binding(journal,trial["owner"],bound=True,
                    manifest=record.get("manifest") if record["phase"]=="restored" else None,native=True)
                ident=trial["owner"]["id"]
                name=COMMON_ACTIVE.name
                if any(_present(path) for path in (EPOCH_ROOT/ident,
                    COMMON_ACTIVE.parent/f".{name}.stage.{ident}",
                    COMMON_ACTIVE.parent/f".{name}.old.{ident}",
                    COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{ident}")):
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_TRIAL_RESIDUE")
        pristine_trial()
        stopped = _native_early_auto_remove_stopped_fd9(record,config_digest=candidate)
        def attest_early():
            require_lifecycle_lock()
            pristine_trial()
            return store.read()==record and _native_early_auto_remove_stopped_fd9(record,config_digest=candidate)==stopped
        witness = _pin_auto_remove_early_base(root,state,record=record,attest=attest_early)
        if witness["owner"]!=old or not attest_early():
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_PIN_CHANGED")
        returned = _return_auto_remove_inodes(root,state,witness,attest=attest_early)
        if (set(returned["locations"].values())!={"live"} or
                attest_auto_remove_returned_resources(root,state)!=returned or not attest_early()):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_RETURN_CHANGED")
        return native_resume_auto_remove_selected_fd9(old_id,candidate)
    attest = attest_auto_remove_returned_resources if obligation else attest_remove_rollback_resources
    witness = attest(root,state)
    if (witness["owner"] != old or witness["journal"] != journal or journal.get("phase") != "restarting" or
            journal.get("rollback_intent") is not True or store.read() != record or
            attest(root,state) != witness or _load_journal(state/"transaction") != journal):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_OWNER")
    if not (obligation or selected):
        # Only the exact committed Auto trial may enter the original
        # retirement and tree-restoration path. Other cuts retain evidence.
        if phase != "committed" or record["detail"]["id"] == old_id:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_INITIAL_CUT")
        if (native_attest_auto_remove_rollback(record,committed_stop=True) != witness or
                set(witness["locations"].values()) != {"quarantine"}):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_TRIAL_CHANGED")
        trial = record["detail"]["id"]
        reply = _run_bound_restore_joined(("/bin/sh",str(SCRIPT/"zapret_service.sh"),
            "extra-resources-native-retire-auto-trial",trial),pass_fds=(9,),
            budget=180,capture_output=True)
        retired = store.read()
        if (reply.returncode != 0 or reply.stdout != ("native-auto-remove-retired="+trial+"\n").encode() or
                retired != {k:v for k,v in record.items() if k!="stop_cleanup"} or
                native_attest_auto_remove_rollback(retired,committed_stop=True) != witness):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_RETIRE_CHANGED")
        pending = native_begin_auto_remove_retired_restore(trial)
        if (pending["phase"] != AUTO_REMOVE_RESTORING or
                {k:v for k,v in pending.items() if k not in ("phase","auto_remove_restore")} !=
                {k:v for k,v in retired.items() if k!="phase"} or store.read() != pending):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_CHECKPOINT_CHANGED")
    return native_resume_auto_remove_selected_fd9(old_id,candidate)


def _native_dispatch_auto_remove_forward_fd9(old: dict,record: dict,journal: dict,*,auto: bool) -> str:
    """Finish irreversible Remove through the existing cold successor path.

    A running original trial uses the existing forward finalizer. A stopped
    one pins its actual committed WAL before original P1/ACK and cold Start.
    Once pinned, never fall back to ordinary Start or resource rollback.
    """
    from shared_apply_operation import (SharedApplyOperation,
        native_verify_remove_committed_binding,_auto_remove_forward_origin,
        _native_read_auto_remove_recovery_handoff_fd9)
    from extra_resources_transaction import (attest_auto_remove_forward_resources,
        _pin_auto_remove_forward_base)
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (_empty_kernel,_zero_processes,
        _sealed_candidate_wan,CHILD_PID,MONITOR_PID,DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_preflight,_qualified_config,_native_wan
    from auto_detect_owner import attest_learning_stopped_generation
    from auto_detect_epoch_receipts import EpochReceipts
    from shared_apply_seal import WORK
    from voice_live_inspect import examine_shared
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    if journal.get("native_owner")!=old or "rollback_intent" in journal:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_OWNER")
    if not auto and "auto_remove_forward_base" not in journal:
        return "NOT_APPLICABLE"
    if old["page"]!="strategies":
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_PAGE")
    root,state=Path("/usr/local/etc/zapret2"),Path("/var/db/zapret2-restyle/extra-resources")
    store=SharedApplyOperation(owner=0)
    if "auto_remove_forward_base" in journal:
        witness=attest_auto_remove_forward_resources(root,state)
        if witness["journal"]!=journal or witness["owner"]!=old or store.read()!=record:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_CHANGED")
    else:
        witness=attest_auto_remove_forward_resources(root,state,initial=True)
        binding=journal["trial_binding"]
        ident=binding["owner"]["id"]
        native_verify_remove_committed_binding(ident,binding["seal_sha256"])
        if (witness["journal"]!=journal or witness["owner"]!=old or store.read()!=record or
                record.get("manifest",{}).get("schema")!=2):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_BASE")
        status=examine_shared(record)
        if (type(status) is not dict or status.get("source")!="native-common" or
                status.get("config_digest")!=old["candidate"] or status.get("state") not in ("ready","stopped") or
                store.read()!=record or attest_auto_remove_forward_resources(root,state,initial=True)!=witness):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_STATE")
        if status["state"]=="ready":
            from shared_apply_operation import native_bound_start_preflight
            if native_bound_start_preflight(ident,"strategies")!="running" or store.read()!=record:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_RUNNING")
            return "NOT_APPLICABLE"
        # This is read-only pre-retirement proof; no READY archive is
        # presumed on reboot. The original retirement worker owns P1/ACK.
        def observe():
            require_lifecycle_lock()
            native_verify_remove_committed_binding(ident,binding["seal_sha256"])
            verify_original_operation_pins(record=record,parent=WORK,owner_uid=0)
            config=_native_preflight(ident,"strategies")
            _qualified_config(config,record["detail"],True)
            wan=_native_wan()
            if _sealed_candidate_wan(record,parent=WORK,owner_uid=0,config_fd=None,inert=False)!=wan:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_WAN")
            _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
            kernel=_empty_kernel(WORK/ident/"release")
            proof=attest_learning_stopped_generation()
            if (proof.generation!=ident or proof.operation_id!=ident or
                    proof.owner_candidate_sha256!=old["candidate"] or
                    kernel not in ("native-kernel-absent","native-managed-kernel-empty")):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_STOPPED")
            epoch=EpochReceipts(owner_uid=0).verify_learning_stopped_epoch(proof,workspace=WORK/ident)
            if (epoch["generation"]!=ident or attest_learning_stopped_generation()!=proof or
                    _native_preflight(ident,"strategies")!=config or _native_wan()!=wan or store.read()!=record):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_EPOCH")
            return proof,epoch,config,wan,kernel
        first=observe()
        pinned=_pin_auto_remove_forward_base(root,state,record=record,attest=lambda:observe()==first)
        if (pinned["owner"]!=old or store.read()!=record or
                _native_read_auto_remove_recovery_handoff_fd9(config_digest=old["candidate"],
                    cold_prepared=True,cold_terminal=True)!=(record,record,pinned)):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_PIN")
    if native_resume_auto_remove_selected_fd9(old["id"],old["candidate"])!="REMOVED":
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FORWARD_RECEIPT")
    return "REMOVED"


def native_resume_auto_remove_selected_fd9(old_id: str, candidate: str) -> str:
    """Original FD9-side continuation, starting from the durable restore cut.

    Bind a selected generation before borrowing P2a/Config. A detached
    builder is used only while no successor has been durably selected.
    Claimed, FAILED, and terminal-cold handling must not fall through
    to a generic old-owner Start.
    """
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined, SCRIPT, PRODUCER_ROOT, EPOCH_ROOT
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_shared_apply_source_gate import (native_bind_auto_remove_recovery_prepared_fd9,
        native_bind_auto_remove_cold_prepared_fd9)
    from shared_apply_operation import (SharedApplyOperation, DEFAULT_ROOT, OP_ID, DIGEST,
        AUTO_REMOVE_RESTORING, AUTO_REMOVE_TREE_RESTORED, AUTO_REMOVE_RECOVERY_PREPARED,
        AUTO_REMOVE_RECOVERY_ACTIVATING, AUTO_REMOVE_RECOVERY_ACTIVATED,
        AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING, AUTO_REMOVE_COLD_PREPARED,
        AUTO_REMOVE_COLD_ACTIVATING, AUTO_REMOVE_COLD_ACTIVATED, AUTO_REMOVE_COLD_EPOCH_FINALIZING,
        _attest_auto_remove_returned_history, native_attest_auto_remove_rollback,
        native_bound_auto_remove_recovery_record_prepared,
        _native_read_auto_remove_recovery_handoff_fd9, _native_record_auto_remove_cold_prepared_fd9,
        _auto_remove_recovery_terminal, _auto_remove_cold_terminal,
        _native_retire_auto_remove_recovery_cold_fd9, _native_pin_auto_remove_cold_successor_fd9,
        AUTO_REMOVE_COLD_FAILED, _auto_remove_cold_prepared_projection,
        _auto_remove_cold_base_chain,committed_owner)
    from voice_live_inspect import examine_shared
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") == "1" or
            type(old_id) is not str or not OP_ID.fullmatch(old_id) or
            type(candidate) is not str or not DIGEST.fullmatch(candidate)):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_SCOPE")
    require_lifecycle_lock()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_auto_remove_cold_resources
    root = Path("/usr/local/etc/zapret2")
    state = Path("/var/db/zapret2-restyle/extra-resources")
    old = {"id":old_id,"page":"strategies","candidate":candidate}
    store = SharedApplyOperation(owner=0)
    def observe():
        require_lifecycle_lock()
        record = store.read()
        if (store.root != DEFAULT_ROOT or store.owner != 0 or type(record) is not dict or
                record["detail"]["page"] != "strategies" or record["detail"]["candidate"] != candidate):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_OWNER")
        return record
    def returned(record):
        witness = attest_auto_remove_cold_resources(root,state)
        if witness["owner"] != old or observe() != record:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RESOURCES")
        return witness
    def call(action,ident,budget):
        reply = _run_bound_restore_joined(("/bin/sh",str(SCRIPT/"zapret_service.sh"),
            action,ident),pass_fds=(9,),budget=budget,capture_output=True)
        if reply.returncode != 0:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_JOIN_UNCERTAIN")
        return reply.stdout
    record = observe()
    forward = False
    if record["phase"] in (AUTO_REMOVE_RESTORING,AUTO_REMOVE_TREE_RESTORED):
        trial = record["detail"]["id"]
        witness = native_attest_auto_remove_rollback(record,restore_checkpoint=True)
        if witness["owner"] != old or observe() != record:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_HISTORY")
        # TREE_RESTORED is written before reverse inode return. A cut
        # after that fsync or any individual rename is still recoverable.
        # The same guarded worker resumes only the unfinished inode return.
        expected = {**record,"phase":AUTO_REMOVE_TREE_RESTORED}
        if native_auto_remove_restore_tree_original_fd9(trial) != {"result":"resources-restored","id":trial} or observe() != expected:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_TREE_CHANGED")
        record = expected
        witness = returned(record)
        if _attest_auto_remove_returned_history(record,record) != witness:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_HISTORY_CHANGED")
        output = call("extra-resources-native-build-auto-recovery",trial,180)
        match = re.fullmatch(rb"auto-remove-recovery-sealed=([a-f0-9]{32})\n",output)
        if match is None or observe() != record or returned(record) != witness:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_BUILD_RECEIPT")
        fresh = match[1].decode("ascii")
        if fresh in (old_id,trial):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_BUILD_ID")
        record = native_bound_auto_remove_recovery_record_prepared(trial,fresh)
        if observe() != record or record["phase"] != AUTO_REMOVE_RECOVERY_PREPARED or record["detail"]["id"] != fresh:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_TRANSFER_CHANGED")
    if record["phase"] in ("committed","restored"):
        witness = returned(record)
        journal = witness["journal"]
        forward = "auto_remove_forward_base" in journal
        cold = bool({"auto_remove_cold_handoff","auto_remove_cold_completed","auto_remove_early_base","auto_remove_forward_base"} & journal.keys())
        actual,pending,proof = _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=candidate,**({"cold_prepared":True,"cold_terminal":True} if cold else {}))
        terminal,_ = _auto_remove_cold_base_chain(journal,include_final=True)
        if actual != record or actual != terminal or proof != witness:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_TERMINAL")
        selected = (None if "auto_remove_cold_handoff" in journal else
                    journal.get("auto_remove_cold_successor"))
        if selected is None:
            # Status selects only a candidate route. The retirement
            # worker separately proves STOPPED, exact epoch, Config,
            # WAN, zero processes and empty managed kernel. Never infer
            # STOPPED from a failed running join or a lost receipt.
            status = examine_shared(record)
            if (type(status) is not dict or status.get("source") != "native-common" or
                    status.get("config_digest") != candidate or status.get("state") not in ("ready","stopped") or
                    observe() != record or returned(record) != witness):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_TERMINAL_STATE")
            if status["state"] == "stopped":
                prior = committed_owner(record)["id"]
                retired = _native_retire_auto_remove_recovery_cold_fd9(config_digest=candidate,
                    **({"_cold_terminal":True} if cold else {}))
                if (type(retired) is not dict or set(retired) != {"result","generation","tree_sha256"} or
                        retired["result"] != "retired" or retired["generation"] != prior or
                        type(retired["tree_sha256"]) is not str or not DIGEST.fullmatch(retired["tree_sha256"]) or
                        observe() != record or returned(record) != witness):
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_COLD_RETIRE_CHANGED")
                output = call("extra-resources-native-build-auto-cold",record["detail"]["id"],180)
                match = re.fullmatch(rb"auto-remove-cold-sealed=([a-f0-9]{32})\n",output)
                if match is None or observe() != record or returned(record) != witness:
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_COLD_BUILD_RECEIPT")
                fresh = match[1].decode("ascii")
                _,used = _auto_remove_cold_base_chain(journal,include_final=True)
                if fresh in used:
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_COLD_BUILD_ID")
                selected = _native_pin_auto_remove_cold_successor_fd9(fresh,config_digest=candidate)
                expected = {**witness,"journal":{**journal,"auto_remove_cold_successor":selected}}
                if "auto_remove_cold_handoff" in journal:
                    expected["journal"]["auto_remove_cold_completed"] = [
                        *journal.get("auto_remove_cold_completed",[]),
                        {"handoff":journal["auto_remove_cold_handoff"],
                         "failures":journal.get("auto_remove_cold_failures",[])}]
                    del expected["journal"]["auto_remove_cold_handoff"]
                    expected["journal"].pop("auto_remove_cold_failures",None)
                if (type(selected) is not dict or selected.get("owner") !=
                        {"id":fresh,"page":"strategies","candidate":candidate} or
                        selected.get("retired_tree_sha256") != retired["tree_sha256"] or
                        observe() != record or returned(record) != expected or
                        _native_read_auto_remove_recovery_handoff_fd9(config_digest=candidate,
                            **({"cold_prepared":True,"cold_terminal":True} if cold else {})) !=
                            (record,pending,expected)):
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_COLD_PIN_CHANGED")
        if selected is None and ({"auto_remove_early_base","auto_remove_forward_base"} & journal.keys()) and "auto_remove_cold_handoff" not in journal:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EARLY_START_REQUIRED")
        if selected is not None:
            # The durable pin survives a lost WAL receipt. Never rebuild.
            fresh = selected["owner"]["id"]
            record = _native_record_auto_remove_cold_prepared_fd9(fresh,config_digest=candidate)
            if observe() != record or record["phase"] != AUTO_REMOVE_COLD_PREPARED or record["detail"]["id"] != fresh:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_COLD_TRANSFER_CHANGED")
    if record["phase"] == AUTO_REMOVE_COLD_FAILED:
        failed = record
        witness = returned(failed)
        actual,prior,proof = _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=candidate,cold_prepared=True)
        if actual != failed or proof != witness or "auto_remove_cold_handoff" in witness["journal"]:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_FAILED_LINEAGE")
        journal = witness["journal"]
        history = journal.get("auto_remove_cold_failures",[])
        prior_terminal,used = _auto_remove_cold_base_chain(journal)
        consumed = {old_id,failed["detail"]["id"],*used,*(item["detail"]["id"] for item in history)}
        selected = history and history[-1] == failed
        if selected:
            fresh = journal["auto_remove_cold_successor"]["owner"]["id"]
        else:
            output = call("extra-resources-native-build-auto-cold",failed["detail"]["id"],180)
            match = re.fullmatch(rb"auto-remove-cold-sealed=([a-f0-9]{32})\n",output)
            if match is None or observe() != failed or returned(failed) != witness:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RETRY_BUILD_RECEIPT")
            fresh = match[1].decode("ascii")
        if type(fresh) is not str or not OP_ID.fullmatch(fresh) or fresh in consumed:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RETRY_CONSUMED")
        queue,receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RETRY_QUEUE")
        with queue.exclusive(existing_only=True):
            if (queue.locked_fd != 3 or observe() != failed or returned(failed) != witness or
                    _native_read_auto_remove_recovery_handoff_fd9(config_digest=candidate,cold_prepared=True) !=
                        (failed,prior,witness)):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RETRY_PREIMAGE_CHANGED")
            reply = _run_bound_restore_joined(("/usr/local/bin/php",
                "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
                "auto-remove-cold-retry",fresh,"strategies","--queue-fd=3"),
                pass_fds=(9,3),budget=180,capture_output=True)
            record = observe()
            if (reply.returncode != 0 or reply.stdout !=
                    (json.dumps({"result":"auto-remove-cold-prepared","id":fresh},separators=(",",":"))+"\n").encode() or
                    record["phase"] != AUTO_REMOVE_COLD_PREPARED or record["detail"]["id"] != fresh):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RETRY_RECEIPT")
            current = returned(record)
            pin = current["journal"]["auto_remove_cold_successor"]
            expected = witness if selected else {**witness,"journal":{**journal,
                "auto_remove_cold_successor":pin,"auto_remove_cold_failures":[*history,failed]}}
            if (current != expected or pin["owner"] != {"id":fresh,"page":"strategies","candidate":candidate} or
                    record != _auto_remove_cold_prepared_projection(prior_terminal,pin) or
                    _native_read_auto_remove_recovery_handoff_fd9(config_digest=candidate,cold_prepared=True) !=
                        (record,prior,expected) or observe() != record):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_RETRY_TRANSFER_CHANGED")
    phase = record["phase"]
    recovery = (AUTO_REMOVE_RECOVERY_PREPARED,AUTO_REMOVE_RECOVERY_ACTIVATING,
        AUTO_REMOVE_RECOVERY_ACTIVATED,AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING)
    cold = (AUTO_REMOVE_COLD_PREPARED,AUTO_REMOVE_COLD_ACTIVATING,
        AUTO_REMOVE_COLD_ACTIVATED,AUTO_REMOVE_COLD_EPOCH_FINALIZING)
    if phase in recovery:
        witness = returned(record)
        history = record["auto_remove_recovery"]["restored_record"]
        if _attest_auto_remove_returned_history(record,history) != witness:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_HISTORY_CHANGED")
        if phase == AUTO_REMOVE_RECOVERY_ACTIVATING and "launch_claimed" in record["auto_remove_recovery"]["activation"]:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_CLAIMED")
    elif phase in cold:
        witness = returned(record)
        if _native_read_auto_remove_recovery_handoff_fd9(config_digest=candidate,cold_prepared=True)[0::2] != (record,witness):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_COLD_LINEAGE")
        if phase == AUTO_REMOVE_COLD_ACTIVATING and "launch_claimed" in record["auto_remove_cold_activation"]:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_CLAIMED")
    elif phase != "committed":
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_PHASE")
    ident = record["detail"]["id"]
    if phase in cold:
        forward = "auto_remove_forward_base" in witness["journal"]
    if phase in (AUTO_REMOVE_RECOVERY_PREPARED,AUTO_REMOVE_COLD_PREPARED):
        bind = native_bind_auto_remove_cold_prepared_fd9 if phase in cold else native_bind_auto_remove_recovery_prepared_fd9
        bound = bind(ident)
        if (observe() != bound or {k:v for k,v in bound.items() if k!="manifest"} !=
                {k:v for k,v in record.items() if k!="manifest"} or
                ("manifest" in record and bound != record) or returned(bound) != witness):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_BIND_CHANGED")
        record = bound
    if record.get("manifest",{}).get("schema") != 2 or observe() != record:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_BOUND")
    output = call("extra-resources-native-join-auto-recovery",ident,180)
    terminal = observe()
    if (output != (json.dumps({"result":"auto-remove-recovery-complete","id":ident},separators=(",",":"))+"\n").encode() or
            terminal["phase"] != "committed" or terminal["detail"] != record["detail"] or
            terminal.get("manifest") != record["manifest"] or
            (phase == "committed" and terminal != record) or
            (state/"transaction").exists() or (state/"transaction").is_symlink()):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FD9_TERMINAL_UNCERTAIN")
    return "REMOVED" if forward else "RESTORED"


def _native_resume_auto_remove_joined_locked(operation: str, config_digest: str, *,
                                              config_fd: int, queue_fd: int) -> str:
    """Original joined recovery from a selected and bound Remove generation.

    The caller already owns setup.lock -> FD9 -> P2a -> Config. Construction,
    retry transfer and cold retirement belong to the FD9 dispatcher, not this
    function. A durable launch claim alone never admits a second launch.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import native_finish_auto_remove_recovery_epoch_locked
    from shared_apply_operation import (
        SharedApplyOperation, OP_ID, DIGEST, DEFAULT_ROOT,
        AUTO_REMOVE_RECOVERY_PREPARED, AUTO_REMOVE_RECOVERY_ACTIVATING,
        AUTO_REMOVE_RECOVERY_ACTIVATED, AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,
        AUTO_REMOVE_COLD_PREPARED, AUTO_REMOVE_COLD_ACTIVATING,
        AUTO_REMOVE_COLD_ACTIVATED, AUTO_REMOVE_COLD_EPOCH_FINALIZING,
        _attest_auto_remove_returned_history, _auto_remove_recovery_handoff_pin,
        _auto_remove_recovery_terminal, _auto_remove_cold_terminal,
        native_pin_auto_remove_recovery_handoff_locked,
        _native_resume_auto_remove_recovery_handoff_locked,
        _native_resume_auto_remove_cold_handoff_locked)
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest)):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    store = SharedApplyOperation(owner=0)
    args = {"config_fd":config_fd,"config_digest":config_digest,"queue_fd":queue_fd}
    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
        record = store.read()
        if (store.root != DEFAULT_ROOT or store.owner != 0 or type(record) is not dict or
                record["detail"]["id"] != operation or record["detail"]["page"] != "strategies" or
                record["detail"]["candidate"] != config_digest or
                record.get("manifest",{}).get("schema") != 2):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_OWNER")
        return record

    record = observe()
    phase = record["phase"]
    recovery_phases = (AUTO_REMOVE_RECOVERY_PREPARED,AUTO_REMOVE_RECOVERY_ACTIVATING,
        AUTO_REMOVE_RECOVERY_ACTIVATED,AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING)
    cold_phases = (AUTO_REMOVE_COLD_PREPARED,AUTO_REMOVE_COLD_ACTIVATING,
        AUTO_REMOVE_COLD_ACTIVATED,AUTO_REMOVE_COLD_EPOCH_FINALIZING)
    if phase == "committed":
        # The actual original resource journal disambiguates terminal
        # projections; never infer a running owner from COMMITTED alone.
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from extra_resources_transaction import attest_auto_remove_cold_resources
        witness = attest_auto_remove_cold_resources(Path("/usr/local/etc/zapret2"),
            Path("/var/db/zapret2-restyle/extra-resources"))
        journal = witness["journal"]
        if observe() != record:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_OWNER_CHANGED")
        if "auto_remove_cold_handoff" in journal:
            result = _native_resume_auto_remove_cold_handoff_locked(**args)
        elif "auto_remove_handoff" in journal and not (
                {"auto_remove_cold_successor","auto_remove_cold_failures"} & journal.keys()):
            result = _native_resume_auto_remove_recovery_handoff_locked(**args)
        else:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_TRANSFER_REQUIRED")
        terminal = record
    elif phase in recovery_phases or phase in cold_phases:
        cold = phase in cold_phases
        prepared,activating,activated,epoch = cold_phases if cold else recovery_phases
        if phase in (prepared,activating):
            marker = (record.get("auto_remove_cold_activation",{}) if cold else
                record["auto_remove_recovery"].get("activation",{}))
            if "launch_claimed" in marker:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_CLAIMED")
            execute = (_native_execute_auto_remove_cold_start_locked if cold else
                       _native_execute_auto_remove_recovery_start_locked)
            record,_ = execute(operation,**args)
            if observe() != record or record["phase"] != activated:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_ACTIVATED_CHANGED")
        if record["phase"] == activated:
            checkpoint = (store._record_native_auto_remove_cold_epoch_finalizing if cold else
                          store._record_native_auto_remove_recovery_epoch_finalizing)
            expected = {**record,"phase":epoch}
            record = checkpoint(record,**args)
            if record != expected or observe() != record:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_CHECKPOINT_CHANGED")
        if record["phase"] != epoch or observe() != record:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_EPOCH_REQUIRED")
        if cold:
            terminal = _auto_remove_cold_terminal(record)
            result = _native_resume_auto_remove_cold_handoff_locked(**args)
        else:
            terminal = _auto_remove_recovery_terminal(record)
            history = record["auto_remove_recovery"]["restored_record"]
            witness = _attest_auto_remove_returned_history(record,history)
            pin = _auto_remove_recovery_handoff_pin(record)
            existing = witness["journal"].get("auto_remove_handoff")
            if existing is None:
                data = native_finish_auto_remove_recovery_epoch_locked(record,**args)
                if (type(data) is not dict or data.get("generation") != operation or
                        data.get("pretraffic_sha256") != record["auto_remove_recovery"]["staged"]["pretraffic_sha256"] or
                        observe() != record or _attest_auto_remove_returned_history(record,history) != witness):
                    raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_EPOCH_CHANGED")
            elif existing != pin:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_HANDOFF_CHANGED")
            if native_pin_auto_remove_recovery_handoff_locked(record,**args) != pin or observe() != record:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_PIN_CHANGED")
            result = _native_resume_auto_remove_recovery_handoff_locked(**args)
    else:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_PHASE")
    if result not in ("RESTORED","REMOVED") or observe() != terminal:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_TERMINAL_CHANGED")
    return result


def _native_saved_start_preimage_locked(operation: str, config_digest: str,
                                        *, config_fd: int, queue_fd: int,
                                        phase: str = "prepared", changed: bool = False) -> tuple:
    """Read-only S11-B original FD9 -> borrowed P2a FD3 -> Config FD4 gate.

    Return the exact original PREPARED/ACTIVATING record and canonical QuiescentPreimage.
    Reuse the original retired-epoch queue reader and exact immutable pins.
    No new queue, Config writer, journal advance, launcher or kernel write.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _cold_locked_producer, _zero_processes, _empty_kernel,
        CHILD_PID, MONITOR_PID, DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from auto_detect_origin_map import (verify_learning_start_successor, verify_learning_changed_successor,
        verify_learning_recovery_successor)
    from shared_apply_operation import (SharedApplyOperation, DIGEST, OP_ID,
        _linked_learning_delta, _linked_learning_preimage, _changed_auto_plan_scope, _changed_auto_model_scope,
        _qualify_running_auto_linked_preimage, _running_auto_recovery_attempt,
        _running_auto_retired_projection)
    from shared_apply_seal import WORK
    from neutral_schema3_previous_physical import _full_prior_tree, _recovery_prior_tree
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(changed) is not bool or
            phase not in (("prepared", "activating", "activated") if changed else ("prepared", "activating"))):
        raise EffectiveKnownRefused("S11_NATIVE_ORIGINAL_LOCK_SCOPE_REQUIRED")
    print("S11_FD3_FD4_TRACE=01", file=sys.stderr, flush=True)
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    print("S11_FD3_FD4_TRACE=02", file=sys.stderr, flush=True)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    keys = {"schema", "phase", "detail", "previous", "previous_manifest", "manifest"}
    recovery = _running_auto_recovery_attempt(before)
    linked = changed or recovery
    if linked and phase != "prepared":
        keys.add("linked_learning")
    running_origin = linked and type(before) is dict and "running_auto_origin" in before
    if running_origin:
        keys.add("running_auto_origin")
    if (type(before) is not dict or set(before) != keys or
            before.get("phase") != phase or
            before["detail"]["id"] != operation or
            before["detail"]["page"] != "strategies" or
            before["detail"]["base"] != config_digest or
            before["previous"]["candidate"] != config_digest or
            before["previous_manifest"].get("schema") != 2 or
            before["manifest"].get("schema") != 2 or
            (linked and not _linked_learning_delta(before)) or
            (not changed and (before["detail"]["candidate"] != config_digest or
                              before["detail"]["changed_fields"] != []))):
        raise EffectiveKnownRefused("S11_NATIVE_PREPARED_ORIGINAL_OWNER_REQUIRED")
    old = WORK / before["previous"]["id"]
    new = WORK / operation
    print("S11_FD3_FD4_TRACE=03", file=sys.stderr, flush=True)

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != before:
            raise EffectiveKnownRefused("S11_NATIVE_ORIGINAL_WAL_RACED")
        verify_original_operation_pins(record=before, parent=WORK, owner_uid=0)
        recovery_config = None
        if changed:
            from auto_detect_owner import _secure_bytes
            if _running_auto_retired_projection(before):
                verify_learning_recovery_successor(before, WORK)
            else:
                verify_learning_changed_successor(old, new, config_digest, before["detail"]["candidate"])
            plan = json.loads(_secure_bytes(new / "plan.json", 65536, 0))
            value = _changed_auto_plan_scope(plan, config_digest)
            info = os.fstat(config_fd)
            if not 0 < info.st_size <= 16777216:
                raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_SIZE_REFUSED")
            live = os.pread(config_fd, info.st_size + 1, 0)
            def pin(stat):
                return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mode, stat.st_uid,
                        stat.st_gid, stat.st_nlink, stat.st_mtime_ns, stat.st_ctime_ns)
            if len(live) != info.st_size or pin(os.fstat(config_fd)) != pin(info):
                raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_RACED")
            _changed_auto_model_scope(live, _secure_bytes(new / "candidate.xml", 16777216, 0), value)
        elif recovery:
            from auto_detect_owner import _secure_bytes
            verify_learning_recovery_successor(before, WORK)
            xml = _secure_bytes(new / "candidate.xml", 16777216, 0)
            from neutral_shared_apply_source_gate import transferred_saved_config_fd4
            try:
                recovery_config = transferred_saved_config_fd4(xml, config_fd)
            except (OSError, ValueError) as error:
                raise EffectiveKnownRefused("S13_RECOVERY_SAVED_CONFIG_CHANGED") from error
        else:
            verify_learning_start_successor(old, new, config_digest)
        print("S11_FD3_FD4_TRACE=04", file=sys.stderr, flush=True)
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        print("S11_FD3_FD4_TRACE=05", file=sys.stderr, flush=True)
        # Existing _cold_locked_producer returns (retired_receipt, idle),
        # and a retired schema-2 receipt is itself (ready_digest, idle).
        # Do not flatten its original P2a evidence or alter that verifier.
        retired_receipt, idle = _cold_locked_producer(before, queue_fd)
        print("S11_FD3_FD4_TRACE=06", file=sys.stderr, flush=True)
        if (type(retired_receipt) is not tuple or len(retired_receipt) != 2 or
                type(retired_receipt[0]) is not str or
                not DIGEST.fullmatch(retired_receipt[0]) or
                retired_receipt[1] != idle or
                type(idle) is not tuple or len(idle) != 2):
            raise EffectiveKnownRefused("S11_NATIVE_ORIGINAL_RETIREMENT_INVALID")
        # Reuse the exact original predecessor full sealed tree verifier,
        # not a new subset or an independently guessed installed hash.
        original = (_recovery_prior_tree(before, old, COMMON_ACTIVE, 0)
                    if _running_auto_retired_projection(before) else _full_prior_tree(old, COMMON_ACTIVE, 0))
        print("S11_FD3_FD4_TRACE=07", file=sys.stderr, flush=True)
        kernel = _empty_kernel(old / "release")
        if _empty_kernel(new / "release") != kernel:
            raise EffectiveKnownRefused("S11_NATIVE_KERNEL_PREIMAGE_CHANGED")
        print("S11_FD3_FD4_TRACE=08", file=sys.stderr, flush=True)
        wan = _native_wan_locked(config_fd)
        print("S11_FD3_FD4_TRACE=09", file=sys.stderr, flush=True)
        if not isinstance(wan, str) or not wan:
            raise EffectiveKnownRefused("S11_NATIVE_WAN_CHANGED")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != before:
            raise EffectiveKnownRefused("S11_NATIVE_ORIGINAL_LOCK_SCOPE_RACED")
        if recovery and not changed:
            try:
                if transferred_saved_config_fd4(xml, config_fd) != recovery_config:
                    raise EffectiveKnownRefused("S13_RECOVERY_SAVED_CONFIG_CHANGED")
            except (OSError, ValueError) as error:
                raise EffectiveKnownRefused("S13_RECOVERY_SAVED_CONFIG_CHANGED") from error
        return retired_receipt, idle, original, kernel, wan, recovery_config

    state = observe()
    if observe() != state:
        raise EffectiveKnownRefused("S11_NATIVE_ORIGINAL_LOCK_PROOF_CHANGED")
    retired_receipt, idle, original, kernel, wan, _ = state
    preimage = QuiescentPreimage(
        operation, before["manifest"]["root_sha256"], before["previous"]["id"],
        original, config_digest, before["detail"]["candidate"], wan, "committed-stopped", kernel,
        "original-epoch-ack-retired", retired_ready_sha256=retired_receipt[0],
        idle_producer=idle)
    if running_origin:
        # The existing full sealed tree read above is deliberately retained.
        # If retirement changed managed HOSTLIST bytes, the original sealed
        # successor cannot silently discard those postimages. Refuse until
        # a separately qualified immutable successor incorporates them.
        _qualify_running_auto_linked_preimage(before, preimage)
    if linked and phase != "prepared" and _linked_learning_preimage(before) != preimage:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_DURABLE_PREIMAGE_CHANGED")
    return before, preimage


def _native_begin_changed_auto_locked(operation: str, witness: str, *,
                                       config_fd: int, queue_fd: int) -> tuple:
    """Private original PHP pre-save handoff; no activation, no Config writer."""
    from shared_apply_operation import SharedApplyOperation, _config_save_witness, _linked_learning_preimage
    from shared_apply_seal import WORK, verify_seal
    from neutral_schema3_quiescent_preimage import _present, _reject_cold_recovery_residue, EPOCH_ROOT
    from voice_live_inspect import COMMON_ACTIVE

    store = SharedApplyOperation(owner=0)
    before = store.read()
    if type(before) is not dict or before.get("phase") != "prepared" or before["detail"]["id"] != operation:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_PREPARED_REQUIRED")
    detail = before["detail"]
    def observe():
        record, proof = _native_saved_start_preimage_locked(operation, detail["base"],
            config_fd=config_fd, queue_fd=queue_fd, changed=True)
        if record != before or witness != _config_save_witness(detail,
                verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]):
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_WITNESS_REFUSED")
        name = COMMON_ACTIVE.name
        artifacts = (COMMON_ACTIVE.parent / f".{name}.stage.{operation}",
                     COMMON_ACTIVE.parent / f".{name}.old.{operation}",
                     COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{operation}",
                     EPOCH_ROOT / operation)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        if any(_present(path) for path in artifacts):
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_PRISTINE_REQUIRED")
        return proof

    first = observe()
    result = store._advance_bound_ordinary("activating", before,
        lambda: observe() == first, linked_learning_preimage=first,
        _running_auto_origin=before.get("running_auto_origin"))
    if (store.read() != result or result["phase"] != "activating" or
            _linked_learning_preimage(result) != first):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_ACTIVATING_READBACK_CHANGED")
    return result, first


def native_attest_saved_start_locked(operation: str, config_digest: str,
                                     *, config_fd: int, queue_fd: int) -> dict:
    """Preserve the existing nonauthorizing private preflight wire receipt."""
    _native_saved_start_preimage_locked(operation, config_digest,
                                        config_fd=config_fd, queue_fd=queue_fd)
    return {"result": "saved-start-locked-attested", "id": operation}


def _native_begin_saved_start_locked(operation: str, config_digest: str,
                                     *, config_fd: int, queue_fd: int,
                                     remove_trial: bool = False) -> tuple:
    """Internal handoff for the joined physical Start coordinator.

    No public verb. Caller must keep original FD9/P2a/Config through launch,
    rollback and finalization. Use the existing bound WAL transition only.
    """
    from shared_apply_operation import (SharedApplyOperation, _running_auto_recovery_attempt,
        _linked_learning_preimage)

    if type(remove_trial) is not bool:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ACTIVATION_SCOPE")
    resource = None
    if remove_trial:
        record, preimage, resource = _native_auto_remove_pristine_locked(
            operation, config_digest, config_fd=config_fd, queue_fd=queue_fd,
            phase="prepared")

    def observe():
        if remove_trial:
            observed, physical, current = _native_auto_remove_pristine_locked(
                operation, config_digest, config_fd=config_fd, queue_fd=queue_fd,
                phase="prepared")
            if current != resource:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_ACTIVATION_RESOURCE_CHANGED")
            return observed, physical
        return _native_saved_start_preimage_locked(
            operation, config_digest, config_fd=config_fd, queue_fd=queue_fd)

    record, preimage = observe()
    store = SharedApplyOperation(owner=0)
    recovery = _running_auto_recovery_attempt(record)
    args = ({"linked_learning_preimage": preimage,
             "_running_auto_origin": record["running_auto_origin"]} if recovery else {})
    result = store._advance_bound_ordinary(
        "activating", record, lambda: observe() == (record, preimage), **args)
    expected = {**record, "phase": "activating"}
    if recovery:
        if _linked_learning_preimage(result) != preimage:
            raise EffectiveKnownRefused("S13_RECOVERY_ACTIVATING_PREIMAGE_CHANGED")
        expected["linked_learning"] = result["linked_learning"]
    if result != expected or store.read() != result:
        raise EffectiveKnownRefused("S11_NATIVE_ACTIVATING_READBACK_CHANGED")
    if remove_trial:
        if _native_auto_remove_pristine_locked(operation, config_digest,
                config_fd=config_fd, queue_fd=queue_fd, phase="activating") != (
                    result, preimage, resource):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_ACTIVATING_READBACK_CHANGED")
    return result, preimage


def _native_saved_start_pristine_locked(operation: str, config_digest: str, *,
                                        config_fd: int, queue_fd: int,
                                        phase: str = "activating", changed: bool = False):
    """Observe the old STOPPED image with no successor artifacts.

    No physical permission. Reject any successor epoch or rename residue.
    The original FD9/P2a/Config proof also requires the base-only producer.
    """
    from neutral_schema3_quiescent_preimage import (
        _present, _reject_cold_recovery_residue, EPOCH_ROOT)
    from voice_live_inspect import COMMON_ACTIVE

    def observe():
        result = _native_saved_start_preimage_locked(operation, config_digest,
            config_fd=config_fd, queue_fd=queue_fd, phase=phase, changed=changed)
        name = COMMON_ACTIVE.name
        artifacts = (COMMON_ACTIVE.parent / f".{name}.stage.{operation}",
                     COMMON_ACTIVE.parent / f".{name}.old.{operation}",
                     COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{operation}",
                     EPOCH_ROOT / operation)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        if any(_present(path) for path in artifacts):
            raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_RESIDUE")
        return result

    first = observe()
    if observe() != first:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_PRISTINE_CHANGED")
    return first


def _native_auto_remove_pristine_locked(operation: str, config_digest: str, *,
                                        config_fd: int, queue_fd: int, phase: str) -> tuple:
    """Exact original locked stopped image plus the existing resource pin.

    Reuse the saved Start preimage and its retirement/zero-cut checks.
    This is inspection only. No ordinary caller may infer Remove scope
    from an unchanged Config or the presence of a staged candidate.
    """
    from shared_apply_operation import SharedApplyOperation, native_attest_auto_remove_pending
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            phase not in ("prepared", "activating")):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ACTIVATION_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    resource = native_attest_auto_remove_pending(record, phase=phase)
    current, physical = _native_saved_start_pristine_locked(
        operation, config_digest, config_fd=config_fd, queue_fd=queue_fd, phase=phase)
    if (current != record or native_attest_auto_remove_pending(record, phase=phase) != resource or
            store.read() != record):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ACTIVATION_RESOURCE_CHANGED")
    return record, physical, resource


def native_begin_auto_remove_locked(operation: str, config_digest: str, *,
                                    config_fd: int, queue_fd: int) -> tuple:
    """Private original ACTIVATING checkpoint; no physical launcher.

    Not a public/CLI route. The original Remove caller is still fenced
    until joined activation and both resource recovery paths are complete.
    """
    return _native_begin_saved_start_locked(operation, config_digest,
        config_fd=config_fd, queue_fd=queue_fd, remove_trial=True)


def native_guard_saved_start_shell_locked(operation: str, config_digest: str, wan: str,
                                          *, config_fd: int, queue_fd: int) -> None:
    """Private pre-actuator recheck under the original borrowed locks."""
    if os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") == "1":
        _, preimage, _ = _native_auto_remove_pristine_locked(operation, config_digest,
            config_fd=config_fd, queue_fd=queue_fd, phase="activating")
    else:
        _, preimage = _native_saved_start_pristine_locked(operation, config_digest,
            config_fd=config_fd, queue_fd=queue_fd)
    if type(wan) is not str or wan != preimage.verified_wan_device:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_WAN_CHANGED")


def native_finish_auto_remove_pristine_rollback_locked(operation: str, config_digest: str, *,
                                                       config_fd: int, queue_fd: int) -> dict:
    """Close ONLY the bound, still-pristine stopped common Auto trial.

    Resource rollback must already be selected durably; every original
    inode must still be quarantined. No signal, tree copy, successor epoch
    disposal, resource rename or Start is performed by this checkpoint.
    Pending resource recovery survives even a successfully restored WAL.
    """
    from shared_apply_operation import (
        SharedApplyOperation, native_attest_auto_remove_rollback)
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ROLLBACK_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    args = {"_unbound":True} if type(record) is dict and "manifest" not in record else {}
    resource = native_attest_auto_remove_rollback(record,**args)
    if (record["phase"] not in ("prepared", "activating") or
            record["detail"]["id"] != operation or record["detail"]["base"] != config_digest or
            set(resource["locations"].values()) != {"quarantine"}):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ROLLBACK_PRISTINE_SCOPE")

    def observe():
        if args:
            from neutral_root_stage import verify_original_operation_pins
            from neutral_schema3_previous_physical import _full_prior_tree
            from neutral_schema3_quiescent_preimage import (_cold_locked_producer,_zero_processes,
                _empty_kernel,_present,_reject_cold_recovery_residue,_sealed_candidate_wan,EPOCH_ROOT,
                CHILD_PID,MONITOR_PID,DAEMON_PID)
            from neutral_schema3_saved_wan_preimage import _native_wan_locked
            from neutral_shared_apply_source_gate import transferred_saved_config_fd4
            from auto_detect_origin_map import verify_learning_start_successor
            from auto_detect_owner import _secure_bytes
            from shared_apply_seal import WORK
            from voice_live_inspect import COMMON_ACTIVE
            old,new = WORK/record["previous"]["id"],WORK/operation
            verify_original_operation_pins(record=record,parent=WORK,owner_uid=0)
            verify_learning_start_successor(old,new,config_digest)
            xml = _secure_bytes(new/"candidate.xml",16777216,0)
            config = transferred_saved_config_fd4(xml,config_fd)
            _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
            retired,idle = _cold_locked_producer(record,queue_fd)
            tree = _full_prior_tree(old,COMMON_ACTIVE,0)
            kernel = _empty_kernel(old/"release")
            wan = _native_wan_locked(config_fd)
            name = COMMON_ACTIVE.name
            _reject_cold_recovery_residue(COMMON_ACTIVE)
            if (record["phase"]!="prepared" or config[0]!=xml or
                    _empty_kernel(new/"release")!=kernel or
                    _sealed_candidate_wan(record,parent=WORK,owner_uid=0,config_fd=config_fd,inert=False)!=wan or
                    any(_present(path) for path in (EPOCH_ROOT/operation,
                        COMMON_ACTIVE.parent/f".{name}.stage.{operation}",
                        COMMON_ACTIVE.parent/f".{name}.old.{operation}",
                        COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{operation}"))):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_UNBOUND_PRISTINE_CHANGED")
            assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
            current,proof=store.read(),(config,retired,idle,tree,kernel,wan)
        else:
            current, proof = _native_saved_start_pristine_locked(
                operation, config_digest, config_fd=config_fd, queue_fd=queue_fd,
                phase=record["phase"])
        if (current != record or native_attest_auto_remove_rollback(record,**args) != resource or
                store.read() != record):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_ROLLBACK_RESOURCE_CHANGED")
        return proof

    original = observe()
    if observe() != original:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ROLLBACK_PREIMAGE_CHANGED")

    if record["phase"] == "prepared":
        result = store.recover_prepared(operation, lambda: observe() == original)
    else:
        result = store._advance_bound_ordinary("restored", record, lambda: observe() == original)
    expected = {**record, "phase": "restored"}
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if (result != expected or store.read() != expected or
            native_attest_auto_remove_rollback(expected,**args) != resource or store.read() != expected):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_ROLLBACK_READBACK_CHANGED")
    return result


def _native_auto_remove_failed_launch_locked(record: dict, preimage, resource: dict, *,
                                              config_fd: int, queue_fd: int) -> None:
    """Handle a joined, explicit failed actuator receipt only.

    The caller retains the original in-flight preimage and FD9/FD3/FD4.
    A lost receipt or a later failed epoch finalizer cannot enter this
    route. The existing resource journal selects rollback once; a failed
    cleanup retains that intent and the real common WAL for recovery.
    """
    from shared_apply_operation import (
        SharedApplyOperation, native_attest_auto_remove_pending,
        native_attest_auto_remove_rollback)
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present
    from auto_detect_post_drop import native_discard_linked_zero_cut_locked
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FAILED_LAUNCH_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or record.get("phase") != "activating" or
            store.read() != record or native_attest_auto_remove_pending(
                record, phase="activating") != resource):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FAILED_LAUNCH_OWNER_CHANGED")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import begin_remove_rollback
    runtime = Path("/usr/local/etc/zapret2")
    state = Path("/var/db/zapret2-restyle/extra-resources")
    expected = {**resource, "journal": {**resource["journal"], "rollback_intent": True},
                "locations": {name: "quarantine" for name in resource["journal"]["previous"]}}
    if begin_remove_rollback(runtime, state, expected_trial=resource) != expected:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FAILED_LAUNCH_INTENT_CHANGED")
    # This is the same joined resource owner and the same inherited locks.
    # Limit the private RESTORE scope to the dedicated rollback checkpoint.
    previous = os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE")
    os.environ["EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"] = "1"
    try:
        if native_attest_auto_remove_rollback(record) != expected:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FAILED_LAUNCH_INTENT_CHANGED")
        if _present(EPOCH_ROOT / record["detail"]["id"]):
            # Existing zero-cut cleanup independently proves the exact
            # old tree, kernel, retired ACK, seed, empty bytes and global
            # drained FD census before its narrowly owned mutations.
            native_discard_linked_zero_cut_locked(record, preimage,
                config_fd=config_fd, queue_fd=queue_fd)
        if native_attest_auto_remove_rollback(record) != expected:
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FAILED_LAUNCH_INTENT_CHANGED")
        detail = record["detail"]
        if _native_saved_start_pristine_locked(detail["id"], detail["base"],
                config_fd=config_fd, queue_fd=queue_fd, phase="activating") != (record, preimage):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FAILED_LAUNCH_PREIMAGE_CHANGED")
        native_finish_auto_remove_pristine_rollback_locked(
            detail["id"], detail["base"], config_fd=config_fd, queue_fd=queue_fd)
    finally:
        if previous is None:
            os.environ.pop("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE", None)
        else:
            os.environ["EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"] = previous


def _native_restore_pristine_saved_start_locked(record: dict, preimage, *,
                                                config_fd: int, queue_fd: int,
                                                saved_start_failure: dict | None = None) -> dict:
    """Terminal RESTORED only after an exact stopped-image readback.

    The joined actuator already attempted original physical rollback. Only
    a complete, drained zero-cut successor may be removed; partial or
    nonempty data and uncertain replies retain ACTIVATING for review.
    """
    from shared_apply_operation import SharedApplyOperation, _running_auto_recovery_attempt, RUNNING_AUTO_RESTORE_REQUIRED
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present
    detail = record["detail"]
    store = SharedApplyOperation(owner=0)
    if _present(EPOCH_ROOT / detail["id"]):
        from auto_detect_post_drop import native_discard_linked_zero_cut_locked
        native_discard_linked_zero_cut_locked(record, preimage,
            config_fd=config_fd, queue_fd=queue_fd)

    def attest():
        return _native_saved_start_pristine_locked(detail["id"], detail["base"],
            config_fd=config_fd, queue_fd=queue_fd) == (record, preimage)

    recovery = _running_auto_recovery_attempt(record)
    args = {"_running_auto_origin": record["running_auto_origin"]} if recovery else {}
    if saved_start_failure is not None:
        args["_saved_start_failure"] = saved_start_failure
    result = store._advance_bound_ordinary("restored", record, attest, **args)
    expected = {**record, "phase": RUNNING_AUTO_RESTORE_REQUIRED if recovery else "restored"}
    if recovery:
        expected.pop("linked_learning")
    if saved_start_failure is not None:
        expected["saved_start_failure"] = saved_start_failure
    if result != expected or store.read() != result:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_RESTORE_READBACK_CHANGED")
    return result


def native_execute_auto_remove_locked(operation: str, config_digest: str, *,
                                      config_fd: int, queue_fd: int) -> dict:
    """Private joined resource trial; no public/CLI admission yet.

    A successful common COMMITTED receipt still does not authorize
    irreversible resource removal. The original resource owner must
    independently attest it and publish its own COMMITTING decision.
    """
    return _native_execute_saved_start_locked(operation, config_digest,
        config_fd=config_fd, queue_fd=queue_fd, remove_trial=True)


def _saved_start_physical_failure(reply) -> tuple | None:
    """Only original joined fixed failures and stage-specific finite codes."""
    if reply.returncode != 70:
        return None
    from shared_apply_operation import _failure_stderr_excerpt
    match = re.fullmatch(
        rb"saved-start-physical=failed:(D16):(1|70):(no-live-pid|stability-unverified)(?::stderr=([a-z0-9-]{1,40}))?\n",
        reply.stdout)
    if match is not None:
        stage, rc, cause, raw_code = match.groups()
        code = raw_code.decode("ascii") if raw_code is not None else None
        if code is not None and _failure_stderr_excerpt("ENGINE_START_UNVERIFIED", code) is None:
            return None
        return stage.decode("ascii"), int(rc), cause.decode("ascii"), code
    match = re.fullmatch(
        rb"saved-start-physical=failed:D17:1:rule-add-rejected(?::stderr=([a-z-]{1,32}))?\n",
        reply.stdout)
    if match is None:
        return None
    code = match[1].decode("ascii") if match[1] is not None else None
    if code is not None and _failure_stderr_excerpt("IPFW_ATTACH_FAILED", code) is None:
        return None
    return "D17", 1, "rule-add-rejected", code


def _native_execute_saved_start_locked(operation: str, config_digest: str, *,
                                       config_fd: int, queue_fd: int,
                                       remove_trial: bool = False) -> dict:
    """Private joined in-flight coordinator, called by the native Config worker.

    Execute the original service actuator once. On a joined explicit failure
    only the fully pristine old image may be marked RESTORED. Lost receipts,
    nonempty new data, or later failure retain the original nonterminal WAL.
    """
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, StagedBoundRuntimeReceipt, SCRIPT)
    from shared_apply_operation import SharedApplyOperation, _running_auto_recovery_attempt, _linked_learning_preimage

    from shared_apply_operation import native_attest_auto_remove_pending
    if type(remove_trial) is not bool:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_EXECUTE_SCOPE")
    resource = None
    if remove_trial:
        prepared, original, resource = _native_auto_remove_pristine_locked(
            operation, config_digest, config_fd=config_fd, queue_fd=queue_fd, phase="prepared")
    else:
        prepared, original = _native_saved_start_pristine_locked(operation, config_digest,
            config_fd=config_fd, queue_fd=queue_fd, phase="prepared")
    record, preimage = _native_begin_saved_start_locked(operation, config_digest,
        config_fd=config_fd, queue_fd=queue_fd,
        **({"remove_trial": True} if remove_trial else {}))
    recovery = _running_auto_recovery_attempt(prepared)
    expected = {**prepared, "phase": "activating"}
    if recovery:
        if _linked_learning_preimage(record) != original:
            raise EffectiveKnownRefused("S13_RECOVERY_HANDOFF_PREIMAGE_CHANGED")
        expected["linked_learning"] = record["linked_learning"]
    if record != expected or preimage != original:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_HANDOFF_CHANGED")
    if remove_trial:
        if _native_auto_remove_pristine_locked(operation, config_digest,
                config_fd=config_fd, queue_fd=queue_fd, phase="activating") != (
                    record, preimage, resource):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_EXECUTE_RESOURCE_CHANGED")
    elif _native_saved_start_pristine_locked(operation, config_digest,
            config_fd=config_fd, queue_fd=queue_fd) != (record, preimage):
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_HANDOFF_CHANGED")
    command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
               "shared-apply-saved-start-physical", operation, config_digest,
               preimage.verified_wan_device, "--inherited-queue")
    reply = _run_bound_restore_joined(command, pass_fds=(9, config_fd, queue_fd),
        budget=120, capture_output=True)
    failure = _saved_start_physical_failure(reply)
    if reply.returncode == 70:
        if failure is not None or reply.stdout == b"saved-start-physical=failed\n":
            if remove_trial:
                _native_auto_remove_failed_launch_locked(record, preimage, resource,
                    config_fd=config_fd, queue_fd=queue_fd)
                # The common WAL now proves old STOPPED only. Returning
                # success or the ordinary Saved Start restored receipt
                # would lose the still-pending resource/Start obligation.
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_RECOVERY_REQUIRED")
            # The marker itself does not prove restoration. A refusal from
            # the existing restore path must supersede the actuator cause.
            diagnostic = {}
            if not recovery and failure is not None:
                from shared_apply_operation import _saved_start_failure_event
                diagnostic["saved_start_failure"] = _saved_start_failure_event(
                    operation, failure[0], failure[2], failure[3])
            restored = _native_restore_pristine_saved_start_locked(record, preimage,
                config_fd=config_fd, queue_fd=queue_fd, **diagnostic)
            if recovery:
                # The old bytes are STOPPED but the original obligation
                # remains. Never return the ordinary terminal restored receipt.
                raise EffectiveKnownRefused("S13_RECOVERY_RUNNING_STILL_REQUIRED")
            if failure is not None:
                stage, activation_rc, cause, _ = failure
                from status_error_original import saved_start_failure_payload
                receipt = saved_start_failure_payload(restored, operation, stage, activation_rc, cause)
                raise SavedStartPhysicalRestored(stage, activation_rc, cause, receipt=receipt)
            raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_PRISTINE_RESTORED")
    if reply.returncode != 0 or reply.stdout != b"saved-start-physical=activated\n":
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_OUTCOME_UNCERTAIN")
    store = SharedApplyOperation(owner=0)
    if remove_trial and native_attest_auto_remove_pending(record, phase="activating") != resource:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_EXECUTE_RESOURCE_CHANGED")
    result, receipt = store._record_native_bound_activated(record, preimage=preimage,
        config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd)
    expected = {**record, "phase": "activated"}
    if recovery:
        if _linked_learning_preimage(result) != preimage:
            raise EffectiveKnownRefused("S13_RECOVERY_ACTIVATED_PREIMAGE_CHANGED")
        expected["linked_learning"] = result["linked_learning"]
    if (result != expected or store.read() != result or
            type(receipt) is not StagedBoundRuntimeReceipt or receipt.running is None or
            receipt.pretraffic_sha256 is None or
            receipt.backup_sha256 != preimage.previous_release_sha256 or
            receipt.kernel_state != "native-managed-kernel-staged"):
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_ACTIVATED_READBACK_CHANGED")
    if remove_trial and native_attest_auto_remove_pending(result, phase="activated") != resource:
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_EXECUTE_RESOURCE_CHANGED")
    return _native_finish_saved_start_locked(result, config_fd=config_fd,
        config_digest=config_digest, queue_fd=queue_fd, preimage=preimage,
        activated_receipt=receipt, **({"remove_resource": resource} if remove_trial else {}))


def _native_finish_saved_start_locked(record: dict, *, config_fd: int,
                                      config_digest: str, queue_fd: int,
                                      preimage, activated_receipt,
                                      remove_resource: dict | None = None) -> dict:
    """Joined coordinator's post-launch path, with no Config::save.

    The actual saved image did not change. Keep the same FD4 and FD3 from
    preflight, pass through the existing saved-image checkpoint, then commit
    IPFW and the epoch before publishing terminal COMMITTED. No automatic
    retry or rollback on an uncertain late outcome.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import native_finish_linked_bound_learning_epoch_locked
    from neutral_schema3_quiescent_preimage import QuiescentPreimage, StagedBoundRuntimeReceipt
    from shared_apply_operation import (SharedApplyOperation, DIGEST,
        _running_auto_recovery_attempt, _linked_learning_preimage,
        native_attest_auto_remove_pending)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import cleanup_committed

    recovery = _running_auto_recovery_attempt(record)
    if remove_resource is not None and (type(remove_resource) is not dict or recovery):
        raise EffectiveKnownRefused("S13_AUTO_REMOVE_FINISH_SCOPE")
    keys = {"schema", "phase", "detail", "previous", "manifest", "previous_manifest"}
    if recovery:
        keys.update(("running_auto_origin", "linked_learning"))
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or
            type(record) is not dict or set(record) != keys or
            record["phase"] != "activated" or
            record["manifest"].get("schema") != 2 or
            record["previous_manifest"].get("schema") != 2 or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            type(preimage) is not QuiescentPreimage or
            type(activated_receipt) is not StagedBoundRuntimeReceipt):
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_FINISH_SCOPE_REQUIRED")
    detail = record["detail"]
    if (detail["base"] != config_digest or detail["candidate"] != config_digest or
            record["previous"]["candidate"] != config_digest or
            detail["page"] != "strategies" or detail["changed_fields"] != [] or
            preimage.old_state != "committed-stopped" or
            preimage.retirement_state != "original-epoch-ack-retired" or
            activated_receipt.running is None or activated_receipt.pretraffic_sha256 is None or
            (recovery and _linked_learning_preimage(record) != preimage)):
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_FINISH_IMAGE_REQUIRED")
    store = SharedApplyOperation(owner=0)

    def owner(expected):
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != expected:
            raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_FINISH_OWNER_CHANGED")
        if remove_resource is not None and (
                native_attest_auto_remove_pending(expected, phase=expected["phase"]) != remove_resource or
                store.read() != expected):
            raise EffectiveKnownRefused("S13_AUTO_REMOVE_FINISH_RESOURCE_CHANGED")

    owner(record)
    desired = shared_release_manifest(WORK / detail["id"] / "release")
    if desired["rule_base"] != 19000 or desired["rule_max"] != 19099:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_KERNEL_SCOPE_REQUIRED")
    # This original writer independently reattests the entire staged state
    # and fsyncs the unchanged native Config; it never saves Config itself.
    current = store._record_native_bound_saved(record, preimage=preimage,
        activated_receipt=activated_receipt, config_fd=config_fd,
        config_digest=config_digest, queue_fd=queue_fd)
    if current != {**record, "phase": "epoch-finalizing"}:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_EPOCH_PHASE_CHANGED")
    owner(current)
    empty = {"rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}}
    cleanup_committed(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), empty, desired)
    owner(current)
    data = native_finish_linked_bound_learning_epoch_locked(current, config_fd=config_fd,
        config_digest=config_digest, queue_fd=queue_fd, preimage=preimage,
        activated_receipt=activated_receipt)
    if data.get("pretraffic_sha256") != activated_receipt.pretraffic_sha256:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_EPOCH_READBACK_CHANGED")
    owner(current)
    result = store._finish_native_bound_ordinary(current, config_fd=config_fd,
        config_digest=config_digest, enabled=True, runtime_mode="1",
        activated_receipt=activated_receipt, queue_fd=queue_fd)
    expected = {**record, "phase": "committed"}
    if recovery:
        expected.pop("running_auto_origin")
        expected.pop("linked_learning")
    if result != expected:
        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_COMMITTED_READBACK_CHANGED")
    owner(result)
    return result



def _changed_auto_locked_scope(operation: str, witness: str, *, config_fd: int,
                               queue_fd: int) -> tuple:
    """Original PHP supplied exact observed Config digest under borrowed locks."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from config_projection_opnsense import xml_snapshot
    from auto_detect_origin_map import verify_learning_changed_successor, verify_learning_recovery_successor
    from auto_detect_owner import _secure_bytes
    from shared_apply_operation import (SharedApplyOperation, OP_ID, DIGEST,
        _linked_learning_preimage, _config_observation_witness, _changed_auto_plan_scope,
        _changed_auto_model_scope, _running_auto_retired_projection)
    from shared_apply_seal import WORK, verify_seal
    from neutral_root_stage import verify_original_operation_pins
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            config_fd != 4 or queue_fd != 3):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_LOCK_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if type(record) is not dict or "linked_learning" not in record or record["detail"]["id"] != operation:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_OWNER_REQUIRED")
    preimage = _linked_learning_preimage(record)
    detail, prior = record["detail"], record["previous"]
    work, old = WORK / operation, WORK / prior["id"]
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if _running_auto_retired_projection(record):
        verify_learning_recovery_successor(record, WORK)
    else:
        verify_learning_changed_successor(old, work, detail["base"], detail["candidate"])
    seal = verify_seal(work, owner=0)
    images = [image for image in (detail["base"], detail["candidate"])
              if witness == _config_observation_witness(detail, seal["sha256"]["plan.json"], image)]
    if len(images) != 1:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_IMAGE_REQUIRED")
    image = images[0]
    plan = json.loads(_secure_bytes(work / "plan.json", 4 * 1024 * 1024, 0))
    value = _changed_auto_plan_scope(plan, detail["base"])
    candidate = _secure_bytes(work / "candidate.xml", 16777216, 0)
    st = os.fstat(config_fd)
    if not 0 < st.st_size <= 16777216:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_SIZE_REFUSED")
    live = os.pread(config_fd, st.st_size + 1, 0)
    def pin(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mode, info.st_uid,
                info.st_gid, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)
    if len(live) != st.st_size or pin(os.fstat(config_fd)) != pin(st):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_RACED")
    if image == detail["base"]:
        _changed_auto_model_scope(live, candidate, value)
    elif xml_snapshot(live) != xml_snapshot(candidate):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_MODEL_CHANGED")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if store.read() != record:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIG_OWNER_CHANGED")
    return store, record, preimage, image


def native_guard_changed_auto_shell_locked(operation: str, candidate: str, wan: str,
                                           *, config_fd: int, queue_fd: int) -> None:
    from shared_apply_operation import SharedApplyOperation, _linked_learning_preimage
    record = SharedApplyOperation(owner=0).read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            "linked_learning" not in record or record["detail"]["id"] != operation or
            record["detail"]["candidate"] != candidate):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_PHYSICAL_OWNER_REQUIRED")
    if (_native_saved_start_pristine_locked(operation, record["detail"]["base"],
            config_fd=config_fd, queue_fd=queue_fd, changed=True) !=
            (record, _linked_learning_preimage(record)) or
            wan != record["linked_learning"]["wan"]):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_PHYSICAL_PREIMAGE_CHANGED")


def native_execute_changed_auto_locked(operation: str, witness: str, *,
                                       config_fd: int, queue_fd: int) -> dict:
    """Original PHP pre-save callback, ONE existing physical actuator."""
    from shared_apply_operation import SharedApplyOperation
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined, SCRIPT
    record, preimage = _native_begin_changed_auto_locked(operation, witness,
        config_fd=config_fd, queue_fd=queue_fd)
    detail = record["detail"]
    native_guard_changed_auto_shell_locked(operation, detail["candidate"],
        preimage.verified_wan_device, config_fd=config_fd, queue_fd=queue_fd)
    reply = _run_bound_restore_joined(("/bin/sh", str(SCRIPT / "zapret_service.sh"),
        "shared-apply-changed-auto-physical", operation, detail["candidate"],
        preimage.verified_wan_device, "--inherited-queue"),
        pass_fds=(9, config_fd, queue_fd), budget=120, capture_output=True)
    if reply.returncode != 0 or reply.stdout != b"saved-start-physical=activated\n":
        # The outer owner must classify the actual Config and stopped image.
        # An absent/ambiguous reply is never permission to replay activation.
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_PHYSICAL_OUTCOME_UNCERTAIN")
    store = SharedApplyOperation(owner=0)
    result, receipt = store._record_native_bound_activated(record, preimage=preimage,
        config_fd=config_fd, config_digest=detail["base"], queue_fd=queue_fd)
    if (store.read() != result or result["phase"] != "activated" or
            receipt.pretraffic_sha256 != result["linked_learning"]["pretraffic_sha256"]):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_ACTIVATED_READBACK_CHANGED")
    return result


def _changed_auto_staged_receipt(record, preimage, *, config_fd, queue_fd, image, saved):
    from neutral_schema3_quiescent_preimage import attest_bound_quiescent_staged_under_fd9
    from shared_apply_operation import _linked_learning_pins_match
    receipt = attest_bound_quiescent_staged_under_fd9(record, preimage=preimage,
        config_fd=config_fd, config_digest=image, queue_fd=queue_fd, saved=saved)
    if (not _linked_learning_pins_match(record, receipt.running, config_fd,
            pretraffic_sha256=receipt.pretraffic_sha256) or
            receipt.backup_sha256 != preimage.previous_release_sha256 or
            receipt.retired_ready_sha256 != preimage.retired_ready_sha256 or
            receipt.idle_producer is not None):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_STAGED_PIN_CHANGED")
    return receipt


def native_guard_changed_auto_restore_shell_locked(operation: str, witness: str, *,
                                                   config_fd: int, queue_fd: int) -> None:
    store, record, preimage, image = _changed_auto_locked_scope(operation, witness,
        config_fd=config_fd, queue_fd=queue_fd)
    if record["phase"] != "activated" or image != record["detail"]["base"]:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_RESTORE_SCOPE_REFUSED")
    _changed_auto_staged_receipt(record, preimage, config_fd=config_fd, queue_fd=queue_fd,
        image=image, saved=False)
    if store.read() != record:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_RESTORE_OWNER_CHANGED")


def _finish_changed_auto_base_locked(store, record, preimage, witness, *, config_fd, queue_fd):
    from auto_detect_post_drop import native_discard_linked_zero_cut_locked
    from neutral_schema3_quiescent_preimage import (_zero_processes, CHILD_PID, MONITOR_PID,
        DAEMON_PID, EPOCH_ROOT, _present, _run_bound_restore_joined, SCRIPT,
        QuiescentPreimageRefused)
    detail = record["detail"]
    if record["phase"] not in ("activating", "activated"):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_BASE_PHASE_REFUSED")
    try:
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    except QuiescentPreimageRefused:
        native_guard_changed_auto_restore_shell_locked(detail["id"], witness,
            config_fd=config_fd, queue_fd=queue_fd)
        reply = _run_bound_restore_joined(("/bin/sh", str(SCRIPT / "zapret_service.sh"),
            "shared-apply-changed-auto-restore-physical", detail["id"], witness, "--inherited-queue"),
            pass_fds=(9, config_fd, queue_fd), budget=120, capture_output=True)
        if reply.returncode != 0 or reply.stdout != b"stopped-bound-physical=restored\n":
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_RESTORE_OUTCOME_UNCERTAIN")
    _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    if _present(EPOCH_ROOT / detail["id"]):
        # Only the existing exact drained zero-cut cleanup. Nonempty data,
        # missing seed or foreign inodes keep the original intent fenced.
        native_discard_linked_zero_cut_locked(record, preimage, config_fd=config_fd, queue_fd=queue_fd)
    def attest():
        return _native_saved_start_pristine_locked(detail["id"], detail["base"],
            config_fd=config_fd, queue_fd=queue_fd, phase=record["phase"],
            changed=True) == (record, preimage)
    os.fsync(config_fd)
    from shared_apply_operation import RUNNING_AUTO_RESTORE_REQUIRED
    result = store._advance_bound_ordinary("restored", record, attest,
        _running_auto_origin=record.get("running_auto_origin"))
    expected = {k:v for k,v in record.items() if k != "linked_learning"}
    expected["phase"] = (RUNNING_AUTO_RESTORE_REQUIRED if "running_auto_origin" in record else "restored")
    if result != expected or store.read() != expected:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_RESTORE_READBACK_CHANGED")
    return result


def _finish_changed_auto_saved_locked(store, record, preimage, *, config_fd, queue_fd):
    """Resume only the exact pinned running candidate; never restart or re-save."""
    from dataclasses import replace
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import attest_learning_epoch_finalizing_generation
    from auto_detect_origin_map import verify_learning_changed_successor, verify_learning_recovery_successor
    from auto_detect_post_drop import (_original_epoch_queue, _qualified_learning_sources,
                                      native_finish_linked_bound_learning_epoch_locked)
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import _full_prior_tree, _running_native, _recovery_prior_tree
    from neutral_schema3_quiescent_preimage import (StagedBoundRuntimeReceipt, _verify_retired_history,
        _verify_prior_idle_inode_identity, _present, EPOCH_ROOT, PRODUCER_ROOT)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_operation import _linked_learning_pins_match, _running_auto_retired_projection
    from shared_apply_seal import WORK
    from voice_firewall_transaction import plan_postcommit_cleanup, cleanup_committed, verify_prior_state
    from voice_ipfw_adapter import FreeBSDIPFWAdapter, require_lifecycle_lock, shared_release_manifest
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID
    detail = record["detail"]
    image = detail["candidate"]
    if record["phase"] not in ("activated", "epoch-finalizing"):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_PHASE_REFUSED")
    current = record
    if record["phase"] == "activated":
        staged = _changed_auto_staged_receipt(record, preimage, config_fd=config_fd,
            queue_fd=queue_fd, image=image, saved=True)
        receipt = replace(staged, observed_config_sha256=detail["base"])
        current = store._record_native_bound_saved(record, preimage=preimage,
            activated_receipt=receipt, config_fd=config_fd, config_digest=image, queue_fd=queue_fd)
    if current != {**record, "phase":"epoch-finalizing"} or store.read() != current:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_READBACK_CHANGED")
    work, old = WORK / detail["id"], WORK / record["previous"]["id"]
    release = work / "release"
    backup = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{COMMON_ACTIVE.name}-{detail['id']}"
    empty = {"rule_base":19000,"rule_max":19099,"rules":{},"tables":{}}
    desired = shared_release_manifest(release)
    if (desired["rule_base"], desired["rule_max"]) != (19000,19099):
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_KERNEL_SCOPE")
    marker = current["linked_learning"]
    def owner():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != current:
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_OWNER_CHANGED")
        verify_original_operation_pins(record=current, parent=WORK, owner_uid=0)
        if _running_auto_retired_projection(current):
            verify_learning_recovery_successor(current, WORK)
            old_tree = _recovery_prior_tree(current, old, backup, 0)
        else:
            verify_learning_changed_successor(old, work, detail["base"], image)
            old_tree = _full_prior_tree(old, backup, 0)
        if (old_tree != preimage.previous_release_sha256 or
                _native_wan_locked(config_fd) != preimage.verified_wan_device or
                any(_present(COMMON_ACTIVE.parent / f".{COMMON_ACTIVE.name}.{kind}.{detail['id']}")
                    for kind in ("stage","old"))):
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_TREE_CHANGED")
        tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
        running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                  monitor_pidfile=MONITOR_PID)
        if not _linked_learning_pins_match(current, running, config_fd,
                                            pretraffic_sha256=marker["pretraffic_sha256"]):
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_RUNNING_CHANGED")
        proof = attest_learning_epoch_finalizing_generation(detail["id"])
        if (proof.generation != detail["id"] or proof.operation_id != detail["id"] or
                proof.owner_candidate_sha256 != image or
                (proof.owner.pid, proof.owner.started) != (running.pid,running.started)):
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_EPOCH_OWNER_CHANGED")
        return tree, running, proof
    first = owner()
    _, names = _qualified_learning_sources(first[2].learning, PRODUCER_ROOT)
    queue, receipts = _original_epoch_queue(names)
    with queue.inherited_exclusive(queue_fd):
        def attest():
            _verify_retired_history(current, queue, receipts, preimage.retired_ready_sha256)
            _verify_prior_idle_inode_identity(queue, preimage.idle_producer)
            if owner() != first:
                raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_OWNER_CHANGED")
            return first[2]
        _, data = receipts._attest_learning_running_seed(first[2], queue, workspace=work, attest=attest)
        if data["pretraffic_sha256"] != marker["pretraffic_sha256"]:
            raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_SEED_CHANGED")
        existing = EPOCH_ROOT / detail["id"] / "epoch.json"
        if _present(existing):
            if (receipts.verify_learning_stopped_epoch(first[2], workspace=work) != data or
                    plan_postcommit_cleanup(FreeBSDIPFWAdapter(19000,19099),empty,desired)):
                raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_EPOCH_CHANGED")
        attest()
    os.fsync(config_fd)
    cleanup_committed(FreeBSDIPFWAdapter(19000,19099,allow_mutations=True), empty, desired)
    if owner() != first:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_CLEANUP_CHANGED")
    receipt = StagedBoundRuntimeReceipt(detail["id"],current["manifest"]["root_sha256"],
        detail["base"],first[0],preimage.previous_release_sha256,first[1],
        "native-managed-kernel-staged",detail["base"],marker["pretraffic_sha256"],
        preimage.retired_ready_sha256,None)
    if native_finish_linked_bound_learning_epoch_locked(current, config_fd=config_fd,
            config_digest=image, queue_fd=queue_fd, preimage=preimage,
            activated_receipt=receipt) != data:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_EPOCH_READBACK_CHANGED")
    result = store._finish_native_bound_ordinary(current, config_fd=config_fd,
        config_digest=image, enabled=True, runtime_mode="1", activated_receipt=receipt,
        queue_fd=queue_fd)
    expected = {k:v for k,v in current.items() if k not in ("linked_learning", "running_auto_origin")}
    expected["phase"] = "committed"
    if result != expected or store.read() != expected:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_TERMINAL_CHANGED")
    return result



def native_reconcile_saved_auto_running_locked(operation: str, config_digest: str, *,
                                               config_fd: int, queue_fd: int) -> dict:
    """Finish only an exactly attested running saved recovery.

    ACTIVATING requires the original durable preimage and a complete
    staged native running witness. A missing/partial witness never causes
    cleanup, physical replay, or a synthetic committed checkpoint.

    The native Config owner has classified the same saved image under FD4.
    Unlike changed Apply, base and candidate are identical; do not run the
    changed-image classifier or replay a physical Start.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_owner import _secure_bytes
    from auto_detect_origin_map import verify_learning_recovery_successor
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_operation import (SharedApplyOperation, DIGEST, OP_ID,
        _validate_record, _running_auto_recovery_attempt, _linked_learning_preimage,
        _saved_start_plan_scope)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest) or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (not _running_auto_recovery_attempt(record) or
            record["phase"] not in ("activating", "activated", "epoch-finalizing") or
            record["detail"]["id"] != operation or
            record["detail"]["base"] != config_digest or
            record["detail"]["candidate"] != config_digest or
            record["previous"]["candidate"] != config_digest or
            record["detail"]["changed_fields"] != []):
        raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_OWNER_SCOPE")
    _validate_record(record)
    work = WORK / operation
    preimage = _linked_learning_preimage(record)

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_OWNER_CHANGED")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        verify_learning_recovery_successor(record, WORK)
        plan = _secure_bytes(work / "plan.json", 65536, 0)
        _saved_start_plan_scope(json.loads(plan), config_digest)
        xml = _secure_bytes(work / "candidate.xml", 16777216, 0)
        from neutral_shared_apply_source_gate import transferred_saved_config_fd4
        try:
            evidence = transferred_saved_config_fd4(xml, config_fd)
        except (OSError, ValueError) as error:
            raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_CONFIG_CHANGED") from error
        if store.read() != record:
            raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_CONFIG_CHANGED")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return plan, xml, evidence

    first = observe()
    if observe() != first:
        raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_EVIDENCE_CHANGED")
    if record["phase"] == "activating":
        # The physical receipt was lost before the original ACTIVATED
        # checkpoint. The original writer reattests full installed/backup
        # roots, staged IPFW, exact retired queue, live PID/birth and seed
        # twice, and pins that same witness. No actuator, no rollback and
        # no fallback to Start when this observation refuses.
        from neutral_schema3_quiescent_preimage import StagedBoundRuntimeReceipt
        active, receipt = store._record_native_bound_activated(record, preimage=preimage,
            config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd)
        if (type(receipt) is not StagedBoundRuntimeReceipt or
                receipt.running is None or receipt.kernel_state != "native-managed-kernel-staged" or
                receipt.backup_sha256 != preimage.previous_release_sha256 or
                receipt.retired_ready_sha256 != preimage.retired_ready_sha256 or
                receipt.idle_producer is not None or
                active != {**record, "phase":"activated", "linked_learning":active["linked_learning"]} or
                _linked_learning_preimage(active) != preimage or
                receipt.pretraffic_sha256 != active["linked_learning"]["pretraffic_sha256"] or
                store.read() != active):
            raise EffectiveKnownRefused("S13_SAVED_RECOVERY_ACTIVATED_READBACK_CHANGED")
        record = active
        if observe() != first:
            raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_EVIDENCE_CHANGED")
    # Existing finalizer independently attests pinned process/birth, staged
    # or final kernel, exact retirement, seed, full tree and original locks.
    # No physical actuator and no Config::save on this path.
    result = _finish_changed_auto_saved_locked(store, record, preimage,
        config_fd=config_fd, queue_fd=queue_fd)
    expected = {k:v for k,v in record.items() if k not in ("linked_learning","running_auto_origin")}
    expected["phase"] = "committed"
    if result != expected or store.read() != expected:
        raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_TERMINAL_CHANGED")
    return result


def native_finish_changed_auto_locked(operation: str, witness: str, *,
                                      config_fd: int, queue_fd: int, recovery: bool) -> dict:
    store, record, preimage, image = _changed_auto_locked_scope(operation, witness,
        config_fd=config_fd, queue_fd=queue_fd)
    if image == record["detail"]["candidate"]:
        return _finish_changed_auto_saved_locked(store, record, preimage,
            config_fd=config_fd, queue_fd=queue_fd)
    if not recovery:
        raise EffectiveKnownRefused("S13_CHANGED_AUTO_CONFIRM_BASE_REFUSED")
    return _finish_changed_auto_base_locked(store, record, preimage, witness,
        config_fd=config_fd, queue_fd=queue_fd)


def _stopped_trace_refusal(error: BaseException) -> None:
    # Preserve only fixed file IDs and line numbers. No exception messages,
    # Config, process argv or paths leave the original locked child.
    files = {"neutral_schema3_quiescent_preimage.py":"QL",
             "shared_apply_operation.py":"WL",
             "neutral_root_stage.py":"RL",
             "neutral_schema3_saved_wan_preimage.py":"NL",
             "auto_detect_effective_known.py":"EL",
             "voice_firewall_transaction.py":"FL",
             "neutral_schema3_previous_physical.py":"PL",
             "auto_detect_destination_commit.py":"DL",
             "shared_apply_seal.py":"BL"}
    trace = error.__traceback__
    last = None
    while trace is not None:
        code = files.get(Path(trace.tb_frame.f_code.co_filename).name)
        if code is not None and 0 < trace.tb_lineno <= 99999:
            last = (code, trace.tb_lineno)
        trace = trace.tb_next
    print(("S13_STOPPED_TRACE=%sL%d" % last if last else "S13_STOPPED_TRACE=EL00"),
          file=sys.stderr)


def _running_trace_refusal(error: BaseException) -> None:
    """Fixed module/line diagnostic, never exception contents."""
    files = {"neutral_shared_apply_source_gate.py":"GL",
             "neutral_schema3_previous_physical.py":"PL",
             "shared_apply_operation.py":"WL",
             "neutral_schema3_saved_wan_preimage.py":"NL",
             "neutral_root_stage.py":"RL",
             "voice_firewall_transaction.py":"FL",
             "auto_detect_effective_known.py":"EL",
             "shared_apply_seal.py":"BL"}
    trace = error.__traceback__
    last = None
    while trace is not None:
        code = files.get(Path(trace.tb_frame.f_code.co_filename).name)
        if code is not None and 0 < trace.tb_lineno <= 99999:
            last = (code, trace.tb_lineno)
        trace = trace.tb_next
    if last:
        print("S13_RUNNING_TRACE=%sL%d" % last, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    import subprocess
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("write-changed-auto-handoff-locked", "confirm-changed-auto-config-locked",
                            "recover-changed-auto-config-locked", "guard-changed-auto-restore-shell"):
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        try:
            if argv[0] == "guard-changed-auto-restore-shell":
                native_guard_changed_auto_restore_shell_locked(argv[1], argv[2], config_fd=4, queue_fd=3)
                print("stopped-bound-restore-shell=qualified")
                return 0
            if argv[0] == "write-changed-auto-handoff-locked":
                result = native_execute_changed_auto_locked(argv[1], argv[2], config_fd=4, queue_fd=3)
            else:
                result = native_finish_changed_auto_locked(argv[1], argv[2], config_fd=4, queue_fd=3,
                    recovery=argv[0] == "recover-changed-auto-config-locked")
            print(json.dumps({"result":result["phase"], "id":result["detail"]["id"]}, separators=(",",":")))
            return 0
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
            _stopped_trace_refusal(sys.exc_info()[1])
            print("ERROR: original changed Auto handoff refused or uncertain", file=sys.stderr)
            return 70
    if argv and argv[0] == "guard-changed-auto-shell":
        if len(argv) != 5 or argv[4] != "--inherited-queue":
            return 64
        try:
            native_guard_changed_auto_shell_locked(argv[1], argv[2], argv[3], config_fd=4, queue_fd=3)
            print("saved-start-shell=qualified")
            return 0
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
            print("ERROR: original changed Auto physical guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "reconcile-saved-auto-running-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        try:
            result = native_reconcile_saved_auto_running_locked(
                argv[1], argv[2], config_fd=4, queue_fd=3)
            print(json.dumps({"result":result["phase"], "id":result["detail"]["id"]}, separators=(",",":")))
            return 0
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
            print("ERROR: original saved Auto reconciliation refused", file=sys.stderr)
            return 70
    if argv and argv[0] == "execute-saved-start-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        import subprocess
        try:
            result = _native_execute_saved_start_locked(
                argv[1], argv[2], config_fd=4, queue_fd=3)
            if (type(result) is not dict or result.get("phase") != "committed" or
                    result.get("detail", {}).get("id") != argv[1]):
                raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_TERMINAL_REQUIRED")
            print(json.dumps({"result": "saved-start-committed", "id": argv[1]},
                             separators=(",", ":")))
            return 0
        except SavedStartPhysicalRestored as error:
            receipt = error.receipt
            if receipt is None:
                receipt = {"result": "saved-start-restored-failure", "id": argv[1],
                           "stage": error.stage, "activation_exit_status": error.activation_exit_status,
                           "cause": error.cause}
            print(json.dumps(receipt, separators=(",", ":")))
            return 70
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError,
                subprocess.SubprocessError):
            print("ERROR: original saved Start failed or outcome uncertain", file=sys.stderr)
            return 70
    if argv and argv[0] == "execute-auto-remove-trial-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        import subprocess
        try:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") == "1"):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_TRIAL_JOIN_SCOPE")
            result = native_execute_auto_remove_locked(argv[1],argv[2],config_fd=4,queue_fd=3)
            if (type(result) is not dict or result.get("phase") != "committed" or
                    result.get("detail",{}).get("id") != argv[1]):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_TRIAL_JOIN_TERMINAL")
            print(json.dumps({"result":"auto-remove-trial-committed","id":argv[1]},
                             separators=(",",":")))
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError,
                subprocess.SubprocessError):
            print("ERROR: original Auto Remove trial refused or uncertain",file=sys.stderr)
            return 70
    if argv and argv[0] == "rollback-auto-remove-pristine-locked":
        if len(argv)!=4 or argv[3]!="--inherited-queue":
            return 64
        try:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER")!="1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE")!="1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL")=="1"):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_PRISTINE_JOIN_SCOPE")
            result = native_finish_auto_remove_pristine_rollback_locked(
                argv[1],argv[2],config_fd=4,queue_fd=3)
            if result["phase"]!="restored" or result["detail"]["id"]!=argv[1]:
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_PRISTINE_JOIN_RESULT")
            print(json.dumps({"result":"restored","id":argv[1]},separators=(",",":")))
            return 0
        except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError):
            print("ERROR: original Auto Remove pristine rollback refused",file=sys.stderr)
            return 70
    if argv and argv[0] == "transfer-auto-remove-cold-retry-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        import subprocess
        from shared_apply_operation import _native_retry_auto_remove_cold_prepared_locked, AUTO_REMOVE_COLD_PREPARED
        try:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") == "1"):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_RETRY_JOIN_SCOPE")
            result = _native_retry_auto_remove_cold_prepared_locked(
                argv[1],config_digest=argv[2],config_fd=4,queue_fd=3)
            if (type(result) is not dict or result.get("phase") != AUTO_REMOVE_COLD_PREPARED or
                    result.get("detail",{}).get("id") != argv[1]):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_RETRY_JOIN_RECEIPT")
            print(json.dumps({"result":"auto-remove-cold-prepared","id":argv[1]},separators=(",",":")))
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError,
                subprocess.SubprocessError):
            print("ERROR: original Auto Remove cold retry transfer refused or uncertain",file=sys.stderr)
            return 70
    if argv and argv[0] == "resume-auto-remove-joined-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        import subprocess
        try:
            result = _native_resume_auto_remove_joined_locked(
                argv[1],argv[2],config_fd=4,queue_fd=3)
            if result not in ("RESTORED","REMOVED"):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_JOIN_RECEIPT")
            print(json.dumps({"result":"auto-remove-recovery-complete","id":argv[1]},
                             separators=(",",":")))
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError,
                subprocess.SubprocessError):
            print("ERROR: original Auto Remove joined recovery refused or uncertain",file=sys.stderr)
            return 70
    if argv and argv[0] == "guard-auto-remove-cold-shell":
        if len(argv) != 5 or argv[4] != "--inherited-queue":
            return 64
        try:
            _native_claim_auto_remove_cold_start_locked(argv[1],argv[2],argv[3],
                config_fd=4,queue_fd=3)
            print("auto-remove-cold-shell=claimed")
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError):
            print("ERROR: original Auto Remove cold physical guard refused",file=sys.stderr)
            return 69
    if argv and argv[0] == "guard-auto-remove-recovery-shell":
        if len(argv) != 5 or argv[4] != "--inherited-queue":
            return 64
        try:
            _native_claim_auto_remove_recovery_start_locked(argv[1],argv[2],argv[3],
                config_fd=4,queue_fd=3)
            print("auto-remove-recovery-shell=claimed")
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError):
            print("ERROR: original Auto Remove recovery physical guard refused",file=sys.stderr)
            return 69
    if argv and argv[0] == "guard-saved-start-shell":
        if len(argv) != 5 or argv[4] != "--inherited-queue":
            return 64
        try:
            native_guard_saved_start_shell_locked(argv[1], argv[2], argv[3],
                config_fd=4, queue_fd=3)
            print("saved-start-shell=qualified")
            return 0
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
            print("ERROR: original saved Start physical guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "attest-saved-start-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        try:
            reply = native_attest_saved_start_locked(
                argv[1], argv[2], config_fd=4, queue_fd=3)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
            print("ERROR: original saved Start locked preflight refused", file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == "bound-retired-finish-original":
        try:
            return native_bound_retired_found_finish_original_fd9(argv[1])
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError,
                TypeError, AttributeError):
            print("ERROR: original bound retired Found finish scope refused",
                  file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == "bound-retired-save-original":
        try:
            return native_bound_retired_found_save_original_fd9(argv[1])
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError,
                TypeError, AttributeError):
            print("ERROR: original bound retired Found save scope refused",
                  file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == "recover-running-original":
        try:
            print(json.dumps(native_running_recover_original_fd9(argv[1]),
                             separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original RUNNING recovery parent refused", file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == "recover-stopped-original":
        try:
            print(json.dumps(native_stopped_recover_original_fd9(argv[1]),
                             separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError, TypeError) as error:
            _stopped_trace_refusal(error)
            return 69
    if len(argv) == 2 and argv[0] == "recover-found-original":
        try:
            return native_found_recover_original_fd9(argv[1])
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError):
            print("ERROR: original Found recovery scope refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "attest-ordinary-save-locked":
        if len(argv) != 3:
            return 64
        try:
            from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
            from shared_apply_operation import SharedApplyOperation, SharedOperationError
            from shared_apply_seal import WORK
            from voice_ipfw_adapter import require_lifecycle_lock

            if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
                raise SharedOperationError("native ordinary Config save required")
            require_lifecycle_lock()
            assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
            SharedApplyOperation(owner=0).attest_unbound_config_save(
                argv[1], argv[2], shared_work_parent=WORK)
            assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
            require_lifecycle_lock()
            print(json.dumps({"result": "original-ordinary-save-verified", "id": argv[1]}))
            return 0
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            print("ERROR: original ordinary locked Config save refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("write-running-bound-handoff-locked", "confirm-running-bound-config-locked"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_shared_apply_source_gate import (
                native_write_managed_handoff_locked, native_checkpoint_running_bound_config_fd9)
            if argv[0] == "write-running-bound-handoff-locked":
                record = native_write_managed_handoff_locked(
                    argv[1], argv[2], sys.stdin.buffer, config_fd=4, running=True,
                    **({"queue_fd": 3} if len(argv) == 4 else {}))
            else:
                record = native_checkpoint_running_bound_config_fd9(
                    argv[1], argv[2], config_fd=4, saved=True,
                    **({"queue_fd": 3} if len(argv) == 4 else {}))
            print(json.dumps({"result": record["phase"], "id": record["detail"]["id"]},
                             separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _running_trace_refusal(error)
            print("ERROR: original RUNNING bound Config handoff refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "write-managed-handoff-locked":
        if len(argv) != 3:
            return 64
        try:
            from neutral_shared_apply_source_gate import native_write_managed_handoff_locked
            record = native_write_managed_handoff_locked(
                argv[1], argv[2], sys.stdin.buffer, config_fd=4)
            print(json.dumps({"result": record["phase"], "id": record["detail"]["id"]},
                             separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _managed_refusal_trace(error)
            print("ERROR: original managed locked write outcome refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("begin-managed-config-save-locked", "confirm-managed-config-save-locked"):
        if len(argv) != 3:
            return 64
        saved = argv[0] == "confirm-managed-config-save-locked"
        try:
            from neutral_shared_apply_source_gate import native_checkpoint_managed_config_fd9

            record = native_checkpoint_managed_config_fd9(argv[1], argv[2], config_fd=4, saved=saved)
            print(json.dumps({"result": record["phase"], "id": record["detail"]["id"]},
                             separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _managed_refusal_trace(error)
            print("ERROR: original managed locked Config phase refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("guard-first-running-base-shell", "guard-first-running-base-stopped"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import (
                native_guard_first_running_base_shell_locked,
                native_guard_first_running_base_stopped_shell_locked)
            if argv[0] == "guard-first-running-base-shell":
                pid, monitor = native_guard_first_running_base_shell_locked(
                    argv[1], argv[2], config_fd=4,
                    queue_fd=3 if len(argv) == 4 else None)
                print(f"first-running-base-shell=qualified:{pid}:{monitor}")
            else:
                native_guard_first_running_base_stopped_shell_locked(
                    argv[1], argv[2], config_fd=4,
                    queue_fd=3 if len(argv) == 4 else None)
                print("first-running-base-stopped=qualified")
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _managed_refusal_trace(error)
            print("ERROR: original first running base guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("guard-running-found-prepare-shell", "claim-running-found-launch-shell"):
        if (len(argv) not in (4, 5) or
                argv[3] not in ("--found-fd=5", "--found-fd=6", "--found-fd=7", "--found-fd=8") or
                (len(argv) == 5 and argv[4] != "--inherited-queue")):
            return 64
        try:
            from auto_detect_destination_commit import (
                _guard_running_found_prepare_locked, _claim_running_found_launch_locked)
            from auto_detect_owner import _run
            from voice_ipfw_adapter import require_lifecycle_lock
            import subprocess
            require_lifecycle_lock()
            if _run(subprocess.run, ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n":
                return 69
            prepare = argv[0] == "guard-running-found-prepare-shell"
            action = _guard_running_found_prepare_locked if prepare else _claim_running_found_launch_locked
            record, _ = action(argv[1], argv[2], config_fd=4,
                destination_fd=int(argv[3][-1]), queue_fd=3 if len(argv) == 5 else None)
            print("running-bound-found-shell=" + ("prepared:" if prepare else "claimed:") +
                  record["detail"]["candidate"])
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original joined Found activation refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "claim-stopped-found-launch-shell":
        if (len(argv) != 4 or argv[3] not in
                ("--found-fd=5", "--found-fd=6", "--found-fd=7", "--found-fd=8")):
            return 64
        try:
            from auto_detect_destination_commit import _claim_stopped_found_launch_shell_locked
            from neutral_schema3_quiescent_preimage import QuiescentPreimage
            from auto_detect_owner import _run
            from voice_ipfw_adapter import require_lifecycle_lock
            import subprocess
            require_lifecycle_lock()
            raw = sys.stdin.buffer.read(4097)
            if not 0 < len(raw) <= 4096:
                return 69
            preimage = QuiescentPreimage(**json.loads(raw))
            if preimage.kernel_state == "native-kernel-absent":
                # A cold kernel has no usable IPFW sysctl yet. Reuse the
                # original exact read-only classifier; the canonical
                # firewall_prepare checks default-accept during module load.
                from voice_live_inspect import _ipfw_kernel_confirmed_absent
                if not _ipfw_kernel_confirmed_absent():
                    return 69
            elif (preimage.kernel_state != "native-managed-kernel-empty" or
                    _run(subprocess.run, ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n"):
                return 69
            record = _claim_stopped_found_launch_shell_locked(argv[1], argv[2], preimage=preimage,
                config_fd=4, destination_fd=int(argv[3][-1]))
            print("stopped-bound-found-shell=claimed:" + record["detail"]["candidate"])
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, AttributeError):
            print("ERROR: original STOPPED Found activation refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "guard-stopped-found-quiesce-shell":
        if (len(argv) != 4 or argv[3] not in
                ("--found-fd=5", "--found-fd=6", "--found-fd=7", "--found-fd=8")):
            return 64
        try:
            from auto_detect_destination_commit import _guard_stopped_found_quiesce_locked
            from neutral_schema3_quiescent_preimage import QuiescentPreimage
            from neutral_schema3_previous_physical import CandidateEngineOnlyToken
            from auto_detect_owner import _run
            import subprocess
            raw = sys.stdin.buffer.read(4097)
            if not 0 < len(raw) <= 4096:
                return 69
            preimage = QuiescentPreimage(**json.loads(raw))
            _, result = _guard_stopped_found_quiesce_locked(argv[1], argv[2], config_fd=4,
                destination_fd=int(argv[3][-1]), preimage=preimage)
            proof = result.runtime
            kernel = {"native-managed-kernel-empty": "prior", "native-kernel-absent": "prior",
                      "native-managed-kernel-staged": "staged"}[proof.kernel_state]
            if kernel == "staged" and _run(subprocess.run,
                    ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n":
                return 69
            if type(proof.running) is CandidateEngineOnlyToken:
                mode = f":engine-only:{proof.running.pid}:{proof.running.started}"
            else:
                mode = ":quiet" if proof.running is None else ":running"
            print("stopped-bound-found-quiesce=" + kernel + mode)
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, AttributeError):
            print("ERROR: original STOPPED Found candidate quiesce refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "guard-running-found-quiesce-shell":
        if (len(argv) not in (4, 5) or
                argv[3] not in ("--found-fd=5", "--found-fd=6", "--found-fd=7", "--found-fd=8") or
                (len(argv) == 5 and argv[4] != "--inherited-queue")):
            return 64
        try:
            from auto_detect_destination_commit import _attest_running_found_staged_locked
            from auto_detect_owner import _run
            from voice_ipfw_adapter import require_lifecycle_lock
            import subprocess
            require_lifecycle_lock()
            if _run(subprocess.run, ["/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"]) != "1\n":
                return 69
            _, proof = _attest_running_found_staged_locked(argv[1], argv[2], config_fd=4,
                destination_fd=int(argv[3][-1]), queue_fd=3 if len(argv) == 5 else None, rollback=True)
            kernel = {"native-managed-kernel-prior": "prior",
                      "native-managed-kernel-staged": "staged"}[proof.kernel_state]
            from neutral_schema3_previous_physical import CandidateEngineOnlyToken
            if type(proof.running) is CandidateEngineOnlyToken:
                mode = f":engine-only:{proof.running.pid}:{proof.running.started}"
            else:
                mode = ":quiet" if proof.running is None else ":running"
            print("running-bound-found-quiesce=" + kernel + mode)
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original joined Found candidate quiesce refused", file=sys.stderr)
            return 69
    if (argv and argv[0] == "guard-running-bound-restore-shell" and len(argv) >= 4 and
            argv[3] in ("--found-fd=5", "--found-fd=6", "--found-fd=7", "--found-fd=8")):
        if len(argv) not in (4, 5) or (len(argv) == 5 and argv[4] != "--inherited-queue"):
            return 64
        try:
            from auto_detect_destination_commit import _guard_running_found_quiescent_restore_locked
            _guard_running_found_quiescent_restore_locked(argv[1], argv[2], config_fd=4,
                destination_fd=int(argv[3][-1]), queue_fd=3 if len(argv) == 5 else None)
            print("running-bound-restore-shell=quiescent")
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original joined Found RUNNING restore refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("recover-running-bound-config-locked", "guard-running-bound-restore-shell"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_shared_apply_source_gate import (
                native_finish_running_bound_recovery_locked,
                native_guard_running_bound_restore_shell_locked)
            if argv[0] == "guard-running-bound-restore-shell":
                mode = native_guard_running_bound_restore_shell_locked(argv[1], argv[2], config_fd=4,
                    **({"queue_fd": 3} if len(argv) == 4 else {}))
                print("running-bound-restore-shell=" + mode)
            else:
                record = native_finish_running_bound_recovery_locked(argv[1], argv[2], config_fd=4,
                    **({"queue_fd": 3} if len(argv) == 4 else {}))
                print(json.dumps({"result": record["phase"], "id": record["detail"]["id"]},
                                 separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original RUNNING bound recovery refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("running-learning-prepare-locked", "running-learning-launch-locked",
                            "running-learning-abort-locked"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_shared_apply_source_gate import native_running_learning_step_locked
            step = argv[0].removeprefix("running-learning-").removesuffix("-locked")
            result = native_running_learning_step_locked(step, argv[1], argv[2],
                sys.stdin.buffer if step == "prepare" else None,
                config_fd=4, queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps({"result": result, "id": argv[1]}, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, subprocess.SubprocessError):
            print("ERROR: original RUNNING learning step requires review", file=sys.stderr)
            return 70
    if argv and argv[0] == "claim-running-learning-d16-shell":
        if len(argv) != 5 or argv[1] not in ("launch", "stop") or argv[4] != "--inherited-queue":
            return 64
        try:
            from neutral_shared_apply_source_gate import native_claim_running_learning_d16_shell_locked
            claim = native_claim_running_learning_d16_shell_locked(argv[2], argv[3], argv[1],
                config_fd=4, queue_fd=3)
            print(argv[1] + "=" + claim)
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, subprocess.SubprocessError):
            print("ERROR: original RUNNING learning D16 claim refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "guard-running-learning-d15-shell":
        if len(argv) not in (4, 5) or (len(argv) == 5 and argv[4] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_previous_physical import native_guard_running_learning_install_shell_locked
            candidate = native_guard_running_learning_install_shell_locked(argv[2], argv[3], argv[1],
                config_fd=4, queue_fd=3 if len(argv) == 5 else None)
            print("running-learning-d15-shell=" + candidate)
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original RUNNING learning D15 shell guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "guard-running-bound-shell":
        if len(argv) not in (4, 5) or (len(argv) == 5 and argv[4] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_previous_physical import native_guard_running_bound_shell_locked
            native_guard_running_bound_shell_locked(argv[1], argv[2], argv[3], config_fd=4,
                **({"queue_fd": 3} if len(argv) == 5 else {}))
            print("running-bound-shell=qualified")
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _running_trace_refusal(error)
            print("ERROR: original RUNNING bound shell guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("guard-inert-remove-pending-shell", "guard-inert-remove-pending-stopped"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import (
                native_guard_inert_remove_pending_stop_locked,
                native_guard_inert_remove_pending_stopped_locked)
            if argv[0] == "guard-inert-remove-pending-shell":
                pid, monitor = native_guard_inert_remove_pending_stop_locked(
                    argv[1], argv[2], config_fd=4, queue_fd=3 if len(argv) == 4 else None)
                print(f"inert-remove-pending-shell=qualified:{pid}:{monitor}")
            else:
                native_guard_inert_remove_pending_stopped_locked(
                    argv[1], argv[2], config_fd=4, queue_fd=3 if len(argv) == 4 else None)
                print("inert-remove-pending-stopped=qualified")
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original pending Remove Stop guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "dispatch-auto-remove-recovery":
        if len(argv) != 4:
            return 64
        import subprocess
        try:
            result = native_dispatch_auto_remove_recovery_fd9(*argv[1:])
            if result not in ("NOT_APPLICABLE","RESTORED","REMOVED"):
                raise EffectiveKnownRefused("S13_AUTO_REMOVE_DISPATCH_RECEIPT")
            print("native-auto-remove-dispatch="+result)
            return 0
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError,
                subprocess.SubprocessError):
            print("ERROR: original Auto Remove recovery requires journal review",file=sys.stderr)
            return 70
    if argv and argv[0] == "dispatch-inert-remove-recovery":
        if len(argv) != 4:
            return 64
        try:
            result = native_dispatch_inert_remove_recovery_fd9(*argv[1:])
            print("native-remove-bound=" + result)
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original Remove recovery dispatch requires journal review", file=sys.stderr)
            return 69
    if argv and argv[0] in ("install-auto-remove-restore-locked","verify-auto-remove-restored-locked"):
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        try:
            from neutral_schema3_quiescent_preimage import native_install_auto_remove_restore_locked
            reply = native_install_auto_remove_restore_locked(argv[1], argv[2], config_fd=4, queue_fd=3,
                verify_only=argv[0] == "verify-auto-remove-restored-locked")
            print(json.dumps(reply, separators=(",",":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original Auto Remove tree recovery requires journal review", file=sys.stderr)
            return 69
    if argv and argv[0] == "recover-inert-remove-locked":
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import native_finish_inert_remove_cold_locked
            record = native_finish_inert_remove_cold_locked(argv[1], argv[2], config_fd=4,
                queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps({"result":record["phase"], "id":record["detail"]["id"]}, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original inert Remove recovery requires journal review", file=sys.stderr)
            return 69
    if argv and argv[0] in ("write-stopped-bound-handoff-locked", "confirm-stopped-bound-config-locked",
                            "recover-stopped-bound-config-locked", "guard-stopped-bound-restore-shell"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import (
                native_write_stopped_bound_handoff_locked, native_finish_stopped_bound_config_locked,
                native_guard_stopped_bound_restore_shell_locked)
            if argv[0] == "guard-stopped-bound-restore-shell":
                native_guard_stopped_bound_restore_shell_locked(argv[1], argv[2], config_fd=4,
                    queue_fd=3 if len(argv) == 4 else None)
                print("stopped-bound-restore-shell=qualified")
                return 0
            if argv[0] == "write-stopped-bound-handoff-locked":
                record = native_write_stopped_bound_handoff_locked(argv[1], argv[2], sys.stdin.buffer, config_fd=4,
                    queue_fd=3 if len(argv) == 4 else None)
            else:
                record = native_finish_stopped_bound_config_locked(argv[1], argv[2], config_fd=4,
                    recovery=argv[0] == "recover-stopped-bound-config-locked",
                    queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps({"result":record["phase"], "id":record["detail"]["id"]}, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _stopped_trace_refusal(error)
            return 69
    if argv and argv[0] == "guard-stopped-bound-shell":
        if len(argv) not in (4, 5) or (len(argv) == 5 and argv[4] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import native_guard_stopped_bound_shell_locked
            native_guard_stopped_bound_shell_locked(argv[1], argv[2], argv[3], config_fd=4,
                    queue_fd=3 if len(argv) == 5 else None)
            print("stopped-bound-shell=qualified")
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _stopped_trace_refusal(error)
            return 69
    if argv and argv[0] == "guard-first-enabled-shell":
        if len(argv) not in (4, 5) or (len(argv) == 5 and argv[4] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import native_guard_first_enabled_shell_locked
            native_guard_first_enabled_shell_locked(argv[1], argv[2], argv[3], config_fd=4,
                queue_fd=3 if len(argv) == 5 else None)
            print("first-enabled-shell=qualified")
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original first enabled shell guard refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "write-first-enabled-handoff-locked":
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import native_write_first_enabled_handoff_locked
            reply = native_write_first_enabled_handoff_locked(
                argv[1], argv[2], sys.stdin.buffer, config_fd=4,
                queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original first enabled handoff refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "write-first-disabled-handoff-locked":
        if len(argv) != 3:
            return 64
        try:
            from neutral_schema3_quiescent_preimage import native_write_first_disabled_handoff_locked
            reply = native_write_first_disabled_handoff_locked(
                argv[1], argv[2], sys.stdin.buffer, config_fd=4)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            print("ERROR: original first disabled handoff refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("prepare-first-retry-locked", "recover-first-retry-prepared-locked"):
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        try:
            from auto_detect_aborted_first import (
                prepare_first_retry_locked, recover_first_retry_prepared_locked)
            worker = (prepare_first_retry_locked if argv[0] == "prepare-first-retry-locked"
                      else recover_first_retry_prepared_locked)
            reply = worker(argv[1], argv[2], config_fd=4, queue_fd=3)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _managed_refusal_trace(error)
            print("ERROR: original first retry preparation refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "archive-first-restored-locked":
        if len(argv) != 4 or argv[3] != "--inherited-queue":
            return 64
        try:
            from auto_detect_aborted_first import archive_first_restored_locked
            reply = archive_first_restored_locked(argv[1], argv[2], config_fd=4, queue_fd=3)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _managed_refusal_trace(error)
            print("ERROR: original first restored archival refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "recover-first-config-locked":
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import finish_first_config_recovery_locked
            reply = finish_first_config_recovery_locked(argv[1], argv[2], config_fd=4,
                queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            _managed_refusal_trace(error)
            print("ERROR: original first Config recovery refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("finish-ordinary-restore-locked", "recover-managed-config-locked"):
        if len(argv) not in (3, 4) or (len(argv) == 4 and argv[3] != "--inherited-queue"):
            return 64
        try:
            from neutral_schema3_quiescent_preimage import (
                finish_bound_cold_restore_locked, finish_managed_config_recovery_locked,
            )
            finish = (finish_managed_config_recovery_locked if argv[0] == "recover-managed-config-locked"
                      else finish_bound_cold_restore_locked)
            reply = finish(
                argv[1], argv[2], config_fd=4, queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            if argv[0] == "recover-managed-config-locked":
                _managed_refusal_trace(error)
            print("ERROR: original ordinary locked cold restore refused", file=sys.stderr)
            return 69
    if argv and argv[0] in ("begin-found-save-locked", "begin-bound-found-save-locked",
                            "begin-stopped-found-save-locked"):
        stopped = argv[0] == "begin-stopped-found-save-locked"
        bound = argv[0] != "begin-found-save-locked"
        inherited_queue = (bound and len(argv) == 6 and
                           argv[5] == "--inherited-queue")
        if (len(argv) != (6 if inherited_queue else 5) or
                argv[3] not in ("0", "1") or
                (stopped and (argv[3] != "1" or inherited_queue)) or
                (bound and argv[3] == "1" and inherited_queue) or
                not re.fullmatch(r"[a-f0-9]{64}", argv[4])):
            return 64
        if len(argv) == 6 and not inherited_queue:
            return 64
        try:
            from auto_detect_destination_commit import shared_apply_found_files_original_fd9

            def wait_for_save():
                # stdout signals that the before-save WAL is durable.
                # The original PHP parent releases stdin after Config::save,
                # including on failure. EOF also releases P2 after parent death.
                print("ready", flush=True)
                sys.stdin.buffer.read(1)

            if bound:
                # Exact original locked transport only. A schema2 retired
                # owner REQUIRES inherited P2a; schema1 forbids it.
                # Never infer an epoch/ACK from matching Config bytes.
                from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
                from shared_apply_operation import SharedApplyOperation, committed_manifest
                from voice_ipfw_adapter import require_lifecycle_lock
                if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
                    raise EffectiveKnownRefused("bound_found_native_owner_required")
                require_lifecycle_lock()
                assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
                pin = committed_manifest(SharedApplyOperation(owner=0).read())
                if (type(pin) is not dict or
                        pin.get("schema") not in (1, 2) or
                        (pin["schema"] == 2) != inherited_queue or
                        (argv[3] == "1" and pin["schema"] != 1)):
                    raise EffectiveKnownRefused("bound_found_queue_schema_required")
                begin_native_bound_found_save_locked(
                    argv[1], 4, argv[2], runtime_mode=argv[3], base_digest=argv[4],
                    source_fd=5, before_save=wait_for_save,
                    queue_fd=3 if inherited_queue else None,
                    **({"stopped": True} if stopped else
                       {"running": True} if argv[3] == "1" else {}))
            else:
                prepare_native_found_intent(
                    argv[1], 4, argv[2], runtime_mode=argv[3], base_digest=argv[4])
                shared_apply_found_files_original_fd9(argv[1], 4, before_save=wait_for_save)
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError):
            print("ERROR: original found-data save scope refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "confirm-stopped-found-save-locked":
        if len(argv) != 3:
            return 64
        try:
            reply = _continue_native_stopped_found_locked(argv[1], argv[2], config_fd=4,
                                                            action="confirm")
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError, TypeError):
            print("ERROR: original stopped Found save readback refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "confirm-running-found-save-locked":
        if len(argv) != 3:
            return 64
        try:
            reply = confirm_native_running_found_locked(argv[1], argv[2], config_fd=4)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError, TypeError):
            print("ERROR: original running Found save readback refused", file=sys.stderr)
            return 69
    finish_queue = (len(argv) == 4 and argv[3] == "--inherited-queue")
    if argv and argv[0] == "recover-bound-found-locked" and (
            len(argv) == 3 or (len(argv) == 4 and argv[3] == "--inherited-queue")):
        try:
            reply = recover_native_bound_found_locked(
                argv[1], argv[2], config_fd=4,
                queue_fd=3 if len(argv) == 4 else None)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError, KeyError, TypeError):
            print("ERROR: original bound Found recovery refused", file=sys.stderr)
            return 69
    if argv and argv[0] == "finish-bound-found-locked" and (
            len(argv) == 3 or finish_queue):
        try:
            from shared_apply_operation import SharedApplyOperation
            selected = SharedApplyOperation(owner=0).read()
            if type(selected) is dict and "running_predecessor" in selected:
                if finish_queue or "found" not in selected:
                    raise EffectiveKnownRefused("running_found_finish_scope_refused")
                reply = finish_native_running_found_locked(argv[1], argv[2], config_fd=4)
            elif type(selected) is dict and "stopped_predecessor" in selected:
                if finish_queue or "found" not in selected:
                    raise EffectiveKnownRefused("stopped_found_finish_scope_refused")
                reply = _continue_native_stopped_found_locked(argv[1], argv[2], config_fd=4,
                                                                action="finish")
            else:
                reply = finish_native_bound_stopped_found_locked(
                    argv[1], argv[2], config_fd=4, queue_fd=3 if finish_queue else None)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError):
            print("ERROR: original bound stopped Found finish refused", file=sys.stderr)
            return 69
    inherited_queue = (len(argv) == 4 and argv[3] == "--inherited-queue" and
                       argv[0] in ("recover-found-locked", "confirm-found-save-locked"))
    if inherited_queue or (len(argv) == 3 and argv[0] in (
            "recover-found-locked", "confirm-found-save-locked",
            "found-runtime-activating", "found-runtime-activated",
            "found-runtime-config-saved", "found-runtime-epoch-finalizing",
            "found-runtime-committed")):
        try:
            reply = advance_native_found_locked(
                argv[0], argv[1], argv[2], config_fd=4,
                queue_fd=3 if inherited_queue else None)
            print(json.dumps(reply, separators=(",", ":")))
            return 0
        except (ValueError, RuntimeError, OSError, UnicodeError):
            print("ERROR: original found Apply phase refused", file=sys.stderr)
            return 69
    if len(argv) == 3 and argv[0] == 'recover-prepared-locked':
        try:
            # Authenticated by ORIGINAL FD9 + actual inherited Config fd4,
            # not an alternate owner or independently reopened config file.
            # This is private to original PHP's root Config-lock command.
            receipt = recover_native_found_prepared_pristine(
                argv[1], config_fd=4, config_digest=argv[2])
            print(json.dumps(receipt, sort_keys=True, separators=(",", ":")))
            return 0
        except (EffectiveKnownRefused, OwnedSourcesRefused, DestinationRefused,
                DomainPolicyError, AutoDomainPolicyError,
                ValueError, RuntimeError, OSError, UnicodeError):
            print('ERROR: original PREPARED pristine native recovery refused',
                  file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == 'classify-locked':
        try:
            # fd4 is the original OPNsense Config::lock open description
            # explicitly inherited from the existing PHP Config owner;
            # fd9 is the SAME lifecycle lock, never a guessed new owner.
            evidence = classify_native_planned(argv[1], config_fd=4)
            print(json.dumps({
                "schema": 1, "result": evidence["result"],
                "journal_phase": evidence["journal_phase"],
                "image": evidence["image"], "states": evidence["states"],
                "stage_evidence": evidence.get("stage_evidence"),
                "previous_runtime": evidence["previous_runtime"],
                "commit_authorized": False, "restore_authorized": False,
            }, sort_keys=True, separators=(",", ":")))
            return 0
        except (EffectiveKnownRefused, OwnedSourcesRefused, DestinationRefused,
                DomainPolicyError, AutoDomainPolicyError,
                ValueError, RuntimeError, OSError, UnicodeError):
            print('ERROR: original locked Config+FD9+P2 cold image unavailable',
                  file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == 'classify-planned':
        try:
            receipt = classify_native_planned(argv[1])
            # Only bounded status tokens; never print private domains or
            # imply that this diagnostic authorizes any mutation.
            print('found-image=' + receipt['image'])
            return 0
        except (EffectiveKnownRefused, OwnedSourcesRefused, DestinationRefused,
                DomainPolicyError, AutoDomainPolicyError,
                ValueError, RuntimeError, OSError, UnicodeError):
            print('ERROR: original FD9 cold HOSTLIST image unknown',
                  file=sys.stderr)
            return 69
    if len(argv) == 2 and argv[0] == 'verify-planned':
        try:
            verify_native_planned(argv[1])
            return 0
        except (EffectiveKnownRefused, OwnedSourcesRefused, DestinationRefused,
                DomainPolicyError, AutoDomainPolicyError,
                ValueError, RuntimeError, OSError, UnicodeError):
            print('ERROR: original FD9 sealed HOSTLIST preimage drift',
                  file=sys.stderr)
            return 2
    if len(argv) == 4 and argv[0] == 'compose-planned':
        try:
            compose_native_planned(Path(argv[1]), Path(argv[2]), argv[3])
            return 0
        except (EffectiveKnownRefused, OwnedSourcesRefused, DestinationRefused,
                DomainPolicyError, AutoDomainPolicyError,
                ValueError, RuntimeError, OSError, UnicodeError):
            print('ERROR: original FD9 prospective HOSTLIST mismatch',
                  file=sys.stderr)
            return 2
    if len(argv) != 3 or argv[0] != 'compose':
        print('ERROR: native effective HOSTLIST invocation refused', file=sys.stderr)
        return 2
    # Portable offline builders have no native auto-owned storage. Their
    # strictly read-only no-op is required for existing Linux source tests;
    # only root on FreeBSD may read or mutate an initialized owned source.
    if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
        try:
            if read_owned(OWNED_ROOT, owner_uid=0) is None:
                return 0
        except (OwnedSourcesRefused, OSError):
            pass
        print('ERROR: native effective HOSTLIST invocation refused', file=sys.stderr)
        return 2
    try:
        compose_stage(Path(argv[1]), Path(argv[2]))
        return 0
    except (EffectiveKnownRefused, OwnedSourcesRefused, DestinationRefused,
            DomainPolicyError, AutoDomainPolicyError, ValueError, OSError):
        print('ERROR: protected effective HOSTLIST composition unavailable', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
