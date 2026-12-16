#!/usr/bin/env python3
"""Original P1 schema-3 UFS inode barrier, subordinate to DestinationCommit WAL.

No separate owner, lifecycle, Config writer or ACK. The parent caller must
hold original FD9, inherited Config FD, P2a and GUI destination locks. All
receipts are write-once children of the existing destination journal.

The unavoidable crash gap after seed but before its inode pin, and the gap
after scratch retirement but before installed receipt, deliberately REFUSE
automatic replay: an unpinned/absent scratch is never inferred to be ours.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from auto_detect_epoch_receipts import _canonical, _read, _sync, _write_once
from managed_inode_barrier import (
    ManagedBarrierRefused, _validate_pin,
    seed as barrier_seed, finish as barrier_finish,
)

class P1BarrierRefused(RuntimeError):
    pass

NAMES = ("youtube", "user")
PHASES = ("ready", "seeded", "installed")
RECEIPTS = frozenset(
    f"barrier-{name}-{phase}.json" for name in NAMES for phase in PHASES)
TOKEN = re.compile(r"\.auto-detect-[0-9a-f]{32}\.tmp\Z")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _identity(st):
    return [st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns,
            st.st_size, st.st_mode, st.st_uid, st.st_gid, st.st_nlink]


def _identity_ok(pin, uid):
    return (type(pin) is list and len(pin) == 9 and
            all(type(v) is int and v >= 0 for v in pin) and
            pin[1] > 0 and stat.S_ISREG(pin[5]) and
            pin[6] == uid and pin[8] == 1 and not (pin[5] & 0o022))


def _receipt(journal, name, phase):
    return journal / f"barrier-{name}-{phase}.json"


def _relative_target(name, path):
    if (name not in NAMES or not isinstance(path, Path) or
            not path.is_absolute() or path.name != f"hostlist-{name}.txt" or
            path.parent.name != "managed" or len(path.parents) < 3):
        raise P1BarrierRefused("p1_barrier_unqualified_managed_path")
    # The scratch lives OUTSIDE the sealed active release, but on its volume.
    return path.parents[2]


def _base(name, row, plan_sha):
    return {"schema": 1, "name": name, "plan_sha256": plan_sha,
            "target": row["path"], "before_sha256": row["before"],
            "after_sha256": row["after"]}


def load(journal: Path, plan: dict, plan_raw: bytes, uid: int,
         *, checkpoint: bool = False):
    """Strict read-only WAL parser. Never repair or infer missing receipts."""
    present = set(os.listdir(journal)) & RECEIPTS
    if not plan.get("barrier_v1"):
        if present:
            raise P1BarrierRefused("p1_barrier_without_original_plan")
        return {}
    if plan.get("schema") != 3 or set(plan.get("live", {})) - set(NAMES):
        raise P1BarrierRefused("p1_barrier_not_schema3")
    states = {}
    for name, row in plan["live"].items():
        _relative_target(name, Path(row["path"]))
        base = _base(name, row, _sha(plan_raw))
        states[name] = {}
        prev = None
        for phase in PHASES:
            path = _receipt(journal, name, phase)
            if path.name not in present:
                if any(_receipt(journal, name, later).name in present
                       for later in PHASES[PHASES.index(phase) + 1:]):
                    raise P1BarrierRefused("p1_barrier_phase_gap")
                break
            raw = _read(path, uid)
            try:
                item = json.loads(raw)
            except (ValueError, UnicodeError) as exc:
                raise P1BarrierRefused("p1_barrier_invalid_receipt") from exc
            if raw != _canonical(item) or not isinstance(item, dict):
                raise P1BarrierRefused("p1_barrier_noncanonical_receipt")
            if phase == "ready":
                if (set(item) != set(base) | {"temp", "stage"} or
                        any(item.get(k) != v for k, v in base.items()) or
                        type(item["temp"]) is not str or
                        not TOKEN.fullmatch(item["temp"]) or
                        not _identity_ok(item["stage"], uid)):
                    raise P1BarrierRefused("p1_barrier_invalid_ready")
                prev = raw
            elif phase == "seeded":
                if (set(item) != {"schema", "ready_sha256", "barrier"} or
                        item["schema"] != 1 or
                        item["ready_sha256"] != _sha(prev)):
                    raise P1BarrierRefused("p1_barrier_invalid_seed")
                try:
                    _validate_pin(item["barrier"], states[name]["ready"]["temp"])
                except (ManagedBarrierRefused, KeyError, TypeError) as exc:
                    raise P1BarrierRefused("p1_barrier_foreign_scratch_pin") from exc
                prev = raw
            else:
                ready = states[name]["ready"]
                if (set(item) != {"schema", "seeded_sha256", "identity"} or
                        item["schema"] != 1 or
                        item["seeded_sha256"] != _sha(prev) or
                        not _identity_ok(item["identity"], uid) or
                        item["identity"][0:2] != ready["stage"][0:2] or
                        item["identity"][3:] != ready["stage"][3:]):
                    raise P1BarrierRefused("p1_barrier_invalid_install")
            states[name][phase] = item
    if present - {_receipt(journal, name, phase).name
                  for name in plan["live"] for phase in PHASES}:
        raise P1BarrierRefused("p1_barrier_foreign_target_receipt")
    if checkpoint and any("installed" not in state for state in states.values()):
        raise P1BarrierRefused("p1_barrier_checkpoint_without_installed")
    return states


def _write(journal, name, phase, row, uid):
    _write_once(journal, _receipt(journal, name, phase).name,
                _canonical(row), uid)


def _scratch_exists(root: Path, token: str):
    # No following of a named object: only the original seed/recover helpers
    # may open, mutate or retire a scratch after the exact WAL pin exists.
    return (root / (".s10-managed-barrier-" + token[13:-4])).exists() or (
        root / (".s10-managed-barrier-" + token[13:-4])).is_symlink()



def _guard_foreign(root: Path, parent: Path, uid: int,
                   states: dict, *, transient: str | None = None):
    """Never interact with an unrelated staged file or scratch namespace.

    A second target from the SAME original plan can legitimately have an
    unfinished WAL-bound stage while the first is replayed. Admit only the
    exact active-ready token(s) from this immutable source-bound plan; any
    unjournaled or completed-stage residue blocks the original P1/ACK.
    """
    directory, managed = root.lstat(), parent.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or
            not stat.S_ISDIR(managed.st_mode) or
            directory.st_uid != uid or managed.st_uid != uid or
            directory.st_dev != managed.st_dev or
            directory.st_mode & 0o022 or managed.st_mode & 0o022):
        raise P1BarrierRefused("p1_barrier_unsafe_volume_or_parent")
    permitted = {state["ready"]["temp"] for state in states.values()
                 if "ready" in state and "installed" not in state}
    if transient is not None:
        if type(transient) is not str or not TOKEN.fullmatch(transient):
            raise P1BarrierRefused("p1_barrier_invalid_transient")
        permitted.add(transient)
    scratch = {".s10-managed-barrier-" + token[13:-4]
               for token in permitted}
    if (any(name.startswith(".auto-detect-") and name not in permitted
            for name in os.listdir(parent)) or
            any(name.startswith(".s10-managed-barrier-") and name not in scratch
                for name in os.listdir(root))):
        raise P1BarrierRefused("p1_barrier_foreign_scratch_or_stage")


def apply(journal: Path, plan: dict, plan_raw: bytes, name: str, row: dict,
          before: bytes | None, after: bytes, uid: int):
    """Single original P1 writer stage, or exact WAL-bound replay.

    The ordinary DestinationCommit stage callback owns the initial physical
    rename. On replay only the same immutable staged inode may be renamed.
    """
    from auto_detect_destination_commit import (
        _replace, _target, _target_identity, _file_identity)
    path = Path(row["path"])
    root = _relative_target(name, path)
    states = load(journal, plan, plan_raw, uid)
    state = states[name]
    _guard_foreign(root, path.parent, uid, states)
    initial, initial_st = _target(path, uid)
    expected_pre = (row["before_device"], row["before_inode"],
                    row["before_ctime_ns"], row["before_mtime_ns"],
                    row["before_size"])
    if "installed" in state:
        pin = state["installed"]["identity"]
        ready = state["ready"]
        if (initial != after or _target_identity(initial_st) != tuple(pin) or
                _scratch_exists(root, ready["temp"]) or
                (path.parent / ready["temp"]).exists() or
                (path.parent / ready["temp"]).is_symlink()):
            raise P1BarrierRefused("p1_barrier_installed_target_changed")
        return
    if "ready" not in state:
        if (before is None or initial != before or
                _sha(initial) != row["before"] or
                _file_identity(initial_st) != expected_pre):
            raise P1BarrierRefused("p1_barrier_unpinned_preimage")
        def stage(phase, item, data, st):
            nonlocal state
            if phase == "ready":
                _guard_foreign(root, path.parent, uid, states, transient=item.name)
                ready = {**_base(name, row, _sha(plan_raw)), "temp": item.name,
                         "stage": _identity(st)}
                _write(journal, name, "ready", ready, uid)
                state["ready"] = ready
                # This extra private scratch is created ONLY after the
                # original plan AND stage-ready WAL are durable.
                pin = barrier_seed(root, path.parent, item.name, uid)
                seeded = {"schema": 1,
                          "ready_sha256": _sha(_canonical(ready)),
                          "barrier": pin}
                _write(journal, name, "seeded", seeded, uid)
                state["seeded"] = seeded
            else:
                _guard_foreign(root, path.parent, uid, states)
                _finish(journal, path, root, name, row, after, uid, state)
        _replace(path, before, after, uid, stage_fn=stage,
                 expected_identity=expected_pre)
        return
    # Original durable ready is sufficient to identify a staged inode;
    # the scratch itself is NEVER trusted without its separate seeded pin.
    ready = state["ready"]
    token = ready["temp"]
    staged = path.parent / token
    if "seeded" not in state:
        if (_scratch_exists(root, token) or not staged.exists() or
                staged.is_symlink() or initial != before or
                _file_identity(initial_st) != expected_pre):
            raise P1BarrierRefused("p1_barrier_unpinned_scratch_or_stage")
        data, info = _target(staged, uid)
        if data != after or _target_identity(info) != tuple(ready["stage"]):
            raise P1BarrierRefused("p1_barrier_ready_stage_changed")
        pin = barrier_seed(root, path.parent, token, uid)
        seeded = {"schema": 1, "ready_sha256": _sha(_canonical(ready)),
                  "barrier": pin}
        _write(journal, name, "seeded", seeded, uid)
        state["seeded"] = seeded
    if not _scratch_exists(root, token):
        # Covers crash between barrier retirement and installed WAL. Never
        # treat missing scratch as proof of previous successful retirement.
        raise P1BarrierRefused("p1_barrier_seeded_scratch_missing")
    if initial == before and _file_identity(initial_st) == expected_pre:
        data, info = _target(staged, uid)
        if data != after or _target_identity(info) != tuple(ready["stage"]):
            raise P1BarrierRefused("p1_barrier_staged_inode_changed")
        os.replace(staged, path)
        _sync(path.parent)
    else:
        current, info = _target(path, uid)
        if (current != after or _target_identity(info)[0:2] !=
                tuple(ready["stage"][0:2]) or
                _target_identity(info)[3:] != tuple(ready["stage"][3:]) or
                staged.exists() or staged.is_symlink()):
            raise P1BarrierRefused("p1_barrier_postrename_not_original_inode")
    _finish(journal, path, root, name, row, after, uid, state)


def _finish(journal, path, root, name, row, after, uid, state):
    from auto_detect_destination_commit import _target, _target_identity
    ready = state.get("ready")
    seeded = state.get("seeded")
    if not isinstance(ready, dict) or not isinstance(seeded, dict):
        raise P1BarrierRefused("p1_barrier_missing_original_seed")
    token = ready["temp"]
    if not _scratch_exists(root, token):
        raise P1BarrierRefused("p1_barrier_scratch_absent_before_finish")
    try:
        barrier_finish(root, path.parent, token, uid, seeded["barrier"])
    except (ManagedBarrierRefused, OSError) as exc:
        raise P1BarrierRefused("p1_barrier_recovery_or_finish_refused") from exc
    current, st = _target(path, uid)
    pin = _identity(st)
    if (current != after or _sha(current) != row["after"] or
            pin[0:2] != ready["stage"][0:2] or
            pin[3:] != ready["stage"][3:]):
        raise P1BarrierRefused("p1_barrier_postfinish_target_changed")
    installed = {"schema": 1,
                 "seeded_sha256": _sha(_canonical(seeded)),
                 "identity": pin}
    _write(journal, name, "installed", installed, uid)
    state["installed"] = installed
