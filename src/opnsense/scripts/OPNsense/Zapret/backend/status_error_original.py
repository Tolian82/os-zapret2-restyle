#!/usr/bin/env python3
"""Read qualified terminal failures from the original lifecycle owners."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from component_inventory import classify
from component_inventory_opnsense import _read_fixed, probe_engine

_CODES = {
    "restore-failed": ("RESTORE_FAILED",
                       "Original Apply rollback failed; operator review required"),
    "requires-review": ("APPLY_REQUIRES_REVIEW",
                        "Original Apply requires operator review"),
}


_SETUP_RELEASE_LIST_FAILURE = re.compile(
    rb"failed\ncause=release-list-unavailable\n(?:operation=([0-9a-f]{32})\n)?"
)
SETUP_STATUS = Path("/var/db/zapret2-restyle/setup.status")
SETUP_PID = Path("/var/run/zapret2-restyle/setup.pid")


def _setup_worker_absent() -> bool:
    # Treat any launcher PID file as potentially active. Status does not
    # inspect its contents, match a process or repair a stale file.
    try:
        SETUP_PID.lstat()
    except FileNotFoundError:
        return True
    return False


def _read_setup_failure(facts: dict) -> dict | None:
    if (facts["plugin"], facts["engine"], facts["manifest"], facts["runtime"]) != (
            "installed", "absent", "missing", "STOPPED"):
        return None
    if not _setup_worker_absent():
        return None
    try:
        before = SETUP_STATUS.lstat()
        record = _read_fixed(SETUP_STATUS, 128, 0)
    except FileNotFoundError:
        return None
    matched = _SETUP_RELEASE_LIST_FAILURE.fullmatch(record)
    if matched is None:
        return None
    if _read_fixed(SETUP_STATUS, 128, 0) != record:
        raise ValueError("RACING_ORIGINAL_SETUP_STATUS")
    after = SETUP_STATUS.lstat()
    if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError("RACING_ORIGINAL_SETUP_STATUS")
    if not _setup_worker_absent() or probe_engine() != "absent":
        return None
    return {
        "source": "original-setup-status",
        "action": "setup-install", "stage": "install",
        "code": "SETUP_RELEASE_LIST_UNAVAILABLE",
        "message": "Last recorded first install could not obtain the stable release list",
        "operation_id": matched[1].decode("ascii") if matched[1] is not None else None,
        "timestamp": None, "generation": None,
        "exit_status": None, "runtime_before": None, "runtime_after": None,
        "verification": "refused", "stderr_excerpt": None, "log_ref": None,
    }


def _event_log_ref(event: dict) -> str:
    """Logical identity of the validated current protected journal event.

    This is NOT a path, an archive locator, or a reference to the shared
    engine output file. The reference ceases to be current when the
    original writer retires/replaces the event. Call only after original
    record validation and unchanged readback; never hash private Config.
    """
    canonical = json.dumps(event, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True).encode("ascii")
    return ("original-shared-apply-journal:" + event["operation_id"] + ":" +
            hashlib.sha256(canonical).hexdigest())


def read_qualified_failure(report: dict, *, reader=None) -> dict | None:
    """Return exactly one original qualified failure; errors fail to unknown.

    report must be a complete genuine S04 model, not caller-supplied runtime
    labels. Recheck the original file before and after projection; a changing
    original journal may not be interpreted as the most recent stable event.
    """
    if type(report) is not dict or report != classify(report.get("components")):
        raise ValueError("S05B_UNTRUSTED_COMPONENT_EVIDENCE")
    facts = report["components"]
    # A pending/failed journal is already classified as stale+incomplete by
    # the S04 original reader. Foreign IPFW, a healthy RUNNING state and an
    # incomplete state with a DIFFERENT cause cannot authorize this diagnosis.
    pending = facts["runtime"] == "INCOMPLETE" and facts["manifest"] == "stale"
    stopped = facts["runtime"] == "STOPPED" and facts["manifest"] == "valid"
    if not (pending or stopped):
        return _read_setup_failure(facts)
    from shared_apply_operation import (SharedApplyOperation, _validate_record,
                                        restored_inert_owner, _failure_stderr_excerpt)
    if reader is None:
        reader = lambda: SharedApplyOperation(owner=0).read()
    first = reader()
    if first is None:
        return None
    stable = _validate_record(first)
    phase = stable["phase"]
    if stopped:
        if "saved_start_failure" in stable:
            # The original atomic RESTORED transition attested STOPPED.
            # The event belongs to the failed successor, not the old owner.
            if reader() != first:
                raise ValueError("S14_RACING_SAVED_START_DIAGNOSTIC")
            event = stable["saved_start_failure"]
            ipfw_refusal = event["code"] == "IPFW_ATTACH_FAILED"
            return {
                "source": "original-shared-apply-journal",
                "action": "start", "stage": "ipfw-attach" if ipfw_refusal else "engine-start",
                "code": event["code"],
                "message": ("Original IPFW rule add was rejected; previous runtime restored"
                            if ipfw_refusal else
                            "Original engine did not produce a verified live PID; previous runtime restored"
                            if event["cause"] == "no-live-pid" else
                            "Original engine lost verified readiness during startup; previous runtime restored"),
                "operation_id": event["operation_id"],
                "timestamp": event["observed_at"],
                "generation": None, "exit_status": None,
                "runtime_before": "STOPPED", "runtime_after": "STOPPED",
                "verification": "verified",
                "stderr_excerpt": _failure_stderr_excerpt(event["code"], event.get("stderr_code")),
                "log_ref": _event_log_ref(event),
            }
        if (phase != "committed" and not restored_inert_owner(stable)) or "failure" not in stable:
            return None
        if reader() != first:
            raise ValueError("S05B_RACING_ORIGINAL_EXIT_JOURNAL")
        event = stable["failure"]
        return {
            "source": "original-shared-apply-journal",
            "action": "runtime-failure", "stage": "engine-stop",
            "code": event["code"],
            "message": "Original supervisor observed engine exit after ready",
            "operation_id": event["operation_id"],
            "timestamp": event["observed_at"],
            "generation": None, "exit_status": None,
            "runtime_before": "RUNNING", "runtime_after": "STOPPED",
            "verification": "uncertain",
            "stderr_excerpt": None, "log_ref": _event_log_ref(event),
        }
    if phase in ("requires-review", "activating") and "failure" in stable:
        # The original launcher attested only a failed readiness check;
        # absence of a live PID cannot prove child exit or native exit rc.
        event = stable["failure"]
        if reader() != first:
            raise ValueError("S05B_RACING_ORIGINAL_EARLY_JOURNAL")
        ipfw_refusal = event["code"] == "IPFW_ATTACH_FAILED"
        return {
            "source": "original-shared-apply-journal",
            "action": "voice-apply" if stable["detail"]["page"] == "voice" else "apply",
            "stage": "ipfw-attach" if ipfw_refusal else "engine-start",
            "code": event["code"],
            "message": ("Original IPFW rule add was rejected; previous runtime restored"
                        if ipfw_refusal else
                        "Original engine did not produce a verified live PID"
                        if event["cause"] == "no-live-pid" else
                        "Original engine lost verified readiness during startup"),
            "operation_id": event["operation_id"],
            "timestamp": event["observed_at"],
            "generation": None, "exit_status": None,
            "runtime_before": None, "runtime_after": "INCOMPLETE",
            "verification": "uncertain",
            "stderr_excerpt": _failure_stderr_excerpt(event["code"], event.get("stderr_code")),
            "log_ref": _event_log_ref(event),
        }
    if phase not in _CODES:
        return None
    if reader() != first:
        raise ValueError("S05B_RACING_ORIGINAL_APPLY_JOURNAL")
    # _validate_record has already established exact schema, safe op ID and
    # page; neither candidate SHA nor raw changed_fields enter public Status.
    code, message = _CODES[phase]
    return {
        "source": "original-shared-apply-journal",
        "action": "voice-apply" if stable["detail"]["page"] == "voice" else "apply",
        "stage": "apply",
        "code": code,
        "message": message,
        "operation_id": stable["detail"]["id"],
        "timestamp": None,  # original journal has NO event timestamp
        "generation": None,  # candidate hash is NOT a verified live generation
        "exit_status": None,  # original journal stores NO native process exit rc
        "runtime_before": None,
        "runtime_after": "INCOMPLETE",
        "verification": "uncertain",
        "stderr_excerpt": None,
        "log_ref": None,
    }


def saved_start_failure_payload(record: dict, operation: str, stage: str,
                                activation_rc: int, cause: str) -> dict:
    """Project only a matching, already terminal original saved Start event."""
    from shared_apply_operation import _validate_record, _failure_stderr_excerpt
    stable = _validate_record(record)
    event = stable.get("saved_start_failure")
    if (type(operation) is not str or re.fullmatch(r"[a-f0-9]{32}", operation) is None or
            type(activation_rc) is not int or type(event) is not dict or
            event["operation_id"] != operation or event["cause"] != cause or
            not ((stage == "D16" and activation_rc in (1, 70) and
                  event["code"] == "ENGINE_START_UNVERIFIED") or
                 (stage == "D17" and activation_rc == 1 and
                  event["code"] == "IPFW_ATTACH_FAILED"))):
        raise ValueError("S14_SAVED_START_DIAGNOSTIC_MISMATCH")
    return {"result": "saved-start-restored-failure", "id": operation,
            "stage": stage, "activation_exit_status": activation_rc, "cause": cause,
            "stderr_excerpt": _failure_stderr_excerpt(event["code"], event.get("stderr_code")),
            "log_ref": _event_log_ref(event)}


def verify_saved_start_failure_reply(raw: bytes, operation: str, *, reader) -> str:
    """Exact canonical PHP reply must agree with the same original WAL event."""
    if type(raw) is not bytes or not 0 < len(raw) <= 1024:
        raise ValueError("S14_SAVED_START_REPLY_SIZE")
    reply = json.loads(raw.decode("ascii"))
    if type(reply) is not dict:
        raise ValueError("S14_SAVED_START_REPLY_SHAPE")
    first = reader()
    payload = saved_start_failure_payload(first, operation, reply["stage"],
                                          reply["activation_exit_status"], reply["cause"])
    code, marker = {
        "no-live-pid": ("ENGINE_START_NO_LIVE_PID", "engine-start-no-live-pid"),
        "stability-unverified": ("ENGINE_START_STABILITY_UNVERIFIED", "engine-start-stability-unverified"),
        "rule-add-rejected": ("IPFW_ATTACH_FAILED", "ipfw-attach-failed"),
    }[payload["cause"]]
    expected = {**payload, "lifecycle_result": {
        "schema": 1, "action": "start", "operation_id": operation,
        "code": code, "stage": payload["stage"], "exit_status": 70,
        "runtime_before": "STOPPED", "runtime_after": "STOPPED",
        "active_generation": None, "verification": "verified",
        "stderr_excerpt": payload["stderr_excerpt"], "log_ref": payload["log_ref"],
    }}
    if (raw != json.dumps(expected, separators=(",", ":"), ensure_ascii=True).encode("ascii") or
            reader() != first):
        raise ValueError("S14_SAVED_START_REPLY_MISMATCH")
    return marker


def saved_start_apply_failure_payload(raw: bytes, operation: str, *, reader) -> dict:
    """Project a verified linked saved Start into its Strategies Apply request."""
    verify_saved_start_failure_reply(raw, operation, reader=reader)
    terminal = json.loads(raw.decode("ascii"))["lifecycle_result"]
    return {**terminal, "action": "apply"}


def ordinary_apply_failure_payload(operation: str, page: str, cause: str, *, reader) -> dict:
    """Project this FD9 request's original failure, never a later Status error."""
    from shared_apply_operation import _validate_record, _failure_stderr_excerpt
    cases = {
        "no-live-pid": ("D16", "ENGINE_START_UNVERIFIED", "ENGINE_START_NO_LIVE_PID"),
        "stability-unverified": ("D16", "ENGINE_START_UNVERIFIED", "ENGINE_START_STABILITY_UNVERIFIED"),
        "rule-add-rejected": ("D17", "IPFW_ATTACH_FAILED", "IPFW_ATTACH_FAILED"),
    }
    if (type(operation) is not str or re.fullmatch(r"[a-f0-9]{32}", operation) is None or
            page not in ("strategies", "voice") or cause not in cases):
        raise ValueError("S14_APPLY_FAILURE_INPUT")
    stage, event_code, code = cases[cause]
    first = reader()
    record = _validate_record(first)
    event = record.get("failure")
    if (record["phase"] not in ("requires-review", "activating") or "found" in record or
            record["detail"]["id"] != operation or record["detail"]["page"] != page or
            type(event) is not dict or event["operation_id"] != operation or
            event["code"] != event_code or event["cause"] != cause or reader() != first):
        raise ValueError("S14_APPLY_FAILURE_MISMATCH")
    # The command refuses with rc70; the child wait status is unknown.
    # A qualified D17 cause does not resolve the entire Apply transaction.
    return {"schema": 1, "action": "voice-apply" if page == "voice" else "apply",
            "operation_id": operation, "code": code, "stage": stage, "exit_status": 70,
            "runtime_before": "UNKNOWN", "runtime_after": "UNKNOWN", "active_generation": None,
            "verification": "uncertain", "stderr_excerpt": _failure_stderr_excerpt(event_code, event.get("stderr_code")),
            "log_ref": _event_log_ref(event)}


