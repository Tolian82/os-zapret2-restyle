#!/usr/bin/env python3
"""Genuine early dvtws2 readiness loss on disposable OPNsense only."""
from __future__ import annotations
import ast
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
PID = Path("/var/run/dvtws2.pid")
ENGINE = "/usr/local/etc/zapret2/binaries/my/dvtws2"
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    obj = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(obj)
    return obj


def public_failure_matches(response, result):
    """Independent same-request HTTP oracle, not the production projector."""
    try:
        event = result["failure"]
        operation = result["detail"]["id"]
        code = {"no-live-pid": "ENGINE_START_NO_LIVE_PID",
                "stability-unverified": "ENGINE_START_STABILITY_UNVERIFIED"}[event["cause"]]
        if (result["phase"] != "activating" or
                set(result) != {"schema", "phase", "detail", "manifest", "failure"} or
                result["manifest"]["schema"] != 1 or result["manifest"]["generation"] != operation or
                result["detail"]["page"] != "strategies" or event["operation_id"] != operation or
                event["code"] != "ENGINE_START_UNVERIFIED" or event["exit_status"] is not None or
                event.get("stderr_code") is not None):
            return False
        digest = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
                                           ensure_ascii=True).encode("ascii")).hexdigest()
        expected = {"result": "failed", "applied": False, "requires_review": True,
                    "reason": "physical-activation-failed", "lifecycle_result": {
                        "schema": 1, "action": "apply", "operation_id": operation,
                        "code": code, "stage": "D16", "exit_status": 70,
                        "runtime_before": "UNKNOWN", "runtime_after": "UNKNOWN",
                        "active_generation": None, "verification": "uncertain",
                        "stderr_excerpt": None,
                        "log_ref": "original-shared-apply-journal:" + operation + ":" + digest}}
        return json.dumps(response, sort_keys=True, separators=(",", ":")) == json.dumps(
            expected, sort_keys=True, separators=(",", ":"))
    except (KeyError, TypeError, ValueError):
        return False


