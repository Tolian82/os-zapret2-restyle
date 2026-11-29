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
            "lifecycle-snapshot.json", "lifecycle-final.json"):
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
    need(s03.acceptance(terminal) and s03.verified_physical_report(witnesses) and
         isinstance(new_id, str) and GEN.fullmatch(new_id) is not None and
         new_id != previous_id and current_pid is not None and
         current_pid != previous_pid,
         "STAGE90_99_OR_PHYSICAL_RESTORE_FAILED")
    print("S13_NATIVE_BOUND_LAB_RUNNING_RESTORED=PASS", flush=True)
    return new_id, current_pid


def self_test():
    semantic_diagnostic_self_test()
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
    print("S13_BOUND_LAB_NATIVE_PRECHECK=PASS")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        raise SystemExit("S13_BOUND_LAB_NATIVE=REFUSED_DIRECT_RUN")
