#!/usr/local/bin/python3
"""Durable, fail-closed managed Lua/BIN publication, independent of service wiring.

A caller MUST serialize setup.lock -> existing lifecycle FD9 and supply a
lifecycle adapter that controls the existing Zapret2 service under that FD9.
This module neither downloads automatically nor changes OPNsense Config.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import stat

from extra_resources_preflight import (
    PreflightError, inspect_collisions, resource_path, sha256, validate_runtime_path,
)
from extra_resources_reconcile import (make_plan, make_remove_plan, installed_resources,
                                       tracked_resources, _remove_head)

SCHEMA = 1
QUARANTINE_NAME = ".extra-resources-remove-quarantine"


class TransactionError(RuntimeError):
    pass


def _sync_dir(directory: Path) -> None:
    fd = os.open(str(directory), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_atomic(target: Path, body: bytes) -> None:
    tmp = target.with_name(target.name + ".new")
    if tmp.exists() or tmp.is_symlink():
        raise TransactionError(f"unexpected staging name already exists: {tmp}")
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
        _sync_dir(target.parent)
    finally:
        if tmp.exists():
            tmp.unlink()


def _json_write(target: Path, value: dict) -> None:
    _write_atomic(target, (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode())


def _owned_metadata(path: Path) -> dict:
    if path.is_symlink():
        raise TransactionError("managed metadata may not be a symlink")
    if not path.exists():
        return {"schema": SCHEMA, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TransactionError("managed metadata cannot be read") from exc
    owned = data.get("files") if isinstance(data, dict) else None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(owned, dict):
        raise TransactionError("invalid managed metadata")
    if any(not resource_path(k) or not isinstance(v, str) or
           re.fullmatch(r"[0-9a-f]{64}", v) is None for k, v in owned.items()):
        raise TransactionError("unsafe managed metadata entry")
    return data


def _safe_state(state: Path) -> None:
    if state.is_symlink():
        raise TransactionError("unsafe state directory")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not state.is_dir():
        raise TransactionError("state path is not a directory")
    if (state / "transaction").is_symlink():
        raise TransactionError("transaction storage may not be a symlink")


def _safe_subdir(base: Path, rel: str) -> Path:
    if not resource_path(rel):
        raise TransactionError(f"invalid staged resource: {rel}")
    cursor = base
    for name in rel.split("/")[:-1]:
        cursor = cursor / name
        if cursor.is_symlink():
            raise TransactionError("unsafe transaction directory symlink")
        cursor.mkdir(exist_ok=True)
    return base / rel


def _store_file(base: Path, name: str, data: bytes) -> None:
    path = _safe_subdir(base, name)
    if path.exists() or path.is_symlink():
        raise TransactionError(f"duplicate staged resource: {name}")
    _write_atomic(path, data)


def _write_phase(work: Path, phase: str, old: dict, new: dict, rev: str) -> None:
    _json_write(work / "journal.json", {
        "schema": SCHEMA, "phase": phase, "previous": old,
        "incoming": new, "source_commit": rev,
    })


def _validate_native_owner(owner: object) -> dict:
    if not isinstance(owner, dict) or set(owner) != {"id", "page", "candidate"}:
        raise TransactionError("invalid previous native common owner witness")
    if (not isinstance(owner["id"], str) or
            not re.fullmatch(r"[a-f0-9]{32}", owner["id"]) or
            owner["page"] not in ("strategies", "voice") or
            not isinstance(owner["candidate"], str) or
            not re.fullmatch(r"[a-f0-9]{64}", owner["candidate"])):
        raise TransactionError("invalid previous native common owner identity")
    return dict(owner)


def _validate_trial_binding(binding: object, old_owner: dict) -> dict:
    """Correlation only: never a substitute for the original shared WAL."""
    if type(binding) is not dict or set(binding) != {"owner", "seal_sha256"}:
        raise TransactionError("invalid native Remove trial binding")
    owner = _validate_native_owner(binding["owner"])
    seal = binding["seal_sha256"]
    if (owner["id"] == old_owner["id"] or owner["page"] != "strategies" or
            owner["candidate"] != old_owner["candidate"] or
            type(seal) is not str or re.fullmatch(r"[a-f0-9]{64}", seal) is None):
        raise TransactionError("native Remove trial binding changed Config or owner")
    return {"owner": owner, "seal_sha256": seal}


def _validate_auto_remove_handoff(pin: object, journal: dict) -> dict:
    """Correlation only: the original common WAL remains runtime authority."""
    if type(pin) is not dict or set(pin) != {
            "owner","seal_sha256","pending_wal_sha256","committed_wal_sha256","pending_record"}:
        raise TransactionError("invalid Auto Remove recovery handoff")
    old = _validate_native_owner(journal["native_owner"])
    trial = _validate_trial_binding(journal["trial_binding"],old)
    owner = _validate_native_owner(pin["owner"])
    if (journal.get("mode") != "remove" or journal.get("phase") != "restarting" or
            journal.get("rollback_intent") is not True or owner["page"] != "strategies" or
            owner["candidate"] != old["candidate"] or
            owner["id"] in (old["id"],trial["owner"]["id"]) or
            any(type(pin[key]) is not str or re.fullmatch(r"[a-f0-9]{64}",pin[key]) is None
                for key in ("seal_sha256","pending_wal_sha256","committed_wal_sha256"))):
        raise TransactionError("foreign Auto Remove recovery handoff")
    # A bounded immutable comparison snapshot, not an alternative WAL.
    # The native caller independently validates the complete original
    # schema and compares the *actual* WAL with its exact projection.
    pending = pin["pending_record"]
    if (type(pending) is not dict or
            pending.get("phase") != "auto-remove-recovery-epoch-finalizing" or
            type(pending.get("auto_remove_recovery")) is not dict or
            type(pending.get("detail")) is not dict or
            {key:pending["detail"].get(key) for key in owner} != owner or
            type(pending.get("manifest")) is not dict or
            pending["manifest"].get("seal_sha256") != pin["seal_sha256"]):
        raise TransactionError("invalid Auto Remove recovery handoff snapshot")
    terminal = {key:value for key,value in pending.items() if key != "auto_remove_recovery"}
    terminal["phase"] = "committed"
    def canonical(value):
        return (json.dumps(value,sort_keys=True,separators=(",",":"),
                           ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")
    try:
        raw = canonical(pending)
        if (len(raw) > 8192 or sha256(raw) != pin["pending_wal_sha256"] or
                sha256(canonical(terminal)) != pin["committed_wal_sha256"]):
            raise TransactionError("Auto Remove recovery handoff snapshot changed")
    except (ValueError,TypeError,RecursionError) as exc:
        raise TransactionError("invalid Auto Remove recovery handoff snapshot") from exc
    return dict(pin)


def _auto_remove_early_scope(witness: dict) -> str:
    """Stable original resource correlation, independent of reverse rename."""
    journal = {key:value for key,value in witness["journal"].items()
        if not key.startswith("auto_remove_")}
    journal.update(phase="restarting",rollback_intent=True)
    identity = {**witness,"journal":journal,
        "locations":{name:"live" for name in journal["previous"]}}
    return sha256((json.dumps(identity,sort_keys=True,separators=(",",":"),
        ensure_ascii=True,allow_nan=False)+"\n").encode("ascii"))


def _validate_auto_remove_early_base(pin: object, journal: dict) -> dict:
    """An actual untouched or pristine-restored original owner, not a trial epoch."""
    if (type(pin) is not dict or set(pin) != {"record","wal_sha256","resource_sha256","trial"} or
            type(pin["record"]) is not dict or
            any(type(pin[key]) is not str or re.fullmatch(r"[a-f0-9]{64}",pin[key]) is None
                for key in ("wal_sha256","resource_sha256")) or
            pin["trial"] != journal.get("trial_binding") or "auto_remove_handoff" in journal):
        raise TransactionError("invalid Auto Remove early rollback base")
    record = pin["record"]
    old = _validate_native_owner(journal["native_owner"])
    restored = record.get("phase") == "restored"
    detail = record.get("previous" if restored else "detail")
    manifest = record.get("previous_manifest" if restored else "manifest")
    if (record.get("phase") not in ("committed","restored") or
            type(detail) is not dict or {key:detail.get(key) for key in old} != old or
            old["page"] != "strategies" or type(manifest) is not dict or manifest.get("schema") != 2 or
            {"found","failure","stop_force","stop_cleanup"} & record.keys()):
        raise TransactionError("foreign Auto Remove early rollback owner")
    if pin["trial"] is not None:
        trial = _validate_trial_binding(pin["trial"],old)
        if restored and (type(record.get("detail")) is not dict or
                {key:record["detail"].get(key) for key in old} != trial["owner"] or
                record["detail"].get("base") != old["candidate"] or
                record["detail"].get("changed_fields") != [] or
                ("manifest" in record and record["manifest"].get("seal_sha256") != trial["seal_sha256"])):
            raise TransactionError("foreign Auto Remove pristine trial")
    elif restored:
        raise TransactionError("Auto Remove pristine trial binding absent")
    raw = (json.dumps(record,sort_keys=True,separators=(",",":"),
        ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")
    if len(raw)>8192 or sha256(raw)!=pin["wal_sha256"]:
        raise TransactionError("Auto Remove early rollback WAL changed")
    return dict(pin)


def _auto_remove_forward_scope(witness: dict) -> str:
    """Bind the irreversible decision, not the progress of its cleanup."""
    journal = {key:value for key,value in witness["journal"].items()
               if not key.startswith("auto_remove_")}
    return sha256((json.dumps({**witness,"journal":journal},sort_keys=True,
        separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode("ascii"))


def _validate_auto_remove_forward_base(pin: object, journal: dict) -> dict:
    if (type(pin) is not dict or set(pin) != {"record","wal_sha256","resource_sha256","trial","direction"} or
            pin["direction"] != "forward" or type(pin["record"]) is not dict or
            any(type(pin[key]) is not str or re.fullmatch(r"[a-f0-9]{64}",pin[key]) is None
                for key in ("wal_sha256","resource_sha256")) or
            journal.get("phase") != "committing" or "rollback_intent" in journal or
            {"auto_remove_early_base","auto_remove_handoff"} & journal.keys()):
        raise TransactionError("invalid Auto Remove forward base")
    old = _validate_native_owner(journal["native_owner"])
    new = _validate_native_owner(journal["new_native_owner"])
    binding = _validate_trial_binding(journal.get("trial_binding"),old)
    record = pin["record"]
    detail,prior,manifest = record.get("detail"),record.get("previous"),record.get("manifest")
    if (binding != pin["trial"] or binding["owner"] != new or
            record.get("phase") != "committed" or type(detail) is not dict or
            type(prior) is not dict or type(manifest) is not dict or
            {key:detail.get(key) for key in new} != new or
            {key:prior.get(key) for key in old} != old or
            detail.get("base") != old["candidate"] or detail.get("changed_fields") != [] or
            manifest.get("schema") != 2 or manifest.get("seal_sha256") != binding["seal_sha256"] or
            type(record.get("previous_manifest")) is not dict or record["previous_manifest"].get("schema") != 2 or
            {"found","failure","stop_force","stop_cleanup"} & record.keys()):
        raise TransactionError("foreign Auto Remove forward owner")
    raw = (json.dumps(record,sort_keys=True,separators=(",",":"),
        ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")
    if len(raw)>8192 or sha256(raw)!=pin["wal_sha256"]:
        raise TransactionError("Auto Remove forward base WAL changed")
    return dict(pin)


def _auto_remove_cold_predecessor(journal: dict) -> tuple:
    """Validate archived cycles in order, preserving the original recovery pin."""
    if "auto_remove_forward_base" in journal:
        forward = _validate_auto_remove_forward_base(journal["auto_remove_forward_base"],journal)
        record = forward["record"]
        handoff = {"owner":journal["new_native_owner"],"committed_wal_sha256":forward["wal_sha256"],
            "pending_record":{"detail":record["detail"],"manifest":record["manifest"]}}
        used = {record["detail"]["id"],record["previous"]["id"]}
    elif "auto_remove_early_base" in journal:
        early = _validate_auto_remove_early_base(journal["auto_remove_early_base"],journal)
        record = early["record"]
        restored = record["phase"] == "restored"
        # Comparison-only predecessor fields, not another runtime record.
        handoff = {"owner":journal["native_owner"],"committed_wal_sha256":early["wal_sha256"],
            "pending_record":{"detail":record["previous" if restored else "detail"],
                              "manifest":record["previous_manifest" if restored else "manifest"]}}
        used = {record["detail"]["id"],journal["native_owner"]["id"]}
        if "previous" in record:
            used.add(record["previous"]["id"])
        if early["trial"] is not None:
            used.add(early["trial"]["owner"]["id"])
    else:
        handoff = _validate_auto_remove_handoff(journal.get("auto_remove_handoff"),journal)
        used = {handoff["owner"]["id"],journal["native_owner"]["id"],
                journal["trial_binding"]["owner"]["id"]}
    completed = journal.get("auto_remove_cold_completed",[])
    if (type(completed) is not list or len(completed) > 32 or
            ("auto_remove_cold_completed" in journal and not completed)):
        raise TransactionError("invalid Auto Remove completed cold history")
    for entry in completed:
        if (type(entry) is not dict or set(entry) != {"handoff","failures"} or
                type(entry["handoff"]) is not dict or
                type(entry["handoff"].get("pending_record")) is not dict or
                type(entry["failures"]) is not list):
            raise TransactionError("invalid Auto Remove completed cold cycle")
        final = entry["handoff"]
        pending = final["pending_record"]
        context = handoff,frozenset(used)
        cycle = {"auto_remove_cold_successor":pending.get("auto_remove_cold_successor")}
        if entry["failures"]:
            cycle["auto_remove_cold_failures"] = entry["failures"]
        _validate_auto_remove_cold_handoff(final,cycle,_context=context)
        failures = _validate_auto_remove_cold_failures(cycle,_context=context)
        if (pending.get("previous") != handoff["pending_record"]["detail"] or
                pending.get("previous_manifest") != handoff["pending_record"]["manifest"]):
            raise TransactionError("Auto Remove completed cold predecessor changed")
        used.update(record["detail"]["id"] for record in failures)
        used.add(final["owner"]["id"])
        handoff = final
    return handoff,frozenset(used)


def _validate_auto_remove_cold_successor(pin: object, journal: dict, *, _context=None) -> dict:
    """Immutable successor correlation, never a runtime/Start authority."""
    handoff,used = _auto_remove_cold_predecessor(journal) if _context is None else _context
    if type(pin) is not dict or set(pin) != {
            "owner","seal_sha256","prior_wal_sha256","retired_tree_sha256","managed"}:
        raise TransactionError("invalid Auto Remove cold successor pin")
    owner = _validate_native_owner(pin["owner"])
    if (owner["page"] != "strategies" or owner["candidate"] != handoff["owner"]["candidate"] or
            owner["id"] in used or
            pin["prior_wal_sha256"] != handoff["committed_wal_sha256"] or
            any(type(pin[key]) is not str or re.fullmatch(r"[a-f0-9]{64}",pin[key]) is None
                for key in ("seal_sha256","prior_wal_sha256","retired_tree_sha256"))):
        raise TransactionError("foreign Auto Remove cold successor pin")
    managed = pin["managed"]
    if (type(managed) is not list or len(managed) != 2 or
            any(type(row) is not list or len(row) != 2 or
                type(row[1]) is not str or re.fullmatch(r"[a-f0-9]{64}",row[1]) is None
                for row in managed) or
            [row[0] for row in managed] !=
                ["managed/hostlist-youtube.txt","managed/hostlist-user.txt"]):
        raise TransactionError("invalid Auto Remove cold successor managed pins")
    return dict(pin)


def _validate_auto_remove_cold_failures(journal: dict, *, _context=None) -> tuple:
    """Bounded comparison history, not an alternative common WAL."""
    failures = journal.get("auto_remove_cold_failures", [])
    if type(failures) is not list or len(failures) > 32 or (
            "auto_remove_cold_failures" in journal and not failures):
        raise TransactionError("invalid Auto Remove cold failure history")
    if not failures:
        return ()
    context = _auto_remove_cold_predecessor(journal) if _context is None else _context
    handoff,_ = context
    selected = _validate_auto_remove_cold_successor(journal.get("auto_remove_cold_successor"),journal,_context=context)
    seen = {selected["owner"]["id"]}
    for failure in failures:
        if (type(failure) is not dict or failure.get("phase") != "auto-remove-cold-failed" or
                type(failure.get("detail")) is not dict or
                type(failure.get("manifest")) is not dict or
                type(failure.get("auto_remove_cold_activation")) is not dict or
                failure["auto_remove_cold_activation"].get("launch_claimed") is not True):
            raise TransactionError("invalid Auto Remove cold failed snapshot")
        pin = _validate_auto_remove_cold_successor(failure.get("auto_remove_cold_successor"),journal,_context=context)
        owner = pin["owner"]
        if (owner["id"] in seen or
                {key:failure["detail"].get(key) for key in owner} != owner or
                failure["manifest"].get("seal_sha256") != pin["seal_sha256"] or
                pin["retired_tree_sha256"] != selected["retired_tree_sha256"] or
                pin["managed"] != selected["managed"] or
                failure.get("previous") != handoff["pending_record"]["detail"] or
                failure.get("previous_manifest") != handoff["pending_record"]["manifest"] or
                len(json.dumps(failure,sort_keys=True,separators=(",",":"),ensure_ascii=True)) > 8192):
            raise TransactionError("foreign Auto Remove cold failed snapshot")
        seen.add(owner["id"])
    return tuple(failures)


def _validate_auto_remove_cold_handoff(pin: object, journal: dict, *, _context=None) -> dict:
    selected = _validate_auto_remove_cold_successor(journal.get("auto_remove_cold_successor"),journal,_context=_context)
    if (type(pin) is not dict or set(pin) != {
            "owner","seal_sha256","pending_wal_sha256","committed_wal_sha256","pending_record"} or
            pin["owner"] != selected["owner"] or pin["seal_sha256"] != selected["seal_sha256"] or
            any(type(pin[key]) is not str or re.fullmatch(r"[a-f0-9]{64}",pin[key]) is None
                for key in ("pending_wal_sha256","committed_wal_sha256"))):
        raise TransactionError("invalid Auto Remove cold handoff")
    pending = pin["pending_record"]
    if (type(pending) is not dict or pending.get("phase") != "auto-remove-cold-epoch-finalizing" or
            pending.get("auto_remove_cold_successor") != selected or
            type(pending.get("auto_remove_cold_activation")) is not dict or
            pending["auto_remove_cold_activation"].get("launch_claimed") is not True or
            type(pending.get("auto_remove_cold_staged")) is not dict or
            type(pending.get("detail")) is not dict or
            {key:pending["detail"].get(key) for key in pin["owner"]} != pin["owner"] or
            type(pending.get("manifest")) is not dict or
            pending["manifest"].get("seal_sha256") != selected["seal_sha256"]):
        raise TransactionError("invalid Auto Remove cold handoff snapshot")
    terminal = {key:value for key,value in pending.items() if key not in (
        "auto_remove_cold_successor","auto_remove_cold_activation","auto_remove_cold_staged")}
    terminal["phase"] = "committed"
    def canonical(value):
        return (json.dumps(value,sort_keys=True,separators=(",",":"),
                           ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")
    try:
        raw = canonical(pending)
        if (len(raw) > 8192 or sha256(raw) != pin["pending_wal_sha256"] or
                sha256(canonical(terminal)) != pin["committed_wal_sha256"]):
            raise TransactionError("Auto Remove cold handoff snapshot changed")
    except (ValueError,TypeError,RecursionError) as exc:
        raise TransactionError("invalid Auto Remove cold handoff snapshot") from exc
    return dict(pin)


def _remove_inode(path: Path) -> dict:
    """Observe the original filesystem inode, not just its Lua/BIN bytes.

    Quarantine and recovery MUST rename this very inode back. Rewriting a
    backup with _write_atomic would silently lose ACLs, flags, ownership and
    timestamps even if the SHA-256 digest still matched.
    """
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise TransactionError("unsafe or multiply linked Remove resource")
    return {
        "dev": info.st_dev, "ino": info.st_ino,
        "mode": stat.S_IMODE(info.st_mode),
        "uid": info.st_uid, "gid": info.st_gid,
        "size": info.st_size, "mtime_ns": info.st_mtime_ns,
        "flags": getattr(info, "st_flags", 0),
    }


def _validate_remove_inodes(inodes: object, previous: dict) -> dict:
    names = {"dev", "ino", "mode", "uid", "gid", "size", "mtime_ns", "flags"}
    if not isinstance(inodes, dict) or set(inodes) != set(previous):
        raise TransactionError("missing or mismatched original Remove inode witnesses")
    for name, record in inodes.items():
        if (not resource_path(name) or not isinstance(record, dict) or
                set(record) != names or
                any(type(value) is not int for value in record.values()) or
                record["ino"] <= 0 or record["dev"] < 0 or
                not 0 <= record["mode"] <= 0o7777 or
                min(record["uid"], record["gid"], record["size"], record["flags"]) < 0):
            raise TransactionError("invalid original Remove inode witness")
    return inodes


def _write_remove_phase(work: Path, phase: str, previous: dict, head: str,
                        native_owner: dict, inodes: dict,
                        *, new_owner: dict | None = None,
                        trial_binding: dict | None = None) -> None:
    # Single resource journal: verified old-owner rollback until COMMITTING;
    # after COMMITTING, only forward completion of the proven new owner.
    data = {
        "schema": SCHEMA, "mode": "remove", "phase": phase,
        "previous": previous, "incoming": {}, "source_commit": head,
        "native_owner": _validate_native_owner(native_owner),
        "original_inodes": _validate_remove_inodes(inodes, previous),
    }
    if trial_binding is not None:
        if phase != "committing":
            raise TransactionError("native Remove trial binding cannot be rewritten")
        data["trial_binding"] = _validate_trial_binding(trial_binding, data["native_owner"])
    if phase == "committing":
        current = _load_journal(work)
        if "rollback_intent" in current:
            raise TransactionError("Remove rollback already selected")
        new = _validate_native_owner(new_owner)
        if (new["id"] == data["native_owner"]["id"] or
                new["page"] != "strategies" or new["candidate"] != data["native_owner"]["candidate"] or
                (trial_binding is not None and data["trial_binding"]["owner"] != new)):
            raise TransactionError("Remove commit did not prove exact native trial owner")
        data["new_native_owner"] = new
    elif new_owner is not None:
        raise TransactionError("new owner may only be sealed at Remove commit")
    _json_write(work / "journal.json", data)


def _quarantine_path(root: Path) -> Path:
    return root / QUARANTINE_NAME


def _move_to_quarantine(root: Path, previous: dict, inodes: dict) -> None:
    """Rename attested extras out of the two active resource directories.

    The quarantine is INSIDE the original runtime filesystem: no EXDEV
    fallback, no second copy/move mechanism. The separate already-durable
    transaction/backup remains the authority for crash recovery.
    """
    q = _quarantine_path(root)
    if q.exists() or q.is_symlink():
        raise TransactionError("RECOVERY_REQUIRED: resource quarantine already exists")
    q.mkdir(mode=0o700)
    _sync_dir(root)
    for name, digest in sorted(previous.items()):
        source = validate_runtime_path(root, name)
        if (source.is_symlink() or not source.is_file() or
                _remove_inode(source) != inodes[name] or
                sha256(source.read_bytes()) != digest or
                _remove_inode(source) != inodes[name]):
            raise TransactionError("resource changed before quarantine: " + name)
        dest = _safe_subdir(q, name)
        if dest.exists() or dest.is_symlink():
            raise TransactionError("unsafe quarantine destination: " + name)
        os.replace(source, dest)
        _sync_dir(source.parent)
        _sync_dir(dest.parent)
        if _remove_inode(dest) != inodes[name]:
            raise TransactionError("original Remove inode changed after quarantine: " + name)


def _inspect_quarantine(root: Path, previous: dict) -> Path | None:
    q = _quarantine_path(root)
    if q.is_symlink():
        raise TransactionError("RESTORE_FAILED: quarantine is a symlink")
    if not q.exists():
        return None
    if not q.is_dir():
        raise TransactionError("RESTORE_FAILED: invalid quarantine directory")
    expected = set(previous)
    allowed_dirs = {"lua", "files", "files/fake"}
    for item in q.rglob("*"):
        rel = item.relative_to(q).as_posix()
        if item.is_symlink():
            raise TransactionError("RESTORE_FAILED: quarantine contains a symlink")
        if item.is_dir():
            if rel not in allowed_dirs:
                raise TransactionError("RESTORE_FAILED: foreign quarantine directory")
        elif rel not in expected or not item.is_file() or sha256(item.read_bytes()) != previous[rel]:
            raise TransactionError("RESTORE_FAILED: foreign quarantine resource")
    return q


def _clear_quarantine(root: Path, previous: dict) -> None:
    q = _inspect_quarantine(root, previous)
    if q is not None:
        shutil.rmtree(q)
        _sync_dir(root)


def _restore_remove(root: Path, work: Path, previous: dict, inodes: dict) -> None:
    """Return ONLY the original hardlink-free inodes through atomic rename.

    An absent source/foreign inode cannot be reconstructed faithfully from
    byte backups (ACLs and flags are not recoverable): retain the journal and
    report RESTORE_FAILED instead of pretending metadata was restored.
    """
    _validate_remove_inodes(inodes, previous)
    q = _inspect_quarantine(root, previous)
    moves = []
    # Verify the ENTIRE set before the first rename; a partial failure still
    # leaves the journal and permits an idempotent retry.
    for name, digest in sorted(previous.items()):
        _verified_staging(work, "backup", name, digest)
        target = validate_runtime_path(root, name)
        source = q / name if q is not None else None
        if source is not None and (source.exists() or source.is_symlink()):
            if (source.is_symlink() or target.exists() or target.is_symlink() or
                    _remove_inode(source) != inodes[name] or
                    sha256(source.read_bytes()) != digest):
                raise TransactionError("RESTORE_FAILED: foreign or changed Remove inode: " + name)
            moves.append((source, target))
        elif (target.is_symlink() or not target.is_file() or
              _remove_inode(target) != inodes[name] or
              sha256(target.read_bytes()) != digest):
            raise TransactionError("RESTORE_FAILED: original Remove inode missing: " + name)
    for source, target in moves:
        os.replace(source, target)
        _sync_dir(source.parent)
        _sync_dir(target.parent)


def _verified_staging(work: Path, folder: str, name: str, digest: str) -> bytes:
    path = work / folder / name
    if path.is_symlink() or not path.is_file():
        raise TransactionError(f"required {folder} copy is absent: {name}")
    data = path.read_bytes()
    if sha256(data) != digest:
        raise TransactionError(f"{folder} copy checksum mismatch: {name}")
    return data


def _current_is_approved(path: Path, old: str | None, new: str | None) -> bool:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        return False
    if not path.exists():
        return old is None or new is None
    current = sha256(path.read_bytes())
    return current in {old, new}


def _publish(root: Path, work: Path, previous: dict, incoming: dict) -> None:
    for name in sorted(set(previous) | set(incoming)):
        target = validate_runtime_path(root, name)
        if not _current_is_approved(target, previous.get(name), incoming.get(name)):
            raise TransactionError(f"resource changed during publication: {name}")
        if name in incoming:
            body = _verified_staging(work, "staged", name, incoming[name])
            if target.exists() and sha256(target.read_bytes()) == incoming[name]:
                continue
            _write_atomic(target, body)
        elif target.exists():
            target.unlink()
            _sync_dir(target.parent)


def _restore(root: Path, work: Path, previous: dict, incoming: dict) -> None:
    # Never overwrite arbitrary bytes that appeared after the original snapshot.
    for name in sorted(set(previous) | set(incoming)):
        path = validate_runtime_path(root, name)
        if not _current_is_approved(path, previous.get(name), incoming.get(name)):
            raise TransactionError(f"RESTORE_FAILED: foreign bytes at {name}")
    for name in sorted(set(previous) | set(incoming)):
        target = validate_runtime_path(root, name)
        if name in previous:
            data = _verified_staging(work, "backup", name, previous[name])
            if not target.exists() or sha256(target.read_bytes()) != previous[name]:
                _write_atomic(target, data)
        elif target.exists():
            target.unlink()
            _sync_dir(target.parent)


def _rollback_metadata(state: Path, work: Path) -> None:
    old = work / "previous-installed.json"
    target = state / "installed.json"
    if old.is_symlink():
        raise TransactionError("RESTORE_FAILED: metadata backup is a symlink")
    if old.is_file():
        _write_atomic(target, old.read_bytes())
    elif target.exists():
        target.unlink()
        _sync_dir(state)


def _load_journal(work: Path) -> dict:
    journal = work / "journal.json"
    if journal.is_symlink() or not journal.is_file():
        raise TransactionError("recovery journal is absent or unsafe")
    try:
        data = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TransactionError("recovery journal is unreadable") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise TransactionError("invalid recovery journal")
    previous, incoming = data.get("previous"), data.get("incoming")
    if not isinstance(previous, dict) or not isinstance(incoming, dict):
        raise TransactionError("incomplete recovery journal")
    for entries in (previous, incoming):
        for name, digest in entries.items():
            if not resource_path(name) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise TransactionError("unsafe recovery entry")
    return data


def attest_quarantined_remove_trial(root: Path, state: Path) -> dict:
    """Read-only exact resource boundary of the existing Remove trial.

    All original inodes must still be recoverable, and the active resource
    directories must contain only the pinned Git HEAD. No new journal,
    filesystem repair, native owner selection or lifecycle authority.
    """
    work = state / "transaction"
    if (state.is_symlink() or not state.is_dir() or
            work.is_symlink() or not work.is_dir()):
        raise TransactionError("missing or unsafe Remove trial state")
    journal = _load_journal(work)
    if (set(journal) - {"trial_binding"} != {"schema", "mode", "phase", "previous", "incoming",
                         "source_commit", "native_owner", "original_inodes"} or
            journal["mode"] != "remove" or journal["phase"] != "restarting" or
            journal["incoming"] or not journal["previous"]):
        raise TransactionError("Remove trial requires complete restarting journal")
    owner = _validate_native_owner(journal["native_owner"])
    if "trial_binding" in journal:
        _validate_trial_binding(journal["trial_binding"], owner)
    previous = journal["previous"]
    inodes = _validate_remove_inodes(journal["original_inodes"], previous)
    if _remove_head(root, "git") != journal["source_commit"]:
        raise TransactionError("Remove trial upstream revision changed")
    upstream = tracked_resources(root)
    if set(upstream) & set(previous) or installed_resources(root) != upstream:
        raise TransactionError("Remove trial requires exact upstream resource set")
    q = _inspect_quarantine(root, previous)
    if q is None:
        raise TransactionError("Remove trial quarantine is absent")
    for name, digest in sorted(previous.items()):
        _verified_staging(work, "backup", name, digest)
        source = q / name
        target = validate_runtime_path(root, name)
        if (target.exists() or target.is_symlink() or source.is_symlink() or
                not source.is_file() or _remove_inode(source) != inodes[name] or
                sha256(source.read_bytes()) != digest or _remove_inode(source) != inodes[name]):
            raise TransactionError("Remove trial original quarantine inode changed")
    if (_load_journal(work) != journal or _remove_head(root, "git") != journal["source_commit"] or
            tracked_resources(root) != upstream or installed_resources(root) != upstream or
            _inspect_quarantine(root, previous) != q):
        raise TransactionError("Remove trial resource witness changed")
    return {"owner": owner, "journal": journal, "upstream": upstream}


def attest_remove_rollback_resources(root: Path, state: Path, *,
                                     restored: bool = False, _early: bool = False) -> dict:
    """Prove the original inode set across an interrupted reverse rename.

    Only a durably selected rollback can use this witness. The same pinned
    Git HEAD, bytes, original inode identities and backup copies must
    remain intact; each extra exists in exactly one of its two locations.
    No copy reconstruction or irreversible resource deletion.
    """
    work = state / "transaction"
    if (type(restored) is not bool or type(_early) is not bool or (_early and restored) or
            state.is_symlink() or not state.is_dir() or
            work.is_symlink() or not work.is_dir()):
        raise TransactionError("unsafe Remove rollback state")

    def observe():
        journal = _load_journal(work)
        extensions = {"auto_remove_handoff","auto_remove_cold_successor","auto_remove_cold_handoff",
                      "auto_remove_cold_failures","auto_remove_cold_completed","auto_remove_early_base"}
        early = "auto_remove_early_base" in journal
        required = {"schema","mode","phase","previous","incoming","source_commit","native_owner","original_inodes"}
        if not (_early or early):
            required |= {"trial_binding","rollback_intent"}
        optional = extensions | ({"trial_binding","rollback_intent"} if _early or early else set())
        if (not required <= set(journal) or set(journal)-required-optional or
                journal["mode"] != "remove" or journal["incoming"] or not journal["previous"] or
                (journal["phase"] not in ("stopping","publishing","restarting") if _early
                 else journal["phase"] != "restarting") or
                (not _early and journal.get("rollback_intent") is not True) or
                (_early and (extensions & journal.keys() or
                    ("rollback_intent" in journal and journal["rollback_intent"] is not True) or
                    ("trial_binding" in journal and journal["phase"] != "restarting")))):
            raise TransactionError("Remove rollback requires durable rollback intent")
        old = _validate_native_owner(journal["native_owner"])
        if "trial_binding" in journal:
            _validate_trial_binding(journal["trial_binding"],old)
        if early:
            _validate_auto_remove_early_base(journal["auto_remove_early_base"],journal)
        if "auto_remove_handoff" in journal:
            _validate_auto_remove_handoff(journal["auto_remove_handoff"],journal)
            if not restored:
                raise TransactionError("Auto Remove handoff requires returned resources")
        if "auto_remove_cold_completed" in journal and "auto_remove_cold_successor" not in journal:
            raise TransactionError("Auto Remove completed history requires selected successor")
        if "auto_remove_cold_successor" in journal:
            _validate_auto_remove_cold_successor(journal["auto_remove_cold_successor"],journal)
            if not restored:
                raise TransactionError("Auto Remove cold successor requires returned resources")
        if "auto_remove_cold_failures" in journal:
            _validate_auto_remove_cold_failures(journal)
            if not restored:
                raise TransactionError("Auto Remove cold failures require returned resources")
        if "auto_remove_cold_handoff" in journal:
            _validate_auto_remove_cold_handoff(journal["auto_remove_cold_handoff"],journal)
            if not restored:
                raise TransactionError("Auto Remove cold handoff requires returned resources")
        previous = journal["previous"]
        inodes = _validate_remove_inodes(journal["original_inodes"], previous)
        if _remove_head(root, "git") != journal["source_commit"]:
            raise TransactionError("Remove rollback upstream revision changed")
        upstream = tracked_resources(root)
        if set(upstream) & set(previous):
            raise TransactionError("Remove rollback upstream overlap")
        q = _inspect_quarantine(root, previous)
        locations = {}
        live = dict(upstream)
        for name, digest in sorted(previous.items()):
            _verified_staging(work, "backup", name, digest)
            target = validate_runtime_path(root, name)
            source = q / name if q is not None else None
            at_live = target.exists() or target.is_symlink()
            at_quarantine = source is not None and (source.exists() or source.is_symlink())
            if at_live == at_quarantine or (restored and not at_live):
                raise TransactionError("Remove rollback original inode location mismatch")
            path = target if at_live else source
            if (path.is_symlink() or not path.is_file() or
                    _remove_inode(path) != inodes[name] or sha256(path.read_bytes()) != digest or
                    _remove_inode(path) != inodes[name]):
                raise TransactionError("Remove rollback original inode changed")
            locations[name] = "live" if at_live else "quarantine"
            if at_live:
                live[name] = digest
        if installed_resources(root) != live:
            raise TransactionError("Remove rollback resource set changed")
        result = {"owner": old, "journal": journal, "upstream": upstream,
                  "locations": locations}
        if early and _auto_remove_early_scope(result) != journal["auto_remove_early_base"]["resource_sha256"]:
            raise TransactionError("Auto Remove early rollback resource changed")
        return result

    first = observe()
    if observe() != first:
        raise TransactionError("Remove rollback resource witness changed")
    return first



def _auto_remove_original_metadata(state: Path, work: Path) -> bytes | None:
    previous = work / "previous-installed.json"
    installed = state / "installed.json"
    if previous.is_symlink() or installed.is_symlink():
        raise TransactionError("Auto Remove metadata unsafe")
    if previous.is_file():
        if not installed.is_file() or installed.read_bytes() != previous.read_bytes():
            raise TransactionError("Auto Remove original metadata changed")
        return previous.read_bytes()
    if previous.exists() or installed.exists():
        raise TransactionError("Auto Remove unexpected metadata")
    return None


def attest_auto_remove_returned_resources(root: Path, state: Path) -> dict:
    """Read-only check; no resource return, metadata write or fsync."""
    first = attest_remove_rollback_resources(root, state, restored=True)
    metadata = _auto_remove_original_metadata(state, state / "transaction")
    if (attest_remove_rollback_resources(root, state, restored=True) != first or
            _auto_remove_original_metadata(state, state / "transaction") != metadata):
        raise TransactionError("Auto Remove restored resource evidence changed")
    return first


def attest_auto_remove_forward_resources(root: Path, state: Path, *, initial: bool = False) -> dict:
    """Read-only irreversible COMMITTING witness: never return deleted inodes."""
    work = state/"transaction"
    _safe_state(state)
    if type(initial) is not bool or work.is_symlink() or not work.is_dir():
        raise TransactionError("unsafe Auto Remove forward transaction")
    def observe():
        journal = _load_journal(work)
        required = {"schema","mode","phase","previous","incoming","source_commit",
                    "native_owner","original_inodes","trial_binding","new_native_owner"}
        extensions = {"auto_remove_forward_base","auto_remove_cold_successor",
                      "auto_remove_cold_handoff","auto_remove_cold_failures","auto_remove_cold_completed"}
        if (set(journal)-extensions != required or journal["mode"]!="remove" or
                journal["phase"]!="committing" or journal["incoming"] or not journal["previous"] or
                (initial and extensions & journal.keys()) or
                (not initial and "auto_remove_forward_base" not in journal)):
            raise TransactionError("Auto Remove forward decision required")
        old = _validate_native_owner(journal["native_owner"])
        new = _validate_native_owner(journal["new_native_owner"])
        if _validate_trial_binding(journal["trial_binding"],old)["owner"]!=new:
            raise TransactionError("Auto Remove forward binding changed")
        if not initial:
            _validate_auto_remove_forward_base(journal["auto_remove_forward_base"],journal)
            if ("auto_remove_cold_completed" in journal and "auto_remove_cold_successor" not in journal):
                raise TransactionError("Auto Remove forward history lacks successor")
            if "auto_remove_cold_successor" in journal:
                _validate_auto_remove_cold_successor(journal["auto_remove_cold_successor"],journal)
            if "auto_remove_cold_failures" in journal:
                _validate_auto_remove_cold_failures(journal)
            if "auto_remove_cold_handoff" in journal:
                _validate_auto_remove_cold_handoff(journal["auto_remove_cold_handoff"],journal)
        previous = journal["previous"]
        inodes = _validate_remove_inodes(journal["original_inodes"],previous)
        if _remove_head(root,"git")!=journal["source_commit"]:
            raise TransactionError("Auto Remove forward upstream changed")
        upstream = tracked_resources(root)
        if set(upstream)&set(previous) or installed_resources(root)!=upstream:
            raise TransactionError("Auto Remove forward upstream resources changed")
        q = _inspect_quarantine(root,previous)
        for name,digest in sorted(previous.items()):
            _verified_staging(work,"backup",name,digest)
            source = q/name if q is not None else None
            if source is not None and (source.exists() or source.is_symlink()):
                if (source.is_symlink() or _remove_inode(source)!=inodes[name] or
                        sha256(source.read_bytes())!=digest or _remove_inode(source)!=inodes[name]):
                    raise TransactionError("Auto Remove forward quarantine inode changed")
        metadata,backup = state/"installed.json",work/"previous-installed.json"
        if (metadata.is_symlink() or backup.is_symlink() or
                (backup.exists() and not backup.is_file()) or
                (metadata.exists() and (not metadata.is_file() or not backup.is_file() or
                 metadata.read_bytes()!=backup.read_bytes()))):
            raise TransactionError("Auto Remove forward metadata changed")
        # A missing inode/metadata is legitimate only after COMMITTING.
        # This stable witness does not authorize reverse rename or cleanup.
        result = {"owner":old,"journal":journal,"upstream":upstream,
                  "locations":{name:"discard-only" for name in previous}}
        if not initial and _auto_remove_forward_scope(result)!=journal["auto_remove_forward_base"]["resource_sha256"]:
            raise TransactionError("Auto Remove forward resource scope changed")
        return result
    first = observe()
    if observe()!=first:
        raise TransactionError("Auto Remove forward evidence changed")
    return first


def attest_auto_remove_cold_resources(root: Path, state: Path) -> dict:
    """Distinguish the existing rollback and irreversible forward contexts."""
    try:
        return attest_auto_remove_returned_resources(root,state)
    except TransactionError:
        journal = _load_journal(state/"transaction")
        if journal.get("phase")!="committing" or "auto_remove_forward_base" not in journal:
            raise
        return attest_auto_remove_forward_resources(root,state)


def _pin_auto_remove_forward_base(root: Path, state: Path, *, record: dict, attest) -> dict:
    before = attest_auto_remove_forward_resources(root,state,initial=True)
    journal = before["journal"]
    pin = {"record":record,"wal_sha256":sha256((json.dumps(record,sort_keys=True,
        separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")),
        "resource_sha256":_auto_remove_forward_scope(before),"trial":journal["trial_binding"],
        "direction":"forward"}
    updated = {**journal,"auto_remove_forward_base":pin}
    _validate_auto_remove_forward_base(pin,updated)
    if (not callable(attest) or attest() is not True or
            attest_auto_remove_forward_resources(root,state,initial=True)!=before):
        raise TransactionError("Auto Remove forward base preimage changed")
    _json_write(state/"transaction/journal.json",updated)
    result = {**before,"journal":updated}
    if (attest_auto_remove_forward_resources(root,state)!=result or attest() is not True or
            attest_auto_remove_forward_resources(root,state)!=result):
        raise TransactionError("Auto Remove forward base outcome uncertain")
    return result


def _pin_auto_remove_early_base(root: Path, state: Path, *, record: dict, attest) -> dict:
    """Select rollback before returning any inode, using the existing journal."""
    journal = _load_journal(state/"transaction")
    before = attest_remove_rollback_resources(root,state,
        _early="auto_remove_early_base" not in journal)
    if before["journal"] != journal:
        raise TransactionError("Auto Remove early rollback journal changed")
    def metadata():
        return _auto_remove_original_metadata(state,state/"transaction")
    original = metadata()
    pin = {"record":record,"wal_sha256":sha256((json.dumps(record,sort_keys=True,
        separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")),
        "resource_sha256":_auto_remove_early_scope(before),"trial":journal.get("trial_binding")}
    updated = {**journal,"phase":"restarting","rollback_intent":True,"auto_remove_early_base":pin}
    _validate_auto_remove_early_base(pin,updated)
    if "auto_remove_early_base" in journal and journal!=updated:
        raise TransactionError("Auto Remove early rollback base already differs")
    if (not callable(attest) or attest() is not True or metadata()!=original or
            attest_remove_rollback_resources(root,state,
                _early="auto_remove_early_base" not in journal)!=before):
        raise TransactionError("Auto Remove early rollback preimage changed")
    if journal!=updated:
        _json_write(state/"transaction/journal.json",updated)
    result = {**before,"journal":updated}
    if (attest_remove_rollback_resources(root,state)!=result or
            attest() is not True or metadata()!=original or
            attest_remove_rollback_resources(root,state)!=result):
        raise TransactionError("Auto Remove early rollback base uncertain")
    return result


def _pin_auto_remove_recovery_handoff(root: Path, state: Path, *, pin: dict, attest) -> dict:
    """Use the original resource journal before common WAL terminal publication.

    The native caller holds setup.lock/FD9/FD3/FD4 and independently proves
    final RUNNING against the actual pending WAL. No resource move/cleanup.
    A matching durable handoff is retryable without another journal write.
    """
    before = attest_auto_remove_returned_resources(root,state)
    journal = before["journal"]
    pin = _validate_auto_remove_handoff(pin,journal)
    if "auto_remove_cold_successor" in journal:
        raise TransactionError("Auto Remove cold successor already selected")
    if ("auto_remove_handoff" in journal and journal["auto_remove_handoff"] != pin):
        raise TransactionError("Auto Remove recovery handoff already differs")
    if not callable(attest) or attest() is not True or (
            attest_auto_remove_returned_resources(root,state) != before):
        raise TransactionError("Auto Remove recovery handoff evidence changed")
    result = {**before,"journal":{**journal,"auto_remove_handoff":pin}}
    if "auto_remove_handoff" not in journal:
        _json_write(state/"transaction/journal.json",result["journal"])
    if (attest_auto_remove_returned_resources(root,state) != result or
            attest() is not True or attest_auto_remove_returned_resources(root,state) != result):
        raise TransactionError("Auto Remove recovery handoff outcome uncertain")
    return result


def _pin_auto_remove_cold_successor(root: Path, state: Path, *, pin: dict, attest) -> dict:
    """Bind one qualified cold successor before any common WAL transfer."""
    before = attest_auto_remove_cold_resources(root,state)
    journal = before["journal"]
    pin = _validate_auto_remove_cold_successor(pin,journal)
    if "auto_remove_cold_successor" in journal and journal["auto_remove_cold_successor"] != pin:
        raise TransactionError("Auto Remove cold successor already differs")
    if (not callable(attest) or attest() is not True or
            attest_auto_remove_cold_resources(root,state) != before):
        raise TransactionError("Auto Remove cold successor evidence changed")
    result = {**before,"journal":{**journal,"auto_remove_cold_successor":pin}}
    if "auto_remove_cold_successor" not in journal:
        _json_write(state/"transaction/journal.json",result["journal"])
    if (attest_auto_remove_cold_resources(root,state) != result or
            attest() is not True or attest_auto_remove_cold_resources(root,state) != result):
        raise TransactionError("Auto Remove cold successor pin outcome uncertain")
    return result


def _pin_auto_remove_cold_retry(root: Path, state: Path, *, failed: dict, pin: dict, attest) -> dict:
    """Replace only the selected successor, retaining its exact failed WAL.

    An atomic resource-journal write precedes common WAL transfer. On a
    retry the old failed snapshot and exact selected pin are immutable.
    """
    before = attest_auto_remove_cold_resources(root,state)
    journal = before["journal"]
    pin = _validate_auto_remove_cold_successor(pin,journal)
    history = _validate_auto_remove_cold_failures(journal)
    if "auto_remove_cold_handoff" in journal:
        raise TransactionError("Auto Remove cold final handoff already pinned")
    if history and history[-1] == failed:
        if journal["auto_remove_cold_successor"] != pin:
            raise TransactionError("Auto Remove cold retry already selected")
        result = before
    else:
        if failed.get("auto_remove_cold_successor") != journal.get("auto_remove_cold_successor"):
            raise TransactionError("Auto Remove cold failed selection changed")
        updated = {**journal,"auto_remove_cold_successor":pin,
                   "auto_remove_cold_failures":[*history,failed]}
        _validate_auto_remove_cold_failures(updated)
        result = {**before,"journal":updated}
    if (not callable(attest) or attest() is not True or
            attest_auto_remove_cold_resources(root,state) != before):
        raise TransactionError("Auto Remove cold retry evidence changed")
    if result != before:
        _json_write(state/"transaction/journal.json",result["journal"])
    if (attest_auto_remove_cold_resources(root,state) != result or
            attest() is not True or attest_auto_remove_cold_resources(root,state) != result):
        raise TransactionError("Auto Remove cold retry pin outcome uncertain")
    return result


def _pin_auto_remove_cold_handoff(root: Path, state: Path, *, pin: dict, attest) -> dict:
    """Original resource writer; retain the selected cold successor."""
    before = attest_auto_remove_cold_resources(root,state)
    journal = before["journal"]
    pin = _validate_auto_remove_cold_handoff(pin,journal)
    if "auto_remove_cold_handoff" in journal and journal["auto_remove_cold_handoff"] != pin:
        raise TransactionError("Auto Remove cold handoff already differs")
    if (not callable(attest) or attest() is not True or
            attest_auto_remove_cold_resources(root,state) != before):
        raise TransactionError("Auto Remove cold handoff evidence changed")
    result = {**before,"journal":{**journal,"auto_remove_cold_handoff":pin}}
    if "auto_remove_cold_handoff" not in journal:
        _json_write(state/"transaction/journal.json",result["journal"])
    if (attest_auto_remove_cold_resources(root,state) != result or
            attest() is not True or attest_auto_remove_cold_resources(root,state) != result):
        raise TransactionError("Auto Remove cold handoff outcome uncertain")
    return result


def _pin_auto_remove_cold_after_terminal(root: Path, state: Path, *, completed: dict,
                                         pin: dict, attest) -> dict:
    """Atomically archive one completed cycle and select its next successor.

    Original resource journal only. The caller must independently prove
    the exact terminal STOPPED WAL, ACK retirement and fresh sealed root
    on both sides, under original setup.lock/FD9. No WAL write or Start.
    """
    before = attest_auto_remove_cold_resources(root,state)
    journal = before["journal"]
    history = journal.get("auto_remove_cold_completed",[])
    if type(completed) is not dict or set(completed) != {"handoff","failures"}:
        raise TransactionError("invalid Auto Remove completed cold selection")
    if history and history[-1] == completed:
        if (journal.get("auto_remove_cold_successor") != pin or
                "auto_remove_cold_handoff" in journal or
                "auto_remove_cold_failures" in journal):
            raise TransactionError("Auto Remove completed cold successor already differs")
        result = before
    else:
        final = _validate_auto_remove_cold_handoff(journal.get("auto_remove_cold_handoff"),journal)
        failures = _validate_auto_remove_cold_failures(journal)
        if completed != {"handoff":final,"failures":list(failures)}:
            raise TransactionError("Auto Remove completed cold history changed")
        updated = {key:value for key,value in journal.items()
            if key not in ("auto_remove_cold_handoff","auto_remove_cold_failures")}
        updated["auto_remove_cold_completed"] = [*history,completed]
        updated["auto_remove_cold_successor"] = pin
        _validate_auto_remove_cold_successor(pin,updated)
        result = {**before,"journal":updated}
    if (not callable(attest) or attest() is not True or
            attest_auto_remove_cold_resources(root,state) != before):
        raise TransactionError("Auto Remove completed cold successor evidence changed")
    if result != before:
        _json_write(state/"transaction/journal.json",result["journal"])
    if (attest_auto_remove_cold_resources(root,state) != result or
            attest() is not True or attest_auto_remove_cold_resources(root,state) != result):
        raise TransactionError("Auto Remove completed cold successor outcome uncertain")
    return result


def _finish_auto_remove_recovery_handoff(root: Path, state: Path, *, witness: dict,
                                         attest, _cold: bool = False) -> str:
    """Close only after independently proven new RUNNING.

    Original setup.lock and FD9 remain held. Rollback removes only empty
    quarantine; forward completion invokes the original irreversible
    discard routine. Neither path removes live resources, writes Config
    or starts/stops the engine. Both detach the original transaction.
    """
    before = attest_auto_remove_cold_resources(root,state)
    journal = before["journal"]
    if type(_cold) is not bool:
        raise TransactionError("invalid Auto Remove completion scope")
    forward = "auto_remove_forward_base" in journal
    if forward and not _cold:
        raise TransactionError("Auto Remove forward completion requires cold successor")
    if _cold:
        pin = _validate_auto_remove_cold_handoff(journal.get("auto_remove_cold_handoff"),journal)
    else:
        pin = _validate_auto_remove_handoff(journal.get("auto_remove_handoff"),journal)
        if {"auto_remove_cold_successor","auto_remove_cold_handoff"} & journal.keys():
            raise TransactionError("Auto Remove cold successor completion required")
    work = state/"transaction"
    retired = state/(".retired-remove-"+pin["owner"]["id"])
    if (before != witness or retired.exists() or retired.is_symlink() or
            not callable(attest) or attest() is not True or
            attest_auto_remove_cold_resources(root,state) != before):
        raise TransactionError("Auto Remove recovery completion evidence changed")
    previous = journal["previous"]
    if forward:
        # Same irreversible cleanup and journal detachment as normal Remove.
        _complete_remove_discard(root,state,work,journal,retired,
            attest=lambda: attest_auto_remove_forward_resources(root,state)==before and attest() is True)
        return "REMOVED"
    # All original resource inodes must already be live. Only an EMPTY
    # quarantine (permitted subdirectories) may be removed.
    q = _inspect_quarantine(root,previous)
    if q is not None and any(not item.is_dir() for item in q.rglob("*")):
        raise TransactionError("Auto Remove recovery quarantine is not empty")
    _clear_quarantine(root,previous)
    # Also persist a previously completed quarantine removal before
    # detaching the journal on a retry.
    _sync_dir(root)
    if (attest_auto_remove_cold_resources(root,state) != before or
            attest() is not True or attest_auto_remove_cold_resources(root,state) != before or
            retired.exists() or retired.is_symlink()):
        raise TransactionError("Auto Remove recovery completion raced")
    os.replace(work,retired)
    _sync_dir(state)
    if (work.exists() or work.is_symlink() or _load_journal(retired) != journal):
        raise TransactionError("Auto Remove recovery detachment uncertain")
    try:
        shutil.rmtree(retired)
        _sync_dir(state)
    except OSError:
        # Same retired-directory rule as original successful Remove:
        # detached evidence does not authorize rollback of the live owner.
        pass
    return "RESTORED"


def _return_auto_remove_inodes(root: Path, state: Path, witness: dict, *, attest) -> dict:
    """Original resource writer, selected only by the native tree-restored WAL.

    The caller holds setup.lock, FD9, original P2a/Config and target locks;
    its guard requalifies installed runtime, original history and actual WAL.
    This is not a resource transaction completion or a Start permit. Preserve
    the existing journal, backup, metadata and quarantine until proven Start.
    """
    if not callable(attest) or attest() is not True:
        raise TransactionError("Auto Remove restored-tree proof required")
    current = attest_remove_rollback_resources(root, state)
    if current != witness:
        raise TransactionError("Auto Remove resource witness changed before return")
    journal = current["journal"]
    work = state / "transaction"
    def metadata():
        return _auto_remove_original_metadata(state, work)

    original = metadata()
    if (attest() is not True or metadata() != original or
            attest_remove_rollback_resources(root,state) != current):
        raise TransactionError("Auto Remove resource return preimage changed")
    # Reuse the only original reverse rename path. A partial return is
    # resumable from the same inode witnesses. Never rewrite a resource.
    _restore_remove(root, work, journal["previous"], journal["original_inodes"])
    restored = attest_remove_rollback_resources(root,state,restored=True)
    # A previous cut can land after rename but before directory fsync.
    # Sync both existing parent directories even on a fully returned retry.
    quarantine = _inspect_quarantine(root,journal["previous"])
    for name in journal["previous"]:
        _sync_dir(validate_runtime_path(root,name).parent)
        if quarantine is not None and (quarantine/name).parent.is_dir():
            _sync_dir((quarantine/name).parent)
    expected = {**current, "locations":{name:"live" for name in journal["previous"]}}
    if (restored != expected or metadata() != original or attest() is not True or
            attest_remove_rollback_resources(root,state,restored=True) != restored):
        raise TransactionError("Auto Remove original resource return uncertain")
    return restored


def begin_remove_rollback(root: Path, state: Path, *, expected_trial: dict | None = None) -> dict:
    """Select rollback once; a joined failed trial must match its original witness."""
    work = state / "transaction"
    current = _load_journal(work)
    if "rollback_intent" in current:
        if expected_trial is not None:
            raise TransactionError("joined Remove rollback intent already selected")
        return attest_remove_rollback_resources(root, state)
    before = attest_quarantined_remove_trial(root, state)
    if "trial_binding" not in before["journal"] or before["journal"] != current:
        raise TransactionError("Remove rollback trial binding required")
    if expected_trial is not None and (type(expected_trial) is not dict or before != expected_trial):
        raise TransactionError("joined Remove rollback trial witness changed")
    journal = {**current, "rollback_intent": True}
    _json_write(work / "journal.json", journal)
    result = attest_remove_rollback_resources(root, state)
    if (result["journal"] != journal or result["upstream"] != before["upstream"] or
            result["owner"] != before["owner"] or
            set(result["locations"].values()) != {"quarantine"}):
        raise TransactionError("Remove rollback intent outcome uncertain")
    return result


def pin_remove_trial(root: Path, state: Path, *, owner: dict,
                     binding: dict, attest) -> dict:
    """Record the exact detached sealed candidate once, before native PREPARED.

    The native caller must hold the original setup.lock and FD9 and supply
    the existing sealed bundle and native Config proof. The resource journal
    only correlates the trial; the common WAL remains the sole runtime owner.
    """
    before = attest_quarantined_remove_trial(root, state)
    pin = _validate_trial_binding(binding, before["owner"])
    if (owner != before["owner"] or "trial_binding" in before["journal"] or
            not callable(attest) or attest() is not True):
        raise TransactionError("native Remove trial binding admission refused")
    if attest_quarantined_remove_trial(root, state) != before:
        raise TransactionError("native Remove trial binding preimage changed")
    journal = {**before["journal"], "trial_binding": pin}
    _json_write(state / "transaction/journal.json", journal)
    if (attest_quarantined_remove_trial(root, state) != {**before, "journal": journal} or
            attest() is not True):
        raise TransactionError("native Remove trial binding outcome uncertain")
    return pin


def _attest_prepared_remove(root: Path, state: Path, work: Path,
                            previous: dict, inodes: dict, owner: dict,
                            lifecycle) -> None:
    """Prove a pre-Stop Remove really left the pinned original state intact.

    PREPARED only means a durable snapshot exists. No Stop/quarantine was
    authorized yet, so there is nothing to roll back. Do not erase that
    evidence and claim RESTORED if another actor stopped the service, changed
    the native common owner, or replaced a Lua/BIN inode after the snapshot.
    Original setup.lock and FD9 are held by the caller throughout.
    """
    q = _quarantine_path(root)
    if q.exists() or q.is_symlink():
        raise TransactionError("PREPARED Remove has unexpected quarantine")
    lifecycle.assert_started()
    current_owner = getattr(lifecycle, "capture_previous_native_common_apply", None)
    if not callable(current_owner) or _validate_native_owner(current_owner()) != owner:
        raise TransactionError("PREPARED Remove previous native owner changed")
    _validate_remove_inodes(inodes, previous)
    for name, digest in sorted(previous.items()):
        _verified_staging(work, "backup", name, digest)
        current = validate_runtime_path(root, name)
        if (current.is_symlink() or not current.is_file() or
                _remove_inode(current) != inodes[name] or
                sha256(current.read_bytes()) != digest or
                _remove_inode(current) != inodes[name]):
            raise TransactionError("PREPARED Remove resource changed: " + name)
    original_metadata = work / "previous-installed.json"
    current_metadata = state / "installed.json"
    if original_metadata.is_symlink() or current_metadata.is_symlink():
        raise TransactionError("PREPARED Remove metadata is unsafe")
    if original_metadata.is_file():
        if (not current_metadata.is_file() or
                original_metadata.read_bytes() != current_metadata.read_bytes()):
            raise TransactionError("PREPARED Remove installed metadata changed")
    elif original_metadata.exists() or current_metadata.exists():
        raise TransactionError("PREPARED Remove unexpected installed metadata")


def _finish_committing_remove(root: Path, state: Path, work: Path,
                              journal: dict, lifecycle, *,
                              acceptance_fault: str | None = None) -> None:
    """Idempotent forward completion after a DURABLE healthy native trial.

    The source inodes are only discarded AFTER the authoritative shared Apply
    committed a new Started owner and this single resource journal sealed its
    new owner. Even if a cold cut occurs mid-cleanup, old inode restoration is
    never falsely attempted after original inodes may have been unlinked.
    """
    if "rollback_intent" in journal:
        raise TransactionError("committed Remove cannot contain rollback intent")
    previous = journal["previous"]
    inodes = _validate_remove_inodes(journal["original_inodes"], previous)
    new_owner = _validate_native_owner(journal.get("new_native_owner"))
    old_owner = _validate_native_owner(journal.get("native_owner"))
    if (new_owner["id"] == old_owner["id"] or new_owner["page"] != "strategies" or
            new_owner["candidate"] != old_owner["candidate"] or
            ("trial_binding" in journal and
             _validate_trial_binding(journal["trial_binding"], old_owner)["owner"] != new_owner)):
        raise TransactionError("committed Remove native trial owner mismatch")
    # A new bound trial must match the common WAL and its actual seal
    # BEFORE cold Start or irreversible cleanup. Keep legacy unpinned
    # transactions readable for recovery; never create a new unpinned one.
    def verify_binding():
        if "trial_binding" in journal:
            verify = getattr(lifecycle, "verify_remove_committed_binding", None)
            if not callable(verify):
                raise TransactionError("native Remove committed binding verifier unavailable")
            verify(new_owner, journal["trial_binding"])
    verify_binding()
    retired = state / (".retired-remove-" + new_owner["id"])
    if retired.exists() or retired.is_symlink():
        raise TransactionError("retired Remove journal destination already exists")
    if _remove_head(root, "git") != journal["source_commit"]:
        raise TransactionError("upstream Git HEAD changed after Remove commit")
    if installed_resources(root) != tracked_resources(root):
        raise TransactionError("non-upstream or modified resources after Remove commit")
    q = _inspect_quarantine(root, previous)
    for name, digest in sorted(previous.items()):
        _verified_staging(work, "backup", name, digest)
        source = q / name if q is not None else None
        if source is not None and (source.exists() or source.is_symlink()):
            if (source.is_symlink() or _remove_inode(source) != inodes[name] or
                    sha256(source.read_bytes()) != digest or
                    _remove_inode(source) != inodes[name]):
                raise TransactionError("committed Remove quarantine inode changed: " + name)
    installed_file = state / "installed.json"
    backup = work / "previous-installed.json"
    if installed_file.is_symlink() or backup.is_symlink():
        raise TransactionError("unsafe committed Remove metadata")
    if installed_file.exists():
        if not backup.is_file() or installed_file.read_bytes() != backup.read_bytes():
            raise TransactionError("committed Remove managed metadata changed")
    elif backup.exists() and not backup.is_file():
        raise TransactionError("unsafe committed Remove metadata backup")

    # A power cut can leave the already committed new common owner Stopped.
    # Reboot exclusively via original shared Apply boot, after its own
    # Stopped attestation; foreign/mixed process and IPFW remain fail-closed.
    try:
        lifecycle.assert_started()
    except Exception:
        lifecycle.assert_stopped()
        lifecycle.start()
        lifecycle.assert_started()
    capture = getattr(lifecycle, "capture_previous_native_common_apply", None)
    if not callable(capture) or _validate_native_owner(capture()) != new_owner:
        raise TransactionError("committed Remove native owner is not attested")
    verify_binding()

    def attest():
        lifecycle.assert_started()
        if _validate_native_owner(capture()) != new_owner:
            raise TransactionError("committed native owner drifted during finalization")
        verify_binding()
        return _load_journal(work)==journal
    _complete_remove_discard(root,state,work,journal,retired,attest=attest,
                             acceptance_fault=acceptance_fault)


def _complete_remove_discard(root: Path,state: Path,work: Path,journal: dict,retired: Path,
                             *,attest,acceptance_fault: str | None = None) -> None:
    """The original irreversible file deletion and terminal journal detach."""
    if journal.get("phase")!="committing" or "rollback_intent" in journal or not callable(attest) or attest() is not True:
        raise TransactionError("committed Remove discard witness refused")
    previous = journal["previous"]
    inodes = _validate_remove_inodes(journal["original_inodes"],previous)
    q = _inspect_quarantine(root,previous)
    installed_file = state/"installed.json"
    if installed_file.exists():
        installed_file.unlink()
        _sync_dir(state)
    if acceptance_fault == "interrupt-after-first-committed-inode":
        # Owner-console R4 only: new native owner + durable journal proven.
        # A missing original inode CANNOT be rolled back by copying bytes.
        if q is None:
            raise TransactionError("R4 quarantine missing after native commit")
        first_name = next((name for name in sorted(previous)
                           if (q / name).is_file()), None)
        if first_name is None:
            raise TransactionError("R4 requires an original quarantined inode")
        first = q / first_name
        if (first.is_symlink() or _remove_inode(first) != inodes[first_name] or
                sha256(first.read_bytes()) != previous[first_name] or
                _remove_inode(first) != inodes[first_name]):
            raise TransactionError("R4 first original inode changed")
        first.unlink()
        _sync_dir(first.parent)
        raise KeyboardInterrupt("OWNER_ACCEPTANCE_INTERRUPTED_AFTER_FIRST_COMMITTED_INODE")
    _clear_quarantine(root, previous)
    if installed_resources(root) != tracked_resources(root):
        raise TransactionError("post-commit upstream resources changed")
    if (attest() is not True or _load_journal(work)!=journal or
            retired.exists() or retired.is_symlink()):
        raise TransactionError("committed native owner drifted during finalization")
    _sync_dir(root)

    # Atomic detachment from the pending journal path is a durable terminal
    # receipt. A crash while deleting retired backups cannot block Start or
    # make an already committed removal look like an unproven rollback.
    os.replace(work, retired)
    _sync_dir(state)
    if work.exists() or work.is_symlink() or _load_journal(retired)!=journal:
        raise TransactionError("committed Remove detachment uncertain")
    try:
        shutil.rmtree(retired)
        _sync_dir(state)
    except OSError:
        # Private 0700 retired evidence can be inspected later. The new
        # native owner is already verified; it must not be rolled back.
        pass


def recover(root: Path, state: Path, lifecycle) -> str:
    """Must be called under the SAME setup and lifecycle locks as install."""
    _safe_state(state)
    work = state / "transaction"
    if not work.exists():
        return "NO_RECOVERY_NEEDED"
    journal = _load_journal(work)
    previous, incoming = journal["previous"], journal["incoming"]
    is_remove = journal.get("mode") == "remove"
    if journal.get("mode", "install") not in ("install", "remove"):
        raise TransactionError("unknown recovery transaction mode")
    if is_remove and incoming:
        raise TransactionError("invalid remove recovery journal")
    auto_handoff = bool({"auto_remove_handoff","auto_remove_cold_successor",
        "auto_remove_cold_handoff","auto_remove_cold_failures","auto_remove_cold_completed"} & journal.keys())
    early = "auto_remove_early_base" in journal
    forward = "auto_remove_forward_base" in journal
    if forward and (not is_remove or journal.get("phase")!="committing" or early or
            "auto_remove_handoff" in journal or "rollback_intent" in journal):
        raise TransactionError("invalid Auto Remove forward obligation")
    if not forward and (auto_handoff or early) and (not is_remove or journal.get("phase") != "restarting" or
            journal.get("rollback_intent") is not True or ("trial_binding" not in journal and not early) or
            not callable(getattr(lifecycle,"recover_auto_remove_native_common_apply",None))):
        raise TransactionError("AUTO_REMOVE_RECOVERY_HANDOFF_PENDING")
    native_owner = _validate_native_owner(journal.get("native_owner")) if is_remove else None
    inodes = _validate_remove_inodes(journal.get("original_inodes"), previous) if is_remove else None
    if is_remove and "rollback_intent" in journal and (
            journal.get("phase") != "restarting" or ("trial_binding" not in journal and not early) or
            journal["rollback_intent"] is not True):
        raise TransactionError("invalid native Remove rollback intent")
    if is_remove and "trial_binding" in journal:
        if journal.get("phase") not in ("restarting", "committing"):
            raise TransactionError("native Remove trial binding outside its phase")
        _validate_trial_binding(journal["trial_binding"], native_owner)
    if is_remove and journal.get("phase") == "committing":
        try:
            resume = getattr(lifecycle,"recover_committing_auto_remove_native_common_apply",None)
            if callable(resume):
                result = resume(native_owner)
                if result=="REMOVED":
                    if (work.exists() or work.is_symlink() or _quarantine_path(root).exists() or
                            _quarantine_path(root).is_symlink() or installed_resources(root)!=tracked_resources(root)):
                        raise TransactionError("Auto Remove forward completion retained resources")
                    return result
                if result!="NOT_APPLICABLE" or forward or _load_journal(work)!=journal:
                    raise TransactionError("Auto Remove forward obligation pending")
            elif forward:
                raise TransactionError("Auto Remove forward recovery route unavailable")
            _finish_committing_remove(root, state, work, journal, lifecycle)
            return "REMOVED"
        except Exception as exc:
            raise TransactionError(f"RESTORE_FAILED: committed Remove finalization: {exc}") from exc
    if is_remove and "new_native_owner" in journal:
        raise TransactionError("foreign new owner in pre-commit Remove journal")
    try:
        if is_remove and journal.get("phase") == "restarting":
            resume_auto = getattr(lifecycle,"recover_auto_remove_native_common_apply",None)
            if callable(resume_auto):
                # A durable handoff is already beyond reverse rename.
                # Preserve the original restored-only guard instead of
                # reopening the earlier quarantine/partial-return path.
                rollback = (attest_auto_remove_returned_resources(root,state) if auto_handoff else
                            attest_remove_rollback_resources(root,state) if early else
                            begin_remove_rollback(root,state) if "trial_binding" in journal else None)
                if rollback is not None:
                    journal = rollback["journal"]
                result = resume_auto(native_owner)
                if result == "RESTORED":
                    if (work.exists() or work.is_symlink() or
                            _quarantine_path(root).exists() or _quarantine_path(root).is_symlink()):
                        raise TransactionError("Auto Remove completion retained transaction or quarantine")
                    return "RESTORED"
                if result != "NOT_APPLICABLE" or auto_handoff or early or _load_journal(work) != journal:
                    raise TransactionError("AUTO_REMOVE_RECOVERY_HANDOFF_PENDING")
            elif auto_handoff or early:
                raise TransactionError("AUTO_REMOVE_RECOVERY_HANDOFF_PENDING")
        if journal.get("phase") == "completed":
            raise TransactionError("completed journal requires post-commit audit")
        if journal.get("phase") == "prepared":
            # No mutation was scheduled, but original runtime/resource state
            # must still be attested before discarding the recovery evidence.
            if is_remove:
                _attest_prepared_remove(root, state, work, previous, inodes,
                                        native_owner, lifecycle)
        else:
            # A native Remove trial can replace the shared Apply owner. Blind
            # start() may then boot the *new* sealed release, not the prior
            # Config/runtime/Voice owner. Refuse before Stop when the original
            # owner-specific recovery callback is unavailable.
            restore_native = getattr(lifecycle, "restore_previous_native_common_apply", None)
            if is_remove and not callable(restore_native):
                raise TransactionError("native Remove rollback route is not available")
            if is_remove:
                # Select recovery before native Stop or any reverse rename.
                # A cut after this write cannot reopen the forward trial.
                rollback = (begin_remove_rollback(root, state)
                            if "trial_binding" in journal else None)
                if rollback is not None:
                    journal = rollback["journal"]
                # Power-cut after native common PREPARED but before ANY kernel
                # mutation: existing normal status/Stop refuse the nonterminal
                # common journal. Only the original FD9 read-only attestation
                # may close that journal, after proving the OLD stopped
                # release and empty engine/IPFW. Never skip Stop on a mere
                # status==2 or a guessed/foreign trial.
                complete_prepared = getattr(
                    lifecycle, "recover_prepared_native_common_apply", None)
                prepared_old_stopped = bool(complete_prepared(native_owner)) if (
                    journal.get("phase") == "restarting" and
                    callable(complete_prepared)) else False
                if not prepared_old_stopped:
                    try:
                        lifecycle.assert_stopped()
                    except Exception:
                        lifecycle.stop()
                        lifecycle.assert_stopped()
            else:
                lifecycle.stop()
                lifecycle.assert_stopped()
            if is_remove:
                if journal.get("phase") in ("stopping","publishing"):
                    resume_auto = getattr(lifecycle,"recover_auto_remove_native_common_apply",None)
                    if callable(resume_auto):
                        result = resume_auto(native_owner)
                        if result == "RESTORED":
                            if work.exists() or work.is_symlink() or _quarantine_path(root).exists() or _quarantine_path(root).is_symlink():
                                raise TransactionError("Auto Remove early completion retained transaction")
                            return "RESTORED"
                        if result != "NOT_APPLICABLE" or _load_journal(work)!=journal:
                            raise TransactionError("AUTO_REMOVE_RECOVERY_HANDOFF_PENDING")
                if rollback is not None:
                    attest_remove_rollback_resources(root, state)
                _restore_remove(root, work, previous, inodes)
                if rollback is not None:
                    attest_remove_rollback_resources(root, state, restored=True)
            else:
                _restore(root, work, previous, incoming)
            _rollback_metadata(state, work)
            if is_remove:
                restore_native(native_owner)
            else:
                lifecycle.start()
            lifecycle.assert_started()
            if is_remove and rollback is not None:
                attest_remove_rollback_resources(root, state, restored=True)
        if is_remove:
            _clear_quarantine(root, previous)
        shutil.rmtree(work)
        _sync_dir(state)
        return "RESTORED"
    except Exception as exc:
        # Keep all evidence and backups for a controlled retry/inspection.
        raise TransactionError(f"RESTORE_FAILED: {exc}") from exc


def install(payloads: dict[str, bytes], revision: str, root: Path,
            state: Path, lifecycle, capabilities: dict | None = None,
            reconcile: bool = False) -> dict:
    """Prepare, stop, publish, restart and prove a new native process owner.

    Not a public entrypoint: the caller owns the existing FD9 and setup lock.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise TransactionError("source revision must be an immutable Git SHA")
    if not payloads or any(not resource_path(name) or not data for name, data in payloads.items()):
        raise TransactionError("unsafe or empty publication set")
    _safe_state(state)
    work = state / "transaction"
    if work.exists() or work.is_symlink():
        raise TransactionError("RECOVERY_REQUIRED: unfinished resource transaction")
    installed_file = state / "installed.json"
    old_metadata = _owned_metadata(installed_file)
    try:
        if reconcile:
            plan = make_plan(payloads, root, installed_file)
            previous, incoming = plan["previous"], plan["incoming"]
        else:
            inspect_collisions(payloads, root, installed_file)
            previous = old_metadata["files"]
            incoming = {name: sha256(data) for name, data in payloads.items()}
    except PreflightError as exc:
        raise TransactionError(str(exc)) from exc
    # Existing native service must be genuinely running; stopped operation is
    # forbidden even if all incoming bytes are unchanged.
    old_identity = lifecycle.assert_started()
    work.mkdir(mode=0o700)
    _sync_dir(state)
    try:
        (work / "backup").mkdir(mode=0o700)
        (work / "staged").mkdir(mode=0o700)
        if installed_file.exists():
            _write_atomic(work / "previous-installed.json", installed_file.read_bytes())
        for name in previous:
            target = validate_runtime_path(root, name)
            data = target.read_bytes()
            if sha256(data) != previous[name]:
                raise TransactionError(f"managed resource drift before snapshot: {name}")
            _store_file(work / "backup", name, data)
        for name in incoming:
            _store_file(work / "staged", name, payloads[name])
        _write_phase(work, "prepared", previous, incoming, revision)
    except Exception:
        shutil.rmtree(work)
        raise
    # All resources and snapshots are durable before the first stop.
    try:
        _write_phase(work, "stopping", previous, incoming, revision)
        lifecycle.stop()
        lifecycle.assert_stopped()
        _write_phase(work, "publishing", previous, incoming, revision)
        _publish(root, work, previous, incoming)
        metadata = {
            "schema": SCHEMA, "source_commit": revision, "files": incoming,
            "capabilities": capabilities or {"schema": SCHEMA, "resources": []},
        }
        _json_write(installed_file, metadata)
        for name, digest in incoming.items():
            if sha256(validate_runtime_path(root, name).read_bytes()) != digest:
                raise TransactionError(f"post-publication mismatch: {name}")
        if reconcile:
            verified = make_plan(payloads, root, installed_file)
            if verified["removed"] or verified["previous"] != incoming:
                raise TransactionError("exact Lua/BIN set not reached after publication")
        _write_phase(work, "restarting", previous, incoming, revision)
        lifecycle.start()
        new_identity = lifecycle.assert_started()
        if not new_identity or new_identity == old_identity:
            raise TransactionError("restart did not prove a replacement service process")
        _write_phase(work, "completed", previous, incoming, revision)
        shutil.rmtree(work)
        _sync_dir(state)
        return {"status": "INSTALLED", "revision": revision,
                "lua": sum(x.startswith("lua/") for x in incoming),
                "bin": sum(x.startswith("files/fake/") for x in incoming),
                "removed": len(plan["removed"]) if reconcile else 0,
                "restarted": True}
    except Exception as exc:
        try:
            recover(root, state, lifecycle)
        except Exception as restore_error:
            raise TransactionError(f"RESTORE_FAILED after {exc}: {restore_error}") from restore_error
        raise TransactionError(f"INSTALL_FAILED_RESTORED: {exc}") from exc



