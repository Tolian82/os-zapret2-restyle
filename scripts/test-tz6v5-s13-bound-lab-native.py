#!/usr/bin/env python3
"""S13 genuine bound Auto Lab restoration in existing disposable schema3 VM.

Observe exact RUNNING bound Strategies Auto, authenticated Standard Lab and
Stage90/99; refuse any failed restoration without retry, fake service or
manual repair. No owner appliance; only the existing qualified native job.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from contextlib import ExitStack
import tempfile

HERE = Path(__file__).resolve().parent
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
PID = Path("/var/run/dvtws2.pid")
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")
CONFIG = Path("/conf/config.xml")
GEN = re.compile(r"[0-9a-f]{32}\Z")
JOB = re.compile(r"job\.[A-Za-z0-9]{4,40}\Z")
HASH = re.compile(r"[a-f0-9]{64}\Z")
LAB_JOBS = Path("/var/run/zapret2-restyle/strategy-lab/jobs")


class Refused(RuntimeError):
    pass


def need(ok, label):
    if not ok:
        raise Refused("S13_NATIVE_BOUND_LAB_" + label)


def load(filename):
    path = HERE / filename
    spec = importlib.util.spec_from_file_location(
        "s13_" + filename.replace("-", "_").replace(".", "_"), path)
    need(spec is not None and spec.loader is not None,
         "ORIGINAL_NATIVE_HELPER_MISSING")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def native_preflight():
    need(sys.platform.startswith("freebsd") and os.geteuid() == 0 and
         os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1" and
         os.environ.get("ZAPRET2_TZ6V4_SCHEMA3_NATIVE_TRIAL") == "1" and
         os.environ.get("ZAPRET2_STAGE2_REAL_CLEAN_INSTALL") == "1" and
         re.fullmatch(r"[a-f0-9]{40}",
                      os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")) is not None,
         "DISPOSABLE_OPNSENSE_ONLY")



def classify_restore_log(data):
    """Only source-owned fixed codes, never arbitrary log text."""
    stages = (b"owner", b"config", b"engine", b"release", b"wan", b"firewall", b"runtime", b"epoch")
    bind = (b"build-command", b"build-receipt", b"sealed-build-scope", b"original-wal", b"prepared-receipt", b"native-s10-source", b"original-fd3-fd4", b"original-locked-receipt")
    lines = set(data.splitlines())
    return {
        "cleanup_evidence": sorted({m[1].decode("ascii") for line in lines if (m := re.fullmatch(rb"S13_LAB_CLEANUP_EVIDENCE=(unknown|(?:absent|present|unknown):(?:absent|present|unknown):(?:absent|present|unknown))", line))}),
        "before_rc": sorted({int(m[1]) for line in lines if (m := re.fullmatch(rb"S13_LAB_RESTORE_BEFORE_RC=([0-9]{1,3})", line)) and int(m[1]) <= 255}),
        "start_wrapper_rc": sorted({int(m[1]) for line in lines if (m := re.fullmatch(rb"S13_LAB_RESTORE_START_RC=([0-9]{1,3})", line)) and int(m[1]) <= 255}),
        "after_rc": sorted({int(m[1]) for line in lines if (m := re.fullmatch(rb"S13_LAB_RESTORE_AFTER_RC=([0-9]{1,3})", line)) and int(m[1]) <= 255}),
        "preflight_stages": [s.decode("ascii") for s in stages if b"ERROR: shared Apply operation cannot advance: bound-start-preflight:" + s in lines],
        "epoch_refusal_points": [s.decode("ascii") for s in (
            b"unclassified", b"partial-owner", b"state", b"running-owner",
            b"restored-owner", b"stopped-owner", b"retired-ready", b"epoch-identity",
            b"force-state", b"inert-producer") if b"S11_EPOCH_REFUSAL_POINT=" + s in lines],
        "retire_native_failures": [s.decode("ascii") for s in (
            b"child-refused", b"child-timeout", b"child-unavailable")
            if b"S11_RETIRE_NATIVE_FAILURE=" + s in lines],
        "retire_fd_refusals": [s for s in ("fd-open", "fd-inode-pre", "fd-group", "fd-owner-pre", "fd-owner-post", "fd-census-rc", "fd-census-stderr", "fd-census-size", "fd-census-empty", "fd-census-header", "fd-census-row", "fd-census-identity", "fd-inode-post", "fd-path-post", "fd-timeout", "fd-exception", "fd-busy")
            if ("S11_RETIRE_FD_REFUSAL=" + s).encode("ascii") in lines],
        "retire_native_guards": [s.decode("ascii") for s in (
            b"fd-unknown", b"fd-busy", b"fd-not-drained", b"source-changed",
            b"owner-refused", b"receipt-refused", b"retirement-refused", b"minute-refused")
            if b"S11_RETIRE_NATIVE_GUARD=" + s in lines],
        "bind_refusals": [s.decode("ascii") for s in bind if b"S11_SAVED_BIND_REFUSED=" + s in lines],
        "bind_source_reasons": sorted({m[1].decode("ascii") for line in lines if
            (m := re.fullmatch(rb"S11_SAVED_BIND_SOURCE_REASON=([A-Z0-9_]{1,64})", line))}),
        "physical_causes": [s.decode("ascii") for s in (b"engine-start-no-live-pid", b"engine-start-stability-unverified", b"ipfw-attach-failed") if b"ERROR: " + s in lines],
        "durable_complete_refusals": sorted({m[1].decode("ascii") for line in lines if
            (m := re.fullmatch(rb"S13_LAB_DURABLE_COMPLETE_REFUSED=([a-z][a-z0-9-]{0,80})", line))}),
    }


def native_ipfw_readonly_diagnostic(runner=subprocess.run):
    """Bounded, read-only guest census metadata; never disclose actual rules."""
    kwargs = dict(capture_output=True, text=True, encoding="utf-8",
                  errors="strict", timeout=5, check=False,
                  env={**os.environ, "LC_ALL": "C"})
    def bounded_rc(rc):
        return rc if type(rc) is int and 0 <= rc <= 255 else -1
    try:
        report = runner(["/sbin/ipfw", "-q", "list"], **kwargs)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return {"query": "unavailable"}
    if type(report.stdout) is not str or type(report.stderr) is not str:
        return {"query": "invalid-output"}
    if len(report.stdout) + len(report.stderr) > 2 * 1024 * 1024:
        return {"query": "oversized"}
    numbers = []
    malformed = 0
    for line in report.stdout.splitlines():
        match = re.fullmatch(r"\s*([0-9]{1,5})\s+\S.*", line)
        if match is None:
            malformed += 1
        else:
            numbers.append(int(match[1]))
    diagnostic = {
        "query": "success" if report.returncode == 0 else "nonzero",
        "returncode": bounded_rc(report.returncode),
        "stdout_empty": not bool(report.stdout.strip()),
        "stderr_empty": not bool(report.stderr.strip()),
        "protocol_unavailable": report.stderr.strip() ==
            "ipfw: retrieving config failed: Protocol not available",
        "lines": len(report.stdout.splitlines()),
        "malformed": malformed,
        "terminal_count": numbers.count(65535),
        "terminal_last": bool(numbers) and numbers[-1] == 65535,
    }
    modules = {}
    for name in ("ipfw", "ipdivert"):
        try:
            probe = runner(["/sbin/kldstat", "-q", "-m", name], **kwargs)
            modules[name] = {
                "returncode": bounded_rc(probe.returncode),
                "stdout_empty": type(probe.stdout) is str and not bool(probe.stdout.strip()),
                "stderr_empty": type(probe.stderr) is str and not bool(probe.stderr.strip()),
            }
        except (OSError, UnicodeError, subprocess.SubprocessError):
            modules[name] = {"query": "unavailable"}
    diagnostic["modules"] = modules
    return diagnostic


def read_restore_diagnostic(job):
    # Read-only existing daemon log in the disposable guest. Never emit its
    # bytes, paths, arguments or unknown errors; no second service action.
    result = {"log_available": False, **classify_restore_log(b"")}
    if not isinstance(job, str) or JOB.fullmatch(job) is None:
        return result
    try:
        folder = Path("/var/log/zapret2/strategy-lab")
        for parent in (folder.parent, folder):
            meta = parent.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != 0:
                return result
        fd = os.open(folder / (job + ".log"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_nlink != 1:
                return result
            offset = max(0, meta.st_size - 65536)
            stream.seek(offset)
            data = stream.read(65536)
        if offset:
            data = data.partition(b"\n")[2]
        return {"log_available": True, **classify_restore_log(data)}
    except OSError:
        return result


def restore_diagnostic_self_test():
    sample = b"""S13_LAB_RESTORE_BEFORE_RC=1
