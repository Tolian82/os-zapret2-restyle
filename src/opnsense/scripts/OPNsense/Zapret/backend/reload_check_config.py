#!/usr/bin/env python3
"""Candidate RL-2: detached Config equality evidence, not Reload eligibility.

Reuse original source readers. No public CLI, PHP, FD9 acquisition, write,
recovery, renderer, or signal. The caller must still prove runtime, engine,
WAN, effective references and original owner. A different saved model is
not a compiled candidate and cannot by itself imply RESTART_REQUIRED.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True


@dataclass(frozen=True)
class SavedModelEvidence:
    matches: bool
    enabled: bool | None
    saved_sha256: str
    sealed_sha256: str
    authorization: str = "NONE"
    physical_transition_allowed: bool = False


def _parse_model(raw):
    from config_projection_opnsense import xml_snapshot
    # Do not let a UTF-16/NUL representation bypass the original XML
    # parser's byte-level DTD/entity guards. Native Config uses UTF-8.
    text = raw.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("RELOAD_CONFIG_ENCODING")
    declaration = re.match(r"<\?xml\s+([^?]*)\?>", text)
    if declaration:
        encoding = re.search(r'''\bencoding\s*=\s*(['"])([^'"]+)\1''', declaration[1])
        if encoding and encoding[2].lower() not in ("utf-8", "utf8"):
            raise ValueError("RELOAD_CONFIG_ENCODING")
    return xml_snapshot(raw)


def _observe_model_pair(saved: Path, sealed: Path, saved_uid: int,
                        *, sealed_uid: int = 0) -> SavedModelEvidence:
    from config_projection_opnsense import MAX_CONFIG
    from neutral_shared_apply_source_gate import _read

    saved_raw = _read(saved, saved_uid, MAX_CONFIG)
    sealed_raw = _read(sealed, sealed_uid, MAX_CONFIG)
    actual, expected = _parse_model(saved_raw), _parse_model(sealed_raw)
    # Compare complete original model scalars, NOT RequestedConfig's
    # TextPresence/size projection. Metadata is handled by xml_snapshot.
    if (_read(saved, saved_uid, MAX_CONFIG) != saved_raw or
            _read(sealed, sealed_uid, MAX_CONFIG) != sealed_raw):
        raise ValueError("RELOAD_CONFIG_CHANGED")
    enabled = actual["general"].get("enabled")
    return SavedModelEvidence(actual == expected,
        {"0": False, "1": True}.get(enabled),
        hashlib.sha256(saved_raw).hexdigest(),
        hashlib.sha256(sealed_raw).hexdigest())


def observe_native_saved_model() -> SavedModelEvidence:
    """Fixed paths, current sealed owner; no user-supplied generation/path."""
    import os
    import pwd
    from config_projection_opnsense import CONFIG
    from shared_apply_operation import (
        SharedApplyOperation, committed_owner, committed_manifest,
    )
    from shared_apply_seal import WORK
    from neutral_root_stage import verify_original_operation_pins

    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise ValueError("RELOAD_CONFIG_NATIVE_REQUIRED")
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") not in ("committed", "restored") or
            {"found", "failure", "stop_force", "stop_cleanup"} & record.keys()):
        raise ValueError("RELOAD_CONFIG_OWNER_UNVERIFIED")
    detail, pin = committed_owner(record), committed_manifest(record)
    if (type(detail) is not dict or type(pin) is not dict or
            type(detail.get("id")) is not str or
            re.fullmatch(r"[0-9a-f]{32}", detail["id"]) is None or
            pin.get("schema") not in (1, 2)):
        raise ValueError("RELOAD_CONFIG_PIN_UNVERIFIED")
    uid = pwd.getpwnam("wwwonly").pw_uid
    if uid <= 0:
        raise ValueError("RELOAD_CONFIG_OWNER_UNVERIFIED")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    result = _observe_model_pair(CONFIG, WORK / detail["id"] / "candidate.xml", uid)
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if store.read() != record:
        raise ValueError("RELOAD_CONFIG_JOURNAL_CHANGED")
    return result