def _main_saved_start_receipt(argv: list[str]) -> int:
    import sys
    if len(argv) == 4 and argv[0] == "ordinary-apply-failure":
        try:
            from voice_ipfw_adapter import require_lifecycle_lock
            from shared_apply_operation import SharedApplyOperation
            require_lifecycle_lock()
            payload = ordinary_apply_failure_payload(*argv[1:], reader=SharedApplyOperation(owner=0).read)
            print("zapret-api-apply-diagnostic-v1=" + json.dumps(payload, separators=(",", ":"), ensure_ascii=True))
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
            return 69
        return 0
    if len(argv) != 2 or argv[0] not in ("verify-saved-start-receipt", "project-saved-start-apply-receipt"):
        return 64
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        from shared_apply_operation import SharedApplyOperation
        require_lifecycle_lock()
        raw = sys.stdin.buffer.read(1025)
        reader = SharedApplyOperation(owner=0).read
        if argv[0] == "project-saved-start-apply-receipt":
            payload = saved_start_apply_failure_payload(raw, argv[1], reader=reader)
            print("zapret-api-apply-diagnostic-v1=" + json.dumps(payload, separators=(",", ":"), ensure_ascii=True))
        else:
            print(verify_saved_start_failure_reply(raw, argv[1], reader=reader))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        return 69
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(_main_saved_start_receipt(sys.argv[1:]))