S13_LAB_CLEANUP_EVIDENCE=absent:absent:absent
S13_LAB_CLEANUP_EVIDENCE=private.example
S13_LAB_RESTORE_START_RC=69
ERROR: shared Apply operation cannot advance: bound-start-preflight:epoch
S11_SAVED_BIND_REFUSED=original-fd3-fd4
S11_EPOCH_REFUSAL_POINT=retired-ready
S11_EPOCH_REFUSAL_POINT=/private/config.xml
S11_RETIRE_NATIVE_FAILURE=child-refused
S11_RETIRE_NATIVE_FAILURE=private.example
S11_RETIRE_NATIVE_GUARD=fd-unknown
S11_RETIRE_NATIVE_GUARD=fd-busy extra-secret
S11_RETIRE_FD_REFUSAL=fd-census-stderr
S11_RETIRE_FD_REFUSAL=private.example
S11_SAVED_BIND_SOURCE_REASON=ORIGINAL_INPUT_CHANGED_DURING_CHECK
S11_SAVED_BIND_SOURCE_REASON=/private/config.xml
S11_SAVED_BIND_SOURCE_REASON=PRIVATE.example
ERROR: engine-start-no-live-pid
S13_LAB_RESTORE_START_RC=999
S11_SAVED_BIND_REFUSED=private.example
S13_LAB_DURABLE_COMPLETE_REFUSED=completion-readback
S13_LAB_DURABLE_COMPLETE_REFUSED=/private/config.xml
ERROR: shared Apply operation cannot advance: bound-start-preflight:private.example
"""
    report = classify_restore_log(sample)
    need(report == {"cleanup_evidence": ["absent:absent:absent"], "before_rc": [1], "start_wrapper_rc": [69], "after_rc": [],
                    "preflight_stages": ["epoch"], "epoch_refusal_points": ["retired-ready"],
                    "retire_native_failures": ["child-refused"], "retire_native_guards": ["fd-unknown"],
                    "retire_fd_refusals": ["fd-census-stderr"],
                    "bind_refusals": ["original-fd3-fd4"],
                    "bind_source_reasons": ["ORIGINAL_INPUT_CHANGED_DURING_CHECK"],
                    "physical_causes": ["engine-start-no-live-pid"],
                    "durable_complete_refusals": ["completion-readback"]},
         "RESTORE_DIAGNOSTIC_CLASSIFIER_INVALID")
    def mock_ipfw(argv, **kw):
        if argv[:2] == ["/sbin/ipfw", "-q"]:
            return subprocess.CompletedProcess(argv, 0, "65535 allow ip from any to any\\n", "")
        return subprocess.CompletedProcess(argv, 1, "", "")
    ipfw_report = native_ipfw_readonly_diagnostic(mock_ipfw)
    need(ipfw_report["query"] == "success" and
         ipfw_report["terminal_count"] == 1 and ipfw_report["terminal_last"] and
         ipfw_report["malformed"] == 0 and
         ipfw_report["modules"]["ipfw"]["returncode"] == 1,
         "IPFW_DIAGNOSTIC_SELF_TEST")
    need("allow ip" not in json.dumps(ipfw_report), "IPFW_DIAGNOSTIC_UNREDACTED")
    need("private.example" not in json.dumps(report) and
         not any(classify_restore_log(b"").values()) and
         read_restore_diagnostic("../invalid")["log_available"] is False,
         "RESTORE_DIAGNOSTIC_UNTRUSTED_INPUT")


def semantic_diagnostic(initial, final):
    """Expose comparison predicates, never the evidence values themselves."""
    def as_dict(value):
        return value if type(value) is dict else {}

    def equal_field(a, b, field):
        return (field in a and field in b and a[field] is not None and
                type(a[field]) is type(b[field]) and a[field] == b[field])

    def qualified(value, pattern):
        return type(value) is str and pattern.fullmatch(value) is not None

    a, b = as_dict(initial), as_dict(final)
    x, y = as_dict(a.get("bound_auto")), as_dict(b.get("bound_auto"))
    return {
        "initial_snapshot_readable": type(initial) is dict,
        "final_snapshot_readable": type(final) is dict,
        "initial_snapshot_running": a.get("state") == "RUNNING",
        "final_snapshot_running": b.get("state") == "RUNNING",
        "initial_bound_auto_present": bool(x),
        "final_bound_auto_present": bool(y),
        "initial_owner_valid": qualified(x.get("owner_id"), GEN),
        "final_owner_valid": qualified(y.get("owner_id"), GEN),
        "owner_changed": qualified(x.get("owner_id"), GEN) and
                         qualified(y.get("owner_id"), GEN) and
                         x["owner_id"] != y["owner_id"],
        "direct_predecessor": qualified(x.get("owner_id"), GEN) and
                              y.get("previous_id") == x["owner_id"],
        "same_raw_args": equal_field(a, b, "runtime_args_hash"),
        "same_effective_config": equal_field(a, b, "effective_config_hash"),
        "same_normal_firewall": equal_field(a, b, "normal_firewall_hash"),
        **{"same_" + key: qualified(x.get(key), HASH) and
           equal_field(x, y, key) for key in (
               "candidate_sha256", "canonical_args_sha256",
               "original_args_sha256", "learning_roles_sha256")},
        "same_learning_count": type(x.get("learning_count")) is int and
                               1 <= x["learning_count"] <= 64 and
                               equal_field(x, y, "learning_count"),
    }


def read_lab_snapshot(job, filename):
    """Read only the existing disposable-guest job evidence; never log bytes."""
    if not isinstance(job, str) or JOB.fullmatch(job) is None or filename not in (
            "lifecycle-snapshot.json", "lifecycle-final.json", "timing-telemetry.json", "status.json"):
        return None
    try:
        directory = LAB_JOBS / job
        for parent in (LAB_JOBS, directory):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0:
                return None
        fd = os.open(directory / filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or
                    not 1 <= info.st_size <= 65536):
                return None
            data = stream.read(65537)
        if len(data) != info.st_size:
            return None
        value = json.loads(data)
        return value if type(value) is dict else None
    except (OSError, ValueError, UnicodeError):
        return None


def stage20_diagnostic(terminal, telemetry):
    """Classify existing Stage20 receipt and timing; never emit message text."""
    stages = terminal.get("stages") if type(terminal) is dict else None
    rows = [r for r in stages if type(r) is dict and r.get("number") == "20"] if type(stages) is list else []
    wrapper_rc = status_rc = None
    if len(rows) == 1 and rows[0].get("status") == "FAIL":
        message = rows[0].get("message")
        if type(message) is str and len(message) <= 220:
            for key, suffixes in (
                ("stop-wrapper-rc", (
                    "original Stop command wrapper failed; STOPPED not confirmed.",
                    "команда Stop завершилась отказом; STOPPED не подтверждено.")),
                ("status-check-rc", (
                    "the service was not verified STOPPED.",
                    "остановленное состояние службы не подтверждено.")),
            ):
                match = re.fullmatch(r"FAIL — " + key + r"=([0-9]{1,3}): (.+)", message)
                if match and int(match[1]) <= 255 and match[2] in suffixes:
                    if key == "stop-wrapper-rc":
                        wrapper_rc = int(match[1])
                    else:
                        status_rc = int(match[1])
    duration = outcome = None
    if type(telemetry) is dict and type(telemetry.get("schema")) is int and telemetry["schema"] == 1:
        events = telemetry.get("events")
        if type(events) is list:
            found = [x for x in events if type(x) is dict and x.get("phase") == "stage_adapter"
                     and x.get("stage") == "20"]
            if len(found) == 1:
                event = found[0]
                details = event.get("details")
                ms = event.get("duration_ms")
                if (type(details) is dict and details.get("action") == "20"
                        and type(ms) is int and 0 <= ms <= 3600000
                        and event.get("outcome") in ("pass", "error", "timeout", "cancel")):
                    duration, outcome = ms, event["outcome"]
    return {"stop_wrapper_rc": wrapper_rc, "status_check_rc": status_rc,
            "adapter_duration_ms": duration, "adapter_outcome": outcome}


def stopped_epoch_diagnostic(previous_id):
    """One original read-only Start preflight, not a Start or recovery."""
    native_preflight()
    need(type(previous_id) is str and GEN.fullmatch(previous_id) is not None,
         "EPOCH_DIAGNOSTIC_UNTRUSTED_OWNER")
    try:
        result = subprocess.run(
            ["/bin/sh", "-c",
             'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
             "s13-stopped-epoch-readback",
             str(SERVICE.with_name("python_runtime.sh")),
             str(SERVICE.parent / "backend/shared_apply_operation.py"),
             "native-gate", "common-bound-start", previous_id, "strategies"],
            capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return {"readback": "unavailable", "rc": None, "epoch_codes": []}
    codes = []
    for line in result.stderr.splitlines():
        match = re.fullmatch(r"S11_EPOCH_DIAGNOSTIC=([0-2]):([A-Za-z][A-Za-z0-9_]{0,49}):([A-Za-z0-9_]{1,80})", line)
        if match:
            codes.append([int(match[1]), match[2], match[3]])
    return {"readback": "stopped" if result.returncode == 0 and
            result.stdout.splitlines() == ["bound-start=stopped"] else "refused",
            "rc": result.returncode, "epoch_codes": sorted(codes)[:3]}


def stage20_diagnostic_self_test():
    sample = {"stages": [{"number": "20", "status": "FAIL",
        "message": "FAIL — stop-wrapper-rc=124: original Stop command wrapper failed; STOPPED not confirmed."}]}
    telemetry = {"schema": 1, "events": [{"phase": "stage_adapter", "stage": "20",
        "details": {"action": "20"}, "duration_ms": 10105, "outcome": "error"}]}
    assert stage20_diagnostic(sample, telemetry) == {
        "stop_wrapper_rc": 124, "status_check_rc": None,
        "adapter_duration_ms": 10105, "adapter_outcome": "error"}
    sample["stages"][0]["message"] = "FAIL — status-check-rc=2: остановленное состояние службы не подтверждено."
    assert stage20_diagnostic(sample, telemetry)["status_check_rc"] == 2
    sample["stages"][0]["message"] = "FAIL — stop-wrapper-rc=124: private.example"
    telemetry["events"].append(telemetry["events"][0])
    assert all(value is None for value in stage20_diagnostic(sample, telemetry).values())


def semantic_diagnostic_self_test():
    secret = "private.example"
    x = {"owner_id": "a" * 32, "candidate_sha256": "c" * 64,
         "canonical_args_sha256": "d" * 64, "original_args_sha256": "e" * 64,
         "learning_roles_sha256": "f" * 64, "learning_count": 2}
    a = {"state": "RUNNING", "runtime_args_hash": "old",
         "effective_config_hash": "cfg", "normal_firewall_hash": "fw",
         "bound_auto": x, "private": secret}
    b = {**a, "runtime_args_hash": "new", "bound_auto": {
        **x, "owner_id": "b" * 32, "previous_id": x["owner_id"]}}
    result = semantic_diagnostic(a, b)
    assert all(type(v) is bool for v in result.values())
    assert not result["same_raw_args"] and all(
        v for k, v in result.items() if k != "same_raw_args")
    assert secret not in json.dumps(result)
    changed = {**b, "bound_auto": {**b["bound_auto"], "candidate_sha256": "0" * 64}}
    assert not semantic_diagnostic(a, changed)["same_candidate_sha256"]
    assert not semantic_diagnostic(a, {**b, "bound_auto": None})["final_bound_auto_present"]
    assert not any(semantic_diagnostic(None, None).values())
    assert read_lab_snapshot("../invalid", "lifecycle-snapshot.json") is None
    assert read_lab_snapshot("job.valid", "config.xml") is None


def stopped_snapshot_valid(value):
    return (type(value) is dict and value.get("schema") == 1 and
            value.get("source") == "zapret_service" and
            value.get("state") == "STOPPED" and
            value.get("child_running") is False and
            value.get("supervisor_running") is False and
            value.get("normal_firewall_hash") == "empty" and
            value.get("bound_auto") is None and
            type(value.get("runtime_args_hash")) is str and
            bool(value["runtime_args_hash"]) and
            type(value.get("effective_config_hash")) is str and
            value["effective_config_hash"] not in ("", "missing", "unavailable"))


def stopped_acceptance(terminal, initial, final):
    if not (type(terminal) is dict and stopped_snapshot_valid(initial) and
            stopped_snapshot_valid(final)):
        return False
    restore = terminal.get("restoration")
    stages = terminal.get("stages")
    if type(restore) is not dict or type(stages) is not list or len(stages) > 64:
        return False
    return (terminal.get("state") == "completed" and
            terminal.get("current_stage") == "99" and
            terminal.get("initial_service_state") == "STOPPED" and
            restore.get("source") == "zapret_service" and
            restore.get("initial_state") == "STOPPED" and
            restore.get("final_state") == "STOPPED" and
            all(restore.get(k) is True for k in (
                "verified", "strategy_unchanged", "temporary_runtime_clean")) and
            all([row.get("status") for row in stages
                 if type(row) is dict and row.get("number") == n] == ["PASS"]
                for n in ("10", "20", "90", "99")) and
            initial["runtime_args_hash"] == final["runtime_args_hash"] and
            initial["effective_config_hash"] == final["effective_config_hash"])


def stopped_acceptance_self_test():
    snap = {"schema": 1, "source": "zapret_service", "state": "STOPPED",
            "child_running": False, "supervisor_running": False,
            "normal_firewall_hash": "empty", "bound_auto": None,
            "runtime_args_hash": "missing", "effective_config_hash": "a" * 64}
    valid = {"state": "completed", "current_stage": "99",
             "initial_service_state": "STOPPED",
             "stages": [{"number": n, "status": "PASS"}
                        for n in ("10", "20", "90", "99")],
             "restoration": {"source": "zapret_service", "verified": True,
                             "initial_state": "STOPPED", "final_state": "STOPPED",
                             "strategy_unchanged": True, "temporary_runtime_clean": True}}
    assert stopped_acceptance(valid, snap, snap)
    for changed in ({"state": "RUNNING"}, {"child_running": True},
                    {"supervisor_running": True}, {"normal_firewall_hash": "changed"},
                    {"bound_auto": {}}, {"runtime_args_hash": "changed"},
                    {"effective_config_hash": "changed"}, {"source": "legacy-status"}):
        assert not stopped_acceptance(valid, snap, {**snap, **changed})
    for changed in ({"verified": False}, {"final_state": "RUNNING"},
                    {"strategy_unchanged": False}, {"temporary_runtime_clean": False}):
        assert not stopped_acceptance(
            {**valid, "restoration": {**valid["restoration"], **changed}}, snap, snap)
    assert not stopped_acceptance({**valid, "stages": valid["stages"] + [valid["stages"][-1]]}, snap, snap)
    assert not stopped_acceptance({**valid, "stages": valid["stages"][:-1]}, snap, snap)
    assert not stopped_acceptance(valid, None, snap)
    print("S13_BOUND_STOPPED_ACCEPTANCE_SOURCE=PASS")


def run_lab_http(s03, voice, *, on_poll=None):
    web = voice.GuestHttps()
    voice.login(web)
    need(web.api("POST", s03.LAB + "status", {"job_id": "@active"}).get("status") == "idle",
         "PREEXISTING_LAB_JOB")
    started = web.api("POST", s03.LAB + "start", {
        "target": s03.TARGET, "mode": "standard", "language": "ru",
        "enable_quic": "0", "ipv6_enabled": "0"})
    job = started.get("job_id")
    need(started.get("status") == "ok" and started.get("state") == "queued" and
         isinstance(job, str) and s03.JOB_RE.fullmatch(job) is not None,
         "HTTP_START_NOT_QUEUED")
    terminal = None
    deadline = time.monotonic() + 480
    while time.monotonic() < deadline:
        if on_poll is not None:
            on_poll(job)
        response = web.api("POST", s03.LAB + "status", {"job_id": job})
        need(response.get("job_id") == job and response.get("state") in
             ("queued", "running", "cancel_requested", "completed", "error"),
             "HTTP_STATUS_UNTRUSTED")
        if response["state"] in s03.END_STATES:
            terminal = web.api("POST", s03.LAB + "result", {"job_id": job})
            break
        time.sleep(2)
    need(isinstance(terminal, dict) and terminal.get("job_id") == job,
         "NO_TERMINAL_RESULT")
    return web, job, terminal


def verify_durable_receipt(job, state, expected_intents=None):
    """Installed source readback; no repair, process or lock mutation."""
    native_preflight()
    spec = importlib.util.spec_from_file_location(
        "installed_strategy_lab_durable", SERVICE.parent / "backend/strategy_lab_durable.py")
    need(spec is not None and spec.loader is not None, "DURABLE_MODULE_MISSING")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    store = module.DurableStore()
    initial, raw = store._snapshot("automated", job)
    folder = store._jobdir("automated", job)
    final = module._object(store._file(folder / "lifecycle-final.json"))
    receipt = module._object(store._file(folder / "lifecycle-restoration.json"))
    intents = store._check_intents("automated", job, initial, raw, folder)
    need(not store.pending() and initial["state"] == state and
         store._resolved("automated", job, initial, raw, final, receipt) and
         intents == (expected_intents if expected_intents is not None else
                     ({"stop", "start"} if state == "RUNNING" else set())) and
         initial == read_lab_snapshot(job, "lifecycle-snapshot.json") and
         final == read_lab_snapshot(job, "lifecycle-final.json"),
         "DURABLE_RECEIPT_OR_TRANSITIONS_UNVERIFIED")
    print("S13_NATIVE_BOUND_LAB_DURABLE_" + state + "=PASS", flush=True)


def verify_bound_stopped_lab(previous_id: str) -> None:
    """A real intentionally STOPPED bound owner must stay stopped after Lab."""
    native_preflight()
    need(type(previous_id) is str and GEN.fullmatch(previous_id) is not None,
         "INVALID_STOPPED_PREDECESSOR")
    s03 = load("test-tz6v5-s03e3h-running-lab.py")
    voice = load("stage2-opnsense-real-native-voice-http.py")
    old_bytes = JOURNAL.read_bytes()
    old = json.loads(old_bytes)
    saved_config = CONFIG.read_bytes()
    before_owned, before_foreign = s03.ipfw()
    before_status = subprocess.run([str(SERVICE), "status"], capture_output=True,
                                   text=True, timeout=30, check=False)
    need(old.get("manifest", {}).get("schema") == 2 and
         s03.current_owner() == previous_id and before_status.returncode == 1 and
         not PID.exists() and not PID.is_symlink() and not s03.engine_pids() and
         not before_owned, "PREDECESSOR_NOT_BOUND_STOPPED")

    web, job, terminal = run_lab_http(s03, voice)
    after_status = subprocess.run([str(SERVICE), "status"], capture_output=True,
                                  text=True, timeout=30, check=False)
    after_owned, after_foreign = s03.ipfw()
    initial = read_lab_snapshot(job, "lifecycle-snapshot.json")
    final = read_lab_snapshot(job, "lifecycle-final.json")
    witnesses = {
        "stopped_cli": after_status.returncode == 1,
        "no_engine_or_pidfile": not s03.engine_pids() and
                                not PID.exists() and not PID.is_symlink(),
        "same_original_journal": JOURNAL.read_bytes() == old_bytes,
        "same_saved_config": CONFIG.read_bytes() == saved_config,
        "no_owned_ipfw": not after_owned,
        "foreign_ipfw_unchanged": before_foreign == after_foreign,
        "lab_idle": web.api("POST", s03.LAB + "status",
                           {"job_id": "@active"}).get("status") == "idle",
        "verified_stopped_restoration": stopped_acceptance(terminal, initial, final),
    }
    print("S13_NATIVE_BOUND_LAB_STOPPED_DIAGNOSTIC=" + json.dumps(
        {"stage": s03.summarize(terminal), **witnesses}, sort_keys=True), flush=True)
    cleanup = read_restore_diagnostic(job)
    print("S13_NATIVE_BOUND_LAB_STOPPED_CLEANUP=" + json.dumps(cleanup, sort_keys=True), flush=True)
    if cleanup["cleanup_evidence"] != ["absent:absent:absent"]:
        print("S13_NATIVE_BOUND_LAB_STOPPED_IPFW_CENSUS=" +
              json.dumps(native_ipfw_readonly_diagnostic(), sort_keys=True), flush=True)
    need(cleanup["cleanup_evidence"] == ["absent:absent:absent"], "STOPPED_CLEANUP_UNVERIFIED")
    if not all(v is True for v in witnesses.values()):
        folder = Path("/var/db/zapret2-restyle/strategy-lab/automated") / job
        print("S13_NATIVE_BOUND_LAB_STOPPED_RECEIPT_DIAGNOSTIC=" + json.dumps({
            "initial_projection_present": initial is not None, "final_projection_present": final is not None,
            "durable_snapshot_present": (folder/"lifecycle-snapshot.json").is_file(),
            "durable_final_present": (folder/"lifecycle-final.json").is_file(),
            "durable_receipt_present": (folder/"lifecycle-restoration.json").is_file(),
            "volatile_receipt_present": (LAB_JOBS/job/"lifecycle-restoration.json").is_file(),
        }, sort_keys=True), flush=True)
    need(all(v is True for v in witnesses.values()), "STOPPED_RESTORATION_FAILED")
    verify_durable_receipt(job, "STOPPED")
    print("S13_NATIVE_BOUND_LAB_STOPPED_RESTORED=PASS", flush=True)


def verify_bound_running_lab(previous_id: str, previous_pid: int) -> tuple[str, int]:
    native_preflight()
    need(isinstance(previous_id, str) and GEN.fullmatch(previous_id) is not None and
         type(previous_pid) is int and previous_pid > 1,
         "INVALID_BOUND_PREDECESSOR")
    old = json.loads(JOURNAL.read_bytes())
    need(old.get("phase") == "committed" and
         old.get("detail", {}).get("page") == "strategies" and
         old.get("detail", {}).get("id") == previous_id and
         old.get("manifest", {}).get("schema") == 2 and
         PID.is_file() and not PID.is_symlink() and
         PID.read_text().strip() == str(previous_pid),
         "PREDECESSOR_NOT_BOUND")

    s03 = load("test-tz6v5-s03e3h-running-lab.py")
    voice = load("stage2-opnsense-real-native-voice-http.py")
    saved_config = CONFIG.read_bytes()
    before_owned, before_foreign = s03.ipfw()
    need(s03.current_owner() == previous_id and
         s03.engine_pids() == [previous_pid], "PREDECESSOR_NOT_RUNNING")
    web, job, terminal = run_lab_http(s03, voice)

    # Collect safe read-only evidence before assertions; no automatic
    # recovery or retries after a real Stage90 failure.
    status = subprocess.run([str(SERVICE), "status"], capture_output=True,
                            text=True, timeout=30, check=False)
    try:
        after = json.loads(JOURNAL.read_bytes())
    except (ValueError, OSError):
        after = {}
    new_id = after.get("detail", {}).get("id") if isinstance(
        after.get("detail"), dict) else None
    pid_str = PID.read_text().strip() if PID.is_file() and not PID.is_symlink() else ""
    current_pid = int(pid_str) if pid_str.isdecimal() else None
    after_owned, after_foreign = s03.ipfw()
    actual_pids = s03.engine_pids()
    witnesses = {
        "cli_status_rc": status.returncode,
        "one_real_engine": len(actual_pids) == 1,
        "actual_pid_matches_census": current_pid is not None and
            actual_pids == [current_pid],
        "saved_config_unchanged": CONFIG.read_bytes() == saved_config,
        "owned_ipfw_unchanged": before_owned == after_owned,
        "foreign_ipfw_unchanged": before_foreign == after_foreign,
        "journal_committed": after.get("phase") == "committed",
        "after_lab_active_idle": web.api(
            "POST", s03.LAB + "status", {"job_id": "@active"}).get("status") == "idle",
    }
    print("S13_NATIVE_BOUND_LAB_DIAGNOSTIC=" + json.dumps({
        "stage": s03.summarize(terminal),
        "new_generation": isinstance(new_id, str) and GEN.fullmatch(new_id) is not None and
                          new_id != previous_id,
        "one_new_pid": current_pid is not None and current_pid != previous_pid,
        **witnesses}, sort_keys=True), flush=True)
    # The product remains authoritative: diagnostics cannot change acceptance.
    print("S13_NATIVE_BOUND_LAB_SEMANTIC_PREDICATES=" + json.dumps(
        semantic_diagnostic(read_lab_snapshot(job, "lifecycle-snapshot.json"),
                            read_lab_snapshot(job, "lifecycle-final.json")),
        sort_keys=True), flush=True)
    cleanup = read_restore_diagnostic(job)
    print("S13_NATIVE_BOUND_LAB_RESTORE_DIAGNOSTIC=" + json.dumps(
        cleanup, sort_keys=True), flush=True)
    print("S13_NATIVE_LAB_STAGE20_DIAGNOSTIC=" + json.dumps(
        stage20_diagnostic(terminal, read_lab_snapshot(job, "timing-telemetry.json")),
        sort_keys=True), flush=True)
    # The observed failure is Stage90 after successful Stage20. Do not
    # condition a passive post-failure readback on a failed Stop stage.
    if status.returncode == 1 and new_id == previous_id and "epoch" in cleanup["preflight_stages"]:
        print("S13_NATIVE_LAB_STOPPED_EPOCH_DIAGNOSTIC=" + json.dumps(
            stopped_epoch_diagnostic(previous_id), sort_keys=True), flush=True)
    need(cleanup["cleanup_evidence"] == ["absent:absent:absent"], "RUNNING_CLEANUP_UNVERIFIED")
    need(s03.acceptance(terminal) and s03.verified_physical_report(witnesses) and
         isinstance(new_id, str) and GEN.fullmatch(new_id) is not None and
         new_id != previous_id and current_pid is not None and
         current_pid != previous_pid,
         "STAGE90_99_OR_PHYSICAL_RESTORE_FAILED")
    verify_durable_receipt(job, "RUNNING")
    print("S13_NATIVE_BOUND_LAB_RUNNING_RESTORED=PASS", flush=True)
    return new_id, current_pid


def render_stage90_rendezvous(original, folder):
    """Only the disposable installed adapter is paused; cleanup stays stock."""
    need(type(original) is bytes and re.fullmatch(
        r"/var/run/s13-stage90-[a-z0-9_]{8}", str(folder)) is not None,
        "STAGE90_RENDEZVOUS_PATH")
    anchor = b'        strategy_lab_udp_input_cleanup "' + bytes((36,)) + b'{JOB_ID}" || true\n        if strategy_lab_restore_initial_service_state; then\n'
    need(original.count(anchor) == 1, "STAGE90_RENDEZVOUS_ANCHOR")
    # Shell expansion is solely the original validated job ID; private
    # root-owned rendezvous directory is generated by this test parent.
    pause = (
        '        printf "%%s\\n" "$JOB_ID" > "%s/ready.tmp" || exit 70\n'
        '        mv "%s/ready.tmp" "%s/ready" || exit 70\n'
        '        _s13_wait=0\n'
        '        while [ ! -f "%s/release" ]; do\n'
        '            [ "$_s13_wait" -lt 30 ] || exit 70\n'
        '            sleep 1\n'
        '            _s13_wait=$((_s13_wait + 1))\n'
        '        done\n'
        '        [ "$(cat "%s/release")" = "$JOB_ID" ] || exit 70\n'
    ) % ((str(folder),) * 5)
    head, tail = anchor.split(b"        if ", 1)
    return original.replace(anchor, head + pause.encode("ascii") + b"        if " + tail)


def stage90_rendezvous_self_test():
    path = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab_stage_adapter.sh"
    original = path.read_bytes()
    overlay = render_stage90_rendezvous(original, "/var/run/s13-stage90-abcdefgh")
    need(overlay != original and overlay.count(b"if strategy_lab_restore_initial_service_state; then") == 1,
         "STAGE90_OVERLAY_CHANGED_GATE")
    syntax = subprocess.run(["/bin/sh", "-n"], input=overlay, capture_output=True,
                            timeout=5, check=False)
    need(syntax.returncode == 0, "STAGE90_OVERLAY_SYNTAX")
    for bad in ("/tmp/unsafe", "/var/run/s13-stage90-abc;defg"):
        try:
            render_stage90_rendezvous(original, bad)
        except Refused:
            pass
        else:
            raise Refused("STAGE90_UNTRUSTED_RENDEZVOUS_ACCEPTED")
    print("S13_STAGE90_RENDEZVOUS_SOURCE=PASS", flush=True)


def verify_native_pending_context(expected):
    """Read the installed discovery CLI under one independently acquired FD9."""
    native_preflight()
    result = subprocess.run(
        ["/bin/sh", "-c",
         'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
         "s13-discover-pending", str(SERVICE.with_name("python_runtime.sh")),
         str(SERVICE.parent / "backend/strategy_lab_durable.py"), "pending-context"],
        capture_output=True, text=True, timeout=30, check=False)
    need(result.returncode == 0 and not result.stderr,
         "NATIVE_PENDING_CONTEXT_REFUSED:rc=" + str(result.returncode))
    need(json.loads(result.stdout) == expected, "NATIVE_PENDING_CONTEXT_MISMATCH")


def verify_native_cold_stopped_observer(initial, folder):
    """Actual native read-only C2 observer, never simulate a reboot on the guest."""
    native_preflight()
    def files():
        return {p.name:(p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                for p in folder.iterdir()}
    before = files()
    prefix = ["/bin/sh", "-c",
        'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
        "s13-cold-stopped", str(SERVICE.with_name("python_runtime.sh"))]
    refusal = subprocess.run(prefix + [str(SERVICE.parent / "backend/strategy_lab_durable.py"),
        "complete-cold-stopped"], capture_output=True, text=True, timeout=60, check=False)
    need(refusal.returncode == 69 and not refusal.stdout and
         "STRATEGY_LAB_DURABLE_UNVERIFIED" in refusal.stderr and files() == before,
         "C2_NATIVE_SAME_BOOT_REFUSAL")
    print("S13_C2_NATIVE_SAME_BOOT_REFUSAL=PASS", flush=True)
    observed = subprocess.run(prefix + ["-c",
        "import json,sys; sys.path.insert(0, sys.argv[1]); "
        "from strategy_lab_durable import native_cold_stopped_evidence; "
        "print(json.dumps(native_cold_stopped_evidence()))", str(SERVICE.parent / "backend")],
        capture_output=True, text=True, timeout=90, check=False)
    need(observed.returncode == 0 and
         "S13_LAB_CLEANUP_EVIDENCE=absent:absent:absent" in observed.stderr,
         "C2_NATIVE_STOPPED_OBSERVER_REFUSED:rc=" + str(observed.returncode))
    final = json.loads(observed.stdout)
    need(stopped_snapshot_valid(final) and
         final["runtime_args_hash"] == initial["runtime_args_hash"] and
         final["effective_config_hash"] == initial["effective_config_hash"] and
         files() == before, "C2_NATIVE_STOPPED_OBSERVER_DRIFT")
    print("S13_C2_NATIVE_STOPPED_OBSERVER=PASS", flush=True)


def c3_observer_diagnostic(stderr):
    """Only fixed native refusal codes; never echo argv, paths or Config."""
    allowed = re.compile(
        r"(?:S13_LAB_CLEANUP_EVIDENCE=(?:unknown|(?:absent|present|unknown):"
        r"(?:absent|present|unknown):(?:absent|present|unknown))|"
        r"S13_LAB_SOCKET_DIAGNOSTIC=(?:(?:first|last)-pcb-(?:size|header-tail|record-size|"
        r"record-mixed-size|record-boundary|count-mismatch)|(?:first|last)-(?:read|rc|stderr)|"
        r"module-not-proven-absent|netstat-(?:read|rc|stderr|format|count)|pcb-changed)"
        r"(?::-?[0-9]{1,10}){0,2}|"
        r"S11_EPOCH_DIAGNOSTIC=[0-2]:[A-Za-z][A-Za-z0-9_]{0,79}:[A-Za-z0-9_]{1,80}|"
        r"shared_apply_operation\.SharedOperationError: bound-start-preflight:"
        r"(?:owner|config|engine|release|wan|firewall|runtime|epoch)|"
        r"strategy_lab_durable\.DurableError: (?:cold-lab-residue|cold-semantic-evidence|"
        r"cold-bound-owner-required|cold-bound-auto-required|cold-bound-state-refused|"
        r"cold-bound-state-drift|cold-journal-drift|foreign-pending-transaction))")
    codes = []
    for line in stderr.splitlines()[-80:]:
        if allowed.fullmatch(line):
            codes.append(line)
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,100}(?:Error|Refused|Exception): .*", line):
            codes.append(line.split(":", 1)[0] + ":REDACTED")
    return codes


def c3_observer_diagnostic_self_test():
    samples = [
        "S13_LAB_CLEANUP_EVIDENCE=absent:absent:unknown",
        "shared_apply_operation.SharedOperationError: bound-start-preflight:epoch",
        "S11_EPOCH_DIAGNOSTIC=0:GenerationRefused:REDACTED",
        "strategy_lab_durable.DurableError: cold-semantic-evidence",
        "S13_LAB_SOCKET_DIAGNOSTIC=first-pcb-count-mismatch:2:1",
        "S13_LAB_SOCKET_DIAGNOSTIC=netstat-format:0:0",
        "ValueError: /secret/config.xml",
        "S13_LAB_CLEANUP_EVIDENCE=absent:absent:present extra-secret",
        "S13_LAB_SOCKET_DIAGNOSTIC=netstat-format:/secret",
        "unrelated private data",
    ]
    need(c3_observer_diagnostic("\n".join(samples)) ==
         samples[:6] + ["ValueError:REDACTED"], "C3_DIAGNOSTIC_FILTER")
    print("S13_C3_OBSERVER_DIAGNOSTIC_SOURCE=PASS", flush=True)


def verify_native_c3_bound_observer(state, owner, expected, folder, *, refuse=False):
    """Real same-boot observer only: no fake kernel identity or cold Start."""
    native_preflight()
    def files():
        return {p.name:(p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                for p in folder.iterdir()}
    before = files()
    before_config, before_wal = CONFIG.read_bytes(), JOURNAL.read_bytes()
    prefix = ["/bin/sh", "-c",
        'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && '
        'STRATEGY_LAB_LIFECYCLE_OWNER=1 exec "$@"', "s13-c3"]
    runtime = str(SERVICE.with_name("python_runtime.sh"))
    backend = SERVICE.parent / "backend"
    if refuse:
        rejected = subprocess.run(prefix + [str(SERVICE), "strategy-lab-cold-running"],
            capture_output=True, text=True, timeout=90, check=False)
        need(rejected.returncode == 69 and not rejected.stdout and
             "STRATEGY_LAB_DURABLE_UNVERIFIED" in rejected.stderr and files() == before and
             CONFIG.read_bytes() == before_config and JOURNAL.read_bytes() == before_wal,
             "C3_NATIVE_SAME_BOOT_START_NOT_REFUSED")
        rejected = subprocess.run(prefix + [runtime, str(backend / "strategy_lab_durable.py"),
            "complete-cold-running"], capture_output=True, text=True, timeout=60, check=False)
        need(rejected.returncode == 69 and not rejected.stdout and
             "STRATEGY_LAB_DURABLE_UNVERIFIED" in rejected.stderr and files() == before,
             "C3_NATIVE_SAME_BOOT_RECEIPT_NOT_REFUSED")
        print("S13_C3_NATIVE_SAME_BOOT_REFUSALS=PASS", flush=True)
        rejected = subprocess.run(prefix + [runtime, str(backend / "strategy_lab_durable.py"),
            "repair-cold-retirement"], capture_output=True, text=True, timeout=60, check=False)
        need(rejected.returncode == 69 and not rejected.stdout and
             "STRATEGY_LAB_DURABLE_UNVERIFIED" in rejected.stderr and files() == before and
             CONFIG.read_bytes() == before_config and JOURNAL.read_bytes() == before_wal,
             "C3B_NATIVE_SAME_BOOT_RETIREMENT_NOT_REFUSED")
        print("S13_C3B_NATIVE_SAME_BOOT_REFUSAL=PASS", flush=True)
        rejected = subprocess.run(prefix + [runtime, str(backend / "strategy_lab_durable.py"),
            "repair-cold-acked"], capture_output=True, text=True, timeout=60, check=False)
        need(rejected.returncode == 69 and not rejected.stdout and
             "STRATEGY_LAB_DURABLE_UNVERIFIED" in rejected.stderr and files() == before and
             CONFIG.read_bytes() == before_config and JOURNAL.read_bytes() == before_wal,
             "C3B2A_NATIVE_SAME_BOOT_ACKED_RETIREMENT_NOT_REFUSED")
        print("S13_C3B2A_NATIVE_SAME_BOOT_REFUSAL=PASS", flush=True)
        # Observe the actual stopped predecessor with the separate archive
        # preimage gate. Do not forge a boot ID or invoke the archive repair.
        archive = subprocess.run(prefix + [runtime, "-c",
            "import json,sys; sys.path.insert(0, sys.argv[1]); "
            "from strategy_lab_durable import native_cold_bound_evidence; "
            "print(json.dumps(native_cold_bound_evidence('STOPPED', retirement_only=True)))",
            str(backend)], capture_output=True, text=True, timeout=90, check=False)
        if archive.returncode != 0:
            print("S13_C3B_NATIVE_OBSERVER_DIAGNOSTIC=" + json.dumps(
                {"rc": archive.returncode, "codes": c3_observer_diagnostic(archive.stderr)},
                sort_keys=True), flush=True)
        need(archive.returncode == 0 and
             "S13_LAB_CLEANUP_EVIDENCE=absent:absent:absent" in archive.stderr,
             "C3B_NATIVE_ARCHIVE_PREIMAGE_REFUSED")
        archive_owner, archive_final = json.loads(archive.stdout)
        need(archive_owner == owner and stopped_snapshot_valid(archive_final) and
             archive_final["runtime_args_hash"] == expected["runtime_args_hash"] and
             archive_final["effective_config_hash"] == expected["effective_config_hash"] and
             files() == before and CONFIG.read_bytes() == before_config and
             JOURNAL.read_bytes() == before_wal, "C3B_NATIVE_ARCHIVE_PREIMAGE_DRIFT")
        print("S13_C3B_NATIVE_ARCHIVE_PREIMAGE=PASS", flush=True)
    observed = subprocess.run(prefix + [runtime, "-c",
        "import json,sys; sys.path.insert(0, sys.argv[1]); "
        "from strategy_lab_durable import native_cold_bound_evidence; "
        "print(json.dumps(native_cold_bound_evidence(sys.argv[2])))",
        str(backend), state], capture_output=True, text=True, timeout=90, check=False)
    if observed.returncode != 0 or "S13_LAB_CLEANUP_EVIDENCE=absent:absent:absent" not in observed.stderr:
        print("S13_C3_NATIVE_OBSERVER_DIAGNOSTIC=" + json.dumps(
            {"state": state, "rc": observed.returncode,
             "codes": c3_observer_diagnostic(observed.stderr)}, sort_keys=True), flush=True)
    need(observed.returncode == 0 and
         "S13_LAB_CLEANUP_EVIDENCE=absent:absent:absent" in observed.stderr,
         "C3_NATIVE_BOUND_OBSERVER_REFUSED:" + state + ":rc=" + str(observed.returncode))
    current_owner, final = json.loads(observed.stdout)
    need(current_owner == owner and final["state"] == state and
         final["runtime_args_hash"] == expected["runtime_args_hash"] and
         final["effective_config_hash"] == expected["effective_config_hash"] and
         (stopped_snapshot_valid(final) if state == "STOPPED" else final == expected) and
         CONFIG.read_bytes() == before_config and JOURNAL.read_bytes() == before_wal and
         files() == before, "C3_NATIVE_BOUND_OBSERVER_DRIFT:" + state)
    print("S13_C3_NATIVE_BOUND_OBSERVER_" + state + "=PASS", flush=True)


def render_worker_crash(original, boundary):
    """Disposable self-SIGKILL at an exact original orchestrator boundary."""
    if boundary in ("before-stop", "after-stop"):
        anchor = b'                if stage == "20":\n                    self.hold_after_stop()\n'
        stage = "10" if boundary == "before-stop" else "20"
        prefix = '                if stage == "%s" and outcome is None:\n' % stage
        indent = '                    '
    elif boundary == "after-start":
        # Actual AdaptiveBudgetOrchestrator inherits this override from
        # late_containment. The base _restore is not the installed route.
        anchor = b'        if result.kind == "pass":\n            key = {\n'
        prefix = '        if (self.job_dir / "s13-disposable-after-start-ready").is_file():\n'
        indent = '            '
    else:
        raise ValueError("unsupported worker crash boundary")
    body = (
        'marker = self.job_dir / "s13-disposable-worker-crash"\n',
        'with marker.open("x", encoding="ascii") as output:\n',
        '    output.write(str(os.getpid()) + "\\n")\n',
        '    output.flush()\n',
        '    os.fsync(output.fileno())\n',
        'os.kill(os.getpid(), __import__("signal").SIGKILL)\n',
    )
    need(original.count(anchor) == 1, "CRASH_WORKER_ANCHOR")
    overlay = original.replace(anchor, (prefix + ''.join(indent + line for line in body)).encode() + anchor)
    compile(overlay, "<disposable-worker-crash>", "exec")
    return overlay


def render_after_start_boundary(original):
    """Stop only the disposable receipt handoff after real Start and final proof."""
    anchor = b'        if ! strategy_lab_durable_command complete '
    need(original.count(anchor) == 1, "CRASH_RECEIPT_ANCHOR")
    return original.replace(anchor,
        b'        : > "${JOB_DIR}/s13-disposable-after-start-ready" || return 1\n'
        b'        return 1\n' + anchor)


def actual_restore_dispatch_self_test(source, overlay):
    """Call the actually selected installed class in an isolated child.

    Stub only physical adapter and presentation I/O: the exact override and
    subclass selection are real. Require actual SIGKILL, not a raised error.
    """
    import signal
    with tempfile.TemporaryDirectory(prefix="s13-c6-dispatch-") as tmp:
        folder = Path(tmp)
        replacement = folder / "late_containment.py"
        replacement.write_bytes(overlay)
        runner = r'''
import os, sys
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, sys.argv[1])
from strategy_lab_py import adaptive_budget, late_containment
original = late_containment.ContainedOrchestrator._restore
assert adaptive_budget.AdaptiveBudgetOrchestrator._restore is original
# Execute the actual overlaid module in its original package context, then
# assign only its restored method to the already imported production class.
old_class = late_containment.ContainedOrchestrator
overlay = Path(sys.argv[2])
scope = dict(vars(late_containment))
exec(compile(overlay.read_bytes(), str(overlay), "exec"), scope)
old_class._restore = scope["ContainedOrchestrator"]._restore
cls = adaptive_budget.AdaptiveBudgetOrchestrator
assert cls._restore is old_class._restore
job = cls.__new__(cls)
job.job_id = "job.ABCD"
job.job_dir = Path(sys.argv[3])
job.state_path = job.job_dir / "status.json"
job.events_path = job.job_dir / "events.ndjson"
job.language = "en"
late_containment.state_persistence.update_stage = Mock()
late_containment.state_persistence.append_event = Mock()
job._run_adapter = Mock(return_value=late_containment.base_orchestrator.AdapterResult("error", ""))
job._update_stage = Mock()
assert job._restore("TARGET_ACCESSIBLE") == "RESTORE_FAILED"
job._run_adapter.assert_called_once()
assert job._update_stage.call_args.args[:2] == ("90", "FAIL")
'''
        base = [sys.executable, "-c", runner, str(source.parent.parent),
                str(replacement), str(folder)]
        ordinary = subprocess.run(base, capture_output=True, timeout=30, check=False)
        need(ordinary.returncode == 0, "CRASH_ACTUAL_RESTORE_NEGATIVE:" +
             ordinary.stderr.decode("utf-8", "replace")[-500:])
        marker = folder / "s13-disposable-worker-crash"
        need(not marker.exists(), "CRASH_WITHOUT_BOUNDARY")
        (folder / "s13-disposable-after-start-ready").touch()
        child = subprocess.Popen(base, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            stdout, stderr = child.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
        need(child.returncode == -signal.SIGKILL and marker.is_file() and
             marker.read_text("ascii").strip() == str(child.pid),
             "CRASH_ACTUAL_RESTORE_SIGNAL:" + stderr.decode("utf-8", "replace")[-500:])
    print("S13_C6_ACTUAL_RESTORE_DISPATCH_SOURCE=PASS", flush=True)

def verify_crashed_running_lab(previous_id, previous_pid, install_overlay, boundary="after-stop"):
    """Actual HTTP worker SIGKILL and guarded recovery at a selected boundary."""
    native_preflight()
    import hashlib
    s03 = load("test-tz6v5-s03e3h-running-lab.py")
    voice = load("stage2-opnsense-real-native-voice-http.py")
    need(s03.current_owner() == previous_id and s03.engine_pids() == [previous_pid],
         "CRASH_ORIGINAL_RUNNING_OWNER")
    before_config, before_wal = CONFIG.read_bytes(), JOURNAL.read_bytes()
    before_owned, before_foreign = s03.ipfw()
    need(bool(before_owned), "CRASH_ORIGINAL_RULES")
    spec = importlib.util.spec_from_file_location(
        "crash_installed_durable", SERVICE.parent / "backend/strategy_lab_durable.py")
    need(spec is not None and spec.loader is not None, "CRASH_DURABLE_MODULE")
    durable = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(durable)
    store = durable.DurableStore()
    need(not store.pending(), "CRASH_PREEXISTING_PENDING")
    module_name = "late_containment.py" if boundary == "after-start" else "orchestrator.py"
    source = SERVICE.parent / "strategy_lab_py" / module_name
    original = (HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab_py" / module_name).read_bytes()
    need(source.is_file() and not source.is_symlink() and source.read_bytes() == original,
         "CRASH_ORIGINAL_WORKER_SOURCE")
    overlay = render_worker_crash(original, boundary)
    lifecycle = source.parent.parent / "strategy_lab/lifecycle.sh"
    lifecycle_original = None
    lifecycle_overlay = None
    if boundary == "after-start":
        lifecycle_original = (HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab/lifecycle.sh").read_bytes()
        need(lifecycle.is_file() and not lifecycle.is_symlink() and
             lifecycle.read_bytes() == lifecycle_original, "CRASH_ORIGINAL_LIFECYCLE_SOURCE")
        lifecycle_overlay = render_after_start_boundary(lifecycle_original)
        checked = subprocess.run(["/bin/sh", "-n"], input=lifecycle_overlay, capture_output=True, check=False)
        need(checked.returncode == 0, "CRASH_RECEIPT_OVERLAY_SYNTAX")
    web = voice.GuestHttps()
    voice.login(web)
    need(web.api("POST", s03.LAB + "status", {"job_id": "@active"}).get("status") == "idle",
         "CRASH_PREEXISTING_ACTIVE_JOB")
    with ExitStack() as overlays:
        if lifecycle_overlay is not None:
            install_overlay(lifecycle, lifecycle_overlay, lifecycle_original)
            overlays.callback(install_overlay, lifecycle, lifecycle_original, lifecycle_overlay)
        install_overlay(source, overlay, original)
        overlays.callback(install_overlay, source, original, overlay)
        started = web.api("POST", s03.LAB + "start", {
            "target": s03.TARGET, "mode": "standard", "language": "ru",
            "enable_quic": "0", "ipv6_enabled": "0"})
        job = started.get("job_id")
        need(started.get("status") == "ok" and started.get("state") == "queued" and
             isinstance(job, str) and JOB.fullmatch(job) is not None, "CRASH_HTTP_NOT_QUEUED")
        folder = LAB_JOBS / job
        marker = folder / "s13-disposable-worker-crash"
        deadline = time.monotonic() + 180
        while not marker.is_file() and time.monotonic() < deadline:
            state = read_lab_snapshot(job, "status.json")
            if type(state) is dict and state.get("state") in ("error", "completed", "canceled", "cancelled"):
                break
            time.sleep(0.5)
        if not marker.is_file():
            state = read_lab_snapshot(job, "status.json")
            folder_durable = store.root / "automated" / job
            diagnostic = {
                "boundary": boundary,
                "after_start_marker": (folder / "s13-disposable-after-start-ready").is_file(),
                "state": state.get("state") if type(state) is dict and state.get("state") in
                    ("error", "completed", "running", "queued", "canceled", "cancelled") else "unclassified",
                "stage": s03.summarize(state) if type(state) is dict else None,
                "restore": read_restore_diagnostic(job),
                "stop_intent": (folder_durable / "lifecycle-stop-intent.json").is_file(),
                "start_intent": (folder_durable / "lifecycle-start-intent.json").is_file(),
                "final": (folder / "lifecycle-final.json").is_file(),
                "receipt": (folder_durable / "lifecycle-restoration.json").is_file(),
            }
            print("S13_C6_CRASH_BOUNDARY_DIAGNOSTIC=" + json.dumps(diagnostic, sort_keys=True), flush=True)
        need(marker.is_file() and not marker.is_symlink() and marker.stat().st_uid == 0,
             "CRASH_BOUNDARY_NOT_REACHED")
        worker = marker.read_text("ascii").strip()
        need(re.fullmatch(r"[1-9][0-9]{0,8}", worker) is not None and int(worker) > 1,
             "CRASH_WORKER_ID")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            query = subprocess.run(["/bin/ps", "-p", worker, "-o", "pid="],
                                   capture_output=True, text=True, timeout=5, check=False)
            if query.returncode == 1 and not query.stdout.strip() and not query.stderr:
                break
            time.sleep(0.2)
        else:
            raise Refused("S13_NATIVE_BOUND_LAB_CRASH_WORKER_STILL_PRESENT")
    need(source.read_bytes() == original and
         (lifecycle_original is None or lifecycle.read_bytes() == lifecycle_original),
         "CRASH_ORIGINAL_SOURCES_NOT_RESTORED")
    initial, raw = store._snapshot("automated", job)
    path = store._jobdir("automated", job)
    expected_intents = {"before-stop": set(), "after-stop": {"stop"},
                        "after-start": {"stop", "start"}}[boundary]
    final_intents = set() if boundary == "before-stop" else {"stop", "start"}
    need(initial["state"] == "RUNNING" and initial["bound_auto"]["owner_id"] == previous_id and
         store.pending() == [("automated", job)] and
         store._check_intents("automated", job, initial, raw, path) == expected_intents and
         not (path / "lifecycle-restoration.json").exists() and
         not (path / "lifecycle-restoration.json").is_symlink(),
         "CRASH_PENDING_SNAPSHOT_OR_INTENTS")
    durable_final_path = path / "lifecycle-final.json"
    durable_final_before = None
    if durable_final_path.exists() or durable_final_path.is_symlink():
        need(boundary == "after-start", "CRASH_PREMATURE_FINAL")
        durable_final_before = store._file(durable_final_path)
        need(durable._object(durable_final_before) ==
             read_lab_snapshot(job, "lifecycle-final.json"), "CRASH_PERSISTED_FINAL_DRIFT")
    verify_native_pending_context({"schema": 1, "pending": {
        "kind": "automated", "job": job, "initial_state": "RUNNING",
        "origin_sha256": hashlib.sha256(raw).hexdigest(),
        "intents": [a for a in ("stop", "start") if a in expected_intents]}})
    status = subprocess.run([str(SERVICE), "status"], capture_output=True, timeout=30, check=False)
    observed_id, observed_pids = s03.current_owner(), s03.engine_pids()
    need(CONFIG.read_bytes() == before_config, "CRASH_SAVED_CONFIG_DRIFT")
    if boundary == "after-stop":
        need(status.returncode == 1 and not observed_pids and
             s03.ipfw() == ([], before_foreign) and JOURNAL.read_bytes() == before_wal,
             "CRASH_STOPPED_PREIMAGE")
    elif boundary == "before-stop":
        need(status.returncode == 0 and observed_id == previous_id and
             observed_pids == [previous_pid] and s03.ipfw() == (before_owned, before_foreign) and
             JOURNAL.read_bytes() == before_wal, "CRASH_ORIGINAL_RUNNING_PREIMAGE")
    else:
        observed_final = read_lab_snapshot(job, "lifecycle-final.json")
        need(status.returncode == 0 and observed_id != previous_id and
             type(observed_id) is str and GEN.fullmatch(observed_id) is not None and
             len(observed_pids) == 1 and observed_pids[0] != previous_pid and
             s03.ipfw() == (before_owned, before_foreign) and
             type(observed_final) is dict and durable._same_semantics(initial, observed_final) and
             observed_final["bound_auto"]["owner_id"] == observed_id and
             observed_final["bound_auto"]["previous_id"] == previous_id,
             "CRASH_ALREADY_RESTORED_SUCCESSOR")
    observed_wal = JOURNAL.read_bytes()
    print("S13_C6_REAL_WORKER_CRASH_" + boundary.upper().replace("-", "_") + "=PASS", flush=True)
    # The ordinary authenticated Status action must discover the absent
    # worker, run the stock recovery under FD9 and finalize the GUI result.
    # No explicit repair command or retry from the test. The shared
    # disposable HTTP client now waits the real GUI's bounded 200 seconds.
    terminal = web.api("POST", s03.LAB + "status", {"job_id": job})
    need(terminal.get("job_id") == job and terminal.get("state") == "error",
         "CRASH_GUI_TERMINAL_STATE")
    result = web.api("POST", s03.LAB + "result", {"job_id": job})
    report = s03.summarize(result)
    need(report["stage_statuses"]["10"] == "PASS" and
         report["stage_statuses"]["20"] == ("SKIPPED" if boundary == "before-stop" else "PASS") and
         report["stage90"] == "PASS" and report["stage99"] == "FAIL" and
         report["outcome_class"] == "ERROR" and report["restoration_verified"] and
         report["temporary_runtime_clean"] and report["job_terminal"], "CRASH_GUI_RECOVERY_RESULT")
    new_id, pids = s03.current_owner(), s03.engine_pids()
    final = read_lab_snapshot(job, "lifecycle-final.json")
    status = subprocess.run([str(SERVICE), "status"], capture_output=True, timeout=30, check=False)
    need(status.returncode == 0 and type(new_id) is str and GEN.fullmatch(new_id) is not None and
         len(pids) == 1 and type(final) is dict and final["bound_auto"]["owner_id"] == new_id and
         durable._same_semantics(initial, final) and s03.ipfw() == (before_owned, before_foreign) and
         CONFIG.read_bytes() == before_config, "CRASH_RESTORED_OWNER")
    if boundary == "before-stop":
        need(new_id == previous_id and pids == [previous_pid] and
             JOURNAL.read_bytes() == before_wal, "CRASH_BEFORE_STOP_REPLAY")
    else:
        need(new_id != previous_id and pids[0] != previous_pid and
             final["bound_auto"]["previous_id"] == previous_id, "CRASH_RESTORED_SUCCESSOR")
        if boundary == "after-start":
            need(new_id == observed_id and pids == observed_pids and
                 JOURNAL.read_bytes() == observed_wal and
                 (durable_final_before is None or
                  store._file(durable_final_path) == durable_final_before),
                 "CRASH_AFTER_START_REPLAY")
    verify_durable_receipt(job, "RUNNING", final_intents)
    verify_native_pending_context({"schema": 1, "pending": None})
    # Repeated result/status are observations, not another Start.
    observed = web.api("POST", s03.LAB + "status", {"job_id": job})
    need(observed.get("state") == "error" and s03.current_owner() == new_id and
         s03.engine_pids() == pids and not store.pending(), "CRASH_RECOVERY_REPLAY")
    print("S13_C6_REAL_WORKER_STATUS_RECOVERY_" + boundary.upper().replace("-", "_") + "=PASS", flush=True)
    if boundary == "after-stop":
        print("S13_C6_REAL_WORKER_STATUS_RECOVERY=PASS", flush=True)
    return new_id, pids[0]


def verify_negative_running_lab(previous_id, previous_pid, install_overlay):
    return verify_negative_lab(previous_id, previous_pid, install_overlay, "RUNNING")


def verify_negative_stopped_lab(previous_id, install_overlay):
    verify_negative_lab(previous_id, None, install_overlay, "STOPPED")


def verify_negative_lab(previous_id, previous_pid, install_overlay, initial_state):
    """Real HTTP job, real stranded PCB, real protected same-boot recovery."""
    native_preflight()
    fixture = load("test-tz6v5-s13-lab-cleanup-native.py")
    fixture.preflight()
    s03 = load("test-tz6v5-s03e3h-running-lab.py")
    voice = load("stage2-opnsense-real-native-voice-http.py")
    need(initial_state in ("RUNNING", "STOPPED"), "NEGATIVE_INITIAL_STATE")
    running = initial_state == "RUNNING"
    marker = "S13_NATIVE_LAB_NEGATIVE_STAGE90" + ("" if running else "_STOPPED")
    expected_intents = {"stop"} if running else set()
    status = subprocess.run([str(SERVICE), "status"], capture_output=True,
                            text=True, timeout=30, check=False)
    need(type(previous_id) is str and GEN.fullmatch(previous_id) is not None
         and s03.current_owner() == previous_id
         and ((running and type(previous_pid) is int and previous_pid > 1
               and status.returncode == 0 and s03.engine_pids() == [previous_pid])
              or (not running and previous_pid is None and status.returncode == 1
                  and not s03.engine_pids() and not PID.exists() and not PID.is_symlink())),
         "NEGATIVE_OWNER_PREIMAGE")
    before_wal, before_config = JOURNAL.read_bytes(), CONFIG.read_bytes()
    before_owned, before_foreign = s03.ipfw()
    need(bool(before_owned) == running, "NEGATIVE_FIREWALL_PREIMAGE")
    adapter = SERVICE.parent / "strategy_lab_stage_adapter.sh"
    repo_adapter = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab_stage_adapter.sh"
    original = repo_adapter.read_bytes()
    need(adapter.is_file() and not adapter.is_symlink() and adapter.read_bytes() == original,
         "NEGATIVE_ORIGINAL_ADAPTER_NOT_EXACT")
    spec = importlib.util.spec_from_file_location(
        "negative_installed_lab_durable", SERVICE.parent / "backend/strategy_lab_durable.py")
    need(spec is not None and spec.loader is not None, "NEGATIVE_DURABLE_MODULE_MISSING")
    durable = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(durable)
    store = durable.DurableStore()
    need(not store.pending(), "NEGATIVE_PREEXISTING_PENDING")
    with tempfile.TemporaryDirectory(dir="/var/run", prefix="s13-stage90-") as tmp:
        folder = Path(tmp)
        overlay = render_stage90_rendezvous(original, folder)
        with ExitStack() as resources:
            held = False
            def rendezvous(job):
                nonlocal held
                if held or not (folder / "ready").is_file():
                    return
                need((folder / "ready").read_text().strip() == job,
                     "NEGATIVE_RENDEZVOUS_JOB_MISMATCH")
                # Bound after Stage00 and immediately before the original
                # final cleanup; no IPFW redirect or traffic engine.
                resources.enter_context(fixture.bound_divert(9992))
                held = True
                (folder / "release").write_text(job + "\n")
            install_overlay(adapter, overlay, original)
            try:
                web, job, terminal = run_lab_http(s03, voice, on_poll=rendezvous)
            finally:
                install_overlay(adapter, original, overlay)
            need(held and adapter.read_bytes() == original, "NEGATIVE_RENDEZVOUS_NOT_REACHED")
            report = s03.summarize(terminal)
            cleanup = read_restore_diagnostic(job)
            print(marker + "_DIAGNOSTIC=" + json.dumps(
                {"stage": report, "restore": cleanup}, sort_keys=True), flush=True)
            need(report["stage_statuses"]["20"] == "PASS" and
                 report["stage90"] == "FAIL" and report["stage99"] == "FAIL" and
                 report["outcome_class"] == "RESTORE_FAILED" and report["job_terminal"] and
                 terminal.get("initial_service_state") == initial_state and
                 type(terminal.get("restoration")) is dict and
                 terminal["restoration"].get("initial_state") == initial_state and
                 report["restoration_initial_running"] == running and
                 not report["restoration_verified"] and
                 not report["temporary_runtime_clean"] and
                 cleanup["cleanup_evidence"] == ["absent:absent:present"] and
                 not cleanup["start_wrapper_rc"], "NEGATIVE_ORIGINAL_STAGE90_REFUSAL_MISSING")
            initial, raw = store._snapshot("automated", job)
            path = store._jobdir("automated", job)
            need(store.pending() == [("automated", job)] and initial["state"] == initial_state and
                 initial == read_lab_snapshot(job, "lifecycle-snapshot.json") and
                 ((running and type(initial.get("bound_auto")) is dict and
                   initial["bound_auto"].get("owner_id") == previous_id) or
                  (not running and stopped_snapshot_valid(initial))) and
                 store._check_intents("automated", job, initial, raw, path) == expected_intents and
                 not (path / "lifecycle-restoration.json").exists() and
                 not (path / "lifecycle-final.json").exists(),
                 "NEGATIVE_PENDING_OBLIGATION_NOT_EXACT")
            def still_stopped():
                status = subprocess.run([str(SERVICE), "status"], capture_output=True,
                                        text=True, timeout=30, check=False)
                owned, foreign = s03.ipfw()
                return (status.returncode == 1 and not s03.engine_pids() and
                        not PID.exists() and not PID.is_symlink() and not owned and
                        foreign == before_foreign and JOURNAL.read_bytes() == before_wal and
                        CONFIG.read_bytes() == before_config)
            need(still_stopped(), "NEGATIVE_UNAUTHORIZED_ORDINARY_START")
            refusal = subprocess.run([str(SERVICE), "start"], capture_output=True,
                                     text=True, timeout=60, check=False)
            need(refusal.returncode == 69 and
                 "STRATEGY_LAB_DURABLE_PENDING_OR_UNVERIFIED" in refusal.stderr and
                 still_stopped() and store.pending() == [("automated", job)] and
                 store._check_intents("automated", job, initial, raw, path) == expected_intents,
                 "NEGATIVE_PUBLIC_START_NOT_BLOCKED")
            import hashlib
            boot = subprocess.run(["/sbin/sysctl", "-b", "kern.boot_id"],
                                  capture_output=True, timeout=5, check=False)
            need(boot.returncode == 0 and not boot.stderr and len(boot.stdout) == 16 and
                 any(boot.stdout) and initial.get("kernel_boot_id") == boot.stdout.hex() and
                 initial.get("common_journal_sha256") ==
                 hashlib.sha256(durable._bytes(json.loads(before_wal))).hexdigest(),
                 "C2_NATIVE_CAPTURE_CONTEXT_MISMATCH")
            print(marker + "_KERNEL_BOOT_ID=PASS", flush=True)
            verify_native_pending_context({"schema": 1, "pending": {
                "kind": "automated", "job": job, "initial_state": initial_state,
                "origin_sha256": hashlib.sha256(raw).hexdigest(),
                "intents": ["stop"] if running else []}})
            print(marker + "_PENDING_CONTEXT=PASS", flush=True)
            print(marker + "_PENDING=PASS", flush=True)
        # Only the test-owned socket has now been released, original installed
        # adapter restored byte-for-byte. One supported recovery, no retry.
        if not running:
            verify_native_cold_stopped_observer(initial, path)
            need(still_stopped() and store.pending() == [("automated", job)],
                 "C2_NATIVE_OBSERVER_CHANGED_OWNER")
        else:
            verify_native_c3_bound_observer("STOPPED", previous_id, initial, path, refuse=True)
            need(still_stopped() and store.pending() == [("automated", job)],
                 "C3_NATIVE_OBSERVER_CHANGED_OWNER")
        recovery = subprocess.run([str(SERVICE), "strategy-lab-recover", job],
                                  capture_output=True, text=True, timeout=240, check=False)
        need(recovery.returncode == 0, "NEGATIVE_GUARDED_RECOVERY_REFUSED:rc=" +
             str(recovery.returncode))
        status = subprocess.run([str(SERVICE), "status"], capture_output=True,
                                text=True, timeout=30, check=False)
        new_id = s03.current_owner()
        pids = s03.engine_pids()
        owned, foreign = s03.ipfw()
        final = read_lab_snapshot(job, "lifecycle-final.json")
        need(owned == before_owned and foreign == before_foreign
             and CONFIG.read_bytes() == before_config,
             "NEGATIVE_RECOVERY_CONFIG_OR_FIREWALL_CHANGED")
        if running:
            semantics = semantic_diagnostic(initial, final)
            need(status.returncode == 0 and type(new_id) is str and GEN.fullmatch(new_id) is not None
                 and new_id != previous_id and len(pids) == 1 and pids[0] != previous_pid
                 and PID.is_file() and not PID.is_symlink() and PID.read_text().strip() == str(pids[0])
                 and all(v is True for k, v in semantics.items() if k != "same_raw_args"),
                 "NEGATIVE_RECOVERY_SUCCESSOR_NOT_ATTESTED")
            verify_native_c3_bound_observer("RUNNING", new_id, final, path)
            need(s03.engine_pids() == pids and s03.current_owner() == new_id and
                 s03.ipfw() == (owned, foreign) and CONFIG.read_bytes() == before_config,
                 "C3_NATIVE_RUNNING_OBSERVER_CHANGED_OWNER")
        else:
            need(still_stopped() and new_id == previous_id and not pids and
                 stopped_snapshot_valid(final) and
                 initial["runtime_args_hash"] == final["runtime_args_hash"] and
                 initial["effective_config_hash"] == final["effective_config_hash"] and
                 store._check_intents("automated", job, initial, raw, path) == set(),
                 "NEGATIVE_RECOVERY_STOPPED_AUTOSTARTED_OR_DRIFTED")
        verify_durable_receipt(job, initial_state)
        verify_native_pending_context({"schema": 1, "pending": None})
        print(marker + "_GUARDED_RECOVERY=PASS", flush=True)
        return (new_id, pids[0]) if running else None


def stop_budget_self_test():
    """Exercise the actual sourced Stop wrapper, not a duplicated constant."""
    lifecycle = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab/lifecycle.sh"
    with tempfile.TemporaryDirectory() as tmp:
        timer = Path(tmp) / "timeout"
        timer.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\nexit 124\n")
        timer.chmod(0o700)
        env = dict(os.environ)
        env.pop("STRATEGY_LAB_STOP_TIMEOUT", None)
        env.pop("STRATEGY_LAB_RESTORE_TIMEOUT", None)
        env.update(STRATEGY_LAB_TIMEOUT_BIN=str(timer),
                   STRATEGY_LAB_SERVICE_SCRIPT="/bin/true")
        shell = '. "$1"; strategy_lab_timed_service_action stop "$STRATEGY_LAB_STOP_TIMEOUT"'
        for override, expected in ((None, "120"), ("2", "2")):
            if override is not None:
                env["STRATEGY_LAB_STOP_TIMEOUT"] = override
            check = subprocess.run(["/bin/sh", "-c", shell, "s13-budget", str(lifecycle)],
                                   env=env, capture_output=True, text=True, timeout=5)
            need(check.returncode == 124 and check.stdout.splitlines() ==
                 [expected, "/bin/true", "strategy-lab-stop"] and not check.stderr,
                 "STOP_BUDGET_OR_SINGLE_WRAPPER_RC_CHANGED")
    print("S13_NATIVE_LAB_STOP_BUDGET_SOURCE=PASS", flush=True)


def self_test():
    # Verify the exact installed-source injection anchors before provisioning.
    worker = (HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab_py/orchestrator.py").read_bytes()
    shell = (HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab/lifecycle.sh").read_bytes()
    for boundary in ("before-stop", "after-stop"):
        overlay = render_worker_crash(worker, boundary)
        need(overlay.count(b'os.kill(os.getpid(), __import__("signal").SIGKILL)') ==
             worker.count(b'os.kill(os.getpid(), __import__("signal").SIGKILL)') + 1,
             "CRASH_SELF_SIGNAL_NOT_UNIQUE")
    actual_source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab_py/late_containment.py"
    actual = actual_source.read_bytes()
    actual_overlay = render_worker_crash(actual, "after-start")
    actual_restore_dispatch_self_test(actual_source, actual_overlay)
    checked = subprocess.run(["/bin/sh", "-n"], input=render_after_start_boundary(shell),
                             capture_output=True, check=False)
    need(checked.returncode == 0, "CRASH_RECEIPT_OVERLAY_SYNTAX")
    c3_observer_diagnostic_self_test()
    stop_budget_self_test()
    stage90_rendezvous_self_test()
    semantic_diagnostic_self_test()
    stage20_diagnostic_self_test()
    stopped_acceptance_self_test()
    restore_diagnostic_self_test()
    need(GEN.fullmatch("f" * 32) is not None and
         GEN.fullmatch("z" * 32) is None and
         GEN.fullmatch("f" * 31) is None,
         "INVALID_EPOCH_ID_VALIDATOR")
    try:
        native_preflight()
    except Refused as exc:
        need(str(exc).endswith("DISPOSABLE_OPNSENSE_ONLY"),
             "NON_NATIVE_RUN_NOT_REFUSED")
    else:
        raise Refused("NON_NATIVE_RUN_ACCEPTED")
    stage = (HERE / "stage2-opnsense-schema3-native-lifecycle.py").read_text()
    marker = 'bound_lab = module("test-tz6v5-s13-bound-lab-native.py")'
    boundary = "    if start_preflight or start_physical:"
    need(stage.count(marker) == 1 and boundary in stage and
         0 <= stage.index(marker) < stage.index(boundary),
         "NATIVE_LAB_PROBE_AFTER_EARLY_RETURN")
    stopped = "bound_lab.verify_bound_stopped_lab(stopped_id)"
    stop_boundary = 'print("S13_NATIVE_AUTO_RESTART_STOPPED_NOOP=PASS"'
    explicit_start = 'print("S13_NATIVE_OPERATOR_START_AFTER_SCHEDULED_STOPPED=PASS"'
    need(stage.count(stopped) == 1 and stop_boundary in stage and explicit_start in stage and
         stage.index(stop_boundary) < stage.index(stopped) < stage.index(explicit_start) and
         'service_action("start")' not in stage[stage.index(stop_boundary):stage.index(stopped)],
         "STOPPED_LAB_NOT_BEFORE_EXPLICIT_START")
    negative_stopped = "bound_lab.verify_negative_stopped_lab("
    need(stage.count(negative_stopped) == 1 and
         stage.index(stopped) < stage.index(negative_stopped) < stage.index(explicit_start) and
         'service_action("start")' not in stage[stage.index(stopped):stage.index(negative_stopped)],
         "NEGATIVE_STOPPED_LAB_NOT_BEFORE_OPERATOR_START")
    print("S13_BOUND_LAB_NATIVE_PRECHECK=PASS")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        raise SystemExit("S13_BOUND_LAB_NATIVE=REFUSED_DIRECT_RUN")
