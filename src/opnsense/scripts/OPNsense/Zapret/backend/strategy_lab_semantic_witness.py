#!/usr/bin/env python3
"""Read-only, original-FD9 bound-Auto semantic witness for Strategy Lab.

Never starts/stops processes, edits Config, mutates a domain/epoch file or
authorizes a lifecycle action. On schema3 RUNNING, reuse original P2c's full
sealed-release, kernel-argv, PID/birth, supervisor and map/source attestation.
Only its exact per-native auto inbox tokens may be canonicalized for a
semantic hash. Legacy/unbound returns JSON null. Invalid bound state refuses.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys

HEX32 = re.compile(r"[a-f0-9]{32}\Z")
HEX64 = re.compile(r"[a-f0-9]{64}\Z")
MAX_ARGS = 256 * 1024


class SemanticRefused(ValueError):
    pass


def required(ok: bool, reason: str) -> None:
    if not ok:
        raise SemanticRefused(reason)


def canonical_learning_argv(raw: bytes, learning) -> tuple[bytes, str, int]:
    """Preserve all bytes except attested per-N auto-inbox token *values*."""
    required(type(raw) is bytes and 1 <= len(raw) <= MAX_ARGS and
             raw.endswith(b"\n") and b"\r" not in raw and b"\0" not in raw,
             "bad_native_argv_bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise SemanticRefused("non_utf8_argv") from exc
    rows = text.split("\n")
    required(rows[-1] == "" and all(bool(row) for row in rows[:-1]),
             "noncanonical_argv_rows")
    original = rows[:-1]
    required(isinstance(learning, (tuple, list)) and
             1 <= len(learning) <= 64, "unqualified_learning_profiles")
    mapping: dict[str, str] = {}
    roles = []
    for item in learning:
        required(type(item) in (tuple, list) and len(item) == 3,
                 "unqualified_learning_tuple")
        native, hostlist, inbox = item
        required(type(native) is int and 1 <= native <= 255 and
                 type(hostlist) is str and
                 re.fullmatch(r"[a-z0-9_-]{1,64}", hostlist) is not None and
                 type(inbox) is str and
                 re.fullmatch(r"/[a-zA-Z0-9._/-]{1,250}", inbox) is not None,
                 "unqualified_learning_identity")
        token = "--hostlist-auto=" + inbox
        replacement = "--hostlist-auto=@native-" + str(native)
        required(token not in mapping and replacement not in mapping.values()
                 and original.count(token) == 1,
                 "nonunique_or_missing_native_inbox")
        mapping[token] = replacement
        roles.append((native, hostlist))
    required(sum(item.startswith("--hostlist-auto=") for item in original)
             == len(mapping), "unexpected_auto_inbox_token")
    # In contrast to a regex over the entire argv, this cannot mask any
    # nonmapped filter, target, exclusion, working profile or extra auto arg.
    canonical = ("\n".join(mapping.get(row, row) for row in original) +
                 "\n").encode("utf-8")
    role_bytes = json.dumps(sorted(roles), separators=(",", ":"),
                            ensure_ascii=True).encode("ascii")
    return canonical, hashlib.sha256(role_bytes).hexdigest(), len(mapping)


def witness():
    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise SemanticRefused("native_root_fd9_only")
    from shared_apply_operation import SharedApplyOperation, committed_owner
    from voice_ipfw_adapter import require_lifecycle_lock
    from voice_live_inspect import COMMON_ACTIVE
    require_lifecycle_lock()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if record is None:
        return None
    required(type(record) is dict, "untrusted_lifecycle_record")
    manifest = record.get("manifest")
    bound = type(manifest) is dict and manifest.get("schema") == 2
    if not bound:
        # Preserve historical byte-exact Lab acceptance for unbound or
        # ordinary schema1 owners. Incomplete bound records must NOT fall
        # through into a claimed safe legacy witness.
        required(not ("previous_manifest" in record and
                      type(record["previous_manifest"]) is dict and
                      record["previous_manifest"].get("schema") == 2),
                 "unfinished_bound_predecessor")
        return None
    required(record.get("phase") == "committed" and
             not ({"found", "failure", "stop_force", "stop_cleanup"} & record.keys()),
             "nonterminal_or_pending_bound")
    current = committed_owner(record)
    required(type(current) is dict and current.get("page") == "strategies" and
             type(current.get("id")) is str and
             HEX32.fullmatch(current["id"]) is not None and
             type(current.get("candidate")) is str and
             HEX64.fullmatch(current["candidate"]) is not None,
             "not_committed_strategies_auto")
    from auto_detect_owner import (
        attest_learning_running_generation, _secure_bytes,
    )
    proof = attest_learning_running_generation()
    required(proof.operation_id == current["id"] and
             proof.generation == current["id"] and
             proof.owner_candidate_sha256 == current["candidate"],
             "full_p2c_owner_mismatch")
    raw = _secure_bytes(COMMON_ACTIVE / "dvtws.args", MAX_ARGS, 0)
    required(hashlib.sha256(raw).hexdigest() == proof.final_args_sha256,
             "active_argv_not_original_p2c")
    canonical, roles_sha, count = canonical_learning_argv(
        raw, proof.learning)
    original = _secure_bytes(COMMON_ACTIVE / "dvtws.original.args",
                             MAX_ARGS, 0)
    prev = record.get("previous")
    previous_id = prev.get("id") if type(prev) is dict else None
    required(previous_id is None or
             (type(previous_id) is str and HEX32.fullmatch(previous_id) is not None),
             "unqualified_predecessor")
    # All previous evidence is internal and pinned; never print raw argv,
    # hostnames, file paths or the mutable user Config.
    result = {
        "schema": 1,
        "owner_id": current["id"],
        "candidate_sha256": current["candidate"],
        "previous_id": previous_id,
        "canonical_args_sha256": hashlib.sha256(canonical).hexdigest(),
        "original_args_sha256": hashlib.sha256(original).hexdigest(),
        "learning_roles_sha256": roles_sha,
        "learning_count": count,
    }
    require_lifecycle_lock()
    required(store.read() == record and
             _secure_bytes(COMMON_ACTIVE / "dvtws.args", MAX_ARGS, 0) == raw and
             _secure_bytes(COMMON_ACTIVE / "dvtws.original.args",
                           MAX_ARGS, 0) == original,
             "semantic_owner_changed_during_read")
    return result


def main() -> int:
    if len(sys.argv) != 1:
        return 64
    try:
        result = witness()
    except (SemanticRefused, OSError, RuntimeError, ValueError, TypeError,
            KeyError, UnicodeError) as exc:
        # Do not leak raw immutable records or process details to GUI.
        print("strategy-lab-semantic-witness=refused",
              file=sys.stderr)
        return 69
    print(json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
