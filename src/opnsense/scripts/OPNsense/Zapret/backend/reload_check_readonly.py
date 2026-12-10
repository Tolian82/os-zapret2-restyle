#!/usr/bin/env python3
"""S14 observational eligibility for committed reread and known-list changes.

Use the existing inventory, sealed source, native owner and semantic readers.
No authorization or mutation. Uncompiled Config drift is not a candidate.
"""
from __future__ import annotations

import json
import re
import sys
sys.dont_write_bytecode = True

from component_inventory_opnsense import collect
from status_projection import project, timestamp_utc
from lifecycle_result import project_reload_check, LifecycleResultRefused
from reload_check_admission import observe_native_stopped


def project_preflight(report: dict, pair=None) -> dict:
    """Only a real stable observation can qualify reread or a candidate.

    This is distinct from unchanged GUI Apply, which remains NO_CHANGE.
    Caller-supplied CLI arguments never select a path, generation or pair.
    """
    status = project(report, timestamp_utc())
    runtime = status["runtime_state"]
    stopped = runtime == "STOPPED" and status["verification"] == "verified"
    if pair is not None:
        from reload_check_runtime import RunningObservation
        from neutral_effective_diff import plan, EffectiveDecision, EffectiveSnapshot
        from neutral_shared_apply_source_gate import _ordinary_effective_decision
        if (type(pair) is not tuple or len(pair) != 2 or
                any(type(item) is not RunningObservation for item in pair) or
                pair[0] != pair[1] or
                status["code"] != "RUNNING_REQUIRES_ORIGINAL_OWNER_ATTESTATION"):
            raise ValueError("RELOAD_OBSERVATION_PAIR_UNQUALIFIED")
        first, second = pair
        if (first.authorization != "NONE" or first.physical_transition_allowed is not False or
                first.model.enabled is not True or
                first.effective.external_ref_count != 0 or
                not re.fullmatch(r"[0-9a-f]{32}", first.generation)):
            raise ValueError("RELOAD_OBSERVATION_PAIR_UNQUALIFIED")
        if first.model.matches is True and first.candidate is None:
            if plan(first.effective, second.effective) != EffectiveDecision("NO_CHANGE", (), ()):
                raise ValueError("RELOAD_OBSERVATION_DIFF_UNQUALIFIED")
            code, reason = "RELOAD_SAFE", "committed-reread-eligible"
        elif first.model.matches is False and type(first.candidate) is EffectiveSnapshot:
            candidate = first.candidate
            if (first.restored or candidate.external_ref_count != 0 or
                    candidate.structural_sha256 != first.effective.structural_sha256 or
                    candidate.argv_sha256 != first.effective.argv_sha256 or
                    tuple(k for k, _ in candidate.linked) != tuple(k for k, _ in first.effective.linked) or
                    tuple(k for k, _ in candidate.unlinked) != tuple(k for k, _ in first.effective.unlinked)):
                raise ValueError("RELOAD_OBSERVATION_DIFF_UNQUALIFIED")
            decision = _ordinary_effective_decision((first.effective, True), (candidate, True))
            if decision.kind == "RELOAD_SAFE_CANDIDATE":
                code, reason = "RELOAD_SAFE", "candidate-reload-eligible"
            elif decision.kind == "RESTART_REQUIRED":
                code, reason = "RESTART_REQUIRED", "candidate-restart-required"
            else:
                raise ValueError("RELOAD_OBSERVATION_DIFF_UNQUALIFIED")
        else:
            raise ValueError("RELOAD_OBSERVATION_DIFF_UNQUALIFIED")
        return {
            "schema": 1, "action": "reload-check",
            "decision": code, "code": code,
            "reason": reason, "runtime_state": "RUNNING",
            "runtime_verification": "verified", "verification": "verified",
            "semantic_diff_verified": True, "active_generation": first.generation,
            "authorization": "NONE", "physical_transition_allowed": False,
        }
    return {
        "schema": 1,
        "action": "reload-check",
        "decision": "NOT_RUNNING" if stopped else "REFUSE",
        "code": "NOT_RUNNING" if stopped else "RELOAD_CHECK_UNAVAILABLE",
        "reason": ("service-stopped" if stopped else
                   "committed-reread-unverified" if runtime == "RUNNING" else
                   "runtime-unverified"),
        "runtime_state": runtime,
        "runtime_verification": status["verification"],
        "verification": "verified" if stopped else "refused",
        "semantic_diff_verified": False,
        "authorization": "NONE",
        "physical_transition_allowed": False,
    }


def refused_unavailable() -> dict:
    return {
        "schema": 1, "action": "reload-check", "decision": "REFUSE",
        "code": "RELOAD_CHECK_UNAVAILABLE", "reason": "runtime-unverified",
        "runtime_state": "UNKNOWN", "runtime_verification": "uncertain",
        "verification": "refused", "semantic_diff_verified": False,
        "authorization": "NONE", "physical_transition_allowed": False,
    }


def main(argv: list[str]) -> int:
    if argv == ["reload_check_readonly.py"]:
        json_mode = False
    elif argv == ["reload_check_readonly.py", "--json"]:
        json_mode = True
    else:
        print("ERROR: INVALID_ARGUMENT", file=sys.stderr)
        return 64
    try:
        initial = collect()
        result = project_preflight(initial)
        if result["decision"] == "NOT_RUNNING":
            # Physical absence alone is insufficient during an unresolved
            # original protected operation. Match direct Reload's refusal
            # boundary without acquiring its lock or attempting recovery.
            observe_native_stopped(initial["components"]["manifest"])
            if collect() != initial:
                raise ValueError("RELOAD_STOPPED_INVENTORY_CHANGED")
        if initial["classification"] == "RUNNING_REQUIRES_ORIGINAL_OWNER_ATTESTATION":
            try:
                from reload_check_runtime import observe_native_running_pair
                pair = observe_native_running_pair()
                if collect() != initial:
                    raise ValueError("RELOAD_INVENTORY_CHANGED")
                result = project_preflight(initial, pair)
            except Exception:
                # Native refusal, missing dependency or racing witness is
                # not a delivered request. Re-observe inventory, never
                # serialize exceptions or reuse an earlier positive result.
                # A changed inventory is not a new qualified STOPPED proof.
                # Refuse the racing observation rather than reclassifying it
                # through the pure projector without native admission.
                result = (project_preflight(initial) if collect() == initial
                          else refused_unavailable())
    except Exception:
        # Never serialize exception data from kernel, Config or engine args.
        result = refused_unavailable()
    if json_mode:
        # Additive result preserves the original preflight shape/exit code.
        # A verified STOPPED inventory is NOT a delivered Reload.
        try:
            result["lifecycle_result"] = project_reload_check(result)
        except LifecycleResultRefused:
            result = refused_unavailable()
            result["lifecycle_result"] = project_reload_check(result)
    print(json.dumps(result, sort_keys=True, ensure_ascii=True,
                     separators=(",", ":")) if json_mode else
          "reload-check=" + result["decision"])
    return {"RELOAD_SAFE": 0, "NOT_RUNNING": 1}.get(result["decision"], 2)


if __name__ == "__main__":
    raise SystemExit(main([__file__.rsplit("/", 1)[-1], *sys.argv[1:]]))
