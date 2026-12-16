#!/usr/bin/env python3
"""S10c2b3a: original FD9 preseal and final sealed source/native witnesses.

The existing shared_apply_prepare_service is the only installed caller.
This module never creates a Config writer, journal, release, PID, or IPFW
operation. Pure compilation is NOT an authorization to activate. The original
FD9 owner must re-attest its seal, P1 and previous runtime at physical commit.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from config_projection_opnsense import registered_ids, xml_snapshot
from neutral_config_model import project, ConfigModelError
from neutral_target_compiler import compile_target_profiles, parse_original_policy, TargetCompileError
from neutral_resource_compiler import (
    compile_resources, compare_original_managed_bytes, parse_original_storage,
    ResourceCompileError)
from neutral_native_parity import NativeParity, inspect_original, NativeParityRefused
from neutral_effective_diff import EffectiveDecision, EffectiveSnapshot, plan, snapshot
from shared_apply_seal import _stat, verify_seal
from voice_profile_compiler import SERVICES

FIELDS = (
    "strategy", "youtube", "user", "telegram", "discord", "x", "sip",
    "custom", "exclude_domains", "exclude_ipset", "mode", "port", "wan")
MARKER = b"S10C2B1_ORIGINAL_INPUT_V1"
MAX_PIPE = 12 * 1024 * 1024
MAX_XML = 16 * 1024 * 1024
MAX_FILE = 4 * 1024 * 1024
_ID = re.compile(r"[a-f0-9]{32}\Z")


from shared_apply_operation import _retired_stopped_fields, AUTO_REMOVE_S10_PREPARED_PHASES


class OriginalSourceGateRefused(ValueError):
    """No user data, paths, WAN, domains, addresses or Lua in errors."""


@dataclass(frozen=True)
class SourceGateReceipt:
    mode: str
    candidate_input_sha256: str
    managed_locators: tuple[str, ...]
    status: str = "ORIGINAL_NONACTIVATING_SOURCE_MANAGED_PARITY"
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    original_args_sha256: str = ""
    native_source_map_status: str = ""
    native_profile_count: int = 0
    known_learning_count: int = 0
    final_args_sha256: str = ""
    original_seal_sha256: str = ""
    generation: str = ""
    native_candidate_sha256: str | None = None
    native: NativeParity | None = None
    effective: EffectiveSnapshot | None = None
    requested_enabled: bool | None = None


def _fixed_unclassified_reason(error: BaseException) -> str:
    """Only literal source-owned identifiers; never emit private error data."""
    kind = (type(error).__module__, type(error).__name__)
    source_codes = {
        ("config_projection_opnsense", "NativeProjectionError"): {
            "INVALID_OR_DUPLICATE_XML_NODE": "INVALID_OR_DUPLICATE_XML_NODE",
            "INVALID_XML_INPUT": "INVALID_XML_INPUT",
            "INVALID_XML": "INVALID_XML",
            "INVALID_XML_ROOT": "INVALID_XML_ROOT",
            "OPNSENSE_MODEL_MISSING_OR_DUPLICATE": "OPNSENSE_MODEL_MISSING_OR_DUPLICATE",
            "ZAPRET_MODEL_MISSING_OR_DUPLICATE": "ZAPRET_MODEL_MISSING_OR_DUPLICATE",
            "INVALID_MODEL_ATTRIBUTES": "INVALID_MODEL_ATTRIBUTES",
            "INVALID_MODEL_BRANCH": "INVALID_MODEL_BRANCH",
            "INVALID_LEGACY_VOICE_WAN": "INVALID_LEGACY_VOICE_WAN",
            "INVALID_VOICE_MODEL": "INVALID_VOICE_MODEL",
            "INVALID_REGISTRY_SOURCE": "INVALID_REGISTRY_SOURCE",
            "UNKNOWN_REGISTRY_DECLARATION": "UNKNOWN_REGISTRY_DECLARATION",
            "INVALID_REGISTRY_OPTION": "INVALID_REGISTRY_OPTION",
            "INVALID_REGISTRY_STORAGE": "INVALID_REGISTRY_STORAGE",
            "INVALID_REGISTRY_MEMBERS": "INVALID_REGISTRY_MEMBERS",
            "UNQUALIFIED_CONFIG_OWNER": "UNQUALIFIED_CONFIG_OWNER",
            "UNQUALIFIED_SAVED_CONFIG": "UNQUALIFIED_SAVED_CONFIG",
        },
        ("auto_detect_owned_sources", "OwnedSourcesRefused"): {
            "ownership_directory_unavailable": "P1_OWNERSHIP_DIRECTORY_UNAVAILABLE",
            "unsafe_ownership_directory": "P1_UNSAFE_OWNERSHIP_DIRECTORY",
            "unsafe_owned_component": "P1_UNSAFE_OWNED_COMPONENT",
            "owned_component_changed_during_read": "P1_OWNED_COMPONENT_CHANGED_DURING_READ",
            "owned_component_unreadable": "P1_OWNED_COMPONENT_UNREADABLE",
            "short_ownership_write": "P1_SHORT_OWNERSHIP_WRITE",
            "incomplete_or_foreign_owned_sources": "P1_INCOMPLETE_OR_FOREIGN_OWNED_SOURCES",
            "invalid_owned_manifest": "P1_INVALID_OWNED_MANIFEST",
            "invalid_owned_component_syntax": "P1_INVALID_OWNED_COMPONENT_SYNTAX",
            "noncanonical_owned_component": "P1_NONCANONICAL_OWNED_COMPONENT",
            "original_clean_bootstrap_authority_required": "P1_ORIGINAL_CLEAN_BOOTSTRAP_AUTHORITY_REQUIRED",
            "ownership_already_present_or_partial": "P1_OWNERSHIP_ALREADY_PRESENT_OR_PARTIAL",
            "invalid_initial_shared_destination": "P1_INVALID_INITIAL_SHARED_DESTINATION",
            "native_original_config_proof_required": "P1_NATIVE_ORIGINAL_CONFIG_PROOF_REQUIRED",
            "unsafe_initial_runtime_root": "P1_UNSAFE_INITIAL_RUNTIME_ROOT",
            "historical_epochs_preclude_clean_baseline": "P1_HISTORICAL_EPOCHS_PRECLUDE_CLEAN_BASELINE",
            "initial_native_owned_source_not_sealed": "P1_INITIAL_NATIVE_OWNED_SOURCE_NOT_SEALED",
        },
        ("auto_detect_destination_commit", "DestinationRefused"): {
            "unsafe_gui_lock_path": "P1_UNSAFE_GUI_LOCK_PATH",
            "unsafe_gui_lock_directory": "P1_UNSAFE_GUI_LOCK_DIRECTORY",
            "unsafe_gui_lock": "P1_UNSAFE_GUI_LOCK",
            "gui_writer_busy": "P1_GUI_WRITER_BUSY",
            "gui_lock_already_held": "P1_GUI_LOCK_ALREADY_HELD",
            "gui_lock_required": "P1_GUI_LOCK_REQUIRED",
        },
    }
    if kind in source_codes:
        return source_codes[kind].get(str(error), {
            ("config_projection_opnsense", "NativeProjectionError"): "ORIGINAL_PROJECTION_UNCLASSIFIED",
            ("auto_detect_owned_sources", "OwnedSourcesRefused"): "P1_OWNED_SOURCE_UNCLASSIFIED",
            ("auto_detect_destination_commit", "DestinationRefused"): "P1_DESTINATION_UNCLASSIFIED",
        }[kind])
    if kind == ("builtins", "FileNotFoundError"):
        # Only predefined artifact roles are returned, never actual paths.
        missing = error.filename
        if type(missing) is str:
            basename = Path(missing).name
            fixed = {
                "candidate.xml": "MISSING_CANDIDATE_XML",
                "plan.json": "MISSING_SOURCE_PLAN",
                "traffic.input": "MISSING_STRATEGY_INPUT",
                "target-registry.tsv": "MISSING_TARGET_REGISTRY",
                "storage-catalog.tsv": "MISSING_STORAGE_CATALOG",
                "registry.sh": "MISSING_REGISTRY_SOURCE",
                "storage.sh": "MISSING_STORAGE_SOURCE",
                "target_mode.sh": "MISSING_MODE_POLICY_SOURCE",
                "dvtws.args": "MISSING_ORIGINAL_ARGV",
                "voice.conf": "MISSING_VOICE_PROFILE",
                "voice-plan.json": "MISSING_VOICE_PLAN",
                "hostlist-exclude.txt": "MISSING_HOSTLIST_EXCLUSIONS",
                "ipset-exclude.txt": "MISSING_IPSET_EXCLUSIONS",
                "auto-detect-source-map.json": "MISSING_AUTO_SOURCE_MAP",
                "auto-domains.txt": "MISSING_AUTO_HOSTLIST",
                "ipset": "MISSING_GUI_IPSET_DIRECTORY",
                "shared-work": "MISSING_SHARED_WORK_DIRECTORY",
                "auto-detect-owned": "MISSING_P1_OWNED_DIRECTORY",
                "managed": "MISSING_MANAGED_DIRECTORY",
            }
            if basename in fixed:
                return fixed[basename]
            if Path(missing).parent.name == "managed":
                return "MISSING_MANAGED_OUTPUT"
        return "ORIGINAL_FILE_MISSING"
    return {
        ("shared_apply_seal", "SharedBundleError"): "ORIGINAL_BUNDLE_REFUSAL",
        ("voice_ipfw_adapter", "IPFWAdapterError"): "ORIGINAL_FD9_LOCK_REFUSAL",
        ("auto_detect_effective_known", "EffectiveKnownRefused"): "ORIGINAL_KNOWN_SOURCE_REFUSAL",
        ("builtins", "FileNotFoundError"): "ORIGINAL_FILE_MISSING",
        ("builtins", "PermissionError"): "ORIGINAL_FILE_DENIED",
        ("builtins", "OSError"): "ORIGINAL_OS_REFUSAL",
        ("builtins", "ValueError"): "ORIGINAL_VALUE_REFUSAL",
        ("builtins", "TypeError"): "ORIGINAL_TYPE_REFUSAL",
        ("builtins", "KeyError"): "ORIGINAL_KEY_REFUSAL",
        ("builtins", "IndexError"): "ORIGINAL_INDEX_REFUSAL",
        ("json.decoder", "JSONDecodeError"): "ORIGINAL_JSON_REFUSAL",
        ("neutral_effective_diff", "EffectiveDiffRefused"): "ORIGINAL_EFFECTIVE_REFUSAL",
        ("auto_detect_gui_hostlist", "AutoHostlistRefused"): "ORIGINAL_GUI_HOSTLIST_REFUSAL",
        ("auto_detect_origin_map", "AttributionError"): "ORIGINAL_ORIGIN_MAP_REFUSAL",
        ("shared_apply_operation", "SharedOperationError"): "ORIGINAL_SHARED_OPERATION_REFUSAL",
        ("auto_detect_epoch_receipts", "ReceiptRefused"): "ORIGINAL_P1_RECEIPT_REFUSAL",
        ("neutral_resource_compiler", "ResourceCompileError"): "RESOURCE_COMPILE_UNCLASSIFIED",
        ("neutral_target_compiler", "TargetCompileError"): "TARGET_COMPILE_UNCLASSIFIED",
        ("neutral_native_parity", "NativeParityRefused"): "NATIVE_PARITY_UNCLASSIFIED",
        ("neutral_config_model", "ConfigModelError"): "CONFIG_MODEL_UNCLASSIFIED",
    }.get(kind, 'UNCLASSIFIED_PARITY_REFUSAL')

def decode_pipe(raw: bytes) -> dict[str, bytes]:
    """Exact fixed framing: original shell uses printf %s\\0, never argv secrets."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_PIPE or not raw.endswith(b"\0"):
        raise OriginalSourceGateRefused("INVALID_ORIGINAL_PIPE")
    chunks = raw[:-1].split(b"\0")
    if len(chunks) != 1 + len(FIELDS) or chunks[0] != MARKER:
        raise OriginalSourceGateRefused("INVALID_ORIGINAL_FIELDS")
    data = dict(zip(FIELDS, chunks[1:]))
    for name in ("strategy", "youtube", "user", "exclude_domains"):
        if len(data[name]) > MAX_FILE:
            raise OriginalSourceGateRefused("INVALID_ORIGINAL_FIELD_SIZE")
    for name in ("telegram", "discord", "x", "sip", "custom", "exclude_ipset"):
        if len(data[name]) > 262144:
            raise OriginalSourceGateRefused("INVALID_ORIGINAL_FIELD_SIZE")
    if (len(data["strategy"]) > 262144 or
            data["mode"] not in (b"all", b"list", b"auto") or
            not re.fullmatch(rb"[0-9]{1,5}", data["port"]) or
            not re.fullmatch(rb"[A-Za-z][A-Za-z0-9_.:-]{0,63}", data["wan"])):
        raise OriginalSourceGateRefused("INVALID_ORIGINAL_SOURCE_SELECTOR")
    return data


def read_inherited_original_source(source_fd: int) -> bytes:
    """Bounded original NUL frame; never read source data from argv or a path."""
    if type(source_fd) is not int or source_fd < 3 or source_fd == 9:
        raise OriginalSourceGateRefused("INVALID_ORIGINAL_PIPE")
    if not stat.S_ISFIFO(os.fstat(source_fd).st_mode):
        raise OriginalSourceGateRefused("INVALID_ORIGINAL_PIPE")
    with os.fdopen(os.dup(source_fd), "rb") as stream:
        raw = stream.read(MAX_PIPE + 1)
    decode_pipe(raw)
    return raw


def _read(path: Path, uid: int, maximum: int, *, allow_empty: bool = False) -> bytes:
    """Read one existing owned single-link file with no symlink or replacement."""
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode) or before.st_uid != uid or
            before.st_mode & 0o022 or before.st_nlink != 1 or
            before.st_size > maximum or (not allow_empty and before.st_size == 0)):
        raise OriginalSourceGateRefused("UNTRUSTED_ORIGINAL_FILE")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        pinned = os.fstat(fd)
        if (pinned.st_dev, pinned.st_ino, pinned.st_size, pinned.st_mtime_ns) != (
                before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns):
            raise OriginalSourceGateRefused("ORIGINAL_FILE_CHANGED")
        data = os.read(fd, maximum + 1)
        after = os.fstat(fd)
        latest = path.lstat()
        identity = lambda value: (value.st_dev, value.st_ino, value.st_size,
                                  value.st_mtime_ns, value.st_ctime_ns)
        if len(data) != before.st_size or identity(before) != identity(after) or (
                identity(before) != identity(latest)):
            raise OriginalSourceGateRefused("ORIGINAL_FILE_CHANGED")
        return data
    finally:
        os.close(fd)


def _check_original_source_root(work: Path, owner_uid: int,
                                bound_root_sha256: str | None) -> None:
    """No root before binding; only the exact sibling pin afterwards."""
    sibling = work / "manifest.json"
    for root in (work / ".manifest.json.pending",
                 work / "release/manifest.json",
                 work / "release/.manifest.json.pending"):
        if root.exists() or root.is_symlink():
            raise OriginalSourceGateRefused("PREMATURE_OR_SECOND_ROOT_FORBIDDEN")
    if bound_root_sha256 is None:
        if sibling.exists() or sibling.is_symlink():
            raise OriginalSourceGateRefused("PREMATURE_OR_SECOND_ROOT_FORBIDDEN")
    elif (type(bound_root_sha256) is not str or
            re.fullmatch(r"[a-f0-9]{64}", bound_root_sha256) is None or
            hashlib.sha256(_read(sibling, owner_uid, 16384)).hexdigest() != bound_root_sha256):
        raise OriginalSourceGateRefused("ORIGINAL_BOUND_SOURCE_ROOT_CHANGED")


def qualify_source_to_managed(*, work: Path, sources: Path,
                              inputs: dict[str, bytes],
                              owned_known: dict[str, bytes] | None,
                              runtime_auto: bytes | None = None,
                              candidate_sha256: str | None = None,
                              owner_uid: int = 0,
                              active_managed: Path = Path(
                                  "/usr/local/etc/zapret2/runtime-v2/managed"),
                              sealed: bool = False,
                              engine_version: str | None = None,
                              bound_root_sha256: str | None = None) -> SourceGateReceipt:
    """Pure observational witness of actual producer staged files.

    The original native wrapper supplies P2-qualified owned after-images.
    This import-only function is also exercised with the genuine original
    disposable P2e generator; it has no authority or physical effects.
    """
    if (not isinstance(work, Path) or not isinstance(sources, Path) or
            not isinstance(active_managed, Path) or not work.is_absolute() or
            not sources.is_absolute() or not active_managed.is_absolute() or
            not _ID.fullmatch(work.name) or type(owner_uid) is not int or
            owner_uid < 0 or type(sealed) is not bool or type(inputs) is not dict or
            set(inputs) != set(FIELDS) or
            (bound_root_sha256 is not None and not sealed) or
            any(type(value) is not bytes for value in inputs.values())):
        raise OriginalSourceGateRefused("UNQUALIFIED_ORIGINAL_CONTEXT")
    inputs = decode_pipe(MARKER + b"\0" + b"\0".join(inputs[key] for key in FIELDS) + b"\0")
    release = work / "release"
    managed = release / "managed"
    for directory in (work.parent, work, release, managed):
        _stat(directory, owner_uid, directory=True)
    # Final observation is AFTER the one original promotion and seal.
    if sealed:
        original_seal = _read(work / "bundle-seal.json", owner_uid, 1024)
        initial_seal = verify_seal(work, owner=owner_uid)
        _check_original_source_root(work, owner_uid, bound_root_sha256)
    else:
        original_seal = None
        initial_seal = None
    xml = _read(work / "candidate.xml", owner_uid, MAX_XML)
    saved = project(xml_snapshot(xml),
                    registered_ids(_read(sources / "registry.sh", owner_uid, 128 * 1024)))
    if (saved.target_mode != inputs["mode"].decode("ascii") or
            saved.divert_port != int(inputs["port"]) or
            saved.saved_wan != inputs["wan"].decode("ascii")):
        raise OriginalSourceGateRefused("ORIGINAL_CONFIG_SOURCE_DRIFT")
    traffic = _read(work / "traffic.input", owner_uid, 262145, allow_empty=True)
    if traffic != inputs["strategy"] + b"\n":
        raise OriginalSourceGateRefused("ORIGINAL_STRATEGY_SOURCE_DRIFT")
    registry = saved.registered_sources
    expected_registry = b"".join((
        f"{row.kind}\t{row.name}\t"
        f"{'--hostlist' if row.kind == 'HOSTLIST' else '--ipset'}\t"
        f"{row.storage_key}\t{int(row.content_required)}\n").encode("ascii")
        for row in registry)
    if _read(work / "target-registry.tsv", owner_uid, 128 * 1024) != expected_registry:
        raise OriginalSourceGateRefused("ORIGINAL_REGISTRY_SOURCE_DRIFT")
    original_storage = _read(sources / "storage.sh", owner_uid, 128 * 1024)
    storage = parse_original_storage(original_storage)
    expected_catalog = b"".join((
        f"{row.storage_key}\t{row.provider}\t{row.locator}\n").encode("ascii")
        for row in storage.entries)
    if _read(work / "storage-catalog.tsv", owner_uid, 128 * 1024) != expected_catalog:
        raise OriginalSourceGateRefused("ORIGINAL_STORAGE_SOURCE_DRIFT")
    policy = parse_original_policy(_read(sources / "target_mode.sh", owner_uid, 128 * 1024))
    targets = compile_target_profiles(saved, traffic, policy)
    prepared = {
        "hostlist.youtube": inputs["youtube"],
        "hostlist.user": inputs["user"],
        "hostlist.exclude": inputs["exclude_domains"],
        "ipset.exclude": inputs["exclude_ipset"],
    }
    for service in SERVICES:
        prepared["ipset." + service] = inputs[service]
    # The original registry is extensible; an unrepresented GUI source is NOT
    # silently mapped to existing User data. Future editors require an
    # explicit same-operation source binding, otherwise fail closed.
    expected = {row.storage_key for row in storage.entries if row.provider == "managed"}
    if set(prepared) != expected | {"hostlist.exclude", "ipset.exclude"}:
        raise OriginalSourceGateRefused("ORIGINAL_MANAGED_SOURCE_SET_DRIFT")
    resources = compile_resources(
        saved, targets, storage, prepared, owned_known,
        runtime_auto=runtime_auto, voice_managed_root=active_managed)
    observed = {}
    for row in storage.entries:
        if row.provider == "managed":
            observed[row.locator] = _read(managed / row.locator, owner_uid, MAX_FILE,
                                          allow_empty=True)
    for filename in ("hostlist-exclude.txt", "ipset-exclude.txt"):
        observed[filename] = _read(managed / filename, owner_uid, MAX_FILE, allow_empty=True)
    matched = compare_original_managed_bytes(resources, storage, observed)

    # S10c2b2: S08c consumes the very SAME pure S07/S08a/S08b projections,
    # only original producer bytes (never a second argv/Voice generator).
    # Auto's candidate SHA is supplied exclusively by original native PHP
    # preflight under FD9. It is not guessed from detached XML or test data.
    final_args = _read(release / "dvtws.args", owner_uid, 262144)
    active_map = release / "auto-detect-generation.json"
    old_args = release / "dvtws.original.args"
    promoted = active_map.exists() or active_map.is_symlink()
    if promoted and (not sealed or saved.target_mode != "auto"):
        raise OriginalSourceGateRefused("UNEXPECTED_ORIGINAL_PROMOTION")
    if saved.target_mode != "auto" and (old_args.exists() or old_args.is_symlink()):
        raise OriginalSourceGateRefused("NONAUTO_OLD_ARGS_FORBIDDEN")
    if sealed and saved.target_mode == "auto" and not promoted and (
            old_args.exists() or old_args.is_symlink()):
        raise OriginalSourceGateRefused("UNFINISHED_ORIGINAL_PROMOTION")
    args = (_read(old_args, owner_uid, 262144) if promoted else final_args)
    voice_conf = _read(release / "voice.conf", owner_uid, 262144, allow_empty=True)
    voice_plan = json.loads(_read(release / "voice-plan.json", owner_uid, MAX_FILE))
    source_file = release / "auto-detect-source-map.json"
    if saved.target_mode == "auto":
        if (type(candidate_sha256) is not str or
                re.fullmatch(r"[a-f0-9]{64}", candidate_sha256) is None):
            raise OriginalSourceGateRefused("ORIGINAL_NATIVE_CANDIDATE_DIGEST_REQUIRED")
        source_map = json.loads(_read(source_file, owner_uid, MAX_FILE))
        generation = work.name
    else:
        if (candidate_sha256 is not None or source_file.exists() or
                source_file.is_symlink()):
            raise OriginalSourceGateRefused("ORIGINAL_NONAUTO_MAP_OR_DIGEST_FORBIDDEN")
        source_map = None
        generation = None
    native = inspect_original(
        requested=saved, targets=targets, resources=resources,
        strategy=traffic, original_args=args, voice_conf=voice_conf,
        voice_plan=voice_plan, source_map=source_map,
        generation=generation, candidate_sha256=candidate_sha256,
        rule_base=19000, rule_max=19099)
    if native.authorization != "NONE" or native.physical_transition_allowed:
        raise OriginalSourceGateRefused("ORIGINAL_NATIVE_PROOF_NOT_READONLY")
    if promoted:
        # Only the ORIGINAL promoter can validate its exact final native map.
        from auto_detect_origin_map import verify_learning_promotion
        active = verify_learning_promotion(work, candidate_sha256)
        if (type(active) is not dict or active.get("schema") != 3 or
                hashlib.sha256(final_args).hexdigest() != native.proposed_args_sha256):
            raise OriginalSourceGateRefused("FINAL_ORIGINAL_NATIVE_REFS_MISMATCH")
    # Recheck actual ORIGINAL producer file bytes after the entire pure
    # inspection; later original seal independently hashes this same release.
    if (args != _read(old_args if promoted else release / "dvtws.args",
                      owner_uid, 262144) or
            final_args != _read(release / "dvtws.args", owner_uid, 262144) or
            voice_conf != _read(release / "voice.conf", owner_uid, 262144,
                               allow_empty=True) or
            (saved.target_mode == "auto" and
             source_map != json.loads(_read(source_file, owner_uid, MAX_FILE)))):
        raise OriginalSourceGateRefused("ORIGINAL_NATIVE_ARTIFACT_CHANGED")
    # Re-attest the two independent input source locations and strategy file
    # before handing control to original Auto/schema2 and eventual seal.
    if (xml != _read(work / "candidate.xml", owner_uid, MAX_XML) or
            traffic != _read(work / "traffic.input", owner_uid, 262145, allow_empty=True) or
            original_storage != _read(sources / "storage.sh", owner_uid, 128 * 1024) or
            expected_registry != _read(work / "target-registry.tsv", owner_uid, 128 * 1024)):
        raise OriginalSourceGateRefused("ORIGINAL_INPUT_CHANGED_DURING_CHECK")
    # S08d must use the same S07/S08a/S08b/S08c observation. A native
    # caller must supply its independently qualified installed engine version;
    # never substitute the plugin version or an assumed upstream version.
    effective = None
    if engine_version is not None:
        if not sealed:
            raise OriginalSourceGateRefused("EFFECTIVE_SOURCE_REQUIRES_FINAL_SEAL")
        rows = (None if source_map is None else [
            [row["role"], row["status"], row.get("selector"),
             row.get("hostlist"), row.get("native_number")]
            for row in source_map["profiles"]])
        capture = voice_plan["capture"]
        effective = snapshot(
            original_native_args=args, target_mode=saved.target_mode,
            original_source_rows=rows,
            authored_selectors=tuple(
                tuple(f"<{kind}:{key}>" for kind, key in row.authored)
                for row in targets.profiles),
            saved_wan=saved.saved_wan, resolved_wan=capture["wan"],
            engine_version=engine_version, original_capture=capture,
            original_tcp=_read(release / "tcp-ports.txt", owner_uid, 8192,
                               allow_empty=True),
            original_udp=_read(release / "udp-ports.txt", owner_uid, 8192,
                               allow_empty=True),
            managed_sha256={name: hashlib.sha256(raw).hexdigest()
                            for name, raw in observed.items()})
    if sealed:
        _check_original_source_root(work, owner_uid, bound_root_sha256)
        if (verify_seal(work, owner=owner_uid) != initial_seal or
                _read(work / "bundle-seal.json", owner_uid, 1024) != original_seal or
                final_args != _read(release / "dvtws.args", owner_uid, 262144) or
                (promoted and active != verify_learning_promotion(
                    work, candidate_sha256))):
            raise OriginalSourceGateRefused("FINAL_ORIGINAL_SEAL_CHANGED")
    return SourceGateReceipt(
        saved.target_mode, hashlib.sha256(xml).hexdigest(), matched,
        original_args_sha256=native.original_args_sha256,
        native_source_map_status=native.source_map_status,
        native_profile_count=native.ordinary_native_count,
        known_learning_count=native.learning_native_count,
        status=("ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY" if sealed else
                "ORIGINAL_NONACTIVATING_SOURCE_MANAGED_PARITY"),
        final_args_sha256=hashlib.sha256(final_args).hexdigest(),
        original_seal_sha256=(hashlib.sha256(original_seal).hexdigest()
                              if original_seal is not None else ""),
        generation=work.name, native_candidate_sha256=candidate_sha256,
        native=native if effective is not None else None, effective=effective,
        requested_enabled=saved.enabled)


def _owned_under_original_p2(work: Path, uid: int, *, mode: bytes) -> dict[str, bytes] | None:
    """Read original known P1 snapshot; never replace it with generated files."""
    from auto_detect_destination_commit import (
        SHARED_FOUND_NAMES, _qualified_shared_found_batch, exclusive_destination_lock)
    from auto_detect_effective_known import _verify_planned_preimages_locked
    from auto_detect_gui_hostlist import AUTO_LOCK, AUTO_HOSTLIST
    from auto_detect_owned_sources import (
        OWNED_ROOT, KNOWN_HOSTLISTS, read_owned, _safe_dir)

    plan = json.loads(_read(work / "plan.json", uid, MAX_FILE))
    if type(plan) is not dict:
        raise OriginalSourceGateRefused("INVALID_ORIGINAL_PLAN")
    found = ("found_intent" in plan, "found_batch" in plan)
    if found[0] != found[1]:
        raise OriginalSourceGateRefused("INCOMPLETE_ORIGINAL_FOUND_PLAN")
    # All/List without Found or previously initialized P1-owned rows must
    # not require an unrelated Auto GUI directory that does not yet exist.
    # The ORIGINAL caller has already attested FD9; only a proven *absence*
    # is observed here, never unguarded P1 bytes. The accepted P1 bootstrap
    # requires that same FD9, so it cannot race this read-only absence proof.
    if (not found[0] and mode in (b"all", b"list") and
            not AUTO_LOCK.parent.exists() and
            not AUTO_LOCK.parent.is_symlink()):
        _safe_dir(OWNED_ROOT.parent, uid)
        try:
            OWNED_ROOT.lstat()
        except FileNotFoundError:
            return None
        raise OriginalSourceGateRefused("P1_OWNER_PRESENT_BUT_GUI_LOCK_ABSENT")
    with exclusive_destination_lock(AUTO_LOCK, uid):
        if found[0]:
            if (plan.get("page") != "strategies" or
                    plan.get("result") != "prepared" or
                    type(plan["found_intent"]) is not dict or
                    plan["found_intent"].get("commit_authorized") is not False):
                raise OriginalSourceGateRefused("INVALID_ORIGINAL_FOUND_INTENT")
            validated = _qualified_shared_found_batch(plan["found_batch"])
            targets = {"youtube": OWNED_ROOT / "youtube.txt",
                       "user": OWNED_ROOT / "user.txt", "auto": AUTO_HOSTLIST}
            _verify_planned_preimages_locked(
                validated, targets, owned_root=OWNED_ROOT, owner_uid=uid)
            return {name: validated[name][1] for name in KNOWN_HOSTLISTS}
        known = read_owned(OWNED_ROOT, owner_uid=uid)
        return None if known is None else {
            name: known[name].encode("utf-8") for name in KNOWN_HOSTLISTS}


def _attest_unbound_remove_prepared(record: dict) -> dict:
    """Private rollback-only admission, never an activation or replay permit."""
    from shared_apply_operation import native_attest_inert_remove_rollback
    if (type(record) is not dict or set(record) != {
            "schema", "phase", "detail", "previous", "previous_manifest"} or
            record["phase"] != "prepared" or
            record["previous_manifest"].get("schema") != 1 or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") == "1"):
        raise OriginalSourceGateRefused("S13_REMOVE_UNBOUND_PREPARED_SCOPE")
    resource = native_attest_inert_remove_rollback(record)
    if set(resource["resource"]["locations"].values()) != {"quarantine"}:
        raise OriginalSourceGateRefused("S13_REMOVE_UNBOUND_RESOURCE_LOCATION")
    return resource


def native_original_fd9(operation: str, raw_pipe: bytes,
                        candidate_sha256: str | None = None,
                        *, sealed: bool = False,
                        engine_version: str | None = None,
                        bound_record: dict | None = None,
                        staged_record: dict | None = None) -> SourceGateReceipt:
    """Only the installed original FD9 wrapper can invoke this native action."""
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_seal import WORK
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("NATIVE_ORIGINAL_FD9_REQUIRED")
    require_lifecycle_lock()
    inputs = decode_pipe(raw_pipe)
    work = WORK / operation
    root_sha = None
    if staged_record is not None:
        from shared_apply_operation import (SharedApplyOperation, _running_auto_recovery_attempt,
            native_read_auto_remove_s10_prepared)
        from neutral_root_stage import verify_original_operation_pins
        store = SharedApplyOperation(owner=0)
        if (bound_record is not None or not sealed or
                store.read() != staged_record or staged_record.get("phase") not in ("prepared",*AUTO_REMOVE_S10_PREPARED_PHASES) or
                "manifest" in staged_record or staged_record["detail"]["id"] != operation):
            raise OriginalSourceGateRefused("RUNNING_AUTO_STAGED_SOURCE_OWNER_REQUIRED")
        staged_remove = None
        if staged_record["phase"] in AUTO_REMOVE_S10_PREPARED_PHASES:
            if inputs["mode"]!=b"auto" or native_read_auto_remove_s10_prepared(staged_record)!=staged_record:
                raise OriginalSourceGateRefused("AUTO_REMOVE_STAGED_SOURCE_OWNER_REQUIRED")
        elif not _running_auto_recovery_attempt(staged_record):
            if inputs["mode"] not in (b"all", b"list"):
                raise OriginalSourceGateRefused("RUNNING_AUTO_STAGED_SOURCE_OWNER_REQUIRED")
            staged_remove = _attest_unbound_remove_prepared(staged_record)
        verify_original_operation_pins(record=staged_record, parent=WORK, owner_uid=0)
        sibling = work / "manifest.json"
        if os.path.lexists(sibling):
            root_sha = hashlib.sha256(_read(sibling, 0, 16384)).hexdigest()
        # Parity read only; binding must independently recompute exact bytes.
        _check_original_source_root(work, 0, root_sha)
    if bound_record is not None:
        from shared_apply_operation import SharedApplyOperation, _validate_running_learning_checkpoint
        from neutral_root_stage import verify_original_operation_pins
        store = SharedApplyOperation(owner=0)
        claimed = (type(bound_record) is dict and bound_record.get("phase") == "activating" and
                   bound_record.get("running_predecessor", {}).get("schema") == 2)
        if claimed:
            _validate_running_learning_checkpoint(bound_record)
        if (not sealed or type(bound_record) is not dict or
                store.read() != bound_record or (not claimed and
                    bound_record.get("phase") not in ("prepared",*AUTO_REMOVE_S10_PREPARED_PHASES)) or
                "found" in bound_record or "manifest" not in bound_record or
                bound_record["detail"]["id"] != operation):
            raise OriginalSourceGateRefused("ORIGINAL_BOUND_SOURCE_OWNER_REQUIRED")
        if bound_record["phase"] in AUTO_REMOVE_S10_PREPARED_PHASES:
            from shared_apply_operation import native_read_auto_remove_s10_prepared
            if inputs["mode"]!=b"auto" or native_read_auto_remove_s10_prepared(bound_record)!=bound_record:
                raise OriginalSourceGateRefused("AUTO_REMOVE_BOUND_SOURCE_OWNER_REQUIRED")
        verify_original_operation_pins(record=bound_record, parent=WORK, owner_uid=0)
        root_sha = bound_record["manifest"]["root_sha256"]
    known = _owned_under_original_p2(work, 0, mode=inputs["mode"])
    auto_bytes = None
    # Shared Auto is a runtime provider, NOT a managed hostlist and never
    # becomes an implicit learner. Only read its native source if referenced.
    if b"<HOSTLIST:auto>" in inputs["strategy"]:
        auto_bytes = _read(Path("/usr/local/etc/zapret2/ipset/auto-domains.txt"),
                           0, MAX_FILE, allow_empty=True)
    receipt = qualify_source_to_managed(
        work=work, sources=Path(__file__).parent, inputs=inputs,
        owned_known=known, runtime_auto=auto_bytes,
        candidate_sha256=candidate_sha256, owner_uid=0, sealed=sealed,
        engine_version=engine_version,
        **({"bound_root_sha256": root_sha} if root_sha is not None else {}))
    require_lifecycle_lock()
    if bound_record is not None:
        verify_original_operation_pins(record=bound_record, parent=WORK, owner_uid=0)
        if (store.read() != bound_record or (bound_record["phase"] in AUTO_REMOVE_S10_PREPARED_PHASES and
                native_read_auto_remove_s10_prepared(bound_record)!=bound_record)):
            raise OriginalSourceGateRefused("ORIGINAL_BOUND_SOURCE_OWNER_CHANGED")
    if staged_record is not None:
        verify_original_operation_pins(record=staged_record, parent=WORK, owner_uid=0)
        _check_original_source_root(work, 0, root_sha)
        if (store.read() != staged_record or
                (staged_record["phase"] in AUTO_REMOVE_S10_PREPARED_PHASES and
                 native_read_auto_remove_s10_prepared(staged_record)!=staged_record) or
                (staged_remove is not None and
                 _attest_unbound_remove_prepared(staged_record) != staged_remove)):
            raise OriginalSourceGateRefused("RUNNING_AUTO_STAGED_SOURCE_OWNER_CHANGED")
    return receipt



def _s10_native_bound_engine_readback() -> dict:
    """Reuse the original setup guard under inherited FD9, not a new reader.

    The guard lives immediately above this backend directory. Do not use a
    caller-provided version, display-only tag, env override or new lock.
    """
    parent = str(Path(__file__).resolve().parent.parent)
    sys.path.insert(0, parent)
    try:
        from extra_resources_upstream_guard import native_bound_engine_for_s10_readback
        return native_bound_engine_for_s10_readback()
    except (ImportError, ValueError, RuntimeError, OSError) as exc:
        # Existing disposable-only diagnostic switch; not an authorization,
        # retry, or change to the guard. Only exact source-owned constants.
        if os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1":
            allowed = {
                "INSTALLED_ENGINE_CONTEXT_INVALID", "INSTALLED_ENGINE_SETUP_UNFINISHED",
                "INSTALLED_ENGINE_UNSAFE_IDENTITY", "INSTALLED_ENGINE_RELEASE_MARKER_INVALID",
                "ORIGINAL_RELEASE_RECORD_INVALID", "INSTALLED_ENGINE_TAG_HEAD_MISMATCH",
                "INSTALLED_ENGINE_ELF_UNQUALIFIED", "INSTALLED_ENGINE_BOUND_RECORD_MISMATCH",
                "INSTALLED_ENGINE_IDENTITY_CHANGED", "INSTALLED_ENGINE_IDENTITY_UNQUALIFIED",
                "INSTALLED_ENGINE_GIT_IDENTITY_CHANGED", "INSTALLED_ENGINE_MARKER_IDENTITY_CHANGED",
                "INSTALLED_ENGINE_FILE_IDENTITY_CHANGED", "INSTALLED_ENGINE_RUNTIME_DIR_CHANGED",
                "INSTALLED_ENGINE_RECHECK_PROOF_CHANGED",
                "INSTALLED_ENGINE_GIT_DIR_CHANGED", "INSTALLED_ENGINE_BINARIES_DIR_CHANGED",
                "INSTALLED_ENGINE_MY_DIR_CHANGED", "INSTALLED_ENGINE_STATE_DIR_CHANGED",
                "S10_ORIGINAL_BOUND_ENGINE_REQUIRED",
            }
            node = exc
            for index in range(3):
                if node is None:
                    break
                token = str(node)
                print("S11_ENGINE_DIAGNOSTIC=" + str(index) + ":" +
                      (token if token in allowed else "REDACTED"),
                      file=sys.stderr, flush=True)
                node = node.__cause__
        raise OriginalSourceGateRefused("S10_BOUND_ENGINE_UNQUALIFIED") from None
    finally:
        sys.path.pop(0)


def native_original_bound_effective_fd9(
        operation: str, raw_pipe: bytes,
        candidate_sha256: str | None = None, *,
        bound_record: dict | None = None,
        staged_record: dict | None = None) -> SourceGateReceipt:
    """Strict opt-in S10 source → genuine bound engine → S08d, read-only.

    No original Apply path calls this automatically: current legacy Apply and
    the S10 activation fence are unchanged. This original-FD9 bridge refuses
    before producing an effective witness unless the ORIGINAL setup record
    and real sealed original source both qualify.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("NATIVE_ORIGINAL_FD9_REQUIRED")
    require_lifecycle_lock()
    bound = _s10_native_bound_engine_readback()
    keys = {"engine_version", "source_commit", "engine_sha256", "status",
            "authorization", "physical_transition_allowed",
            "build_provenance_verified"}
    if (type(bound) is not dict or set(bound) != keys or
            bound["status"] != "S10_ORIGINAL_BOUND_ENGINE_VERSION_READ_ONLY" or
            bound["authorization"] != "NONE" or
            bound["physical_transition_allowed"] is not False or
            bound["build_provenance_verified"] is not False or
            type(bound["engine_version"]) is not str or
            re.fullmatch(r"v[0-9]+(?:\.[0-9]+)+", bound["engine_version"]) is None or
            type(bound["source_commit"]) is not str or
            re.fullmatch(r"[a-f0-9]{40}", bound["source_commit"]) is None or
            type(bound["engine_sha256"]) is not str or
            re.fullmatch(r"[a-f0-9]{64}", bound["engine_sha256"]) is None):
        raise OriginalSourceGateRefused("S10_BOUND_ENGINE_UNQUALIFIED")
    source = native_original_fd9(
        operation, raw_pipe, candidate_sha256, sealed=True,
        engine_version=bound["engine_version"],
        **({"bound_record": bound_record} if bound_record is not None else {}),
        **({"staged_record": staged_record} if staged_record is not None else {}))
    if (type(source) is not SourceGateReceipt or
            source.generation != operation or
            source.status != "ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY" or
            source.authorization != "NONE" or
            source.physical_transition_allowed is not False or
            type(source.native) is not NativeParity or
            type(source.effective) is not EffectiveSnapshot or
            source.effective.status != "DETACHED_EFFECTIVE_INPUT_ONLY" or
            source.effective.authorization != "NONE" or
            source.effective.physical_transition_allowed is not False or
            source.effective.argv_sha256 != source.original_args_sha256 or
            source.native.original_args_sha256 != source.original_args_sha256 or
            not re.fullmatch(r"[a-f0-9]{64}", source.original_seal_sha256)):
        raise OriginalSourceGateRefused("S10_EFFECTIVE_SOURCE_UNQUALIFIED")
    if bound != _s10_native_bound_engine_readback():
        raise OriginalSourceGateRefused("S10_BOUND_ENGINE_CHANGED")
    require_lifecycle_lock()
    return source




@dataclass(frozen=True)
class FoundPreparedSourceReceipt:
    """Read-only joint source/CAS evidence, NOT a durable root or commit grant."""

    source: SourceGateReceipt
    plan_sha256: str
    config_base_sha256: str
    config_candidate_sha256: str
    status: str = "ORIGINAL_FOUND_PREPARED_SOURCE_ONLY"
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    promotion_allowed: bool = False
    final_original_fd9_reattest_required: bool = True


def native_attest_found_prepared_fd9(
        operation: str, raw_pipe: bytes, config_fd: int, *,
        _expected_record: dict | None = None) -> FoundPreparedSourceReceipt:
    """Join the existing Found WAL/CAS to the original sealed S08d source.

    Import-only, called with the genuine inherited Config FD and original
    FD9. No PHP Config lock acquisition in this child, no recursive P2,
    no root stage/bind, no new WAL or writes. This is not a proof of current
    Config revision or previous runtime: the original Config owner must
    supply those at the future combined binding/commit. Only the explicit
    internal binding path may supply the exact expected WAL with old pin.
    A staged candidate is still forbidden by the original source reader.
    """
    from auto_detect_destination_commit import (
        _native_found_wal_context, _qualified_shared_found_batch,
        exclusive_destination_lock)
    from auto_detect_effective_known import _verify_planned_preimages_locked
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    try:
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(operation) is not str or not _ID.fullmatch(operation) or
                type(config_fd) is not int or config_fd < 3):
            raise OriginalSourceGateRefused("S10_FOUND_NATIVE_LOCK_REQUIRED")
        require_lifecycle_lock()
        inputs = decode_pipe(raw_pipe)
        store, record, raw, rows, targets, attest = _native_found_wal_context(
            operation, config_fd)
        if (type(record) is not dict or record.get("phase") != "prepared" or
                "manifest" in record or
                (_expected_record is None and "previous_manifest" in record) or
                (_expected_record is not None and record != _expected_record) or
                record["detail"]["id"] != operation or
                type(raw) is not bytes or
                hashlib.sha256(raw).hexdigest() != record["found"]["plan_sha256"]):
            raise OriginalSourceGateRefused("S10_FOUND_PREPARED_REQUIRED")
        detail = record["detail"]
        if (record.get("previous") is not None and
                record["previous"]["candidate"] != detail["base"]):
            raise OriginalSourceGateRefused("S10_FOUND_PREVIOUS_CONFIG_MISMATCH")
        verified = _qualified_shared_found_batch(rows)

        def recheck():
            # The shared source reader takes this SAME P2 lock itself.
            # Never keep it held across that call or wait on Config here.
            with exclusive_destination_lock(AUTO_LOCK, 0):
                if store.read() != record or attest() is not True:
                    raise OriginalSourceGateRefused("S10_FOUND_WAL_OR_SEAL_CHANGED")
                _verify_planned_preimages_locked(
                    verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
                if "previous_manifest" in record:
                    from neutral_root_stage import _verify_original_pinned_root
                    _verify_original_pinned_root(
                        detail=record["previous"], binding=record["previous_manifest"],
                        parent=WORK, owner_uid=0)
                if (attest() is not True or store.read() != record or
                        _read(WORK / operation / "plan.json", 0, MAX_FILE) != raw):
                    raise OriginalSourceGateRefused("S10_FOUND_WAL_OR_SEAL_CHANGED")
                seal_digest = hashlib.sha256(_read(
                    WORK / operation / "bundle-seal.json", 0, 1024)).hexdigest()
                if attest() is not True or store.read() != record:
                    raise OriginalSourceGateRefused("S10_FOUND_WAL_OR_SEAL_CHANGED")
                return seal_digest

        seal = recheck()
        digest = detail["candidate"] if inputs["mode"] == b"auto" else None
        source = native_original_bound_effective_fd9(operation, raw_pipe, digest)
        if (type(source) is not SourceGateReceipt or
                source.native_candidate_sha256 != digest or
                source.generation != operation or
                source.mode != inputs["mode"].decode("ascii") or
                source.status != "ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY" or
                source.authorization != "NONE" or
                source.physical_transition_allowed is not False or
                type(source.native) is not NativeParity or
                type(source.effective) is not EffectiveSnapshot or
                type(source.requested_enabled) is not bool or
                source.original_seal_sha256 != seal or recheck() != seal):
            raise OriginalSourceGateRefused("S10_FOUND_SOURCE_CHANGED")
        require_lifecycle_lock()
        return FoundPreparedSourceReceipt(
            source, record["found"]["plan_sha256"], detail["base"], detail["candidate"])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        raise OriginalSourceGateRefused("S10_FOUND_PREPARED_SOURCE_REFUSED") from None


def native_bind_found_prepared_fd9(operation: str, raw_pipe: bytes,
                                   config_fd: int, *, config_digest: str):
    """Attach one candidate root to the existing Found PREPARED only.

    The existing native Config owner supplies its fresh whole-model base
    digest under inherited FD4. Reuse original FD9, P2 and sealed source.
    The original source reader forbids an existing root: obtain that typed
    receipt BEFORE staging, then re-attest seal/CAS/root without bypassing
    that fence. This import-only step grants no physical authorization.
    """
    from auto_detect_destination_commit import (
        _native_found_wal_context, _qualified_shared_found_batch,
        exclusive_destination_lock)
    from auto_detect_effective_known import _verify_planned_preimages_locked
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT
    from neutral_root_stage import (
        attest_prepared_source_root, _stage_candidate, _verify_original_pinned_root)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    try:
        require_lifecycle_lock()
        store, before, raw, rows, targets, attest = _native_found_wal_context(
            operation, config_fd)
        if (type(config_digest) is not str or
                not re.fullmatch(r"[a-f0-9]{64}", config_digest) or
                before["phase"] != "prepared" or "manifest" in before or
                before["detail"]["base"] != config_digest):
            raise OriginalSourceGateRefused("S10_FOUND_BIND_BASE_REQUIRED")
        engine = _s10_native_bound_engine_readback()
        first = native_attest_found_prepared_fd9(
            operation, raw_pipe, config_fd, _expected_record=before)
        source = first.source
        detail = before["detail"]
        plan_sha = hashlib.sha256(raw).hexdigest()
        if (first.plan_sha256 != plan_sha or
                first.config_base_sha256 != config_digest or
                first.config_candidate_sha256 != detail["candidate"] or
                first.authorization != "NONE" or first.physical_transition_allowed or
                first.promotion_allowed or store.read() != before or
                _s10_native_bound_engine_readback() != engine):
            raise OriginalSourceGateRefused("S10_FOUND_BIND_SOURCE_CHANGED")
        enabled = source.requested_enabled
        schema3 = (source.mode == "auto" and
                   source.final_args_sha256 != source.original_args_sha256)
        if schema3 != (source.mode == "auto" and enabled):
            raise OriginalSourceGateRefused("S10_FOUND_BIND_SCHEMA_CHANGED")
        candidate = attest_prepared_source_root(
            source=source, candidate_sha256=detail["candidate"], enabled=enabled,
            parent=WORK, journal_root=store.root, owner_uid=0,
            found_plan_sha256=plan_sha)
        verified = _qualified_shared_found_batch(rows)

        def recheck_locked(expected):
            # No source reader or Config acquisition inside this P2 section.
            if (store.read() != expected or attest() is not True or
                    _read(WORK / operation / "plan.json", 0, MAX_FILE) != raw or
                    hashlib.sha256(_read(
                        WORK / operation / "bundle-seal.json", 0, 1024)
                    ).hexdigest() != source.original_seal_sha256):
                raise OriginalSourceGateRefused("S10_FOUND_BIND_WAL_OR_SEAL_CHANGED")
            _verify_planned_preimages_locked(
                verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            for pin, key in (("previous_manifest", "previous"),
                             ("manifest", "detail")):
                if pin in expected:
                    _verify_original_pinned_root(
                        detail=expected[key], binding=expected[pin],
                        parent=WORK, owner_uid=0)
            if attest() is not True or store.read() != expected:
                raise OriginalSourceGateRefused("S10_FOUND_BIND_WAL_CHANGED")

        # The ordinary S10a writer does not acquire P2. Keep original
        # Config->P2 held across staging, binding and final CAS verification.
        with exclusive_destination_lock(AUTO_LOCK, 0):
            recheck_locked(before)
            staged = _stage_candidate(
                generation=operation, candidate=candidate, effective=source.effective,
                native=source.native, mode=source.mode, enabled=enabled,
                parent=WORK, journal_root=store.root, owner_uid=0, schema3=schema3,
                found_plan_sha256=plan_sha)
            recheck_locked(before)
            if (staged.root_sha256 != candidate.sha256 or
                    staged.original_seal_sha256 != source.original_seal_sha256):
                raise OriginalSourceGateRefused("S10_FOUND_STAGED_SOURCE_CHANGED")
            bound = store.bind_prepared_manifest(
                generation=operation, effective=source.effective, native=source.native,
                mode=source.mode, enabled=enabled, shared_work_parent=WORK,
                schema3=schema3, found_plan_sha256=plan_sha)
            expected = dict(before, manifest={
                "schema": 2 if schema3 else 1, "generation": operation,
                "root_sha256": staged.root_sha256,
                "seal_sha256": staged.original_seal_sha256,
                "candidate_sha256": detail["candidate"]})
            if bound != expected:
                raise OriginalSourceGateRefused("S10_FOUND_BOUND_SOURCE_CHANGED")
            recheck_locked(expected)
        if (_s10_native_bound_engine_readback() != engine or
                store.read() != expected or attest() is not True):
            raise OriginalSourceGateRefused("S10_FOUND_BIND_ENGINE_OR_OWNER_CHANGED")
        # No service/Config/P1 operation follows from this receipt.
        return first, staged
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        raise OriginalSourceGateRefused("S10_FOUND_BIND_REFUSED") from None


def _bind_original_prepared_source(*, store, parent: Path, before: dict,
                                   source: SourceGateReceipt,
                                   read_config, config_receipt: dict, resume_staged: bool = False):
    """One original WAL + sibling writer, with the same source in memory.

    The native wrapper fixes the work/journal paths and uses the original
    locked PHP preflight. The parameters here permit disposable tests of
    the same original atomic staging and binding, never another writer.
    Found has its own durable phase family and is deliberately excluded
    until that existing WAL can bind before its first P1/Config mutation.
    """
    from neutral_root_stage import attest_prepared_source_root, _stage_candidate
    from neutral_root_bound_preflight import _attest_bound_candidate
    from neutral_schema3_saved_wan_preimage import _qualified_config
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    if (type(before) is not dict or before.get("phase") not in ("prepared",*AUTO_REMOVE_S10_PREPARED_PHASES) or
            "found" in before or "manifest" in before or
            store.read() != before or type(source) is not SourceGateReceipt or
            source.generation != before["detail"]["id"] or
            type(source.requested_enabled) is not bool):
        raise OriginalSourceGateRefused("S10_ORIGINAL_PREPARED_REQUIRED")
    detail = before["detail"]
    enabled = source.requested_enabled
    generation = detail["id"]
    identity = _qualified_config(config_receipt, detail, enabled)
    # A changed Found source still requires the original Found WAL. Only
    # the verified schema1 managed path may retain a no-write P1 preview.
    plan = json.loads(_read(parent / generation / "plan.json",
                            store.owner, MAX_FILE))
    if type(plan) is not dict:
        raise OriginalSourceGateRefused("S10_FOUND_PREPARED_NOT_ORDINARY")
    if "found_intent" in plan or "found_batch" in plan:
        from auto_detect_destination_commit import _managed_unchanged_found_rows
        if (before.get("previous_manifest", {}).get("schema") != 1 or
                source.mode not in ("all", "list") or not enabled or
                not detail["changed_fields"] or detail["base"] == detail["candidate"]):
            raise OriginalSourceGateRefused("S10_FOUND_PREPARED_NOT_ORDINARY")
        _managed_unchanged_found_rows(plan)
    schema3 = (source.mode == "auto" and
               source.final_args_sha256 != source.original_args_sha256)
    if schema3 != (source.mode == "auto" and enabled):
        raise OriginalSourceGateRefused("S10_ORIGINAL_PROMOTION_MISMATCH")

    auto_remove=before["phase"] in AUTO_REMOVE_S10_PREPARED_PHASES
    if auto_remove:
        from shared_apply_operation import native_read_auto_remove_s10_prepared
        if (not resume_staged or not schema3 or not enabled or
                native_read_auto_remove_s10_prepared(before)!=before):
            raise OriginalSourceGateRefused("AUTO_REMOVE_PREPARED_SOURCE_SCOPE")
    remove_resume = None
    if resume_staged and not schema3:
        if not enabled or source.mode not in ("all", "list"):
            raise OriginalSourceGateRefused("S13_REMOVE_STAGED_BIND_SCOPE")
        remove_resume = _attest_unbound_remove_prepared(before)

    def recheck_config(expected_record):
        require_lifecycle_lock()
        if (store.read() != expected_record or
                _qualified_config(read_config(), detail, enabled) != identity or
                store.read() != expected_record):
            raise OriginalSourceGateRefused("S10_PREPARED_CONFIG_CHANGED")
        if auto_remove and native_read_auto_remove_s10_prepared(expected_record)!=expected_record:
            raise OriginalSourceGateRefused("AUTO_REMOVE_PREPARED_SOURCE_CHANGED")
        if remove_resume is not None:
            from shared_apply_operation import native_attest_inert_remove_rollback
            if native_attest_inert_remove_rollback(expected_record) != remove_resume:
                raise OriginalSourceGateRefused("S13_REMOVE_STAGED_RESOURCE_CHANGED")

    # Original S10a compiler authenticates exact original plan/XML/seal and
    # actual S08c/S08d bytes, not a caller-created root or extra receipt file.
    candidate = attest_prepared_source_root(
        source=source, candidate_sha256=detail["candidate"], enabled=enabled,
        parent=parent, journal_root=store.root, owner_uid=store.owner)
    recheck_config(before)
    common = dict(generation=generation, effective=source.effective,
                  native=source.native, mode=source.mode, enabled=enabled,
                  parent=parent, journal_root=store.root, owner_uid=store.owner,
                  schema3=schema3)
    if resume_staged:
        from shared_apply_operation import _running_auto_recovery_attempt
        from neutral_root_stage import attest_staged_candidate
        if (remove_resume is None and not auto_remove and
                not (_running_auto_recovery_attempt(before) and schema3 and enabled)):
            raise OriginalSourceGateRefused("RUNNING_AUTO_STAGED_BIND_SCOPE_REFUSED")
        sibling = parent / generation / "manifest.json"
        if os.path.lexists(sibling):
            # Complete staged sibling only; pending scratch stays fenced.
            staged = attest_staged_candidate(**common)
            if (staged.root_sha256 != candidate.sha256 or
                    staged.original_seal_sha256 != source.original_seal_sha256):
                raise OriginalSourceGateRefused("RUNNING_AUTO_STAGED_ROOT_CHANGED")
        else:
            staged = _stage_candidate(candidate=candidate, **common)
    else:
        staged = _stage_candidate(candidate=candidate, **common)
    # If any proof is lost after staging, leave its actual evidence for the
    # original PREPARED recovery. Never delete it or silently activate old.
    recheck_config(before)
    bound = store.bind_prepared_manifest(
        generation=generation, effective=source.effective,
        native=source.native, mode=source.mode, enabled=enabled,
        shared_work_parent=parent, schema3=schema3)
    expected = dict(before, manifest={
        "schema": 2 if schema3 else 1, "generation": generation,
        "root_sha256": staged.root_sha256,
        "seal_sha256": staged.original_seal_sha256,
        "candidate_sha256": detail["candidate"]})
    if bound != expected:
        raise OriginalSourceGateRefused("S10_ORIGINAL_BINDING_CHANGED")
    receipt = _attest_bound_candidate(**common)
    if (receipt.root_sha256 != candidate.sha256 or
            receipt.original_seal_sha256 != source.original_seal_sha256 or
            receipt.original_candidate_sha256 != detail["candidate"] or
            receipt.authorization != "NONE" or
            receipt.physical_transition_allowed is not False or
            receipt.promotion_allowed is not False):
        raise OriginalSourceGateRefused("S10_ORIGINAL_BOUND_ROOT_UNQUALIFIED")
    recheck_config(bound)
    return receipt


def native_bind_original_prepared_fd9(operation: str, raw_pipe: bytes, *, resume_staged: bool = False):
    """Bind the actual original sealed source to the actual PREPARED owner.

    Import-only transaction step for the existing Apply owner; no public
    command, configd verb, second FD9, Config writer or activation. The
    ordinary unbound Apply dispatcher is not switched until its physical
    rollback and the separate Found phase are qualified.
    """
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_seal import WORK
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("NATIVE_ORIGINAL_FD9_REQUIRED")
    require_lifecycle_lock()
    inputs = decode_pipe(raw_pipe)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") not in ("prepared",*AUTO_REMOVE_S10_PREPARED_PHASES) or
            "found" in before or "manifest" in before or
            before["detail"]["id"] != operation or
            (before["phase"] in AUTO_REMOVE_S10_PREPARED_PHASES and
             (not resume_staged or inputs["mode"]!=b"auto"))):
        raise OriginalSourceGateRefused("S10_ORIGINAL_PREPARED_REQUIRED")
    detail = before["detail"]

    def read_config():
        return _native_preflight(operation, detail["page"])

    # Reuse original native PHP under native Config lock and inherited FD9.
    # Derive the logical digest from PHP, not XML hashing or user arguments.
    config = read_config()
    if type(config) is not dict or config.get("enabled") not in ("0", "1"):
        raise OriginalSourceGateRefused("S10_PREPARED_CONFIG_UNQUALIFIED")
    enabled = config["enabled"] == "1"
    _qualified_config(config, detail, enabled)
    source = native_original_bound_effective_fd9(
        operation, raw_pipe, detail["candidate"] if inputs["mode"] == b"auto" else None,
        **({"staged_record": before} if resume_staged else {}))
    if source.requested_enabled is not enabled:
        raise OriginalSourceGateRefused("S10_PREPARED_CONFIG_ENABLED_MISMATCH")
    receipt = _bind_original_prepared_source(
        store=store, parent=WORK, before=before, source=source,
        read_config=read_config, config_receipt=config,
        **({"resume_staged": True} if resume_staged else {}))
    # Retain this same typed source in memory for the future existing owner
    # semantic preflight; do not turn the immutable pin into a Start permit.
    return source, receipt



def _saved_start_bound_receipt_qualified(source, receipt, bound: object,
                                       before: object, operation: str) -> bool:
    """Check S10's real BOUND receipt, never its earlier PREPARED witness."""
    from neutral_root_bound_preflight import BoundRootReceipt

    if (type(source) is not SourceGateReceipt or source.mode != "auto" or
            source.requested_enabled is not True or source.generation != operation or
            source.authorization != "NONE" or source.physical_transition_allowed or
            type(before) is not dict or type(bound) is not dict or
            type(receipt) is not BoundRootReceipt or
            receipt.status != "PREPARED_ORIGINAL_BOUND_READ_ONLY" or
            receipt.authorization != "NONE" or
            receipt.physical_transition_allowed or receipt.promotion_allowed or
            receipt.reattest_under_original_fd9 is not True or
            receipt.native_owner_preflight_required is not True or
            receipt.generation != operation or
            type(bound.get("manifest")) is not dict or
            bound.get("phase") != "prepared" or
            {k: v for k, v in bound.items() if k != "manifest"} != before or
            bound["manifest"].get("schema") != 2 or
            bound["manifest"].get("generation") != operation or
            bound["manifest"].get("candidate_sha256") != before["detail"]["candidate"] or
            source.native_candidate_sha256 != before["detail"]["candidate"] or
            receipt.root_sha256 != bound["manifest"].get("root_sha256") or
            receipt.original_seal_sha256 != bound["manifest"].get("seal_sha256") or
            receipt.original_candidate_sha256 != before["detail"]["candidate"]):
        raise OriginalSourceGateRefused("S11_SAVED_START_BOUND_RECEIPT_CHANGED")
    return True


def native_bind_saved_start_prepared_fd9(operation: str, raw_pipe: bytes, *, resume_staged: bool = False) -> None:
    _native_bind_auto_successor_prepared_fd9(operation, raw_pipe, changed=False,
        **({"resume_staged": True} if resume_staged else {}))



def _resume_saved_start_frame(xml: bytes) -> bytes:
    """Reproduce the existing native template + shell input in scratch only."""
    import tempfile
    from shared_apply_render import canonical_rendered_images
    config = canonical_rendered_images(xml)["zapret.conf"]
    if not 0 < len(config) <= MAX_XML:
        raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_TEMPLATE_REFUSED")
    script = (
        '. "$1" || exit 69\n'
        'config_load "$2" || exit 69\n'
        'printf "S10C2B1_ORIGINAL_INPUT_V1\\0"\n'
        'printf "%s\\0" "${TRAFFIC_ARGS:-}" "${YOUTUBE_DOMAINS:-}" "${USER_DOMAINS:-}" '
        '"${TELEGRAM_IPS:-}" "${DISCORD_IPS:-}" "${X_IPS:-}" "${SIP_IPS:-}" '
        '"${CUSTOM_IPS:-}" "${EXCLUDE_DOMAINS:-}" "${EXCLUDE_IPSET:-}" '
        '"${HOSTLIST_MODE:-}" "${DIVERT_PORT:-}" "${WAN_IF:-}"\n')
    with tempfile.TemporaryDirectory(prefix="zapret-resume-source-") as directory:
        path = Path(directory) / "zapret.conf"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(config)
        result = subprocess.run(
            ["/bin/sh", "-c", script, "zapret-resume-source",
             str(Path(__file__).parent / "config.sh"), str(path)],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
            env={"PATH":"/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin",
                 "LC_ALL":"C"}, check=False)
    if result.returncode != 0 or result.stderr:
        raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_TEMPLATE_REFUSED")
    decode_pipe(result.stdout)
    return result.stdout


def _transferred_saved_config_identity(xml: bytes, saved: bytes, schema: bytes,
                                       schema_path: Path) -> bool:
    """Only called after the original transferred WAL/seal qualification."""
    from config_projection_opnsense import cold_saved_config_identity, NativeProjectionError
    from neutral_schema3_quiescent_preimage import _safe_empty_directory
    try:
        sealed_identity = cold_saved_config_identity(xml, schema)
    except NativeProjectionError as error:
        if str(error) != "COLD_CONFIG_MODEL_METADATA":
            raise
        # The sealed image was byte-identical to native saved Config at
        # transfer. BaseModel can persist its initial 0.0.0 until Boot.
        # Only that initial version of schema 2.0.0 may use this existing
        # canonicalization exception; no arbitrary older model or custom
        # migration. A current sealed version cannot downgrade to zero.
        _safe_empty_directory(schema_path.parent / "Migrations", 0)
        sealed_identity = cold_saved_config_identity(xml, schema, pristine_zero_version=True)
        live_identity = cold_saved_config_identity(saved, schema, pristine_zero_version=True)
        _safe_empty_directory(schema_path.parent / "Migrations", 0)
    else:
        live_identity = cold_saved_config_identity(saved, schema)
    return sealed_identity == live_identity


def transferred_saved_config_fd4(xml: bytes, config_fd: int) -> tuple:
    """Read-only identity of an already authenticated saved recovery image.

    The caller owns the original recovery WAL, seal and FD9/FD4.
    Compare the held Config, never a new Config reader or writer.
    Return exact observed bytes, inode identity and schema for race checks.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock
    if type(config_fd) is not int or config_fd != 4 or not 0 < len(xml) <= MAX_XML:
        raise OriginalSourceGateRefused("RUNNING_AUTO_RECOVERY_CONFIG_FD4_SCOPE")
    def pin(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mode, info.st_uid,
                info.st_gid, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)
    def read_image():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        info = os.fstat(config_fd)
        if not 0 < info.st_size <= MAX_XML:
            raise OriginalSourceGateRefused("RUNNING_AUTO_RECOVERY_CONFIG_FD4_SIZE")
        raw = os.pread(config_fd, info.st_size + 1, 0)
        if len(raw) != info.st_size or pin(os.fstat(config_fd)) != pin(info):
            raise OriginalSourceGateRefused("RUNNING_AUTO_RECOVERY_CONFIG_FD4_CHANGED")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        return raw, pin(info)
    first = read_image()
    schema = None
    if xml != first[0]:
        path = Path("/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml")
        schema = _read(path, 0, 65536)
        if (not _transferred_saved_config_identity(xml, first[0], schema, path) or
                _read(path, 0, 65536) != schema):
            raise OriginalSourceGateRefused("RUNNING_AUTO_RECOVERY_CONFIG_FD4_CHANGED")
    if read_image() != first:
        raise OriginalSourceGateRefused("RUNNING_AUTO_RECOVERY_CONFIG_FD4_CHANGED")
    return first + (schema,)



def native_bind_auto_remove_recovery_prepared_fd9(operation: str) -> dict:
    """Original S10 binding of the one durable fresh Remove recovery ID.

    Read-only original historical proof is joined before and after binding.
    Complete staged sibling can resume; incomplete sibling remains fenced.
    An already bound retry reattests exact root with no second WAL write.
    No ordinary semantic Start permit is produced by this function.
    """
    from shared_apply_operation import SharedApplyOperation, native_read_auto_remove_recovery_prepared
    from auto_detect_effective_known import native_auto_remove_restore_tree_original_fd9
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from neutral_root_bound_preflight import _attest_bound_candidate
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    before=native_read_auto_remove_recovery_prepared(operation)
    history=before["auto_remove_recovery"]["restored_record"]
    trial=history["detail"]["id"]
    work=WORK/operation
    detail=before["detail"]

    def observe(expected):
        require_lifecycle_lock()
        if (native_read_auto_remove_recovery_prepared(operation)!=expected or
                native_auto_remove_restore_tree_original_fd9(trial,verify_only=True)!=
                    {"result":"resources-qualified","id":trial} or
                native_read_auto_remove_recovery_prepared(operation)!=expected):
            raise OriginalSourceGateRefused("AUTO_REMOVE_BIND_HISTORY_CHANGED")
        xml=_capture_file(work/"candidate.xml",MAX_XML,0)
        saved=_capture_file(CONFIG_PATH,MAX_XML)
        config=_native_preflight(operation,"strategies")
        _qualified_config(config,detail,True)
        if (xml!=saved or _capture_file(work/"candidate.xml",MAX_XML,0)!=xml or
                _capture_file(CONFIG_PATH,MAX_XML)!=saved or
                _native_preflight(operation,"strategies")!=config or
                native_read_auto_remove_recovery_prepared(operation)!=expected):
            raise OriginalSourceGateRefused("AUTO_REMOVE_BIND_SAVED_CONFIG_CHANGED")
        return xml,config

    first=observe(before)
    raw=_resume_saved_start_frame(first[0])
    if observe(before)!=first:
        raise OriginalSourceGateRefused("AUTO_REMOVE_BIND_PREIMAGE_CHANGED")
    if "manifest" in before:
        source=native_original_bound_effective_fd9(operation,raw,detail["candidate"],bound_record=before)
        receipt=_attest_bound_candidate(generation=operation,effective=source.effective,
            native=source.native,mode="auto",enabled=True,parent=WORK,
            journal_root=SharedApplyOperation(owner=0).root,owner_uid=0,schema3=True)
    else:
        source,receipt=native_bind_original_prepared_fd9(operation,raw,resume_staged=True)
    result=native_read_auto_remove_recovery_prepared(operation)
    if ({key:value for key,value in result.items() if key!="manifest"}!=
            {key:value for key,value in before.items() if key!="manifest"} or
            ("manifest" in before and result!=before) or
            result.get("manifest",{}).get("schema")!=2 or
            receipt.generation!=operation or receipt.authorization!="NONE" or
            receipt.physical_transition_allowed is not False or receipt.promotion_allowed is not False or
            result["manifest"]["root_sha256"]!=receipt.root_sha256 or
            result["manifest"]["seal_sha256"]!=receipt.original_seal_sha256 or
            result["manifest"]["candidate_sha256"]!=receipt.original_candidate_sha256 or
            source.original_seal_sha256!=result["manifest"]["seal_sha256"] or
            observe(result)!=first):
        raise OriginalSourceGateRefused("AUTO_REMOVE_BIND_READBACK_CHANGED")
    return result


def native_bind_auto_remove_cold_prepared_fd9(operation: str) -> dict:
    """Original S10 bind of the pinned cold successor; no physical authority.

    Reuse the same source compiler, sibling writer, WAL writer and bound
    attestation. The resource journal remains the exact original obligation.
    """
    from shared_apply_operation import SharedApplyOperation, native_read_auto_remove_cold_prepared
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from neutral_root_bound_preflight import _attest_bound_candidate
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    before = native_read_auto_remove_cold_prepared(operation)
    detail, work = before["detail"], WORK/operation

    def observe(expected):
        require_lifecycle_lock()
        if native_read_auto_remove_cold_prepared(operation) != expected:
            raise OriginalSourceGateRefused("AUTO_REMOVE_COLD_BIND_LINEAGE_CHANGED")
        xml = _capture_file(work/"candidate.xml",MAX_XML,0)
        saved = _capture_file(CONFIG_PATH,MAX_XML)
        config = _native_preflight(operation,"strategies")
        _qualified_config(config,detail,True)
        if (xml != saved or _capture_file(work/"candidate.xml",MAX_XML,0)!=xml or
                _capture_file(CONFIG_PATH,MAX_XML)!=saved or
                _native_preflight(operation,"strategies")!=config or
                native_read_auto_remove_cold_prepared(operation)!=expected):
            raise OriginalSourceGateRefused("AUTO_REMOVE_COLD_BIND_CONFIG_CHANGED")
        return xml,config

    first = observe(before)
    raw = _resume_saved_start_frame(first[0])
    if observe(before) != first:
        raise OriginalSourceGateRefused("AUTO_REMOVE_COLD_BIND_PREIMAGE_CHANGED")
    if "manifest" in before:
        source = native_original_bound_effective_fd9(
            operation,raw,detail["candidate"],bound_record=before)
        receipt = _attest_bound_candidate(generation=operation,effective=source.effective,
            native=source.native,mode="auto",enabled=True,parent=WORK,
            journal_root=SharedApplyOperation(owner=0).root,owner_uid=0,schema3=True)
    else:
        source,receipt = native_bind_original_prepared_fd9(operation,raw,resume_staged=True)
    result = native_read_auto_remove_cold_prepared(operation)
    if ({key:value for key,value in result.items() if key!="manifest"}!=
            {key:value for key,value in before.items() if key!="manifest"} or
            ("manifest" in before and result!=before) or
            result.get("manifest",{}).get("schema")!=2 or
            receipt.generation!=operation or receipt.authorization!="NONE" or
            receipt.physical_transition_allowed is not False or receipt.promotion_allowed is not False or
            result["manifest"]["root_sha256"]!=receipt.root_sha256 or
            result["manifest"]["seal_sha256"]!=receipt.original_seal_sha256 or
            result["manifest"]["candidate_sha256"]!=receipt.original_candidate_sha256 or
            source.original_seal_sha256!=result["manifest"]["seal_sha256"] or
            observe(result)!=first):
        raise OriginalSourceGateRefused("AUTO_REMOVE_COLD_BIND_READBACK_CHANGED")
    return result


def native_resume_running_auto_recovery_bind_fd9(operation: str) -> None:
    """Resume the SAME saved recovery PREPARED, never build/launch a new ID."""
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_operation import (SharedApplyOperation, _running_auto_recovery_attempt,
        _running_auto_recovery_selection, native_bound_running_auto_recovery_gate)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_FD9_REQUIRED")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (not _running_auto_recovery_attempt(before) or
            _running_auto_recovery_selection(before) !=
            "running-auto-recovery-unbound-prepared " + operation + " strategies"):
        raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_PREPARED_REQUIRED")
    work = WORK / operation

    def observe():
        require_lifecycle_lock()
        if store.read() != before:
            raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_OWNER_CHANGED")
        verify_original_operation_pins(record=before, parent=WORK, owner_uid=0)
        history = native_bound_running_auto_recovery_gate(operation, transferred=True)
        xml = _capture_file(work / "candidate.xml", MAX_XML, 0)
        saved = _capture_file(CONFIG_PATH, MAX_XML)
        schema = None
        if xml != saved:
            # The exact sealed predecessor and native PHP preflight
            # have already qualified this saved recovery owner. Keep the
            # sealed renderer input and strict full Config equality.
            schema_path = Path("/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml")
            schema = _read(schema_path, 0, 65536)
            if not _transferred_saved_config_identity(xml, saved, schema, schema_path):
                raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_SAVED_CONFIG_CHANGED")
        if (verify_seal(work, owner=0)["sha256"]["candidate.xml"] != hashlib.sha256(xml).hexdigest() or
                store.read() != before or
                _capture_file(CONFIG_PATH, MAX_XML) != saved):
            raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_SAVED_CONFIG_CHANGED")
        return history, xml, saved, schema

    first = observe()
    raw = _resume_saved_start_frame(first[1])
    if observe() != first or store.read() != before:
        raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_EVIDENCE_CHANGED")
    native_bind_saved_start_prepared_fd9(operation, raw, resume_staged=True)
    bound = store.read()
    if (type(bound) is not dict or
            {k:v for k,v in bound.items() if k != "manifest"} != before or
            _running_auto_recovery_selection(bound) !=
            "running-auto-recovery-bound-prepared " + operation + " strategies"):
        raise OriginalSourceGateRefused("RUNNING_AUTO_RESUME_BOUND_CHANGED")
    verify_original_operation_pins(record=bound, parent=WORK, owner_uid=0)
    require_lifecycle_lock()


def native_bind_changed_auto_prepared_fd9(operation: str, raw_pipe: bytes) -> None:
    _native_bind_auto_successor_prepared_fd9(operation, raw_pipe, changed=True)


def native_bind_auto_remove_prepared_fd9(operation: str, raw_pipe: bytes) -> None:
    """Private Auto Remove root bind; only an attested START proposal."""
    _native_bind_auto_successor_prepared_fd9(operation, raw_pipe, changed=False,
                                            remove_trial=True)


def _native_bind_auto_successor_prepared_fd9(operation: str, raw_pipe: bytes, *, changed: bool,
                                            resume_staged: bool = False,
                                            remove_trial: bool = False) -> None:
    """Bind one stopped Auto successor using S10's ONLY root/WAL writer.

    No new Config/P1 writer, P2a owner, activation or second compiler.
    A failure after S10 staging leaves the actual PREPARED evidence for
    original FD9 recovery, never a fallback to an unbound Start.
    """
    from auto_detect_origin_map import (verify_learning_start_successor, verify_learning_changed_successor,
        verify_learning_recovery_successor)
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_operation import (
        SharedApplyOperation, _saved_start_plan_scope, _changed_auto_plan_scope,
        _qualify_running_auto_linked_preimage, _running_auto_recovery_attempt,
        _running_auto_retired_projection, native_attest_auto_remove_prepared)
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            decode_pipe(raw_pipe)["mode"] != b"auto"):
        raise OriginalSourceGateRefused("S11_SAVED_START_BIND_SCOPE_REFUSED")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    keys = {"schema", "phase", "detail", "previous", "previous_manifest"}
    recovery = _running_auto_recovery_attempt(before)
    if type(resume_staged) is not bool or (resume_staged and (changed or not recovery)):
        raise OriginalSourceGateRefused("RUNNING_AUTO_STAGED_BIND_SCOPE_REFUSED")
    if type(remove_trial) is not bool or (remove_trial and (changed or recovery or resume_staged)):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_BIND_SCOPE_REFUSED")
    running_origin = (changed or recovery) and type(before) is dict and "running_auto_origin" in before
    if running_origin:
        keys.add("running_auto_origin")
    if (type(before) is not dict or
            set(before) != keys or
            before.get("phase") != "prepared" or
            before["detail"]["id"] != operation or
            before["detail"]["page"] != "strategies" or
            before["detail"]["changed_fields"] != (["general.autorestart"] if changed else []) or
            (before["detail"]["base"] == before["detail"]["candidate"]) != (not changed) or
            before["detail"]["base"] != before["previous"]["candidate"] or
            before["previous"]["page"] != "strategies" or
            before["previous_manifest"]["schema"] != 2):
        raise OriginalSourceGateRefused("S11_SAVED_START_BIND_PREPARED_REQUIRED")
    resource = native_attest_auto_remove_prepared(before) if remove_trial else None
    old, new = WORK / before["previous"]["id"], WORK / operation
    # Both detached generations, old immutable pin, and exact no-change
    # epoch projection were already proven before the PREPARED fsync. Check
    # once more before staging and again after the existing pin writer.
    def observe(expected: dict) -> tuple:
        require_lifecycle_lock()
        if store.read() != expected:
            raise OriginalSourceGateRefused("S11_SAVED_START_BIND_OWNER_CHANGED")
        if remove_trial and native_attest_auto_remove_prepared(expected) != resource:
            raise OriginalSourceGateRefused("S13_AUTO_REMOVE_BIND_RESOURCE_CHANGED")
        verify_original_operation_pins(record=expected, parent=WORK, owner_uid=0)
        plan = json.loads(_read(new / "plan.json", 0, MAX_FILE))
        if changed:
            _changed_auto_plan_scope(plan, expected["detail"]["base"])
            if _running_auto_retired_projection(expected):
                verify_learning_recovery_successor(expected, WORK)
            else:
                verify_learning_changed_successor(old,new,expected["detail"]["base"],
                                                  expected["detail"]["candidate"])
        else:
            _saved_start_plan_scope(plan, expected["detail"]["candidate"])
            if recovery:
                verify_learning_recovery_successor(expected, WORK)
            else:
                verify_learning_start_successor(
                    old, new, expected["detail"]["candidate"])
        result = verify_seal(new, owner=0), verify_seal(old, owner=0)
        if remove_trial and (native_attest_auto_remove_prepared(expected) != resource or
                store.read() != expected):
            raise OriginalSourceGateRefused("S13_AUTO_REMOVE_BIND_RESOURCE_CHANGED")
        return result

    prior = observe(before)
    if observe(before) != prior:
        raise OriginalSourceGateRefused("S11_SAVED_START_BIND_PREIMAGE_CHANGED")
    source, receipt = native_bind_original_prepared_fd9(operation, raw_pipe,
        **({"resume_staged": True} if resume_staged else {}))
    bound = store.read()
    if (not _saved_start_bound_receipt_qualified(
                source, receipt, bound, before, operation) or
            observe(bound) != prior or observe(bound) != prior):
        raise OriginalSourceGateRefused("S11_SAVED_START_BOUND_PIN_CHANGED")
    # Reuse the one S10 read-only semantic/lifecycle observer in this SAME
    # original source process; no second parser or presumed START permission.
    # It independently proves the committed STOPPED predecessor, exact
    # archived Auto epoch, WAN, Config, kernel and both immutable roots.
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    semantic = native_plan_original_prepared_fd9(source)
    physical = semantic.previous_physical
    if (type(semantic) is not OriginalSemanticReceipt or
            semantic.lifecycle_proposal != "START" or
            semantic.status != "ORIGINAL_PREPARED_SEMANTIC_PROPOSAL_ONLY" or
            semantic.authorization != "NONE" or
            semantic.physical_transition_allowed or semantic.promotion_allowed or
            semantic.final_original_fd9_reattest_required is not True or
            semantic.generation != operation or
            semantic.previous_generation != before["previous"]["id"] or
            semantic.candidate_root_sha256 != bound["manifest"]["root_sha256"] or
            semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
            type(physical) is not QuiescentPreimage or
            physical.old_state != "committed-stopped" or
            physical.retirement_state != "original-epoch-ack-retired" or
            physical.generation != operation or
            physical.root_sha256 != bound["manifest"]["root_sha256"] or
            physical.previous_generation != before["previous"]["id"] or
            physical.config_base_sha256 != before["detail"]["base"] or
            physical.config_candidate_sha256 != before["detail"]["candidate"] or
            physical.authorization != "NONE" or physical.physical_transition_allowed or
            physical.promotion_allowed or
            physical.original_executor_recheck_required is not True or
            observe(bound) != prior or store.read() != bound):
        raise OriginalSourceGateRefused("S11_SAVED_START_QUIESCENT_PROPOSAL_REFUSED")
    if running_origin:
        _qualify_running_auto_linked_preimage(bound, physical)
        if store.read() != bound:
            raise OriginalSourceGateRefused("RUNNING_AUTO_BOUND_ORIGIN_RACED")
    # A START proposal is NOT a physical permit. No ACTIVATING/launcher.


def _read_pinned_effective(*, detail: dict, binding: dict, parent: Path,
                           sources: Path, owner_uid: int,
                           engine_version: str) -> tuple[EffectiveSnapshot, bool]:
    """Reconstruct S08d from the original sealed model/release and old pin.

    The original manifest stores structural identity and mutable locators,
    NOT a serialized EffectiveSnapshot. Never substitute current GUI values
    or current Found/P1 files for the previous sealed snapshot. Reuse the
    same S07/S08a/S08d projection; require the reproduced structural hash
    and mutable reference set to match the existing exact durable root.
    """
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_root_manifest import _decode, _proof
    raw = _verify_original_pinned_root(
        detail=detail, binding=binding, parent=parent, owner_uid=owner_uid)
    root = _decode(raw, 16384)
    work = parent / detail["id"]
    release = work / "release"
    model = xml_snapshot(_read(work / "candidate.xml", owner_uid, MAX_XML))
    saved = project(model, registered_ids(
        _read(sources / "registry.sh", owner_uid, 128 * 1024)))
    mode = saved.target_mode
    service = root.get("service")
    if (type(service) is not dict or root.get("schema") != binding["schema"] or
            root.get("generation") != detail["id"] or
            type(saved.enabled) is not bool or
            type(service.get("enabled")) is not bool or
            service["enabled"] is not saved.enabled or
            service.get("target_mode") != mode or
            binding["schema"] != (2 if mode == "auto" and saved.enabled else 1)):
        raise OriginalSourceGateRefused("S10_PINNED_MODEL_MISMATCH")
    # A committed predecessor must not depend on unsealed builder
    # intermediates that can be removed after the original Apply. The
    # exact pinned seal authenticates candidate.xml. Reproduce the original
    # shell heredoc's trailing-LF normalization from that sealed model,
    # then compare the resulting S08d identity to the immutable root below.
    # If traffic.input still exists, it must agree; never use it as
    # independent provenance or fall back from a mismatching input.
    strategy = model["strategy"].get("trafficargs")
    if type(strategy) is not str:
        raise OriginalSourceGateRefused("S10_PINNED_STRATEGY_MISSING")
    traffic = strategy.encode("utf-8").rstrip(b"\n") + b"\n"
    intermediate = work / "traffic.input"
    if intermediate.exists() or intermediate.is_symlink():
        observed_traffic = _read(intermediate, owner_uid, 262145)
        if (not observed_traffic.endswith(b"\n") or
                observed_traffic.rstrip(b"\n") != traffic.rstrip(b"\n")):
            raise OriginalSourceGateRefused("S10_PINNED_STRATEGY_MISMATCH")
    targets = compile_target_profiles(saved, traffic, parse_original_policy(
        _read(sources / "target_mode.sh", owner_uid, 128 * 1024)))
    storage = parse_original_storage(
        _read(sources / "storage.sh", owner_uid, 128 * 1024))
    locators = {row.locator for row in storage.entries
                if row.provider == "managed"} | {
                    "hostlist-exclude.txt", "ipset-exclude.txt"}
    managed = release / "managed"
    _stat(managed, owner_uid, directory=True)
    observed = {name: hashlib.sha256(_read(
        managed / name, owner_uid, MAX_FILE, allow_empty=True)).hexdigest()
        for name in sorted(locators)}
    schema3 = binding["schema"] == 2
    args = _read(release / ("dvtws.original.args" if schema3 else "dvtws.args"),
                 owner_uid, 262144)
    source_map = None
    if mode == "auto":
        source_map = json.loads(_read(release / "auto-detect-source-map.json",
                                      owner_uid, MAX_FILE))
    rows = (None if source_map is None else [
        [row["role"], row["status"], row.get("selector"), row.get("hostlist"),
         row.get("native_number")] for row in source_map["profiles"]])
    capture = json.loads(_read(release / "voice-plan.json",
                               owner_uid, MAX_FILE))["capture"]
    effective = snapshot(
        original_native_args=args, target_mode=mode,
        original_source_rows=rows,
        authored_selectors=tuple(
            tuple(f"<{kind}:{key}>" for kind, key in row.authored)
            for row in targets.profiles),
        saved_wan=saved.saved_wan, resolved_wan=capture["wan"],
        engine_version=engine_version, original_capture=capture,
        original_tcp=_read(release / "tcp-ports.txt", owner_uid, 8192,
                           allow_empty=True),
        original_udp=_read(release / "udp-ports.txt", owner_uid, 8192,
                           allow_empty=True),
        managed_sha256=observed)
    original_key = ("original_structural_sha256" if schema3
                    else "structural_sha256")
    if (service.get(original_key) != effective.structural_sha256 or
            root["resources"]["mutable_refs"] != _proof(effective, args) or
            _verify_original_pinned_root(
                detail=detail, binding=binding, parent=parent,
                owner_uid=owner_uid) != raw):
        raise OriginalSourceGateRefused("S10_PINNED_EFFECTIVE_MISMATCH")
    return effective, saved.enabled


@dataclass(frozen=True)
class FoundSemanticReceipt:
    """Bound Found comparison, never a file/Config/lifecycle permission."""

    generation: str
    previous_generation: str
    candidate_root_sha256: str
    previous_root_sha256: str | None
    plan_sha256: str
    previous_state: str
    candidate_enabled: bool
    decision: EffectiveDecision
    reload_candidate: bool
    previous_running_epoch_sha256: str | None = None
    previous_stopped_preimage: object | None = None
    status: str = "ORIGINAL_FOUND_BOUND_SEMANTIC_PROPOSAL_ONLY"
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    promotion_allowed: bool = False
    final_original_fd9_reattest_required: bool = True


def _found_effective_decision(old, candidate, changed_sources: int) -> EffectiveDecision:
    """Use S08d; no old equality or atomic multi-list proof means restart."""
    if old is None:
        return EffectiveDecision("RESTART_REQUIRED", (), ())
    decision = plan(old[0], candidate[0])
    if (old[1] != candidate[1] or
            (decision.kind == "RELOAD_SAFE_CANDIDATE" and
             (len(decision.changed_active) > 1 or changed_sources > 1))):
        return EffectiveDecision("RESTART_REQUIRED", decision.changed_active,
                                 decision.changed_inactive)
    return decision


def native_plan_found_prepared_fd9(witness: FoundPreparedSourceReceipt,
                                  config_fd: int, *,
                                  config_digest: str) -> FoundSemanticReceipt:
    """Read-only native comparison, without a write continuation."""
    return _with_native_found_prepared_semantic(
        witness, config_fd, config_digest=config_digest)


def _with_native_found_prepared_semantic(witness: FoundPreparedSourceReceipt,
                                        config_fd: int, *, config_digest: str,
                                        continue_locked=None, borrow_destination=False):
    """Read bound Found source and old native owner under original FD9/FD4/P2.

    The original PHP Config owner supplies its current whole-model digest
    while retaining the inherited FD4. Do NOT invoke ordinary PHP preflight
    again from this child. This comparison itself does not stage/bind,
    create a journal, save Config or change P1/runtime. Even a reload
    candidate needs the separate original commit/rollback contract.
    A running pinned Auto predecessor also needs its original immutable
    epoch. STOPPED remains observational, not full retired-epoch proof.
    Never acquire the queue lock after Config FD4. The private original
    file writer may continue inside this same P2 scope after all checks;
    the public comparison never supplies that continuation.
    """
    from auto_detect_owner import attest_prepared_found_learning_predecessor
    from auto_detect_destination_commit import (
        _native_found_wal_context, _qualified_shared_found_batch,
        exclusive_destination_lock)
    from auto_detect_effective_known import _verify_planned_preimages_locked
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT
    from neutral_root_bound_preflight import BoundRootReceipt, _attest_bound_candidate
    from neutral_schema3_previous_physical import _full_prior_tree, _running_native
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _attest_stopped_found_prepared_locked)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    from voice_live_inspect import (
        COMMON_ACTIVE, CHILD_PID, MONITOR_PID, examine_pending_found_previous)

    try:
        require_lifecycle_lock()
        if (type(witness) is not FoundPreparedSourceReceipt or
                witness.status != "ORIGINAL_FOUND_PREPARED_SOURCE_ONLY" or
                witness.authorization != "NONE" or witness.physical_transition_allowed or
                witness.promotion_allowed or
                witness.final_original_fd9_reattest_required is not True or
                type(witness.source) is not SourceGateReceipt or
                type(config_digest) is not str or
                not re.fullmatch(r"[a-f0-9]{64}", config_digest)):
            raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_WITNESS_REQUIRED")
        source = witness.source
        if (source.status != "ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY" or
                source.authorization != "NONE" or source.physical_transition_allowed or
                type(source.native) is not NativeParity or
                type(source.effective) is not EffectiveSnapshot or
                type(source.requested_enabled) is not bool):
            raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_SOURCE_REQUIRED")
        generation = source.generation
        store, before, raw, rows, targets, attest = _native_found_wal_context(
            generation, config_fd)
        detail = before["detail"]
        prior = before.get("previous")
        old_pin = before.get("previous_manifest")
        pin = before.get("manifest")
        plan_sha = hashlib.sha256(raw).hexdigest()
        schema3 = source.mode == "auto" and source.requested_enabled
        if (before["phase"] != "prepared" or type(pin) is not dict or
                type(prior) is not dict or prior["id"] == generation or
                detail["id"] != generation or
                prior["candidate"] != config_digest or
                detail["base"] != config_digest or
                witness.config_base_sha256 != config_digest or
                witness.config_candidate_sha256 != detail["candidate"] or
                witness.plan_sha256 != plan_sha or
                before["found"]["plan_sha256"] != plan_sha or
                pin["seal_sha256"] != source.original_seal_sha256 or
                pin["candidate_sha256"] != detail["candidate"] or
                pin["schema"] != (2 if schema3 else 1)):
            raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_BOUND_REQUIRED")
        verified = _qualified_shared_found_batch(rows)
        changed_sources = sum(row[0] != row[1] for row in verified.values())
        engine = _s10_native_bound_engine_readback()
        read = dict(parent=WORK, sources=Path(__file__).parent, owner_uid=0,
                    engine_version=engine["engine_version"])
        bound_args = dict(
            generation=generation, effective=source.effective, native=source.native,
            mode=source.mode, enabled=source.requested_enabled, parent=WORK,
            journal_root=store.root, owner_uid=0, schema3=schema3,
            found_plan_sha256=plan_sha)

        def observe_locked():
            if store.read() != before or attest() is not True:
                raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_OWNER_CHANGED")
            _verify_planned_preimages_locked(
                verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            root = _attest_bound_candidate(**bound_args)
            if (type(root) is not BoundRootReceipt or root.authorization != "NONE" or
                    root.physical_transition_allowed or root.promotion_allowed or
                    root.generation != generation or
                    root.root_sha256 != pin["root_sha256"] or
                    root.original_seal_sha256 != pin["seal_sha256"] or
                    root.original_candidate_sha256 != detail["candidate"]):
                raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_ROOT_CHANGED")
            candidate = _read_pinned_effective(detail=detail, binding=pin, **read)
            if candidate != (source.effective, source.requested_enabled):
                raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_EFFECTIVE_CHANGED")
            old = None if old_pin is None else _read_pinned_effective(
                detail=prior, binding=old_pin, **read)
            observed = examine_pending_found_previous(before)
            if (observed.get("id") != prior["id"] or
                    observed.get("state") not in ("ready", "stopped") or
                    (observed["state"] == "ready" and old is not None and not old[1])):
                raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_PREVIOUS_REQUIRED")
            tree = _full_prior_tree(WORK / prior["id"], COMMON_ACTIVE, 0)
            runtime = (_running_native(
                WORK / prior["id"] / "release", owner_uid=0,
                child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
                if observed["state"] == "ready" else None)
            epoch_sha = None
            if (old_pin is not None and old_pin["schema"] == 2 and
                    observed["state"] == "ready"):
                learning, epoch_sha = attest_prepared_found_learning_predecessor(
                    before, config_fd)
                if (learning.operation_id != prior["id"] or
                        learning.generation != prior["id"] or
                        learning.owner_candidate_sha256 != prior["candidate"] or
                        (learning.owner.pid, learning.owner.started) !=
                        (runtime.pid, runtime.started) or
                        type(epoch_sha) is not str or
                        not re.fullmatch(r"[a-f0-9]{64}", epoch_sha)):
                    raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_EPOCH_CHANGED")
            stopped_preimage = None
            if (observed["state"] == "stopped" and source.requested_enabled and
                    source.mode in ("all", "list") and changed_sources > 0 and
                    old_pin is not None and old_pin["schema"] == 1 and
                    before["found"].get("runtime_mode") == "1" and
                    prior.get("page") == detail.get("page") == "strategies"):
                stopped_preimage = _attest_stopped_found_prepared_locked(
                    before, config_fd=config_fd, config_digest=config_digest)
                if (type(stopped_preimage) is not QuiescentPreimage or
                        stopped_preimage.previous_release_sha256 != tree or
                        stopped_preimage.generation != generation or
                        stopped_preimage.previous_generation != prior["id"] or
                        stopped_preimage.root_sha256 != pin["root_sha256"] or
                        stopped_preimage.config_base_sha256 != detail["base"] or
                        stopped_preimage.config_candidate_sha256 != detail["candidate"] or
                        stopped_preimage.authorization != "NONE" or
                        stopped_preimage.physical_transition_allowed or
                        stopped_preimage.promotion_allowed or
                        stopped_preimage.original_executor_recheck_required is not True):
                    raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_STOPPED_PROOF_CHANGED")
                _verify_planned_preimages_locked(
                    verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            if store.read() != before or attest() is not True:
                raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_OWNER_CHANGED")
            return root, old, candidate, observed, tree, runtime, epoch_sha, stopped_preimage

        with exclusive_destination_lock(AUTO_LOCK, 0) as destination_fd:
            first = observe_locked()
            if (observe_locked() != first or
                    _s10_native_bound_engine_readback() != engine or
                    store.read() != before or attest() is not True):
                raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_OBSERVATION_CHANGED")
            _, old, candidate, observed, _, _, epoch_sha, stopped_preimage = first
            decision = _found_effective_decision(old, candidate, changed_sources)
            receipt = FoundSemanticReceipt(
                generation, prior["id"], pin["root_sha256"],
                None if old_pin is None else old_pin["root_sha256"],
                plan_sha, observed["state"], source.requested_enabled, decision,
                observed["state"] == "ready" and source.requested_enabled and
                decision.kind == "RELOAD_SAFE_CANDIDATE",
                previous_running_epoch_sha256=epoch_sha,
                previous_stopped_preimage=stopped_preimage)
            if continue_locked is None:
                return receipt
            if not callable(continue_locked):
                raise OriginalSourceGateRefused("S10_FOUND_CONTINUATION_INVALID")
            if borrow_destination:
                return continue_locked(receipt, store, before, raw, rows, targets, attest,
                                       destination_fd=destination_fd)
            return continue_locked(receipt, store, before, raw, rows, targets, attest)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        raise OriginalSourceGateRefused("S10_FOUND_SEMANTIC_REFUSED") from None


def _begin_native_stopped_found_prepared_fd9(witness: FoundPreparedSourceReceipt,
                                               config_fd: int, *, config_digest: str,
                                               before_save=None):
    """Original semantic P2 continuation; optional private original save scope."""
    from auto_detect_destination_commit import _qualified_shared_found_batch
    from auto_detect_effective_known import _verify_planned_preimages_locked
    from auto_detect_owned_sources import OWNED_ROOT
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _attest_stopped_found_prepared_locked)
    from shared_apply_operation import _stopped_found_preimage_pin

    if ((before_save is not None and not callable(before_save)) or
            type(witness) is not FoundPreparedSourceReceipt or
            type(witness.source) is not SourceGateReceipt or
            witness.source.mode not in ("all", "list") or witness.source.requested_enabled is not True or
            type(witness.source.effective) is not EffectiveSnapshot or
            witness.source.effective.external_ref_count != 0 or type(config_fd) is not int or config_fd != 4):
        raise OriginalSourceGateRefused("STOPPED_FOUND_PREPARED_SOURCE_SCOPE")

    def continue_locked(semantic, store, before, raw, rows, targets, attest, *, destination_fd=None):
        if (type(semantic) is not FoundSemanticReceipt or
                semantic.status != "ORIGINAL_FOUND_BOUND_SEMANTIC_PROPOSAL_ONLY" or
                semantic.authorization != "NONE" or semantic.physical_transition_allowed or
                semantic.promotion_allowed or semantic.final_original_fd9_reattest_required is not True or
                semantic.previous_state != "stopped" or semantic.candidate_enabled is not True or
                semantic.previous_running_epoch_sha256 is not None or
                type(semantic.previous_stopped_preimage) is not QuiescentPreimage or
                before.get("phase") != "prepared" or
                before.get("manifest", {}).get("schema") != 1 or
                before.get("previous_manifest", {}).get("schema") != 1 or
                before["detail"]["page"] != "strategies" or before["previous"]["page"] != "strategies" or
                before["found"].get("runtime_mode") != "1" or
                semantic.generation != before["detail"]["id"] or
                semantic.previous_generation != before["previous"]["id"] or
                semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
                semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
                semantic.plan_sha256 != before["found"]["plan_sha256"] or
                semantic.plan_sha256 != witness.plan_sha256 or
                store.read() != before or attest() is not True):
            raise OriginalSourceGateRefused("STOPPED_FOUND_PREPARED_SEMANTIC_SCOPE")
        verified = _qualified_shared_found_batch(rows)
        if not any(row[0] != row[1] for row in verified.values()):
            raise OriginalSourceGateRefused("STOPPED_FOUND_PREPARED_CHANGE_REQUIRED")
        first = semantic.previous_stopped_preimage
        if before_save is not None and (first.kernel_state not in (
                "native-managed-kernel-empty", "native-kernel-absent") or
                type(destination_fd) is not int or destination_fd < 3 or destination_fd in (4, 9)):
            raise OriginalSourceGateRefused("STOPPED_FOUND_ACTIVATION_SCOPE_REQUIRED")

        def observe():
            if store.read() != before or attest() is not True:
                raise OriginalSourceGateRefused("STOPPED_FOUND_PREPARED_OWNER_CHANGED")
            _verify_planned_preimages_locked(verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            proof = _attest_stopped_found_prepared_locked(before, config_fd=config_fd,
                                                           config_digest=config_digest)
            if proof != first or store.read() != before or attest() is not True:
                raise OriginalSourceGateRefused("STOPPED_FOUND_PREPARED_PROOF_CHANGED")
            _verify_planned_preimages_locked(verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            return proof

        record = store._begin_stopped_found_prefix(before, raw, config_fd=config_fd,
            config_digest=config_digest, observe=observe)
        if (store.read() != record or record != {**before, "phase": "activating",
                "stopped_predecessor": _stopped_found_preimage_pin(before, first)}):
            raise OriginalSourceGateRefused("STOPPED_FOUND_PREPARED_READBACK_REQUIRED")
        if before_save is not None:
            from auto_detect_destination_commit import _run_stopped_found_activation_locked
            return _run_stopped_found_activation_locked(record["detail"]["id"], preimage=first,
                config_fd=config_fd, config_digest=config_digest,
                destination_fd=destination_fd, before_save=before_save)
        return record, first

    return _with_native_found_prepared_semantic(witness, config_fd,
        config_digest=config_digest, continue_locked=continue_locked,
        **({"borrow_destination": True} if before_save is not None else {}))


def _begin_native_running_found_prepared_fd9(witness: FoundPreparedSourceReceipt,
                                               config_fd: int, *, config_digest: str,
                                               queue_fd: int | None = None,
                                               idle_pin: str | None = None):
    """Join original sealed Found PREPARED and native RUNNING proof in one WAL.

    The original Config owner must still retain FD9 and inherited Config/
    optional P2a. The existing semantic continuation owns P2; neither the
    physical observer nor the original WAL writer acquires it again.
    This import-only prefix has no installed caller or physical permission.
    """
    from auto_detect_destination_commit import _qualified_shared_found_batch
    from auto_detect_effective_known import _verify_planned_preimages_locked
    from auto_detect_owned_sources import OWNED_ROOT
    from neutral_schema3_previous_physical import (
        LockedRunningPredecessor, _attest_running_found_prepared_locked)
    from shared_apply_operation import _running_predecessor_pin

    if (type(witness) is not FoundPreparedSourceReceipt or
            type(witness.source) is not SourceGateReceipt or
            witness.source.mode not in ("all", "list") or
            witness.source.requested_enabled is not True or
            type(witness.source.effective) is not EffectiveSnapshot or
            witness.source.effective.external_ref_count != 0 or
            type(config_fd) is not int or config_fd != 4):
        raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_SOURCE_SCOPE")

    def continue_locked(semantic, store, before, raw, rows, targets, attest):
        if (type(semantic) is not FoundSemanticReceipt or
                semantic.status != "ORIGINAL_FOUND_BOUND_SEMANTIC_PROPOSAL_ONLY" or
                semantic.authorization != "NONE" or semantic.physical_transition_allowed or
                semantic.promotion_allowed or semantic.final_original_fd9_reattest_required is not True or
                semantic.previous_state != "ready" or semantic.candidate_enabled is not True or
                semantic.previous_running_epoch_sha256 is not None or
                before.get("phase") != "prepared" or
                before.get("manifest", {}).get("schema") != 1 or
                before.get("previous_manifest", {}).get("schema") != 1 or
                before["detail"]["page"] != "strategies" or before["previous"]["page"] != "strategies" or
                before["found"].get("runtime_mode") != "1" or
                semantic.generation != before["detail"]["id"] or
                semantic.previous_generation != before["previous"]["id"] or
                semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
                semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
                semantic.plan_sha256 != before["found"]["plan_sha256"] or
                semantic.plan_sha256 != witness.plan_sha256 or
                store.read() != before or attest() is not True):
            raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_SEMANTIC_SCOPE")
        verified = _qualified_shared_found_batch(rows)
        if not any(row[0] != row[1] for row in verified.values()):
            raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_CHANGE_REQUIRED")

        def observe():
            if store.read() != before or attest() is not True:
                raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_OWNER_CHANGED")
            _verify_planned_preimages_locked(
                verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            proof, idle = _attest_running_found_prepared_locked(before, config_fd=config_fd,
                config_digest=config_digest, queue_fd=queue_fd, idle_pin=idle_pin)
            if (type(proof) is not LockedRunningPredecessor or
                    store.read() != before or attest() is not True):
                raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_PROOF_CHANGED")
            _verify_planned_preimages_locked(
                verified, targets, owned_root=OWNED_ROOT, owner_uid=0)
            return proof, idle

        first = observe()

        def reobserve():
            current = observe()
            if current != first:
                raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_PROOF_CHANGED")
            return current

        record = store._begin_running_found_files(before, raw, config_fd=config_fd,
            config_digest=config_digest, observe=reobserve)
        if (store.read() != record or record != {**before, "phase": "activating",
                "running_predecessor": _running_predecessor_pin(
                    before, first[0], idle_producer=first[1])}):
            raise OriginalSourceGateRefused("RUNNING_FOUND_PREPARED_READBACK_REQUIRED")
        return record, first[0]

    return _with_native_found_prepared_semantic(witness, config_fd,
        config_digest=config_digest, continue_locked=continue_locked)


@dataclass(frozen=True)
class OriginalSemanticReceipt:
    generation: str
    previous_generation: str | None
    candidate_root_sha256: str
    previous_root_sha256: str | None
    decision: EffectiveDecision
    previous_physical: object
    lifecycle_proposal: str = "UNCLASSIFIED"
    status: str = "ORIGINAL_PREPARED_SEMANTIC_PROPOSAL_ONLY"
    authorization: str = "NONE"
    physical_transition_allowed: bool = False
    promotion_allowed: bool = False
    final_original_fd9_reattest_required: bool = True


def _ordinary_effective_decision(old, candidate) -> EffectiveDecision:
    """S08d proposal plus original ordinary Apply's multi-list safety fence.

    No atomic multi-file active update has been proved for this path. An
    active list change together with any other managed list change must
    therefore be classified before mutation, not upgraded to Restart
    after a failed Reload. The original IPSet batch also binds every
    registered IPSet's bytes in ipset-manifest.json (and Voice metadata).
    An active IPSet change cannot use the single-managed-file writer.
    Inactive-only edits retain SAVE_ONLY and the exact release-hash fence.
    """
    if old is None:
        return EffectiveDecision("RESTART_REQUIRED", (), ())
    decision = plan(old[0], candidate[0])
    from ipset_policy import LISTS
    registered_ipsets = {"ipset-" + name + ".txt" for name in LISTS}
    if (decision.kind == "RELOAD_SAFE_CANDIDATE" and
            (len(decision.changed_active) + len(decision.changed_inactive) > 1 or
             registered_ipsets.intersection(decision.changed_active))):
        return EffectiveDecision("RESTART_REQUIRED", decision.changed_active,
                                 decision.changed_inactive)
    return decision


def _running_lifecycle_proposal(enabled: bool, decision: EffectiveDecision) -> str:
    return ("STOP" if enabled is False else {
        "NO_CHANGE": "NO_CHANGE",
        "SAVE_ONLY": "SAVE_ONLY",
        "RELOAD_SAFE_CANDIDATE": "RELOAD",
        "RESTART_REQUIRED": "RESTART",
    }[decision.kind])


def _unchanged_running_restart(detail: dict) -> bool:
    return detail["base"] == detail["candidate"] and detail["changed_fields"] == []


def _running_transaction_proposal(detail: dict, enabled: bool, decision: EffectiveDecision) -> str:
    # Called ONLY by the explicitly selected running transaction, not the
    # analytic classifier or ordinary unchanged Apply.
    if _unchanged_running_restart(detail):
        if enabled is not True or decision.kind != "NO_CHANGE":
            raise OriginalSourceGateRefused("S13_UNCHANGED_RESTART_SCOPE")
        return "RESTART"
    return _running_lifecycle_proposal(enabled, decision)


def _attest_unchanged_restart_releases(record: dict) -> None:
    from shared_apply_seal import WORK
    if not _unchanged_running_restart(record["detail"]):
        return
    old = verify_seal(WORK / record["previous"]["id"], owner=0)["sha256"]["release"]
    new = verify_seal(WORK / record["detail"]["id"], owner=0)["sha256"]["release"]
    if old != new:
        raise OriginalSourceGateRefused("S13_UNCHANGED_RESTART_RELEASE_CHANGED")


def native_plan_original_prepared_fd9(source: SourceGateReceipt) -> OriginalSemanticReceipt:
    """Classify an original bound PREPARED by exact old-owner state, never act.

    Reuse the one original FD9, pinned S08d and the existing native old-owner
    observers. READY must pass full running P2c/Config/IPFW; STOPPED must pass
    the separate full quiescent P2/epoch/tree/kernel proof. A failed branch
    NEVER falls through to the other branch. First install is strictly cold.
    """
    from shared_apply_operation import SharedApplyOperation, DEFAULT_ROOT
    from shared_apply_seal import WORK
    from neutral_schema3_previous_preimage import (
        PreviousRuntimeReceipt, attest_prepared_previous_under_fd9)
    from neutral_schema3_previous_physical import (
        CompletePriorPreimage, attest_previous_physical_under_fd9)
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, attest_quiescent_under_fd9)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    try:
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(source) is not SourceGateReceipt or
                source.status != "ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY" or
                source.authorization != "NONE" or source.physical_transition_allowed or
                type(source.native) is not NativeParity or
                type(source.effective) is not EffectiveSnapshot or
                type(source.requested_enabled) is not bool):
            raise OriginalSourceGateRefused("S10_SEMANTIC_NATIVE_SOURCE_REQUIRED")
        store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
        before = store.read()
        if (type(before) is not dict or before.get("phase") != "prepared" or
                "found" in before or type(before.get("detail")) is not dict or
                type(before.get("manifest")) is not dict or
                before["detail"].get("id") != source.generation or
                before["manifest"].get("seal_sha256") != source.original_seal_sha256):
            raise OriginalSourceGateRefused("S10_SEMANTIC_ORIGINAL_PREPARED_REQUIRED")
        prior = before.get("previous")
        old_pin = before.get("previous_manifest")
        if (("previous" in before and type(prior) is not dict) or
                (prior is None and "previous_manifest" in before) or
                ("previous_manifest" in before and type(old_pin) is not dict) or
                (prior is not None and
                 (prior.get("id") == source.generation or
                  prior.get("candidate") != before["detail"].get("base")))):
            raise OriginalSourceGateRefused("S10_SEMANTIC_PREVIOUS_PIN_INVALID")
        current_pin = before["manifest"]
        engine = _s10_native_bound_engine_readback()
        read = dict(parent=WORK, sources=Path(__file__).parent, owner_uid=0,
                    engine_version=engine["engine_version"])
        candidate = _read_pinned_effective(
            detail=before["detail"], binding=current_pin, **read)
        if candidate != (source.effective, source.requested_enabled):
            raise OriginalSourceGateRefused("S10_SEMANTIC_CANDIDATE_CHANGED")
        old = None if old_pin is None else _read_pinned_effective(
            detail=prior, binding=old_pin, **read)
        proof_args = dict(
            generation=source.generation, native=source.native,
            effective=source.effective, enabled=source.requested_enabled)
        observed = None
        if prior is not None:
            observed = attest_prepared_previous_under_fd9(**proof_args)
            if (type(observed) is not PreviousRuntimeReceipt or
                    observed.authorization != "NONE" or
                    observed.physical_transition_allowed or
                    observed.promotion_allowed or
                    observed.generation != source.generation or
                    observed.root_sha256 != current_pin["root_sha256"] or
                    observed.previous_generation != prior["id"] or
                    observed.previous_candidate_sha256 != prior["candidate"] or
                    observed.status != "ORIGINAL_SCHEMA3_PREPARED_PREVIOUS_READ_ONLY" or
                    observed.observed_previous_state not in ("ready", "stopped") or
                    (observed.observed_previous_state == "stopped" and
                     (observed.previous_rule_count != 0 or
                      observed.previous_table_count != 0))):
                raise OriginalSourceGateRefused("S10_SEMANTIC_PREVIOUS_UNQUALIFIED")
        if observed is not None and observed.observed_previous_state == "ready":
            # A prior pinned model declaring OFF cannot be a genuine
            # verified RUNNING owner. Legacy unpinned models remain RESTART.
            if old is not None and old[1] is not True:
                raise OriginalSourceGateRefused("S10_SEMANTIC_OLD_RUNNING_DISABLED")
            physical = attest_previous_physical_under_fd9(**proof_args)
            if (type(physical) is not CompletePriorPreimage or
                    physical.authorization != "NONE" or
                    physical.physical_transition_allowed or physical.promotion_allowed or
                    physical.root_sha256 != current_pin["root_sha256"] or
                    physical.previous_generation != prior["id"] or
                    physical.saved_config_base_sha256 != before["detail"]["base"] or
                    (source.requested_enabled is False and
                     physical.resolved_wan_device is not None) or
                    (source.requested_enabled is True and
                     type(physical.resolved_wan_device) is not str)):
                raise OriginalSourceGateRefused("S10_SEMANTIC_PHYSICAL_UNQUALIFIED")
            lifecycle = None  # resolved from S08d below
        else:
            # Genuine committed STOPPED, or no predecessor with original
            # strict cold proof. Neither is a fallback from a READY failure.
            physical = attest_quiescent_under_fd9(**proof_args)
            expected = ("committed-stopped" if prior is not None
                        else "first-install-empty")
            if (type(physical) is not QuiescentPreimage or
                    physical.authorization != "NONE" or
                    physical.physical_transition_allowed or physical.promotion_allowed or
                    physical.original_executor_recheck_required is not True or
                    physical.generation != source.generation or
                    physical.root_sha256 != current_pin["root_sha256"] or
                    physical.old_state != expected or
                    physical.previous_generation != (
                        None if prior is None else prior["id"]) or
                    (prior is None and
                     (physical.previous_release_sha256 is not None or
                      physical.retirement_state != "no-prior-data")) or
                    (prior is not None and
                     (type(physical.previous_release_sha256) is not str or
                      physical.retirement_state not in (
                          "original-epoch-ack-retired",
                          "inert-no-producer-data",
                          "inert-idle-producer") or
                      (physical.retirement_state == "inert-idle-producer" and
                       (type(physical.idle_producer) is not tuple or
                        len(physical.idle_producer) != 2 or
                        any(type(row) is not tuple or len(row) != 4
                            for row in physical.idle_producer))) or
                      (physical.retirement_state == "inert-no-producer-data" and
                       physical.idle_producer is not None))) or
                    physical.kernel_state not in (
                        "native-kernel-absent", "native-managed-kernel-empty") or
                    physical.config_base_sha256 != before["detail"]["base"] or
                    physical.config_candidate_sha256 != before["detail"]["candidate"] or
                    (source.requested_enabled is False and
                     physical.verified_wan_device is not None) or
                    (source.requested_enabled is True and
                     (type(physical.verified_wan_device) is not str or
                      not physical.verified_wan_device))):
                raise OriginalSourceGateRefused("S10_SEMANTIC_QUIESCENT_UNQUALIFIED")
            lifecycle = ("START" if source.requested_enabled else "SAVE_ONLY")
        # A learning predecessor may already have ACK-qualified known-list
        # postimages. Keep the immutable sealed input for source parity, but
        # classify the actual prior effective image rather than stale bytes.
        # This is ONLY a proposal; the original locked writer stays fenced.
        classification_old = old
        acked_effective = None
        if (type(physical) is CompletePriorPreimage and
                physical.old_release_sha256 != physical.active_release_sha256):
            from auto_detect_original_lock_handoff import _prepared_preview_scope
            from auto_detect_origin_map import (
                _learning_known_edit_models, observe_retired_managed_postimages)
            from neutral_schema3_previous_physical import COMMON_ACTIVE
            if (old is None or old[1] is not True or source.mode != "auto" or
                    source.requested_enabled is not True or not _prepared_preview_scope(before)):
                raise OriginalSourceGateRefused("S14_AUTO_SEMANTIC_ACK_SCOPE")
            previous_work = WORK / prior["id"]
            candidate_work = WORK / before["detail"]["id"]

            def acked_effective():
                if (verify_seal(previous_work, owner=0)["sha256"]["release"] !=
                        physical.old_release_sha256):
                    raise OriginalSourceGateRefused("S14_AUTO_SEMANTIC_ACK_SEAL_CHANGED")
                original_plan = json.loads(_read(candidate_work / "plan.json", 0, MAX_FILE))
                if original_plan.get("changed_fields") != before["detail"]["changed_fields"]:
                    raise OriginalSourceGateRefused("S14_AUTO_SEMANTIC_ACK_PLAN_CHANGED")
                _learning_known_edit_models(
                    _read(previous_work / "candidate.xml", 0, MAX_XML),
                    _read(candidate_work / "candidate.xml", 0, MAX_XML),
                    original_plan, prior["candidate"])
                pins = observe_retired_managed_postimages(previous_work, COMMON_ACTIVE,
                    physical.active_release_sha256, owner=0)
                known = {Path(path).name: digest for path, digest in pins}
                if not set(known).issubset(dict(old[0].linked + old[0].unlinked)):
                    raise OriginalSourceGateRefused("S14_AUTO_SEMANTIC_ACK_EFFECTIVE_CHANGED")
                return (replace(old[0],
                    linked=tuple((name, known.get(name, digest)) for name, digest in old[0].linked),
                    unlinked=tuple((name, known.get(name, digest)) for name, digest in old[0].unlinked)), True)

            classification_old = acked_effective()
        # S08d remains the ONE pure structural classifier. Old unpinned
        # and true cold have no equality evidence, hence structural RESTART.
        decision = _ordinary_effective_decision(classification_old, candidate)
        if lifecycle is None:
            # Physical state (RUNNING) dominates OFF even if equal S08d.
            lifecycle = _running_lifecycle_proposal(source.requested_enabled, decision)
        if (candidate != _read_pinned_effective(
                detail=before["detail"], binding=current_pin, **read) or
                (old is not None and old != _read_pinned_effective(
                    detail=prior, binding=old_pin, **read)) or
                (acked_effective is not None and acked_effective() != classification_old) or
                engine != _s10_native_bound_engine_readback() or
                store.read() != before):
            raise OriginalSourceGateRefused("S10_SEMANTIC_ORIGINAL_OWNER_CHANGED")
        require_lifecycle_lock()
        return OriginalSemanticReceipt(
            source.generation, None if prior is None else prior["id"],
            current_pin["root_sha256"],
            None if old_pin is None else old_pin["root_sha256"],
            decision, physical, lifecycle_proposal=lifecycle)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        raise OriginalSourceGateRefused("S10_SEMANTIC_PREPARED_REFUSED") from None

def _managed_change_preimages(old: EffectiveSnapshot, candidate: EffectiveSnapshot,
                              decision: EffectiveDecision, *, previous_release: Path,
                              candidate_release: Path, active: Path, owner_uid: int) -> tuple:
    """Read exact changed managed bytes and CAS identities, never replace them.

    Only same-structure no-restart proposals qualify. The sealed old bytes
    must equal the live old bytes; the sealed candidate must match S08d.
    Return in-flight evidence, not a durable intent or a Reload permit.
    """
    from auto_detect_destination_commit import _target, _target_identity

    if (decision != _ordinary_effective_decision((old, True), (candidate, True)) or
            decision.kind not in ("NO_CHANGE", "SAVE_ONLY", "RELOAD_SAFE_CANDIDATE")):
        raise OriginalSourceGateRefused("S10_MANAGED_PREIMAGE_DECISION_INVALID")
    old_hashes = dict(old.linked + old.unlinked)
    new_hashes = dict(candidate.linked + candidate.unlinked)
    names = tuple(sorted(decision.changed_active + decision.changed_inactive))
    if (set(old_hashes) != set(new_hashes) or len(names) != len(set(names)) or
            names != tuple(sorted(name for name in old_hashes
                                  if old_hashes[name] != new_hashes[name]))):
        raise OriginalSourceGateRefused("S10_MANAGED_PREIMAGE_SCOPE_INVALID")
    if not names:
        return ()
    roots = (previous_release, candidate_release, active)
    if len(set(roots)) != 3:
        raise OriginalSourceGateRefused("S10_MANAGED_PREIMAGE_ROOT_ALIAS")
    for root in roots:
        _stat(root, owner_uid, directory=True)
        _stat(root / "managed", owner_uid, directory=True)

    def read(root, name, expected):
        data, info = _target(root / "managed" / name, owner_uid)
        if hashlib.sha256(data).hexdigest() != expected:
            raise OriginalSourceGateRefused("S10_MANAGED_PREIMAGE_BYTES_CHANGED")
        return data, _target_identity(info)

    rows = []
    for name in names:
        if re.fullmatch(r"(?:hostlist|ipset)-[a-z][a-z0-9-]{0,63}\.txt", name) is None:
            raise OriginalSourceGateRefused("S10_MANAGED_PREIMAGE_LOCATOR_INVALID")
        former, former_id = read(previous_release, name, old_hashes[name])
        wanted, wanted_id = read(candidate_release, name, new_hashes[name])
        current, current_id = read(active, name, old_hashes[name])
        if former != current or former == wanted or len({former_id[:2], wanted_id[:2], current_id[:2]}) != 3:
            raise OriginalSourceGateRefused("S10_MANAGED_PREIMAGE_ALIAS_OR_DRIFT")
        rows.append((name, old_hashes[name], new_hashes[name], former_id, wanted_id, current_id))
    return tuple(rows)


@dataclass(frozen=True)
class LearningSingleEditPreimage:
    """Detached original live-file observation; NOT a managed-write intent."""

    physical_generation: str
    physical_candidate_sha256: str
    physical_seal_sha256: str
    logical_generation: str
    logical_candidate_sha256: str
    logical_seal_sha256: str
    before_tree_sha256: str
    after_tree_sha256: str
    acked_postimages: tuple
    owned_source_sha256: tuple
    name: str
    before_sha256: str
    after_sha256: str
    live_identity: tuple
    candidate_identity: tuple
    authorization: str = "NONE"
    physical_transition_allowed: bool = False


def _learning_owned_source_pins(owned_known: dict) -> tuple:
    from auto_detect_owned_sources import KNOWN_HOSTLISTS
    if (type(owned_known) is not dict or set(owned_known) != set(KNOWN_HOSTLISTS) or
            any(type(data) is not bytes for data in owned_known.values())):
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_OWNED_SCOPE")
    return tuple((name, hashlib.sha256(owned_known[name]).hexdigest())
                 for name in sorted(KNOWN_HOSTLISTS))


def _reconstruct_learning_single_edit_images(*, previous: Path, successor: Path,
                                               receipt: LearningSingleEditPreimage,
                                               owned_known: dict, owner_uid: int) -> tuple:
    """Recover original CAS bytes without relying on the mutable live target.

    This is only byte parity. The original transaction must independently
    authorize the receipt and hold the original locks, and P1 must still
    match the exact pinned sources. Any changed source refuses, including
    changes producing identical compiled bytes. No file or journal write.
    """
    from auto_detect_origin_map import (_learning_known_edit_images,
                                       verify_learning_retired_successor)
    from auto_detect_destination_commit import _target, _target_identity
    from shared_apply_seal import _release_hash, _hash_file, MAX_BYTES

    if (type(receipt) is not LearningSingleEditPreimage or
            receipt.authorization != "NONE" or receipt.physical_transition_allowed is not False or
            type(owner_uid) is not int or owner_uid != os.geteuid() or
            not previous.is_absolute() or not successor.is_absolute() or
            previous.parent != successor.parent or previous == successor or
            previous.name != receipt.physical_generation or successor.name != receipt.logical_generation or
            receipt.name not in ("hostlist-youtube.txt", "hostlist-user.txt") or
            _learning_owned_source_pins(owned_known) != receipt.owned_source_sha256):
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_RECONSTRUCTION_SCOPE")
    owned = dict(owned_known)
    relative = "managed/" + receipt.name

    def seal_pins():
        return (_hash_file(previous / "bundle-seal.json", owner_uid, 1024),
                _hash_file(successor / "bundle-seal.json", owner_uid, 1024))

    pins = (receipt.physical_seal_sha256, receipt.logical_seal_sha256)
    if seal_pins() != pins:
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_RECONSTRUCTION_SEAL")
    before_seal = verify_seal(previous, owner=owner_uid)
    after_seal = verify_seal(successor, owner=owner_uid)
    prior_xml = _read(previous / "candidate.xml", owner_uid, 16777216)
    new_xml = _read(successor / "candidate.xml", owner_uid, 16777216)
    plan_raw = _read(successor / "plan.json", owner_uid, 65536)
    if (hashlib.sha256(prior_xml).hexdigest() != before_seal["sha256"]["candidate.xml"] or
            hashlib.sha256(new_xml).hexdigest() != after_seal["sha256"]["candidate.xml"] or
            hashlib.sha256(plan_raw).hexdigest() != after_seal["sha256"]["plan.json"]):
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_RECONSTRUCTION_SOURCE")
    old_pair, new_pair = _learning_known_edit_images(prior_xml, new_xml,
        json.loads(plan_raw), receipt.physical_candidate_sha256, owned)
    old, new = dict(old_pair), dict(new_pair)
    before, after = old[relative], new[relative]
    if (tuple(path for path in old if old[path] != new[path]) != (relative,) or
            tuple((path, hashlib.sha256(data).hexdigest()) for path,data in old_pair) != receipt.acked_postimages or
            hashlib.sha256(before).hexdigest() != receipt.before_sha256 or
            hashlib.sha256(after).hexdigest() != receipt.after_sha256):
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_RECONSTRUCTION_BYTES")
    if verify_learning_retired_successor(previous, successor,
            receipt.physical_candidate_sha256, receipt.logical_candidate_sha256,
            receipt.before_tree_sha256, retired_postimages=receipt.acked_postimages,
            owned_known=owned) != receipt.acked_postimages:
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_RECONSTRUCTION_PARITY")
    changes = tuple((path, _hash_file(previous / "release" / path, owner_uid, MAX_BYTES),
                     hashlib.sha256(data).hexdigest()) for path,data in new_pair)
    desired, desired_info = _target(successor / "release" / relative, owner_uid)
    if (_release_hash(previous / "release", owner_uid, replacements=changes) != receipt.after_tree_sha256 or
            desired != after or _target_identity(desired_info) != receipt.candidate_identity or
            verify_seal(previous, owner=owner_uid) != before_seal or
            verify_seal(successor, owner=owner_uid) != after_seal or seal_pins() != pins or
            owned != owned_known):
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_RECONSTRUCTION_CHANGED")
    return before, after


def _observe_learning_single_edit(*, previous: Path, successor: Path,
                                  active: Path, previous_digest: str,
                                  candidate_digest: str, ack_tree_sha256: str,
                                  owned_known: dict, old: EffectiveSnapshot,
                                  candidate: EffectiveSnapshot,
                                  owner_uid: int) -> LearningSingleEditPreimage:
    """Prepare the exact read-side evidence for a same-epoch known-list CAS.

    The native caller must independently obtain the ACK-tree digest, owned
    sources and effective snapshots under original FD9/P2a/FD4/target locks.
    Reuse the existing compiler/full-tree parity and original CAS readers.
    No WAL change, no file replacement, no Config save and no new owner.
    In particular the fresh candidate's epoch is NOT the live epoch.
    """
    from auto_detect_origin_map import observe_retired_managed_postimages
    from auto_detect_destination_commit import _target, _target_identity
    from neutral_effective_diff import _MANAGED, _REF_OPTIONS
    from global_exclusions import segments
    from shared_apply_seal import _release_hash, _hash_file, MAX_BYTES

    if (type(owner_uid) is not int or owner_uid != os.geteuid() or
            type(owned_known) is not dict or previous.parent != successor.parent or
            not _ID.fullmatch(previous.name) or not _ID.fullmatch(successor.name) or
            previous == successor or not all(p.is_absolute() for p in (previous, successor, active))):
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_SCOPE")
    # The pure classifier validates detached snapshot shapes before their
    # locators are used. The sealed bytes and actual argv are rechecked below.
    _ordinary_effective_decision((old, True), (candidate, True))
    owned = dict(owned_known)
    owned_pins = _learning_owned_source_pins(owned)
    roots = (previous / "release", successor / "release", active)
    def root_identities():
        stats = tuple(_stat(root, owner_uid, directory=True) for root in roots)
        return tuple((info.st_dev, info.st_ino) for info in stats)

    root_ids = root_identities()
    if len(set(root_ids)) != 3:
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_ROOT_ALIAS")

    def seal_snapshot(work):
        seal = verify_seal(work, owner=owner_uid)
        pin = _hash_file(work / "bundle-seal.json", owner_uid, 1024)
        return seal, pin

    def check_effective(work, effective):
        release = work / "release"
        args = _read(release / "dvtws.original.args", owner_uid, 262144)
        if hashlib.sha256(args).hexdigest() != effective.argv_sha256:
            raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_ARGV_CHANGED")
        linked = set()
        for row in segments(args.decode("utf-8")):
            for token in row:
                flag, sep, value = token.partition("=")
                if flag in _REF_OPTIONS:
                    if not sep or not value.startswith(_MANAGED):
                        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_EXTERNAL_REF")
                    linked.add(value[len(_MANAGED):])
        managed = release / "managed"
        _stat(managed, owner_uid, directory=True)
        digests = dict(effective.linked + effective.unlinked)
        if (linked != set(dict(effective.linked)) or
                set(os.listdir(managed)) != set(digests) or
                any(_hash_file(managed / name, owner_uid, MAX_BYTES) != digest
                    for name, digest in digests.items())):
            raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_EFFECTIVE_CHANGED")

    def observe():
        before_seal, before_pin = seal_snapshot(previous)
        after_seal, after_pin = seal_snapshot(successor)
        check_effective(previous, old)
        check_effective(successor, candidate)
        pins = observe_retired_managed_postimages(previous, active, ack_tree_sha256,
                                                   owner=owner_uid)
        known = {Path(path).name: digest for path, digest in pins}
        effective_live = replace(old,
            linked=tuple((name, known.get(name, digest)) for name, digest in old.linked),
            unlinked=tuple((name, known.get(name, digest)) for name, digest in old.unlinked))
        decision = _ordinary_effective_decision((effective_live, True), (candidate, True))
        if (decision.kind != "RELOAD_SAFE_CANDIDATE" or decision.changed_inactive or
                len(decision.changed_active) != 1 or decision.changed_active[0] not in known):
            raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_NOT_ONE_ACTIVE_KNOWN")
        name = decision.changed_active[0]
        relative = "managed/" + name
        before, live_stat = _target(active / relative, owner_uid)
        after, candidate_stat = _target(successor / "release" / relative, owner_uid)
        old_stat = _stat(previous / "release" / relative, owner_uid)
        old_sha = hashlib.sha256(before).hexdigest()
        new_sha = hashlib.sha256(after).hexdigest()
        live_id, candidate_id = _target_identity(live_stat), _target_identity(candidate_stat)
        if (old_sha != known[name] or new_sha != dict(candidate.linked)[name] or
                old_sha == new_sha or
                len({live_id[:2], candidate_id[:2], (old_stat.st_dev, old_stat.st_ino)}) != 3):
            raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_CAS_CHANGED")
        # The projected live tree keeps every physical epoch byte; do NOT
        # use the fresh candidate seal as the expected post-write tree.
        after_tree = _release_hash(active, owner_uid, replacement=(relative, old_sha, new_sha))
        if (_release_hash(active, owner_uid) != ack_tree_sha256 or
                root_identities() != root_ids or
                seal_snapshot(previous) != (before_seal, before_pin) or
                seal_snapshot(successor) != (after_seal, after_pin) or
                _target_identity(_target(active / relative, owner_uid)[1]) != live_id or
                _target_identity(_target(successor / "release" / relative, owner_uid)[1]) != candidate_id or
                owned != owned_known):
            raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_OBSERVATION_CHANGED")
        receipt = LearningSingleEditPreimage(previous.name, previous_digest, before_pin,
            successor.name, candidate_digest, after_pin, ack_tree_sha256, after_tree,
            pins, owned_pins, name, old_sha, new_sha, live_id, candidate_id)
        if (_reconstruct_learning_single_edit_images(previous=previous, successor=successor,
                receipt=receipt, owned_known=owned, owner_uid=owner_uid) != (before, after) or
                _release_hash(active, owner_uid) != ack_tree_sha256 or
                _target_identity(_target(active / relative, owner_uid)[1]) != live_id or
                owned != owned_known):
            raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_COMPILER_CHANGED")
        return receipt

    first = observe()
    if observe() != first:
        raise OriginalSourceGateRefused("S14_AUTO_SINGLE_EDIT_OBSERVATION_RACED")
    return first


def native_recheck_running_prepared_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None = None, learning_cutover: bool = False,
        idle_pin: str | None = None, learning_checkpoint: dict | None = None):
    """Join the ordinary PREPARED proposal to the original locked native owner.

    The original coordinator must obtain source/semantic before Config lock,
    then supply the same original input and the actual locked Config digest.
    No nested PHP preflight, no P2a acquisition, no WAL advance or signal.
    This is not a Reload permit: observe exact managed-list CAS preimages
    and executable/argv, but mutation-bound CAS, atomic promotion and
    recovery still belong to the original transaction coordinator.
    """
    from shared_apply_operation import SharedApplyOperation, DEFAULT_ROOT
    from shared_apply_seal import WORK
    from auto_detect_original_lock_handoff import (CONFIG_PATH, assert_inherited_config_fd,
        _prepared_preview_scope, prepared_learning_observation_locked)
    from neutral_schema3_previous_physical import (
        CompletePriorPreimage, LockedRunningPredecessor,
        DetachedLearningProducerPreimage, LockedRunningLearningPreimage,
        attest_bound_running_predecessor_under_fd9, _running_executable_identity,
        _attest_running_cutover_producer_locked,
        _running_native, CHILD_EXEC, CHILD_PID, MONITOR_PID, COMMON_ACTIVE)
    from voice_ipfw_adapter import require_lifecycle_lock

    try:
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(operation) is not str or not _ID.fullmatch(operation) or
                type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
                type(config_digest) is not str or not re.fullmatch(r"[a-f0-9]{64}", config_digest) or
                type(source) is not SourceGateReceipt or source.generation != operation or
                type(source.requested_enabled) is not bool or
                type(semantic) is not OriginalSemanticReceipt or semantic.generation != operation or
                type(semantic.previous_physical) is not CompletePriorPreimage or
                semantic.status != "ORIGINAL_PREPARED_SEMANTIC_PROPOSAL_ONLY" or
                semantic.authorization != "NONE" or semantic.physical_transition_allowed or
                semantic.promotion_allowed or semantic.final_original_fd9_reattest_required is not True):
            raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_SCOPE_REQUIRED")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        store = SharedApplyOperation(DEFAULT_ROOT, owner=0)
        before = store.read()
        claimed = (learning_cutover is True and type(learning_checkpoint) is dict and
                   before == learning_checkpoint and before.get("phase") == "activating")
        if (type(before) is not dict or (not claimed and before.get("phase") != "prepared") or
                "found" in before or type(before.get("manifest")) is not dict or
                type(before.get("previous_manifest")) is not dict or
                type(before.get("previous")) is not dict):
            raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_BOUND_REQUIRED")
        detail, prior = before["detail"], before["previous"]
        pin, old_pin = before["manifest"], before["previous_manifest"]
        if (detail["id"] != operation or prior["id"] == operation or
                detail["base"] != config_digest or prior["candidate"] != config_digest or
                semantic.previous_generation != prior["id"] or
                semantic.candidate_root_sha256 != pin["root_sha256"] or
                semantic.previous_root_sha256 != old_pin["root_sha256"] or
                source.original_seal_sha256 != pin["seal_sha256"]):
            raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_IDENTITY_CHANGED")
        if type(learning_cutover) is not bool or (idle_pin is not None and not learning_cutover):
            raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_CUTOVER_SCOPE_REQUIRED")
        if learning_checkpoint is not None:
            from shared_apply_operation import _validate_running_learning_checkpoint
            if (not learning_cutover or type(learning_checkpoint) is not dict or
                    learning_checkpoint != before or "running_predecessor" not in before):
                raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_CHECKPOINT_SCOPE_REQUIRED")
            _validate_running_learning_checkpoint(before)
        if learning_cutover and (
                pin.get("schema") != 2 or old_pin.get("schema") != 1 or
                detail.get("page") != "strategies" or prior.get("page") != "strategies" or
                detail.get("changed_fields") != ["hostlist.mode"] or
                detail["base"] == detail["candidate"] or
                ("running_predecessor" in before) != (learning_checkpoint is not None) or
                source.mode != "auto" or source.requested_enabled is not True or
                source.native_candidate_sha256 != detail["candidate"] or
                type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count or
                type(source.native) is not NativeParity or source.native.mode != "auto" or
                not 0 < source.native.learning_native_count <= 255 or
                semantic.lifecycle_proposal != "RESTART" or
                semantic.decision.kind != "RESTART_REQUIRED" or
                (idle_pin is None) != (queue_fd is None) or
                (idle_pin is not None and (type(idle_pin) is not str or
                    not re.fullmatch(r"[a-f0-9]{64}", idle_pin) or
                    type(queue_fd) is not int or queue_fd < 3 or queue_fd in (9, config_fd)))):
            raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_CUTOVER_SCOPE_REQUIRED")
        # The old learning-to-learning ACK preview is NOT an inert owner.
        learning_locked = queue_fd is not None and not learning_cutover
        if learning_locked and (type(queue_fd) is not int or queue_fd < 3 or
                queue_fd in (9, config_fd) or not _prepared_preview_scope(before) or
                source.mode != "auto" or source.requested_enabled is not True or
                semantic.lifecycle_proposal != "RELOAD" or
                semantic.decision.kind != "RELOAD_SAFE_CANDIDATE"):
            raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_SCOPE_REQUIRED")
        inputs = decode_pipe(raw_pipe)
        if (learning_locked or learning_cutover) and inputs["mode"] != b"auto":
            raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_INPUT_CHANGED")
        digest = detail["candidate"] if inputs["mode"] == b"auto" else None

        def observe_cutover_idle():
            if not learning_cutover:
                return None
            if claimed:
                from shared_apply_operation import _running_idle_producer_digest
                receipt = _attest_running_cutover_producer_locked(before, config_fd=config_fd,
                    queue_fd=queue_fd, detached_learning=True)
                if (type(receipt) is not DetachedLearningProducerPreimage or
                        (None if receipt.rows is None else _running_idle_producer_digest(receipt.rows)) != idle_pin):
                    raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CLAIM_IDLE_CHANGED")
                return receipt
            marker = {} if idle_pin is None else {"idle_producer_sha256": idle_pin}
            # This projection is never written to the journal. Both existing
            # base inodes must match the caller's original pre-Config P2a
            # observation; the absent/empty branch creates nothing.
            return _attest_running_cutover_producer_locked(
                {**before, "running_predecessor": marker}, config_fd=config_fd,
                queue_fd=queue_fd, detached_learning=True)

        def observe():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if store.read() != before:
                raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_JOURNAL_CHANGED")
            idle = observe_cutover_idle()
            engine = _s10_native_bound_engine_readback()
            fresh = native_original_bound_effective_fd9(
                operation, raw_pipe, digest, bound_record=before)
            if fresh != source:
                raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_SOURCE_CHANGED")
            read = dict(parent=WORK, sources=Path(__file__).parent, owner_uid=0,
                        engine_version=engine["engine_version"])
            candidate = _read_pinned_effective(detail=detail, binding=pin, **read)
            old = _read_pinned_effective(detail=prior, binding=old_pin, **read)
            if candidate != (fresh.effective, fresh.requested_enabled) or old[1] is not True:
                raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_EFFECTIVE_CHANGED")
            learning_edit = None
            if learning_locked:
                with prepared_learning_observation_locked(before, queue_fd=queue_fd,
                                                           config_fd=config_fd) as (tree, owned):
                    if tree != semantic.previous_physical.active_release_sha256:
                        raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_ACK_CHANGED")
                    learning_edit = _observe_learning_single_edit(previous=WORK / prior["id"],
                        successor=WORK / detail["id"], active=COMMON_ACTIVE,
                        previous_digest=prior["candidate"], candidate_digest=detail["candidate"],
                        ack_tree_sha256=tree, owned_known=owned, old=old[0], candidate=candidate[0],
                        owner_uid=0)
                    if (learning_edit.physical_seal_sha256 != old_pin["seal_sha256"] or
                            learning_edit.logical_seal_sha256 != pin["seal_sha256"]):
                        raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_SEAL_CHANGED")
                    known = {Path(path).name: sha for path, sha in learning_edit.acked_postimages}
                    effective_live = replace(old[0],
                        linked=tuple((name, known.get(name, sha)) for name, sha in old[0].linked),
                        unlinked=tuple((name, known.get(name, sha)) for name, sha in old[0].unlinked))
                    decision = _ordinary_effective_decision((effective_live, True), candidate)
                    if decision.changed_active != (learning_edit.name,) or decision.changed_inactive:
                        raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_DECISION_CHANGED")
            else:
                decision = _ordinary_effective_decision(old, candidate)
            unchanged_restart = (_unchanged_running_restart(detail) and
                                 semantic.lifecycle_proposal == "RESTART")
            proposal = (_running_transaction_proposal(detail, fresh.requested_enabled, decision)
                        if unchanged_restart else _running_lifecycle_proposal(fresh.requested_enabled, decision))
            if unchanged_restart:
                _attest_unchanged_restart_releases(before)
            if (decision != semantic.decision or proposal != semantic.lifecycle_proposal):
                raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_DECISION_CHANGED")
            physical = attest_bound_running_predecessor_under_fd9(
                before, preimage=semantic.previous_physical,
                config_fd=config_fd, config_digest=config_digest,
                **({"queue_fd": queue_fd} if learning_locked else {}),
                **({"learning_cutover": True} if learning_cutover else {}))
            if (type(physical) is not LockedRunningPredecessor or
                    physical.generation != operation or physical.previous_generation != prior["id"] or
                    physical.previous_root_sha256 != old_pin["root_sha256"] or
                    physical.config_base_sha256 != config_digest or
                    physical.authorization != "NONE" or physical.physical_transition_allowed or
                    physical.executable_identity is not None or
                    physical.managed_preimages is not None or physical.learning_single_edit is not None or
                    (learning_cutover and physical.epoch_sha256 is not None) or
                    (learning_locked and (physical.release_sha256 != learning_edit.before_tree_sha256 or
                                          physical.epoch_sha256 is None))):
                raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_PHYSICAL_CHANGED")
            executable = _running_executable_identity(
                physical.running.pid, engine["engine_sha256"],
                executable=Path(CHILD_EXEC), runner=subprocess.run)
            managed = None
            if not learning_locked and not unchanged_restart and fresh.requested_enabled and decision.kind in (
                    "NO_CHANGE", "SAVE_ONLY", "RELOAD_SAFE_CANDIDATE"):
                managed = _managed_change_preimages(
                    old[0], candidate[0], decision,
                    previous_release=WORK / prior["id"] / "release",
                    candidate_release=WORK / detail["id"] / "release",
                    active=COMMON_ACTIVE, owner_uid=0)
            # Bracket TEXT and list observation with original PID/birth/argv census,
            # and original installed-engine guard, not a second provenance.
            if (_running_native(WORK / prior["id"] / "release", owner_uid=0,
                                child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
                    != physical.running or engine != _s10_native_bound_engine_readback() or
                    store.read() != before):
                raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_EXECUTABLE_CHANGED")
            physical = replace(physical, executable_identity=executable,
                               managed_preimages=managed, learning_single_edit=learning_edit)
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if observe_cutover_idle() != idle:
                raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_IDLE_CHANGED")
            return fresh, candidate, old, decision, physical, engine, idle

        first = observe()
        if observe() != first or store.read() != before:
            raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_WITNESS_CHANGED")
        # In-flight observation only. A caller must not manufacture an
        # ACTIVATING or terminal record from this return value. Preserve
        # the distinct original producer preimage rather than dropping it.
        if learning_cutover:
            if type(first[6]) is not DetachedLearningProducerPreimage:
                raise OriginalSourceGateRefused("S14_LOCKED_LEARNING_PREIMAGE_REQUIRED")
            return LockedRunningLearningPreimage(first[4], first[6])
        return first[4]
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError):
        raise OriginalSourceGateRefused("S10_LOCKED_RUNNING_PRECHECK_REFUSED") from None


def native_checkpoint_running_learning_prepared_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None = None, idle_pin: str | None = None) -> tuple:
    """Persist the original pre-cut checkpoint once; never a launch permit."""
    return _native_running_learning_prepared_fd9(operation, raw_pipe, source=source,
        semantic=semantic, config_fd=config_fd, config_digest=config_digest,
        queue_fd=queue_fd, idle_pin=idle_pin, reattest=False)


def native_reattest_running_learning_prepared_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None = None, idle_pin: str | None = None) -> tuple:
    """Compare a fresh joined observation to the exact durable pre-cut pin.

    No WAL write, physical transition, epoch creation or Config authority.
    The caller must still hold the original FD9/P2a/FD4, not replay a receipt.
    """
    return _native_running_learning_prepared_fd9(operation, raw_pipe, source=source,
        semantic=semantic, config_fd=config_fd, config_digest=config_digest,
        queue_fd=queue_fd, idle_pin=idle_pin, reattest=True)


def native_transition_running_learning_cutover_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None = None, idle_pin: str | None = None,
        cancel: bool = False) -> tuple:
    """Private first-cut claim/zero-cut cancellation, never public dispatch."""
    if type(cancel) is not bool:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CUT_CLAIM_SCOPE")
    return _native_running_learning_prepared_fd9(operation, raw_pipe, source=source,
        semantic=semantic, config_fd=config_fd, config_digest=config_digest,
        queue_fd=queue_fd, idle_pin=idle_pin, reattest=True, transition=True, cancel=cancel)


def _native_running_learning_prepared_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None, idle_pin: str | None, reattest: bool,
        transition: bool = False, cancel: bool = False) -> tuple:
    """Shared pre-cut observation and original WAL transition, no actuator."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_previous_physical import (LockedRunningLearningPreimage,
        PreviousPhysicalRefused, observe_running_learning_history_locked)
    from shared_apply_operation import (SharedApplyOperation, SharedOperationError,
        _running_learning_prepared_pin, _validate_running_learning_checkpoint)
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd != 3)) or
            (idle_pin is None) != (queue_fd is None)):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_LOCK_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != ("activating" if cancel else "prepared") or
            before.get("detail", {}).get("id") != operation or
            before.get("manifest", {}).get("schema") != 2 or
            before.get("previous_manifest", {}).get("schema") != 1 or
            ("running_predecessor" in before) != reattest):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_OWNER_REQUIRED")
    if reattest:
        _validate_running_learning_checkpoint(before)
    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != before:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_OWNER_CHANGED")
        proof = native_recheck_running_prepared_fd9(operation, raw_pipe,
            source=source, semantic=semantic, config_fd=config_fd,
            config_digest=config_digest, queue_fd=queue_fd,
            learning_cutover=True, idle_pin=idle_pin,
            **({"learning_checkpoint": before} if reattest else {}))
        if (type(proof) is not LockedRunningLearningPreimage or
                (proof.producer.layout[0] == "idle") != (queue_fd is not None)):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_PREIMAGE_CHANGED")
        # FD9 and the original borrowed P2a OFD exclude history writers.
        # The history reader brackets its own complete qualification; the
        # WAL writer repeats this joined observation once, not four full
        # archive/ACK scans for the same pre-cut checkpoint.
        try:
            old_history = observe_running_learning_history_locked(before, queue_fd)
        except PreviousPhysicalRefused:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_HISTORY_SCOPE") from None
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != before:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_OWNER_CHANGED")
        return proof, old_history

    proof, old_history = observe()
    if reattest:
        # Strip the existing field only for canonical serialization, never
        # project an unmarked owner to a native reader or the WAL writer.
        original = {key: value for key, value in before.items() if key != "running_predecessor"}
        try:
            expected = _running_learning_prepared_pin({**original, "phase": "prepared"}, proof, old_history)
            if cancel:
                expected["state"] = "running-learning-activating"
        except SharedOperationError:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_WITNESS_CHANGED") from None
        if expected != before["running_predecessor"]:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_WITNESS_CHANGED")
        if transition:
            result = store._transition_running_learning_cutover(before, proof, old_history,
                observe, config_fd=config_fd, cancel=cancel)
            return result, proof, old_history
        if (observe() != (proof, old_history) or store.read() != before):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_WITNESS_CHANGED")
        return before, proof, old_history
    result = store._checkpoint_running_learning_prepared(before, proof, old_history,
        observe, config_fd=config_fd)
    if (result != {**before, "running_predecessor":
                   _running_learning_prepared_pin(before, proof, old_history)} or
            store.read() != result):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_CHECKPOINT_READBACK_REQUIRED")
    return result, proof, old_history


def _running_learning_install_record(operation: str, *, config_fd: int) -> tuple:
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import SharedApplyOperation, _validate_running_learning_checkpoint
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    if type(config_fd) is not int or config_fd != 4:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_CONFIG_FD")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "activating" or
            record.get("detail", {}).get("id") != operation or
            record.get("running_predecessor", {}).get("schema") != 2):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_OWNER")
    _validate_running_learning_checkpoint(record)
    return store, record


def _run_running_learning_d15_shell(action: str, operation: str, witness: str, *,
                                     config_fd: int, queue_fd: int | None) -> None:
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined, SCRIPT
    command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
               "shared-apply-running-learning-d15", action, operation, witness)
    if queue_fd is not None:
        command += ("--inherited-queue",)
    inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
    reply = _run_bound_restore_joined(command, pass_fds=inherited, budget=120, capture_output=True)
    expected = b"running-learning-d15=" + (b"installed" if action == "prepare" else b"restored") + b"\n"
    if reply.returncode != 0 or reply.stdout != expected:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_OUTCOME_UNCERTAIN")


def native_install_running_learning_prelaunch_fd9(operation: str, witness: str, raw_pipe: bytes, *,
                                                  source: SourceGateReceipt, semantic: OriginalSemanticReceipt,
                                                  config_fd: int, config_digest: str,
                                                  queue_fd: int | None = None, idle_pin: str | None = None):
    """Claim and execute private physical D15 once; no Auto launch.

    Never enter the installer from an already-pending ACTIVATING owner.
    On an uncertain reply retain that obligation; recovery classifies the
    physical image independently, even if the previous tree is still intact.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_epoch_receipts import MAX_EPOCHS
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    from shared_apply_operation import (SharedApplyOperation, _config_observation_witness,
        _validate_running_learning_prepared)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if type(config_fd) is not int or config_fd != 4:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_CONFIG_FD")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            before.get("detail", {}).get("id") != operation or
            before.get("running_predecessor", {}).get("schema") != 2 or
            before["detail"]["base"] != config_digest):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_FRESH_CLAIM_REQUIRED")
    _validate_running_learning_prepared(before)
    # D16 must preserve the entire pinned history, not reclaim it after
    # stopping the old owner. Fail before the first physical cut.
    if before["running_predecessor"]["history"][2] >= MAX_EPOCHS:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HISTORY_CAPACITY")
    plan_hash = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    if witness != _config_observation_witness(before["detail"], plan_hash, config_digest):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_CONFIG_WITNESS")
    record, _, _ = native_transition_running_learning_cutover_fd9(operation, raw_pipe,
        source=source, semantic=semantic, config_fd=config_fd, config_digest=config_digest,
        queue_fd=queue_fd, idle_pin=idle_pin)
    args = dict(config_fd=config_fd, witness=witness, queue_fd=queue_fd)
    attest_running_learning_install_locked(record, stage="before", **args)
    _run_running_learning_d15_shell("prepare", operation, witness, config_fd=config_fd, queue_fd=queue_fd)
    receipt = attest_running_learning_install_locked(record, stage="prelaunch", **args)
    if store.read() != record:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_OWNER_CHANGED")
    return receipt


def native_claim_running_learning_bootstrap_fd9(operation: str, witness: str, *, config_fd: int) -> dict:
    """Claim pristine base provisioning at exact D15, before releasing FD4.

    No P2a exists in this branch. Caller MUST close its original Config
    FD4 before entering the private fresh-base context below. No launch.
    """
    from auto_detect_storage import _pristine_base_pin, ENGINE_USER, ROOT
    from auto_detect_owner import _observe_managed_config_image
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    import pwd
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    if (marker["producer"]["layout"][0] not in ("absent", "empty") or
            "bootstrap" in marker or "d16" in marker):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_FRESH_REQUIRED")
    before = attest_running_learning_install_locked(record, stage="prelaunch",
        config_fd=config_fd, witness=witness)
    saved = _observe_managed_config_image(record["previous"], record["previous_manifest"], config_fd)
    native_user = pwd.getpwnam(ENGINE_USER)
    if native_user.pw_uid <= 0 or native_user.pw_gid <= 0:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ENGINE")
    expected = _pristine_base_pin(ROOT, uid=0, engine_gid=native_user.pw_gid)
    if (json.loads(json.dumps(expected[1])) != marker["producer"]["layout"] or
            attest_running_learning_install_locked(record, stage="prelaunch",
                config_fd=config_fd, witness=witness) != before or
            _pristine_base_pin(ROOT, uid=0, engine_gid=native_user.pw_gid) != expected or
            _observe_managed_config_image(record["previous"], record["previous_manifest"], config_fd) != saved or
            store.read() != record):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_PREIMAGE_CHANGED")
    result = {**record, "running_predecessor": {**marker, "bootstrap": {
        "state": "claimed", "parent": list(expected[0]), "config_raw_sha256": saved[1]}}}
    if store._persist_record(result) != result or store.read() != result:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLAIM_READBACK")
    return result


def _running_learning_bootstrap_no_fd4(*, fresh: bool = False) -> None:
    """Private context reserves FD3/P2a and requires Config FD4 closed."""
    for number in ((3, 4) if fresh else (4,)):
        try:
            os.fstat(number)
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise
        else:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_DESCRIPTOR_BUSY")


def _running_learning_bootstrap_probe_config_released(expected_sha256: str) -> None:
    """One short nonblocking probe BEFORE P2a; never a Config writer.

    Closed FD4 in a child alone cannot prove its parent unlocked Config.
    Verify the original inode, exact raw image, and release the probe OFD
    before creating a base file or acquiring P2a. A busy Config refuses.
    """
    import fcntl
    from auto_detect_original_lock_handoff import CONFIG_PATH
    _running_learning_bootstrap_no_fd4(fresh=True)
    path = CONFIG_PATH
    parent = path.parent.lstat()
    def pin(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
                st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISDIR(parent.st_mode) or parent.st_mode & 0o022 or
                not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or
                info.st_uid != parent.st_uid or info.st_gid != parent.st_gid or info.st_gid != 0 or
                info.st_nlink != 1 or not 0 < info.st_size <= MAX_XML or
                pin(path.lstat()) != pin(info)):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CONFIG_SCOPE")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CONFIG_BUSY") from None
        raw = os.pread(fd, info.st_size + 1, 0)
        if (len(raw) != info.st_size or hashlib.sha256(raw).hexdigest() != expected_sha256 or
                pin(os.fstat(fd)) != pin(info) or pin(path.lstat()) != pin(info)):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CONFIG_CHANGED")
    finally:
        os.close(fd)
    _running_learning_bootstrap_no_fd4(fresh=True)


@contextmanager
def native_prepare_running_learning_bootstrap_fd9(operation: str, *, claim: dict):
    """Prepare fresh base and hold the original P2a BEFORE opening Config.

    Only the durable, unused D15 bootstrap claim authorizes this context.
    Retain the original absent/empty preimage separately from the fresh
    idle base. Do not recover/replay a lost claim or partially created root.
    The returned FD3 is not a launch permit. A later joined FD4 observer
    must qualify the exact ready image; ordinary D15/D16 remain fenced.
    """
    import pwd
    from auto_detect_storage import (_pristine_base_pin, _prepare_pristine_learning_base,
        ROOT, ENGINE_USER)
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_schema3_previous_physical import (_learning_producer_layout,
        observe_running_learning_history_locked)
    from neutral_schema3_quiescent_preimage import (_verify_idle_producer, _zero_processes,
        PRODUCER_ROOT, EPOCH_ROOT, DAEMON_PID)
    from shared_apply_operation import SharedApplyOperation, _validate_running_learning_checkpoint
    from voice_ipfw_adapter import require_lifecycle_lock
    from voice_live_inspect import CHILD_PID, MONITOR_PID
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or ROOT != PRODUCER_ROOT):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_SCOPE")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(claim) is not dict or record != claim or
            type(record) is not dict or record.get("phase") != "activating" or
            record.get("detail", {}).get("id") != operation or
            record.get("running_predecessor", {}).get("bootstrap", {}).get("state") != "claimed"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLAIM_REQUIRED")
    _validate_running_learning_checkpoint(record)
    marker = record["running_predecessor"]
    boot = marker["bootstrap"]
    original = marker["producer"]["layout"]
    expected = (tuple(boot["parent"]), ("absent",) if original[0] == "absent" else
        ("empty", tuple(original[1])))
    identity = pwd.getpwnam(ENGINE_USER)
    if identity.pw_uid <= 0 or identity.pw_gid <= 0:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ENGINE")
    def owner():
        require_lifecycle_lock()
        _running_learning_bootstrap_no_fd4()
        if store.read() != record:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_OWNER_CHANGED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    def history():
        if json.loads(json.dumps(observe_running_learning_history_locked(record, None))) != marker["history"]:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_HISTORY_CHANGED")
    _running_learning_bootstrap_no_fd4(fresh=True)
    owner()
    history()
    if _pristine_base_pin(ROOT, uid=0, engine_gid=identity.pw_gid) != expected:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_PREIMAGE_CHANGED")
    owner()
    _running_learning_bootstrap_probe_config_released(boot["config_raw_sha256"])
    owner()
    # Durable one-shot write claim. If its reply is lost, the unused
    # preflight claim cannot be replayed, even while the root is untouched.
    provisioning = {**record, "running_predecessor": {**marker, "bootstrap": {
        **boot, "state": "provisioning"}}}
    if store._persist_record(provisioning) != provisioning or store.read() != provisioning:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_PROVISION_READBACK")
    record = provisioning
    owner()
    _running_learning_bootstrap_probe_config_released(boot["config_raw_sha256"])
    _prepare_pristine_learning_base(ROOT, uid=0, engine_gid=identity.pw_gid, expected=expected)
    owner()
    _running_learning_bootstrap_probe_config_released(boot["config_raw_sha256"])
    queue, receipts = _original_epoch_queue()
    if queue.root != ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ORIGINAL_SCOPE")
    with queue.exclusive(fresh_only=True):
        if queue.locked_fd != 3:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_FD3_REQUIRED")
        def observe():
            owner()
            st = ROOT.parent.lstat()
            if (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid) != expected[0]:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_PARENT_CHANGED")
            layout = _learning_producer_layout(ROOT, queue.locked_fd)
            rows = _verify_idle_producer(queue, receipts)
            history()
            if _learning_producer_layout(ROOT, queue.locked_fd) != layout:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_LAYOUT_CHANGED")
            return {"layout": json.loads(json.dumps(layout)), "rows": json.loads(json.dumps(rows))}
        observed = observe()
        if observe() != observed:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_POSTIMAGE_CHANGED")
        result = {**record, "running_predecessor": {**marker, "bootstrap": {
            **boot, "state": "ready", "producer": observed}}}
        if store._persist_record(result) != result or store.read() != result:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_READY_READBACK")
        record = result
        if observe() != observed:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_READY_CHANGED")
        try:
            yield queue
        finally:
            _running_learning_bootstrap_no_fd4()


def native_cancel_running_learning_bootstrap_fd9(operation: str, witness: str, *, config_fd: int) -> dict:
    """Cancel only a fully unchanged pre-base claim, never a partial base.

    This is an original warm D15 recovery prerequisite. Keep a cancelled
    marker until D15 restore closes the whole WAL: no second provisioning.
    Config has been reacquired without P2a only because it is still absent.
    """
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    boot = marker.get("bootstrap", {})
    if boot.get("state") not in ("claimed", "provisioning"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_PRISTINE_REQUIRED")
    args = dict(config_fd=config_fd, witness=witness)
    before = attest_running_learning_install_locked(record, stage="bootstrap-pristine", **args)
    if (attest_running_learning_install_locked(record, stage="bootstrap-pristine", **args) != before or
            store.read() != record):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CANCEL_CHANGED")
    result = {**record, "running_predecessor": {**marker, "bootstrap": {**boot, "state": "cancelled"}}}
    if store._persist_record(result) != result or store.read() != result or (
            attest_running_learning_install_locked(result, stage="prelaunch", **args) != before[0]):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CANCEL_READBACK")
    return result


def _running_learning_bootstrap_close_image(marker: dict) -> tuple:
    """Read exact zero-byte base and namespace, without opening a new P2a."""
    from auto_detect_storage import ROOT, _secure, ROOT_MODE, FILE_MODE, PENDING_MODE
    from auto_detect_post_drop import _d16_directory_pin, _d16_file_pin, _d16_file_pins_digest
    boot = marker["bootstrap"]
    base = boot["producer"]
    layout = marker.get("d16", {}).get("producer_layout", base["layout"])
    parent = ROOT.parent.lstat()
    if list((parent.st_dev, parent.st_ino, parent.st_mode, parent.st_uid, parent.st_gid)) != boot["parent"]:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_PARENT")
    gid = layout[1][4]
    _secure(ROOT, directory=True, uid=0, gid=gid, mode=ROOT_MODE)
    _secure(ROOT / "pending", directory=True, uid=0, gid=0, mode=PENDING_MODE)
    lock = _secure(ROOT / "worker.lock", directory=False, uid=0, gid=0, mode=0o600, links=1)
    lock_layout = (lock.st_dev, lock.st_ino, lock.st_mode, lock.st_uid, lock.st_gid,
                   lock.st_nlink, lock.st_mtime_ns, lock.st_ctime_ns)
    if (json.loads(json.dumps(("idle", _d16_directory_pin(ROOT),
            _d16_directory_pin(ROOT / "pending"), lock_layout))) != layout or
            set(os.listdir(ROOT)) != {"pending", "inbox.txt", "debug.log", "worker.lock"} or
            list((ROOT / "pending").iterdir()) or lock.st_size):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_LAYOUT")
    pins = []
    for name, row in zip(("inbox.txt", "debug.log"), base["rows"]):
        path = ROOT / name
        info = _secure(path, directory=False, uid=0, gid=gid, mode=FILE_MODE, links=1)
        pin = _d16_file_pin(info)
        if [info.st_dev, info.st_ino, info.st_size, hashlib.sha256(b"").hexdigest()] != row or info.st_size:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_DATA")
        pins.append(pin)
    if ("d16" in marker and _d16_file_pins_digest(tuple(pins)) != marker["d16"]["base_sha256"]):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_FILE_PIN")
    return (*pins, _d16_file_pin(lock))


def native_claim_running_learning_bootstrap_close_fd9(operation: str, witness: str, *,
                                                       config_fd: int, queue_fd: int) -> dict:
    """One original close claim while P2a/FD4 are still joined."""
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    from auto_detect_post_drop import _d16_file_pins_digest
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    boot = marker.get("bootstrap", {})
    d16 = marker.get("d16", {}).get("state")
    if boot.get("state") != "ready" or d16 not in (None, "cleaned") or queue_fd != 3:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_SCOPE")
    args = dict(config_fd=config_fd, witness=witness, queue_fd=queue_fd,
                stage="d16-cleaned" if d16 else "bootstrap-ready")
    before = attest_running_learning_install_locked(record, **args)
    pins = _running_learning_bootstrap_close_image(marker)
    if (attest_running_learning_install_locked(record, **args) != before or
            _running_learning_bootstrap_close_image(marker) != pins or store.read() != record):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_CHANGED")
    result = {**record, "running_predecessor": {**marker, "bootstrap": {
        **boot, "state": "closing", "close_sha256": _d16_file_pins_digest(pins)}}}
    if store._persist_record(result) != result or store.read() != result or (
            attest_running_learning_install_locked(result, **args) != before or
            _running_learning_bootstrap_close_image(result["running_predecessor"]) != pins):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_READBACK")
    return result


def native_close_running_learning_bootstrap_fd9(operation: str, *, claim: dict) -> dict:
    """Erase only an exact fresh idle base, AFTER the sole P2a OFD closes.

    All native queue owners use the same FD9. No P2a or Config writer is
    introduced here. A full all-PID census includes retained lock FDs;
    an uncertain erasing claim or partial deletion is never replayed.
    Caller must rejoin Config and qualify D15 before restoring List.
    """
    from auto_detect_storage import ROOT, _pristine_base_pin, ENGINE_USER
    from auto_detect_post_drop import _d16_file_pin, _d16_file_pins_digest, _d16_directory_pin
    from auto_detect_fd import FDState, _probe_attested_original_inode
    from neutral_schema3_previous_physical import observe_running_learning_history_locked
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _zero_processes, DAEMON_PID
    from voice_live_inspect import CHILD_PID, MONITOR_PID
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_operation import SharedApplyOperation, _validate_running_learning_checkpoint
    import pwd
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0 or ROOT != PRODUCER_ROOT:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_SCOPE")
    require_lifecycle_lock()
    _running_learning_bootstrap_no_fd4(fresh=True)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(claim) is not dict or record != claim or type(record) is not dict or
            record.get("phase") != "activating" or record.get("detail", {}).get("id") != operation or
            record.get("running_predecessor", {}).get("bootstrap", {}).get("state") != "closing"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_CLAIM_REQUIRED")
    _validate_running_learning_checkpoint(record)
    marker = record["running_predecessor"]
    boot = marker["bootstrap"]
    original = marker["producer"]["layout"]
    expected_history = marker.get("d16", {}).get("history", marker["history"])
    layout = marker.get("d16", {}).get("producer_layout", boot["producer"]["layout"])
    def owner():
        require_lifecycle_lock()
        # The bounded census and descriptor-relative eraser may use FD3/4
        # as short read-only file/directory handles. Only the external
        # boundary requires these slots vacant; neither is a P2a/Config OFD.
        if store.read() != record:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_OWNER")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        if json.loads(json.dumps(observe_running_learning_history_locked(record, None))) != expected_history:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_HISTORY")
        return True
    def observe():
        owner()
        pins = _running_learning_bootstrap_close_image(marker)
        if _d16_file_pins_digest(pins) != boot["close_sha256"]:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_PIN")
        return pins
    _running_learning_bootstrap_probe_config_released(boot["config_raw_sha256"])
    pins = observe()
    names = ("inbox.txt", "debug.log", "worker.lock")
    for name, pin in zip(names, pins):
        if _probe_attested_original_inode(ROOT / name, pin[0], pin[1],
                writer_gid=None if name == "worker.lock" else layout[1][4],
                attest_owner=owner) is not FDState.DRAINED:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_FD_BUSY")
    _running_learning_bootstrap_no_fd4(fresh=True)
    if observe() != pins:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSE_CHANGED")
    erasing = {**record, "running_predecessor": {**marker, "bootstrap": {**boot, "state": "erasing"}}}
    if store._persist_record(erasing) != erasing or store.read() != erasing:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_READBACK")
    record = erasing
    _running_learning_bootstrap_probe_config_released(boot["config_raw_sha256"])
    if observe() != pins:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_CHANGED")
    # FD9 excludes all original native queue creators. Fixed-name removals
    # under a verified directory FD; remove worker.lock LAST, after the
    # inbox and pending directory no longer qualify any queue entrypoint.
    # All fstat inspector FDs have closed before the first deletion.
    from contextlib import ExitStack
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        parent_fd = os.open(ROOT.parent, flags)
        stack.callback(os.close, parent_fd)
        root_fd = os.open(ROOT.name, flags, dir_fd=parent_fd)
        stack.callback(os.close, root_fd)
        def identity(st):
            return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid)
        def named():
            owner()
            if (list(identity(os.fstat(parent_fd))) != boot["parent"] or
                    list(identity(ROOT.parent.lstat())) != boot["parent"] or
                    identity(os.fstat(root_fd)) != tuple(layout[1][:5]) or
                    identity(os.stat(ROOT.name, dir_fd=parent_fd, follow_symlinks=False)) != tuple(layout[1][:5])):
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_DIRECTORY")
        named()
        if observe() != pins:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_CHANGED")
        for name, pin in zip(names[:2], pins[:2]):
            named()
            if _d16_file_pin(os.stat(name, dir_fd=root_fd, follow_symlinks=False)) != pin:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_INODE")
            os.unlink(name, dir_fd=root_fd)
        named()
        if _d16_directory_pin(ROOT / "pending") != tuple(layout[2]):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_PENDING")
        os.rmdir("pending", dir_fd=root_fd)  # refuses nonempty pending
        named()
        if (set(os.listdir(root_fd)) != {"worker.lock"} or
                _d16_file_pin(os.stat("worker.lock", dir_fd=root_fd, follow_symlinks=False)) != pins[2]):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_LOCK")
        os.unlink("worker.lock", dir_fd=root_fd)
        os.fsync(root_fd)
        named()
        if os.listdir(root_fd):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_RESIDUE")
        if original[0] == "absent":
            os.rmdir(ROOT.name, dir_fd=parent_fd)
        os.fsync(parent_fd)
    _running_learning_bootstrap_no_fd4(fresh=True)
    owner()
    _running_learning_bootstrap_probe_config_released(boot["config_raw_sha256"])
    def closed_image():
        parent, post = _pristine_base_pin(ROOT, uid=0, engine_gid=pwd.getpwnam(ENGINE_USER).pw_gid)
        if (list(parent) != boot["parent"] or post[0] != original[0] or
                (post[0] == "empty" and list(post[1][:6]) != original[1][:6])):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_ERASE_POSTIMAGE")
        return json.loads(json.dumps(post))
    closed = closed_image()
    result = {**record, "running_predecessor": {**marker, "bootstrap": {
        **boot, "state": "closed", "closed_layout": closed}}}
    if closed_image() != closed or store.read() != record or store._persist_record(result) != result or store.read() != result:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSED_READBACK")
    record = result
    owner()
    if closed_image() != closed:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_BOOTSTRAP_CLOSED_CHANGED")
    return result


def native_prepare_running_learning_d16_fd9(operation: str, witness: str, *,
                                            config_fd: int, queue_fd: int) -> dict:
    """One original private D16 pretraffic seed, not a launch permit.

    Use the original inherited idle producer or its exact ready bootstrap
    base under the same P2a. A durable claim precedes
    the first new inode; an uncertain reply/partial mutation is not retried.
    The old engine stays stopped, the old firewall and Config stay intact.
    """
    from auto_detect_post_drop import (_learning_release_sources, _qualified_learning_sources,
        _original_epoch_queue, _witness_line_learning, _d16_file_pins_digest, ROOT)
    from auto_detect_storage import prepare_inherited_learning_inboxes
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    from shared_apply_seal import WORK

    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    boot = marker.get("bootstrap")
    if (type(queue_fd) is not int or queue_fd != 3 or "d16" in marker or
            (marker["producer"]["layout"][0] != "idle" if boot is None else boot["state"] != "ready")):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_FRESH_IDLE_REQUIRED")
    args = dict(config_fd=config_fd, witness=witness, queue_fd=queue_fd)
    stage = "bootstrap-ready" if boot is not None else "prelaunch"
    initial = attest_running_learning_install_locked(record, stage=stage, **args)
    ready = initial[0] if boot is not None else initial
    work, candidate, sources = _learning_release_sources(WORK / operation / "release")
    if work != WORK / operation or candidate != record["detail"]["candidate"]:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_SOURCE_CHANGED")
    _, names = _qualified_learning_sources(sources, ROOT)
    if (not names or attest_running_learning_install_locked(record, stage=stage, **args) != initial or
            store.read() != record):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_PREIMAGE_CHANGED")
    claimed = {**record, "running_predecessor": {**marker, "d16": {"state": "claimed"}}}
    if store._persist_record(claimed) != claimed or store.read() != claimed:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLAIM_READBACK")
    if attest_running_learning_install_locked(claimed, stage="d16-claim", **args)[0] != ready:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLAIM_CHANGED")
    queue, _ = _original_epoch_queue()
    with queue.inherited_exclusive(queue_fd):
        prepare_inherited_learning_inboxes(queue, names)
    before = attest_running_learning_install_locked(claimed, stage="d16-pretraffic", **args)
    if before[0] != ready:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_PHYSICAL_CHANGED")
    producer = before[1].producer
    wire = _witness_line_learning(producer, sources)
    history = marker["history"]
    history = (history[0], None if history[1] is None else tuple(history[1]), *history[2:])
    queue, receipts = _original_epoch_queue(names)
    def attest():
        return attest_running_learning_install_locked(claimed, stage="d16-pretraffic", **args) == before
    with queue.inherited_exclusive(queue_fd):
        seed = receipts.seal_learning_pretraffic(queue, workspace=work, candidate_sha256=candidate,
            wire=wire, root_gid=0, engine_uid=producer.engine_uid, attest=attest,
            preserved_history=(record["previous"]["id"], history))
    after = attest_running_learning_install_locked(claimed, stage="d16-seeded", **args)
    if (after[0] != ready or after[1].producer != producer or after[1].file_pins != before[1].file_pins or
            after[1].layout != before[1].layout or after[3:] != before[3:] or
            json.loads(after[1].seed_raw) != seed or
            store.read() != claimed):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_SEED_CHANGED")
    result = {**record, "running_predecessor": {**marker, "d16": {"state": "seeded",
        "seed_sha256": hashlib.sha256(after[1].seed_raw).hexdigest(),
        "seed_identity": json.loads(json.dumps(after[1].seed_identity)),
        "producer_sha256": _d16_file_pins_digest(after[1].file_pins),
        "base_sha256": _d16_file_pins_digest(after[1].file_pins[:2]),
        "seed_layout_sha256": _d16_file_pins_digest(after[1].layout),
        "seed_history_sha256": _d16_file_pins_digest(after[1].history)}}}
    if store._persist_record(result) != result or store.read() != result or (
            attest_running_learning_install_locked(result, stage="d16-seeded", **args) != after):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_SEED_READBACK")
    return result


def _running_learning_d16_transition(store, record, next_pin, *, stage: str, expected, args: dict):
    """CAS around the same physical image. Never infer a grant from a lost reply."""
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    marker = record["running_predecessor"]
    result = {**record, "running_predecessor": {**marker, "d16": next_pin}}
    if (attest_running_learning_install_locked(record, stage=stage, **args) != expected or
            store.read() != record or store._persist_record(result) != result or
            store.read() != result or
            attest_running_learning_install_locked(result, stage=stage, **args) != expected):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_TRANSITION_CHANGED")
    return result


def native_claim_running_learning_d16_shell_locked(operation: str, witness: str, action: str, *,
                                                   config_fd: int, queue_fd: int) -> str:
    """Consume one launch or graceful Stop in the original shell before mutation."""
    from auto_detect_post_drop import _learning_release_sources, _witness_line_learning, _d16_drop_digest
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    from shared_apply_seal import WORK
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    pin = record["running_predecessor"].get("d16", {})
    launch = action == "launch"
    if (type(queue_fd) is not int or queue_fd != 3 or action not in ("launch", "stop") or
            pin.get("state") != ("seeded" if launch else "launched")):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_SHELL_SCOPE")
    args = dict(config_fd=config_fd, queue_fd=queue_fd, witness=witness)
    stage = "d16-seeded" if launch else "d16-live"
    before = attest_running_learning_install_locked(record, stage=stage, **args)
    if launch:
        work, candidate, sources = _learning_release_sources(WORK / operation / "release")
        if work != WORK / operation or candidate != record["detail"]["candidate"]:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_LAUNCH_OWNER")
        reply = candidate + ":" + _witness_line_learning(before[1].producer, sources)
        claimed = {**pin, "state": "launching", "drop_sha256": _d16_drop_digest(before[1].file_pins)}
    else:
        child = before[0][0]
        reply = str(child.pid) + ":" + " ".join(child.started.split())
        claimed = {**pin, "state": "stopping"}
    _running_learning_d16_transition(store, record, claimed, stage=stage, expected=before, args=args)
    return reply


def _run_learning_d16_shell(action, operation, witness, *, config_fd, queue_fd):
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined, SCRIPT
    command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"), "shared-apply-running-learning-d16",
               action, operation, witness, "--inherited-queue")
    return _run_bound_restore_joined(command, pass_fds=(9, config_fd, queue_fd),
                                     budget=120, capture_output=True)


def native_launch_running_learning_d16_fd9(operation: str, witness: str, *, seeded: dict,
                                           config_fd: int, queue_fd: int) -> dict:
    """One private engine-only D16. The old firewall and Config still own the cut."""
    from auto_detect_post_drop import _d16_drop_digest, _d16_file_pins_digest
    from neutral_schema3_previous_physical import attest_running_learning_install_locked, _learning_child_digest
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    pin = marker.get("d16", {})
    if (type(queue_fd) is not int or queue_fd != 3 or record != seeded or pin.get("state") != "seeded"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_LAUNCH_FRESH_SEED")
    args = dict(config_fd=config_fd, queue_fd=queue_fd, witness=witness)
    before = attest_running_learning_install_locked(record, stage="d16-seeded", **args)
    drop = _d16_drop_digest(before[1].file_pins)
    expected = {**record, "running_predecessor": {**marker, "d16": {
        **pin, "state": "launching", "drop_sha256": drop}}}
    reply = _run_learning_d16_shell("launch", operation, **args)
    if store.read() != expected:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_LAUNCH_OWNER_CHANGED")
    if reply.returncode != 0 or reply.stdout != b"running-learning-d16=launched\n":
        # Joined refusal may have stayed entirely pretraffic. Only an exact
        # unchanged seed with zero processes can be returned to abort. A
        # live child, new bytes, lost join or changed files remain fenced.
        _running_learning_d16_transition(store, expected, {**pin, "state": "drained"},
            stage="d16-seeded", expected=before, args=args)
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_LAUNCH_REFUSED")
    live = attest_running_learning_install_locked(expected, stage="d16-live", **args)
    files = live[1].file_pins
    if (live[2:] != before[2:] or _d16_drop_digest(files) != drop or
            replace(live[1], file_pins=before[1].file_pins) != before[1]):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_POSTDROP_CHANGED")
    launched = {**pin, "state": "launched", "child_sha256": _learning_child_digest(live[0]),
        "producer_sha256": _d16_file_pins_digest(files), "base_sha256": _d16_file_pins_digest(files[:2])}
    return _running_learning_d16_transition(store, expected, launched,
        stage="d16-live", expected=live, args=args)


def native_stop_running_learning_d16_fd9(operation: str, witness: str, *, config_fd: int,
                                         queue_fd: int) -> dict:
    """Warm pre-IPFW abort. Stop exactly the pinned engine before any zero-cut cleanup."""
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    pin = marker.get("d16", {})
    if type(queue_fd) is not int or queue_fd != 3 or pin.get("state") != "launched":
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_STOP_OWNER")
    args = dict(config_fd=config_fd, queue_fd=queue_fd, witness=witness)
    live = attest_running_learning_install_locked(record, stage="d16-live", **args)
    expected = {**record, "running_predecessor": {**marker, "d16": {**pin, "state": "stopping"}}}
    reply = _run_learning_d16_shell("stop", operation, **args)
    if (reply.returncode != 0 or reply.stdout != b"running-learning-d16=stopped\n" or
            store.read() != expected):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_STOP_UNCERTAIN")
    after = attest_running_learning_install_locked(expected, stage="d16-seeded", **args)
    if after[1:] != live[1:]:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_STOP_CHANGED")
    drained = {**pin, "state": "drained"}
    del drained["child_sha256"]
    return _running_learning_d16_transition(store, expected, drained,
        stage="d16-seeded", expected=after, args=args)


def native_discard_running_learning_d16_fd9(operation: str, witness: str, *,
                                            config_fd: int, queue_fd: int) -> dict:
    """Close a prelaunch or fully drained zero-traffic D16 before D15 restore.

    Do not repeat uncertain cleanup or infer closure from missing files. The
    cleaned checkpoint binds the exact changed directory metadata for D15.
    """
    from auto_detect_post_drop import native_discard_running_learning_d16_zero_cut_locked
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    marker = record["running_predecessor"]
    d16 = marker.get("d16", {})
    if type(queue_fd) is not int or queue_fd != 3 or d16.get("state") not in ("seeded", "drained"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLEANUP_FRESH_SEED_REQUIRED")
    args = dict(config_fd=config_fd, witness=witness, queue_fd=queue_fd)
    before = attest_running_learning_install_locked(record, stage="d16-seeded", **args)
    if store.read() != record:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLEANUP_OWNER_CHANGED")
    cleaning = {**record, "running_predecessor": {**marker, "d16": {**d16, "state": "cleaning"}}}
    if store._persist_record(cleaning) != cleaning or store.read() != cleaning or (
            attest_running_learning_install_locked(cleaning, stage="d16-seeded", **args) != before):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLEANUP_CLAIM_CHANGED")
    after = native_discard_running_learning_d16_zero_cut_locked(cleaning, **args)
    if after[0] != before[0] or after[3:] != before[3:] or store.read() != cleaning:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLEANUP_POSTIMAGE_CHANGED")
    result = {**record, "running_predecessor": {**marker, "d16": {**d16, "state": "cleaned",
        "producer_layout": json.loads(json.dumps(after[1].layout)),
        "history": json.loads(json.dumps(after[1].history))}}}
    stage = "d16-cleaned" if "bootstrap" in marker else "prelaunch"
    expected = after if "bootstrap" in marker else after[0]
    if store._persist_record(result) != result or store.read() != result or (
            attest_running_learning_install_locked(result, stage=stage, **args) != expected):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D16_CLEANUP_READBACK")
    return result


def native_running_learning_step_locked(step: str, operation: str, witness: str, stream, *,
                                         config_fd: int, queue_fd: int | None = None) -> str:
    """Original PHP handoff under FD4. Never save Config or report Apply success."""
    from auto_detect_owner import _observe_managed_config_image
    from shared_apply_operation import _config_observation_witness
    from shared_apply_seal import WORK

    if (type(config_fd) is not int or config_fd != 4 or
            (queue_fd is not None and (type(queue_fd) is not int or queue_fd != 3))):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_FDS")
    args = dict(config_fd=config_fd, queue_fd=queue_fd)
    if step == "prepare":
        before, raw, source, semantic, idle = _read_managed_handoff_locked(
            operation, witness, stream, running=True, cutover=True, **args)
        image = _observe_managed_config_image(before["previous"], before["previous_manifest"], config_fd)
        pins = dict(source=source, semantic=semantic, config_digest=before["detail"]["base"],
                    idle_pin=idle, **args)
        native_checkpoint_running_learning_prepared_fd9(operation, raw, **pins)
        if _observe_managed_config_image(before["previous"], before["previous_manifest"], config_fd) != image:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_CONFIG_CHANGED")
        native_install_running_learning_prelaunch_fd9(operation, witness, raw, **pins)
        if queue_fd is None:
            native_claim_running_learning_bootstrap_fd9(operation, witness, config_fd=config_fd)
            return "claimed"
        return "installed"
    if step not in ("launch", "abort") or stream is not None:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_MODE")
    _, record = _running_learning_install_record(operation, config_fd=config_fd)
    plan_sha = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    detail = record["detail"]
    if witness != _config_observation_witness(detail, plan_sha, detail["base"]):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_CONFIG_CHANGED")
    _observe_managed_config_image(record["previous"], record["previous_manifest"], config_fd)
    if step == "launch":
        if queue_fd is None:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_P2A")
        seeded = native_prepare_running_learning_d16_fd9(operation, witness, **args)
        native_launch_running_learning_d16_fd9(operation, witness, seeded=seeded, **args)
        return "launched"
    marker = record["running_predecessor"]
    state = marker.get("d16", {}).get("state")
    boot = marker.get("bootstrap", {}).get("state")
    if state == "launched":
        native_stop_running_learning_d16_fd9(operation, witness, **args)
        state = "drained"
    if state in ("seeded", "drained"):
        native_discard_running_learning_d16_fd9(operation, witness, **args)
    if boot == "ready":
        native_claim_running_learning_bootstrap_close_fd9(operation, witness, **args)
        return "closing"
    if boot in ("claimed", "provisioning") and queue_fd is None:
        native_cancel_running_learning_bootstrap_fd9(operation, witness, config_fd=config_fd)
    native_restore_running_learning_install_fd9(operation, witness, **args)
    return "restored"


def _fsync_running_learning_config(config_fd: int) -> None:
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    os.fsync(config_fd)
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)


def native_restore_running_learning_install_fd9(operation: str, witness: str, *,
                                                config_fd: int, queue_fd: int | None = None) -> dict:
    """Warm D15 abort after verified absence or closure of the candidate and seed.

    Reuse the original exact quiescent restore and WAL writer. An old image
    already restored after a lost reply needs readback only, not a second
    restore or a second Start. Partial/foreign states stay ACTIVATING.
    """
    from neutral_schema3_previous_physical import attest_running_learning_install_locked
    store, record = _running_learning_install_record(operation, config_fd=config_fd)
    args = dict(config_fd=config_fd, witness=witness, queue_fd=queue_fd)
    try:
        first = attest_running_learning_install_locked(record, stage="restored", **args)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        attest_running_learning_install_locked(record, stage="prelaunch", **args)
        _run_running_learning_d15_shell("restore", operation, witness, config_fd=config_fd, queue_fd=queue_fd)
        first = attest_running_learning_install_locked(record, stage="restored", **args)
    _fsync_running_learning_config(config_fd)
    if attest_running_learning_install_locked(record, stage="restored", **args) != first or store.read() != record:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_RESTORE_CHANGED")
    result = {key: value for key, value in record.items() if key != "running_predecessor"}
    result["phase"] = "restored"
    if store._persist_record(result) != result or store.read() != result:
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_D15_RESTORE_READBACK")
    return result


def native_begin_running_bound_promotion_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None = None, idle_pin: str | None = None) -> tuple:
    """Original locked RUNNING checkpoint before a structural RESTART/STOP.

    This is a private transaction prerequisite, not a physical executor.
    Until its matching rollback and commit are implemented, no public caller
    may select it. The durable marker fences every older cold restore route.
    """
    from shared_apply_operation import SharedApplyOperation, _running_predecessor_pin, _running_bound_page_scope
    from neutral_schema3_previous_physical import (LockedRunningPredecessor, CompletePriorPreimage,
        _attest_running_cutover_producer_locked)
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
            type(source) is not SourceGateReceipt or source.generation != operation or
            source.mode not in ("all", "list") or type(source.requested_enabled) is not bool or
            type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
            type(semantic) is not OriginalSemanticReceipt or semantic.generation != operation or
            type(semantic.previous_physical) is not CompletePriorPreimage or
            semantic.lifecycle_proposal not in ("RESTART", "STOP") or
            decode_pipe(raw_pipe)["mode"] != source.mode.encode("ascii")):
        raise OriginalSourceGateRefused("S13_RUNNING_PROMOTION_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            "found" in before or "running_predecessor" in before or
            before.get("manifest", {}).get("schema") != 1 or
            before.get("previous_manifest", {}).get("schema") != 1 or
            before["detail"]["id"] != operation or before["detail"]["base"] != config_digest or
            not _running_bound_page_scope(before) or
            (before["detail"]["page"] == "voice" and (source.requested_enabled is not True or
                semantic.lifecycle_proposal != "RESTART")) or
            ((before["detail"]["base"] == before["detail"]["candidate"]) !=
             (before["detail"]["changed_fields"] == [])) or
            _running_transaction_proposal(before["detail"], source.requested_enabled,
                semantic.decision) != semantic.lifecycle_proposal):
        raise OriginalSourceGateRefused("S13_RUNNING_PROMOTION_OWNER_REQUIRED")
    _attest_unchanged_restart_releases(before)
    # This projection is read-only. Only the original WAL writer below
    # can persist the marker after the independent locked observations.
    marker = {} if idle_pin is None else {"idle_producer_sha256": idle_pin}
    scope = {**before, "running_predecessor": marker}

    def observe_idle():
        return _attest_running_cutover_producer_locked(scope, config_fd=config_fd,
                                                       queue_fd=queue_fd)

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != before:
            raise OriginalSourceGateRefused("S13_RUNNING_PROMOTION_OWNER_CHANGED")
        idle = observe_idle()
        proof = native_recheck_running_prepared_fd9(
            operation, raw_pipe, source=source, semantic=semantic,
            config_fd=config_fd, config_digest=config_digest)
        if (type(proof) is not LockedRunningPredecessor or proof.epoch_sha256 is not None or
                proof.managed_preimages is not None or proof.executable_identity is None or
                store.read() != before or observe_idle() != idle):
            raise OriginalSourceGateRefused("S13_RUNNING_PROMOTION_PREIMAGE_REQUIRED")
        return proof, idle

    first, idle = observe()
    record = store._advance_bound_ordinary("activating", before,
        lambda: observe() == (first, idle), running_predecessor=first,
        **({} if idle is None else {"running_idle_producer": idle}))
    if (store.read() != record or record["phase"] != "activating" or
            record.get("running_predecessor") != _running_predecessor_pin(before, first, idle_producer=idle) or
            {k: v for k, v in record.items() if k != "running_predecessor"} !=
                {**before, "phase": "activating"}):
        raise OriginalSourceGateRefused("S13_RUNNING_PROMOTION_READBACK_REQUIRED")
    return record, first


_RUNNING_TRACE = re.compile(rb"S13_RUNNING_TRACE=(?:PH0[1-3]|PY0[1-6]|SH(?:0[1-3]|1[4-9]|20)|(?:PL|GL|WL|NL|RL|FL|EL|BL)L[1-9][0-9]{0,4})")


def _running_trace_codes(raw: bytes) -> list[str]:
    """Only finite checkpoint/source locations, no arbitrary child data."""
    if type(raw) is not bytes or len(raw) > 8192:
        return []
    return [line.split(b"=", 1)[1].decode("ascii")
            for line in raw.split(b"\n")[:-1][:64]
            if _RUNNING_TRACE.fullmatch(line)]


def native_install_running_bound_locked(record: dict, *, preimage, config_fd: int,
                                        config_digest: str, queue_fd: int | None = None) -> tuple:
    """Private joined original actuator; no public Config/commit route yet."""
    from neutral_schema3_previous_physical import (
        LockedRunningPredecessor, attest_running_bound_cutover_locked,
        RunningBoundCutoverReceipt)
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined, SCRIPT
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_seal import WORK
    from neutral_root_stage import _verify_original_pinned_root
    from voice_ipfw_adapter import require_lifecycle_lock
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    queue_args = {} if queue_fd is None else {"queue_fd": queue_fd}
    print("S13_RUNNING_TRACE=PY01", file=sys.stderr)
    if (type(record) is not dict or record.get("phase") != "activating" or
            "running_predecessor" not in record or store.read() != record or
            type(preimage) is not LockedRunningPredecessor or
            attest_running_bound_cutover_locked(record, config_fd=config_fd,
                config_digest=config_digest, stage="before", **queue_args) != preimage):
        raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_PREIMAGE_REQUIRED")
    detail = record["detail"]
    root = json.loads(_verify_original_pinned_root(detail=detail,
        binding=record["manifest"], parent=WORK, owner_uid=0))
    enabled = root["service"]["enabled"]
    if type(enabled) is not bool or store.read() != record:
        raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_MODE_REQUIRED")
    command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
               "shared-apply-running-bound-physical", detail["id"],
               detail["candidate"], "1" if enabled else "0")
    if queue_fd is not None:
        command += ("--inherited-queue",)
    inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
    reply = _run_bound_restore_joined(command, pass_fds=inherited,
                                      budget=120, capture_output=True)
    if reply.returncode != 0 or reply.stdout != b"running-bound-physical=activated\n":
        for code in _running_trace_codes(reply.stderr):
            print("S13_RUNNING_TRACE=" + code, file=sys.stderr)
        try:
            restored = attest_running_bound_cutover_locked(record, config_fd=config_fd,
                config_digest=config_digest, stage="restored", **queue_args)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError):
            raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_OUTCOME_UNCERTAIN") from None
        if type(restored) is not LockedRunningPredecessor or store.read() != record:
            raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_OUTCOME_UNCERTAIN")
        # Verified old runtime, NOT a terminal restored-owner WAL receipt.
        raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_OLD_RUNTIME_ATTESTED")
    print("S13_RUNNING_TRACE=PY02", file=sys.stderr)
    receipt = attest_running_bound_cutover_locked(record, config_fd=config_fd,
        config_digest=config_digest, stage="staged", **queue_args)
    if (type(receipt) is not RunningBoundCutoverReceipt or receipt.enabled is not enabled or
            (enabled and (receipt.running is None or
                          receipt.running.pid == preimage.running.pid or
                          receipt.running.monitor_pid == preimage.running.monitor_pid)) or
            store.read() != record):
        raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_OUTCOME_UNCERTAIN")
    print("S13_RUNNING_TRACE=PY03", file=sys.stderr)
    result = store._record_running_bound_activated(record, config_fd=config_fd,
        config_digest=config_digest, receipt=receipt, **queue_args)
    expected = {**record, "phase": "activated", "running_predecessor": {
        **record["running_predecessor"], "activated_sha256": _managed_handoff_digest(receipt)}}
    if store.read() != result or result != expected:
        raise OriginalSourceGateRefused("S13_RUNNING_INSTALL_READBACK_REQUIRED")
    return result, receipt


def _managed_running_digest(running, executable: tuple) -> str:
    from dataclasses import astuple

    return hashlib.sha256(json.dumps((astuple(running), executable),
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def _native_managed_running_digest(prior_release: Path, config_fd: int) -> str:
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_previous_physical import (
        _running_native, _running_executable_identity, CHILD_EXEC, CHILD_PID, MONITOR_PID,
    )
    from voice_firewall_transaction import verify_prior_state
    from voice_ipfw_adapter import (
        require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest,
    )

    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    observed = _running_native(prior_release, owner_uid=0,
                               child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
    engine = _s10_native_bound_engine_readback()
    executable = _running_executable_identity(observed.pid, engine["engine_sha256"],
                                               executable=Path(CHILD_EXEC), runner=subprocess.run)
    capture = shared_release_manifest(prior_release)
    if capture["rule_base"] != 19000 or capture["rule_max"] not in (19010, 19099):
        raise OriginalSourceGateRefused("S10_MANAGED_KERNEL_SCOPE_INVALID")
    verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), capture, capture)
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    return _managed_running_digest(observed, executable)


def _single_managed_name(decision: EffectiveDecision, proposal: str) -> str | None:
    """One exact managed delta, either active RELOAD or inactive SAVE_ONLY."""
    if (proposal == "RELOAD" and decision.kind == "RELOAD_SAFE_CANDIDATE" and
            len(decision.changed_active) == 1 and not decision.changed_inactive):
        return decision.changed_active[0]
    if (proposal == "SAVE_ONLY" and decision.kind == "SAVE_ONLY" and
            not decision.changed_active and len(decision.changed_inactive) == 1):
        return decision.changed_inactive[0]
    return None


def _managed_names(decision: EffectiveDecision, proposal: str) -> tuple[str, ...]:
    single = _single_managed_name(decision, proposal)
    if single is not None:
        return (single,)
    if (proposal == "SAVE_ONLY" and decision.kind == "SAVE_ONLY" and not decision.changed_active and
            2 <= len(decision.changed_inactive) <= 5 and
            decision.changed_inactive == tuple(sorted(set(decision.changed_inactive)))):
        return decision.changed_inactive
    return ()


def _managed_learning_ack_anchor_locked(queue, receipts, proof, workspace: Path, *,
                                        queue_fd: int, epoch: str,
                                        expected_tree: str | None = None,
                                        installed_edit=None, installed_anchor=None) -> tuple:
    """Bind the original complete ACK prefix to the same-epoch CAS boundary.

    Caller holds original FD9/P2a/FD4/target locks and independently attests
    the owner and P1. Before mutation also prove the full live ACK tree;
    afterwards the installed-image attester checks the new tree instead.
    No ACK, rollover, recovery or mutable history operation is allowed.
    """
    from auto_detect_cursor_chain import CursorChain, MAX_STEPS
    from auto_detect_owner import LearningGenerationProof
    from auto_detect_gui_hostlist import AUTO_HOSTLIST
    from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS
    from neutral_schema3_previous_physical import COMMON_ACTIVE
    from shared_apply_seal import _project_acked_learning_tree, _project_managed_learning_tree
    from voice_ipfw_adapter import require_lifecycle_lock

    if (type(proof) is not LearningGenerationProof or
            proof.operation_id != proof.generation or workspace.name != proof.generation or
            type(queue_fd) is not int or queue_fd < 3 or queue_fd == 9 or
            queue.uid != 0 or receipts.uid != 0 or
            type(epoch) is not str or re.fullmatch(r"[a-f0-9]{64}", epoch) is None):
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_SCOPE_REQUIRED")
    targets = {"auto": AUTO_HOSTLIST, **{name: OWNED_ROOT / (name + ".txt")
                                       for name in KNOWN_HOSTLISTS}}
    chain = CursorChain(receipts, queue)

    def snapshot():
        require_lifecycle_lock()
        queue._verify()
        if queue.locked_fd != queue_fd or queue.segments():
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_QUEUE_CHANGED")
        tip = chain.learning_tip(proof, workspace, reclaim_unsealed=False,
                                 _projection_targets=targets)
        seq, ack = tip["sequence"], tip["previous_ack_sha256"]
        if (tip["root"].parent.name != proof.generation or tip["cycle"] != 0 or
                tip["slot"] is not None or tip["intent"] is not None or
                tip.get("debug_cut_pending") is not None or tip["epoch_sha256"] != epoch or
                type(seq) is not int or not 0 <= seq <= MAX_STEPS or
                type(tip["acked_plans"]) is not tuple or len(tip["acked_plans"]) != seq or
                type(ack) is not str or re.fullmatch(r"[a-f0-9]{64}", ack) is None or
                (seq == 0) != (ack == epoch) or queue.segments() or queue.locked_fd != queue_fd):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_HISTORY_REQUIRED")
        return tip

    first = snapshot()
    if expected_tree is not None and _project_acked_learning_tree(
            workspace, COMMON_ACTIVE, first["acked_plans"], owner=0) != expected_tree:
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_TREE_CHANGED")
    if installed_edit is not None:
        if (expected_tree is not None or installed_anchor !=
                (first["sequence"], first["previous_ack_sha256"]) or
                _project_managed_learning_tree(workspace, COMMON_ACTIVE, first, owner=0,
                    edit=installed_edit, epoch=epoch, anchor=installed_anchor) != installed_edit.after_tree_sha256):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_INSTALLED_TREE_CHANGED")
    elif installed_anchor is not None:
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_INSTALLED_SCOPE_REQUIRED")
    if snapshot() != first:
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_ACK_HISTORY_CHANGED")
    return first["sequence"], first["previous_ack_sha256"]


def native_write_running_managed_file_fd9(
        operation: str, raw_pipe: bytes, *, source: SourceGateReceipt,
        semantic: OriginalSemanticReceipt, config_fd: int, config_digest: str,
        queue_fd: int | None = None) -> dict:
    """Stage one RELOAD list or an inactive-only batch under the original locks."""
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _write_bound_managed_file_locked,
        _write_bound_managed_batch_locked, _restore_bound_managed_file_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK
    from neutral_schema3_previous_physical import COMMON_ACTIVE
    from shared_apply_operation import SharedApplyOperation, MANAGED_WRITING
    from shared_apply_seal import WORK

    physical = native_recheck_running_prepared_fd9(
        operation, raw_pipe, source=source, semantic=semantic,
        config_fd=config_fd, config_digest=config_digest,
        **({} if queue_fd is None else {"queue_fd": queue_fd}))
    store = SharedApplyOperation(owner=0)
    record = store.read()
    names = _managed_names(semantic.decision, semantic.lifecycle_proposal)
    if queue_fd is not None:
        # Private, original FD9/P2a/FD4 handoff only. The existing managed
        # WAL Config gate remains closed for learning records.
        from auto_detect_original_lock_handoff import (
            CONFIG_PATH, _prepared_preview_scope, inherited_original_locks,
            assert_inherited_config_fd)
        from auto_detect_owner import (attest_prepared_ordinary_learning_predecessor,
                                      attest_managed_learning_predecessor)
        from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS, read_owned
        from auto_detect_post_drop import _original_epoch_queue
        from shared_apply_operation import _managed_learning_intent
        from voice_ipfw_adapter import require_lifecycle_lock

        edit = physical.learning_single_edit
        if (type(queue_fd) is not int or queue_fd < 3 or queue_fd in (9, config_fd) or
                not _prepared_preview_scope(record) or type(edit) is not LearningSingleEditPreimage or
                operation != record["detail"]["id"] or physical.generation != operation or
                physical.previous_generation != record["previous"]["id"] or
                physical.previous_root_sha256 != record["previous_manifest"]["root_sha256"] or
                semantic.candidate_root_sha256 != record["manifest"]["root_sha256"] or
                semantic.lifecycle_proposal != "RELOAD" or names != (edit.name,) or
                source.mode != "auto" or source.requested_enabled is not True or
                type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
                physical.config_base_sha256 != config_digest or config_digest != record["detail"]["base"] or
                physical.release_sha256 != edit.before_tree_sha256 or physical.epoch_sha256 is None or
                physical.executable_identity is None or physical.managed_preimages is not None or
                physical.authorization != "NONE" or physical.physical_transition_allowed):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_SCOPE_REQUIRED")
        prior_release = WORK / physical.previous_generation / "release"
        running_sha256 = _managed_running_digest(physical.running, physical.executable_identity)
        proof, epoch = attest_prepared_ordinary_learning_predecessor(record, config_fd)
        if (epoch != physical.epoch_sha256 or
                (proof.operation_id, proof.generation, proof.owner_candidate_sha256) !=
                (physical.previous_generation, physical.previous_generation, config_digest) or
                (proof.owner.pid, proof.owner.started) != (physical.running.pid, physical.running.started)):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_EPOCH_CHANGED")
        queue, receipts = _original_epoch_queue(tuple(Path(path).name for _, _, path in proof.learning))
        workspace = WORK / proof.operation_id

        def matches_pending(current):
            return (type(current) is dict and current.get("phase") == MANAGED_WRITING and
                    {k:v for k,v in current.items() if k not in ("phase", "managed")} ==
                    {k:v for k,v in record.items() if k != "phase"} and
                    type(current.get("managed")) is dict and
                    all(current["managed"].get(k) == v for k,v in intent.items()))

        def attest():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            current = store.read()
            if current == record:
                observed = attest_prepared_ordinary_learning_predecessor(current, config_fd)
            elif matches_pending(current):
                observed = attest_managed_learning_predecessor(current, config_fd)
            else:
                return False
            return (observed == (proof, epoch) and
                    _managed_learning_ack_anchor_locked(queue, receipts, proof, workspace,
                        queue_fd=queue_fd, epoch=epoch) == anchor and
                    _native_managed_running_digest(prior_release, config_fd) == running_sha256 and
                    store.read() == current)

        def owned():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            data = read_owned(OWNED_ROOT, owner_uid=0)
            if (type(data) is not dict or set(data) != set(KNOWN_HOSTLISTS) or
                    any(type(value) is not str for value in data.values())):
                raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_P1_REQUIRED")
            return {name:data[name].encode("utf-8") for name in KNOWN_HOSTLISTS}

        with inherited_original_locks(queue, queue_fd, config_fd, CONFIG_PATH, owner_uid=0):
            with exclusive_destination_lock(AUTO_LOCK, 0, existing_only=True):
                anchor = _managed_learning_ack_anchor_locked(queue, receipts, proof, workspace,
                    queue_fd=queue_fd, epoch=epoch, expected_tree=edit.before_tree_sha256)
                intent = _managed_learning_intent(record, edit, running_sha256=running_sha256,
                    epoch_sha256=epoch, ack_anchor=anchor)
                if store.read() != record or not attest():
                    raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_OWNER_CHANGED")
                try:
                    return _write_bound_managed_file_locked(store, record, edit, parent=WORK,
                        active=COMMON_ACTIVE, attest=attest, running_sha256=running_sha256,
                        learning_owned=owned, learning_epoch_sha256=epoch, learning_ack_anchor=anchor)
                except (OSError, ValueError, RuntimeError):
                    pending = store.read()
                    if matches_pending(pending):
                        try:
                            _restore_bound_managed_file_locked(store, pending, parent=WORK,
                                active=COMMON_ACTIVE, attest=attest, learning_owned=owned)
                        except (OSError, ValueError, RuntimeError):
                            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_RESTORE_UNCERTAIN") from None
                    raise
    if (type(record) is not dict or record.get("phase") != "prepared" or "found" in record or
            record["detail"]["id"] != physical.generation or
            record["detail"]["base"] != physical.config_base_sha256 or
            physical.config_base_sha256 != config_digest or
            record["manifest"]["root_sha256"] != semantic.candidate_root_sha256 or
            record["previous"]["id"] != physical.previous_generation or
            record["previous_manifest"]["root_sha256"] != physical.previous_root_sha256 or
            record["manifest"]["schema"] != 1 or record["previous_manifest"]["schema"] != 1 or
            physical.epoch_sha256 is not None or physical.executable_identity is None or
            not names or source.requested_enabled is not True or
            type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
            not physical.managed_preimages or tuple(row[0] for row in physical.managed_preimages) != names):
        raise OriginalSourceGateRefused("S10_MANAGED_SINGLE_ACTIVE_SCOPE_REQUIRED")
    prior_release = WORK / physical.previous_generation / "release"
    running_sha256 = _managed_running_digest(physical.running, physical.executable_identity)

    def attest():
        return _native_managed_running_digest(prior_release, config_fd) == running_sha256

    with exclusive_destination_lock(AUTO_LOCK, 0):
        try:
            if len(names) > 1:
                return _write_bound_managed_batch_locked(store, record, physical.managed_preimages,
                    parent=WORK, active=COMMON_ACTIVE, attest=attest, running_sha256=running_sha256)
            return _write_bound_managed_file_locked(
                store, record, physical.managed_preimages[0], parent=WORK,
                active=COMMON_ACTIVE, attest=attest, running_sha256=running_sha256)
        except (OSError, ValueError, RuntimeError):
            pending = store.read()
            if (pending is not None and pending["phase"] == MANAGED_WRITING and
                    all(pending.get(key) == value for key, value in record.items()
                        if key != "phase")):
                try:
                    _restore_bound_managed_file_locked(store, pending, parent=WORK,
                                                       active=COMMON_ACTIVE, attest=attest)
                except (OSError, ValueError, RuntimeError):
                    raise OriginalSourceGateRefused("S10_MANAGED_RESTORE_UNCERTAIN") from None
            raise


def _managed_handoff_json(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _managed_handoff_digest(value) -> str:
    from dataclasses import asdict
    return hashlib.sha256(_managed_handoff_json(asdict(value))).hexdigest()


def _managed_handoff_scope(record, operation: str, *, running: bool = False,
                           learning: bool = False) -> dict:
    from shared_apply_operation import _running_bound_page_scope
    from auto_detect_original_lock_handoff import _prepared_preview_scope

    if learning:
        if running or not _prepared_preview_scope(record) or record["detail"]["id"] != operation:
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_HANDOFF_SCOPE_REQUIRED")
        return record["detail"]
    if (type(record) is not dict or record.get("phase") != "prepared" or
            "found" in record or record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1 or
            record["detail"]["id"] != operation or
            (not _running_bound_page_scope(record) if running else
                record["detail"]["page"] != "strategies") or
            ((record["detail"]["base"] == record["detail"]["candidate"]) !=
             (record["detail"]["changed_fields"] == [])) or
            (not running and not record["detail"]["changed_fields"]) or
            record["previous"]["candidate"] != record["detail"]["base"]):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_SCOPE_REQUIRED")
    return record["detail"]


def _managed_handoff_wire(source: SourceGateReceipt, semantic: OriginalSemanticReceipt,
                          raw_pipe: bytes, *, running: bool = False,
                          unchanged_restart: bool = False, idle_pin: str | None = None,
                          learning: bool = False) -> bytes:
    from dataclasses import asdict
    from neutral_schema3_previous_physical import CompletePriorPreimage

    if (type(source) is not SourceGateReceipt or type(semantic) is not OriginalSemanticReceipt or
            type(semantic.previous_physical) is not CompletePriorPreimage or
            type(running) is not bool or type(learning) is not bool or
            (learning and (running or source.mode != "auto" or
                semantic.lifecycle_proposal != "RELOAD" or
                _managed_names(semantic.decision, semantic.lifecycle_proposal) not in
                (("hostlist-youtube.txt",), ("hostlist-user.txt",)))) or
            (idle_pin is not None and (not running or type(idle_pin) is not str or
                re.fullmatch(r"[a-f0-9]{64}", idle_pin) is None)) or
            type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
            type(source.requested_enabled) is not bool or source.generation != semantic.generation or
            (unchanged_restart and (not running or source.requested_enabled is not True or
                semantic.decision.kind != "NO_CHANGE" or semantic.lifecycle_proposal != "RESTART")) or
            (running and not unchanged_restart and (semantic.lifecycle_proposal not in ("RESTART", "STOP") or
                _running_lifecycle_proposal(source.requested_enabled, semantic.decision) != semantic.lifecycle_proposal)) or
            (not running and (source.requested_enabled is not True or
                not _managed_names(semantic.decision, semantic.lifecycle_proposal))) or
            type(raw_pipe) is not bytes or len(raw_pipe) > MAX_PIPE):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_PROPOSAL_REQUIRED")
    fields = {"source": _managed_handoff_digest(source),
        "semantic": _managed_handoff_digest(semantic),
        "physical": asdict(semantic.previous_physical)}
    if idle_pin is not None:
        fields["idle_producer_sha256"] = idle_pin
    if learning:
        fields["learning"] = True
    header = _managed_handoff_json(fields)
    if len(header) > 8192:
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_HEADER_TOO_LARGE")
    return header + b"\n" + raw_pipe


def _running_learning_scope(record, operation: str) -> dict:
    if (type(record) is not dict or set(record) != {"schema", "phase", "detail", "previous",
            "manifest", "previous_manifest"} or record["phase"] != "prepared" or
            record["manifest"].get("schema") != 2 or record["previous_manifest"].get("schema") != 1 or
            record["detail"]["id"] != operation or record["detail"]["page"] != "strategies" or
            record["previous"]["page"] != "strategies" or
            record["previous"]["candidate"] != record["detail"]["base"] or
            record["detail"]["base"] == record["detail"]["candidate"] or
            record["detail"]["changed_fields"] != ["hostlist.mode"]):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_SCOPE")
    return record["detail"]


def _read_managed_handoff_locked(operation: str, witness: str, stream, *, config_fd: int,
                                  running: bool, queue_fd: int | None, cutover: bool = False):
    """Rebuild the observation from the sealed source, never trust a wire decision."""
    from dataclasses import asdict
    from neutral_schema3_previous_physical import CompletePriorPreimage, COMMON_ACTIVE
    from auto_detect_original_lock_handoff import (CONFIG_PATH, assert_inherited_config_fd,
        prepared_learning_observation_locked)
    from shared_apply_operation import SharedApplyOperation, _config_save_witness, _config_observation_witness
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_NATIVE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    learning = queue_fd is not None and not running
    if learning and (type(queue_fd) is not int or queue_fd < 3 or queue_fd in (9, config_fd)):
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_HANDOFF_LOCK_REQUIRED")
    if cutover and (not running or config_fd != 4 or queue_fd not in (None, 3)):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_LOCK")
    detail = (_running_learning_scope(before, operation) if cutover else
              _managed_handoff_scope(before, operation, running=running, learning=learning))
    plan_sha = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    expected = (_config_observation_witness(detail, plan_sha, detail["base"]) if cutover else
                _config_save_witness(detail, plan_sha))
    if witness != expected:
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_CONFIG_CHANGED")
    line = stream.readline(8194)
    if not line.endswith(b"\n") or len(line) > 8193:
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_HEADER_INVALID")
    header = json.loads(line)
    keys = {"source", "semantic", "physical"}
    if running and queue_fd is not None:
        keys.add("idle_producer_sha256")
    if learning:
        keys.add("learning")
    if (type(header) is not dict or set(header) != keys or
            (learning and header["learning"] is not True) or
            ("idle_producer_sha256" in header and (
                type(header["idle_producer_sha256"]) is not str or
                re.fullmatch(r"[a-f0-9]{64}", header["idle_producer_sha256"]) is None)) or
            _managed_handoff_json(header) + b"\n" != line or
            any(type(header[k]) is not str or not re.fullmatch(r"[a-f0-9]{64}", header[k])
                for k in ("source", "semantic")) or type(header["physical"]) is not dict):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_HEADER_INVALID")
    data = header["physical"]
    fields = ("generation", "root_sha256", "previous_generation", "old_release_sha256",
              "active_release_sha256", "saved_config_base_sha256", "resolved_wan_device",
              "prior_pid", "prior_birth", "supervisor_pid", "supervisor_birth",
              "original_kernel_argv_sha256")
    physical = CompletePriorPreimage(**{key: data[key] for key in fields})
    if (_managed_handoff_json(asdict(physical)) != _managed_handoff_json(data) or
            any(type(data[k]) is not int or data[k] <= 0 for k in ("prior_pid", "supervisor_pid")) or
            any(type(data[k]) is not str or not 0 < len(data[k]) <= 256 for k in fields
                if k not in ("prior_pid", "supervisor_pid") and
                not (running and k == "resolved_wan_device" and data[k] is None))):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_PHYSICAL_INVALID")
    auto = learning or cutover
    raw = stream.read(MAX_PIPE + 1)
    if len(raw) > MAX_PIPE or decode_pipe(raw)["mode"] not in (
            (b"auto",) if auto else (b"all", b"list")):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_SOURCE_INVALID")
    source = native_original_bound_effective_fd9(operation, raw,
        **({"candidate_sha256": detail["candidate"]} if auto else {}), bound_record=before)
    if _managed_handoff_digest(source) != header["source"]:
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_SOURCE_CHANGED")
    pin, old_pin = before["manifest"], before["previous_manifest"]
    engine = _s10_native_bound_engine_readback()
    read = dict(parent=WORK, sources=Path(__file__).parent, owner_uid=0,
                engine_version=engine["engine_version"])
    old = _read_pinned_effective(detail=before["previous"], binding=old_pin, **read)
    candidate = _read_pinned_effective(detail=detail, binding=pin, **read)
    if learning:
        if (source.mode != "auto" or source.requested_enabled is not True or
                candidate != (source.effective, True) or old[1] is not True):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_HANDOFF_SOURCE_CHANGED")
        # Reconstruct the proposal from current ACK-qualified P1/CAS bytes,
        # not from a decision or write permit supplied in the wire. The
        # existing writer independently reattests this again before mutation.
        with prepared_learning_observation_locked(before, queue_fd=queue_fd,
                                                  config_fd=config_fd) as (tree, owned):
            if tree != physical.active_release_sha256:
                raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_HANDOFF_ACK_CHANGED")
            edit = _observe_learning_single_edit(previous=WORK / before["previous"]["id"],
                successor=WORK / operation, active=COMMON_ACTIVE,
                previous_digest=detail["base"], candidate_digest=detail["candidate"],
                ack_tree_sha256=tree, owned_known=owned, old=old[0], candidate=candidate[0],
                owner_uid=0)
            if (edit.physical_seal_sha256 != old_pin["seal_sha256"] or
                    edit.logical_seal_sha256 != pin["seal_sha256"]):
                raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_HANDOFF_SEAL_CHANGED")
            decision = EffectiveDecision("RELOAD_SAFE_CANDIDATE", (edit.name,), ())
    else:
        decision = _ordinary_effective_decision(old, candidate)
    semantic = OriginalSemanticReceipt(operation, before["previous"]["id"],
        pin["root_sha256"], old_pin["root_sha256"], decision, physical,
        lifecycle_proposal=(_running_transaction_proposal(detail, source.requested_enabled, decision)
                            if running else _running_lifecycle_proposal(source.requested_enabled, decision)))
    if running and not cutover:
        _attest_unchanged_restart_releases(before)
    idle_pin = header.get("idle_producer_sha256")
    wire = (_managed_handoff_wire(source, semantic, raw, running=True,
                unchanged_restart=_unchanged_running_restart(detail),
                **({} if idle_pin is None else {"idle_pin": idle_pin})) if running else
            _managed_handoff_wire(source, semantic, raw, learning=learning))
    if (_managed_handoff_digest(semantic) != header["semantic"] or
            wire != line + raw or store.read() != before):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_SEMANTIC_CHANGED")
    if cutover and (source.mode != "auto" or source.requested_enabled is not True or
            source.native_candidate_sha256 != detail["candidate"] or candidate != (source.effective, True) or
            old[1] is not True or semantic.lifecycle_proposal != "RESTART" or
            decision.kind != "RESTART_REQUIRED"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_HANDOFF_DECISION")
    return before, raw, source, semantic, idle_pin


def native_write_managed_handoff_locked(operation: str, witness: str, stream, *, config_fd: int,
                                        running: bool = False, queue_fd: int | None = None) -> dict:
    """Private stdin from original FD9 parent, re-attested under native FD4.

    The transport carries observations only, never a phase grant. Rebuild
    the typed source and decision from the original pinned seal, and reuse
    the complete existing locked physical/CAS writer. No nested PHP call.
    """
    before, raw, source, semantic, idle_pin = _read_managed_handoff_locked(
        operation, witness, stream, config_fd=config_fd, running=running, queue_fd=queue_fd)
    detail = before["detail"]
    queue_args = {} if queue_fd is None else {"queue_fd": queue_fd}
    if running:
        activated, physical = native_begin_running_bound_promotion_fd9(operation, raw,
            source=source, semantic=semantic, config_fd=config_fd, config_digest=detail["base"],
            **({} if idle_pin is None else {"idle_pin": idle_pin, "queue_fd": queue_fd}))
        installed, _ = native_install_running_bound_locked(activated, preimage=physical,
            config_fd=config_fd, config_digest=detail["base"], **queue_args)
        verified = native_checkpoint_running_bound_config_fd9(operation, witness,
            config_fd=config_fd, saved=False, **queue_args)
        if verified != installed:
            raise OriginalSourceGateRefused("S13_RUNNING_PRE_SAVE_READBACK_REQUIRED")
        return verified
    return native_write_running_managed_file_fd9(operation, raw, source=source,
        semantic=semantic, config_fd=config_fd, config_digest=detail["base"], **queue_args)


def native_run_managed_apply_fd9(operation: str, raw_pipe: bytes, *,
                                 source: SourceGateReceipt, semantic: OriginalSemanticReceipt) -> dict:
    """Original prepared owner -> existing PHP writer -> exact terminal WAL.

    Private coordinator only; the public Apply switch is still gated on
    integrated first-bound promotion/recovery. Never retry an uncertain save.
    """
    from neutral_schema3_quiescent_preimage import _run_bound_restore_joined
    from shared_apply_operation import SharedApplyOperation
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    detail = _managed_handoff_scope(before, operation)
    wire = _managed_handoff_wire(source, semantic, raw_pipe)
    if (source.generation != operation or semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
            semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
            store.read() != before):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_OWNER_CHANGED")
    command = ["/usr/local/bin/php", str(Path(__file__).parent.parent / "shared_apply_config.php"),
               "managed-apply", operation, "strategies"]
    reply = _run_bound_restore_joined(command, budget=90, capture_output=True,
                                      pass_fds=(9,), input_data=wire)
    expected = {**before, "phase": "committed"}
    receipt = {"result": "saved", "saved": True, "applied": False,
               "snapshot": detail["candidate"], "change_count": len(detail["changed_fields"])}
    require_lifecycle_lock()
    if (reply.returncode != 0 or not 0 < len(reply.stdout) <= 16384 or
            _managed_handoff_json(json.loads(reply.stdout)) != _managed_handoff_json(receipt) or
            store.read() != expected):
        raise OriginalSourceGateRefused("S10_MANAGED_HANDOFF_OUTCOME_UNCERTAIN")
    return expected


def native_checkpoint_running_bound_config_fd9(operation: str, witness_sha256: str, *,
                                                 config_fd: int, saved: bool, queue_fd: int | None = None) -> dict:
    """Original PHP Config owner before save and after exact candidate relock.

    CONFIG-SAVED is durable before IPFW cleanup. No engine action or second
    Config writer. A failed cleanup retains the original WAL for reconciliation.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_previous_physical import (
        RunningBoundCutoverReceipt, attest_running_bound_cutover_locked)
    from neutral_root_stage import _verify_original_pinned_root
    from shared_apply_operation import (
        SharedApplyOperation, DIGEST, _config_save_witness, _config_observation_witness)
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import cleanup_committed

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(witness_sha256) is not str or not DIGEST.fullmatch(witness_sha256) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or type(saved) is not bool):
        raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_NATIVE_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") not in (
            ("activated", "config-saved") if saved else ("activated",)) or
            "running_predecessor" not in record or "found" in record or
            record["detail"]["id"] != operation):
        raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_OWNER_REQUIRED")
    detail = record["detail"]
    base, candidate = detail["base"], detail["candidate"]
    if base == candidate:
        if not _unchanged_running_restart(detail):
            raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_IMAGE_AMBIGUOUS")
        _attest_unchanged_restart_releases(record)
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    witness = (_config_observation_witness(detail, plan, candidate) if saved else
               _config_save_witness(detail, plan))
    if witness_sha256 != witness:
        raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_WITNESS_CHANGED")
    pinned = record["running_predecessor"]["activated_sha256"]

    def observe(current, stage):
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != current or verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"] != plan:
            raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_OWNER_CHANGED")
        receipt = attest_running_bound_cutover_locked(current, config_fd=config_fd,
            config_digest=candidate if saved else base, stage=stage,
            **({} if queue_fd is None else {"queue_fd": queue_fd}))
        if (type(receipt) is not RunningBoundCutoverReceipt or
                _managed_handoff_digest(replace(receipt, kernel_state="native-managed-kernel-staged")) != pinned or
                store.read() != current):
            raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_PHYSICAL_CHANGED")
        return receipt

    current = record
    first = observe(current, "staged" if current["phase"] == "activated" else "saved")
    if not saved:
        return current
    os.fsync(config_fd)
    if current["phase"] == "activated":
        if observe(current, "staged") != first:
            raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_PHYSICAL_CHANGED")
        current = {**record, "phase": "config-saved"}
        store._persist_record(current)
        if store.read() != current:
            raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_READBACK_REQUIRED")
    observe(current, "saved")
    previous = shared_release_manifest(WORK / current["previous"]["id"] / "release")
    desired = (shared_release_manifest(WORK / operation / "release") if first.enabled else
               {"rule_base": 19000, "rule_max": 19099, "rules": {}, "tables": {}})
    if any((m["rule_base"], m["rule_max"]) != (19000, 19099) for m in (previous, desired)):
        raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_KERNEL_SCOPE")
    # The cleanup adapter independently checks the exact staged rules and
    # tables. It can resume an interrupted cleanup only with saved Config.
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    cleanup_committed(FreeBSDIPFWAdapter(19000, 19099, allow_mutations=True), previous, desired)
    observe(current, "final")
    result = {k: v for k, v in current.items() if k != "running_predecessor"}
    result["phase"] = "committed"
    store._persist_record(result)
    if store.read() != result:
        raise OriginalSourceGateRefused("S13_RUNNING_CONFIG_READBACK_REQUIRED")
    return result


def _running_bound_recovery_scope(operation: str, witness: str, *, config_fd: int):
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from shared_apply_operation import (
        SharedApplyOperation, DIGEST, _config_observation_witness, _running_bound_page_scope)
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(witness) is not str or not DIGEST.fullmatch(witness) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9):
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_NATIVE_SCOPE")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") not in
            ("activating", "activated", "config-saved") or
            "running_predecessor" not in record or "found" in record or
            record["running_predecessor"].get("schema") != 1 or
            record["detail"]["id"] != operation or not _running_bound_page_scope(record)):
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_OWNER")
    detail = record["detail"]
    base, candidate = detail["base"], detail["candidate"]
    if base == candidate:
        if not _unchanged_running_restart(detail):
            raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_AMBIGUOUS_CONFIG")
        _attest_unchanged_restart_releases(record)
    plan = verify_seal(WORK / operation, owner=0)["sha256"]["plan.json"]
    images = [image for image in dict.fromkeys((base, candidate))
              if _config_observation_witness(detail, plan, image) == witness]
    if len(images) != 1 or store.read() != record:
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_CONFIG_IMAGE")
    return store, record, images[0]


def _running_bound_rollback_staged_locked(record: dict, *, config_fd: int,
                                           queue_fd: int | None = None):
    """Only a durably attested staged candidate may be physically rolled back."""
    from neutral_schema3_previous_physical import (
        RunningBoundCutoverReceipt, attest_running_bound_cutover_locked)
    from neutral_schema3_saved_wan_preimage import _native_wan_locked
    from shared_apply_seal import WORK

    if record.get("phase") != "activated":
        raise OriginalSourceGateRefused("S13_RUNNING_ROLLBACK_STAGED_OWNER")
    detail = record["detail"]
    receipt = attest_running_bound_cutover_locked(record, config_fd=config_fd,
        config_digest=detail["base"], stage="staged",
        **({} if queue_fd is None else {"queue_fd": queue_fd}))
    if (type(receipt) is not RunningBoundCutoverReceipt or
            _managed_handoff_digest(receipt) != record["running_predecessor"]["activated_sha256"]):
        raise OriginalSourceGateRefused("S13_RUNNING_ROLLBACK_STAGED_CHANGED")
    capture = json.loads(_read(WORK / record["previous"]["id"] / "release" /
                                "voice-plan.json", 0, MAX_FILE))["capture"]
    if _native_wan_locked(config_fd) != capture["wan"]:
        raise OriginalSourceGateRefused("S13_RUNNING_ROLLBACK_WAN_CHANGED")
    return receipt


def native_guard_running_bound_restore_shell_locked(operation: str, witness: str, *,
                                                     config_fd: int = 4, queue_fd: int | None = None) -> str:
    """Repeat exact Config and staged process/kernel proof at original actuator."""
    store, record, image = _running_bound_recovery_scope(operation, witness, config_fd=config_fd)
    if image != record["detail"]["base"]:
        raise OriginalSourceGateRefused("S13_RUNNING_ROLLBACK_BASE_REQUIRED")
    receipt = _running_bound_rollback_staged_locked(record, config_fd=config_fd,
        **({} if queue_fd is None else {"queue_fd": queue_fd}))
    if store.read() != record:
        raise OriginalSourceGateRefused("S13_RUNNING_ROLLBACK_OWNER_CHANGED")
    return "1" if receipt.enabled else "0"


def _finish_running_bound_cold_locked(store, record: dict, image: str, *, config_fd: int,
                                      queue_fd: int | None = None) -> dict:
    """Resume exact inert old/new trees under the SAME FD9, FD4 and WAL."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_quiescent_preimage import (
        attest_inert_bound_cold_recovery, _restore_bound_parked_cold_locked,
        _restore_bound_installed_cold_locked, _retire_running_rollback_residue_locked)
    from voice_ipfw_adapter import require_lifecycle_lock

    queue_args = {} if queue_fd is None else {"queue_fd": queue_fd}

    def observe(current, *, restored=False):
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != current:
            raise OriginalSourceGateRefused("S13_RUNNING_COLD_OWNER_CHANGED")
        attest_inert_bound_cold_recovery(current, restored=restored,
            config_fd=config_fd, config_digest=image, running_cold=True, **queue_args)
        if store.read() != current:
            raise OriginalSourceGateRefused("S13_RUNNING_COLD_OWNER_CHANGED")

    observe(record)
    current = record
    if (image == record["detail"]["base"] and
            (not _unchanged_running_restart(record["detail"]) or record["phase"] == "activating")):
        if not _restore_bound_parked_cold_locked(record, config_fd=config_fd,
                config_digest=image, queue_fd=queue_fd, running_cold=True):
            _restore_bound_installed_cold_locked(record, config_fd=config_fd,
                config_digest=image, queue_fd=queue_fd, running_cold=True)
        observe(record, restored=True)
        _retire_running_rollback_residue_locked(record, config_fd=config_fd, config_digest=image, **queue_args)
        observe(record, restored=True)
        terminal = "restored"
    else:
        # Saved image can only complete the new owner. The kernel is EMPTY,
        # so there is no staged rule cleanup and no old PID to replay.
        if image != record["detail"]["candidate"] or record["phase"] not in ("activated", "config-saved"):
            raise OriginalSourceGateRefused("S13_RUNNING_COLD_SAVED_IMAGE_REQUIRED")
        os.fsync(config_fd)
        observe(record)
        if record["phase"] == "activated":
            current = {**record, "phase": "config-saved"}
            store._persist_record(current)
            observe(current)
        terminal = "committed"
    os.fsync(config_fd)
    observe(current, restored=terminal == "restored")
    result = {k: v for k, v in current.items() if k != "running_predecessor"}
    result["phase"] = terminal
    store._persist_record(result)
    if store.read() != result:
        raise OriginalSourceGateRefused("S13_RUNNING_COLD_READBACK_REQUIRED")
    return result


def native_finish_running_bound_recovery_locked(operation: str, witness: str, *,
                                                config_fd: int, queue_fd: int | None = None) -> dict:
    """Recover exact original Config: never replay its save.

    Select the cold route only on independent EMPTY physical evidence;
    otherwise require the existing exact warm owner or staged receipt.
    Never fall back to another actuator after an attempted cold mutation.
    """
    from neutral_schema3_previous_physical import (
        LockedRunningPredecessor, attest_running_bound_cutover_locked)
    from neutral_schema3_quiescent_preimage import (
        _run_bound_restore_joined, SCRIPT, attest_inert_bound_cold_recovery)
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock

    store, record, image = _running_bound_recovery_scope(operation, witness, config_fd=config_fd)
    detail = record["detail"]
    queue_args = {} if queue_fd is None else {"queue_fd": queue_fd}
    if ("idle_producer_sha256" in record["running_predecessor"]) != (queue_fd is not None):
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_IDLE_QUEUE_SCOPE")
    try:
        attest_inert_bound_cold_recovery(record, restored=False, config_fd=config_fd,
                                        config_digest=image, running_cold=True, **queue_args)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        # Read-only cold refusal grants no authority. The warm route must
        # independently prove its exact process/tree/kernel receipt.
        pass
    else:
        return _finish_running_bound_cold_locked(store, record, image, config_fd=config_fd, **queue_args)
    if image == detail["candidate"] and (
            not _unchanged_running_restart(detail) or record["phase"] != "activating"):
        if record["phase"] not in ("activated", "config-saved"):
            raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_UNPROVEN_SAVE")
        return native_checkpoint_running_bound_config_fd9(operation, witness,
            config_fd=config_fd, saved=True, **queue_args)
    if record["phase"] not in ("activating", "activated"):
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_SAVED_WAL_BASE")

    def restored():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_OWNER_CHANGED")
        proof = attest_running_bound_cutover_locked(record, config_fd=config_fd,
            config_digest=image, stage="restored", **queue_args)
        if (type(proof) is not LockedRunningPredecessor or
                proof.generation != operation or
                proof.previous_generation != record["previous"]["id"] or
                proof.previous_root_sha256 != record["previous_manifest"]["root_sha256"] or
                proof.release_sha256 != record["running_predecessor"]["release_sha256"] or
                proof.config_base_sha256 != image or store.read() != record):
            raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_PREDECESSOR_REQUIRED")
        return proof

    try:
        first = restored()
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        # A failed old-image observation does not authorize mutation. The
        # independent staged proof must exactly match the durable receipt.
        staged = _running_bound_rollback_staged_locked(record, config_fd=config_fd, **queue_args)
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if store.read() != record:
            raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_OWNER_CHANGED")
        command = ("/bin/sh", str(SCRIPT / "zapret_service.sh"),
                   "shared-apply-running-bound-restore-physical", operation, witness)
        if queue_fd is not None:
            command += ("--inherited-queue",)
        inherited = (9, config_fd) if queue_fd is None else (9, config_fd, queue_fd)
        reply = _run_bound_restore_joined(command, pass_fds=inherited,
                                          budget=120, capture_output=True)
        if reply.returncode != 0 or reply.stdout != b"running-bound-physical=restored\n":
            raise OriginalSourceGateRefused("S13_RUNNING_ROLLBACK_OUTCOME_UNCERTAIN")
        first = restored()
    os.fsync(config_fd)
    if restored() != first or store.read() != record:
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_READBACK_CHANGED")
    # Same standard restored-owner record. Preserve failed generation and
    # both immutable pins; old owner is selected by committed_owner().
    result = {k: v for k, v in record.items() if k != "running_predecessor"}
    result["phase"] = "restored"
    store._persist_record(result)
    if store.read() != result:
        raise OriginalSourceGateRefused("S13_RUNNING_RECOVERY_READBACK_REQUIRED")
    return result


@contextmanager
def native_running_learning_engine_fd9(operation: str, raw_pipe: bytes, *,
                                        source: SourceGateReceipt, semantic: OriginalSemanticReceipt,
                                        idle: tuple | None = None):
    """Private, reversible D15/D16 boundary. No supervisor, new IPFW or Config save.

    The caller owns FD9 throughout. The only exit at this stage is an
    independently attested abort. A failed join is never a successful Apply.
    """
    from neutral_schema3_quiescent_preimage import (_run_bound_restore_joined,
        _verify_idle_producer, PRODUCER_ROOT, EPOCH_ROOT)
    from auto_detect_post_drop import _original_epoch_queue
    from shared_apply_operation import SharedApplyOperation, _running_idle_producer_digest
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    detail = _running_learning_scope(before, operation)
    idle_pin = None if idle is None else _running_idle_producer_digest(idle)
    wire = _managed_handoff_wire(source, semantic, raw_pipe, running=True, idle_pin=idle_pin)
    if (source.generation != operation or source.mode != "auto" or source.requested_enabled is not True or
            source.native_candidate_sha256 != detail["candidate"] or
            semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
            semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
            semantic.lifecycle_proposal != "RESTART" or semantic.decision.kind != "RESTART_REQUIRED"):
        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_OWNER")

    def current():
        require_lifecycle_lock()
        record = store.read()
        if (type(record) is not dict or record.get("phase") != "activating" or
                record.get("running_predecessor", {}).get("schema") != 2 or
                {k: v for k, v in record.items() if k != "running_predecessor"} !=
                {**before, "phase": "activating"}):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_CHANGED")
        return record

    def joined(step, queue, expected):
        require_lifecycle_lock()
        command = ["/usr/local/bin/php", str(Path(__file__).parent.parent / "shared_apply_config.php"),
                   "running-learning-" + step, operation, "strategies"]
        fds = (9,)
        if queue is not None:
            fd = queue.locked_fd
            if type(fd) is not int or not 3 <= fd <= 1024 or fd == 9:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_QUEUE")
            fds += (fd,)
            command.append(f"--queue-fd={fd}")
        if step == "prepare":
            if store.read() != before:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_PREPARED")
        else:
            current()
        reply = _run_bound_restore_joined(command, budget=330, capture_output=True,
            pass_fds=fds, input_data=wire if step == "prepare" else None)
        require_lifecycle_lock()
        exact = json.dumps({"result":expected, "id":operation},separators=(",",":")).encode() + b"\n"
        if reply.returncode != 0 or reply.stdout != exact:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_JOIN_UNCERTAIN")
        if expected == "restored":
            if store.read() != {**before, "phase": "restored"}:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_RESTORE")
            return
        record = current()
        marker = record["running_predecessor"]
        if ((expected in ("claimed","closing") and marker.get("bootstrap",{}).get("state") != expected) or
                (expected == "installed" and ("d16" in marker or "bootstrap" in marker)) or
                (expected == "launched" and marker.get("d16",{}).get("state") != "launched")):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_RECEIPT")
        return record

    def abortable():
        record = store.read()
        if record == before or (record and record.get("phase") == "prepared"):
            return False
        marker = current()["running_predecessor"]
        # Never replay a physical or cleanup claim with an unknown outcome.
        if marker.get("d16", {}).get("state") not in (None, "seeded", "drained", "launched", "cleaned"):
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_UNCERTAIN")
        return True

    if idle is not None:
        queue, receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_QUEUE")
        with queue.exclusive(existing_only=True):
            if _verify_idle_producer(queue, receipts) != idle:
                raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_IDLE")
            try:
                joined("prepare", queue, "installed")
                yield joined("launch", queue, "launched")
            finally:
                if abortable():
                    joined("abort", queue, "restored")
                    if _verify_idle_producer(queue, receipts) != idle:
                        raise OriginalSourceGateRefused("S14_RUNNING_LEARNING_PARENT_IDLE_CHANGED")
        return

    # A missing base cannot be provisioned under FD4. Join PHP completely
    # before creating P2a. Drop both descriptors before closing that base.
    closing = None
    try:
        claim = joined("prepare", None, "claimed")
        with native_prepare_running_learning_bootstrap_fd9(operation, claim=claim) as queue:
            try:
                yield joined("launch", queue, "launched")
            finally:
                if abortable():
                    closing = joined("abort", queue, "closing")
    finally:
        if closing is not None:
            native_close_running_learning_bootstrap_fd9(operation, claim=closing)
            joined("abort", None, "restored")
        elif abortable():
            state = current()["running_predecessor"].get("bootstrap", {}).get("state")
            if state in (None, "claimed", "provisioning", "cancelled", "closed"):
                joined("abort", None, "restored")


def native_run_running_bound_apply_fd9(operation: str, raw_pipe: bytes, *,
                                       source: SourceGateReceipt, semantic: OriginalSemanticReceipt,
                                       idle: tuple | None = None) -> dict:
    """Private original FD9 coordinator, one PHP save; public admission fenced."""
    from neutral_schema3_quiescent_preimage import (_run_bound_restore_joined,
        _verify_idle_producer, PRODUCER_ROOT, EPOCH_ROOT)
    from auto_detect_post_drop import _original_epoch_queue
    from shared_apply_operation import SharedApplyOperation, _running_idle_producer_digest
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    detail = _managed_handoff_scope(before, operation, running=True)
    if detail["page"] == "voice" and (source.requested_enabled is not True or
            semantic.lifecycle_proposal != "RESTART"):
        raise OriginalSourceGateRefused("S13_RUNNING_VOICE_RESTART_REQUIRED")
    unchanged = _unchanged_running_restart(detail)
    _attest_unchanged_restart_releases(before)
    idle_pin = None if idle is None else _running_idle_producer_digest(idle)
    wire = _managed_handoff_wire(source, semantic, raw_pipe, running=True,
                                 unchanged_restart=unchanged,
                                 **({} if idle_pin is None else {"idle_pin": idle_pin}))
    if (source.generation != operation or semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
            semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
            store.read() != before):
        raise OriginalSourceGateRefused("S13_RUNNING_HANDOFF_OWNER_CHANGED")
    command = ["/usr/local/bin/php", str(Path(__file__).parent.parent / "shared_apply_config.php"),
               "running-bound-apply", operation, detail["page"]]
    if idle is None:
        reply = _run_bound_restore_joined(command, budget=180, capture_output=True,
                                          pass_fds=(9,), input_data=wire)
    else:
        queue, receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise OriginalSourceGateRefused("S13_RUNNING_HANDOFF_QUEUE_REQUIRED")
        # Retain this original P2a across the joined PHP Config transaction.
        with queue.exclusive(existing_only=True):
            if _verify_idle_producer(queue, receipts) != idle or store.read() != before:
                raise OriginalSourceGateRefused("S13_RUNNING_HANDOFF_IDLE_CHANGED")
            fd = queue.locked_fd
            reply = _run_bound_restore_joined(command + [f"--queue-fd={fd}"],
                budget=180, capture_output=True, pass_fds=(9, fd), input_data=wire)
            if _verify_idle_producer(queue, receipts) != idle:
                raise OriginalSourceGateRefused("S13_RUNNING_HANDOFF_IDLE_CHANGED")
    expected = {**before, "phase": "committed"}
    receipt = {"result": "unchanged" if unchanged else "saved", "saved": not unchanged, "applied": False,
               "snapshot": detail["candidate"], "change_count": len(detail["changed_fields"])}
    require_lifecycle_lock()
    if (reply.returncode != 0 or not 0 < len(reply.stdout) <= 16384 or
            _managed_handoff_json(json.loads(reply.stdout)) != _managed_handoff_json(receipt) or
            store.read() != expected):
        codes = _running_trace_codes(reply.stderr)
        # Prefer the last physical checkpoint (including exact guard
        # source location) over the outer wrapper's generic exception.
        physical = [code for code in codes if code.startswith(("SH", "PL", "NL", "RL", "FL", "BL"))]
        code = physical[-1] if physical else (codes[-1] if codes else "UNKNOWN")
        raise OriginalSourceGateRefused("S13_RUNNING_HANDOFF_" + code)
    return expected


def native_attest_managed_learning_config_fd9(operation: str, witness_sha256: str, *,
                                               config_fd: int, queue_fd: int) -> dict:
    """Read-only installed-image observation; never permission to save or ACK."""
    return _native_managed_learning_config_fd9(operation, witness_sha256,
        config_fd=config_fd, queue_fd=queue_fd, saved=False, checkpoint=False)


def _native_checkpoint_managed_learning_config_fd9(operation: str, witness_sha256: str, *,
                                                    config_fd: int, queue_fd: int,
                                                    saved: bool) -> dict:
    """Private original WAL transition; no public PHP/CLI route yet."""
    return _native_managed_learning_config_fd9(operation, witness_sha256,
        config_fd=config_fd, queue_fd=queue_fd, saved=saved, checkpoint=True)


def _native_managed_learning_config_fd9(operation: str, witness_sha256: str, *,
                                       config_fd: int, queue_fd: int,
                                       saved: bool, checkpoint: bool) -> dict:
    """Reuse the installed-image proof inside the original WAL checkpoint.

    Keep original FD9/P2a/FD4/target locks through durable publication.
    A saved candidate changes only logical Config, never the physical epoch.
    """
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _attest_bound_managed_installed_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_original_lock_handoff import (
        CONFIG_PATH, assert_inherited_config_fd, inherited_original_locks)
    from auto_detect_owner import attest_managed_learning_predecessor
    from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS, read_owned
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_schema3_previous_physical import COMMON_ACTIVE
    from shared_apply_operation import (SharedApplyOperation, MANAGED_WRITING, MANAGED_CONFIG_SAVING,
        DIGEST, _validate_record, _config_save_witness, _managed_learning_receipt)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(witness_sha256) is not str or not DIGEST.fullmatch(witness_sha256) or
            type(config_fd) is not int or type(queue_fd) is not int or
            min(config_fd, queue_fd) < 3 or config_fd == queue_fd or
            9 in (config_fd, queue_fd) or type(saved) is not bool or
            type(checkpoint) is not bool or (saved and not checkpoint)):
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    phase = MANAGED_CONFIG_SAVING if saved else MANAGED_WRITING
    if (type(record) is not dict or record.get("phase") != phase or
            record["detail"]["id"] != operation or "learning" not in record["managed"] or
            not {"ready", "barrier", "installed"} <= record["managed"].keys() or
            "restore" in record["managed"]):
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_INSTALLED_REQUIRED")
    _validate_record(record)
    row = record["managed"]
    edit = _managed_learning_receipt(record)
    def owner_proof():
        return attest_managed_learning_predecessor(record, config_fd,
            **({"saved": True} if saved else {}))

    proof, epoch = owner_proof()
    if (epoch != row["learning"]["epoch_sha256"] or
            (proof.operation_id, proof.generation, proof.owner_candidate_sha256) !=
            (edit.physical_generation, edit.physical_generation, edit.physical_candidate_sha256)):
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_EPOCH_CHANGED")
    queue, receipts = _original_epoch_queue(tuple(Path(path).name for _, _, path in proof.learning))
    anchor = (row["learning"]["ack_sequence"], row["learning"]["ack_sha256"])
    prior_release = WORK / edit.physical_generation / "release"

    def owned():
        data = read_owned(OWNED_ROOT, owner_uid=0)
        if (type(data) is not dict or set(data) != set(KNOWN_HOSTLISTS) or
                any(type(value) is not str for value in data.values())):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_P1_REQUIRED")
        result = {name: data[name].encode("utf-8") for name in KNOWN_HOSTLISTS}
        if _learning_owned_source_pins(result) != edit.owned_source_sha256:
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_P1_CHANGED")
        return result

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        seal = verify_seal(WORK / operation, owner=0)
        if (_config_save_witness(record["detail"], seal["sha256"]["plan.json"]) != witness_sha256 or
                store.read() != record or
                owner_proof() != (proof, epoch) or
                _managed_learning_ack_anchor_locked(queue, receipts, proof, WORK / proof.operation_id,
                    queue_fd=queue_fd, epoch=epoch) != anchor or
                _native_managed_running_digest(prior_release, config_fd) != row["running_sha256"]):
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_OWNER_CHANGED")

    def installed():
        attest()
        before = owned()
        _attest_bound_managed_installed_locked(store, record, parent=WORK,
            active=COMMON_ACTIVE, learning_owned=owned)
        _managed_learning_ack_anchor_locked(queue, receipts, proof, WORK / proof.operation_id,
            queue_fd=queue_fd, epoch=epoch, installed_edit=edit, installed_anchor=anchor)
        if saved:
            os.fsync(config_fd)
        attest()
        if owned() != before or store.read() != record:
            raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_OBSERVATION_CHANGED")
        return True

    with inherited_original_locks(queue, queue_fd, config_fd, CONFIG_PATH, owner_uid=0):
        with exclusive_destination_lock(AUTO_LOCK, 0, existing_only=True):
            if checkpoint:
                result = store._checkpoint_managed_config(record, saved=saved,
                    attest=installed, shared_work_parent=WORK, managed_learning=True)
            else:
                installed()
                result = record
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    if store.read() != result:
        raise OriginalSourceGateRefused("S14_MANAGED_LEARNING_CONFIG_OWNER_CHANGED")
    return result


def native_checkpoint_managed_config_fd9(operation: str, witness_sha256: str, *,
                                         config_fd: int, saved: bool) -> dict:
    """Original PHP owner: durable intent before save, exact commit after relock."""
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _attest_bound_managed_installed_locked,
    )
    from auto_detect_gui_hostlist import AUTO_LOCK
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_schema3_previous_physical import COMMON_ACTIVE
    from shared_apply_operation import (
        SharedApplyOperation, MANAGED_WRITING, MANAGED_CONFIG_SAVING, DIGEST, _config_save_witness,
        _managed_config_ready,
    )
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(witness_sha256) is not str or not DIGEST.fullmatch(witness_sha256) or
            type(config_fd) is not int or config_fd < 3 or config_fd == 9 or type(saved) is not bool):
        raise OriginalSourceGateRefused("S10_MANAGED_CONFIG_NATIVE_SCOPE_REQUIRED")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    phase = MANAGED_CONFIG_SAVING if saved else MANAGED_WRITING
    if (record is None or record["phase"] != phase or record["detail"]["id"] != operation or
            not _managed_config_ready(record)):
        raise OriginalSourceGateRefused("S10_MANAGED_CONFIG_OWNER_REQUIRED")
    prior_release = WORK / record["previous"]["id"] / "release"

    def attest():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        seal = verify_seal(WORK / operation, owner=0)
        if _config_save_witness(record["detail"], seal["sha256"]["plan.json"]) != witness_sha256:
            raise OriginalSourceGateRefused("S10_MANAGED_CONFIG_PLAN_CHANGED")
        _attest_bound_managed_installed_locked(store, record, parent=WORK, active=COMMON_ACTIVE)
        if saved:
            os.fsync(config_fd)
        return _native_managed_running_digest(prior_release, config_fd) == record["managed"]["running_sha256"]

    with exclusive_destination_lock(AUTO_LOCK, 0):
        return store._checkpoint_managed_config(record, saved=saved, attest=attest,
                                                shared_work_parent=WORK)


def _stopped_idle_scope(physical, expected_idle: tuple | None, *,
                        retired_ready: str | None = None) -> bool:
    """Original inert or explicitly pinned retired STOPPED preimage only."""
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    from shared_apply_operation import _stopped_idle_producer_digest
    if (retired_ready is not None and
            (type(retired_ready) is not str or not re.fullmatch(r"[a-f0-9]{64}", retired_ready) or
             expected_idle is None)):
        return False
    if (type(physical) is not QuiescentPreimage or
            physical.old_state != "committed-stopped" or
            physical.retired_ready_sha256 != retired_ready or
            physical.idle_producer != expected_idle or
            physical.retirement_state != ("original-epoch-ack-retired" if retired_ready is not None else
                ("inert-no-producer-data" if expected_idle is None else "inert-idle-producer"))):
        return False
    if expected_idle is not None:
        _stopped_idle_producer_digest(expected_idle)
    return True


def native_begin_quiescent_bound_promotion_fd9(
        operation: str, raw_pipe: bytes, *, stopped: bool = False,
        stopped_idle: tuple | None = None,
        stopped_retired_ready: str | None = None,
        stopped_remove: bool = False) -> tuple[dict, "QuiescentPreimage"]:
    """Durable first ordinary bound checkpoint, under the existing FD9.

    Internal coordinator only: no new command or lifecycle action. A
    running predecessor (including one requiring retirement) is refused
    here. Both passes derive source and the native quiescent proof from
    the original readers, not a caller-supplied semantic receipt. Retain
    the exact preimage alongside the resulting record in the SAME in-flight
    FD9 coordinator; never reconstruct it after an interrupted promotion.
    The original physical coordinator must still implement final pre-action
    reattestation, actual promotion and recovery before calling this.
    """
    from shared_apply_operation import SharedApplyOperation, native_attest_inert_remove_pending
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("NATIVE_ORIGINAL_FD9_REQUIRED")
    if type(stopped_remove) is not bool or (stopped_remove and (not stopped or stopped_retired_ready is not None)):
        raise OriginalSourceGateRefused("S13_REMOVE_PROMOTION_SCOPE_REQUIRED")
    try:
        require_lifecycle_lock()
        inputs = decode_pipe(raw_pipe)
        store = SharedApplyOperation(owner=0)
        before = store.read()
        if (type(before) is not dict or before["phase"] != "prepared" or
                "found" in before or "manifest" not in before or
                before["detail"]["id"] != operation):
            raise OriginalSourceGateRefused("S10_BOUND_PROMOTION_PREPARED_REQUIRED")
        digest = before["detail"]["candidate"] if inputs["mode"] == b"auto" else None
        remove_pin = native_attest_inert_remove_pending(before) if stopped_remove else None

        def observe():
            if (store.read() != before or
                    (stopped_remove and native_attest_inert_remove_pending(before) != remove_pin)):
                raise OriginalSourceGateRefused("S10_BOUND_PROMOTION_OWNER_CHANGED")
            source = native_original_bound_effective_fd9(
                operation, raw_pipe, digest, bound_record=before)
            semantic = native_plan_original_prepared_fd9(source)
            if (type(semantic) is not OriginalSemanticReceipt or
                    type(semantic.previous_physical) is not QuiescentPreimage or
                    semantic.generation != operation or
                    semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
                    semantic.lifecycle_proposal != ("START" if source.requested_enabled
                                                   else "SAVE_ONLY") or
                    semantic.previous_physical.old_state not in (
                        "first-install-empty", "committed-stopped") or
                    semantic.authorization != "NONE" or
                    semantic.physical_transition_allowed or semantic.promotion_allowed or
                    store.read() != before):
                raise OriginalSourceGateRefused("S10_BOUND_PROMOTION_QUIESCENT_REQUIRED")
            return source, semantic

        first = observe()
        options = {}
        if stopped:
            source, semantic = first
            physical = semantic.previous_physical
            if (not _stopped_idle_scope(physical, stopped_idle,
                                        retired_ready=stopped_retired_ready) or
                    before.get("previous_manifest", {}).get("schema") != (2 if stopped_retired_ready is not None else 1) or
                    (stopped_retired_ready is not None and not _retired_stopped_fields(
                        source.requested_enabled, before["detail"]["changed_fields"])) or
                    before["manifest"]["schema"] != 1 or before["detail"]["page"] != "strategies" or
                    before["previous"]["page"] != "strategies" or
                    (not stopped_remove and (before["detail"]["base"] == before["detail"]["candidate"] or
                                             not before["detail"]["changed_fields"])) or
                    (stopped_remove and (before["detail"]["base"] != before["detail"]["candidate"] or
                                         before["detail"]["changed_fields"] != [] or
                                         source.requested_enabled is not True)) or
                    source.mode not in ("all", "list") or type(source.requested_enabled) is not bool):
                raise OriginalSourceGateRefused("S13_STOPPED_PROMOTION_SCOPE_REQUIRED")
            options["stopped_enabled"] = source.requested_enabled
            if stopped_remove:
                options["stopped_remove_sha256"] = remove_pin
            if stopped_idle is not None:
                options["stopped_idle_producer"] = stopped_idle
            if stopped_retired_ready is not None:
                options["stopped_retired_ready_sha256"] = stopped_retired_ready
        elif stopped_idle is not None or stopped_retired_ready is not None:
            raise OriginalSourceGateRefused("S13_STOPPED_PROMOTION_SCOPE_REQUIRED")
        record = store._advance_bound_ordinary(
            "activating", before, lambda: observe() == first, **options)
        return record, first[1].previous_physical
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        raise OriginalSourceGateRefused("S10_BOUND_PROMOTION_PRECHECK_REFUSED") from None


_FIRST_ENABLED_UNCERTAIN = "S10_FIRST_ENABLED_APPLY_OUTCOME_UNCERTAIN"
_FIRST_ENABLED_DIAGNOSTIC = re.compile(
    _FIRST_ENABLED_UNCERTAIN + r"_(?:ACTIVATING|ACTIVATED|EPOCH_FINALIZING|COMMITTED|UNKNOWN)_D(?:[012][0-9]|30)"
)


def _first_enabled_uncertain_reason(stderr: bytes, saved: dict | None) -> str:
    """Use only markers already emitted by the original Config children."""
    if type(stderr) is not bytes or len(stderr) > 8192:
        return _FIRST_ENABLED_UNCERTAIN
    phases = {"activating", "activated", "epoch-finalizing", "committed"}
    phase = saved.get("phase") if type(saved) is dict else None
    label = phase.upper().replace("-", "_") if isinstance(phase, str) and phase in phases else "UNKNOWN"
    for line in reversed(stderr.split(b"\n")[:-1][:64]):
        if re.fullmatch(rb"S10_FIRST_TRACE=D(?:[01][0-9]|2[0-47-9]|30)", line):
            return _FIRST_ENABLED_UNCERTAIN + "_" + label + "_" + line[-3:].decode("ascii")
    return _FIRST_ENABLED_UNCERTAIN


def native_run_first_enabled_apply_fd9(operation: str, raw_pipe: bytes, *,
                                       source: SourceGateReceipt,
                                       semantic: OriginalSemanticReceipt) -> dict:
    """Private first enabled Start with the original FD9/P2a/PHP Config owner."""
    from dataclasses import asdict
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _run_bound_restore_joined)
    from shared_apply_operation import SharedApplyOperation, DIGEST
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            before["detail"]["id"] != operation or "previous" in before or
            "previous_manifest" in before or "found" in before or
            before.get("manifest", {}).get("schema") not in (1, 2) or
            before["detail"]["base"] == before["detail"]["candidate"] or
            not before["detail"]["changed_fields"] or
            type(source) is not SourceGateReceipt or source.generation != operation or
            source.mode not in ("all", "list", "auto") or source.requested_enabled is not True or
            before["manifest"]["schema"] != (2 if source.mode == "auto" else 1) or
            source.original_seal_sha256 != before["manifest"]["seal_sha256"] or
            type(semantic) is not OriginalSemanticReceipt or
            type(semantic.previous_physical) is not QuiescentPreimage or
            semantic.previous_physical.old_state != "first-install-empty" or
            not semantic.previous_physical.verified_wan_device or
            semantic.previous_generation is not None or
            semantic.lifecycle_proposal != "START" or
            semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
            semantic.authorization != "NONE" or semantic.physical_transition_allowed or
            semantic.promotion_allowed or not semantic.final_original_fd9_reattest_required or
            store.read() != before):
        raise OriginalSourceGateRefused("S10_FIRST_ENABLED_APPLY_SCOPE_REQUIRED")
    activating, physical = native_begin_quiescent_bound_promotion_fd9(operation, raw_pipe)
    if (physical != semantic.previous_physical or
            activating != {**before, "phase": "activating"} or store.read() != activating):
        raise OriginalSourceGateRefused("S10_FIRST_ENABLED_APPLY_PREIMAGE_CHANGED")
    wire = (json.dumps(asdict(physical), sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    if len(wire) > 4096:
        raise OriginalSourceGateRefused("S10_FIRST_ENABLED_APPLY_WIRE_TOO_LARGE")
    command = ["/usr/local/bin/php", str(Path(__file__).parent.parent / "shared_apply_config.php"),
               "first-enabled-apply", operation, before["detail"]["page"]]
    learning = before["manifest"]["schema"] == 2
    if learning:
        from auto_detect_post_drop import (_learning_release_sources, _qualified_learning_sources,
            native_prepare_learning_producer, _original_epoch_queue, _capture,
            _learning_pretraffic_owner)
        from auto_detect_storage import ROOT, ENGINE_USER
        from neutral_schema3_quiescent_preimage import _safe_empty_directory, EPOCH_ROOT
        import pwd
        from shared_apply_seal import WORK
        from neutral_root_stage import verify_original_operation_pins
        work = WORK / operation
        release = work / "release"
        workspace, candidate, sources = _learning_release_sources(release)
        if (workspace != work or candidate != before["detail"]["candidate"] or
                store.read() != activating):
            raise OriginalSourceGateRefused("S10_FIRST_LEARNING_SOURCE_CHANGED")
        verify_original_operation_pins(record=activating, parent=WORK, owner_uid=0)
        _safe_empty_directory(ROOT, 0)
        _safe_empty_directory(EPOCH_ROOT, 0)
        # Durable ACTIVATING precedes producer creation; no Config lock yet.
        native_prepare_learning_producer(release)
        _, names = _qualified_learning_sources(sources, ROOT)
        queue, _ = _original_epoch_queue(names)
        identity = pwd.getpwnam(ENGINE_USER)
        # The first lock may need creation. Keep the one real OFD held
        # continuously across the joined PHP/physical/confirmation children.
        with queue.exclusive():
            fd = queue.locked_fd
            if (_learning_pretraffic_owner(work, candidate, fd) != (activating, None) or
                    _learning_release_sources(release) != (workspace, candidate, sources)):
                raise OriginalSourceGateRefused("S10_FIRST_LEARNING_QUEUE_OWNER_CHANGED")
            _capture(ROOT, root_uid=0, root_gid=0, engine_uid=identity.pw_uid,
                     engine_gid=identity.pw_gid, learning_names=names, queue_fd=fd)
            _safe_empty_directory(EPOCH_ROOT, 0)
            reply = _run_bound_restore_joined(command + [f"--queue-fd={fd}"],
                pass_fds=(9, fd), budget=120, capture_output=True, input_data=wire)
    else:
        reply = _run_bound_restore_joined(command, pass_fds=(9,), budget=120,
                                          capture_output=True, input_data=wire)
    receipt = {"result": "saved", "saved": True, "applied": False,
               "snapshot": before["detail"]["candidate"],
               "change_count": len(before["detail"]["changed_fields"])}
    require_lifecycle_lock()
    committed = {**activating, "phase": "committed"}
    saved = store.read()
    pins = {"first_running_sha256", "first_pretraffic_sha256"} if learning else {"first_running_sha256"}
    if (not learning and reply.returncode == 70 and reply.stdout == b"" and
            type(saved) is dict and "failure" in saved and
            {k: v for k, v in saved.items() if k != "failure"} == activating):
        from status_error_original import ordinary_apply_failure_payload
        cause = saved["failure"]["cause"]
        ordinary_apply_failure_payload(operation, before["detail"]["page"], cause, reader=store.read)
        raise OriginalSourceGateRefused({
            "no-live-pid": "S14_FIRST_INERT_NO_LIVE_PID",
            "stability-unverified": "S14_FIRST_INERT_STABILITY_UNVERIFIED",
            "rule-add-rejected": "S14_FIRST_INERT_IPFW_ATTACH_FAILED"}[cause])
    if (reply.returncode != 0 or type(reply.stdout) is not bytes or
            not 0 < len(reply.stdout) <= 4096 or reply.stdout.count(b"\n") != 1 or
            not reply.stdout.endswith(b"\n") or
            _managed_handoff_json(json.loads(reply.stdout)) != _managed_handoff_json(receipt) or
            type(saved) is not dict or
            {k: v for k, v in saved.items() if k not in pins} != committed or
            any(type(saved.get(pin)) is not str or not DIGEST.fullmatch(saved[pin])
                for pin in pins)):
        raise OriginalSourceGateRefused(_first_enabled_uncertain_reason(reply.stderr, saved))
    return saved


def native_run_first_disabled_apply_fd9(operation: str, raw_pipe: bytes, *,
                                        source: SourceGateReceipt,
                                        semantic: OriginalSemanticReceipt) -> dict:
    """Private original FD9 coordinator; Config writer remains original PHP."""
    from dataclasses import asdict
    from neutral_schema3_quiescent_preimage import (
        QuiescentPreimage, _run_bound_restore_joined)
    from shared_apply_operation import SharedApplyOperation
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            before["detail"]["id"] != operation or "previous" in before or
            "previous_manifest" in before or "found" in before or
            before.get("manifest", {}).get("schema") != 1 or
            before["detail"]["base"] == before["detail"]["candidate"] or
            not before["detail"]["changed_fields"] or
            type(source) is not SourceGateReceipt or source.generation != operation or
            source.mode not in ("all", "list") or source.requested_enabled is not False or
            source.original_seal_sha256 != before["manifest"]["seal_sha256"] or
            type(semantic) is not OriginalSemanticReceipt or
            type(semantic.previous_physical) is not QuiescentPreimage or
            semantic.previous_physical.old_state != "first-install-empty" or
            semantic.previous_generation is not None or
            semantic.lifecycle_proposal != "SAVE_ONLY" or
            semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
            semantic.authorization != "NONE" or semantic.physical_transition_allowed or
            semantic.promotion_allowed or not semantic.final_original_fd9_reattest_required or
            store.read() != before):
        raise OriginalSourceGateRefused("S10_FIRST_DISABLED_APPLY_SCOPE_REQUIRED")
    activated, physical = native_begin_quiescent_bound_promotion_fd9(operation, raw_pipe)
    if (physical != semantic.previous_physical or
            activated != {**before, "phase": "activating"} or store.read() != activated):
        raise OriginalSourceGateRefused("S10_FIRST_DISABLED_APPLY_PREIMAGE_CHANGED")
    wire = (json.dumps(asdict(physical), sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    if len(wire) > 4096:
        raise OriginalSourceGateRefused("S10_FIRST_DISABLED_APPLY_WIRE_TOO_LARGE")
    command = ["/usr/local/bin/php", str(Path(__file__).parent.parent / "shared_apply_config.php"),
               "first-disabled-apply", operation, before["detail"]["page"]]
    reply = _run_bound_restore_joined(command, pass_fds=(9,), budget=90,
                                      capture_output=True, input_data=wire)
    receipt = {"result": "saved", "saved": True, "applied": False,
               "snapshot": before["detail"]["candidate"],
               "change_count": len(before["detail"]["changed_fields"])}
    require_lifecycle_lock()
    committed = {**activated, "phase": "committed"}
    if (reply.returncode != 0 or type(reply.stdout) is not bytes or
            not 0 < len(reply.stdout) <= 4096 or reply.stdout.count(b"\n") != 1 or
            not reply.stdout.endswith(b"\n") or
            _managed_handoff_json(json.loads(reply.stdout)) != _managed_handoff_json(receipt) or
            store.read() != committed):
        raise OriginalSourceGateRefused("S10_FIRST_DISABLED_APPLY_OUTCOME_UNCERTAIN")
    return committed


def _stopped_refusal_code(error: BaseException) -> str:
    """Only finite source/physical classifications, never user data or paths."""
    from neutral_schema3_quiescent_preimage import QuiescentPreimageRefused
    from neutral_schema3_saved_wan_preimage import SavedWanPreimageRefused
    from neutral_schema3_previous_preimage import OriginalPredecessorRefused
    from neutral_root_stage import RootStageRefused
    if isinstance(error, (OriginalSourceGateRefused, QuiescentPreimageRefused,
                          SavedWanPreimageRefused, OriginalPredecessorRefused, RootStageRefused)):
        code = str(error)
        if code.startswith("S13_STOPPED_ACTIVATING_SX") and "_RC" in code:
            # The extended form must pass the same finite stage/rc/code
            # validator. A malformed extension cannot fall back to grammar.
            match = re.fullmatch(r"S13_STOPPED_ACTIVATING_(SX2[1-3])_RC(1|70)(?:_([A-Z0-9_]{1,40}))?", code)
            if match is not None and len(code) <= 64:
                from shared_apply_operation import _stopped_physical_diagnostic
                marker, rc, suffix = match.groups()
                stderr = suffix.lower().replace("_", "-") if suffix is not None else "-"
                raw = f"S13_STOPPED_TRACE={marker}\nS13_STOPPED_DIAGNOSTIC={marker}:{rc}:{stderr}\n".encode("ascii")
                if _stopped_physical_diagnostic(raw, marker) is not None:
                    return code
        elif re.fullmatch(r"(?:S13_REMOVE_|S13_STOPPED_|S10_|ORIGINAL_|BOUND_|QUIESCENT_|RECOVERY_)[A-Z0-9_]{1,43}", code) and len(code) <= 64:
            return code
    # Fixed file IDs and line numbers locate an internal failure without
    # relaying an exception string, local data, paths or stack contents.
    files = {"neutral_shared_apply_source_gate.py":"GATE",
             "shared_apply_operation.py":"WAL",
             "neutral_root_stage.py":"ROOT",
             "neutral_schema3_quiescent_preimage.py":"PHYS",
             "neutral_schema3_previous_preimage.py":"PRIOR",
             "neutral_schema3_saved_wan_preimage.py":"WAN"}
    last = None
    trace = error.__traceback__
    while trace is not None:
        name = Path(trace.tb_frame.f_code.co_filename).name
        if name in files and 0 < trace.tb_lineno <= 99999:
            last = (files[name], trace.tb_lineno)
        trace = trace.tb_next
    return ("S13_STOPPED_REFUSED_%s_L%d" % last if last else "S13_STOPPED_APPLY_REFUSED")


def _stopped_php_refusal_code(raw: bytes, record, *, qualified_diagnostic: bool = False) -> str:
    """Only the deepest bounded checkpoint from the joined original writer."""
    phase = record.get("phase") if type(record) is dict else None
    label = phase.upper().replace("-", "_") if phase in (
        "activating", "activated", "config-saved", "committed") else "UNKNOWN"
    if type(raw) is bytes and len(raw) <= 8192:
        lines = raw.split(b"\n")[:-1][:64]
        explicit = [line for line in lines if re.fullmatch(
            rb"S13_STOPPED_TRACE=SX(?:0[0-5]|1[4-9]|2[0-3])", line)]
        if len(explicit) == 1:
            marker = explicit[0].split(b"=", 1)[1].decode("ascii")
            reason = "S13_STOPPED_" + label + "_" + marker
            if qualified_diagnostic and phase == "activating":
                from shared_apply_operation import _stopped_physical_diagnostic
                diagnostic = _stopped_physical_diagnostic(raw, marker)
                if diagnostic is not None:
                    rc, code = diagnostic
                    reason += "_RC" + str(rc)
                    if code is not None:
                        reason += "_" + code.upper().replace("-", "_")
            return reason
        if len(explicit) > 1:
            return "S13_STOPPED_" + label + "_SX00"
        for line in reversed(lines):
            if (not line.startswith(b"S13_STOPPED_TRACE=SX") and
                    re.fullmatch(rb"S13_STOPPED_TRACE=(?:[A-Z]{2}[0-9]{2}|[A-Z]{2}L[1-9][0-9]{0,4})", line)):
                return "S13_STOPPED_" + label + "_" + line.split(b"=", 1)[1].decode("ascii")
    return "S13_STOPPED_HANDOFF_OUTCOME_UNCERTAIN_" + label


def _join_original_stopped_bound_php_fd9(activating: dict, physical, *, retired_ready: str | None = None):
    """The one joined STOPPED physical/Config handoff, with original P2a."""
    from dataclasses import asdict
    from neutral_schema3_quiescent_preimage import (_run_bound_restore_joined, _verify_idle_producer,
        _retired_ready_digest, _verify_retired_history, PRODUCER_ROOT, EPOCH_ROOT)
    from auto_detect_post_drop import _original_epoch_queue
    from shared_apply_operation import SharedApplyOperation
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if activating["phase"] != "activating" or store.read() != activating:
        raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_OWNER_CHANGED")
    operation = activating["detail"]["id"]
    wire = (json.dumps(asdict(physical), sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    if len(wire) > 4096:
        raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_WIRE_TOO_LARGE")
    command = ["/usr/local/bin/php", str(Path(__file__).parent.parent / "shared_apply_config.php"),
               "stopped-bound-apply", operation, "strategies"]
    if physical.idle_producer is None:
        reply = _run_bound_restore_joined(command, pass_fds=(9,), budget=180,
                                          capture_output=True, input_data=wire)
    else:
        queue, receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_QUEUE_REQUIRED")
        # No Config lock yet. Acquire the original existing P2a after the
        # exact durable preimage pin and refuse any mismatch before PHP.
        with queue.exclusive(existing_only=True):
            def retired_history():
                if retired_ready is not None:
                    if _retired_ready_digest(EPOCH_ROOT, activating["previous"]["id"], 0) != retired_ready:
                        raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_RETIRED_CHANGED")
                    _verify_retired_history(activating, queue, receipts, retired_ready)
                    if _retired_ready_digest(EPOCH_ROOT, activating["previous"]["id"], 0) != retired_ready:
                        raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_RETIRED_CHANGED")
            retired_history()
            if (_verify_idle_producer(queue, receipts) != physical.idle_producer or
                    store.read() != activating):
                raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_IDLE_CHANGED")
            fd = queue.locked_fd
            reply = _run_bound_restore_joined(command + [f"--queue-fd={fd}"],
                pass_fds=(9, fd), budget=180, capture_output=True, input_data=wire)
            retired_history()
            if _verify_idle_producer(queue, receipts) != physical.idle_producer:
                raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_IDLE_CHANGED")
    return reply


def native_run_stopped_bound_apply_fd9(operation: str, raw_pipe: bytes, *,
                                        source: SourceGateReceipt,
                                        semantic: OriginalSemanticReceipt,
                                        retired_ready: str | None = None) -> dict:
    """Private changed STOPPED transaction through the sole original PHP writer."""
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    from shared_apply_operation import SharedApplyOperation, _stopped_idle_producer_digest
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            before["detail"]["id"] != operation or "found" in before or
            before.get("manifest", {}).get("schema") != 1 or
            before.get("previous_manifest", {}).get("schema") != (2 if retired_ready is not None else 1) or
            before["detail"]["page"] != "strategies" or before["previous"]["page"] != "strategies" or
            before["detail"]["base"] == before["detail"]["candidate"] or
            not before["detail"]["changed_fields"] or
            type(source) is not SourceGateReceipt or source.generation != operation or
            source.mode not in ("all", "list") or type(source.requested_enabled) is not bool or
            type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
            source.original_seal_sha256 != before["manifest"]["seal_sha256"] or
            type(semantic) is not OriginalSemanticReceipt or semantic.generation != operation or
            type(semantic.previous_physical) is not QuiescentPreimage or
            not _stopped_idle_scope(semantic.previous_physical, semantic.previous_physical.idle_producer,
                                    retired_ready=retired_ready) or
            (retired_ready is not None and not _retired_stopped_fields(
                source.requested_enabled, before["detail"]["changed_fields"])) or
            semantic.previous_generation != before["previous"]["id"] or
            semantic.previous_root_sha256 != before["previous_manifest"]["root_sha256"] or
            semantic.candidate_root_sha256 != before["manifest"]["root_sha256"] or
            semantic.lifecycle_proposal != ("START" if source.requested_enabled else "SAVE_ONLY") or
            semantic.authorization != "NONE" or semantic.physical_transition_allowed or
            semantic.promotion_allowed or not semantic.final_original_fd9_reattest_required or
            store.read() != before):
        raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_SCOPE_REQUIRED")
    idle = semantic.previous_physical.idle_producer
    activating, physical = native_begin_quiescent_bound_promotion_fd9(operation, raw_pipe, stopped=True,
        **({} if idle is None else {"stopped_idle": idle}),
        **({} if retired_ready is None else {"stopped_retired_ready": retired_ready}))
    marker = {"enabled": source.requested_enabled}
    if physical.idle_producer is not None:
        marker["idle_producer_sha256"] = _stopped_idle_producer_digest(physical.idle_producer)
    if retired_ready is not None:
        marker["retired_ready_sha256"] = retired_ready
    if (physical != semantic.previous_physical or activating != {
            **before, "phase":"activating", "stopped_predecessor":marker} or
            store.read() != activating):
        raise OriginalSourceGateRefused("S13_STOPPED_HANDOFF_PREIMAGE_CHANGED")
    reply = _join_original_stopped_bound_php_fd9(activating, physical, retired_ready=retired_ready)
    expected = {**before, "phase":"committed"}
    receipt = {"result":"saved", "saved":True, "applied":False,
               "snapshot":before["detail"]["candidate"],
               "change_count":len(before["detail"]["changed_fields"])}
    require_lifecycle_lock()
    if (reply.returncode != 0 or not 0 < len(reply.stdout) <= 4096 or
            _managed_handoff_json(json.loads(reply.stdout)) != _managed_handoff_json(receipt) or
            store.read() != expected):
        current = store.read()
        raise OriginalSourceGateRefused(_stopped_php_refusal_code(reply.stderr, current,
            qualified_diagnostic=(reply.returncode == 70 and reply.stdout == b"" and
                                  source.requested_enabled and current == activating)))
    return expected


def _voice_lineage_structural_scope(record: dict, page: str, choice: str, enabled: bool) -> bool:
    """Explicit changed Voice lineage; never a managed, Stop or restart-noop selector."""
    from shared_apply_operation import _running_bound_page_scope
    if type(record) is not dict or page not in ("voice", "strategies"):
        return False
    detail, prior = record.get("detail"), record.get("previous")
    return (type(detail) is dict and type(prior) is dict and
            detail.get("page") == page and
            (page == "voice" or prior.get("page") == "voice") and
            choice == "RESTART" and enabled is True and
            _running_bound_page_scope(record))


def native_coordinate_original_prepared_fd9(operation: str, raw_pipe: bytes, *,
                                            running_choice: str | None = None,
                                            running_idle: tuple | None = None,
                                            running_voice_page: str | None = None,
                                            stopped_choice: str | None = None,
                                            stopped_idle: tuple | None = None,
                                            stopped_retired_ready: str | None = None) -> tuple:
    """One original PREPARED selection; only the qualified managed route acts.

    Retain the actual source and semantic witnesses for the in-flight caller.
    Unsupported paths remain bound PREPARED, never fall through to legacy or
    advance ACTIVATING before the physical executor is available.
    """
    from shared_apply_operation import SharedApplyOperation
    from neutral_schema3_previous_physical import CompletePriorPreimage
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("NATIVE_ORIGINAL_FD9_REQUIRED")
    require_lifecycle_lock()
    inputs = decode_pipe(raw_pipe)
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            "found" in before or before["detail"]["id"] != operation):
        raise OriginalSourceGateRefused("S10_PREPARED_DISPATCH_OWNER_REQUIRED")
    if "manifest" not in before:
        source, _ = native_bind_original_prepared_fd9(operation, raw_pipe)
        bound = store.read()
        if (type(bound) is not dict or "manifest" not in bound or
                {k: v for k, v in bound.items() if k != "manifest"} != before):
            raise OriginalSourceGateRefused("S10_PREPARED_DISPATCH_BIND_CHANGED")
    else:
        bound = before
        digest = bound["detail"]["candidate"] if inputs["mode"] == b"auto" else None
        source = native_original_bound_effective_fd9(operation, raw_pipe, digest,
                                                     bound_record=bound)
    semantic = native_plan_original_prepared_fd9(source)
    if (type(source) is not SourceGateReceipt or type(semantic) is not OriginalSemanticReceipt or
            source.generation != operation or semantic.generation != operation or
            source.original_seal_sha256 != bound["manifest"]["seal_sha256"] or
            source.mode != inputs["mode"].decode("ascii") or
            type(semantic.previous_physical) not in (CompletePriorPreimage, QuiescentPreimage) or
            semantic.candidate_root_sha256 != bound["manifest"]["root_sha256"] or
            semantic.previous_generation != bound.get("previous", {}).get("id") or
            semantic.previous_root_sha256 != bound.get("previous_manifest", {}).get("root_sha256") or
            semantic.authorization != "NONE" or semantic.physical_transition_allowed or
            semantic.promotion_allowed or not semantic.final_original_fd9_reattest_required or
            store.read() != bound):
        raise OriginalSourceGateRefused("S10_PREPARED_DISPATCH_WITNESS_CHANGED")
    if running_idle is not None and running_choice is None:
        raise OriginalSourceGateRefused("S13_RUNNING_PUBLIC_CHOICE_CHANGED")
    if running_voice_page is not None and (
            stopped_choice is not None or not _voice_lineage_structural_scope(
                bound, running_voice_page, running_choice, source.requested_enabled)):
        raise OriginalSourceGateRefused("S13_RUNNING_VOICE_CHOICE_CHANGED")
    if (stopped_idle is not None or stopped_retired_ready is not None) and stopped_choice is None:
        raise OriginalSourceGateRefused("S13_STOPPED_PUBLIC_CHOICE_CHANGED")
    if stopped_choice is not None:
        if (running_choice is not None or stopped_choice not in ("START", "SAVE_ONLY") or
                semantic.lifecycle_proposal != stopped_choice or
                type(semantic.previous_physical) is not QuiescentPreimage or
                not _stopped_idle_scope(semantic.previous_physical, stopped_idle,
                                        retired_ready=stopped_retired_ready) or
                (stopped_retired_ready is not None and not _retired_stopped_fields(
                    source.requested_enabled, bound["detail"]["changed_fields"])) or
                type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
                source.requested_enabled is not (stopped_choice == "START") or
                inputs["mode"] not in (b"all", b"list") or
                bound["manifest"]["schema"] != 1 or
                bound.get("previous_manifest", {}).get("schema") != (2 if stopped_retired_ready is not None else 1) or
                bound["detail"]["page"] != "strategies" or
                bound["detail"]["base"] == bound["detail"]["candidate"] or
                not bound["detail"]["changed_fields"]):
            raise OriginalSourceGateRefused("S13_STOPPED_PUBLIC_CHOICE_CHANGED")
        result = native_run_stopped_bound_apply_fd9(operation, raw_pipe, source=source, semantic=semantic,
            **({} if stopped_retired_ready is None else {"retired_ready": stopped_retired_ready}))
        require_lifecycle_lock()
        if result != {**bound, "phase":"committed"} or store.read() != result:
            raise OriginalSourceGateRefused("S13_STOPPED_PUBLIC_OUTCOME_UNCERTAIN")
        return "stopped-committed", result, source, semantic
    if running_choice is not None:
        unchanged = running_choice == "RESTART_UNCHANGED"
        if unchanged:
            if (not _unchanged_running_restart(bound["detail"]) or
                    semantic.lifecycle_proposal != "NO_CHANGE" or source.requested_enabled is not True):
                raise OriginalSourceGateRefused("S13_UNCHANGED_RESTART_CHOICE_CHANGED")
            _attest_unchanged_restart_releases(bound)
            semantic = replace(semantic, lifecycle_proposal="RESTART")
            running_choice = "RESTART"
        # Only the public detached structural selector opts in. Require the
        # exact same choice after the immutable bind and native observation.
        # No retry or managed/legacy fallback after any uncertain actuator.
        if (running_choice not in ("RESTART", "STOP") or
                semantic.lifecycle_proposal != running_choice or
                type(semantic.previous_physical) is not CompletePriorPreimage or
                type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
                type(source.requested_enabled) is not bool or
                _running_transaction_proposal(bound["detail"], source.requested_enabled, semantic.decision) != running_choice or
                inputs["mode"] not in (b"all", b"list") or
                bound["manifest"]["schema"] != 1 or bound.get("previous_manifest", {}).get("schema") != 1 or
                (running_voice_page is None and bound["detail"]["page"] != "strategies") or
                unchanged != _unchanged_running_restart(bound["detail"])):
            raise OriginalSourceGateRefused("S13_RUNNING_PUBLIC_CHOICE_CHANGED")
        from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _observe_idle_producer
        if _observe_idle_producer(PRODUCER_ROOT, 0) != running_idle or store.read() != bound:
            raise OriginalSourceGateRefused("S13_RUNNING_PUBLIC_IDLE_CHANGED")
        result = native_run_running_bound_apply_fd9(operation, raw_pipe, source=source, semantic=semantic,
            **({} if running_idle is None else {"idle": running_idle}))
        require_lifecycle_lock()
        if result != {**bound, "phase": "committed"} or store.read() != result:
            raise OriginalSourceGateRefused("S13_RUNNING_PUBLIC_OUTCOME_UNCERTAIN")
        return "running-committed", result, source, semantic
    if (type(semantic.previous_physical) is CompletePriorPreimage and
            _managed_names(semantic.decision, semantic.lifecycle_proposal) and
            type(source.effective) is EffectiveSnapshot and source.effective.external_ref_count == 0 and
            source.requested_enabled is True and inputs["mode"] in (b"all", b"list") and
            bound["manifest"]["schema"] == 1 and bound.get("previous_manifest", {}).get("schema") == 1 and
            bound["detail"]["page"] == "strategies" and
            bound["detail"]["base"] != bound["detail"]["candidate"] and bound["detail"]["changed_fields"]):
        # No catch/retry/fallback: an uncertain Config save belongs to the
        # original managed WAL recovery, not to another lifecycle proposal.
        result = native_run_managed_apply_fd9(operation, raw_pipe, source=source, semantic=semantic)
        require_lifecycle_lock()
        if result != {**bound, "phase": "committed"} or store.read() != result:
            raise OriginalSourceGateRefused("S10_PREPARED_DISPATCH_OUTCOME_UNCERTAIN")
        return "managed-committed", result, source, semantic
    if (type(semantic.previous_physical) is QuiescentPreimage and
            semantic.previous_physical.old_state == "first-install-empty" and
            semantic.lifecycle_proposal == "START" and source.requested_enabled is True and
            inputs["mode"] in (b"all", b"list", b"auto") and
            bound["manifest"]["schema"] == (2 if inputs["mode"] == b"auto" else 1) and
            "previous" not in bound and "previous_manifest" not in bound and
            bound["detail"]["base"] != bound["detail"]["candidate"] and
            bound["detail"]["changed_fields"]):
        result = native_run_first_enabled_apply_fd9(operation, raw_pipe,
                                                    source=source, semantic=semantic)
        expected = {**bound, "phase": "committed"}
        pins = ({"first_running_sha256", "first_pretraffic_sha256"}
                if inputs["mode"] == b"auto" else {"first_running_sha256"})
        if (type(result) is not dict or
                {k: v for k, v in result.items() if k not in pins} != expected or
                any(type(result.get(pin)) is not str or
                    not re.fullmatch(r"[a-f0-9]{64}", result[pin]) for pin in pins) or
                store.read() != result):
            raise OriginalSourceGateRefused("S10_FIRST_ENABLED_APPLY_OUTCOME_UNCERTAIN")
        return "first-enabled-committed", result, source, semantic
    if (type(semantic.previous_physical) is QuiescentPreimage and
            semantic.previous_physical.old_state == "first-install-empty" and
            semantic.lifecycle_proposal == "SAVE_ONLY" and source.requested_enabled is False and
            inputs["mode"] in (b"all", b"list") and bound["manifest"]["schema"] == 1 and
            "previous" not in bound and "previous_manifest" not in bound and
            bound["detail"]["base"] != bound["detail"]["candidate"] and
            bound["detail"]["changed_fields"]):
        result = native_run_first_disabled_apply_fd9(operation, raw_pipe,
                                                     source=source, semantic=semantic)
        if result != {**bound, "phase": "committed"} or store.read() != result:
            raise OriginalSourceGateRefused("S10_FIRST_DISABLED_APPLY_OUTCOME_UNCERTAIN")
        return "first-disabled-committed", result, source, semantic
    route = ("quiescent-executor-required" if type(semantic.previous_physical) is QuiescentPreimage
             else "lifecycle-executor-required")
    require_lifecycle_lock()
    if store.read() != bound:
        raise OriginalSourceGateRefused("S10_PREPARED_DISPATCH_WITNESS_CHANGED")
    return route, bound, source, semantic


class BoundListChoiceRefused(OriginalSourceGateRefused):
    """Unsupported proposal, emitted only before any original WAL advance."""


def _bound_list_apply_choice(old, candidate, *, config_changed: bool,
                             old_hash: str, new_hash: str, projected_hash: str | None) -> str:
    """Select exact managed or structural paths before PREPARED."""
    decision = _ordinary_effective_decision(old, candidate)
    if old[1] is not True or type(candidate[1]) is not bool:
        raise BoundListChoiceRefused("S13_LIST_APPLY_DISABLED")
    if old[0].external_ref_count or candidate[0].external_ref_count:
        raise BoundListChoiceRefused("S13_LIST_APPLY_EXTERNAL_REFERENCE")
    if candidate[1] is False and config_changed:
        return "STOP"
    if candidate[1] is not True:
        raise BoundListChoiceRefused("S13_LIST_APPLY_DISABLED")
    if (decision.kind == "NO_CHANGE" and not config_changed and
            old_hash == new_hash):
        return "NO_CHANGE"
    proposal = _running_lifecycle_proposal(True, decision)
    if proposal == "RESTART" and config_changed:
        # Target Mode and authored selector policy belong to S08d's
        # structural identity even when explicit profiles emit identical
        # runtime files. A real changed Config + independently changed
        # structural fingerprint still requires a transactional Restart.
        # Equal release hashes with alleged managed byte changes remain
        # inconsistent and must never acquire a physical permit here.
        structural_only = (old[0].structural_sha256 != candidate[0].structural_sha256 and
                           old[0].argv_sha256 == candidate[0].argv_sha256 and
                           not decision.changed_active and not decision.changed_inactive)
        if old_hash != new_hash or structural_only:
            return "RESTART"
    if (_managed_names(decision, proposal) and config_changed and
            old_hash != new_hash and projected_hash == new_hash):
        return proposal
    raise BoundListChoiceRefused("S13_LIST_APPLY_SCOPE_REQUIRED")


def _bound_list_structural_wan(detail: dict, old_work: Path, work: Path) -> None:
    """Detached pre-WAL WAN proof; no physical authority.

    Source parity and both exact seals are independently attested by the
    enclosing repeated observation. The original locked cutover gate will
    repeat the old/new WAN evidence under FD4 before any physical mutation.
    """
    from neutral_schema3_quiescent_preimage import (
        _sealed_candidate_wan, _require_candidate_wan_address)
    from neutral_schema3_saved_wan_preimage import _native_wan
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    old_wan = json.loads(_read(old_work / "release/voice-plan.json", 0, MAX_FILE))["capture"]["wan"]
    new_wan = json.loads(_read(work / "release/voice-plan.json", 0, MAX_FILE))["capture"]["wan"]
    if "general.waninterface" not in detail["changed_fields"]:
        if old_wan != new_wan:
            raise BoundListChoiceRefused("S13_LIST_APPLY_WAN_CHANGED")
        return
    if (detail["page"] != "strategies" or detail["base"] == detail["candidate"] or
            work.name != detail["id"] or _native_wan() != old_wan):
        raise BoundListChoiceRefused("S13_LIST_APPLY_WAN_CHANGED")
    resolved = _sealed_candidate_wan({"detail": detail}, parent=work.parent,
                                     owner_uid=0, config_fd=None, inert=True)
    if resolved != new_wan:
        raise BoundListChoiceRefused("S13_LIST_APPLY_WAN_CHANGED")
    _require_candidate_wan_address(resolved)
    require_lifecycle_lock()


def native_bound_list_gui_apply_fd9(operation: str, raw_pipe: bytes, *,
                                    explicit_restart: bool = False,
                                    voice_lineage_page: str | None = None) -> tuple[str, str]:
    """Select before PREPARED; execute only qualified existing transactions.

    An enabled mode-only schema1→learning candidate can reuse this detached
    observer. The physical cross-schema transaction is still fenced before
    any WAL advance until its original producer/epoch recovery qualifies.

    The native engine's documented list reread needs no new signal. Never
    claim that a packet already consumed the changed list. No fallback
    to restart or unbound Apply after an uncertain managed write.
    """
    from shared_apply_operation import (
        SharedApplyOperation, native_bound_list_running_gate, native_bound_start_preflight,
        committed_owner, committed_manifest,
    )
    from shared_apply_seal import WORK, _release_hash
    from auto_detect_destination_commit import DestinationRefused, _managed_unchanged_found_rows
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from neutral_schema3_previous_physical import (
        _running_native, _running_executable_identity, COMMON_ACTIVE,
        CHILD_EXEC, CHILD_PID, MONITOR_PID,
    )
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("S13_LIST_APPLY_NATIVE_REQUIRED")
    input_mode = decode_pipe(raw_pipe)["mode"]
    if input_mode not in (b"all", b"list", b"auto"):
        raise OriginalSourceGateRefused("S13_LIST_APPLY_NATIVE_REQUIRED")
    learning_transition = input_mode == b"auto"
    if learning_transition and (explicit_restart or voice_lineage_page is not None):
        raise BoundListChoiceRefused("S14_RUNNING_LEARNING_DETACHED_SCOPE_REQUIRED")
    if voice_lineage_page is not None and (
            voice_lineage_page not in ("strategies", "voice") or explicit_restart):
        raise OriginalSourceGateRefused("S13_RUNNING_VOICE_CHOICE_CHANGED")
    page = "strategies" if voice_lineage_page is None else voice_lineage_page
    # The Voice-aware read-only gate verifies either exact old page. Keep
    # the existing default Strategies route and managed selector unchanged.
    def old_owner():
        return (native_bound_list_running_gate() if voice_lineage_page is None else
                native_bound_list_running_gate(page="voice"))

    store = SharedApplyOperation(owner=0)
    before = old_owner()
    prior, pin = committed_owner(before), committed_manifest(before)
    if voice_lineage_page == "strategies" and prior["page"] != "voice":
        raise OriginalSourceGateRefused("S13_RUNNING_VOICE_CHOICE_CHANGED")
    if operation in (before["detail"]["id"], prior["id"], (before.get("previous") or {}).get("id")):
        raise OriginalSourceGateRefused("S13_LIST_APPLY_ID_REUSED")
    old_work, work = WORK / prior["id"], WORK / operation

    point = "OWNER"
    def observe():
        nonlocal point
        point = "OWNER"
        require_lifecycle_lock()
        if store.read() != before:
            raise OriginalSourceGateRefused("S13_LIST_APPLY_OWNER_CHANGED")
        plan_raw = _read(work / "plan.json", 0, MAX_FILE)
        plan_data = json.loads(plan_raw)
        if (type(plan_data) is not dict or plan_data.get("page") != page or
                plan_data.get("result") != "prepared" or
                plan_data.get("dependencies") != prior["candidate"] or
                (page == "voice" and ("found_intent" in plan_data or "found_batch" in plan_data))):
            raise OriginalSourceGateRefused("S13_LIST_APPLY_PLAN_REQUIRED")
        try:
            _managed_unchanged_found_rows(plan_data)
        except DestinationRefused as exc:
            # This is still detached/pre-PREPARED. The real source-change
            # path is not a managed-list-only operation.
            raise BoundListChoiceRefused("S13_LIST_APPLY_FOUND_WRITE_REQUIRED") from exc
        point = "CONFIG"
        config = _native_preflight(operation, page)
        detail = {"id": operation, "page": page, "base": prior["candidate"],
                  "candidate": config["candidate"], "changed_fields": plan_data["changed_fields"]}
        if config["enabled"] not in ("0", "1"):
            raise OriginalSourceGateRefused("S13_LIST_APPLY_CONFIG_DELTA_INVALID")
        enabled = config["enabled"] == "1"
        _qualified_config(config, detail, enabled)
        if ((detail["base"] == detail["candidate"]) != (not detail["changed_fields"])):
            raise OriginalSourceGateRefused("S13_LIST_APPLY_CONFIG_DELTA_INVALID")
        point = "ENGINE"
        engine = _s10_native_bound_engine_readback()
        point = "SOURCE"
        if learning_transition:
            # The exact candidate digest is supplied by the sole native PHP
            # preflight. Reuse the same source/map/seal checks as first Auto.
            if (not enabled or detail["changed_fields"] != ["hostlist.mode"] or
                    pin.get("schema") != 1 or prior["page"] != "strategies"):
                raise BoundListChoiceRefused("S14_RUNNING_LEARNING_DETACHED_SCOPE_REQUIRED")
            source = native_original_bound_effective_fd9(operation, raw_pipe, detail["candidate"])
            if (source.mode != "auto" or source.requested_enabled is not True or
                    source.native_candidate_sha256 != detail["candidate"] or
                    type(source.native) is not NativeParity or source.native.mode != "auto" or
                    not 0 < source.native.learning_native_count <= 255 or
                    type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count):
                raise BoundListChoiceRefused("S14_RUNNING_LEARNING_DETACHED_SCOPE_REQUIRED")
        else:
            source = native_original_bound_effective_fd9(operation, raw_pipe)
            if source.mode not in ("all", "list") or source.requested_enabled is not enabled:
                raise OriginalSourceGateRefused("S13_LIST_APPLY_SOURCE_REQUIRED")
        point = "PRIOR"
        old = _read_pinned_effective(detail=prior, binding=pin, parent=WORK,
            sources=Path(__file__).parent, owner_uid=0, engine_version=engine["engine_version"])
        candidate = (source.effective, source.requested_enabled)
        point = "SEAL"
        old_seal, new_seal = verify_seal(old_work, owner=0), verify_seal(work, owner=0)
        if (hashlib.sha256(plan_raw).hexdigest() != new_seal["sha256"]["plan.json"] or
                hashlib.sha256(_read(work / "bundle-seal.json", 0, 1024)).hexdigest() !=
                source.original_seal_sha256):
            raise OriginalSourceGateRefused("S13_LIST_APPLY_SEAL_CHANGED")
        old_hash, new_hash = old_seal["sha256"]["release"], new_seal["sha256"]["release"]
        point = "CHOICE"
        decision = _ordinary_effective_decision(old, candidate)
        projected = None
        rows = ()
        names = _managed_names(decision, _running_lifecycle_proposal(enabled, decision))
        if names:
            rows = _managed_change_preimages(old[0], candidate[0], decision,
                previous_release=old_work / "release", candidate_release=work / "release",
                active=COMMON_ACTIVE, owner_uid=0)
            if tuple(row[0] for row in rows) != names:
                raise OriginalSourceGateRefused("S13_LIST_APPLY_CAS_REQUIRED")
            projected = _release_hash(old_work / "release", 0,
                replacements=tuple(("managed/" + name, former, wanted) for name, former, wanted, *_ in rows))
        choice = _bound_list_apply_choice(old, candidate,
            config_changed=bool(detail["changed_fields"]), old_hash=old_hash,
            new_hash=new_hash, projected_hash=projected)
        if learning_transition and (choice != "RESTART" or decision.kind != "RESTART_REQUIRED"):
            raise BoundListChoiceRefused("S14_RUNNING_LEARNING_DETACHED_SCOPE_REQUIRED")
        if explicit_restart:
            if choice != "NO_CHANGE":
                raise BoundListChoiceRefused("S13_UNCHANGED_RESTART_NOT_UNCHANGED")
            choice = "RESTART"
        if voice_lineage_page is not None and not _voice_lineage_structural_scope(
                {"detail": detail, "previous": prior}, page, choice, enabled):
            raise BoundListChoiceRefused("S13_RUNNING_VOICE_CHOICE_CHANGED")
        point = "WAN"
        idle = None
        if choice in ("RESTART", "STOP"):
            # No WAL or actuator authority until original producer and
            # independently resolved old/new WAN scope qualify.
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _observe_idle_producer
            from shared_apply_operation import _running_idle_producer_digest
            try:
                idle = _observe_idle_producer(PRODUCER_ROOT, 0)
                if idle is not None:
                    _running_idle_producer_digest(idle)
                if enabled:
                    _bound_list_structural_wan(detail, old_work, work)
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
                raise BoundListChoiceRefused("S13_LIST_APPLY_STRUCTURAL_PREIMAGE_REQUIRED") from exc
        point = "PROCESS"
        running = _running_native(old_work / "release", owner_uid=0,
                                  child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
        executable = _running_executable_identity(
            running.pid, engine["engine_sha256"], executable=Path(CHILD_EXEC), runner=subprocess.run)
        point = "RECHECK"
        if (old_owner() != before or
                verify_seal(work, owner=0) != new_seal or
                store.read() != before or _s10_native_bound_engine_readback() != engine):
            raise OriginalSourceGateRefused("S13_LIST_APPLY_PREIMAGE_CHANGED")
        return choice, detail, source, decision, rows, running, executable, engine, idle

    try:
        first = observe()
        if observe() != first:
            raise OriginalSourceGateRefused("S13_LIST_APPLY_PREIMAGE_RACED")
    except BoundListChoiceRefused:
        raise
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError) as exc:
        # Fixed stage only: no user inputs, paths, argv or raw exception.
        if (type(exc) is OriginalSourceGateRefused and
                str(exc) == "ORIGINAL_CONFIG_SOURCE_DRIFT"):
            point = "SOURCE_DRIFT"
        raise OriginalSourceGateRefused("S13_LIST_PRECHECK_" + point) from None
    choice, detail, source, decision, _, running, executable, engine, idle = first
    if learning_transition:
        # A fully observed detached candidate is NOT a cutover permit. Keep
        # the known old terminal WAL; this is an ordinary preflight refusal,
        # not an uncertain committed outcome and never a legacy fallback.
        raise BoundListChoiceRefused("S14_RUNNING_LEARNING_CUTOVER_REQUIRED")
    if choice == "NO_CHANGE":
        return choice, prior["id"]
    # All actual writes remain in the original S10 owner. A failure from
    # here retains the original PREPARED/managed recovery evidence.
    store.advance("prepared", detail)
    structural = choice in ("RESTART", "STOP")
    if structural:
        route, result, actual, semantic = native_coordinate_original_prepared_fd9(
            operation, raw_pipe, running_choice="RESTART_UNCHANGED" if explicit_restart else choice,
            **({} if voice_lineage_page is None else {"running_voice_page": page}),
            **({} if idle is None else {"running_idle": idle}))
    else:
        route, result, actual, semantic = native_coordinate_original_prepared_fd9(operation, raw_pipe)
    require_lifecycle_lock()
    if (route != ("running-committed" if structural else "managed-committed") or
            actual != source or semantic.decision != decision or
            semantic.lifecycle_proposal != choice or
            result.get("phase") != "committed" or result.get("detail") != detail or
            result.get("previous") != prior or result.get("manifest", {}).get("schema") != 1 or
            store.read() != result or _s10_native_bound_engine_readback() != engine):
        raise OriginalSourceGateRefused("S13_LIST_APPLY_OUTCOME_UNCERTAIN")
    if choice == "STOP":
        if native_bound_start_preflight(operation, "strategies", _inert_stop_only=True) != "stopped":
            raise OriginalSourceGateRefused("S13_LIST_APPLY_STOP_UNVERIFIED")
    else:
        if native_bound_start_preflight(operation, page) != "running":
            raise OriginalSourceGateRefused("S13_LIST_APPLY_RUNNING_UNVERIFIED")
        current = _running_native(work / "release", owner_uid=0,
            child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
        current_executable = _running_executable_identity(current.pid, engine["engine_sha256"],
            executable=Path(CHILD_EXEC), runner=subprocess.run)
        if (current_executable != executable or
                (choice == "RESTART" and (current.pid == running.pid or current.monitor_pid == running.monitor_pid)) or
                (not structural and current != running)):
            raise OriginalSourceGateRefused("S13_LIST_APPLY_PROCESS_CHANGED")
    if store.read() != result or _s10_native_bound_engine_readback() != engine:
        raise OriginalSourceGateRefused("S13_LIST_APPLY_OUTCOME_UNCERTAIN")
    if structural:
        from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _observe_idle_producer
        if _observe_idle_producer(PRODUCER_ROOT, 0) != idle or store.read() != result:
            raise OriginalSourceGateRefused("S13_RUNNING_PUBLIC_IDLE_CHANGED")
    return choice, operation


def native_prepare_inert_remove_trial_fd9(operation: str, raw_pipe: bytes) -> tuple:
    """Private Remove PREPARED bind; no physical action or Config save.

    Unlike unchanged public Apply, Remove must stage a fresh sealed owner
    after quarantine. The resource journal identifies the exact trial, but
    only the existing common WAL and original root binder own the runtime.
    Do not call this until the parent has STOPPED the original service.
    """
    from shared_apply_operation import (
        SharedApplyOperation, committed_owner, committed_manifest,
        native_bound_list_stopped_gate, native_bound_inert_saved_state,
        native_pin_remove_trial, native_remove_prepared_trial)
    from shared_apply_seal import WORK
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _attest_managed_unchanged_found_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1"):
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_NATIVE_REQUIRED")
    require_lifecycle_lock()
    if decode_pipe(raw_pipe)["mode"] not in (b"all", b"list"):
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_MODE_REQUIRED")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_quarantined_remove_trial
    def resources():
        return attest_quarantined_remove_trial(
            Path("/usr/local/etc/zapret2"), Path("/var/db/zapret2-restyle/extra-resources"))
    store = SharedApplyOperation(owner=0)
    before = native_bound_list_stopped_gate()
    prior, pin = committed_owner(before), committed_manifest(before)
    if (before["phase"] != "committed" or prior["page"] != "strategies" or
            pin["schema"] != 1 or operation in (
                prior["id"], (before.get("previous") or {}).get("id")) or
            native_bound_inert_saved_state(prior["id"], "strategies") != "on-stopped"):
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_STOPPED_OWNER_REQUIRED")
    old = {key:prior[key] for key in ("id", "page", "candidate")}
    detail = {"id":operation, "page":"strategies", "base":prior["candidate"],
              "candidate":prior["candidate"], "changed_fields":[]}
    initial_resources = resources()
    if (initial_resources["owner"] != old or
            "trial_binding" in initial_resources["journal"]):
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_RESOURCE_OWNER_REQUIRED")
    work = WORK / operation

    def observe(expected_resources):
        require_lifecycle_lock()
        if (store.read() != before or resources() != expected_resources or
                native_bound_list_stopped_gate() != before or
                native_bound_inert_saved_state(prior["id"], "strategies") != "on-stopped"):
            raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_PREDECESSOR_CHANGED")
        plan_raw = _read(work / "plan.json", 0, MAX_FILE)
        plan = json.loads(plan_raw)
        if (type(plan) is not dict or plan.get("page") != "strategies" or
                plan.get("result") != "prepared" or plan.get("dependencies") != detail["base"] or
                plan.get("changed_fields") != [] or {"found_intent", "found_batch"} & plan.keys()):
            raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_PLAN_REQUIRED")
        config = _native_preflight(operation, "strategies")
        _qualified_config(config, detail, True)
        source = native_original_bound_effective_fd9(operation, raw_pipe)
        seal = verify_seal(work, owner=0)
        if (type(source) is not SourceGateReceipt or source.generation != operation or
                source.mode not in ("all", "list") or
                source.mode != decode_pipe(raw_pipe)["mode"].decode("ascii") or
                source.requested_enabled is not True or source.authorization != "NONE" or
                source.physical_transition_allowed or type(source.effective) is not EffectiveSnapshot or
                source.effective.external_ref_count != 0 or
                hashlib.sha256(plan_raw).hexdigest() != seal["sha256"]["plan.json"] or
                hashlib.sha256(_read(work / "bundle-seal.json", 0, 1024)).hexdigest() !=
                source.original_seal_sha256):
            raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_SOURCE_REQUIRED")
        with exclusive_destination_lock(AUTO_LOCK, 0):
            _attest_managed_unchanged_found_locked(work, seal, 0)
        if (verify_seal(work, owner=0) != seal or resources() != expected_resources or
                store.read() != before):
            raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_PREIMAGE_CHANGED")
        return source, seal, config

    first = observe(initial_resources)
    if observe(initial_resources) != first:
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_PREIMAGE_RACED")
    source = first[0]
    # First durable resource correlation, then the original common writer.
    # A cut between these writes retains the old owner, never replay the pin.
    native_pin_remove_trial(operation)
    trial = {"owner":{key:detail[key] for key in ("id", "page", "candidate")},
             "seal_sha256":source.original_seal_sha256}
    pinned = {**initial_resources, "journal": {
        **initial_resources["journal"], "trial_binding":trial}}
    if observe(pinned) != first:
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_PIN_CHANGED")
    prepared = store.advance("prepared", detail)
    expected = {"schema":before["schema"], "phase":"prepared", "detail":detail,
                "previous":prior, "previous_manifest":pin}
    if prepared != expected or store.read() != expected or resources() != pinned:
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_OUTCOME_UNCERTAIN")
    bound_source, _ = native_bind_original_prepared_fd9(operation, raw_pipe)
    bound = store.read()
    proof = native_remove_prepared_trial()
    if (type(bound) is not dict or {k:v for k,v in bound.items() if k != "manifest"} != expected or
            bound.get("manifest", {}).get("schema") != 1 or
            bound["manifest"]["seal_sha256"] != trial["seal_sha256"] or
            bound_source != source or resources() != pinned or
            proof != {"id":operation, "phase":"prepared", "old":old}):
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_BIND_CHANGED")
    semantic = native_plan_original_prepared_fd9(bound_source)
    physical = semantic.previous_physical if type(semantic) is OriginalSemanticReceipt else None
    if (type(physical) is not QuiescentPreimage or physical.old_state != "committed-stopped" or
            physical.previous_generation != prior["id"] or physical.generation != operation or
            physical.root_sha256 != bound["manifest"]["root_sha256"] or
            physical.config_base_sha256 != detail["base"] or physical.config_candidate_sha256 != detail["candidate"] or
            physical.retirement_state not in ("inert-no-producer-data", "inert-idle-producer") or
            not physical.verified_wan_device or
            semantic.generation != operation or semantic.previous_generation != prior["id"] or
            semantic.candidate_root_sha256 != bound["manifest"]["root_sha256"] or
            semantic.previous_root_sha256 != pin["root_sha256"] or semantic.lifecycle_proposal != "START" or
            semantic.authorization != "NONE" or semantic.physical_transition_allowed or semantic.promotion_allowed or
            semantic.final_original_fd9_reattest_required is not True or
            store.read() != bound or resources() != pinned or
            native_remove_prepared_trial() != proof or
            native_plan_original_prepared_fd9(bound_source) != semantic):
        raise OriginalSourceGateRefused("S13_REMOVE_PREPARED_QUIESCENT_REQUIRED")
    # Retain this actual PREPARED and semantic receipt. No caller may treat
    # either as a physical permit; the joined coordinator must reattest.
    return bound, bound_source, semantic


def native_begin_inert_remove_activation_fd9(operation: str, raw_pipe: bytes) -> tuple:
    """Original bound PREPARED -> ACTIVATING; retain exact in-flight proof.

    No native process or IPFW mutation here. Only the original joined
    executor under FD4 may use the resulting preimage, never generic Start.
    """
    from shared_apply_operation import SharedApplyOperation, native_attest_inert_remove_pending, _stopped_idle_producer_digest
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    bound, source, semantic = native_prepare_inert_remove_trial_fd9(operation, raw_pipe)
    store = SharedApplyOperation(owner=0)
    if store.read() != bound:
        raise OriginalSourceGateRefused("S13_REMOVE_ACTIVATING_OWNER_CHANGED")
    resource = native_attest_inert_remove_pending(bound)
    idle = semantic.previous_physical.idle_producer
    activating, physical = native_begin_quiescent_bound_promotion_fd9(
        operation, raw_pipe, stopped=True, stopped_remove=True,
        **({} if idle is None else {"stopped_idle":idle}))
    marker = {"enabled":True, "remove_trial_sha256":resource}
    if idle is not None:
        marker["idle_producer_sha256"] = _stopped_idle_producer_digest(idle)
    if (physical != semantic.previous_physical or
            activating != {**bound, "phase":"activating", "stopped_predecessor":marker} or
            store.read() != activating or native_attest_inert_remove_pending(activating) != resource):
        raise OriginalSourceGateRefused("S13_REMOVE_ACTIVATING_OUTCOME_UNCERTAIN")
    return activating, source, physical


def native_run_inert_remove_trial_fd9(operation: str, raw_pipe: bytes) -> dict:
    """One real joined trial; Config unchanged, resource commit still pending.

    Private in-flight entry, NOT a restart/recovery or public dispatch.
    A failure or lost receipt never replays the actuator.
    """
    from shared_apply_operation import (SharedApplyOperation, native_attest_inert_remove_pending,
        native_remove_rollback_pair, native_bound_inert_saved_state)
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    engine = _s10_native_bound_engine_readback()
    activating, source, physical = native_begin_inert_remove_activation_fd9(operation, raw_pipe)
    store = SharedApplyOperation(owner=0)
    pin = activating["stopped_predecessor"]["remove_trial_sha256"]
    if (store.read() != activating or native_attest_inert_remove_pending(activating) != pin or
            _s10_native_bound_engine_readback() != engine):
        raise OriginalSourceGateRefused("S13_REMOVE_HANDOFF_PREIMAGE_CHANGED")
    reply = _join_original_stopped_bound_php_fd9(activating, physical)
    expected = {k:v for k,v in activating.items() if k != "stopped_predecessor"}
    expected["phase"] = "committed"
    receipt = {"result":"unchanged", "saved":False, "applied":False,
               "snapshot":expected["detail"]["candidate"], "change_count":0}
    require_lifecycle_lock()
    if reply.returncode != 0:
        raise OriginalSourceGateRefused(_stopped_php_refusal_code(reply.stderr, store.read()))
    try:
        if (not 0 < len(reply.stdout) <= 4096 or
                _managed_handoff_json(json.loads(reply.stdout)) != _managed_handoff_json(receipt) or
                store.read() != expected):
            raise OriginalSourceGateRefused("S13_REMOVE_HANDOFF_OUTCOME_UNCERTAIN")
    except (ValueError, TypeError, KeyError) as exc:
        raise OriginalSourceGateRefused("S13_REMOVE_HANDOFF_OUTCOME_UNCERTAIN") from exc
    # The common WAL now owns the exact new service, not the resource commit.
    # The resource parent must still prove its pinned candidate and quarantine.
    old = {key:expected["previous"][key] for key in ("id", "page", "candidate")}
    if (native_remove_rollback_pair() != {"state":"trial","old":old,"trial":operation} or
            native_bound_inert_saved_state(operation, "strategies") != "on-running" or
            _s10_native_bound_engine_readback() != engine or store.read() != expected):
        raise OriginalSourceGateRefused("S13_REMOVE_HANDOFF_RUNTIME_UNVERIFIED")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_quarantined_remove_trial
    resources = attest_quarantined_remove_trial(
        Path("/usr/local/etc/zapret2"), Path("/var/db/zapret2-restyle/extra-resources"))
    digest = hashlib.sha256(json.dumps(resources, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
    if digest != pin or store.read() != expected:
        raise OriginalSourceGateRefused("S13_REMOVE_HANDOFF_RESOURCE_CHANGED")
    return expected


def native_resume_inert_remove_prepared_fd9(operation: str) -> dict:
    """Complete only the immutable PREPARED binding, then return to rollback.

    No new trial, no forward phase, no signal, no Config save. A complete
    sibling may be reattested by the existing root writer. The existing
    incomplete-pending-root refusal remains in force.
    """
    from shared_apply_operation import SharedApplyOperation, native_attest_inert_remove_rollback
    from neutral_root_stage import _verify_original_pinned_root, _original_plan_matches
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from neutral_schema3_quiescent_preimage import (
        _zero_processes, _empty_kernel, _cold_recovery_trees, _reject_cold_recovery_residue,
        _observe_idle_producer, _present, CHILD_PID, MONITOR_PID, DAEMON_PID,
        PRODUCER_ROOT, EPOCH_ROOT)
    from neutral_schema3_previous_physical import _full_prior_tree
    from auto_detect_minute import inspect_inert_release
    from auto_detect_destination_commit import (
        exclusive_destination_lock, _attest_managed_unchanged_found_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation)):
        raise OriginalSourceGateRefused("S13_REMOVE_RESUME_NATIVE_REQUIRED")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    resource = _attest_unbound_remove_prepared(before)
    detail, prior = before["detail"], before["previous"]
    if detail["id"] != operation:
        raise OriginalSourceGateRefused("S13_REMOVE_RESUME_OWNER_REQUIRED")
    old, new = WORK / prior["id"], WORK / operation
    old_pin = before["previous_manifest"]
    trial_seal = resource["resource"]["journal"]["trial_binding"]["seal_sha256"]

    def observe(record):
        require_lifecycle_lock()
        if store.read() != record or native_attest_inert_remove_rollback(record) != resource:
            raise OriginalSourceGateRefused("S13_REMOVE_RESUME_RESOURCE_CHANGED")
        old_root = json.loads(_verify_original_pinned_root(
            detail=prior, binding=old_pin, parent=WORK, owner_uid=0))
        mode = old_root["service"]["target_mode"]
        if mode not in ("all", "list") or old_root["service"]["enabled"] is not True:
            raise OriginalSourceGateRefused("S13_REMOVE_RESUME_MODE_REQUIRED")
        if "manifest" in record:
            new_root = json.loads(_verify_original_pinned_root(
                detail=detail, binding=record["manifest"], parent=WORK, owner_uid=0))
            if (new_root["service"]["target_mode"] != mode or
                    new_root["service"]["enabled"] is not True):
                raise OriginalSourceGateRefused("S13_REMOVE_RESUME_MODE_CHANGED")
        seals = tuple(verify_seal(work, owner=0) for work in (old, new))
        for item, work in ((prior, old), (detail, new)):
            if (not _original_plan_matches(parent=WORK, generation=item["id"],
                        journal={"detail": item}, owner_uid=0) or
                    inspect_inert_release(work / "release", owner_uid=0) != "inactive" or
                    _present(EPOCH_ROOT / item["id"])):
                raise OriginalSourceGateRefused("S13_REMOVE_RESUME_SOURCE_CHANGED")
        old_hash, new_hash = (seal["sha256"]["release"] for seal in seals)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        name = COMMON_ACTIVE.name
        if (any(item.name.startswith((f".{name}.stage.", f".{name}.old.", f"{name}.rollback-old."))
                for item in COMMON_ACTIVE.parent.iterdir()) or
                _present(COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{operation}-aborted-stage") or
                _cold_recovery_trees(COMMON_ACTIVE, operation, old_hash, new_hash,
                    phase="prepared", restored=False, owner_uid=0) != (old_hash, None, None, None) or
                _full_prior_tree(old, COMMON_ACTIVE, 0) != old_hash):
            raise OriginalSourceGateRefused("S13_REMOVE_RESUME_PRISTINE_REQUIRED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        kernel = tuple(_empty_kernel(work / "release") for work in (old, new))
        idle = _observe_idle_producer(PRODUCER_ROOT, 0)
        config = _qualified_config(_native_preflight(operation, "strategies"), detail, True)
        with exclusive_destination_lock(AUTO_LOCK, 0):
            _attest_managed_unchanged_found_locked(new, seals[1], 0)
        xml = _read(new / "candidate.xml", 0, MAX_XML)
        if (hashlib.sha256(xml).hexdigest() != seals[1]["sha256"]["candidate.xml"] or
                store.read() != record or native_attest_inert_remove_rollback(record) != resource):
            raise OriginalSourceGateRefused("S13_REMOVE_RESUME_PREIMAGE_CHANGED")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        return mode, seals, kernel, idle, config, xml

    first = observe(before)
    raw = _resume_saved_start_frame(first[-1])
    if decode_pipe(raw)["mode"] != first[0].encode("ascii") or observe(before) != first:
        raise OriginalSourceGateRefused("S13_REMOVE_RESUME_FRAME_CHANGED")
    native_bind_original_prepared_fd9(operation, raw, resume_staged=True)
    bound = store.read()
    if (type(bound) is not dict or {k:v for k,v in bound.items() if k != "manifest"} != before or
            bound.get("manifest", {}).get("schema") != 1 or
            bound["manifest"]["seal_sha256"] != trial_seal or observe(bound) != first):
        raise OriginalSourceGateRefused("S13_REMOVE_RESUME_BOUND_CHANGED")
    return bound


def native_run_auto_remove_sealed_fd9(operation: str) -> dict:
    """Private joined forward trial; no public Remove admission yet.

    Original detached saved-Config source -> resource pin/WAL PREPARED ->
    original S10 -> inherited P2a/PHP Config -> original S11 actuator.
    Never retry a selected trial, complete the resource commit or use a
    generic Start if any exact proof is lost.
    """
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_schema3_quiescent_preimage import (_run_bound_restore_joined,
        PRODUCER_ROOT, EPOCH_ROOT)
    from shared_apply_operation import (SharedApplyOperation, native_remove_trial_context,
        native_bound_auto_remove_record_prepared, native_attest_auto_remove_pending,
        native_bound_start_preflight, DEFAULT_ROOT)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") == "1"):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_SCOPE")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    old = native_remove_trial_context()
    if (store.root != DEFAULT_ROOT or store.owner != 0 or type(before) is not dict or
            before.get("phase") != "committed" or before.get("manifest",{}).get("schema") != 2 or
            old["page"] != "strategies" or any(before["detail"][k] != v for k,v in old.items()) or
            operation in (old["id"],before.get("previous",{}).get("id"))):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_OWNER")
    work = WORK / operation
    seal = verify_seal(work,owner=0)
    xml = _read(work/"candidate.xml",0,MAX_XML)
    raw = _resume_saved_start_frame(xml)
    if (seal["id"] != operation or seal["sha256"]["candidate.xml"] != hashlib.sha256(xml).hexdigest() or
            decode_pipe(raw)["mode"] != b"auto" or verify_seal(work,owner=0) != seal or
            _read(work/"candidate.xml",0,MAX_XML) != xml or store.read() != before or
            native_remove_trial_context() != old):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_FRAME_CHANGED")
    prepared = native_bound_auto_remove_record_prepared(operation)
    if (store.read() != prepared or prepared["phase"] != "prepared" or
            prepared["detail"]["id"] != operation or prepared["previous"] != before["detail"] or
            prepared["previous_manifest"] != before["manifest"] or "manifest" in prepared):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_PREPARED_CHANGED")
    witness = native_attest_auto_remove_pending(prepared,phase="prepared")
    native_bind_auto_remove_prepared_fd9(operation,raw)
    bound = store.read()
    if (type(bound) is not dict or {k:v for k,v in bound.items() if k!="manifest"} != prepared or
            bound.get("manifest",{}).get("schema") != 2 or
            native_attest_auto_remove_pending(bound,phase="prepared") != witness or
            store.read() != bound):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_BIND_CHANGED")
    queue, receipts = _original_epoch_queue()
    if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_QUEUE")
    expected = {**bound,"phase":"committed"}
    with queue.exclusive(existing_only=True):
        # The parent's acquired P2a OFD need not have descriptor number 3.
        # Original PHP verifies that exact descriptor and maps the same OFD
        # to its locked child's fixed FD3, alongside Config FD4 and FD9.
        fd = queue.locked_fd
        if type(fd) is not int or not 3 <= fd <= 1024 or fd == 9:
            raise OriginalSourceGateRefused("S13_REMOVE_TRIAL_QUEUE_FD")
        if (store.read() != bound or
                native_attest_auto_remove_pending(bound,phase="prepared") != witness):
            raise OriginalSourceGateRefused("S13_REMOVE_TRIAL_PREJOIN_CHANGED")
        reply = _run_bound_restore_joined(("/usr/local/bin/php",
            "/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php",
            "auto-remove-trial-join",operation,"strategies",f"--queue-fd={fd}"),
            pass_fds=(9,fd),budget=180,capture_output=True)
        if (reply.returncode != 0 or reply.stdout !=
                (json.dumps({"result":"auto-remove-trial-committed","id":operation},separators=(",",":"))+"\n").encode() or
                store.read() != expected or native_attest_auto_remove_pending(expected,phase="committed") != witness):
            raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_JOIN_UNCERTAIN")
    # Start observer may acquire P2a itself. Never call it while holding P2a.
    require_lifecycle_lock()
    if (native_bound_start_preflight(operation,"strategies") != "running" or
            store.read() != expected or native_attest_auto_remove_pending(expected,phase="committed") != witness or
            verify_seal(work,owner=0) != seal or store.read() != expected):
        raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_TERMINAL_CHANGED")
    return expected


def native_run_inert_remove_sealed_fd9(operation: str) -> dict:
    """Recreate the exact original shell frame from the sealed candidate.

    The detached builder runs in a shell subshell. Do not reuse its lost
    shell variables or load the active (old) template. No new Config parser,
    writer, owner or physical actuator is introduced.
    """
    from shared_apply_operation import SharedApplyOperation, native_remove_trial_context
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") == "1"):
        raise OriginalSourceGateRefused("S13_REMOVE_SEALED_ENTRY_SCOPE")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    old = native_remove_trial_context()
    if (type(before) is not dict or before.get("phase") != "committed" or
            before.get("manifest", {}).get("schema") != 1 or old["page"] != "strategies" or
            any(before["detail"][k] != v for k,v in old.items()) or operation == old["id"]):
        raise OriginalSourceGateRefused("S13_REMOVE_SEALED_OWNER_SCOPE")
    work = WORK / operation
    seal = verify_seal(work, owner=0)
    xml = _read(work / "candidate.xml", 0, MAX_XML)
    if (seal["id"] != operation or
            seal["sha256"]["candidate.xml"] != hashlib.sha256(xml).hexdigest()):
        raise OriginalSourceGateRefused("S13_REMOVE_SEALED_XML_SCOPE")
    raw = _resume_saved_start_frame(xml)
    if (decode_pipe(raw)["mode"] not in (b"all", b"list") or
            verify_seal(work, owner=0) != seal or
            _read(work / "candidate.xml", 0, MAX_XML) != xml or
            store.read() != before or native_remove_trial_context() != old):
        raise OriginalSourceGateRefused("S13_REMOVE_SEALED_FRAME_CHANGED")
    return native_run_inert_remove_trial_fd9(operation, raw)


def native_bound_list_stopped_gui_fd9(operation: str, raw_pipe: bytes, *,
                                      retired_disable: bool = False,
                                      retired_enable: bool = False) -> tuple[str, str]:
    """Original STOPPED Apply: unchanged owner or a real quiescent transaction.

    An unchanged START is only a private selection. A changed START is
    already physically running and committed: never dispatch saved Start again.
    """
    from shared_apply_operation import (SharedApplyOperation, native_bound_list_stopped_gate,
        native_bound_inert_saved_state, committed_owner, committed_manifest,
        native_bound_stopped_gui_gate, restored_retired_found_owner)
    from shared_apply_seal import WORK, _release_hash
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from auto_detect_destination_commit import (
        DestinationRefused, exclusive_destination_lock, _attest_managed_unchanged_found_locked)
    from auto_detect_gui_hostlist import AUTO_LOCK
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            decode_pipe(raw_pipe)["mode"] not in (b"all", b"list")):
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_NATIVE_REQUIRED")
    if (type(retired_disable) is not bool or type(retired_enable) is not bool or
            (retired_disable and retired_enable)):
        raise OriginalSourceGateRefused("S13_STOPPED_RETIRED_SCOPE_INVALID")
    retired = retired_disable or retired_enable
    store = SharedApplyOperation(owner=0)
    def old_owner():
        if not retired:
            return native_bound_list_stopped_gate()
        original = store.read()
        if (type(original) is not dict or
                (original.get("phase") != "committed" and not restored_retired_found_owner(original)) or
                (committed_manifest(original) or {}).get("schema") != 2 or
                native_bound_stopped_gui_gate() != 2 or store.read() != original):
            raise BoundListChoiceRefused("S13_STOPPED_RETIRED_OWNER_REQUIRED")
        return original
    before = old_owner()
    prior, pin = committed_owner(before), committed_manifest(before)
    if operation in (before["detail"]["id"], prior["id"], (before.get("previous") or {}).get("id")):
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_ID_REUSED")
    work, old_work = WORK / operation, WORK / prior["id"]

    def observe():
        require_lifecycle_lock()
        if store.read() != before:
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_OWNER_CHANGED")
        plan_raw = _read(work / "plan.json", 0, MAX_FILE)
        plan = json.loads(plan_raw)
        if (type(plan) is not dict or plan.get("page") != "strategies" or
                plan.get("result") != "prepared" or plan.get("dependencies") != prior["candidate"]):
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_PLAN_REQUIRED")
        config = _native_preflight(operation, "strategies")
        if config["enabled"] not in ("0", "1"):
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_CONFIG_REQUIRED")
        enabled = config["enabled"] == "1"
        if retired and (enabled is not retired_enable or "found_intent" in plan or
                "found_batch" in plan or
                not _retired_stopped_fields(enabled, plan.get("changed_fields"))):
            raise BoundListChoiceRefused("S13_STOPPED_RETIRED_PLAN_REQUIRED")
        detail = {"id":operation,"page":"strategies","base":prior["candidate"],
                  "candidate":config["candidate"],"changed_fields":plan["changed_fields"]}
        _qualified_config(config, detail, enabled)
        engine = _s10_native_bound_engine_readback()
        source = native_original_bound_effective_fd9(operation, raw_pipe)
        if (source.mode not in ("all", "list") or source.requested_enabled is not enabled or
                type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0):
            raise BoundListChoiceRefused("S13_STOPPED_APPLY_SOURCE_SCOPE")
        old = _read_pinned_effective(detail=prior, binding=pin, parent=WORK,
            sources=Path(__file__).parent, owner_uid=0, engine_version=engine["engine_version"])
        seal, old_seal = verify_seal(work, owner=0), verify_seal(old_work, owner=0)
        if (hashlib.sha256(plan_raw).hexdigest() != seal["sha256"]["plan.json"] or
                hashlib.sha256(_read(work / "bundle-seal.json", 0, 1024)).hexdigest() !=
                source.original_seal_sha256):
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_SEAL_CHANGED")
        try:
            with exclusive_destination_lock(AUTO_LOCK, 0):
                _attest_managed_unchanged_found_locked(work, seal, 0)
        except DestinationRefused as exc:
            raise BoundListChoiceRefused("S13_STOPPED_APPLY_FOUND_WRITE_REQUIRED") from exc
        state = "on-stopped" if retired else native_bound_inert_saved_state(prior["id"], "strategies")
        if (state not in ("on-stopped","off-stopped") or
                (state == "on-stopped") is not old[1]):
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_PREDECESSOR_CHANGED")
        changed = detail["base"] != detail["candidate"]
        if changed != bool(detail["changed_fields"]):
            raise BoundListChoiceRefused("S13_STOPPED_APPLY_CONFIG_DELTA_INVALID")
        decision = _ordinary_effective_decision(old, (source.effective, enabled))
        if _release_hash(old_work / "release", 0) != old_seal["sha256"]["release"]:
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_OLD_RELEASE_CHANGED")
        idle = retired_ready = None
        if retired and not changed:
            raise BoundListChoiceRefused("S13_STOPPED_RETIRED_DELTA_REQUIRED")
        if not changed:
            if (old[1] is not enabled or decision.kind != "NO_CHANGE" or
                    seal["sha256"]["release"] != old_seal["sha256"]["release"]):
                raise BoundListChoiceRefused("S13_STOPPED_APPLY_UNCHANGED_TREE_MISMATCH")
        else:
            # Only exact inert schema1 All/List, no foreign references,
            # existing absent/idle producer and resolved WAN for ON.
            # Observe before PREPARED, and compare the identical rows through
            # the semantic gate, durable ACTIVATING and borrowed P2a in PHP.
            from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _observe_idle_producer
            from shared_apply_operation import _stopped_idle_producer_digest
            from voice_ipfw_adapter import shared_release_manifest
            try:
                idle = _observe_idle_producer(PRODUCER_ROOT, 0)
                if idle is not None:
                    _stopped_idle_producer_digest(idle)
                if retired:
                    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _retired_ready_digest
                    if idle is None:
                        raise BoundListChoiceRefused("S13_STOPPED_RETIRED_IDLE_REQUIRED")
                    retired_ready = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
                if old[0].external_ref_count or any(
                        (m["rule_base"], m["rule_max"]) != (19000, 19099)
                        for m in (shared_release_manifest(old_work / "release"),
                                  shared_release_manifest(work / "release"))):
                    raise BoundListChoiceRefused("S13_STOPPED_APPLY_PHYSICAL_SCOPE")
                if enabled:
                    from neutral_schema3_saved_wan_preimage import _native_wan
                    capture = json.loads(_read(work / "release/voice-plan.json", 0, MAX_FILE))["capture"]
                    if "general.waninterface" in detail["changed_fields"]:
                        from neutral_schema3_quiescent_preimage import _stopped_changed_candidate_wan
                        _stopped_changed_candidate_wan({"detail": detail}, parent=WORK,
                            capture=capture["wan"], config_fd=None)
                    elif capture["wan"] != _native_wan():
                        raise BoundListChoiceRefused("S13_STOPPED_APPLY_WAN_CHANGED")
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
                raise BoundListChoiceRefused("S13_STOPPED_APPLY_PHYSICAL_SCOPE") from exc
        if (old_owner() != before or verify_seal(work, owner=0) != seal or
                store.read() != before or _s10_native_bound_engine_readback() != engine):
            raise OriginalSourceGateRefused("S13_STOPPED_APPLY_PREIMAGE_CHANGED")
        return detail, source, state, seal, old_seal, engine, decision, idle, retired_ready

    first = observe()
    if observe() != first:
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_PREIMAGE_RACED")
    detail, source, state, _, _, engine, decision, idle, retired_ready = first
    if detail["base"] == detail["candidate"]:
        return ("START" if state == "on-stopped" else "SAVE_ONLY"), prior["id"]
    choice = "START" if source.requested_enabled else "SAVE_ONLY"
    # No preflight refusal, retry or other physical executor after PREPARED.
    store.advance("prepared", detail)
    try:
        route, result, actual, semantic = native_coordinate_original_prepared_fd9(
            operation, raw_pipe, stopped_choice=choice,
            **({} if idle is None else {"stopped_idle": idle}),
            **({} if retired_ready is None else {"stopped_retired_ready": retired_ready}))
    except BoundListChoiceRefused as exc:
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_OUTCOME_UNCERTAIN") from exc
    require_lifecycle_lock()
    if (route != "stopped-committed" or actual != source or semantic.decision != decision or
            semantic.lifecycle_proposal != choice or result.get("phase") != "committed" or
            result.get("detail") != detail or result.get("previous") != prior or
            result.get("previous_manifest") != pin or result.get("manifest", {}).get("schema") != 1 or
            store.read() != result or _s10_native_bound_engine_readback() != engine):
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_OUTCOME_UNCERTAIN")
    expected = "on-running" if choice == "START" else "off-stopped"
    if (native_bound_inert_saved_state(operation, "strategies") != expected or
            store.read() != result or _s10_native_bound_engine_readback() != engine):
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_RUNTIME_UNVERIFIED")
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _observe_idle_producer
    if _observe_idle_producer(PRODUCER_ROOT, 0) != idle or store.read() != result:
        raise OriginalSourceGateRefused("S13_STOPPED_APPLY_IDLE_CHANGED")
    if retired_ready is not None:
        from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _retired_ready_digest
        if _retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != retired_ready or store.read() != result:
            raise OriginalSourceGateRefused("S13_STOPPED_RETIRED_HISTORY_CHANGED")
    return choice, operation


def native_first_inert_gui_handoff_fd9(operation: str, raw_pipe: bytes,
                                       candidate: str) -> str:
    """First changed Strategies All/List on a genuinely empty original owner.

    Existing PREPARED, immutable binding, quiescent proof and sole original
    PHP writer. A failed bound attempt cannot select a legacy actuator.
    """
    from shared_apply_operation import SharedApplyOperation, DIGEST, native_bound_inert_saved_state
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(candidate) is not str or not DIGEST.fullmatch(candidate)):
        raise OriginalSourceGateRefused("S13_FIRST_INERT_NATIVE_REQUIRED")
    require_lifecycle_lock()
    if decode_pipe(raw_pipe)["mode"] not in (b"all", b"list"):
        raise OriginalSourceGateRefused("S13_FIRST_INERT_MODE_REQUIRED")
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or set(before) != {"schema", "phase", "detail"} or
            before["phase"] != "prepared" or before["detail"]["id"] != operation or
            before["detail"]["page"] != "strategies" or before["detail"]["candidate"] != candidate or
            before["detail"]["base"] == candidate or not before["detail"]["changed_fields"]):
        raise OriginalSourceGateRefused("S13_FIRST_INERT_OWNER_REQUIRED")
    source = native_original_bound_effective_fd9(operation, raw_pipe)
    if (type(source) is not SourceGateReceipt or source.generation != operation or
            source.mode not in ("all", "list") or type(source.requested_enabled) is not bool or
            type(source.effective) is not EffectiveSnapshot or source.effective.external_ref_count != 0 or
            store.read() != before):
        raise OriginalSourceGateRefused("S13_FIRST_INERT_SOURCE_REQUIRED")
    route, result, actual, semantic = native_coordinate_original_prepared_fd9(operation, raw_pipe)
    enabled = source.requested_enabled
    expected_route = "first-enabled-committed" if enabled else "first-disabled-committed"
    choice = "START" if enabled else "SAVE_ONLY"
    pins = {"first_running_sha256"} if enabled else set()
    require_lifecycle_lock()
    if (route != expected_route or actual != source or semantic.lifecycle_proposal != choice or
            type(result) is not dict or result.get("phase") != "committed" or
            result.get("manifest", {}).get("schema") != 1 or result.get("detail") != before["detail"] or
            set(result) != {"schema", "phase", "detail", "manifest"} | pins or
            any(type(result.get(pin)) is not str or not DIGEST.fullmatch(result[pin]) for pin in pins) or
            store.read() != result):
        raise OriginalSourceGateRefused("S13_FIRST_INERT_OUTCOME_UNCERTAIN")
    if (native_bound_inert_saved_state(operation, "strategies") !=
            ("on-running" if enabled else "off-stopped") or store.read() != result):
        raise OriginalSourceGateRefused("S13_FIRST_INERT_RUNTIME_UNVERIFIED")
    return choice


def native_first_auto_gui_handoff_fd9(operation: str, raw_pipe: bytes,
                                      candidate: str) -> None:
    """Narrow original combined Apply child: first enabled Auto only.

    The shell has durably prepared the ONE original journal. Re-attest
    the exact source and scope before binding; no generic CLI dispatch,
    no fallback and no new lock or Config writer.
    """
    from shared_apply_operation import SharedApplyOperation, DIGEST
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not _ID.fullmatch(operation) or
            type(candidate) is not str or not DIGEST.fullmatch(candidate)):
        raise OriginalSourceGateRefused("S10_FIRST_AUTO_GUI_NATIVE_REQUIRED")
    require_lifecycle_lock()
    if decode_pipe(raw_pipe)["mode"] != b"auto":
        raise OriginalSourceGateRefused("S10_FIRST_AUTO_GUI_SCOPE_REQUIRED")
    store = SharedApplyOperation(owner=0)
    before = store.read()
    from shared_apply_operation import restored_first_learning
    if restored_first_learning(before):
        source = native_original_bound_effective_fd9(operation, raw_pipe, candidate)
        if (type(source) is not SourceGateReceipt or source.mode != "auto" or
                source.requested_enabled is not True or source.generation != operation or
                store.read() != before):
            raise OriginalSourceGateRefused("S10_FIRST_RETRY_PREPARE_REFUSED")
        try:
            from auto_detect_aborted_first import native_prepare_first_retry
            before = native_prepare_first_retry(operation, candidate)
        except (ValueError, RuntimeError, OSError, TypeError, KeyError):
            raise OriginalSourceGateRefused("S10_FIRST_RETRY_PREPARE_REFUSED") from None
        if store.read() != before:
            raise OriginalSourceGateRefused("S10_FIRST_RETRY_PREPARE_REFUSED")
    if (type(before) is not dict or before.get("phase") != "prepared" or
            any(key in before for key in ("previous", "previous_manifest", "manifest", "found")) or
            before["detail"]["id"] != operation or before["detail"]["page"] != "strategies" or
            before["detail"]["candidate"] != candidate or before["detail"]["base"] == candidate or
            "general.enabled" not in before["detail"]["changed_fields"]):
        raise OriginalSourceGateRefused("S10_FIRST_AUTO_GUI_SCOPE_REQUIRED")
    source = native_original_bound_effective_fd9(operation, raw_pipe, candidate)
    if (type(source) is not SourceGateReceipt or source.mode != "auto" or
            source.requested_enabled is not True or source.generation != operation or
            store.read() != before):
        raise OriginalSourceGateRefused("S10_FIRST_AUTO_GUI_SCOPE_REQUIRED")
    route, result, actual, semantic = native_coordinate_original_prepared_fd9(operation, raw_pipe)
    require_lifecycle_lock()
    if (route != "first-enabled-committed" or actual != source or
            type(result) is not dict or result.get("phase") != "committed" or
            result.get("manifest", {}).get("schema") != 2 or
            result.get("detail") != before["detail"] or
            any(type(result.get(key)) is not str or not DIGEST.fullmatch(result[key])
                for key in ("first_running_sha256", "first_pretraffic_sha256")) or
            store.read() != result):
        raise OriginalSourceGateRefused("S10_FIRST_AUTO_GUI_OUTCOME_UNCERTAIN")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--auto-remove-trial" in args:
        if len(args) != 2 or args[1] != "--auto-remove-trial":
            return 64
        try:
            result = native_run_auto_remove_sealed_fd9(args[0])
            if result["phase"] != "committed" or result["detail"]["id"] != args[0]:
                raise OriginalSourceGateRefused("S13_AUTO_REMOVE_SEALED_OUTCOME")
            print("native-remove-applied=" + args[0])
            return 0
        except (ValueError,RuntimeError,OSError,TypeError,KeyError,IndexError,subprocess.SubprocessError) as error:
            print("ORIGINAL_SOURCE_GATE_REFUSAL="+_stopped_refusal_code(error),file=sys.stderr)
            return 70
    if "--inert-remove-trial" in args:
        if len(args) != 2 or args[1] != "--inert-remove-trial":
            return 64
        try:
            result = native_run_inert_remove_sealed_fd9(args[0])
            if result["phase"] != "committed" or result["detail"]["id"] != args[0]:
                raise OriginalSourceGateRefused("S13_REMOVE_SEALED_OUTCOME")
            print("native-remove-applied=" + args[0])
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as error:
            print("ORIGINAL_SOURCE_GATE_REFUSAL=" + _stopped_refusal_code(error), file=sys.stderr)
            return 70
    stopped_routes = {"--bound-list-stopped-apply", "--bound-retired-disable-apply",
                      "--bound-retired-enable-apply"}
    if stopped_routes.intersection(args):
        if len(args) != 2 or args[-1] not in stopped_routes:
            return 64
        try:
            retired = args[-1] != "--bound-list-stopped-apply"
            enabled = args[-1] == "--bound-retired-enable-apply"
            choice, applied = native_bound_list_stopped_gui_fd9(
                args[0], sys.stdin.buffer.read(MAX_PIPE + 1),
                **({"retired_enable": True} if enabled else
                   {"retired_disable": True} if retired else {}))
            if retired and (choice != ("START" if enabled else "SAVE_ONLY") or applied != args[0]):
                raise OriginalSourceGateRefused("S13_STOPPED_RETIRED_OUTCOME_UNCERTAIN")
            if choice == "START" and applied != args[0]:
                print("start-required=" + applied)
            else:
                print("apply-decision=" + choice + "\napplied-id=" + applied)
            return 0
        except BoundListChoiceRefused:
            print("preflight-rejected=runtime-preflight")
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as error:
            print("ORIGINAL_SOURCE_GATE_REFUSAL=" + _stopped_refusal_code(error), file=sys.stderr)
            return 70
    if "--bound-list-apply" in args or "--bound-list-restart" in args or "--bound-voice-lineage-apply" in args:
        voice_route = (len(args) == 3 and args[1] == "--bound-voice-lineage-apply" and
                       args[2] in ("voice", "strategies"))
        if not voice_route and (len(args) != 2 or args[-1] not in ("--bound-list-apply", "--bound-list-restart")):
            return 64
        try:
            raw = sys.stdin.buffer.read(MAX_PIPE + 1)
            if voice_route:
                choice, applied = native_bound_list_gui_apply_fd9(args[0], raw, voice_lineage_page=args[2])
                if choice != "RESTART" or applied != args[0]:
                    raise OriginalSourceGateRefused("S13_RUNNING_VOICE_OUTCOME_UNCERTAIN")
            else:
                choice, applied = (native_bound_list_gui_apply_fd9(args[0], raw, explicit_restart=True)
                                   if args[-1] == "--bound-list-restart" else
                                   native_bound_list_gui_apply_fd9(args[0], raw))
            print("apply-decision=" + choice + "\napplied-id=" + applied)
            return 0
        except BoundListChoiceRefused:
            print("preflight-rejected=runtime-preflight")
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError) as error:
            code = str(error) if type(error) is OriginalSourceGateRefused else ""
            # Voice needs the original bounded stage, not a generic
            # review response. No raw exception or user fields are emitted.
            voice_codes = {
                "S10_PREPARED_DISPATCH_OWNER_REQUIRED", "S10_PREPARED_DISPATCH_BIND_CHANGED",
                "S10_PREPARED_DISPATCH_WITNESS_CHANGED", "S10_SEMANTIC_PREPARED_REFUSED",
                "S10_MANAGED_HANDOFF_SCOPE_REQUIRED", "S13_RUNNING_PUBLIC_CHOICE_CHANGED",
                "S13_RUNNING_PUBLIC_IDLE_CHANGED", "S13_RUNNING_PUBLIC_OUTCOME_UNCERTAIN",
                "S13_RUNNING_HANDOFF_OWNER_CHANGED", "S13_RUNNING_HANDOFF_QUEUE_REQUIRED",
                "S13_RUNNING_HANDOFF_IDLE_CHANGED", "S13_RUNNING_VOICE_RESTART_REQUIRED",
                "S13_RUNNING_VOICE_OUTCOME_UNCERTAIN", "S13_LIST_APPLY_OUTCOME_UNCERTAIN",
                "S13_LIST_APPLY_RUNNING_UNVERIFIED", "S13_LIST_APPLY_PROCESS_CHANGED",
            }
            if not (voice_route and code in voice_codes) and not re.fullmatch(r"(?:S13_RUNNING_HANDOFF_(?:UNKNOWN|PH0[1-3]|PY0[1-6]|SH(?:0[1-3]|1[4-9]|20)|(?:PL|GL|WL|NL|RL|FL|EL|BL)L[1-9][0-9]{0,4})|S13_LIST_PRECHECK_(?:OWNER|CONFIG|ENGINE|SOURCE|SOURCE_DRIFT|PRIOR|SEAL|CHOICE|WAN|PROCESS|RECHECK))", code):
                code = "S13_LIST_APPLY_REFUSED_OR_UNCERTAIN"
            print("ORIGINAL_SOURCE_GATE_REFUSAL=" + code, file=sys.stderr)
            return 70
    if "--changed-auto-bind" in args:
        if len(args) != 2 or args[-1] != "--changed-auto-bind":
            return 64
        try:
            native_bind_changed_auto_prepared_fd9(args[0],sys.stdin.buffer.read(MAX_PIPE+1))
            return 0
        except (ValueError,RuntimeError,OSError,TypeError,KeyError,IndexError):
            print("ORIGINAL_SOURCE_GATE_REFUSAL=S13_CHANGED_AUTO_BIND_REFUSED",file=sys.stderr)
            return 70
    if "--resume-saved-start-bind" in args:
        if len(args) != 2 or args[-1] != "--resume-saved-start-bind":
            return 64
        try:
            native_resume_running_auto_recovery_bind_fd9(args[0])
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as error:
            # Fixed code locations only: no exception strings, arguments,
            # Config, paths, domains or user data. Best-effort system log
            # never affects the original refusal or recovery authority.
            try:
                import syslog
                allowed = {
                    "neutral_shared_apply_source_gate.py", "shared_apply_operation.py",
                    "auto_detect_owner.py", "neutral_root_stage.py",
                    "neutral_root_bound_preflight.py", "shared_apply_seal.py",
                    "config_projection_opnsense.py", "shared_apply_render.py",
                    "auto_detect_origin_map.py", "voice_ipfw_adapter.py",
                    "neutral_schema3_saved_wan_preimage.py",
                    "neutral_schema3_quiescent_preimage.py",
                    "auto_detect_epoch_receipts.py", "auto_detect_learning_retirement.py",
                    "auto_detect_owned_sources.py", "neutral_native_parity.py",
                }
                frames = []
                tb = error.__traceback__
                while tb is not None:
                    name = Path(tb.tb_frame.f_code.co_filename).name
                    if name in allowed:
                        frames.append(name[:-3] + ":" + str(tb.tb_lineno))
                    tb = tb.tb_next
                marker = "S13_BOOT_REFUSAL=source:" + (",".join(frames[-6:]) or "unclassified")
                syslog.openlog("zapret2-s13-boot", facility=syslog.LOG_DAEMON)
                syslog.syslog(syslog.LOG_ERR, marker)
            except Exception:
                pass
            print("ORIGINAL_SOURCE_GATE_REFUSAL=S13_RUNNING_AUTO_RESUME_BIND_REFUSED", file=sys.stderr)
            return 70
    if "--saved-start-bind" in args:
        if len(args) != 2 or args[-1] != "--saved-start-bind":
            return 64
        try:
            # Exact original NUL frame from the existing shell producer.
            raw = sys.stdin.buffer.read(MAX_PIPE + 1)
            native_bind_saved_start_prepared_fd9(args[0], raw)
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError):
            # After PREPARED any failed pin is uncertain original WAL
            # evidence, never a recoverable preflight or plaintext leak.
            print("ORIGINAL_SOURCE_GATE_REFUSAL=S11_SAVED_START_BIND_REFUSED",
                  file=sys.stderr)
            return 70
    if "--first-inert-apply" in args:
        if len(args) != 3 or args[-1] != "--first-inert-apply":
            return 64
        try:
            choice = native_first_inert_gui_handoff_fd9(
                args[0], sys.stdin.buffer.read(MAX_PIPE + 1), args[1])
            print("apply-decision=" + choice + "\napplied-id=" + args[0])
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError) as error:
            reason = str(error) if type(error) is OriginalSourceGateRefused else ""
            if reason not in ("S14_FIRST_INERT_NO_LIVE_PID", "S14_FIRST_INERT_STABILITY_UNVERIFIED",
                              "S14_FIRST_INERT_IPFW_ATTACH_FAILED"):
                reason = "S13_FIRST_INERT_APPLY_REFUSED"
            print("ORIGINAL_SOURCE_GATE_REFUSAL=" + reason, file=sys.stderr)
            return 70
    if "--first-auto-apply" in args:
        if len(args) != 3 or args[-1] != "--first-auto-apply":
            return 64
        try:
            raw = sys.stdin.buffer.read(MAX_PIPE + 1)
            native_first_auto_gui_handoff_fd9(args[0], raw, args[1])
            return 0
        except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError) as error:
            # The original PREPARED or later WAL remains the authority.
            # Never expose arbitrary exception text or return a preflight
            # refusal after recording the original intent.
            reason = str(error) if type(error) is OriginalSourceGateRefused else ""
            safe = {
                "S10_FIRST_RETRY_PREPARE_REFUSED",
                "S10_FIRST_AUTO_GUI_NATIVE_REQUIRED",
                "S10_FIRST_AUTO_GUI_SCOPE_REQUIRED",
                "S10_FIRST_AUTO_GUI_OUTCOME_UNCERTAIN",
                "S10_FIRST_ENABLED_APPLY_SCOPE_REQUIRED",
                "S10_FIRST_ENABLED_APPLY_PREIMAGE_CHANGED",
                _FIRST_ENABLED_UNCERTAIN,
                "S10_FIRST_LEARNING_SOURCE_CHANGED",
                "S10_FIRST_LEARNING_QUEUE_OWNER_CHANGED",
                "S10_BOUND_ENGINE_UNQUALIFIED",
                "S10_BOUND_ENGINE_CHANGED",
                "S10_EFFECTIVE_SOURCE_UNQUALIFIED",
                "S10_ORIGINAL_PREPARED_REQUIRED",
                "S10_BOUND_PROMOTION_PRECHECK_REFUSED",
                "S10_PREPARED_DISPATCH_WITNESS_CHANGED",
                "S10_PREPARED_DISPATCH_BIND_CHANGED",
            }
            # Narrow finite diagnostics for the actual root-binding path.
            # All other exceptions remain classified by their fixed type.
            from neutral_root_stage import RootStageRefused
            from neutral_schema3_physical_refs import PhysicalSchema3Refused
            from neutral_root_bound_preflight import BoundRootRefused
            from neutral_schema3_saved_wan_preimage import SavedWanPreimageRefused
            from neutral_schema3_quiescent_preimage import QuiescentPreimageRefused
            fixed = {
                RootStageRefused: {"ORIGINAL_TYPED_SEALED_SOURCE_REQUIRED",
                    "ORIGINAL_PREPARED_SOURCE_IDENTITY_MISMATCH",
                    "ORIGINAL_AUTO_CANDIDATE_IDENTITY_MISMATCH",
                    "ORIGINAL_PREPARED_SOURCE_ROOT_UNQUALIFIED",
                    "ORIGINAL_SEALED_REFS_UNQUALIFIED", "STAGED_ROOT_UNQUALIFIED",
                    "ORIGINAL_STAGE_FILESYSTEM_REFUSED"},
                PhysicalSchema3Refused: {"ORIGINAL_SCHEMA3_PHYSICAL_UNQUALIFIED"},
                BoundRootRefused: {"ORIGINAL_BOUND_ROOT_UNQUALIFIED"},
                SavedWanPreimageRefused: {"ORIGINAL_CONFIG_PREIMAGE_MISMATCH",
                    "NATIVE_ORIGINAL_PROBE_REFUSED", "NATIVE_ORIGINAL_PROBE_UNAVAILABLE"},
                QuiescentPreimageRefused: {"ORIGINAL_QUIESCENT_PREIMAGE_REFUSED",
                    "FIRST_LEARNING_WAN_SOURCE_CHANGED", "FIRST_LEARNING_WAN_RESOLVER_REFUSED"},
            }
            if reason not in safe and not _FIRST_ENABLED_DIAGNOSTIC.fullmatch(reason):
                reason = (str(error) if str(error) in fixed.get(type(error), set())
                          else _fixed_unclassified_reason(error))
            print("ORIGINAL_SOURCE_GATE_REFUSAL=" + reason, file=sys.stderr)
            return 70
    # Legacy original parity requests retain their exact old protocol.
    # Explicit S10 accepts only an exact sealed source, never a free-form
    # version argument or an unsealed/legacy-effective fallback.
    s10 = bool(args) and args[-1] == "--s10-effective"
    if "--s10-effective" in args and not s10:
        return 64
    if s10:
        if (len(args) not in (3, 4) or args[-2] != "--sealed"):
            return 64
        digest = args[1] if len(args) == 4 else None
        sealed = True
    else:
        if (len(args) not in (1, 2, 3) or
                (len(args) == 3 and args[2] != "--sealed")):
            return 64
        sealed = args[-1] == "--sealed"
        digest = args[1] if len(args) >= 2 and args[1] != "--sealed" else None
    try:
        raw = sys.stdin.buffer.read(MAX_PIPE + 1)
        if s10:
            result = native_original_bound_effective_fd9(args[0], raw, digest)
            # No native argv, Config, hostlists, WAN or file paths in stdout.
            # A digest-only observation is NOT an activation permit.
            print("S10_ORIGINAL_EFFECTIVE_INPUT_READ_ONLY=" +
                  result.effective.structural_sha256)
        else:
            native_original_fd9(args[0], raw, digest, sealed=sealed)
        return 0
    except (ValueError, RuntimeError, OSError, TypeError, UnicodeError,
            KeyError, IndexError, json.JSONDecodeError) as error:
        # The only diagnostic is a fixed, source-code-owned error identifier.
        # NEVER serialize exception details, source fields, user lists or paths.
        reason = (str(error) if type(error) in (
            OriginalSourceGateRefused, ConfigModelError, TargetCompileError,
            ResourceCompileError, NativeParityRefused) else "")
        approved = {
            "INVALID_ORIGINAL_PIPE",
            "INVALID_ORIGINAL_FIELDS",
            "INVALID_ORIGINAL_FIELD_SIZE",
            "INVALID_ORIGINAL_SOURCE_SELECTOR",
            "UNTRUSTED_ORIGINAL_FILE",
            "ORIGINAL_FILE_CHANGED",
            "UNQUALIFIED_ORIGINAL_CONTEXT",
            "PREMATURE_OR_SECOND_ROOT_FORBIDDEN",
            "ORIGINAL_CONFIG_SOURCE_DRIFT",
            "ORIGINAL_STRATEGY_SOURCE_DRIFT",
            "ORIGINAL_REGISTRY_SOURCE_DRIFT",
            "ORIGINAL_STORAGE_SOURCE_DRIFT",
            "ORIGINAL_MANAGED_SOURCE_SET_DRIFT",
            "UNEXPECTED_ORIGINAL_PROMOTION",
            "NONAUTO_OLD_ARGS_FORBIDDEN",
            "UNFINISHED_ORIGINAL_PROMOTION",
            "ORIGINAL_NATIVE_CANDIDATE_DIGEST_REQUIRED",
            "ORIGINAL_NONAUTO_MAP_OR_DIGEST_FORBIDDEN",
            "ORIGINAL_NATIVE_PROOF_NOT_READONLY",
            "FINAL_ORIGINAL_NATIVE_REFS_MISMATCH",
            "ORIGINAL_NATIVE_ARTIFACT_CHANGED",
            "ORIGINAL_INPUT_CHANGED_DURING_CHECK",
            "EFFECTIVE_SOURCE_REQUIRES_FINAL_SEAL",
            "FINAL_ORIGINAL_SEAL_CHANGED",
            "INVALID_ORIGINAL_PLAN",
            "INCOMPLETE_ORIGINAL_FOUND_PLAN",
            "INVALID_ORIGINAL_FOUND_INTENT",
            "NATIVE_ORIGINAL_FD9_REQUIRED",
            "S10_BOUND_ENGINE_UNQUALIFIED",
            "S10_BOUND_ENGINE_CHANGED",
            "S10_EFFECTIVE_SOURCE_UNQUALIFIED",
            "P1_OWNER_PRESENT_BUT_GUI_LOCK_ABSENT",
        }
        approved.update({
            "INVALID_MODEL_SECTION",
            "INVALID_MODEL_SCALAR",
            "INVALID_BOOLEAN",
            "INVALID_ENUM",
            "INVALID_PORT",
            "INVALID_MODEL_KEYS",
            "INVALID_VOICE_KEYS",
            "INVALID_REGISTRY",
            "INVALID_WAN_SELECTION",
            "INVALID_PORTS",
            "INVALID_ORIGINAL_POLICY",
            "ORIGINAL_POLICY_SOURCE_CHANGED",
            "ORIGINAL_POLICY_BRANCHES_CHANGED",
            "ORIGINAL_POLICY_DECLARATION_CHANGED",
            "INVALID_ORIGINAL_POLICY_ROWS",
            "UNQUALIFIED_TARGET_INPUT",
            "INVALID_TARGET_REGISTRY",
            "UNQUALIFIED_TARGET_POLICY",
            "INVALID_TARGET_DEFAULTS",
            "UNREGISTERED_OR_IMPLICIT_AUTO_DEFAULT",
            "ALL_MODE_MUST_NOT_INJECT_TARGETS",
            "UNSUPPORTED_EXPLICIT_TARGET",
            "UNREGISTERED_EXPLICIT_TARGET",
            "TOO_MANY_NORMALIZED_PROFILES",
            "INVALID_ORIGINAL_PROFILE",
            "INVALID_STORAGE_SOURCE",
            "STORAGE_SOURCE_CHANGED",
            "STORAGE_DECLARATION_CHANGED",
            "INVALID_STORAGE_LOCATOR",
            "INVALID_STORAGE_CATALOG",
            "INVALID_DOMAIN_INPUT",
            "INVALID_IPSET_INPUT",
            "INCOMPLETE_OWNED_KNOWN_SNAPSHOT",
            "INVALID_OWNED_KNOWN_SNAPSHOT",
            "NONCANONICAL_OWNED_KNOWN",
            "UNQUALIFIED_RESOURCE_PREVIEW",
            "INVALID_RESOURCE_REGISTRY",
            "REGISTRY_STORAGE_MISMATCH",
            "INCOMPLETE_PREPARED_RESOURCES",
            "INVALID_PREPARED_BYTES",
            "INVALID_SAVED_VOICE",
            "INVALID_TARGET_PROFILES",
            "INVALID_RESOURCE_TYPE",
            "UNKNOWN_LINKED_SOURCE",
            "INVALID_EFFECTIVE_KNOWN",
            "UNQUALIFIED_STORAGE_REFERENCE",
            "UNQUALIFIED_RUNTIME_RESOURCE",
            "UNPREPARED_MANAGED_RESOURCE",
            "LINKED_RESOURCE_NOT_PRESENT",
            "LINKED_RESOURCE_EMPTY",
            "VOICE_REQUIRES_SAVED_WAN",
            "VOICE_CANDIDATE_INVALID",
            "UNQUALIFIED_MANAGED_PARITY",
            "MANAGED_REFERENCE_MISMATCH",
            "MANAGED_EXPECTATION_MISSING",
            "INVALID_EXCLUSION_EXPECTATION",
            "ORIGINAL_MANAGED_SET_MISMATCH",
            "ORIGINAL_MANAGED_BYTES_MISMATCH",
            "UNQUALIFIED_ORIGINAL_INPUT",
            "ORIGINAL_NATIVE_ARGS_INVALID",
            "UNEXPECTED_ORIGINAL_NATIVE_ARGS",
            "VOICE_ORIGINAL_ARTIFACT_MISMATCH",
            "NATIVE_CAPTURE_PLAN_REFUSED",
            "NATIVE_CAPTURE_PLAN_CHANGED",
            "NATIVE_VOICE_ORDER_CHANGED",
            "NATIVE_VOICE_SHA_CHANGED",
            "ORDINARY_IPFW_RANGE_CHANGED",
            "UNQUALIFIED_LINKED_RESOURCES",
            "UNEXPECTED_NONAUTO_SOURCE_MAP",
            "LEARNING_NOT_ALLOWED_IN_NONAUTO",
            "INVALID_ORIGINAL_SOURCE_MAP",
            "ORIGINAL_PROFILE_MAP_COUNT",
            "ORIGINAL_VOICE_OR_STRATEGY_MAP_COUNT",
            "ORIGINAL_SOURCE_PROFILE_IDENTITY_CHANGED",
            "ORIGINAL_LEARNING_PROOF_REFUSED",
            "UNQUALIFIED_FIRST_MATCH_OR_LEARNING_ORDER",
        })
        if reason not in approved:
            reason = _fixed_unclassified_reason(error)
        print("ORIGINAL_SOURCE_GATE_REFUSAL=" + reason, file=sys.stderr)
        return 69


if __name__ == "__main__":
    # The original root compiler imports SourceGateReceipt from this
    # canonical module. Executing its classes as __main__ would create a
    # distinct Python type and fail the deliberately exact type check.
    # Run the existing CLI in the canonical module namespace instead.
    from neutral_shared_apply_source_gate import main as _canonical_main
    raise SystemExit(_canonical_main())
