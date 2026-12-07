#!/usr/bin/env python3
"""S11-C: typed, non-authorizing command result projection.

Only read-only Status and Reload --check have qualified producers here.
Mutating Start/Stop/Restart are deliberately fenced until the SAME original
FD9 dispatcher supplies a bound before/after transition and physical proof.
Never synthesize PID, generation, error text, operation id or engine activity.
"""
from __future__ import annotations

import re

from component_inventory import classify, ComponentModelError

SCHEMA = 1
FIELDS = frozenset((
    "schema", "action", "operation_id", "code", "stage", "exit_status",
    "runtime_before", "runtime_after", "active_generation", "verification",
    "stderr_excerpt", "log_ref",
))
STATES = frozenset((
    "RUNNING", "STOPPED", "INCOMPLETE", "FOREIGN_OR_UNVERIFIED", "UNKNOWN",
))
STATUS_CODES = frozenset((
    "FOREIGN_OWNER", "RUNTIME_INCOMPLETE", "PLUGIN_NOT_INSTALLED",
    "PLUGIN_UNVERIFIED", "ENGINE_NOT_INSTALLED", "ENGINE_INVALID",
    "ENGINE_UNVERIFIED", "CONFIG_UNINITIALIZED", "CONFIG_INVALID",
    "CONFIG_UNVERIFIED", "MANIFEST_UNAVAILABLE", "MANIFEST_STALE",
    "MANIFEST_INVALID", "MANIFEST_UNVERIFIED", "RUNTIME_UNVERIFIED",
    "RUNNING_REQUIRES_ORIGINAL_OWNER_ATTESTATION",
    "COMPONENTS_PRESENT_REQUIRES_PREFLIGHT", "STATUS_UNAVAILABLE",
))
RELOAD_CODES = frozenset((
    "NOT_RUNNING", "RELOAD_NOT_SUPPORTED", "RELOAD_CHECK_UNAVAILABLE",
    "RELOAD_SAFE", "RESTART_REQUIRED",
))


class LifecycleResultRefused(ValueError):
    """A requested result is not proved by its claimed producer."""


def _readonly_result(action: str, code: str, stage: str, exit_status: int,
                     state: str, verification: str) -> dict:
    """Single 12-field schema (the 11 named fields plus schema itself).

    The same runtime value in before/after is ONE read-only observation,
    not proof that a mutating lifecycle action preserved the state.
    """
    if (action, stage) not in (("status", "observe"), ("reload", "preflight")):
        raise LifecycleResultRefused("READONLY_ACTION_STAGE_UNQUALIFIED")
    if type(state) is not str or state not in STATES or (
        type(exit_status) is not int or exit_status not in (0, 1, 2)
    ):
        raise LifecycleResultRefused("READONLY_STATE_OR_EXIT_UNQUALIFIED")
    if type(code) is not str or code not in (
        STATUS_CODES if action == "status" else RELOAD_CODES
    ):
        raise LifecycleResultRefused("READONLY_CAUSE_UNQUALIFIED")
    if verification not in ("verified", "uncertain", "refused"):
        raise LifecycleResultRefused("READONLY_VERIFICATION_UNQUALIFIED")
    if action == "status":
        expected_rc = 0 if state == "RUNNING" else 1 if state == "STOPPED" else 2
        expected_verification = (
            "verified" if state in ("RUNNING", "STOPPED") else "uncertain")
        if exit_status != expected_rc or verification != expected_verification:
            raise LifecycleResultRefused("STATUS_RESULT_INCONSISTENT")
    else:
        # Positive preflight is only an observation, never a delivered request.
        if code in ("RELOAD_SAFE", "RESTART_REQUIRED"):
            if (state, exit_status, verification) != ("RUNNING", 0 if code == "RELOAD_SAFE" else 2, "verified"):
                raise LifecycleResultRefused("RELOAD_RESULT_NOT_A_PHYSICAL_RECEIPT")
        elif (verification != "refused" or
                (state == "STOPPED") != (code == "NOT_RUNNING") or
                exit_status != (1 if code == "NOT_RUNNING" else 2) or
                (state != "RUNNING" and code == "RELOAD_NOT_SUPPORTED")):
            raise LifecycleResultRefused("RELOAD_RESULT_NOT_A_PHYSICAL_RECEIPT")
    result = {
        "schema": SCHEMA, "action": action, "operation_id": None,
        "code": code, "stage": stage, "exit_status": exit_status,
        "runtime_before": state, "runtime_after": state,
        "active_generation": None, "verification": verification,
        "stderr_excerpt": None, "log_ref": None,
    }
    if set(result) != FIELDS:
        raise LifecycleResultRefused("RESULT_FIELDS_INCOMPLETE")
    return result


def project_status(report: dict) -> dict:
    """The original S04/S05 read-only Status result; no new probe or FD9."""
    if (type(report) is not dict or report.get("schema") != 1 or
            type(report.get("schema")) is not int or
            report.get("authorization") != "NONE" or
            report.get("physical_transition_allowed") is not False or
            type(report.get("code")) is not str or
            report.get("code") not in STATUS_CODES):
        raise LifecycleResultRefused("STATUS_ORIGINAL_PROJECTION_UNQUALIFIED")
    # Refuse a forged classification. The original Status producer already
    # rechecks S04; this second pure check binds the additive result to it.
    if report["code"] == "STATUS_UNAVAILABLE":
        if report.get("runtime_state") != "UNKNOWN":
            raise LifecycleResultRefused("STATUS_UNAVAILABLE_STATE_MISMATCH")
    else:
        try:
            original = classify(report["components"])
        except (ComponentModelError, KeyError, TypeError):
            raise LifecycleResultRefused("STATUS_COMPONENTS_UNQUALIFIED") from None
        if (original["classification"] != report["code"] or
                original["components"]["runtime"] != report.get("runtime_state")):
            raise LifecycleResultRefused("STATUS_COMPONENTS_CODE_MISMATCH")
    state, rc, verification = (
        report.get("runtime_state"), report.get("status_exit_code"),
        report.get("verification"))
    return _readonly_result("status", report["code"], "observe", rc,
                            state, verification)