def real_native():
    s05a = load("s05b2b2_s05a", "tz6v5-s05a-status-json-native.py")
    s04 = s05a.s04
    s04.guest_gate("hot")
    s04.need(os.environ.get("GITHUB_ACTIONS") == "true" and
             os.environ.get("ZAPRET2_S05B2B2_DISPOSABLE_NATIVE") == "1",
             "S05B2B2_NOT_DISPOSABLE")
    clean = s04.load("s05b2b2_clean", "stage2-opnsense-real-native-clean-install.py")
    s04.install(clean)
    g03 = s04.load("s05b2b2_g03", "stage2-opnsense-g03-first-install.py")
    protected = s04.load("s05b2b2_stable", "stage5-native-protected-update.py")
    protected.seed_qualified_stable_tag_for_disposable_guest(g03, early_start=True)
    print("S14_NATIVE_D16_PHASE=UPSTREAM_SETUP", flush=True)
    s04.upstream()
    print("S14_NATIVE_D16_PHASE=PERSISTED_BASELINE", flush=True)
    g04 = s04.load("s05b2b2_g04", "stage2-opnsense-g04-native-runtime.py")
    model = g04.model()
    traffic = model.findtext("strategy/trafficargs") or ""
    hosts = model.findtext("hostlist/youtubedomains") or ""
    s04.need(traffic.count("--new") == 1 and len(hosts.splitlines()) == 10,
             "S05B2B2_BASELINE_UNQUALIFIED")
    print("S14_NATIVE_D16_PHASE=HTTPS_LOGIN", flush=True)
    voice = s04.load("s05b2b2_https", "stage2-opnsense-real-native-voice-http.py")
    web = voice.GuestHttps()
    voice.login(web)
    print("S14_NATIVE_D16_PHASE=HTTPS_BASELINE", flush=True)
    saved = web.api("GET", "/api/zapret/settings/get").get("zapret")
    s04.need(isinstance(saved, dict) and
             g04.same_gui_multiline(saved.get("strategy", {}).get("trafficargs"), traffic) and
             g04.same_gui_multiline(saved.get("hostlist", {}).get("youtubedomains"), hosts),
             "S05B2B2_INITIAL_HTTPS_CONFIG_CHANGED")
    print("S14_NATIVE_D16_PHASE=ORIGINAL_OWNER_BASELINE", flush=True)
    before_config = g04.CONFIG.read_bytes()
    before_foreign = g04.foreign_rules()
    before_process = s04.snapshot_process()
    s04.need(not PID.exists() and not JOURNAL.exists(),
             "S05B2B2_PREEXISTING_ORIGINAL_OWNER")

    # Test-only exact process termination, *never* on operator hardware.
    # Only after a live PIDfile and matching native absolute executable OS
    # argv, and only inside the explicit disposable guest gate.
    stop = threading.Event()
    witness = {"killed": False, "error": None}
    def fault():
        deadline = time.monotonic() + 150
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                # Match the qualified S11 disposable witness: a partial
                # pidfile and a not-yet-exec'd child are transient states.
                if not PID.is_file() or PID.is_symlink():
                    stop.wait(.025)
                    continue
                pid = PID.read_text("ascii").strip()
                if not re.fullmatch(r"[1-9][0-9]{1,9}", pid):
                    stop.wait(.025)
                    continue
                p = s04.run(["/bin/ps", "-ww", "-p", pid, "-o", "command="], timeout=8)
                lines = p.stdout.strip().splitlines()
                if (p.returncode or len(lines) != 1 or
                        not (lines[0] == ENGINE or lines[0].startswith(ENGINE + " ")) or
                        PID.read_text("ascii").strip() != pid or stop.is_set()):
                    stop.wait(.025)
                    continue
                os.kill(int(pid), signal.SIGTERM)
                witness["killed"] = True
                return
            except FileNotFoundError:
                stop.wait(.025)
                continue
            except ProcessLookupError:
                witness["error"] = "CHILD_ALREADY_GONE"
                return
            except Exception:
                witness["error"] = "WITNESS_UNAVAILABLE"
                return
        witness["error"] = "NO_REAL_NATIVE_START_WINDOW"

    print("S14_NATIVE_D16_PHASE=PHYSICAL_FAULT_AND_APPLY", flush=True)
    worker = threading.Thread(target=fault, daemon=True)
    worker.start()
    try:
        response = web.api("POST", "/api/zapret/settings/apply",
                           g04.g04_http_form(saved))
    finally:
        stop.set()
        worker.join(timeout=12)
    print("S14_NATIVE_D16_PHASE=PHYSICAL_FAULT_WITNESS", flush=True)
    # Finite evidence only. Never print HTTP payload, Config, PID, argv or
    # exception strings, and never turn a failed witness into acceptance.
    error = witness["error"]
    print("S14_NATIVE_D16_WITNESS=" + json.dumps({
        "killed": witness["killed"] is True,
        "error": error if error in (None, "CHILD_ALREADY_GONE",
                                     "WITNESS_UNAVAILABLE", "NO_REAL_NATIVE_START_WINDOW") else "UNKNOWN",
        "joined": not worker.is_alive(),
        "response_saved": response.get("result") == "saved",
        "requires_review": response.get("requires_review") is True,
        "physical_failure": response.get("reason") == "physical-activation-failed",
        "config_unchanged": g04.CONFIG.read_bytes() == before_config,
        "journal_present": JOURNAL.is_file(),
    }, sort_keys=True), flush=True)
    s04.need(not worker.is_alive() and witness["killed"] is True and witness["error"] is None,
             "S05B2B2_EARLY_FAULT_NOT_VERIFIED_" + str(witness["error"]))
    s04.need(response.get("result") != "saved",
             "S05B2B2_NATIVE_EARLY_ENGINE_TREATED_AS_SUCCESS")
    s04.need(g04.CONFIG.read_bytes() == before_config,
             "S05B2B2_CONFIG_CHANGED_ON_FAILED_START")
    if before_foreign is not None:
        s04.need(g04.foreign_rules() == before_foreign,
                 "S05B2B2_FOREIGN_IPFW_DRIFT")

    print("S14_NATIVE_D16_PHASE=ORIGINAL_WAL", flush=True)
    result = None
    for _ in range(12):
        if JOURNAL.is_file():
            try:
                candidate = json.loads(JOURNAL.read_bytes())
            except (ValueError, OSError):
                candidate = None
            if (type(candidate) is dict and candidate.get("phase") == "activating"
                    and isinstance(candidate.get("failure"), dict)):
                result = candidate
                break
        time.sleep(1)
    s04.need(result is not None and result["failure"]["code"] == "ENGINE_START_UNVERIFIED"
             and result["failure"]["cause"] in ("no-live-pid", "stability-unverified")
             and result["failure"]["exit_status"] is None
             and result["failure"]["operation_id"] == result["detail"]["id"],
             "S05B2B2_ORIGINAL_JOURNAL_RECEIPT_MISSING")
    print("S14_NATIVE_D16_PHASE=HTTP_WAL_MATCH", flush=True)
    s04.need(public_failure_matches(response, result), "S14_NATIVE_HTTP_D16_RECEIPT_MISMATCH")
    print("S14_NATIVE_HTTP_D16_WAL_MATCH=PASS", flush=True)
    print("S14_NATIVE_D16_PHASE=READONLY_STATUS", flush=True)
    before = s04.snapshot()
    status = s04.run([str(SERVICE), "status", "--json"], timeout=70)
    after = s04.snapshot()
    s04.need(before == after and status.returncode == 2,
             "S05B2B2_STATUS_NOT_READONLY_OR_INCOMPLETE")
    row = json.loads(status.stdout)
    error = row.get("last_error")
    s04.need(row.get("runtime_state") == "INCOMPLETE" and
             row.get("diagnostic_state") == "qualified" and
             type(error) is dict and error.get("code") == "ENGINE_START_UNVERIFIED"
             and error.get("stage") == "engine-start" and
             error.get("operation_id") == result["detail"]["id"] and
             error.get("exit_status") is None and error.get("stderr_excerpt") is None,
             "S05B2B2_UNQUALIFIED_JSON_DIAGNOSIS")
    s04.need(not any(s in status.stdout for s in ("--filter-", "token=",
             "/conf/config.xml", "127.0.0.1")),
             "S05B2B2_PRIVATE_DATA_LEAK")
    # A dependent proof in this same disposable VM: exercise the existing
    # public reconfigure dispatcher, never a private direct WAL mutation.
    # rc69 is the deliberate restored-without-new-Start result.
    print("S14_NATIVE_D16_PHASE=ORIGINAL_COLD_RECOVERY", flush=True)
    recovered = s04.run([str(SERVICE), "reconfigure"], timeout=180)
    expected_restored = {**result, "phase": "restored"}
    expected_restored.pop("failure")
    restored = json.loads(JOURNAL.read_bytes())
    s04.need(recovered.returncode == 69 and restored == expected_restored
             and g04.CONFIG.read_bytes() == before_config
             and s04.snapshot_process() == before_process and not PID.exists(),
             "S14_NATIVE_D16_ORIGINAL_RECOVERY_MISMATCH")
    if before_foreign is not None:
        s04.need(g04.foreign_rules() == before_foreign, "S14_NATIVE_D16_RECOVERY_FOREIGN_DRIFT")
    kernel = s04.run(["/sbin/ipfw", "-q", "list"], timeout=15)
    s04.need((kernel.returncode == 0 and not any(re.match(r"^190[0-9]{2}\s", line)
                 for line in kernel.stdout.splitlines())) or
             (kernel.returncode != 0 and before_foreign is None and
              s04.run(["/sbin/kldstat", "-q", "-m", "ipfw"], timeout=15).returncode != 0),
             "S14_NATIVE_D16_RECOVERY_OWNED_IPFW_REMAINS")
    print("S14_NATIVE_D16_ORIGINAL_COLD_RECOVERY=PASS", flush=True)
    return {"status": "PASS", "real_native_early_fault": True,
            "original_cold_recovery": True,
            "original_fd9_journal": True, "read_only_status": True,
            "same_request_http_wal_match": True,
            "exit_status_unknown": True,
            "foreign_rule_check": "verified" if before_foreign is not None else "not-applicable",
            "operator_device_touched": False}


