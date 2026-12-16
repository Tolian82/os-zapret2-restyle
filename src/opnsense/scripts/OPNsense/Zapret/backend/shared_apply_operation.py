#!/usr/bin/env python3
"""Single durable Strategies/Voice Apply operation, under original FD9.

No independent daemon, Config writer, IPFW ownership ledger or recovery
policy. This records the cross-resource transaction already coordinated by
the common native Apply worker. The existing lifecycle guard refuses all
ordinary mutations while this record is nonterminal or untrusted.

Only the installed root-owned FreeBSD service may call the CLI, with FD9
verified by the existing IPFW adapter. Pure class methods accept temporary
directories for fault tests; never pass an arbitrary root via production CLI.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import sys

DEFAULT_ROOT = Path("/var/db/zapret2/shared-apply")
RECORD = "operation.json"
SCHEMA = 1
EARLY_START_CAUSES = frozenset(("no-live-pid", "stability-unverified"))
IPFW_ATTACH_CAUSES = frozenset(("rule-add-rejected",))
STOP_FORCE_INTENT_STAGE = "intent"  # inert until physical S12-B2b force gate
MAX_RECORD = 8192
MAX_FOUND_PLAN = 4 * 1024 * 1024
FOUND_NAMES = ("youtube", "user", "auto")
FOUND_KIND = "sealed-five-editor-three-file-intent"
# The original journal, not a second file ledger, persists the all-three
# physical write intent BEFORE the first P2-owned rename/link.
FOUND_FILE_PHASES = frozenset(("found-files-writing", "found-files-written"))
# Config::save on OPNsense releases its native flock. The original PHP
# owner must hold Config->P2 until save returns, RELEASE P2, then reacquire
# Config->P2 for independent post-save proof. Holding P2 while attempting
# a fresh Config lock reverses lock order and risks deadlocking P2a.
FOUND_CONFIG_PHASES = frozenset(("found-config-saving", "found-config-saved"))
FOUND_POST_PHASES = frozenset(("found-files-written", *FOUND_CONFIG_PHASES))
FOUND_ROLLBACK_FROM = frozenset((*FOUND_FILE_PHASES, "found-config-saving"))
FOUND_RESTORING = "found-restoring"
MANAGED_WRITING = "managed-writing"
MANAGED_CONFIG_SAVING = "managed-config-saving"
RUNNING_AUTO_RETIRING = "running-auto-retiring"
RUNNING_AUTO_RESTORE_REQUIRED = "running-auto-restore-required"
AUTO_REMOVE_RESTORING = "auto-remove-restoring"
AUTO_REMOVE_TREE_RESTORED = "auto-remove-tree-restored"
AUTO_REMOVE_COLD_PREPARED = "auto-remove-cold-prepared"
AUTO_REMOVE_COLD_ACTIVATING = "auto-remove-cold-activating"
AUTO_REMOVE_COLD_ACTIVATED = "auto-remove-cold-activated"
AUTO_REMOVE_COLD_EPOCH_FINALIZING = "auto-remove-cold-epoch-finalizing"
AUTO_REMOVE_COLD_STAGED_PHASES = frozenset((AUTO_REMOVE_COLD_ACTIVATED,AUTO_REMOVE_COLD_EPOCH_FINALIZING))
AUTO_REMOVE_COLD_POSTINSTALL_PHASES = frozenset((AUTO_REMOVE_COLD_ACTIVATING,*AUTO_REMOVE_COLD_STAGED_PHASES))
AUTO_REMOVE_COLD_FAILED = "auto-remove-cold-failed"
AUTO_REMOVE_COLD_PHASES = frozenset((AUTO_REMOVE_COLD_PREPARED,AUTO_REMOVE_COLD_FAILED,*AUTO_REMOVE_COLD_POSTINSTALL_PHASES))
AUTO_REMOVE_RECOVERY_PREPARED = "auto-remove-recovery-prepared"
AUTO_REMOVE_S10_PREPARED_PHASES = frozenset((AUTO_REMOVE_RECOVERY_PREPARED, AUTO_REMOVE_COLD_PREPARED))
AUTO_REMOVE_RECOVERY_ACTIVATING = "auto-remove-recovery-activating"
AUTO_REMOVE_RECOVERY_ACTIVATED = "auto-remove-recovery-activated"
AUTO_REMOVE_RECOVERY_STAGED_PHASES = frozenset((AUTO_REMOVE_RECOVERY_ACTIVATING, AUTO_REMOVE_RECOVERY_ACTIVATED))
AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING = "auto-remove-recovery-epoch-finalizing"
AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES = frozenset((*AUTO_REMOVE_RECOVERY_STAGED_PHASES,
    AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING))
AUTO_REMOVE_RECOVERY_PHASES = frozenset((AUTO_REMOVE_RECOVERY_PREPARED, *AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES))
AUTO_REMOVE_RESTORE_PHASES = frozenset((AUTO_REMOVE_RESTORING, AUTO_REMOVE_TREE_RESTORED))
FOUND_RUNTIME_NEXT = {
    "found-config-saved": {"activating"},
    "activating": {"activated"},
    "activated": {"config-saved", "epoch-finalizing"},
    "config-saved": {"committed"},
    "epoch-finalizing": {"committed"},
}
FOUND_RUNTIME_PHASES = frozenset(FOUND_RUNTIME_NEXT) - {"found-config-saved"}
FOUND_NEXT = {"prepared": "found-files-writing",
              "found-files-writing": "found-files-written",
              "found-files-written": "found-config-saving",
              "found-config-saving": "found-config-saved"}
DIGEST = re.compile(r"^[a-f0-9]{64}$")
OP_ID = re.compile(r"^[a-f0-9]{32}$")
FIELD = re.compile(r"^[a-z]+(?:\.[a-z]+){1,2}$")
PAGES = frozenset(("strategies", "voice"))
PHASES = frozenset((
    "prepared", "activating", "activated", "config-saved",
    "epoch-finalizing", "committed", "restored", "restore-failed", "requires-review",
    "found-files-writing", "found-files-written",
    "found-config-saving", "found-config-saved", FOUND_RESTORING, MANAGED_WRITING,
    MANAGED_CONFIG_SAVING, RUNNING_AUTO_RETIRING, RUNNING_AUTO_RESTORE_REQUIRED,
    AUTO_REMOVE_RESTORING, AUTO_REMOVE_TREE_RESTORED, *AUTO_REMOVE_COLD_PHASES,
    *AUTO_REMOVE_RECOVERY_PHASES,
))
TERMINAL = frozenset(("committed", "restored"))
NEXT = {
    "prepared": frozenset(("activating", "restored")),
    # An activation failure may have fully restored every resource without
    # ever publishing 'activated'; mark restored only after attested rollback.
    "activating": frozenset(("activated", "restored", "requires-review", "restore-failed")),
    "activated": frozenset(("config-saved", "epoch-finalizing", "restored",
                            "restore-failed", "requires-review")),
    # The native observer never enters ordinary saved-only recovery.
    "config-saved": frozenset(("committed", "requires-review")),
    # A real native observer must finish its pretraffic epoch BEFORE
    # becoming a terminal common owner. This is the same original journal.
    "epoch-finalizing": frozenset(("committed", "requires-review")),
    "committed": frozenset(),
    "restored": frozenset(),
    "restore-failed": frozenset(),
    "requires-review": frozenset(),
}


class SharedOperationError(RuntimeError):
    pass


def _exists(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _secure(path: Path, *, directory: bool, owner: int) -> os.stat_result:
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) if directory
            else not stat.S_ISREG(info.st_mode)):
        raise SharedOperationError("untrusted shared Apply file type")
    if info.st_uid != owner or info.st_mode & 0o077 or (
        not directory and (info.st_nlink != 1 or info.st_size > MAX_RECORD)
    ):
        raise SharedOperationError("untrusted shared Apply owner or mode")
    return info


def _validate_detail(detail: object) -> dict:
    if not isinstance(detail, dict) or set(detail) != {
        "id", "page", "base", "candidate", "changed_fields"
    }:
        raise SharedOperationError("invalid common Apply detail keys")
    if not isinstance(detail["id"], str) or not OP_ID.fullmatch(detail["id"]):
        raise SharedOperationError("invalid common Apply operation ID")
    if detail["page"] not in PAGES:
        raise SharedOperationError("invalid common Apply page")
    if any(not isinstance(detail[k], str) or not DIGEST.fullmatch(detail[k])
           for k in ("base", "candidate")):
        raise SharedOperationError("invalid common Apply generation")
    fields = detail["changed_fields"]
    if not isinstance(fields, list) or len(fields) > 32 or any(
        not isinstance(f, str) or not FIELD.fullmatch(f) for f in fields
    ) or len(fields) != len(set(fields)):
        raise SharedOperationError("invalid common Apply field proof")
    return detail


def _config_save_witness(detail: dict, plan_sha256: str) -> str:
    proof = "\0".join((detail["page"], detail["base"], detail["candidate"],
                       plan_sha256, ",".join(detail["changed_fields"])))
    return hashlib.sha256(proof.encode("ascii")).hexdigest()


def _config_observation_witness(detail: dict, plan_sha256: str, observed: str) -> str:
    proof = _config_save_witness(detail, plan_sha256) + "\0" + observed
    return hashlib.sha256(proof.encode("ascii")).hexdigest()


def _managed_restore_has_base(record: dict, saved_base: str | None) -> bool:
    return (record.get("phase") == MANAGED_CONFIG_SAVING and
            saved_base == record["detail"]["base"] and saved_base != record["detail"]["candidate"])



def _validate_manifest_binding(binding: object, detail: dict) -> dict:
    """One S10 immutable root pin in the EXISTING original durable journal.

    This field commits the exact sibling manifest SHA without putting it in
    the original release inventory, avoiding root -> seal -> root recursion.
    It NEVER authorizes activation or mutates a service. Only an original
    PREPARED operation may first attach it after physical S09b/S10a proof.
    """
    if (type(binding) is not dict or
            set(binding) != {"schema", "generation", "root_sha256",
                             "seal_sha256", "candidate_sha256"} or
            type(binding["schema"]) is not int or binding["schema"] not in (1, 2) or
            type(binding["generation"]) is not str or
            binding["generation"] != detail["id"] or
            any(type(binding[key]) is not str or not DIGEST.fullmatch(binding[key])
                for key in ("root_sha256", "seal_sha256", "candidate_sha256")) or
            binding["candidate_sha256"] != detail["candidate"]):
        raise SharedOperationError("untrusted original immutable-root binding")
    return binding


def _validate_found_intent(found: object, detail: dict, phase: str, *,
                           running_prefix: bool = False) -> dict:
    """Minimal original-journal binding, not a destination writer/validator.

    All full physical preimages, future after-bytes and Config candidate
    remain in the independently sealed shared-work plan. The journal holds
    only a fixed binding to its entire byte-for-byte sealed plan. No alternate
    file parser, Config reader or second write-ahead log is introduced.
    """
    basics = {"schema", "kind", "plan_sha256", "sources"}
    rollback = phase == FOUND_RESTORING
    pinned = (phase in FOUND_POST_PHASES | FOUND_RUNTIME_PHASES and
              not (running_prefix and phase == "activating")) or (
        rollback and isinstance(found, dict) and "post" in found)
    writing = rollback or pinned or phase == "found-files-writing"
    required = basics | ({"stages"} if writing else set()) | ({"post"} if pinned else set())
    if isinstance(found, dict) and "runtime_mode" in found:
        if found["runtime_mode"] not in ("0", "1"):
            raise SharedOperationError("invalid found runtime mode")
        required.add("runtime_mode")
    if rollback:
        required.add("restoring")
    if (not isinstance(found, dict) or
            set(found) != required or
            type(found["schema"]) is not int or found["schema"] != 1 or
            found["kind"] != FOUND_KIND or
            type(found["plan_sha256"]) is not str or
            not DIGEST.fullmatch(found["plan_sha256"]) or
            found["sources"] != list(FOUND_NAMES) or
            detail["page"] != "strategies" or
            phase not in {"prepared", FOUND_RESTORING} | FOUND_FILE_PHASES |
                         FOUND_CONFIG_PHASES | FOUND_RUNTIME_PHASES):
        raise SharedOperationError("invalid sealed found intent in original journal")
    if writing:
        _validate_found_stages(found["stages"])
    if pinned:
        _validate_found_post(found["post"])
    if rollback:
        restoring = found["restoring"]
        if not isinstance(restoring, dict) or not set(restoring).issubset(found["stages"]):
            raise SharedOperationError("invalid found rollback sources")
        for name, pin in restoring.items():
            if pin is None and name == "auto":
                continue
            _validate_found_stages({name: {"state": "ready", "pin": pin}})
    return found


def _validate_found_stages(stages: object) -> dict:
    """Each fsynced pre-rename inode pin belongs to the original FD9 writer.

    The journal is intentionally not a rollback instruction. Read-only
    recovery must independently check the sealed plan and physical inode.
    """
    if (not isinstance(stages, dict) or len(stages) > len(FOUND_NAMES) or
            not set(stages).issubset(FOUND_NAMES)):
        raise SharedOperationError("invalid found staged source set")
    for name, row in stages.items():
        if not isinstance(row, dict) or set(row) != {"state", "pin"} or \
                row["state"] not in ("ready", "installed"):
            raise SharedOperationError("invalid found staged source status")
        _validate_stage_pin(row["pin"])
    return stages


def _validate_stage_pin(pin: object) -> None:
    fields = {"device", "inode", "mtime_ns", "size", "sha256"}
    if not isinstance(pin, dict) or set(pin) not in (fields, fields | {"temp"}) or \
            any(type(pin[k]) is not int or pin[k] <= 0
                for k in ("device", "inode", "mtime_ns")) or \
            type(pin["size"]) is not int or pin["size"] < 0 or \
            type(pin["sha256"]) is not str or not DIGEST.fullmatch(pin["sha256"]):
        raise SharedOperationError("invalid staged inode pin")
    if "temp" in pin and (not isinstance(pin["temp"], str) or not re.fullmatch(
            r"\.auto-(?:detect|hostlist)-[a-f0-9]{32}\.tmp", pin["temp"])):
        raise SharedOperationError("invalid staged temporary filename")


_MANAGED_BASE = {"name", "before_sha256", "after_sha256", "before_identity"}


def _managed_batch_rows(record: dict) -> dict:
    """Decode the compact batch in the original journal; no new authority."""
    from managed_batch_wal import unpack_batch, BatchRefused

    if (record["detail"]["base"] == record["detail"]["candidate"] or not record["detail"]["changed_fields"] or
            record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1):
        raise SharedOperationError("managed batch requires distinct Config")

    def validate(row):
        _validate_managed_single({**record, "phase": MANAGED_WRITING, "managed": row})

    try:
        return unpack_batch(record["managed"], record["phase"], validate)
    except (BatchRefused, KeyError, TypeError, IndexError) as exc:
        raise SharedOperationError("invalid managed batch intent") from exc


def _managed_config_ready(record: dict) -> bool:
    row = record["managed"]
    # The existing schema1 terminal path would publish the fresh logical
    # candidate as a physical generation. Learning needs its own proven
    # same-epoch terminal semantics before any Config save can be admitted.
    if "learning" in row:
        return False
    if "rows" in row:
        batch = _managed_batch_rows(record)
        return not batch["rollback"] and all("installed" in item for item in batch["rows"])
    return {"running_sha256", "installed"} <= row.keys() and "restore" not in row


def _validate_managed_write(record: dict) -> None:
    if type(record["managed"]) is dict and "rows" in record["managed"]:
        _managed_batch_rows(record)
    else:
        _validate_managed_single(record)


def _managed_learning_intent(record: dict, receipt, *, running_sha256: str,
                             epoch_sha256: str, ack_anchor: tuple) -> dict:
    """Encode a qualified same-epoch preimage in the existing managed WAL.

    The native caller must still independently attest FD9, FD4, P2a, P1,
    running process and epoch. This is data binding, not that authority.
    Existing physical and logical IDs/Config/seals are already in the WAL.
    """
    from neutral_shared_apply_source_gate import LearningSingleEditPreimage

    if (type(receipt) is not LearningSingleEditPreimage or
            receipt.authorization != "NONE" or receipt.physical_transition_allowed is not False or
            (receipt.physical_generation, receipt.physical_candidate_sha256,
             receipt.physical_seal_sha256) != (record["previous"]["id"],
                record["previous"]["candidate"], record["previous_manifest"]["seal_sha256"]) or
            (receipt.logical_generation, receipt.logical_candidate_sha256,
             receipt.logical_seal_sha256) != (record["detail"]["id"],
                record["detail"]["candidate"], record["manifest"]["seal_sha256"])):
        raise SharedOperationError("managed learning preimage identity changed")
    if type(ack_anchor) is not tuple or len(ack_anchor) != 2:
        raise SharedOperationError("managed learning ACK anchor required")
    row = {"name": receipt.name, "before_sha256": receipt.before_sha256,
           "after_sha256": receipt.after_sha256, "before_identity": list(receipt.live_identity),
           "running_sha256": running_sha256, "learning": {
               "schema": 1, "epoch_sha256": epoch_sha256,
               "ack_sequence": ack_anchor[0], "ack_sha256": ack_anchor[1],
               "before_tree_sha256": receipt.before_tree_sha256,
               "after_tree_sha256": receipt.after_tree_sha256,
               "acked_postimages": [list(item) for item in receipt.acked_postimages],
               "owned_source_sha256": [list(item) for item in receipt.owned_source_sha256],
               "candidate_identity": list(receipt.candidate_identity)}}
    _validate_managed_single({**record, "phase": MANAGED_WRITING, "managed": row})
    return row


def _managed_learning_receipt(record: dict):
    """Read the exact immutable intent; no inferred ownership or P1 bytes."""
    from neutral_shared_apply_source_gate import LearningSingleEditPreimage

    _validate_managed_single(record)
    row = record["managed"]
    pins = row["learning"]
    return LearningSingleEditPreimage(record["previous"]["id"], record["previous"]["candidate"],
        record["previous_manifest"]["seal_sha256"], record["detail"]["id"],
        record["detail"]["candidate"], record["manifest"]["seal_sha256"],
        pins["before_tree_sha256"], pins["after_tree_sha256"],
        tuple(map(tuple, pins["acked_postimages"])), tuple(map(tuple, pins["owned_source_sha256"])),
        row["name"], row["before_sha256"], row["after_sha256"],
        tuple(row["before_identity"]), tuple(pins["candidate_identity"]))


def _validate_managed_identity(identity: object) -> None:
    if (type(identity) is not list or len(identity) != 9 or
            any(type(n) is not int or n < 0 for n in identity) or
            not identity[1] or identity[8] != 1 or not stat.S_ISREG(identity[5]) or
            identity[5] & 0o022):
        raise SharedOperationError("invalid managed file identity")


def _validate_managed_learning(record: dict, row: dict) -> None:
    from auto_detect_cursor_chain import MAX_STEPS
    pins = row["learning"]
    names = ("user", "youtube")
    paths = tuple("managed/hostlist-" + name + ".txt" for name in ("youtube", "user"))
    fields = {"hostlist." + name + "domains" for name in names}
    detail = record["detail"]
    if (record["phase"] not in (MANAGED_WRITING, MANAGED_CONFIG_SAVING) or
            (record["phase"] == MANAGED_CONFIG_SAVING and
             not {"ready", "barrier", "installed"} <= row.keys()) or
            record["previous"]["page"] != "strategies" or
            detail["base"] == detail["candidate"] or not detail["changed_fields"] or
            not set(detail["changed_fields"]).issubset(fields) or
            row["name"] not in ("hostlist-youtube.txt", "hostlist-user.txt") or
            "running_sha256" not in row or type(pins) is not dict or set(pins) != {
                "schema", "epoch_sha256", "ack_sequence", "ack_sha256",
                "before_tree_sha256", "after_tree_sha256",
                "acked_postimages", "owned_source_sha256", "candidate_identity"} or
            type(pins["schema"]) is not int or pins["schema"] != 1 or
            any(type(pins[k]) is not str or not DIGEST.fullmatch(pins[k]) for k in
                ("epoch_sha256", "ack_sha256", "before_tree_sha256", "after_tree_sha256")) or
            type(pins["ack_sequence"]) is not int or not 0 <= pins["ack_sequence"] <= MAX_STEPS or
            (pins["ack_sequence"] == 0) != (pins["ack_sha256"] == pins["epoch_sha256"]) or
            pins["before_tree_sha256"] == pins["after_tree_sha256"]):
        raise SharedOperationError("invalid managed learning intent")
    for key, expected in (("acked_postimages", paths), ("owned_source_sha256", names)):
        pairs = pins[key]
        if (type(pairs) is not list or len(pairs) != len(expected) or
                any(type(pair) is not list or len(pair) != 2 or pair[0] != name or
                    type(pair[1]) is not str or not DIGEST.fullmatch(pair[1])
                    for pair, name in zip(pairs, expected))):
            raise SharedOperationError("invalid managed learning source pins")
    if dict(pins["acked_postimages"])["managed/" + row["name"]] != row["before_sha256"]:
        raise SharedOperationError("managed learning before-image differs from ACK")
    _validate_managed_identity(pins["candidate_identity"])
    _validate_managed_identity(row["before_identity"])
    if pins["candidate_identity"][:2] == row["before_identity"][:2]:
        raise SharedOperationError("managed learning candidate aliases live file")


def _validate_managed_single(record: dict) -> None:
    from neutral_effective_diff import _REF_FILE

    row = record["managed"]
    if (set(record) != {"schema", "phase", "detail", "previous", "manifest",
                        "previous_manifest", "managed"} or
            record["detail"]["page"] != "strategies" or
            record["previous"]["candidate"] != record["detail"]["base"] or
            type(row) is not dict or not _MANAGED_BASE <= row.keys() or
            row.keys() - _MANAGED_BASE - {"ready", "barrier", "installed", "restore", "running_sha256", "learning"} or
            type(row["name"]) is not str or not _REF_FILE.fullmatch(row["name"]) or
            any(type(row[k]) is not str or not DIGEST.fullmatch(row[k])
                for k in ("before_sha256", "after_sha256")) or
            row["before_sha256"] == row["after_sha256"] or
            ("ready" not in row and ("installed" in row or "restore" in row))):
        raise SharedOperationError("invalid original managed write intent")
    schema = 2 if "learning" in row else 1
    if record["manifest"]["schema"] != schema or record["previous_manifest"]["schema"] != schema:
        raise SharedOperationError("invalid original managed write intent")
    if "learning" in row:
        _validate_managed_learning(record, row)
    if "running_sha256" in row and (type(row["running_sha256"]) is not str or
                                    not DIGEST.fullmatch(row["running_sha256"])):
        raise SharedOperationError("invalid managed running owner digest")
    if (record["phase"] == MANAGED_CONFIG_SAVING and
            not {"running_sha256", "installed"} <= row.keys()):
        raise SharedOperationError("managed Config save lacks installed owner")
    if (record["phase"] == MANAGED_CONFIG_SAVING and "restore" in row and
            record["detail"]["base"] == record["detail"]["candidate"]):
        raise SharedOperationError("managed Config restore requires distinct base image")
    for key in ("before_identity", "installed"):
        if key not in row:
            continue
        _validate_managed_identity(row[key])
    for key, digest in (("ready", "after_sha256"), ("restore", "before_sha256")):
        if key in row:
            pin = row[key]
            _validate_stage_pin(pin)
            if (not pin.get("temp", "").startswith(".auto-detect-") or
                    pin["sha256"] != row[digest]):
                raise SharedOperationError("invalid managed file checkpoint")
    if "barrier" in row:
        from managed_inode_barrier import ManagedBarrierRefused, _validate_pin
        if "ready" not in row:
            raise SharedOperationError("managed barrier requires original ready WAL")
        try:
            _validate_pin(row["barrier"], row["ready"]["temp"])
        except ManagedBarrierRefused as exc:
            raise SharedOperationError("invalid managed scratch inode pin") from exc
    if "ready" in row and [row["ready"]["device"], row["ready"]["inode"]] == row["before_identity"][:2]:
        raise SharedOperationError("managed staged inode aliases the preimage")
    if "restore" in row and row["restore"]["temp"] == row["ready"]["temp"]:
        raise SharedOperationError("managed restore aliases the forward temporary name")
    if "installed" in row:
        if "barrier" not in row:
            raise SharedOperationError("managed installed inode lacks scratch WAL proof")
        installed = row["installed"]
        ready = row["ready"]
        if ([installed[i] for i in (0, 1, 3, 4)] !=
                [ready[k] for k in ("device", "inode", "mtime_ns", "size")] or
                installed[5:] != row["before_identity"][5:]):
            raise SharedOperationError("managed installed inode differs from ready")


def _managed_learning_terminal_pending(record: dict) -> dict:
    """Recover the exact installed intent from a bounded terminal record.

    This is a data projection only: it never changes the phase on disk and
    must not be used as permission to resume a pending write or ACK.
    """
    if (type(record) is not dict or set(record) != {"schema", "phase", "detail",
            "previous", "manifest", "previous_manifest", "managed_learning_terminal"} or
            record["phase"] != "committed" or
            type(record["managed_learning_terminal"]) is not dict or
            ("learning" not in record["managed_learning_terminal"] or
             "restore" in record["managed_learning_terminal"])):
        raise SharedOperationError("invalid original managed learning terminal scope")
    pending = {**record, "phase": MANAGED_CONFIG_SAVING}
    pending["managed"] = pending.pop("managed_learning_terminal")
    _validate_record(pending)
    return pending


def _managed_learning_terminal_pair(record: dict) -> tuple:
    """Read logical/physical pins and the exact single CAS boundary together.

    Callers still need native Config, process, epoch and ACK projection
    evidence. No unqualified consumer may pick one ID as both owners.
    """
    pending = _managed_learning_terminal_pending(record)
    pins = pending["managed"]["learning"]
    return ((pending["detail"], pending["manifest"]),
            (pending["previous"], pending["previous_manifest"]),
            _managed_learning_receipt(pending),
            (pins["ack_sequence"], pins["ack_sha256"]))


def _validate_found_post(post: object) -> dict:
    """Bounded actual writer-created destination inode witness.

    Captured under the same original P2 lock after this owner wrote all
    changed sources. A correct byte hash without the original inode/time
    identity must never authorize cold restore/forward completion.
    """
    # The ONE journal uses sort_keys=True; decoded object key order is not
    # causal source order. Require exact membership, not insertion order.
    if not isinstance(post, dict) or set(post) != set(FOUND_NAMES):
        raise SharedOperationError("invalid original found post-image pins")
    fields = {"status", "device", "inode", "ctime_ns", "mtime_ns", "size", "sha256"}
    for name in FOUND_NAMES:
        row = post[name]
        if (not isinstance(row, dict) or set(row) != fields or
                row["status"] not in ("present", "missing") or
                any(type(row[field]) is not int or row[field] < 0
                    for field in ("device", "inode", "ctime_ns", "mtime_ns", "size")) or
                type(row["sha256"]) is not str or not DIGEST.fullmatch(row["sha256"])):
            raise SharedOperationError("invalid original found post-image pins")
        if row["status"] == "missing":
            if (name != "auto" or
                    any(row[field] != 0 for field in
                        ("device", "inode", "ctime_ns", "mtime_ns", "size")) or
                    row["sha256"] != hashlib.sha256(b"missing\0").hexdigest()):
                raise SharedOperationError("unqualified missing found post-image")
        elif row["device"] <= 0 or row["inode"] <= 0:
            raise SharedOperationError("invalid original found post-image inode")
    return post


def _first_running_pin_scope(record: dict) -> bool:
    return ("previous" not in record and "previous_manifest" not in record and
            "found" not in record and record.get("manifest", {}).get("schema") in (1, 2))


def _validate_first_running_pin(record: dict) -> None:
    has_running = "first_running_sha256" in record
    has_seed = "first_pretraffic_sha256" in record
    if not has_running and not has_seed:
        return
    learning = record.get("manifest", {}).get("schema") == 2
    phases = ("activated", "epoch-finalizing", "committed", "restored") if learning else (
        "activated", "config-saved", "committed", "restored")
    if (not _first_running_pin_scope(record) or record["phase"] not in phases or
            not has_running or has_seed != learning or
            any(type(record[key]) is not str or not DIGEST.fullmatch(record[key])
                for key in ("first_running_sha256", "first_pretraffic_sha256") if key in record)):
        raise SharedOperationError("invalid first bound running owner pin")


def _first_running_pin_matches(record: dict, running, config_fd: int, *,
                               pretraffic_sha256: str | None = None) -> bool:
    if not _first_running_pin_scope(record):
        return "first_running_sha256" not in record and "first_pretraffic_sha256" not in record
    learning = record["manifest"]["schema"] == 2
    if running is None:
        return (not learning and "first_running_sha256" not in record and
                "first_pretraffic_sha256" not in record and pretraffic_sha256 is None)
    pinned = record.get("first_running_sha256")
    if (pinned is None or (learning and (pretraffic_sha256 is None or
            pretraffic_sha256 != record.get("first_pretraffic_sha256"))) or
            (not learning and (pretraffic_sha256 is not None or "first_pretraffic_sha256" in record))):
        return False
    _validate_first_running_pin(record)
    from neutral_schema3_quiescent_preimage import _first_running_digest
    from shared_apply_seal import WORK
    return pinned == _first_running_digest(WORK / record["detail"]["id"] / "release",
                                           running, config_fd=config_fd)



def _validate_stop_force_intent(value: object, record: dict) -> None:
    """Inert exact-owner evidence in the ONE existing fsynced journal."""
    keys = {"schema", "stage", "operation_id", "candidate_sha256", "pid",
            "started", "argv_sha256", "epoch_sha256", "observed_at"}
    detail = record["detail"]
    if (type(value) is not dict or set(value) != keys or
            type(value["schema"]) is not int or value["schema"] != 1 or
            value["stage"] != STOP_FORCE_INTENT_STAGE or
            record["phase"] != "committed" or
            {"found", "failure", "managed"} & set(record) or
            record.get("manifest", {}).get("schema") != 2 or
            value["operation_id"] != detail["id"] or
            value["candidate_sha256"] != detail["candidate"] or
            type(value["pid"]) is not int or not 1 < value["pid"] < 100000000 or
            type(value["started"]) is not str or
            not 12 <= len(value["started"]) <= 80 or
            not value["started"].isascii() or
            not value["started"].isprintable() or
            value["started"].strip() != value["started"] or
            any(type(value[key]) is not str or not DIGEST.fullmatch(value[key])
                for key in ("argv_sha256", "epoch_sha256")) or
            type(value["observed_at"]) is not str or
            len(value["observed_at"]) != 20):
        raise SharedOperationError("untrusted original Stop force intent")
    try:
        at = datetime.strptime(value["observed_at"], "%Y-%m-%dT%H:%M:%SZ")
        if at.strftime("%Y-%m-%dT%H:%M:%SZ") != value["observed_at"]:
            raise ValueError("noncanonical")
    except ValueError as exc:
        raise SharedOperationError("untrusted original Stop force time") from exc


def _validate_stop_cleanup(value: object, record: dict) -> None:
    """Separate ordinary cleanup intent in the SAME existing journal."""
    if (type(value) is not dict or value.get("stage") != "cleanup" or
            "stop_force" in record or
            type(value.get("seal_sha256")) is not str or
            value["seal_sha256"] != record.get("manifest", {}).get("seal_sha256")):
        raise SharedOperationError("untrusted original Stop cleanup intent")
    projected = {key: val for key, val in value.items() if key != "seal_sha256"}
    projected["stage"] = STOP_FORCE_INTENT_STAGE
    _validate_stop_force_intent(projected, record)


def _running_bound_page_scope(record: dict) -> bool:
    """Page lineage only; never a Config, physical or Found permit.

    The ordinary Strategies lineage keeps its existing scope. A lineage
    involving Voice is restricted to a genuine changed Config image.
    Actual page-owned field authority remains the original locked PHP
    merge and exact sealed plan, not a second Python whitelist.
    """
    if type(record) is not dict:
        return False
    detail, prior = record.get("detail"), record.get("previous")
    if type(detail) is not dict or type(prior) is not dict:
        return False
    if detail.get("page") == prior.get("page") == "strategies":
        return True
    if (type(detail.get("page")) is not str or type(prior.get("page")) is not str or
            detail["page"] not in PAGES or prior["page"] not in PAGES or "found" in record):
        return False
    fields = detail.get("changed_fields")
    base, candidate = detail.get("base"), detail.get("candidate")
    return (type(fields) is list and 0 < len(fields) <= 32 and
            all(type(field) is str and FIELD.fullmatch(field) for field in fields) and
            len(set(fields)) == len(fields) and
            type(base) is str and DIGEST.fullmatch(base) is not None and
            type(candidate) is str and DIGEST.fullmatch(candidate) is not None and
            candidate != base and prior.get("candidate") == base)


def _running_found_prefix_scope(record: dict) -> bool:
    """Private joined transaction, including protected Config checkpoints.

    This is still an internal checkpoint contract. No public admission or
    ordinary recovery may interpret it as a complete RUNNING operation.
    """
    return (set(record) == {"schema", "phase", "detail", "previous",
                "manifest", "previous_manifest", "found", "running_predecessor"} and
            record["phase"] in {"activating", FOUND_RESTORING} | FOUND_FILE_PHASES | FOUND_CONFIG_PHASES and
            record["detail"]["page"] == record["previous"]["page"] == "strategies" and
            record["manifest"]["schema"] == record["previous_manifest"]["schema"] == 1 and
            record["found"].get("runtime_mode") == "1" and
            ((record["detail"]["base"] == record["detail"]["candidate"]) ==
             (record["detail"]["changed_fields"] == [])))


def _validate_running_learning_prepared(record: dict) -> None:
    """Strict PREPARED-only checkpoint; never a cut or rollback permit."""
    if record.get("phase") != "prepared":
        raise SharedOperationError("RUNNING learning PREPARED required")
    _validate_running_learning_checkpoint(record)


def _validate_running_learning_checkpoint(record: dict) -> None:
    """Same durable preimage before and after the one-shot cut claim."""
    from auto_detect_learning_gc import completed_history_digest
    from auto_detect_epoch_receipts import MAX_EPOCHS

    marker = record["running_predecessor"]
    detail, prior = record.get("detail"), record.get("previous")
    old = record.get("previous_manifest", {})
    if (set(record) != {"schema", "phase", "detail", "previous", "manifest",
                        "previous_manifest", "running_predecessor"} or
            record["phase"] not in ("prepared", "activating") or type(marker) is not dict or
            set(marker) - {"d16", "bootstrap"} != {"schema", "state", "previous_id", "root_sha256",
                            "release_sha256", "config_sha256", "proof_sha256",
                            "producer", "history"} or
            type(marker["schema"]) is not int or marker["schema"] != 2 or
            marker["state"] != "running-learning-" + record["phase"] or
            type(detail) is not dict or type(prior) is not dict or
            record.get("manifest", {}).get("schema") != 2 or old.get("schema") != 1 or
            detail["page"] != "strategies" or prior["page"] != "strategies" or
            detail["changed_fields"] != ["hostlist.mode"] or
            detail["base"] == detail["candidate"] or prior["candidate"] != detail["base"] or
            marker["previous_id"] != prior["id"] or marker["root_sha256"] != old["root_sha256"] or
            marker["config_sha256"] != detail["base"] or any(
                type(marker[key]) is not str or not DIGEST.fullmatch(marker[key])
                for key in ("root_sha256", "release_sha256", "config_sha256", "proof_sha256"))):
        raise SharedOperationError("invalid RUNNING learning PREPARED checkpoint")

    def identity(row, *, lock=False, private=False):
        return (type(row) is list and len(row) == 8 and
                all(type(n) is int and 0 <= n < (1 << 64) for n in row) and
                row[1] > 0 and row[2] <= 0o177777 and row[3] == 0 and row[5] > 0 and
                (stat.S_ISREG(row[2]) and stat.S_IMODE(row[2]) == 0o600 and row[5] == 1
                 if lock else stat.S_ISDIR(row[2]) and not row[2] & 0o022 and
                 (not private or stat.S_IMODE(row[2]) == 0o700)))

    producer = marker["producer"]
    if type(producer) is not dict or set(producer) != {"layout", "rows"}:
        raise SharedOperationError("invalid RUNNING learning producer checkpoint")
    layout, rows = producer["layout"], producer["rows"]
    if type(layout) is not list or not layout:
        raise SharedOperationError("invalid RUNNING learning producer layout")
    if layout[0] == "absent":
        valid = len(layout) == 1 and rows is None
    elif layout[0] == "empty":
        valid = len(layout) == 2 and identity(layout[1]) and rows is None
    elif layout[0] == "idle":
        valid = (len(layout) == 4 and identity(layout[1]) and identity(layout[2]) and
                 identity(layout[3], lock=True) and
                 len({tuple(row[:2]) for row in layout[1:]}) == 3 and
                 type(rows) is list and all(type(row) is list for row in rows))
        if valid:
            _running_idle_producer_digest(tuple(tuple(row) for row in rows))
            valid = len({tuple(row[:2]) for row in layout[1:] + rows}) == 5
    else:
        valid = False
    if not valid:
        raise SharedOperationError("invalid RUNNING learning producer layout")
    history = marker["history"]
    if (type(history) is not list or len(history) != 4 or
            history[0] not in ("absent", "empty", "completed") or
            type(history[2]) is not int or not 0 <= history[2] <= MAX_EPOCHS or
            type(history[3]) is not str or not DIGEST.fullmatch(history[3]) or
            ((history[0] == "absent") != (history[1] is None)) or
            (history[1] is not None and not identity(history[1], private=True)) or
            ((history[0] == "completed") != (history[2] > 0)) or
            (history[2] and layout[0] != "idle") or
            (not history[2] and history[3] != completed_history_digest(()))):
        raise SharedOperationError("invalid RUNNING learning history checkpoint")

    if "bootstrap" in marker:
        boot = marker["bootstrap"]
        if (record["phase"] != "activating" or layout[0] not in ("absent", "empty") or
                type(boot) is not dict or
                boot.get("state") not in ("claimed", "provisioning", "ready", "cancelled",
                    "closing", "erasing", "closed") or
                ("d16" in marker and boot["state"] not in ("ready", "closing", "erasing", "closed")) or
                (boot["state"] in ("closing", "erasing", "closed") and
                 "d16" in marker and (type(marker["d16"]) is not dict or marker["d16"].get("state") != "cleaned"))):
            raise SharedOperationError("invalid RUNNING learning bootstrap scope")
        ready = boot["state"] in ("ready", "closing", "erasing", "closed")
        parent = boot.get("parent")
        keys = {"state", "parent", "config_raw_sha256"}
        if ready:
            keys.add("producer")
        if boot["state"] in ("closing", "erasing", "closed"):
            keys.add("close_sha256")
            if type(boot.get("close_sha256")) is not str or not DIGEST.fullmatch(boot["close_sha256"]):
                raise SharedOperationError("invalid RUNNING learning bootstrap close pin")
        if boot["state"] == "closed":
            keys.add("closed_layout")
        if (set(boot) != keys or
                type(boot.get("config_raw_sha256")) is not str or not DIGEST.fullmatch(boot["config_raw_sha256"]) or
                type(parent) is not list or len(parent) != 5 or
                any(type(n) is not int or n < 0 for n in parent) or parent[1] <= 0 or
                not stat.S_ISDIR(parent[2]) or parent[2] & 0o022 or not parent[2] & 1 or parent[3] != 0):
            raise SharedOperationError("invalid RUNNING learning bootstrap parent")
        if ready:
            base = boot["producer"]
            if type(base) is not dict or set(base) != {"layout", "rows"}:
                raise SharedOperationError("invalid RUNNING learning bootstrap producer")
            fresh, fresh_rows = base["layout"], base["rows"]
            if (type(fresh) is not list or len(fresh) != 4 or fresh[0] != "idle" or
                    not identity(fresh[1]) or not identity(fresh[2], private=True) or
                    not identity(fresh[3], lock=True) or
                    (layout[0] == "empty" and fresh[1][:5] != layout[1][:5]) or
                    type(fresh_rows) is not list or not all(type(row) is list for row in fresh_rows)):
                raise SharedOperationError("invalid RUNNING learning bootstrap layout")
            _running_idle_producer_digest(tuple(tuple(row) for row in fresh_rows))
            if len({tuple(row[:2]) for row in fresh[1:] + fresh_rows}) != 5:
                raise SharedOperationError("invalid RUNNING learning bootstrap inode set")
            if boot["state"] == "closed":
                closed = boot["closed_layout"]
                if (closed != ["absent"] if layout[0] == "absent" else
                        type(closed) is not list or len(closed) != 2 or closed[0] != "empty" or
                        not identity(closed[1]) or closed[1][:6] != layout[1][:6]):
                    raise SharedOperationError("invalid RUNNING learning bootstrap closed layout")

    if "d16" in marker:
        d16 = marker["d16"]
        state = d16.get("state") if type(d16) is dict else None
        # A fresh bootstrap base is a separate durable witness. Do not
        # overwrite the original absent/empty preimage to enter D16.
        base_layout = marker.get("bootstrap", {}).get("producer", producer)["layout"]
        if (record["phase"] != "activating" or base_layout[0] != "idle" or
                history[2] >= MAX_EPOCHS or state not in ("claimed", "seeded", "launching",
                    "launched", "stopping", "drained", "cleaning", "cleaned")):
            raise SharedOperationError("invalid RUNNING learning D16 scope")
        keys = {"state"} if state == "claimed" else {"state", "seed_sha256", "seed_identity", "producer_sha256", "base_sha256",
            "seed_layout_sha256", "seed_history_sha256"}
        if state in ("launching", "launched", "stopping"):
            name = "drop_sha256" if state == "launching" else "child_sha256"
            keys.add(name)
            if type(d16.get(name)) is not str or not DIGEST.fullmatch(d16[name]):
                raise SharedOperationError("invalid RUNNING learning D16 launch pin")
        if state == "cleaned":
            keys |= {"producer_layout", "history"}
        if set(d16) != keys:
            raise SharedOperationError("invalid RUNNING learning D16 fields")
        if state != "claimed":
            seed_identity = d16["seed_identity"]
            if (type(d16["seed_sha256"]) is not str or not DIGEST.fullmatch(d16["seed_sha256"]) or
                    type(seed_identity) is not list or len(seed_identity) != 2 or
                    not identity(seed_identity[0], private=True) or
                    type(seed_identity[1]) is not list or len(seed_identity[1]) != 9 or
                    any(type(v) is not int or v < 0 for v in seed_identity[1]) or
                    seed_identity[1][1] <= 0 or seed_identity[1][6] != 1 or
                    seed_identity[1][7] != 0 or not stat.S_ISREG(seed_identity[1][5]) or
                    stat.S_IMODE(seed_identity[1][5]) != 0o600):
                raise SharedOperationError("invalid RUNNING learning D16 seed pin")
            if any(type(d16[key]) is not str or not DIGEST.fullmatch(d16[key])
                    for key in ("producer_sha256", "base_sha256", "seed_layout_sha256", "seed_history_sha256")):
                raise SharedOperationError("invalid RUNNING learning D16 producer file pin")
        if state == "cleaned":
            cleaned, retired = d16["producer_layout"], d16["history"]
            if (type(cleaned) is not list or len(cleaned) != 4 or cleaned[0] != "idle" or
                    not identity(cleaned[1]) or cleaned[1][:6] != base_layout[1][:6] or
                    cleaned[2:] != base_layout[2:] or
                    type(retired) is not list or len(retired) != 4 or
                    retired[0] != history[0] or retired[2:] != history[2:] or
                    (retired[1] is not None if history[1] is None else
                     not identity(retired[1], private=True) or retired[1][:6] != history[1][:6])):
                raise SharedOperationError("invalid RUNNING learning D16 cleaned pin")


def _running_learning_prepared_pin(record: dict, proof, history: tuple) -> dict:
    """Serialize the exact joined read-only witness into the ONE WAL."""
    from neutral_schema3_previous_physical import (
        LockedRunningLearningPreimage, LockedRunningPredecessor, DetachedLearningProducerPreimage)
    if (type(proof) is not LockedRunningLearningPreimage or
            type(proof.owner) is not LockedRunningPredecessor or
            type(proof.producer) is not DetachedLearningProducerPreimage or
            type(history) is not tuple or "running_predecessor" in record or
            proof.owner.learning_single_edit is not None):
        raise SharedOperationError("RUNNING learning PREPARED proof refused")
    marker = _running_predecessor_pin(record, proof.owner)
    # Use canonical JSON arrays, preserving the original ordinary owner
    # digest rather than modifying its already-bound serialization.
    producer = {"layout": proof.producer.layout, "rows": proof.producer.rows}
    try:
        marker.update(schema=2, state="running-learning-prepared",
                      producer=json.loads(json.dumps(producer, allow_nan=False)),
                      history=json.loads(json.dumps(history, allow_nan=False)))
    except (ValueError, TypeError, RecursionError):
        raise SharedOperationError("invalid RUNNING learning PREPARED serialization") from None
    _validate_running_learning_prepared({**record, "running_predecessor": marker})
    return marker


def _validate_running_predecessor(record: dict) -> None:
    """Durable RUNNING preimage in the original WAL, never a launch permit."""
    combined = "found" in record
    if combined and not _running_found_prefix_scope(record):
        raise SharedOperationError("untrusted original RUNNING Found prefix")
    value = record["running_predecessor"]
    if type(value) is dict and value.get("schema") == 2:
        _validate_running_learning_checkpoint(record)
        return
    prior = record.get("previous")
    old_pin = record.get("previous_manifest")
    fields = {"schema", "state", "previous_id", "root_sha256", "release_sha256",
              "config_sha256", "proof_sha256"}
    if (record["phase"] in ("activated", "config-saved") or
            (combined and record["phase"] in FOUND_CONFIG_PHASES)):
        fields.add("activated_sha256")
    if (combined and record["phase"] == FOUND_RESTORING and type(value) is dict and
            "activated_sha256" in value):
        if (value.get("found_launch_claimed") is not True or
                record["detail"]["base"] == record["detail"]["candidate"]):
            raise SharedOperationError("invalid RUNNING Found Config rollback pin")
        fields.add("activated_sha256")
    # A one-shot D16 claim is durable in the original RUNNING pin. It
    # survives file rollback; no other operation or pre-write phase accepts it.
    if type(value) is dict and "found_launch_claimed" in value:
        if (not combined or record["phase"] not in ({"found-files-written", FOUND_RESTORING} | FOUND_CONFIG_PHASES) or
                "post" not in record["found"] or value["found_launch_claimed"] is not True):
            raise SharedOperationError("invalid RUNNING Found launch claim")
        fields.add("found_launch_claimed")
    if (combined and record["phase"] in FOUND_CONFIG_PHASES and
            (type(value) is not dict or value.get("found_launch_claimed") is not True)):
        raise SharedOperationError("RUNNING Found Config requires launch claim")
    if (not _running_bound_page_scope(record) or
            type(value) is not dict or set(value) - {"idle_producer_sha256"} != fields or
            ("idle_producer_sha256" in value and
             (type(value["idle_producer_sha256"]) is not str or
              not DIGEST.fullmatch(value["idle_producer_sha256"]))) or
            type(value["schema"]) is not int or value["schema"] != 1 or
            value["state"] != "running" or
            (not combined and record["phase"] not in ("activating", "activated", "config-saved")) or
            ("activated_sha256" in value and
             (type(value["activated_sha256"]) is not str or
              not DIGEST.fullmatch(value["activated_sha256"]))) or
            {"managed", "failure", "first_running_sha256",
             "first_pretraffic_sha256", "first_retry_archive", "stop_force",
             "stop_cleanup"} & record.keys() or
            record.get("manifest", {}).get("schema") != 1 or
            type(prior) is not dict or type(old_pin) is not dict or old_pin["schema"] != 1 or
            value["previous_id"] != prior["id"] or value["root_sha256"] != old_pin["root_sha256"] or
            value["config_sha256"] != prior["candidate"] or
            value["config_sha256"] != record["detail"]["base"] or
            any(type(value[key]) is not str or not DIGEST.fullmatch(value[key])
                for key in ("root_sha256", "release_sha256", "config_sha256", "proof_sha256"))):
        raise SharedOperationError("untrusted original RUNNING predecessor checkpoint")


def _running_predecessor_pin(record: dict, proof, *, idle_producer: tuple | None = None) -> dict:
    from dataclasses import asdict
    from neutral_schema3_previous_physical import LockedRunningPredecessor, PriorRunningToken

    prior = record.get("previous", {})
    old_pin = record.get("previous_manifest", {})
    token = getattr(proof, "running", None)
    if (not _running_bound_page_scope(record) or
            type(proof) is not LockedRunningPredecessor or
            proof.generation != record["detail"]["id"] or
            proof.previous_generation != prior.get("id") or
            proof.previous_root_sha256 != old_pin.get("root_sha256") or
            proof.config_base_sha256 != record["detail"]["base"] or
            proof.authorization != "NONE" or proof.physical_transition_allowed is not False or
            proof.epoch_sha256 is not None or proof.managed_preimages is not None or
            type(token) is not PriorRunningToken or
            any(type(pid) is not int or not 1 < pid < (1 << 31)
                for pid in (token.pid, token.monitor_pid)) or token.pid == token.monitor_pid or
            any(type(birth) is not str or not 0 < len(birth) <= 128 or
                not birth.isascii() or not birth.isprintable()
                for birth in (token.started, token.monitor_started)) or
            type(token.argv_sha256) is not str or not DIGEST.fullmatch(token.argv_sha256) or
            type(proof.executable_identity) is not tuple or len(proof.executable_identity) != 10 or
            any(type(part) is not int or part < 0 for part in proof.executable_identity[:-1]) or
            type(proof.executable_identity[-1]) is not str or
            not DIGEST.fullmatch(proof.executable_identity[-1])):
        raise SharedOperationError("bound RUNNING predecessor proof refused")
    value = {"schema": 1, "state": "running", "previous_id": proof.previous_generation,
             "root_sha256": proof.previous_root_sha256, "release_sha256": proof.release_sha256,
             "config_sha256": proof.config_base_sha256,
             "proof_sha256": hashlib.sha256(json.dumps(asdict(proof), sort_keys=True,
                 separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()}
    if idle_producer is not None:
        if record.get("manifest", {}).get("schema") != 1 or old_pin.get("schema") != 1:
            raise SharedOperationError("unscoped RUNNING idle producer witness")
        value["idle_producer_sha256"] = _running_idle_producer_digest(idle_producer)
    return value


def _stopped_idle_producer_digest(rows: tuple) -> str:
    """Bind the existing ordered inbox/debug empty inode observations.

    This is not a new queue or an ACK receipt. An identical empty file on
    another inode is NOT the original producer. The original P2a owner
    must independently attest both rows before every physical checkpoint.
    """
    empty_sha = hashlib.sha256(b"").hexdigest()
    if (type(rows) is not tuple or len(rows) != 2 or
            any(type(row) is not tuple or len(row) != 4 or
                type(row[0]) is not int or row[0] < 0 or
                type(row[1]) is not int or row[1] <= 0 or
                type(row[2]) is not int or row[2] != 0 or
                type(row[3]) is not str or row[3] != empty_sha
                for row in rows) or rows[0][0] != rows[1][0] or
            rows[0][1] == rows[1][1]):
        raise SharedOperationError("invalid original STOPPED idle producer witness")
    wire = json.dumps(rows, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")
    return hashlib.sha256(b"stopped-idle-producer-v1\0" + wire).hexdigest()


def _running_idle_producer_digest(rows: tuple) -> str:
    """Bind the same ordered empty inode rows, in the RUNNING WAL domain."""
    # Reuse the original STOPPED row validator. Its canonical digest is
    # already bound to device, inode, order, size and empty content SHA.
    witness = _stopped_idle_producer_digest(rows)
    return hashlib.sha256(b"running-idle-producer-v1\0" + bytes.fromhex(witness)).hexdigest()


def _retired_stopped_fields(enabled: bool, fields: object) -> bool:
    """Only the qualified retired Auto -> inert All/List Config deltas.

    ON is the mode-only change of an already saved enabled Auto. OFF retains
    its existing explicit enabled+mode delta. Never infer ON from a mode
    label or accept an unchanged candidate as a changed transaction.
    """
    if type(enabled) is not bool or type(fields) is not list or any(
            type(field) is not str for field in fields):
        return False
    return (fields == ["hostlist.mode"] if enabled else
            {"general.enabled", "hostlist.mode"} <= set(fields))


def _validate_stopped_found_prefix(record: dict) -> None:
    """Private prelaunch file obligation, never an ordinary STOPPED owner."""
    marker = record.get("stopped_predecessor")
    fields = {"enabled", "found_preimage_sha256", "found_preimage"}
    if type(marker) is dict and "found_launch_claimed" in marker:
        if (marker["found_launch_claimed"] is not True or
                record["phase"] not in ({"found-files-written", FOUND_RESTORING} | FOUND_CONFIG_PHASES) or
                "post" not in record["found"]):
            raise SharedOperationError("invalid STOPPED Found launch claim")
        fields.add("found_launch_claimed")
    if (record["phase"] in FOUND_CONFIG_PHASES or
            (record["phase"] == FOUND_RESTORING and type(marker) is dict and
             "activated_sha256" in marker)):
        if (record["phase"] == FOUND_RESTORING and
                record["detail"]["base"] == record["detail"]["candidate"]):
            raise SharedOperationError("invalid STOPPED Found Config rollback pin")
        if (type(marker) is not dict or marker.get("found_launch_claimed") is not True or
                type(marker.get("activated_sha256")) is not str or
                not DIGEST.fullmatch(marker["activated_sha256"])):
            raise SharedOperationError("STOPPED Found Config requires exact activation pin")
        fields.add("activated_sha256")
    if (set(record) != {"schema", "phase", "detail", "previous", "manifest",
                        "previous_manifest", "found", "stopped_predecessor"} or
            record["phase"] not in {"activating", FOUND_RESTORING} | FOUND_FILE_PHASES | FOUND_CONFIG_PHASES or
            type(marker) is not dict or
            set(marker) != fields or
            marker["enabled"] is not True or
            type(marker["found_preimage_sha256"]) is not str or
            not DIGEST.fullmatch(marker["found_preimage_sha256"]) or
            type(marker["found_preimage"]) is not dict or
            set(marker["found_preimage"]) != {"release_sha256", "wan_device", "kernel_state"} or
            any(type(value) is not str for value in marker["found_preimage"].values()) or
            not DIGEST.fullmatch(marker["found_preimage"]["release_sha256"]) or
            not 0 < len(marker["found_preimage"]["wan_device"]) <= 64 or
            marker["found_preimage"]["kernel_state"] not in (
                "native-kernel-absent", "native-managed-kernel-empty") or
            record["manifest"]["schema"] != 1 or record["previous_manifest"]["schema"] != 1 or
            record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
            record["previous"]["candidate"] != record["detail"]["base"] or
            record["found"].get("runtime_mode") != "1" or
            ((record["detail"]["base"] == record["detail"]["candidate"]) !=
             (record["detail"]["changed_fields"] == []))):
        raise SharedOperationError("invalid original STOPPED Found prefix")


def _stopped_found_prepared_image(record: dict) -> dict:
    """Project only immutable original PREPARED inputs, not file receipts."""
    _validate_record(record)
    _validate_stopped_found_prefix(record)
    return {**{k: v for k, v in record.items() if k != "stopped_predecessor"},
            "phase": "prepared", "found": {k: v for k, v in record["found"].items()
                if k not in ("stages", "post", "restoring")}}


def _stopped_found_preimage_pin(record: dict, proof) -> dict:
    from dataclasses import asdict
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    from neutral_schema3_saved_wan_preimage import _DEVICE

    if (type(record) is not dict or set(record) != {"schema", "phase", "detail", "previous",
            "manifest", "previous_manifest", "found"} or record["phase"] != "prepared" or
            type(proof) is not QuiescentPreimage):
        raise SharedOperationError("original STOPPED Found preimage scope refused")
    _validate_record(record)
    detail, prior, pin = record["detail"], record["previous"], record["manifest"]
    if (type(proof.previous_release_sha256) is not str or
            not DIGEST.fullmatch(proof.previous_release_sha256) or
            type(proof.verified_wan_device) is not str or
            not _DEVICE.fullmatch(proof.verified_wan_device) or
            proof.kernel_state not in ("native-kernel-absent", "native-managed-kernel-empty") or
            proof != QuiescentPreimage(detail["id"], pin["root_sha256"], prior["id"],
                proof.previous_release_sha256, detail["base"], detail["candidate"],
                proof.verified_wan_device, "committed-stopped", proof.kernel_state,
                "inert-no-producer-data") or proof.physical_transition_allowed is not False or
            proof.promotion_allowed is not False or proof.original_executor_recheck_required is not True):
        raise SharedOperationError("original STOPPED Found preimage refused")
    wire = json.dumps({"prepared": record, "preimage": asdict(proof)}, sort_keys=True,
        separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    # Retain only the three observed values not already in the original
    # PREPARED image. The digest still binds the COMPLETE typed preimage.
    # This is the same bounded WAL, not a second snapshot or owner store.
    marker = {"enabled": True, "found_preimage_sha256":
              hashlib.sha256(b"stopped-found-preimage-v1\0" + wire).hexdigest(),
              "found_preimage": {"release_sha256": proof.previous_release_sha256,
                  "wan_device": proof.verified_wan_device, "kernel_state": proof.kernel_state}}
    _validate_stopped_found_prefix({**record, "phase": "activating", "stopped_predecessor": marker})
    return marker


def _read_stopped_found_preimage(record: dict):
    """Recover the originally recorded observation, not current live state.

    This is only data readback across original native Config child scopes.
    All physical, Config and FD9/P2 proofs remain separate and mandatory.
    """
    from neutral_schema3_quiescent_preimage import QuiescentPreimage

    prepared = _stopped_found_prepared_image(record)
    marker = record["stopped_predecessor"]
    observed = marker["found_preimage"]
    detail = prepared["detail"]
    proof = QuiescentPreimage(detail["id"], prepared["manifest"]["root_sha256"],
        prepared["previous"]["id"], observed["release_sha256"], detail["base"],
        detail["candidate"], observed["wan_device"], "committed-stopped",
        observed["kernel_state"], "inert-no-producer-data")
    if _stopped_found_preimage_pin(prepared, proof) != {
            k: v for k, v in marker.items()
            if k not in ("found_launch_claimed", "activated_sha256")}:
        raise SharedOperationError("original STOPPED Found retained preimage changed")
    return proof


def _validate_stopped_predecessor(record: dict) -> None:
    marker = record["stopped_predecessor"]
    phase = record["phase"]
    detail, prior = record["detail"], record.get("previous", {})
    retired = record.get("previous_manifest", {}).get("schema") == 2
    remove = type(marker) is dict and "remove_trial_sha256" in marker
    if remove and (retired or marker.get("enabled") is not True or
            detail["base"] != detail["candidate"] or detail["changed_fields"] != [] or
            type(marker["remove_trial_sha256"]) is not str or
            not DIGEST.fullmatch(marker["remove_trial_sha256"])):
        raise SharedOperationError("invalid original STOPPED Remove checkpoint")
    if (type(marker) is not dict or type(marker.get("enabled")) is not bool or
            phase not in ("activating", "activated", "config-saved") or
            set(marker) - {"idle_producer_sha256", "retired_ready_sha256", "remove_trial_sha256"} != ({"enabled", "running_sha256"} if
                marker["enabled"] and phase != "activating" else {"enabled"}) or
            ("idle_producer_sha256" in marker and
             (type(marker["idle_producer_sha256"]) is not str or
              not DIGEST.fullmatch(marker["idle_producer_sha256"]))) or
            (retired != ("retired_ready_sha256" in marker)) or
            (retired and ("idle_producer_sha256" not in marker or
                          type(marker["retired_ready_sha256"]) is not str or
                          not DIGEST.fullmatch(marker["retired_ready_sha256"]) or
                          not _retired_stopped_fields(marker["enabled"], detail["changed_fields"]))) or
            ("running_sha256" in marker and (type(marker["running_sha256"]) is not str or
                                            not DIGEST.fullmatch(marker["running_sha256"]))) or
            set(record) != {"schema", "phase", "detail", "previous", "manifest",
                            "previous_manifest", "stopped_predecessor"} or
            record["manifest"]["schema"] != 1 or record["previous_manifest"]["schema"] not in (1, 2) or
            detail["page"] != "strategies" or prior.get("page") != "strategies" or
            prior.get("candidate") != detail["base"] or
            (not remove and (detail["base"] == detail["candidate"] or not detail["changed_fields"]))):
        raise SharedOperationError("invalid original STOPPED predecessor checkpoint")


def _running_auto_recovery_attempt(record: object) -> bool:
    """Discriminate saved recovery from ordinary linked Config change."""
    marker = record.get("running_auto_origin") if type(record) is dict else None
    return type(marker) is dict and "recovery" in marker


def _running_auto_retired_projection(record: object) -> bool:
    """Only explicit immutable successor transfer selects the retired P1 tree."""
    marker = record.get("running_auto_origin") if type(record) is dict else None
    return type(marker) is dict and bool({"rebuilt", "recovery"} & marker.keys())


def _linked_learning_delta(record: dict) -> bool:
    """Narrow changed or saved recovery linked Auto shape; not authority."""
    if type(record) is not dict:
        return False
    detail, prior = record.get("detail"), record.get("previous")
    pin, old_pin = record.get("manifest"), record.get("previous_manifest")
    return (all(type(v) is dict for v in (detail, prior, pin, old_pin)) and
            detail.get("page") == prior.get("page") == "strategies" and
            pin.get("schema") == old_pin.get("schema") == 2 and
            type(detail.get("id")) is str and OP_ID.fullmatch(detail["id"]) is not None and
            type(prior.get("id")) is str and OP_ID.fullmatch(prior["id"]) is not None and
            detail["id"] != prior["id"] and
            type(detail.get("base")) is str and DIGEST.fullmatch(detail["base"]) is not None and
            type(detail.get("candidate")) is str and DIGEST.fullmatch(detail["candidate"]) is not None and
            prior.get("candidate") == detail["base"] and
            ((detail["base"] != detail["candidate"] and
              detail.get("changed_fields") == ["general.autorestart"] and
              not _running_auto_recovery_attempt(record)) or
             (_running_auto_recovery_attempt(record) and
              detail["base"] == detail["candidate"] and detail.get("changed_fields") == [])))


def _validate_linked_learning(record: dict) -> None:
    marker = record["linked_learning"]
    phase = record["phase"]
    activated = phase in ("activated", "epoch-finalizing")
    fields = {"previous_release_sha256", "retired_ready_sha256", "idle_producer",
              "wan", "kernel"}
    if activated:
        fields |= {"running_sha256", "pretraffic_sha256"}
    keys = {"schema", "phase", "detail", "previous", "manifest",
            "previous_manifest", "linked_learning"}
    if "running_auto_origin" in record:
        keys.add("running_auto_origin")
    if (set(record) != keys or
            not _linked_learning_delta(record) or
            phase not in ("activating", "activated", "epoch-finalizing") or
            type(marker) is not dict or set(marker) != fields or
            any(type(marker[key]) is not str or not DIGEST.fullmatch(marker[key])
                for key in fields - {"idle_producer", "wan", "kernel"}) or
            type(marker["wan"]) is not str or
            not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,31}", marker["wan"]) or
            marker["kernel"] not in ("native-kernel-absent", "native-managed-kernel-empty") or
            type(marker["idle_producer"]) is not list or
            any(type(row) is not list for row in marker["idle_producer"])):
        raise SharedOperationError("invalid original changed linked learning checkpoint")
    _stopped_idle_producer_digest(tuple(tuple(row) for row in marker["idle_producer"]))


def _linked_learning_preimage(record: dict):
    """Reconstruct only the bounded retired preimage durably pinned in WAL."""
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    _validate_linked_learning(record)
    marker, detail = record["linked_learning"], record["detail"]
    return QuiescentPreimage(detail["id"], record["manifest"]["root_sha256"],
        record["previous"]["id"], marker["previous_release_sha256"],
        detail["base"], detail["candidate"], marker["wan"], "committed-stopped",
        marker["kernel"], "original-epoch-ack-retired",
        retired_ready_sha256=marker["retired_ready_sha256"],
        idle_producer=tuple(tuple(row) for row in marker["idle_producer"]))


def _linked_learning_pins_match(record: dict, running, config_fd: int, *,
                                pretraffic_sha256: str | None) -> bool:
    if "linked_learning" not in record:
        return True
    _validate_linked_learning(record)
    marker = record["linked_learning"]
    if (record["phase"] not in ("activated", "epoch-finalizing") or running is None or
            pretraffic_sha256 != marker["pretraffic_sha256"]):
        return False
    from neutral_schema3_quiescent_preimage import _first_running_digest
    from shared_apply_seal import WORK
    return marker["running_sha256"] == _first_running_digest(
        WORK / record["detail"]["id"] / "release", running, config_fd=config_fd)


def _validate_running_auto_retirement(record: dict) -> None:
    """A nonterminal original WAL checkpoint, never physical authorization.

    Retain the complete previous terminal record, including first-owner
    pins or predecessor linkage, without treating it as a live owner.
    The new candidate is sealed but not yet bound to an immutable root.
    """
    marker = record["running_auto_retirement"]
    if (set(record) - {"stop_cleanup"} != {"schema", "phase", "detail", "previous",
                        "previous_manifest", "running_auto_retirement"} or
            record["phase"] != RUNNING_AUTO_RETIRING or
            type(marker) is not dict or set(marker) != {
                "schema", "previous_record", "candidate_seal_sha256",
                "running_proof_sha256"} or
            type(marker["schema"]) is not int or marker["schema"] != 1 or
            any(type(marker[key]) is not str or not DIGEST.fullmatch(marker[key])
                for key in ("candidate_seal_sha256", "running_proof_sha256"))):
        raise SharedOperationError("untrusted RUNNING Auto retirement checkpoint")
    old = marker["previous_record"]
    # Fixed terminal shape before recursive validation; never permit nested
    # pending intents or an unbounded chain of archived transactions.
    required = {"schema", "phase", "detail", "manifest"}
    optional = {"previous", "previous_manifest", "first_running_sha256",
                "first_pretraffic_sha256", "first_retry_archive"}
    if (type(old) is not dict or not required <= set(old) or
            set(old) - required - optional or old["phase"] != "committed" or
            ("previous" in old) != ("previous_manifest" in old)):
        raise SharedOperationError("RUNNING Auto retirement predecessor shape refused")
    _validate_record(old)
    detail, previous = record["detail"], record["previous"]
    if (old["detail"] != previous or old["manifest"] != record["previous_manifest"] or
            old["manifest"]["schema"] != 2 or
            detail["page"] != "strategies" or previous["page"] != "strategies" or
            detail["base"] != previous["candidate"] or detail["candidate"] == detail["base"] or
            detail["changed_fields"] != ["general.autorestart"] or
            detail["id"] in (previous["id"], (old.get("previous") or {}).get("id"))):
        raise SharedOperationError("RUNNING Auto retirement predecessor or delta refused")


def _validate_running_auto_origin(record: dict) -> None:
    """The original retired RUNNING intent survives the linked transaction.

    Reconstruct the pending record and validate its exact canonical digest.
    A physical rollback leaves a nonterminal restore-required checkpoint;
    neither a stopped predecessor nor a matched Config clears the intent.
    """
    from auto_detect_owner import PendingAutoLearningScope
    marker = record["running_auto_origin"]
    fields = {"schema", "retirement", "cleanup", "wal_sha256",
              "retired_tree_sha256", "retired_ready_sha256", "idle_producer"}
    if type(marker) is dict and marker.get("schema") == 2:
        fields.add("retired_postimages")
    recovery = type(marker) is dict and "recovery" in marker
    rebuilt = type(marker) is dict and "rebuilt" in marker
    if recovery:
        fields.add("recovery")
    if rebuilt:
        fields.add("rebuilt")
    required = {"schema", "phase", "detail", "previous", "previous_manifest",
                "running_auto_origin"}
    phase = record["phase"]
    if phase in ("activating", "activated", "epoch-finalizing"):
        required |= {"manifest", "linked_learning"}
    # A refusal before root binding still owes the original RUNNING.
    # An unbound failed candidate keeps its exact original detached seal.
    allowed = required | ({"manifest"} if phase in ("prepared", RUNNING_AUTO_RESTORE_REQUIRED) else set())
    if (phase not in ("prepared", "activating", "activated", "epoch-finalizing",
                      RUNNING_AUTO_RESTORE_REQUIRED) or
            not required <= set(record) or set(record) - allowed or
            type(marker) is not dict or set(marker) != fields or
            type(marker["schema"]) is not int or marker["schema"] not in (1, 2) or
            any(type(marker[key]) is not str or not DIGEST.fullmatch(marker[key])
                for key in ("wal_sha256", "retired_tree_sha256", "retired_ready_sha256")) or
            type(marker["idle_producer"]) is not list or
            any(type(row) is not list for row in marker["idle_producer"])):
        raise SharedOperationError("untrusted RUNNING Auto retired handoff")
    if marker["schema"] == 2:
        paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")
        pins = marker["retired_postimages"]
        if (type(pins) is not list or len(pins) != len(paths) or
                any(type(row) is not list or len(row) != 2 or row[0] != path or
                    type(row[1]) is not str or not DIGEST.fullmatch(row[1])
                    for path, row in zip(paths, pins))):
            raise SharedOperationError("RUNNING Auto retired managed pins refused")
    original_detail = record["detail"]
    if recovery:
        transfer = marker["recovery"]
        if (type(transfer) is not dict or set(transfer) != {
                    "schema", "failed_detail", "failed_manifest", "failed_wal_sha256",
                    "candidate_seal_sha256"} or
                type(transfer["schema"]) is not int or transfer["schema"] != 1 or
                any(type(transfer[key]) is not str or not DIGEST.fullmatch(transfer[key])
                    for key in ("failed_wal_sha256", "candidate_seal_sha256"))):
            raise SharedOperationError("RUNNING Auto recovery transfer scope refused")
        original_detail = _validate_detail(transfer["failed_detail"])
        fresh = record["detail"]
        if (fresh["id"] in (original_detail["id"], record["previous"]["id"]) or
                fresh["page"] != "strategies" or fresh["changed_fields"] != [] or
                fresh["base"] != record["previous"]["candidate"] or
                fresh["candidate"] != fresh["base"]):
            raise SharedOperationError("RUNNING Auto recovery successor identity refused")
    failed_detail = original_detail
    if rebuilt:
        rebuild_transfer = marker["rebuilt"]
        if (type(rebuild_transfer) is not dict or set(rebuild_transfer) != {
                "schema", "original_detail", "prepared_wal_sha256",
                "candidate_seal_sha256"} or
                type(rebuild_transfer["schema"]) is not int or rebuild_transfer["schema"] != 1 or
                any(type(rebuild_transfer[key]) is not str or not DIGEST.fullmatch(rebuild_transfer[key])
                    for key in ("prepared_wal_sha256", "candidate_seal_sha256"))):
            raise SharedOperationError("RUNNING Auto rebuilt transfer scope refused")
        original_detail = _validate_detail(rebuild_transfer["original_detail"])
        if (failed_detail["id"] in (original_detail["id"], record["previous"]["id"],
                (marker["retirement"]["previous_record"].get("previous") or {}).get("id")) or
                {k:v for k,v in failed_detail.items() if k != "id"} !=
                {k:v for k,v in original_detail.items() if k != "id"}):
            raise SharedOperationError("RUNNING Auto rebuilt candidate changed intended Config")
        if recovery and record["detail"]["id"] == original_detail["id"]:
            raise SharedOperationError("RUNNING Auto recovery reused initial candidate ID")
        prepared = {"schema": SCHEMA, "phase": "prepared", "detail": original_detail,
                    "previous": record["previous"], "previous_manifest": record["previous_manifest"],
                    "running_auto_origin": {key:value for key,value in marker.items()
                                            if key not in ("rebuilt", "recovery")}}
        _validate_record(prepared)
        if PendingAutoLearningScope._digest(prepared) != rebuild_transfer["prepared_wal_sha256"]:
            raise SharedOperationError("RUNNING Auto rebuilt original WAL changed")
    pending = {"schema": SCHEMA, "phase": RUNNING_AUTO_RETIRING,
               "detail": original_detail, "previous": record["previous"],
               "previous_manifest": record["previous_manifest"],
               "running_auto_retirement": marker["retirement"],
               "stop_cleanup": marker["cleanup"]}
    _validate_record(pending)
    if recovery:
        if record["detail"]["id"] == (marker["retirement"]["previous_record"].get("previous") or {}).get("id"):
            raise SharedOperationError("RUNNING Auto recovery predecessor ID reused")
        failed = {"schema": SCHEMA, "phase": RUNNING_AUTO_RESTORE_REQUIRED,
                  "detail": failed_detail, "previous": record["previous"],
                  "previous_manifest": record["previous_manifest"],
                  "running_auto_origin": {key: value for key, value in marker.items()
                                          if key != "recovery"}}
        failed_pin = transfer["failed_manifest"]
        if failed_pin is not None:
            failed["manifest"] = failed_pin
        _validate_record(failed)
        if PendingAutoLearningScope._digest(failed) != transfer["failed_wal_sha256"]:
            raise SharedOperationError("RUNNING Auto recovery failed WAL changed")
    if PendingAutoLearningScope._digest(pending) != marker["wal_sha256"]:
        raise SharedOperationError("RUNNING Auto retired handoff WAL changed")
    _stopped_idle_producer_digest(tuple(tuple(row) for row in marker["idle_producer"]))
    if "manifest" in record and (
            record["manifest"]["schema"] != 2 or
            record["manifest"]["seal_sha256"] != _running_auto_candidate_seal_sha256(record)):
        raise SharedOperationError("RUNNING Auto retired handoff candidate pin changed")
    if "linked_learning" in record:
        linked = record["linked_learning"]
        if (type(linked) is not dict or
                linked.get("previous_release_sha256") != marker["retired_tree_sha256"] or
                linked.get("retired_ready_sha256") != marker["retired_ready_sha256"] or
                linked.get("idle_producer") != marker["idle_producer"]):
            raise SharedOperationError("RUNNING Auto linked preimage differs from retired handoff")


def _running_auto_candidate_seal_sha256(record: dict) -> str:
    """Select the immutable seal of the current attempt, not its failed parent."""
    marker = record["running_auto_origin"]
    if "recovery" in marker:
        return marker["recovery"]["candidate_seal_sha256"]
    if "rebuilt" in marker:
        return marker["rebuilt"]["candidate_seal_sha256"]
    return marker["retirement"]["candidate_seal_sha256"]


def _qualify_running_auto_linked_preimage(record: dict, preimage) -> None:
    """Compare the original bound read-only proof to the durable handoff.

    Called only after original Config/queue/tree/kernel witnesses. No
    authority to use a historical marker as a fresh physical observation.
    """
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    if type(record) is not dict or "running_auto_origin" not in record:
        raise SharedOperationError("RUNNING Auto linked origin required")
    _validate_record(record)
    marker = record["running_auto_origin"]
    if (type(preimage) is not QuiescentPreimage or
            record["phase"] not in ("prepared", "activating", "activated", "epoch-finalizing") or
            record.get("manifest", {}).get("schema") != 2 or
            preimage.generation != record["detail"]["id"] or
            preimage.root_sha256 != record["manifest"]["root_sha256"] or
            preimage.previous_generation != record["previous"]["id"] or
            preimage.config_base_sha256 != record["detail"]["base"] or
            preimage.config_candidate_sha256 != record["detail"]["candidate"] or
            preimage.old_state != "committed-stopped" or
            preimage.retirement_state != "original-epoch-ack-retired" or
            preimage.previous_release_sha256 != marker["retired_tree_sha256"] or
            preimage.retired_ready_sha256 != marker["retired_ready_sha256"] or
            preimage.idle_producer != tuple(tuple(row) for row in marker["idle_producer"]) or
            preimage.authorization != "NONE" or preimage.physical_transition_allowed or
            preimage.promotion_allowed or preimage.original_executor_recheck_required is not True):
        raise SharedOperationError("RUNNING Auto linked physical preimage differs from retired handoff")



def _validate_auto_remove_restore_checkpoint(record: dict) -> None:
    """Only the exact retired schema2 Remove trial may retain this WAL pin.

    The marker is evidence, not an ordinary owner or a physical permit.
    It has no generic NEXT transition and cannot be synthesized by record().
    """
    fields = {"schema", "operation_id", "previous_id", "candidate_sha256",
              "resource_scope_sha256", "previous_tree_sha256", "trial_tree_sha256",
              "restored_tree_sha256", "managed_postimages", "previous_ready_sha256",
              "trial_ready_sha256", "idle_producer"}
    marker = record["auto_remove_restore"]
    if (set(record) != {"schema", "phase", "detail", "previous", "manifest",
                        "previous_manifest", "auto_remove_restore"} or
            record["phase"] not in AUTO_REMOVE_RESTORE_PHASES or
            record["manifest"]["schema"] != 2 or record["previous_manifest"]["schema"] != 2 or
            record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
            record["detail"]["changed_fields"] != [] or
            record["detail"]["base"] != record["detail"]["candidate"] or
            record["previous"]["candidate"] != record["detail"]["base"] or
            type(marker) is not dict or set(marker) != fields or
            type(marker["schema"]) is not int or marker["schema"] != 1 or
            marker["operation_id"] != record["detail"]["id"] or
            marker["previous_id"] != record["previous"]["id"] or
            marker["candidate_sha256"] != record["detail"]["candidate"] or
            any(type(marker[key]) is not str or not DIGEST.fullmatch(marker[key])
                for key in fields - {"schema", "operation_id", "previous_id",
                                      "managed_postimages", "idle_producer"})):
        raise SharedOperationError("invalid original Auto Remove restore checkpoint")
    images = marker["managed_postimages"]
    paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")
    if (type(images) is not list or len(images) != len(paths) or
            any(type(row) is not list or len(row) != 3 or row[0] != name or
                any(type(digest) is not str or not DIGEST.fullmatch(digest)
                    for digest in row[1:]) for name, row in zip(paths, images)) or
            type(marker["idle_producer"]) is not list or
            any(type(row) is not list for row in marker["idle_producer"])):
        raise SharedOperationError("invalid original Auto Remove restore postimages")
    _stopped_idle_producer_digest(tuple(tuple(row) for row in marker["idle_producer"]))



def _validate_auto_remove_recovery_prepared(record: dict) -> None:
    """A fresh detached successor owns the obligation, not the live runtime.

    Keep the complete original tree-restored record as bounded historical
    provenance. Its trial/root, previous/root, both READY receipts, resource
    correlation and restored projection must survive the one WAL transfer.
    This dedicated phase has no generic NEXT transition or binding authority.
    """
    marker = record["auto_remove_recovery"]
    activating = record["phase"] in AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES
    activated = record["phase"] in (AUTO_REMOVE_RECOVERY_ACTIVATED, AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING)
    marker_fields = {"schema","restored_record","restored_wal_sha256","candidate_seal_sha256"}
    if activating:
        marker_fields.add("activation")
    if activated:
        marker_fields.add("staged")
    if (set(record)-{"manifest"} != {"schema","phase","detail","previous","previous_manifest",
                        "auto_remove_recovery"} or
            record["phase"] not in AUTO_REMOVE_RECOVERY_PHASES or
            type(marker) is not dict or set(marker) != marker_fields or
            type(marker["schema"]) is not int or marker["schema"] != 1 or
            any(type(marker[key]) is not str or not DIGEST.fullmatch(marker[key])
                for key in ("restored_wal_sha256","candidate_seal_sha256"))):
        raise SharedOperationError("invalid Auto Remove fresh PREPARED obligation")
    if activating:
        activation = marker["activation"]
        if ("manifest" not in record or type(activation) is not dict or
                set(activation) not in ({"wan","kernel"},{"wan","kernel","launch_claimed"}) or
                ("launch_claimed" in activation and activation["launch_claimed"] is not True) or
                type(activation["wan"]) is not str or
                not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,31}", activation["wan"]) or
                activation["kernel"] not in ("native-kernel-absent","native-managed-kernel-empty")):
            raise SharedOperationError("invalid Auto Remove fresh ACTIVATING preimage")
    if activated:
        staged = marker["staged"]
        if (activation.get("launch_claimed") is not True or
                type(staged) is not dict or set(staged) != {
                "running_sha256","pretraffic_sha256","release_sha256"} or
                any(type(value) is not str or not DIGEST.fullmatch(value) for value in staged.values())):
            raise SharedOperationError("invalid Auto Remove fresh ACTIVATED pins")
    if "manifest" in record and (record["manifest"]["schema"] != 2 or
            record["manifest"]["seal_sha256"] != marker["candidate_seal_sha256"]):
        raise SharedOperationError("Auto Remove fresh root binding changed")
    history = marker["restored_record"]
    # Bound recursion: only the exact old checkpoint shape can be nested.
    if (type(history) is not dict or set(history) != {
            "schema","phase","detail","previous","manifest","previous_manifest","auto_remove_restore"} or
            history["phase"] != AUTO_REMOVE_TREE_RESTORED):
        raise SharedOperationError("invalid Auto Remove historical checkpoint")
    _validate_record(history)
    if (_auto_remove_checkpoint_digest(history) != marker["restored_wal_sha256"] or
            record["previous"] != history["previous"] or
            record["previous_manifest"] != history["previous_manifest"] or
            record["detail"]["id"] in (history["detail"]["id"],history["previous"]["id"]) or
            record["detail"]["page"] != "strategies" or
            record["detail"]["base"] != history["detail"]["candidate"] or
            record["detail"]["candidate"] != history["detail"]["candidate"] or
            record["detail"]["changed_fields"] != []):
        raise SharedOperationError("Auto Remove fresh PREPARED lineage changed")


def _auto_remove_recovery_preimage(record: dict):
    """Reconstruct the nonauthorizing preimage from the exact durable pins."""
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    _validate_record(record)
    if record["phase"] not in AUTO_REMOVE_RECOVERY_POSTINSTALL_PHASES:
        raise SharedOperationError("Auto Remove staged preimage required")
    detail = record["detail"]
    marker = record["auto_remove_recovery"]
    history = marker["restored_record"]["auto_remove_restore"]
    activation = marker["activation"]
    return QuiescentPreimage(
        detail["id"], record["manifest"]["root_sha256"], record["previous"]["id"],
        history["restored_tree_sha256"], detail["base"], detail["candidate"],
        activation["wan"], "auto-remove-recovery-stopped", activation["kernel"],
        "original-auto-remove-two-epochs-retired",
        retired_ready_sha256=history["previous_ready_sha256"],
        idle_producer=tuple(tuple(row) for row in history["idle_producer"]))


def _auto_remove_checkpoint_digest(record: dict) -> str:
    """Same canonical bytes as the one original WAL writer; not authority."""
    return hashlib.sha256((json.dumps(record, sort_keys=True, separators=(",",":"),
        ensure_ascii=True) + "\n").encode("ascii")).hexdigest()


def _auto_remove_recovery_terminal(record: dict) -> dict:
    _validate_record(record)
    if record["phase"] != AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING:
        raise SharedOperationError("Auto Remove terminal requires epoch-finalizing WAL")
    terminal = {key:value for key,value in record.items() if key != "auto_remove_recovery"}
    terminal["phase"] = "committed"
    _validate_record(terminal)
    return terminal


def _auto_remove_recovery_handoff_pin(record: dict) -> dict:
    terminal = _auto_remove_recovery_terminal(record)
    return {"owner":{key:record["detail"][key] for key in ("id","page","candidate")},
            "seal_sha256":record["manifest"]["seal_sha256"],
            "pending_wal_sha256":_auto_remove_checkpoint_digest(record),
            "committed_wal_sha256":_auto_remove_checkpoint_digest(terminal),
            "pending_record":json.loads(json.dumps(record,ensure_ascii=True))}


def _auto_remove_cold_terminal(record: dict) -> dict:
    _validate_record(record)
    if record["phase"] != AUTO_REMOVE_COLD_EPOCH_FINALIZING:
        raise SharedOperationError("Auto Remove cold terminal requires epoch-finalizing WAL")
    terminal = {key:value for key,value in record.items() if key not in (
        "auto_remove_cold_successor","auto_remove_cold_activation","auto_remove_cold_staged")}
    terminal["phase"] = "committed"
    _validate_record(terminal)
    return terminal


def _auto_remove_cold_handoff_pin(record: dict) -> dict:
    terminal = _auto_remove_cold_terminal(record)
    return {"owner":{key:record["detail"][key] for key in ("id","page","candidate")},
            "seal_sha256":record["manifest"]["seal_sha256"],
            "pending_wal_sha256":_auto_remove_checkpoint_digest(record),
            "committed_wal_sha256":_auto_remove_checkpoint_digest(terminal),
            "pending_record":json.loads(json.dumps(record,ensure_ascii=True))}


def _validate_auto_remove_cold_prepared(record: dict) -> None:
    """Bounded nonterminal cold transfer; no generic NEXT or live owner."""
    marker = record["auto_remove_cold_successor"]
    detail,prior = record["detail"],record.get("previous")
    if (set(record) - {"manifest","auto_remove_cold_activation","auto_remove_cold_staged"} != {"schema","phase","detail","previous","previous_manifest",
                        "auto_remove_cold_successor"} or
            record["phase"] not in AUTO_REMOVE_COLD_PHASES or
            type(prior) is not dict or record["previous_manifest"]["schema"] != 2 or
            detail["page"] != "strategies" or prior["page"] != "strategies" or
            detail["base"] != detail["candidate"] or detail["candidate"] != prior["candidate"] or
            detail["changed_fields"] != [] or type(marker) is not dict or
            set(marker) != {"owner","seal_sha256","prior_wal_sha256","retired_tree_sha256","managed"} or
            marker["owner"] != {key:detail[key] for key in ("id","page","candidate")} or
            any(type(marker[key]) is not str or not DIGEST.fullmatch(marker[key]) for key in
                ("seal_sha256","prior_wal_sha256","retired_tree_sha256"))):
        raise SharedOperationError("invalid Auto Remove cold PREPARED obligation")
    if "manifest" in record and (record["manifest"]["schema"] != 2 or
            record["manifest"]["seal_sha256"] != marker["seal_sha256"]):
        raise SharedOperationError("invalid Auto Remove cold PREPARED manifest pin")
    managed = marker["managed"]
    if (type(managed) is not list or len(managed) != 2 or
            any(type(row) is not list or len(row) != 2 or
                type(row[1]) is not str or not DIGEST.fullmatch(row[1]) for row in managed) or
            [row[0] for row in managed] !=
                ["managed/hostlist-youtube.txt","managed/hostlist-user.txt"]):
        raise SharedOperationError("invalid Auto Remove cold PREPARED managed pins")
    if (record["phase"] in (*AUTO_REMOVE_COLD_POSTINSTALL_PHASES,AUTO_REMOVE_COLD_FAILED)) != ("auto_remove_cold_activation" in record):
        raise SharedOperationError("invalid Auto Remove cold activation obligation")
    if "auto_remove_cold_activation" in record:
        activation = record["auto_remove_cold_activation"]
        fields = {"wan","kernel","retired_ready_sha256","idle_producer"}
        if ("manifest" not in record or type(activation) is not dict or
                set(activation) not in (fields,fields|{"launch_claimed"}) or
                ("launch_claimed" in activation and activation["launch_claimed"] is not True) or
                type(activation["wan"]) is not str or
                not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,31}",activation["wan"]) or
                activation["kernel"] not in ("native-kernel-absent","native-managed-kernel-empty") or
                type(activation["retired_ready_sha256"]) is not str or
                not DIGEST.fullmatch(activation["retired_ready_sha256"]) or
                type(activation["idle_producer"]) is not list or
                any(type(row) is not list for row in activation["idle_producer"])):
            raise SharedOperationError("invalid Auto Remove cold activation pins")
        _stopped_idle_producer_digest(tuple(tuple(row) for row in activation["idle_producer"]))
    if record["phase"] == AUTO_REMOVE_COLD_FAILED and activation.get("launch_claimed") is not True:
        raise SharedOperationError("Auto Remove cold failed claim required")
    if (record["phase"] in AUTO_REMOVE_COLD_STAGED_PHASES) != ("auto_remove_cold_staged" in record):
        raise SharedOperationError("invalid Auto Remove cold staged obligation")
    if "auto_remove_cold_staged" in record:
        staged = record["auto_remove_cold_staged"]
        if (activation.get("launch_claimed") is not True or type(staged) is not dict or
                set(staged) != {"running_sha256","pretraffic_sha256","release_sha256"} or
                any(type(value) is not str or not DIGEST.fullmatch(value) for value in staged.values())):
            raise SharedOperationError("invalid Auto Remove cold staged pins")


def _auto_remove_cold_preimage(record: dict):
    """Reconstruct only the private S11 cold activation receipt."""
    from neutral_schema3_quiescent_preimage import QuiescentPreimage
    _validate_record(record)
    if record["phase"] not in (*AUTO_REMOVE_COLD_POSTINSTALL_PHASES,AUTO_REMOVE_COLD_FAILED):
        raise SharedOperationError("Auto Remove cold activation required")
    detail, activation = record["detail"],record["auto_remove_cold_activation"]
    return QuiescentPreimage(
        detail["id"],record["manifest"]["root_sha256"],record["previous"]["id"],
        record["auto_remove_cold_successor"]["retired_tree_sha256"],
        detail["base"],detail["candidate"],activation["wan"],
        "auto-remove-cold-stopped",activation["kernel"],"original-auto-remove-cold-epoch-retired",
        retired_ready_sha256=activation["retired_ready_sha256"],
        idle_producer=tuple(tuple(row) for row in activation["idle_producer"]))


def _auto_remove_cold_prepared_projection(terminal: dict, pin: dict) -> dict:
    _validate_record(terminal)
    if ((terminal["phase"] != "committed" and not _auto_remove_early_restored(terminal)) or
            pin["prior_wal_sha256"] != _auto_remove_checkpoint_digest(terminal)):
        raise SharedOperationError("Auto Remove cold PREPARED predecessor refused")
    owner = pin["owner"]
    result = {"schema":SCHEMA,"phase":AUTO_REMOVE_COLD_PREPARED,
              "detail":{**owner,"base":owner["candidate"],"changed_fields":[]},
              "previous":committed_owner(terminal),"previous_manifest":committed_manifest(terminal),
              "auto_remove_cold_successor":pin}
    _validate_record(result)
    return result


def _auto_remove_early_restored(record: dict) -> bool:
    """Pristine saved-unchanged trial, including a cut before S10 binding.

    Private Remove projection only; not a new public restored Start class.
    """
    return (type(record) is dict and record.get("phase") == "restored" and
            set(record)-{"manifest"} == {"schema","phase","detail","previous","previous_manifest"} and
            record["previous_manifest"].get("schema") == 2 and
            ("manifest" not in record or record["manifest"].get("schema") == 2) and
            record["detail"]["page"] == record["previous"]["page"] == "strategies" and
            record["detail"]["base"] == record["detail"]["candidate"] == record["previous"]["candidate"] and
            record["detail"]["changed_fields"] == [] and
            record["detail"]["id"] != record["previous"]["id"])


def _auto_remove_early_origin(origin: dict) -> tuple:
    if (type(origin) is not dict or set(origin) != {"record","wal_sha256","resource_sha256","trial"} or
            type(origin["record"]) is not dict or
            any(type(origin[key]) is not str or not DIGEST.fullmatch(origin[key])
                for key in ("wal_sha256","resource_sha256"))):
        raise SharedOperationError("invalid Auto Remove early rollback origin")
    record = origin["record"]
    _validate_record(record)
    owner = committed_owner(record)
    manifest = committed_manifest(record)
    if ((record["phase"] != "committed" and not _auto_remove_early_restored(record)) or
            owner is None or manifest is None or manifest["schema"] != 2 or
            owner["page"] != "strategies" or
            {"found","failure","stop_force","stop_cleanup"} & record.keys() or
            _auto_remove_checkpoint_digest(record) != origin["wal_sha256"]):
        raise SharedOperationError("Auto Remove early original WAL changed")
    used = {record["detail"]["id"],owner["id"]}
    if "previous" in record:
        used.add(record["previous"]["id"])
    trial = origin["trial"]
    if trial is not None:
        if (type(trial) is not dict or set(trial) != {"owner","seal_sha256"} or
                type(trial["owner"]) is not dict or set(trial["owner"]) != {"id","page","candidate"} or
                not OP_ID.fullmatch(trial["owner"]["id"]) or trial["owner"]["id"] == owner["id"] or
                trial["owner"]["page"] != "strategies" or trial["owner"]["candidate"] != owner["candidate"] or
                not DIGEST.fullmatch(trial["seal_sha256"]) or
                (record["phase"] == "restored" and (trial["owner"]["id"] != record["detail"]["id"] or
                    ("manifest" in record and record["manifest"]["seal_sha256"] != trial["seal_sha256"])))):
            raise SharedOperationError("Auto Remove early trial identity changed")
        used.add(trial["owner"]["id"])
    elif record["phase"] == "restored":
        raise SharedOperationError("Auto Remove early restored trial binding absent")
    return record,frozenset(used)


def _auto_remove_forward_origin(origin: dict) -> tuple:
    """The committed trial is the irreversible predecessor, not the old owner."""
    if (type(origin) is not dict or set(origin)!={"record","wal_sha256","resource_sha256","trial","direction"} or
            origin["direction"]!="forward" or type(origin["record"]) is not dict or
            any(type(origin[key]) is not str or not DIGEST.fullmatch(origin[key])
                for key in ("wal_sha256","resource_sha256"))):
        raise SharedOperationError("invalid Auto Remove forward origin")
    record = origin["record"]
    _validate_record(record)
    if (set(record)!={"schema","phase","detail","previous","manifest","previous_manifest"} or
            record["phase"]!="committed" or record["manifest"]["schema"]!=2 or
            record["previous_manifest"]["schema"]!=2 or
            record["detail"]["page"]!=record["previous"]["page"] or record["detail"]["page"]!="strategies" or
            record["detail"]["base"]!=record["detail"]["candidate"] or
            record["detail"]["candidate"]!=record["previous"]["candidate"] or
            record["detail"]["changed_fields"]!=[] or
            origin["trial"]!={"owner":{key:record["detail"][key] for key in ("id","page","candidate")},
                              "seal_sha256":record["manifest"]["seal_sha256"]} or
            _auto_remove_checkpoint_digest(record)!=origin["wal_sha256"]):
        raise SharedOperationError("Auto Remove forward original lineage changed")
    return record,frozenset((record["detail"]["id"],record["previous"]["id"]))


def _auto_remove_cold_completed_chain(origin: dict, completed: list) -> tuple:
    """Read-only exact provenance for completed cold cycles and their failures.

    Each entry retains its final handoff and failed attempts separately.
    The original recovery pin is never rewritten. This projection is not
    a resource-journal writer and does not authorize retirement or Start.
    """
    if type(origin) is not dict or type(completed) is not list or len(completed) > 32:
        raise SharedOperationError("invalid Auto Remove completed cold history")
    if "record" in origin:
        terminal,identities = (_auto_remove_forward_origin(origin) if "direction" in origin
                               else _auto_remove_early_origin(origin))
        used = set(identities)
    else:
        pending = origin.get("pending_record")
        if type(pending) is not dict or origin != _auto_remove_recovery_handoff_pin(pending):
            raise SharedOperationError("Auto Remove completed cold origin changed")
        terminal = _auto_remove_recovery_terminal(pending)
        restored = pending["auto_remove_recovery"]["restored_record"]
        used = {restored["previous"]["id"],restored["detail"]["id"],terminal["detail"]["id"]}
    for entry in completed:
        if (type(entry) is not dict or set(entry) != {"handoff","failures"} or
                type(entry["handoff"]) is not dict or
                type(entry["handoff"].get("pending_record")) is not dict or
                type(entry["failures"]) is not list or len(entry["failures"]) > 32):
            raise SharedOperationError("invalid Auto Remove completed cold cycle")
        final = entry["handoff"]["pending_record"]
        if entry["handoff"] != _auto_remove_cold_handoff_pin(final):
            raise SharedOperationError("Auto Remove completed cold handoff changed")
        selected = final["auto_remove_cold_successor"]
        for record in [*entry["failures"],final]:
            _validate_record(record)
            phase = AUTO_REMOVE_COLD_EPOCH_FINALIZING if record is final else AUTO_REMOVE_COLD_FAILED
            if record["phase"] != phase:
                raise SharedOperationError("Auto Remove completed cold outcome changed")
            marker = record["auto_remove_cold_successor"]
            identity = record["detail"]["id"]
            projection = {**{k:v for k,v in record.items() if k not in
                ("manifest","auto_remove_cold_activation","auto_remove_cold_staged")},
                "phase":AUTO_REMOVE_COLD_PREPARED}
            if (identity in used or
                    marker["retired_tree_sha256"] != selected["retired_tree_sha256"] or
                    marker["managed"] != selected["managed"] or
                    projection != _auto_remove_cold_prepared_projection(terminal,marker)):
                raise SharedOperationError("Auto Remove completed cold lineage changed")
            used.add(identity)
        terminal = _auto_remove_cold_terminal(final)
    return terminal,frozenset(used)


def _auto_remove_cold_after_terminal_projection(origin: dict, completed: list,
                                                 actual: dict, selected: dict) -> dict:
    """Project a fresh PREPARED from the last successful terminal, not FAILED."""
    terminal,used = _auto_remove_cold_completed_chain(origin,completed)
    if (not completed or actual != terminal or type(selected) is not dict or
            type(selected.get("owner")) is not dict or
            selected["owner"].get("id") in used):
        raise SharedOperationError("Auto Remove completed cold successor refused")
    return _auto_remove_cold_prepared_projection(terminal,selected)


def _ipfw_stderr_excerpt(code: object) -> str | None:
    """Map only the original adapter's finite stderr code to a safe line."""
    if type(code) is not str:
        return None
    from voice_ipfw_adapter import IPFW_ADD_STDERR_EXCERPTS
    return IPFW_ADD_STDERR_EXCERPTS.get(code)


def _failure_stderr_excerpt(failure_code: object, stderr_code: object) -> str | None:
    """Resolve only a finite code from the matching original producer."""
    if type(stderr_code) is not str:
        return None
    if failure_code == "IPFW_ATTACH_FAILED":
        return _ipfw_stderr_excerpt(stderr_code)
    if failure_code == "ENGINE_START_UNVERIFIED":
        from engine_start_diagnostics import ENGINE_STDERR_EXCERPTS
        return ENGINE_STDERR_EXCERPTS.get(stderr_code)
    return None


def _stopped_physical_diagnostic(raw: bytes, marker: str) -> tuple | None:
    """Private same-request actuator trace, not a WAL event or recovery proof."""
    if (type(raw) is not bytes or len(raw) > 8192 or
            marker not in ("SX21", "SX22", "SX23") or
            raw.count(b"S13_STOPPED_DIAGNOSTIC=") != 1):
        return None
    lines = raw.split(b"\n")[:-1]
    # No detail from a truncated/ambiguous trace. The old stage remains usable.
    explicit = [line for line in lines if re.fullmatch(
        rb"S13_STOPPED_TRACE=SX(?:0[0-5]|1[4-9]|2[0-3])", line)]
    if explicit != [b"S13_STOPPED_TRACE=" + marker.encode("ascii")]:
        return None
    match = next((re.fullmatch(
        rb"S13_STOPPED_DIAGNOSTIC=(SX2[1-3]):(1|70):(-|[a-z0-9-]{1,40})", line)
        for line in lines[:64] if line.startswith(b"S13_STOPPED_DIAGNOSTIC=")), None)
    if match is None or match[1].decode("ascii") != marker:
        return None
    rc = int(match[2])
    code = None if match[3] == b"-" else match[3].decode("ascii")
    event_code = "IPFW_ATTACH_FAILED" if marker == "SX23" else "ENGINE_START_UNVERIFIED"
    if ((marker == "SX23" and rc != 1) or
            (code is not None and _failure_stderr_excerpt(event_code, code) is None)):
        return None
    return rc, code


def _restored_linked_start_shape(record: dict | None) -> bool:
    """Original saved-unchanged linked Auto shape, without recursive validation."""
    if type(record) is not dict or record.get("phase") != "restored":
        return False
    try:
        if set(record) - {"saved_start_failure"} != {"schema", "phase", "detail", "previous",
                           "manifest", "previous_manifest"}:
            return False
        failed, prior = record["detail"], record["previous"]
        return (record["manifest"]["schema"] == 2 and
                record["previous_manifest"]["schema"] == 2 and
                failed["page"] == prior["page"] == "strategies" and
                failed["changed_fields"] == [] and
                failed["base"] == failed["candidate"] == prior["candidate"] and
                failed["id"] != prior["id"])
    except (KeyError, ValueError, TypeError, RuntimeError, AttributeError):
        return False


def _saved_start_failure_event(operation: str, stage: str, cause: str,
                               stderr_code: str | None) -> dict:
    if stage == "D16" and type(cause) is str and cause in EARLY_START_CAUSES:
        code = "ENGINE_START_UNVERIFIED"
    elif stage == "D17" and cause == "rule-add-rejected":
        code = "IPFW_ATTACH_FAILED"
    else:
        raise SharedOperationError("invalid original saved Start cause")
    if (type(operation) is not str or not OP_ID.fullmatch(operation) or
            (stderr_code is not None and _failure_stderr_excerpt(code, stderr_code) is None)):
        raise SharedOperationError("invalid original saved Start diagnostic")
    event = {"schema": 1, "code": code, "action": "start",
             "operation_id": operation, "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "exit_status": None, "cause": cause}
    if stderr_code is not None:
        event["stderr_code"] = stderr_code
    return event


def _validate_saved_start_failure(record: dict) -> None:
    event = record["saved_start_failure"]
    fields = {"schema", "code", "action", "operation_id", "observed_at", "exit_status", "cause"}
    if type(event) is dict and "stderr_code" in event:
        if _failure_stderr_excerpt(event.get("code"), event["stderr_code"]) is None:
            raise SharedOperationError("untrusted saved Start stderr code")
        fields.add("stderr_code")
    if (not _restored_linked_start_shape(record) or type(event) is not dict or
            set(event) != fields or type(event["schema"]) is not int or event["schema"] != 1 or
            event["action"] != "start" or
            not ((event["code"] == "IPFW_ATTACH_FAILED" and event["cause"] == "rule-add-rejected") or
                 (event["code"] == "ENGINE_START_UNVERIFIED" and type(event["cause"]) is str and
                  event["cause"] in EARLY_START_CAUSES)) or
            event["operation_id"] != record["detail"]["id"] or event["exit_status"] is not None or
            type(event["observed_at"]) is not str or len(event["observed_at"]) != 20):
        raise SharedOperationError("untrusted original saved Start diagnostic")
    try:
        at = datetime.strptime(event["observed_at"], "%Y-%m-%dT%H:%M:%SZ")
        if at.strftime("%Y-%m-%dT%H:%M:%SZ") != event["observed_at"]:
            raise ValueError("noncanonical")
    except ValueError as exc:
        raise SharedOperationError("untrusted original saved Start diagnostic time") from exc


def _first_inert_pending_failure_scope(record: object) -> bool:
    """An observed failure is not a new phase or recovery authorization."""
    return (type(record) is dict and
            set(record) - {"failure"} == {"schema", "phase", "detail", "manifest"} and
            record.get("phase") == "activating" and
            type(record.get("manifest")) is dict and record["manifest"].get("schema") == 1 and
            type(record.get("detail")) is dict and record["detail"].get("page") == "strategies" and
            record["detail"].get("base") != record["detail"].get("candidate") and
            bool(record["detail"].get("changed_fields")))


def _first_inert_physical_diagnostic(raw: bytes) -> tuple | None:
    """Exact finite original first-enabled actuator refusal, never raw stderr."""
    if (type(raw) is not bytes or len(raw) > 8192 or not raw.endswith(b"\n") or
            raw.count(b"S10_FIRST_DIAGNOSTIC=") != 1):
        return None
    lines = raw.split(b"\n")[:-1]
    if len(lines) > 64:
        return None
    match = next((re.fullmatch(
        rb"S10_FIRST_DIAGNOSTIC=(D16|D17):(1|70):(no-live-pid|stability-unverified|rule-add-rejected):(-|[a-z0-9-]{1,40})", line)
        for line in lines if line.startswith(b"S10_FIRST_DIAGNOSTIC=")), None)
    if match is None:
        return None
    stage, rc, cause, stderr = (part.decode("ascii") for part in match.groups())
    if [line for line in lines if re.fullmatch(rb"S10_FIRST_TRACE=D(?:1[4-9]|20)", line)] != [b"S10_FIRST_TRACE=" + match[1]]:
        return None
    code = "ENGINE_START_UNVERIFIED" if stage == "D16" else "IPFW_ATTACH_FAILED"
    if ((stage == "D16" and cause not in EARLY_START_CAUSES) or
            (stage == "D17" and (rc != "1" or cause != "rule-add-rejected")) or
            (stderr != "-" and _failure_stderr_excerpt(code, stderr) is None)):
        return None
    return stage, cause, None if stderr == "-" else stderr


def _validate_record(record: object) -> dict:
    # Existing unextended records remain readable; a new transaction can
    # retain precisely ONE predecessor inside the SAME durable journal.
    # No external previous-owner database or second lifecycle is introduced.
    # Failure metadata is optional only on a formerly committed owner.
    # Every original schema-1 record without it remains byte-compatible.
    keys = set(record) if type(record) is dict else set()
    allowed = (
        {"schema", "phase", "detail"},
        {"schema", "phase", "detail", "previous"},
        {"schema", "phase", "detail", "found"},
        {"schema", "phase", "detail", "previous", "found"},
    )
    if (type(record) is not dict or
            (keys - {"failure", "saved_start_failure", "manifest", "previous_manifest", "managed", "first_running_sha256",
                     "first_pretraffic_sha256", "first_retry_archive", "stop_force", "stop_cleanup",
                     "managed_learning_terminal", "running_predecessor", "stopped_predecessor", "linked_learning",
                     "running_auto_retirement", "running_auto_origin", "restored_remove_sha256",
                     "auto_remove_restore", "auto_remove_recovery",
                     "auto_remove_cold_successor", "auto_remove_cold_activation", "auto_remove_cold_staged"}) not in allowed or
            ("failure" in record and ((record.get("phase") not in
                                      ("committed", "requires-review", "restored") and
                                      not _first_inert_pending_failure_scope(record)) or
                                      "found" in record)) or
            type(record["schema"]) is not int or record["schema"] != SCHEMA or
            record["phase"] not in PHASES):
        raise SharedOperationError("invalid common Apply record")
    _validate_detail(record["detail"])
    if (record["phase"] == RUNNING_AUTO_RETIRING) != ("running_auto_retirement" in record):
        raise SharedOperationError("RUNNING Auto retirement phase lacks exact intent")
    if record["phase"] == RUNNING_AUTO_RESTORE_REQUIRED and "running_auto_origin" not in record:
        raise SharedOperationError("RUNNING Auto recovery phase lacks exact origin")
    if "running_auto_retirement" in record:
        _validate_running_auto_retirement(record)
    if "manifest" in record:
        _validate_manifest_binding(record["manifest"], record["detail"])
    if "running_auto_origin" in record:
        _validate_running_auto_origin(record)
    if "first_retry_archive" in record:
        history = record["first_retry_archive"]
        detail = record["detail"]
        if (type(history) is not dict or set(history) != {"id", "sha256"} or
                type(history["id"]) is not str or not OP_ID.fullmatch(history["id"]) or
                history["id"] == detail["id"] or
                type(history["sha256"]) is not str or not DIGEST.fullmatch(history["sha256"]) or
                detail["page"] != "strategies" or detail["base"] == detail["candidate"] or
                "general.enabled" not in detail["changed_fields"] or
                {"previous", "previous_manifest", "found", "managed"} & keys or
                ("manifest" in record and record["manifest"].get("schema") != 2) or
                record["phase"] not in ("prepared", "activating", "activated", "epoch-finalizing",
                                        "committed", "restored", "restore-failed", "requires-review")):
            raise SharedOperationError("invalid original first retry archive provenance")
    # No old Voice/Strategies record may invent protected physical or
    # Config-save uncertainty checkpoints without this exact found intent.
    if record["phase"] in FOUND_FILE_PHASES | FOUND_CONFIG_PHASES | {FOUND_RESTORING} and "found" not in record:
        raise SharedOperationError("found checkpoint missing original intent")
    if "found" in record:
        _validate_found_intent(record["found"], record["detail"], record["phase"],
                               running_prefix=("running_predecessor" in record or
                                   "stopped_predecessor" in record))
    if "previous" in record:
        _validate_detail(record["previous"])
        if record["previous"]["id"] == record["detail"]["id"]:
            raise SharedOperationError("common Apply predecessor ID reused")
    if "previous_manifest" in record:
        if "previous" not in record:
            raise SharedOperationError("invalid original predecessor root pin")
        _validate_manifest_binding(record["previous_manifest"], record["previous"])
        if "found" in record and (
                record["previous"]["candidate"] != record["detail"]["base"] or
                (record["phase"] != "prepared" and "manifest" not in record)):
            raise SharedOperationError("pinned found cannot mutate before candidate binding")
        if ("manifest" not in record and
                record["phase"] not in ("prepared", "restored", RUNNING_AUTO_RETIRING,
                                        RUNNING_AUTO_RESTORE_REQUIRED, AUTO_REMOVE_RECOVERY_PREPARED,
                                        AUTO_REMOVE_COLD_PREPARED)):
            raise SharedOperationError("unbound successor of immutable root")
    if (record["phase"] in AUTO_REMOVE_RESTORE_PHASES) != ("auto_remove_restore" in record):
        raise SharedOperationError("Auto Remove restore phase lacks exact checkpoint")
    if "auto_remove_restore" in record:
        _validate_auto_remove_restore_checkpoint(record)
    if (record["phase"] in AUTO_REMOVE_RECOVERY_PHASES) != ("auto_remove_recovery" in record):
        raise SharedOperationError("Auto Remove fresh recovery lacks exact obligation")
    if "auto_remove_recovery" in record:
        _validate_auto_remove_recovery_prepared(record)
    if (record["phase"] in AUTO_REMOVE_COLD_PHASES) != ("auto_remove_cold_successor" in record) or (
            "auto_remove_cold_activation" in record and record["phase"] not in (*AUTO_REMOVE_COLD_POSTINSTALL_PHASES,AUTO_REMOVE_COLD_FAILED)) or (
            "auto_remove_cold_staged" in record and record["phase"] not in AUTO_REMOVE_COLD_STAGED_PHASES):
        raise SharedOperationError("Auto Remove cold PREPARED lacks exact obligation")
    if "auto_remove_cold_successor" in record:
        _validate_auto_remove_cold_prepared(record)
    if "found" in record and "manifest" in record:
        if (record["phase"] in FOUND_RUNTIME_PHASES and
                not (record["phase"] == "activating" and
                     ("running_predecessor" in record or "stopped_predecessor" in record))):
            raise SharedOperationError("bound Found runtime witness not integrated")
        prior = record.get("previous")
        if ((prior is None and record["phase"] != "prepared") or
                (prior is not None and prior["candidate"] != record["detail"]["base"])):
            raise SharedOperationError("bound found predecessor Config mismatch")
    if ("managed" in record) != (record["phase"] in (MANAGED_WRITING, MANAGED_CONFIG_SAVING)):
        raise SharedOperationError("managed write phase lacks original intent")
    if "managed" in record:
        _validate_managed_write(record)
    if "managed_learning_terminal" in record:
        _managed_learning_terminal_pending(record)
    _validate_first_running_pin(record)
    if "running_predecessor" in record:
        _validate_running_predecessor(record)
    if "stopped_predecessor" in record:
        if "found" in record:
            _validate_stopped_found_prefix(record)
        else:
            _validate_stopped_predecessor(record)
    if "linked_learning" in record:
        _validate_linked_learning(record)
    if "restored_remove_sha256" in record and not _restored_inert_shape(record):
        raise SharedOperationError("invalid original restored Remove provenance")
    if "stop_force" in record:
        _validate_stop_force_intent(record["stop_force"], record)
    if "stop_cleanup" in record:
        cleanup_owner = (record["running_auto_retirement"]["previous_record"]
                         if record["phase"] == RUNNING_AUTO_RETIRING else record)
        _validate_stop_cleanup(record["stop_cleanup"], cleanup_owner)
    if "saved_start_failure" in record:
        _validate_saved_start_failure(record)
    if "failure" in record:
        failure = record["failure"]
        late_restored = _restored_inert_shape(record)
        late = record["phase"] == "committed" or late_restored
        early = record["phase"] == "requires-review" or _first_inert_pending_failure_scope(record)
        base_fields = {"schema", "code", "action", "operation_id",
                       "observed_at", "exit_status"}
        expected_fields = base_fields if late else base_fields | {"cause"}
        if (early and type(failure) is dict and
                failure.get("code") in ("IPFW_ATTACH_FAILED", "ENGINE_START_UNVERIFIED") and
                "stderr_code" in failure):
            if _failure_stderr_excerpt(failure["code"], failure["stderr_code"]) is None:
                raise SharedOperationError("untrusted original startup stderr code")
            expected_fields = expected_fields | {"stderr_code"}
        if (type(failure) is not dict or
                set(failure) != expected_fields or
                type(failure["schema"]) is not int or failure["schema"] != 1 or
                not ((late and failure["code"] == "ENGINE_EXIT_AFTER_READY" and
                      failure["action"] == "runtime-failure") or
                     (early and type(failure["cause"]) is str and
                      ((failure["code"] == "ENGINE_START_UNVERIFIED" and
                        failure["action"] == "engine-start" and
                        failure["cause"] in EARLY_START_CAUSES) or
                       (failure["code"] == "IPFW_ATTACH_FAILED" and
                        failure["action"] == "ipfw-attach" and
                        failure["cause"] in IPFW_ATTACH_CAUSES)))) or
                failure["operation_id"] != record["previous" if late_restored else "detail"]["id"] or
                failure["exit_status"] is not None or
                type(failure["observed_at"]) is not str or
                len(failure["observed_at"]) != 20):
            raise SharedOperationError("untrusted original runtime failure receipt")
        try:
            at = datetime.strptime(failure["observed_at"], "%Y-%m-%dT%H:%M:%SZ")
            if at.strftime("%Y-%m-%dT%H:%M:%SZ") != failure["observed_at"]:
                raise ValueError("noncanonical")
        except ValueError as exc:
            raise SharedOperationError("untrusted original runtime failure time") from exc
    return record


def committed_owner(record: dict | None) -> dict | None:
    """The live common owner is not erased by a subsequent rolled-back Apply."""
    if record is None:
        return None
    _validate_record(record)
    if "managed_learning_terminal" in record:
        # Until each native caller explicitly understands the pair, never
        # publish either the old generation or the new Config as both.
        raise SharedOperationError("managed learning terminal owner pair required")
    if record["phase"] == "committed":
        return record["detail"]
    if record["phase"] == "restored":
        return record.get("previous")
    return None


def committed_manifest(record: dict | None) -> dict | None:
    """Select only the actual terminal owner's pin, never an aborted candidate.

    An old unbound owner remains unbound. PREPARED and every nonterminal
    phase have no current committed root authority. The caller still
    needs original FD9, physical root and native owner preflight.
    """
    if committed_owner(record) is None:
        return None
    return record.get("manifest" if record["phase"] == "committed"
                      else "previous_manifest")


def native_committed_owner_witness(root: Path = DEFAULT_ROOT) -> dict:
    """Read exact common owner identity from the existing terminal journal.

    FD9 is required for the production CLI; the native shell additionally
    attests saved Config, sealed release, process census and managed IPFW.
    """
    record = SharedApplyOperation(root).read()
    if record is not None and {"stop_force", "stop_cleanup"} & record.keys():
        raise SharedOperationError("original Stop force intent requires recovery")
    if record is None or record["phase"] not in TERMINAL:
        raise SharedOperationError("no terminal common Apply owner")
    owner = committed_owner(record)
    if owner is None:
        raise SharedOperationError("no committed common Apply predecessor")
    return {key: owner[key] for key in ("id", "page", "candidate")}


class SharedApplyOperation:
    def __init__(self, root: Path = DEFAULT_ROOT, *, owner: int | None = None):
        self.root = Path(root)
        self.owner = os.geteuid() if owner is None else owner

    def read(self) -> dict | None:
        if not _exists(self.root):
            return None
        _secure(self.root, directory=True, owner=self.owner)
        target = self.root / RECORD
        if not _exists(target):
            raise SharedOperationError("orphan shared Apply root")
        _secure(target, directory=False, owner=self.owner)
        # Reject any leftover temporary file or unrelated artifact: a
        # partially written transaction cannot silently authorize start.
        if set(os.listdir(self.root)) != {RECORD}:
            raise SharedOperationError("untrusted common Apply directory entries")
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            pinned = os.fstat(fd)
            named = target.lstat()
            if (pinned.st_ino, pinned.st_dev) != (named.st_ino, named.st_dev):
                raise SharedOperationError("common Apply record inode changed")
            raw = os.read(fd, MAX_RECORD + 1)
        finally:
            os.close(fd)
        if len(raw) > MAX_RECORD:
            raise SharedOperationError("oversized common Apply record")
        try:
            return _validate_record(json.loads(raw))
        except (ValueError, TypeError, UnicodeError) as error:
            raise SharedOperationError("corrupt common Apply record") from error

    def prepare_found(self, detail: dict, sealed_plan: bytes, attest, *,
                      runtime_mode: str | None = None,
                      shared_work_parent: Path | None = None) -> dict:
        """One fsynced ORIGINAL prepared record, prior to any HOSTLIST write.

        The attest callback must check the original FD9, immutable full
        bundle seal, Config snapshot and P2-protected physical preimages.
        This internal primitive has NO production CLI or GUI route yet.
        Future implementation must hold the approved locks through physical
        mutation and add cold recovery before lifting the Apply veto.
        """
        _validate_detail(detail)
        if detail["page"] != "strategies":
            raise SharedOperationError("found intent requires Strategies")
        if (type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN):
            raise SharedOperationError("invalid sealed found plan bytes")
        try:
            plan = json.loads(sealed_plan)
        except (ValueError, TypeError, UnicodeError) as exc:
            raise SharedOperationError("invalid sealed found plan") from exc
        if (not isinstance(plan, dict) or plan.get("result") != "prepared" or
                plan.get("page") != "strategies" or
                plan.get("dependencies") != detail["base"] or
                not isinstance(plan.get("found_intent"), dict) or
                plan["found_intent"].get("config_revision") != detail["base"] or
                plan["found_intent"].get("commit_authorized") is not False or
                not isinstance(plan.get("found_batch"), dict) or
                list(plan["found_batch"]) != list(FOUND_NAMES) or
                any(not isinstance(plan["found_batch"][name], dict)
                    for name in FOUND_NAMES)):
            raise SharedOperationError("unqualified original found candidate")
        before = self.read()
        if before is not None and {"stop_force", "stop_cleanup"} & before.keys():
            raise SharedOperationError("original Stop force intent blocks Found")
        if restored_first_learning(before) or restored_first_retry(before):
            raise SharedOperationError("restored first learning Found successor not qualified")
        if before is not None and before["phase"] not in TERMINAL:
            raise SharedOperationError("unfinished original common Apply")
        # Preserve the predecessor root in the SAME durable original WAL.
        # The legacy Found writer still refuses before its first file write.
        previous = committed_owner(before)
        previous_manifest = committed_manifest(before)
        if before is not None and (
                before["detail"]["id"] == detail["id"] or
                (previous is not None and previous["id"] == detail["id"])):
            raise SharedOperationError("reused original common Apply operation")
        if previous_manifest is not None:
            from shared_apply_seal import WORK
            from neutral_root_stage import (
                _verify_original_pinned_root, RootStageRefused)
            from voice_ipfw_adapter import require_lifecycle_lock
            parent = WORK if shared_work_parent is None else shared_work_parent
            if (not isinstance(parent, Path) or
                    previous["candidate"] != detail["base"]):
                raise SharedOperationError("pinned found previous Config mismatch")
            try:
                require_lifecycle_lock()
                _verify_original_pinned_root(
                    detail=previous, binding=previous_manifest,
                    parent=parent, owner_uid=self.owner)
            except (RootStageRefused, RuntimeError, OSError, ValueError):
                raise SharedOperationError("pinned found predecessor proof refused") from None
        if not callable(attest) or attest(sealed_plan) is not True:
            raise SharedOperationError("sealed original found preimages unverified")
        if previous_manifest is not None:
            try:
                require_lifecycle_lock()
                _verify_original_pinned_root(
                    detail=previous, binding=previous_manifest,
                    parent=parent, owner_uid=self.owner)
            except (RootStageRefused, RuntimeError, OSError, ValueError):
                raise SharedOperationError("pinned found predecessor changed") from None
        if self.read() != before:
            raise SharedOperationError("common Apply owner changed during found attestation")
        result = {"schema": SCHEMA, "phase": "prepared", "detail": detail,
                  "found": {"schema": 1, "kind": FOUND_KIND,
                            "plan_sha256": hashlib.sha256(sealed_plan).hexdigest(),
                            "sources": list(FOUND_NAMES)}}
        if runtime_mode is not None:
            result["found"]["runtime_mode"] = runtime_mode
        if previous is not None:
            result["previous"] = previous
        if previous_manifest is not None:
            result["previous_manifest"] = previous_manifest
        return self._persist_record(result)

    def _attest_bound_found_checkpoint(self, record: dict, bound_attest) -> None:
        """Guard original file/Config WAL phases; never a launcher permit.

        For a bound transaction both immutable pins are checked with the
        existing root verifier on either side of the phase-specific native
        Config/P2 callback. The legacy caller has no bound callback and
        cannot enter any bound physical checkpoint. No extra WAL or lock.
        """
        if "manifest" not in record and "previous_manifest" not in record:
            if bound_attest is not None:
                raise SharedOperationError("unexpected bound found witness")
            return
        from shared_apply_seal import WORK
        from neutral_root_stage import verify_original_operation_pins
        from voice_ipfw_adapter import require_lifecycle_lock
        if "stopped_predecessor" in record:
            from auto_detect_destination_commit import (_StoppedFoundFileWitness,
                _StoppedFoundRestoreFileWitness, _StoppedFoundInstalledTreeWitness,
                _StoppedFoundConfigWitness)
            if (not (type(bound_attest) in (_StoppedFoundFileWitness, _StoppedFoundRestoreFileWitness) or
                    (type(bound_attest) is _StoppedFoundInstalledTreeWitness and
                     (record["phase"] == "found-files-written" or
                      (record["phase"] == "found-config-saving" and
                       record["detail"]["base"] != record["detail"]["candidate"])) and
                     record["stopped_predecessor"].get("found_launch_claimed") is True) or
                    (type(bound_attest) is _StoppedFoundConfigWitness and
                     record["phase"] in ({"found-files-written"} | FOUND_CONFIG_PHASES))) or
                    bound_attest.store is not self):
                raise SharedOperationError("STOPPED Found requires dedicated file witness")
        if ("manifest" not in record or "found" not in record or
                type(record.get("previous")) is not dict or
                record["previous"]["candidate"] != record["detail"]["base"] or
                not callable(bound_attest)):
            raise SharedOperationError("bound found original Config/P2 witness required")
        try:
            require_lifecycle_lock()
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=self.owner)
            if self.read() != record or bound_attest(record) is not True:
                raise SharedOperationError("bound found phase witness refused")
            require_lifecycle_lock()
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=self.owner)
            if self.read() != record:
                raise SharedOperationError("bound found phase owner changed")
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            if isinstance(exc, SharedOperationError):
                raise
            raise SharedOperationError("bound found immutable proof refused") from None

    def _persist_found_checkpoint(self, before: dict, after: dict, bound_attest) -> dict:
        if "stopped_predecessor" in before:
            from auto_detect_destination_commit import (_StoppedFoundRestoreFileWitness,
                _StoppedFoundInstalledTreeWitness, _StoppedFoundConfigWitness)
            if (type(bound_attest) is _StoppedFoundConfigWitness or
                    before["phase"] in FOUND_CONFIG_PHASES or after["phase"] in FOUND_CONFIG_PHASES):
                config_rollback = (type(bound_attest) is _StoppedFoundInstalledTreeWitness and
                    before["phase"] == "found-config-saving" and
                    before["detail"]["base"] != before["detail"]["candidate"] and
                    bound_attest.original == before and after == bound_attest.intent and
                    after == {**before, "phase": FOUND_RESTORING, "found": {
                        **before["found"], "restoring": {}}})
                if (not config_rollback and
                        (type(bound_attest) is not _StoppedFoundConfigWitness or
                         not bound_attest.transition(before, after))):
                    raise SharedOperationError("STOPPED Found requires original Config phase witness")
            if (type(bound_attest) in (_StoppedFoundRestoreFileWitness, _StoppedFoundInstalledTreeWitness) and
                    after["phase"] not in (FOUND_RESTORING, "restored")):
                raise SharedOperationError("STOPPED Found restoration witness cannot advance forward")
        self._attest_bound_found_checkpoint(before, bound_attest)
        result = self._persist_record(after)
        if self.read() != result:
            raise SharedOperationError("original found durable readback refused")
        return result

    def _begin_stopped_found_prefix(self, record: dict, sealed_plan: bytes, *,
                                    config_fd: int, config_digest: str, observe) -> dict:
        """Pin a STOPPED preimage in the existing WAL; no file/launch permission.

        Only the existing semantic continuation may retain FD9/Config/P2
        throughout this import-only checkpoint. No installed caller yet.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        from auto_detect_destination_commit import _qualified_shared_found_batch
        from neutral_root_stage import _verify_original_pinned_root
        from shared_apply_seal import WORK

        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (type(config_fd) is not int or config_fd != 4 or type(record) is not dict or
                record.get("phase") != "prepared" or self.read() != record or
                "found" not in record or type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN or
                hashlib.sha256(sealed_plan).hexdigest() != record["found"]["plan_sha256"] or
                config_digest != record["detail"]["base"] or not callable(observe)):
            raise SharedOperationError("original STOPPED Found prepared scope refused")
        try:
            rows = _qualified_shared_found_batch(json.loads(sealed_plan)["found_batch"])
            if not any(row[0] != row[1] for row in rows.values()):
                raise SharedOperationError("original STOPPED Found change required")
            first = observe()
            marker = _stopped_found_preimage_pin(record, first)
            advanced = {**record, "phase": "activating", "stopped_predecessor": marker}
            _validate_record(advanced)

            def witness(current):
                assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
                for key, binding in (("detail", "manifest"), ("previous", "previous_manifest")):
                    service = json.loads(_verify_original_pinned_root(detail=current[key],
                        binding=current[binding], parent=WORK, owner_uid=self.owner))["service"]
                    if (type(service["enabled"]) is not bool or
                            service["target_mode"] not in ("all", "list") or
                            (not service["enabled"] and (key == "detail" or
                                current["detail"]["base"] == current["detail"]["candidate"] or
                                "general.enabled" not in current["detail"]["changed_fields"]))):
                        return False
                return observe() == first

            return self._persist_found_checkpoint(record, advanced, witness)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            if isinstance(exc, SharedOperationError):
                raise
            raise SharedOperationError("original STOPPED Found preimage refused") from None

    def _claim_stopped_found_launch(self, record: dict, sealed_plan: bytes, *,
                                    bound_attest) -> dict:
        """Consume a private attempt in the original WAL, not a launch permit.

        Only the exact inert predecessor and all recorded file postimages
        under the original FD9/Config/P2 may establish this checkpoint. A
        lost acknowledgement cannot authorize replay. No installed actuator
        consumes this record until the joined physical recovery is qualified.
        """
        from auto_detect_destination_commit import _StoppedFoundFileWitness
        _validate_record(record)
        if (record["phase"] != "found-files-written" or
                "stopped_predecessor" not in record or
                "found_launch_claimed" in record["stopped_predecessor"] or
                self.read() != record or type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN or
                hashlib.sha256(sealed_plan).hexdigest() != record["found"]["plan_sha256"] or
                type(bound_attest) is not _StoppedFoundFileWitness or
                bound_attest.store is not self or not bound_attest.postimage_ready):
            raise SharedOperationError("original STOPPED Found launch claim refused")
        claimed = {**record, "stopped_predecessor": {
            **record["stopped_predecessor"], "found_launch_claimed": True}}
        _validate_record(claimed)
        return self._persist_found_checkpoint(record, claimed, bound_attest)

    def _begin_running_found_files(self, record: dict, sealed_plan: bytes, *,
                                   config_fd: int, config_digest: str, observe) -> dict:
        """Pin the original live predecessor BEFORE D15; no launch authority.

        Private join prerequisite only. The caller retains FD9, native
        Config, original producer and P2 ownership through its independent
        typed physical/source observation. No installed CLI selects this
        prefix until combined activation and recovery are implemented.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        from auto_detect_destination_commit import _qualified_shared_found_batch
        from neutral_root_stage import _verify_original_pinned_root
        from shared_apply_seal import WORK

        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (type(record) is not dict or record.get("phase") != "prepared" or
                self.read() != record or "found" not in record or
                "running_predecessor" in record or
                type(sealed_plan) is not bytes or not 0 < len(sealed_plan) <= MAX_FOUND_PLAN or
                hashlib.sha256(sealed_plan).hexdigest() != record["found"]["plan_sha256"] or
                config_digest != record["detail"]["base"] or not callable(observe)):
            raise SharedOperationError("original RUNNING Found prepared scope refused")
        try:
            rows = _qualified_shared_found_batch(json.loads(sealed_plan)["found_batch"])
            if not any(row[0] != row[1] for row in rows.values()):
                raise SharedOperationError("original RUNNING Found change required")
            first = observe()
            if type(first) is not tuple or len(first) != 2:
                raise SharedOperationError("original RUNNING Found observation required")
            proof, idle = first
            marker = _running_predecessor_pin(record, proof, idle_producer=idle)
            advanced = {**record, "phase": "activating", "running_predecessor": marker}
            _validate_record(advanced)

            def witness(current):
                assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
                for key, binding in (("detail", "manifest"), ("previous", "previous_manifest")):
                    root = json.loads(_verify_original_pinned_root(
                        detail=current[key], binding=current[binding], parent=WORK,
                        owner_uid=self.owner))
                    if (root["service"]["enabled"] is not True or
                            root["service"]["target_mode"] not in ("all", "list")):
                        return False
                return observe() == first

            return self._persist_found_checkpoint(record, advanced, witness)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            if isinstance(exc, SharedOperationError):
                raise
            raise SharedOperationError("original RUNNING Found preimage refused") from None

    def _claim_running_found_launch(self, record: dict, sealed_plan: bytes, *,
                                    config_fd: int, config_digest: str, first, observe) -> dict:
        """Consume exactly one D16 attempt before physical launch, in this WAL.

        The original FD9/Config/P2 owner must keep its locks through the
        synchronous actuator. A lost write/readback is never a retry permit.
        This internal checkpoint is not a public launch or recovery route.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from neutral_schema3_previous_physical import RunningBoundCutoverReceipt
        from auto_detect_destination_commit import _qualified_shared_found_batch
        from voice_ipfw_adapter import require_lifecycle_lock

        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        _validate_record(record)
        if (type(config_fd) is not int or config_fd != 4 or
                record["phase"] != "found-files-written" or
                "running_predecessor" not in record or "found" not in record or
                "found_launch_claimed" in record["running_predecessor"] or
                self.read() != record or config_digest != record["detail"]["base"] or
                type(sealed_plan) is not bytes or not 0 < len(sealed_plan) <= MAX_FOUND_PLAN or
                hashlib.sha256(sealed_plan).hexdigest() != record["found"]["plan_sha256"] or
                type(first) is not RunningBoundCutoverReceipt or not callable(observe) or
                first.generation != record["detail"]["id"] or
                first.root_sha256 != record["manifest"]["root_sha256"] or
                first.config_base_sha256 != config_digest or
                first.backup_sha256 != record["running_predecessor"]["release_sha256"] or
                first.enabled is not True or first.running is not None or
                first.executable_identity is not None or
                first.kernel_state != "native-managed-kernel-prior-quiescent"):
            raise SharedOperationError("RUNNING Found launch claim refused")
        rows = _qualified_shared_found_batch(json.loads(sealed_plan)["found_batch"])
        if not any(row[0] != row[1] for row in rows.values()):
            raise SharedOperationError("RUNNING Found launch claim requires change")
        claimed = {**record, "running_predecessor": {
            **record["running_predecessor"], "found_launch_claimed": True}}
        _validate_record(claimed)

        def witness(current):
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            return observe(current) == first

        return self._persist_found_checkpoint(record, claimed, witness)

    def advance_found_files(self, phase: str, detail: dict,
                            sealed_plan: bytes, attest, *,
                            post_images: dict | None = None,
                            bound_attest=None) -> dict:
        """Durable original-journal P2 file checkpoints; import-only.

        Caller's original FD9 + native Config FD + original P2 flock must
        remain held through the callback, journal fsync and later physical
        CAS. This function does not itself change any HOSTLIST, Config,
        runtime or kernel state. There is deliberately NO generic record/
        CLI permission and NO terminal success/restore transition.
        """
        _validate_detail(detail)
        if phase not in FOUND_FILE_PHASES or type(sealed_plan) is not bytes or \
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN:
            raise SharedOperationError("invalid original found-files checkpoint")
        record = self.read()
        if (record is None or record["detail"] != detail or
                "found" not in record or
                (FOUND_NEXT.get(record["phase"]) != phase and not (
                    record["phase"] == "activating" and
                    ("running_predecessor" in record or "stopped_predecessor" in record)
                    and phase == "found-files-writing")) or
                record["found"]["plan_sha256"] !=
                hashlib.sha256(sealed_plan).hexdigest()):
            raise SharedOperationError("found-files original state/plan mismatch")
        if phase == "found-files-written":
            _validate_found_post(post_images)
            try:
                plan = json.loads(sealed_plan)
                rows = plan["found_batch"]
                if list(rows) != list(FOUND_NAMES):
                    raise ValueError("missing three source rows")
                for name in FOUND_NAMES:
                    source = rows[name]
                    absent = (source["before_status"] == "missing" and
                              source["before"] == source["after"])
                    expected_status = "missing" if absent else "present"
                    expected_hash = hashlib.sha256(
                        b"missing\0" if absent
                        else source["after"].encode("utf-8")).hexdigest()
                    if (post_images[name]["status"] != expected_status or
                            post_images[name]["sha256"] != expected_hash or
                            (expected_status == "present" and
                             post_images[name]["size"] !=
                             len(source["after"].encode("utf-8")))):
                        raise ValueError("unsealed post-image mismatch")
                    stage = record["found"]["stages"].get(name)
                    changed = source["before"] != source["after"]
                    if (changed and
                            (stage is None or stage["state"] != "installed" or
                             (stage["pin"]["device"], stage["pin"]["inode"],
                              stage["pin"]["mtime_ns"], stage["pin"]["size"],
                              stage["pin"]["sha256"]) !=
                             (post_images[name]["device"], post_images[name]["inode"],
                              post_images[name]["mtime_ns"], post_images[name]["size"],
                              post_images[name]["sha256"]))):
                        raise ValueError("missing installed staged inode")
                    if not changed and stage is not None:
                        raise ValueError("staged unchanged source")
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                raise SharedOperationError("original found post-image plan mismatch") from exc
        elif post_images is not None:
            raise SharedOperationError("premature original post-image pins")
        if not callable(attest) or attest(phase, sealed_plan) is not True:
            raise SharedOperationError("original Config/P2 found-files witness refused")
        if self.read() != record:
            raise SharedOperationError("found-files journal changed under original locks")
        advanced = dict(record)
        advanced["phase"] = phase
        if phase == "found-files-writing":
            advanced["found"] = {**record["found"], "stages": {}}
        if phase == "found-files-written":
            advanced["found"] = {**record["found"], "post": post_images}
        return self._persist_found_checkpoint(record, advanced, bound_attest)

    def advance_found_stage(self, detail: dict, sealed_plan: bytes,
                            name: str, phase: str, pin: dict, attest, *,
                            bound_attest=None) -> dict:
        """One fsynced staged temp inode BEFORE rename, then installed proof.

        Called ONLY by the existing original Config->P2-held FD9 writer.
        This is NOT a second physical writer, CLI route or recovery grant.
        """
        _validate_detail(detail)
        if (name not in FOUND_NAMES or phase not in ("ready", "installed") or
                type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN):
            raise SharedOperationError("invalid original staged found checkpoint")
        _validate_found_stages({name: {"state": phase, "pin": pin}})
        record = self.read()
        if (record is None or record["phase"] != "found-files-writing" or
                record["detail"] != detail or "found" not in record or
                record["found"]["plan_sha256"] !=
                hashlib.sha256(sealed_plan).hexdigest()):
            raise SharedOperationError("original staged found journal mismatch")
        try:
            rows = json.loads(sealed_plan)["found_batch"]
            if (list(rows) != list(FOUND_NAMES) or
                    any(not isinstance(rows[n], dict) for n in FOUND_NAMES)):
                raise ValueError("bad rows")
            row = rows[name]
            if (row["before"] == row["after"] or
                    len(row["after"].encode("utf-8")) != pin["size"] or
                    hashlib.sha256(row["after"].encode("utf-8")).hexdigest() !=
                    pin["sha256"]):
                raise ValueError("wrong staged after-image")
            changed = [n for n in FOUND_NAMES
                       if rows[n]["before"] != rows[n]["after"]]
        except (ValueError, UnicodeError, KeyError, TypeError, AttributeError) as exc:
            raise SharedOperationError("original staged found plan mismatch") from exc
        stages = record["found"]["stages"]
        previous = stages.get(name)
        if phase == "ready":
            if previous is not None or any(
                    other not in stages or stages[other]["state"] != "installed"
                    for other in changed[:changed.index(name)]):
                raise SharedOperationError("original staged found source reordered")
        elif (previous is None or previous["state"] != "ready" or
              previous["pin"] != pin):
            raise SharedOperationError("original staged found inode not ready")
        if not callable(attest) or attest(phase, sealed_plan, name, pin) is not True:
            raise SharedOperationError("original staged inode witness refused")
        if self.read() != record:
            raise SharedOperationError("original staged journal changed under locks")
        next_found = {**record["found"], "stages": {
            **stages, name: {"state": phase, "pin": pin}}}
        return self._persist_found_checkpoint(
            record, {**record, "found": next_found}, bound_attest)

    def advance_found_config(self, phase: str, detail: dict,
                             sealed_plan: bytes, attest, *, bound_attest=None) -> dict:
        """Two durable original FD9 Config checkpoints, import-only.

        'found-config-saving' MUST fsync before the first native
        Config::save attempt; 'found-config-saved' requires a fresh native
        Config readback AND all-three-file proof under Config->P2 locks.
        The caller alone owns the original Config singleton, FD9 and P2.
        Config::save drops Config flock: release P2 BEFORE a new Config
        lock, then reacquire P2 after Config; never hold P2 while waiting
        for Config. Neither phase authorizes an engine or terminal state.
        """
        _validate_detail(detail)
        if (phase not in FOUND_CONFIG_PHASES or
                type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN):
            raise SharedOperationError("invalid original found Config checkpoint")
        before = self.read()
        if (before is None or before["detail"] != detail or
                "found" not in before or {"running_predecessor", "stopped_predecessor"} & before.keys() or
                FOUND_NEXT.get(before["phase"]) != phase or
                before["found"]["plan_sha256"] !=
                hashlib.sha256(sealed_plan).hexdigest()):
            raise SharedOperationError("found Config original state/plan mismatch")
        if not callable(attest) or attest(phase, sealed_plan) is not True:
            raise SharedOperationError("original Config/P2 save witness refused")
        if self.read() != before:
            raise SharedOperationError("original Config journal changed under locks")
        record = dict(before)
        record["phase"] = phase
        return self._persist_found_checkpoint(before, record, bound_attest)

    def record_found_rollback(self, record: dict, sealed_plan: bytes, *,
                              source: str | None = None, pin: dict | None = None,
                              complete: bool = False, bound_attest=None) -> dict:
        """Persist rollback intent and each before-inode pin under Config/P2."""
        if ("found" not in record or
                record["found"]["plan_sha256"] != hashlib.sha256(sealed_plan).hexdigest() or
                self.read() != record):
            raise SharedOperationError("original found rollback record changed")
        phase = record["phase"]
        if "stopped_predecessor" in record and complete:
            raise SharedOperationError("STOPPED Found requires original joined restoration proof")
        if {"running_predecessor", "stopped_predecessor"} & record.keys() and phase in FOUND_CONFIG_PHASES:
            raise SharedOperationError("bound Found Config image reconciliation required")
        # A joined RUNNING or STOPPED prefix can be interrupted before its
        # first file-write intent. This bound phase has no staged inodes.
        prefix = phase == "activating" and (
            "running_predecessor" in record or "stopped_predecessor" in record)
        if prefix and source is None and pin is None and not complete:
            return self._persist_found_checkpoint(record, {
                **record, "phase": FOUND_RESTORING,
                "found": {**record["found"], "stages": {}, "restoring": {}},
            }, bound_attest)
        if phase in FOUND_ROLLBACK_FROM and source is None and not complete:
            return self._persist_found_checkpoint(record, {
                **record, "phase": FOUND_RESTORING,
                "found": {**record["found"], "restoring": {}},
            }, bound_attest)
        if phase != FOUND_RESTORING:
            raise SharedOperationError("original found rollback phase mismatch")
        if complete and source is None:
            if "running_predecessor" in record:
                raise SharedOperationError("RUNNING Found requires original runtime restoration")
            restored = dict(record)
            restored.pop("found")
            restored["phase"] = "restored"
            return self._persist_found_checkpoint(record, restored, bound_attest)
        if source not in record["found"]["stages"] or complete:
            raise SharedOperationError("source was not written by the found transaction")
        restoring = {**record["found"]["restoring"], source: pin}
        return self._persist_found_checkpoint(record, {
            **record, "found": {**record["found"], "restoring": restoring},
        }, bound_attest)

    def _finish_stopped_found_prelaunch_rollback(self, record: dict, sealed_plan: bytes, *,
                                                  bound_attest) -> dict:
        """Clear a joined file obligation only with exact inert and restored proof."""
        from auto_detect_destination_commit import _StoppedFoundRestoreFileWitness
        _validate_record(record)
        if (record["phase"] != FOUND_RESTORING or "stopped_predecessor" not in record or
                self.read() != record or type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN or
                hashlib.sha256(sealed_plan).hexdigest() != record["found"]["plan_sha256"] or
                type(bound_attest) is not _StoppedFoundRestoreFileWitness or
                bound_attest.store is not self or not bound_attest.restoration_ready):
            raise SharedOperationError("original STOPPED Found restoration scope refused")
        restored = {k: v for k, v in record.items() if k not in ("found", "stopped_predecessor")}
        restored["phase"] = "restored"
        _validate_record(restored)
        return self._persist_found_checkpoint(record, restored, bound_attest)

    def _finish_running_found_rollback(self, record: dict, sealed_plan: bytes, *,
                                       config_fd: int, config_digest: str, first, observe) -> dict:
        """Clear both obligations only after original joined restore proof.

        The private destination caller retains FD9, Config and P2 through
        this original WAL writer. The generic file-only rollback stays fenced.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock

        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        _validate_record(record)
        if (record["phase"] != FOUND_RESTORING or "running_predecessor" not in record or
                "found" not in record or self.read() != record or
                type(sealed_plan) is not bytes or not 0 < len(sealed_plan) <= MAX_FOUND_PLAN or
                hashlib.sha256(sealed_plan).hexdigest() != record["found"]["plan_sha256"] or
                config_digest != record["detail"]["base"] or not callable(observe) or
                type(first) is not tuple or len(first) != 2):
            raise SharedOperationError("original RUNNING Found restoration scope refused")
        files, proof = first
        if (type(files) is not tuple or len(files) != len(FOUND_NAMES) or
                any(type(row) is not tuple or len(row) != 3 or row[0] != name or
                    row[1] not in ("before", "restored")
                    for row, name in zip(files, FOUND_NAMES)) or
                _running_predecessor_pin(record, proof)["release_sha256"] !=
                record["running_predecessor"]["release_sha256"]):
            raise SharedOperationError("original RUNNING Found restored proof refused")
        result = {k: v for k, v in record.items() if k not in ("found", "running_predecessor")}
        result["phase"] = "restored"
        _validate_record(result)
        os.fsync(config_fd)

        def witness(current):
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            return observe(current) == first

        return self._persist_found_checkpoint(record, result, witness)

    def advance_found_runtime(self, phase: str, record: dict, sealed_plan: bytes, attest) -> dict:
        """Keep the file intent through the ordinary runtime/IPFW lifecycle."""
        if ("found" not in record or
                "manifest" in record or "previous_manifest" in record or
                record["found"].get("runtime_mode") not in ("0", "1") or
                phase not in FOUND_RUNTIME_NEXT.get(record["phase"], set()) or
                record["found"]["plan_sha256"] != hashlib.sha256(sealed_plan).hexdigest() or
                self.read() != record or attest() is not True or self.read() != record):
            raise SharedOperationError("original found runtime transition refused")
        result = {**record, "phase": phase}
        if phase == "committed":
            result.pop("found")
        return self._persist_record(result)

    def advance(self, phase: str, detail: dict) -> dict:
        if phase not in PHASES:
            raise SharedOperationError("unrecognized common Apply phase")
        _validate_detail(detail)
        before = self.read()
        if before is not None and {"stop_force", "stop_cleanup", "running_auto_origin"} & before.keys():
            raise SharedOperationError("original Stop or RUNNING Auto intent blocks Apply advance")
        if phase == "prepared":
            if restored_first_learning(before) or restored_first_retry(before):
                raise SharedOperationError("restored first learning successor not qualified")
            if before is not None and before["phase"] not in TERMINAL:
                raise SharedOperationError("unfinished common Apply operation")
            if before is not None and before["detail"]["id"] == detail["id"]:
                raise SharedOperationError("reused common Apply transaction ID")
            previous = committed_owner(before)
            previous_manifest = committed_manifest(before)
            if previous is not None and previous["id"] == detail["id"]:
                raise SharedOperationError("reused common Apply predecessor ID")
        else:
            if before is None or before["detail"] != detail:
                raise SharedOperationError("common Apply transaction identity changed")
            # Found-file physical WAL phases intentionally have no generic
            # NEXT table. Refuse them BEFORE any ordinary phase lookup: a
            # KeyError traceback must never substitute for the FD9 refusal.
            if "found" in before:
                raise SharedOperationError("found files require original durable transaction")
            if "first_retry_archive" in before:
                raise SharedOperationError("first retry requires original bound transaction")
            if phase not in NEXT.get(before["phase"], frozenset()):
                raise SharedOperationError("illegal common Apply phase transition")
            # S10b1 never calls the launcher: a bound root must be freshly
            # attested by the actual S10b2 original owner BEFORE activating.
            # Ordinary legacy unbound Apply retains its established path.
            if phase == "activating" and (
                    "manifest" in before or "previous_manifest" in before):
                raise SharedOperationError("immutable root preactivation gate not implemented")
            if "manifest" in before or "previous_manifest" in before:
                if phase == "restored" and before["phase"] == "prepared":
                    raise SharedOperationError("bound prepared requires original pinned recovery")
                # The legacy record CLI cannot terminalize a future bound
                # operation merely because its phase is otherwise legal.
                raise SharedOperationError("bound phase requires original physical witness")
            previous = before.get("previous")
            previous_manifest = before.get("previous_manifest")
        record = {"schema": SCHEMA, "phase": phase, "detail": detail}
        if previous is not None:
            record["previous"] = previous
        if previous_manifest is not None:
            record["previous_manifest"] = previous_manifest
        if before is not None and "found" in before:
            record["found"] = before["found"]
        if phase != "prepared" and before is not None and "manifest" in before:
            record["manifest"] = before["manifest"]
        return self._persist_record(record)

    def attest_unbound_config_save(self, identity: str, witness_sha256: str, *,
                                   shared_work_parent: Path) -> None:
        """Check the original ordinary save under the caller's FD9/Config locks."""
        from neutral_root_stage import ROOT_NAME, PENDING_NAME
        from shared_apply_seal import verify_seal

        if (type(identity) is not str or not OP_ID.fullmatch(identity) or
                type(witness_sha256) is not str or not DIGEST.fullmatch(witness_sha256)):
            raise SharedOperationError("invalid ordinary Config save witness")
        record = self.read()
        if (record is None or record["phase"] != "activated" or
                record["detail"]["id"] != identity or
                {"found", "manifest", "previous_manifest"} & record.keys()):
            raise SharedOperationError("ordinary Config save requires unbound activated owner")
        work = shared_work_parent / identity

        def check_root():
            for directory in (work, work / "release"):
                if _exists(directory / ROOT_NAME) or _exists(directory / PENDING_NAME):
                    raise SharedOperationError("ordinary Config save has unbound root artifacts")

        check_root()
        seal = verify_seal(work, owner=self.owner)
        if _config_save_witness(record["detail"], seal["sha256"]["plan.json"]) != witness_sha256:
            raise SharedOperationError("ordinary Config save differs from original activation")
        check_root()
        if self.read() != record:
            raise SharedOperationError("ordinary Config save owner changed")

    def _checkpoint_managed_write(self, expected: dict, managed: dict | None, attest, *,
                                  shared_work_parent: Path, saved_base: str | None = None) -> dict:
        """Fsync one managed list intent or inode pin in the original WAL."""
        if self.read() != expected or not callable(attest):
            raise SharedOperationError("managed write owner changed")
        if "rows" in expected.get("managed", {}):
            raise SharedOperationError("managed batch requires batch checkpoint")
        next_record = dict(expected)
        recovering_save = _managed_restore_has_base(expected, saved_base)
        if saved_base is not None and not recovering_save:
            raise SharedOperationError("managed restore requires exact saved base")
        if (expected["phase"] == "prepared" and type(managed) is dict and
                managed.keys() - {"running_sha256", "learning"} == _MANAGED_BASE):
            next_record.update(phase=MANAGED_WRITING, managed=managed)
        elif expected["phase"] == MANAGED_WRITING or recovering_save:
            if managed is None:
                next_record.pop("managed")
                next_record["phase"] = "restored"
            else:
                stage = expected["managed"]
                changed = {key for key in stage.keys() | managed.keys()
                           if stage.get(key) != managed.get(key)}
                available = {"restore"} if "ready" in stage else {"ready"}
                if "ready" in stage and not {"barrier", "installed", "restore"} & stage.keys():
                    available.add("barrier")
                if "barrier" in stage and not {"installed", "restore"} & stage.keys():
                    available.add("installed")
                if recovering_save:
                    available = {"restore"}
                if not stage.keys() <= managed.keys() or len(changed) != 1 or not changed <= available:
                    raise SharedOperationError("managed write checkpoint out of order")
                next_record["managed"] = managed
        else:
            raise SharedOperationError("managed write requires prepared owner")
        return self._persist_managed_checkpoint(expected, next_record, attest,
                                                shared_work_parent=shared_work_parent)

    def _begin_managed_batch(self, expected: dict, rows: list, running_sha256: str, attest, *,
                             shared_work_parent: Path) -> dict:
        from managed_batch_wal import validate_batch, pack_batch, reserve_batch_budget

        if (self.read() != expected or expected["phase"] != "prepared" or
                "managed" in expected or not all(type(row) is dict and set(row) == _MANAGED_BASE for row in rows)):
            raise SharedOperationError("managed batch prepared owner required")
        batch = {"rows": rows, "running_sha256": running_sha256, "rollback": False}
        writing = {**expected, "phase": MANAGED_WRITING}
        validate_batch(batch, MANAGED_WRITING, lambda row: _validate_managed_single({**writing, "managed": row}))
        reserve_batch_budget(expected, batch, MAX_RECORD)
        return self._persist_managed_checkpoint(expected, {**writing, "managed": pack_batch(batch)},
                                                attest, shared_work_parent=shared_work_parent)

    def _checkpoint_managed_batch(self, expected: dict, attest, *, shared_work_parent: Path,
                                  saved_base: str | None = None, index=None, key=None,
                                  value=None, rollback=False, finish=False) -> dict:
        from managed_batch_wal import advance_batch, pack_batch, require_rollback_ready

        recovering_save = _managed_restore_has_base(expected, saved_base)
        if (self.read() != expected or (expected["phase"] != MANAGED_WRITING and not recovering_save) or
                (saved_base is not None and not recovering_save)):
            raise SharedOperationError("managed batch owner changed")
        batch = _managed_batch_rows(expected)
        validate = lambda row: _validate_managed_single({**expected, "phase": MANAGED_WRITING, "managed": row})
        if finish:
            require_rollback_ready(batch, expected["phase"], validate)
            result = {k: v for k, v in expected.items() if k != "managed"}
            result["phase"] = "restored"
        else:
            batch = advance_batch(batch, phase=expected["phase"], validate_row=validate,
                                  index=index, key=key, value=value, rollback=rollback)
            result = {**expected, "managed": pack_batch(batch)}
        return self._persist_managed_checkpoint(expected, result, attest,
                                                shared_work_parent=shared_work_parent)

    def _checkpoint_managed_config(self, expected: dict, *, saved: bool, attest,
                                   shared_work_parent: Path, managed_learning: bool = False) -> dict:
        """Begin the uncertain Config window or publish the verified new owner.

        The private learning scope requires an original native caller with
        FD9/P2a/FD4/target locks and phase-specific physical AND Config
        evidence. No current PHP/CLI entry grants that scope. Retain the
        installed CAS boundary rather than publish a fictitious fresh epoch.
        """
        if type(saved) is not bool or type(managed_learning) is not bool or not callable(attest):
            raise SharedOperationError("invalid managed Config checkpoint scope")
        phase = MANAGED_CONFIG_SAVING if saved else MANAGED_WRITING
        if self.read() != expected or expected["phase"] != phase:
            raise SharedOperationError("managed Config checkpoint owner changed")
        _validate_record(expected)
        row = expected["managed"]
        if managed_learning:
            if ("learning" not in row or not {"ready", "barrier", "installed"} <= row.keys()
                    or "restore" in row):
                raise SharedOperationError("managed learning Config checkpoint lacks installed owner")
        elif not _managed_config_ready(expected):
            raise SharedOperationError("managed Config checkpoint lacks installed owner")
        next_record = {**expected, "phase": "committed" if saved else MANAGED_CONFIG_SAVING}
        if saved:
            next_record.pop("managed")
            if managed_learning:
                next_record["managed_learning_terminal"] = row
        return self._persist_managed_checkpoint(expected, next_record, attest,
                                                shared_work_parent=shared_work_parent)

    def _persist_managed_checkpoint(self, expected: dict, next_record: dict, attest, *,
                                    shared_work_parent: Path) -> dict:
        from neutral_root_stage import verify_original_operation_pins
        from voice_ipfw_adapter import require_lifecycle_lock

        _validate_record(next_record)

        def verify():
            require_lifecycle_lock()
            verify_original_operation_pins(record=expected, parent=shared_work_parent,
                                           owner_uid=self.owner)
            if self.read() != expected:
                raise SharedOperationError("managed write owner changed")

        verify()
        if attest() is not True:
            raise SharedOperationError("managed write physical witness refused")
        verify()
        result = self._persist_record(next_record)
        if self.read() != result:
            raise SharedOperationError("managed write durable readback refused")
        return result

    def _advance_bound_ordinary(self, phase: str, expected: dict, attest, *,
                                shared_work_parent: Path | None = None,
                                first_running_sha256: str | None = None,
                                first_pretraffic_sha256: str | None = None,
                                running_predecessor=None,
                                running_idle_producer: tuple | None = None,
                                stopped_enabled: bool | None = None,
                                stopped_running_sha256: str | None = None,
                                stopped_idle_producer: tuple | None = None,
                                stopped_retired_ready_sha256: str | None = None,
                                stopped_remove_sha256: str | None = None,
                                stopped_remove_config_fd: int | None = None,
                                linked_learning_preimage=None,
                                linked_learning_activation: tuple | None = None,
                                _running_auto_origin: dict | None = None,
                                _saved_start_failure: dict | None = None) -> dict:
        """Internal original FD9 transition with exact immutable pins.

        This is the same WAL writer and phase table as ordinary Apply.
        The original coordinator MUST supply the phase-specific native
        witness (not an analytic receipt or a generic CLI boolean).
        PREPARED abort remains recover_prepared; Found remains fenced until
        its original Config/P2 writer and recovery are integrated.
        """
        from neutral_root_stage import verify_original_operation_pins, RootStageRefused
        from shared_apply_seal import WORK
        from voice_ipfw_adapter import require_lifecycle_lock

        parent = WORK if shared_work_parent is None else shared_work_parent
        before = self.read()
        if (type(expected) is not dict or before != expected or
                type(before) is not dict or "found" in before or
                "running_predecessor" in before or
                ("running_auto_origin" in before) != (_running_auto_origin is not None) or
                "manifest" not in before or not isinstance(parent, Path) or
                phase not in NEXT.get(before["phase"], frozenset()) or
                (before["phase"] == "prepared" and phase != "activating") or
                not callable(attest)):
            raise SharedOperationError("bound ordinary transition refused")
        if ("previous" in before and
                before["previous"]["candidate"] != before["detail"]["base"]):
            raise SharedOperationError("bound ordinary predecessor Config mismatch")

        running_origin = "running_auto_origin" in before
        if running_origin:
            _validate_running_auto_origin(before)
            if (type(_running_auto_origin) is not dict or
                    _running_auto_origin != before["running_auto_origin"] or
                    (before["phase"] == "prepared" and linked_learning_preimage is None) or
                    (before["phase"] != "prepared" and "linked_learning" not in before) or
                    phase not in ("activating", "activated", "epoch-finalizing", "restored", "committed") or
                    (phase == "committed" and before["phase"] != "epoch-finalizing")):
                raise SharedOperationError("RUNNING Auto linked transition scope refused")
        remove_pin = before.get("stopped_predecessor", {}).get("remove_trial_sha256")
        if stopped_remove_sha256 is not None:
            if (self.root != DEFAULT_ROOT or self.owner != 0 or
                    before["phase"] != "prepared" or phase != "activating" or
                    stopped_enabled is not True or stopped_retired_ready_sha256 is not None or
                    running_predecessor is not None or linked_learning_preimage is not None or
                    remove_pin is not None or type(stopped_remove_sha256) is not str or
                    not DIGEST.fullmatch(stopped_remove_sha256)):
                raise SharedOperationError("STOPPED Remove checkpoint scope refused")
            remove_pin = stopped_remove_sha256
        elif remove_pin is not None:
            activation = (before["phase"], phase) == ("activating", "activated")
            finish = (before["phase"], phase) in (("activated", "config-saved"),
                                                  ("config-saved", "committed"))
            if (self.root != DEFAULT_ROOT or self.owner != 0 or
                    not ((activation and stopped_remove_config_fd is None) or
                         (finish and type(stopped_remove_config_fd) is int and
                          stopped_remove_config_fd == 4))):
                raise SharedOperationError("STOPPED Remove requires dedicated completion/recovery")
        if stopped_remove_config_fd is not None and (remove_pin is None or
                stopped_remove_sha256 is not None or
                (before["phase"], phase) not in (("activated", "config-saved"),
                                                  ("config-saved", "committed"))):
            raise SharedOperationError("unscoped STOPPED Remove Config lock")
        next_record = {**before, "phase": phase}
        if _first_inert_pending_failure_scope(before) and "failure" in before:
            # Only the existing attested pristine recovery may clear this
            # pending event. Never use a diagnostic as an activation permit.
            if phase != "restored":
                raise SharedOperationError("first inert physical failure requires original recovery")
            next_record.pop("failure")
        if _saved_start_failure is not None:
            if (before["phase"] != "activating" or phase != "restored" or
                    not _restored_linked_start_shape(next_record)):
                raise SharedOperationError("saved Start diagnostic transition scope refused")
            next_record["saved_start_failure"] = _saved_start_failure
            _validate_saved_start_failure(next_record)
        if linked_learning_preimage is not None:
            from neutral_schema3_quiescent_preimage import QuiescentPreimage
            preimage = linked_learning_preimage
            if (before["phase"] != "prepared" or phase != "activating" or
                    not _linked_learning_delta(before) or type(preimage) is not QuiescentPreimage or
                    any(v is not None for v in (first_running_sha256, first_pretraffic_sha256,
                        running_predecessor, running_idle_producer, stopped_enabled,
                        stopped_running_sha256, stopped_idle_producer, stopped_retired_ready_sha256,
                        linked_learning_activation)) or type(preimage.idle_producer) is not tuple):
                raise SharedOperationError("changed linked learning preimage scope refused")
            if running_origin:
                _qualify_running_auto_linked_preimage(before, preimage)
            next_record["linked_learning"] = {
                "previous_release_sha256": preimage.previous_release_sha256,
                "retired_ready_sha256": preimage.retired_ready_sha256,
                "idle_producer": [list(row) for row in preimage.idle_producer],
                "wan": preimage.verified_wan_device, "kernel": preimage.kernel_state}
            if _linked_learning_preimage(next_record) != preimage:
                raise SharedOperationError("changed linked learning preimage changed")
        elif "linked_learning" in before:
            _validate_linked_learning(before)
            if any(v is not None for v in (first_running_sha256, first_pretraffic_sha256,
                    running_predecessor, running_idle_producer, stopped_enabled,
                    stopped_running_sha256, stopped_idle_producer, stopped_retired_ready_sha256)):
                raise SharedOperationError("changed linked learning cannot use inert or first pins")
            if phase == "activated" and before["phase"] == "activating":
                if type(linked_learning_activation) is not tuple or len(linked_learning_activation) != 2:
                    raise SharedOperationError("changed linked learning activated pins required")
                next_record["linked_learning"] = {**before["linked_learning"],
                    "running_sha256": linked_learning_activation[0],
                    "pretraffic_sha256": linked_learning_activation[1]}
            elif phase in ("restored", "committed") and linked_learning_activation is None:
                next_record.pop("linked_learning")
            elif phase != "epoch-finalizing" or linked_learning_activation is not None:
                raise SharedOperationError("changed linked learning phase refused")
        elif linked_learning_activation is not None:
            raise SharedOperationError("unscoped changed linked learning activation pins")
        if running_origin:
            if phase == "restored":
                # Old runtime bytes restored is not old service RUNNING.
                # Preserve the obligation for the original FD9 recovery.
                next_record["phase"] = RUNNING_AUTO_RESTORE_REQUIRED
            elif phase == "committed":
                next_record.pop("running_auto_origin")
            else:
                _validate_running_auto_origin(next_record)
        if "linked_learning" in next_record:
            _validate_linked_learning(next_record)
        if running_idle_producer is not None and running_predecessor is None:
            raise SharedOperationError("unscoped RUNNING idle producer pin")
        if running_predecessor is not None:
            if (phase != "activating" or before["phase"] != "prepared" or
                    first_running_sha256 is not None or first_pretraffic_sha256 is not None):
                raise SharedOperationError("bound RUNNING predecessor checkpoint scope refused")
            next_record["running_predecessor"] = _running_predecessor_pin(
                before, running_predecessor, idle_producer=running_idle_producer)
            _validate_running_predecessor(next_record)
        if stopped_idle_producer is not None and stopped_enabled is None:
            raise SharedOperationError("unscoped STOPPED idle producer pin")
        if stopped_retired_ready_sha256 is not None and (
                type(stopped_enabled) is not bool or stopped_idle_producer is None or
                not _retired_stopped_fields(stopped_enabled, before["detail"]["changed_fields"])):
            raise SharedOperationError("unscoped STOPPED retired history pin")
        if stopped_enabled is not None:
            if (type(stopped_enabled) is not bool or phase != "activating" or
                    before["phase"] != "prepared" or running_predecessor is not None or
                    "stopped_predecessor" in before):
                raise SharedOperationError("bound STOPPED predecessor checkpoint scope refused")
            next_record["stopped_predecessor"] = {"enabled": stopped_enabled}
            if stopped_remove_sha256 is not None:
                next_record["stopped_predecessor"]["remove_trial_sha256"] = stopped_remove_sha256
            if stopped_idle_producer is not None:
                next_record["stopped_predecessor"]["idle_producer_sha256"] = (
                    _stopped_idle_producer_digest(stopped_idle_producer))
            if stopped_retired_ready_sha256 is not None:
                next_record["stopped_predecessor"]["retired_ready_sha256"] = stopped_retired_ready_sha256
        elif "stopped_predecessor" in before:
            if phase == "activated" and before["phase"] == "activating":
                if before["stopped_predecessor"]["enabled"]:
                    next_record["stopped_predecessor"] = {
                        **before["stopped_predecessor"], "running_sha256": stopped_running_sha256}
                elif stopped_running_sha256 is not None:
                    raise SharedOperationError("disabled STOPPED activation running pin refused")
            elif phase in ("restored", "committed"):
                next_record.pop("stopped_predecessor")
            elif phase != "config-saved":
                raise SharedOperationError("bound STOPPED transition scope refused")
        elif stopped_running_sha256 is not None:
            raise SharedOperationError("unscoped STOPPED running pin")
        if "stopped_predecessor" in next_record:
            _validate_stopped_predecessor(next_record)
        if first_running_sha256 is not None or first_pretraffic_sha256 is not None:
            if (phase != "activated" or before["phase"] != "activating" or
                    not _first_running_pin_scope(before) or
                    "first_running_sha256" in before or "first_pretraffic_sha256" in before):
                raise SharedOperationError("first running owner pin scope refused")
            if first_running_sha256 is not None:
                next_record["first_running_sha256"] = first_running_sha256
            if first_pretraffic_sha256 is not None:
                next_record["first_pretraffic_sha256"] = first_pretraffic_sha256
            _validate_first_running_pin(next_record)

        def pins():
            require_lifecycle_lock()
            if stopped_remove_config_fd is not None:
                from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
                assert_inherited_config_fd(stopped_remove_config_fd, CONFIG_PATH, owner_uid=None)
            verify_original_operation_pins(
                record=before, parent=parent, owner_uid=self.owner)
            if (remove_pin is not None and
                    native_attest_inert_remove_pending(before) != remove_pin):
                raise SharedOperationError("STOPPED Remove resource witness changed")
            if self.read() != before:
                raise SharedOperationError("bound ordinary journal changed")

        try:
            pins()
            if attest() is not True:
                raise SharedOperationError("bound ordinary native witness refused")
            pins()
        except (RootStageRefused, OSError, ValueError, RuntimeError) as exc:
            if isinstance(exc, SharedOperationError):
                raise
            raise SharedOperationError("bound ordinary pin or native proof refused") from None
        # Persist the exact candidate/predecessor bindings through every
        # allowed phase, including review/restore. No second writer or
        # physical action; failure before fsync leaves the old phase.
        result = self._persist_record(next_record)
        # Failure after fsync is uncertain, not a verified old phase.
        if self.read() != result:
            raise SharedOperationError("bound ordinary durable readback refused")
        return result

    def _checkpoint_running_learning_prepared(self, expected: dict, proof, history: tuple, attest, *,
                                             config_fd: int,
                                             shared_work_parent: Path | None = None) -> dict:
        """Fsync a pre-cut witness only; no ACTIVATING or Config authority.

        The original caller holds FD9, P2a (when present) and FD4. Reuse
        the existing root-pin verifier and the same atomic WAL writer.
        An interrupted checkpoint is closed by ordinary PREPARED abort,
        because this record cannot authorize any physical mutation.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        from neutral_root_stage import verify_original_operation_pins
        from shared_apply_seal import WORK

        parent = WORK if shared_work_parent is None else shared_work_parent
        if (type(config_fd) is not int or config_fd != 4 or not isinstance(parent, Path) or
                type(expected) is not dict or self.read() != expected or not callable(attest)):
            raise SharedOperationError("RUNNING learning PREPARED checkpoint scope refused")
        marker = _running_learning_prepared_pin(expected, proof, history)
        result = {**expected, "running_predecessor": marker}
        _validate_record(result)

        def pins():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != expected:
                raise SharedOperationError("RUNNING learning PREPARED owner changed")
            verify_original_operation_pins(record=expected, parent=parent, owner_uid=self.owner)

        pins()
        if attest() != (proof, history):
            raise SharedOperationError("RUNNING learning PREPARED witness changed")
        pins()
        if self.read() != expected:
            raise SharedOperationError("RUNNING learning PREPARED owner changed")
        written = self._persist_record(result)
        if written != result or self.read() != result:
            raise SharedOperationError("RUNNING learning PREPARED readback refused")
        return result

    def _transition_running_learning_cutover(self, expected: dict, proof, history: tuple,
                                             attest, *, config_fd: int, cancel: bool) -> dict:
        """Claim the first cut once, or close only a freshly proven zero-cut abort.

        No actuator here. Lost publication replies leave the durable phase
        authoritative; generic PREPARED/ordinary recovery cannot consume it.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        from neutral_root_stage import verify_original_operation_pins
        from shared_apply_seal import WORK

        if (type(cancel) is not bool or type(config_fd) is not int or config_fd != 4 or
                type(expected) is not dict or self.read() != expected or not callable(attest) or
                expected.get("phase") != ("activating" if cancel else "prepared")):
            raise SharedOperationError("RUNNING learning cut claim scope refused")
        _validate_record(expected)
        _validate_running_learning_checkpoint(expected)
        original = {key: value for key, value in expected.items() if key != "running_predecessor"}
        # Pure serialization only; never supply a projected owner to a native reader.
        marker = _running_learning_prepared_pin({**original, "phase": "prepared"}, proof, history)
        if cancel:
            marker["state"] = "running-learning-activating"
        if marker != expected["running_predecessor"]:
            raise SharedOperationError("RUNNING learning cut claim preimage changed")
        result = {**original, "phase": "restored" if cancel else "activating"}
        if not cancel:
            result["running_predecessor"] = {**marker, "state": "running-learning-activating"}
        _validate_record(result)

        def pins():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != expected:
                raise SharedOperationError("RUNNING learning cut claim owner changed")
            verify_original_operation_pins(record=expected, parent=WORK, owner_uid=self.owner)

        pins()
        if attest() != (proof, history):
            raise SharedOperationError("RUNNING learning cut claim witness changed")
        pins()
        if self.read() != expected:
            raise SharedOperationError("RUNNING learning cut claim owner changed")
        written = self._persist_record(result)
        if written != result or self.read() != result:
            raise SharedOperationError("RUNNING learning cut claim readback refused")
        return result

    def _record_running_bound_activated(self, record: dict, *, config_fd: int,
                                        config_digest: str, receipt, queue_fd: int | None = None) -> dict:
        """Same WAL: reversible staged RUNNING cutover, not Config authority."""
        from dataclasses import asdict
        from neutral_schema3_previous_physical import (
            RunningBoundCutoverReceipt, attest_running_bound_cutover_locked)
        from voice_ipfw_adapter import require_lifecycle_lock
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd

        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (type(record) is not dict or record.get("phase") != "activating" or
                "running_predecessor" not in record or "found" in record or
                self.read() != record or type(receipt) is not RunningBoundCutoverReceipt or
                config_digest != record["detail"]["base"] or
                attest_running_bound_cutover_locked(record, config_fd=config_fd,
                    config_digest=config_digest, stage="staged",
                    **({} if queue_fd is None else {"queue_fd": queue_fd})) != receipt or
                self.read() != record):
            raise SharedOperationError("bound RUNNING activated proof refused")
        digest = hashlib.sha256(json.dumps(asdict(receipt), sort_keys=True,
            separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        result = {**record, "phase": "activated", "running_predecessor": {
            **record["running_predecessor"], "activated_sha256": digest}}
        self._persist_record(result)
        if self.read() != result:
            raise SharedOperationError("bound RUNNING activated readback refused")
        return result

    def _record_native_auto_remove_cold_activated(self, record: dict, *, preimage,
                                                      config_fd: int, config_digest: str,
                                                      queue_fd: int) -> tuple:
        """Only the original joined physical attestation may advance recovery.

        Keep the exact historical obligation even after physical success.
        A lost postwrite readback remains pending, never terminal or retryable.
        """
        from neutral_schema3_quiescent_preimage import (
            StagedBoundRuntimeReceipt, attest_bound_quiescent_staged_under_fd9,
            _first_running_digest)
        from neutral_root_stage import verify_original_operation_pins
        from shared_apply_seal import WORK
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        if (self.root != DEFAULT_ROOT or self.owner != 0 or
                type(config_fd) is not int or config_fd != 4 or
                type(queue_fd) is not int or queue_fd != 3 or
                type(record) is not dict or self.read() != record or
                record["phase"] != AUTO_REMOVE_COLD_ACTIVATING or
                record["auto_remove_cold_activation"].get("launch_claimed") is not True or
                config_digest != record["detail"]["candidate"] or
                _auto_remove_cold_preimage(record) != preimage):
            raise SharedOperationError("Auto Remove cold activated scope refused")
        release = WORK / record["detail"]["id"] / "release"

        def observe(expected):
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != expected or _auto_remove_cold_preimage(expected) != preimage:
                raise SharedOperationError("Auto Remove cold activated WAL changed")
            verify_original_operation_pins(record=expected, parent=WORK, owner_uid=0)
            if _native_read_auto_remove_recovery_handoff_fd9(config_digest=config_digest,
                    config_fd=config_fd,cold_prepared=True)[0] != expected:
                raise SharedOperationError("Auto Remove cold resource obligation changed")
            receipt = attest_bound_quiescent_staged_under_fd9(expected, preimage=preimage,
                config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd,
                _auto_remove_cold=True)
            if (type(receipt) is not StagedBoundRuntimeReceipt or
                    receipt.generation != preimage.generation or
                    receipt.root_sha256 != preimage.root_sha256 or
                    receipt.config_base_sha256 != config_digest or
                    receipt.observed_config_sha256 != config_digest or
                    receipt.backup_sha256 != preimage.previous_release_sha256 or
                    receipt.retired_ready_sha256 != preimage.retired_ready_sha256 or
                    receipt.idle_producer is not None or receipt.running is None or
                    receipt.kernel_state != "native-managed-kernel-staged" or
                    any(type(value) is not str or not DIGEST.fullmatch(value)
                        for value in (receipt.release_sha256, receipt.pretraffic_sha256))):
                raise SharedOperationError("Auto Remove cold activated physical proof refused")
            digest = _first_running_digest(release, receipt.running, config_fd=config_fd)
            if type(digest) is not str or not DIGEST.fullmatch(digest) or self.read() != expected:
                raise SharedOperationError("Auto Remove cold activated process changed")
            return receipt, {"running_sha256":digest,"pretraffic_sha256":receipt.pretraffic_sha256,
                             "release_sha256":receipt.release_sha256}

        first = observe(record)
        result = {**record,"phase":AUTO_REMOVE_COLD_ACTIVATED,
            "auto_remove_cold_staged":first[1]}
        _validate_record(result)
        if observe(record) != first or self.read() != record:
            raise SharedOperationError("Auto Remove cold activated evidence raced")
        if self._persist_record(result) != result or self.read() != result:
            raise SharedOperationError("Auto Remove cold activated durable write uncertain")
        if observe(result) != first:
            raise SharedOperationError("Auto Remove cold activated readback changed")
        return result, first[0]

    def _record_native_auto_remove_recovery_activated(self, record: dict, *, preimage,
                                                      config_fd: int, config_digest: str,
                                                      queue_fd: int) -> tuple:
        """Only the original joined physical attestation may advance recovery.

        Keep the exact historical obligation even after physical success.
        A lost postwrite readback remains pending, never terminal or retryable.
        """
        from neutral_schema3_quiescent_preimage import (
            StagedBoundRuntimeReceipt, attest_bound_quiescent_staged_under_fd9,
            _first_running_digest)
        from neutral_root_stage import verify_original_operation_pins
        from shared_apply_seal import WORK
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        if (self.root != DEFAULT_ROOT or self.owner != 0 or
                type(config_fd) is not int or config_fd != 4 or
                type(queue_fd) is not int or queue_fd != 3 or
                type(record) is not dict or self.read() != record or
                record["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATING or
                record["auto_remove_recovery"]["activation"].get("launch_claimed") is not True or
                config_digest != record["detail"]["candidate"] or
                _auto_remove_recovery_preimage(record) != preimage):
            raise SharedOperationError("Auto Remove recovery activated scope refused")
        release = WORK / record["detail"]["id"] / "release"

        def observe(expected):
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != expected or _auto_remove_recovery_preimage(expected) != preimage:
                raise SharedOperationError("Auto Remove recovery activated WAL changed")
            verify_original_operation_pins(record=expected, parent=WORK, owner_uid=0)
            receipt = attest_bound_quiescent_staged_under_fd9(expected, preimage=preimage,
                config_fd=config_fd, config_digest=config_digest, queue_fd=queue_fd,
                _auto_remove_recovery=True)
            if (type(receipt) is not StagedBoundRuntimeReceipt or
                    receipt.generation != preimage.generation or
                    receipt.root_sha256 != preimage.root_sha256 or
                    receipt.config_base_sha256 != config_digest or
                    receipt.observed_config_sha256 != config_digest or
                    receipt.backup_sha256 != preimage.previous_release_sha256 or
                    receipt.retired_ready_sha256 != preimage.retired_ready_sha256 or
                    receipt.idle_producer is not None or receipt.running is None or
                    receipt.kernel_state != "native-managed-kernel-staged" or
                    any(type(value) is not str or not DIGEST.fullmatch(value)
                        for value in (receipt.release_sha256, receipt.pretraffic_sha256))):
                raise SharedOperationError("Auto Remove recovery activated physical proof refused")
            digest = _first_running_digest(release, receipt.running, config_fd=config_fd)
            if type(digest) is not str or not DIGEST.fullmatch(digest) or self.read() != expected:
                raise SharedOperationError("Auto Remove recovery activated process changed")
            return receipt, {"running_sha256":digest,"pretraffic_sha256":receipt.pretraffic_sha256,
                             "release_sha256":receipt.release_sha256}

        first = observe(record)
        result = {**record,"phase":AUTO_REMOVE_RECOVERY_ACTIVATED,
            "auto_remove_recovery":{**record["auto_remove_recovery"],"staged":first[1]}}
        _validate_record(result)
        if observe(record) != first or self.read() != record:
            raise SharedOperationError("Auto Remove recovery activated evidence raced")
        if self._persist_record(result) != result or self.read() != result:
            raise SharedOperationError("Auto Remove recovery activated durable write uncertain")
        if observe(result) != first:
            raise SharedOperationError("Auto Remove recovery activated readback changed")
        return result, first[0]

    def _record_native_auto_remove_cold_epoch_finalizing(self, record: dict, *,
                                                             config_fd: int, config_digest: str,
                                                             queue_fd: int) -> dict:
        """Durable unchanged-Config checkpoint before epoch/IPFW finalization.

        No Config save, epoch write, kernel cleanup, or terminal owner here.
        Once this checkpoint is durable the finalizer may reconcile its own
        exact partial effects, never launch the engine again.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from neutral_schema3_quiescent_preimage import (
            StagedBoundRuntimeReceipt, attest_bound_quiescent_staged_under_fd9,
            _first_running_digest)
        from shared_apply_seal import WORK
        from voice_ipfw_adapter import require_lifecycle_lock
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                self.root != DEFAULT_ROOT or self.owner != 0 or
                type(config_fd) is not int or config_fd != 4 or
                type(queue_fd) is not int or queue_fd != 3 or
                type(record) is not dict or self.read() != record or
                record["phase"] != AUTO_REMOVE_COLD_ACTIVATED or
                config_digest != record["detail"]["candidate"]):
            raise SharedOperationError("Auto Remove cold epoch checkpoint scope refused")
        preimage = _auto_remove_cold_preimage(record)
        pins = record["auto_remove_cold_staged"]

        def observe(expected):
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != expected or _auto_remove_cold_preimage(expected) != preimage:
                raise SharedOperationError("Auto Remove cold epoch checkpoint WAL changed")
            if _native_read_auto_remove_recovery_handoff_fd9(config_digest=config_digest,
                    config_fd=config_fd,cold_prepared=True)[0] != expected:
                raise SharedOperationError("Auto Remove cold epoch resource obligation changed")
            receipt = attest_bound_quiescent_staged_under_fd9(expected,preimage=preimage,
                config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd,
                _auto_remove_cold=True)
            if (type(receipt) is not StagedBoundRuntimeReceipt or
                    receipt.generation != preimage.generation or
                    receipt.root_sha256 != preimage.root_sha256 or
                    receipt.config_base_sha256 != config_digest or
                    receipt.observed_config_sha256 != config_digest or
                    receipt.release_sha256 != pins["release_sha256"] or
                    receipt.pretraffic_sha256 != pins["pretraffic_sha256"] or
                    receipt.backup_sha256 != preimage.previous_release_sha256 or
                    receipt.retired_ready_sha256 != preimage.retired_ready_sha256 or
                    receipt.idle_producer is not None or receipt.running is None or
                    receipt.kernel_state != "native-managed-kernel-staged" or
                    _first_running_digest(WORK/preimage.generation/"release",
                        receipt.running,config_fd=config_fd) != pins["running_sha256"] or
                    self.read() != expected):
                raise SharedOperationError("Auto Remove cold epoch checkpoint evidence changed")
            return receipt

        first = observe(record)
        os.fsync(config_fd)
        result = {**record,"phase":AUTO_REMOVE_COLD_EPOCH_FINALIZING}
        _validate_record(result)
        if observe(record) != first or self.read() != record:
            raise SharedOperationError("Auto Remove cold epoch checkpoint raced")
        if self._persist_record(result) != result or self.read() != result:
            raise SharedOperationError("Auto Remove cold epoch checkpoint write uncertain")
        if observe(result) != first:
            raise SharedOperationError("Auto Remove cold epoch checkpoint readback changed")
        return result

    def _record_native_auto_remove_recovery_epoch_finalizing(self, record: dict, *,
                                                             config_fd: int, config_digest: str,
                                                             queue_fd: int) -> dict:
        """Durable unchanged-Config checkpoint before epoch/IPFW finalization.

        No Config save, epoch write, kernel cleanup, or terminal owner here.
        Once this checkpoint is durable the finalizer may reconcile its own
        exact partial effects, never launch the engine again.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from neutral_schema3_quiescent_preimage import (
            StagedBoundRuntimeReceipt, attest_bound_quiescent_staged_under_fd9,
            _first_running_digest)
        from shared_apply_seal import WORK
        from voice_ipfw_adapter import require_lifecycle_lock
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                self.root != DEFAULT_ROOT or self.owner != 0 or
                type(config_fd) is not int or config_fd != 4 or
                type(queue_fd) is not int or queue_fd != 3 or
                type(record) is not dict or self.read() != record or
                record["phase"] != AUTO_REMOVE_RECOVERY_ACTIVATED or
                config_digest != record["detail"]["candidate"]):
            raise SharedOperationError("Auto Remove recovery epoch checkpoint scope refused")
        preimage = _auto_remove_recovery_preimage(record)
        pins = record["auto_remove_recovery"]["staged"]

        def observe(expected):
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != expected or _auto_remove_recovery_preimage(expected) != preimage:
                raise SharedOperationError("Auto Remove recovery epoch checkpoint WAL changed")
            receipt = attest_bound_quiescent_staged_under_fd9(expected,preimage=preimage,
                config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd,
                _auto_remove_recovery=True)
            if (type(receipt) is not StagedBoundRuntimeReceipt or
                    receipt.generation != preimage.generation or
                    receipt.root_sha256 != preimage.root_sha256 or
                    receipt.config_base_sha256 != config_digest or
                    receipt.observed_config_sha256 != config_digest or
                    receipt.release_sha256 != pins["release_sha256"] or
                    receipt.pretraffic_sha256 != pins["pretraffic_sha256"] or
                    receipt.backup_sha256 != preimage.previous_release_sha256 or
                    receipt.retired_ready_sha256 != preimage.retired_ready_sha256 or
                    receipt.idle_producer is not None or receipt.running is None or
                    receipt.kernel_state != "native-managed-kernel-staged" or
                    _first_running_digest(WORK/preimage.generation/"release",
                        receipt.running,config_fd=config_fd) != pins["running_sha256"] or
                    self.read() != expected):
                raise SharedOperationError("Auto Remove recovery epoch checkpoint evidence changed")
            return receipt

        first = observe(record)
        os.fsync(config_fd)
        result = {**record,"phase":AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING}
        _validate_record(result)
        if observe(record) != first or self.read() != record:
            raise SharedOperationError("Auto Remove recovery epoch checkpoint raced")
        if self._persist_record(result) != result or self.read() != result:
            raise SharedOperationError("Auto Remove recovery epoch checkpoint write uncertain")
        if observe(result) != first:
            raise SharedOperationError("Auto Remove recovery epoch checkpoint readback changed")
        return result

    def _record_native_bound_activated(self, record: dict, *, preimage,
                                       config_fd: int, config_digest: str,
                                       queue_fd: int | None = None) -> tuple[dict, "StagedBoundRuntimeReceipt"]:
        """Same original WAL after physical promotion, before Config save.

        An unqualified staged image retains ACTIVATING. This internal
        in-flight transition is not a cold recovery or launcher command.
        """
        from neutral_schema3_quiescent_preimage import (
            StagedBoundRuntimeReceipt, attest_bound_quiescent_staged_under_fd9)

        if (self.root != DEFAULT_ROOT or self.owner != 0 or
                type(record) is not dict or self.read() != record or
                record.get("phase") != "activating" or "found" in record or
                record.get("manifest", {}).get("schema") not in (1, 2)):
            raise SharedOperationError("bound native activated scope refused")

        if config_digest != record["detail"]["base"]:
            raise SharedOperationError("bound native activated Config base refused")
        receipt = None

        def attest():
            nonlocal receipt
            receipt = attest_bound_quiescent_staged_under_fd9(
                record, preimage=preimage, config_fd=config_fd,
                config_digest=config_digest, queue_fd=queue_fd)
            return (type(receipt) is StagedBoundRuntimeReceipt and
                    receipt.generation == record["detail"]["id"] and
                    receipt.root_sha256 == record["manifest"]["root_sha256"] and
                    receipt.config_base_sha256 == record["detail"]["base"] and
                    receipt.observed_config_sha256 == config_digest and
                    (receipt.pretraffic_sha256 is not None) == (record["manifest"]["schema"] == 2))

        if "linked_learning" in record:
            if _linked_learning_preimage(record) != preimage or not attest():
                raise SharedOperationError("changed linked learning activated preimage refused")
            initial = receipt
            if (initial.running is None or initial.pretraffic_sha256 is None or
                    initial.retired_ready_sha256 != preimage.retired_ready_sha256 or
                    initial.backup_sha256 != preimage.previous_release_sha256 or
                    initial.idle_producer is not None):
                raise SharedOperationError("changed linked learning activated proof refused")
            from neutral_schema3_quiescent_preimage import _first_running_digest
            from shared_apply_seal import WORK
            release = WORK / record["detail"]["id"] / "release"
            digest = _first_running_digest(release, initial.running, config_fd=config_fd)

            def attest_linked():
                return (attest() and receipt == initial and
                        _first_running_digest(release, receipt.running, config_fd=config_fd) == digest)

            result = self._advance_bound_ordinary("activated", record, attest_linked,
                linked_learning_activation=(digest, initial.pretraffic_sha256),
                _running_auto_origin=record.get("running_auto_origin"))
        elif "stopped_predecessor" in record:
            if not attest():
                raise SharedOperationError("STOPPED activated physical witness refused")
            initial = receipt
            enabled = record["stopped_predecessor"]["enabled"]
            if ((initial.running is not None) != enabled or initial.pretraffic_sha256 is not None):
                raise SharedOperationError("STOPPED activated mode changed")
            from neutral_schema3_quiescent_preimage import _first_running_digest
            from shared_apply_seal import WORK
            release = WORK / record["detail"]["id"] / "release"
            digest = _first_running_digest(release, initial.running, config_fd=config_fd) if enabled else None

            def attest_stopped():
                return (attest() and receipt == initial and
                        (not enabled or _first_running_digest(release, receipt.running,
                                                               config_fd=config_fd) == digest))

            result = self._advance_bound_ordinary("activated", record, attest_stopped,
                stopped_running_sha256=digest)
        elif _first_running_pin_scope(record):
            if not attest():
                raise SharedOperationError("first activated physical witness refused")
            initial = receipt
            learning = record["manifest"]["schema"] == 2
            if learning and (initial.running is None or initial.pretraffic_sha256 is None):
                raise SharedOperationError("first learning activation requires running and pretraffic proof")
            if initial.running is not None:
                from neutral_schema3_quiescent_preimage import _first_running_digest
                from shared_apply_seal import WORK
                release = WORK / record["detail"]["id"] / "release"
                digest = _first_running_digest(release, initial.running, config_fd=config_fd)

                def attest_pinned():
                    return (attest() and receipt == initial and
                            _first_running_digest(release, receipt.running,
                                                  config_fd=config_fd) == digest)

                pins = {"first_running_sha256": digest}
                if learning:
                    pins["first_pretraffic_sha256"] = initial.pretraffic_sha256
                result = self._advance_bound_ordinary("activated", record, attest_pinned, **pins)
            else:
                result = self._advance_bound_ordinary("activated", record,
                    lambda: attest() and receipt == initial)
        else:
            result = self._advance_bound_ordinary("activated", record, attest)
        # Keep the actual PID, tree, backup and zero-cut from this checkpoint
        # in the SAME in-flight coordinator through Config::save. Do not
        # reconstruct them from a different post-save process.
        return result, receipt


    def _record_native_bound_saved(self, record: dict, *, preimage, activated_receipt,
                                   config_fd: int, config_digest: str,
                                   queue_fd: int | None = None) -> dict:
        """Original Config owner's post-save readback while rollback survives.

        The caller already holds a fresh native Config lock after Config::save;
        fsync that descriptor and recheck the SAME staged image. For Auto the
        original borrowed P2a remains held, and the zero receipt is still
        unfinished. The existing finalizer, not this checkpoint, writes epoch.
        """
        from dataclasses import replace
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from neutral_schema3_quiescent_preimage import (
            StagedBoundRuntimeReceipt, attest_bound_quiescent_staged_under_fd9)
        from voice_ipfw_adapter import require_lifecycle_lock
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                self.root != DEFAULT_ROOT or self.owner != 0 or
                type(record) is not dict or self.read() != record or
                record.get("phase") != "activated" or "found" in record or
                record.get("manifest", {}).get("schema") not in (1, 2) or
                type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
                config_digest != record["detail"]["candidate"] or
                type(activated_receipt) is not StagedBoundRuntimeReceipt or
                activated_receipt.generation != record["detail"]["id"] or
                activated_receipt.root_sha256 != record["manifest"]["root_sha256"] or
                activated_receipt.config_base_sha256 != record["detail"]["base"] or
                activated_receipt.observed_config_sha256 != record["detail"]["base"]):
            raise SharedOperationError("bound native saved scope refused")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        os.fsync(config_fd)
        learning = record["manifest"]["schema"] == 2

        def attest():
            receipt = attest_bound_quiescent_staged_under_fd9(
                record, preimage=preimage, config_fd=config_fd,
                config_digest=config_digest, queue_fd=queue_fd, saved=True)
            return (type(receipt) is StagedBoundRuntimeReceipt and
                    receipt.generation == record["detail"]["id"] and
                    receipt.root_sha256 == record["manifest"]["root_sha256"] and
                    receipt.config_base_sha256 == record["detail"]["base"] and
                    receipt == replace(activated_receipt, observed_config_sha256=config_digest) and
                    _first_running_pin_matches(record, receipt.running, config_fd,
                                               pretraffic_sha256=receipt.pretraffic_sha256) and
                    _linked_learning_pins_match(record, receipt.running, config_fd,
                                                pretraffic_sha256=receipt.pretraffic_sha256) and
                    (receipt.pretraffic_sha256 is not None) == learning)

        return self._advance_bound_ordinary(
            "epoch-finalizing" if learning else "config-saved", record, attest,
            _running_auto_origin=record.get("running_auto_origin"))


    def _finish_native_bound_ordinary(self, record: dict, *, config_fd: int,
                                      config_digest: str, enabled: bool,
                                      runtime_mode: str, activated_receipt,
                                      queue_fd: int | None = None) -> dict:
        """Original FD9/FD4 terminal checkpoint; not a public command.

        Do not accept a generic callback, a synthetic committed predecessor,
        or a saved-image match as physical proof. Fsync the actual native
        Config descriptor before the final two read-only observations, then
        use the existing original WAL writer. Found runtime remains fenced.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from neutral_schema3_previous_physical import (
            FinalBoundRuntimeReceipt, attest_bound_candidate_final_under_fd9)
        from neutral_schema3_quiescent_preimage import StagedBoundRuntimeReceipt
        from voice_ipfw_adapter import require_lifecycle_lock

        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                self.root != DEFAULT_ROOT or self.owner != 0 or
                type(record) is not dict or self.read() != record or
                "found" in record or "manifest" not in record or
                record["phase"] not in ("config-saved", "epoch-finalizing") or
                type(config_fd) is not int or config_fd < 3 or config_fd == 9 or
                config_digest != record["detail"]["candidate"] or
                type(activated_receipt) is not StagedBoundRuntimeReceipt or
                activated_receipt.generation != record["detail"]["id"] or
                activated_receipt.root_sha256 != record["manifest"]["root_sha256"] or
                activated_receipt.config_base_sha256 != record["detail"]["base"] or
                activated_receipt.observed_config_sha256 != record["detail"]["base"]):
            raise SharedOperationError("bound native terminal scope refused")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        os.fsync(config_fd)

        def attest():
            receipt = attest_bound_candidate_final_under_fd9(
                record, config_fd=config_fd, config_digest=config_digest,
                enabled=enabled, runtime_mode=runtime_mode,
                retired_ready_sha256=activated_receipt.retired_ready_sha256,
                queue_fd=queue_fd, expected_idle_producer=activated_receipt.idle_producer)
            return (type(receipt) is FinalBoundRuntimeReceipt and
                    receipt.generation == record["detail"]["id"] and
                    receipt.root_sha256 == record["manifest"]["root_sha256"] and
                    receipt.config_sha256 == config_digest and
                    receipt.release_sha256 == activated_receipt.release_sha256 and
                    receipt.running == activated_receipt.running and
                    _first_running_pin_matches(record, receipt.running, config_fd,
                                               pretraffic_sha256=receipt.pretraffic_sha256) and
                    _linked_learning_pins_match(record, receipt.running, config_fd,
                                                pretraffic_sha256=receipt.pretraffic_sha256) and
                    receipt.pretraffic_sha256 == activated_receipt.pretraffic_sha256 and
                    receipt.retired_ready_sha256 == activated_receipt.retired_ready_sha256 and
                    receipt.idle_producer == activated_receipt.idle_producer and
                    (receipt.epoch_sha256 is not None) == (record["manifest"]["schema"] == 2) and
                    receipt.authorization == "NONE" and
                    receipt.physical_transition_allowed is False)

        if "running_auto_origin" in record and (
                enabled is not True or runtime_mode != "1" or queue_fd != 3 or config_fd != 4 or
                activated_receipt.running is None or activated_receipt.pretraffic_sha256 is None):
            raise SharedOperationError("RUNNING Auto terminal running scope refused")
        return self._advance_bound_ordinary("committed", record, attest,
            _running_auto_origin=record.get("running_auto_origin"))


    def bind_prepared_manifest(self, generation: str, *,
                               effective, native, mode: str, enabled: bool,
                               shared_work_parent: Path | None = None,
                               schema3: bool = False,
                               found_plan_sha256: str | None = None) -> dict:
        """Pin S10a's already-staged root in THIS fsynced original FD9 WAL.

        No alternate journal/seal/config/launcher, no phase advance and no
        physical privilege. Genuine original S08/S09 inputs are required.
        Fixed production parent is shared_apply_seal.WORK; caller-supplied
        parent exists only for disposable protected unit/native fixtures.
        """
        from shared_apply_seal import WORK
        from voice_ipfw_adapter import require_lifecycle_lock
        from neutral_root_stage import (attest_staged_candidate,
                                        attest_staged_schema3_candidate,
                                        PreparedRootReceipt, RootStageRefused,
                                        _verify_original_pinned_root)
        try:
            require_lifecycle_lock()  # attests existing FreeBSD root FD9
        except (OSError, RuntimeError, ValueError):
            raise SharedOperationError("original FD9 required for root binding") from None
        if (type(generation) is not str or not OP_ID.fullmatch(generation) or
                type(schema3) is not bool or
                (schema3 and mode != "auto")):
            raise SharedOperationError("invalid original root generation or schema")
        work_parent = (WORK if shared_work_parent is None else shared_work_parent)
        if not isinstance(work_parent, Path):
            raise SharedOperationError("original shared-work parent required")
        before = self.read()
        remove_recovery = (type(before) is dict and
                           before.get("phase") in AUTO_REMOVE_S10_PREPARED_PHASES)
        if (before is None or before["phase"] not in ("prepared",*AUTO_REMOVE_S10_PREPARED_PHASES) or
                before["detail"]["id"] != generation or
                "manifest" in before or
                ("found" in before) != (found_plan_sha256 is not None) or
                (found_plan_sha256 is not None and
                 (type(found_plan_sha256) is not str or
                  before["found"]["plan_sha256"] != found_plan_sha256))):
            raise SharedOperationError("original PREPARED unbound journal required")
        if remove_recovery and (not schema3 or mode!="auto" or enabled is not True or
                native_read_auto_remove_s10_prepared(before)!=before):
            raise SharedOperationError("Auto Remove original S10 binding scope refused")
        # Existing original S10a staging/attestation and the existing journal
        # writer are shared. Only the source verifier differs: schema-2 MUST
        # prove real postpromotion refs rather than reusing S08d's old argv.
        verifier = (attest_staged_schema3_candidate if schema3
                    else attest_staged_candidate)
        args = dict(generation=generation, effective=effective, native=native,
                    enabled=enabled, parent=work_parent,
                    journal_root=self.root, owner_uid=self.owner)
        if not schema3:
            args["mode"] = mode
        if found_plan_sha256 is not None:
            args["found_plan_sha256"] = found_plan_sha256
        try:
            if "previous_manifest" in before:
                _verify_original_pinned_root(
                    detail=before["previous"], binding=before["previous_manifest"],
                    parent=work_parent, owner_uid=self.owner)
            receipt = verifier(**args)
        except (RootStageRefused, OSError, ValueError):
            raise SharedOperationError("original staged root cannot be attested") from None
        if (type(receipt) is not PreparedRootReceipt or
                receipt.generation != generation or
                receipt.original_candidate_sha256 != before["detail"]["candidate"] or
                receipt.status != "ORIGINAL_PREPARED_ROOT_STAGED_ONLY" or
                receipt.authorization != "NONE" or
                receipt.physical_transition_allowed or receipt.promotion_allowed or
                receipt.reattest_under_original_fd9 is not True or
                any(type(value) is not str or not DIGEST.fullmatch(value)
                    for value in (receipt.root_sha256, receipt.original_seal_sha256))):
            raise SharedOperationError("original S10 root receipt refused")
        if self.read() != before:
            raise SharedOperationError("original journal changed during root binding")
        if "running_auto_origin" in before and (
                not schema3 or not enabled or
                receipt.original_seal_sha256 != _running_auto_candidate_seal_sha256(before)):
            raise SharedOperationError("RUNNING Auto PREPARED root scope refused")
        if remove_recovery and (
                receipt.original_seal_sha256!=_auto_remove_s10_seal_sha256(before) or
                native_read_auto_remove_s10_prepared(before)!=before):
            raise SharedOperationError("Auto Remove original S10 receipt refused")
        root = {"schema": 2 if schema3 else 1, "generation": generation,
                "root_sha256": receipt.root_sha256,
                "seal_sha256": receipt.original_seal_sha256,
                "candidate_sha256": receipt.original_candidate_sha256}
        _validate_manifest_binding(root, before["detail"])
        result = dict(before)
        result["manifest"] = root
        # The ONE original fsynced atomic operation.json writer. If fsync
        # succeeds but postread fails, leave PREPARED bound, NEVER roll back
        # or mark a physical generation COMMITTED here.
        self._persist_record(result)
        try:
            recheck_args = ({**args, "allow_bound_schema3": True}
                            if schema3 else args)
            rechecked = verifier(**recheck_args)
            if "previous_manifest" in result:
                _verify_original_pinned_root(
                    detail=result["previous"], binding=result["previous_manifest"],
                    parent=work_parent, owner_uid=self.owner)
        except (RootStageRefused, OSError, ValueError):
            raise SharedOperationError("post-bind S10 root reattestation refused") from None
        if (rechecked != receipt or self.read() != result or
                (remove_recovery and native_read_auto_remove_s10_prepared(result)!=result)):
            raise SharedOperationError("original immutable root changed after binding")
        return result

    def revert_committed_remove(self, trial_id: str, old_id: str, attest) -> dict:
        """Return to the EXACT saved predecessor after a committed Remove trial.

        No new journal or Config writer. Only an unchanged native common
        candidate (same saved Config hash, zero changed fields) may use this
        transition. The FD9 shell must have restored the old sealed release,
        native process, and scoped IPFW before supplying a positive attest.
        """
        before = self.read()
        if before is None or before["phase"] != "committed":
            raise SharedOperationError("no committed Remove trial to revert")
        if "manifest" in before or "previous_manifest" in before:
            raise SharedOperationError("bound Remove requires original pinned recovery")
        trial, old = before["detail"], before.get("previous")
        if not isinstance(old, dict) or trial["id"] != trial_id or old["id"] != old_id:
            raise SharedOperationError("Remove trial or predecessor identity mismatch")
        if (trial["page"] != "strategies" or trial["changed_fields"] or
                trial["base"] != old["candidate"] or
                trial["candidate"] != old["candidate"]):
            raise SharedOperationError("Remove trial altered saved Config")
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("previous native owner is not attested")
        if self.read() != before:
            raise SharedOperationError("common Apply owner changed during Remove rollback")
        restored = dict(before)
        restored["phase"] = "restored"
        return self._persist_record(restored)

    def _finish_bound_remove_restore_locked(self, record: dict, *, config_fd: int,
                                            config_digest: str, queue_fd: int | None = None) -> dict:
        """Close a proved cold bound Remove rollback in the original WAL.

        Import-only endpoint for the original PHP-locked coordinator. No
        process/rename/firewall action here. The original owner must have
        already restored the cold sealed predecessor and closed its atomic
        residue. The resource journal may still hold original inodes in
        quarantine; their return and verified Start remain owed by Remove.
        Retain the original resource pin in RESTORED after resource cleanup.
        """
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from voice_ipfw_adapter import require_lifecycle_lock
        from neutral_schema3_quiescent_preimage import (
            _zero_processes, _empty_kernel, _cold_locked_producer,
            CHILD_PID, MONITOR_PID, DAEMON_PID)
        from neutral_schema3_previous_physical import _full_prior_tree
        from shared_apply_seal import WORK, verify_seal
        from voice_live_inspect import COMMON_ACTIVE
        from auto_detect_destination_commit import (
            exclusive_destination_lock, _attest_managed_unchanged_found_locked)
        from auto_detect_gui_hostlist import AUTO_LOCK

        if (self.root != DEFAULT_ROOT or self.owner != 0 or
                not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(config_fd) is not int or config_fd != 4 or
                (queue_fd is not None and (type(queue_fd) is not int or
                    queue_fd < 3 or queue_fd in (4, 9))) or
                type(record) is not dict or self.read() != record or
                record.get("phase") not in ("prepared", "activating", "activated",
                                            "config-saved", "committed") or
                set(record) - {"stopped_predecessor"} != {
                    "schema", "phase", "detail", "previous", "manifest", "previous_manifest"} or
                record["manifest"]["schema"] != 1 or record["previous_manifest"]["schema"] != 1 or
                config_digest != record["detail"]["base"] or
                config_digest != record["detail"]["candidate"] or
                config_digest != record["previous"]["candidate"] or
                (record["phase"] in ("activating", "activated", "config-saved") and
                 "remove_trial_sha256" not in record.get("stopped_predecessor", {}))):
            raise SharedOperationError("original bound Remove restore scope refused")
        _validate_record(record)
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        resource = native_attest_inert_remove_rollback(record)
        result = {k:v for k,v in record.items() if k != "stopped_predecessor"}
        result.update(phase="restored", restored_remove_sha256=resource["sha256"])
        _validate_record(result)
        old_work = WORK / record["previous"]["id"]
        new_work = WORK / record["detail"]["id"]

        def observe():
            require_lifecycle_lock()
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            if self.read() != record or native_attest_inert_remove_rollback(record) != resource:
                raise SharedOperationError("original bound Remove rollback witness changed")
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            layout = _attest_restored_inert_layout(result)
            old_hash = _full_prior_tree(old_work, COMMON_ACTIVE, 0)
            if layout[0] != old_hash:
                raise SharedOperationError("original bound Remove old tree changed")
            kernel = (_empty_kernel(old_work / "release"), _empty_kernel(new_work / "release"))
            producer = _cold_locked_producer(record, queue_fd, config_fd=config_fd)
            with exclusive_destination_lock(AUTO_LOCK, 0):
                _attest_managed_unchanged_found_locked(new_work, verify_seal(new_work, owner=0), 0)
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            if self.read() != record or native_attest_inert_remove_rollback(record) != resource:
                raise SharedOperationError("original bound Remove rollback witness changed")
            assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
            return layout, old_hash, kernel, producer

        first = observe()
        if observe() != first:
            raise SharedOperationError("original bound Remove restored state raced")
        os.fsync(config_fd)
        if observe() != first:
            raise SharedOperationError("original bound Remove restored state raced")
        self._persist_record(result)
        if self.read() != result:
            raise SharedOperationError("original bound Remove restored readback refused")
        return result

    def _record_first_inert_physical_failure_locked(self, expected: dict, raw: bytes, *,
                                                    config_fd: int) -> dict:
        """Same original FD9/FD4 writer; leave ACTIVATING recovery intact."""
        import sys
        from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
        from neutral_root_stage import verify_original_operation_pins
        from shared_apply_seal import WORK
        from voice_ipfw_adapter import require_lifecycle_lock
        diagnostic = _first_inert_physical_diagnostic(raw)
        if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                self.owner != 0 or self.root != DEFAULT_ROOT or config_fd != 4 or
                not _first_inert_pending_failure_scope(expected) or "failure" in expected or
                diagnostic is None):
            raise SharedOperationError("first inert failure writer scope refused")
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if self.read() != expected:
            raise SharedOperationError("first inert failure owner changed")
        verify_original_operation_pins(record=expected, parent=WORK, owner_uid=0)
        stage, cause, stderr = diagnostic
        event = _saved_start_failure_event(expected["detail"]["id"], stage, cause, stderr)
        event["action"] = "engine-start" if stage == "D16" else "ipfw-attach"
        if self.read() != expected:
            raise SharedOperationError("first inert failure owner raced")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        result = self._persist_record({**expected, "failure": event})
        if self.read() != result:
            raise SharedOperationError("first inert failure readback refused")
        return result

    def record_early_start_failure(self, operation_id: str, cause: str, *,
                                    stderr_code: str | None = None) -> dict:
        """Original FD9 Apply only: the real launcher could not prove readiness.

        No child wait status is obtained from daemon(8); only a finite,
        source-qualified stderr code can accompany this readiness failure.
        """
        if (type(operation_id) is not str or not OP_ID.fullmatch(operation_id) or
                type(cause) is not str or cause not in EARLY_START_CAUSES or
                (stderr_code is not None and
                 _failure_stderr_excerpt("ENGINE_START_UNVERIFIED", stderr_code) is None)):
            raise SharedOperationError("invalid original early-start receipt")
        before = self.read()
        if (before is None or before["phase"] != "requires-review" or
                before["detail"]["id"] != operation_id or "found" in before):
            raise SharedOperationError("original early-start owner changed")
        if "failure" in before:
            if (before["failure"]["code"] == "ENGINE_START_UNVERIFIED" and
                    before["failure"]["cause"] == cause and
                    before["failure"].get("stderr_code") == stderr_code):
                return before
            raise SharedOperationError("original early-start event conflict")
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        event = {"schema": 1, "code": "ENGINE_START_UNVERIFIED",
                 "action": "engine-start", "operation_id": operation_id,
                 "observed_at": at, "exit_status": None, "cause": cause}
        if stderr_code is not None:
            event["stderr_code"] = stderr_code
        if self.read() != before:
            raise SharedOperationError("original early-start journal raced")
        return self._persist_record({**before, "failure": event})

    def record_ipfw_attach_failure(self, operation_id: str, cause: str, *,
                                   stderr_code: str | None = None) -> dict:
        """Original held FD9 only, after native IPFW and previous runtime restoration."""
        if (type(operation_id) is not str or not OP_ID.fullmatch(operation_id) or
                type(cause) is not str or cause not in IPFW_ATTACH_CAUSES or
                (stderr_code is not None and _ipfw_stderr_excerpt(stderr_code) is None)):
            raise SharedOperationError("invalid original IPFW attach receipt")
        before = self.read()
        if (before is None or before["phase"] != "requires-review" or
                before["detail"]["id"] != operation_id or "found" in before):
            raise SharedOperationError("original IPFW attach owner changed")
        if "failure" in before:
            if (before["failure"]["code"] == "IPFW_ATTACH_FAILED" and
                    before["failure"]["cause"] == cause and
                    before["failure"].get("stderr_code") == stderr_code):
                return before
            raise SharedOperationError("original IPFW attach event conflict")
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        event = {"schema": 1, "code": "IPFW_ATTACH_FAILED",
                 "action": "ipfw-attach", "operation_id": operation_id,
                 "observed_at": at, "exit_status": None, "cause": cause}
        if stderr_code is not None:
            event["stderr_code"] = stderr_code
        if self.read() != before:
            raise SharedOperationError("original IPFW attach journal raced")
        return self._persist_record({**before, "failure": event})

    def record_bound_auto_force_intent(self, operation_id: str, expected=None) -> dict:
        """Original Stop timeout handler only; persists, never signals.

        The expected witness was captured before the original launcher TERM
        and compared after its typed bounded timeout in the same caller.
        """
        if (self.root != DEFAULT_ROOT or self.owner != 0 or
                not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                type(operation_id) is not str or not OP_ID.fullmatch(operation_id)):
            raise SharedOperationError("original FD9 private force intent required")
        from auto_detect_owner import StopContinuationProof
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()
        if type(expected) is not StopContinuationProof:
            raise SharedOperationError("original force intent missing typed timeout owner")
        before = self.read()
        if (type(before) is not dict or before["phase"] != "committed" or
                "found" in before or "failure" in before or
                before["detail"]["id"] != operation_id or
                before.get("manifest", {}).get("schema") != 2):
            raise SharedOperationError("original force intent owner refused")

        def witness():
            require_lifecycle_lock()
            proof = native_bound_auto_stop_gate(operation_id, continuation=True,
                                               allow_force_intent=True)
            if (type(proof) is not StopContinuationProof or
                    proof.operation_id != operation_id or
                    proof.candidate_sha256 != before["detail"]["candidate"] or
                    self.read() != before):
                raise SharedOperationError("original force intent owner changed")
            return proof

        first = witness()
        if first != expected or witness() != first:
            raise SharedOperationError("original force intent raced")
        intent = {
            "schema": 1, "stage": STOP_FORCE_INTENT_STAGE,
            "operation_id": operation_id,
            "candidate_sha256": first.candidate_sha256,
            "pid": first.pid, "started": first.started,
            "argv_sha256": first.argv_sha256, "epoch_sha256": first.epoch_sha256,
            "observed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if "stop_force" in before:
            earlier = before["stop_force"]
            if {key: value for key, value in earlier.items() if key != "observed_at"} != {
                    key: value for key, value in intent.items() if key != "observed_at"}:
                raise SharedOperationError("original force intent conflict")
            return before
        return self._persist_record({**before, "stop_force": intent})

    def record_runtime_exit(self, operation_id: str) -> dict:
        """Original FD9 owner only: persist a *verified post-ready absence*.

        Caller already proved exact old PID, sealed release, scoped IPFW
        ownership, and completed the original Stop before this commit.
        The journal cannot infer a signal, engine exit code or raw stderr.
        """
        if type(operation_id) is not str or not OP_ID.fullmatch(operation_id):
            raise SharedOperationError("invalid original runtime failure ID")
        before = self.read()
        if (before is None or
                (before["phase"] != "committed" and not restored_inert_owner(before)) or
                committed_owner(before)["id"] != operation_id):
            raise SharedOperationError("original runtime failure owner changed")
        if "failure" in before:
            return before  # duplicate callback never overwrites the first event
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        event = {"schema": 1, "code": "ENGINE_EXIT_AFTER_READY",
                 "action": "runtime-failure", "operation_id": operation_id,
                 "observed_at": at, "exit_status": None}
        if self.read() != before:
            raise SharedOperationError("original runtime failure journal raced")
        return self._persist_record({**before, "failure": event})

    def clear_runtime_exit(self, operation_id: str) -> dict:
        """Only after original FD9 boot has verified the new RUNNING owner."""
        if type(operation_id) is not str or not OP_ID.fullmatch(operation_id):
            raise SharedOperationError("invalid original running owner ID")
        before = self.read()
        if (before is None or
                (before["phase"] != "committed" and not restored_inert_owner(before)) or
                committed_owner(before)["id"] != operation_id):
            raise SharedOperationError("original runtime success owner changed")
        if "failure" not in before:
            return before
        if self.read() != before:
            raise SharedOperationError("original runtime success journal raced")
        restored = dict(before)
        del restored["failure"]
        return self._persist_record(restored)

    def _persist_record(self, record: dict) -> dict:
        """One fsynced atomic journal writer for shared Apply."""
        _validate_record(record)
        detail = record["detail"]
        raw = (json.dumps(record, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True) + "\n").encode("ascii")
        if len(raw) > MAX_RECORD:
            raise SharedOperationError("common Apply record size exceeded")
        if not _exists(self.root):
            self.root.mkdir(mode=0o700)
        root_before = _secure(self.root, directory=True, owner=self.owner)
        # No directory entry is ever removed automatically during recovery;
        # a failed temporary write is preserved and blocks mutations.
        entries = set(os.listdir(self.root))
        if entries not in (set(), {RECORD}):
            raise SharedOperationError("untrusted common Apply root")
        target = self.root / RECORD
        def file_pin(info):
            return (info.st_dev, info.st_ino, info.st_size, info.st_mode,
                    info.st_uid, info.st_gid, info.st_nlink,
                    info.st_ctime_ns, info.st_mtime_ns)
        prior = (file_pin(_secure(target, directory=False, owner=self.owner))
                 if RECORD in entries else None)
        temporary = self.root / ("." + detail["id"] + ".pending")
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_RDWR |
                     getattr(os, "O_NOFOLLOW", 0), 0o600)
        def verify_writer_image(path):
            # The same inode and size do not prove the bytes we wrote.
            # Read the bounded record through the retained writer descriptor;
            # refuse an observed change without rewriting or removing evidence.
            pinned = os.fstat(fd)
            if (pinned.st_size != len(raw) or
                    file_pin(_secure(path, directory=False, owner=self.owner)) != file_pin(pinned) or
                    os.pread(fd, MAX_RECORD + 1, 0) != raw or
                    file_pin(os.fstat(fd)) != file_pin(pinned) or
                    file_pin(_secure(path, directory=False, owner=self.owner)) != file_pin(pinned)):
                raise SharedOperationError("common Apply writer image changed")
            return pinned
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(fd)
            # Retain this exact writer inode through publication. A rename
            # can update inode metadata after the pre-rename data sync.
            # Persist the directory entry, then sync the SAME published
            # inode before any caller observes a terminal checkpoint.
            # No extra scratch, journal, rewrite or timestamp adjustment.
            # Verify the pending bytes BEFORE the final namespace/prior CAS.
            # The byte read is another filesystem observation: placing it
            # after that CAS could overwrite a prior record changed during
            # the read. Pin the verified writer image, not just two currently
            # equal stat results. Original FD9 remains the sole writer fence;
            # this is not a filesystem CAS against an arbitrary rogue root.
            verified = file_pin(verify_writer_image(temporary))
            root_now = _secure(self.root, directory=True, owner=self.owner)
            # Fixed, separate refusal points identify the failed observation
            # without exposing a path or record contents. No cleanup/retry.
            if (root_now.st_dev, root_now.st_ino) != (root_before.st_dev, root_before.st_ino):
                raise SharedOperationError("prior common Apply record changed before publication:root")
            if set(os.listdir(self.root)) != entries | {temporary.name}:
                raise SharedOperationError("prior common Apply record changed before publication:namespace")
            if prior is not None:
                observed = file_pin(_secure(target, directory=False, owner=self.owner))
                # Preserve the identical strict pin comparison. Separate fixed
                # refusal lines let the existing bounded native traceback
                # identify the changed field class, never the values or bytes.
                if observed[:2] != prior[:2]:
                    raise SharedOperationError("prior common Apply record changed before publication:prior-inode")
                if observed[2:7] != prior[2:7]:
                    raise SharedOperationError("prior common Apply record changed before publication:prior-metadata")
                if observed[7:] != prior[7:]:
                    if observed[7] != prior[7] and observed[8] != prior[8]:
                        raise SharedOperationError("prior common Apply record changed before publication:prior-times")
                    if observed[7] != prior[7]:
                        raise SharedOperationError("prior common Apply record changed before publication:prior-ctime")
                    raise SharedOperationError("prior common Apply record changed before publication:prior-mtime")
            if (file_pin(_secure(temporary, directory=False, owner=self.owner)) != verified or
                    file_pin(os.fstat(fd)) != verified):
                raise SharedOperationError("prior common Apply record changed before publication:writer")
            os.replace(temporary, target)
            dirfd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                            getattr(os, "O_NOFOLLOW", 0))
            try:
                os.fsync(dirfd)
                pinned = verify_writer_image(target)
                identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mode,
                                       st.st_uid, st.st_gid, st.st_nlink)
                os.fsync(fd)
                if identity(verify_writer_image(target)) != identity(pinned):
                    raise SharedOperationError("published common Apply inode changed")
            finally:
                os.close(dirfd)
        finally:
            os.close(fd)
        return record

    def finish_found_prepared_pristine(
        self, identity: str, sealed_plan: bytes, attest, *,
        shared_work_parent: Path | None = None
    ) -> dict:
        """Close ONLY an attested original found PREPARED no-mutation crash.

        The trusted original FD9 owner must keep the native Config→P2
        critical section and independently verify: the original seal,
        exact *current* Config base, all three unchanged physical before
        inodes and known-source provenance, plus the actual previous
        runtime/process/IPFW owner (or proven initial no-owner state).
        This journal helper cannot itself supply or weaken that proof.
        It deliberately has NO CLI, GUI route or automatic boot caller.
        Found FILES-WRITING and every later phase remain nonterminal.
        """
        if (not isinstance(identity, str) or not OP_ID.fullmatch(identity) or
                type(sealed_plan) is not bytes or
                not 0 < len(sealed_plan) <= MAX_FOUND_PLAN):
            raise SharedOperationError("invalid original found pristine recovery")
        record = self.read()
        if (record is None or record["phase"] != "prepared" or
                "found" not in record or record["detail"]["id"] != identity or
                record["found"]["plan_sha256"] !=
                hashlib.sha256(sealed_plan).hexdigest()):
            raise SharedOperationError("found pristine recovery phase/plan mismatch")
        detail = record["detail"]
        prior = record.get("previous")
        old_pin = record.get("previous_manifest")
        candidate_pin = record.get("manifest")
        if prior is not None and prior["candidate"] != detail["base"]:
            raise SharedOperationError("found pristine predecessor not Config base")
        if old_pin is not None or candidate_pin is not None:
            from shared_apply_seal import WORK
            from neutral_root_stage import (
                _verify_original_pinned_root, _original_plan_matches,
                RootStageRefused)
            from voice_ipfw_adapter import require_lifecycle_lock
            parent = WORK if shared_work_parent is None else shared_work_parent
            if not isinstance(parent, Path):
                raise SharedOperationError("original pinned work parent required")

            def check_pins():
                try:
                    require_lifecycle_lock()
                    if old_pin is not None:
                        _verify_original_pinned_root(
                            detail=prior, binding=old_pin,
                            parent=parent, owner_uid=self.owner)
                except (RootStageRefused, RuntimeError, OSError, ValueError):
                    raise SharedOperationError("found pristine predecessor pin refused") from None
                if candidate_pin is not None:
                    try:
                        _verify_original_pinned_root(
                            detail=detail, binding=candidate_pin,
                            parent=parent, owner_uid=self.owner)
                        if not _original_plan_matches(
                                parent=parent, generation=identity,
                                journal=record, owner_uid=self.owner):
                            raise RootStageRefused("FOUND_RECOVERY_PLAN_CHANGED")
                    except (RootStageRefused, RuntimeError, OSError, ValueError):
                        raise SharedOperationError("found pristine candidate pin refused") from None
            check_pins()
        try:
            plan = json.loads(sealed_plan)
            found_intent = plan["found_intent"]
            batch = plan["found_batch"]
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise SharedOperationError("found pristine sealed plan unreadable") from exc
        if (not isinstance(plan, dict) or plan.get("page") != "strategies" or
                plan.get("result") != "prepared" or
                plan.get("dependencies") != detail["base"] or
                plan.get("changed_fields") != detail["changed_fields"] or
                not isinstance(found_intent, dict) or
                found_intent.get("config_revision") != detail["base"] or
                found_intent.get("commit_authorized") is not False or
                not isinstance(batch, dict) or
                list(batch) != list(FOUND_NAMES) or
                any(not isinstance(batch[name], dict) for name in FOUND_NAMES)):
            raise SharedOperationError("found pristine sealed plan mismatches journal")
        if not callable(attest) or attest(sealed_plan, prior) is not True:
            raise SharedOperationError("original found pristine Config/P2/runtime refused")
        if old_pin is not None or candidate_pin is not None:
            check_pins()
        if self.read() != record:
            raise SharedOperationError("found pristine journal changed under original locks")
        # Keep the aborted candidate pin as evidence, never as committed owner.
        # Only previous_manifest can identify the terminal RESTORED owner.
        completed = {"schema": SCHEMA, "phase": "restored", "detail": detail}
        if prior is not None:
            completed["previous"] = prior
        if old_pin is not None:
            completed["previous_manifest"] = old_pin
        if candidate_pin is not None:
            completed["manifest"] = candidate_pin
        return self._persist_record(completed)

    def recover_prepared(self, identity: str, attest, *,
                         shared_work_parent: Path | None = None) -> dict:
        """Only PREPARED can be closed without touching runtime/Config/IPFW.

        The journal write precedes the mutating transition; an executor can
        never change kernel/processes until the durable 'activating' fsync
        has returned. The same FD9 is held across witness and closure.
        """
        record = self.read()
        if record is None or record["phase"] != "prepared" or \
           record["detail"]["id"] != identity or "found" in record:
            # The legacy seal-only attestation is NOT proof that three
            # physical sources remained untouched after an interrupted
            # found transaction. Do not grant cold recovery by old rules.
            raise SharedOperationError("prepared-only recovery refused")
        if "running_auto_origin" in record:
            # Generic PREPARED rollback would drop the obligation to restore
            # RUNNING. Only the dedicated original coordinator may close it.
            raise SharedOperationError("RUNNING Auto PREPARED requires dedicated recovery")
        # A first retry has no committed predecessor. A seal alone cannot
        # prove its archived abort and native Config/base/physical state.
        # Keep the same WAL pending until the dedicated recovery qualifies it.
        if "first_retry_archive" in record:
            raise SharedOperationError("first retry prepared recovery requires original archive proof")
        if "manifest" in record or "previous_manifest" in record:
            # The root is a sibling, deliberately outside the original bundle
            # seal. Boot's legacy seal callback cannot authenticate its pin.
            # Recover only the exact previously bound PREPARED record; never
            # authorize activation or downgrade to the old unbound path.
            from shared_apply_seal import WORK
            from neutral_root_stage import (
                verify_prepared_recovery_pin, RootStageRefused,
            )
            parent = WORK if shared_work_parent is None else shared_work_parent
            if not isinstance(parent, Path):
                raise SharedOperationError("original shared-work parent required")
            try:
                verify_prepared_recovery_pin(record=record, parent=parent,
                                             owner_uid=self.owner)
                if not callable(attest) or attest() is not True:
                    raise SharedOperationError("shared candidate attestation refused")
                verify_prepared_recovery_pin(record=record, parent=parent,
                                             owner_uid=self.owner)
            except RootStageRefused:
                raise SharedOperationError("bound prepared recovery pin refused") from None
            if self.read() != record:
                raise SharedOperationError("shared Apply phase changed during recovery")
            # Same original atomic/fsynced operation.json writer. Preserve
            # previous owner AND manifest pin for review; no physical effect.
            restored = dict(record)
            restored["phase"] = "restored"
            if record.get("running_predecessor", {}).get("schema") == 2:
                # This marker was PREPARED-only: no actuator could consume
                # it. Retain the old owner and both seals, not the aborted
                # observation as an active RUNNING or learning permit.
                _validate_running_learning_prepared(record)
                restored.pop("running_predecessor")
            return self._persist_record(restored)
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("shared candidate attestation refused")
        if self.read() != record:
            raise SharedOperationError("shared Apply phase changed during recovery")
        return self.advance("restored", record["detail"])

    def recover_activating_pristine(self, identity: str, previous_id: str, attest) -> dict:
        """Close only a no-mutation crash with an attested previous owner.

        The caller under original root FD9 must prove that native Config,
        installed runtime bytes, all engine processes and scoped IPFW still
        describe the *previous* sealed owner. A replaced/partial runtime or
        an initial legacy owner has no safe automatic recovery here.
        """
        record = self.read()
        if record is None or record["phase"] != "activating" or \
                record["detail"]["id"] != identity or \
                record.get("previous", {}).get("id") != previous_id:
            raise SharedOperationError("pristine activating recovery refused")
        if "manifest" in record or "previous_manifest" in record:
            return self._finish_bound_inert_cold_restore(record, attest)
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("pristine activating attestation refused")
        if self.read() != record:
            raise SharedOperationError("activating journal changed during attestation")
        return self.advance("restored", record["detail"])

    def _finish_cold_pre_save_restore(
        self, phase: str, identity: str, previous_id: str, attest
    ) -> dict:
        """Finish only the attested cold old-Config rollback for this phase.

        Both activating (after a full atomic rename) and activated can have
        an exactly installed new release. All real Config/process/IPFW/tree
        proofs are enforced by the original root-FD9 service before this
        terminal durable write. The seal is checked again inside the CLI.
        """
        record = self.read()
        if record is None or record["phase"] != phase or \
                record["detail"]["id"] != identity or \
                record.get("previous", {}).get("id") != previous_id:
            raise SharedOperationError(phase + " rollback completion refused")
        if "manifest" in record or "previous_manifest" in record:
            return self._finish_bound_inert_cold_restore(record, attest)
        if not callable(attest) or attest() is not True:
            raise SharedOperationError(phase + " rollback attestation refused")
        if self.read() != record:
            raise SharedOperationError(phase + " journal changed during recovery")
        return self.advance("restored", record["detail"])

    def _finish_bound_inert_cold_restore(self, record: dict, attest) -> dict:
        """Existing original cold recovery; never trust legacy seal alone."""
        from neutral_schema3_quiescent_preimage import native_finish_bound_cold_restore
        if record.get("running_predecessor", {}).get("schema") == 2:
            raise SharedOperationError("RUNNING learning cut requires dedicated recovery")
        if self.root != DEFAULT_ROOT or self.owner != 0:
            raise SharedOperationError("bound cold restore requires native original store")
        if not callable(attest) or attest() is not True or self.read() != record:
            raise SharedOperationError("bound cold restore bundle witness refused")
        # The original PHP Config owner retains FD4 through the child WAL
        # fsync. Do not also write restored from this outer CLI process.
        return native_finish_bound_cold_restore(record)

    def finish_activated_restore(self, identity: str, previous_id: str, attest) -> dict:
        return self._finish_cold_pre_save_restore(
            "activated", identity, previous_id, attest
        )

    def finish_activating_installed_restore(
        self, identity: str, previous_id: str, attest
    ) -> dict:
        return self._finish_cold_pre_save_restore(
            "activating", identity, previous_id, attest
        )

    def finish_saved_remove_restore(self, identity: str, previous_id: str, attest,
                                   state: Path = Path("/var/db/zapret2-restyle/extra-resources")) -> dict:
        """Close only a fully attested unchanged-Config Remove cold rollback.

        The ordinary Config-saved transition can ONLY commit the new owner.
        This special transition is not in NEXT, so generic 'record restored'
        cannot turn an ordinary post-save Apply into an old-owner rollback.
        The original root FD9 must first prove the prior sealed runtime,
        kernel and exact saved Config; no Config save or new journal occurs.
        """
        before = self.read()
        if before is None or before["phase"] != "config-saved":
            raise SharedOperationError("no config-saved Remove trial to restore")
        if "manifest" in before or "previous_manifest" in before:
            raise SharedOperationError("bound Remove requires original pinned recovery")
        proof = native_remove_prepared_trial(self.root, state)
        if (proof is None or proof["phase"] != "config-saved" or
                proof["id"] != identity or proof["old"]["id"] != previous_id):
            raise SharedOperationError("foreign or changed saved Remove predecessor")
        old = before.get("previous")
        trial = before["detail"]
        if (not isinstance(old, dict) or trial["id"] != identity or
                old["id"] != previous_id or trial["page"] != "strategies" or
                trial["changed_fields"] or trial["base"] != old["candidate"] or
                trial["candidate"] != old["candidate"] or
                any(old[k] != proof["old"][k] for k in ("id", "page", "candidate"))):
            raise SharedOperationError("saved Remove altered Config or predecessor")
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("saved Remove old runtime not attested")
        if self.read() != before:
            raise SharedOperationError("saved Remove journal changed during rollback")
        restored = dict(before)
        restored["phase"] = "restored"
        return self._persist_record(restored)

    def finish_saved(self, identity: str, attest) -> dict:
        """Close Config-saved only after external FD9 Config/kernel attestation.

        This in-memory transition cannot itself certify a runtime: its caller
        MUST first verify saved Config, no preexisting kernel/proc ownership,
        re-activate the sealed release and successfully commit shared IPFW.
        """
        record = self.read()
        if record is None or record["phase"] != "config-saved" or \
           record["detail"]["id"] != identity:
            raise SharedOperationError("saved-only completion refused")
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("saved candidate attestation refused")
        if self.read() != record:
            raise SharedOperationError("shared Apply changed during saved recovery")
        return self.advance("committed", record["detail"])


    def reviewed_legacy_detail(self) -> dict:
        """Inspect exactly one failed FIRST Voice handoff from Strategies."""
        record = self.read()
        if record is None or record["phase"] != "requires-review" or \
                "manifest" in record or "previous_manifest" in record or \
                "previous" in record or record["detail"]["page"] != "voice":
            raise SharedOperationError("not an initial reviewed Voice handoff")
        return record["detail"]


    def reviewed_native_detail(self) -> dict:
        """Only a failed in-place Strategies auto transition may be reviewed.

        The former journal phase is lost in requires-review, so this does NOT
        assume Config was saved, IPFW committed or an epoch completed.
        Those independent facts must be proved by the original FD9 service.
        """
        record = self.read()
        if record is None or record["phase"] != "requires-review" or \
                "manifest" in record or "previous_manifest" in record:
            raise SharedOperationError("no reviewed native generation")
        current, previous = record["detail"], record.get("previous")
        if (not isinstance(previous, dict) or
                current["page"] != "strategies" or
                current["changed_fields"] != ["hostlist.mode"] or
                current["base"] != previous["candidate"] or
                current["candidate"] == current["base"]):
            raise SharedOperationError("foreign reviewed native operation")
        return current

    def finish_reviewed_native(self, identity: str, attest) -> dict:
        """Finish only an independently proved existing live generation.

        No generic requires-review transition is added to NEXT. The callback
        must re-attest original FD9, the saved Config, committed IPFW and a
        complete real pretraffic/epoch/engine receipt before journal write.
        """
        detail = self.reviewed_native_detail()
        before = self.read()
        if detail["id"] != identity:
            raise SharedOperationError("reviewed native operation ID differs")
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("reviewed native generation not attested")
        if self.read() != before:
            raise SharedOperationError("reviewed native operation changed")
        result = dict(before)
        result["phase"] = "committed"
        return self._persist_record(result)

    def finish_reviewed_legacy(self, identity: str, attest) -> dict:
        """Terminalize only a fully attested old Strategies runtime.

        The FD9 service checks the saved Config, old root-owned release,
        scoped kernel rules/tables, exact engine PID and live supervisor
        both before and after reattaching its monitor.
        """
        detail = self.reviewed_legacy_detail()
        before = self.read()
        if detail["id"] != identity:
            raise SharedOperationError("reviewed Voice operation ID differs")
        if not callable(attest) or attest() is not True:
            raise SharedOperationError("reviewed legacy attestation refused")
        if self.read() != before:
            raise SharedOperationError("reviewed legacy record changed")
        return self._persist_record({"schema": SCHEMA, "phase": "restored",
                                     "detail": detail})

    def advisory(self) -> dict:
        record = self.read()
        if record is not None and "managed_learning_terminal" in record:
            return {"state": "blocked", "reason": "managed-learning-owner-pair-required",
                    "phase": record["phase"], "safe_to_mutate": False}
        if record is None or record["phase"] in TERMINAL:
            return {"state": "clear", "safe_to_mutate": True}
        return {
            "state": "blocked", "reason": "shared-apply-pending",
            "phase": record["phase"], "safe_to_mutate": False,
        }


def _remove_trial_binding(resource: dict, trial: dict, *, bound: bool,
                          manifest: dict | None = None, native: bool = False) -> dict | None:
    """Check correlation, not physical authority; legacy unbound history remains readable."""
    from extra_resources_transaction import _validate_native_owner, _validate_trial_binding
    old = _validate_native_owner(resource.get("native_owner"))
    if "trial_binding" not in resource:
        if bound:
            raise SharedOperationError("bound Remove trial requires exact resource binding")
        return None
    binding = _validate_trial_binding(resource["trial_binding"], old)
    if (binding["owner"] != {key: trial[key] for key in ("id", "page", "candidate")} or
            (manifest is not None and manifest["seal_sha256"] != binding["seal_sha256"]) or
            (native and _native_remove_seal_digest(trial["id"]) != binding["seal_sha256"])):
        raise SharedOperationError("foreign native Remove trial binding")
    return binding


def native_remove_prepared_trial(root: Path = DEFAULT_ROOT,
                                 state: Path = Path("/var/db/zapret2-restyle/extra-resources")) -> dict | None:
    """Bind exact old owner for Remove's pre-save cold rollback phases.

    The existing resource journal MUST own the unchanged trial. This only
    authorizes inspection of PREPARED/ACTIVATING/ACTIVATED; the original
    root-FD9 service and common Apply recovery perform all native release,
    process, IPFW and phase-specific verification before any mutation.
    Returning None for other phases never authorizes generic Stop.
    """
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (
        _load_journal, _safe_state, _validate_native_owner,
    )
    _safe_state(state)
    resource = _load_journal(state / "transaction")
    if (resource.get("mode") != "remove" or
            resource.get("phase") != "restarting" or
            not resource.get("previous") or resource.get("incoming") != {}):
        raise SharedOperationError("no quarantined Remove recovery journal")
    owner = _validate_native_owner(resource.get("native_owner"))
    record = SharedApplyOperation(root).read()
    if record is None:
        raise SharedOperationError("native common journal absent during Remove")
    if record["phase"] not in ("prepared", "activating", "activated", "config-saved"):
        return None
    trial = record["detail"]
    previous = record.get("previous")
    if (not isinstance(previous, dict) or
            any(previous[k] != owner[k] for k in ("id", "page", "candidate")) or
            trial["page"] != "strategies" or trial["changed_fields"] or
            trial["id"] == owner["id"] or
            trial["base"] != owner["candidate"] or
            trial["candidate"] != owner["candidate"]):
        raise SharedOperationError("foreign or changed native Remove pre-save owner")
    _remove_trial_binding(resource, trial, bound="previous_manifest" in record,
                          manifest=record.get("manifest"), native=root == DEFAULT_ROOT)
    return {"id": trial["id"], "phase": record["phase"], "old": owner}


def native_remove_trial_context(root: Path = DEFAULT_ROOT,
                                state: Path = Path("/var/db/zapret2-restyle/extra-resources")) -> dict:
    """Attest exact old owner still committed before a fresh trial starts.

    The resource journal is already in its durable restarting phase after
    quarantine, and the sole shared journal still owns the saved previous
    native common release. No new resource/XML interpreter or second WAL.
    """
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (
        _load_journal, _safe_state, _validate_native_owner,
    )
    _safe_state(state)
    resource = _load_journal(state / "transaction")
    if (resource.get("mode") != "remove" or
            resource.get("phase") != "restarting" or
            not resource.get("previous") or resource.get("incoming") != {}):
        raise SharedOperationError("no prepared, quarantined native Remove trial")
    old = _validate_native_owner(resource.get("native_owner"))
    if "trial_binding" in resource:
        raise SharedOperationError("native Remove trial already bound; recover before retry")
    record = SharedApplyOperation(root).read()
    current = committed_owner(record) if record and record["phase"] in TERMINAL else None
    if current is None or any(current[k] != old[k] for k in ("id", "page", "candidate")):
        raise SharedOperationError("saved previous common owner changed before trial")
    return old


def native_remove_rollback_pair(root: Path = DEFAULT_ROOT,
                                state: Path = Path("/var/db/zapret2-restyle/extra-resources")) -> dict:
    """Require the original durable resource witness and exact Apply journal.

    Return only an unchanged Config common trial or the still-original old
    owner. No PID/argument guessing and no interpretation of user strategy.
    """
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (
        _load_journal, _safe_state, _validate_native_owner,
    )

    _safe_state(state)
    resource = _load_journal(state / "transaction")
    if (resource.get("mode") != "remove" or not resource.get("previous") or
            resource.get("incoming") != {} or resource.get("phase") == "committing"):

        raise SharedOperationError("no pending Remove resource transaction")
    owner = _validate_native_owner(resource.get("native_owner"))
    record = SharedApplyOperation(root).read()
    current = committed_owner(record) if record and record["phase"] in TERMINAL else None
    if current and all(current[key] == owner[key] for key in ("id", "page", "candidate")):
        return {"state": "old", "old": owner, "trial": None}
    if record is None or record["phase"] != "committed" or "previous" not in record:
        raise SharedOperationError("Remove common owner is incomplete")
    old, trial = record["previous"], record["detail"]
    if (any(old[key] != owner[key] for key in ("id", "page", "candidate")) or
            trial["page"] != "strategies" or trial["changed_fields"] or
            trial["base"] != old["candidate"] or
            trial["candidate"] != old["candidate"]):
        raise SharedOperationError("Remove common predecessor or unchanged Config mismatch")
    if resource["phase"] not in ("restarting", "completed"):
        raise SharedOperationError("resource transaction did not reach native trial")
    _remove_trial_binding(resource, trial, bound="previous_manifest" in record,
                          manifest=record.get("manifest"), native=root == DEFAULT_ROOT)
    return {"state": "trial", "old": owner, "trial": trial["id"]}


def native_remove_start_pair() -> dict:
    """Final native rollback Start gate, never an alternative physical owner.

    A bound trial must already have been restored by the original joined
    recovery. For a selected resource rollback, all original inodes must
    be live before the shell may enter the existing Start actuator.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
        raise SharedOperationError("original native Remove Start owner required")
    require_lifecycle_lock()
    proof = native_remove_rollback_pair()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (
        _load_journal, _safe_state, attest_remove_rollback_resources)
    state = Path("/var/db/zapret2-restyle/extra-resources")
    runtime = Path("/usr/local/etc/zapret2")
    _safe_state(state)
    resource = _load_journal(state / "transaction")
    if type(record) is not dict:
        raise SharedOperationError("original Remove Start WAL absent")
    if proof["state"] == "trial" and (
            "manifest" in record or "previous_manifest" in record):
        raise SharedOperationError("bound Remove trial must restore WAL before Start")
    if "trial_binding" in resource:
        restored = attest_remove_rollback_resources(runtime, state, restored=True)
        if restored["owner"] != proof["old"] or restored["journal"] != resource:
            raise SharedOperationError("original Remove Start resource changed")
        if "restored_remove_sha256" in record:
            witness = native_attest_inert_remove_rollback(record, restored=True)
            if witness["resource"] != restored:
                raise SharedOperationError("original Remove Start provenance changed")
        if attest_remove_rollback_resources(runtime, state, restored=True) != restored:
            raise SharedOperationError("original Remove Start inode witness raced")
    if store.read() != record or native_remove_rollback_pair() != proof or \
            _load_journal(state / "transaction") != resource:
        raise SharedOperationError("original Remove Start owner changed")
    return proof


def _native_remove_seal_digest(operation: str) -> str:
    """Digest the original verified seal in its canonical publication format."""
    from shared_apply_seal import SEAL, WORK, verify_seal
    from auto_detect_owner import _secure_bytes
    work = WORK / operation
    seal = verify_seal(work, owner=0)
    raw = _secure_bytes(work / SEAL, 1024, 0)
    if (raw != (json.dumps(seal, sort_keys=True, separators=(",", ":")) + "\n").encode() or
            verify_seal(work, owner=0) != seal):
        raise SharedOperationError("native Remove seal identity changed")
    return hashlib.sha256(raw).hexdigest()


def native_pin_remove_trial(operation: str) -> None:
    """Private original FD9 resource correlation before ANY common PREPARED."""
    from voice_ipfw_adapter import require_lifecycle_lock
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1"):
        raise SharedOperationError("original native Remove trial binding required")
    require_lifecycle_lock()
    owner = native_remove_trial_context()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (operation == owner["id"] or before is None or
            native_committed_owner_witness() != owner or
            operation in (before["detail"]["id"], (before.get("previous") or {}).get("id"))):
        raise SharedOperationError("native Remove trial reused generation")
    from extra_resources_transaction import pin_remove_trial
    detail = {"id": operation, "page": "strategies", "base": owner["candidate"],
              "candidate": owner["candidate"], "changed_fields": []}
    digest = _native_remove_seal_digest(operation)
    def attest():
        require_lifecycle_lock()
        return (store.read() == before and
                bool(_qualified_config(_native_preflight(operation, "strategies"), detail, True)) and
                _native_remove_seal_digest(operation) == digest and store.read() == before)
    pin_remove_trial(Path("/usr/local/etc/zapret2"),
                     Path("/var/db/zapret2-restyle/extra-resources"), owner=owner,
                     binding={"owner": {key: detail[key] for key in ("id", "page", "candidate")},
                              "seal_sha256": digest}, attest=attest)


def native_attest_auto_remove_prepared(record: dict) -> dict:
    return native_attest_auto_remove_pending(record, phase="prepared")


def native_attest_auto_remove_pending(record: dict, *, phase: str) -> dict:
    """Read-only schema2 resource witness for the in-flight original Auto Remove coordinator.

    Never authorizes Start, selects rollback, or advances either journal.
    Only the explicit private Remove coordinator may consume this witness.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1"):
        raise SharedOperationError("original Auto Remove PREPARED owner required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or store.read() != record or
            set(record) - {"manifest"} != {
                "schema", "phase", "detail", "previous", "previous_manifest"} or
            phase not in ("prepared", "activating", "activated", "epoch-finalizing", "committed") or
            record["phase"] != phase or
            (phase != "prepared" and "manifest" not in record) or
            record["previous_manifest"]["schema"] != 2 or
            ("manifest" in record and record["manifest"]["schema"] != 2) or
            record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
            record["detail"]["base"] != record["detail"]["candidate"] or
            record["detail"]["changed_fields"] != [] or
            record["previous"]["candidate"] != record["detail"]["base"]):
        raise SharedOperationError("original Auto Remove PREPARED scope refused")
    _validate_record(record)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_quarantined_remove_trial
    old = {key: record["previous"][key] for key in ("id", "page", "candidate")}

    def observe():
        require_lifecycle_lock()
        witness = attest_quarantined_remove_trial(
            Path("/usr/local/etc/zapret2"), Path("/var/db/zapret2-restyle/extra-resources"))
        # The existing pre-save selector deliberately excludes Auto's
        # epoch-finalizing and committed phases. Do not broaden its
        # rollback authority: here only attest the resource journal and
        # exact unchanged lineage, independently of any recovery choice.
        if (witness["owner"] != old or
                (phase in ("prepared", "activating", "activated") and
                 native_remove_prepared_trial() != {
                    "id": record["detail"]["id"], "phase": phase, "old": old}) or
                store.read() != record):
            raise SharedOperationError("Auto Remove PREPARED resource lineage changed")
        _remove_trial_binding(witness["journal"], record["detail"], bound=True,
                              manifest=record.get("manifest"), native=True)
        return witness

    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("Auto Remove PREPARED resource witness raced")
    return first


def native_attest_auto_remove_rollback(record: dict, *, committed_stop: bool = False,
                                       restore_checkpoint: bool = False, _unbound: bool = False) -> dict:
    """Exact bound Auto resource rollback evidence, not a physical permit.

    The resource owner must have durably selected rollback. Preserve the
    original trial pin and inode proof even after common WAL restoration.
    This narrow gate does not select a successor or authorize Start.
    Only the dedicated committed Stop scope may admit its existing transient
    stop_cleanup marker. The private restore checkpoint has a separate
    nonterminal scope; the pristine rollback default is unchanged.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(committed_stop) is not bool or type(restore_checkpoint) is not bool or
            type(_unbound) is not bool or (_unbound and (committed_stop or restore_checkpoint)) or
            (committed_stop and restore_checkpoint) or
            not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
        raise SharedOperationError("original Auto Remove rollback owner required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    optional = ({"stop_cleanup"} if committed_stop else
                {"auto_remove_restore"} if restore_checkpoint else set())
    phases = (("committed",) if committed_stop else AUTO_REMOVE_RESTORE_PHASES
              if restore_checkpoint else ("prepared", "activating", "restored"))
    keys = {"schema","phase","detail","previous","previous_manifest"}
    if not _unbound:
        keys.add("manifest")
    if (type(record) is not dict or store.read() != record or
            set(record) - optional != keys or
            record["phase"] not in phases or (_unbound and record["phase"] not in ("prepared","restored")) or
            (not _unbound and record["manifest"]["schema"] != 2) or record["previous_manifest"]["schema"] != 2 or
            record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
            record["detail"]["changed_fields"] != [] or
            record["detail"]["base"] != record["detail"]["candidate"] or
            record["previous"]["candidate"] != record["detail"]["base"]):
        raise SharedOperationError("original Auto Remove pristine rollback scope refused")
    _validate_record(record)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_remove_rollback_resources
    old = {key: record["previous"][key] for key in ("id", "page", "candidate")}

    def observe():
        require_lifecycle_lock()
        runtime = Path("/usr/local/etc/zapret2")
        state = Path("/var/db/zapret2-restyle/extra-resources")
        if _unbound and record["phase"]=="restored":
            from extra_resources_transaction import _load_journal
            journal = _load_journal(state/"transaction")
            if "auto_remove_early_base" in journal and "auto_remove_cold_successor" in journal:
                if journal["auto_remove_early_base"]["record"]!=record:
                    raise SharedOperationError("Auto Remove early pristine base changed")
                witness = attest_remove_rollback_resources(runtime,state,restored=True)
            else:
                witness = attest_remove_rollback_resources(runtime,state)
        else:
            witness = attest_remove_rollback_resources(runtime,state)
        if (witness["owner"] != old or
                witness["journal"].get("phase") != "restarting" or
                witness["journal"].get("rollback_intent") is not True or
                store.read() != record):
            raise SharedOperationError("Auto Remove rollback lineage changed")
        _remove_trial_binding(witness["journal"], record["detail"], bound=True,
                              manifest=record.get("manifest"), native=True)
        return witness

    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("Auto Remove rollback witness raced")
    return first




def _auto_remove_resource_scope_sha256(record: dict, resource: dict) -> str:
    """Stable correlation only, never present a pending record as an owner."""
    wal = {k: v for k, v in record.items() if k != "stop_cleanup"}
    if record["phase"] in AUTO_REMOVE_RESTORE_PHASES:
        _validate_record(record)
        wal.pop("auto_remove_restore")
        wal["phase"] = "committed"
    elif record["phase"] != "committed":
        raise SharedOperationError("Auto Remove resource correlation scope refused")
    # Only the durable tree-restored phase allows reverse inode renames.
    # This normalizes the LOCATION component of an already independently
    # attested original-inode witness, not a byte-only resource inventory.
    # The original journal, Git HEAD, bytes, inodes and upstream stay pinned.
    if record["phase"] == AUTO_REMOVE_TREE_RESTORED:
        locations = resource.get("locations")
        previous = resource.get("journal", {}).get("previous")
        if (type(locations) is not dict or type(previous) is not dict or
                not previous or set(locations) != set(previous) or
                any(value not in ("live","quarantine") for value in locations.values())):
            raise SharedOperationError("Auto Remove restored resource location refused")
        resource = {**resource, "locations":{name:"quarantine" for name in previous}}
    identity = {"wal": wal, "resource": resource}
    return hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":"),
        ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()


def native_auto_remove_stop_scope(operation: str, *, retired: bool = False) -> str:
    """Private Remove Stop correlation, never a second physical or P1 owner."""
    import contextlib
    import io
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(retired) is not bool):
        raise SharedOperationError("Auto Remove Stop scope refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("detail", {}).get("id") != operation or
            record.get("phase") != "committed" or
            (retired and "stop_cleanup" in record)):
        raise SharedOperationError("Auto Remove Stop owner refused")
    resource = native_attest_auto_remove_rollback(record, committed_stop=True)
    if set(resource["locations"].values()) != {"quarantine"}:
        raise SharedOperationError("Auto Remove Stop original quarantine required")
    if retired:
        from auto_detect_minute import native_retired_ready
        from neutral_schema3_quiescent_preimage import (
            _zero_processes, CHILD_PID, MONITOR_PID, DAEMON_PID)
        native_bound_terminal_stop_noop(operation)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            rc = native_retired_ready()
        if rc != 0 or output.getvalue().splitlines() != ["auto-detect-retire=ready"]:
            raise SharedOperationError("Auto Remove Stop retirement incomplete")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
    if (store.read() != record or native_attest_auto_remove_rollback(
            record, committed_stop=True) != resource or store.read() != record):
        raise SharedOperationError("Auto Remove Stop witness changed")
    # The original Stop alone may write and clear its existing cleanup marker.
    # All other common and resource fields must remain identical end to end.
    return _auto_remove_resource_scope_sha256(record, resource)



def native_auto_remove_retired_restore_preimage(operation: str) -> dict:
    """Read-only preimage for a future original resource rollback transition.

    Do not copy the sealed old tree over acknowledged learning postimages.
    Prove both archived epochs and the exact projected old tree before any
    physical restoration. No Config save, epoch disposal, or rename here.
    """
    from auto_detect_learning_gc import qualified_completed_learning
    from auto_detect_origin_map import verify_learning_start_successor
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _retired_ready_digest, _verify_retired_history,
        _verify_idle_producer, _reject_cold_recovery_residue)
    from neutral_schema3_saved_wan_preimage import _native_call, _PHP, _CONFIG
    from shared_apply_seal import WORK, _project_retired_remove_predecessor
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    token = native_auto_remove_stop_scope(operation, retired=True)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "committed" or
            record.get("detail", {}).get("id") != operation or "stop_cleanup" in record):
        raise SharedOperationError("Auto Remove retired restore owner refused")
    prior, detail = record["previous"], record["detail"]
    old, trial = WORK / prior["id"], WORK / operation

    def observe():
        require_lifecycle_lock()
        if store.read() != record or native_auto_remove_stop_scope(operation) != token:
            raise SharedOperationError("Auto Remove retired restore scope changed")
        # No P2a held while native PHP reads its original saved Config.
        config = _native_call((_PHP, _CONFIG, "saved", operation, "strategies"))
        if (config.count(b"\n") != 1 or not config.endswith(b"\n") or
                json.loads(config) != {"result":"committed", "snapshot":detail["candidate"],
                                       "enabled":"1"}):
            raise SharedOperationError("Auto Remove retired restore Config changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        verify_learning_start_successor(old, trial, detail["candidate"])
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        name = COMMON_ACTIVE.name
        if any(p.name.startswith((f".{name}.stage.", f".{name}.old.",
                                  f"{name}.rollback-old."))
               for p in COMMON_ACTIVE.parent.iterdir()):
            raise SharedOperationError("Auto Remove retired restore atomic residue")
        tree = _native_bound_terminal_acked_tree(operation, detail["candidate"],
                                                 trial, COMMON_ACTIVE, 0)
        old_hash, projected, postimages = _project_retired_remove_predecessor(
            old, trial, COMMON_ACTIVE, tree, owner=0)
        queue, receipts = _original_epoch_queue()
        with queue.exclusive(existing_only=True):
            old_ready = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
            trial_ready = _retired_ready_digest(EPOCH_ROOT, operation, 0)
            _verify_retired_history(record, queue, receipts, old_ready)
            qualified_completed_learning(receipts, queue, operation,
                expected_candidate=detail["candidate"], expected_ready_sha256=trial_ready)
            idle = _verify_idle_producer(queue, receipts)
        if (store.read() != record or native_auto_remove_stop_scope(operation, retired=True) != token or
                _project_retired_remove_predecessor(old, trial, COMMON_ACTIVE, tree, owner=0) !=
                (old_hash, projected, postimages)):
            raise SharedOperationError("Auto Remove retired restore evidence raced")
        return {"operation_id":operation, "previous_id":prior["id"],
                "candidate_sha256":detail["candidate"], "resource_scope_sha256":token,
                "previous_tree_sha256":old_hash, "trial_tree_sha256":tree,
                "restored_tree_sha256":projected, "managed_postimages":postimages,
                "previous_ready_sha256":old_ready, "trial_ready_sha256":trial_ready,
                "idle_producer":idle}

    first = observe()
    if observe() != first:
        raise SharedOperationError("Auto Remove retired restore preimage changed")
    return first



def native_read_auto_remove_restore_checkpoint(operation: str, *, allow_tree_restored: bool = False) -> dict:
    """Read the actual pending WAL and original resource correlation only.

    The future physical rollback must independently attest Config, both
    archives, full tree/rename topology, managed postimages and original
    idle producer under the borrowed original locks. This is NOT admission.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(allow_tree_restored) is not bool):
        raise SharedOperationError("Auto Remove restore checkpoint identity refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    phases = AUTO_REMOVE_RESTORE_PHASES if allow_tree_restored else (AUTO_REMOVE_RESTORING,)
    if (type(record) is not dict or record.get("phase") not in phases or
            record.get("detail", {}).get("id") != operation):
        raise SharedOperationError("Auto Remove restore checkpoint required")
    _validate_record(record)
    resource = native_attest_auto_remove_rollback(record, restore_checkpoint=True)
    if ((record["phase"] == AUTO_REMOVE_RESTORING and
            set(resource["locations"].values()) != {"quarantine"}) or
            _auto_remove_resource_scope_sha256(record, resource) !=
            record["auto_remove_restore"]["resource_scope_sha256"] or
            store.read() != record):
        raise SharedOperationError("Auto Remove restore checkpoint resource changed")
    return record



def _native_finish_auto_remove_tree_restore_locked(record: dict, *, config_fd: int,
                                                   queue_fd: int, attest) -> dict:
    """Durably permit original reverse inode return, NOT Start or RESTORED.

    Called only by the original Config/P2a/target-held recovery coordinator
    after actual installed-tree fsync, full historical ACK/Found and FD census.
    The existing common WAL is the single writer and keeps both epochs pinned.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK, _attest_retired_remove_restore_layout
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(record) is not dict or record.get("phase") != AUTO_REMOVE_RESTORING or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3 or not callable(attest)):
        raise SharedOperationError("Auto Remove tree completion scope refused")
    operation = record["detail"]["id"]
    store = SharedApplyOperation(owner=0)
    old, trial = WORK / record["previous"]["id"], WORK / operation

    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
        if (native_read_auto_remove_restore_checkpoint(operation) != record or
                attest() is not True):
            raise SharedOperationError("Auto Remove tree completion proof refused")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        if (_attest_retired_remove_restore_layout(record, old, trial, COMMON_ACTIVE,
                                                 owner=0) != "installed" or
                native_read_auto_remove_restore_checkpoint(operation) != record):
            raise SharedOperationError("Auto Remove tree completion layout refused")
        assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)

    observe()
    observe()
    result = {**record, "phase":AUTO_REMOVE_TREE_RESTORED}
    _validate_record(result)
    if store.read() != record or store._persist_record(result) != result:
        raise SharedOperationError("Auto Remove tree completion write uncertain")
    if (native_read_auto_remove_restore_checkpoint(operation, allow_tree_restored=True) != result or
            _attest_retired_remove_restore_layout(result, old, trial, COMMON_ACTIVE,
                                                 owner=0) != "installed"):
        raise SharedOperationError("Auto Remove tree completion readback uncertain")
    assert_inherited_config_fd(config_fd, CONFIG_PATH, owner_uid=None)
    require_lifecycle_lock()
    return result


def native_begin_auto_remove_retired_restore(operation: str) -> dict:
    """One original WAL fsync before any retired Remove physical rollback.

    No caller-supplied digest/receipt, new Config writer, queue or rename.
    A repeated begin never rewrites intent. Recovery reads the actual
    pending checkpoint separately. No production dispatcher selects it yet.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if type(operation) is not str or not OP_ID.fullmatch(operation):
        raise SharedOperationError("Auto Remove retired restore identity refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "committed" or
            before.get("detail", {}).get("id") != operation or "stop_cleanup" in before):
        raise SharedOperationError("Auto Remove retired restore committed trial required")
    resource = native_attest_auto_remove_rollback(before, committed_stop=True)
    if set(resource["locations"].values()) != {"quarantine"}:
        raise SharedOperationError("Auto Remove retired restore original quarantine required")
    token = _auto_remove_resource_scope_sha256(before, resource)
    # This read-only native coordinator qualifies real Stop/ACK/Found,
    # saved Config, both historical epochs, original backup and all files.
    preimage = native_auto_remove_retired_restore_preimage(operation)
    if (type(preimage) is not dict or preimage.get("resource_scope_sha256") != token or
            store.read() != before or
            native_attest_auto_remove_rollback(before, committed_stop=True) != resource or
            store.read() != before):
        raise SharedOperationError("Auto Remove retired restore preimage changed")
    marker = json.loads(json.dumps(preimage, sort_keys=True, ensure_ascii=True,
                                  allow_nan=False))
    if "schema" in marker:
        raise SharedOperationError("Auto Remove retired restore unexpected preimage schema")
    marker["schema"] = 1
    pending = {**before, "phase": AUTO_REMOVE_RESTORING, "auto_remove_restore": marker}
    _validate_record(pending)
    require_lifecycle_lock()
    if (store.read() != before or
            native_attest_auto_remove_rollback(before, committed_stop=True) != resource or
            store.read() != before):
        raise SharedOperationError("Auto Remove retired restore prewrite race")
    if store._persist_record(pending) != pending:
        raise SharedOperationError("Auto Remove retired restore write outcome uncertain")
    if native_read_auto_remove_restore_checkpoint(operation) != pending:
        raise SharedOperationError("Auto Remove retired restore readback changed")
    return pending


def native_attest_inert_remove_pending(record: dict) -> str:
    """Read-only correlation of the exact bound pending trial and quarantine.

    Used across the original FD9/P2a/FD4 promotion. The digest covers the
    existing resource journal and exact upstream set, not just Config.
    No phase transition, physical permit, new writer or alternate lock.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1"):
        raise SharedOperationError("original native STOPPED Remove owner required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or store.read() != record or
            record.get("phase") not in ("prepared", "activating", "activated", "config-saved") or
            record.get("manifest", {}).get("schema") != 1 or
            record.get("previous_manifest", {}).get("schema") != 1 or
            record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
            record["detail"]["base"] != record["detail"]["candidate"] or
            record["detail"]["changed_fields"] != [] or
            record["previous"]["candidate"] != record["detail"]["base"] or
            {"found", "failure", "running_predecessor", "stop_force", "stop_cleanup"} & record.keys()):
        raise SharedOperationError("original bound inert Remove trial required")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_quarantined_remove_trial
    def observe():
        resource = attest_quarantined_remove_trial(
            Path("/usr/local/etc/zapret2"), Path("/var/db/zapret2-restyle/extra-resources"))
        old = {key:record["previous"][key] for key in ("id", "page", "candidate")}
        proof = native_remove_prepared_trial()
        if (resource["owner"] != old or
                proof != {"id":record["detail"]["id"], "phase":record["phase"], "old":old} or
                store.read() != record):
            raise SharedOperationError("original STOPPED Remove resource lineage changed")
        binding = _remove_trial_binding(resource["journal"], record["detail"], bound=True,
                                        manifest=record["manifest"], native=True)
        if binding is None:
            raise SharedOperationError("original STOPPED Remove trial unbound")
        return resource
    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("original STOPPED Remove resource witness raced")
    digest = hashlib.sha256(json.dumps(first, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
    marker = record.get("stopped_predecessor")
    if marker is not None and marker.get("remove_trial_sha256") != digest:
        raise SharedOperationError("original STOPPED Remove durable witness changed")
    return digest


def native_attest_inert_remove_rollback(record: dict, *, restored: bool = False) -> dict:
    """Private read-only rollback witness, never a forward activation permit.

    The original resource rollback intent must already be durable. The
    pinned old/new lineage survives both pending and committed common WAL
    phases. A partially returned inode set is legal only on this route.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            type(restored) is not bool):
        raise SharedOperationError("original native Remove rollback owner required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or store.read() != record or
            record.get("phase") not in ("prepared", "activating", "activated", "config-saved",
                                        "committed", "restored") or
            record.get("previous_manifest", {}).get("schema") != 1 or
            ("manifest" in record and record["manifest"].get("schema") != 1) or
            ("manifest" not in record and record["phase"] not in ("prepared", "restored")) or
            record["detail"]["page"] != "strategies" or record["previous"]["page"] != "strategies" or
            record["detail"]["base"] != record["detail"]["candidate"] or
            record["detail"]["changed_fields"] != [] or
            record["previous"]["candidate"] != record["detail"]["base"] or
            {"found", "failure", "running_predecessor", "stop_force", "stop_cleanup"} & record.keys()):
        raise SharedOperationError("original inert Remove rollback lineage required")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_remove_rollback_resources
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK

    def observe():
        require_lifecycle_lock()
        resource = attest_remove_rollback_resources(
            Path("/usr/local/etc/zapret2"), Path("/var/db/zapret2-restyle/extra-resources"),
            restored=restored)
        old = {key:record["previous"][key] for key in ("id", "page", "candidate")}
        if resource["owner"] != old or store.read() != record:
            raise SharedOperationError("original Remove rollback predecessor changed")
        _remove_trial_binding(resource["journal"], record["detail"], bound=True,
                              manifest=record.get("manifest"), native=True)
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        # Compare the same original resource pin despite the durable
        # rollback bit and reverse renames; locations are separately proven.
        original = {"owner":resource["owner"], "upstream":resource["upstream"],
                    "journal":{k:v for k,v in resource["journal"].items() if k != "rollback_intent"}}
        digest = hashlib.sha256(json.dumps(original, sort_keys=True, separators=(",", ":"),
                                ensure_ascii=True, allow_nan=False).encode("ascii")).hexdigest()
        marker = record.get("stopped_predecessor")
        if ((marker is not None and marker.get("remove_trial_sha256") != digest) or
                ("restored_remove_sha256" in record and record["restored_remove_sha256"] != digest)):
            raise SharedOperationError("original Remove rollback durable pin changed")
        if store.read() != record:
            raise SharedOperationError("original Remove rollback WAL changed")
        return {"resource":resource, "sha256":digest}
    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("original Remove rollback witness raced")
    return first


def native_verify_remove_committed_binding(operation: str, seal_sha256: str) -> None:
    """Read-only forward recovery admission; no Start or cleanup authority."""
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(seal_sha256) is not str or not DIGEST.fullmatch(seal_sha256)):
        raise SharedOperationError("original native committed Remove binding required")
    require_lifecycle_lock()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import _load_journal, _validate_native_owner
    work = Path("/var/db/zapret2-restyle/extra-resources/transaction")
    if work.is_symlink() or not work.is_dir():
        raise SharedOperationError("committed Remove journal unavailable")
    resource = _load_journal(work)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (resource.get("mode") != "remove" or resource.get("phase") != "committing" or
            resource.get("incoming") or not resource.get("previous") or
            type(record) is not dict or record.get("phase") != "committed" or
            record["detail"]["id"] != operation or
            {"failure", "stop_force", "stop_cleanup"} & record.keys()):
        raise SharedOperationError("committed Remove original owner required")
    old, trial = record.get("previous"), record["detail"]
    if (type(old) is not dict or
            {k:old[k] for k in ("id", "page", "candidate")} != _validate_native_owner(resource.get("native_owner")) or
            {k:trial[k] for k in ("id", "page", "candidate")} != _validate_native_owner(resource.get("new_native_owner")) or
            trial["base"] != old["candidate"] or trial["candidate"] != old["candidate"] or
            trial["changed_fields"] or trial["page"] != "strategies"):
        raise SharedOperationError("committed Remove original lineage mismatch")
    binding = _remove_trial_binding(resource, trial, bound=True,
                                    manifest=record.get("manifest"), native=True)
    if (binding["seal_sha256"] != seal_sha256 or store.read() != record or
            _load_journal(work) != resource):
        raise SharedOperationError("committed Remove original binding changed")


def _restored_inert_shape(record: dict | None) -> bool:
    """Structural scope usable by the original validator without recursion."""
    if type(record) is not dict or record.get("phase") != "restored":
        return False
    try:
        if set(record) - {"failure", "restored_remove_sha256"} != {"schema", "phase", "detail", "previous",
                                        "manifest", "previous_manifest"}:
            return False
        failed, prior = record["detail"], record["previous"]
        if "restored_remove_sha256" in record and (
                type(record["restored_remove_sha256"]) is not str or
                not DIGEST.fullmatch(record["restored_remove_sha256"]) or
                failed["page"] != "strategies" or prior["page"] != "strategies" or
                failed["base"] != failed["candidate"] or failed["changed_fields"] != []):
            return False
        # A pristine RUNNING List→Auto abort retains the uninstalled
        # schema2 candidate as evidence, not as the selected owner. Its
        # original schema1 predecessor must remain eligible for the same
        # Start/Stop preflight. Actual absence of a cut is verified below.
        learning_abort = (record["manifest"]["schema"] == 2 and
            "restored_remove_sha256" not in record and
            failed["page"] == prior["page"] == "strategies" and
            failed["changed_fields"] == ["hostlist.mode"] and
            failed["base"] != failed["candidate"])
        return ((record["manifest"]["schema"] == 1 or learning_abort) and
                record["previous_manifest"]["schema"] == 1 and
                _running_bound_page_scope(record) and
                failed["base"] == prior["candidate"] and
                ((failed["base"] == failed["candidate"]) ==
                 (failed["changed_fields"] == [])) and
                failed["id"] != prior["id"])
    except (KeyError, ValueError, TypeError, RuntimeError, AttributeError):
        return False


def restored_inert_owner(record: dict | None) -> bool:
    """Only a restored pinned All/List predecessor, not a permit."""
    if not _restored_inert_shape(record):
        return False
    try:
        _validate_record(record)
        return True
    except (KeyError, ValueError, TypeError, RuntimeError, AttributeError):
        return False


def _bound_inert_failure_scope(record: dict | None) -> bool:
    """Only late failure on the selected schema1 ordinary owner."""
    if type(record) is not dict or record.get("phase") not in ("committed", "restored"):
        return False
    if record["phase"] == "restored" and not restored_inert_owner(record):
        return False
    owner, pin = committed_owner(record), committed_manifest(record)
    return (type(owner) is dict and owner["page"] in ("voice", "strategies") and
            type(pin) is dict and pin["schema"] == 1 and
            not ({"found", "stop_force", "stop_cleanup"} & record.keys()))


def _attest_restored_inert_layout(record: dict) -> tuple:
    """Original locked attestation, no new authority."""
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    return _observe_restored_inert_layout(record)

def _observe_restored_inert_layout(record: dict) -> tuple:
    """Read the exact aborted generation artifacts, never discard evidence."""
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _cold_recovery_trees, _present, _reject_cold_recovery_residue)
    from auto_detect_minute import inspect_inert_release
    from shared_apply_seal import WORK, verify_seal
    from voice_live_inspect import COMMON_ACTIVE

    if not restored_inert_owner(record):
        raise SharedOperationError("restored inert owner required")
    old, new = record["previous"], record["detail"]
    hashes, modes = [], []
    remove = "restored_remove_sha256" in record
    learning_abort = record["manifest"]["schema"] == 2
    for detail, pin in ((old, record["previous_manifest"]), (new, record["manifest"])):
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=pin, parent=WORK, owner_uid=0))
        work = WORK / detail["id"]
        if (type(root["service"]["enabled"]) is not bool or
                _present(EPOCH_ROOT / detail["id"])):
            raise SharedOperationError("restored inert sealed owner changed")
        if learning_abort and detail == new:
            from auto_detect_origin_map import verify_learning_promotion
            if root["service"]["target_mode"] != "auto":
                raise SharedOperationError("restored learning abort candidate changed")
            verify_learning_promotion(work, detail["candidate"])
        elif (root["service"]["target_mode"] not in ("all", "list") or
                inspect_inert_release(work / "release", owner_uid=0) != "inactive"):
            raise SharedOperationError("restored inert sealed owner changed")
        if remove and root["service"]["enabled"] is not True:
            raise SharedOperationError("restored Remove enabled lineage changed")
        if learning_abort and root["service"]["enabled"] is not True:
            raise SharedOperationError("restored learning abort enabled lineage changed")
        modes.append(root["service"]["target_mode"])
        hashes.append(verify_seal(work, owner=0)["sha256"]["release"])
    if remove and modes[0] != modes[1]:
        raise SharedOperationError("restored Remove target mode changed")
    if not remove and new["base"] == new["candidate"] and hashes[0] != hashes[1]:
        raise SharedOperationError("restored unchanged Restart release changed")
    _reject_cold_recovery_residue(COMMON_ACTIVE)
    name = COMMON_ACTIVE.name
    allowed = {f".{name}.stage.{new['id']}", f".{name}.old.{new['id']}"}
    if any(item.name.startswith((f".{name}.stage.", f".{name}.old.")) and
           item.name not in allowed for item in COMMON_ACTIVE.parent.iterdir()):
        raise SharedOperationError("restored inert foreign atomic residue")
    trees = _cold_recovery_trees(COMMON_ACTIVE, new["id"], *hashes,
        phase="activating", restored=True, owner_uid=0)
    # A preserved aborted stage belongs to this exact sealed candidate.
    from shared_apply_seal import _release_hash
    archived = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{new['id']}-aborted-stage"
    if _present(archived) and (_release_hash(archived, 0) != hashes[1] or trees[1] is not None):
        raise SharedOperationError("restored inert archived stage changed")
    if remove and trees[1:3] != (None, None):
        raise SharedOperationError("restored Remove atomic residue not closed")
    # Only the existing PREPARED-only abort is qualified so far. Physical
    # cross-schema rollback must prove and close its own artifacts before
    # being admitted here; an exact retained backup alone is not enough.
    if learning_abort and (trees != (hashes[0], None, None, None) or _present(archived)):
        raise SharedOperationError("restored learning abort has physical residue")
    return trees


def restored_linked_start_owner(record: dict | None) -> bool:
    """Recognize only the saved-unchanged linked Auto retry scope; no permit."""
    if not _restored_linked_start_shape(record):
        return False
    try:
        _validate_record(record)
        return True
    except (KeyError, ValueError, TypeError, RuntimeError, AttributeError):
        return False

def restored_changed_auto_start_owner(record: dict | None) -> bool:
    """Narrow restored STOPPED Auto -> inert All/List predecessor shape.

    This is only a WAL classifier, not a Start permit. The original Start
    preflight must still verify both immutable roots, saved Config, actual
    retired learning owner, idle producers and empty physical runtime.
    """
    if type(record) is not dict or record.get("phase") != "restored":
        return False
    try:
        _validate_record(record)
        if set(record) != {"schema", "phase", "detail", "previous",
                           "manifest", "previous_manifest"}:
            return False
        failed, prior = record["detail"], record["previous"]
        return (record["manifest"]["schema"] == 1 and
                record["previous_manifest"]["schema"] == 2 and
                failed["page"] == prior["page"] == "strategies" and
                (failed["changed_fields"] == ["hostlist.mode"] or
                 set(failed["changed_fields"]) == {"general.enabled", "hostlist.mode"}) and
                failed["base"] == prior["candidate"] and
                failed["candidate"] != failed["base"] and
                failed["id"] != prior["id"])
    except (KeyError, ValueError, TypeError, RuntimeError, AttributeError):
        return False


def restored_changed_linked_learning_owner(record: dict | None) -> bool:
    if type(record) is not dict or record.get("phase") != "restored":
        return False
    try:
        _validate_record(record)
        return (set(record) == {"schema","phase","detail","previous","manifest","previous_manifest"}
                and _linked_learning_delta(record))
    except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
        return False


def restored_auto_start_owner(record: dict | None) -> bool:
    """Only the explicitly qualified historical Start scopes."""
    return (restored_linked_start_owner(record) or
            restored_changed_auto_start_owner(record) or
            restored_changed_linked_learning_owner(record))


def _attest_restored_changed_auto_layout(record: dict) -> tuple:
    """Read the exact terminal stopped rollback layout, retaining archives."""
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _cold_recovery_trees, _present, _reject_cold_recovery_residue)
    from auto_detect_minute import inspect_inert_release
    from shared_apply_seal import WORK, verify_seal, _release_hash
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    if not restored_changed_auto_start_owner(record):
        raise SharedOperationError("restored changed Auto Start layout scope refused")
    old, new = record["previous"], record["detail"]
    old_root = json.loads(_verify_original_pinned_root(
        detail=old, binding=record["previous_manifest"], parent=WORK, owner_uid=0))
    new_root = json.loads(_verify_original_pinned_root(
        detail=new, binding=record["manifest"], parent=WORK, owner_uid=0))
    if (old_root["service"]["target_mode"] != "auto" or
            old_root["service"]["enabled"] is not True or
            new_root["service"]["target_mode"] not in ("all", "list") or
            new_root["service"]["enabled"] is not (new["changed_fields"] == ["hostlist.mode"]) or
            inspect_inert_release(WORK / new["id"] / "release", owner_uid=0) != "inactive" or
            _present(EPOCH_ROOT / new["id"])):
        raise SharedOperationError("restored changed Auto Start sealed scope refused")
    old_hash, new_hash = (verify_seal(WORK / item["id"], owner=0)["sha256"]["release"]
                          for item in (old, new))
    _reject_cold_recovery_residue(COMMON_ACTIVE)
    name = COMMON_ACTIVE.name
    if any(item.name.startswith((f".{name}.stage.", f".{name}.old.",
                                 f"{name}.rollback-old."))
           for item in COMMON_ACTIVE.parent.iterdir()):
        raise SharedOperationError("restored changed Auto Start atomic residue")
    # The original stopped base recovery intentionally retains the exact
    # old backup and any sealed abandoned stage. They are evidence, not
    # an unfinished rename. Never delete or consume them to admit Start.
    trees = _cold_recovery_trees(COMMON_ACTIVE, new["id"], old_hash, new_hash,
        phase="activating", restored=True, owner_uid=0)
    if trees[0] != old_hash or trees[1:3] != (None, None):
        raise SharedOperationError("restored changed Auto Start terminal tree refused")
    archived = COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{new['id']}-aborted-stage"
    archive_hash = _release_hash(archived, 0) if _present(archived) else None
    if archive_hash is not None and archive_hash != new_hash:
        raise SharedOperationError("restored changed Auto Start archived stage changed")
    return trees, archive_hash


def _attest_restored_linked_start_retirement(record: dict, *, _early_remove: bool = False) -> tuple:
    """Read-only original retirement proof for the private RESTORED Start.

    The generic --retired-ready command deliberately accepts only committed
    or in-flight prepared/activating predecessors. Do not widen that CLI.
    Reuse its actual retirement and all-PID inode proof under the existing
    FD9 -> existing P2a lock, before any Config lock is acquired.
    """
    from auto_detect_owner import attest_learning_stopped_generation
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_learning_retirement import retired_learning_stopped
    from auto_detect_fd import _probe_original_inode
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _retired_ready_digest, _verify_idle_producer)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if store.read() != record or not (restored_auto_start_owner(record) or
            (_early_remove and _auto_remove_early_restored(record) and "manifest" not in record)):
        raise SharedOperationError("restored linked Start retirement owner changed")
    prior = record["previous"]
    queue, receipts = _original_epoch_queue()
    with queue.exclusive(existing_only=True):
        def attest():
            require_lifecycle_lock()
            if store.read() != record:
                raise SharedOperationError("restored linked Start retirement raced")
            return attest_learning_stopped_generation(**(
                {"restored_record":record} if _early_remove and "manifest" not in record
                else {"restored_start_record":record}))

        def inspect(path, device, inode, *, owner, writer_gid):
            return _probe_original_inode(path, device, inode, owner=owner,
                writer_gid=writer_gid, attest_owner=lambda: attest().owner == owner)

        proof = attest()
        if (proof.operation_id != prior["id"] or proof.generation != prior["id"] or
                proof.owner_candidate_sha256 != prior["candidate"]):
            raise SharedOperationError("restored linked Start retirement proof mismatch")
        ready = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
        idle = _verify_idle_producer(queue, receipts)
        if (not retired_learning_stopped(receipts, queue, proof, WORK / prior["id"],
                attest=attest, inspect=inspect, repair=False) or
                attest() != proof or
                _retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != ready or
                _verify_idle_producer(queue, receipts) != idle or store.read() != record):
            raise SharedOperationError("restored linked Start retirement incomplete or changed")
        return proof, ready, idle


def restored_retired_found_owner(record: dict | None) -> bool:
    """Read-only scope for the next stopped Found Apply, not a lifecycle permit.

    The original old root remains authoritative after RESTORED. The aborted
    candidate, if bound, must still be verified by the caller; never use it
    as the current root. No admission of other restored runtime classes.
    """
    if type(record) is not dict or record.get("phase") != "restored":
        return False
    _validate_record(record)
    prior = committed_owner(record)
    pin = committed_manifest(record)
    return (type(prior) is dict and type(pin) is dict and pin["schema"] == 2 and
            record["detail"]["page"] == "strategies" and
            prior["candidate"] == record["detail"]["base"] and
            ("manifest" not in record or record["manifest"]["schema"] == 1) and
            not any(key in record for key in ("found", "failure")))


def native_bound_stopped_gui_gate(operation: str | None = None, *, start_found: bool = False) -> int:
    """Read-only FD9 admission for an explicitly selected List/All Found successor.

    Stage/execution admission is NOT a physical permit. The original locked
    PHP/Python P1 writer and terminal owner reattest Config, immutable roots,
    saved files, journal, processes and IPFW before each actual mutation.
    """
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_previous_physical import _full_prior_tree
    from neutral_schema3_quiescent_preimage import (
        _zero_processes, _safe_empty_directory, _empty_kernel,
        CHILD_PID, MONITOR_PID, DAEMON_PID, PRODUCER_ROOT)
    from auto_detect_minute import inspect_inert_release
    from voice_live_inspect import COMMON_ACTIVE, examine_shared
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            (operation is not None and
             (type(operation) is not str or not OP_ID.fullmatch(operation)))):
        raise SharedOperationError("bound GUI gate original native FD9 required")
    if type(start_found) is not bool or (start_found and operation is None):
        raise SharedOperationError("bound GUI gate explicit Found Start scope required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    # A previous linked saved Start may have failed and restored the
    # original STOPPED owner. Admit only a detached GUI stage here;
    # neither Found preparation nor sealed Found execution may borrow
    # this scope. The original Start gate reattests the aborted release,
    # retired learning history, idle queue, Config, WAN and empty kernel.
    if restored_linked_start_owner(record) or restored_changed_linked_learning_owner(record):
        if operation is not None:
            raise SharedOperationError("restored linked Start is not Found execution")
        prior = committed_owner(record)
        if (native_bound_start_preflight(prior["id"], "strategies") != "stopped" or
                store.read() != record):
            raise SharedOperationError("restored linked Start GUI stage refused")
        return 2
    restored = restored_retired_found_owner(record)
    if (type(record) is not dict or
            (record["phase"] != "committed" and not restored) or
            (committed_manifest(record) or {}).get("schema") not in (1, 2) or
            "found" in record or "failure" in record or bool({"stop_force", "stop_cleanup"} & record.keys())):
        raise SharedOperationError("bound GUI gate inert terminal owner required")
    detail, pin = committed_owner(record), committed_manifest(record)
    old_work = WORK / detail["id"]
    retired = pin["schema"] == 2
    if start_found and (retired or record["phase"] != "committed" or detail["page"] != "strategies"):
        raise SharedOperationError("bound GUI gate Found Start predecessor refused")

    def observe_retired():
        # The same original FD9/P2a lifetime as the private retired save.
        # No repair, no queue creation, no ACK or physical mutation.
        import pwd
        from auto_detect_owner import attest_learning_stopped_generation
        from auto_detect_learning_retirement import retired_learning_stopped, RETIRE_DIR, READY
        from auto_detect_epoch_receipts import EpochReceipts, _read
        from auto_detect_queue import DurableInbox
        from auto_detect_storage import ROOT, ENGINE_USER
        from auto_detect_fd import _probe_original_inode
        from neutral_schema3_quiescent_preimage import _verify_idle_producer
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        if gid <= 0:
            raise SharedOperationError("bound GUI gate retired queue gid refused")
        queue = DurableInbox(ROOT, owner_uid=0, writer_gid=gid)
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        with queue.exclusive(existing_only=True):
            def attest():
                require_lifecycle_lock()
                if store.read() != record:
                    raise SharedOperationError("bound GUI gate retired owner changed")
                return (attest_learning_stopped_generation(restored_record=record)
                        if restored else attest_learning_stopped_generation())
            def inspect(path, device, inode, *, owner, writer_gid):
                return _probe_original_inode(path, device, inode, owner=owner,
                    writer_gid=writer_gid, attest_owner=lambda: attest().owner == owner)
            proof = attest()
            if (proof.operation_id != detail["id"] or proof.generation != detail["id"] or
                    proof.owner_candidate_sha256 != detail["candidate"]):
                raise SharedOperationError("bound GUI gate retired historical owner changed")
            ready = receipts._generation(detail["id"], create=False) / RETIRE_DIR / READY
            raw = _read(ready, 0)
            if not retired_learning_stopped(receipts, queue, proof, old_work,
                    attest=attest, inspect=inspect, repair=False):
                raise SharedOperationError("bound GUI gate retirement incomplete")
            idle = _verify_idle_producer(queue, receipts)
            if (attest() != proof or _read(ready, 0) != raw or
                    _verify_idle_producer(queue, receipts) != idle or store.read() != record):
                raise SharedOperationError("bound GUI gate retired proof changed")
            return proof, hashlib.sha256(raw).hexdigest(), idle

    def observe_old(explicit_disable=False):
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("bound GUI gate journal changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=pin, parent=WORK, owner_uid=0))
        if retired:
            if (root["service"]["enabled"] is not True or
                    root["service"]["target_mode"] != "auto"):
                raise SharedOperationError("bound GUI gate retired Auto root required")
        elif (not (root["service"]["enabled"] is False or
                   ((explicit_disable or start_found) and detail["page"] == "strategies" and
                    root["service"]["enabled"] is True)) or
                root["service"]["target_mode"] not in ("list", "all") or
                inspect_inert_release(old_work / "release", owner_uid=0) != "inactive"):
            raise SharedOperationError("bound GUI gate old root not inert")
        if (start_found and root["service"]["enabled"] is False and
                "general.enabled" not in plan["changed_fields"]):
            raise SharedOperationError("bound GUI gate Found Start requires explicit enable")
        current = examine_shared(record)
        if (type(current) is not dict or current.get("state") != "stopped" or
                current.get("source") != "native-common" or
                current.get("config_digest") != detail["candidate"]):
            raise SharedOperationError("bound GUI gate previous owner not stopped")
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        history = observe_retired() if retired else None
        if not retired:
            _safe_empty_directory(PRODUCER_ROOT, 0)
        tree = _full_prior_tree(old_work, COMMON_ACTIVE, 0)
        kernel = _empty_kernel(old_work / "release")
        if store.read() != record:
            raise SharedOperationError("bound GUI gate predecessor changed")
        return tree, kernel, history

    explicit_disable = False
    if operation is not None:
        if operation in (detail["id"], record["detail"]["id"]):
            raise SharedOperationError("bound GUI gate cannot reuse generation")
        work = WORK / operation
        # The immutable candidate root is attached only by the existing
        # original bound P1 writer AFTER it durably enters PREPARED.
        # A detached sealed bundle does not yet contain manifest.json.
        signed = verify_seal(work, owner=0)
        raw = (work / "plan.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != signed["sha256"]["plan.json"]:
            raise SharedOperationError("bound GUI gate candidate plan changed")
        plan = json.loads(raw)
        candidate = plan.get("candidate") if type(plan) is dict else None
        general = candidate.get("general") if type(candidate) is dict else None
        hostlist = candidate.get("hostlist") if type(candidate) is dict else None
        mode = hostlist.get("mode") if type(hostlist) is dict else None
        if type(mode) is dict:
            selected = []
            for name, option in mode.items():
                flag = option.get("selected") if type(option) is dict else None
                if (name not in ("all", "list", "auto") or
                        type(flag) not in (bool, int, str) or
                        flag not in (0, 1, "0", "1")):
                    raise SharedOperationError("bound GUI gate invalid target option")
                if flag in (1, "1"):
                    selected.append(name)
            mode = selected[0] if len(selected) == 1 else None
        if (type(plan) is not dict or plan.get("page") != "strategies" or
                plan.get("result") != "prepared" or
                plan.get("dependencies") != detail["candidate"] or
                type(general) is not dict or general.get("enabled") != ("1" if start_found else "0") or
                mode not in ("all", "list") or
                type(plan.get("changed_fields")) is not list or
                type(plan.get("found_intent")) is not dict or
                plan["found_intent"].get("commit_authorized") is not False or
                plan["found_intent"].get("config_revision") != detail["candidate"] or
                type(plan.get("found_batch")) is not dict):
            raise SharedOperationError("bound GUI gate candidate not stopped Found")
        from auto_detect_destination_commit import _qualified_shared_found_batch
        qualified = _qualified_shared_found_batch(plan["found_batch"])
        if start_found and not any(row[0] != row[1] for row in qualified.values()):
            raise SharedOperationError("bound GUI gate Found Start requires a real Found change")
        # A manually stopped enabled predecessor is not a running owner.
        # OFF needs the explicit disable; ON needs the separate sealed Start scope.
        explicit_disable = (not retired and detail["page"] == "strategies" and
                            "general.enabled" in plan["changed_fields"])
        if verify_seal(work, owner=0) != signed:
            raise SharedOperationError("bound GUI gate candidate changed")
    previous = observe_old(explicit_disable)
    if observe_old(explicit_disable) != previous:
        raise SharedOperationError("bound GUI gate previous owner changed")
    if operation is not None and verify_seal(work, owner=0) != signed:
        raise SharedOperationError("bound GUI gate candidate changed")
    return pin["schema"]


def native_bound_inert_exit_gate(operation: str, page: str, child: int, monitor: int,
                                 *, exited: bool = False) -> None:
    """Original FD9 proof before monitor Stop and after zero processes.

    No saved Config or WAN dependency. Callback may never signal a child
    or clean a different generation's kernel. The existing Stop actuator
    checks the daemon-parent relationship and performs the only mutations.
    """
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_previous_physical import _full_prior_tree, _exited_native_callback
    from neutral_schema3_quiescent_preimage import (
        _zero_processes, CHILD_PID, MONITOR_PID, DAEMON_PID, EPOCH_ROOT, PRODUCER_ROOT,
        _observe_idle_producer, _present)
    from auto_detect_minute import inspect_inert_release
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock, shared_release_manifest, FreeBSDIPFWAdapter
    from voice_firewall_transaction import verify_prior_state
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            page not in ("voice", "strategies") or type(exited) is not bool):
        raise SharedOperationError("bound inert callback native scope")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if not _bound_inert_failure_scope(record) or "failure" in record:
        raise SharedOperationError("bound inert callback terminal owner required")
    owner, pin = committed_owner(record), committed_manifest(record)
    if owner["id"] != operation or owner["page"] != page:
        raise SharedOperationError("bound inert callback owner changed")
    work = WORK / operation
    release = work / "release"

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("bound inert callback journal changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        root = json.loads(_verify_original_pinned_root(detail=owner, binding=pin, parent=WORK, owner_uid=0))
        if (root["service"]["target_mode"] not in ("all", "list") or
                root["service"]["enabled"] is not True or
                inspect_inert_release(release, owner_uid=0) != "inactive" or
                _present(EPOCH_ROOT / operation)):
            raise SharedOperationError("bound inert callback release refused")
        layout = _attest_restored_inert_layout(record) if record["phase"] == "restored" else None
        tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
        idle = _observe_idle_producer(PRODUCER_ROOT, 0)
        manifest = shared_release_manifest(release)
        if (manifest["rule_base"], manifest["rule_max"]) != (19000, 19099):
            raise SharedOperationError("bound inert callback IPFW scope")
        if exited:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            token = None
        else:
            token = _exited_native_callback(child, monitor, child_pidfile=CHILD_PID,
                                            monitor_pidfile=MONITOR_PID)
        verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), manifest, manifest)
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("bound inert callback journal changed")
        return tree, idle, manifest, layout, token

    first = observe()
    if observe() != first:
        raise SharedOperationError("bound inert callback preimage changed")


def native_bound_start_preflight(operation: str, page: str, *, force: bool = False,
                                 _retirement_only: bool = False,
                                 _inert_stop_only: bool = False,
                                 _running_auto_retirement: dict | None = None,
                                 _early_remove: bool = False) -> str:
    """Original public S11 Start preflight, retaining its exact return contract."""
    before = _native_bound_start_preimage(operation, page, force=force,
        _retirement_only=_retirement_only, _inert_stop_only=_inert_stop_only,
        _running_auto_retirement=_running_auto_retirement, _early_remove=_early_remove)
    if _running_auto_retirement is not None:
        return "running-auto-retirement-warm"
    return "retirement-only" if _retirement_only else before[0][0]

def _bound_fd9_running_acked_tree(operation: str, work, active, *, owner_uid: int) -> str:
    """Original FD9 read-only tree proof for running committed Auto ACK.

    Used only by explicit Reload and initial ordinary running-Auto Stop.
    Completed P1/ACK legitimately changes the active managed hostlist.
    Preserve original P2a/FD4 preview with detached=False and strict double
    seal/hash attestations, not a second authority or a new lock. Never admit
    Start/Restart/Force, interrupted Stop, finalization or cleanup here.
    """
    from neutral_schema3_previous_physical import _full_prior_tree
    from shared_apply_seal import verify_seal, _release_hash
    from auto_detect_original_lock_handoff import preview_native_running_learning_tree
    from voice_ipfw_adapter import require_lifecycle_lock

    require_lifecycle_lock()
    seal = verify_seal(work, owner=owner_uid)
    if (type(seal) is not dict or seal.get('schema') != 1 or
            type(seal.get('sha256')) is not dict or
            type(seal['sha256'].get('release')) is not str):
        raise SharedOperationError('RELOAD_ACK_SEAL_UNVERIFIED')
    active_digest = _release_hash(active, owner_uid)
    if active_digest == seal['sha256']['release']:
        return _full_prior_tree(work, active, owner_uid)
    projected = preview_native_running_learning_tree(operation, detached=False)
    if (projected != active_digest or verify_seal(work, owner=owner_uid) != seal or
            _release_hash(active, owner_uid) != active_digest):
        raise SharedOperationError('RELOAD_ACK_TREE_UNVERIFIED')
    require_lifecycle_lock()
    return projected


def _bound_fd9_stopping_acked_tree(operation: str, work, active, *,
                                    owner_uid: int, phase: str) -> str:
    """Original Stop partial/exited ACK tree, always bound to its true phase.

    The exact old tree remains valid. Completed original ACKs may alter only
    the existing managed HOSTLIST projection; require the original P2a/PHP
    Config FD4/target-lock witness with phase-specific PID/birth/epoch and
    repeated full-tree hash/seal under the same held original FD9.
    """
    from neutral_schema3_previous_physical import _full_prior_tree
    from shared_apply_seal import verify_seal, _release_hash
    from auto_detect_original_lock_handoff import preview_native_stop_phase_acked_tree
    from voice_ipfw_adapter import require_lifecycle_lock
    if phase not in ("partial", "exited"):
        raise SharedOperationError("original_stop_ack_phase_invalid")
    require_lifecycle_lock()
    seal = verify_seal(work, owner=owner_uid)
    if (type(seal) is not dict or seal.get("schema") != 1 or
            type(seal.get("sha256")) is not dict or
            type(seal["sha256"].get("release")) is not str):
        raise SharedOperationError("original_stop_ack_seal_unverified")
    actual = _release_hash(active, owner_uid)
    if actual == seal["sha256"]["release"]:
        return _full_prior_tree(work, active, owner_uid)
    projected = preview_native_stop_phase_acked_tree(operation, phase=phase)
    if (projected != actual or verify_seal(work, owner=owner_uid) != seal or
            _release_hash(active, owner_uid) != actual):
        raise SharedOperationError("original_stop_ack_tree_unverified")
    require_lifecycle_lock()
    return projected


def _native_bound_start_preimage(operation: str, page: str, *, force: bool = False,
                                 _retirement_only: bool = False,
                                 _inert_stop_only: bool = False,
                                 _running_auto_retirement: dict | None = None,
                                 _early_remove: bool = False,
                                 _reload_only: bool = False) -> tuple:
    """Read the committed Start preimage under original FD9 without changing it.

    Explicit force adds only a proven live blocker classification. No signal,
    recovery mutation or alternative Start authority is supplied by this gate.
    """
    import subprocess

    from auto_detect_minute import inspect_inert_release
    from auto_detect_owner import (
        attest_learning_running_generation, attest_learning_stopped_generation,
        attest_running_auto_retirement_predecessor,
    )
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_previous_physical import (
        _full_prior_tree, _running_executable_identity, _running_native,
    )
    from neutral_schema3_quiescent_preimage import (
        CHILD_PID, MONITOR_PID, DAEMON_PID, PRODUCER_ROOT,
        _empty_kernel, _observe_idle_producer, _retired_ready, _zero_processes,
        EPOCH_ROOT, _present, _reject_cold_recovery_residue,
    )
    from neutral_schema3_saved_wan_preimage import _CONFIG, _PHP, _native_call, _native_wan
    from neutral_shared_apply_source_gate import _read, _read_pinned_effective, _s10_native_bound_engine_readback
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock, shared_release_manifest
    from voice_live_inspect import CHILD_EXEC, COMMON_ACTIVE, examine_shared

    stage = "owner"
    epoch_point = "unclassified"
    runtime_point = "unclassified"
    runtime_state = "unclassified"
    try:
        require_lifecycle_lock()
        if (type(_reload_only) is not bool or (_reload_only and (
                force or _retirement_only or _inert_stop_only or _early_remove or
                _running_auto_retirement is not None))):
            raise SharedOperationError("private Reload preflight scope refused")
        store = SharedApplyOperation(owner=0)
        actual = store.read()
        record = actual
        if _running_auto_retirement is not None:
            # Only the private warm cancellation coordinator may supply
            # this exact nonterminal record. Never project it for public
            # Status, Start, Stop, worker, Lab or Config writer selection.
            if (force or _retirement_only or _inert_stop_only or
                    type(actual) is not dict or actual != _running_auto_retirement or
                    actual.get("phase") != RUNNING_AUTO_RETIRING or
                    "stop_cleanup" in actual):
                raise SharedOperationError("RUNNING Auto retirement scope refused")
            _validate_record(actual)
            record = actual["running_auto_retirement"]["previous_record"]
        restored_auto = restored_auto_start_owner(record)
        if _early_remove:
            if (force or _retirement_only or _inert_stop_only or _running_auto_retirement is not None or
                    os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
                    not _auto_remove_early_restored(record) or "manifest" in record):
                raise SharedOperationError("private early Remove preflight scope refused")
            native_attest_auto_remove_rollback(record,_unbound=True)
            restored_auto = True
        restored_inert = restored_inert_owner(record)
        restored = restored_auto or restored_inert
        if record is not None and {"stop_force", "stop_cleanup"} & record.keys():
            raise SharedOperationError("original Stop force intent blocks Start")
        if (record is None or (record["phase"] != "committed" and not restored) or
                "found" in record or ("failure" in record and
                    (force or _retirement_only or not _bound_inert_failure_scope(record)))):
            raise SharedOperationError("committed ordinary owner required")
        detail, pin = committed_owner(record), committed_manifest(record)
        if (detail["id"] != operation or detail["page"] != page or
                pin is None or pin["schema"] not in (1, 2)):
            raise SharedOperationError("exact pinned Start owner required")
        work = WORK / operation
        release = work / "release"
        learning = pin["schema"] == 2
        if _inert_stop_only and (learning or force or _retirement_only or restored_auto):
            raise SharedOperationError("inert Stop requires ordinary committed schema1")
        if force and (not learning or page != "strategies" or restored):
            raise SharedOperationError("force Start requires committed Auto owner")
        # Private read-only C3B1 proof, not a Start admission. The caller
        # separately proves a new boot, exact durable Stop intent and archive.
        if _retirement_only and (force or not learning or page != "strategies" or restored):
            raise SharedOperationError("retirement-only bound committed owner required")

        def observe():
            nonlocal stage, epoch_point, runtime_point, runtime_state
            stage = "owner"
            require_lifecycle_lock()
            if store.read() != actual:
                raise SharedOperationError("Start journal changed")
            stage = "config"
            if not _inert_stop_only:
                config = _native_call((_PHP, _CONFIG, "saved", operation, page))
                expected = {"result": "committed", "snapshot": detail["candidate"], "enabled": "1"}
                if config.count(b"\n") != 1 or not config.endswith(b"\n") or json.loads(config) != expected:
                    raise SharedOperationError("saved Start owner changed or disabled")
            stage = "engine"
            engine = _s10_native_bound_engine_readback()
            stage = "release"
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
            restored_layout = _attest_restored_inert_layout(record) if restored_inert else None
            if restored_changed_auto_start_owner(record):
                restored_layout = _attest_restored_changed_auto_layout(record)
            elif restored_auto:
                # The unchanged linked Start scope still requires no
                # abandoned epoch or atomic install artifacts.
                aborted = record["detail"]["id"]
                name = COMMON_ACTIVE.name
                locations = (
                    EPOCH_ROOT / aborted,
                    COMMON_ACTIVE.parent / f".{name}.stage.{aborted}",
                    COMMON_ACTIVE.parent / f".{name}.old.{aborted}",
                    COMMON_ACTIVE.with_name("runtime-v2-backups") /
                    f"{name}-{aborted}",
                )
                _reject_cold_recovery_residue(COMMON_ACTIVE)
                if any(_present(item) for item in locations):
                    raise SharedOperationError("restored linked Start has candidate residue")
            effective, enabled = _read_pinned_effective(
                detail=detail, binding=pin, parent=WORK,
                sources=Path(__file__).resolve().parent, owner_uid=0,
                engine_version=engine["engine_version"])
            if _inert_stop_only:
                root = json.loads(_verify_original_pinned_root(
                    detail=detail, binding=pin, parent=WORK, owner_uid=0))
                if root["service"]["target_mode"] not in ("all", "list"):
                    raise SharedOperationError("inert Stop requires All/List owner")
            if not enabled and not _inert_stop_only:
                raise SharedOperationError("sealed Start owner disabled")
            if _reload_only and learning and not restored:
                # Exact same original FD9 and P2a/FD4 admission, but avoid
                # emitting expected old-tree diagnostics on completed Auto ACK.
                tree = _bound_fd9_running_acked_tree(operation, work, COMMON_ACTIVE, owner_uid=0)
            else:
                tree = _full_prior_tree(work, COMMON_ACTIVE, 0)
            capture = json.loads(_read(release / "voice-plan.json", 0, 1_048_576))["capture"]
            stage = "wan"
            if not _inert_stop_only and _native_wan() != capture["wan"]:
                raise SharedOperationError("native WAN differs from sealed capture")
            stage = "firewall"
            manifest = shared_release_manifest(release)
            if (manifest["rule_base"], manifest["rule_max"]) != (19000, 19099):
                raise SharedOperationError("sealed ordinary IPFW range changed")
            stage = "runtime"
            runtime_point, runtime_state = "inspect", "unclassified"
            state = examine_shared(record)
            if type(state) is dict:
                observed = state.get("state")
                if observed in ("ready", "stopped", "interrupted", "foreign-or-modified-rules"):
                    runtime_state = observed
            runtime_point = "owner-source"
            if type(state) is not dict or state.get("source") != "native-common":
                raise SharedOperationError("native runtime has no matching owner")
            if (force and state.get("state") == "interrupted" and
                    state.get("condition") == "common-runtime-partial"):
                # Status cannot identify a partial owner. Reuse the original
                # Stop continuation proof (full tree, kernel, epoch, child
                # and absent monitor), not a generic UNKNOWN/foreign PID.
                stage = "epoch"
                epoch_point = "partial-owner"
                partial = native_bound_auto_stop_gate(operation, continuation=True)
                from auto_detect_owner import StopContinuationProof
                if (type(partial) is not StopContinuationProof or
                        partial.operation_id != operation or
                        partial.candidate_sha256 != detail["candidate"]):
                    raise SharedOperationError("force Start partial owner refused")
                executable = _running_executable_identity(
                    partial.pid, engine["engine_sha256"], executable=Path(CHILD_EXEC),
                    runner=subprocess.run)
                if (native_bound_auto_stop_gate(operation, continuation=True) != partial or
                        store.read() != actual):
                    raise SharedOperationError("force Start partial owner changed")
                return ("blocked", partial, executable), engine, manifest, effective, tree
            runtime_point = "owner-digest"
            if state.get("config_digest") != detail["candidate"]:
                raise SharedOperationError("native runtime has no matching owner")
            runtime_point = "state"
            if state["state"] == "ready":
                if not enabled:
                    raise SharedOperationError("disabled sealed owner unexpectedly running")
                if restored_auto:
                    raise SharedOperationError("restored linked Start requires STOPPED")
                runtime_point = "running-process"
                running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                          monitor_pidfile=MONITOR_PID)
                runtime_point = "running-executable"
                executable = _running_executable_identity(
                    running.pid, engine["engine_sha256"], executable=Path(CHILD_EXEC),
                    runner=subprocess.run)
                runtime = ("running", running, executable)
            elif state["state"] == "stopped":
                runtime_point = "stopped-process"
                _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
                stage = "firewall"
                runtime = ("stopped", _empty_kernel(release))
            else:
                raise SharedOperationError("native runtime is incomplete")
            stage = "epoch"
            epoch_point = "state"
            if _retirement_only and runtime[0] != "stopped":
                raise SharedOperationError("retirement-only requires absent physical owner")
            if _running_auto_retirement is not None and runtime[0] != "running":
                raise SharedOperationError("RUNNING Auto retirement cannot warm cancel")
            if learning:
                if runtime[0] == "running":
                    epoch_point = "running-owner"
                    proof = (attest_learning_running_generation()
                        if _running_auto_retirement is None else
                        attest_running_auto_retirement_predecessor(actual))
                    if _running_auto_retirement is not None and (
                            _running_auto_retirement_proof_sha256(proof) !=
                            actual["running_auto_retirement"]["running_proof_sha256"]):
                        raise SharedOperationError("RUNNING Auto retirement running epoch changed")
                    if (proof.owner.pid, proof.owner.started) != (running.pid, running.started):
                        raise SharedOperationError("running Start epoch process changed")
                else:
                    if restored:
                        epoch_point = "restored-owner"
                        proof, ready, idle = _attest_restored_linked_start_retirement(record,
                            **({"_early_remove":True} if _early_remove else {}))
                        runtime += (ready, idle)
                    else:
                        epoch_point = "stopped-owner"
                        proof = attest_learning_stopped_generation()
                        epoch_point = "retired-ready"
                        if _retirement_only:
                            _reject_cold_recovery_residue(COMMON_ACTIVE)
                        else:
                            _retired_ready(PRODUCER_ROOT, 0)
                epoch_point = "epoch-identity"
                if (proof.operation_id != operation or proof.generation != operation or
                        proof.owner_candidate_sha256 != detail["candidate"]):
                    raise SharedOperationError("Start epoch belongs to another owner")
                runtime += (proof,)
                if force and runtime[0] == "running":
                    epoch_point = "force-state"
                    # Query ONLY the already attested PID; do not infer
                    # a hang from inactivity or a generic Status failure.
                    # FreeBSD T identifies kernel-stopped execution.
                    state_query = subprocess.run(
                        ["/bin/ps", "-p", str(running.pid), "-o", "state="],
                        capture_output=True, text=True, timeout=5, check=False,
                        env={"PATH": "/bin:/usr/bin", "LC_ALL": "C"})
                    code = state_query.stdout.strip()
                    if (state_query.returncode != 0 or state_query.stderr or
                            not code or not code.isascii() or
                            any(c.isspace() for c in code) or
                            code[0] not in "DILRSTW"):
                        raise SharedOperationError("force Start process state unverified")
                    if code[0] == "T":
                        runtime = ("blocked", *runtime[1:])
            else:
                epoch_point = "inert-producer"
                if inspect_inert_release(release, owner_uid=0) != "inactive":
                    raise SharedOperationError("unexpected Auto producer in inert release")
                runtime += (_observe_idle_producer(PRODUCER_ROOT, 0),)
            stage = "owner"
            require_lifecycle_lock()
            if store.read() != actual:
                raise SharedOperationError("Start journal changed during preflight")
            return runtime, engine, manifest, effective, tree, restored_layout

        before = observe()
        if observe() != before:
            stage = "owner"
            raise SharedOperationError("Start preimage changed")
        return before
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError,
            subprocess.SubprocessError) as exc:
        if stage == "epoch":
            # Fixed source-owned point only; no exception text or user data.
            print("S11_EPOCH_REFUSAL_POINT=" + epoch_point, file=sys.stderr, flush=True)
        # Disposable native CI-only diagnostic of the already-fail-closed
        # START refusal. No other behavior, public output or user path leaks.
        # All emitted codes are fixed identifiers, never exception payloads
        # unless they match the source-owned constant-code grammar.
        if (stage == "epoch" and
                os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1"):
            node = exc
            for index in range(3):
                if node is None:
                    break
                token = str(node)
                if (len(token) > 80 or not token or
                        any(not (part.isascii() and
                            (part.isalnum() or part == "_")) for part in token)):
                    token = "REDACTED"
                print(f"S11_EPOCH_DIAGNOSTIC={index}:{type(node).__name__}:{token}",
                      file=sys.stderr, flush=True)
                node = node.__cause__
        if (stage == "runtime" and
                os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1"):
            # No extra process/Config reads, no paths or raw exception text.
            print("S11_RUNTIME_REFUSAL_POINT=" + runtime_point + ":" + runtime_state,
                  file=sys.stderr, flush=True)
        raise SharedOperationError("bound-start-preflight:" + stage) from None


def _native_bound_terminal_acked_tree(
        operation: str, candidate_sha256: str, old_work: Path,
        active: Path, owner_uid: int, *, _pending_auto_scope=None,
        _retired_auto_scope=None) -> str:
    """Original FD9-only terminal ACK/Found/managed full tree readback.

    A legitimate original STOPPED P1 changes only two sealed managed
    HOSTLISTs. Reuse the ORIGINAL P2a/GUI locks, canonical full ACK chain,
    physical retired-N/archive proof and strict tree projection instead of
    treating the old sealed release as though P1 never happened. No writer,
    Config operation, ACK, Start, second journal or implicit recovery.
    """
    from auto_detect_owner import (attest_retiring_learning_predecessor, PendingAutoLearningScope,
                                   RetiredRunningAutoScope)
    from auto_detect_queue import DurableInbox
    from auto_detect_storage import ROOT as QUEUE_ROOT, ENGINE_USER
    from auto_detect_epoch_receipts import EpochReceipts
    from auto_detect_cursor_chain import CursorChain
    from auto_detect_learning_gc import qualified_completed_learning
    from auto_detect_destination_commit import DestinationCommit, _target, _file_identity
    from auto_detect_gui_hostlist import AUTO_HOSTLIST, AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT, KNOWN_HOSTLISTS
    from shared_apply_seal import WORK, _project_acked_learning_tree, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock
    import pwd

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(owner_uid) is not int or owner_uid != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(candidate_sha256) is not str or
            not DIGEST.fullmatch(candidate_sha256) or
            old_work != WORK / operation or
            active != Path("/usr/local/etc/zapret2/runtime-v2")):
        raise SharedOperationError("original terminal ACK full-tree scope required")
    require_lifecycle_lock()
    if _pending_auto_scope is not None and (
            type(_pending_auto_scope) is not PendingAutoLearningScope or
            _pending_auto_scope.generation != operation):
        raise SharedOperationError("pending terminal ACK scope refused")
    if _retired_auto_scope is not None and (
            _pending_auto_scope is not None or
            type(_retired_auto_scope) is not RetiredRunningAutoScope or
            _retired_auto_scope.generation != operation):
        raise SharedOperationError("retired terminal ACK scope refused")
    attest = (attest_retiring_learning_predecessor if _pending_auto_scope is None
              else _pending_auto_scope.require_empty_ipfw)
    if _retired_auto_scope is not None:
        attest = _retired_auto_scope.require_empty_ipfw
    proof = attest()
    if (proof.generation != operation or proof.operation_id != operation or
            proof.owner_candidate_sha256 != candidate_sha256):
        raise SharedOperationError("original terminal ACK predecessor changed")
    gid = pwd.getpwnam(ENGINE_USER).pw_gid
    if gid <= 0:
        raise SharedOperationError("original terminal ACK writer gid invalid")
    queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
    receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
    targets = {"auto": AUTO_HOSTLIST}
    targets.update({name: OWNED_ROOT / (name + ".txt")
                    for name in KNOWN_HOSTLISTS})
    writer = DestinationCommit(receipts, queue, targets, AUTO_LOCK)
    with queue.exclusive(existing_only=True):
        with writer.exclusive_targets():
            def snapshot():
                require_lifecycle_lock()
                if attest() != proof:
                    raise SharedOperationError("original terminal ACK owner raced")
                qualified_completed_learning(
                    receipts, queue, operation,
                    expected_candidate=candidate_sha256)
                tip = CursorChain(receipts, queue).learning_tip(
                    proof, old_work, reclaim_unsealed=False,
                    _projection_targets=writer.targets)
                if (tip["cycle"] != 0 or tip["root"].parent.name != operation or
                        tip["sequence"] > 512 or tip["slot"] is not None or
                        tip["intent"] is not None or
                        tip.get("debug_cut_pending") is not None or
                        len(tip["acked_plans"]) != tip["sequence"] or
                        queue.segments()):
                    raise SharedOperationError(
                        "original terminal ACK projection incomplete")
                if tip["sequence"] == 0:
                    from neutral_schema3_previous_physical import _full_prior_tree
                    projected = _full_prior_tree(old_work, active, owner_uid)
                else:
                    projected = _project_acked_learning_tree(
                        old_work, active, tip["acked_plans"], owner=owner_uid)
                expected_found = {}
                for plan in tip["acked_plans"]:
                    for name, row in plan["writes"].items():
                        if name not in writer.targets:
                            raise SharedOperationError(
                                "original terminal ACK foreign Found target")
                        expected_found[name] = row["after"]
                pins = []
                for name, path in writer.targets.items():
                    data, st = _target(path, owner_uid)
                    digest = hashlib.sha256(data).hexdigest()
                    if name in expected_found and digest != expected_found[name]:
                        raise SharedOperationError(
                            "original terminal ACK Found postimage changed")
                    pins.append((name, _file_identity(st), digest))
                seal = verify_seal(old_work, owner=owner_uid)
                if (not isinstance(seal, dict) or
                        seal.get("sha256", {}).get("release") is None or
                        attest() != proof):
                    raise SharedOperationError(
                        "original terminal ACK sealed owner changed")
                return projected, tip["sequence"], tip["previous_ack_sha256"], tuple(pins), seal
            first = snapshot()
            if snapshot() != first:
                raise SharedOperationError(
                    "original terminal ACK full-tree observation raced")
    require_lifecycle_lock()
    if attest() != proof:
        raise SharedOperationError("original terminal ACK owner after release changed")
    return first[0]


def native_bound_terminal_stop_noop(operation: str) -> None:
    """Explicit operator STOPPED -> STOPPED, after the ORIGINAL terminal ACK.

    This is read-only admission, not an alternative Stop, P1/ACK, Config,
    journal, process or firewall writer. Reuse the original completed
    physical archive and entire managed-tree projection; an ordinary old
    sealed release alone does not describe a legitimate post-P1 HOSTLIST.
    """
    from auto_detect_owner import attest_learning_stopped_generation
    from neutral_root_stage import (
        verify_original_operation_pins, _verify_original_pinned_root)
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import (
        require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest)
    from voice_firewall_transaction import verify_prior_state

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("original terminal Stop no-op scope required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "committed" or
            "found" in record or "failure" in record or
            "stop_force" in record or "stop_cleanup" in record or
            type(record.get("manifest")) is not dict or
            record["manifest"].get("schema") != 2 or
            type(record.get("detail")) is not dict or
            record["detail"].get("id") != operation or
            record["detail"].get("page") != "strategies"):
        raise SharedOperationError("original terminal Stop no-op owner required")
    detail = record["detail"]
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    root = json.loads(_verify_original_pinned_root(
        detail=detail, binding=record["manifest"], parent=WORK, owner_uid=0))
    if (root["service"]["enabled"] is not True or
            root["service"]["target_mode"] != "auto"):
        raise SharedOperationError("original terminal Stop no-op Auto owner required")
    proof = attest_learning_stopped_generation()
    if (proof.operation_id != operation or proof.generation != operation or
            proof.owner_candidate_sha256 != detail["candidate"]):
        raise SharedOperationError("original terminal Stop no-op epoch changed")
    work = WORK / operation
    manifest = shared_release_manifest(work / "release")
    adapter = FreeBSDIPFWAdapter(manifest["rule_base"], manifest["rule_max"])
    empty = {"rule_base": manifest["rule_base"],
             "rule_max": manifest["rule_max"], "rules": {}, "tables": {}}

    def observe():
        require_lifecycle_lock()
        if (store.read() != record or
                attest_learning_stopped_generation() != proof):
            raise SharedOperationError("original terminal Stop no-op owner raced")
        full_tree = _native_bound_terminal_acked_tree(
            operation, detail["candidate"], work, COMMON_ACTIVE, 0)
        # No plugin-owned rule/table may survive a completed physical Stop.
        # This is the existing read-only exact native kernel verifier.
        verify_prior_state(adapter, empty, empty)
        if (store.read() != record or
                attest_learning_stopped_generation() != proof):
            raise SharedOperationError("original terminal Stop no-op owner raced")
        return full_tree

    first = observe()
    if observe() != first:
        raise SharedOperationError("original terminal Stop no-op tree raced")


def native_bound_auto_stop_gate(operation: str, *, continuation: bool = False,
                               finalization: bool = False,
                               cleanup: bool = False,
                               allow_force_intent: bool = False,
                               _pending_auto_retirement: dict | None = None) -> object | None:
    """Only the existing FD9 explicit Stop may retire a genuine schema2 owner.

    This is read-only admission, not a second Stop, ACK writer, or command.
    The original Stop immediately rechecks the exact committed journal,
    immutable sealed work, full active tree, running or stopped PID/birth,
    scoped IPFW and epoch before altering any process. Newly edited Config
    is not physical ownership. Pending Found and inert schema1 still refuse.
    """
    from auto_detect_owner import (
        attest_learning_running_generation, attest_learning_stopped_generation,
        attest_learning_stop_continuation, attest_learning_stop_finalization)
    from neutral_root_stage import verify_original_operation_pins, _verify_original_pinned_root
    from neutral_schema3_previous_physical import _full_prior_tree
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE, examine_shared
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import verify_prior_state

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(continuation) is not bool or type(finalization) is not bool or
            type(allow_force_intent) is not bool or type(cleanup) is not bool or
            (continuation and finalization) or (cleanup and not finalization) or
            (allow_force_intent and (cleanup or not (continuation or finalization)))):
        raise SharedOperationError("original schema2 FD9 Stop required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    actual = store.read()
    record = actual
    pending = _pending_auto_retirement is not None
    if pending:
        # Private admission only: never convert the actual WAL into a
        # globally committed record, never enable force/cleanup here.
        if (type(actual) is not dict or actual != _pending_auto_retirement or
                actual.get("phase") != RUNNING_AUTO_RETIRING or allow_force_intent or
                ("stop_cleanup" in actual) != cleanup):
            raise SharedOperationError("RUNNING Auto pending Stop scope refused")
        _validate_record(actual)
        record = actual["running_auto_retirement"]["previous_record"]
        if cleanup:
            record = {**record, "stop_cleanup": actual["stop_cleanup"]}
    if (type(record) is not dict or record.get("phase") != "committed" or
            "found" in record or "failure" in record or
            type(record.get("manifest")) is not dict or
            record["manifest"].get("schema") != 2 or
            record.get("detail", {}).get("id") != operation):
        raise SharedOperationError("original schema2 committed Stop owner required")
    if ("stop_force" in record and not allow_force_intent) or (
            finalization and allow_force_intent and "stop_force" not in record):
        raise SharedOperationError("original Stop force intent requires protected recovery")
    if ("stop_cleanup" in record) != cleanup:
        raise SharedOperationError("original Stop cleanup requires protected recovery")
    detail, pin = record["detail"], record["manifest"]
    old_work = WORK / operation
    scope = {"_pending_auto_retirement": actual} if pending else {}

    def observe():
        require_lifecycle_lock()
        if store.read() != actual:
            raise SharedOperationError("original schema2 Stop journal changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        if pending:
            verify_original_operation_pins(record=actual, parent=WORK, owner_uid=0)
        root = json.loads(_verify_original_pinned_root(
            detail=detail, binding=pin, parent=WORK, owner_uid=0))
        if (root["service"]["enabled"] is not True or
                root["service"]["target_mode"] != "auto"):
            raise SharedOperationError("original schema2 Auto root required")
        terminal_ready = (Path("/var/db/zapret2/auto-detect-epochs") /
                          operation / "learning-retirement" / "ready.json")
        # This is the sole schema3 post-P1 Stop exception to raw full-tree
        # equality. It STILL proves the entire tree and original full ACK;
        # a forged, interrupted or foreign terminal always refuses.
        def original_incomplete_p1_cleanup_preview():
            # Preserve the pre-existing independent post-P1/empty-IPFW
            # cleanup witness. It is not a fallback for ordinary partial
            # Stop, no-checkpoint phases or an unverified kernel.
            if (pending or not finalization or not cleanup):
                raise SharedOperationError("original Stop cleanup-only scope required")
            manifest = shared_release_manifest(old_work / "release")
            if (manifest["rule_base"], manifest["rule_max"]) != (19000, 19099):
                raise SharedOperationError("original Stop preview range changed")
            empty = {"rule_base": manifest["rule_base"], "rule_max": manifest["rule_max"],
                     "rules": {}, "tables": {}}
            adapter = FreeBSDIPFWAdapter(manifest["rule_base"], manifest["rule_max"])
            verify_prior_state(adapter, empty, empty)
            exited = attest_learning_stop_finalization(operation)
            if (store.read() != actual or
                    any(record["stop_cleanup"][key] != getattr(exited, key)
                        for key in ("operation_id", "candidate_sha256", "pid",
                                    "started", "argv_sha256", "epoch_sha256"))):
                raise SharedOperationError("original Stop preview owner changed")
            from auto_detect_original_lock_handoff import preview_native_stopped_learning_cleanup
            physical = preview_native_stopped_learning_cleanup(operation)
            verify_prior_state(adapter, empty, empty)
            if attest_learning_stop_finalization(operation) != exited or store.read() != actual:
                raise SharedOperationError("original Stop preview owner raced")
            return physical

        if not (pending or continuation or finalization or cleanup or allow_force_intent):
            # RUNNING committed Auto: retained original FD9/P2a/Config preview.
            physical = _bound_fd9_running_acked_tree(
                operation, old_work, COMMON_ACTIVE, owner_uid=0)
        elif finalization and cleanup and _exists(terminal_ready):
            if pending:
                raise SharedOperationError("pending RUNNING Auto terminal retirement requires dedicated proof")
            physical = _native_bound_terminal_acked_tree(
                operation, detail["candidate"], old_work, COMMON_ACTIVE, 0)
        elif not pending and not allow_force_intent and (continuation or finalization):
            # A monitor-less child or exited generation must never borrow the
            # former RUNNING preview. Its separate original exact Stop phase
            # witness is proved under FD9/P2a/Config FD4 and all target locks.
            from auto_detect_original_lock_handoff import OriginalLockRefused
            try:
                physical = _bound_fd9_stopping_acked_tree(
                    operation, old_work, COMMON_ACTIVE, owner_uid=0,
                    phase="partial" if continuation else "exited")
            except OriginalLockRefused:
                if not (finalization and cleanup):
                    raise
                # Existing independently qualified interrupted-P1 cleanup
                # remains eligible only AFTER full owned IPFW is empty.
                physical = original_incomplete_p1_cleanup_preview()
        else:
            from neutral_schema3_previous_physical import PreviousPhysicalRefused
            try:
                physical = _full_prior_tree(old_work, COMMON_ACTIVE, 0)
            except PreviousPhysicalRefused as exc:
                if str(exc) != "PREVIOUS_FULL_ACTIVE_TREE_CHANGED":
                    raise
                physical = original_incomplete_p1_cleanup_preview()
        if finalization:
            # No journaled cleanup checkpoint yet: only the COMPLETE
            # previous kernel image qualifies. Partial/empty external
            # edits must not masquerade as our interrupted removal.
            manifest = shared_release_manifest(old_work / "release")
            if not manifest["rules"]:
                raise SharedOperationError("original Stop finalization requires owned rules")
            adapter = FreeBSDIPFWAdapter(manifest["rule_base"], manifest["rule_max"])
            if cleanup:
                from voice_firewall_transaction import plan_original_stop_cleanup
                kernel = plan_original_stop_cleanup(adapter, manifest)
            else:
                verify_prior_state(adapter, manifest, manifest)
                kernel = None
            proof = (attest_learning_stop_finalization(operation, force=True)
                     if allow_force_intent else attest_learning_stop_finalization(operation, **scope))
            if (proof.operation_id != operation or
                    proof.candidate_sha256 != detail["candidate"] or store.read() != actual):
                raise SharedOperationError("original exited Stop owner changed")
            intent_key = "stop_cleanup" if cleanup else "stop_force" if allow_force_intent else None
            if intent_key and any(record[intent_key][key] != getattr(proof, key)
                                  for key in ("operation_id", "candidate_sha256", "pid",
                                              "started", "argv_sha256", "epoch_sha256")):
                raise SharedOperationError("original Stop cleanup/force owner changed")
            return physical, ("cleanup", kernel), proof
        if continuation:
            # The original monitor Stop has completed but the old child
            # is still live. Do NOT report a normal RUNNING/STOPPED owner.
            manifest = shared_release_manifest(old_work / "release")
            adapter = FreeBSDIPFWAdapter(manifest["rule_base"], manifest["rule_max"])
            verify_prior_state(adapter, manifest, manifest)
            proof = attest_learning_stop_continuation(operation, **scope)
            if (proof.operation_id != operation or
                    proof.candidate_sha256 != detail["candidate"] or store.read() != actual):
                raise SharedOperationError("original partial Stop owner changed")
            if "stop_force" in record:
                intent = record["stop_force"]
                if any(intent[key] != getattr(proof, key) for key in (
                        "operation_id", "candidate_sha256", "pid", "started",
                        "argv_sha256", "epoch_sha256")):
                    raise SharedOperationError("original Stop force intent owner changed")
            return physical, "partial-stop", proof
        if pending:
            # The original full warm preflight independently verifies saved
            # Config, engine, WAN, exact live process and epoch hash.
            if native_bound_start_preflight(operation, "strategies",
                    _running_auto_retirement=actual) != "running-auto-retirement-warm":
                raise SharedOperationError("RUNNING Auto pending Stop warm witness refused")
            return physical, "ready", actual["running_auto_retirement"]["running_proof_sha256"]
        state = examine_shared(record)
        if (type(state) is not dict or state.get("source") != "native-common" or
                state.get("state") not in ("ready", "stopped") or
                state.get("config_digest") != detail["candidate"]):
            raise SharedOperationError("original schema2 Stop runtime not verified")
        proof = (attest_learning_running_generation() if state["state"] == "ready"
                 else attest_learning_stopped_generation())
        if (proof.operation_id != operation or proof.generation != operation or
                proof.owner_candidate_sha256 != detail["candidate"] or
                store.read() != actual):
            raise SharedOperationError("original schema2 Stop owner changed")
        return physical, state["state"], proof
    first = observe()
    if observe() != first:
        raise SharedOperationError("original schema2 Stop owner raced")
    # The private writer consumes the SAME proof qualified with sealed
    # release and IPFW, not a separate later process-only observation.
    return first[2] if continuation or finalization else None


def _force_dead_to_cleanup(operation: str, store: SharedApplyOperation) -> None:
    """Existing journal CAS: exact force death -> existing cleanup intent."""
    from auto_detect_owner import CHILD_PID, _pid
    from voice_ipfw_adapter import require_lifecycle_lock
    before = store.read()
    if type(before) is not dict or "stop_force" not in before:
        raise SharedOperationError("original force intent missing")
    proof = native_bound_auto_stop_gate(operation, finalization=True, allow_force_intent=True)
    # daemon(8) may already have removed the file. Only a regular exact
    # protected stale file is eligible, after two death/ownership proofs.
    if CHILD_PID.exists() or CHILD_PID.is_symlink():
        def identity():
            meta = CHILD_PID.lstat()
            return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_uid,
                    meta.st_gid, meta.st_nlink, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)
        meta = identity()
        if _pid(CHILD_PID, 0) != proof.pid:
            raise SharedOperationError("original force stale PID file changed")
        if (native_bound_auto_stop_gate(operation, finalization=True,
                                        allow_force_intent=True) != proof or
                identity() != meta or _pid(CHILD_PID, 0) != proof.pid):
            raise SharedOperationError("original force stale PID file raced")
        try:
            os.kill(proof.pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise SharedOperationError("original force PID reused")
        CHILD_PID.unlink()
    if (native_bound_auto_stop_gate(operation, finalization=True, allow_force_intent=True) != proof or
            store.read() != before or CHILD_PID.exists() or CHILD_PID.is_symlink()):
        raise SharedOperationError("original force death changed")
    require_lifecycle_lock()
    value = dict(before["stop_force"], stage="cleanup",
                 seal_sha256=before["manifest"]["seal_sha256"])
    after = {key: val for key, val in before.items() if key != "stop_force"}
    store._persist_record({**after, "stop_cleanup": value})


def native_bound_stop_force(operation: str, action: str) -> str:
    """Private original Stop actuator extension, only after monitor Stop.

    No caller-supplied PID, timeout receipt or shell command can authorize
    KILL. The original launcher is invoked here and its typed timeout must
    match the same complete witness on both sides. Replay requires a fresh
    graceful attempt while the exact old child is alive.
    """
    import signal
    import subprocess
    import time
    from auto_detect_owner import StopContinuationProof, CHILD_EXEC, CHILD_PID
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            action not in ("live", "dead", "execute", "complete")):
        raise SharedOperationError("original FD9 explicit force required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("detail", {}).get("id") != operation or
            "stop_cleanup" in before):
        raise SharedOperationError("original force owner refused")
    if action == "dead":
        native_bound_auto_stop_gate(operation, finalization=True, allow_force_intent=True)
        return "dead"
    if action == "complete":
        _force_dead_to_cleanup(operation, store)
        return "recovered"
    first = native_bound_auto_stop_gate(operation, continuation=True, allow_force_intent=True)
    if type(first) is not StopContinuationProof or store.read() != before:
        raise SharedOperationError("original force live owner changed")
    if action == "live":
        return "live"
    # Delegate ordinary TERM and bounded wait to the ORIGINAL launcher.
    # Fixed installed paths, PID and birth from the immutable witness.
    # Do not inherit process-query overrides or user-selected programs.
    script_dir = "/usr/local/opnsense/scripts/OPNsense/Zapret"
    try:
        reply = subprocess.run(
            ["/bin/sh", "-c",
             'SCRIPT_DIR="$1"; DVTWS_BIN="$2"; '
             'COMMON_PS_BIN="$1/process_query.sh"; '
             '. "$1/backend/common.sh"; . "$1/backend/launcher.sh"; '
             'launcher_stop "$3" 5 classify-timeout "$4" "$5"',
             "original-force-graceful", script_dir, CHILD_EXEC, str(CHILD_PID),
             str(first.pid), first.started],
            env={"PATH": "/bin:/usr/bin:/sbin:/usr/sbin:/usr/local/bin",
                 "LC_ALL": "C", "ZAPRET_NATIVE_PS_BIN": "/bin/ps",
                 "ZAPRET_PROCESS_QUERY_SYSTEM": "FreeBSD"},
            capture_output=True, timeout=30, check=False, pass_fds=(9,))
    except subprocess.SubprocessError as exc:
        raise SharedOperationError("original force graceful transport unverified") from exc
    if reply.stdout or store.read() != before:
        raise SharedOperationError("original force graceful transport or owner changed")
    if reply.returncode == 0:
        if "stop_force" in before:
            _force_dead_to_cleanup(operation, store)
            return "recovered"
        return "graceful"
    if reply.returncode != 2:
        raise SharedOperationError("original force graceful Stop unverified")
    if native_bound_auto_stop_gate(operation, continuation=True, allow_force_intent=True) != first:
        raise SharedOperationError("original force TERM timeout owner changed")
    intent = store.record_bound_auto_force_intent(operation, first)
    require_lifecycle_lock()
    # The last complete native witness is in this same process, directly
    # before the single positive-PID signal. No broad process matcher.
    if (store.read() != intent or
            native_bound_auto_stop_gate(operation, continuation=True, allow_force_intent=True) != first):
        raise SharedOperationError("original force pre-signal owner changed")
    os.kill(first.pid, signal.SIGKILL)
    deadline = time.monotonic() + 5
    while True:
        try:
            os.kill(first.pid, 0)
        except ProcessLookupError:
            break
        if time.monotonic() >= deadline:
            raise SharedOperationError("original force death unverified")
        time.sleep(0.1)
    _force_dead_to_cleanup(operation, store)
    return "killed"


def native_bound_stop_cleanup(operation: str, action: str, *,
        _pending_auto_retirement: dict | None = None) -> None:
    """One original FD9 journal and existing firewall install/commit/retire.

    begin: fsync exact exited owner before the first IPFW deletion.
    inspect: read-only protected retry admission.
    resume: existing firewall actuator, exact remaining ordered suffix.
    finish: prove empty IPFW and original retirement before clearing intent.
    """
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import resume_original_stop_cleanup, verify_prior_state
    from shared_apply_seal import WORK
    from auto_detect_owner import StopFinalizationProof
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            action not in ("begin", "inspect", "resume", "finish")):
        raise SharedOperationError("original FD9 Stop cleanup required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    pending = _pending_auto_retirement is not None
    if pending:
        if (type(before) is not dict or before != _pending_auto_retirement or
                before.get("phase") != RUNNING_AUTO_RETIRING or action == "finish"):
            raise SharedOperationError("pending RUNNING Auto cleanup scope refused")
        _validate_record(before)
        owner = before["running_auto_retirement"]["previous_record"]
    else:
        owner = before
    if (type(before) is not dict or type(owner) is not dict or
            owner.get("detail", {}).get("id") != operation or
            ("stop_cleanup" in before) != (action != "begin")):
        # Bounded refusal metadata only; preserve the original predicate and error.
        record_ok = type(before) is dict
        owner_ok = type(owner) is dict
        detail = owner.get("detail") if owner_ok else None
        id_match = type(detail) is dict and detail.get("id") == operation
        checkpoint_present = "stop_cleanup" in before if record_ok else None
        print("STOP_CHECKPOINT_DIAG action=" + action +
              f" record_dict={record_ok} owner_dict={owner_ok} id_match={id_match}" +
              f" checkpoint_present={checkpoint_present} expected={action != 'begin'}",
              file=sys.stderr)
        raise SharedOperationError("original Stop cleanup checkpoint mismatch")
    scope = {"_pending_auto_retirement": before} if pending else {}
    proof = native_bound_auto_stop_gate(operation, finalization=True,
                                        cleanup=action != "begin", **scope)
    if type(proof) is not StopFinalizationProof or store.read() != before:
        raise SharedOperationError("original Stop cleanup owner raced")
    if action == "begin":
        value = {key: getattr(proof, key) for key in (
            "operation_id", "candidate_sha256", "pid", "started", "argv_sha256", "epoch_sha256")}
        value.update(schema=1, stage="cleanup", seal_sha256=owner["manifest"]["seal_sha256"],
                     observed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        written = {**before, "stop_cleanup": value}
        store._persist_record(written)
        if store.read() != written:
            raise SharedOperationError("original Stop cleanup durable readback refused")
        return
    if action == "inspect":
        return
    manifest = shared_release_manifest(WORK / operation / "release")
    adapter = FreeBSDIPFWAdapter(manifest["rule_base"], manifest["rule_max"],
                                allow_mutations=action == "resume")
    empty = {"rule_base": manifest["rule_base"], "rule_max": manifest["rule_max"],
             "rules": {}, "tables": {}}
    require_lifecycle_lock()
    if store.read() != before:
        raise SharedOperationError("original Stop cleanup journal changed")
    if action == "resume":
        resume_original_stop_cleanup(adapter, manifest)
        if (native_bound_auto_stop_gate(operation, finalization=True, cleanup=True, **scope) != proof or
                store.read() != before):
            raise SharedOperationError("original Stop cleanup owner changed after IPFW")
        verify_prior_state(adapter, empty, empty)
        return
    # Verify the original terminal retirement independently, not the exit
    # status of a caller-provided worker or an untrusted ready.json alone.
    import contextlib
    import io
    from auto_detect_minute import native_retired_ready
    verify_prior_state(adapter, empty, empty)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        rc = native_retired_ready()
    if rc != 0 or output.getvalue().splitlines() != ["auto-detect-retire=ready"]:
        raise SharedOperationError("original Stop cleanup retirement incomplete")
    if (native_bound_auto_stop_gate(operation, finalization=True, cleanup=True) != proof or
            store.read() != before):
        raise SharedOperationError("original Stop cleanup terminal owner changed")
    verify_prior_state(adapter, empty, empty)
    store._persist_record({key: val for key, val in before.items() if key != "stop_cleanup"})


def _observe_pending_auto_retirement(store, record: dict, scope) -> tuple:
    """Same original FD9 detached/Config preimage before and after retirement."""
    from auto_detect_origin_map import _capture_file, verify_learning_changed_successor
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _present, _reject_cold_recovery_residue)
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    previous = record["previous"]
    candidate = record["detail"]
    marker = record["running_auto_retirement"]
    operation = candidate["id"]
    work = WORK / operation
    require_lifecycle_lock()
    if scope.read_record() != record or store.read() != record:
        raise SharedOperationError("pending Auto retirement journal changed")
    proof = scope()
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    _reject_cold_recovery_residue(COMMON_ACTIVE)
    name = COMMON_ACTIVE.name
    if any(_present(item) for item in (
            EPOCH_ROOT / operation,
            COMMON_ACTIVE.parent / f".{name}.stage.{operation}",
            COMMON_ACTIVE.parent / f".{name}.old.{operation}",
            COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{operation}")):
        raise SharedOperationError("pending Auto candidate physical transition residue")
    sealed = verify_seal(work, owner=0)
    raw = _capture_file(work / SEAL, 1024, 0)
    if (json.loads(raw) != sealed or
            hashlib.sha256(raw).hexdigest() != marker["candidate_seal_sha256"]):
        raise SharedOperationError("pending Auto retirement candidate seal changed")
    verify_learning_changed_successor(
        WORK / previous["id"], work, previous["candidate"], candidate["candidate"])
    config = _native_preflight(operation, "strategies")
    _qualified_config(config, candidate, True)
    if (verify_seal(work, owner=0) != sealed or
            _native_preflight(operation, "strategies") != config or
            scope() != proof or store.read() != record):
        raise SharedOperationError("pending Auto retirement preimage raced")
    return proof, raw, config



def native_bound_pending_auto_retire(operation: str) -> dict:
    """Finish the exact RUNNING Auto predecessor after durable exited Stop.

    Original FD9 remains held. A partial owned IPFW suffix may resume only
    through the existing Stop cleanup actuator and its full prior-tree gate.
    Once IPFW is empty, do not replay physical cleanup against a post-P1
    managed tree: use original P1/ACK and retirement recovery. This returns
    the SAME still-pending WAL, never a terminal owner or activation grant.
    """
    import contextlib
    import io
    from auto_detect_owner import PendingAutoLearningScope
    from auto_detect_minute import native_retire_once, native_retired_ready
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock, FreeBSDIPFWAdapter, shared_release_manifest
    from voice_firewall_transaction import plan_original_stop_cleanup

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("pending Auto retirement requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != RUNNING_AUTO_RETIRING or
            record.get("detail", {}).get("id") != operation or "stop_cleanup" not in record):
        raise SharedOperationError("pending Auto retirement requires exact exited cleanup")
    _validate_record(record)
    scope = PendingAutoLearningScope.from_record(record)
    def observe():
        return _observe_pending_auto_retirement(store, record, scope)

    initial = observe()
    if observe() != initial:
        raise SharedOperationError("pending Auto retirement preimage changed")
    manifest = shared_release_manifest(WORK / scope.generation / "release")
    if (manifest["rule_base"], manifest["rule_max"]) != (19000, 19099):
        raise SharedOperationError("pending Auto original IPFW range changed")
    # Read-only ordered suffix census. Foreign state raises; no catch-and-
    # retry fallback. A fully empty original range skips the actuator even
    # after legitimate managed HOSTLIST postimages replace the old seal.
    remaining, tables = plan_original_stop_cleanup(
        FreeBSDIPFWAdapter(19000, 19099), manifest)
    if remaining["rules"] or tables:
        native_bound_stop_cleanup(scope.generation, "resume",
                                  _pending_auto_retirement=record)
    if scope.require_empty_ipfw() != initial[0] or observe() != initial:
        raise SharedOperationError("pending Auto retirement cleanup raced")

    # Same existing Stop budget. Only exact bounded original receipts are
    # accepted, never a failed command or a caller-provided idle marker.
    for _ in range(16):
        if scope.require_empty_ipfw() != initial[0]:
            raise SharedOperationError("pending Auto retirement owner changed")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            rc = native_retire_once(_pending_auto_scope=scope)
        if rc != 0:
            raise SharedOperationError("pending Auto original retirement refused")
        receipt = output.getvalue().splitlines()
        if receipt == ["auto-detect-retire=processed"]:
            continue
        if receipt != ["auto-detect-retire=idle"]:
            raise SharedOperationError("pending Auto retirement receipt refused")
        ready = io.StringIO()
        with contextlib.redirect_stdout(ready):
            rc = native_retired_ready(_pending_auto_scope=scope)
        if rc != 0 or ready.getvalue().splitlines() != ["auto-detect-retire=ready"]:
            raise SharedOperationError("pending Auto terminal retirement incomplete")
        if scope.require_empty_ipfw() != initial[0] or observe() != initial:
            raise SharedOperationError("pending Auto terminal retirement owner raced")
        return record
    raise SharedOperationError("pending Auto original retirement budget exhausted")


def native_bound_pending_auto_record_prepared(operation: str) -> dict:
    """One exact retired RUNNING -> PREPARED handoff, no physical mutation.

    Re-attest original terminal archive, global FD census, full ACK/Found
    projection and idle producer. Do not clear the RUNNING obligation or
    project the historical owner into a generic committed record.
    """
    import contextlib
    import io
    from auto_detect_owner import PendingAutoLearningScope
    from auto_detect_origin_map import observe_retired_managed_postimages
    from auto_detect_minute import native_retired_ready
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, PRODUCER_ROOT, _retired_ready_digest, _verify_retired_history,
        _verify_idle_producer)
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("RUNNING Auto handoff requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != RUNNING_AUTO_RETIRING or
            record.get("detail", {}).get("id") != operation or "stop_cleanup" not in record):
        raise SharedOperationError("RUNNING Auto handoff requires exact exited cleanup")
    _validate_record(record)
    scope = PendingAutoLearningScope.from_record(record)
    previous = record["previous"]
    def observe():
        before = _observe_pending_auto_retirement(store, record, scope)
        if scope.require_empty_ipfw() != before[0]:
            raise SharedOperationError("RUNNING Auto handoff owner changed")
        tree = _native_bound_terminal_acked_tree(
            previous["id"], previous["candidate"], WORK / previous["id"],
            COMMON_ACTIVE, 0, _pending_auto_scope=scope)
        pins = observe_retired_managed_postimages(
            WORK / previous["id"], COMMON_ACTIVE, tree, owner=0)
        queue, receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise SharedOperationError("RUNNING Auto handoff original queue scope refused")
        with queue.exclusive(existing_only=True):
            ready = _retired_ready_digest(EPOCH_ROOT, previous["id"], 0)
            _verify_retired_history(record, queue, receipts, ready)
            idle = _verify_idle_producer(queue, receipts)
            _stopped_idle_producer_digest(idle)
            if _retired_ready_digest(EPOCH_ROOT, previous["id"], 0) != ready:
                raise SharedOperationError("RUNNING Auto handoff archive raced")
        if (scope.require_empty_ipfw() != before[0] or
                _observe_pending_auto_retirement(store, record, scope) != before):
            raise SharedOperationError("RUNNING Auto handoff preimage raced")
        return before, tree, ready, idle, pins

    # Read-only original terminal readiness includes physical P2b census.
    # No new retirement/P1 attempt is authorized by this handoff.
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        rc = native_retired_ready(_pending_auto_scope=scope)
    if rc != 0 or output.getvalue().splitlines() != ["auto-detect-retire=ready"]:
        raise SharedOperationError("RUNNING Auto handoff terminal retirement required")
    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("RUNNING Auto handoff evidence changed")
    result = {"schema": SCHEMA, "phase": "prepared", "detail": record["detail"],
              "previous": previous, "previous_manifest": record["previous_manifest"],
              "running_auto_origin": {"schema": 2,
                  "retirement": record["running_auto_retirement"],
                  "cleanup": record["stop_cleanup"], "wal_sha256": scope.wal_sha256,
                  "retired_tree_sha256": first[1], "retired_ready_sha256": first[2],
                  "idle_producer": [list(row) for row in first[3]],
                  "retired_postimages": [list(row) for row in first[4]]}}
    _validate_record(result)
    require_lifecycle_lock()
    if store.read() != record:
        raise SharedOperationError("RUNNING Auto handoff journal changed before fsync")
    store._persist_record(result)
    if store.read() != result:
        raise SharedOperationError("RUNNING Auto handoff durable readback refused")
    return result



def native_bound_running_auto_recovery_gate(operation: str, *, transferred: bool = False,
                                             retry_restored: bool = False,
                                             cold_absent: bool = False) -> tuple:
    """Original old Config + retired full tree and physical archive proof.

    Only an exact preactivation abort or already restored old image may
    reach this gate. No candidate process/epoch/rename residue is ignored.
    Returns the actual preserved managed postimage hashes for a *fresh*
    recovery candidate; does not modify any seal or authorize a launcher.
    """
    from auto_detect_owner import RetiredRunningAutoScope
    from auto_detect_origin_map import _capture_file, verify_learning_changed_successor
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_learning_retirement import retired_learning_stopped
    from auto_detect_fd import _probe_original_inode
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, PRODUCER_ROOT, _retired_ready_digest, _verify_idle_producer,
        _verify_retired_history, _present, _reject_cold_recovery_residue)
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from shared_apply_seal import WORK, SEAL, MAX_BYTES, verify_seal, _release_hash
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("RUNNING Auto recovery requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(transferred) is not bool or type(retry_restored) is not bool or
            type(cold_absent) is not bool or (cold_absent and not transferred) or
            (transferred and retry_restored) or type(record) is not dict or
            record["detail"]["id"] != operation or "running_auto_origin" not in record or
            _running_auto_recovery_attempt(record) != (transferred or retry_restored) or
            (transferred and (record["phase"] != "prepared" or "manifest" in record)) or
            (retry_restored and (record["phase"] != RUNNING_AUTO_RESTORE_REQUIRED or "manifest" not in record)) or
            (not transferred and not retry_restored and
             record["phase"] not in ("prepared", RUNNING_AUTO_RESTORE_REQUIRED))):
        raise SharedOperationError("RUNNING Auto recovery exact stopped obligation required")
    _validate_record(record)
    scope = (RetiredRunningAutoScope.from_record(record, cold_absent=True)
             if cold_absent else RetiredRunningAutoScope.from_record(record))
    marker = record["running_auto_origin"]
    prior, detail = record["previous"], record["detail"]
    old, work = WORK / prior["id"], WORK / operation

    def observe():
        require_lifecycle_lock()
        if scope.read_record() != record or store.read() != record:
            raise SharedOperationError("RUNNING Auto recovery WAL changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        sealed = verify_seal(work, owner=0)
        raw = _capture_file(work / SEAL, 1024, 0)
        if (json.loads(raw) != sealed or hashlib.sha256(raw).hexdigest() !=
                _running_auto_candidate_seal_sha256(record)):
            raise SharedOperationError("RUNNING Auto recovery failed candidate seal changed")
        if not _running_auto_retired_projection(record):
            verify_learning_changed_successor(old, work, detail["base"], detail["candidate"])
        # Exact native base classification: no save or restoration of Config
        # through a second writer. A candidate-image/foreign image refuses.
        config = _native_preflight(operation, "strategies")
        _qualified_config(config, detail, True)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        name = COMMON_ACTIVE.name
        if any(_present(item) for item in (
                EPOCH_ROOT / operation,
                COMMON_ACTIVE.parent / f".{name}.stage.{operation}",
                COMMON_ACTIVE.parent / f".{name}.old.{operation}",
                COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{operation}")):
            raise SharedOperationError("RUNNING Auto recovery candidate residue")
        proof = scope.require_empty_ipfw()
        tree = _native_bound_terminal_acked_tree(
            prior["id"], prior["candidate"], old, COMMON_ACTIVE, 0,
            _retired_auto_scope=scope)
        if tree != marker["retired_tree_sha256"]:
            raise SharedOperationError("RUNNING Auto recovery retired tree changed")
        # A future fresh immutable successor must preserve these exact two
        # managed postimages, including legitimate P1 updates. Full-tree
        # equality to the ACK-qualified digest prevents a subset bypass.
        postimages = tuple((path, hashlib.sha256(
            _capture_file(COMMON_ACTIVE / path, MAX_BYTES, 0)).hexdigest())
            for path in ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt"))
        if (marker["schema"] == 2 and
                postimages != tuple(tuple(row) for row in marker["retired_postimages"])):
            raise SharedOperationError("RUNNING Auto recovery retired managed pins changed")
        if _release_hash(COMMON_ACTIVE, 0) != tree:
            raise SharedOperationError("RUNNING Auto recovery managed tree raced")
        if _running_auto_retired_projection(record):
            # Independently re-observe the retired ACK image before using it
            # to verify the transferred immutable successor. In schema 2
            # the same pair must also match the original durable WAL pins.
            from auto_detect_origin_map import verify_learning_retired_successor
            if verify_learning_retired_successor(old, work, detail["base"], detail["candidate"],
                    tree, retired_postimages=postimages) != postimages:
                raise SharedOperationError("RUNNING Auto recovery successor managed pins changed")
        queue, receipts = _original_epoch_queue()
        if queue.root != PRODUCER_ROOT or queue.uid != 0 or receipts.root != EPOCH_ROOT:
            raise SharedOperationError("RUNNING Auto recovery queue scope refused")
        with queue.exclusive(existing_only=True):
            def inspect(path, device, inode, *, owner, writer_gid):
                return _probe_original_inode(path, device, inode, owner=owner,
                    writer_gid=writer_gid, attest_owner=lambda: scope.require_empty_ipfw().owner == owner)
            ready = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
            idle = _verify_idle_producer(queue, receipts)
            _verify_retired_history(record, queue, receipts, ready)
            if (ready != marker["retired_ready_sha256"] or
                    idle != tuple(tuple(row) for row in marker["idle_producer"]) or
                    not retired_learning_stopped(receipts, queue, proof, old,
                        attest=scope.require_empty_ipfw, inspect=inspect, repair=False) or
                    _retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != ready or
                    _verify_idle_producer(queue, receipts) != idle):
                raise SharedOperationError("RUNNING Auto recovery retirement changed")
        if (scope.require_empty_ipfw() != proof or store.read() != record or
                verify_seal(work, owner=0) != sealed or
                _native_preflight(operation, "strategies") != config or
                _release_hash(COMMON_ACTIVE, 0) != tree):
            raise SharedOperationError("RUNNING Auto recovery preimage raced")
        return proof, tree, ready, idle, postimages, config

    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("RUNNING Auto recovery evidence changed")
    return first


def native_bound_running_auto_rearm_restored(operation: str) -> dict:
    """One new Start may rearm only a proven pristine restored saved attempt.

    The failed changed Apply and immutable saved recovery pins remain in
    the original WAL. No fresh ID, recursive history or root mutation.
    The restore-required phase is written by the joined explicit failure
    path only after physical rollback and zero-cut/pristine attestation.
    This gate independently repeats all native stopped evidence. Rearming
    is NOT launch authorization: the original joined Start must reattest
    FD9/FD3/FD4 and persist ACTIVATING before its single physical actuator.
    """
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("RUNNING Auto restored rearm requires root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (not _running_auto_recovery_attempt(before) or
            before["phase"] != RUNNING_AUTO_RESTORE_REQUIRED or
            before["detail"]["id"] != operation or "manifest" not in before):
        raise SharedOperationError("RUNNING Auto restored rearm requires exact bound obligation")
    _validate_record(before)
    first = native_bound_running_auto_recovery_gate(operation, retry_restored=True)
    if (native_bound_running_auto_recovery_gate(operation, retry_restored=True) != first or
            store.read() != before):
        raise SharedOperationError("RUNNING Auto restored rearm evidence changed")
    result = {**before, "phase":"prepared"}
    _validate_record(result)
    verify_original_operation_pins(record=before, parent=WORK, owner_uid=0)
    require_lifecycle_lock()
    if store.read() != before:
        raise SharedOperationError("RUNNING Auto restored rearm owner changed")
    store._persist_record(result)
    if store.read() != result:
        raise SharedOperationError("RUNNING Auto restored rearm readback refused")
    verify_original_operation_pins(record=result, parent=WORK, owner_uid=0)
    return result


def native_bound_running_auto_abort_prepared(operation: str) -> dict:
    """Keep the original RUNNING obligation on a preactivation refusal."""
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record["phase"] != "prepared" or
            "running_auto_origin" not in record or record["detail"]["id"] != operation):
        raise SharedOperationError("RUNNING Auto preactivation abort scope refused")
    first = native_bound_running_auto_recovery_gate(operation)
    if native_bound_running_auto_recovery_gate(operation) != first or store.read() != record:
        raise SharedOperationError("RUNNING Auto preactivation abort raced")
    result = {**record, "phase": RUNNING_AUTO_RESTORE_REQUIRED}
    _validate_record(result)
    require_lifecycle_lock()
    if store.read() != record:
        raise SharedOperationError("RUNNING Auto preactivation abort journal changed")
    store._persist_record(result)
    if store.read() != result:
        raise SharedOperationError("RUNNING Auto preactivation abort readback refused")
    return result


def native_bound_running_auto_rebuild_gate(operation: str, fresh: str,
                                              *, sealed: bool = False) -> None:
    """Same schedule edit after retirement, preserving the ACK-qualified P1 tree.

    Reuse the original detached PHP stage, renderer and immutable seal;
    neither the old candidate nor the saved Config is edited by this gate.
    """
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            any(type(value) is not str or not OP_ID.fullmatch(value) for value in (operation, fresh)) or
            operation == fresh or type(sealed) is not bool):
        raise SharedOperationError("RUNNING Auto rebuild requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != "prepared" or
            record["detail"]["id"] != operation or "running_auto_origin" not in record or
            "manifest" in record or
            {"rebuilt","recovery"} & record["running_auto_origin"].keys() or
            fresh in (record["previous"]["id"],
                (record["running_auto_origin"]["retirement"]["previous_record"].get("previous") or {}).get("id"))):
        raise SharedOperationError("RUNNING Auto rebuild requires exact unbound retired intention")
    _validate_record(record)
    detail = record["detail"]
    old, initial, work = WORK / record["previous"]["id"], WORK / operation, WORK / fresh
    history = native_bound_running_auto_recovery_gate(operation)

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("RUNNING Auto rebuild journal changed")
        regular(WORK, 0, directory=True)
        regular(work, 0, directory=True)
        if not sealed and set(os.listdir(work)) != {"candidate.xml", "plan.json"}:
            raise SharedOperationError("RUNNING Auto rebuild requires fresh detached files")
        plan = _capture_file(work / "plan.json", 65536, 0)
        xml = _capture_file(work / "candidate.xml", 16777216, 0)
        if (plan != _capture_file(initial / "plan.json", 65536, 0) or
                xml != _capture_file(initial / "candidate.xml", 16777216, 0)):
            raise SharedOperationError("RUNNING Auto rebuild intended Config changed")
        _changed_auto_plan_scope(json.loads(plan), detail["base"])
        config = _native_preflight(fresh, "strategies")
        _qualified_config(config, detail, True)
        if config != history[5]:
            raise SharedOperationError("RUNNING Auto rebuild original Config observation changed")
        signature = None
        if sealed:
            signature = verify_seal(work, owner=0)
            if (verify_learning_retired_successor(old, work, detail["base"], detail["candidate"],
                                                  history[1], retired_postimages=history[4]) != history[4] or
                    verify_seal(work, owner=0) != signature):
                raise SharedOperationError("RUNNING Auto rebuild lost retired postimages")
        if (_capture_file(work / "plan.json", 65536, 0) != plan or
                _capture_file(work / "candidate.xml", 16777216, 0) != xml or
                _capture_file(initial / "plan.json", 65536, 0) != plan or
                _capture_file(initial / "candidate.xml", 16777216, 0) != xml or
                _native_preflight(fresh, "strategies") != config or store.read() != record):
            raise SharedOperationError("RUNNING Auto rebuild source raced")
        return plan, xml, config, signature

    first = observe()
    if (observe() != first or native_bound_running_auto_recovery_gate(operation) != history or
            store.read() != record):
        raise SharedOperationError("RUNNING Auto rebuild evidence raced")


def native_bound_running_auto_rebuild_record_prepared(operation: str, fresh: str) -> dict:
    """Transfer the exact unbound original intention after P1; one WAL CAS."""
    from auto_detect_origin_map import _capture_file
    from auto_detect_owner import PendingAutoLearningScope
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            any(type(value) is not str or not OP_ID.fullmatch(value) for value in (operation, fresh)) or
            operation == fresh):
        raise SharedOperationError("RUNNING Auto rebuild transfer requires original FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before.get("phase") != "prepared" or
            before["detail"]["id"] != operation or "running_auto_origin" not in before or
            "manifest" in before or {"rebuilt","recovery"} & before["running_auto_origin"].keys()):
        raise SharedOperationError("RUNNING Auto rebuild transfer requires original unbound intention")
    _validate_record(before)
    work = WORK / fresh

    def observe():
        require_lifecycle_lock()
        if store.read() != before:
            raise SharedOperationError("RUNNING Auto rebuild transfer journal changed")
        native_bound_running_auto_rebuild_gate(operation, fresh, sealed=True)
        sealed = verify_seal(work, owner=0)
        raw = _capture_file(work / SEAL, 1024, 0)
        if (json.loads(raw) != sealed or sealed.get("id") != fresh or
                verify_seal(work, owner=0) != sealed or store.read() != before):
            raise SharedOperationError("RUNNING Auto rebuild transfer seal changed")
        return hashlib.sha256(raw).hexdigest()

    first = observe()
    if observe() != first or store.read() != before:
        raise SharedOperationError("RUNNING Auto rebuild transfer evidence raced")
    result = {**before, "detail": {**before["detail"], "id": fresh},
              "running_auto_origin": {**before["running_auto_origin"],
                  "rebuilt": {"schema": 1, "original_detail": before["detail"],
                              "prepared_wal_sha256": PendingAutoLearningScope._digest(before),
                              "candidate_seal_sha256": first}}}
    _validate_record(result)
    verify_original_operation_pins(record=result, parent=WORK, owner_uid=0)
    require_lifecycle_lock()
    if store.read() != before:
        raise SharedOperationError("RUNNING Auto rebuild transfer pre-fsync race")
    store._persist_record(result)
    if store.read() != result:
        raise SharedOperationError("RUNNING Auto rebuild transfer readback refused")
    verify_original_operation_pins(record=result, parent=WORK, owner_uid=0)
    return result



def native_bound_auto_remove_recovery_candidate_gate(operation: str, fresh: str,
                                                     *, sealed: bool = False) -> None:
    """Qualify a fresh detached saved-Config successor of restored Auto Remove.

    The pending original WAL remains authoritative. Never select the old or
    retired trial as a committed owner. Do not write a WAL, bind, or Start.
    The original Config/P2a/target-locked reader proves the complete restored
    layout, both archives, Found, idle producer, all-PID FD census and all
    original resource inodes before and after the detached source checks.
    """
    from auto_detect_effective_known import native_auto_remove_restore_tree_original_fd9
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present
    from neutral_schema3_saved_wan_preimage import _native_preflight
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            any(type(value) is not str or not OP_ID.fullmatch(value) for value in (operation,fresh)) or
            type(sealed) is not bool or operation == fresh):
        raise SharedOperationError("Auto Remove recovery candidate scope refused")
    require_lifecycle_lock()
    record = native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True)
    if record["phase"] != AUTO_REMOVE_TREE_RESTORED or fresh == record["previous"]["id"]:
        raise SharedOperationError("Auto Remove recovery requires returned original tree")
    marker = record["auto_remove_restore"]
    prior = record["previous"]
    digest = prior["candidate"]
    work, old = WORK / fresh, WORK / prior["id"]
    expected_managed = tuple((name,after) for name,_,after in marker["managed_postimages"])
    expected_config = {"result":"prepared","snapshot":digest,"enabled":"1",
                       "changes":0,"base":digest,"candidate":digest,"fields":[]}

    def history():
        require_lifecycle_lock()
        if (native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True) != record or
                native_auto_remove_restore_tree_original_fd9(operation,verify_only=True) !=
                {"result":"resources-qualified","id":operation} or
                native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True) != record):
            raise SharedOperationError("Auto Remove recovery restored proof changed")

    def observe():
        require_lifecycle_lock()
        if native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True) != record:
            raise SharedOperationError("Auto Remove recovery candidate WAL changed")
        regular(WORK,0,directory=True)
        regular(work,0,directory=True)
        name = COMMON_ACTIVE.name
        if any(_present(path) for path in (EPOCH_ROOT/fresh,
                COMMON_ACTIVE.parent/f".{name}.stage.{fresh}",
                COMMON_ACTIVE.parent/f".{name}.old.{fresh}",
                COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{fresh}")):
            raise SharedOperationError("Auto Remove recovery fresh generation residue")
        if not sealed and set(os.listdir(work)) != {"candidate.xml","plan.json"}:
            raise SharedOperationError("Auto Remove recovery detached source required")
        plan = _capture_file(work/"plan.json",65536,0)
        xml = _capture_file(work/"candidate.xml",16777216,0)
        live = _capture_file(CONFIG_PATH,16777216)
        _saved_start_plan_scope(json.loads(plan),digest)
        config = _native_preflight(fresh,"strategies")
        if live != xml or config != expected_config:
            raise SharedOperationError("Auto Remove recovery saved Config changed")
        signature = None
        if sealed:
            signature = verify_seal(work,owner=0)
            if (verify_learning_retired_successor(old,work,digest,digest,
                    marker["restored_tree_sha256"]) != expected_managed or
                    verify_seal(work,owner=0) != signature):
                raise SharedOperationError("Auto Remove recovery successor lost managed data")
        if (_capture_file(work/"plan.json",65536,0) != plan or
                _capture_file(work/"candidate.xml",16777216,0) != xml or
                _capture_file(CONFIG_PATH,16777216) != live or
                _native_preflight(fresh,"strategies") != config or
                native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True) != record):
            raise SharedOperationError("Auto Remove recovery candidate sources raced")
        return plan,xml,config,signature

    history()
    first=observe()
    if observe() != first:
        raise SharedOperationError("Auto Remove recovery candidate evidence raced")
    history()
    if observe() != first:
        raise SharedOperationError("Auto Remove recovery candidate changed after history")



def _attest_auto_remove_returned_history(actual: dict, history: dict) -> dict:
    """Correlate the actual WAL with original returned inodes; no fake owner.

    For a transfer candidate history is still the actual checkpoint. For a
    transferred record it is strictly the nested historical snapshot. Neither
    can grant a physical Start; no lock is acquired recursively here.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
        raise SharedOperationError("Auto Remove returned history owner required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    _validate_record(actual)
    _validate_record(history)
    if (history["phase"] != AUTO_REMOVE_TREE_RESTORED or
            (actual != history and (actual["phase"] not in AUTO_REMOVE_RECOVERY_PHASES or
             actual["auto_remove_recovery"]["restored_record"] != history)) or
            store.read() != actual):
        raise SharedOperationError("Auto Remove returned history scope refused")
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_auto_remove_returned_resources
    old = {key:history["previous"][key] for key in ("id","page","candidate")}

    def observe():
        require_lifecycle_lock()
        witness = attest_auto_remove_returned_resources(
            Path("/usr/local/etc/zapret2"),Path("/var/db/zapret2-restyle/extra-resources"))
        if (witness["owner"] != old or
                set(witness["locations"].values()) != {"live"} or
                witness["journal"].get("phase") != "restarting" or
                witness["journal"].get("rollback_intent") is not True or
                store.read() != actual):
            raise SharedOperationError("Auto Remove returned history lineage changed")
        _remove_trial_binding(witness["journal"],history["detail"],bound=True,
                              manifest=history["manifest"],native=True)
        # The only admissible journal extension is the exact current
        # EPOCH_FINALIZING handoff. Compare original history without it.
        correlated = witness
        if "auto_remove_handoff" in witness["journal"]:
            if (actual["phase"] != AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING or
                    witness["journal"]["auto_remove_handoff"] != _auto_remove_recovery_handoff_pin(actual)):
                raise SharedOperationError("Auto Remove returned history foreign handoff")
            correlated = {**witness,"journal":{key:value for key,value in witness["journal"].items()
                if key != "auto_remove_handoff"}}
        if (_auto_remove_resource_scope_sha256(history,correlated) !=
                history["auto_remove_restore"]["resource_scope_sha256"]):
            raise SharedOperationError("Auto Remove returned history resource changed")
        return witness

    first=observe()
    if observe()!=first or store.read()!=actual:
        raise SharedOperationError("Auto Remove returned history raced")
    return first


def native_pin_auto_remove_recovery_handoff_locked(record: dict, *, config_fd: int,
                                                    config_digest: str, queue_fd: int) -> dict:
    """Durably correlate the new RUNNING owner before dropping WAL history.

    No terminal write, physical transition, resource cleanup or Config save.
    Only the original resource journal writer records the handoff.
    """
    from auto_detect_post_drop import native_attest_auto_remove_recovery_running_locked
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove handoff lock scope refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or store.read() != record or
            record["phase"] != AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING or
            config_digest != record["detail"]["candidate"]):
        raise SharedOperationError("Auto Remove handoff WAL scope refused")
    pin = _auto_remove_recovery_handoff_pin(record)
    history = record["auto_remove_recovery"]["restored_record"]
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import _pin_auto_remove_recovery_handoff
    def observe():
        witness = _attest_auto_remove_returned_history(record,history)
        proof = native_attest_auto_remove_recovery_running_locked(record,
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if store.read() != record or _attest_auto_remove_returned_history(record,history) != witness:
            raise SharedOperationError("Auto Remove handoff evidence raced")
        return proof,witness
    first,witness = observe()
    expected = {**witness,"journal":{**witness["journal"],"auto_remove_handoff":pin}}
    def attest():
        proof,current = observe()
        return proof == first and current in (witness,expected)
    result = _pin_auto_remove_recovery_handoff(Path("/usr/local/etc/zapret2"),
        Path("/var/db/zapret2-restyle/extra-resources"),pin=pin,attest=attest)
    if result != expected or observe() != (first,expected):
        raise SharedOperationError("Auto Remove handoff readback uncertain")
    return pin


def _native_finish_auto_remove_recovery_committed_locked(record: dict, *, config_fd: int,
                                                         config_digest: str, queue_fd: int) -> dict:
    """Private terminal writer; only after the durable resource handoff.

    The pending record is the actual WAL until the single original writer
    publishes its exact terminal projection. After publication only actual
    committed-owner inspection is used; lost readback is not a rollback.
    No resource cleanup, launch or public dispatcher admission here.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import (native_attest_auto_remove_recovery_running_locked,
        _attest_auto_remove_recovery_committed_locked)
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove terminal lock scope refused")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or store.root != DEFAULT_ROOT or store.owner != 0 or
            store.read() != record or record["phase"] != AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING or
            config_digest != record["detail"]["candidate"]):
        raise SharedOperationError("Auto Remove terminal WAL scope refused")
    terminal = _auto_remove_recovery_terminal(record)
    pin = _auto_remove_recovery_handoff_pin(record)
    history = record["auto_remove_recovery"]["restored_record"]
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_auto_remove_returned_resources
    def returned():
        return attest_auto_remove_returned_resources(Path("/usr/local/etc/zapret2"),
            Path("/var/db/zapret2-restyle/extra-resources"))
    def observe():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
        witness = _attest_auto_remove_returned_history(record,history)
        if witness["journal"].get("auto_remove_handoff") != pin:
            raise SharedOperationError("Auto Remove terminal durable handoff required")
        data = native_attest_auto_remove_recovery_running_locked(record,
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if (type(data) is not dict or data.get("generation") != record["detail"]["id"] or
                data.get("pretraffic_sha256") != record["auto_remove_recovery"]["staged"]["pretraffic_sha256"] or
                store.read() != record or _attest_auto_remove_returned_history(record,history) != witness):
            raise SharedOperationError("Auto Remove terminal evidence changed")
        return data,witness
    first,witness = observe()
    os.fsync(config_fd)
    if observe() != (first,witness) or store.read() != record:
        raise SharedOperationError("Auto Remove terminal evidence raced")
    if (store._persist_record(terminal) != terminal or store.read() != terminal or
            _auto_remove_checkpoint_digest(terminal) != pin["committed_wal_sha256"]):
        raise SharedOperationError("Auto Remove terminal write uncertain")
    # Read the actual committed WAL, not a synthetic old staged owner.
    # Retain the resource journal even on failed postwrite observation.
    if (returned() != witness or _attest_auto_remove_recovery_committed_locked(terminal,
            pending=record,config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd) != first or
            returned() != witness or store.read() != terminal):
        raise SharedOperationError("Auto Remove terminal readback uncertain")
    return terminal


def _native_read_auto_remove_recovery_handoff_locked(*, config_fd: int,
                                                       config_digest: str, queue_fd: int) -> tuple:
    """Recover comparison provenance from the original resource journal.

    The actual WAL alone selects pending versus committed. The snapshot
    cannot authorize Start, a terminal write, or resource deletion.
    """
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove handoff recovery lock scope refused")
    return _native_read_auto_remove_recovery_handoff_fd9(
        config_digest=config_digest,config_fd=config_fd)


def _native_early_auto_remove_stopped_fd9(record: dict, *, config_digest: str) -> dict:
    """Reuse the accepted original stopped/retired owner, before any successor."""
    from shared_apply_seal import WORK,_release_hash,verify_seal
    from neutral_root_stage import verify_original_operation_pins
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    owner = committed_owner(record)
    manifest = committed_manifest(record)
    if (store.read()!=record or owner is None or manifest is None or manifest["schema"]!=2 or
            owner["page"]!="strategies" or owner["candidate"]!=config_digest or
            (record["phase"]!="committed" and not _auto_remove_early_restored(record))):
        raise SharedOperationError("Auto Remove early original stopped owner refused")
    def observe():
        require_lifecycle_lock()
        if store.read()!=record:
            raise SharedOperationError("Auto Remove early stopped owner changed")
        verify_original_operation_pins(record=record,parent=WORK,owner_uid=0)
        if native_bound_start_preflight(owner["id"],"strategies",**(
                {"_early_remove":True} if record["phase"]=="restored" and "manifest" not in record else {}))!="stopped":
            raise SharedOperationError("Auto Remove early rollback requires STOPPED")
        work=WORK/owner["id"]
        tree=verify_seal(work,owner=0)["sha256"]["release"]
        if _release_hash(COMMON_ACTIVE,0)!=tree or store.read()!=record:
            raise SharedOperationError("Auto Remove early retired tree changed")
        return {"result":"retired","generation":owner["id"],"tree_sha256":tree}
    first=observe()
    if observe()!=first:
        raise SharedOperationError("Auto Remove early retired evidence raced")
    return first


def _native_read_auto_remove_recovery_handoff_fd9(*, config_digest: str,
                                                    config_fd: int | None = None,
                                                    cold_prepared: bool = False,
                                                    cold_terminal: bool = False) -> tuple:
    """Immutable correlation under setup.lock and FD9, no Config read.

    The FD9-only retirement caller must independently verify saved Config
    before and after the original P2a/P1 worker. Never acquire FD4 here.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            (config_fd is not None and (type(config_fd) is not int or config_fd != 4)) or
            type(cold_prepared) is not bool or type(cold_terminal) is not bool or
            (cold_terminal and not cold_prepared) or
            type(config_digest) is not str or not DIGEST.fullmatch(config_digest)):
        raise SharedOperationError("Auto Remove handoff recovery lock scope refused")
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (attest_auto_remove_returned_resources,
        attest_auto_remove_cold_resources,_validate_auto_remove_forward_base,_auto_remove_forward_scope,
        _validate_auto_remove_cold_successor, _validate_auto_remove_cold_handoff,
        _validate_auto_remove_cold_failures,_validate_auto_remove_early_base,_auto_remove_early_scope)
    store = SharedApplyOperation(owner=0)
    if store.root != DEFAULT_ROOT or store.owner != 0:
        raise SharedOperationError("Auto Remove handoff recovery original WAL required")
    root = Path("/usr/local/etc/zapret2")
    state = Path("/var/db/zapret2-restyle/extra-resources")
    def observe():
        require_lifecycle_lock()
        if config_fd is not None:
            assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
        actual = store.read()
        if (type(actual) is not dict or actual["phase"] not in
                ((*AUTO_REMOVE_COLD_PHASES,"committed","restored") if cold_terminal else
                 AUTO_REMOVE_COLD_PHASES if cold_prepared else
                 (AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,"committed")) or
                actual["detail"]["candidate"] != config_digest):
            raise SharedOperationError("Auto Remove handoff recovery WAL scope refused")
        witness = (attest_auto_remove_cold_resources(root,state) if cold_prepared
                   else attest_auto_remove_returned_resources(root,state))
        journal = witness["journal"]
        early = journal.get("auto_remove_early_base")
        completed = journal.get("auto_remove_cold_completed",[])
        forward = journal.get("auto_remove_forward_base")
        if forward is not None:
            _validate_auto_remove_forward_base(forward,journal)
            pending,_ = _auto_remove_forward_origin(forward)
            if not cold_prepared or _auto_remove_forward_scope(witness)!=forward["resource_sha256"]:
                raise SharedOperationError("Auto Remove forward resource correlation refused")
            old = {key:pending["previous"][key] for key in ("id","page","candidate")}
            _remove_trial_binding(journal,pending["detail"],bound=True,
                                  manifest=pending["manifest"],native=True)
            terminal,used = _auto_remove_cold_completed_chain(forward,completed)
        elif early is not None:
            _validate_auto_remove_early_base(early,journal)
            pending,_ = _auto_remove_early_origin(early)
            if not cold_prepared or _auto_remove_early_scope(witness)!=early["resource_sha256"]:
                raise SharedOperationError("Auto Remove early resource correlation refused")
            old = {key:committed_owner(pending)[key] for key in ("id","page","candidate")}
            if early["trial"] is not None:
                _remove_trial_binding(journal,early["trial"]["owner"],bound=True,
                    manifest=pending.get("manifest") if pending["phase"]=="restored" else None,native=True)
            terminal,used = _auto_remove_cold_completed_chain(early,completed)
        else:
            pin = journal.get("auto_remove_handoff")
            if type(pin) is not dict or type(pin.get("pending_record")) is not dict:
                raise SharedOperationError("Auto Remove handoff recovery snapshot required")
            pending = pin["pending_record"]
            terminal,used = _auto_remove_cold_completed_chain(pin,completed)
            if pin != _auto_remove_recovery_handoff_pin(pending):
                raise SharedOperationError("Auto Remove handoff recovery WAL changed")
            history = pending["auto_remove_recovery"]["restored_record"]
            old = {key:history["previous"][key] for key in ("id","page","candidate")}
        selected = journal.get("auto_remove_cold_successor")
        if selected is not None:
            _validate_auto_remove_cold_successor(selected,journal)
        failures = _validate_auto_remove_cold_failures(journal)
        for failure in failures:
            _validate_record(failure)
            if {**{k:v for k,v in failure.items() if k not in ("manifest","auto_remove_cold_activation")},
                    "phase":AUTO_REMOVE_COLD_PREPARED} != _auto_remove_cold_prepared_projection(
                        terminal,failure["auto_remove_cold_successor"]):
                raise SharedOperationError("Auto Remove cold failed history changed")
        final_pin = journal.get("auto_remove_cold_handoff")
        if final_pin is not None:
            _validate_auto_remove_cold_handoff(final_pin,journal)
            final_pending = final_pin["pending_record"]
            if final_pin != _auto_remove_cold_handoff_pin(final_pending):
                raise SharedOperationError("Auto Remove cold final handoff changed")
        if cold_prepared:
            projected = actual
            if actual["phase"] in ("committed","restored"):
                if not cold_terminal:
                    raise SharedOperationError("Auto Remove cold terminal correlation refused")
                if final_pin is None:
                    # Atomic archive + next pin survived, WAL transfer did not.
                    if (failures or actual != terminal or
                            (not (completed or early is not None or forward is not None)) or
                            (completed and selected is None)):
                        raise SharedOperationError("Auto Remove archived cold terminal correlation refused")
                    projected = None
                else:
                    if actual != _auto_remove_cold_terminal(final_pending):
                        raise SharedOperationError("Auto Remove cold terminal correlation refused")
                    projected = final_pending
            # After the resource pin but before WAL transfer only the exact
            # last failed record remains admissible; never an earlier claim.
            projection_pin = (projected["auto_remove_cold_successor"] if failures and
                projected == failures[-1] and final_pin is None else selected)
            if projected is not None and (projection_pin is None or
                    projection_pin["owner"]["id"] in used or
                    {**{k:v for k,v in projected.items() if k not in
                    ("manifest","auto_remove_cold_activation","auto_remove_cold_staged")},"phase":AUTO_REMOVE_COLD_PREPARED} != _auto_remove_cold_prepared_projection(terminal,projection_pin) or
                    (final_pin is not None and final_pending != projected)):
                raise SharedOperationError("Auto Remove cold PREPARED correlation refused")
        elif completed or failures or final_pin is not None or actual not in (pending,terminal) or (selected is not None and actual != terminal):
            raise SharedOperationError("Auto Remove handoff recovery WAL changed")
        if (witness["owner"]!=old or
                (forward is not None and (journal.get("phase")!="committing" or
                    "rollback_intent" in journal or set(witness["locations"].values())!={"discard-only"})) or
                (forward is None and (journal.get("phase")!="restarting" or
                    journal.get("rollback_intent") is not True or set(witness["locations"].values())!={"live"}))):
            raise SharedOperationError("Auto Remove handoff recovery resources changed")
        if early is None and forward is None:
            _remove_trial_binding(journal,history["detail"],bound=True,
                                  manifest=history["manifest"],native=True)
            correlated = {**witness,"journal":{key:value for key,value in journal.items()
                if key not in ("auto_remove_handoff","auto_remove_cold_successor","auto_remove_cold_handoff","auto_remove_cold_failures","auto_remove_cold_completed")}}
            if (_auto_remove_resource_scope_sha256(history,correlated) !=
                    history["auto_remove_restore"]["resource_scope_sha256"]):
                raise SharedOperationError("Auto Remove handoff recovery history changed")
        if store.read() != actual:
            raise SharedOperationError("Auto Remove handoff recovery history changed")
        return actual,pending,witness
    first = observe()
    if observe() != first or store.read() != first[0]:
        raise SharedOperationError("Auto Remove handoff recovery evidence raced")
    return first


def native_pin_auto_remove_cold_handoff_locked(record: dict, *, config_fd: int,
                                                config_digest: str, queue_fd: int) -> dict:
    """Durably correlate the verified cold RUNNING before terminal write."""
    from auto_detect_post_drop import native_attest_auto_remove_cold_running_locked
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove cold handoff lock scope refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    pin = _auto_remove_cold_handoff_pin(record)
    if store.read() != record or record["detail"]["candidate"] != config_digest:
        raise SharedOperationError("Auto Remove cold handoff WAL scope refused")
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import _pin_auto_remove_cold_handoff

    def observe():
        current,_,witness = _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=config_digest,config_fd=config_fd,cold_prepared=True)
        proof = native_attest_auto_remove_cold_running_locked(record,
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if (current != record or type(proof) is not dict or
                proof.get("generation") != record["detail"]["id"] or
                proof.get("pretraffic_sha256") != record["auto_remove_cold_staged"]["pretraffic_sha256"] or
                _native_read_auto_remove_recovery_handoff_fd9(config_digest=config_digest,
                    config_fd=config_fd,cold_prepared=True)[2] != witness or store.read() != record):
            raise SharedOperationError("Auto Remove cold handoff evidence raced")
        return proof,witness
    first,witness = observe()
    expected = {**witness,"journal":{**witness["journal"],"auto_remove_cold_handoff":pin}}
    def attest():
        proof,current = observe()
        return proof == first and current in (witness,expected)
    result = _pin_auto_remove_cold_handoff(Path("/usr/local/etc/zapret2"),
        Path("/var/db/zapret2-restyle/extra-resources"),pin=pin,attest=attest)
    if result != expected or observe() != (first,expected):
        raise SharedOperationError("Auto Remove cold handoff readback uncertain")
    return pin


def _native_finish_auto_remove_cold_committed_locked(record: dict, *, config_fd: int,
                                                      config_digest: str, queue_fd: int) -> dict:
    """Publish the exact cold terminal projection after durable handoff."""
    from auto_detect_post_drop import (native_attest_auto_remove_cold_running_locked,
        _attest_auto_remove_cold_committed_locked)
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove cold terminal lock scope refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    terminal = _auto_remove_cold_terminal(record)
    pin = _auto_remove_cold_handoff_pin(record)
    if store.read() != record or record["detail"]["candidate"] != config_digest:
        raise SharedOperationError("Auto Remove cold terminal WAL scope refused")
    def lineage(expected):
        current,_,witness = _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=config_digest,config_fd=config_fd,cold_prepared=True,cold_terminal=True)
        if current != expected or witness["journal"].get("auto_remove_cold_handoff") != pin:
            raise SharedOperationError("Auto Remove cold terminal durable handoff required")
        return witness
    def observe():
        witness = lineage(record)
        proof = native_attest_auto_remove_cold_running_locked(record,
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if (type(proof) is not dict or proof.get("generation") != terminal["detail"]["id"] or
                proof.get("pretraffic_sha256") != record["auto_remove_cold_staged"]["pretraffic_sha256"] or
                lineage(record) != witness or store.read() != record):
            raise SharedOperationError("Auto Remove cold terminal evidence changed")
        return proof,witness
    first,witness = observe()
    os.fsync(config_fd)
    if observe() != (first,witness) or store.read() != record:
        raise SharedOperationError("Auto Remove cold terminal evidence raced")
    if (store._persist_record(terminal) != terminal or store.read() != terminal or
            _auto_remove_checkpoint_digest(terminal) != pin["committed_wal_sha256"]):
        raise SharedOperationError("Auto Remove cold terminal write uncertain")
    if (lineage(terminal) != witness or
            _attest_auto_remove_cold_committed_locked(terminal,pending=record,
                config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd) != first or
            lineage(terminal) != witness or store.read() != terminal):
        raise SharedOperationError("Auto Remove cold terminal readback uncertain")
    return terminal


def _native_finish_auto_remove_recovery_resources_locked(record: dict, *, pending: dict | None = None,
                                                         config_fd: int, config_digest: str,
                                                         queue_fd: int) -> str:
    """Close the original resource transaction in the joined live recovery.

    The pending record is comparison provenance only, authenticated by
    the existing durable handoff and actual COMMITTED WAL. No cold boot,
    replay, Config save, epoch or common WAL write is admitted here.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import _attest_auto_remove_recovery_committed_locked
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove resource completion lock scope refused")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    store = SharedApplyOperation(owner=0)
    if pending is None:
        actual,pending,_ = _native_read_auto_remove_recovery_handoff_locked(
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if actual != record:
            raise SharedOperationError("Auto Remove resource completion recovered WAL changed")
    if (type(record) is not dict or type(pending) is not dict or
            store.root != DEFAULT_ROOT or store.owner != 0 or store.read() != record or
            record != _auto_remove_recovery_terminal(pending) or
            config_digest != record["detail"]["candidate"]):
        raise SharedOperationError("Auto Remove resource completion WAL scope refused")
    pin = _auto_remove_recovery_handoff_pin(pending)
    history = pending["auto_remove_recovery"]["restored_record"]
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (attest_auto_remove_returned_resources,
        _finish_auto_remove_recovery_handoff)
    root = Path("/usr/local/etc/zapret2")
    state = Path("/var/db/zapret2-restyle/extra-resources")
    old = {key:history["previous"][key] for key in ("id","page","candidate")}
    def returned():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
        witness = attest_auto_remove_returned_resources(root,state)
        journal = witness["journal"]
        if (witness["owner"] != old or journal.get("auto_remove_handoff") != pin or
                journal.get("phase") != "restarting" or journal.get("rollback_intent") is not True or
                set(witness["locations"].values()) != {"live"} or store.read() != record):
            raise SharedOperationError("Auto Remove resource completion lineage changed")
        _remove_trial_binding(journal,history["detail"],bound=True,
                              manifest=history["manifest"],native=True)
        correlated = {**witness,"journal":{key:value for key,value in journal.items()
            if key != "auto_remove_handoff"}}
        if (_auto_remove_resource_scope_sha256(history,correlated) !=
                history["auto_remove_restore"]["resource_scope_sha256"]):
            raise SharedOperationError("Auto Remove resource completion history changed")
        return witness
    def observe():
        witness = returned()
        data = _attest_auto_remove_recovery_committed_locked(record,pending=pending,
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if (type(data) is not dict or data.get("generation") != record["detail"]["id"] or
                data.get("pretraffic_sha256") != pending["auto_remove_recovery"]["staged"]["pretraffic_sha256"] or
                returned() != witness or store.read() != record):
            raise SharedOperationError("Auto Remove resource completion evidence changed")
        return data,witness
    first,witness = observe()
    result = _finish_auto_remove_recovery_handoff(root,state,witness=witness,
        attest=lambda:observe() == (first,witness))
    if (result != "RESTORED" or store.read() != record or
            _attest_auto_remove_recovery_committed_locked(record,pending=pending,
                config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd) != first):
        raise SharedOperationError("Auto Remove resource completion readback uncertain")
    return result


def _native_attest_auto_remove_recovery_cold_locked(*, config_fd: int,
                                                       config_digest: str, queue_fd: int) -> tuple:
    """Read-only classification of an already committed, now absent engine.

    Never convert a pending WAL into a successful recovery from absence
    alone. No stop, epoch retirement, new Start or cleanup is authorized.
    The original resource handoff must remain intact on both sides.
    """
    from auto_detect_post_drop import _attest_auto_remove_recovery_stopped_locked
    args = {"config_fd":config_fd,"config_digest":config_digest,"queue_fd":queue_fd}
    first = _native_read_auto_remove_recovery_handoff_locked(**args)
    actual,pending,_ = first
    if actual != _auto_remove_recovery_terminal(pending):
        raise SharedOperationError("Auto Remove cold proof requires actual committed WAL")
    epoch = _attest_auto_remove_recovery_stopped_locked(actual,pending=pending,**args)
    if (type(epoch) is not dict or epoch.get("generation") != actual["detail"]["id"] or
            epoch.get("pretraffic_sha256") != pending["auto_remove_recovery"]["staged"]["pretraffic_sha256"] or
            _native_read_auto_remove_recovery_handoff_locked(**args) != first):
        raise SharedOperationError("Auto Remove cold handoff evidence changed")
    return actual,pending,epoch


def _native_attest_auto_remove_cold_terminal_stopped_locked(*, config_fd: int,
                                                            config_digest: str, queue_fd: int) -> tuple:
    """Qualify the actual cold COMMITTED owner after its physical absence.

    Do not promote a pending or FAILED snapshot or detach the resources.
    The immutable terminal handoff is recovered only from the resource
    journal; the original WAL remains the sole current owner.
    """
    from auto_detect_post_drop import _attest_auto_remove_cold_stopped_locked
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove cold terminal STOPPED lock scope refused")
    args = {"config_fd":config_fd,"config_digest":config_digest,"queue_fd":queue_fd}
    def lineage():
        return _native_read_auto_remove_recovery_handoff_fd9(
            config_fd=config_fd,config_digest=config_digest,cold_prepared=True,cold_terminal=True)
    first = lineage()
    actual,prior,witness = first
    pin = witness["journal"].get("auto_remove_cold_handoff")
    if type(pin) is not dict or actual.get("phase") != "committed":
        raise SharedOperationError("Auto Remove cold terminal STOPPED requires committed WAL")
    pending = pin["pending_record"]
    journal = witness["journal"]
    terminal,_ = _auto_remove_cold_base_chain(journal,include_final=True)
    if (actual != terminal or journal.get("auto_remove_cold_successor") !=
            pending["auto_remove_cold_successor"]):
        raise SharedOperationError("Auto Remove cold terminal STOPPED projection changed")
    epoch = _attest_auto_remove_cold_stopped_locked(actual,pending=pending,**args)
    if (type(epoch) is not dict or epoch.get("generation") != actual["detail"]["id"] or
            epoch.get("pretraffic_sha256") != pending["auto_remove_cold_staged"]["pretraffic_sha256"] or
            lineage() != first):
        raise SharedOperationError("Auto Remove cold terminal STOPPED evidence changed")
    return actual,pending,epoch


def _native_retire_auto_remove_recovery_cold_fd9(*, config_digest: str,
                                                    verify_only: bool = False,
                                                    _cold_terminal: bool = False) -> dict:
    """Resume original STOPPED P1/ACK and retirement, not a physical Start.

    Caller owns setup.lock and FD9 only, with no inherited P2a/Config
    lock. Original retirement owns those locks itself, and handles its
    own durable partial cursor/ACK/retirement records. Never treat a
    pending common WAL as a stopped committed owner.
    """
    import contextlib
    import io
    from auto_detect_epoch_receipts import EpochReceipts
    from auto_detect_owner import attest_learning_stopped_generation
    from auto_detect_minute import native_retire_once, native_retired_ready
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (_zero_processes, _empty_kernel,
        CHILD_PID, MONITOR_PID, DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config, _native_wan
    from shared_apply_seal import WORK, _release_hash
    from auto_detect_origin_map import verify_learning_retired_successor
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock

    if type(verify_only) is not bool or type(_cold_terminal) is not bool:
        raise SharedOperationError("Auto Remove cold retirement mode refused")
    def handoff():
        return _native_read_auto_remove_recovery_handoff_fd9(config_digest=config_digest,
            **({"cold_prepared":True,"cold_terminal":True} if _cold_terminal else {}))
    first = handoff()
    record,pending,witness = first
    journal = witness["journal"]
    if ("auto_remove_early_base" in journal and not
            ({"auto_remove_cold_handoff","auto_remove_cold_completed"} & journal.keys())):
        result = _native_early_auto_remove_stopped_fd9(record,config_digest=config_digest)
        if handoff()!=first:
            raise SharedOperationError("Auto Remove early retired lineage changed")
        return result
    forward_initial = ("auto_remove_forward_base" in journal and not
        ({"auto_remove_cold_handoff","auto_remove_cold_completed"} & journal.keys()))
    if forward_initial:
        if record!=pending or record!=journal["auto_remove_forward_base"]["record"]:
            raise SharedOperationError("Auto Remove forward retirement original WAL changed")
        from neutral_schema3_quiescent_preimage import _sealed_candidate_wan
        expected_wan = _sealed_candidate_wan(record,parent=WORK,owner_uid=0,config_fd=None,inert=False)
        pins = None
    elif _cold_terminal:
        journal = witness["journal"]
        pin = journal.get("auto_remove_cold_handoff")
        if pin is None and journal.get("auto_remove_cold_completed"):
            pin = journal["auto_remove_cold_completed"][-1]["handoff"]
        if type(pin) is not dict or record.get("phase") != "committed":
            raise SharedOperationError("Auto Remove cold retirement terminal pin required")
        pending = pin["pending_record"]
        if pin != _auto_remove_cold_handoff_pin(pending) or record != _auto_remove_cold_terminal(pending):
            raise SharedOperationError("Auto Remove cold retirement terminal projection changed")
        pins = pending["auto_remove_cold_staged"]
        expected_wan = pending["auto_remove_cold_activation"]["wan"]
    else:
        if record != _auto_remove_recovery_terminal(pending):
            raise SharedOperationError("Auto Remove cold retirement requires committed WAL")
        pins = pending["auto_remove_recovery"]["staged"]
        expected_wan = pending["auto_remove_recovery"]["activation"]["wan"]
    detail = record["detail"]
    operation = detail["id"]
    work = WORK/operation

    def observe():
        require_lifecycle_lock()
        if handoff() != first:
            raise SharedOperationError("Auto Remove cold retirement handoff changed")
        verify_original_operation_pins(record=pending,parent=WORK,owner_uid=0)
        if _cold_terminal and not forward_initial:
            selected = pending["auto_remove_cold_successor"]
            backup = COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{COMMON_ACTIVE.name}-{operation}"
            if (_release_hash(backup,0) != selected["retired_tree_sha256"] or
                    verify_learning_retired_successor(WORK/record["previous"]["id"],work,
                        config_digest,config_digest,selected["retired_tree_sha256"]) !=
                            tuple(tuple(row) for row in selected["managed"])):
                raise SharedOperationError("Auto Remove cold retirement terminal backup changed")
        config = _native_preflight(operation,"strategies")
        _qualified_config(config,detail,True)
        if _native_wan() != expected_wan:
            raise SharedOperationError("Auto Remove cold retirement WAN changed")
        _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
        proof = attest_learning_stopped_generation()
        if (proof.generation != operation or proof.operation_id != operation or
                proof.owner_candidate_sha256 != config_digest or
                _empty_kernel(work/"release") not in
                    ("native-kernel-absent","native-managed-kernel-empty")):
            raise SharedOperationError("Auto Remove cold retirement owner changed")
        epoch = EpochReceipts(owner_uid=0).verify_learning_stopped_epoch(proof,workspace=work)
        if (epoch["generation"] != operation or
                (pins is not None and epoch["pretraffic_sha256"] != pins["pretraffic_sha256"]) or
                attest_learning_stopped_generation() != proof or
                _native_preflight(operation,"strategies") != config or
                _native_wan() != expected_wan or handoff() != first):
            raise SharedOperationError("Auto Remove cold retirement evidence changed")
        _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
        return proof,epoch,config

    identity = observe()
    if observe() != identity:
        raise SharedOperationError("Auto Remove cold retirement preimage raced")
    if verify_only:
        # The original full terminal projection uses existing_only P2a.
        # Prove this BEFORE the general retired-ready reader, so a missing
        # queue or incomplete retirement cannot be initialized here.
        tree = _native_bound_terminal_acked_tree(operation,config_digest,work,COMMON_ACTIVE,0)
        if type(tree) is not str or not DIGEST.fullmatch(tree) or observe() != identity:
            raise SharedOperationError("Auto Remove terminal retired tree changed")
        ready = io.StringIO()
        with contextlib.redirect_stdout(ready):
            rc = native_retired_ready()
        if (rc != 0 or ready.getvalue().splitlines() != ["auto-detect-retire=ready"] or
                _native_bound_terminal_acked_tree(operation,config_digest,work,COMMON_ACTIVE,0) != tree or
                observe() != identity):
            raise SharedOperationError("Auto Remove terminal retirement proof changed")
        return {"result":"retired","generation":operation,"tree_sha256":tree}
    # Same bounded budget and receipt grammar as original S12. Do not
    # restart the live launch or delete historical producer files here.
    for _ in range(16):
        if observe() != identity:
            raise SharedOperationError("Auto Remove cold retirement owner raced")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            rc = native_retire_once()
        if rc != 0 or observe() != identity:
            raise SharedOperationError("Auto Remove original retirement refused")
        receipt = output.getvalue().splitlines()
        if receipt == ["auto-detect-retire=processed"]:
            continue
        if receipt != ["auto-detect-retire=idle"]:
            raise SharedOperationError("Auto Remove cold retirement receipt refused")
        ready = io.StringIO()
        with contextlib.redirect_stdout(ready):
            rc = native_retired_ready()
        if rc != 0 or ready.getvalue().splitlines() != ["auto-detect-retire=ready"]:
            raise SharedOperationError("Auto Remove original retirement not ready")
        tree = _native_bound_terminal_acked_tree(operation,config_digest,work,COMMON_ACTIVE,0)
        if (type(tree) is not str or not DIGEST.fullmatch(tree) or
                observe() != identity):
            raise SharedOperationError("Auto Remove terminal retired tree changed")
        return {"result":"retired","generation":operation,"tree_sha256":tree}
    raise SharedOperationError("Auto Remove original retirement budget exhausted")


def _auto_remove_cold_base_chain(journal: dict, *, include_final: bool = False) -> tuple:
    completed = journal.get("auto_remove_cold_completed",[])
    if include_final and "auto_remove_cold_handoff" in journal:
        completed = [*completed,{"handoff":journal["auto_remove_cold_handoff"],
            "failures":journal.get("auto_remove_cold_failures",[])}]
    return _auto_remove_cold_completed_chain(
        journal.get("auto_remove_forward_base",journal.get("auto_remove_early_base",
            journal.get("auto_remove_handoff"))),completed)


def _native_read_auto_remove_cold_base_fd9(*, config_digest: str) -> tuple:
    """Select the actual committed base, including an archived terminal cut."""
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import attest_auto_remove_cold_resources
    witness = attest_auto_remove_cold_resources(Path("/usr/local/etc/zapret2"),
        Path("/var/db/zapret2-restyle/extra-resources"))
    journal = witness["journal"]
    cold = bool({"auto_remove_cold_handoff","auto_remove_cold_completed","auto_remove_early_base","auto_remove_forward_base"} & journal.keys())
    first = _native_read_auto_remove_recovery_handoff_fd9(config_digest=config_digest,
        **({"cold_prepared":True,"cold_terminal":True} if cold else {}))
    if first[2] != witness or first[0].get("phase") not in ("committed","restored"):
        raise SharedOperationError("Auto Remove cold base evidence changed")
    return first


def _native_qualify_auto_remove_cold_successor_fd9(fresh: str, *, config_digest: str,
                                                       sealed: bool = False) -> dict:
    """Read-only detached S11 successor admission of a cold retired handoff.

    The old committed generation and resource journal remain authoritative.
    In contrast to an unchanged sealed Start, terminal ACK may legitimately
    update the two managed HOSTLISTs. Reuse the original retired-successor
    projection against the independently qualified full terminal tree.
    No PREPARED transition, binding, epoch, Config save or Start here.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if type(fresh) is not str or not OP_ID.fullmatch(fresh) or type(sealed) is not bool:
        raise SharedOperationError("Auto Remove cold successor scope refused")
    first = _native_read_auto_remove_cold_base_fd9(config_digest=config_digest)
    record,pending,witness = first
    journal = witness["journal"]
    terminal,used = _auto_remove_cold_base_chain(journal,include_final=True)
    cold = bool({"auto_remove_cold_handoff","auto_remove_cold_completed","auto_remove_early_base","auto_remove_forward_base"} & journal.keys())
    if record != terminal or fresh in used:
        raise SharedOperationError("Auto Remove cold successor requires fresh committed lineage")
    selected = (None if "auto_remove_cold_handoff" in journal else
                journal.get("auto_remove_cold_successor"))
    if selected is not None and selected["owner"]["id"] != fresh:
        raise SharedOperationError("Auto Remove cold successor already selected")
    prior = committed_owner(record)["id"]
    work,old = WORK/fresh,WORK/prior
    detail = {"base":config_digest,"candidate":config_digest,"changed_fields":[]}
    def retirement():
        require_lifecycle_lock()
        if _native_read_auto_remove_cold_base_fd9(config_digest=config_digest) != first:
            raise SharedOperationError("Auto Remove cold successor handoff changed")
        retired = _native_retire_auto_remove_recovery_cold_fd9(
            config_digest=config_digest,verify_only=True,
            **({"_cold_terminal":True} if cold else {}))
        if (type(retired) is not dict or set(retired) != {"result","generation","tree_sha256"} or
                retired["result"] != "retired" or retired["generation"] != prior or
                type(retired["tree_sha256"]) is not str or not DIGEST.fullmatch(retired["tree_sha256"]) or
                _native_read_auto_remove_cold_base_fd9(config_digest=config_digest) != first):
            raise SharedOperationError("Auto Remove cold successor retirement changed")
        return retired
    retired = retirement()
    def observe():
        require_lifecycle_lock()
        if _native_read_auto_remove_cold_base_fd9(config_digest=config_digest) != first:
            raise SharedOperationError("Auto Remove cold successor WAL changed")
        regular(WORK,0,directory=True)
        regular(work,0,directory=True)
        name = COMMON_ACTIVE.name
        if any(_present(path) for path in (EPOCH_ROOT/fresh,
                COMMON_ACTIVE.parent/f".{name}.stage.{fresh}",
                COMMON_ACTIVE.parent/f".{name}.old.{fresh}",
                COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{fresh}")):
            raise SharedOperationError("Auto Remove cold successor physical residue")
        if not sealed and set(os.listdir(work)) != {"candidate.xml","plan.json"}:
            raise SharedOperationError("Auto Remove cold successor detached source required")
        plan = _capture_file(work/"plan.json",65536,0)
        xml = _capture_file(work/"candidate.xml",16777216,0)
        current = _capture_file(CONFIG_PATH,16777216)
        _saved_start_plan_scope(json.loads(plan),config_digest)
        config = _native_preflight(fresh,"strategies")
        _qualified_config(config,detail,True)
        if xml != current:
            raise SharedOperationError("Auto Remove cold successor Config differs")
        signature = managed = None
        if sealed:
            signature = verify_seal(work,owner=0)
            managed = verify_learning_retired_successor(old,work,config_digest,config_digest,
                                                         retired["tree_sha256"])
            if (type(signature) is not dict or signature.get("id") != fresh or
                    type(managed) is not tuple or len(managed) != 2 or
                    tuple(row[0] for row in managed) !=
                        ("managed/hostlist-youtube.txt","managed/hostlist-user.txt") or
                    any(type(row[1]) is not str or not DIGEST.fullmatch(row[1]) for row in managed) or
                    verify_seal(work,owner=0) != signature):
                raise SharedOperationError("Auto Remove cold successor sealed projection changed")
        if (_capture_file(work/"plan.json",65536,0) != plan or
                _capture_file(work/"candidate.xml",16777216,0) != xml or
                _capture_file(CONFIG_PATH,16777216) != current or
                _native_preflight(fresh,"strategies") != config or
                _native_read_auto_remove_cold_base_fd9(config_digest=config_digest) != first):
            raise SharedOperationError("Auto Remove cold successor source changed")
        return plan,xml,config,signature,managed
    evidence = observe()
    if observe() != evidence or retirement() != retired or observe() != evidence:
        raise SharedOperationError("Auto Remove cold successor evidence raced")
    return {"generation":fresh,"previous":prior,"tree_sha256":retired["tree_sha256"],
            "sealed":sealed,"managed":evidence[4]}


def _native_pin_auto_remove_cold_successor_fd9(fresh: str, *, config_digest: str) -> dict:
    """Persist exact sealed successor correlation in the existing resource journal.

    All original saved Config, STOPPED, terminal ACK and resource proofs
    are repeated before/after the sole resource writer. No common WAL
    transition, bind, engine launch or cleanup follows from this pin.
    """
    from auto_detect_origin_map import _capture_file
    from shared_apply_seal import WORK,SEAL,verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import (_pin_auto_remove_cold_successor,
        _pin_auto_remove_cold_after_terminal)
    first = _native_read_auto_remove_cold_base_fd9(config_digest=config_digest)
    record,pending,original = first
    journal = original["journal"]
    terminal,used = _auto_remove_cold_base_chain(journal,include_final=True)
    if record != terminal or fresh in used:
        raise SharedOperationError("Auto Remove cold successor pin requires committed WAL")
    completed = ({"handoff":journal["auto_remove_cold_handoff"],
        "failures":journal.get("auto_remove_cold_failures",[])}
        if "auto_remove_cold_handoff" in journal else None)
    baseline = {**original,"journal":{k:v for k,v in journal.items()
        if k != "auto_remove_cold_successor"}}
    if completed is not None:
        baseline["journal"] = {k:v for k,v in baseline["journal"].items()
            if k not in ("auto_remove_cold_handoff","auto_remove_cold_failures")}
        baseline["journal"]["auto_remove_cold_completed"] = [
            *journal.get("auto_remove_cold_completed",[]),completed]
    def observe():
        require_lifecycle_lock()
        actual,provenance,witness = _native_read_auto_remove_cold_base_fd9(config_digest=config_digest)
        correlated = {**witness,"journal":{k:v for k,v in witness["journal"].items()
            if k != "auto_remove_cold_successor"}}
        if completed is not None and witness == original:
            correlated = baseline
        if (actual,provenance,correlated) != (record,pending,baseline):
            raise SharedOperationError("Auto Remove cold successor pin lineage changed")
        qualified = _native_qualify_auto_remove_cold_successor_fd9(
            fresh,config_digest=config_digest,sealed=True)
        work = WORK/fresh
        raw = _capture_file(work/SEAL,1024,0)
        sealed = verify_seal(work,owner=0)
        if (qualified["generation"] != fresh or qualified["previous"] != committed_owner(record)["id"] or
                qualified["sealed"] is not True or json.loads(raw) != sealed or sealed.get("id") != fresh or
                _capture_file(work/SEAL,1024,0) != raw or verify_seal(work,owner=0) != sealed):
            raise SharedOperationError("Auto Remove cold successor seal changed")
        pin = {"owner":{"id":fresh,"page":"strategies","candidate":config_digest},
               "seal_sha256":hashlib.sha256(raw).hexdigest(),
               "prior_wal_sha256":_auto_remove_checkpoint_digest(record),
               "retired_tree_sha256":qualified["tree_sha256"],
               "managed":[list(row) for row in qualified["managed"]]}
        if ("auto_remove_cold_handoff" not in witness["journal"] and
                witness["journal"].get("auto_remove_cold_successor",pin) != pin):
            raise SharedOperationError("Auto Remove cold successor durable pin differs")
        if _native_read_auto_remove_cold_base_fd9(config_digest=config_digest) != (
                actual,provenance,witness):
            raise SharedOperationError("Auto Remove cold successor pin evidence raced")
        return pin
    pin = observe()
    writer = _pin_auto_remove_cold_after_terminal if completed is not None else _pin_auto_remove_cold_successor
    result = writer(Path("/usr/local/etc/zapret2"),
        Path("/var/db/zapret2-restyle/extra-resources"),pin=pin,attest=lambda:observe()==pin,
        **({"completed":completed} if completed is not None else {}))
    expected = {**baseline,"journal":{**baseline["journal"],"auto_remove_cold_successor":pin}}
    if (result != expected or _native_read_auto_remove_cold_base_fd9(
            config_digest=config_digest) != (record,pending,expected) or observe()!=pin):
        raise SharedOperationError("Auto Remove cold successor pin readback uncertain")
    return pin


def _native_read_auto_remove_cold_prepared_fd9(fresh: str, *, config_digest: str,
                                               activating: bool = False, failed: bool = False) -> dict:
    """Strict private readback; original resource obligation still present."""
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present, _zero_processes, _empty_kernel
    from shared_apply_seal import WORK,SEAL,verify_seal
    from voice_live_inspect import COMMON_ACTIVE, CHILD_PID, MONITOR_PID
    from neutral_schema3_quiescent_preimage import DAEMON_PID
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(fresh) is not str or not OP_ID.fullmatch(fresh) or type(activating) is not bool or
            type(failed) is not bool or (failed and activating)):
        raise SharedOperationError("Auto Remove cold PREPARED identity refused")
    def lineage():
        return _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=config_digest,cold_prepared=True)
    first = lineage()
    record,pending,_ = first
    if (record["detail"]["id"] != fresh or record["phase"] !=
            (AUTO_REMOVE_COLD_FAILED if failed else AUTO_REMOVE_COLD_ACTIVATING if activating else AUTO_REMOVE_COLD_PREPARED)):
        raise SharedOperationError("Auto Remove cold PREPARED owner refused")
    pin = record["auto_remove_cold_successor"]
    work,old = WORK/fresh,WORK/record["previous"]["id"]
    def observe():
        require_lifecycle_lock()
        if lineage() != first:
            raise SharedOperationError("Auto Remove cold PREPARED lineage changed")
        verify_original_operation_pins(record=pending,parent=WORK,owner_uid=0)
        verify_original_operation_pins(record=record,parent=WORK,owner_uid=0)
        _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
        if _empty_kernel(old/"release") not in ("native-kernel-absent","native-managed-kernel-empty"):
            raise SharedOperationError("Auto Remove cold PREPARED kernel changed")
        name=COMMON_ACTIVE.name
        if any(_present(path) for path in (EPOCH_ROOT/fresh,
                COMMON_ACTIVE.parent/f".{name}.stage.{fresh}",
                COMMON_ACTIVE.parent/f".{name}.old.{fresh}",
                COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{fresh}")):
            raise SharedOperationError("Auto Remove cold PREPARED physical residue")
        raw = _capture_file(work/SEAL,1024,0)
        sealed = verify_seal(work,owner=0)
        managed = verify_learning_retired_successor(old,work,config_digest,config_digest,
                                                     pin["retired_tree_sha256"])
        if (hashlib.sha256(raw).hexdigest()!=pin["seal_sha256"] or json.loads(raw)!=sealed or
                sealed.get("id")!=fresh or managed!=tuple(tuple(row) for row in pin["managed"]) or
                _capture_file(work/SEAL,1024,0)!=raw or verify_seal(work,owner=0)!=sealed or
                lineage()!=first):
            raise SharedOperationError("Auto Remove cold PREPARED immutable seal changed")
        return raw,managed
    evidence=observe()
    if observe()!=evidence or lineage()!=first:
        raise SharedOperationError("Auto Remove cold PREPARED evidence raced")
    return record


def native_read_auto_remove_cold_prepared(fresh: str) -> dict:
    """Read the exact original cold successor, bound or unbound, never authorize Start."""
    record = SharedApplyOperation(owner=0).read()
    if (type(record) is not dict or record["phase"] != AUTO_REMOVE_COLD_PREPARED or
            record["detail"]["id"] != fresh):
        raise SharedOperationError("Auto Remove cold PREPARED owner required")
    result = _native_read_auto_remove_cold_prepared_fd9(
        fresh, config_digest=record["detail"]["candidate"])
    if result != record:
        raise SharedOperationError("Auto Remove cold PREPARED owner changed")
    return result


def native_read_auto_remove_s10_prepared(record: dict) -> dict:
    """S10 alone accepts either explicitly fenced Remove PREPARED family."""
    _validate_record(record)
    phase, generation = record["phase"], record["detail"]["id"]
    if phase == AUTO_REMOVE_COLD_PREPARED:
        return native_read_auto_remove_cold_prepared(generation)
    if phase == AUTO_REMOVE_RECOVERY_PREPARED:
        return native_read_auto_remove_recovery_prepared(generation)
    raise SharedOperationError("Auto Remove S10 PREPARED required")


def _auto_remove_s10_seal_sha256(record: dict) -> str:
    _validate_record(record)
    if record["phase"] == AUTO_REMOVE_COLD_PREPARED:
        return record["auto_remove_cold_successor"]["seal_sha256"]
    if record["phase"] == AUTO_REMOVE_RECOVERY_PREPARED:
        return record["auto_remove_recovery"]["candidate_seal_sha256"]
    raise SharedOperationError("Auto Remove S10 PREPARED seal required")


def _native_record_auto_remove_cold_prepared_fd9(fresh: str, *, config_digest: str) -> dict:
    """Transfer the pinned successor through the sole common WAL writer.

    Exact retries read the existing PREPARED; never repeat the write.
    No generic prepared transition, root binding, Config save or Start.
    """
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if type(fresh) is not str or not OP_ID.fullmatch(fresh):
        raise SharedOperationError("Auto Remove cold transfer identity refused")
    require_lifecycle_lock()
    store=SharedApplyOperation(owner=0)
    current=store.read()
    if type(current) is dict and current["phase"]==AUTO_REMOVE_COLD_PREPARED:
        return _native_read_auto_remove_cold_prepared_fd9(fresh,config_digest=config_digest)
    first=_native_read_auto_remove_cold_base_fd9(config_digest=config_digest)
    record,pending,witness=first
    selected=witness["journal"].get("auto_remove_cold_successor")
    terminal,_ = _auto_remove_cold_base_chain(witness["journal"])
    if (record!=current or record!=terminal or "auto_remove_cold_handoff" in witness["journal"] or
            type(selected) is not dict or selected["owner"]["id"]!=fresh):
        raise SharedOperationError("Auto Remove cold transfer requires durable successor pin")
    result=_auto_remove_cold_prepared_projection(record,selected)
    def observe():
        require_lifecycle_lock()
        if _native_read_auto_remove_cold_base_fd9(config_digest=config_digest)!=first:
            raise SharedOperationError("Auto Remove cold transfer lineage changed")
        # Existing pin function requalifies exact saved Config, terminal ACK
        # and seal. Since the pin is already present it must not write.
        if _native_pin_auto_remove_cold_successor_fd9(fresh,config_digest=config_digest)!=selected:
            raise SharedOperationError("Auto Remove cold transfer pin changed")
        verify_original_operation_pins(record=result,parent=WORK,owner_uid=0)
        if store.read()!=record:
            raise SharedOperationError("Auto Remove cold transfer WAL changed")
    observe()
    observe()
    if store.read()!=record or store._persist_record(result)!=result:
        raise SharedOperationError("Auto Remove cold transfer write uncertain")
    if _native_read_auto_remove_cold_prepared_fd9(fresh,config_digest=config_digest)!=result:
        raise SharedOperationError("Auto Remove cold transfer readback refused")
    return result


def native_auto_remove_cold_build_gate(operation: str, fresh: str, *, sealed: bool = False) -> dict:
    """FD9-only detached build qualification for retired or failed cold Remove.

    Reuse the original saved-unchanged renderer. This is not a Start permit:
    the joined Config/P2a preflight must still be repeated before transfer.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from auto_detect_post_drop import _original_epoch_queue
    from neutral_schema3_quiescent_preimage import (_cold_locked_producer, _empty_kernel,
        _zero_processes, _reject_cold_recovery_residue, EPOCH_ROOT, _present,
        CHILD_PID, MONITOR_PID, DAEMON_PID)
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config, _native_wan
    from shared_apply_render import regular
    from shared_apply_seal import WORK,SEAL,verify_seal,_release_hash
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(sealed) is not bool or any(type(value) is not str or not OP_ID.fullmatch(value)
            for value in (operation,fresh)) or operation == fresh):
        raise SharedOperationError("Auto Remove cold build identity refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record["detail"]["id"] != operation or
            record["phase"] not in ("committed","restored",AUTO_REMOVE_COLD_FAILED)):
        raise SharedOperationError("Auto Remove cold build owner refused")
    digest = record["detail"]["candidate"]
    if record["phase"] in ("committed","restored"):
        return _native_qualify_auto_remove_cold_successor_fd9(fresh,config_digest=digest,sealed=sealed)
    def lineage():
        return _native_read_auto_remove_recovery_handoff_fd9(config_digest=digest,cold_prepared=True)
    first = lineage()
    actual,prior,witness = first
    journal = witness["journal"]
    failures = journal.get("auto_remove_cold_failures",[])
    if actual != record or "auto_remove_cold_handoff" in journal:
        raise SharedOperationError("Auto Remove cold build FAILED lineage refused")
    retired,used = _auto_remove_cold_base_chain(journal)
    if fresh in {operation,*used,*(item["detail"]["id"] for item in failures)}:
        raise SharedOperationError("Auto Remove cold build generation consumed")
    if failures and failures[-1] == record:
        # A durable pin is already a sealed candidate; never rebuild it.
        raise SharedOperationError("Auto Remove cold build retry already pinned")
    preimage = _auto_remove_cold_preimage(record)
    old,work = WORK/record["previous"]["id"],WORK/fresh
    managed_pin = tuple(tuple(row) for row in record["auto_remove_cold_successor"]["managed"])
    detail = {"base":digest,"candidate":digest,"changed_fields":[]}
    name = COMMON_ACTIVE.name
    artifacts = (EPOCH_ROOT/fresh,COMMON_ACTIVE.parent/f".{name}.stage.{fresh}",
        COMMON_ACTIVE.parent/f".{name}.old.{fresh}",
        COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{fresh}")
    def observe():
        require_lifecycle_lock()
        if lineage() != first or _native_read_auto_remove_cold_prepared_fd9(
                operation,config_digest=digest,failed=True) != record:
            raise SharedOperationError("Auto Remove cold build failed WAL changed")
        regular(WORK,0,directory=True)
        regular(work,0,directory=True)
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        if any(_present(path) for path in artifacts) or (
                not sealed and set(os.listdir(work)) != {"candidate.xml","plan.json"}):
            raise SharedOperationError("Auto Remove cold build detached source required")
        plan = _capture_file(work/"plan.json",65536,0)
        xml = _capture_file(work/"candidate.xml",16777216,0)
        current = _capture_file(CONFIG_PATH,16777216)
        _saved_start_plan_scope(json.loads(plan),digest)
        config = _native_preflight(fresh,"strategies")
        _qualified_config(config,detail,True)
        if xml != current or _native_wan() != preimage.verified_wan_device:
            raise SharedOperationError("Auto Remove cold build Config changed")
        queue,_ = _original_epoch_queue()
        with queue.exclusive(existing_only=True):
            if (queue.locked_fd != 3 or _cold_locked_producer(record,3) !=
                    ((preimage.retired_ready_sha256,preimage.idle_producer),preimage.idle_producer)):
                raise SharedOperationError("Auto Remove cold build retired producer changed")
            _zero_processes((CHILD_PID,MONITOR_PID,DAEMON_PID))
            if (_release_hash(COMMON_ACTIVE,0) != preimage.previous_release_sha256 or
                    _empty_kernel(old/"release") != preimage.kernel_state or
                    lineage() != first):
                raise SharedOperationError("Auto Remove cold build STOPPED image changed")
        signature = managed = None
        if sealed:
            raw = _capture_file(work/SEAL,1024,0)
            signature = verify_seal(work,owner=0)
            managed = verify_learning_retired_successor(old,work,digest,digest,preimage.previous_release_sha256)
            if (json.loads(raw) != signature or signature.get("id") != fresh or
                    managed != managed_pin or _capture_file(work/SEAL,1024,0) != raw or
                    verify_seal(work,owner=0) != signature):
                raise SharedOperationError("Auto Remove cold build sealed projection changed")
        if (_capture_file(work/"plan.json",65536,0) != plan or
                _capture_file(work/"candidate.xml",16777216,0) != xml or
                _capture_file(CONFIG_PATH,16777216) != current or
                _native_preflight(fresh,"strategies") != config or
                _native_wan() != preimage.verified_wan_device or
                lineage() != first or store.read() != record):
            raise SharedOperationError("Auto Remove cold build evidence changed")
        return plan,xml,config,signature,managed
    evidence = observe()
    if observe() != evidence:
        raise SharedOperationError("Auto Remove cold build evidence raced")
    return {"generation":fresh,"previous":record["previous"]["id"],
            "tree_sha256":preimage.previous_release_sha256,"sealed":sealed,"managed":evidence[4]}


def _native_retry_auto_remove_cold_prepared_locked(fresh: str, *, config_digest: str,
                                                    config_fd: int, queue_fd: int) -> dict:
    """Transfer a sealed fresh successor after a proven failed cold attempt.

    Keep the same retired physical predecessor and immutable resource
    obligation. A resource pin written before a lost WAL write is reused
    exactly; no previous failed generation may be selected again.
    """
    from auto_detect_effective_known import _native_auto_remove_cold_start_preimage_locked
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from auto_detect_owner import _secure_bytes
    from neutral_shared_apply_source_gate import transferred_saved_config_fd4
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present
    from shared_apply_seal import WORK,SEAL,verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(fresh) is not str or not OP_ID.fullmatch(fresh) or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove cold retry scope refused")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    store = SharedApplyOperation(owner=0)
    def lineage():
        return _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=config_digest,config_fd=config_fd,cold_prepared=True)
    first = lineage()
    failed,prior,witness = first
    journal = witness["journal"]
    history = journal.get("auto_remove_cold_failures",[])
    if failed["phase"] == AUTO_REMOVE_COLD_PREPARED:
        if not history or failed["detail"]["id"] != fresh:
            raise SharedOperationError("Auto Remove cold retry PREPARED identity refused")
        return _native_read_auto_remove_cold_prepared_fd9(fresh,config_digest=config_digest)
    if failed["phase"] != AUTO_REMOVE_COLD_FAILED or "auto_remove_cold_handoff" in journal:
        raise SharedOperationError("Auto Remove cold retry requires FAILED")
    retired,used = _auto_remove_cold_base_chain(journal)
    old_pin = failed["auto_remove_cold_successor"]
    preimage = _auto_remove_cold_preimage(failed)
    if fresh in {failed["detail"]["id"],*used,*(item["detail"]["id"] for item in history)}:
        raise SharedOperationError("Auto Remove cold retry generation already consumed")
    old,work = WORK/failed["previous"]["id"],WORK/fresh
    name = COMMON_ACTIVE.name
    artifacts = (EPOCH_ROOT/fresh,COMMON_ACTIVE.parent/f".{name}.stage.{fresh}",
        COMMON_ACTIVE.parent/f".{name}.old.{fresh}",
        COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{fresh}")
    if history and history[-1] == failed:
        selected = journal["auto_remove_cold_successor"]
        if selected["owner"]["id"] != fresh:
            raise SharedOperationError("Auto Remove cold retry already selected")
    else:
        selected = None

    def qualify():
        require_lifecycle_lock()
        assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
        if (_native_auto_remove_cold_start_preimage_locked(failed["detail"]["id"],config_digest,
                config_fd=config_fd,queue_fd=queue_fd,failed=True) != (failed,preimage) or
                any(_present(path) for path in artifacts)):
            raise SharedOperationError("Auto Remove cold retry pristine preimage changed")
        raw = _capture_file(work/SEAL,1024,0)
        sealed = verify_seal(work,owner=0)
        xml = _secure_bytes(work/"candidate.xml",16777216,0)
        plan = _capture_file(work/"plan.json",65536,0)
        _saved_start_plan_scope(json.loads(plan),config_digest)
        config = transferred_saved_config_fd4(xml,config_fd)
        managed = verify_learning_retired_successor(old,work,config_digest,config_digest,
            preimage.previous_release_sha256)
        if (json.loads(raw) != sealed or sealed.get("id") != fresh or
                config[0] != xml or
                managed != tuple(tuple(row) for row in old_pin["managed"]) or
                _capture_file(work/SEAL,1024,0) != raw or verify_seal(work,owner=0) != sealed or
                _secure_bytes(work/"candidate.xml",16777216,0) != xml or
                _capture_file(work/"plan.json",65536,0) != plan or
                transferred_saved_config_fd4(xml,config_fd) != config or
                store.read() != failed):
            raise SharedOperationError("Auto Remove cold retry immutable evidence changed")
        return {**old_pin,"owner":{**old_pin["owner"],"id":fresh},
            "seal_sha256":hashlib.sha256(raw).hexdigest()}

    pin = qualify()
    if selected is not None and pin != selected:
        raise SharedOperationError("Auto Remove cold retry durable pin differs")
    expected = witness if selected is not None else {**witness,"journal":{**journal,
        "auto_remove_cold_successor":pin,"auto_remove_cold_failures":[*history,failed]}}
    result = _auto_remove_cold_prepared_projection(retired,pin)
    def attest():
        before = lineage()
        if before not in (first,(failed,prior,expected)) or qualify() != pin or lineage() != before:
            raise SharedOperationError("Auto Remove cold retry evidence raced")
        return True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import _pin_auto_remove_cold_retry
    pinned = _pin_auto_remove_cold_retry(Path("/usr/local/etc/zapret2"),
        Path("/var/db/zapret2-restyle/extra-resources"),failed=failed,pin=pin,attest=attest)
    if (pinned != expected or lineage() != (failed,prior,expected) or not attest()):
        raise SharedOperationError("Auto Remove cold retry pin uncertain")
    verify_original_operation_pins(record=result,parent=WORK,owner_uid=0)
    if not attest() or store.read() != failed or store._persist_record(result) != result:
        raise SharedOperationError("Auto Remove cold retry WAL write uncertain")
    if (_native_read_auto_remove_cold_prepared_fd9(fresh,config_digest=config_digest) != result or
            lineage() != (result,prior,expected)):
        raise SharedOperationError("Auto Remove cold retry WAL readback uncertain")
    return result


def _native_finish_auto_remove_cold_resources_locked(record: dict, *, config_fd: int,
                                                       config_digest: str, queue_fd: int) -> str:
    """Detach returned resources only for the actual committed cold owner.

    Recover comparison provenance from the original resource journal, never
    from a caller's old in-memory record. No common WAL or Config write.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_post_drop import _attest_auto_remove_cold_committed_locked
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
            os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1" or
            type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove cold resource completion lock scope refused")
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    store = SharedApplyOperation(owner=0)
    if (type(record) is not dict or record.get("phase") != "committed" or
            store.root != DEFAULT_ROOT or store.owner != 0 or store.read() != record or
            record["detail"]["candidate"] != config_digest):
        raise SharedOperationError("Auto Remove cold resource completion WAL scope refused")
    def lineage():
        current,prior,witness = _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=config_digest,config_fd=config_fd,cold_prepared=True,cold_terminal=True)
        pin = witness["journal"].get("auto_remove_cold_handoff")
        if type(pin) is not dict or current != record or store.read() != record:
            raise SharedOperationError("Auto Remove cold resource completion lineage changed")
        pending = pin["pending_record"]
        if pin != _auto_remove_cold_handoff_pin(pending) or _auto_remove_cold_terminal(pending) != record:
            raise SharedOperationError("Auto Remove cold resource completion projection changed")
        return pending,prior,witness

    pending,prior,witness = lineage()
    def observe():
        if lineage() != (pending,prior,witness):
            raise SharedOperationError("Auto Remove cold resource completion provenance changed")
        data = _attest_auto_remove_cold_committed_locked(record,pending=pending,
            config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd)
        if (type(data) is not dict or data.get("generation") != record["detail"]["id"] or
                data.get("pretraffic_sha256") != pending["auto_remove_cold_staged"]["pretraffic_sha256"] or
                lineage() != (pending,prior,witness) or store.read() != record):
            raise SharedOperationError("Auto Remove cold resource completion evidence changed")
        return data

    first = observe()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from extra_resources_transaction import _finish_auto_remove_recovery_handoff
    result = _finish_auto_remove_recovery_handoff(Path("/usr/local/etc/zapret2"),
        Path("/var/db/zapret2-restyle/extra-resources"),witness=witness,
        attest=lambda:observe() == first,_cold=True)
    require_lifecycle_lock()
    assert_inherited_config_fd(config_fd,CONFIG_PATH,owner_uid=None)
    expected_result = "REMOVED" if "auto_remove_forward_base" in witness["journal"] else "RESTORED"
    if (result != expected_result or store.read() != record or
            _attest_auto_remove_cold_committed_locked(record,pending=pending,
                config_fd=config_fd,config_digest=config_digest,queue_fd=queue_fd) != first or
            store.read() != record):
        raise SharedOperationError("Auto Remove cold resource completion readback uncertain")
    return result


def _native_resume_auto_remove_cold_handoff_locked(*, config_fd: int,
                                                    config_digest: str, queue_fd: int) -> str:
    """Resume exact pending epoch/terminal or committed cold resource handoff.

    Never enters Physical Start; a durable claim alone is not enough.
    An existing final pin requires independent RUNNING proof, not repairs.
    """
    from auto_detect_post_drop import native_finish_auto_remove_cold_epoch_locked
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(config_fd) is not int or config_fd != 4 or
            type(queue_fd) is not int or queue_fd != 3):
        raise SharedOperationError("Auto Remove cold resume lock scope refused")
    require_lifecycle_lock()
    args = {"config_fd":config_fd,"config_digest":config_digest,"queue_fd":queue_fd}
    def lineage():
        return _native_read_auto_remove_recovery_handoff_fd9(
            config_digest=config_digest,config_fd=config_fd,cold_prepared=True,cold_terminal=True)
    actual,prior,witness = lineage()
    pin = witness["journal"].get("auto_remove_cold_handoff")
    if actual["phase"] == AUTO_REMOVE_COLD_EPOCH_FINALIZING:
        pending = actual
        if pin is None:
            data = native_finish_auto_remove_cold_epoch_locked(pending,**args)
            if (type(data) is not dict or data.get("generation") != pending["detail"]["id"] or
                    data.get("pretraffic_sha256") != pending["auto_remove_cold_staged"]["pretraffic_sha256"] or
                    lineage() != (actual,prior,witness)):
                raise SharedOperationError("Auto Remove cold resume epoch evidence changed")
        pin = native_pin_auto_remove_cold_handoff_locked(pending,**args)
        if pin != _auto_remove_cold_handoff_pin(pending):
            raise SharedOperationError("Auto Remove cold resume pin changed")
        expected_witness = {**witness,"journal":{**witness["journal"],"auto_remove_cold_handoff":pin}}
        if lineage() != (pending,prior,expected_witness):
            raise SharedOperationError("Auto Remove cold resume pending lineage changed")
        terminal = _native_finish_auto_remove_cold_committed_locked(pending,**args)
        if terminal != _auto_remove_cold_terminal(pending):
            raise SharedOperationError("Auto Remove cold resume terminal changed")
    elif actual["phase"] == "committed" and type(pin) is dict:
        pending = pin["pending_record"]
        expected_witness = witness
        terminal = actual
        if pin != _auto_remove_cold_handoff_pin(pending) or terminal != _auto_remove_cold_terminal(pending):
            raise SharedOperationError("Auto Remove cold resume committed projection refused")
    else:
        raise SharedOperationError("Auto Remove cold resume phase refused")
    if lineage() != (terminal,prior,expected_witness):
        raise SharedOperationError("Auto Remove cold resume terminal lineage changed")
    return _native_finish_auto_remove_cold_resources_locked(terminal,**args)


def _native_resume_auto_remove_recovery_handoff_locked(*, config_fd: int,
                                                         config_digest: str, queue_fd: int) -> str:
    """Continue an interrupted handoff while the exact engine is still live.

    The real WAL selects the next step. No caller-supplied historical
    record, second launch, cold boot, fallback Stop or resource rollback.
    All physical and historical checks remain in the original qualified
    terminal and resource functions. Failures propagate without replay.
    """
    args = {"config_fd":config_fd,"config_digest":config_digest,"queue_fd":queue_fd}
    actual,pending,witness = _native_read_auto_remove_recovery_handoff_locked(**args)
    if "auto_remove_cold_successor" in witness["journal"]:
        raise SharedOperationError("Auto Remove cold successor continuation required")
    expected = _auto_remove_recovery_terminal(pending)
    if actual == pending:
        terminal = _native_finish_auto_remove_recovery_committed_locked(actual,**args)
        if terminal != expected:
            raise SharedOperationError("Auto Remove handoff continuation terminal changed")
    elif actual == expected:
        terminal = actual
    else:
        raise SharedOperationError("Auto Remove handoff continuation WAL refused")
    actual_again,pending_again,_ = _native_read_auto_remove_recovery_handoff_locked(**args)
    if actual_again != terminal or pending_again != pending:
        raise SharedOperationError("Auto Remove handoff continuation evidence changed")
    result = _native_finish_auto_remove_recovery_resources_locked(terminal,pending=pending,**args)
    if result != "RESTORED":
        raise SharedOperationError("Auto Remove handoff continuation result refused")
    return result


def native_read_auto_remove_recovery_prepared(fresh: str) -> dict:
    """Strict PREPARED-only entry: original S10/build callers cannot resume activation."""
    return _native_read_auto_remove_recovery_pristine(fresh, phase=AUTO_REMOVE_RECOVERY_PREPARED)


def _native_read_auto_remove_recovery_pristine(fresh: str, *, phase: str) -> dict:
    """Read back the sole durable fresh selection and immutable provenance.

    Does not rerun or resume the build, create an epoch, bind, or launch.
    The actual fresh WAL (not the nested old checkpoint) remains authority.
    Future activation must independently requalify Config/P2a/ACK/FD/IPFW.
    """
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present
    from shared_apply_seal import WORK, _attest_retired_remove_restore_layout
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (type(fresh) is not str or not OP_ID.fullmatch(fresh) or
            phase not in (AUTO_REMOVE_RECOVERY_PREPARED, AUTO_REMOVE_RECOVERY_ACTIVATING)):
        raise SharedOperationError("Auto Remove fresh pristine identity refused")
    require_lifecycle_lock()
    store=SharedApplyOperation(owner=0)
    record=store.read()
    if (type(record) is not dict or record.get("phase") != phase or
            record["detail"]["id"] != fresh):
        raise SharedOperationError("Auto Remove fresh PREPARED required")
    _validate_record(record)
    history=record["auto_remove_recovery"]["restored_record"]
    old,trial=WORK/history["previous"]["id"],WORK/history["detail"]["id"]

    def observe():
        require_lifecycle_lock()
        witness=_attest_auto_remove_returned_history(record,history)
        verify_original_operation_pins(record=record,parent=WORK,owner_uid=0)
        if _attest_retired_remove_restore_layout(history,old,trial,COMMON_ACTIVE,owner=0)!="installed":
            raise SharedOperationError("Auto Remove fresh PREPARED restored layout changed")
        name=COMMON_ACTIVE.name
        if any(_present(path) for path in (EPOCH_ROOT/fresh,
                COMMON_ACTIVE.parent/f".{name}.stage.{fresh}",
                COMMON_ACTIVE.parent/f".{name}.old.{fresh}",
                COMMON_ACTIVE.with_name("runtime-v2-backups")/f"{name}-{fresh}")):
            raise SharedOperationError("Auto Remove fresh PREPARED physical residue")
        if store.read()!=record:
            raise SharedOperationError("Auto Remove fresh PREPARED WAL changed")
        return witness

    first=observe()
    if observe()!=first or store.read()!=record:
        raise SharedOperationError("Auto Remove fresh PREPARED evidence raced")
    return record



def _native_auto_remove_verification_scope(trial: str) -> tuple[dict,dict]:
    """Original read-only scope for the PHP joined historical attester.

    The actual fresh WAL can own a staged/bound successor. Its nested
    snapshot is strictly historical and never passed as actual authority.
    """
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    store=SharedApplyOperation(owner=0)
    actual=store.read()
    if type(actual) is dict and actual.get("phase") in AUTO_REMOVE_RECOVERY_PHASES:
        fresh=actual["detail"]["id"]
        checked=(native_read_auto_remove_recovery_prepared(fresh)
                 if actual["phase"]==AUTO_REMOVE_RECOVERY_PREPARED else
                 _native_read_auto_remove_recovery_pristine(fresh, phase=AUTO_REMOVE_RECOVERY_ACTIVATING))
        if checked!=actual:
            raise SharedOperationError("Auto Remove fresh verification WAL changed")
        history=actual["auto_remove_recovery"]["restored_record"]
        if history["detail"]["id"]!=trial:
            raise SharedOperationError("Auto Remove historical trial changed")
        return actual,history
    history=native_read_auto_remove_restore_checkpoint(trial,allow_tree_restored=True)
    if store.read()!=history:
        raise SharedOperationError("Auto Remove historical verification WAL changed")
    return history,history


def native_bound_auto_remove_recovery_record_prepared(operation: str, fresh: str) -> dict:
    """One durable transfer to the exact sealed new generation, still fenced."""
    from auto_detect_origin_map import _capture_file
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock
    if (any(type(value) is not str or not OP_ID.fullmatch(value) for value in (operation,fresh)) or
            operation==fresh):
        raise SharedOperationError("Auto Remove recovery transfer identity refused")
    require_lifecycle_lock()
    store=SharedApplyOperation(owner=0)
    before=native_read_auto_remove_restore_checkpoint(operation,allow_tree_restored=True)
    if before["phase"]!=AUTO_REMOVE_TREE_RESTORED or fresh==before["previous"]["id"]:
        raise SharedOperationError("Auto Remove recovery transfer requires restored tree")
    work=WORK/fresh

    def observe():
        require_lifecycle_lock()
        if store.read()!=before:
            raise SharedOperationError("Auto Remove recovery transfer WAL changed")
        native_bound_auto_remove_recovery_candidate_gate(operation,fresh,sealed=True)
        witness=_attest_auto_remove_returned_history(before,before)
        sealed=verify_seal(work,owner=0)
        raw=_capture_file(work/SEAL,1024,0)
        if (json.loads(raw)!=sealed or sealed.get("id")!=fresh or
                verify_seal(work,owner=0)!=sealed or
                _capture_file(work/SEAL,1024,0)!=raw or store.read()!=before):
            raise SharedOperationError("Auto Remove recovery transfer seal changed")
        return hashlib.sha256(raw).hexdigest(),witness

    first=observe()
    if observe()!=first or store.read()!=before:
        raise SharedOperationError("Auto Remove recovery transfer evidence raced")
    prior=before["previous"]
    result={"schema":SCHEMA,"phase":AUTO_REMOVE_RECOVERY_PREPARED,
        "detail":{"id":fresh,"page":"strategies","base":prior["candidate"],
                  "candidate":prior["candidate"],"changed_fields":[]},
        "previous":prior,"previous_manifest":before["previous_manifest"],
        "auto_remove_recovery":{"schema":1,"restored_record":before,
            "restored_wal_sha256":_auto_remove_checkpoint_digest(before),
            "candidate_seal_sha256":first[0]}}
    _validate_record(result)
    verify_original_operation_pins(record=result,parent=WORK,owner_uid=0)
    require_lifecycle_lock()
    if (_attest_auto_remove_returned_history(before,before)!=first[1] or
            store.read()!=before or store._persist_record(result)!=result):
        raise SharedOperationError("Auto Remove recovery transfer write uncertain")
    if native_read_auto_remove_recovery_prepared(fresh)!=result:
        raise SharedOperationError("Auto Remove recovery transfer readback refused")
    return result


def native_bound_running_auto_recovery_candidate_gate(operation: str, fresh: str,
                                                       *, sealed: bool = False) -> None:
    """Original saved-unchanged detached recovery build, no WAL transition.

    A fresh ID must reproduce saved Config and the fully ACK-qualified
    retired tree, with only original learning identity rebinding.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import _capture_file, verify_learning_retired_successor
    from neutral_schema3_saved_wan_preimage import _native_preflight
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            any(type(value) is not str or not OP_ID.fullmatch(value) for value in (operation, fresh)) or
            fresh == operation or type(sealed) is not bool):
        raise SharedOperationError("RUNNING Auto recovery candidate scope refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record["phase"] != RUNNING_AUTO_RESTORE_REQUIRED or
            record["detail"]["id"] != operation or "running_auto_origin" not in record or
            "recovery" in record["running_auto_origin"] or
            fresh == record["previous"]["id"] or
            fresh == record["running_auto_origin"].get("rebuilt", {}).get("original_detail", {}).get("id") or
            fresh == (record["running_auto_origin"]["retirement"]["previous_record"].get("previous") or {}).get("id")):
        raise SharedOperationError("RUNNING Auto recovery candidate requires exact restore obligation")
    _validate_record(record)
    old, work = WORK / record["previous"]["id"], WORK / fresh
    digest = record["previous"]["candidate"]
    history = native_bound_running_auto_recovery_gate(operation)

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("RUNNING Auto recovery candidate WAL changed")
        regular(WORK, 0, directory=True)
        regular(work, 0, directory=True)
        if not sealed and set(os.listdir(work)) != {"candidate.xml", "plan.json"}:
            raise SharedOperationError("RUNNING Auto recovery requires fresh detached files")
        plan = _capture_file(work / "plan.json", 65536, 0)
        xml = _capture_file(work / "candidate.xml", 16777216, 0)
        live = _capture_file(CONFIG_PATH, 16777216)
        _saved_start_plan_scope(json.loads(plan), digest)
        if live != xml:
            raise SharedOperationError("RUNNING Auto recovery candidate XML changed")
        config = _native_preflight(fresh, "strategies")
        if config != {"result": "prepared", "snapshot": digest, "enabled": "1",
                       "changes": 0, "base": digest, "candidate": digest, "fields": []}:
            raise SharedOperationError("RUNNING Auto recovery saved Config differs")
        signature = None
        if sealed:
            signature = verify_seal(work, owner=0)
            if (verify_learning_retired_successor(old, work, digest, digest, history[1],
                                                  retired_postimages=history[4]) != history[4] or
                    verify_seal(work, owner=0) != signature):
                raise SharedOperationError("RUNNING Auto recovery successor differs from retired image")
        if (_capture_file(work / "plan.json", 65536, 0) != plan or
                _capture_file(work / "candidate.xml", 16777216, 0) != xml or
                _capture_file(CONFIG_PATH, 16777216) != live or
                _native_preflight(fresh, "strategies") != config or store.read() != record):
            raise SharedOperationError("RUNNING Auto recovery candidate source raced")
        return plan, xml, config, signature

    first = observe()
    if (observe() != first or native_bound_running_auto_recovery_gate(operation) != history or
            store.read() != record):
        raise SharedOperationError("RUNNING Auto recovery candidate evidence raced")


def native_bound_running_auto_recovery_record_prepared(operation: str, fresh: str) -> dict:
    """Transfer the original obligation to one fresh sealed saved-Config ID.

    The same original FD9 WAL is the only durable writer. Keep the failed
    detached seal and optional bound root in the original origin marker;
    no terminal predecessor projection, Config save, epoch or physical Start.
    The private original recovery route binds and launches only after this
    durable transfer, with the original saved Start coordinator.
    """
    from auto_detect_origin_map import _capture_file
    from auto_detect_owner import PendingAutoLearningScope
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            any(type(value) is not str or not OP_ID.fullmatch(value) for value in (operation, fresh)) or
            operation == fresh):
        raise SharedOperationError("RUNNING Auto recovery transfer requires original FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    before = store.read()
    if (type(before) is not dict or before["phase"] != RUNNING_AUTO_RESTORE_REQUIRED or
            before["detail"]["id"] != operation or "running_auto_origin" not in before or
            "recovery" in before["running_auto_origin"]):
        raise SharedOperationError("RUNNING Auto recovery transfer exact failed attempt required")
    _validate_record(before)
    work = WORK / fresh

    def observe():
        require_lifecycle_lock()
        if store.read() != before:
            raise SharedOperationError("RUNNING Auto recovery transfer WAL changed")
        native_bound_running_auto_recovery_candidate_gate(operation, fresh, sealed=True)
        sealed = verify_seal(work, owner=0)
        raw = _capture_file(work / SEAL, 1024, 0)
        if (json.loads(raw) != sealed or sealed.get("id") != fresh or
                verify_seal(work, owner=0) != sealed or store.read() != before):
            raise SharedOperationError("RUNNING Auto recovery transfer seal changed")
        return hashlib.sha256(raw).hexdigest()

    first = observe()
    if observe() != first or store.read() != before:
        raise SharedOperationError("RUNNING Auto recovery transfer evidence raced")
    prior = before["previous"]
    result = {"schema": SCHEMA, "phase": "prepared",
              "detail": {"id": fresh, "page": "strategies", "base": prior["candidate"],
                         "candidate": prior["candidate"], "changed_fields": []},
              "previous": prior, "previous_manifest": before["previous_manifest"],
              "running_auto_origin": {**before["running_auto_origin"],
                  "recovery": {"schema": 1, "failed_detail": before["detail"],
                               "failed_manifest": before.get("manifest"),
                               "failed_wal_sha256": PendingAutoLearningScope._digest(before),
                               "candidate_seal_sha256": first}}}
    _validate_record(result)
    verify_original_operation_pins(record=result, parent=WORK, owner_uid=0)
    require_lifecycle_lock()
    if store.read() != before:
        raise SharedOperationError("RUNNING Auto recovery transfer WAL raced before fsync")
    store._persist_record(result)
    if store.read() != result:
        raise SharedOperationError("RUNNING Auto recovery transfer readback refused")
    verify_original_operation_pins(record=result, parent=WORK, owner_uid=0)
    return result


def native_bound_pending_auto_stop_step(operation: str, previous: str, action: str) -> str:
    """Private shell bridge to the ONE original Stop/retirement coordinator.

    Both IDs are required and checked against the actual FD9 WAL. Only
    positive exact warm/partial/exited/cleanup witnesses select a route.
    Never project a terminal owner, force TERM, or replay a physical Stop
    after the durable cleanup checkpoint.
    """
    from auto_detect_owner import PendingAutoLearningScope
    from auto_detect_origin_map import _capture_file, verify_learning_changed_successor
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            any(type(value) is not str or not OP_ID.fullmatch(value)
                for value in (operation, previous)) or operation == previous or
            action not in ("intent", "classify", "warm", "continuation", "finalization",
                           "cleanup-begin", "retire", "handoff")):
        raise SharedOperationError("pending Auto Stop step scope refused")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if action == "intent":
        if (type(record) is not dict or record.get("phase") != "committed" or
                record["detail"]["id"] != previous):
            raise SharedOperationError("pending Auto Stop original owner refused")
        result = native_bound_running_changed_auto_record_intent(operation)
        if (result["previous"]["id"] != previous or store.read() != result):
            raise SharedOperationError("pending Auto Stop intent readback refused")
        return "intent"
    if (type(record) is not dict or record.get("phase") != RUNNING_AUTO_RETIRING or
            record["detail"]["id"] != operation or record["previous"]["id"] != previous):
        raise SharedOperationError("pending Auto Stop exact intent required")
    _validate_record(record)
    if action == "retire":
        if native_bound_pending_auto_retire(operation) != record or store.read() != record:
            raise SharedOperationError("pending Auto Stop retirement readback refused")
        return "retired"
    if action == "handoff":
        result = native_bound_pending_auto_record_prepared(operation)
        if (result["previous"]["id"] != previous or store.read() != result):
            raise SharedOperationError("pending Auto Stop handoff readback refused")
        return "prepared"

    def detached():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("pending Auto Stop intent changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        work = WORK / operation
        sealed = verify_seal(work, owner=0)
        raw = _capture_file(work / SEAL, 1024, 0)
        if (json.loads(raw) != sealed or
                hashlib.sha256(raw).hexdigest() !=
                    record["running_auto_retirement"]["candidate_seal_sha256"]):
            raise SharedOperationError("pending Auto Stop candidate seal changed")
        verify_learning_changed_successor(WORK / previous, work,
            record["detail"]["base"], record["detail"]["candidate"])
        config = _native_preflight(operation, "strategies")
        _qualified_config(config, record["detail"], True)
        if (store.read() != record or verify_seal(work, owner=0) != sealed or
                _native_preflight(operation, "strategies") != config):
            raise SharedOperationError("pending Auto Stop candidate preimage raced")
        return raw, config

    if "stop_cleanup" in record:
        if action != "classify":
            raise SharedOperationError("pending Auto Stop cleanup cannot repeat signals")
        scope = PendingAutoLearningScope.from_record(record)
        proof = _observe_pending_auto_retirement(store, record, scope)
        if _observe_pending_auto_retirement(store, record, scope) != proof:
            raise SharedOperationError("pending Auto Stop cleanup preimage raced")
        return "cleanup"
    first = detached()

    def attest(step):
        args = ({"continuation": True} if step == "continuation" else
                {"finalization": True} if step == "finalization" else {})
        return native_bound_auto_stop_gate(previous, _pending_auto_retirement=record, **args)

    if action == "classify":
        # These are independent read-only exact physical proofs. A failed
        # witness is never an instruction to signal or mutate the kernel.
        qualified = []
        for step in ("warm", "continuation", "finalization"):
            try:
                attest(step)
            except (OSError, ValueError, RuntimeError):
                continue
            qualified.append(step)
        if len(qualified) != 1:
            raise SharedOperationError("pending Auto Stop physical phase ambiguous")
        action = qualified[0]
    step = "finalization" if action == "cleanup-begin" else action
    proof = attest(step)
    if detached() != first or attest(step) != proof or store.read() != record:
        raise SharedOperationError("pending Auto Stop phase changed")
    if action == "cleanup-begin":
        native_bound_stop_cleanup(previous, "begin", _pending_auto_retirement=record)
        current = store.read()
        if (type(current) is not dict or "stop_cleanup" not in current or
                {k:v for k,v in current.items() if k != "stop_cleanup"} != record):
            raise SharedOperationError("pending Auto Stop cleanup readback refused")
    return action


def native_bound_prepare_gate(operation: str, *, running_off: bool = False,
                              stopped_inert: bool = False,
                              retired_disable: bool = False,
                              retired_enable: bool = False,
                              running_voice: bool = False,
                              running_voice_page: str = "voice") -> None:
    """Only a fresh detached ordinary/Found candidate, never a lifecycle permit."""
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_render import regular
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("bound prepare requires original native FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    restored = restored_retired_found_owner(record)
    restored_inert = (running_off is True or stopped_inert is True or running_voice is True) and restored_inert_owner(record)
    if (type(record) is not dict or
            (record.get("phase") != "committed" and not restored and not restored_inert) or
            (committed_manifest(record) or {}).get("schema") not in (1, 2) or
            "found" in record or "failure" in record or bool({"stop_force", "stop_cleanup"} & record.keys()) or
            operation in (record["detail"]["id"], record.get("previous", {}).get("id"))):
        raise SharedOperationError("bound prepare requires ordinary terminal owner")
    owner = committed_owner(record)
    retired = committed_manifest(record)["schema"] == 2
    if (type(running_voice) is not bool or running_voice_page not in ("voice", "strategies") or
            (not running_voice and running_voice_page != "voice") or
            (running_voice and (retired or running_off or stopped_inert or
                                retired_disable or retired_enable))):
        raise SharedOperationError("bound Voice detached build scope refused")
    selector = "voice" if running_voice_page == "voice" else "strategies-after-voice"
    if running_voice and native_bound_list_running_gate(page=selector) != record:
        raise SharedOperationError("bound Voice detached predecessor refused")
    if (type(retired_enable) is not bool or type(retired_disable) is not bool or
            (retired_enable and retired_disable) or
            ((retired_enable or retired_disable) and (not retired or running_off or stopped_inert))):
        raise SharedOperationError("retired transition build scope refused")
    if retired and native_bound_stopped_gui_gate() != 2:
        raise SharedOperationError("bound prepare retired predecessor refused")
    if stopped_inert:
        if native_bound_list_stopped_gate() != record:
            raise SharedOperationError("bound prepare stopped predecessor refused")
    elif restored_inert and not running_voice and native_bound_list_running_gate() != record:
        raise SharedOperationError("bound prepare restored predecessor refused")
    work = WORK / operation

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("bound prepare owner changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        regular(WORK, 0, directory=True)
        regular(work, 0, directory=True)
        if set(os.listdir(work)) != {"candidate.xml", "plan.json"}:
            raise SharedOperationError("bound prepare requires fresh detached work")
        plan_path = work / "plan.json"
        xml_path = work / "candidate.xml"
        def identity(path):
            info = regular(path, 0)
            return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                    info.st_ctime_ns, info.st_mode, info.st_uid, info.st_nlink)

        identities = identity(plan_path), identity(xml_path)
        plan_raw, xml_raw = plan_path.read_bytes(), xml_path.read_bytes()
        if (identity(plan_path), identity(xml_path)) != identities:
            raise SharedOperationError("bound prepare detached source changed")
        plan = json.loads(plan_raw)
        candidate = plan.get("candidate") if type(plan) is dict else None
        general = candidate.get("general") if type(candidate) is dict else None
        hostlist = candidate.get("hostlist") if type(candidate) is dict else None
        # Unchanged OPNsense OptionField values retain native getNodes()
        # dictionaries. Match the selected-flag contract of VoiceModelValues
        # without treating a display label or an ambiguous selection as mode.
        mode = hostlist.get("mode") if type(hostlist) is dict else None
        if type(mode) is dict:
            selected = []
            for name, option in mode.items():
                flag = option.get("selected") if type(option) is dict else None
                if (name not in ("all", "list", "auto") or
                        type(flag) not in (bool, int, str) or flag not in (0, 1, "0", "1")):
                    raise SharedOperationError("bound prepare invalid native mode option")
                if flag in (1, "1"):
                    selected.append(name)
            mode = selected[0] if len(selected) == 1 else None
        if (type(plan) is not dict or plan.get("result") != "prepared" or
                plan.get("page") != (running_voice_page if running_voice else "strategies") or
                plan.get("dependencies") != owner["candidate"] or
                type(general) is not dict or general.get("enabled") not in ("0", "1") or
                mode not in ("all", "list", "auto")):
            raise SharedOperationError("bound prepare detached plan scope refused")
        found_plan = "found_intent" in plan or "found_batch" in plan
        transition_receipt = None
        if mode == "auto":
            # Reuse the existing RUNNING schema1 Strategies build admission.
            # Only the mode-only transition with an unchanged Found preview
            # may reach the detached generator. No journal/producer/Config
            # write or physical promotion is authorized by this branch.
            if (running_off is not True or stopped_inert or running_voice or retired or
                    retired_disable or retired_enable or general["enabled"] != "1" or
                    plan.get("changed_fields") != ["hostlist.mode"] or
                    native_bound_list_running_gate() != record):
                raise SharedOperationError("bound prepare detached plan scope refused")
            from auto_detect_destination_commit import DestinationRefused, _managed_unchanged_found_rows
            from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
            try:
                _managed_unchanged_found_rows(plan)
            except DestinationRefused as exc:
                raise SharedOperationError("bound prepare detached Found batch refused") from exc
            receipt = _native_preflight(operation, "strategies")
            if (type(receipt) is not dict or type(receipt.get("candidate")) is not str or
                    receipt["candidate"] == owner["candidate"]):
                raise SharedOperationError("bound prepare detached plan scope refused")
            transition_receipt = _qualified_config(receipt, {
                "base": owner["candidate"], "candidate": receipt["candidate"],
                "changed_fields": ["hostlist.mode"]}, True)
            if ((identity(plan_path), identity(xml_path)) != identities or
                    plan_path.read_bytes() != plan_raw or xml_path.read_bytes() != xml_raw):
                raise SharedOperationError("bound prepare detached source changed")
        voice_receipt = None
        if running_voice:
            # PHP is still the sole model/field authority: use its existing
            # locked, page-specific merge and model validation, not a second
            # Python whitelist. This detached check has no mutation authority.
            from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
            fields = plan.get("changed_fields")
            if (general["enabled"] != "1" or (running_voice_page == "voice" and found_plan) or
                    type(fields) is not list or
                    not 0 < len(fields) <= 32 or
                    any(type(field) is not str for field in fields) or
                    len(set(fields)) != len(fields)):
                raise SharedOperationError("bound Voice detached plan scope refused")
            if running_voice_page == "strategies" and found_plan:
                from auto_detect_destination_commit import DestinationRefused, _managed_unchanged_found_rows
                try:
                    _managed_unchanged_found_rows(plan)
                except DestinationRefused as exc:
                    raise SharedOperationError("bound Voice return Found write refused") from exc
            receipt = _native_preflight(operation, running_voice_page)
            if (type(receipt) is not dict or type(receipt.get("candidate")) is not str or
                    receipt["candidate"] == owner["candidate"]):
                raise SharedOperationError("bound Voice detached delta refused")
            voice_receipt = _qualified_config(receipt, {
                "base": owner["candidate"], "candidate": receipt["candidate"],
                "changed_fields": fields}, True)
            if ((identity(plan_path), identity(xml_path)) != identities or
                    plan_path.read_bytes() != plan_raw or xml_path.read_bytes() != xml_raw):
                raise SharedOperationError("bound Voice detached source changed")
        # Disabled ordinary candidates still require the later lifecycle
        # executor. A disabled Found plan is only a detached P1 after-image.
        # Native STOPPED owner/CAS/Config evidence is required before writes.
        if retired_disable:
            if (general["enabled"] != "0" or found_plan or
                    type(plan.get("changed_fields")) is not list or
                    not {"general.enabled", "hostlist.mode"} <= set(plan["changed_fields"])):
                raise SharedOperationError("retired disable detached plan refused")
        elif retired_enable:
            if (general["enabled"] != "1" or found_plan or
                    not _retired_stopped_fields(True, plan.get("changed_fields"))):
                raise SharedOperationError("retired enable detached plan refused")
        elif retired and (general["enabled"] != "0" or not found_plan):
            raise SharedOperationError("bound prepare retired successor must be disabled Found")
        if general["enabled"] == "0" and not found_plan and not retired_disable:
            # Only the independently attested running All/List builder can
            # prepare a structural OFF successor. Still detached, no permit.
            if (retired or (not stopped_inert and
                    (running_off is not True or
                     native_bound_start_preflight(owner["id"], "strategies") != "running"))):
                raise SharedOperationError("bound prepare detached plan scope refused")
        if found_plan:
            intent = plan.get("found_intent")
            if (type(intent) is not dict or
                    intent.get("config_revision") != plan["dependencies"] or
                    intent.get("commit_authorized") is not False or
                    type(plan.get("changed_fields")) is not list or
                    type(plan.get("found_batch")) is not dict):
                raise SharedOperationError("bound prepare detached Found intent refused")
            # Reuse the original canonical P1 batch validator. Detached
            # validation grants no physical CAS or Config permission;
            # the existing builder and FD4/P2 transaction reattest live preimages.
            from auto_detect_destination_commit import (
                DestinationRefused, _qualified_shared_found_batch)
            try:
                _qualified_shared_found_batch(plan["found_batch"])
            except (DestinationRefused, OSError, ValueError, TypeError) as exc:
                raise SharedOperationError("bound prepare detached Found batch refused") from exc
        if store.read() != record:
            raise SharedOperationError("bound prepare owner changed")
        return identities, plan_raw, xml_raw, voice_receipt, transition_receipt

    first = observe()
    if observe() != first:
        raise SharedOperationError("bound prepare detached source changed")
    if retired and (native_bound_stopped_gui_gate() != 2 or store.read() != record):
        raise SharedOperationError("bound prepare retired predecessor changed")
    if stopped_inert:
        if native_bound_list_stopped_gate() != record:
            raise SharedOperationError("bound prepare stopped predecessor changed")
    elif restored_inert and not running_voice and native_bound_list_running_gate() != record:
        raise SharedOperationError("bound prepare restored predecessor changed")
    if running_voice and native_bound_list_running_gate(page=selector) != record:
        raise SharedOperationError("bound Voice detached predecessor changed")



def _saved_start_plan_scope(plan: object, saved_digest: str) -> None:
    """Reject anything except PHP's exact no-change enabled Auto shape.

    This is a read-only scope validator, not a new serializer or an
    authorization to alter Config, the installed release or the WAL.
    """
    if (type(plan) is not dict or plan.get("result") != "prepared" or
            plan.get("page") != "strategies" or
            plan.get("dependencies") != saved_digest or
            plan.get("changed_fields") != [] or
            "found_intent" in plan or "found_batch" in plan):
        raise SharedOperationError("saved Start detached plan changed")
    candidate = plan.get("candidate")
    general = candidate.get("general") if type(candidate) is dict else None
    hostlist = candidate.get("hostlist") if type(candidate) is dict else None
    mode = hostlist.get("mode") if type(hostlist) is dict else None
    if type(mode) is dict:
        selected = []
        for name, option in mode.items():
            flag = option.get("selected") if type(option) is dict else None
            if (name not in ("all", "list", "auto") or
                    type(flag) not in (bool, int, str) or flag not in (0, 1, "0", "1")):
                raise SharedOperationError("saved Start invalid native mode")
            if flag in (1, "1"):
                selected.append(name)
        mode = selected[0] if len(selected) == 1 else None
    if (type(general) is not dict or general.get("enabled") != "1" or
            mode != "auto"):
        raise SharedOperationError("saved Start requires unchanged enabled Auto")


def _changed_auto_plan_scope(plan: object, saved_digest: str) -> str:
    """A distinct detached schedule-only enabled Auto edit, not saved Start."""
    if (type(plan) is not dict or plan.get("changed_fields") != ["general.autorestart"]):
        raise SharedOperationError("changed Auto detached schedule scope refused")
    # Keep the existing unchanged validator's exact page, dependencies,
    # enabled, selected native mode and absence-of-Found requirements.
    _saved_start_plan_scope({**plan, "changed_fields": []}, saved_digest)
    value = plan["candidate"]["general"].get("autorestart")
    if type(value) is not str or value not in ("off", "hourly", "daily", "weekly", "monthly"):
        raise SharedOperationError("changed Auto detached schedule value refused")
    return value


def _changed_auto_model_scope(old_xml: bytes, new_xml: bytes, value: str) -> None:
    """Verify all original plugin scalar settings except the one actual edit.

    Native PHP still owns logical digests and Config::save. Do not invent a
    parallel serializer or allow this comparison to grant a write.
    """
    from config_projection_opnsense import xml_snapshot
    old, new = xml_snapshot(old_xml), xml_snapshot(new_xml)
    old_general, new_general = old["general"], new["general"]
    if (old_general.get("enabled") != "1" or new_general.get("enabled") != "1" or
            old["hostlist"].get("mode") != "auto" or new["hostlist"].get("mode") != "auto" or
            old_general.get("autorestart") not in ("off", "hourly", "daily", "weekly", "monthly") or
            value not in ("off", "hourly", "daily", "weekly", "monthly") or
            new_general.get("autorestart") != value or old_general["autorestart"] == value or
            {**old, "general": {**old_general, "autorestart": value}} != new):
        raise SharedOperationError("changed Auto model contains an unqualified delta")


def native_bound_inert_saved_state(operation: str, page: str) -> str:
    """Exact saved terminal All/List ON/OFF and actual runtime, no mutation.

    Unlike Stop, this observer requires the saved Config image. OFF does
    not require WAN and cannot authorize a running or partial owner.
    """
    from neutral_root_stage import _verify_original_pinned_root
    from neutral_schema3_saved_wan_preimage import _native_call, _PHP, _CONFIG
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or page not in ("voice", "strategies")):
        raise SharedOperationError("bound inert saved state native scope required")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if not _bound_inert_failure_scope(record):
        raise SharedOperationError("bound inert saved state terminal owner required")
    owner, pin = committed_owner(record), committed_manifest(record)
    if owner["id"] != operation or owner["page"] != page:
        raise SharedOperationError("bound inert saved state owner changed")

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("bound inert saved state journal changed")
        root = json.loads(_verify_original_pinned_root(
            detail=owner, binding=pin, parent=WORK, owner_uid=0))
        enabled = root["service"]["enabled"]
        if type(enabled) is not bool or root["service"]["target_mode"] not in ("all", "list"):
            raise SharedOperationError("bound inert saved state mode refused")
        raw = _native_call((_PHP, _CONFIG, "saved", operation, page))
        expected = {"result":"committed","snapshot":owner["candidate"],
                    "enabled":"1" if enabled else "0"}
        if raw.count(b"\n") != 1 or not raw.endswith(b"\n") or json.loads(raw) != expected:
            raise SharedOperationError("bound inert saved state Config changed")
        state = native_bound_start_preflight(operation, page, _inert_stop_only=True)
        if state not in ("running", "stopped") or (not enabled and state != "stopped"):
            raise SharedOperationError("bound inert saved state physical mismatch")
        if _native_call((_PHP, _CONFIG, "saved", operation, page)) != raw or store.read() != record:
            raise SharedOperationError("bound inert saved state changed")
        return ("on-" if enabled else "off-") + state

    first = observe()
    if observe() != first:
        raise SharedOperationError("bound inert saved state raced")
    return first


def native_bound_list_stopped_gate(operation: str | None = None) -> dict:
    """Detached STOPPED All/List build; never a launcher or Config permit."""
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            (operation is not None and
             (type(operation) is not str or not OP_ID.fullmatch(operation)))):
        raise SharedOperationError("bound stopped List Apply requires original FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if not _bound_inert_failure_scope(record) or "failure" in record:
        raise SharedOperationError("bound stopped List Apply terminal owner required")
    prior = committed_owner(record)
    if prior["page"] != "strategies":
        raise SharedOperationError("bound stopped List Apply requires Strategies owner")
    if (operation is not None and operation in
            (prior["id"], record["detail"]["id"], (record.get("previous") or {}).get("id"))):
        raise SharedOperationError("bound stopped List Apply reused ID")
    if restored_inert_owner(record) and _attest_restored_inert_layout(record)[1:3] != (None, None):
        raise SharedOperationError("bound stopped List Apply unresolved residue")
    if native_bound_inert_saved_state(prior["id"], prior["page"]) not in ("on-stopped","off-stopped"):
        raise SharedOperationError("bound stopped List Apply requires STOPPED")
    if operation is not None:
        native_bound_prepare_gate(operation, stopped_inert=True)
    if store.read() != record:
        raise SharedOperationError("bound stopped List Apply owner changed")
    return record


def native_bound_list_running_gate(operation: str | None = None, *, page: str = "strategies") -> dict:
    """Original terminal inert schema1 RUNNING owner; detached build only."""
    from shared_apply_seal import WORK
    from neutral_root_stage import _verify_original_pinned_root
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            (operation is not None and
             (type(operation) is not str or not OP_ID.fullmatch(operation)))):
        raise SharedOperationError("bound List Apply requires original FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    prior, pin = committed_owner(record), committed_manifest(record)
    restored = restored_inert_owner(record)
    if (type(record) is not dict or (record.get("phase") != "committed" and not restored) or
            {"found", "failure", "stop_force", "stop_cleanup"} & record.keys() or
            type(prior) is not dict or type(pin) is not dict or
            pin.get("schema") != 1 or page not in ("strategies", "voice", "strategies-after-voice") or
            prior["page"] not in (("strategies", "voice") if page == "voice" else
                ("voice",) if page == "strategies-after-voice" else ("strategies",)) or
            (operation is not None and operation in
             (record["detail"]["id"], prior["id"], (record.get("previous") or {}).get("id")))):
        raise SharedOperationError("bound List Apply requires ordinary terminal schema1")
    if restored and _attest_restored_inert_layout(record)[1:3] != (None, None):
        raise SharedOperationError("bound List Apply requires closed restored atomic residue")
    root = json.loads(_verify_original_pinned_root(
        detail=prior, binding=pin, parent=WORK, owner_uid=0))
    if (root["service"]["target_mode"] not in ("all", "list") or
            root["service"]["enabled"] is not True or
            native_bound_start_preflight(prior["id"], prior["page"]) != "running" or
            store.read() != record):
        raise SharedOperationError("bound List Apply requires verified RUNNING")
    if operation is not None:
        if page == "voice":
            native_bound_prepare_gate(operation, running_voice=True)
        elif page == "strategies-after-voice":
            native_bound_prepare_gate(operation, running_voice=True, running_voice_page="strategies")
        else:
            native_bound_prepare_gate(operation, running_off=True)
        # Original detached prepare already validates any P1 plan. The
        # final semantic gate may accept only all-three-source unchanged
        # previews, never a physical Found write on this running route.
        if store.read() != record:
            raise SharedOperationError("bound List Apply owner changed")
    return record


def native_bound_no_change_gate(operation: str | None = None, *, sealed: bool = False) -> str:
    """Original FD9 detached unchanged Auto Apply; never physical authority."""
    from auto_detect_origin_map import verify_learning_start_successor
    from neutral_schema3_saved_wan_preimage import _native_preflight
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            (operation is not None and
             (type(operation) is not str or not OP_ID.fullmatch(operation))) or
            (sealed and operation is None)):
        raise SharedOperationError("unchanged Apply requires native FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    prior, pin = committed_owner(record), committed_manifest(record)
    if (type(record) is not dict or record.get("phase") != "committed" or
            {"found", "failure", "stop_force", "stop_cleanup"} & record.keys() or
            type(prior) is not dict or type(pin) is not dict or
            pin.get("schema") != 2 or prior["page"] != "strategies" or
            (operation is not None and operation in
             (prior["id"], (record.get("previous") or {}).get("id")))):
        raise SharedOperationError("unchanged Apply requires committed Auto owner")

    def running():
        require_lifecycle_lock()
        if (store.read() != record or
                native_bound_start_preflight(prior["id"], "strategies") != "running" or
                store.read() != record):
            raise SharedOperationError("unchanged Apply running owner changed")

    running()
    if operation is None:
        return prior["id"]
    work = WORK / operation

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("unchanged Apply owner changed")
        regular(WORK, 0, directory=True)
        regular(work, 0, directory=True)
        if not sealed and set(os.listdir(work)) != {"candidate.xml", "plan.json"}:
            raise SharedOperationError("unchanged Apply requires detached original files")
        def image(name, limit):
            path = work / name
            before = regular(path, 0)
            if before.st_size > limit:
                raise SharedOperationError("unchanged Apply input too large")
            raw = path.read_bytes()
            after = regular(path, 0)
            def identity(info):
                return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                        info.st_ctime_ns, info.st_mode, info.st_uid, info.st_nlink)
            if identity(before) != identity(after) or len(raw) != before.st_size:
                raise SharedOperationError("unchanged Apply detached input changed")
            return raw, identity(before)
        plan, xml = image("plan.json", 65536), image("candidate.xml", 16777216)
        _saved_start_plan_scope(json.loads(plan[0]), prior["candidate"])
        config = _native_preflight(operation, "strategies")
        if (type(config) is not dict or config.get("result") != "prepared" or
                config.get("base") != prior["candidate"] or
                config.get("candidate") != prior["candidate"] or
                config.get("snapshot") != prior["candidate"] or
                config.get("fields") != [] or config.get("changes") != 0 or
                config.get("enabled") != "1"):
            raise SharedOperationError("unchanged Apply native Config drift")
        signature = None
        if sealed:
            signature = verify_seal(work, owner=0)
            if signature["sha256"]["plan.json"] != hashlib.sha256(plan[0]).hexdigest():
                raise SharedOperationError("unchanged Apply seal plan drift")
            verify_learning_start_successor(WORK / prior["id"], work, prior["candidate"])
            if verify_seal(work, owner=0) != signature:
                raise SharedOperationError("unchanged Apply seal changed")
        if (image("plan.json", 65536) != plan or
                image("candidate.xml", 16777216) != xml or store.read() != record):
            raise SharedOperationError("unchanged Apply input changed")
        return plan, xml, config, signature

    before = observe()
    if observe() != before:
        raise SharedOperationError("unchanged Apply preimage raced")
    running()
    return prior["id"]


def native_bound_running_changed_auto_gate(operation: str, *, sealed: bool = False) -> tuple[str, str]:
    """Read-only admission of a schedule edit against a healthy RUNNING Auto owner.

    This is detached validation, NOT a Stop or activation permit. A later
    coordinator must separately persist original running intent and attest
    retirement. The original PHP Config writer and FD9 remain authoritative.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from auto_detect_origin_map import verify_learning_changed_successor
    from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation) or
            type(sealed) is not bool):
        raise SharedOperationError("RUNNING changed Auto requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    prior_id = native_bound_no_change_gate()
    prior = committed_owner(record)
    if (store.read() != record or prior is None or prior["id"] != prior_id or
            operation in (prior_id, (record.get("previous") or {}).get("id"))):
        raise SharedOperationError("RUNNING changed Auto owner or candidate refused")
    old_work, work = WORK / prior_id, WORK / operation

    def identity(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                info.st_ctime_ns, info.st_mode, info.st_uid, info.st_gid, info.st_nlink)

    def image(path, limit, *, live=False):
        before = path.lstat() if live else regular(path, 0)
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise SharedOperationError("RUNNING changed Auto input refused")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            if identity(os.fstat(fd)) != identity(before):
                raise SharedOperationError("RUNNING changed Auto input changed")
            raw = os.read(fd, before.st_size + 1)
            if (len(raw) != before.st_size or identity(os.fstat(fd)) != identity(before)
                    or identity(path.lstat()) != identity(before)):
                raise SharedOperationError("RUNNING changed Auto input changed")
            return raw, identity(before)
        finally:
            os.close(fd)

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("RUNNING changed Auto journal changed")
        for directory in (WORK, old_work, work):
            regular(directory, 0, directory=True)
        if not sealed and set(os.listdir(work)) != {"candidate.xml", "plan.json"}:
            raise SharedOperationError("RUNNING changed Auto requires detached original files")
        plan = image(work / "plan.json", 65536)
        xml = image(work / "candidate.xml", 16777216)
        old_xml = image(old_work / "candidate.xml", 16777216)
        live_xml = image(CONFIG_PATH, 16777216, live=True)
        value = _changed_auto_plan_scope(json.loads(plan[0]), prior["candidate"])
        _changed_auto_model_scope(old_xml[0], xml[0], value)
        _changed_auto_model_scope(live_xml[0], xml[0], value)
        config = _native_preflight(operation, "strategies")
        if (type(config) is not dict or type(config.get("candidate")) is not str or
                not DIGEST.fullmatch(config["candidate"]) or
                config["candidate"] == prior["candidate"]):
            raise SharedOperationError("RUNNING changed Auto native Config delta refused")
        _qualified_config(config, {"base": prior["candidate"],
            "candidate": config["candidate"], "changed_fields": ["general.autorestart"]}, True)
        signature = None
        if sealed:
            signature = verify_seal(work, owner=0)
            if (signature["sha256"]["plan.json"] != hashlib.sha256(plan[0]).hexdigest()
                    or signature["sha256"]["candidate.xml"] != hashlib.sha256(xml[0]).hexdigest()):
                raise SharedOperationError("RUNNING changed Auto seal input drift")
            verify_learning_changed_successor(old_work, work, prior["candidate"], config["candidate"])
            if verify_seal(work, owner=0) != signature:
                raise SharedOperationError("RUNNING changed Auto seal changed")
        if (image(work / "plan.json", 65536) != plan
                or image(work / "candidate.xml", 16777216) != xml
                or image(old_work / "candidate.xml", 16777216) != old_xml
                or image(CONFIG_PATH, 16777216, live=True) != live_xml
                or _native_preflight(operation, "strategies") != config
                or store.read() != record):
            raise SharedOperationError("RUNNING changed Auto input raced")
        return plan, xml, old_xml, live_xml, config, signature

    before = observe()
    if (observe() != before or native_bound_no_change_gate() != prior_id
            or store.read() != record):
        raise SharedOperationError("RUNNING changed Auto preimage raced")
    return prior_id, before[4]["candidate"]


def _running_auto_retirement_proof_sha256(proof) -> str:
    """Bind the live process proof AND immutable original epoch, without P1."""
    from auto_detect_epoch_receipts import EpochReceipts
    from shared_apply_seal import WORK
    epoch = EpochReceipts(owner_uid=0).verify_learning_stopped_epoch(
        proof, workspace=WORK / proof.operation_id)
    return _running_auto_retirement_digest(proof, epoch)


def _running_auto_retirement_digest(proof, epoch: dict) -> str:
    """One canonical binding shared by running and exited native witnesses."""
    from dataclasses import asdict
    from auto_detect_owner import LearningGenerationProof
    from auto_detect_epoch_receipts import _canonical
    if type(proof) is not LearningGenerationProof or type(epoch) is not dict:
        raise SharedOperationError("RUNNING Auto retirement proof type refused")
    return hashlib.sha256(json.dumps({
        "running": asdict(proof), "epoch_sha256": hashlib.sha256(_canonical(epoch)).hexdigest()},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False).encode("ascii")).hexdigest()


def native_bound_running_changed_auto_record_intent(operation: str) -> dict:
    """Persist the exact pre-Stop RUNNING Auto intent using the original WAL.

    No CLI, Stop, root binding, or physical transition is exposed by this
    primitive. Future recovery must consume this exact nonterminal record;
    generic Apply/Start/Stop cannot interpret it as a terminal owner.
    """
    from auto_detect_owner import LearningGenerationProof, attest_learning_running_generation
    from auto_detect_origin_map import _capture_file
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("RUNNING Auto retirement requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    old = store.read()
    if type(old) is not dict or old.get("phase") != "committed":
        raise SharedOperationError("RUNNING Auto retirement requires terminal predecessor")

    def observe():
        require_lifecycle_lock()
        if store.read() != old:
            raise SharedOperationError("RUNNING Auto retirement journal changed")
        owner, candidate = native_bound_running_changed_auto_gate(operation, sealed=True)
        proof = attest_learning_running_generation()
        if (type(proof) is not LearningGenerationProof or
                owner != old["detail"]["id"] or proof.operation_id != owner or
                proof.generation != owner or proof.owner_candidate_sha256 != old["detail"]["candidate"]):
            raise SharedOperationError("RUNNING Auto retirement running proof refused")
        work = WORK / operation
        before = verify_seal(work, owner=0)
        raw = _capture_file(work / SEAL, 1024, 0)
        if (json.loads(raw) != before or verify_seal(work, owner=0) != before or
                attest_learning_running_generation() != proof or store.read() != old):
            raise SharedOperationError("RUNNING Auto retirement source raced")
        proof_sha = _running_auto_retirement_proof_sha256(proof)
        if (attest_learning_running_generation() != proof or
                _running_auto_retirement_proof_sha256(proof) != proof_sha or store.read() != old):
            raise SharedOperationError("RUNNING Auto retirement epoch raced")
        return owner, candidate, hashlib.sha256(raw).hexdigest(), proof_sha

    first = observe()
    if observe() != first or store.read() != old:
        raise SharedOperationError("RUNNING Auto retirement witness raced")
    owner, candidate, seal_sha, running_sha = first
    detail = {"id": operation, "page": "strategies", "base": old["detail"]["candidate"],
              "candidate": candidate, "changed_fields": ["general.autorestart"]}
    result = {"schema": SCHEMA, "phase": RUNNING_AUTO_RETIRING, "detail": detail,
              "previous": old["detail"], "previous_manifest": old["manifest"],
              "running_auto_retirement": {"schema": 1, "previous_record": old,
                  "candidate_seal_sha256": seal_sha, "running_proof_sha256": running_sha}}
    _validate_record(result)
    require_lifecycle_lock()
    if store.read() != old:
        raise SharedOperationError("RUNNING Auto retirement pre-fsync owner changed")
    store._persist_record(result)
    if store.read() != result:
        raise SharedOperationError("RUNNING Auto retirement durable readback refused")
    return result


def native_bound_running_auto_cancel_intent(operation: str) -> dict:
    """Warm recovery only, before any original physical Stop took effect.

    Restore the exact previous WAL only if its full original RUNNING
    witness, saved Config, immutable epoch and sealed candidate remain
    unchanged. A partial/exited owner is NOT a warm cancellation and
    must keep the original intent for its dedicated retirement recovery.
    """
    from auto_detect_origin_map import _capture_file
    from neutral_schema3_quiescent_preimage import EPOCH_ROOT, _present, _reject_cold_recovery_residue
    from shared_apply_seal import WORK, SEAL, verify_seal
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("RUNNING Auto cancellation requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") != RUNNING_AUTO_RETIRING or
            record["detail"]["id"] != operation or "stop_cleanup" in record):
        raise SharedOperationError("RUNNING Auto cancellation intent mismatch")
    _validate_record(record)
    marker = record["running_auto_retirement"]
    previous = marker["previous_record"]

    def observe():
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("RUNNING Auto cancellation journal changed")
        if native_bound_start_preflight(previous["detail"]["id"], "strategies",
                _running_auto_retirement=record) != "running-auto-retirement-warm":
            raise SharedOperationError("RUNNING Auto cancellation requires exact warm predecessor")
        # No candidate epoch or installed runtime transition can be ignored.
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        name = COMMON_ACTIVE.name
        locations = (EPOCH_ROOT / operation,
            COMMON_ACTIVE.parent / f".{name}.stage.{operation}",
            COMMON_ACTIVE.parent / f".{name}.old.{operation}",
            COMMON_ACTIVE.with_name("runtime-v2-backups") / f"{name}-{operation}")
        if any(_present(item) for item in locations):
            raise SharedOperationError("RUNNING Auto cancellation candidate transition residue")
        work = WORK / operation
        verified = verify_seal(work, owner=0)
        raw = _capture_file(work / SEAL, 1024, 0)
        if (json.loads(raw) != verified or
                hashlib.sha256(raw).hexdigest() != marker["candidate_seal_sha256"] or
                verify_seal(work, owner=0) != verified or store.read() != record):
            raise SharedOperationError("RUNNING Auto cancellation candidate seal changed")
        return raw, verified

    first = observe()
    if observe() != first or store.read() != record:
        raise SharedOperationError("RUNNING Auto cancellation witness raced")
    require_lifecycle_lock()
    store._persist_record(previous)
    if store.read() != previous:
        raise SharedOperationError("RUNNING Auto cancellation durable readback refused")
    return previous


def native_bound_saved_start_build_gate(operation: str) -> None:
    """Preserve the exact saved-unchanged public Start build admission."""
    _native_bound_auto_successor_build_gate(operation, changed=False)


def native_bound_changed_auto_build_gate(operation: str) -> None:
    """Read-only detached schedule edit; not connected to public activation."""
    _native_bound_auto_successor_build_gate(operation, changed=True)


def _native_bound_auto_successor_build_gate(operation: str, *, changed: bool) -> None:
    """Read-only original FD9 admission of a stopped Auto successor.

    Only a fresh detached work directory may be inspected. The old root,
    Config, stopped processes, retirement ACK/archives, base-only queue and
    existing P2a lock must remain exact. This does NOT prepare a new WAL,
    acquire FD4, create inboxes, signal an engine or grant Start permission.
    """
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_learning_gc import qualified_completed_learning
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_quiescent_preimage import (
        EPOCH_ROOT, _retired_ready_digest, _verify_idle_producer)
    from neutral_schema3_saved_wan_preimage import _native_preflight
    from shared_apply_render import regular
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("saved Start build requires original root FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    pin = committed_manifest(record)
    prior = committed_owner(record)
    if (type(record) is not dict or
            (record.get("phase") != "committed" and not restored_auto_start_owner(record)) or
            pin is None or pin["schema"] != 2 or type(prior) is not dict or
            prior["page"] != "strategies" or "failure" in record or
            "found" in record or "first_retry_archive" in record or
            operation in (prior["id"], record["detail"]["id"],
                          record.get("previous", {}).get("id"))):
        raise SharedOperationError("saved Start build requires committed Auto predecessor")
    if native_bound_start_preflight(prior["id"], "strategies") != "stopped":
        raise SharedOperationError("saved Start build predecessor is not STOPPED")
    workspace = WORK / operation
    old_work = WORK / prior["id"]

    def identity(path: Path) -> tuple:
        info = regular(path, 0)
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                info.st_ctime_ns, info.st_mode, info.st_uid, info.st_nlink)

    def observe() -> tuple:
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("saved Start build journal changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        regular(WORK, 0, directory=True)
        regular(workspace, 0, directory=True)
        if set(os.listdir(workspace)) != {"candidate.xml", "plan.json"}:
            raise SharedOperationError("saved Start build requires detached original files")
        plan_path = workspace / "plan.json"
        xml_path = workspace / "candidate.xml"
        before = identity(plan_path), identity(xml_path)
        if before[0][2] > 65536 or before[1][2] > 16777216:
            raise SharedOperationError("saved Start candidate exceeds fixed bounds")
        plan_raw = plan_path.read_bytes()
        candidate_xml = xml_path.read_bytes()
        if (before != (identity(plan_path), identity(xml_path)) or
                len(plan_raw) != before[0][2] or
                len(candidate_xml) != before[1][2]):
            raise SharedOperationError("saved Start candidate inode changed")
        plan = json.loads(plan_raw)
        if changed:
            schedule = _changed_auto_plan_scope(plan, prior["candidate"])
        else:
            _saved_start_plan_scope(plan, prior["candidate"])
        # Original native Config lock and digest owner remain PHP.
        config = _native_preflight(operation, "strategies")
        if changed:
            from neutral_schema3_saved_wan_preimage import _qualified_config
            if (type(config) is not dict or type(config.get("candidate")) is not str or
                    not DIGEST.fullmatch(config["candidate"]) or
                    config["candidate"] == prior["candidate"]):
                raise SharedOperationError("changed Auto native Config delta refused")
            _qualified_config(config, {"base": prior["candidate"],
                "candidate": config["candidate"], "changed_fields": ["general.autorestart"]}, True)
        elif (type(config) is not dict or config.get("base") != prior["candidate"] or
                config.get("candidate") != prior["candidate"] or
                config.get("fields") != [] or config.get("enabled") != "1"):
            raise SharedOperationError("saved Start native Config does not match")
        # No-change retains the original byte-identical saved XML check.
        # Changed candidates must differ by just the admitted model field.
        from auto_detect_original_lock_handoff import CONFIG_PATH
        fd = os.open(CONFIG_PATH, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            current = os.fstat(fd)
            if changed:
                if not stat.S_ISREG(current.st_mode) or not 0 < current.st_size <= 16777216:
                    raise SharedOperationError("changed Auto native Config source refused")
                live_xml = os.read(fd, current.st_size + 1)
                def pin(info):
                    return (info.st_dev, info.st_ino, info.st_size, info.st_mode,
                            info.st_uid, info.st_gid, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)
                if (len(live_xml) != current.st_size or pin(os.fstat(fd)) != pin(current) or
                        pin(CONFIG_PATH.lstat()) != pin(current)):
                    raise SharedOperationError("changed Auto native Config source changed")
                from auto_detect_origin_map import _capture_file
                old_xml = _capture_file(old_work / "candidate.xml", 16777216, 0)
                _changed_auto_model_scope(old_xml, candidate_xml, schedule)
                _changed_auto_model_scope(live_xml, candidate_xml, schedule)
                if _native_preflight(operation, "strategies") != config:
                    raise SharedOperationError("changed Auto native Config preflight raced")
            elif (not stat.S_ISREG(current.st_mode) or
                    current.st_size != len(candidate_xml) or
                    os.read(fd, len(candidate_xml) + 1) != candidate_xml or
                    os.fstat(fd) != current):
                raise SharedOperationError("saved Start XML differs from original Config")
        finally:
            os.close(fd)
        queue, receipts = _original_epoch_queue()
        with queue.exclusive(existing_only=True):
            idle = _verify_idle_producer(queue, receipts)
            ready = _retired_ready_digest(EPOCH_ROOT, prior["id"], 0)
            qualified_completed_learning(
                receipts, queue, prior["id"], expected_candidate=prior["candidate"],
                expected_ready_sha256=ready)
            if (_verify_idle_producer(queue, receipts) != idle or
                    _retired_ready_digest(EPOCH_ROOT, prior["id"], 0) != ready or
                    store.read() != record):
                raise SharedOperationError("saved Start retired original changed")
        if (identity(plan_path), identity(xml_path)) != before:
            raise SharedOperationError("saved Start detached inode changed")
        if store.read() != record:
            raise SharedOperationError("saved Start committed owner changed")
        result = (before, hashlib.sha256(plan_raw).hexdigest(), hashlib.sha256(candidate_xml).hexdigest(), ready, idle)
        return (*result, config) if changed else result

    before = observe()
    if observe() != before or native_bound_start_preflight(prior["id"], "strategies") != "stopped":
        raise SharedOperationError("saved Start build preimage raced")



def native_bound_saved_start_sealed_gate(operation: str) -> None:
    """Preserve the strict original saved-unchanged sealed successor gate."""
    _native_bound_auto_successor_sealed_gate(operation, changed=False)


def native_bound_changed_auto_sealed_gate(operation: str) -> None:
    """Read-only changed Auto sealed successor; no public lifecycle permit."""
    _native_bound_auto_successor_sealed_gate(operation, changed=True)


def _native_bound_auto_successor_sealed_gate(operation: str, *, changed: bool) -> None:
    """Verify one rebuilt sealed Auto generation before any WAL write.

    The original shell has already used the protected detached PHP candidate,
    source parity and the ONE existing bundle seal. It may present that
    *inert* artifact only if the native release equals the exact historical
    stopped Auto generation with generation identity rebinding. This is not
    a physical Start permit; its sole effect is a bounded read-only result.
    """
    from auto_detect_origin_map import verify_learning_start_successor, verify_learning_changed_successor
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("sealed Start successor requires original native FD9")
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    pin = committed_manifest(record)
    prior = committed_owner(record)
    if (type(record) is not dict or
            (record.get("phase") != "committed" and not restored_auto_start_owner(record)) or
            "failure" in record or "found" in record or type(prior) is not dict or
            pin is None or pin["schema"] != 2 or
            prior["page"] != "strategies" or
            operation in (prior["id"], record["detail"]["id"],
                          record.get("previous", {}).get("id"))):
        raise SharedOperationError("sealed Start successor lacks original stopped owner")
    old = WORK / prior["id"]
    new = WORK / operation

    def observe() -> tuple:
        require_lifecycle_lock()
        if store.read() != record:
            raise SharedOperationError("sealed Start successor journal changed")
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        from shared_apply_render import regular
        regular(new, 0, directory=True)
        qualified = verify_seal(new, owner=0)
        plan = json.loads((new / "plan.json").read_bytes())
        if changed:
            _changed_auto_plan_scope(plan, prior["candidate"])
            from neutral_schema3_saved_wan_preimage import _native_preflight, _qualified_config
            config = _native_preflight(operation, "strategies")
            if (type(config) is not dict or type(config.get("candidate")) is not str or
                    not DIGEST.fullmatch(config["candidate"]) or
                    config["candidate"] == prior["candidate"]):
                raise SharedOperationError("changed Auto sealed Config delta refused")
            _qualified_config(config, {"base": prior["candidate"],
                "candidate": config["candidate"], "changed_fields": ["general.autorestart"]}, True)
            verify_learning_changed_successor(old, new, prior["candidate"], config["candidate"])
            if _native_preflight(operation, "strategies") != config:
                raise SharedOperationError("changed Auto sealed native Config raced")
        else:
            _saved_start_plan_scope(plan, prior["candidate"])
            # Retain exact unchanged release projection.
            verify_learning_start_successor(old, new, prior["candidate"])
        if store.read() != record:
            raise SharedOperationError("sealed Start successor original owner raced")
        return (qualified, config) if changed else qualified

    if native_bound_start_preflight(prior["id"], "strategies") != "stopped":
        raise SharedOperationError("sealed Start successor requires STOPPED")
    initial = observe()
    if (observe() != initial or
            native_bound_start_preflight(prior["id"], "strategies") != "stopped"):
        raise SharedOperationError("sealed Start successor changed during witness")


def native_bound_saved_start_record_prepared(operation: str) -> dict:
    return _native_bound_auto_successor_record_prepared(operation, changed=False)


def native_bound_changed_auto_record_prepared(operation: str) -> dict:
    return _native_bound_auto_successor_record_prepared(operation, changed=True)


def native_bound_auto_remove_record_prepared(operation: str) -> dict:
    """Private resource-pinned Auto successor PREPARED, never a Start permit.

    The caller must already hold setup.lock -> original FD9 and have
    quarantined the exact extras. No public dispatcher invokes this entry
    until both resource recovery directions have been qualified.
    """
    return _native_bound_auto_successor_record_prepared(operation, changed=False,
                                                       remove_trial=True)


def _native_bound_auto_successor_record_prepared(operation: str, *, changed: bool,
                                                  remove_trial: bool = False) -> dict:
    """The ONE original FD9 WAL PREPARED transition for sealed stopped Auto.

    The immutable source is independently checked twice before the first
    fsynced journal write. No second writer, Config save, P2a acquisition,
    launcher, IPFW change or implicit ACTIVATING follows from this method.
    After a successful PREPARED fsync, all ordinary lifecycle paths remain
    blocked until the qualified original coordinator takes over.
    """
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_saved_wan_preimage import _native_preflight
    from shared_apply_render import regular
    from shared_apply_seal import WORK, verify_seal
    from voice_ipfw_adapter import require_lifecycle_lock

    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
            type(operation) is not str or not OP_ID.fullmatch(operation)):
        raise SharedOperationError("saved Start PREPARED requires original root FD9")
    require_lifecycle_lock()
    if (type(remove_trial) is not bool or
            (remove_trial and (changed or
             os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
             os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1"))):
        raise SharedOperationError("Auto Remove PREPARED scope refused")
    store = SharedApplyOperation(owner=0)
    predecessor = store.read()
    prior = committed_owner(predecessor)
    pin = committed_manifest(predecessor)
    if (type(predecessor) is not dict or
            (predecessor.get("phase") != "committed" and
             not restored_auto_start_owner(predecessor)) or
            type(prior) is not dict or pin is None or pin.get("schema") != 2 or
            prior["page"] != "strategies" or "found" in predecessor or
            "failure" in predecessor or operation in (
                prior["id"], predecessor["detail"]["id"],
                predecessor.get("previous", {}).get("id"))):
        raise SharedOperationError("saved Start PREPARED requires terminal Auto predecessor")
    work = WORK / operation
    resource_before = None
    if remove_trial:
        # A retired committed Auto owner is not an ordinary inert rollback.
        # Do not admit a restored/failed or already-pinned resource retry.
        if predecessor["phase"] != "committed":
            raise SharedOperationError("Auto Remove PREPARED requires committed predecessor")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from extra_resources_transaction import attest_quarantined_remove_trial
        resource_root = Path("/usr/local/etc/zapret2")
        resource_state = Path("/var/db/zapret2-restyle/extra-resources")
        old_owner = {key: prior[key] for key in ("id", "page", "candidate")}

        def resource_observe():
            require_lifecycle_lock()
            return attest_quarantined_remove_trial(resource_root, resource_state)

        resource_before = resource_observe()
        if (resource_before["owner"] != old_owner or
                "trial_binding" in resource_before["journal"] or
                native_remove_trial_context() != old_owner or store.read() != predecessor):
            raise SharedOperationError("Auto Remove PREPARED resource preimage refused")

    def observe() -> tuple:
        require_lifecycle_lock()
        if store.read() != predecessor:
            raise SharedOperationError("saved Start PREPARED original owner changed")
        if changed:
            native_bound_changed_auto_sealed_gate(operation)
        else:
            native_bound_saved_start_sealed_gate(operation)
        verify_original_operation_pins(record=predecessor, parent=WORK, owner_uid=0)
        # PHP owns the original Config lock and is the ONLY settings digest
        # reader. Bracket the exact Config bytes with the same native probe;
        # reading the existing file does not introduce another Config writer.
        before = _native_preflight(operation, "strategies")
        expected = {"base": prior["candidate"], "candidate": prior["candidate"],
                    "enabled": "1", "fields": []}
        if changed:
            from neutral_schema3_saved_wan_preimage import _qualified_config
            if (type(before) is not dict or type(before.get("candidate")) is not str or
                    not DIGEST.fullmatch(before["candidate"]) or before["candidate"] == prior["candidate"]):
                raise SharedOperationError("changed Auto PREPARED native Config differs")
            _qualified_config(before, {"base":prior["candidate"], "candidate":before["candidate"],
                "changed_fields":["general.autorestart"]}, True)
        elif (type(before) is not dict or any(before.get(k) != v
                for k, v in expected.items())):
            raise SharedOperationError("saved Start PREPARED native Config differs")
        def snap(path: Path) -> tuple:
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            try:
                st = os.fstat(fd)
                if path == CONFIG_PATH:
                    # OPNsense's canonical /conf/config.xml may be readable
                    # by its original group; it is NOT a detached 0600 work
                    # candidate. Never call the detached-only regular() here.
                    named = path.lstat()
                else:
                    named = regular(path, 0)
                if path == CONFIG_PATH:
                    # Reuse the native OPNsense Config owner contract from
                    # assert_inherited_config_fd(): /conf and config.xml
                    # share a possibly non-root service UID and root GID.
                    # Only this hard-coded Config path may be non-root-owned.
                    parent = path.parent.lstat()
                    trusted_owner = (stat.S_ISDIR(parent.st_mode) and
                        not parent.st_mode & 0o022 and
                        parent.st_uid == named.st_uid == st.st_uid and
                        parent.st_gid == named.st_gid == st.st_gid == 0)
                else:
                    trusted_owner = st.st_uid == named.st_uid == 0
                if (not stat.S_ISREG(st.st_mode) or not trusted_owner or
                        st.st_nlink != 1 or st.st_mode & 0o022 or
                        (st.st_dev, st.st_ino) != (named.st_dev, named.st_ino) or
                        st.st_size > 16 * 1024 * 1024 or st.st_size <= 0):
                    raise SharedOperationError("saved Start PREPARED XML inode differs")
                def signature(info):
                    # Read access may advance atime; compare only bytes,
                    # identity, owner, mode and mutation timestamps.
                    return (info.st_dev, info.st_ino, info.st_size,
                            info.st_mtime_ns, info.st_ctime_ns,
                            info.st_mode, info.st_uid, info.st_nlink)
                before_signature = signature(st)
                data = os.read(fd, st.st_size + 1)
                after_name = (path.lstat() if path == CONFIG_PATH
                              else regular(path, 0))
                if (len(data) != st.st_size or
                        signature(os.fstat(fd)) != before_signature or
                        signature(after_name) != before_signature):
                    raise SharedOperationError("saved Start PREPARED XML changed")
                return data, before_signature
            finally:
                os.close(fd)
        original_bytes, original_inode = snap(CONFIG_PATH)
        candidate_bytes, candidate_inode = snap(work / "candidate.xml")
        if changed:
            from auto_detect_origin_map import _capture_file, verify_learning_changed_successor
            plan = json.loads(_capture_file(work / "plan.json", 65536, 0))
            value = _changed_auto_plan_scope(plan, prior["candidate"])
            _changed_auto_model_scope(original_bytes, candidate_bytes, value)
            verify_learning_changed_successor(WORK / prior["id"], work, prior["candidate"], before["candidate"])
        elif original_bytes != candidate_bytes:
            raise SharedOperationError("saved Start PREPARED candidate XML changed")
        after = _native_preflight(operation, "strategies")
        if after != before or store.read() != predecessor:
            raise SharedOperationError("saved Start PREPARED Config or WAL raced")
        seal = verify_seal(work, owner=0)
        observed = (hashlib.sha256(original_bytes).hexdigest(), original_inode,
                candidate_inode, seal)
        return (*observed, before) if changed else observed

    first = observe()
    if observe() != first or store.read() != predecessor:
        raise SharedOperationError("saved Start PREPARED source raced")
    detail = {"id": operation, "page": "strategies",
              "base": prior["candidate"], "candidate": first[4]["candidate"] if changed else prior["candidate"],
              "changed_fields": ["general.autorestart"] if changed else []}
    if remove_trial:
        # Existing full-tree saved-Start proof above is mandatory: only
        # identity rebinding is allowed. Correlate the existing resource
        # journal to that exact seal BEFORE the sole common WAL write.
        binding = {"owner": {key: detail[key] for key in ("id", "page", "candidate")},
                   "seal_sha256": _native_remove_seal_digest(operation)}
        if (resource_observe() != resource_before or
                verify_seal(work, owner=0) != first[3] or store.read() != predecessor):
            raise SharedOperationError("Auto Remove PREPARED resource or seal raced")
        native_pin_remove_trial(operation)
        expected_resource = {**resource_before, "journal": {
            **resource_before["journal"], "trial_binding": binding}}
        if (resource_observe() != expected_resource or observe() != first or
                resource_observe() != expected_resource or
                _native_remove_seal_digest(operation) != binding["seal_sha256"] or
                store.read() != predecessor):
            # Keep the durable resource pin for explicit recovery. Never
            # retry the pin or substitute an uncorrelated ordinary Start.
            raise SharedOperationError("Auto Remove PREPARED pinned preimage changed")
    # This is exactly the existing original journal's fsync writer. Its
    # PREPARED pin remains old-generation-only until S11-B qualifies the
    # separate native bound root binding and physical activation.
    written = store.advance("prepared", detail)
    expected = {"schema": SCHEMA, "phase": "prepared", "detail": detail,
                "previous": prior, "previous_manifest": pin}
    if written != expected or store.read() != expected:
        raise SharedOperationError("saved Start PREPARED post-fsync WAL changed")
    verify_original_operation_pins(record=expected, parent=WORK, owner_uid=0)
    if verify_seal(work, owner=0) != first[3]:
        raise SharedOperationError("saved Start PREPARED sealed successor changed")
    if remove_trial and (resource_observe() != expected_resource or
            native_remove_prepared_trial() != {
                "id": operation, "phase": "prepared", "old": old_owner} or
            store.read() != expected):
        raise SharedOperationError("Auto Remove PREPARED post-fsync correlation changed")
    return written


def restored_first_learning(record: dict | None) -> bool:
    """Recognize only an aborted first bound Auto owner; never a live owner."""
    return (type(record) is dict and record.get("phase") == "restored" and
            record.get("manifest", {}).get("schema") == 2 and
            not ({"previous", "previous_manifest", "found"} & record.keys()) and
            "first_running_sha256" in record and "first_pretraffic_sha256" in record)


def restored_first_retry(record: dict | None) -> bool:
    """Historical abort provenance is a fence, never an active predecessor."""
    return (type(record) is dict and record.get("phase") == "restored" and
            "first_retry_archive" in record)


def native_lifecycle_gate(action: str | None = None, *,
                          root: Path = DEFAULT_ROOT) -> dict:
    """Read-only FD9 policy from the ONE current shared Apply journal.

    Old Telegram cutover roots are not a runtime ownership authority. Only
    a trusted common record may block/authorize this gate. Caller still
    verifies Config, processes, release seal and native IPFW independently.
    """
    exceptions = {
        "common-apply": None,
        "common-recover-saved": "config-saved",
        "common-recover-activating": "activating",
        "common-recover-activated": "activated",
        "common-recover-reviewed-legacy": "requires-review",
        "common-recover-reviewed-native": "requires-review",
        "strategy-lab-native": "committed",
        "strategy-lab-launch": "committed",
        "common-existing-unbound-auto": "committed",
    }
    if action is not None and action not in exceptions:
        raise SharedOperationError("invalid native lifecycle gate action")
    record = SharedApplyOperation(root).read()
    if record is not None and "managed_learning_terminal" in record:
        return {"state": "blocked", "reason": "managed-learning-owner-pair-required",
                "phase": record["phase"], "safe_to_mutate": False}
    if record is not None and {"stop_force", "stop_cleanup"} & record.keys():
        return {"state": "blocked",
                "reason": ("original-stop-force-incomplete" if "stop_force" in record
                           else "original-stop-cleanup-incomplete"),
                "phase": record["phase"], "safe_to_mutate": False}
    if record is not None and {"found", "stopped_predecessor"} <= record.keys():
        return {"state": "blocked", "reason": "bound-stopped-found-recovery-required",
                "phase": record["phase"], "safe_to_mutate": False}
    if record is not None and {"found", "running_predecessor"} <= record.keys():
        return {"state": "blocked", "reason": "bound-running-found-recovery-required",
                "phase": record["phase"], "safe_to_mutate": False}
    if action == "strategy-lab-launch":
        # Admission of an inert schema-1 owner is NOT a Stop/Start permit.
        # Every other scope retains the exact original native Lab gate.
        if (root == DEFAULT_ROOT and record is not None and
                (committed_manifest(record) or {}).get("schema") == 1):
            from strategy_lab_durable import _bound_capture_input_images, _native_nonauto_preflight
            saved, _ = _bound_capture_input_images()
            _native_nonauto_preflight(record, saved, expected="either")
            return {"state": "clear", "safe_to_mutate": True}
        return native_lifecycle_gate("strategy-lab-native", root=root)
    if action == "common-existing-unbound-auto":
        # Preserve the existing pre-S10 ordinary Auto path only for an
        # actual committed unbound owner. This is NOT a bound-root fallback,
        # first-start admission, recovery action or physical authorization.
        if (record is not None and record["phase"] == "committed" and
                not ({"manifest", "previous_manifest", "first_retry_archive",
                      "first_running_sha256", "first_pretraffic_sha256",
                      "found", "managed", "failure"} & record.keys())):
            return {"state": "clear", "safe_to_mutate": True}
        return {"state": "blocked", "reason": "existing-unbound-auto-owner-required",
                "phase": None if record is None else record["phase"], "safe_to_mutate": False}
    if record is None:
        return {"state": "clear", "safe_to_mutate": True}
    phase = record["phase"]
    if (phase in AUTO_REMOVE_RESTORE_PHASES or phase in AUTO_REMOVE_RECOVERY_PHASES or
            phase in AUTO_REMOVE_COLD_PHASES):
        return {"state": "blocked", "reason": "auto-remove-restore-incomplete",
                "phase": phase, "safe_to_mutate": False}
    if phase == RUNNING_AUTO_RETIRING or "running_auto_origin" in record:
        return {"state": "blocked", "reason": "bound-running-auto-retirement-required",
                "phase": phase, "safe_to_mutate": False}
    if "running_predecessor" in record:
        # A previous RUNNING owner must not be reconciled by the existing
        # STOPPED-only cold restore, even when both processes are now absent.
        return {"state": "blocked", "reason": "bound-running-recovery-required",
                "phase": phase, "safe_to_mutate": False}
    if restored_first_learning(record) or restored_first_retry(record):
        # Retain the aborted seed/producer and immutable work. A subsequent
        # first Apply needs a separately qualified admission, not legacy Start.
        return {"state": "blocked", "reason": "restored-first-learning-preflight-required",
                "phase": phase, "safe_to_mutate": False}
    # Legacy Apply/Lab must not retire or replace an immutable owner before
    # the new original bound preactivation path is available. A restored
    # candidate's own pin is NOT the active predecessor's pin.
    if committed_manifest(record) is not None or (
            phase not in TERMINAL and
            ("manifest" in record or "previous_manifest" in record)):
        # S13: only this inherited-FD9 Lab caller may use the
        # existing fully attested read-only bound Start preflight. All
        # incomplete/foreign Config, process, epoch and IPFW states refuse.
        if (action == "strategy-lab-native" and root == DEFAULT_ROOT and
                phase == "committed" and "found" not in record and
                "failure" not in record and
                committed_manifest(record)["schema"] in (1, 2)):
            owner = committed_owner(record)
            if (owner is not None and owner["page"] == "strategies" and
                    native_bound_start_preflight(owner["id"], "strategies") in
                        ("running", "stopped")):
                return {"state": "clear", "safe_to_mutate": True}
        # Only the existing pre-save cold recovery functions may reconcile
        # an exact inert bound owner. All Apply/Start/Stop/Lab, Found, live
        # Auto and saved/uncertain recovery remain fenced.
        if (root == DEFAULT_ROOT and "found" not in record and
                (action, phase) in (
                    ("common-recover-activating", "activating"),
                    ("common-recover-activated", "activated"))):
            from neutral_schema3_quiescent_preimage import attest_inert_bound_cold_recovery
            try:
                attest_inert_bound_cold_recovery(record, restored=False)
            except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                pass
            else:
                return {"state": "clear", "safe_to_mutate": True}
        return {"state": "blocked", "reason": "immutable-root-preflight-required",
                "phase": phase, "safe_to_mutate": False}
    if action == "strategy-lab-native":
        if phase in TERMINAL and committed_owner(record) is not None:
            # RESTORED with a sealed predecessor is still a native common
            # owner, not an invitation to run the legacy service.
            return {"state": "clear", "safe_to_mutate": True}
        return {"state": "blocked", "reason": "strategy-lab-requires-committed-native-owner",
                "phase": phase, "safe_to_mutate": False}
    if action is None and committed_owner(record) is not None:
        return {"state": "blocked", "reason": "shared-runtime-owned",
                "phase": phase, "safe_to_mutate": False}
    if phase in TERMINAL or (
        "found" not in record and action is not None and exceptions[action] == phase
    ):
        return {"state": "clear", "safe_to_mutate": True}
    return {"state": "blocked", "reason": "shared-apply-pending",
            "phase": phase, "safe_to_mutate": False}


def _running_auto_recovery_selection(record: dict) -> str:
    """Bounded selection only, not a physical or WAL transition permit.

    The ordinary inspection stays fenced. Only explicit Start/Boot recovery
    may select exact original retirement, preactivation abort or a bound
    saved successor. Unknown outcomes and a second failed recovery remain
    pending rather than silently selecting a new launch. A confirmed
    restored attempt selects a separate rearm gate, not a physical permit.
    """
    _validate_record(record)
    phase, detail = record["phase"], record["detail"]
    operation = detail["id"]
    if phase == RUNNING_AUTO_RETIRING:
        return "running-auto-retiring " + operation + " strategies " + record["previous"]["id"]
    if "running_auto_origin" not in record:
        raise SharedOperationError("RUNNING Auto recovery selection scope refused")
    if _running_auto_recovery_attempt(record):
        if phase == "prepared":
            return ("running-auto-recovery-bound-prepared " if "manifest" in record else
                    "running-auto-recovery-unbound-prepared ") + operation + " strategies"
        if phase == RUNNING_AUTO_RESTORE_REQUIRED and "manifest" in record:
            return "running-auto-recovery-restored " + operation + " strategies"
        if phase in ("activating", "activated", "epoch-finalizing") and _linked_learning_delta(record):
            return "running-auto-recovery-" + phase + " " + operation + " strategies"
        raise SharedOperationError("RUNNING Auto recovery attempt requires exact reconciliation")
    if phase == "prepared":
        return "running-auto-prepared " + operation + " strategies"
    if phase == RUNNING_AUTO_RESTORE_REQUIRED:
        return "running-auto-restore-required " + operation + " strategies"
    if phase in ("activating", "activated", "epoch-finalizing") and _linked_learning_delta(record):
        return "running-auto-linked-" + phase + " " + operation + " strategies"
    raise SharedOperationError("RUNNING Auto in-flight recovery requires exact reconciliation")


# Fixed diagnostic projection for the EXISTING read-only Voice gate.
# It has no authority over WAL, Config, engine or IPFW and cannot turn a
# refusal into a successful stage. Keep all other exception paths unchanged.
_VOICE_DETACHED_MESSAGES = {
    "bound List Apply requires original FD9": "owner-fd",
    "bound List Apply requires ordinary terminal schema1": "owner-scope",
    "bound List Apply requires closed restored atomic residue": "owner-residue",
    "bound List Apply requires verified RUNNING": "owner-running",
    "bound List Apply owner changed": "owner-changed",
    "bound prepare requires original native FD9": "prepare-fd",
    "bound prepare requires ordinary terminal owner": "prepare-owner",
    "bound Voice detached build scope refused": "prepare-scope",
    "bound Voice detached predecessor refused": "predecessor-before",
    "bound Voice detached predecessor changed": "predecessor-after",
    "bound prepare owner changed": "prepare-owner-changed",
    "bound prepare requires fresh detached work": "workspace-shape",
    "bound prepare detached source changed": "workspace-race",
    "unsafe native detached candidate path": "workspace-path",
    "oversized detached Config": "workspace-size",
    "bound prepare invalid native mode option": "mode-option",
    "bound prepare detached plan scope refused": "plan-scope",
    "bound Voice detached plan scope refused": "voice-plan-scope",
    "bound Voice return Found write refused": "found-write",
    "bound Voice detached delta refused": "plan-delta",
    "bound Voice detached source changed": "voice-workspace-race",
    "ORIGINAL_CONFIG_RECEIPT_INVALID": "receipt-json",
    "ORIGINAL_CONFIG_PREIMAGE_MISMATCH": "receipt-mismatch",
    "NATIVE_ORIGINAL_PROBE_REFUSED": "native-probe-refused",
    "NATIVE_ORIGINAL_PROBE_UNAVAILABLE": "native-probe-unavailable",
    "bound-start-preflight:owner": "start-owner",
    "bound-start-preflight:config": "start-config",
    "bound-start-preflight:engine": "start-engine",
    "bound-start-preflight:release": "start-release",
    "bound-start-preflight:wan": "start-wan",
    "bound-start-preflight:firewall": "start-firewall",
    "bound-start-preflight:runtime": "start-runtime",
    "bound-start-preflight:epoch": "start-epoch",
}


def _voice_detached_refusal_code(error: Exception) -> str:
    from neutral_schema3_saved_wan_preimage import VOICE_PREFLIGHT_CODES
    message = str(error)
    if message.startswith("VOICE_PREFLIGHT_"):
        token = message.removeprefix("VOICE_PREFLIGHT_")
        if token in VOICE_PREFLIGHT_CODES:
            return "php-" + token
    return _VOICE_DETACHED_MESSAGES.get(message, "unclassified")


def main(argv: list[str]) -> int:
    recovery_inspection = argv[1:] == ["inspect", "--running-auto-recovery"]
    inspection = (len(argv) == 2 and argv[1] == "inspect") or recovery_inspection
    found_pending = len(argv) == 2 and argv[1] == "found-pending"
    bound_list_stopped_stage = argv[1:] == ["native-gate", "common-bound-list-stopped-stage"]
    bound_list_stopped_build = (len(argv) == 4 and
        argv[1:3] == ["native-gate", "common-bound-list-stopped-build"] and bool(OP_ID.fullmatch(argv[3])))
    bound_inert_saved = (len(argv) == 5 and
        argv[1:3] == ["native-gate", "common-bound-inert-saved-state"] and
        bool(OP_ID.fullmatch(argv[3])) and argv[4] in ("voice", "strategies"))
    bound_list_stage = argv[1:] == ["native-gate", "common-bound-list-running-stage"]
    bound_list_build = (len(argv) == 4 and
                        argv[1:3] == ["native-gate", "common-bound-list-running-build"] and
                        bool(OP_ID.fullmatch(argv[3])))
    bound_voice_stage = (len(argv) == 4 and
        argv[1:3] == ["native-gate", "common-bound-voice-running-stage"] and
        argv[3] in ("voice", "strategies"))
    bound_voice_build = (len(argv) == 5 and
        argv[1:3] == ["native-gate", "common-bound-voice-running-build"] and
        bool(OP_ID.fullmatch(argv[3])) and argv[4] in ("voice", "strategies"))
    bound_no_change_stage = argv[1:] == ["native-gate", "common-bound-no-change-stage"]
    bound_no_change_work = (len(argv) == 4 and argv[1] == "native-gate" and
                            argv[2] in ("common-bound-no-change-build",
                                        "common-bound-no-change-sealed") and
                            bool(OP_ID.fullmatch(argv[3])))
    bound_prepare_request = (len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-prepare"] and
                             bool(OP_ID.fullmatch(argv[3])))
    bound_retired_disable_build = (len(argv) == 4 and
        argv[1] == "native-gate" and argv[2] in (
            "common-bound-retired-disable-build", "common-bound-retired-enable-build") and
        bool(OP_ID.fullmatch(argv[3])))
    running_auto_changed_build = (len(argv) == 4 and argv[1] == "native-gate" and
        argv[2] in ("common-running-auto-changed-build", "common-running-auto-changed-sealed") and
        bool(OP_ID.fullmatch(argv[3])))
    running_auto_rebuild = (len(argv) == 5 and argv[1] == "native-gate" and
        argv[2] in ("common-running-auto-rebuild-build", "common-running-auto-rebuild-sealed",
                    "common-running-auto-rebuild-record") and
        all(OP_ID.fullmatch(value) for value in argv[3:5]))
    auto_remove_cold_build = (len(argv) == 5 and argv[1] == "native-gate" and
        argv[2] in ("common-auto-remove-cold-build","common-auto-remove-cold-sealed") and
        all(OP_ID.fullmatch(value) for value in argv[3:5]))
    auto_remove_recovery_build = (len(argv) == 5 and argv[1] == "native-gate" and
        argv[2] in ("common-auto-remove-recovery-build","common-auto-remove-recovery-sealed",
                    "common-auto-remove-recovery-record") and
        all(OP_ID.fullmatch(value) for value in argv[3:5]))
    auto_remove_recovery_read = (len(argv) == 4 and argv[1:3] == [
        "native-gate","common-auto-remove-recovery-prepared"] and bool(OP_ID.fullmatch(argv[3])))
    running_auto_recovery_build = (len(argv) == 5 and argv[1] == "native-gate" and
        argv[2] in ("common-running-auto-recovery-build", "common-running-auto-recovery-sealed",
                    "common-running-auto-recovery-record") and
        all(OP_ID.fullmatch(value) for value in argv[3:5]))
    running_auto_recovery_abort = (len(argv) == 4 and
        argv[1] == "native-gate" and argv[2] in (
            "common-running-auto-recovery-abort", "common-running-auto-recovery-cancel",
            "common-running-auto-recovery-rearm", "common-running-auto-recovery-cold-preflight") and
        bool(OP_ID.fullmatch(argv[3])))
    pending_auto_stop_request = (len(argv) == 5 and argv[1] == "native-gate" and
        argv[2] in ("common-pending-auto-stop-intent", "common-pending-auto-stop-classify",
                    "common-pending-auto-stop-warm", "common-pending-auto-stop-continuation",
                    "common-pending-auto-stop-finalization", "common-pending-auto-stop-cleanup-begin",
                    "common-pending-auto-stop-retire", "common-pending-auto-stop-handoff") and
        all(OP_ID.fullmatch(value) for value in argv[3:5]))
    bound_changed_auto_request = (len(argv) == 4 and argv[1] == "native-gate" and
        argv[2] in ("common-bound-changed-auto-build", "common-bound-changed-auto-sealed",
                    "common-bound-changed-auto-record") and bool(OP_ID.fullmatch(argv[3])))
    bound_saved_start_build_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-saved-start-build"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_saved_start_sealed_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-saved-start-sealed"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_saved_start_record_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-saved-start-record"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_remove_stop_request = (
        len(argv) == 4 and argv[1] == "native-gate" and argv[2] in (
            "common-auto-remove-stop-scope", "common-auto-remove-stop-retired") and
        bool(OP_ID.fullmatch(argv[3])))
    bound_auto_stop_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-auto-stop"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_stop_noop_request = (
        len(argv) == 4 and
        argv[1:3] == ["native-gate", "common-bound-auto-stop-terminal-noop"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_stop_continuation_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-auto-stop-continuation"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_stop_finalization_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-auto-stop-finalization"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_force_request = (
        len(argv) == 4 and argv[1] == "native-gate" and argv[2] in (
            "common-bound-auto-stop-force-live", "common-bound-auto-stop-force-dead",
            "common-bound-auto-stop-force-execute", "common-bound-auto-stop-force-complete") and
        bool(OP_ID.fullmatch(argv[3])))
    bound_cleanup_request = (
        len(argv) == 4 and argv[1] == "native-gate" and argv[2] in (
            "common-bound-auto-stop-cleanup-begin", "common-bound-auto-stop-cleanup-inspect",
            "common-bound-auto-stop-cleanup-resume", "common-bound-auto-stop-cleanup-finish") and
        bool(OP_ID.fullmatch(argv[3])))
    bound_inert_exit_request = (
        len(argv) == 7 and argv[1] == "native-gate" and
        argv[2] in ("common-bound-inert-exit", "common-bound-inert-exited") and
        bool(OP_ID.fullmatch(argv[3])) and argv[4] in ("voice", "strategies") and
        all(re.fullmatch(r"[1-9][0-9]{0,9}", value) and
            1 < int(value) < (1 << 31) for value in argv[5:7]) and argv[5] != argv[6])
    bound_inert_stop_request = (
        len(argv) == 5 and argv[1:3] == ["native-gate", "common-bound-inert-stop"] and
        bool(OP_ID.fullmatch(argv[3])) and argv[4] in ("strategies", "voice"))
    bound_start_request = (
        len(argv) == 5 and argv[1] == "native-gate" and
        argv[2] in ("common-bound-start", "common-bound-force-start") and
        bool(OP_ID.fullmatch(argv[3])) and argv[4] in ("strategies", "voice"))
    retry_context = argv[1:] == ["first-retry-context"]
    retry_stage = argv[1:] == ["native-gate", "common-first-retry-stage"]
    retry_work = (len(argv) == 4 and argv[1] == "native-gate" and
                  argv[2] in ("common-first-retry-prepare", "common-first-retry-execute") and
                  bool(OP_ID.fullmatch(argv[3])))
    bound_gui_stage_request = argv[1:] == ["native-gate", "common-bound-stopped-stage"]
    bound_gui_execute_request = (
        len(argv) == 4 and argv[1:3] == ["native-gate", "common-bound-stopped-execute"] and
        bool(OP_ID.fullmatch(argv[3])))
    bound_gui_start_request = (len(argv) == 4 and
        argv[1:3] == ["native-gate", "common-bound-stopped-found-start"] and
        bool(OP_ID.fullmatch(argv[3])))
    native_gate_request = len(argv) in (2, 3) and argv[1] == "native-gate" and (
        len(argv) == 2 or argv[2] in (
            "common-apply", "common-recover-saved",
            "common-recover-activating", "common-recover-activated",
            "common-recover-reviewed-legacy",
            "common-recover-reviewed-native", "strategy-lab-native", "strategy-lab-launch",
            "common-existing-unbound-auto",
        )
    )
    owner_witness = len(argv) == 2 and argv[1] == "owner-witness"
    remove_prepared_context = len(argv) == 2 and argv[1] == "remove-prepared-context"
    remove_trial_context = len(argv) == 2 and argv[1] == "remove-trial-context"
    remove_pin_trial = len(argv) == 3 and argv[1] == "remove-pin-trial" and bool(OP_ID.fullmatch(argv[2]))
    remove_verify_committed = (len(argv) == 4 and argv[1] == "remove-verify-committed" and
                               bool(OP_ID.fullmatch(argv[2])) and bool(DIGEST.fullmatch(argv[3])))
    remove_pair = len(argv) == 2 and argv[1] == "remove-rollback-pair"
    remove_revert = len(argv) == 4 and argv[1] == "remove-revert-committed" and all(
        OP_ID.fullmatch(value) for value in argv[2:]
    )
    review = len(argv) == 2 and argv[1] == "review-legacy"
    review_native = len(argv) == 2 and argv[1] == "review-native"
    finish_review_native = (len(argv) == 3 and argv[1] == "finish-reviewed-native" and
                            bool(OP_ID.fullmatch(argv[2])))
    finish_review = len(argv) == 3 and argv[1] == "finish-reviewed-legacy" and bool(OP_ID.fullmatch(argv[2]))
    early_start = (len(argv) in (4, 5) and argv[1] == "record-early-start" and
                   bool(OP_ID.fullmatch(argv[2])) and argv[3] in EARLY_START_CAUSES and
                   (len(argv) == 4 or
                    _failure_stderr_excerpt("ENGINE_START_UNVERIFIED", argv[4]) is not None))
    ipfw_attach = (len(argv) in (4, 5) and argv[1] == "record-ipfw-attach" and
                   bool(OP_ID.fullmatch(argv[2])) and argv[3] in IPFW_ATTACH_CAUSES and
                   (len(argv) == 4 or _ipfw_stderr_excerpt(argv[4]) is not None))
    runtime_record = (len(argv) == 3 and argv[1] == "runtime-exit-record" and
                      bool(OP_ID.fullmatch(argv[2])))
    runtime_clear = (len(argv) == 3 and argv[1] == "runtime-exit-clear" and
                     bool(OP_ID.fullmatch(argv[2])))
    recording = len(argv) == 8 and argv[1] == "record"
    recovery = len(argv) == 3 and argv[1] == "recover-prepared" and bool(OP_ID.fullmatch(argv[2]))
    archive_first = len(argv) == 3 and argv[1] == "archive-first-restored" and bool(OP_ID.fullmatch(argv[2]))
    first_pristine = len(argv) == 3 and argv[1] in (
        "recover-first-activating", "recover-first-activated", "recover-first-config-saved",
        "recover-first-epoch-finalizing") and bool(OP_ID.fullmatch(argv[2]))
    managed_recovery = len(argv) == 4 and argv[1] == "recover-managed" and all(
        OP_ID.fullmatch(value) for value in argv[2:4]
    )
    finish = len(argv) == 3 and argv[1] == "finish-saved" and bool(OP_ID.fullmatch(argv[2]))
    pristine_bound_only = len(argv) == 5 and argv[4] == "--bound-only"
    pristine = (len(argv) == 4 or pristine_bound_only) and argv[1] == "recover-activating" and all(
        OP_ID.fullmatch(value) for value in argv[2:4]
    )
    cold_bound_only = pristine_bound_only and argv[1] in ("finish-activated", "finish-activating")
    cold_restore = (len(argv) == 4 or cold_bound_only) and argv[1] in (
        "finish-activated", "finish-activating", "finish-remove-saved"
    ) and all(OP_ID.fullmatch(value) for value in argv[2:4])
    if not (inspection or found_pending or owner_witness or remove_prepared_context or remove_trial_context or remove_pin_trial or remove_verify_committed or remove_pair or remove_revert or review or finish_review or review_native or finish_review_native or recording or early_start or ipfw_attach or runtime_record or runtime_clear or recovery or archive_first or retry_context or retry_stage or retry_work or first_pristine or managed_recovery or finish or pristine or cold_restore or native_gate_request or bound_prepare_request or bound_retired_disable_build or bound_changed_auto_request or bound_saved_start_build_request or bound_saved_start_sealed_request or bound_saved_start_record_request or bound_remove_stop_request or bound_auto_stop_request or bound_stop_noop_request or
            bound_list_stopped_stage or bound_list_stopped_build or bound_inert_saved or
            bound_list_stage or bound_list_build or bound_voice_stage or bound_voice_build or bound_no_change_stage or bound_no_change_work or bound_gui_stage_request or bound_gui_execute_request or bound_gui_start_request or bound_start_request or bound_inert_stop_request or bound_inert_exit_request or bound_stop_continuation_request or bound_stop_finalization_request or bound_cleanup_request or bound_force_request or pending_auto_stop_request or auto_remove_cold_build or auto_remove_recovery_build or auto_remove_recovery_read or running_auto_recovery_build or running_auto_recovery_abort or running_auto_changed_build or running_auto_rebuild):
        print("usage: shared_apply_operation.py inspect|record PHASE ID PAGE BASE CANDIDATE FIELDS",
              file=sys.stderr)
        return 64
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()
        if runtime_record or runtime_clear:
            # The original FD9 alone is insufficient to invent an event.
            # Reuse the existing sealed Common/kernel/process inspector
            # immediately before the original journal writer. No PID matcher.
            from voice_live_inspect import examine_shared
            store = SharedApplyOperation(owner=0)
            original = store.read()
            observed = examine_shared(original)
            expected = "stopped" if runtime_record else "ready"
            inert = _bound_inert_failure_scope(original)
            if (original is None or
                    (original["phase"] != "committed" and not inert) or
                    committed_owner(original)["id"] != argv[2] or
                    (inert and native_bound_start_preflight(argv[2], committed_owner(original)["page"],
                        _inert_stop_only=runtime_record) != ("stopped" if runtime_record else "running")) or
                    type(observed) is not dict or
                    observed.get("source") != "native-common" or
                    observed.get("state") != expected):
                raise SharedOperationError("original runtime receipt missing live owner proof")
            if store.read() != original:
                raise SharedOperationError("original runtime receipt owner changed")
            if runtime_record:
                store.record_runtime_exit(argv[2])
                print("original-runtime-exit=recorded")
            else:
                store.clear_runtime_exit(argv[2])
                print("original-runtime-exit=cleared")
        elif early_start:
            # Original held FD9 and exact requires-review operation; no
            # independent error database or event writer is created.
            SharedApplyOperation(owner=0).record_early_start_failure(argv[2], argv[3],
                stderr_code=argv[4] if len(argv) == 5 else None)
            print("original-engine-start=unverified")
        elif ipfw_attach:
            SharedApplyOperation(owner=0).record_ipfw_attach_failure(argv[2], argv[3],
                stderr_code=argv[4] if len(argv) == 5 else None)
            print("original-ipfw-attach=refused")
        elif found_pending:
            store = SharedApplyOperation()
            record = store.read()
            if record is not None and {"found", "stopped_predecessor"} <= record.keys():
                # Publish only the ID for the existing dedicated Found recovery
                # parent. Generic inspect and lifecycle gates stay blocked;
                # this read-only selector cannot authorize a physical action.
                if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
                    raise SharedOperationError("STOPPED Found recovery scope refused")
                _read_stopped_found_preimage(record)
                require_lifecycle_lock()
                if store.read() != record:
                    raise SharedOperationError("STOPPED Found recovery owner changed")
            if record is not None and {"found", "running_predecessor"} <= record.keys():
                # The original Found recovery dispatcher now owns this
                # joined scope. Generic inspect/lifecycle remain fenced.
                _validate_record(record)
                if (not sys.platform.startswith("freebsd") or os.geteuid() != 0 or
                        "idle_producer_sha256" in record["running_predecessor"]):
                    raise SharedOperationError("RUNNING Found recovery scope refused")
            if record is not None and "found" in record:
                print(record["detail"]["id"])
        elif archive_first:
            from auto_detect_aborted_first import native_archive_first_restored
            native_archive_first_restored(argv[2])
            print("first-restored-archived=" + argv[2])
        elif running_auto_recovery_abort:
            if argv[2] == "common-running-auto-recovery-cold-preflight":
                native_bound_running_auto_recovery_gate(argv[3], transferred=True,
                                                        cold_absent=True)
                print("running-auto-recovery-cold=qualified")
            elif argv[2] == "common-running-auto-recovery-rearm":
                record = native_bound_running_auto_rearm_restored(argv[3])
                if record["phase"] != "prepared" or record["detail"]["id"] != argv[3]:
                    raise SharedOperationError("RUNNING Auto restored rearm receipt refused")
                print("running-auto-recovery-rearm=prepared")
            elif argv[2] == "common-running-auto-recovery-cancel":
                record = native_bound_running_auto_cancel_intent(argv[3])
                if (record["phase"] != "committed" or record["detail"]["id"] == argv[3] or
                        record["detail"]["page"] != "strategies"):
                    raise SharedOperationError("RUNNING Auto warm cancellation readback refused")
                print("running-auto-recovery-cancelled=" + record["detail"]["id"])
            else:
                record = native_bound_running_auto_abort_prepared(argv[3])
                if record["phase"] != RUNNING_AUTO_RESTORE_REQUIRED or record["detail"]["id"] != argv[3]:
                    raise SharedOperationError("RUNNING Auto abort readback refused")
                print("running-auto-recovery-abort=restore-required")
        elif running_auto_changed_build:
            old, _ = native_bound_running_changed_auto_gate(argv[3],
                sealed=argv[2] == "common-running-auto-changed-sealed")
            print("running-auto-changed-owner=" + old)
        elif running_auto_rebuild:
            if argv[2] == "common-running-auto-rebuild-record":
                record = native_bound_running_auto_rebuild_record_prepared(argv[3], argv[4])
                if record["phase"] != "prepared" or record["detail"]["id"] != argv[4]:
                    raise SharedOperationError("RUNNING Auto rebuilt record readback refused")
                print("running-auto-rebuild-record=prepared")
            else:
                native_bound_running_auto_rebuild_gate(argv[3], argv[4],
                    sealed=argv[2] == "common-running-auto-rebuild-sealed")
                print("running-auto-rebuild-candidate=qualified")
        elif auto_remove_cold_build:
            native_auto_remove_cold_build_gate(argv[3],argv[4],
                sealed=argv[2] == "common-auto-remove-cold-sealed")
            print("auto-remove-cold-candidate=qualified")
        elif auto_remove_recovery_build:
            if argv[2]=="common-auto-remove-recovery-record":
                record=native_bound_auto_remove_recovery_record_prepared(argv[3],argv[4])
                if record["phase"]!=AUTO_REMOVE_RECOVERY_PREPARED or record["detail"]["id"]!=argv[4]:
                    raise SharedOperationError("Auto Remove transfer receipt refused")
                print("auto-remove-recovery-record=prepared")
            else:
                native_bound_auto_remove_recovery_candidate_gate(argv[3], argv[4],
                    sealed=argv[2] == "common-auto-remove-recovery-sealed")
                print("auto-remove-recovery-candidate=qualified")
        elif auto_remove_recovery_read:
            record=native_read_auto_remove_recovery_prepared(argv[3])
            print("auto-remove-recovery-prepared="+record["detail"]["id"])
        elif running_auto_recovery_build:
            if argv[2] == "common-running-auto-recovery-record":
                record = native_bound_running_auto_recovery_record_prepared(argv[3], argv[4])
                if record["phase"] != "prepared" or record["detail"]["id"] != argv[4]:
                    raise SharedOperationError("RUNNING Auto transfer readback refused")
                print("running-auto-recovery-record=prepared")
            else:
                native_bound_running_auto_recovery_candidate_gate(argv[3], argv[4],
                    sealed=argv[2] == "common-running-auto-recovery-sealed")
                print("running-auto-recovery-candidate=qualified")
        elif pending_auto_stop_request:
            action = argv[2][len("common-pending-auto-stop-"):]
            print("pending-auto-stop=" + native_bound_pending_auto_stop_step(argv[3], argv[4], action))
        elif bound_remove_stop_request:
            print(native_auto_remove_stop_scope(argv[3],
                retired=argv[2] == "common-auto-remove-stop-retired"))
        elif bound_auto_stop_request:
            native_bound_auto_stop_gate(argv[3])
        elif bound_stop_noop_request:
            native_bound_terminal_stop_noop(argv[3])
            print("native-common-stop-noop=qualified")
        elif bound_stop_continuation_request:
            native_bound_auto_stop_gate(argv[3], continuation=True)
            print("native-common-stop-continuation=qualified")
        elif bound_stop_finalization_request:
            native_bound_auto_stop_gate(argv[3], finalization=True)
            print("native-common-stop-finalization=qualified")
        elif bound_force_request:
            action = argv[2].rsplit("-", 1)[1]
            print("native-common-stop-force=" + native_bound_stop_force(argv[3], action))
        elif bound_cleanup_request:
            action = argv[2].rsplit("-", 1)[1]
            native_bound_stop_cleanup(argv[3], action)
            print("native-common-stop-cleanup=" + action)
        elif bound_inert_exit_request:
            native_bound_inert_exit_gate(argv[3], argv[4], int(argv[5]), int(argv[6]),
                                        exited=argv[2] == "common-bound-inert-exited")
            print("bound-inert-exit=exited" if argv[2] == "common-bound-inert-exited" else
                  "bound-inert-exit=qualified")
        elif bound_inert_stop_request:
            print("bound-inert-stop=" + native_bound_start_preflight(
                argv[3], argv[4], _inert_stop_only=True))
        elif bound_start_request:
            force = argv[2] == "common-bound-force-start"
            print(("bound-force-start=" if force else "bound-start=") +
                  native_bound_start_preflight(argv[3], argv[4], force=force))
        elif bound_inert_saved:
            print("bound-inert-saved=" + native_bound_inert_saved_state(argv[3], argv[4]))
        elif bound_list_stopped_stage or bound_list_stopped_build:
            native_bound_list_stopped_gate(None if bound_list_stopped_stage else argv[3])
        elif bound_list_stage or bound_list_build:
            native_bound_list_running_gate(None if bound_list_stage else argv[3])
        elif bound_voice_stage or bound_voice_build:
            try:
                native_bound_list_running_gate(None if bound_voice_stage else argv[3],
                    page="voice" if argv[-1] == "voice" else "strategies-after-voice")
            except (OSError, ValueError, RuntimeError) as error:
                # The outer public worker intentionally hides stderr. Log
                # only this source-owned finite reason at the causal seam.
                try:
                    import syslog
                    syslog.syslog(syslog.LOG_ERR, "S13_VOICE_DETACHED_REFUSAL=" +
                                  _voice_detached_refusal_code(error))
                except Exception:
                    pass  # diagnostic failure never alters gate outcome
                raise
        elif bound_no_change_stage or bound_no_change_work:
            old_id = native_bound_no_change_gate(None if bound_no_change_stage else argv[3],
                sealed=bound_no_change_work and argv[2] == "common-bound-no-change-sealed")
            print("bound-no-change-owner=" + old_id)
        elif bound_prepare_request:
            native_bound_prepare_gate(argv[3])
        elif bound_retired_disable_build:
            enabled = argv[2] == "common-bound-retired-enable-build"
            native_bound_prepare_gate(argv[3], **({"retired_enable": True} if enabled else
                                                 {"retired_disable": True}))
            print(("bound-retired-enable-build" if enabled else "bound-retired-disable-build") + "=qualified")
        elif bound_changed_auto_request:
            if argv[2] == "common-bound-changed-auto-build":
                native_bound_changed_auto_build_gate(argv[3])
                print("bound-changed-auto-build=qualified")
            elif argv[2] == "common-bound-changed-auto-sealed":
                native_bound_changed_auto_sealed_gate(argv[3])
                print("bound-changed-auto-sealed=qualified")
            else:
                record = native_bound_changed_auto_record_prepared(argv[3])
                if record["phase"] != "prepared":
                    raise SharedOperationError("changed Auto PREPARED did not become durable")
                print("bound-changed-auto-record=prepared")
        elif bound_saved_start_build_request:
            native_bound_saved_start_build_gate(argv[3])
            print("bound-saved-start-build=qualified")
        elif bound_saved_start_sealed_request:
            native_bound_saved_start_sealed_gate(argv[3])
            print("bound-saved-start-sealed=qualified")
        elif bound_saved_start_record_request:
            committed = native_bound_saved_start_record_prepared(argv[3])
            if committed["phase"] != "prepared":
                raise SharedOperationError("saved Start PREPARED did not become durable")
            print("bound-saved-start-record=prepared")
        elif retry_context:
            record = SharedApplyOperation(owner=0).read()
            print(record["detail"]["id"] if restored_first_learning(record) else "none")
        elif retry_stage or retry_work:
            from auto_detect_aborted_first import native_first_retry_gate
            native_first_retry_gate(None if retry_stage else argv[3],
                sealed=retry_work and argv[2] == "common-first-retry-execute")
        elif bound_gui_stage_request:
            native_bound_stopped_gui_gate()
        elif bound_gui_execute_request:
            schema = native_bound_stopped_gui_gate(argv[3])
            print("bound-stopped-schema=" + str(schema))
        elif bound_gui_start_request:
            if native_bound_stopped_gui_gate(argv[3], start_found=True) != 1:
                raise SharedOperationError("bound GUI gate Found Start schema refused")
            print("bound-stopped-found-start=qualified")
        elif native_gate_request:
            action = argv[2] if len(argv) == 3 else None
            state = native_lifecycle_gate(action)
            if not state["safe_to_mutate"]:
                raise SharedOperationError("native common lifecycle gate blocked: " +
                                           state["reason"])
        elif remove_prepared_context:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
                raise SharedOperationError("missing original Remove recovery owner")
            proof = native_remove_prepared_trial()
            if proof is None:
                print("remove-prepared none")
            else:
                old = proof["old"]
                print("remove-prepared " + proof["phase"] + " " + proof["id"] + " " + old["id"] +
                      " " + old["page"] + " " + old["candidate"])
        elif remove_trial_context:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL") != "1"):
                raise SharedOperationError("missing native Remove trial owner")
            old = native_remove_trial_context()
            from extra_resources_transaction import attest_quarantined_remove_trial
            resources = attest_quarantined_remove_trial(
                Path("/usr/local/etc/zapret2"), Path("/var/db/zapret2-restyle/extra-resources"))
            if resources["owner"] != old or native_remove_trial_context() != old:
                raise SharedOperationError("Remove trial original resource owner changed")
            print("remove-trial-owner " + old["id"] + " " + old["page"] +
                  " " + old["candidate"])
        elif remove_pin_trial:
            native_pin_remove_trial(argv[2])
            print("remove-trial-bound=" + argv[2])
        elif remove_verify_committed:
            native_verify_remove_committed_binding(argv[2], argv[3])
            print("remove-committed-bound=" + argv[2])
        elif remove_pair:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
                raise SharedOperationError("missing native Remove recovery owner")
            proof = native_remove_start_pair()
            print("remove-rollback " + proof["state"] + " " + proof["old"]["id"] +
                  " " + proof["old"]["page"] + " " + proof["old"]["candidate"] +
                  " " + (proof["trial"] or "-"))
        elif remove_revert:
            if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                    os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
                raise SharedOperationError("missing native Remove recovery owner")
            proof = native_remove_rollback_pair()
            if proof["state"] != "trial" or proof["trial"] != argv[2] or proof["old"]["id"] != argv[3]:
                raise SharedOperationError("unexpected native Remove rollback pair")
            from shared_apply_seal import verify_seal, WORK
            j = SharedApplyOperation(owner=0)
            j.revert_committed_remove(argv[2], argv[3], lambda: bool(
                verify_seal(WORK / argv[2], owner=0) and
                verify_seal(WORK / argv[3], owner=0)
            ))
            print("remove-owner-restored")
        elif owner_witness:
            proof = native_committed_owner_witness()
            print("owner-witness " + proof["id"] + " " + proof["page"] +
                  " " + proof["candidate"])
        elif review:
            detail = SharedApplyOperation(owner=0).reviewed_legacy_detail()
            print("review-legacy " + detail["id"] + " " + detail["base"] +
                  " " + detail["candidate"])
        elif review_native:
            detail = SharedApplyOperation(owner=0).reviewed_native_detail()
            print("review-native " + detail["id"] + " " + detail["page"] +
                  " " + detail["base"] + " " + detail["candidate"])
        elif finish_review_native:
            # Original FD9 service has JUST rechecked Config/active tree/IPFW.
            # The terminal writer independently re-attests the real original
            # live process and the immutable pretraffic-derived epoch receipt.
            from auto_detect_owner import attest_reviewed_native_generation
            from auto_detect_epoch_receipts import EpochReceipts
            from shared_apply_seal import verify_seal, WORK
            def exact_native_receipt() -> bool:
                proof = attest_reviewed_native_generation(argv[2])
                verify_seal(WORK / argv[2], owner=0)
                EpochReceipts()._epoch(proof)
                return attest_reviewed_native_generation(argv[2]) == proof
            SharedApplyOperation(owner=0).finish_reviewed_native(
                argv[2], exact_native_receipt)
            print("reviewed-native-committed")
        elif finish_review:
            from shared_apply_seal import verify_seal, WORK
            store = SharedApplyOperation(owner=0)
            store.finish_reviewed_legacy(
                argv[2], lambda: bool(verify_seal(WORK / argv[2], owner=0)))
            print("reviewed-legacy-restored")
        elif inspection:
            record = SharedApplyOperation(owner=0).read()
            if record is not None and {"found", "stopped_predecessor"} <= record.keys():
                raise SharedOperationError("STOPPED Found requires dedicated recovery")
            if record is not None and {"found", "running_predecessor"} <= record.keys():
                raise SharedOperationError("RUNNING Found requires dedicated recovery")
            if record is None:
                print("none")
            elif record["phase"] == "committed":
                detail = record["detail"]
                print("committed " + detail["id"] + " " + detail["page"])
            elif record["phase"] == "restored":
                prior = committed_owner(record)
                if prior is None:
                    print("restored")
                else:
                    # Returning 'restored' here would send the ordinary
                    # service to LEGACY boot over the preceding common owner.
                    print("committed " + prior["id"] + " " + prior["page"])
            elif record["phase"] == RUNNING_AUTO_RETIRING or "running_auto_origin" in record:
                # Generic inspection, Stop, Apply and package selection
                # never project the historical predecessor as committed.
                if (not recovery_inspection or not sys.platform.startswith("freebsd") or
                        os.geteuid() != 0):
                    raise SharedOperationError("RUNNING Auto retirement requires dedicated recovery")
                print(_running_auto_recovery_selection(record))
            elif "linked_learning" in record:
                # Not an inert or first-install recovery record. Until its
                # dedicated original Config recovery is selected, fail closed.
                detail, previous = record["detail"], record["previous"]
                print("linked-learning-" + record["phase"] + " " + detail["id"] + " " + detail["page"] +
                      " " + previous["id"] + " " + previous["page"])
            elif "stopped_predecessor" in record:
                detail, previous = record["detail"], record["previous"]
                print("stopped-" + record["phase"] + " " + detail["id"] + " " + detail["page"] +
                      " " + previous["id"] + " " + previous["page"])
            elif ("running_predecessor" in record and
                  record["running_predecessor"].get("schema") == 2):
                # Once the cut has been claimed, a seal-only PREPARED abort
                # or older schema1 recovery must never select the old owner.
                _validate_running_learning_checkpoint(record)
                if record["phase"] != "prepared":
                    raise SharedOperationError("RUNNING learning cut requires dedicated recovery")
                detail = record["detail"]
                print("prepared " + detail["id"] + " " + detail["page"])
            elif "running_predecessor" in record:
                # This original WAL must NEVER select a STOPPED-only cold
                # actuator. The outer original FD9 invokes its PHP owner.
                detail, previous = record["detail"], record["previous"]
                print("running-" + record["phase"] + " " + detail["id"] + " " + detail["page"] +
                      " " + previous["id"] + " " + previous["page"])
            elif (record["phase"] in ("activating", "activated", "config-saved") and
                    "previous" not in record and "found" not in record and
                    record.get("manifest", {}).get("schema") == 1):
                detail = record["detail"]
                print(record["phase"] + "-first " + detail["id"] + " " + detail["page"])
            elif (record["phase"] in ("activated", "epoch-finalizing") and
                    _first_running_pin_scope(record) and record["manifest"]["schema"] == 2 and
                    "first_running_sha256" in record and "first_pretraffic_sha256" in record):
                detail = record["detail"]
                print(record["phase"] + "-first " + detail["id"] + " " + detail["page"])
            elif record["phase"] == "prepared" and "first_retry_archive" in record:
                detail = record["detail"]
                print("prepared-first-retry " + detail["id"] + " " + detail["page"])
            elif record["phase"] in ("prepared", "config-saved"):
                detail = record["detail"]
                print(record["phase"] + " " + detail["id"] + " " + detail["page"])
            elif record["phase"] in ("activating", "activated", MANAGED_WRITING,
                                     MANAGED_CONFIG_SAVING) and "previous" in record:
                detail, previous = record["detail"], record["previous"]
                print(record["phase"] + " " + detail["id"] + " " + detail["page"] +
                      " " + previous["id"] + " " + previous["page"])
            else:
                # Never make an incomplete operation look like no owner.
                raise SharedOperationError("unfinished common Apply blocks native boot")
        elif first_pristine:
            from neutral_schema3_quiescent_preimage import native_finish_bound_cold_restore

            store = SharedApplyOperation(owner=0)
            record = store.read()
            if (record is None or record["phase"] != argv[1].removeprefix("recover-first-") or
                    record["detail"]["id"] != argv[2] or "previous" in record or
                    "previous_manifest" in record or "found" in record or
                    record.get("manifest", {}).get("schema") not in (1, 2)):
                raise SharedOperationError("first activating recovery owner mismatch")
            learning = record["manifest"]["schema"] == 2
            if learning and (record["phase"] not in ("activated", "epoch-finalizing") or
                    "first_running_sha256" not in record or "first_pretraffic_sha256" not in record):
                raise SharedOperationError("first learning recovery owner mismatch")
            if not learning and record["phase"] == "epoch-finalizing":
                raise SharedOperationError("first inert recovery phase mismatch")
            result = native_finish_bound_cold_restore(record)
            admitted = (("restored", "committed") if record["phase"] == "activated" else
                ("committed",)) if learning else {"activating": ("restored",),
                "activated": ("restored", "committed"), "config-saved": ("committed",)}[record["phase"]]
            expected = {**record, "phase": result["phase"]}
            if result["phase"] == "restored" and _first_inert_pending_failure_scope(record):
                expected.pop("failure", None)
            if (result["phase"] not in admitted or result != expected or store.read() != result):
                raise SharedOperationError("first Config recovery readback mismatch")
            print("first-" + record["phase"] + "-" + result["phase"] + "=" + argv[2])
        elif managed_recovery:
            from neutral_schema3_quiescent_preimage import native_finish_bound_cold_restore

            record = SharedApplyOperation(owner=0).read()
            if (record is None or record["phase"] not in (MANAGED_WRITING, MANAGED_CONFIG_SAVING) or
                    (record["detail"]["id"], record["previous"]["id"]) != tuple(argv[2:4])):
                raise SharedOperationError("managed cold recovery owner mismatch")
            result = native_finish_bound_cold_restore(record)
            print("managed-" + result["phase"] + "=" + argv[2])
        elif recovery:
            from shared_apply_seal import verify_seal, WORK
            store = SharedApplyOperation(owner=0)
            record = store.read()
            if (record is not None and record["phase"] == "prepared" and
                    "first_retry_archive" in record):
                from auto_detect_aborted_first import native_recover_first_retry_prepared
                native_recover_first_retry_prepared(argv[2])
            else:
                store.recover_prepared(
                    argv[2],
                    lambda: bool(verify_seal(WORK / argv[2], owner=0)),
                )
            print("prepared-restored")
        elif pristine:
            from shared_apply_seal import verify_seal, WORK
            store = SharedApplyOperation(owner=0)
            if pristine_bound_only:
                # Exactly one private dispatch: only a positively identified
                # unbound original owner may use the legacy shell deletion.
                record = store.read()
                if (type(record) is not dict or record["phase"] != "activating" or
                        "found" in record or record["detail"]["id"] != argv[2] or
                        record.get("previous", {}).get("id") != argv[3]):
                    raise SharedOperationError("pristine recovery owner mismatch")
                if "manifest" not in record and "previous_manifest" not in record:
                    return 3
            store.recover_activating_pristine(
                argv[2], argv[3],
                lambda: bool(verify_seal(WORK / argv[2], owner=0) and
                             verify_seal(WORK / argv[3], owner=0)),
            )
            print("activating-pristine-restored")
        elif cold_restore:
            from shared_apply_seal import verify_seal, WORK
            store = SharedApplyOperation(owner=0)
            if cold_bound_only:
                record = store.read()
                if (type(record) is not dict or record["phase"] != argv[1][7:] or
                        "found" in record or record["detail"]["id"] != argv[2] or
                        record.get("previous", {}).get("id") != argv[3]):
                    raise SharedOperationError("installed recovery owner mismatch")
                if "manifest" not in record and "previous_manifest" not in record:
                    return 3
            if argv[1] == "finish-remove-saved":
                if (os.environ.get("EXTRA_RESOURCES_SETUP_LOCK_OWNER") != "1" or
                        os.environ.get("EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE") != "1"):
                    raise SharedOperationError("missing original saved Remove recovery owner")
                finish_cold = store.finish_saved_remove_restore
            elif argv[1] == "finish-activated":
                finish_cold = store.finish_activated_restore
            else:
                finish_cold = store.finish_activating_installed_restore
            finish_cold(
                argv[2], argv[3],
                lambda: bool(verify_seal(WORK / argv[2], owner=0) and
                             verify_seal(WORK / argv[3], owner=0)),
            )
            print(argv[1][7:] + "-restored")
        elif finish:
            from shared_apply_seal import verify_seal, WORK
            store = SharedApplyOperation(owner=0)
            store.finish_saved(
                argv[2],
                lambda: bool(verify_seal(WORK / argv[2], owner=0)),
            )
            print("saved-committed")
        else:
            fields = [] if argv[7] == "-" else argv[7].split(",")
            detail = {
                "id": argv[3], "page": argv[4], "base": argv[5],
                "candidate": argv[6], "changed_fields": fields,
            }
            SharedApplyOperation(owner=0).advance(argv[2], detail)
    except (OSError, ValueError, SharedOperationError, RuntimeError) as error:
        print("ERROR: shared Apply operation cannot advance: " + str(error),
              file=sys.stderr)
        return 69
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