def project_reload_check(report: dict) -> dict:
    """Preflight only: never claim a requested/delivered/verified Reload."""
    if (type(report) is not dict or report.get("schema") != 1 or
            type(report.get("schema")) is not int or
            report.get("action") != "reload-check" or
            report.get("authorization") != "NONE" or
            report.get("physical_transition_allowed") is not False or
            type(report.get("decision")) is not str or
            report.get("decision") not in ("NOT_RUNNING", "REFUSE", "RELOAD_SAFE", "RESTART_REQUIRED") or
            type(report.get("code")) is not str):
        raise LifecycleResultRefused("RELOAD_CHECK_UNQUALIFIED")
    code, state = report.get("code"), report.get("runtime_state")
    if report["decision"] in ("RELOAD_SAFE", "RESTART_REQUIRED"):
        generation = report.get("active_generation")
        reasons = (("committed-reread-eligible", "candidate-reload-eligible") if code == "RELOAD_SAFE"
                   else ("candidate-restart-required",))
        if (code != report["decision"] or state != "RUNNING" or
                report.get("reason") not in reasons or
                report.get("semantic_diff_verified") is not True or
                report.get("runtime_verification") != "verified" or
                report.get("verification") != "verified" or
                type(generation) is not str or not re.fullmatch(r"[0-9a-f]{32}", generation)):
            raise LifecycleResultRefused("RELOAD_CHECK_UNQUALIFIED")
        result = _readonly_result("reload", code, "preflight", 0 if code == "RELOAD_SAFE" else 2, state, "verified")
        result["active_generation"] = generation
        return result
    if (report.get("semantic_diff_verified") is not False or
            report.get("active_generation") is not None or code in ("RELOAD_SAFE", "RESTART_REQUIRED") or
            (code == "NOT_RUNNING") != (report["decision"] == "NOT_RUNNING")):
        raise LifecycleResultRefused("RELOAD_DECISION_CODE_MISMATCH")
    expected_source_verification = (
        "verified" if state == "STOPPED" else "refused")
    if (report.get("verification") != expected_source_verification or
            report.get("runtime_verification") !=
                ("verified" if state in ("RUNNING", "STOPPED") else "uncertain")):
        raise LifecycleResultRefused("RELOAD_ORIGINAL_OBSERVATION_CHANGED")
    return _readonly_result("reload", code, "preflight",
                            1 if code == "NOT_RUNNING" else 2,
                            state, "refused")


RELOAD_REFUSAL_STAGES = frozenset((
    'preflight', 'owner', 'config', 'engine', 'release', 'wan',
    'firewall', 'runtime', 'epoch',
))


def project_reload_request(code: str, *, generation: str | None = None,
                           refusal_stage: str | None = None) -> dict:
    """Internal projection of the explicit original-FD9 signal producer.

    This is not a signal permit and must not be used by read-only preflight.
    No new operation ID is invented: the existing generation is not a new WAL.
    """
    cases = {
        'NOT_RUNNING': ('preflight', 1, 'STOPPED', 'STOPPED', 'refused'),
        'RELOAD_REFUSED': ('preflight', 69, 'UNKNOWN', 'UNKNOWN', 'refused'),
        'RELOAD_REQUESTED': ('signal', 0, 'RUNNING', 'RUNNING', 'requested'),
        'RELOAD_FAILED': ('signal', 70, 'RUNNING', 'RUNNING', 'refused'),
        'RELOAD_UNCERTAIN': ('signal', 70, 'RUNNING', 'UNKNOWN', 'uncertain'),
    }
    if type(code) is not str or code not in cases:
        raise LifecycleResultRefused('RELOAD_REQUEST_RESULT_UNQUALIFIED')
    if code in ('RELOAD_REQUESTED', 'RELOAD_FAILED'):
        if type(generation) is not str or not re.fullmatch(r'[0-9a-f]{32}', generation):
            raise LifecycleResultRefused('RELOAD_REQUEST_GENERATION_UNQUALIFIED')
    elif generation is not None:
        raise LifecycleResultRefused('RELOAD_REQUEST_GENERATION_UNVERIFIED')
    stage, rc, before, after, verification = cases[code]
    if refusal_stage is not None:
        if (code != 'RELOAD_REFUSED' or type(refusal_stage) is not str or
                refusal_stage not in RELOAD_REFUSAL_STAGES):
            raise LifecycleResultRefused('RELOAD_REQUEST_STAGE_UNQUALIFIED')
        stage = refusal_stage
    return {'schema': SCHEMA, 'action': 'reload', 'operation_id': None,
            'code': code, 'stage': stage, 'exit_status': rc,
            'runtime_before': before, 'runtime_after': after,
            'active_generation': generation, 'verification': verification,
            'stderr_excerpt': None, 'log_ref': None}
