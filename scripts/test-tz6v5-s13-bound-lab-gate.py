#!/usr/bin/env python3
"""S13 original immutable-root lifecycle gate: bound Lab narrowly admitted.

Extract and execute actual Python native_lifecycle_gate AST. Replace only
external FD9/native attestation providers with inert observations.
"""
import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/shared_apply_operation.py"
ID = "a" * 32


def need(ok, reason):
    if not ok:
        raise RuntimeError("S13_BOUND_LAB_GATE_REFUSED:" + reason)


class Refused(Exception):
    pass


def main():
    parsed = ast.parse(SOURCE.read_text())
    functions = [n for n in parsed.body if isinstance(n, ast.FunctionDef)
                 and n.name == "native_lifecycle_gate"]
    need(len(functions) == 1, "ORIGINAL_GATE_NOT_UNIQUE")
    # Include the original Remove phase definitions (and their dependencies)
    # in the extracted namespace, rather than inventing test-only phase values.
    constants = [n for n in parsed.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and
                         (t.id == "RUNNING_AUTO_RETIRING" or t.id.startswith("AUTO_REMOVE_"))
                         for t in n.targets)]
    names = [t.id for n in constants for t in n.targets if isinstance(t, ast.Name)]
    for name in ("RUNNING_AUTO_RETIRING", "AUTO_REMOVE_RESTORE_PHASES",
                 "AUTO_REMOVE_RECOVERY_PHASES", "AUTO_REMOVE_COLD_PHASES"):
        need(names.count(name) == 1, "PHASE_DEFINITION_NOT_UNIQUE:" + name)
    module = ast.Module(body=constants + functions, type_ignores=[])
    ast.fix_missing_locations(module)
    state = {"record": None, "observed": "running", "calls": []}

    class Journal:
        def __init__(self, root):
            need(root in (Path("/trusted/root"), Path("/foreign/root")),
                 "UNEXPECTED_JOURNAL_ROOT")

        def read(self):
            return state["record"]

    def attestation(operation, page):
        state["calls"].append((operation, page))
        if state["observed"] == "raised":
            raise Refused("attestation refused")
        return state["observed"]

    def owner(record):
        if not isinstance(record, dict):
            return None
        if record.get("phase") == "committed":
            return record.get("detail")
        if record.get("phase") == "restored":
            return record.get("previous")
        return None

    def manifest(record):
        if owner(record) is None:
            return None
        return record.get("manifest" if record.get("phase") == "committed"
                          else "previous_manifest")

    scope = {"Path": Path, "DEFAULT_ROOT": Path("/trusted/root"),
             "SharedApplyOperation": Journal, "SharedOperationError": Refused,
             "TERMINAL": {"committed", "restored"},
             "committed_owner": owner, "committed_manifest": manifest,
             "restored_first_learning": lambda r: bool(r and "first_learning" in r),
             "restored_first_retry": lambda r: bool(r and "first_retry_archive" in r),
             "native_bound_start_preflight": attestation}
    exec(compile(module, str(SOURCE), "exec"), scope)
    gate = scope["native_lifecycle_gate"]

    def record(*, page="strategies", phase="committed", bound=True, **more):
        obj = {"phase": phase, "detail": {"id": ID, "page": page}}
        if bound:
            obj["manifest" if phase == "committed" else "previous_manifest"] = {"schema": 2}
        obj.update(more)
        return obj

    def check(title, source, observation, action, expected, calls,
              root=Path("/trusted/root")):
        state.update(record=source, observed=observation, calls=[])
        try:
            result = gate(action, root=root)
        except Refused:
            need(expected == "error", title + "_UNEXPECTED_EXCEPTION")
            result = {"state": "error"}
        need(result["state"] == expected and state["calls"] == calls,
             title + ":" + repr((result, state["calls"])))
        if expected == "clear":
            need(result["safe_to_mutate"] is True, title + "_FALSE_CLEAR")
        if expected == "blocked":
            need(result["safe_to_mutate"] is False, title + "_FALSE_BLOCKED")

    check("BOUND_RUNNING_LAB", record(), "running", "strategy-lab-native",
          "clear", [(ID, "strategies")])
    check("BOUND_STOPPED_LAB", record(), "stopped", "strategy-lab-native",
          "clear", [(ID, "strategies")])
    check("INCOMPLETE_BLOCKED", record(), "incomplete", "strategy-lab-native",
          "blocked", [(ID, "strategies")])
    check("INVALID_ATTESTATION_REFUSED", record(), "raised", "strategy-lab-native",
          "error", [(ID, "strategies")])
    check("BOUND_NON_AUTO_RUNNING", record(manifest={"schema": 1}), "running",
          "strategy-lab-native", "clear", [(ID, "strategies")])
    check("BOUND_NON_AUTO_STOPPED", record(manifest={"schema": 1}), "stopped",
          "strategy-lab-native", "clear", [(ID, "strategies")])
    check("BOUND_NON_AUTO_UNKNOWN", record(manifest={"schema": 1}), "incomplete",
          "strategy-lab-native", "blocked", [(ID, "strategies")])
    check("BOUND_NON_AUTO_ATTESTATION_REFUSED", record(manifest={"schema": 1}), "raised",
          "strategy-lab-native", "error", [(ID, "strategies")])
    check("BOUND_NON_AUTO_VOICE_NOT_ASSUMED", record(page="voice", manifest={"schema": 1}), "running",
          "strategy-lab-native", "blocked", [])
    check("BOUND_NON_AUTO_COMMON_APPLY_BLOCKED", record(manifest={"schema": 1}), "running",
          "common-apply", "blocked", [])
    check("BOUND_VOICE_NOT_ASSUMED", record(page="voice"), "running",
          "strategy-lab-native", "blocked", [])
    check("FORCE_PENDING", record(stop_force={"phase": "sent"}), "running",
          "strategy-lab-native", "blocked", [])
    check("CLEANUP_PENDING", record(stop_cleanup={"stage": "cleanup"}), "running",
          "strategy-lab-native", "blocked", [])
    check("FOUND_PENDING", record(found={"state": "pending"}), "running",
          "strategy-lab-native", "blocked", [])
    check("FAILURE_PENDING", record(failure={"reason": "unknown"}), "running",
          "strategy-lab-native", "blocked", [])
    check("RUNNING_AUTO_RETIREMENT_BLOCKED",
          record(phase=scope["RUNNING_AUTO_RETIRING"]), "running",
          "strategy-lab-native", "blocked", [])
    check("PREPARED_BOUND", record(phase="prepared"), "running",
          "strategy-lab-native", "blocked", [])
    check("RESTORED_BOUND", record(phase="restored",
          previous={"id": ID, "page": "strategies"}), "running",
          "strategy-lab-native", "blocked", [])
    check("UNTRUSTED_ROOT", record(), "running", "strategy-lab-native",
          "blocked", [], root=Path("/foreign/root"))
    check("BOUND_COMMON_APPLY_STILL_BLOCKED", record(), "running",
          "common-apply", "blocked", [])
    check("BOUND_NO_ACTION_STILL_BLOCKED", record(), "running",
          None, "blocked", [])
    check("UNBOUND_HISTORICAL_LAB", record(bound=False), "running",
          "strategy-lab-native", "clear", [])
    check("NO_OWNER_COLD_LAB", None, "running", "strategy-lab-native",
          "clear", [])
    print("S13_BOUND_LAB_READONLY_GATE_SOURCE=PASS")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, SyntaxError) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2)