def main(argv):
    if argv == ["--self-test"]:
        src = Path(__file__).read_text()
        ast.parse(src)
        assert "s04.guest_gate(\"hot\")" in src
        assert "ZAPRET2_S05B2B2_DISPOSABLE_NATIVE" in src
        assert "os.kill(int(pid), signal.SIGTERM)" in src
        operation = "a" * 32
        for cause, code in (("no-live-pid", "ENGINE_START_NO_LIVE_PID"),
                            ("stability-unverified", "ENGINE_START_STABILITY_UNVERIFIED")):
            event = {"operation_id": operation, "code": "ENGINE_START_UNVERIFIED",
                     "cause": cause, "exit_status": None}
            result = {"schema": 1, "detail": {"id": operation, "page": "strategies"},
                      "manifest": {"schema": 1, "generation": operation},
                      "phase": "activating", "failure": event}
            digest = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            row = {"schema": 1, "action": "apply", "operation_id": operation, "code": code,
                   "stage": "D16", "exit_status": 70, "runtime_before": "UNKNOWN",
                   "runtime_after": "UNKNOWN", "active_generation": None, "verification": "uncertain",
                   "stderr_excerpt": None, "log_ref": "original-shared-apply-journal:" + operation + ":" + digest}
            reply = {"result": "failed", "applied": False, "requires_review": True,
                     "reason": "physical-activation-failed", "lifecycle_result": row}
            assert public_failure_matches(reply, result)
            for key, value in (("schema", True), ("action", "voice-apply"), ("operation_id", "b"*32),
                               ("code", "IPFW_ATTACH_FAILED"), ("exit_status", 0), ("runtime_after", "STOPPED"),
                               ("verification", "verified"), ("stderr_excerpt", "private"), ("log_ref", "other")):
                assert not public_failure_matches({**reply, "lifecycle_result": {**row, key: value}}, result)
            assert not public_failure_matches({**reply, "applied": True}, result)
            for phase in ("restored", "requires-review", "committed"):
                assert not public_failure_matches(reply, {**result, "phase": phase})
            assert not public_failure_matches(reply, {**result, "manifest": {"schema": 2, "generation": operation}})
            assert not public_failure_matches(reply, {**result, "previous": {"id": "b"*32}})
            assert not public_failure_matches(reply, {**result, "failure": {**event, "operation_id": "b"*32}})
        print("S14_NATIVE_HTTP_D16_ORACLE_SOURCE=PASS")
        print("S05B2B2_SOURCE_GATE=PASS")
        return 0
    if argv != ["hot"]:
        return 64
    try:
        print("S05B2B2_NATIVE=" + json.dumps(real_native(), sort_keys=True))
        return 0
    except Exception as exc:
        # NO arbitrary native stderr/log/source strings to CI output.
        label = "UNQUALIFIED_NATIVE_FAILURE"  # never echo exception payload
        print("S05B2B2_NATIVE=REFUSED:" + label, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