def remove_with_native_trial(expected_witness: str, root: Path, state: Path,
                             lifecycle, *, config: Path = Path("/conf/config.xml"),
                             acceptance_fault: str | None = None) -> dict:
    """Remove extras with the ORIGINAL saved Config and an injected native Apply.

    This is INTERNAL and NOT connected to a GUI/configd operation. The native
    lifecycle must provide BOTH start_trial_native_common_apply() and
    restore_previous_native_common_apply(). The first must use the existing
    shared GUI Apply build/activation after quarantine; the second must
    restore the prior common owner without guessing via start()/cached boot.
    Both missing routes and a refused read-only trial admission block BEFORE
    Stop or resource mutation. Pin the
    original sealed common owner ID/page/saved Config digest inside this
    existing resource transaction journal (no second owner database).
    """
    if acceptance_fault not in (None, "fail-after-quarantine", "interrupt-after-quarantine",
                                 "interrupt-after-first-committed-inode"):
        raise TransactionError("invalid owner-acceptance fault boundary")
    if not isinstance(expected_witness, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_witness):
        raise TransactionError("invalid confirmed removal witness")
    if state.is_symlink() or (state / "transaction").exists() or (state / "transaction").is_symlink():
        raise TransactionError("RECOVERY_REQUIRED: unsafe or unfinished resource transaction")
    if _quarantine_path(root).exists() or _quarantine_path(root).is_symlink():
        raise TransactionError("RECOVERY_REQUIRED: existing resource quarantine")

    # Uses the existing real Git HEAD/Config inventory, not catalog or
    # manually copied target lists. Callers already hold setup.lock and FD9.
    try:
        plan = make_remove_plan(root, state / "installed.json", config)
    except PreflightError as exc:
        raise TransactionError(str(exc)) from exc
    if plan["witness"]["inventory_sha256"] != expected_witness:
        raise TransactionError("confirmed removal plan is stale")
    previous = {record["path"]: record["sha256"] for record in plan["remove"]}
    if not previous:
        return {"status": "NO_EXTRA_RESOURCES", "lua": 0, "bin": 0,
                "removed": 0, "restarted": False}

    # The pair is mandatory. A real trial must never pass its early safety
    # gate with a native Apply start callback but no trustworthy path back to
    # the previously sealed common owner after a later failure.
    if not callable(getattr(lifecycle, "start_trial_native_common_apply", None)):
        raise TransactionError("native common Apply trial route is not available")
    if not callable(getattr(lifecycle, "restore_previous_native_common_apply", None)):
        raise TransactionError("native common Apply rollback route is not available")

    if not callable(getattr(lifecycle, "capture_previous_native_common_apply", None)):
        raise TransactionError("native common Apply previous-owner witness route is not available")
    admission = getattr(lifecycle, "assert_remove_trial_admitted", None)
    if not callable(admission):
        raise TransactionError("native common Apply trial admission route is not available")
    old_identity = lifecycle.assert_started()
    old_owner = _validate_native_owner(lifecycle.capture_previous_native_common_apply())
    admission()
    _safe_state(state)
    work = state / "transaction"
    if work.exists() or work.is_symlink():
        raise TransactionError("RECOVERY_REQUIRED: unfinished resource transaction")
    work.mkdir(mode=0o700)
    _sync_dir(state)
    inodes = {}
    try:
        (work / "backup").mkdir(mode=0o700)
        installed_file = state / "installed.json"
        if installed_file.exists():
            metadata = _owned_metadata(installed_file)
            _write_atomic(work / "previous-installed.json", installed_file.read_bytes())
            if any(name in plan["upstream"] or
                   name not in previous or previous[name] != digest
                   for name, digest in metadata["files"].items()):
                raise TransactionError("managed resource ownership changed")
        for name, digest in previous.items():
            path = validate_runtime_path(root, name)
            body = path.read_bytes()
            if sha256(body) != digest:
                raise TransactionError("extra resource changed before snapshot")
            inode = _remove_inode(path)
            if sha256(path.read_bytes()) != digest or _remove_inode(path) != inode:
                raise TransactionError("original resource inode changed during snapshot")
            inodes[name] = inode
            _store_file(work / "backup", name, body)
        _write_remove_phase(work, "prepared", previous, plan["upstream_head"], old_owner, inodes)
    except Exception:
        shutil.rmtree(work)
        _sync_dir(state)
        raise
    committing = False
    try:
        # The binding is rechecked immediately before Stop while original
        # FD9 remains held; a stale Confirm never authorizes any file move.
        renewed = make_remove_plan(root, state / "installed.json", config)
        if renewed["witness"]["inventory_sha256"] != expected_witness:
            raise TransactionError("resource or saved Config changed during preparation")
        if _validate_native_owner(lifecycle.capture_previous_native_common_apply()) != old_owner:
            raise TransactionError("previous native common owner changed before Stop")
        for name in previous:
            if _remove_inode(validate_runtime_path(root, name)) != inodes[name]:
                raise TransactionError("original resource inode changed before Stop")
        # Recheck the same admission alongside the renewed plan/owner.
        # It never grants authority to bypass the later native trial gate.
        admission()
        _write_remove_phase(work, "stopping", previous, plan["upstream_head"], old_owner, inodes)
        lifecycle.stop()
        lifecycle.assert_stopped()
        _write_remove_phase(work, "publishing", previous, plan["upstream_head"], old_owner, inodes)
        _move_to_quarantine(root, previous, inodes)
        # Check exact resource set before invoking the same real GUI compiler.
        if installed_resources(root) != plan["upstream"]:
            raise TransactionError("quarantine did not reach exact upstream resources")
        _write_remove_phase(work, "restarting", previous, plan["upstream_head"], old_owner, inodes)
        # Only the explicit root-console acceptance route can pass these
        # controlled fault points. They still use the ORIGINAL Stop and
        # inode-quarantine/recovery machinery (no synthetic runtime).
        if acceptance_fault == "fail-after-quarantine":
            raise TransactionError("OWNER_ACCEPTANCE_FORCED_ROLLBACK")
        if acceptance_fault == "interrupt-after-quarantine":
            raise KeyboardInterrupt("OWNER_ACCEPTANCE_INTERRUPTED_AFTER_QUARANTINE")
        resource_witness = attest_quarantined_remove_trial(root, state)
        trial_id = lifecycle.start_trial_native_common_apply()
        after_trial = attest_quarantined_remove_trial(root, state)
        trial_pin = _validate_trial_binding(after_trial["journal"].get("trial_binding"), old_owner)
        if (after_trial != {**resource_witness, "journal": {
                    **resource_witness["journal"], "trial_binding": trial_pin}} or
                trial_id != trial_pin["owner"]["id"]):
            raise TransactionError("Remove trial resource or receipt identity changed during startup")
        new_identity = lifecycle.assert_started()
        if not new_identity or new_identity == old_identity:
            raise TransactionError("native trial did not produce a replacement service owner")
        if installed_resources(root) != plan["upstream"]:
            raise TransactionError("resources changed during native trial")
        # Commit exact new healthy common owner DURABLY before removing even
        # one original inode. If cut occurs later, recovery finishes forward.
        new_owner = _validate_native_owner(lifecycle.capture_previous_native_common_apply())
        if (new_owner != trial_pin["owner"] or
                attest_quarantined_remove_trial(root, state) != after_trial):
            raise TransactionError("native Remove trial did not prove the pinned common owner")
        _write_remove_phase(work, "committing", previous, plan["upstream_head"],
                            old_owner, inodes, new_owner=new_owner, trial_binding=trial_pin)
        committing = True
        _finish_committing_remove(root, state, work, _load_journal(work), lifecycle,
                                  acceptance_fault=acceptance_fault)
        return {"status": "REMOVED", "lua": plan["counts"]["lua"],
                "bin": plan["counts"]["bin"], "removed": len(previous),
                "restarted": True}
    except Exception as exc:
        if committing:
            # The success commit is irrevocable. Old original inodes may
            # already be deleted; never claim a previous-owner rollback.
            raise TransactionError("REMOVE_COMMIT_PENDING: " + str(exc)) from exc
        try:
            recovered = recover(root, state, lifecycle)
        except Exception as restore_error:
            raise TransactionError("RESTORE_FAILED after native trial: " + str(restore_error)) from restore_error
        # The resource commit fsync/receipt itself may have been interrupted
        # after publication. Actual durable phase, not this process's flag,
        # selects forward recovery; never misreport a successful rollback.
        if recovered == "REMOVED":
            return {"status": "REMOVED", "lua": plan["counts"]["lua"],
                    "bin": plan["counts"]["bin"], "removed": len(previous),
                    "restarted": True}
        if recovered != "RESTORED":
            raise TransactionError("RESTORE_FAILED: no exact Remove recovery receipt") from exc
        raise TransactionError("REMOVE_FAILED_RESTORED: " + str(exc)) from exc
