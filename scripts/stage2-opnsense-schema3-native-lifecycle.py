#!/usr/bin/env python3
"""TZ6v4 disposable installed OPNsense schema3 canary: real FD9 service lifecycle.

NEVER run on the owner's firewall. This uses the physical official-Mk package
and actual pinned dvtws2, via the ordinary root shared-apply-run envelope and
operator Stop/Start/Restart commands. It does NOT simulate the process or
FD census, invent network discoveries, bypass Config, or write IPFW directly.

The CI-only opt-in is deliberately NOT a production feature. Refuse all other
platforms/contexts. --native-crash proves the original worker dies after a
physically fsynced native-N archive and ordinary Boot replays its immutable
intent. This is not a hardware power cut or positive ISP DPI test.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
CONFIG = Path("/conf/config.xml")
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
ENGINE = Path("/usr/local/etc/zapret2/binaries/my/dvtws2")
ACTIVE = Path("/usr/local/etc/zapret2/runtime-v2")
PID = Path("/var/run/dvtws2.pid")
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")
EPOCHS = Path("/var/db/zapret2/auto-detect-epochs")
PRODUCERS = Path("/var/db/zapret2-auto-detect")
NEEDED_ENV = {
    "GITHUB_ACTIONS": "true",
    "ZAPRET2_NATIVE_BUILD_CI": "1",
    "ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE": "1",
    "ZAPRET2_TZ6V4_SCHEMA3_NATIVE_TRIAL": "1",
}


class Refused(RuntimeError):
    pass


def require(test: bool, error: str) -> None:
    if not test:
        raise Refused(error)


def module(filename: str):
    spec = importlib.util.spec_from_file_location(
        "tz6v4_" + filename.replace(".", "_").replace("-", "_"),
        HERE / filename)
    require(spec is not None and spec.loader is not None, "CANARY_IMPORT_MISSING")
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def command(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), capture_output=True, text=True,
                          timeout=timeout, check=False)


def envelope(fields: dict, baseline: str) -> str:
    require(isinstance(fields, dict) and isinstance(baseline, str),
            "CANARY_INVALID_NATIVE_REQUEST")
    raw = json.dumps({
        "page": "strategies", "fields": fields,
        "sync": {"telegramips_baseline": baseline},
    }, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    value = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    require(len(value) <= 65536 and re.fullmatch(r"[A-Za-z0-9_-]+", value),
            "CANARY_REQUEST_TOO_LARGE")
    return value


# Manual Strategies-owned HOSTLIST fields, not Voice-owned IPSET fields.
# Explicit selector prevents Target Mode from attaching the inactive list.
MANAGED_SEED_STRATEGY = "--filter-tcp=443\n<HOSTLIST:youtube>\n--lua-desync=fake"
MANAGED_LIST_CASES = (("hostlist-youtube.txt", "youtubedomains", "example.com", "example.org", "RELOAD"),
                      ("hostlist-user.txt", "userdomains", "example.net", "example.com", "SAVE_ONLY"))


def managed_list_seed():
    return {"strategy":{"trafficargs":MANAGED_SEED_STRATEGY},
            "hostlist":{field:before for _,field,before,_,_ in MANAGED_LIST_CASES}}


def render_running_activated_exit(original: bytes) -> bytes:
    """Disposable-only PHP worker exit after original ACTIVATED, before save."""
    anchor = "                if ($runningBound && $mode === 'begin-managed-config-save-locked') {\n                    return self::originalLockedFileEvidence(\n                        $config, $id, 'write-running-bound-handoff-locked', $digest, null, null, $queueStream)\n                        === ['result'=>'activated', 'id'=>$id];\n                }"
    replacement = "                if ($runningBound && $mode === 'begin-managed-config-save-locked') {\n                    $activated = self::originalLockedFileEvidence(\n                        $config, $id, 'write-running-bound-handoff-locked', $digest, null, null, $queueStream)\n                        === ['result'=>'activated', 'id'=>$id];\n                    if ($activated) {\n                        fwrite(STDERR, \"S13_DISPOSABLE_EXIT_AFTER_ACTIVATED\\n\");\n                        exit(86);\n                    }\n                    return $activated;\n                }"
    source = original.decode("utf-8")
    require(source.count(anchor) == 1 and
            "S13_DISPOSABLE_EXIT_AFTER_ACTIVATED" not in source,
            "S13_RUNNING_ACTIVATED_FAULT_ANCHOR_REFUSED")
    return source.replace(anchor, replacement).encode("utf-8")


def render_running_saved_exit(original: bytes) -> bytes:
    """Exit original PHP after save and fresh model readback, before WAL confirmation."""
    anchor = "                if ($runningBound && $mode === 'confirm-managed-config-save-locked') {\n                    return self::originalLockedFileEvidence(\n                        $config, $id, 'confirm-running-bound-config-locked',\n                        hash('sha256', $digest . \"\\0\" . $candidate), null, null, $queueStream)\n                        === ['result'=>'committed', 'id'=>$id];\n                }"
    replacement = "                if ($runningBound && $mode === 'confirm-managed-config-save-locked') {\n                    fwrite(STDERR, \"S13_DISPOSABLE_EXIT_AFTER_CONFIG_SAVE\\n\");\n                    exit(86);\n                    return self::originalLockedFileEvidence(\n                        $config, $id, 'confirm-running-bound-config-locked',\n                        hash('sha256', $digest . \"\\0\" . $candidate), null, null, $queueStream)\n                        === ['result'=>'committed', 'id'=>$id];\n                }"
    source = original.decode("utf-8")
    require(source.count(anchor) == 1 and
            "S13_DISPOSABLE_EXIT_AFTER_CONFIG_SAVE" not in source,
            "S13_RUNNING_SAVED_FAULT_ANCHOR_REFUSED")
    return source.replace(anchor, replacement).encode("utf-8")


def render_stopped_retired_activated_exit(original: bytes) -> bytes:
    """Disposable-only exit after original stopped cutover, before Config save."""
    anchor = """                if ($stoppedBound && $mode === 'begin-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, 'write-stopped-bound-handoff-locked', $digest, null, null, $queueStream)
                        === ['result'=>'activated', 'id'=>$id];
                }"""
    replacement = """                if ($stoppedBound && $mode === 'begin-managed-config-save-locked') {
                    $activated = self::originalLockedFileEvidence(
                        $config, $id, 'write-stopped-bound-handoff-locked', $digest, null, null, $queueStream)
                        === ['result'=>'activated', 'id'=>$id];
                    if ($activated) {
                        fwrite(STDERR, "S13_DISPOSABLE_RETIRED_EXIT_AFTER_ACTIVATED\\n");
                        exit(86);
                    }
                    return $activated;
                }"""
    source = original.decode("utf-8")
    require(source.count(anchor) == 1 and
            "S13_DISPOSABLE_RETIRED_EXIT_AFTER_ACTIVATED" not in source,
            "S13_RETIRED_ACTIVATED_FAULT_ANCHOR_REFUSED")
    return source.replace(anchor, replacement).encode("utf-8")


def render_stopped_retired_saved_exit(original: bytes) -> bytes:
    """Disposable-only exit after original stopped Config save, before confirmation."""
    anchor = """                if ($stoppedBound && $mode === 'confirm-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, 'confirm-stopped-bound-config-locked',
                        hash('sha256', $digest . "\\0" . $candidate), null, null, $queueStream)
                        === ['result'=>'committed', 'id'=>$id];
                }"""
    replacement = anchor.replace(
        "                    return self::originalLockedFileEvidence(",
        '                    fwrite(STDERR, "S13_DISPOSABLE_RETIRED_EXIT_AFTER_CONFIG_SAVE\\n");\n'
        "                    exit(86);\n"
        "                    return self::originalLockedFileEvidence(", 1)
    source = original.decode("utf-8")
    require(source.count(anchor) == 1 and
            "S13_DISPOSABLE_RETIRED_EXIT_AFTER_CONFIG_SAVE" not in source,
            "S13_RETIRED_SAVED_FAULT_ANCHOR_REFUSED")
    return source.replace(anchor, replacement).encode("utf-8")


def render_changed_auto_exit(original: bytes, *, after_save: bool) -> bytes:
    """Fault overlay for the two original changed-Auto Config callbacks only."""
    before = """                        return self::originalLockedFileEvidence($config,$id,'write-changed-auto-handoff-locked',
                            $digest,null,null,$queueStream) === ['result'=>'activated','id'=>$id];"""
    after = r"""                        return self::originalLockedFileEvidence($config,$id,'confirm-changed-auto-config-locked',
                            hash('sha256',$digest . "\0" . $snapshot),null,null,$queueStream) === ['result'=>'committed','id'=>$id];"""
    marker = "S13_DISPOSABLE_CHANGED_AUTO_"
    if after_save:
        anchor = after
        replacement = r"""                        clearstatcache(true, '/conf/config.xml');
                        $ci_stat = stat('/conf/config.xml');
                        $ci_pid = trim((string)file_get_contents('/var/run/dvtws2.pid'));
                        fwrite(STDERR, 'S13_DISPOSABLE_CHANGED_AUTO_AFTER_SAVE=' . $ci_pid . ':' .
                            $ci_stat['ino'] . ':' . hash_file('sha256','/conf/config.xml') . "\n");
                        exit(86);
""" + anchor
    else:
        anchor = before
        replacement = anchor.replace("return self::", "$activated = self::", 1) + r"""
                        if ($activated) {
                            fwrite(STDERR, "S13_DISPOSABLE_CHANGED_AUTO_BEFORE_SAVE\n");
                            exit(86);
                        }
                        return $activated;"""
    source = original.decode("utf-8")
    require(source.count(anchor) == 1 and marker not in source,
            "S13_CHANGED_AUTO_FAULT_ANCHOR_REFUSED")
    return source.replace(anchor, replacement).encode("utf-8")


def s14_public_restart_failure_receipt(lines, restored_wal, *, validator):
    """Match the exact original refusal plus authenticated optional D16 receipt.

    The canonical original FD9 service prints a refusal and then, if the
    original WAL contains its typed event, the PHP reply after the refusal.
    Both terminal lines must agree with the original read-only WAL validator.
    No unchecked JSON payload or post-failure success can be admitted.
    """
    refusal_prefix = "zapret-api-lifecycle-v1:restart:refused:"
    diagnostic_prefix = "zapret-api-lifecycle-diagnostic-v1="
    allowed = frozenset(("engine-start-no-live-pid",
                         "engine-start-stability-unverified",
                         "ipfw-attach-failed"))
    if (type(lines) is not list or not lines or
            not all(type(line) is str for line in lines) or
            type(restored_wal) is not dict):
        return False
    if type(restored_wal.get("saved_start_failure")) is not dict:
        return (not any(line.startswith(diagnostic_prefix) for line in lines)
                and lines[-1] in {refusal_prefix + marker for marker in allowed}
                and lines.count(lines[-1]) == 1)
    if (len(lines) < 2 or not lines[-1].startswith(diagnostic_prefix) or
            sum(line.startswith(diagnostic_prefix) for line in lines) != 1):
        return False
    payload = lines[-1][len(diagnostic_prefix):]
    if not 0 < len(payload) <= 1024 or not payload.isascii():
        return False
    try:
        # Original validator reconstructs the exact JSON from the existing
        # restored WAL, checks its event and typed lifecycle projection,
        # and requires a canonical one-line wire reply. Never accept a raw
        # response solely because it parses as JSON.
        marker = validator(payload.encode("ascii"),
                           restored_wal["detail"]["id"],
                           reader=lambda: restored_wal)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        return False
    return (marker in allowed and lines[-2] == refusal_prefix + marker and
            lines.count(refusal_prefix + marker) == 1 and
            sum(line.startswith(refusal_prefix) for line in lines) == 1)


def self_test() -> None:
    # Native late-Start error must retain BOTH canonical refusal and
    # finite authenticated diagnostic (not just last-line comparison).
    sample_id = "a" * 32
    summary = retirement_checkpoint_summary({"phase": "committed",
        "detail": {"id": sample_id, "page": "strategies"},
        "stop_cleanup": {"operation_id": sample_id, "stage": "cleanup", "private": "secret"}}, sample_id)
    require(summary == {"committed_owner_matches": True, "stop_cleanup_present": True,
        "stop_cleanup_owner_matches": True, "stop_cleanup_stage_matches": True,
        "stop_force_present": False}, "CANARY_RETIREMENT_CHECKPOINT_SUMMARY_SELFTEST")
    require(not any(retirement_checkpoint_summary({}, sample_id).values()) and
        not retirement_checkpoint_summary({"stop_cleanup": {"operation_id": "foreign"}}, sample_id)["stop_cleanup_owner_matches"],
        "CANARY_RETIREMENT_CHECKPOINT_MISMATCH_SELFTEST")
    sample_wal = {"detail": {"id": sample_id}, "saved_start_failure": {
        "schema": 1, "code": "ENGINE_START_UNVERIFIED",
        "cause": "no-live-pid", "operation_id": sample_id}}
    sample_payload = '{"result":"saved-start-restored-failure"}'
    valid_last = "zapret-api-lifecycle-diagnostic-v1=" + sample_payload
    valid_refusal = "zapret-api-lifecycle-v1:restart:refused:engine-start-no-live-pid"
    valid_lines = ["native-common-stopped=" + sample_id,
                   valid_refusal, valid_last]
    def source_validator(raw, operation, *, reader):
        if (raw != sample_payload.encode("ascii") or
                operation != sample_id or reader() != sample_wal):
            raise ValueError("S14_RESTART_SOURCE_DIAGNOSTIC_REFUSED")
        return "engine-start-no-live-pid"
    require(s14_public_restart_failure_receipt(
                valid_lines, sample_wal, validator=source_validator),
            "S14_RESTART_SOURCE_EXTENDED_RECEIPT_VALID")
    invalid_receipts = (
        valid_lines[:-1],
        [valid_lines[0], valid_last, valid_refusal],
        valid_lines + [valid_last],
        [valid_lines[0], valid_refusal,
         valid_last.replace("saved-start-restored-failure", "wrong")],
        [valid_lines[0], valid_refusal.replace("no-live-pid",
                                            "stability-unverified"), valid_last],
        [valid_lines[0], valid_refusal, valid_last + " "],
        [valid_lines[0], valid_refusal, valid_last + "x" * 1100],
        [valid_lines[0], valid_refusal, valid_last + "\\u0430"],
    )
    for bad in invalid_receipts:
        require(not s14_public_restart_failure_receipt(
                    bad, sample_wal, validator=source_validator),
                "S14_RESTART_SOURCE_EXTENDED_RECEIPT_FALSE_ACCEPT")
    require(s14_public_restart_failure_receipt(
                [valid_lines[0], valid_refusal], {"detail": {"id": sample_id}},
                validator=source_validator) and
            not s14_public_restart_failure_receipt(
                [valid_lines[0], valid_refusal, valid_last],
                {"detail": {"id": sample_id}}, validator=source_validator),
            "S14_RESTART_SOURCE_LEGACY_RECEIPT_MISMATCH")
    print("S14_RESTART_TYPED_TERMINAL_SOURCE=PASS", flush=True)
    for label in ("before", "after"):
        script = render_reboot_observer(label)
        require(subprocess.run(["/bin/sh", "-n"], input=script, capture_output=True,
                               timeout=15, check=False).returncode == 0 and
                script.index(b".entered") < script.index(b"sysctl") <
                script.index(b".wal.rc") < script.index(b".done") and
                b"set -e" not in script and b"configctl" not in script,
                "S13_REBOOT_PASSIVE_DIAGNOSTIC_SELFTEST")
    # Reusable TNAS and the disposable reboot mode must never coexist.
    for scope in ({"running_auto_reusable": True}, {"running_auto_diagnostic": True}):
        try:
            execute(running_auto_change=True, running_auto_recovery_fault=True,
                    running_auto_recovery_reboot=True, **scope)
        except Refused as error:
            require(str(error) == "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT",
                    "S13_REBOOT_MODE_CONFLICT_WRONG_REASON")
        else:
            raise Refused("S13_REBOOT_MODE_CONFLICT_ACCEPTED")
    require(reboot_firewall_parts("19000 allow ip from any to any\n65535 allow ip from any to any") ==
            (["19000 allow ip from any to any"], ["65535 allow ip from any to any"]),
            "S13_REBOOT_IPFW_PARTITION_SELFTEST")
    for invalid in ("", "bad rule", "19000 allow ip from any to any"):
        try:
            reboot_firewall_parts(invalid)
        except Refused:
            pass
        else:
            raise Refused("S13_REBOOT_IPFW_PARTITION_ACCEPTED_INVALID")
    encoded = envelope(
        {"general": {"waninterface": "lo0", "enabled": "1"},
         "hostlist": {"mode": "auto"}}, "")
    decoded = json.loads(base64.urlsafe_b64decode(
        encoded + "=" * (-len(encoded) % 4)))
    require(list(decoded) == ["page", "fields", "sync"] and
            decoded["page"] == "strategies" and
            decoded["fields"]["hostlist"]["mode"] == "auto" and
            decoded["sync"] == {"telegramips_baseline": ""},
            "CANARY_ENVELOPE_ROUNDTRIP_INVALID")
    backend = HERE.parent / ("src/opnsense/scripts/OPNsense/Zapret/"
                             "backend/auto_detect_learning_retirement.py")
    require(backend.is_file(), "CANARY_ORIGINAL_BACKEND_SOURCE_MISSING")
    patched = _render_native_fault_overlay(backend.read_bytes(), "a" * 32)
    require(b"ZAPRET2_TZ6V4_INJECT_RETIRE_CRASH" in patched and
            b"os._exit(86)" in patched,
            "CANARY_DISPOSABLE_OVERLAY_PROJECTION_INVALID")
    php_source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php"
    original_php = php_source.read_bytes()
    stopped_overlay = render_stopped_retired_activated_exit(original_php)
    require(stopped_overlay.count(b"S13_DISPOSABLE_RETIRED_EXIT_AFTER_ACTIVATED") == 1 and
            stopped_overlay.count(b"exit(86);") == original_php.count(b"exit(86);") + 1,
            "S13_RETIRED_ACTIVATED_FAULT_PROJECTION_INVALID")
    try:
        render_stopped_retired_activated_exit(stopped_overlay)
    except Refused:
        pass
    else:
        raise Refused("S13_RETIRED_ACTIVATED_DOUBLE_OVERLAY_ACCEPTED")
    retired_saved_overlay = render_stopped_retired_saved_exit(original_php)
    require(retired_saved_overlay.count(b"S13_DISPOSABLE_RETIRED_EXIT_AFTER_CONFIG_SAVE") == 1 and
            retired_saved_overlay.count(b"exit(86);") == original_php.count(b"exit(86);") + 1 and
            b"S13_DISPOSABLE_RETIRED_EXIT_AFTER_ACTIVATED" not in retired_saved_overlay,
            "S13_RETIRED_SAVED_FAULT_PROJECTION_INVALID")
    try:
        render_stopped_retired_saved_exit(retired_saved_overlay)
    except Refused:
        pass
    else:
        raise Refused("S13_RETIRED_SAVED_DOUBLE_OVERLAY_ACCEPTED")
    for after_save, marker in ((False, b"S13_DISPOSABLE_CHANGED_AUTO_BEFORE_SAVE"),
                               (True, b"S13_DISPOSABLE_CHANGED_AUTO_AFTER_SAVE=")):
        changed_overlay = render_changed_auto_exit(original_php, after_save=after_save)
        require(changed_overlay.count(marker) == 1 and
                changed_overlay.count(b"exit(86);") == original_php.count(b"exit(86);") + 1,
                "S13_CHANGED_AUTO_FAULT_PROJECTION_INVALID")
        for second in (False, True):
            try:
                render_changed_auto_exit(changed_overlay, after_save=second)
            except Refused:
                pass
            else:
                raise Refused("S13_CHANGED_AUTO_DOUBLE_OVERLAY_ACCEPTED")
    overlay_php = render_running_activated_exit(original_php)
    require(overlay_php.count(b"S13_DISPOSABLE_EXIT_AFTER_ACTIVATED") == 1 and
            overlay_php.count(b"exit(86);") == original_php.count(b"exit(86);") + 1,
            "S13_RUNNING_ACTIVATED_FAULT_PROJECTION_INVALID")
    try:
        render_running_activated_exit(overlay_php)
    except Refused:
        pass
    else:
        raise Refused("S13_RUNNING_ACTIVATED_DOUBLE_OVERLAY_ACCEPTED")
    saved_overlay = render_running_saved_exit(original_php)
    require(saved_overlay.count(b"S13_DISPOSABLE_EXIT_AFTER_CONFIG_SAVE") == 1 and
            saved_overlay.count(b"exit(86);") == original_php.count(b"exit(86);") + 1 and
            b"S13_DISPOSABLE_EXIT_AFTER_ACTIVATED" not in saved_overlay,
            "S13_RUNNING_SAVED_FAULT_PROJECTION_INVALID")
    try:
        render_running_saved_exit(saved_overlay)
    except Refused:
        pass
    else:
        raise Refused("S13_RUNNING_SAVED_DOUBLE_OVERLAY_ACCEPTED")
    service_source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
    fault_overlay = render_running_auto_prepared_interruption(service_source.read_bytes())
    require(fault_overlay.count(b"S13_DISPOSABLE_RUNNING_AUTO_CHANGE_BIND_REFUSAL") == 1 and
            fault_overlay.count(b"S13_DISPOSABLE_RUNNING_AUTO_RECOVERY_PREPARED") == 1 and
            subprocess.run(["/bin/sh","-n"], input=fault_overlay, capture_output=True,
                           timeout=15, check=False).returncode == 0,
            "S13_RUNNING_AUTO_PREPARED_FAULT_PROJECTION")
    try:
        render_running_auto_prepared_interruption(fault_overlay)
    except Refused:
        pass
    else:
        raise Refused("S13_RUNNING_AUTO_PREPARED_DOUBLE_OVERLAY_ACCEPTED")
    late_source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_effective_known.py"
    for phase in ("activating", "activated", "activated-reconciled", "epoch-finalizing"):
        late = render_running_auto_late_interruption(late_source.read_bytes(), phase)
        marker = ("S13_DISPOSABLE_LATE_RECOVERY_" + phase.upper().replace("-", "_")).encode("ascii")
        require(late.count(marker) == 2, "S13_LATE_RECOVERY_OVERLAY_PROJECTION")
        try:
            render_running_auto_late_interruption(late, phase)
        except Refused:
            pass
        else:
            raise Refused("S13_LATE_RECOVERY_DOUBLE_OVERLAY")
    # A local import inside execute() shadows the module-level clock
    # even on a different branch and breaks this native failure watcher.
    require("time" not in execute.__code__.co_cellvars,
            "CANARY_NATIVE_EARLY_EXIT_CLOCK_SCOPE_SHADOWED")
    # Current Normal range differs from legacy G04's 19000..19010.
    rows = ["18999 allow ip from any to any", "19000 divert 989 ip from any to any",
            "19010 divert 989 ip from any to any", "19011 divert 989 ip from any to any",
            "19099 divert 989 ip from any to any", "19100 allow ip from any to any",
            "19131 allow ip from any to any", "19140 allow ip from any to any",
            "19200 allow ip from any to any", "65535 deny ip from any to any"]
    owned, foreign = stopped_list_rule_scope(rows)
    require(owned == rows[1:5] and foreign == rows[:1] + rows[5:],
            "CANARY_STOPPED_LIST_NORMAL_INTERVAL_WRONG")
    require(stopped_list_rule_scope(rows[-1:]) == ([], rows[-1:]),
            "CANARY_STOPPED_LIST_DEFAULT_ONLY_WRONG")
    counter = "65535 count ip from any to any not // orphaned dynamic states counter"
    tail = [counter, rows[-1]]
    require(stopped_list_rule_scope(rows[:-1] + tail) == (owned, rows[:1] + rows[5:-1] + tail)
            and stopped_list_default_tail(tail)
            and stopped_list_default_tail([counter, "65535 allow ip from any to any"])
            and not stopped_list_default_tail(rows[:1] + tail),
            "CANARY_STOPPED_LIST_FREEBSD15_DEFAULT_TAIL_WRONG")
    for invalid in ([], ["unreadable"], ["19000"], ["65536 allow ip from any to any"],
                    rows[:-1], rows + rows[-1:], [counter], tail[::-1],
                    [counter, counter, rows[-1]], ["65535 count ip from any to any", rows[-1]]):
        try:
            stopped_list_rule_scope(invalid)
        except Refused:
            pass
        else:
            raise Refused("CANARY_STOPPED_LIST_INVALID_CENSUS_ACCEPTED")
    print("TZ6V4_SCHEMA3_NATIVE_SOURCE=PASS")


def native_root() -> str:
    require(sys.platform.startswith("freebsd") and os.geteuid() == 0 and
            Path("/usr/local/opnsense").is_dir() and
            all(os.environ.get(k) == v for k, v in NEEDED_ENV.items()) and
            os.environ.get("ZAPRET2_STAGE2_REAL_CLEAN_INSTALL") == "1" and
            os.environ.get("ZAPRET2_G04_DISPOSABLE_NATIVE") == "1" and
            os.environ.get("ZAPRET2_STAGE0_DISPOSABLE_OFFICIAL_MK") == "1",
            "NOT_DISPOSABLE_OPNSENSE_SCHEMA3_NATIVE_TRIAL")
    sha = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
    require(re.fullmatch(r"[0-9a-f]{40}", sha) is not None,
            "CANARY_EXACT_SOURCE_SHA_UNAVAILABLE")
    return sha


def _running_status_failure_diagnostic(status: subprocess.CompletedProcess) -> dict:
    """Fail-only bounded native counters; no raw stderr, argv, PID or journal."""
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid")

    def pidfile(path: Path) -> tuple[bool, bool, bool]:
        if not path.is_file() or path.is_symlink():
            return (False, path.is_symlink(), False)
        try:
            raw = path.read_text(encoding="ascii").strip()
            pid = int(raw) if raw.isdecimal() else 0
            if pid <= 1:
                return (True, False, False)
            os.kill(pid, 0)  # Existence probe ONLY, no signal.
            return (True, False, True)
        except (OSError, UnicodeError, ValueError):
            return (True, False, False)

    stdout = status.stdout.strip() if isinstance(status.stdout, str) else ""
    state = ("ready" if stdout == "zapret is running"
             else "stopped" if stdout == "zapret is not running"
             else "incomplete" if stdout == "zapret is in an incomplete runtime state"
             else "other")
    phase = "unavailable"
    try:
        if JOURNAL.is_file() and not JOURNAL.is_symlink():
            document = json.loads(JOURNAL.read_text())
            value = document.get("phase")
            phase = value if value in (
                "committed", "restored", "prepared", "activating",
                "activated", "config-saved", "requires-review") else "other"
    except (OSError, UnicodeError, ValueError, TypeError):
        pass
    processes = command("/bin/ps", "-ax", "-o", "pid=", "-o", "command=", timeout=15)
    count = -1
    if processes.returncode == 0 and isinstance(processes.stdout, str):
        count = sum(1 for row in processes.stdout.splitlines()
                    if re.match(r"^\s*[0-9]+\s+", row)
                    and row.split(None, 1)[1].startswith(str(ENGINE) + " "))
    return {
        "status_rc": status.returncode if type(status.returncode) is int else -1,
        "status_state": state,
        "stderr_empty": status.stderr == "",
        "pidfile": pidfile(PID),
        "monitor_pidfile": pidfile(monitor),
        "actual_engine_process_count": count,
        "committed_journal_phase": phase,
    }


def check_process(expected_running: bool) -> int | None:
    status = command(str(SERVICE), "status", timeout=60)
    if expected_running:
        if status.returncode != 0 or "zapret is running" not in status.stdout:
            print("S13_NATIVE_RUNNING_STATUS_DIAGNOSTIC=" + json.dumps(
                _running_status_failure_diagnostic(status), sort_keys=True),
                flush=True)
        require(status.returncode == 0 and "zapret is running" in status.stdout,
                "CANARY_NATIVE_RUNNING_STATUS_REFUSED")
        require(PID.is_file() and not PID.is_symlink() and
                PID.read_text().strip().isdigit(),
                "CANARY_NATIVE_PID_MISSING")
        pid = int(PID.read_text().strip())
        require(pid > 1, "CANARY_PID_INVALID")
    else:
        require(status.returncode == 1 and
                "not running" in status.stdout and not PID.exists(),
                "CANARY_NATIVE_STOPPED_STATUS_REFUSED")
        pid = None
    ps = command("/bin/ps", "-ax", "-o", "pid=", "-o", "command=", timeout=15)
    require(ps.returncode == 0, "CANARY_GLOBAL_PROCESS_CENSUS_FAILED")
    actual = []
    for row in ps.stdout.splitlines():
        fields = row.strip().split(None, 1)
        if (len(fields) == 2 and fields[0].isdigit() and
                (fields[1] == str(ENGINE) or
                 fields[1].startswith(str(ENGINE) + " "))):
            actual.append(int(fields[0]))
    require(actual == ([pid] if expected_running else []),
            "CANARY_REAL_DVTWS2_OWNER_OR_CENSUS_CHANGED")
    return pid


def committed_id() -> str:
    require(JOURNAL.is_file() and not JOURNAL.is_symlink(),
            "CANARY_SHARED_APPLY_JOURNAL_MISSING")
    st = JOURNAL.lstat()
    require(st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o600 and
            st.st_nlink == 1, "CANARY_UNTRUSTED_SHARED_JOURNAL")
    receipt = json.loads(JOURNAL.read_text())
    detail = receipt.get("detail")
    require(receipt.get("phase") == "committed" and
            isinstance(detail, dict) and detail.get("page") == "strategies" and
            isinstance(detail.get("id"), str) and
            re.fullmatch(r"[0-9a-f]{32}", detail["id"]),
            "CANARY_NOT_ORIGINAL_COMMITTED_SHARED_APPLY")
    return detail["id"]


def schema3_receipts(generation: str, pid: int) -> tuple[list[dict], int]:
    path = ACTIVE / "auto-detect-generation.json"
    require(path.is_file() and not path.is_symlink(),
            "CANARY_ACTIVE_NATIVE_SCHEMA3_MAP_MISSING")
    mapping = json.loads(path.read_text())
    learning = [x for x in mapping.get("profiles", [])
                if isinstance(x, dict) and x.get("role") == "learning"]
    require(mapping.get("schema") == 3 and mapping.get("generation") == generation and
            mapping.get("activation_authorized") is True and
            1 <= len(learning) <= 255 and
            all(x.get("auto_inbox") == str(
                PRODUCERS / ("learning-" + generation + "-" +
                             str(x.get("native_number")) + ".txt"))
                for x in learning),
            "CANARY_SCHEMA3_NATIVE_MAP_NOT_LEARNING")
    args = (ACTIVE / "dvtws.args").read_text()
    require(args.count("--hostlist-auto=") == len(learning) and
            "--hostlist-auto-debug=" in args and
            "--hostlist-auto=" in args and
            "--filter-tcp=" in args,
            "CANARY_NATIVE_LAUNCH_ARGV_NOT_MULTI_INBOX")
    receipt_dir = EPOCHS / generation
    pretraffic = json.loads((receipt_dir / "pretraffic.json").read_text())
    epoch = json.loads((receipt_dir / "epoch.json").read_text())
    require(pretraffic.get("schema") == 3 and
            epoch.get("schema") == 3 and epoch.get("owner_pid") == pid and
            epoch.get("generation") == generation and
            len(pretraffic.get("learning", [])) == len(learning) and
            len(pretraffic.get("files", [])) == 2 + len(learning),
            "CANARY_ORIGINAL_FD9_LIVE_SCHEMA3_EPOCH_NOT_SEALED")
    for row in learning:
        n = int(row["native_number"])
        f = PRODUCERS / ("learning-" + generation + "-" + str(n) + ".txt")
        require(f.is_file() and not f.is_symlink() and
                f.stat().st_nlink == 1, "CANARY_PRODUCER_NATIVE_N_MISSING")
    debug = PRODUCERS / "debug.log"
    require(debug.is_file() and debug.stat().st_nlink == 1,
            "CANARY_NATIVE_DEBUG_PRODUCER_MISSING")
    return learning, debug.stat().st_ino


def stopped_receipts(generation: str, learning: list[dict],
                     old_debug_inode: int) -> None:
    folder = EPOCHS / generation / "learning-retirement"
    require(folder.is_dir() and not folder.is_symlink(),
            "CANARY_TERMINAL_ARCHIVE_MISSING")
    intent = json.loads((folder / "intent.json").read_text())
    ready = json.loads((folder / "ready.json").read_text())
    require(intent.get("schema") == 3 and ready.get("schema") == 3 and
            intent.get("generation") == generation and
            ready.get("generation") == generation and
            ready.get("intent_sha256") == hashlib.sha256(
                (folder / "intent.json").read_bytes()).hexdigest(),
            "CANARY_STOPPED_TERMINAL_READY_NOT_ATTESTED")
    for row in learning:
        original = Path(row["auto_inbox"])
        archived = folder / ("old-" + original.name)
        require(not original.exists() and archived.is_file() and
                not archived.is_symlink() and archived.stat().st_nlink == 1,
                "CANARY_TERMINAL_N_INBOX_NOT_RETIRED")
    old_debug = folder / "old-debug.log"
    new_debug = PRODUCERS / "debug.log"
    require(old_debug.is_file() and new_debug.is_file() and
            old_debug.stat().st_ino == old_debug_inode and
            new_debug.stat().st_ino != old_debug_inode and
            new_debug.stat().st_size == 0,
            "CANARY_NATIVE_STOPPED_DEBUG_INODE_NOT_RETIRED")


def stopped_start_projection(generation: str) -> None:
    # The real owner remains terminal on the disposable guest. Exercise the
    # installed projection on a detached copy without inventing a new WAL.
    probe = r'''
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, sys.argv[1])
from auto_detect_learning_gc import qualified_completed_learning
from auto_detect_origin_map import _learning_start_projection, verify_learning_start_successor
from auto_detect_post_drop import _original_epoch_queue
from shared_apply_operation import SharedApplyOperation
from shared_apply_seal import WORK, create_seal
from voice_ipfw_adapter import require_lifecycle_lock

require_lifecycle_lock()
store = SharedApplyOperation(owner=0)
record = store.read()
detail = record['detail']
if record['phase'] != 'committed' or detail['id'] != sys.argv[2] or record['manifest']['schema'] != 2:
    raise RuntimeError('S11_DETACHED_PROJECTION_WRONG_OWNER')
previous = WORK / detail['id']
candidate = detail['candidate']
queue, receipts = _original_epoch_queue()

def retirement_check(fd):
    return subprocess.run(
        ['/bin/sh', '-c', 'exec 3<&"$1"; shift; exec "$@"', 's11-retirement-fd3', str(fd),
         sys.executable, str(Path(sys.argv[1]) / 'auto_detect_minute.py'),
         '--retired-ready', '--inherited-queue'],
        pass_fds=(9, fd), capture_output=True, timeout=35, check=False)

with tempfile.TemporaryDirectory(prefix='s11-start-projection-') as private:
    work = Path(private) / uuid4().hex
    work.mkdir(mode=0o700)
    with queue.exclusive(existing_only=True):
        ready = retirement_check(queue.locked_fd)
        if ready.returncode != 0 or ready.stdout != b'auto-detect-retire=ready\n':
            raise RuntimeError('S11_ORIGINAL_P2A_BORROW_REFUSED:' + str(ready.returncode))
        separate = os.open(queue.lock, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            refused = retirement_check(separate)
            if refused.returncode != 69 or refused.stdout:
                raise RuntimeError('S11_SEPARATE_P2A_DESCRIPTION_ADMITTED')
        finally:
            os.close(separate)
        qualified_completed_learning(receipts, queue, detail['id'], expected_candidate=candidate)
        # Genuine held P2a does not authorize an unsigned new generation.
        # The original COMMITTED predecessor must remain pristine until an
        # exact linked ACTIVATING WAL exists under the same original FD9.
        from voice_live_inspect import COMMON_ACTIVE
        entries = tuple(sorted(os.listdir(queue.root)))
        refused = subprocess.run(
            ['/bin/sh', '-c', 'exec 3<&"$1"; shift; exec "$@"',
             's11-prepare-fd3', str(queue.locked_fd), sys.executable,
             str(Path(sys.argv[1]) / 'auto_detect_post_drop.py'),
             'capture-learning', str(COMMON_ACTIVE), '--inherited-queue'],
            pass_fds=(9, queue.locked_fd), capture_output=True,
            timeout=35, check=False)
        if (refused.returncode != 69 or refused.stdout or
                tuple(sorted(os.listdir(queue.root))) != entries or
                store.read() != record):
            raise RuntimeError('S11_UNBOUND_PREPARE_MUTATED_RETIRED_OWNER')
        print('S11_NATIVE_CAPTURE_REQUIRES_LINKED_WAL=PASS')
        for name in ('plan.json', 'candidate.xml'):
            shutil.copy2(previous / name, work / name)
        shutil.copytree(previous / 'release', work / 'release')
        for name, content in _learning_start_projection(previous, work.name, candidate).items():
            (work / 'release' / name).write_bytes(content)
        create_seal(work, owner=0)
        verify_learning_start_successor(previous, work, candidate)
        qualified_completed_learning(receipts, queue, detail['id'], expected_candidate=candidate)
        repeated = retirement_check(queue.locked_fd)
        if repeated.returncode != 0 or repeated.stdout != b'auto-detect-retire=ready\n':
            raise RuntimeError('S11_ORIGINAL_P2A_NOT_RETAINED')
        if store.read() != record:
            raise RuntimeError('S11_DETACHED_PROJECTION_CHANGED_OWNER')
print('S11_NATIVE_RETIREMENT_BORROWED_P2A=PASS')
print('S11_NATIVE_DETACHED_START_PROJECTION=PASS')
'''
    result = command("/bin/sh", "-c",
                     'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 || { rc=$?; printf "S11_CANARY_FD9_ACQUISITION_REFUSED=%s\\n" "$rc" >&2; exit "$rc"; }; exec "$@"',
                     "s11-start-projection", str(SERVICE.with_name("python_runtime.sh")),
                     "-c", probe, str(SERVICE.parent / "backend"), generation)
    require(result.returncode == 0 and result.stdout.splitlines() == [
                "S11_NATIVE_CAPTURE_REQUIRES_LINKED_WAL=PASS",
                "S11_NATIVE_RETIREMENT_BORROWED_P2A=PASS",
                "S11_NATIVE_DETACHED_START_PROJECTION=PASS"],
            "S11_NATIVE_START_PROJECTION_REFUSED:rc=" + str(result.returncode) + ":" + result.stderr[-500:])
    print(result.stdout.strip(), flush=True)



def stopped_saved_start_build_admission(generation: str, saved_config: bytes) -> str:
    """Qualified PHP saved-unchanged staging; never advances the original WAL."""
    probe = r'''
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, sys.argv[1])
from shared_apply_operation import (SharedApplyOperation, native_bound_saved_start_build_gate,
                                    committed_owner, restored_linked_start_owner)
from voice_ipfw_adapter import require_lifecycle_lock

require_lifecycle_lock()
store = SharedApplyOperation(owner=0)
old = store.read()
if (old['phase'] not in ('committed', 'restored') or
        committed_owner(old)['id'] != sys.argv[2] or
        (old['phase'] == 'restored' and not restored_linked_start_owner(old))):
    raise RuntimeError('S11_SAVED_BUILD_PREDECESSOR_CHANGED')
reply = subprocess.run(
    ['/usr/local/bin/php', str(Path(sys.argv[1]).parent / 'shared_apply_request.php'),
     'saved-unchanged'], capture_output=True, timeout=35, check=False, pass_fds=(9,))
if reply.returncode or not re.fullmatch(rb'prepared-id=[a-f0-9]{32}\n', reply.stdout):
    raise RuntimeError('S11_SAVED_BUILD_PHP_ORIGINAL_CANDIDATE_REFUSED')
operation = reply.stdout.decode().strip().split('=', 1)[1]
native_bound_saved_start_build_gate(operation)
if store.read() != old:
    raise RuntimeError('S11_SAVED_BUILD_MODIFIED_ORIGINAL_WAL')
print('S11_NATIVE_SAVED_UNCHANGED_BUILD_ADMISSION=PASS')
print('qualified-id=' + operation)
'''
    check = command(
        "/bin/sh", "-c",
        'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 || { rc=$?; printf "S11_CANARY_FD9_ACQUISITION_REFUSED=%s\\n" "$rc" >&2; exit "$rc"; }; exec "$@"',
        "s11-saved-build-admission", str(SERVICE.with_name("python_runtime.sh")),
        "-c", probe, str(SERVICE.parent / "backend"), generation, timeout=120)
    lines = check.stdout.splitlines()
    require(check.returncode == 0 and len(lines) == 2 and
            lines[0] == "S11_NATIVE_SAVED_UNCHANGED_BUILD_ADMISSION=PASS" and
            re.fullmatch(r"qualified-id=[a-f0-9]{32}", lines[1]) and
            CONFIG.read_bytes() == saved_config,
            "S11_NATIVE_SAVED_BUILD_ADMISSION_REFUSED:rc=" +
            str(check.returncode) + ":" + check.stderr[-600:])
    print(lines[0], flush=True)
    return lines[1].split("=", 1)[1]


def owner_service_environment() -> dict[str, str]:
    """Exercise real explicit Auto without a schema3 CI traffic switch.

    The CI host still needs its own guard flags to install and run the
    disposable OPNsense canary. None are passed as schema3 authorization to
    the *ordinary* original FD9 Apply/Start/Stop/Restart subprocesses.
    """
    env = os.environ.copy()
    env.pop("ZAPRET2_TZ6V4_SCHEMA3_NATIVE_TRIAL", None)
    env.pop("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE", None)
    return env


def service_action(verb: str) -> None:
    require(verb in ("start", "stop", "restart"),
            "CANARY_UNTRUSTED_SERVICE_VERB")
    result = subprocess.run([str(SERVICE), verb], env=owner_service_environment(),
                            capture_output=True, text=True, timeout=180,
                            check=False)
    require(result.returncode == 0,
            "CANARY_" + verb.upper() + "_REFUSED:rc=" +
            str(result.returncode) + ":" +
            (result.stdout + result.stderr)[-420:])



def _install_disposable_retirement_overlay(path: Path, content: bytes,
                                           original: bytes) -> None:
    """Atomic same-directory test-only source replacement on a throwaway VM."""
    require(path.is_file() and not path.is_symlink() and
            path.lstat().st_uid == 0 and path.lstat().st_nlink == 1 and
            path.read_bytes() in (original, content),
            "CANARY_INSTALLED_BACKEND_NOT_EXACT")
    current = path.lstat()
    pending = path.with_name(".tz6v4-retirement-crash-overlay")
    require(not pending.exists() and not pending.is_symlink(),
            "CANARY_DISPOSABLE_OVERLAY_LEFT_BEHIND")
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 os.O_NOFOLLOW, 0o600)
    try:
        os.fchown(fd, current.st_uid, current.st_gid)
        os.fchmod(fd, stat.S_IMODE(current.st_mode))
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(pending, path)
    parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent_fd)
    finally:
        os.close(parent_fd)
    require(path.read_bytes() == content,
            "CANARY_DISPOSABLE_BACKEND_OVERLAY_NOT_ATOMIC")


def _render_native_fault_overlay(original: bytes, generation: str) -> bytes:
    """Pure test-fixture projection; no write until disposable root attested."""
    lf = chr(10)
    anchor = lf.join((
        '            _image(archived, receipts, queue, expected=old)',
        '            _drained(archived, old, proof, queue, inspect)',
        '        if name == "debug.log":',
    ))
    injected = lf.join((
        '            if (name == Path(proof.learning[0][2]).name and',
        '                    os.environ.get("ZAPRET2_TZ6V4_INJECT_RETIRE_CRASH")',
        '                    == proof.generation):',
        '                os.write(2, b"TZ6V4_DISPOSABLE_CRASH_AFTER_FIRST_N_ARCHIVE'
        + chr(92) + 'n")',
        '                os._exit(86)',
        '',
    ))
    require(isinstance(original, bytes) and
            re.fullmatch("[a-f0-9]{32}", generation) is not None,
            "CANARY_FAULT_PLAN_UNQUALIFIED")
    code = original.decode("utf-8")
    require(code.count(anchor) == 1 and
            "ZAPRET2_TZ6V4_INJECT_RETIRE_CRASH" not in code and
            "os._exit(86)" not in code,
            "CANARY_NATIVE_SOURCE_INJECTION_POINT_NOT_UNIQUE")
    altered = code.replace(anchor, anchor.replace(
        '        if name == "debug.log":', injected + '        if name == "debug.log":'))
    compile(altered, "<only-disposable-native-fault-injection>", "exec")
    return altered.encode("utf-8")


def _only_disposable_crash_overlay(generation: str):
    """Return (installed_path, original_source) after strictly guarded patch.

    This overlay exists ONLY in the VM, NEVER in the pkg or repository
    backend. Every ordinary engine/service call is made on unmodified
    product source; the deliberately interrupted Stop alone sees the patch.
    """
    native_root()  # refuse Linux/user/appliance misuse before any file edit
    source = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/backend/"
                  "auto_detect_learning_retirement.py")
    repository_source = HERE.parent / (
        "src/opnsense/scripts/OPNsense/Zapret/backend/"
        "auto_detect_learning_retirement.py")
    require(repository_source.is_file() and
            not repository_source.is_symlink() and
            source.is_file() and not source.is_symlink() and
            source.read_bytes() == repository_source.read_bytes(),
            "CANARY_NATIVE_INSTALLED_SOURCE_NOT_SAME_GIT_BLOB")
    original = source.read_bytes()
    require(b"ZAPRET2_TZ6V4_INJECT_RETIRE_CRASH" not in original and
            b"os._exit(86)" not in original,
            "CANARY_FAULT_INJECTION_SHIPPED_IN_USER_PACKAGE")
    overlay = _render_native_fault_overlay(original, generation)
    _install_disposable_retirement_overlay(source, overlay, original)
    return source, original, overlay


def retirement_checkpoint_summary(record: dict, generation: str) -> dict:
    """Finite read-only observation, never Start authority or raw WAL output."""
    detail = record.get("detail") if type(record) is dict else None
    cleanup = record.get("stop_cleanup") if type(record) is dict else None
    return {
        "committed_owner_matches": (type(record) is dict and
            record.get("phase") == "committed" and type(detail) is dict and
            detail.get("id") == generation and detail.get("page") == "strategies"),
        "stop_cleanup_present": type(record) is dict and "stop_cleanup" in record,
        "stop_cleanup_owner_matches": type(cleanup) is dict and cleanup.get("operation_id") == generation,
        "stop_cleanup_stage_matches": type(cleanup) is dict and cleanup.get("stage") == "cleanup",
        "stop_force_present": type(record) is dict and "stop_force" in record,
    }


def interrupted_original_retirement(generation: str, learning: list[dict],
                                    original_debug_inode: int,
                                    saved_config: bytes, g04_runtime) -> dict:
    """Abruptly terminate ONE root original STOPPED retirement worker.

    Original operator Stop already shuts down dvtws2 and scoped IPFW before
    the controlled worker exit. Confirm real incomplete files, without
    creating/editing an epoch, then use ordinary Boot to recover that exact
    immutable plan under the same FD9 policy and a new running epoch.
    """
    require(len(learning) >= 2, "CANARY_CRASH_REQUIRES_MULTI_N_LEARNING")
    source, original_source, overlay = _only_disposable_crash_overlay(generation)
    try:
        fault_env = dict(os.environ)
        fault_env["ZAPRET2_TZ6V4_INJECT_RETIRE_CRASH"] = generation
        stop = subprocess.run([str(SERVICE), "stop"], env=fault_env,
                              capture_output=True, text=True, timeout=180,
                              check=False)
    finally:
        # Even when Stop fails or the old worker exits abruptly, the parent
        # canary always restores the EXACT original installed source before
        # inspecting/restarting the original FD9 owner.
        _install_disposable_retirement_overlay(source, original_source, overlay)
    require(stop.returncode != 0 and
            "TZ6V4_DISPOSABLE_CRASH_AFTER_FIRST_N_ARCHIVE" in stop.stderr and
            source.read_bytes() == original_source,
            "CANARY_EXPECTED_ORIGINAL_WORKER_EXIT_NOT_OBSERVED:rc=" +
            str(stop.returncode) + ":" + stop.stderr[-300:])

    # A partial Stop may report 'incomplete' rather than 'not running';
    # physical PID census and IPFW determine actual safety at this point.
    process = command("/bin/ps", "-ax", "-o", "pid=", "-o", "command=", timeout=20)
    require(process.returncode == 0 and not PID.exists() and
            not PID.is_symlink() and
            not any(line.strip().split(None, 1)[-1].startswith(str(ENGINE) + " ")
                    for line in process.stdout.splitlines()
                    if line.strip().split(None, 1)[0].isdigit()),
            "CANARY_OLD_DVTWS2_OR_PID_SURVIVED_INTERRUPTED_STOP")
    require(not g04_runtime.owned_rules() and
            CONFIG.read_bytes() == saved_config and
            committed_id() == generation,
            "CANARY_PARTIAL_STOP_CHANGED_IPFW_CONFIG_OR_COMMITTED_OWNER")

    folder = EPOCHS / generation / "learning-retirement"
    intent_path = folder / "intent.json"
    require(intent_path.is_file() and not intent_path.is_symlink() and
            not (folder / "ready.json").exists() and
            not (folder / "ready.json").is_symlink(),
            "CANARY_PARTIAL_STOP_MISSING_INTENT_OR_EARLY_READY")
    intent = json.loads(intent_path.read_bytes())
    sources = intent.get("sources")
    require(intent.get("schema") == 3 and
            intent.get("generation") == generation and
            isinstance(sources, list) and len(sources) == len(learning) + 1 and
            all(isinstance(row, dict) for row in sources),
            "CANARY_INTERRUPTED_SOURCE_PLAN_NOT_ORIGINAL")
    first = sources[0]
    old = PRODUCERS / first["name"]
    archived = folder / ("old-" + first["name"])
    expected = first.get("image")
    require(first["name"] == Path(learning[0]["auto_inbox"]).name and
            not old.exists() and not old.is_symlink() and
            archived.is_file() and not archived.is_symlink() and
            type(expected) is list and len(expected) == 4 and
            [archived.stat().st_dev, archived.stat().st_ino,
             archived.stat().st_size,
             hashlib.sha256(archived.read_bytes()).hexdigest()] == expected,
            "CANARY_FIRST_NATIVE_N_WAS_NOT_SAFELY_FSYNC_ARCHIVED")
    for source in sources[1:]:
        live = PRODUCERS / source["name"]
        require(live.is_file() and not live.is_symlink() and
                not (folder / ("old-" + source["name"])).exists(),
                "CANARY_CRASH_NOT_AT_SINGLE_N_ARCHIVE")
    require((PRODUCERS / "debug.log").stat().st_ino == original_debug_inode,
            "CANARY_DEBUG_INODE_WAS_EARLY_REPLACED")

    # Passive, bounded witness after the crashed worker has exited. This
    # readback does not authorize Start or mutate the original checkpoint.
    require(committed_id() == generation, "CANARY_CRASH_OWNER_CHANGED_BEFORE_BOOT")
    print("CANARY_RETIRED_N_CHECKPOINT=" + json.dumps(
        retirement_checkpoint_summary(json.loads(JOURNAL.read_bytes()), generation),
        sort_keys=True), flush=True)
    # The next process has NO injection variable: ordinary protected
    # Boot first completes the exact old stopped plan, then creates a new
    # generation and one real engine without a second writer or IPFW owner.
    service_action("start")
    boot_pid = check_process(True)
    boot_id = committed_id()
    require(boot_pid is not None and boot_id != generation and
            CONFIG.read_bytes() == saved_config,
            "CANARY_ORIGINAL_BOOT_DID_NOT_RECOVER_OLD_PLAN")
    stopped_receipts(generation, learning, original_debug_inode)
    boot_learning, boot_debug_inode = schema3_receipts(boot_id, boot_pid)
    service_action("stop")
    check_process(False)
    stopped_receipts(boot_id, boot_learning, boot_debug_inode)
    require(not g04_runtime.owned_rules() and
            CONFIG.read_bytes() == saved_config and
            committed_id() == boot_id,
            "CANARY_RECOVERED_NATIVE_FINAL_STOP_NOT_CLEAN")
    return {
        "status": "PASS_TZ6V4_DISPOSABLE_SCHEMA3_INTERRUPTED_STOP_BOOT_RECOVERY",
        "crash_overlay_restored_before_real_boot": True,
        "packaged_backend_contains_no_crash_hook": True,
        "initial_generation": generation,
        "recovered_generation": boot_id,
        "recovered_real_dvtws2_pid": boot_pid,
        "worker_died_without_finally_after_fsync": True,
        "first_old_N_inode_and_immutable_intent_retained": True,
        "boot_finished_same_old_retirement_plan": True,
        "new_epoch_real_engine_after_recovery": True,
        "original_config_and_ipfw_protected": True,
        "physical_power_cut_tested": False,
        "owner_firewall_touched": False,
        "positive_isp_attribution_tested": False,
    }


def stopped_list_default_tail(rows: list[str]) -> bool:
    """FreeBSD 15 may expose a kernel orphaned-dynamic-state counter at 65535.

    Only the exact documented counter followed by one unconditional terminal
    allow/deny is accepted, not arbitrary duplicate rules with number 65535.
    Both rows remain in the immutable foreign-rule comparison.
    """
    default = {"65535 allow ip from any to any", "65535 deny ip from any to any"}
    counter = "65535 count ip from any to any not // orphaned dynamic states counter"
    normalized = [" ".join(row.split()) for row in rows]
    return (len(normalized) == 1 and normalized[0] in default or
            len(normalized) == 2 and normalized[0] == counter and normalized[1] in default)


def stopped_list_rule_scope(rows: list[str]) -> tuple[list[str], list[str]]:
    """Partition one read-only census using the full Normal allocation.

    The legacy G04 19000..19010 regex is fixture-specific, not the current
    Normal ownership interval. Strategy Lab and all other rows stay foreign.
    """
    owned, foreign = [], []
    require(bool(rows), "S13_STOPPED_LIST_KERNEL_EMPTY_CENSUS")
    for row in rows:
        match = re.fullmatch(r"([0-9]{1,5})\s+\S.*", row)
        require(match is not None, "S13_STOPPED_LIST_KERNEL_BAD_ROW")
        number = int(match.group(1))
        require(0 <= number <= 65535, "S13_STOPPED_LIST_KERNEL_BAD_NUMBER")
        (owned if 19000 <= number <= 19099 else foreign).append(row)
    defaults = [row for row in foreign if int(row.split()[0]) == 65535]
    require(stopped_list_default_tail(defaults),
            "S13_STOPPED_LIST_KERNEL_DEFAULT_RULE_INVALID:count=" + str(len(defaults)) +
            ":numbers=" + ",".join(row.split()[0] for row in foreign[:32]))
    return owned, foreign


def stopped_list_kernel_census():
    reply = command("/sbin/ipfw", "-q", "list", timeout=20)
    if reply.returncode != 0:
        return None
    return stopped_list_rule_scope(reply.stdout.splitlines())


def prepare_private_wan_assignment() -> tuple[str, str]:
    """Disposable guest setup ONLY, before any original lifecycle owner exists.

    InterfaceField exposes assigned logical handles, not arbitrary devices
    created by ifconfig. Use the native OPNsense Config owner to add one
    private OPT assignment before the first plugin Apply. No Zapret model
    save here, no assignment edit while a generation exists.
    """
    native_root()
    require(not any(p.exists() or p.is_symlink() for p in (JOURNAL, ACTIVE, PID)),
            "S13_WAN_FIXTURE_NOT_VIRGIN")
    check_process(False)
    before = ET.fromstring(CONFIG.read_bytes())
    original_interfaces = before.find("./interfaces")
    original_zapret = before.find("./OPNsense/Zapret")
    require(original_interfaces is not None and original_zapret is not None,
            "S13_WAN_FIXTURE_CONFIG_INVALID")
    created = command("/sbin/ifconfig", "lo", "create", timeout=15)
    device = created.stdout.strip()
    require(created.returncode == 0 and
            re.fullmatch(r"lo[1-9][0-9]*", device),
            "S13_WAN_FIXTURE_PRIVATE_INTERFACE_REFUSED")
    addr = command("/sbin/ifconfig", device, "inet",
                   "192.0.2.10", "netmask", "255.255.255.255", "up", timeout=15)
    require(addr.returncode == 0, "S13_WAN_FIXTURE_PRIVATE_ADDRESS_REFUSED")
    # Keep the qualified IPv4 path and add a real static IPv6 address on
    # the same disposable device; do not modify any existing interface.
    addr6 = command("/sbin/ifconfig", device, "inet6",
                    "2001:db8::10", "prefixlen", "128", "alias", timeout=15)
    require(addr6.returncode == 0, "S14_WAN_FIXTURE_IPV6_ADDRESS_REFUSED")
    # Native Config API, not a raw write to config.xml. This only creates
    # a guest network fixture; backup=false avoids a config-event reload.
    # No production plugin code, GUI model override or second owner.
    assignment = r'''
require_once('script/load_phalcon.php');
$c = \OPNsense\Core\Config::getInstance();
$c->lock();
try {
    $device = $argv[1] ?? '';
    if (!preg_match('/^lo[1-9][0-9]*$/D', $device)) { exit(64); }
    $root = $c->object();
    if (!isset($root->interfaces) || !isset($root->OPNsense->Zapret)) { exit(65); }
    foreach ($root->interfaces->children() as $existing) {
        if ((string)$existing->if === $device) { exit(65); }
    }
    $name = '';
    for ($i = 1; $i <= 255; $i++) {
        $key = 'opt' . $i;
        if (!isset($root->interfaces->$key)) { $name = $key; break; }
    }
    if ($name === '') { exit(65); }
    $entry = $root->interfaces->addChild($name);
    $entry->addChild('if', $device);
    $entry->addChild('descr', 'Disposable S13 WAN test');
    $entry->addChild('enable', '1');
    $entry->addChild('ipaddr', '192.0.2.10');
    $entry->addChild('subnet', '32');
    $entry->addChild('ipaddrv6', '2001:db8::10');
    $entry->addChild('subnetv6', '128');
    $c->save('Disposable S13 WAN test assignment', false);
    echo $name, "\n";
} finally {
    $c->unlock();
}
'''
    saved = command("/usr/local/bin/php", "-r", assignment, device, timeout=30)
    logical = saved.stdout.strip()
    require(saved.returncode == 0 and re.fullmatch(r"opt[1-9][0-9]*", logical),
            "S13_WAN_FIXTURE_NATIVE_ASSIGNMENT_REFUSED")
    after = ET.fromstring(CONFIG.read_bytes())
    interfaces = after.find("./interfaces")
    entry = interfaces.find(logical) if interfaces is not None else None
    # Compare parsed content rather than native Config serialization
    # whitespace/revision metadata; no change to the original assignments
    # or to any Zapret model leaf is allowed.
    def image(node):
        return (node.tag, tuple(sorted(node.attrib.items())),
                (node.text or "") if not len(node) else (node.text or "").strip(),
                tuple(image(child) for child in node))
    zapret = after.find("./OPNsense/Zapret")
    require(entry is not None and entry.findtext("if") == device and
            entry.findtext("ipaddr") == "192.0.2.10" and entry.findtext("subnet") == "32" and
            entry.findtext("ipaddrv6") == "2001:db8::10" and entry.findtext("subnetv6") == "128" and
            [image(child) for child in interfaces if child.tag != logical] ==
            [image(child) for child in original_interfaces] and
            zapret is not None and image(zapret) == image(original_zapret) and
            not any(p.exists() or p.is_symlink() for p in (JOURNAL, ACTIVE, PID)),
            "S13_WAN_FIXTURE_ASSIGNMENT_DRIFT")
    # Check the actual installed model's native acceptance before making
    # the first generation, not a mocked InterfaceField or bypass.
    probe = r'''
require_once('script/load_phalcon.php');
$m = new \OPNsense\Zapret\Zapret();
if ($m->setNodeByReference('general.waninterface', $argv[1]) !== true) { exit(65); }
if (count($m->performValidation(false)) !== 0) { exit(66); }
echo "accepted\n";
'''
    for name in (logical, "lo0"):
        reply = command("/usr/local/bin/php", "-r", probe, name, timeout=30)
        require(reply.returncode == 0 and reply.stdout == "accepted\n",
                "S13_WAN_FIXTURE_NATIVE_MODEL_REFUSED:rc=" + str(reply.returncode))
    print("S13_NATIVE_WAN_ASSIGNED_OPT_FIXTURE=PASS", flush=True)
    return logical, device


def static_ipv6_reload_drift(before, after):
    """Classify the existing strict snapshots without emitting any raw values."""
    old_owner, old = before
    new_owner, new = after
    owner = []
    if old_owner != new_owner:
        if isinstance(old_owner, dict) and isinstance(new_owner, dict):
            fields = ("pid", "monitor", "config", "wal", "pidfile", "monitor_file",
                      "birth", "monitor_birth", "rules", "release")
            owner = [key for key in fields if old_owner.get(key) != new_owner.get(key) or
                     (key in old_owner) != (key in new_owner)]
            if any(old_owner.get(key) != new_owner.get(key) or
                   (key in old_owner) != (key in new_owner)
                   for key in (old_owner.keys() | new_owner.keys()) - set(fields)):
                owner.append("other")
        elif isinstance(old_owner, tuple) and isinstance(new_owner, tuple) and len(old_owner) == len(new_owner) == 6:
            owner = [key for key, a, b in zip(
                ("pid", "monitor", "births", "generation", "config", "wal"),
                old_owner, new_owner) if a != b]
        if not owner:
            owner = ["other"]
    inventory = [key for key in ("config", "engine", "process") if old[key] != new[key]]
    kernel = [key for key in ("rules", "tables", "ipfw_module", "ipdivert_module")
              if old["kernel"][key] != new["kernel"][key]]
    roots = (("shared", "/var/db/zapret2"), ("pkgdb", "/var/db/pkg"),
             ("active", "/usr/local/etc/zapret2/runtime-v2"),
             ("setup", "/var/db/zapret2-restyle"), ("pid", "/var/run"),
             ("backend", str(SERVICE.parent / "backend")))
    old_tree, new_tree = old["tree"], new["tree"]
    tree = {}
    for key in old_tree.keys() | new_tree.keys():
        if key in old_tree and key in new_tree and old_tree[key] == new_tree[key]:
            continue
        group = next((name for name, root in roots if key == root or key.startswith(root + "/")), "other")
        if group == "backend" and "__pycache__" in Path(key).parts:
            group = "backend-bytecode"
        counts = tree.setdefault(group, {"added": 0, "removed": 0, "changed": 0})
        counts["added" if key not in old_tree else "removed" if key not in new_tree else "changed"] += 1
    return {"owner": owner, "inventory": inventory, "kernel": kernel, "tree": tree}


def verify_static_ipv6_reload(generation: str, logical: str, device: str, running_image) -> None:
    """One read-only public check on the existing disposable assigned OPT."""
    native_root()
    require(re.fullmatch(r"[a-f0-9]{32}", generation) is not None and
            re.fullmatch(r"opt[1-9][0-9]*", logical) is not None and
            re.fullmatch(r"lo[1-9][0-9]*", device) is not None,
            "S14_WAN_RELOAD_FIXTURE_IDENTITY")
    entry = ET.fromstring(CONFIG.read_bytes()).find("./interfaces/" + logical)
    require(entry is not None and entry.findtext("if") == device and
            entry.findtext("ipaddrv6") == "2001:db8::10",
            "S14_WAN_RELOAD_STATIC_IPV6_NOT_SAVED")
    addresses = command("/sbin/ifconfig", device, timeout=15)
    require(addresses.returncode == 0 and any(
            row.split()[:2] == ["inet6", "2001:db8::10"] and
            "tentative" not in row.split() and "duplicated" not in row.split()
            for row in addresses.stdout.splitlines()),
            "S14_WAN_RELOAD_STATIC_IPV6_NOT_PRESENT")
    g07 = module("stage2-opnsense-g07-native-lifecycle.py")
    s04 = module("tz6v5-s04c-opnsense-native-inventory.py")
    s04.ROOTS = (*s04.ROOTS, SERVICE.parent / "backend")
    def image():
        return running_image(), s04.snapshot()
    before = image()
    reply = command(str(SERVICE), "reload", "--check", "--json", timeout=180)
    after = image()
    if after != before:
        print("S14_WAN_RELOAD_CHECK_DRIFT=" + json.dumps(
            static_ipv6_reload_drift(before, after), sort_keys=True), flush=True)
    require(after == before, "S14_WAN_RELOAD_CHECK_MUTATED_STATE")
    require(g07.reload_result(reply, generation, check=True),
            "S14_WAN_RELOAD_CHECK_NOT_ELIGIBLE:rc=" + str(reply.returncode))
    print("S14_NATIVE_STATIC_IPV6_RELOAD_CHECK=PASS", flush=True)


def focused_static_ipv6_wan(head: str, logical: str, device: str, apply, kernel) -> dict:
    """Use the original clean-install and Apply fixture, without unrelated cases."""
    native_root()
    require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
            "S14_WAN_RELOAD_REUSABLE_GUEST_FORBIDDEN")
    foreign = reusable_config_projection()
    fields = managed_list_seed()
    fields["general"] = {"waninterface": logical, "enabled": "1"}
    fields["hostlist"]["mode"] = "list"
    apply("STATIC_IPV6_WAN_FIRST_ON", fields, True, "list",
          stop_after=False, wan=logical, device=device)
    generation = committed_id()

    def owner_image():
        pid = check_process(True)
        monitor = Path("/var/run/zapret2-supervisor-monitor.pid")
        require(monitor.is_file() and not monitor.is_symlink(), "S14_WAN_RELOAD_MONITOR_MISSING")
        ident = monitor.read_text().strip()
        require(ident.isascii() and ident.isdecimal() and int(ident) > 1 and int(ident) != pid,
                "S14_WAN_RELOAD_MONITOR_INVALID")
        births = []
        for value in (str(pid), ident):
            reply = command("/bin/ps", "-ww", "-p", value, "-o", "lstart=", "-o", "command=", timeout=10)
            require(reply.returncode == 0 and reply.stdout.strip(), "S14_WAN_RELOAD_BIRTH_UNREADABLE")
            births.append(reply.stdout)
        return (pid, ident, tuple(births), committed_id(),
                config_identity(CONFIG.lstat()), config_identity(JOURNAL.lstat()))

    verify_static_ipv6_reload(generation, logical, device, owner_image)
    saved, wal = CONFIG.read_bytes(), JOURNAL.read_bytes()
    service_action("stop")
    check_process(False)
    kernel(False)
    require(CONFIG.read_bytes() == saved and JOURNAL.read_bytes() == wal and
            reusable_config_projection() == foreign and committed_id() == generation,
            "S14_WAN_RELOAD_FINAL_STOP_DRIFT")
    print("S14_NATIVE_STATIC_IPV6_WAN_FINAL_STOPPED=PASS", flush=True)
    return {"status": "PASS_S14_STATIC_IPV6_WAN_RELOAD_CHECK", "source_sha": head,
            "generation": generation, "static_ipv6_reload_check": True,
            "terminal_stopped": True, "foreign_config_preserved": True,
            "foreign_ipfw_preserved": True, "actual_power_reboot": False}


def known_reload_receipt(reply, generation: str, decision: str, reason: str) -> bool:
    """Independent expected public receipt, never accept an action permit."""
    rc = 0 if decision == "RELOAD_SAFE" else 2
    qualified = decision != "REFUSE"
    code = decision if qualified else "RELOAD_CHECK_UNAVAILABLE"
    if reply.returncode != rc or reply.stderr.strip() or reply.stdout.count("\n") != 1:
        return False
    try:
        row = json.loads(reply.stdout)
    except (ValueError, TypeError):
        return False
    return (type(row) is dict and row.get("schema") == 1 and
            row.get("action") == "reload-check" and row.get("decision") == decision and
            row.get("code") == code and row.get("reason") == reason and
            row.get("runtime_state") == "RUNNING" and row.get("runtime_verification") == "verified" and
            row.get("verification") == ("verified" if qualified else "refused") and
            row.get("semantic_diff_verified") is qualified and row.get("authorization") == "NONE" and
            row.get("physical_transition_allowed") is False and
            row.get("active_generation") == (generation if qualified else None) and
            row.get("lifecycle_result") == {"schema": 1, "action": "reload", "operation_id": None,
                "code": code, "stage": "preflight", "exit_status": rc,
                "runtime_before": "RUNNING", "runtime_after": "RUNNING",
                "active_generation": generation if qualified else None,
                "verification": "verified" if qualified else "refused",
                "stderr_excerpt": None, "log_ref": None})


def known_stock_save_result(reply) -> str:
    """Bounded fixture receipt; arbitrary PHP stderr stays private."""
    if (reply.returncode == 0 and reply.stdout == "S14_STOCK_SAVE=PASS\n" and
            not reply.stderr):
        return "PASS"
    stages = ("BOOTSTRAP", "ARGUMENTS", "CONFIG_LOCK", "MODEL", "PREIMAGE_YOUTUBE",
              "PREIMAGE_USER", "PREIMAGE_ENABLED", "PREIMAGE_WAN", "PREIMAGE_MODE",
              "PREIMAGE_AUTORESTART", "SET_YOUTUBE", "SET_USER", "VALIDATION",
              "SERIALIZE", "SAVE", "UNLOCK")
    if reply.returncode == 70 and not reply.stdout:
        markers = [line for line in reply.stderr.splitlines() if line.startswith("S14_STOCK_SAVE=")]
        if len(markers) == 1:
            for stage in stages:
                if markers[0] == "S14_STOCK_SAVE=REFUSED:" + stage:
                    return stage
    return "UNCONFIRMED"


def focused_known_reload(head: str, apply, kernel) -> dict:
    """Dedicated clean ZFS guest only; stock model save, no fault overlay.

    Intentionally create and restore only the two finite fixture fields using
    the existing native Config lock/save under original FD9. No production
    writer is added and no foreign setting or interface is edited. On any
    failed attestation preserve evidence; do not retry, purge or repair.
    """
    require(reusable_auto_context("s14-known-reload-check") == head,
            "S14_KNOWN_RELOAD_CONTEXT_REFUSED")
    foreign = reusable_config_projection()
    fields = managed_list_seed()
    fields["general"] = {"waninterface": "lo0", "enabled": "1"}
    fields["hostlist"]["mode"] = "list"
    apply("KNOWN_RELOAD_FIRST_ON", fields, True, "list", stop_after=False)
    generation = committed_id()
    active, inactive = MANAGED_LIST_CASES
    args = (ACTIVE / "dvtws.args").read_text()
    require("--hostlist=" + str(ACTIVE / "managed" / active[0]) in args and
            str(ACTIVE / "managed" / inactive[0]) not in args and all(
                (ACTIVE / "managed" / case[0]).read_text().splitlines() == [case[2]]
                for case in MANAGED_LIST_CASES), "S14_KNOWN_RELOAD_FIXTURE_UNQUALIFIED")
    s04 = module("tz6v5-s04c-opnsense-native-inventory.py")
    s04.ROOTS = (*s04.ROOTS, SERVICE.parent / "backend", PRODUCERS)
    pid = check_process(True)
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid")
    require(monitor.is_file() and not monitor.is_symlink(), "S14_KNOWN_RELOAD_MONITOR_MISSING")
    ident = monitor.read_text().strip()
    require(ident.isascii() and ident.isdecimal() and int(ident) > 1 and int(ident) != pid,
            "S14_KNOWN_RELOAD_MONITOR_INVALID")
    def image():
        births = []
        for value in (str(pid), ident):
            reply = command("/bin/ps", "-ww", "-p", value, "-o", "lstart=", "-o", "command=", timeout=10)
            require(reply.returncode == 0 and reply.stdout.strip(), "S14_KNOWN_RELOAD_BIRTH_UNREADABLE")
            births.append(reply.stdout)
        return s04.snapshot(), tuple(births), committed_id()
    def without_config(snapshot):
        return ({k: v for k, v in snapshot[0].items() if k != "config"}, *snapshot[1:])
    original = image()
    model = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(model is not None, "S14_KNOWN_RELOAD_MODEL_MISSING")
    names = (active[1], inactive[1])
    base, changed = (active[2], inactive[2]), (active[3], inactive[3])
    def model_image(values):
        root = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
        require(root is not None and all(root.findtext("hostlist/" + k) == v
                    for k, v in zip(names, values)), "S14_KNOWN_RELOAD_SAVE_READBACK")
        for k in names:
            root.find("hostlist/" + k).text = ""
        return ET.tostring(root, encoding="utf-8")
    structural = model_image(base)
    # Exact finite fixture transition, stock native Config::save. Existing
    # lifecycle lock acquired without creating a file; release before check.
    php = r"""$stage = 'BOOTSTRAP';
try {
  require_once('script/load_phalcon.php');
  $stage = 'ARGUMENTS';
  if ($argc !== 5) { throw new \RuntimeException('fixture arguments'); }
  $stage = 'CONFIG_LOCK';
  $c = \OPNsense\Core\Config::getInstance();
  $c->lock();
  try {
    $stage = 'MODEL';
    $m = new \OPNsense\Zapret\Zapret();
    // getNodes() returns selected-option dictionaries for list fields.
    // The stock scalar accessor is the original saved value.
    foreach ([
        ['PREIMAGE_YOUTUBE', 'hostlist.youtubedomains', $argv[1]],
        ['PREIMAGE_USER', 'hostlist.userdomains', $argv[2]],
        ['PREIMAGE_ENABLED', 'general.enabled', '1'],
        ['PREIMAGE_WAN', 'general.waninterface', 'lo0'],
        ['PREIMAGE_MODE', 'hostlist.mode', 'list'],
        ['PREIMAGE_AUTORESTART', 'general.autorestart', 'off'],
    ] as [$stage, $ref, $expected]) {
      $node = $m->getNodeByReference($ref);
      if ($node === null || $node->getValue() !== $expected) {
        throw new \RuntimeException('fixture preimage refused');
      }
    }
    $stage = 'SET_YOUTUBE';
    if ($m->setNodeByReference('hostlist.youtubedomains', $argv[3]) !== true) {
      throw new \RuntimeException('fixture setter refused');
    }
    $stage = 'SET_USER';
    if ($m->setNodeByReference('hostlist.userdomains', $argv[4]) !== true) {
      throw new \RuntimeException('fixture setter refused');
    }
    $stage = 'VALIDATION';
    if (count($m->performValidation(false)) !== 0) {
      throw new \RuntimeException('fixture validation refused');
    }
    $stage = 'SERIALIZE';
    if (!$m->serializeToConfig(false, true)) {
      throw new \RuntimeException('fixture serialization refused');
    }
    $stage = 'SAVE';
    $c->save(['description'=>'S14 dedicated known HOSTLIST test']);
    $stage = 'UNLOCK';
  } finally { $c->unlock(); }
} catch (\Throwable $e) {
  // Only an enumerated stage, never the exception message or Config values.
  fwrite(STDERR, 'S14_STOCK_SAVE=REFUSED:' . $stage . "\n");
  exit(70);
}
echo "S14_STOCK_SAVE=PASS\n";"""
    def save(before, after):
        require(model_image(before) == structural and
                reusable_config_projection() == foreign and
                without_config(image()) == without_config(original), "S14_KNOWN_RELOAD_PRE_SAVE_DRIFT")
        reply = command("/bin/sh", "-c",
            'set -eu; exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9; exec "$@"',
            "s14-test-save", "/usr/local/bin/php", "-r", php, "--", *before, *after, timeout=60)
        result = known_stock_save_result(reply)
        require(result == "PASS", "S14_KNOWN_RELOAD_STOCK_SAVE_REFUSED:stage=" + result +
                ":rc=" + str(reply.returncode))
        require(model_image(after) == structural and reusable_config_projection() == foreign and
                without_config(image()) == without_config(original), "S14_KNOWN_RELOAD_SAVE_DRIFT")
    def check(decision, reason, label):
        before = image()
        reply = command(str(SERVICE), "reload", "--check", "--json", timeout=180)
        require(image() == before, "S14_KNOWN_RELOAD_CHECK_MUTATED:" + label)
        require(known_reload_receipt(reply, generation, decision, reason),
                "S14_KNOWN_RELOAD_WRONG_DECISION:" + label + ":rc=" + str(reply.returncode))
        print("S14_NATIVE_KNOWN_RELOAD_" + label + "=PASS", flush=True)
    check("RELOAD_SAFE", "committed-reread-eligible", "BASELINE")
    single, both, unused = (changed[0], base[1]), changed, (base[0], changed[1])
    save(base, single)
    check("RELOAD_SAFE", "candidate-reload-eligible", "SINGLE")
    save(single, both)
    check("RESTART_REQUIRED", "candidate-restart-required", "MULTI")
    save(both, unused)
    check("REFUSE", "committed-reread-unverified", "INACTIVE")
    save(unused, base)
    check("RELOAD_SAFE", "committed-reread-eligible", "RESTORED")
    saved, wal = CONFIG.read_bytes(), JOURNAL.read_bytes()
    service_action("stop")
    check_process(False)
    kernel(False)
    require(CONFIG.read_bytes() == saved and JOURNAL.read_bytes() == wal and
            reusable_config_projection() == foreign and committed_id() == generation,
            "S14_KNOWN_RELOAD_FINAL_STOP_DRIFT")
    print("S14_NATIVE_KNOWN_RELOAD_STOPPED=PASS", flush=True)
    return {"status": "PASS_S14_KNOWN_HOSTLIST_RELOAD_CHECK", "source_sha": head,
            "generation": generation, "single_reload_safe": True, "multi_restart_required": True,
            "inactive_refused": True, "original_model_restored": True, "readonly_check": True,
            "foreign_config_preserved": True, "foreign_ipfw_preserved": True, "terminal_stopped": True,
            "actual_power_reboot": False, "disposable_fault_injection": False}


def native_list_remove_trial(mode: str, prior: dict, *, recovery: bool = False,
                             public_http: bool = False) -> dict:
    """One real saved-Config Remove; only an unused, exclusive test Lua file.

    The established reusable context and clean native build precede this
    call. Use the existing foreground acceptance launcher without faults;
    it runs the same native worker as confirmed GUI Remove. No credentials,
    code overlay, new physical executor, or recovery replay on failure.
    """
    from shared_apply_seal import verify_seal, _release_hash, WORK
    fixture = module("stage5-installed-extra-remove-http.py")
    root, state = fixture.ROOT, fixture.STATE
    path = root / fixture.RESOURCE
    launcher = SERVICE.with_name("extra_resources_launcher.sh")
    auto = mode == "auto"
    require(not (recovery and public_http) and
            (mode in ("all", "list") or (auto and (recovery or public_http))) and
            prior["manifest"]["schema"] == (2 if auto else 1) and
            prior["detail"]["id"] == committed_id(), "S13_REMOVE_NATIVE_SCOPE")
    require(root == ACTIVE.parent and path.parent == root / "lua" and
            root.is_dir() and not root.is_symlink() and
            path.parent.is_dir() and not path.parent.is_symlink() and
            not state.is_symlink() and not any(os.path.lexists(p) for p in
                (path, state / "transaction", root / ".extra-resources-remove-quarantine",
                 state / "installed.json")), "S13_REMOVE_NATIVE_RESOURCE_SCOPE")
    source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret"
    for name in ("extra_resources_launcher.sh", "extra_resources_operation.py",
                 "extra_resources_transaction.py", "extra_resources_reconcile.py"):
        installed = SERVICE.with_name(name)
        require(installed.is_file() and not installed.is_symlink() and
                installed.read_bytes() == (source / name).read_bytes(),
                "S13_REMOVE_NATIVE_INSTALLED_SOURCE_MISMATCH:" + name)
    sys.path.insert(0, str(SERVICE.parent))
    import extra_resources_reconcile as reconcile
    require(Path(reconcile.__file__).resolve() == SERVICE.with_name(
        "extra_resources_reconcile.py").resolve(), "S13_REMOVE_NATIVE_PLANNER_SCOPE")
    saved = CONFIG.read_bytes(), config_identity(CONFIG.lstat())
    model = ET.fromstring(saved[0]).find("./OPNsense/Zapret")
    require(model is not None and model.findtext("hostlist/mode") == mode and
            model.findtext("general/enabled") == "1", "S13_REMOVE_NATIVE_SAVED_SCOPE")
    old_id = prior["detail"]["id"]
    old_pid = check_process(True)
    if auto:
        old_learning, old_debug = schema3_receipts(old_id, old_pid)
    before_rules = stopped_list_kernel_census()
    require(old_pid is not None and before_rules is not None and bool(before_rules[0]) and
            _release_hash(ACTIVE, 0) == verify_seal(WORK / old_id, owner=0)["sha256"]["release"],
            "S13_REMOVE_NATIVE_OLD_OWNER_SCOPE")

    def plan(total):
        expected = reconcile.make_remove_plan(root, state / "installed.json", CONFIG)
        names = [entry["path"] for entry in expected["remove"]]
        require(names == ([fixture.RESOURCE] if total else []) and
                expected["counts"] == {"lua": total, "bin": 0, "total": total},
                "S13_REMOVE_NATIVE_PLAN_SCOPE")
        answer = command(str(launcher), "plan", timeout=60)
        prefix = "extra-resources-remove-plan="
        require(answer.returncode == 0 and answer.stdout.startswith(prefix) and
                len(answer.stdout.splitlines()) == 1, "S13_REMOVE_NATIVE_PLAN_REFUSED")
        witness = expected["witness"]["inventory_sha256"]
        require(re.fullmatch(r"[0-9a-f]{64}", witness) is not None and
                json.loads(answer.stdout[len(prefix):]) == {"status": "dry_run_only", "ready": False,
                    "lua": total, "bin": 0, "total": total, "inventory_sha256": witness},
                "S13_REMOVE_NATIVE_PLAN_RECEIPT")
        return expected, witness

    baseline, _ = plan(0)
    upstream = baseline["upstream"]
    require(bool(upstream) and reconcile.installed_resources(root) == upstream,
            "S13_REMOVE_NATIVE_UPSTREAM_SCOPE")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(fixture.FIXTURE)
        stream.flush()
        os.fsync(stream.fileno())
    planned, witness = plan(1)
    require(planned["upstream"] == upstream and path.read_bytes() == fixture.FIXTURE and
            json.loads(JOURNAL.read_bytes()) == prior and check_process(True) == old_pid and
            (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved and
            stopped_list_kernel_census() == before_rules, "S13_REMOVE_NATIVE_PLAN_MUTATED_OWNER")
    print("S13_NATIVE_REMOVE_" + mode.upper() + "_PREIMAGE=PASS", flush=True)
    if recovery:
        # Existing owner-only interruption hooks, never an installed overlay.
        # Both decisions use the same scratch inode and one native setup.
        import hashlib
        def inode(p):
            st = p.lstat()
            require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1,
                    "S13_REMOVE_RECOVERY_INODE_SCOPE")
            return {"dev":st.st_dev,"ino":st.st_ino,"mode":stat.S_IMODE(st.st_mode),
                    "uid":st.st_uid,"gid":st.st_gid,"size":st.st_size,
                    "mtime_ns":st.st_mtime_ns,"flags":getattr(st,"st_flags",0)}
        original_inode = inode(path)
        old_owner = {key:prior["detail"][key] for key in ("id","page","candidate")}
        resource_digest = hashlib.sha256(fixture.FIXTURE).hexdigest()
        pending = state / "transaction"
        quarantine = root / ".extra-resources-remove-quarantine"
        held = quarantine / fixture.RESOURCE
        old_wal = JOURNAL.read_bytes()

        def cut(action, marker, phase):
            reply = command(str(launcher), action, witness, timeout=420)
            cut_ok = (reply.returncode != 0 and reply.stdout == "" and
                      reply.stderr.splitlines().count("KeyboardInterrupt: " + marker) == 1)
            if not cut_ok:
                # The disposable guest must expose the failed boundary without
                # publishing arbitrary stderr, saved Config or WAL contents.
                reasons = (
                    "native Remove trial not admitted before Stop",
                    "immutable-root-preflight-required",
                    "previous native common owner is not attested",
                    "native common Remove trial not attested",
                    "Remove trial resource or receipt identity changed during startup",
                    "native trial did not produce a replacement service owner",
                    "resources changed during native trial",
                    "native Remove trial did not prove the pinned common owner",
                    "committed native Remove binding not attested",
                    "committed Remove native owner is not attested",
                    "committed native owner drifted during finalization",
                    "committed Remove discard witness refused",
                    "R4 quarantine missing after native commit",
                    "R4 requires an original quarantined inode",
                    "R4 first original inode changed",
                    "confirmed removal plan is stale",
                    "original Auto Remove PREPARED scope refused",
                    "Auto Remove PREPARED resource lineage changed",
                    "committed Remove original owner required",
                    "committed Remove original lineage mismatch",
                    "committed Remove original binding changed",
                )
                safe_tokens = sorted(set(re.findall(
                    r"\b(?:S13_[A-Z0-9_]+|EXTRA_RESOURCES_[A-Z0-9_]+|"
                    r"REMOVE_FAILED_RESTORED|REMOVE_COMMIT_PENDING|RESTORE_FAILED|"
                    r"RECOVERY_REQUIRED|OWNER_ACCEPTANCE_[A-Z0-9_]+)\b",
                    reply.stderr + "\n" + reply.stdout)))[:24]
                def observed_phase(file):
                    try:
                        value = json.loads(file.read_bytes()).get("phase")
                    except (OSError, ValueError, AttributeError):
                        return "unavailable"
                    return value if value in (
                        "prepared", "stopping", "publishing", "restarting",
                        "committing", "activating", "activated", "epoch-finalizing",
                        "committed", "restored", "failed"
                    ) else "other"
                print("S13_NATIVE_REMOVE_CUT_DIAGNOSTIC=" + json.dumps({
                    "expected_phase": phase,
                    "returncode": reply.returncode,
                    "stdout_empty": reply.stdout == "",
                    "stderr_line_count": len(reply.stderr.splitlines()),
                    "exact_marker_count": reply.stderr.splitlines().count(
                        "KeyboardInterrupt: " + marker),
                    "reasons": [reason for reason in reasons if reason in reply.stderr],
                    "tokens": safe_tokens,
                    "resource_phase": observed_phase(pending / "journal.json"),
                    "common_phase": observed_phase(JOURNAL),
                }, sort_keys=True), flush=True)
            require(cut_ok, "S13_REMOVE_RECOVERY_EXPECTED_CUT:" + phase)
            journal = json.loads((pending / "journal.json").read_bytes())
            require(journal["mode"] == "remove" and journal["phase"] == phase and
                    journal["native_owner"] == old_owner and journal["incoming"] == {} and
                    journal["previous"] == {fixture.RESOURCE:resource_digest} and
                    journal["original_inodes"] == {fixture.RESOURCE:original_inode} and
                    not os.path.lexists(path) and reconcile.installed_resources(root) == upstream and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved,
                    "S13_REMOVE_RECOVERY_CUT_STATE:" + phase)
            return journal

        def recover_exact(receipt):
            answer = command(str(launcher), "recover-test", timeout=420)
            require(answer.returncode == 0 and answer.stdout == receipt + "\n",
                    "S13_REMOVE_RECOVERY_RECEIPT:" + receipt)
            require(not any(os.path.lexists(p) for p in (pending, quarantine,
                        state / "installed.json")) and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved and
                    stopped_list_kernel_census() == before_rules,
                    "S13_REMOVE_RECOVERY_FINAL_SCOPE:" + receipt)

        journal = cut("remove-test-interrupt", "OWNER_ACCEPTANCE_INTERRUPTED_AFTER_QUARANTINE",
                      "restarting")
        require("trial_binding" not in journal and "new_native_owner" not in journal and
                "rollback_intent" not in journal and held.read_bytes() == fixture.FIXTURE and
                inode(held) == original_inode and JOURNAL.read_bytes() == old_wal and
                check_process(False) is None and stopped_list_kernel_census() == ([], before_rules[1]),
                "S13_REMOVE_RECOVERY_PRECOMMIT_STATE")
        print("S13_NATIVE_REMOVE_PRECOMMIT_CUT=PASS", flush=True)
        if auto:
            stopped_receipts(old_id,old_learning,old_debug)
        recover_exact("RESTORED")
        restored_pid = check_process(True)
        restored = json.loads(JOURNAL.read_bytes())
        restored_id = restored["detail"]["id"]
        lineage = (restored["phase"] == "committed" and restored_id != old_id and
                   restored["manifest"]["schema"] == 2 and
                   restored["previous"] == prior["detail"] and
                   restored["previous_manifest"] == prior["manifest"] and
                   restored["detail"]["base"] == restored["detail"]["candidate"] == old_owner["candidate"] and
                   restored["detail"]["changed_fields"] == []) if auto else JOURNAL.read_bytes() == old_wal
        require(restored_pid is not None and restored_pid != old_pid and
                lineage and inode(path) == original_inode and
                path.read_bytes() == fixture.FIXTURE and
                _release_hash(ACTIVE, 0) == verify_seal(WORK / restored_id, owner=0)["sha256"]["release"],
                "S13_REMOVE_RECOVERY_OLD_OWNER_CHANGED")
        if auto:
            schema3_receipts(restored_id,restored_pid)
            prior = restored
            old_id = restored_id
            old_owner = {key:prior["detail"][key] for key in ("id","page","candidate")}
        renewed, witness = plan(1)
        require(renewed["upstream"] == upstream, "S13_REMOVE_RECOVERY_RESTORED_PLAN_CHANGED")
        print("S13_NATIVE_REMOVE_PRECOMMIT_RESTORED=PASS", flush=True)

        old_pid = restored_pid
        journal = cut("remove-test-commit-interrupt",
                      "OWNER_ACCEPTANCE_INTERRUPTED_AFTER_FIRST_COMMITTED_INODE", "committing")
        cut_wal = JOURNAL.read_bytes()
        new = json.loads(cut_wal)
        cut_pid = check_process(True)
        new_owner = {key:new["detail"][key] for key in ("id","page","candidate")}
        require(new["phase"] == "committed" and new_owner["id"] != old_id and
                new_owner["candidate"] == old_owner["candidate"] and new["previous"] == prior["detail"] and
                new["previous_manifest"] == prior["manifest"] and
                journal["new_native_owner"] == new_owner and
                journal["trial_binding"]["owner"] == new_owner and "rollback_intent" not in journal and
                not os.path.lexists(held) and cut_pid is not None and cut_pid != old_pid and
                stopped_list_kernel_census() == before_rules and
                _release_hash(ACTIVE, 0) == verify_seal(WORK / new_owner["id"], owner=0)["sha256"]["release"],
                "S13_REMOVE_RECOVERY_COMMIT_STATE")
        print("S13_NATIVE_REMOVE_POSTCOMMIT_CUT=PASS", flush=True)
        if auto:
            # Exercise the actual cold-forward path, not receipt-only recovery
            # of the live trial. Original Stop owns P1/ACK and IPFW.
            cut_learning, cut_debug = schema3_receipts(new_owner["id"],cut_pid)
            service_action("stop")
            require(check_process(False) is None and JOURNAL.read_bytes() == cut_wal and
                    json.loads((pending/"journal.json").read_bytes()) == journal and
                    not os.path.lexists(held) and
                    (CONFIG.read_bytes(),config_identity(CONFIG.lstat())) == saved and
                    stopped_list_kernel_census() == ([],before_rules[1]),
                    "S13_REMOVE_FORWARD_COLD_STOP_DRIFT")
            stopped_receipts(new_owner["id"],cut_learning,cut_debug)
            print("S13_NATIVE_REMOVE_POSTCOMMIT_STOPPED=PASS",flush=True)
        recover_exact("REMOVED")
        if auto:
            successor = json.loads(JOURNAL.read_bytes())
            successor_id = committed_id()
            successor_pid = check_process(True)
            require(successor_id not in (old_id,new_owner["id"]) and
                    successor_pid is not None and successor_pid != cut_pid and
                    successor["previous"] == new["detail"] and
                    successor["previous_manifest"] == new["manifest"] and
                    successor["detail"]["base"] == successor["detail"]["candidate"] == old_owner["candidate"] and
                    successor["detail"]["changed_fields"] == [] and
                    successor["manifest"]["schema"] == 2 and
                    not os.path.lexists(path),
                    "S13_REMOVE_RECOVERY_NEW_OWNER_CHANGED")
            schema3_receipts(successor_id,successor_pid)
            # Final exact predecessor is the committed trial, not the
            # original pre-Remove owner or the restored generation.
            prior,old_id,old_pid = new,new_owner["id"],cut_pid
        else:
            require(JOURNAL.read_bytes() == cut_wal and check_process(True) == cut_pid,
                    "S13_REMOVE_RECOVERY_NEW_OWNER_CHANGED")
        print("S13_NATIVE_REMOVE_POSTCOMMIT_COMPLETED=PASS", flush=True)
    elif public_http:
        # Existing authenticated HTTP transport and correlated receipt oracle.
        # This is the one public destructive request, never a private fault
        # action or a retry. The native proof below is shared with the
        # already-qualified console path.
        require(os.environ.get(fixture.FLAG) == "1" and
                os.environ.get("GITHUB_ACTIONS") == "true" and
                not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
                "S13_REMOVE_HTTP_DISPOSABLE_REQUIRED")
        voice = module("stage2-opnsense-real-native-voice-http.py")
        try:
            web = voice.GuestHttps()
            voice.login(web)
            general = web.request("GET", "/ui/zapret")
            require("resourcesRemovePlan" in general and "resourcesRemove" in general and
                    "zapretExtraRemove" in general, "S13_REMOVE_HTTP_INSTALLED_ACTIONS")
            require(fixture.plan_shape(web.api("POST", fixture.SERVICE_BASE + "resourcesRemovePlan", {}),
                        total=1, lua=1, bin_count=0) == witness and
                    json.loads(JOURNAL.read_bytes()) == prior and check_process(True) == old_pid and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved and
                    path.read_bytes() == fixture.FIXTURE and
                    stopped_list_kernel_census() == before_rules, "S13_REMOVE_HTTP_PLAN_DRIFT")
            started = web.api("POST", fixture.SERVICE_BASE + "resourcesRemove",
                              {"inventory_sha256": witness, "confirmation": "REMOVE 1"})
            require(started.get("status") == "ok" and started.get("started") is True and
                    re.fullmatch(r"[a-f0-9]{32}", str(started.get("operation", ""))) is not None,
                    "S13_REMOVE_HTTP_START_NOT_CONFIRMED")
            terminal = fixture.poll_terminal(web, started["operation"])
            require(terminal.get("operation") == started["operation"] and
                    terminal.get("phase") == "not_installed" and
                    terminal.get("installed") is False and terminal.get("busy") is False,
                    "S13_REMOVE_HTTP_TERMINAL_NOT_CONFIRMED")
        except (fixture.Refusal, voice.Refusal) as exc:
            raise Refused("S13_REMOVE_HTTP_PUBLIC_REFUSED:" + type(exc).__name__) from None
        print("S13_NATIVE_REMOVE_HTTP_CORRELATED=PASS", flush=True)
    else:
        reply = command(str(launcher), "remove-test", witness, timeout=420)
    if not recovery and not public_http and reply.returncode != 0:
        # Preserve only finite diagnostic tokens and an independent physical
        # snapshot, never arbitrary worker stderr, Config, argv or raw WAL.
        raw = reply.stderr if isinstance(reply.stderr, str) else ""
        codes = re.findall(r"(?m)^EXTRA_RESOURCES_(?:FAILED|RESTORE_FAILED|RECOVERY_REQUIRED): "
                           r"(?:REMOVE_FAILED_RESTORED: )?native common Remove trial not attested: "
                           r"ORIGINAL_SOURCE_GATE_REFUSAL=((?:S13_REMOVE_|S13_STOPPED_|S10_|ORIGINAL_|BOUND_|QUIESCENT_|RECOVERY_)[A-Z0-9_]{1,43})$",
                           raw) if len(raw) <= 8192 else []
        code = codes[0] if len(codes) == 1 else "UNCLASSIFIED"
        status = command(str(SERVICE), "status", timeout=60)
        print("S13_NATIVE_REMOVE_FAILURE=" + json.dumps({
            "worker_rc": reply.returncode, "checkpoint": code,
            "status": _running_status_failure_diagnostic(status)}, sort_keys=True), flush=True)
        raise Refused("S13_REMOVE_NATIVE_TRIAL_REFUSED:rc=" + str(reply.returncode))
    if not recovery and not public_http:
        require(json.loads(reply.stdout) == {"status": "REMOVED", "lua": 1, "bin": 0,
                "removed": 1, "restarted": True}, "S13_REMOVE_NATIVE_TERMINAL_RECEIPT")
    final_id, final_pid = committed_id(), check_process(True)
    current = json.loads(JOURNAL.read_bytes())
    require(final_id != old_id and final_pid is not None and final_pid != old_pid and
            current["manifest"]["schema"] == (2 if auto else 1) and current["manifest"]["generation"] == final_id and
            current["previous"] == prior["detail"] and current["previous_manifest"] == prior["manifest"] and
            current["detail"]["base"] == current["detail"]["candidate"] == prior["detail"]["candidate"] and
            current["detail"]["changed_fields"] == [] and
            not any(key in current for key in ("found", "failure", "stop_force", "stop_cleanup")) and
            _release_hash(ACTIVE, 0) == verify_seal(WORK / final_id, owner=0)["sha256"]["release"],
            "S13_REMOVE_NATIVE_NEW_OWNER_SCOPE")
    final, _ = plan(0)
    require(final["upstream"] == upstream and reconcile.installed_resources(root) == upstream and
            not any(os.path.lexists(p) for p in (path, state / "transaction",
                root / ".extra-resources-remove-quarantine", state / "installed.json")) and
            (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved and
            stopped_list_kernel_census() == before_rules,
            "S13_REMOVE_NATIVE_FINAL_STATE")
    print("S13_NATIVE_REMOVE_" + mode.upper() + "_COMMITTED=PASS", flush=True)
    return current


def stopped_list_matrix(head: str, baseline: str, *, first_on: bool = False,
                        reusable: bool = False, remove_trial: bool = False,
                        remove_recovery: bool = False, wan_only: bool = False, known_only: bool = False,
                        wan_change_only: bool = False) -> dict:
    """Genuine clean installed original schema1 first ON/OFF + STOPPED deltas.

    No Zapret Config editing, synthetic WAL, engine substitutes, or direct IPFW writes.
    One private assigned OPT is prepared via native Config before first Apply.
    Prove old and new exact pins, Config model, actual process and foreign rules.
    """
    backend = SERVICE.parent / "backend"
    sys.path.insert(0, str(backend))
    from shared_apply_seal import verify_seal, _release_hash, WORK
    from voice_live_inspect import _ipfw_kernel_confirmed_absent
    require(not wan_change_only or wan_only, "S14_WAN_RELOAD_MODE_CONFLICT")
    require(not wan_only or not any((reusable, first_on, remove_trial, remove_recovery)),
            "S14_WAN_RELOAD_MODE_CONFLICT")
    if wan_only:
        require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
                "S14_WAN_RELOAD_REUSABLE_GUEST_FORBIDDEN")
    require((not reusable or not first_on) and (not remove_trial or reusable) and
            (not remove_recovery or not any((reusable, first_on, remove_trial))), "NCE_LIST_MODE_CONFLICT")
    require(not known_only or (reusable and not any((first_on, remove_trial, remove_recovery, wan_only))),
            "S14_KNOWN_RELOAD_MODE_CONFLICT")
    if reusable:
        foreign_config = reusable_config_projection()
        node = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
        require(node is not None and node.findtext("general/autorestart", "off") == "off",
                "NCE_LIST_SCHEDULER_NOT_OFF")
    else:
        temporary_wan, temporary_device = prepare_private_wan_assignment()
    wan_foreign_config = reusable_config_projection() if wan_change_only else None
    initial = stopped_list_kernel_census()
    require(initial is not None or _ipfw_kernel_confirmed_absent(),
            "S13_STOPPED_LIST_FOREIGN_RULES_UNREADABLE")
    require(initial is None or not initial[0],
            "S13_STOPPED_LIST_UNEXPECTED_INITIAL_OWNED_RULE")
    foreign = None if initial is None else initial[1]
    previous = None
    results = []
    def kernel(enabled):
        nonlocal foreign
        census = stopped_list_kernel_census()
        if census is None:
            require(not enabled and foreign is None and _ipfw_kernel_confirmed_absent(),
                    "S13_STOPPED_LIST_KERNEL_UNREADABLE")
            return
        owned, current = census
        if foreign is None:
            # First legitimate IPFW load has only the inherent default tail,
            # including the FreeBSD 15 kernel counter if present. No other
            # foreign rule may appear. Log numbers, not raw rules.
            require(stopped_list_default_tail(current),
                    "S13_STOPPED_LIST_UNEXPECTED_FIRST_FOREIGN_RULE:numbers=" +
                    ",".join(row.split()[0] for row in current[:32]))
            foreign = current
        require(current == foreign and bool(owned) == enabled,
                "S13_STOPPED_LIST_KERNEL_CHANGED:owned=" + str(len(owned)) +
                ":foreign_equal=" + str(current == foreign))
    def apply(label, fields, enabled, mode, *, stop_after=True, wan="lo0", device=None):
        nonlocal previous
        require(not PID.exists(), "S13_STOPPED_LIST_PREDECESSOR_NOT_STOPPED")
        check_process(False)
        config_before = CONFIG.read_bytes()
        reply = subprocess.run([str(SERVICE), "shared-apply-run", "strategies",
                                envelope(fields, baseline)],
            env=owner_service_environment(), capture_output=True, text=True, timeout=420, check=False)
        if reply.returncode != 0:
            try:
                after = json.loads(JOURNAL.read_bytes()) if JOURNAL.stat().st_size <= 8192 else {}
                phase = after.get("phase")
                if phase not in ("prepared","activating","activated","config-saved","committed","restored"):
                    phase = "unknown"
                former = None if previous is None else previous["detail"]["id"]
                selected = (after.get("previous", {}).get("id") if phase == "restored"
                            else after.get("detail", {}).get("id"))
                saved = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
                actual = saved.findtext("general/enabled") if saved is not None else None
                if actual not in ("0","1"):
                    actual = "unknown"
                census = stopped_list_kernel_census()
                print("S13_NATIVE_STOPPED_LIST_REFUSAL_STATE=" + json.dumps({
                    "phase":phase,"old_owner_selected":former is not None and selected==former,
                    "bound_candidate":after.get("manifest", {}).get("schema")==1,
                    "stopped_checkpoint":"stopped_predecessor" in after,
                    "enabled":actual,"child_pidfile":PID.is_file(),
                    "monitor_pidfile":Path("/var/run/zapret2-supervisor-monitor.pid").is_file(),
                    "config_unchanged":CONFIG.read_bytes()==config_before,
                    "old_pin_exact":previous is not None and after.get("previous_manifest")==previous["manifest"],
                    "old_release_exact":previous is not None and _release_hash(ACTIVE, 0)==
                        verify_seal(WORK / former, owner=0)["sha256"]["release"],
                    "owned_ipfw_count":len(census[0]) if census is not None else None,
                    "foreign_ipfw_same":census is not None and census[1]==foreign,
                    "refusal_codes":sorted({line for line in reply.stderr.splitlines()
                        if re.fullmatch(r"S13_STOPPED_APPLY_REFUSAL=[A-Z0-9_]{1,64}",line)})[:8]
                },sort_keys=True),flush=True)
            except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError,ET.ParseError):
                print("S13_NATIVE_STOPPED_LIST_REFUSAL_STATE=unavailable",flush=True)
        ident = committed_id() if reply.returncode == 0 else None
        choice = "START" if enabled else "SAVE_ONLY"
        require(reply.returncode == 0 and
                reply.stdout.splitlines() == ["apply-decision=" + choice, "applied-id=" + str(ident)],
                "S13_STOPPED_LIST_" + label + "_APPLY_REFUSED:rc=" + str(reply.returncode) +
                ":" + (reply.stdout + reply.stderr)[-500:])
        record = json.loads(JOURNAL.read_bytes())
        require(record["manifest"]["schema"] == 1 and
                record["manifest"]["generation"] == ident and
                record["manifest"]["candidate_sha256"] == record["detail"]["candidate"] and
                "stopped_predecessor" not in record and "found" not in record and
                "running_predecessor" not in record and
                (previous is None or
                 (ident != previous["detail"]["id"] and
                  record["previous"] == previous["detail"] and
                  record["previous_manifest"] == previous["manifest"] and
                  record["detail"]["base"] == previous["detail"]["candidate"])),
                "S13_STOPPED_LIST_" + label + "_WAL_SCOPE")
        if previous is None:
            require("previous" not in record and "previous_manifest" not in record,
                    "S13_STOPPED_LIST_FIRST_PREDECESSOR_INVENTED")
        release = verify_seal(WORK / ident, owner=0)["sha256"]["release"]
        require(_release_hash(ACTIVE, 0) == release,
                "S13_STOPPED_LIST_" + label + "_TREE_CHANGED")
        if previous is not None:
            backup = ACTIVE.with_name("runtime-v2-backups") / (ACTIVE.name + "-" + ident)
            require(_release_hash(backup, 0) ==
                    verify_seal(WORK / previous["detail"]["id"], owner=0)["sha256"]["release"],
                    "S13_STOPPED_LIST_" + label + "_BACKUP_CHANGED")
        root = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
        require(root is not None and root.findtext("general/enabled") == ("1" if enabled else "0") and
                root.findtext("general/waninterface") == wan and root.findtext("hostlist/mode") == mode,
                "S13_STOPPED_LIST_" + label + "_CONFIG_CHANGED")
        if set(fields) == {"general"} and set(fields["general"]) == {"waninterface"}:
            require(record["detail"]["changed_fields"] == ["general.waninterface"],
                    "S13_STOPPED_LIST_" + label + "_WAN_DELTA_CHANGED")
        if device is not None:
            require(enabled, "S13_STOPPED_LIST_WAN_DEVICE_EXPECTS_ENABLED")
            capture = json.loads((ACTIVE / "voice-plan.json").read_bytes())["capture"]
            require(capture["logical_wan"] == wan and capture["wan"] == device and
                    "general.waninterface" in record["detail"]["changed_fields"],
                    "S13_STOPPED_LIST_" + label + "_WAN_CAPTURE_CHANGED")
        pid = check_process(enabled)
        kernel(enabled)
        require(committed_id() == ident, "S13_STOPPED_LIST_" + label + "_OWNER_CHANGED")
        previous = record
        results.append({"case":label, "generation":ident, "pid":pid, "decision":choice})
        print("S13_NATIVE_STOPPED_LIST_" + label + "=PASS", flush=True)
        if enabled and stop_after:
            saved, wal = CONFIG.read_bytes(), JOURNAL.read_bytes()
            service_action("stop")
            check_process(False)
            kernel(False)
            require(CONFIG.read_bytes() == saved and JOURNAL.read_bytes() == wal,
                    "S13_STOPPED_LIST_" + label + "_STOP_CHANGED_OWNER")
    if known_only:
        return focused_known_reload(head, apply, kernel)
    if wan_only and not wan_change_only:
        return focused_static_ipv6_wan(head, temporary_wan, temporary_device, apply, kernel)
    if remove_recovery:
        # Dedicated disposable guest, no TNAS reusable fault route.
        foreign_config = reusable_config_projection()
        apply("FIRST_OFF", {"general":{"waninterface":"lo0","enabled":"0"},
                            "hostlist":{"mode":"list"}}, False, "list")
        apply("REMOVE_RECOVERY_LIST", {"general":{"enabled":"1"},
                  "hostlist":{"mode":"list"}}, True, "list", stop_after=False)
        previous = native_list_remove_trial("list", previous, recovery=True)
        saved = CONFIG.read_bytes(), config_identity(CONFIG.lstat())
        wal = JOURNAL.read_bytes()
        service_action("stop")
        require(check_process(False) is None and JOURNAL.read_bytes() == wal and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved and
                reusable_config_projection() == foreign_config,
                "S13_REMOVE_RECOVERY_FINAL_STOP_DRIFT")
        kernel(False)
        print("S13_NATIVE_REMOVE_RECOVERY_FINAL_STOPPED=PASS", flush=True)
        return {"status":"PASS_S13_NATIVE_REMOVE_INTERRUPTION_RECOVERY", "source_sha":head,
                "generation":previous["detail"]["id"], "precommit_original_inode":True,
                "postcommit_forward_only":True, "terminal_stopped":True,
                "saved_config_preserved":True, "foreign_config_preserved":True,
                "foreign_ipfw_preserved":True, "actual_power_reboot":False,
                "controlled_process_interruptions":True}
    if remove_trial:
        # One clean installed fixture, both inert modes, no unrelated matrix.
        apply("FIRST_OFF", {"general":{"waninterface":"lo0","enabled":"0"},
                            "hostlist":{"mode":"list"}}, False, "list")
        generations = {}
        for mode in ("list", "all"):
            apply("REMOVE_" + mode.upper(), {"general":{"enabled":"1"},
                  "hostlist":{"mode":mode}}, True, mode, stop_after=False)
            previous = native_list_remove_trial(mode, previous)
            generations[mode] = previous["detail"]["id"]
            saved = CONFIG.read_bytes(), config_identity(CONFIG.lstat())
            wal = JOURNAL.read_bytes()
            service_action("stop")
            require(check_process(False) is None and JOURNAL.read_bytes() == wal and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == saved,
                    "S13_REMOVE_NATIVE_FINAL_STOP_DRIFT")
            kernel(False)
        require(reusable_config_projection() == foreign_config,
                "S13_REMOVE_NATIVE_FOREIGN_CONFIG_DRIFT")
        print("S13_NATIVE_REMOVE_FINAL_STOPPED=PASS", flush=True)
        return {"status":"PASS_S13_NATIVE_ALL_LIST_REMOVE", "source_sha":head,
                "list_generation":generations["list"], "all_generation":generations["all"],
                "list_remove":True, "all_remove":True, "saved_config_preserved":True,
                "foreign_ipfw_preserved":True, "foreign_config_preserved":True,
                "terminal_stopped":True, "foreground_native_worker":True,
                "authenticated_http_tested":False, "fault_recovery_tested":False,
                "actual_power_reboot":False}
    if first_on:
        # Distinct unproven first generation: no WAL, active release, PID,
        # or previously committed OFF owner may stand in for genuine cold ON.
        require(not any(p.exists() or p.is_symlink() for p in (JOURNAL, ACTIVE, PID)),
                "S13_FIRST_ON_NOT_VIRGIN")
        apply("FIRST_ON", {"general":{"waninterface":"lo0","enabled":"1"},
                           "hostlist":{"mode":"list"}}, True, "list")
        # Existing helper proved committed first ON and public Stop without
        # Config/WAL mutation. Disable the saved ON owner through real Apply
        # so the same remaining matrix starts from a genuine saved OFF.
        apply("FIRST_ON_TO_OFF", {"general":{"enabled":"0"}}, False, "list")
    else:
        apply("FIRST_OFF", {"general":{"waninterface":"lo0","enabled":"0"},
                            "hostlist":{"mode":"list"}}, False, "list")
    apply("OFF_OFF", {"hostlist":{"mode":"all"}}, False, "all")
    if not reusable:
        apply("OFF_WAN_CHANGE", {"general":{"waninterface":temporary_wan}},
              False, "all", wan=temporary_wan)
        apply("OFF_WAN_RETURN", {"general":{"waninterface":"lo0"}}, False, "all")
    apply("OFF_ON", {"general":{"enabled":"1"},"hostlist":{"mode":"list"}}, True, "list")
    apply("ON_ON", {"hostlist":{"mode":"all"}}, True, "all")
    if not reusable:
        apply("ON_WAN_CHANGE", {"general":{"waninterface":temporary_wan}},
              True, "all", wan=temporary_wan, device=temporary_device)
        apply("ON_WAN_RETURN", {"general":{"waninterface":"lo0"}},
              True, "all", device="lo0")
    apply("ON_OFF", {"general":{"enabled":"0"},"hostlist":{"mode":"list"}}, False, "list")
    # Reuse the same real-child early-exit proof for absent and existing
    # idle producer, never introduce another fault mechanism.
    def stopped_early_exit_then_retry(*, idle_pin=None, assert_idle=None):
        native_root()
        expected_marker = {"enabled": True}
        if idle_pin is not None:
            expected_marker["idle_producer_sha256"] = idle_pin
        prior = previous
        old_id = prior["detail"]["id"]
        old_config = CONFIG.read_bytes()
        old_seal = verify_seal(WORK / old_id, owner=0)
        old_release = old_seal["sha256"]["release"]
        require(check_process(False) is None and _release_hash(ACTIVE, 0) == old_release,
                "S13_STOPPED_LIST_ROLLBACK_BASE_NOT_STOPPED")
        kernel(False)
        stop_watcher = threading.Event()
        injected = []
        errors = []

        def watch_new_child():
            deadline = time.monotonic() + 180
            while not stop_watcher.is_set() and time.monotonic() < deadline:
                try:
                    record = json.loads(JOURNAL.read_bytes())
                    ident = record.get("detail", {}).get("id", "")
                    if (record.get("phase") != "activating" or
                            record.get("previous") != prior["detail"] or
                            record.get("previous_manifest") != prior["manifest"] or
                            record.get("manifest", {}).get("schema") != 1 or
                            record.get("manifest", {}).get("generation") != ident or
                            record.get("stopped_predecessor") != expected_marker or
                            not re.fullmatch(r"[a-f0-9]{32}", ident) or ident == old_id or
                            not PID.is_file() or PID.is_symlink()):
                        stop_watcher.wait(0.025)
                        continue
                    raw = PID.read_text().strip()
                    if not raw.isascii() or not raw.isdecimal() or int(raw) <= 1:
                        stop_watcher.wait(0.025)
                        continue
                    fresh = int(raw)
                    def identity():
                        probe = command("/bin/ps", "-ww", "-p", str(fresh),
                                        "-o", "lstart=", "-o", "command=", timeout=5)
                        lines = probe.stdout.splitlines()
                        if probe.returncode != 0 or len(lines) != 1:
                            return None
                        if str(ENGINE) + " " not in lines[0]:
                            return None
                        return lines[0]
                    first = identity()
                    census = command("/bin/ps", "-axww", "-o", "pid=", "-o", "command=", timeout=5)
                    children = [row.strip().split(None, 1) for row in census.stdout.splitlines()
                                if row.strip()]
                    owned_children = [row[0] for row in children if len(row) == 2 and
                                      (row[1] == str(ENGINE) or row[1].startswith(str(ENGINE) + " "))]
                    if (first is not None and census.returncode == 0 and
                            owned_children == [raw] and identity() == first and
                            PID.read_text().strip() == raw and
                            json.loads(JOURNAL.read_bytes()) == record and
                            CONFIG.read_bytes() == old_config and not stop_watcher.is_set()):
                        os.kill(fresh, signal.SIGKILL)
                        injected.append((fresh, record))
                        return
                except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
                    errors.append(type(exc).__name__)
                    return
                stop_watcher.wait(0.025)
            if not stop_watcher.is_set():
                errors.append("deadline")

        watcher = threading.Thread(target=watch_new_child, name="s13-stopped-list-early-exit",
                                   daemon=True)
        watcher.start()
        try:
            failed = subprocess.run([str(SERVICE), "shared-apply-run", "strategies",
                                     envelope({"general":{"enabled":"1"},
                                               "hostlist":{"mode":"all"}}, baseline)],
                env=owner_service_environment(), capture_output=True, text=True, timeout=420, check=False)
        finally:
            stop_watcher.set()
            watcher.join(timeout=10)
        restored = json.loads(JOURNAL.read_bytes())
        print("S13_NATIVE_STOPPED_LIST_EARLY_EXIT_EVIDENCE=" + json.dumps({
            "rc":failed.returncode, "injected":len(injected), "watcher_errors":errors,
            "watcher_joined":not watcher.is_alive(),
            "restored":restored.get("phase") == "restored",
            "old_pin":restored.get("previous_manifest") == prior["manifest"],
            "config_unchanged":CONFIG.read_bytes() == old_config,
            "false_success":any(line.startswith(("apply-decision=", "applied-id="))
                                for line in failed.stdout.splitlines())}, sort_keys=True), flush=True)
        require(not watcher.is_alive() and not errors and len(injected) == 1 and
                failed.returncode != 0 and
                not any(line.startswith(("apply-decision=", "applied-id="))
                        for line in failed.stdout.splitlines()),
                "S13_STOPPED_LIST_EARLY_EXIT_NOT_INJECTED_OR_FALSE_SUCCESS")
        fresh, pending = injected[0]
        aborted = pending["detail"]["id"]
        expected = {key:value for key,value in pending.items() if key != "stopped_predecessor"}
        expected["phase"] = "restored"
        require(restored == expected and CONFIG.read_bytes() == old_config and
                verify_seal(WORK / old_id, owner=0) == old_seal and
                verify_seal(WORK / aborted, owner=0)["sha256"]["release"] and
                _release_hash(ACTIVE, 0) == old_release and
                check_process(False) is None and
                not any(path.exists() or path.is_symlink() for path in (
                    ACTIVE.parent / ("." + ACTIVE.name + ".stage." + aborted),
                    ACTIVE.parent / ("." + ACTIVE.name + ".old." + aborted))),
                "S13_STOPPED_LIST_EARLY_EXIT_OLD_OWNER_NOT_RESTORED")
        kernel(False)
        print("S13_NATIVE_STOPPED_LIST_" + ("IDLE_" if idle_pin is not None else "") +
              "EARLY_EXIT_RESTORED=PASS", flush=True)
        if idle_pin is not None:
            assert_idle()
        apply("IDLE_RESTORED_RETRY" if idle_pin is not None else "RESTORED_RETRY",
              {"general":{"enabled":"1"},"hostlist":{"mode":"all"}},
              True, "all", stop_after=False)
        if idle_pin is not None:
            assert_idle()
        require(previous["detail"]["id"] not in (old_id, aborted) and results[-1]["pid"] != fresh,
                "S13_STOPPED_LIST_RETRY_REUSED_ABORTED_OWNER")
        print("S13_NATIVE_STOPPED_LIST_" + ("IDLE_" if idle_pin is not None else "") +
              "RESTORED_RETRY=PASS", flush=True)
        return old_id, aborted, fresh
    if reusable:
        apply("ORDINARY_RUNNING_START",
              {"general":{"enabled":"1"},"hostlist":{"mode":"all"}},
              True, "all", stop_after=False)
    else:
        old_id, aborted, fresh = stopped_early_exit_then_retry()
    # Ordinary public RUNNING actions on the very same installed schema1
    # owner. No fake live witness, forced restart, or direct Config changes.
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid")
    def file_image(path):
        require(path.is_file() and not path.is_symlink(),
                "S13_RUNNING_LIST_WITNESS_MISSING")
        st = path.stat()
        return (path.read_bytes(), st.st_dev, st.st_ino, st.st_size,
                st.st_mtime_ns, st.st_ctime_ns)

    def running_image():
        pid = check_process(True)
        require(pid is not None, "S13_RUNNING_LIST_PID_MISSING")
        mon = file_image(monitor)
        mon_raw = mon[0].strip()
        require(mon_raw.isdigit() and int(mon_raw) > 1 and int(mon_raw) != pid,
                "S13_RUNNING_LIST_MONITOR_PID_MISSING")
        birth = command("/bin/ps", "-ww", "-p", str(pid),
                        "-o", "lstart=", "-o", "command=", timeout=10)
        mon_birth = command("/bin/ps", "-ww", "-p", mon_raw.decode("ascii"),
                            "-o", "lstart=", "-o", "command=", timeout=10)
        require(birth.returncode == mon_birth.returncode == 0 and
                birth.stdout.strip() and mon_birth.stdout.strip(),
                "S13_RUNNING_LIST_BIRTH_UNREADABLE")
        kernel(True)
        rules = stopped_list_kernel_census()
        require(rules is not None and bool(rules[0]) and rules[1] == foreign,
                "S13_RUNNING_LIST_CENSUS_DRIFT")
        return {"pid":pid,"monitor":int(mon_raw),"config":file_image(CONFIG),
                "wal":file_image(JOURNAL),"pidfile":file_image(PID),
                "monitor_file":mon,"birth":birth.stdout,"monitor_birth":mon_birth.stdout,
                "rules":rules,"release":_release_hash(ACTIVE, 0)}

    def public_apply(fields):
        return subprocess.run([str(SERVICE), "shared-apply-run", "strategies",
                               envelope(fields, baseline)], env=owner_service_environment(),
                              capture_output=True, text=True, timeout=420, check=False)

    def exact_apply_receipt(reply, choice, ident):
        lines = reply.stdout.splitlines()
        exact = reply.returncode == 0 and lines == [
            "apply-decision=" + choice, "applied-id=" + ident]
        if not exact:
            # Read-only classification of atomic paths and process PID
            # files, including equality to the previously verified PID.
            # Do not signal a process, replay Apply or infer a terminal owner.
            # Distinguish an intentional preflight refusal (rc0) from
            # a different typed success or malformed receipt. Never print
            # arbitrary stderr, argv, domain data or Config.
            fixed = {"preflight-rejected=" + stage for stage in (
                "root-gate", "bootstrap", "model", "decode", "candidate",
                "wan-required", "candidate-plan", "candidate-validation",
                "candidate-xml", "candidate-size", "workspace", "render",
                "runtime-build", "seal", "found-intent", "found-intent-config-changed",
                "found-batch", "runtime-preflight", "validate", "stage")}
            fixed.update("apply-decision=" + decision for decision in (
                "NO_CHANGE", "SAVE_ONLY", "RELOAD", "RESTART", "START", "STOP"))
            record = json.loads(JOURNAL.read_bytes())
            phase = record.get("phase")
            print("S13_NATIVE_RUNNING_LIST_RECEIPT_DIAGNOSTIC=" + json.dumps({
                "expected":choice, "rc":reply.returncode, "line_count":len(lines),
                "typed":sorted(set(lines) & fixed),
                "refusal":sorted({line.split("=", 1)[1] for line in reply.stderr.splitlines()
                    if re.fullmatch(r"S13_RUNNING_APPLY_REFUSAL=(?:S13_RUNNING_HANDOFF_(?:UNKNOWN|PH0[1-3]|PY0[1-6]|SH(?:0[1-3]|1[4-9]|20)|(?:PL|GL|WL|NL|RL|FL|EL|BL)L[1-9][0-9]{0,4})|S13_LIST_PRECHECK_(?:OWNER|CONFIG|ENGINE|SOURCE|SOURCE_DRIFT|PRIOR|SEAL|CHOICE|WAN|PROCESS|RECHECK)|S13_LIST_APPLY_REFUSED_OR_UNCERTAIN|UNCLASSIFIED_PARITY_REFUSAL)", line)}),
                "expected_owner":("applied-id=" + ident) in lines,
                "phase":phase if phase in ("prepared","activating","activated",
                    "config-saved","committed","restored") else "unknown",
                "old_owner":record.get("detail", {}).get("id") == previous["detail"]["id"],
                "pending_paths": {
                    "backup": (ACTIVE.with_name("runtime-v2-backups") /
                               (ACTIVE.name + "-" + record["detail"]["id"])).exists(),
                    "stage": (ACTIVE.parent / ("." + ACTIVE.name + ".stage." + record["detail"]["id"])).exists(),
                    "park": (ACTIVE.parent / ("." + ACTIVE.name + ".old." + record["detail"]["id"])).exists()
                } if re.fullmatch(r"[a-f0-9]{32}", record.get("detail", {}).get("id", "")) else {},
                "pidfile_present":PID.is_file(),
                "monitor_present":monitor.is_file()
            }, sort_keys=True), flush=True)
        require(exact, "S13_RUNNING_LIST_" + choice + "_REFUSED:rc=" +
                str(reply.returncode))

    def verify_running_successor(prior, before, reply, choice, mode, *, unchanged=False, wan="lo0"):
        ident = committed_id() if reply.returncode == 0 else ""
        exact_apply_receipt(reply, choice, ident)
        record = json.loads(JOURNAL.read_bytes())
        require(ident != prior["detail"]["id"] and
                record["previous"] == prior["detail"] and
                record["previous_manifest"] == prior["manifest"] and
                record["manifest"]["schema"] == 1 and record["manifest"]["generation"] == ident and
                record["manifest"]["candidate_sha256"] == record["detail"]["candidate"] and
                record["detail"]["base"] == prior["detail"]["candidate"] and
                not any(key in record for key in ("running_predecessor","stopped_predecessor","found")),
                "S13_RUNNING_LIST_" + choice + "_WAL_SCOPE")
        release = verify_seal(WORK / ident, owner=0)["sha256"]["release"]
        backup = ACTIVE.with_name("runtime-v2-backups") / (ACTIVE.name + "-" + ident)
        require(_release_hash(ACTIVE, 0) == release and
                _release_hash(backup, 0) == before["release"] and
                verify_seal(WORK / prior["detail"]["id"], owner=0)["sha256"]["release"] ==
                before["release"], "S13_RUNNING_LIST_" + choice + "_TREE_CHANGED")
        root = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
        require(root is not None and root.findtext("general/enabled") ==
                ("0" if choice == "STOP" else "1") and
                root.findtext("general/waninterface") == wan and
                root.findtext("hostlist/mode") == mode,
                "S13_RUNNING_LIST_" + choice + "_CONFIG_CHANGED")
        if unchanged:
            require(file_image(CONFIG) == before["config"] and release == before["release"] and
                    record["detail"]["candidate"] == prior["detail"]["candidate"] and
                    record["detail"]["changed_fields"] == [],
                    "S13_RUNNING_LIST_UNCHANGED_RESTART_SAVED_CONFIG")
        else:
            require(record["detail"]["candidate"] != prior["detail"]["candidate"],
                    "S13_RUNNING_LIST_CHANGED_CANDIDATE_NOT_CHANGED")
        if choice == "STOP":
            require(check_process(False) is None and not monitor.exists(),
                    "S13_RUNNING_LIST_STOP_NOT_STOPPED")
            kernel(False)
            pid = None
        else:
            after = running_image()
            require(after["pid"] != before["pid"] and after["monitor"] != before["monitor"],
                    "S13_RUNNING_LIST_RESTART_REUSED_PROCESS")
            pid = after["pid"]
        require(committed_id() == ident, "S13_RUNNING_LIST_OWNER_CHANGED")
        return record, pid

    before = running_image()
    nc = public_apply({"general":{"enabled":"1","waninterface":"lo0"},
                       "hostlist":{"mode":"all"}})
    exact_apply_receipt(nc, "NO_CHANGE", previous["detail"]["id"])
    after = running_image()
    require(after == before, "S13_RUNNING_LIST_NO_CHANGE_MUTATED:" +
            ",".join(key for key in before if before[key] != after[key]))
    print("S13_NATIVE_RUNNING_LIST_NO_CHANGE=PASS", flush=True)

    reply = subprocess.run([str(SERVICE), "restart"], env=owner_service_environment(),
                           capture_output=True, text=True, timeout=420, check=False)
    previous, pid = verify_running_successor(previous, before, reply, "RESTART", "all",
                                              unchanged=True)
    results.append({"case":"RUNNING_EXPLICIT_RESTART","generation":previous["detail"]["id"],
                    "pid":pid,"decision":"RESTART"})
    print("S13_NATIVE_RUNNING_LIST_EXPLICIT_RESTART=PASS", flush=True)

    before = running_image()
    work_before = {p.name for p in WORK.iterdir()}
    reply = public_apply({"hostlist":{"mode":"list"}})
    # Native evidence of the originally generated detached candidate,
    # including byte-identical physical release versus changed Config.
    # This observation is read-only and does not authorize an Apply.
    new_work = [p for p in WORK.iterdir() if p.name not in work_before]
    if len(new_work) == 1 and re.fullmatch(r"[a-f0-9]{32}", new_work[0].name):
        work = new_work[0]
        try:
            proof = verify_seal(work, owner=0)
            plan = json.loads((work / "plan.json").read_bytes())
            print("S13_NATIVE_RUNNING_LIST_MODE_DELTA=" + json.dumps({
                "same_release":proof["sha256"]["release"] == before["release"],
                "mode_only":plan.get("changed_fields") == ["hostlist.mode"],
                "old_owner":json.loads(JOURNAL.read_bytes()).get("detail", {}).get("id") ==
                    previous["detail"]["id"],
                "same_saved_config":CONFIG.read_bytes() == before["config"][0]
            }, sort_keys=True), flush=True)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError):
            print("S13_NATIVE_RUNNING_LIST_MODE_DELTA=unavailable", flush=True)
    previous, pid = verify_running_successor(previous, before, reply, "RESTART", "list")
    results.append({"case":"RUNNING_STRUCTURAL_RESTART","generation":previous["detail"]["id"],
                    "pid":pid,"decision":"RESTART"})
    print("S13_NATIVE_RUNNING_LIST_STRUCTURAL_RESTART=PASS", flush=True)

    if not reusable:
        # Select the actual assigned OPT, not a raw unassigned kernel device.
        # The assignment and physical IP were qualified BEFORE first Apply.
        # Retain this private guest interface until the one-use VM is destroyed;
        # never edit interface assignments with a live plugin owner.
        for wan, device, label in ((temporary_wan, temporary_device, "RUNNING_WAN_CHANGE"),
                                   ("lo0", "lo0", "RUNNING_WAN_RETURN")):
            before = running_image()
            reply = public_apply({"general":{"waninterface":wan}})
            previous, pid = verify_running_successor(previous, before, reply,
                                                      "RESTART", "list", wan=wan)
            capture = json.loads((ACTIVE / "voice-plan.json").read_bytes())["capture"]
            require(previous["detail"]["changed_fields"] == ["general.waninterface"] and
                    capture["logical_wan"] == wan and capture["wan"] == device,
                    "S13_RUNNING_LIST_WAN_CAPTURE_NOT_EXACT")
            results.append({"case":label,"generation":previous["detail"]["id"],
                            "pid":pid,"decision":"RESTART"})
            print("S13_NATIVE_" + label + "=PASS", flush=True)
            if label == "RUNNING_WAN_CHANGE":
                verify_static_ipv6_reload(previous["detail"]["id"], wan, device, running_image)
                checked_wan_generation = previous["detail"]["id"]
        if wan_change_only:
            # Keep the exact failing ordinary-matrix prefix, including the
            # previous stopped/early-exit/retry/restart and running WAN change.
            # Once the original reverse is proved, stop before unrelated cases.
            generation = previous["detail"]["id"]
            saved, wal = CONFIG.read_bytes(), JOURNAL.read_bytes()
            service_action("stop")
            check_process(False)
            kernel(False)
            require(CONFIG.read_bytes() == saved and JOURNAL.read_bytes() == wal and
                    reusable_config_projection() == wan_foreign_config and
                    committed_id() == generation and generation != checked_wan_generation,
                    "S14_WAN_CHANGE_FINAL_STOP_DRIFT")
            print("S14_NATIVE_STATIC_IPV6_WAN_CHANGE_FINAL_STOPPED=PASS", flush=True)
            return {"status": "PASS_S14_STATIC_IPV6_RUNNING_WAN_CHANGE_RELOAD_CHECK",
                    "source_sha": head, "checked_generation": checked_wan_generation,
                    "generation": generation, "static_ipv6_reload_check": True,
                    "wan_reversed": True, "terminal_stopped": True,
                    "foreign_config_preserved": True, "foreign_ipfw_preserved": True,
                    "actual_power_reboot": False}

    # Establish one explicit Strategies-owned HOSTLIST selector. Use
    # reserved example domains, no Voice-owned IPSET edit or network probe.
    before = running_image()
    active_case, inactive_case = MANAGED_LIST_CASES
    reply = public_apply(managed_list_seed())
    previous, pid = verify_running_successor(previous, before, reply, "RESTART", "list")
    args = (ACTIVE / "dvtws.args").read_text()
    require("--hostlist=" + str(ACTIVE / "managed" / active_case[0]) in args and
            str(ACTIVE / "managed" / inactive_case[0]) not in args and
            (ACTIVE / "managed" / active_case[0]).read_text().splitlines() == [active_case[2]] and
            (ACTIVE / "managed" / inactive_case[0]).read_text().splitlines() == [inactive_case[2]],
            "S13_RUNNING_LIST_MANAGED_FIXTURE_NOT_QUALIFIED")
    results.append({"case":"RUNNING_MANAGED_SEED","generation":previous["detail"]["id"],
                    "pid":pid,"decision":"RESTART"})
    print("S13_NATIVE_RUNNING_LIST_MANAGED_SEED=PASS", flush=True)

    def verify_single_managed_change(prior, name, field, value, choice):
        require((name, field, value, choice) in
                tuple((name, field, after, choice)
                      for name, field, _, after, choice in MANAGED_LIST_CASES),
            "S13_RUNNING_LIST_MANAGED_CASE_INVALID")
        before = running_image()
        old_id = prior["detail"]["id"]
        prior_seal = verify_seal(WORK / old_id, owner=0)
        old_file = WORK / old_id / "release" / "managed" / name
        active_file = ACTIVE / "managed" / name
        former = old_file.read_bytes()
        require(active_file.read_bytes() == former and
                before["release"] == prior_seal["sha256"]["release"],
                "S13_RUNNING_LIST_MANAGED_OLD_BYTES_CHANGED")
        reply = public_apply({"hostlist":{field:value}})
        ident = committed_id() if reply.returncode == 0 else ""
        exact_apply_receipt(reply, choice, ident)
        record = json.loads(JOURNAL.read_bytes())
        require(ident != old_id and record["previous"] == prior["detail"] and
                record["previous_manifest"] == prior["manifest"] and
                record["manifest"]["schema"] == 1 and
                record["manifest"]["generation"] == ident and
                record["manifest"]["candidate_sha256"] == record["detail"]["candidate"] and
                record["detail"]["base"] == prior["detail"]["candidate"] and
                record["detail"]["candidate"] != prior["detail"]["candidate"] and
                record["detail"]["changed_fields"] == ["hostlist." + field] and
                not any(key in record for key in ("running_predecessor","stopped_predecessor","found","managed")),
                "S13_RUNNING_LIST_MANAGED_WAL_SCOPE")
        wanted = active_file.read_bytes()
        candidate_seal = verify_seal(WORK / ident, owner=0)
        require(former != wanted and wanted.decode("ascii").splitlines() == [value] and
                (WORK / ident / "release" / "managed" / name).read_bytes() == wanted and
                old_file.read_bytes() == former and verify_seal(WORK / old_id, owner=0) == prior_seal,
                "S13_RUNNING_LIST_MANAGED_FILE_NOT_EXACT")
        projected = _release_hash(WORK / old_id / "release", 0,
            replacement=("managed/" + name, hashlib.sha256(former).hexdigest(),
                         hashlib.sha256(wanted).hexdigest()))
        after = running_image()
        require(after["release"] == projected == candidate_seal["sha256"]["release"],
                "S13_RUNNING_LIST_MANAGED_NOT_ONE_FILE")
        stable = ("pid","monitor","pidfile","monitor_file","birth","monitor_birth","rules")
        require(all(after[key] == before[key] for key in stable),
                "S13_RUNNING_LIST_MANAGED_RESTART_OR_KERNEL_DRIFT:" +
                ",".join(key for key in stable if after[key] != before[key]))
        saved = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
        require(saved is not None and saved.findtext("general/enabled") == "1" and
                saved.findtext("general/waninterface") == "lo0" and
                saved.findtext("hostlist/mode") == "list" and
                (saved.findtext("hostlist/" + field) or "").splitlines() == [value] and
                after["config"][0] != before["config"][0] and committed_id() == ident,
                "S13_RUNNING_LIST_MANAGED_CONFIG_CHANGED")
        results.append({"case":"RUNNING_" + choice,"generation":ident,
                        "pid":after["pid"],"decision":choice})
        print("S13_NATIVE_RUNNING_LIST_" + choice + "=PASS", flush=True)
        return record

    for name, field, _, value, choice in MANAGED_LIST_CASES:
        previous = verify_single_managed_change(previous, name, field, value, choice)

    def disable_running():
        nonlocal previous, pid
        before = running_image()
        reply = public_apply({"general":{"enabled":"0"}})
        previous, pid = verify_running_successor(previous, before, reply, "STOP", "list")
        results.append({"case":"RUNNING_DISABLE","generation":previous["detail"]["id"],
                        "pid":pid,"decision":"STOP"})
        print("S13_NATIVE_RUNNING_LIST_DISABLE=PASS", flush=True)

    if reusable:
        disable_running()
        root = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
        require(root is not None and root.findtext("general/autorestart", "off") == "off"
                and reusable_config_projection() == foreign_config
                and check_process(False) is None,
                "NCE_LIST_FINAL_CONFIG_OR_PROCESS_DRIFT")
        kernel(False)
        expected = ["FIRST_OFF", "OFF_OFF", "OFF_ON", "ON_ON", "ON_OFF",
                    "ORDINARY_RUNNING_START", "RUNNING_EXPLICIT_RESTART",
                    "RUNNING_STRUCTURAL_RESTART", "RUNNING_MANAGED_SEED",
                    "RUNNING_RELOAD", "RUNNING_SAVE_ONLY", "RUNNING_DISABLE"]
        require([row["case"] for row in results] == expected,
                "NCE_LIST_CASE_SCOPE_CHANGED")
        print("NCE_NATIVE_LIST_FINAL_STOPPED=PASS", flush=True)
        return {"status": "PASS_NCE_LIST_ORDINARY_LIFECYCLE", "source_sha": head,
                "generation": previous["detail"]["id"],
                "stopped_matrix": True, "running_no_change": True,
                "running_explicit_restart": True, "running_structural_restart": True,
                "running_managed_reload": True, "running_managed_save_only": True,
                "running_disable": True, "foreign_config_preserved": True,
                "foreign_ipfw_preserved": True, "final_stopped": True,
                "assigned_opt_fixture": False, "disposable_fault_injection": False,
                "actual_power_reboot": False}

    # RL4: real two-list inactive SAVE_ONLY. Use a disposable explicit
    # IPSET-only profile; neither authored HOSTLIST is linked to dvtws2.
    before = running_image()
    seed = {"strategy": {"trafficargs": MANAGED_SEED_STRATEGY.replace("<HOSTLIST:youtube>", "<IPSET:telegram>")},
            "hostlist": {"telegramips": "192.0.2.10"}}
    previous, pid = verify_running_successor(previous, before, public_apply(seed), "RESTART", "list")
    saved = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(saved is not None and saved.findtext("hostlist/telegramips") == "192.0.2.10",
            "RL4_BATCH_IPSET_SEED_NOT_SAVED")
    baseline = saved.findtext("hostlist/telegramips")
    results.append({"case": "RL4_BATCH_SEED", "generation": previous["detail"]["id"],
                    "pid": pid, "decision": "RESTART"})
    prior = previous
    before = running_image()
    old_id = prior["detail"]["id"]
    old_release = WORK / old_id / "release"
    old_seal = verify_seal(WORK / old_id, owner=0)
    changes = (("hostlist-user.txt", "userdomains", "example.net"),
               ("hostlist-youtube.txt", "youtubedomains", "example.edu"))
    native_args = (ACTIVE / "dvtws.args").read_bytes()
    require(b"--ipset=" + str(ACTIVE / "managed/ipset-telegram.txt").encode() in native_args and
            all(str(ACTIVE / "managed" / name).encode() not in native_args for name, _, _ in changes),
            "RL4_BATCH_INACTIVE_SCOPE_NOT_QUALIFIED")
    former = {name: (old_release / "managed" / name).read_bytes() for name, _, _ in changes}
    reply = public_apply({"hostlist": {field: value for _, field, value in changes}})
    ident = committed_id() if reply.returncode == 0 else ""
    exact_apply_receipt(reply, "SAVE_ONLY", ident)
    previous = json.loads(JOURNAL.read_bytes())
    require(ident != old_id and previous["phase"] == "committed" and
            previous["previous"] == prior["detail"] and previous["previous_manifest"] == prior["manifest"] and
            previous["manifest"]["schema"] == 1 and previous["manifest"]["generation"] == ident and
            previous["manifest"]["candidate_sha256"] == previous["detail"]["candidate"] and
            previous["detail"]["base"] == prior["detail"]["candidate"] and
            previous["detail"]["candidate"] != prior["detail"]["candidate"] and
            set(previous["detail"]["changed_fields"]) == {"hostlist." + field for _, field, _ in changes} and
            not any(key in previous for key in ("managed", "found", "running_predecessor", "stopped_predecessor")),
            "RL4_BATCH_WAL_NOT_EXACT")
    saved = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(saved is not None and saved.findtext("general/enabled") == "1" and
            saved.findtext("hostlist/mode") == "list" and
            all(saved.findtext("hostlist/" + field) == value for _, field, value in changes),
            "RL4_BATCH_CONFIG_NOT_EXACT")
    projected = []
    for name, _, value in changes:
        wanted = (ACTIVE / "managed" / name).read_bytes()
        require(wanted.decode("ascii").splitlines() == [value] and wanted != former[name] and
                (WORK / ident / "release/managed" / name).read_bytes() == wanted and
                (old_release / "managed" / name).read_bytes() == former[name], "RL4_BATCH_BYTES_NOT_EXACT")
        projected.append(("managed/" + name, hashlib.sha256(former[name]).hexdigest(),
                          hashlib.sha256(wanted).hexdigest()))
    after = running_image()
    require(after["release"] == _release_hash(old_release, 0, replacements=tuple(projected)) ==
            verify_seal(WORK / ident, owner=0)["sha256"]["release"] and
            verify_seal(WORK / old_id, owner=0) == old_seal and
            (ACTIVE / "dvtws.args").read_bytes() == native_args and
            all(after[key] == before[key] for key in ("pid", "monitor", "pidfile", "monitor_file", "birth", "monitor_birth", "rules")) and
            after["config"][0] != before["config"][0], "RL4_BATCH_RUNTIME_OR_TREE_CHANGED")
    pid = after["pid"]
    results.append({"case": "RL4_MULTI_INACTIVE_SAVE_ONLY", "generation": ident,
                    "pid": pid, "decision": "SAVE_ONLY"})
    print("RL4_NATIVE_MULTI_INACTIVE_SAVE_ONLY=PASS", flush=True)

    # Real changed RUNNING Restart early exit, before Config save.
    # A distinct filter identifies the candidate child, never the old
    # or rollback child. Original FD9/PHP own all recovery and Config.
    native_root()
    prior = previous
    base_image = running_image()
    running_old_id = prior["detail"]["id"]
    prior_seal = verify_seal(WORK / running_old_id, owner=0)
    require("--filter-tcp=443" in base_image["birth"].split() and
            "--filter-tcp=80" not in base_image["birth"].split(),
            "S13_RUNNING_LIST_ROLLBACK_OLD_ARGV_NOT_QUALIFIED")
    candidate_strategy = MANAGED_SEED_STRATEGY.replace("--filter-tcp=443", "--filter-tcp=80", 1)
    retry_fields = {"strategy":{"trafficargs":candidate_strategy}}
    running_stop = threading.Event()
    running_injected = []
    running_errors = []

    def watch_running_candidate():
        deadline = time.monotonic() + 180
        while not running_stop.is_set() and time.monotonic() < deadline:
            try:
                record = json.loads(JOURNAL.read_bytes())
                detail = record.get("detail", {})
                ident = detail.get("id", "")
                pin = record.get("running_predecessor", {})
                if (record.get("phase") != "activating" or
                        record.get("previous") != prior["detail"] or
                        record.get("previous_manifest") != prior["manifest"] or
                        record.get("manifest", {}).get("schema") != 1 or
                        record.get("manifest", {}).get("generation") != ident or
                        record.get("manifest", {}).get("candidate_sha256") != detail.get("candidate") or
                        detail.get("base") != prior["detail"]["candidate"] or
                        detail.get("candidate") == detail.get("base") or
                        detail.get("changed_fields") != ["strategy.trafficargs"] or
                        pin.get("schema") != 1 or pin.get("state") != "running" or
                        pin.get("previous_id") != running_old_id or
                        pin.get("root_sha256") != prior["manifest"]["root_sha256"] or
                        pin.get("release_sha256") != base_image["release"] or
                        pin.get("config_sha256") != detail.get("base") or
                        not re.fullmatch(r"[a-f0-9]{32}", ident) or ident == running_old_id or
                        not PID.is_file() or PID.is_symlink()):
                    running_stop.wait(0.025)
                    continue
                raw = PID.read_text().strip()
                if (not raw.isascii() or not raw.isdecimal() or int(raw) <= 1 or
                        int(raw) in (base_image["pid"], base_image["monitor"])):
                    running_stop.wait(0.025)
                    continue
                new_pid = int(raw)

                def candidate_identity():
                    probe = command("/bin/ps", "-ww", "-p", str(new_pid),
                                    "-o", "lstart=", "-o", "command=", timeout=5)
                    lines = probe.stdout.splitlines()
                    if (probe.returncode or len(lines) != 1 or
                            str(ENGINE) + " " not in lines[0] or
                            "--filter-tcp=80" not in lines[0].split() or
                            "--filter-tcp=443" in lines[0].split()):
                        return None
                    return lines[0]

                first = candidate_identity()
                census = command("/bin/ps", "-axww", "-o", "pid=", "-o", "command=", timeout=5)
                children = [row.strip().split(None, 1) for row in census.stdout.splitlines()
                            if row.strip()]
                owned = [row[0] for row in children if len(row) == 2 and
                         (row[1] == str(ENGINE) or row[1].startswith(str(ENGINE) + " "))]
                if (first is not None and census.returncode == 0 and owned == [raw] and
                        candidate_identity() == first and PID.read_text().strip() == raw and
                        json.loads(JOURNAL.read_bytes()) == record and
                        CONFIG.read_bytes() == base_image["config"][0] and
                        not running_stop.is_set()):
                    os.kill(new_pid, signal.SIGKILL)
                    running_injected.append((new_pid, record))
                    return
            except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
                running_errors.append(type(exc).__name__)
                return
            running_stop.wait(0.025)
        if not running_stop.is_set():
            running_errors.append("deadline")

    worker = threading.Thread(target=watch_running_candidate,
                              name="s13-running-list-early-exit", daemon=True)
    worker.start()
    try:
        failed_running = public_apply(retry_fields)
    finally:
        running_stop.set()
        worker.join(timeout=10)
    pending_running = json.loads(JOURNAL.read_bytes())
    print("S13_NATIVE_RUNNING_LIST_EARLY_EXIT_EVIDENCE=" + json.dumps({
        "rc":failed_running.returncode, "injected":len(running_injected),
        "watcher_errors":running_errors, "watcher_joined":not worker.is_alive(),
        "phase":pending_running.get("phase") if pending_running.get("phase") in
            ("activating","activated","restored","committed") else "other",
        "config_unchanged":CONFIG.read_bytes() == base_image["config"][0],
        "false_success":any(line.startswith(("apply-decision=", "applied-id="))
                            for line in failed_running.stdout.splitlines())
    },sort_keys=True),flush=True)
    require(not worker.is_alive() and not running_errors and len(running_injected) == 1 and
            failed_running.returncode != 0 and
            not any(line.startswith(("apply-decision=", "applied-id="))
                    for line in failed_running.stdout.splitlines()) and
            CONFIG.read_bytes() == base_image["config"][0],
            "S13_RUNNING_LIST_EARLY_EXIT_NOT_INJECTED_OR_FALSE_SUCCESS")
    failed_pid, failed_record = running_injected[0]
    failed_id = failed_record["detail"]["id"]
    expected_restored = {k:v for k,v in failed_record.items() if k != "running_predecessor"}
    expected_restored["phase"] = "restored"
    require(pending_running in (failed_record, expected_restored),
            "S13_RUNNING_LIST_EARLY_EXIT_UNEXPECTED_WAL")
    failed_seal = verify_seal(WORK / failed_id, owner=0)
    require(failed_seal["sha256"]["release"] != base_image["release"],
            "S13_RUNNING_LIST_EARLY_EXIT_NOT_DISTINCT_RELEASE")
    # Explicit public Start reconciles the SAME pending WAL, not a second
    # Apply. It must restore old Config/owner or prove the already restored
    # warm owner; it must not activate the failed candidate.
    service_action("start")
    restored_running = json.loads(JOURNAL.read_bytes())
    after_rollback = running_image()
    require(restored_running == expected_restored and
            after_rollback["config"][0] == base_image["config"][0] and
            after_rollback["release"] == base_image["release"] and
            after_rollback["rules"] == base_image["rules"] and
            after_rollback["pid"] != failed_pid and
            "--filter-tcp=443" in after_rollback["birth"].split() and
            "--filter-tcp=80" not in after_rollback["birth"].split() and
            verify_seal(WORK / running_old_id, owner=0) == prior_seal and
            verify_seal(WORK / failed_id, owner=0) == failed_seal and
            not any(p.exists() or p.is_symlink() for p in (
                ACTIVE.parent / ("." + ACTIVE.name + ".stage." + failed_id),
                ACTIVE.parent / ("." + ACTIVE.name + ".old." + failed_id))),
            "S13_RUNNING_LIST_EARLY_EXIT_OLD_OWNER_NOT_RESTORED")
    print("S13_NATIVE_RUNNING_LIST_EARLY_EXIT_RESTORED=PASS",flush=True)
    # Both terminal states must use the genuine monitor callback and saved Start.
    # RESTORED selects previous, never the aborted detail or its manifest.
    def verify_post_ready_callback(stable_owner, *, restored, expected_filter, excluded_filter):
        native_root()
        stable = running_image()
        selected = stable_owner["previous"] if restored else stable_owner["detail"]
        stable_id = selected["id"]
        stable_seal = verify_seal(WORK / stable_id, owner=0)
        marker = "S13_NATIVE_RUNNING_LIST_" + ("RESTORED_" if restored else "") + "CALLBACK"
        require(stable_owner["phase"] == ("restored" if restored else "committed") and
                "failure" not in stable_owner and stable_id != failed_id and
                (not restored or (stable_owner == expected_restored and stable_id == running_old_id
                                  and stable_seal == prior_seal)) and
                json.loads(JOURNAL.read_bytes()) == stable_owner and running_image() == stable and
                expected_filter in stable["birth"].split() and excluded_filter not in stable["birth"].split(),
                marker + "_PREIMAGE_DRIFT")
        callback_log = Path("/var/log/zapret2/supervisor.log")
        log_before = callback_log.stat() if callback_log.is_file() and not callback_log.is_symlink() else None
        os.kill(stable["pid"], signal.SIGKILL)
        deadline = time.monotonic() + 180
        observed = None
        while time.monotonic() < deadline:
            record = json.loads(JOURNAL.read_bytes())
            if record != stable_owner:
                observed = record
                break
            time.sleep(0.25)
        event = observed.get("failure") if isinstance(observed, dict) else None
        print(marker + "_EVIDENCE=" + json.dumps({
            "recorded": isinstance(event, dict),
            "same_owner": isinstance(observed, dict) and
                          observed.get("detail") == stable_owner["detail"],
            "selected_owner_recorded": isinstance(event, dict) and event.get("operation_id") == stable_id,
            "restored": restored,
            "config_unchanged": file_image(CONFIG) == stable["config"],
            "pidfile_present": PID.exists(),
            "monitor_present": monitor.exists()
        }, sort_keys=True), flush=True)
        if not isinstance(event, dict):
            # No public Status here: it can reconcile. Observe only the
            # fixed log tokens appended since this callback and read-only
            # scoped kernel state. Never emit raw process or log contents.
            categories = []
            try:
                now = callback_log.lstat()
                if (log_before is not None and stat.S_ISREG(now.st_mode) and
                        (now.st_dev, now.st_ino) == (log_before.st_dev, log_before.st_ino) and
                        0 <= now.st_size - log_before.st_size <= 16384):
                    with callback_log.open("rb") as stream:
                        stream.seek(log_before.st_size)
                        raw = stream.read(16385)
                    if len(raw) <= 16384:
                        categories = [line.decode("ascii").split("=", 1)[1]
                                      for line in raw.splitlines()
                                      if re.fullmatch(rb"S13_RUNTIME_CALLBACK_REFUSAL=(?:LOCK_BUSY|OWNER|MONITOR|PREIMAGE|STOP_MONITOR|STOP_CHILD|ZERO|EXIT_PROOF|IPFW|FINAL|RECORD)", line)][:32]
            except OSError:
                pass
            census = stopped_list_kernel_census()
            current = json.loads(JOURNAL.read_bytes())
            print(marker + "_REFUSAL_DIAGNOSTIC=" + json.dumps({
                "categories": categories,
                "same_wal": current == stable_owner,
                "phase": current.get("phase") if current.get("phase") in ("restored", "committed") else "other",
                "owned_ipfw_count": len(census[0]) if census is not None else None,
                "foreign_ipfw_same": census is not None and census[1] == foreign,
                "supervisor_daemon_pidfile_present": Path("/var/run/zapret2-supervisor-daemon.pid").exists(),
                "release_unchanged": _release_hash(ACTIVE, 0) == stable["release"],
            }, sort_keys=True), flush=True)
        require(isinstance(event, dict) and observed == {**stable_owner, "failure": event} and
                set(event) == {"schema", "code", "action", "operation_id", "observed_at", "exit_status"} and
                event["schema"] == 1 and event["code"] == "ENGINE_EXIT_AFTER_READY" and
                event["action"] == "runtime-failure" and event["operation_id"] == stable_id and
                event["exit_status"] is None and isinstance(event["observed_at"], str) and
                re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", event["observed_at"]),
                marker + "_NOT_RECORDED")
        check_process(False)
        kernel(False)
        require(not monitor.exists() and not monitor.is_symlink() and
                file_image(CONFIG) == stable["config"] and
                _release_hash(ACTIVE, 0) == stable["release"] and
                verify_seal(WORK / stable_id, owner=0) == stable_seal and
                verify_seal(WORK / failed_id, owner=0) == failed_seal and
                json.loads(JOURNAL.read_bytes()) == observed,
                marker + "_STOPPED_PROOF_REFUSED")
        print(marker + "_STOPPED=PASS", flush=True)
        service_action("start")
        recovered = running_image()
        require(json.loads(JOURNAL.read_bytes()) == stable_owner and
                recovered["pid"] not in (stable["pid"], failed_pid) and
                expected_filter in recovered["birth"].split() and excluded_filter not in recovered["birth"].split() and
                recovered["config"] == stable["config"] and
                recovered["release"] == stable["release"] and recovered["rules"] == stable["rules"] and
                verify_seal(WORK / stable_id, owner=0) == stable_seal and
                verify_seal(WORK / failed_id, owner=0) == failed_seal,
                marker + "_START_NOT_RECOVERED")
        results.append({"case":"RUNNING_RESTORED_CALLBACK_RECOVERY" if restored else "RUNNING_CALLBACK_RECOVERY","generation":stable_id,
                        "pid":recovered["pid"],"decision":"START"})
        print(marker + "_RECOVERY=PASS", flush=True)

    verify_post_ready_callback(restored_running, restored=True,
                               expected_filter="--filter-tcp=443", excluded_filter="--filter-tcp=80")
    # Retry only as a distinct explicit user request, linked to old owner.
    before = running_image()
    reply = public_apply(retry_fields)
    previous, pid = verify_running_successor(prior, before, reply, "RESTART", "list")
    require(previous["detail"]["id"] not in (running_old_id, failed_id) and
            pid != failed_pid and "--filter-tcp=80" in running_image()["birth"].split() and
            verify_seal(WORK / failed_id, owner=0) == failed_seal,
            "S13_RUNNING_LIST_RETRY_REUSED_ABORTED_OWNER")
    results.append({"case":"RUNNING_RESTORED_RETRY","generation":previous["detail"]["id"],
                    "pid":pid,"decision":"RESTART"})
    print("S13_NATIVE_RUNNING_LIST_RESTORED_RETRY=PASS",flush=True)

    verify_post_ready_callback(previous, restored=False,
                               expected_filter="--filter-tcp=80", excluded_filter="--filter-tcp=443")

    # Different fault from child early exit: the new engine has actually
    # reached original durable ACTIVATED while Config still holds the old
    # model. Interrupt ONLY the installed original PHP worker in this
    # disposable guest before its single Config::save. Restore source first.
    native_root()
    cutover_prior = previous
    cutover_old = cutover_prior["detail"]["id"]
    cutover_base = running_image()
    cutover_old_seal = verify_seal(WORK / cutover_old, owner=0)
    require("--filter-tcp=80" in cutover_base["birth"].split() and
            "--filter-tcp=443" not in cutover_base["birth"].split(),
            "S13_RUNNING_ACTIVATED_BASE_NOT_QUALIFIED")
    php_path = SERVICE.with_name("shared_apply_config.php")
    php_repo = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php"
    require(php_repo.is_file() and not php_repo.is_symlink() and
            php_path.is_file() and not php_path.is_symlink() and
            php_path.read_bytes() == php_repo.read_bytes(),
            "S13_RUNNING_ACTIVATED_INSTALLED_PHP_NOT_EXACT")
    php_original = php_path.read_bytes()
    php_overlay = render_running_activated_exit(php_original)
    _install_disposable_retirement_overlay(php_path, php_overlay, php_original)
    try:
        lint = command("/usr/local/bin/php", "-l", str(php_path), timeout=20)
        require(lint.returncode == 0, "S13_RUNNING_ACTIVATED_OVERLAY_LINT_REFUSED")
        interrupted = public_apply({"strategy":{"trafficargs":MANAGED_SEED_STRATEGY}})
    finally:
        _install_disposable_retirement_overlay(php_path, php_original, php_overlay)
    cutover_pending = json.loads(JOURNAL.read_bytes())
    cutover_id = cutover_pending.get("detail", {}).get("id", "")
    print("S13_NATIVE_RUNNING_LIST_ACTIVATED_EXIT_EVIDENCE=" + json.dumps({
        "rc":interrupted.returncode,
        "phase":cutover_pending.get("phase"),
        "config_unchanged":CONFIG.read_bytes() == cutover_base["config"][0],
        "overlay_removed":php_path.read_bytes() == php_original,
        "false_success":any(line.startswith(("apply-decision=", "applied-id="))
                            for line in interrupted.stdout.splitlines())
    },sort_keys=True),flush=True)
    require(interrupted.returncode != 0 and
            not any(line.startswith(("apply-decision=", "applied-id="))
                    for line in interrupted.stdout.splitlines()) and
            cutover_pending["phase"] == "activated" and
            cutover_pending["previous"] == cutover_prior["detail"] and
            cutover_pending["previous_manifest"] == cutover_prior["manifest"] and
            cutover_pending["detail"]["base"] == cutover_prior["detail"]["candidate"] and
            cutover_pending["detail"]["candidate"] != cutover_pending["detail"]["base"] and
            cutover_pending["detail"]["changed_fields"] == ["strategy.trafficargs"] and
            re.fullmatch(r"[a-f0-9]{32}", cutover_id) and cutover_id != cutover_old and
            CONFIG.read_bytes() == cutover_base["config"][0] and
            php_path.read_bytes() == php_original and
            PID.is_file() and not PID.is_symlink() and
            PID.read_text().strip().isdigit(),
            "S13_RUNNING_ACTIVATED_EXIT_NOT_DURABLE_OR_FALSE_SUCCESS")
    cutover_new_seal = verify_seal(WORK / cutover_id, owner=0)
    cutover_new_pid = int(PID.read_text().strip())
    actual = command("/bin/ps", "-axww", "-o", "pid=", "-o", "command=", timeout=15)
    children = [row.strip().split(None, 1) for row in actual.stdout.splitlines()
                if row.strip()]
    engines = [row for row in children if len(row) == 2 and
               (row[1] == str(ENGINE) or row[1].startswith(str(ENGINE) + " "))]
    require(actual.returncode == 0 and len(engines) == 1 and
            engines[0][0] == str(cutover_new_pid) and cutover_new_pid != cutover_base["pid"] and
            "--filter-tcp=443" in engines[0][1].split() and
            "--filter-tcp=80" not in engines[0][1].split() and
            _release_hash(ACTIVE, 0) == cutover_new_seal["sha256"]["release"] and
            cutover_new_seal["sha256"]["release"] != cutover_base["release"],
            "S13_RUNNING_ACTIVATED_NEW_PHYSICAL_OWNER_NOT_PROVEN")
    kernel(True)
    # Ordinary Start reconciles the old saved Config; it must not replay
    # the abandoned save or leave the activated candidate running.
    service_action("start")
    cutover_after = running_image()
    cutover_restored = json.loads(JOURNAL.read_bytes())
    require(cutover_restored["phase"] == "restored" and
            cutover_restored["detail"] == cutover_pending["detail"] and
            cutover_restored["previous"] == cutover_prior["detail"] and
            cutover_restored["previous_manifest"] == cutover_prior["manifest"] and
            "running_predecessor" not in cutover_restored and
            cutover_after["config"][0] == cutover_base["config"][0] and
            cutover_after["release"] == cutover_base["release"] and
            cutover_after["rules"] == cutover_base["rules"] and
            cutover_after["pid"] != cutover_new_pid and
            "--filter-tcp=80" in cutover_after["birth"].split() and
            "--filter-tcp=443" not in cutover_after["birth"].split() and
            verify_seal(WORK / cutover_old, owner=0) == cutover_old_seal and
            verify_seal(WORK / cutover_id, owner=0) == cutover_new_seal and
            not any(p.exists() or p.is_symlink() for p in (
                ACTIVE.parent / ("." + ACTIVE.name + ".stage." + cutover_id),
                ACTIVE.parent / ("." + ACTIVE.name + ".old." + cutover_id))),
            "S13_RUNNING_ACTIVATED_EXIT_RESTORE_REFUSED")
    results.append({"case":"RUNNING_ACTIVATED_EXIT_RECOVERY","generation":cutover_old,
                    "pid":cutover_after["pid"],"decision":"START"})
    print("S13_NATIVE_RUNNING_LIST_ACTIVATED_EXIT_RECOVERY=PASS", flush=True)

    # Complementary boundary: original Config::save AND fresh model
    # readback have succeeded, but the original WAL is still ACTIVATED.
    # Recovery must adopt this actual candidate, not restore old Config.
    native_root()
    saved_prior = previous
    saved_old = saved_prior["detail"]["id"]
    saved_base = running_image()
    saved_old_seal = verify_seal(WORK / saved_old, owner=0)
    require(json.loads(JOURNAL.read_bytes()) == cutover_restored and
            "--filter-tcp=80" in saved_base["birth"].split() and
            php_path.read_bytes() == php_original,
            "S13_RUNNING_SAVED_BASE_NOT_QUALIFIED")
    saved_overlay = render_running_saved_exit(php_original)
    _install_disposable_retirement_overlay(php_path, saved_overlay, php_original)
    try:
        lint = command("/usr/local/bin/php", "-l", str(php_path), timeout=20)
        require(lint.returncode == 0, "S13_RUNNING_SAVED_OVERLAY_LINT_REFUSED")
        saved_interrupted = public_apply({"strategy":{"trafficargs":MANAGED_SEED_STRATEGY}})
    finally:
        _install_disposable_retirement_overlay(php_path, php_original, saved_overlay)
    saved_pending = json.loads(JOURNAL.read_bytes())
    saved_id = saved_pending.get("detail", {}).get("id", "")
    saved_config = file_image(CONFIG)
    saved_root = ET.fromstring(saved_config[0]).find("./OPNsense/Zapret")
    saved_args = saved_root.findtext("strategy/trafficargs") if saved_root is not None else None
    print("S13_NATIVE_RUNNING_LIST_SAVED_EXIT_EVIDENCE=" + json.dumps({
        "rc":saved_interrupted.returncode,
        "phase":saved_pending.get("phase"),
        "config_changed":saved_config[0] != saved_base["config"][0],
        "overlay_removed":php_path.read_bytes() == php_original,
        "false_success":any(line.startswith(("apply-decision=", "applied-id="))
                            for line in saved_interrupted.stdout.splitlines())
    },sort_keys=True),flush=True)
    require(saved_interrupted.returncode != 0 and
            not any(line.startswith(("apply-decision=", "applied-id="))
                    for line in saved_interrupted.stdout.splitlines()) and
            saved_pending["phase"] == "activated" and
            saved_pending["previous"] == saved_prior["detail"] and
            saved_pending["previous_manifest"] == saved_prior["manifest"] and
            saved_pending["detail"]["base"] == saved_prior["detail"]["candidate"] and
            saved_pending["detail"]["candidate"] != saved_pending["detail"]["base"] and
            saved_pending["detail"]["changed_fields"] == ["strategy.trafficargs"] and
            re.fullmatch(r"[a-f0-9]{32}", saved_id) and saved_id not in (saved_old, cutover_id) and
            saved_config[0] != saved_base["config"][0] and
            saved_root is not None and saved_root.findtext("general/enabled") == "1" and
            saved_root.findtext("general/waninterface") == "lo0" and
            saved_root.findtext("hostlist/mode") == "list" and
            isinstance(saved_args, str) and "--filter-tcp=443" in saved_args.split() and
            "--filter-tcp=80" not in saved_args.split() and
            php_path.read_bytes() == php_original,
            "S13_RUNNING_SAVED_EXIT_NOT_DURABLE_OR_FALSE_SUCCESS")
    saved_seal = verify_seal(WORK / saved_id, owner=0)
    require(_release_hash(ACTIVE, 0) == saved_seal["sha256"]["release"] and
            saved_seal["sha256"]["release"] != saved_base["release"],
            "S13_RUNNING_SAVED_CANDIDATE_TREE_NOT_QUALIFIED")
    # Avoid public Status during the pending WAL: it may itself reconcile.
    # Observe the real PID files, sole child, birth/argv and kernel directly.
    saved_pidfile, saved_monitor = file_image(PID), file_image(monitor)
    saved_pid_raw, saved_mon_raw = saved_pidfile[0].strip(), saved_monitor[0].strip()
    require(saved_pid_raw.isdigit() and saved_mon_raw.isdigit() and
            int(saved_pid_raw) > 1 and int(saved_mon_raw) > 1 and
            int(saved_pid_raw) != int(saved_mon_raw) and
            int(saved_pid_raw) != saved_base["pid"],
            "S13_RUNNING_SAVED_CANDIDATE_PID_NOT_QUALIFIED")
    saved_pid = int(saved_pid_raw)
    saved_birth = command("/bin/ps", "-ww", "-p", str(saved_pid),
                          "-o", "lstart=", "-o", "command=", timeout=10)
    saved_mon_birth = command("/bin/ps", "-ww", "-p", saved_mon_raw.decode("ascii"),
                              "-o", "lstart=", "-o", "command=", timeout=10)
    actual = command("/bin/ps", "-axww", "-o", "pid=", "-o", "command=", timeout=15)
    children = [row.strip().split(None, 1) for row in actual.stdout.splitlines()
                if row.strip()]
    engines = [row for row in children if len(row) == 2 and
               (row[1] == str(ENGINE) or row[1].startswith(str(ENGINE) + " "))]
    require(actual.returncode == saved_birth.returncode == saved_mon_birth.returncode == 0 and
            len(engines) == 1 and engines[0][0] == str(saved_pid) and
            str(ENGINE) + " " in saved_birth.stdout and saved_mon_birth.stdout.strip() and
            "--filter-tcp=443" in engines[0][1].split() and
            "--filter-tcp=80" not in engines[0][1].split(),
            "S13_RUNNING_SAVED_CANDIDATE_PROCESS_NOT_PROVEN")
    kernel(True)
    saved_rules = stopped_list_kernel_census()
    require(saved_rules is not None and json.loads(JOURNAL.read_bytes()) == saved_pending and
            file_image(CONFIG) == saved_config,
            "S13_RUNNING_SAVED_PENDING_DRIFT")
    service_action("start")
    saved_after = running_image()
    saved_committed = json.loads(JOURNAL.read_bytes())
    require(committed_id() == saved_id and
            saved_committed["detail"] == saved_pending["detail"] and
            saved_committed["manifest"] == saved_pending["manifest"] and
            saved_committed["previous"] == saved_prior["detail"] and
            saved_committed["previous_manifest"] == saved_prior["manifest"] and
            "running_predecessor" not in saved_committed and
            saved_after["config"] == saved_config and
            saved_after["pid"] == saved_pid and saved_after["pidfile"] == saved_pidfile and
            saved_after["monitor_file"] == saved_monitor and
            saved_after["birth"] == saved_birth.stdout and
            saved_after["monitor_birth"] == saved_mon_birth.stdout and
            saved_after["rules"] == saved_rules and
            saved_after["release"] == saved_seal["sha256"]["release"] and
            verify_seal(WORK / saved_old, owner=0) == saved_old_seal and
            verify_seal(WORK / saved_id, owner=0) == saved_seal and
            verify_seal(WORK / cutover_id, owner=0) == cutover_new_seal and
            not any(p.exists() or p.is_symlink() for p in (
                ACTIVE.parent / ("." + ACTIVE.name + ".stage." + saved_id),
                ACTIVE.parent / ("." + ACTIVE.name + ".old." + saved_id))),
            "S13_RUNNING_SAVED_EXIT_NOT_COMMITTED_WITHOUT_REPLAY")
    previous = saved_committed
    results.append({"case":"RUNNING_SAVED_EXIT_RECOVERY","generation":saved_id,
                    "pid":saved_pid,"decision":"RECOVER_COMMITTED"})
    print("S13_NATIVE_RUNNING_LIST_SAVED_EXIT_RECOVERY=PASS", flush=True)

    disable_running()


    # Genuine existing original idle root, prepared after the baseline
    # matrix for both STOPPED and RUNNING structural transactions.
    # This disposable fixture uses the installed original storage and P2a
    # primitives under the real FD9. Never manufacture WAL, ACK or history.
    native_root()
    require(not PRODUCERS.is_symlink() and (not PRODUCERS.exists() or
                (PRODUCERS.is_dir() and not any(PRODUCERS.iterdir()))),
            "S13_STOPPED_IDLE_ROOT_NOT_VIRGIN")
    fixture = command("/bin/sh", "-c",
        'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
        "s13-idle-fixture", str(SERVICE.with_name("python_runtime.sh")), "-c",
        "import sys; sys.path.insert(0, " + repr(str(backend)) + "); "
        "from voice_ipfw_adapter import require_lifecycle_lock; require_lifecycle_lock(); "
        "from auto_detect_post_drop import native_prepare_original_producer, _original_epoch_queue; "
        "from neutral_schema3_quiescent_preimage import _verify_idle_producer; "
        "from shared_apply_operation import _stopped_idle_producer_digest; "
        "native_prepare_original_producer(); q,r = _original_epoch_queue(); "
        "exec('with q.exclusive():\\n print(_stopped_idle_producer_digest(_verify_idle_producer(q,r)))')",
        timeout=30)
    idle_pin = fixture.stdout.strip()
    require(fixture.returncode == 0 and re.fullmatch(r"[a-f0-9]{64}",idle_pin) is not None,
            "S13_STOPPED_IDLE_FIXTURE_REFUSED:rc=" + str(fixture.returncode) + ":" + fixture.stderr[-350:])
    idle_names = ("inbox.txt","debug.log","worker.lock")
    def idle_image():
        require(set(p.name for p in PRODUCERS.iterdir()) == {*idle_names,"pending"} and
                not any((PRODUCERS/"pending").iterdir()),"S13_STOPPED_IDLE_LAYOUT_CHANGED")
        rows = []
        for name in idle_names:
            path = PRODUCERS / name
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not path.read_bytes(),
                    "S13_STOPPED_IDLE_FILE_CHANGED")
            rows.append((info.st_dev,info.st_ino,info.st_size,info.st_mode,info.st_uid,info.st_gid))
        return tuple(rows)
    idle_before = idle_image()
    def assert_idle():
        require(idle_image() == idle_before,"S13_STOPPED_IDLE_INODES_CHANGED")
        # A leaked P2a in dvtws2/supervisor would prevent another exclusive
        # borrow after Apply. Check the real original queue, read-only.
        proof = command("/bin/sh","-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s13-idle-observe",str(SERVICE.with_name("python_runtime.sh")),"-c",
            "import sys; sys.path.insert(0, " + repr(str(backend)) + "); "
            "from voice_ipfw_adapter import require_lifecycle_lock; require_lifecycle_lock(); "
            "from neutral_schema3_quiescent_preimage import _observe_idle_producer, PRODUCER_ROOT; "
            "from shared_apply_operation import _stopped_idle_producer_digest; "
            "print(_stopped_idle_producer_digest(_observe_idle_producer(PRODUCER_ROOT,0)))",
            timeout=30)
        require(proof.returncode == 0 and proof.stdout.strip() == idle_pin,
                "S13_STOPPED_IDLE_LOCK_OR_PIN_CHANGED")
    assert_idle()
    apply("IDLE_OFF_OFF",{"hostlist":{"mode":"all"}},False,"all")
    assert_idle()
    apply("IDLE_OFF_ON",{"general":{"enabled":"1"},"hostlist":{"mode":"list"}},
          True,"list",stop_after=False)
    assert_idle()
    service_action("stop")
    check_process(False)
    kernel(False)
    assert_idle()
    apply("IDLE_ON_OFF",{"general":{"enabled":"0"}},False,"list")
    assert_idle()
    stopped_early_exit_then_retry(idle_pin=idle_pin,assert_idle=assert_idle)
    # Exercise original RUNNING physical and PHP paths with the same queue.
    from shared_apply_operation import _running_idle_producer_digest, committed_owner
    running_idle_pin = _running_idle_producer_digest(tuple(
        (row[0], row[1], 0, hashlib.sha256(b"").hexdigest()) for row in idle_before[:2]))
    for saved_exit in (False, True):
        prior = previous
        old_image = running_image()
        old_config = old_image["config"]
        wanted = "list"
        overlay = (render_running_saved_exit(php_original) if saved_exit else
                   render_running_activated_exit(php_original))
        require(php_path.read_bytes() == php_original, "S13_RUNNING_IDLE_PHP_CHANGED")
        _install_disposable_retirement_overlay(php_path, overlay, php_original)
        try:
            require(command("/usr/local/bin/php","-l",str(php_path),timeout=20).returncode == 0,
                    "S13_RUNNING_IDLE_OVERLAY_LINT")
            interrupted = public_apply({"hostlist":{"mode":wanted}})
        finally:
            _install_disposable_retirement_overlay(php_path, php_original, overlay)
        pending = json.loads(JOURNAL.read_bytes())
        require(interrupted.returncode != 0 and
                not any(line.startswith(("apply-decision=","applied-id="))
                        for line in interrupted.stdout.splitlines()) and
                pending["phase"] == "activated" and pending["previous"] == prior["detail"] and
                pending["previous_manifest"] == prior["manifest"] and
                pending["running_predecessor"]["idle_producer_sha256"] == running_idle_pin and
                (CONFIG.read_bytes() != old_config[0]) is saved_exit and idle_image() == idle_before,
                "S13_RUNNING_IDLE_PENDING_NOT_QUALIFIED")
        pending_pid = int(PID.read_text().strip())
        require(pending_pid != old_image["pid"], "S13_RUNNING_IDLE_PENDING_PID_REUSED")
        service_action("start")
        after = running_image()
        terminal = json.loads(JOURNAL.read_bytes())
        expected = {k:v for k,v in pending.items() if k != "running_predecessor"}
        expected["phase"] = "committed" if saved_exit else "restored"
        require(terminal == expected and
                committed_owner(terminal)["id"] == (pending["detail"]["id"] if saved_exit else prior["detail"]["id"]) and
                (after["pid"] == pending_pid) is saved_exit and
                (after["config"][0] != old_config[0]) is saved_exit and
                (saved_exit or (after["release"] == old_image["release"] and
                                after["rules"] == old_image["rules"])),
                "S13_RUNNING_IDLE_RECOVERY_NOT_QUALIFIED")
        assert_idle()
        label = "RUNNING_IDLE_SAVED_RECOVERY" if saved_exit else "RUNNING_IDLE_ACTIVATED_RESTORE"
        results.append({"case":label,"generation":committed_owner(terminal)["id"],"pid":after["pid"],
                        "decision":"RECOVER_COMMITTED" if saved_exit else "RECOVER_RESTORED"})
        print("S13_NATIVE_" + label + "=PASS",flush=True)
        if saved_exit:
            previous = terminal
    # Successful structural change, explicit restart, then disable on a
    # genuinely RUNNING original idle owner, not a STOPPED projection.
    before = running_image()
    previous, pid = verify_running_successor(previous,before,
        public_apply({"hostlist":{"mode":"all"}}),"RESTART","all")
    assert_idle()
    results.append({"case":"RUNNING_IDLE_STRUCTURAL_RESTART","generation":committed_id(),
                    "pid":pid,"decision":"RESTART"})
    before = running_image()
    previous, pid = verify_running_successor(previous,before,
        subprocess.run([str(SERVICE),"restart"],env=owner_service_environment(),
            capture_output=True,text=True,timeout=420,check=False),
        "RESTART","all",unchanged=True)
    assert_idle()
    results.append({"case":"RUNNING_IDLE_EXPLICIT_RESTART","generation":committed_id(),
                    "pid":pid,"decision":"RESTART"})
    before = running_image()
    previous, pid = verify_running_successor(previous,before,
        public_apply({"general":{"enabled":"0"}}),"STOP","all")
    assert_idle()
    results.append({"case":"RUNNING_IDLE_DISABLE","generation":committed_id(),
                    "pid":pid,"decision":"STOP"})
    print("S13_NATIVE_RUNNING_IDLE_PRODUCER_PRESERVED=PASS",flush=True)
    service_action("stop")
    check_process(False)
    kernel(False)
    assert_idle()
    print("S13_NATIVE_STOPPED_IDLE_PRODUCER_PRESERVED=PASS",flush=True)
    return {"status":"PASS_S13_NATIVE_STOPPED_AND_RUNNING_LIST_MATRIX","source_sha":head,
            "stopped_idle_producer_preserved":True, "stopped_idle_rollback":True,
            "running_idle_producer_preserved":True, "running_idle_recovery":True,
            "cases":results,"first_on":first_on,"first_off":not first_on,
            "early_exit_restored":True,"aborted_generation":aborted,
            "old_generation":old_id,"aborted_pid":fresh,
            "running_no_change":True,"running_explicit_restart":True,
            "running_structural_restart":True,"running_disable":True,
            "running_managed_reload":True,"running_managed_save_only":True,
            "running_multi_inactive_save_only":True,
            "static_ipv6_reload_check":True,
            "running_early_exit_restored":True,"running_restored_retry":True,
            "running_old_generation":running_old_id,
            "running_aborted_generation":failed_id,"running_aborted_pid":failed_pid,
            "running_callback_stopped":True,"running_callback_recovered":True,
            "running_restored_callback_stopped":True,"running_restored_callback_recovered":True,
            "running_activated_exit_recovery":True,"running_saved_exit_recovery":True}



def verify_auto_no_change(ident, first_pid, saved, *, changed_retry=False):
    # S13.3: one real unchanged Apply must preserve this bound RUNNING
    # owner. Check original Config/WAL inodes, process identity, monitor,
    # exact firewall and learning epoch identity before and after.
    def unchanged_image():
        monitor = Path("/var/run/zapret2-supervisor-monitor.pid")
        files = []
        for path in (CONFIG, JOURNAL, PID, monitor):
            require(path.is_file() and not path.is_symlink(),
                    "S13_BOUND_NO_CHANGE_WITNESS_MISSING")
            st = path.stat()
            files.append((path.read_bytes(), st.st_dev, st.st_ino,
                          st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        current = check_process(True)
        require(current == first_pid, "S13_BOUND_NO_CHANGE_PID_DRIFT")
        proc = command("/bin/ps", "-p", str(current), "-o", "lstart=",
                       "-o", "command=")
        kernel = command("/sbin/ipfw", "-q", "list")
        require(proc.returncode == kernel.returncode == 0,
                "S13_BOUND_NO_CHANGE_READBACK_REFUSED")
        return (files, proc.stdout, kernel.stdout, schema3_receipts(ident, current))

    nc_before = unchanged_image()
    fields = ({"general": {"autorestart": "off"}} if changed_retry else
              {"general": {"enabled": "1", "waninterface": "lo0"},
               "hostlist": {"mode": "auto"}})
    nc = subprocess.run(
        [str(SERVICE), "shared-apply-run", "strategies", envelope(fields, saved)],
        env=owner_service_environment(), capture_output=True, text=True,
        timeout=420, check=False)
    nc_receipt_ok = nc.stdout.splitlines() == [
        "apply-decision=NO_CHANGE", "applied-id=" + ident]
    nc_after = unchanged_image()
    nc_equal = nc_after == nc_before
    if nc.returncode != 0 or not nc_receipt_ok or not nc_equal:
        # Preserve every existing exact equality; expose only predicates.
        # Do not log Config contents, WAL, process argv or raw IPFW rows.
        names = ("config", "wal", "pidfile", "monitor")
        fields = ("bytes", "device", "inode", "size", "mtime", "ctime")
        print("S13_NATIVE_BOUND_AUTO_NO_CHANGE_DIAGNOSTIC=" + json.dumps({
            "rc": nc.returncode, "receipt_exact": nc_receipt_ok,
            "stdout_line_count": len(nc.stdout.splitlines()),
            "files": {name: {field: before == after for field, before, after in
                             zip(fields, nc_before[0][i], nc_after[0][i])}
                      for i, name in enumerate(names)},
            "process_exact": nc_before[1] == nc_after[1],
            "kernel_exact": nc_before[2] == nc_after[2],
            "epoch_exact": nc_before[3] == nc_after[3],
        }, sort_keys=True), flush=True)
    require(nc.returncode == 0 and nc_receipt_ok and nc_equal,
            "S13_NATIVE_BOUND_AUTO_NO_CHANGE_REFUSED_OR_MUTATED:rc=" +
            str(nc.returncode))
    print(("S13_NATIVE_STOPPED_CHANGED_AUTO_NO_CHANGE=PASS" if changed_retry else
           "S13_NATIVE_BOUND_AUTO_NO_CHANGE=PASS"), flush=True)
    return nc_after


def verify_stopped_auto_apply(ident, learning, debug_inode, saved,
                              g04_runtime, original_daily_rules):
    # Explicit Apply, not the scheduler, may start a genuinely STOPPED
    # saved ON Auto owner. Reuse the same native user request and require
    # a single linked successor without rewriting Config or old history.
    service_action("stop")
    check_process(False)
    stopped_receipts(ident, learning, debug_inode)
    old_id = ident
    prior = json.loads(JOURNAL.read_bytes())
    cfg_stat = CONFIG.stat()
    cfg_bytes = CONFIG.read_bytes()
    def cfg_image(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    reply = subprocess.run(
        [str(SERVICE), "shared-apply-run", "strategies", envelope(
            {"general":{"enabled":"1","waninterface":"lo0"},
             "hostlist":{"mode":"auto"}}, saved)],
        env=owner_service_environment(), capture_output=True, text=True,
        timeout=420, check=False)
    require(reply.returncode == 0,
            "S13_NATIVE_STOPPED_AUTO_APPLY_REFUSED:rc=" + str(reply.returncode))
    ident, first_pid = committed_id(), check_process(True)
    terminal = json.loads(JOURNAL.read_bytes())
    require(reply.stdout.splitlines() == ["apply-decision=START","applied-id="+ident] and
            ident != old_id and first_pid is not None and
            terminal["previous"] == prior["detail"] and
            terminal["previous_manifest"] == prior["manifest"] and
            terminal["detail"]["base"] == terminal["detail"]["candidate"] ==
                prior["detail"]["candidate"] and
            terminal["detail"]["changed_fields"] == [] and
            CONFIG.read_bytes() == cfg_bytes and cfg_image(CONFIG.stat()) == cfg_image(cfg_stat) and
            g04_runtime.owned_rules() == original_daily_rules,
            "S13_NATIVE_STOPPED_AUTO_APPLY_NOT_LINKED_OR_CONFIG_CHANGED")
    stopped_receipts(old_id, learning, debug_inode)
    learning, debug_inode = schema3_receipts(ident, first_pid)
    print("S13_NATIVE_STOPPED_AUTO_UNCHANGED_APPLY_START=PASS",flush=True)
    return ident, first_pid, learning, debug_inode


def reusable_auto_context(suite="s13-auto-lifecycle"):
    """Additional dedicated-executor binding; legacy CI flags are not authority.

    Source-only candidate; the registry/admission and actual guest safety
    remain separate gates. Never use this as a manual root test entrypoint.
    """
    require(suite in ("s13-auto-lifecycle", "s13-list-lifecycle", "s13-auto-no-change",
                      "s13-auto-running-diagnostic", "s13-auto-running-change", "s13-list-remove",
                      "s14-known-reload-check"),
            "NCE_REUSABLE_MODE_CONFLICT")
    head = native_root()
    root = Path("/root/zapret2-ci-tools/universal-v1")
    work = HERE.parent
    require(work.parent.parent == root / "jobs" and work.name == "source"
            and re.fullmatch(r"[1-9][0-9]{0,8}", work.parent.name)
            and Path.cwd() == work,
            "NCE_REUSABLE_CONTEXT_REFUSED")
    for folder in (root.parent, root, root / "jobs", work.parent, work):
        meta = folder.lstat()
        require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0 and
                stat.S_IMODE(meta.st_mode) == 0o700,
                "NCE_REUSABLE_CONTEXT_REFUSED")
    job = {"operation": "native", "schema": 2, "source": head,
           "suite": suite}
    def exact_private(path, value):
        meta = path.lstat()
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and
                stat.S_IMODE(meta.st_mode) == 0o600 and meta.st_nlink == 1
                and meta.st_size <= 4096 and path.read_bytes() == value,
                "NCE_REUSABLE_BINDING_REFUSED")
    def canonical(value):
        return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True) + "\n").encode("ascii")
    exact_private(root / "allow-stopped-purge", b"APPROVED DEDICATED TNAS TEST GUEST\n")
    exact_private(work.parent / "request.json", canonical(job))
    exact_private(root / "pending.json",
                  canonical({"id": int(work.parent.name), "job": job}))
    require(not os.path.lexists(work.parent / "result.json"),
            "NCE_REUSABLE_BINDING_REFUSED")
    for argv, expected in ((("git", "rev-parse", "HEAD"), head),
                           (("sysctl", "-n", "kern.vm_guest"), "kvm")):
        result = command(*argv, timeout=15)
        require(result.returncode == 0 and result.stdout.strip() == expected,
                "NCE_REUSABLE_PLATFORM_REFUSED")
    for path in ("/conf", "/var/db", "/usr/local/etc"):
        result = command("/bin/df", "-T", path, timeout=15)
        rows = result.stdout.splitlines()
        require(result.returncode == 0 and len(rows) == 2 and
                len(rows[1].split()) >= 2 and rows[1].split()[1] == "zfs",
                "NCE_REUSABLE_PLATFORM_REFUSED")
    return head


def reusable_config_projection():
    # Ignore only the plugin subtree and stock Config::save revision metadata.
    # This is a readback, not a second Config writer.
    root = ET.fromstring(CONFIG.read_bytes())
    parent = root.find("./OPNsense")
    require(parent is not None and len(parent.findall("Zapret")) == 1
            and len(root.findall("revision")) <= 1,
            "NCE_FOREIGN_CONFIG_REFUSED")
    parent.remove(parent.find("Zapret"))
    for node in root.findall("revision"):
        root.remove(node)
    return ET.tostring(root, encoding="utf-8")


def reusable_firewall_image():
    reply = command("/sbin/ipfw", "-q", "list", timeout=20)
    require(reply.returncode == 0 and bool(reply.stdout.strip()),
            "NCE_AUTO_FIREWALL_UNREADABLE")
    owned, foreign = [], []
    for line in reply.stdout.splitlines():
        fields = line.split()
        require(bool(fields) and fields[0].isdigit(), "NCE_AUTO_FIREWALL_INVALID")
        (owned if 19000 <= int(fields[0]) <= 19099 else foreign).append(line)
    return owned, foreign


def ordinary_auto_lifecycle(head, ident, first_pid, learning, debug_inode, saved,
                            g04_runtime, foreign_config, foreign_rules):
    initial = ident
    saved_config = CONFIG.read_bytes()
    owned = g04_runtime.owned_rules()
    full_owned, current_foreign = reusable_firewall_image()
    require(bool(full_owned) and current_foreign == foreign_rules,
            "NCE_AUTO_FIRST_APPLY_FIREWALL_DRIFT")
    require(bool(owned), "NCE_AUTO_OWNED_RULES_MISSING")
    service_action("stop")
    check_process(False)
    stopped_receipts(ident, learning, debug_inode)
    require(committed_id() == ident and CONFIG.read_bytes() == saved_config
            and not g04_runtime.owned_rules()
            and reusable_firewall_image() == ([], foreign_rules), "NCE_AUTO_STOP_REFUSED")
    service_action("start")
    start_id, start_pid = committed_id(), check_process(True)
    require(start_id != ident and start_pid is not None and start_pid != first_pid
            and CONFIG.read_bytes() == saved_config
            and g04_runtime.owned_rules() == owned
            and reusable_firewall_image() == (full_owned, foreign_rules), "NCE_AUTO_START_REFUSED")
    learning, debug_inode = schema3_receipts(start_id, start_pid)
    print("NCE_NATIVE_AUTO_PUBLIC_STOP_START=PASS", flush=True)
    ident, first_pid, learning, debug_inode = verify_stopped_auto_apply(
        start_id, learning, debug_inode, saved, g04_runtime, owned)
    require(ident not in (initial, start_id) and first_pid != start_pid
            and reusable_firewall_image() == (full_owned, foreign_rules),
            "NCE_AUTO_APPLY_SUCCESSOR_REFUSED")
    service_action("restart")
    restart_id, restart_pid = committed_id(), check_process(True)
    require(restart_id not in (initial, start_id, ident)
            and restart_pid is not None and restart_pid != first_pid
            and CONFIG.read_bytes() == saved_config
            and g04_runtime.owned_rules() == owned
            and reusable_firewall_image() == (full_owned, foreign_rules),
            "NCE_AUTO_RESTART_REFUSED")
    stopped_receipts(ident, learning, debug_inode)
    learning, debug_inode = schema3_receipts(restart_id, restart_pid)
    print("NCE_NATIVE_AUTO_PUBLIC_RESTART=PASS", flush=True)
    service_action("stop")
    check_process(False)
    stopped_receipts(restart_id, learning, debug_inode)
    require(committed_id() == restart_id and CONFIG.read_bytes() == saved_config
            and not g04_runtime.owned_rules()
            and reusable_config_projection() == foreign_config
            and reusable_firewall_image() == ([], foreign_rules),
            "NCE_AUTO_FINAL_STOP_OR_FOREIGN_DRIFT")
    print("NCE_NATIVE_AUTO_FINAL_STOPPED=PASS", flush=True)
    return {"status": "PASS_NCE_AUTO_ORDINARY_LIFECYCLE", "source_sha": head,
            "initial_generation": initial, "start_generation": start_id,
            "apply_generation": ident, "restart_generation": restart_id,
            "first_apply": True, "running_no_change": True,
            "public_stop_start": True, "stopped_apply_start": True,
            "public_restart": True, "final_stopped": True,
            "foreign_config_preserved": True, "foreign_ipfw_preserved": True,
            "actual_power_reboot": False, "disposable_fault_injection": False}


def config_identity(info):
    return (info.st_dev, info.st_ino, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, info.st_uid, info.st_nlink)


def foreign_rules():
    reply = command("/sbin/ipfw", "list", timeout=20)
    require(reply.returncode == 0 and reply.stdout.strip(),
            "S11_PHYSICAL_FOREIGN_RULE_CENSUS_FAILED")
    rows = []
    for line in reply.stdout.splitlines():
        fields = line.split()
        require(fields and fields[0].isdigit(),
                "S11_PHYSICAL_FOREIGN_RULE_CENSUS_INVALID")
        if not 19000 <= int(fields[0]) <= 19099:
            rows.append(line)
    return rows


def completed_history_snapshot():
    result = {}
    for folder in EPOCHS.iterdir():
        archive = folder / "learning-retirement"
        if not (archive / "ready.json").is_file():
            continue
        require(re.fullmatch(r"[a-f0-9]{32}", folder.name) is not None and
                not folder.is_symlink() and not archive.is_symlink() and
                all(p.is_file() and not p.is_symlink() for p in archive.iterdir()),
                "S11_NATIVE_FORCE_START_HISTORY_UNTRUSTED")
        result[folder.name] = (folder.stat().st_mtime_ns,
            {p.name: (p.stat().st_ino, p.read_bytes()) for p in archive.iterdir()})
    return result


def changed_auto_fault_request(request, *, after_save):
    native_root()
    php_path = SERVICE.with_name("shared_apply_config.php")
    php_repo = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php"
    require(php_path.is_file() and not php_path.is_symlink() and
            php_repo.is_file() and not php_repo.is_symlink() and
            php_path.read_bytes() == php_repo.read_bytes(),
            "S13_CHANGED_AUTO_INSTALLED_PHP_NOT_EXACT")
    original = php_path.read_bytes()
    overlay = render_changed_auto_exit(original, after_save=after_save)
    _install_disposable_retirement_overlay(php_path, overlay, original)
    try:
        require(command("/usr/local/bin/php", "-l", str(php_path), timeout=20).returncode == 0,
                "S13_CHANGED_AUTO_OVERLAY_LINT_REFUSED")
        reply = subprocess.run(
            [str(SERVICE), "shared-apply-run", "strategies", request],
            env=owner_service_environment(), capture_output=True, text=True,
            timeout=420, check=False)
    finally:
        _install_disposable_retirement_overlay(php_path, original, overlay)
    require(reply.returncode != 0 and
            not any(line.startswith(("apply-decision=", "applied-id="))
                    for line in reply.stdout.splitlines()) and
            php_path.read_bytes() == original,
            "S13_CHANGED_AUTO_FAULT_FALSE_SUCCESS_OR_OVERLAY")
    return reply



def render_running_auto_prepared_interruption(original: bytes) -> bytes:
    """Disposable-only deliberate refusal, then stop after recovery transfer.

    The first refusal occurs before changed successor binding; original
    retirement, P1, saved-recovery rendering, seal and WAL transfer still
    execute. The second boundary leaves the actual transferred PREPARED
    unbound. This is not a hardware power cut or a forged WAL.
    """
    before = b'           shared_apply_original_source_gate "$_running_apply_new" --changed-auto-bind &&'
    after = b'        shared_apply_original_source_gate "$_running_resume_new" --saved-start-bind || return 70'
    marker1 = b'S13_DISPOSABLE_RUNNING_AUTO_CHANGE_BIND_REFUSAL'
    marker2 = b'S13_DISPOSABLE_RUNNING_AUTO_RECOVERY_PREPARED'
    require(type(original) is bytes and original.count(before) == original.count(after) == 1
            and marker1 not in original and marker2 not in original,
            "S13_RUNNING_AUTO_PREPARED_FAULT_ANCHOR_REFUSED")
    return original.replace(before,
        b"           (printf '%s\\n' " + marker1 + b" >&2; false) &&").replace(after,
        b"        printf '%s\\n' " + marker2 + b" >&2\n        return 70\n" + after)


def running_auto_prepared_fault_request(request):
    native_root()
    require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
            "S13_RUNNING_AUTO_FAULT_REUSABLE_GUEST_FORBIDDEN")
    source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
    require(source.is_file() and not source.is_symlink() and
            SERVICE.is_file() and not SERVICE.is_symlink() and
            SERVICE.read_bytes() == source.read_bytes(),
            "S13_RUNNING_AUTO_FAULT_INSTALLED_SERVICE_NOT_EXACT")
    original = SERVICE.read_bytes()
    overlay = render_running_auto_prepared_interruption(original)
    require(subprocess.run(["/bin/sh","-n"], input=overlay, capture_output=True,
                           timeout=15, check=False).returncode == 0,
            "S13_RUNNING_AUTO_FAULT_OVERLAY_SYNTAX")
    _install_disposable_retirement_overlay(SERVICE, overlay, original)
    try:
        reply = subprocess.run(
            [str(SERVICE), "shared-apply-run", "strategies", request],
            env=owner_service_environment(), capture_output=True, text=True,
            timeout=420, check=False)
    finally:
        _install_disposable_retirement_overlay(SERVICE, original, overlay)
    require(reply.returncode != 0 and
            reply.stderr.splitlines().count("S13_DISPOSABLE_RUNNING_AUTO_CHANGE_BIND_REFUSAL") == 1 and
            reply.stderr.splitlines().count("S13_DISPOSABLE_RUNNING_AUTO_RECOVERY_PREPARED") == 1 and
            not any(line.startswith(("apply-decision=", "applied-id="))
                    for line in reply.stdout.splitlines()) and
            SERVICE.read_bytes() == original,
            "S13_RUNNING_AUTO_PREPARED_FAULT_NOT_ATTESTED:rc=" + str(reply.returncode))
    return reply



def render_running_auto_late_interruption(original: bytes, phase: str) -> bytes:
    """Controlled refusal immediately after a genuine durable checkpoint."""
    activating = (b'    if reply.returncode != 0 or reply.stdout != b"saved-start-physical=activated\\n":\n'
                  b'        raise EffectiveKnownRefused("S11_NATIVE_SAVED_START_OUTCOME_UNCERTAIN")\n'
                  b'    store = SharedApplyOperation(owner=0)')
    activated = b'    return _native_finish_saved_start_locked(result, config_fd=config_fd,'
    resumed = (b'        record = active\n        if observe() != first:\n'
               b'            raise EffectiveKnownRefused("S13_SAVED_RECOVERY_FINISH_EVIDENCE_CHANGED")')
    finalizing = (b'        raise EffectiveKnownRefused("S13_CHANGED_AUTO_SAVED_READBACK_CHANGED")\n'
                  b'    work, old = WORK / detail["id"], WORK / record["previous"]["id"]')
    require(type(original) is bytes and phase in ("activating", "activated", "activated-reconciled", "epoch-finalizing") and
            all(original.count(anchor) == 1 for anchor in (activating, activated, resumed, finalizing)) and
            b"S13_DISPOSABLE_LATE_RECOVERY_" not in original,
            "S13_LATE_RECOVERY_OVERLAY_ANCHOR")
    marker = b"S13_DISPOSABLE_LATE_RECOVERY_" + phase.upper().replace("-", "_").encode("ascii")
    refusal = (b'    print("' + marker + b'", file=sys.stderr, flush=True)\n'
               b'    raise EffectiveKnownRefused("' + marker + b'")\n')
    if phase == "activating":
        first, last = activating.rsplit(b"\n", 1)
        result = original.replace(activating, first + b"\n" + refusal + last)
    elif phase == "activated":
        result = original.replace(activated, refusal + activated)
    elif phase == "activated-reconciled":
        result = original.replace(resumed, resumed + b"\n" +
            b"".join(b"    " + line for line in refusal.splitlines(keepends=True)).rstrip(b"\n"))
    else:
        first, rest = finalizing.split(b"\n", 1)
        result = original.replace(finalizing, first + b"\n" + refusal + rest)
    compile(result, "disposable-late-recovery", "exec")
    return result


def running_auto_late_fault_start(phase: str):
    native_root()
    require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
            "S13_RUNNING_AUTO_FAULT_REUSABLE_GUEST_FORBIDDEN")
    installed = SERVICE.parent / "backend/auto_detect_effective_known.py"
    source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_effective_known.py"
    require(source.is_file() and not source.is_symlink() and installed.is_file() and
            not installed.is_symlink() and installed.read_bytes() == source.read_bytes(),
            "S13_LATE_RECOVERY_INSTALLED_SOURCE_NOT_EXACT")
    original = installed.read_bytes()
    overlay = render_running_auto_late_interruption(original, phase)
    _install_disposable_retirement_overlay(installed, overlay, original)
    try:
        reply = subprocess.run([str(SERVICE), "start"], env=owner_service_environment(),
                               capture_output=True, text=True, timeout=180, check=False)
    finally:
        _install_disposable_retirement_overlay(installed, original, overlay)
    marker = "S13_DISPOSABLE_LATE_RECOVERY_" + phase.upper().replace("-", "_")
    require(reply.returncode != 0 and reply.stderr.splitlines().count(marker) == 1 and
            installed.read_bytes() == original and
            not any(line.startswith(("native-common-boot=", "applied-id=", "apply-decision="))
                    for line in reply.stdout.splitlines()),
            "S13_LATE_RECOVERY_FAULT_NOT_ATTESTED:" + phase + ":rc=" + str(reply.returncode))


def pending_running_identity():
    """Physical census only: pending WAL is not a public RUNNING status."""
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid")
    image = []
    for path in (PID, monitor):
        require(path.is_file() and not path.is_symlink() and
                path.read_text().strip().isdigit(), "S13_LATE_RECOVERY_PIDFILE")
        value = int(path.read_text().strip())
        require(value > 1, "S13_LATE_RECOVERY_PID")
        ps = command("/bin/ps", "-p", str(value), "-o", "lstart=", "-o", "command=", timeout=15)
        require(ps.returncode == 0 and bool(ps.stdout.strip()), "S13_LATE_RECOVERY_PROCESS")
        image.append((value, path.read_bytes(), config_identity(path.lstat()), ps.stdout))
    census = command("/bin/ps", "-ax", "-o", "pid=", "-o", "command=", timeout=15)
    actual = []
    for row in census.stdout.splitlines():
        fields = row.strip().split(None, 1)
        if len(fields) == 2 and fields[0].isdigit() and (
                fields[1] == str(ENGINE) or fields[1].startswith(str(ENGINE) + " ")):
            actual.append(int(fields[0]))
    require(census.returncode == 0 and actual == [image[0][0]],
            "S13_LATE_RECOVERY_ENGINE_CENSUS")
    return tuple(image)



def running_auto_recovery_early_exit(pending, config, excluded_pid):
    """Terminate only the exact newly started test child in the one-use VM.

    Reuse the earlier S11/S13 real early-exit test approach. No synthetic
    actuator reply, no WAL rewrite, no force Stop, and no reusable guest.
    """
    native_root()
    require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1") and
            pending["phase"] == "prepared" and "manifest" not in pending and
            pending.get("running_auto_origin", {}).get("recovery") and
            json.loads(JOURNAL.read_bytes()) == pending and
            (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
            not os.path.lexists(PID),
            "S13_RECOVERY_EARLY_EXIT_SCOPE")
    from shared_apply_operation import _validate_record
    from neutral_root_stage import verify_original_operation_pins
    from shared_apply_seal import WORK
    stop = threading.Event()
    injected, errors = [], []
    ident = pending["detail"]["id"]
    transfer = pending["running_auto_origin"]["recovery"]

    def watch():
        deadline = time.monotonic() + 180
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                record = json.loads(JOURNAL.read_bytes())
                if (record.get("phase") != "activating" or
                        record.get("detail") != pending["detail"] or
                        record.get("previous") != pending["previous"] or
                        record.get("previous_manifest") != pending["previous_manifest"] or
                        record.get("running_auto_origin") != pending["running_auto_origin"] or
                        record.get("manifest", {}).get("generation") != ident or
                        record.get("manifest", {}).get("seal_sha256") != transfer["candidate_seal_sha256"] or
                        not PID.is_file() or PID.is_symlink()):
                    stop.wait(0.025)
                    continue
                _validate_record(record)
                raw = PID.read_text().strip()
                if not raw.isascii() or not raw.isdecimal() or int(raw) <= 1 or int(raw) == excluded_pid:
                    stop.wait(0.025)
                    continue
                fresh = int(raw)

                def identity():
                    probe = command("/bin/ps", "-ww", "-p", raw,
                                    "-o", "lstart=", "-o", "command=", timeout=5)
                    rows = probe.stdout.splitlines()
                    if probe.returncode != 0 or len(rows) != 1 or str(ENGINE) + " " not in rows[0]:
                        return None
                    return rows[0]

                first = identity()
                census = command("/bin/ps", "-axww", "-o", "pid=", "-o", "command=", timeout=5)
                children = [row.strip().split(None, 1) for row in census.stdout.splitlines() if row.strip()]
                owned = [row[0] for row in children if len(row) == 2 and
                         (row[1] == str(ENGINE) or row[1].startswith(str(ENGINE) + " "))]
                if (first is not None and census.returncode == 0 and owned == [raw] and
                        identity() == first and not PID.is_symlink() and PID.read_text().strip() == raw and
                        json.loads(JOURNAL.read_bytes()) == record and
                        (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                        not stop.is_set()):
                    os.kill(fresh, signal.SIGKILL)
                    injected.append((fresh, record))
                    return
            except (OSError, ValueError, TypeError, RuntimeError, subprocess.TimeoutExpired) as exc:
                errors.append(type(exc).__name__)
                return
            stop.wait(0.025)
        if not stop.is_set():
            errors.append("deadline")

    watcher = threading.Thread(target=watch, name="s13-saved-recovery-early-exit", daemon=True)
    watcher.start()
    try:
        failed = subprocess.run([str(SERVICE), "start"], env=owner_service_environment(),
                                capture_output=True, text=True, timeout=420, check=False)
    finally:
        stop.set()
        watcher.join(timeout=10)
    restored = json.loads(JOURNAL.read_bytes())
    print("S13_NATIVE_RUNNING_AUTO_RETRY_EVIDENCE=" + json.dumps({
        "rc": failed.returncode, "injected": len(injected), "watcher_errors": errors,
        "watcher_joined": not watcher.is_alive(), "phase": restored.get("phase"),
        "config_unchanged": (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config,
        "false_success": any(line.startswith(("native-common-boot=", "apply-decision=", "applied-id="))
                             for line in failed.stdout.splitlines())}, sort_keys=True), flush=True)
    require(not watcher.is_alive() and not errors and len(injected) == 1 and
            failed.returncode != 0 and
            not any(line.startswith(("native-common-boot=", "apply-decision=", "applied-id="))
                    for line in failed.stdout.splitlines()),
            "S13_RECOVERY_EARLY_EXIT_NOT_INJECTED_OR_FALSE_SUCCESS")
    fresh, activating = injected[0]
    expected = {key:value for key,value in activating.items() if key != "linked_learning"}
    expected["phase"] = "running-auto-restore-required"
    require(restored == expected, "S13_RECOVERY_EARLY_EXIT_WAL_NOT_RESTORED")
    _validate_record(restored)
    verify_original_operation_pins(record=restored, parent=WORK, owner_uid=0)
    return fresh, restored


REBOOT_ROOT = Path("/root/s13-running-auto-disposable-reboot")
REBOOT_BOOT = Path("/usr/local/etc/rc.syshook.d/start/20-zapret")


def reboot_sha(path):
    require(path.is_file() and not path.is_symlink(),
            "S13_REBOOT_FILE_UNTRUSTED")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reboot_history():
    return {key: [mtime, {name: [inode, hashlib.sha256(raw).hexdigest()]
                          for name, (inode, raw) in sorted(files.items())}]
            for key, (mtime, files) in completed_history_snapshot().items()}


def reboot_config_projection():
    # Reuse the existing C4 native Boot comparison. Every real setting
    # and foreign subtree remains pinned; only qualified stock metadata
    # and serialization are normalized. No production authorization.
    from s13_c4_config_path_diagnostic import bounded_boot_metadata_digest
    c4 = module("test-tz6v5-s13-c4-cold-stopped-reboot-native.py")
    return bounded_boot_metadata_digest(CONFIG.read_bytes(), c4.installed_model_schema())


def reboot_firewall_parts(raw):
    owned, foreign = [], []
    for line in raw.splitlines():
        fields = line.split()
        require(bool(fields) and fields[0].isdigit(), "S13_REBOOT_IPFW_CENSUS")
        (owned if 19000 <= int(fields[0]) <= 19099 else foreign).append(line)
    require(bool(foreign), "S13_REBOOT_IPFW_EMPTY")
    return owned, foreign


def reboot_preflight():
    head = native_root()
    require(os.environ.get("ZAPRET2_S13_AUTO_REAL_REBOOT") == "1" and
            not os.path.lexists("/root/zapret2-ci-tools/universal-v1") and
            reboot_sha(REBOOT_BOOT) == reboot_sha(HERE.parent / "src/etc/rc.syshook.d/start/20-zapret") and
            reboot_sha(SERVICE) == reboot_sha(HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"),
            "S13_REBOOT_DISPOSABLE_EXACT_SOURCE_REQUIRED")
    return head


def render_reboot_observer(label):
    require(label in ("before", "after"), "S13_REBOOT_OBSERVER_LABEL")
    prefix = REBOOT_ROOT / label
    # Observe entry independently of every subsequent probe. A missing
    # hash/IPFW command must not hide that the startup hook actually ran.
    # No production mutation; an incomplete probe still refuses acceptance.
    return (
        "#!/bin/sh\numask 077\nset -C\n"
        f"printf 'entered\\n' > '{prefix}.entered' || exit 1\n"
        f"/sbin/sysctl -n kern.boottime > '{prefix}.boot' 2>/dev/null\n"
        f"printf '%s\\n' \"$?\" > '{prefix}.boot.rc'\n"
        f"/sbin/sha256 -q '{JOURNAL}' > '{prefix}.wal' 2>/dev/null\n"
        f"printf '%s\\n' \"$?\" > '{prefix}.wal.rc'\n"
        f"/sbin/sha256 -q '{CONFIG}' > '{prefix}.config' 2>/dev/null\n"
        f"printf '%s\\n' \"$?\" > '{prefix}.config.rc'\n"
        f"LC_ALL=C /sbin/ipfw -q list > '{prefix}.ipfw' 2> '{prefix}.ipfw.err'\n"
        f"printf '%s\\n' \"$?\" > '{prefix}.ipfw.rc'\n"
        f"/sbin/kldstat -q -m ipfw >/dev/null 2>&1\n"
        f"printf '%s\\n' \"$?\" > '{prefix}.ipfw.module.rc'\n"
        f"/sbin/kldstat -q -m ipdivert >/dev/null 2>&1\n"
        f"printf '%s\\n' \"$?\" > '{prefix}.ipdivert.module.rc'\n"
        f"printf 'done\\n' > '{prefix}.done'\n"
        "exit 0\n"
    ).encode("ascii")


def reboot_observer_diagnostic(witness, boot, current):
    # Fixed bounded predicates only. Do not output XML, WAL, rules,
    # raw process arguments or any host-specific identity.
    report = {"kernel_changed": current != witness["boot"], "observers": {}}
    for slot, label in ((19, "before"), (21, "after")):
        path = REBOOT_BOOT.parent / f"{slot}-zapret-s13-auto-reboot-observer"
        item = {}
        try:
            item["installed_exact"] = (boot.qualified_file(path, 0o755) ==
                                       render_reboot_observer(label))
        except (OSError, RuntimeError, ValueError):
            item["installed_exact"] = False
        for field in ("entered", "done"):
            try:
                raw = boot.qualified_file(REBOOT_ROOT / (label + "." + field), 0o600)
                item[field] = raw == (field + "\n").encode()
            except (OSError, RuntimeError, ValueError):
                item[field] = False
        for field in ("boot", "wal", "config", "ipfw", "ipfw.module", "ipdivert.module"):
            try:
                raw = boot.qualified_file(REBOOT_ROOT / (label + "." + field + ".rc"), 0o600)
                item[field + "_rc"] = int(raw) if raw.strip().isdigit() and len(raw) <= 4 else "invalid"
            except (OSError, RuntimeError, ValueError):
                item[field + "_rc"] = "missing"
        report["observers"][label] = item
    try:
        wal = json.loads(JOURNAL.read_bytes())
        report["wal_phase"] = (wal.get("phase") if wal.get("phase") in
            ("prepared", "activating", "activated", "epoch-finalizing", "committed",
             "running-auto-restore-required", "restored") else "other")
        report["same_generation"] = wal.get("detail", {}).get("id") == witness["pending"]["detail"]["id"]
        report["wal_unchanged"] = reboot_sha(JOURNAL) == witness["wal_sha"]
        report["config_projection_same"] = reboot_config_projection() == witness["config_projection"]
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        report["durable_readback"] = "unavailable"
    status = command(str(SERVICE), "status", timeout=60)
    report["runtime"] = _running_status_failure_diagnostic(status)
    # Only bounded, fixed refusal codes from the existing system logs.
    # Never publish log lines, runtime arguments or exception strings.
    codes = set()
    log_reads = 0
    for path in (Path("/var/log/system/latest.log"), Path("/var/log/configd/latest.log"),
                 Path("/var/log/system.log"), Path("/var/log/configd.log")):
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                continue
            with path.open("rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
                    continue
                stream.seek(max(0, info.st_size - 524288))
                data = stream.read(524288)
            log_reads += 1
            for match in re.finditer(rb"S13_BOOT_REFUSAL=(cold-prepare|resume-bind|source:(?:[a-z_]+:[0-9]+(?:,[a-z_]+:[0-9]+){0,5}|unclassified))(?![a-zA-Z0-9_:,])", data):
                codes.add(match.group(1).decode("ascii"))
        except OSError:
            continue
    report["refusal_log_reads"] = log_reads
    report["refusal_codes"] = sorted(codes)[:16]
    print("S13_NATIVE_RUNNING_AUTO_REBOOT_DIAGNOSTIC=" +
          json.dumps(report, sort_keys=True), flush=True)


def capture_running_auto_boot_checkpoint(pending, work, managed, found, p2c, owned):
    head = reboot_preflight()
    boot = module("stage0-opnsense-real-boot-pkg-recovery.py")
    generation = pending["detail"]["id"]
    previous = pending["previous"]["id"]
    require(pending["phase"] == "prepared" and "manifest" not in pending and
            pending == json.loads(JOURNAL.read_bytes()) and not os.path.lexists(REBOOT_ROOT),
            "S13_REBOOT_PREPARED_SCOPE")
    require(bool(p2c.ack_files(previous)) and managed.name in
            ("hostlist-youtube.txt", "hostlist-user.txt") and
            found.name in ("youtube.txt", "user.txt"),
            "S13_REBOOT_P1_SCOPE")
    REBOOT_ROOT.mkdir(mode=0o700)
    before = boot.boot_id()
    witness = {
        "source": head, "boot": before, "pending": pending,
        "wal_sha": reboot_sha(JOURNAL), "config_sha": reboot_sha(CONFIG),
        "config_projection": reboot_config_projection(),
        "root_files": {name: reboot_sha(work / name) for name in
                       ("candidate.xml", "plan.json", "bundle-seal.json")},
        "history": reboot_history(),
        "epochs": sorted(p.name for p in EPOCHS.iterdir()),
        "managed_name": managed.name, "found_name": found.name,
        "managed_sha": reboot_sha(managed), "found_sha": reboot_sha(found),
        "ack": {key: hashlib.sha256(raw).hexdigest() for key, raw in
                p2c.ack_files(previous).items()},
        "owned": owned,
    }
    boot.write_exclusive(REBOOT_ROOT / "witness.json",
                         (json.dumps(witness, sort_keys=True) + "\n").encode())
    # Passive, disposable hooks bracket the ORIGINAL installed 20-zapret.
    # No service invocation, Config write, WAL write, lock or IPFW mutation.
    for slot, label in ((19, "before"), (21, "after")):
        path = REBOOT_BOOT.parent / f"{slot}-zapret-s13-auto-reboot-observer"
        contents = render_reboot_observer(label)
        require(subprocess.run(["/bin/sh", "-n"], input=contents, capture_output=True,
                               timeout=15, check=False).returncode == 0,
                "S13_REBOOT_OBSERVER_SYNTAX")
        boot.write_exclusive(path, contents, 0o755)
        require(boot.qualified_file(path, 0o755) == contents,
                "S13_REBOOT_PASSIVE_OBSERVER_INSTALL")
    print("S13_NATIVE_RUNNING_AUTO_REBOOT_PREPARED=PASS", flush=True)
    return {"status": "PREPARED_S13_NATIVE_RUNNING_AUTO_REBOOT",
            "source_sha": head, "generation": generation, "actual_reboot": False}


def verify_running_auto_reboot():
    head = reboot_preflight()
    boot = module("stage0-opnsense-real-boot-pkg-recovery.py")
    st = REBOOT_ROOT.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and
            stat.S_IMODE(st.st_mode) == 0o700 and not REBOOT_ROOT.is_symlink(),
            "S13_REBOOT_WITNESS_ROOT")
    w = json.loads(boot.qualified_file(REBOOT_ROOT / "witness.json", 0o600))
    require(w["source"] == head, "S13_REBOOT_WITNESS_SOURCE")
    # SSH can become ready before the official startup hooks have completed.
    # Await a passive hint only. No retry or manual Start is permitted.
    after = REBOOT_ROOT / "after.done"
    deadline = time.monotonic() + 180
    while not os.path.lexists(after) and time.monotonic() < deadline:
        time.sleep(2)

    def observation(label, item):
        return boot.qualified_file(REBOOT_ROOT / (label + "." + item), 0o600).decode().strip()

    current = boot.boot_id()
    reboot_observer_diagnostic(w, boot, current)
    require(current != w["boot"], "S13_REBOOT_KERNEL_UNCHANGED")
    for label in ("before", "after"):
        require(observation(label, "entered") == "entered" and
                observation(label, "done") == "done",
                "S13_REBOOT_PASSIVE_OBSERVER_INCOMPLETE")
        for field in ("boot", "wal", "config"):
            require(observation(label, field + ".rc") == "0",
                    "S13_REBOOT_PASSIVE_PROBE_FAILED:" + label + ":" + field)
        boot.verify_boot_transition(w["boot"], current, observation(label, "boot"))
    print("S13_NATIVE_RUNNING_AUTO_REAL_REBOOT=PASS", flush=True)
    require(observation("before", "wal") == w["wal_sha"] and
            observation("after", "wal") == reboot_sha(JOURNAL) and
            observation("after", "wal") != w["wal_sha"],
            "S13_REBOOT_ORIGINAL_SYSHOOK_WAL_TRANSITION")
    require(observation("before", "config") == observation("after", "config") ==
            reboot_sha(CONFIG) and reboot_config_projection() == w["config_projection"],
            "S13_REBOOT_CONFIG_DRIFT")
    require(observation("after", "ipfw.rc") == "0" and
            observation("after", "ipfw.module.rc") == "0" and
            observation("after", "ipdivert.module.rc") == "0",
            "S13_REBOOT_AFTER_IPFW_UNAVAILABLE")
    after_owned, after_foreign = reboot_firewall_parts(observation("after", "ipfw"))
    before_rc = observation("before", "ipfw.rc")
    if before_rc == "0":
        before_owned, before_foreign = reboot_firewall_parts(observation("before", "ipfw"))
        require(not before_owned and before_foreign == after_foreign,
                "S13_REBOOT_LOADED_IPFW_TRANSITION")
    else:
        # Only exact unloaded kernel is empty. The existing firewall cold
        # loader proves default accept before attachment, not a new rule.
        require(before_rc == "71" and observation("before", "ipfw.module.rc") == "1" and
                observation("before", "ipdivert.module.rc") == "1" and
                observation("before", "ipfw") == "" and
                "retrieving config failed: Protocol not available" in
                observation("before", "ipfw.err") and
                after_foreign.count("65535 allow ip from any to any") == 1 and
                all(line == "65535 allow ip from any to any" or
                    line.startswith("65535 count ip from any to any not ") for line in after_foreign),
                "S13_REBOOT_COLD_IPFW_TRANSITION")
    require(after_owned == w["owned"], "S13_REBOOT_OWNED_IPFW_TRANSITION")
    sys.path.insert(0, str(SERVICE.parent / "backend"))
    from shared_apply_seal import WORK, verify_seal
    from shared_apply_operation import _validate_record
    pending = w["pending"]
    _validate_record(pending)
    committed = json.loads(JOURNAL.read_bytes())
    _validate_record(committed)
    generation = pending["detail"]["id"]
    previous = pending["previous"]["id"]
    pid = check_process(True)
    work = WORK / generation
    require(pid is not None and committed_id() == generation and
            all(committed[key] == pending[key] for key in
                ("detail", "previous", "previous_manifest")) and
            committed["manifest"]["seal_sha256"] == w["root_files"]["bundle-seal.json"] and
            bool(verify_seal(work, owner=0)) and
            all(reboot_sha(work / name) == digest for name, digest in w["root_files"].items()) and
            sorted(p.name for p in EPOCHS.iterdir()) == sorted(w["epochs"] + [generation]) and
            reboot_history() == w["history"],
            "S13_REBOOT_GENERATION_OR_HISTORY_DRIFT")
    p2c = module("test-tz6v5-s13-c3-real-stopped-owner-native.py")
    managed = ACTIVE / "managed" / w["managed_name"]
    found = p2c.OWNED / w["found_name"]

    def verify_p1():
        require(reboot_sha(managed) == reboot_sha(work / "release" / "managed" / managed.name) ==
                w["managed_sha"] and reboot_sha(found) == w["found_sha"] and
                {key: hashlib.sha256(raw).hexdigest() for key, raw in
                 p2c.ack_files(previous).items()} == w["ack"],
                "S13_REBOOT_P1_ACK_DRIFT")

    verify_p1()
    learning, debug = schema3_receipts(generation, pid)
    owned, foreign = reusable_firewall_image()
    require(owned == w["owned"], "S13_REBOOT_RUNNING_IPFW_DRIFT")
    print("S13_NATIVE_RUNNING_AUTO_REBOOT_SAME_ID=PASS", flush=True)
    service_action("stop")
    check_process(False)
    stopped_receipts(generation, learning, debug)
    verify_p1()
    history = reboot_history()
    require(committed_id() == generation and
            reboot_sha(CONFIG) == observation("after", "config") and
            reusable_firewall_image() == ([], foreign) and
            all(history.get(key) == value for key, value in w["history"].items()),
            "S13_REBOOT_FINAL_STOPPED_DRIFT")
    print("S13_NATIVE_RUNNING_AUTO_REBOOT_FINAL_STOPPED=PASS", flush=True)
    return {"status": "PASS_S13_NATIVE_RUNNING_AUTO_RECOVERY_REBOOT",
            "source_sha": head, "generation": generation,
            "previous_generation": previous, "actual_reboot": True,
            "automatic_original_syshook": True, "same_prepared_generation": True,
            "saved_config_preserved": True, "retired_p1_preserved": True,
            "foreign_ipfw_preserved_across_syshook": True,
            "cold_ipfw_initialized": before_rc == "71", "terminal_stopped": True}


def running_changed_auto_journey(saved, ident, first_pid, learning, debug_inode,
                                 g04_runtime, _release_hash, *, diagnostic_context=None,
                                 reusable_context=None, recovery_fault=False, recovery_late=False,
                                 recovery_retry=False, recovery_reboot=False):
    """Genuine schedule-only RUNNING Auto Apply; never Stop to stage the edit."""
    # Use a linked running owner, rather than only the original first owner.
    service_action("stop")
    check_process(False)
    stopped_receipts(ident, learning, debug_inode)
    service_action("start")
    prior_id, prior_pid = committed_id(), check_process(True)
    require(prior_id != ident and prior_pid is not None and prior_pid != first_pid,
            "S13_RUNNING_CHANGED_AUTO_LINKED_START_REFUSED")
    prior_learning, prior_debug = schema3_receipts(prior_id, prior_pid)
    old = json.loads(JOURNAL.read_bytes())
    config = CONFIG.read_bytes(), config_identity(CONFIG.lstat())
    wal = JOURNAL.read_bytes(), config_identity(JOURNAL.lstat())
    history = completed_history_snapshot()
    epochs = {p.name for p in EPOCHS.iterdir()}
    release = _release_hash(ACTIVE, 0)
    owned = g04_runtime.owned_rules()
    foreign = foreign_rules()
    foreign_config = reusable_config_projection()
    model = ET.fromstring(config[0]).find("./OPNsense/Zapret")
    require(old["phase"] == "committed" and old["detail"]["id"] == prior_id and
            old["manifest"]["schema"] == 2 and old["previous"]["id"] == ident and
            model is not None and model.findtext("hostlist/mode") == "auto" and
            model.findtext("general/enabled") == "1" and
            model.findtext("general/autorestart") == "daily" and bool(owned),
            "S13_RUNNING_CHANGED_AUTO_PREIMAGE_REFUSED")
    def diagnostic_running_image():
        monitor = Path("/var/run/zapret2-supervisor-monitor.pid")
        files = []
        for path in (PID, monitor):
            require(path.is_file() and not path.is_symlink(),
                    "S13_RUNNING_DIAGNOSTIC_PIDFILE_MISSING")
            files.append((path.read_bytes(), config_identity(path.lstat())))
        current = check_process(True)
        require(current == prior_pid, "S13_RUNNING_DIAGNOSTIC_PID_DRIFT")
        proc = command("/bin/ps", "-p", str(current), "-o", "lstart=", "-o", "command=")
        require(proc.returncode == 0, "S13_RUNNING_DIAGNOSTIC_PROCESS_UNAVAILABLE")
        return (files, proc.stdout, reusable_firewall_image(), schema3_receipts(prior_id, current))

    require(sum((diagnostic_context is not None, reusable_context is not None,
                 recovery_fault)) <= 1 and (not (recovery_late or recovery_retry or recovery_reboot) or recovery_fault) and
            sum((recovery_late, recovery_retry, recovery_reboot)) <= 1,
            "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT")
    learned = None
    if reusable_context is not None or recovery_fault:
        initial_config, initial_foreign = (reusable_context if reusable_context is not None
                                          else (foreign_config, reusable_firewall_image()[1]))
        require(foreign_config == initial_config and
                bool(reusable_firewall_image()[0]) and
                reusable_firewall_image()[1] == initial_foreign,
                "S13_RUNNING_CHANGED_AUTO_INITIAL_FOREIGN_DRIFT")
        # Use the existing C3 source-qualified test append (not real network
        # discovery). Retirement, P1, ACK, rendering and Config are original.
        p2c = module("test-tz6v5-s13-c3-real-stopped-owner-native.py")
        row = p2c.selected_learning_profile(prior_learning)
        native = Path(row["auto_inbox"])
        number, selected = row["native_number"], row["hostlist"]
        require(native == PRODUCERS / ("learning-" + prior_id + "-" + str(number) + ".txt"),
                "S13_RUNNING_CHANGED_AUTO_LEARNING_SCOPE")
        managed = ACTIVE / "managed" / ("hostlist-" + selected + ".txt")
        found = p2c.OWNED / (selected + ".txt")
        debug = PRODUCERS / "debug.log"
        for path in (managed, found, debug, native):
            require(path.is_file() and not path.is_symlink(),
                    "S13_RUNNING_CHANGED_AUTO_LEARNING_SCOPE")
        manual_before, owned_before = managed.read_bytes(), found.read_bytes()
        learned_root = p2c.ROOT.encode("ascii")
        require(learned_root not in manual_before.splitlines() and
                learned_root not in owned_before.splitlines() and
                debug.stat().st_ino == prior_debug and
                native.stat().st_size == debug.stat().st_size == 0 and
                p2c.ack_files(prior_id, pristine_ok=True) == {},
                "S13_RUNNING_CHANGED_AUTO_LEARNING_NOT_PRISTINE")
        p2c.append_once(native, (p2c.HOST + "\n").encode("ascii"))
        p2c.append_once(debug, p2c.event(number, p2c.HOST, native))
        require(check_process(True) == prior_pid and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                (JOURNAL.read_bytes(), config_identity(JOURNAL.lstat())) == wal and
                _release_hash(ACTIVE, 0) == release and foreign_rules() == foreign,
                "S13_RUNNING_CHANGED_AUTO_TEST_EVENT_OWNER_DRIFT")
        learned = (managed, found, manual_before, owned_before, learned_root, p2c)

    diagnostic_before = None
    if diagnostic_context is not None:
        initial_config, initial_foreign = diagnostic_context
        diagnostic_before = diagnostic_running_image()
        require(foreign_config == initial_config and
                bool(diagnostic_before[2][0]) and diagnostic_before[2][1] == initial_foreign,
                "S13_RUNNING_DIAGNOSTIC_INITIAL_FOREIGN_DRIFT")


    if recovery_fault:
        # A controlled interrupted call is intentionally unsuccessful. Its
        # exact durable recovery generation, not a second Apply, must resume.
        running_auto_prepared_fault_request(
            envelope({"general": {"autorestart": "off"}}, saved))
        from shared_apply_seal import WORK, verify_seal
        from shared_apply_operation import _validate_record
        pending = json.loads(JOURNAL.read_bytes())
        _validate_record(pending)
        resume_id = pending["detail"]["id"]
        marker = pending.get("running_auto_origin", {})
        transfer = marker.get("recovery", {})
        require(pending["phase"] == "prepared" and "manifest" not in pending and
                bool(transfer) and resume_id not in epochs and
                pending["previous"] == old["detail"] and
                pending["previous_manifest"] == old["manifest"] and
                pending["detail"]["base"] == pending["detail"]["candidate"] ==
                    old["detail"]["candidate"] and not pending["detail"]["changed_fields"] and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                not os.path.lexists(PID) and
                not os.path.lexists("/var/run/zapret2-supervisor-monitor.pid") and
                not os.path.lexists(EPOCHS / resume_id) and
                {p.name for p in EPOCHS.iterdir()} == epochs and
                reusable_firewall_image() == ([], initial_foreign) and
                not g04_runtime.owned_rules() and foreign_rules() == foreign and
                reusable_config_projection() == initial_config and
                _release_hash(ACTIVE, 0) == marker["retired_tree_sha256"],
                "S13_RUNNING_AUTO_PREPARED_NATIVE_CHECKPOINT")
        census = command("/bin/ps", "-ax", "-o", "pid=", "-o", "command=", timeout=15)
        require(census.returncode == 0 and not any(
                len(row.strip().split(None, 1)) == 2 and
                (row.strip().split(None, 1)[1] == str(ENGINE) or
                 row.strip().split(None, 1)[1].startswith(str(ENGINE) + " "))
                for row in census.stdout.splitlines()),
                "S13_RUNNING_AUTO_PREPARED_PROCESS_SURVIVED")
        work = WORK / resume_id
        require(not os.path.lexists(work / "manifest.json") and
                not os.path.lexists(work / ".manifest.json.pending") and
                hashlib.sha256((work / "bundle-seal.json").read_bytes()).hexdigest() ==
                    transfer["candidate_seal_sha256"],
                "S13_RUNNING_AUTO_PREPARED_UNBOUND_SEAL_REFUSED")
        sealed = verify_seal(work, owner=0)
        files = ("candidate.xml", "plan.json", "bundle-seal.json")
        image = tuple((name, (work / name).read_bytes(), config_identity((work / name).lstat()))
                      for name in files)
        stopped_receipts(prior_id, prior_learning, prior_debug)
        archived = completed_history_snapshot()
        require(set(archived) == set(history) | {prior_id} and
                all(archived.get(k) == v for k,v in history.items()),
                "S13_RUNNING_AUTO_PREPARED_HISTORY_CHANGED")
        managed, found, manual_before, owned_before, learned_root, p2c = learned
        def verify_p1():
            require(set(managed.read_bytes().splitlines()) ==
                    set(manual_before.splitlines()) | {learned_root} and
                    set(found.read_bytes().splitlines()) ==
                    set(owned_before.splitlines()) | {learned_root} and
                    bool(p2c.ack_files(prior_id)) and
                    (work / "release" / "managed" / managed.name).read_bytes() ==
                    managed.read_bytes(), "S13_RUNNING_AUTO_PREPARED_P1_DRIFT")
        verify_p1()
        print("S13_NATIVE_RUNNING_AUTO_RECOVERY_UNBOUND_PREPARED=PASS", flush=True)
        if recovery_reboot:
            return capture_running_auto_boot_checkpoint(pending, work, managed, found, p2c, owned)
        # Exact restored product bytes, normal public Start/Boot route;
        # never issue another changed Apply or manually edit the WAL.
        running_image = None
        failed_pid = None
        retry_manifest = None
        if recovery_retry:
            failed_pid, restored = running_auto_recovery_early_exit(pending, config, prior_pid)
            retry_manifest = restored["manifest"]
            root_image = (work / "manifest.json").read_bytes(), config_identity((work / "manifest.json").lstat())
            residue = (EPOCHS / resume_id,
                       ACTIVE.parent / ("." + ACTIVE.name + ".stage." + resume_id),
                       ACTIVE.parent / ("." + ACTIVE.name + ".old." + resume_id),
                       ACTIVE.parent / "runtime-v2-backups" / (ACTIVE.name + "-" + resume_id))
            require(not any(os.path.lexists(path) for path in residue) and
                    not os.path.lexists(PID) and
                    not os.path.lexists("/var/run/zapret2-supervisor-monitor.pid") and
                    _release_hash(ACTIVE, 0) == marker["retired_tree_sha256"] and
                    verify_seal(work, owner=0) == sealed and
                    tuple((name, (work / name).read_bytes(), config_identity((work / name).lstat()))
                          for name in files) == image and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                    {p.name for p in EPOCHS.iterdir()} == epochs and
                    completed_history_snapshot() == archived and
                    reusable_config_projection() == initial_config and
                    reusable_firewall_image() == ([], initial_foreign) and
                    not g04_runtime.owned_rules() and foreign_rules() == foreign,
                    "S13_RECOVERY_EARLY_EXIT_PRISTINE_ROLLBACK")
            census = command("/bin/ps", "-ax", "-o", "pid=", "-o", "command=", timeout=15)
            require(census.returncode == 0 and not any(
                    len(row.strip().split(None, 1)) == 2 and
                    (row.strip().split(None, 1)[1] == str(ENGINE) or
                     row.strip().split(None, 1)[1].startswith(str(ENGINE) + " "))
                    for row in census.stdout.splitlines()),
                    "S13_RECOVERY_EARLY_EXIT_PROCESS_SURVIVED")
            stopped_receipts(prior_id, prior_learning, prior_debug)
            verify_p1()
            print("S13_NATIVE_RUNNING_AUTO_RECOVERY_PHYSICAL_ROLLBACK=PASS", flush=True)
            # Original explicit Start only; no force, new Apply, new WAL
            # generation, or fault overlay on the successful retry.
        if recovery_late:
            # One physical launch, lose the reply before ACTIVATED, then
            # interrupt the two durable late checkpoints. All subsequent
            # calls must observe, never launch a new process or generation.
            running_auto_late_fault_start("activating")
            activating = json.loads(JOURNAL.read_bytes())
            _validate_record(activating)
            running_image = pending_running_identity()
            seed = EPOCHS / resume_id / "pretraffic.json"
            require(seed.is_file() and not seed.is_symlink(),
                    "S13_LATE_RECOVERY_SEED_MISSING")
            seed_image = seed.read_bytes(), config_identity(seed.lstat())
            require(activating["phase"] == "activating" and
                    activating["detail"] == pending["detail"] and
                    activating["running_auto_origin"] == marker and
                    activating["previous"] == pending["previous"] and
                    activating["previous_manifest"] == pending["previous_manifest"] and
                    activating["manifest"]["seal_sha256"] == transfer["candidate_seal_sha256"] and
                    "running_sha256" not in activating["linked_learning"] and
                    "pretraffic_sha256" not in activating["linked_learning"] and
                    running_image[0][0] != prior_pid and
                    not os.path.lexists(EPOCHS / resume_id / "epoch.json") and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                    completed_history_snapshot() == archived and foreign_rules() == foreign and
                    reusable_config_projection() == initial_config,
                    "S13_LATE_RECOVERY_ACTIVATING_CHECKPOINT")
            verify_p1()
            print("S13_NATIVE_RUNNING_AUTO_RECOVERY_ACTIVATING=PASS", flush=True)
            running_auto_late_fault_start("activated-reconciled")
            activated = json.loads(JOURNAL.read_bytes())
            _validate_record(activated)
            require({k:v for k,v in activated.items() if k not in ("phase","linked_learning")} ==
                    {k:v for k,v in activating.items() if k not in ("phase","linked_learning")} and
                    {k:v for k,v in activated["linked_learning"].items()
                     if k not in ("running_sha256","pretraffic_sha256")} == activating["linked_learning"] and
                    pending_running_identity() == running_image and
                    (seed.read_bytes(), config_identity(seed.lstat())) == seed_image,
                    "S13_LATE_RECOVERY_ACTIVATING_REPLAY")
            require(activated["phase"] == "activated" and
                    activated["detail"] == pending["detail"] and
                    activated["running_auto_origin"] == marker and
                    activated["previous"] == pending["previous"] and
                    activated["previous_manifest"] == pending["previous_manifest"] and
                    activated["manifest"]["seal_sha256"] == transfer["candidate_seal_sha256"] and
                    running_image[0][0] != prior_pid and
                    not os.path.lexists(EPOCHS / resume_id / "epoch.json") and
                    hashlib.sha256(seed_image[0]).hexdigest() == activated["linked_learning"]["pretraffic_sha256"] and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                    completed_history_snapshot() == archived and foreign_rules() == foreign and
                    reusable_config_projection() == initial_config,
                    "S13_LATE_RECOVERY_ACTIVATED_CHECKPOINT")
            verify_p1()
            print("S13_NATIVE_RUNNING_AUTO_RECOVERY_ACTIVATED=PASS", flush=True)
            running_auto_late_fault_start("epoch-finalizing")
            finalizing = json.loads(JOURNAL.read_bytes())
            _validate_record(finalizing)
            require(finalizing == {**activated, "phase":"epoch-finalizing"} and
                    pending_running_identity() == running_image and
                    (seed.read_bytes(), config_identity(seed.lstat())) == seed_image and
                    not os.path.lexists(EPOCHS / resume_id / "epoch.json") and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                    completed_history_snapshot() == archived and foreign_rules() == foreign,
                    "S13_LATE_RECOVERY_FINALIZING_CHECKPOINT")
            verify_p1()
            print("S13_NATIVE_RUNNING_AUTO_RECOVERY_EPOCH_FINALIZING=PASS", flush=True)
        service_action("start")
        pid = check_process(True)
        if recovery_late:
            require(pending_running_identity() == running_image and
                    (seed.read_bytes(), config_identity(seed.lstat())) == seed_image,
                    "S13_LATE_RECOVERY_PHYSICAL_REPLAY")
            print("S13_NATIVE_RUNNING_AUTO_RECOVERY_NO_RELAUNCH=PASS", flush=True)
        committed = json.loads(JOURNAL.read_bytes())
        if recovery_retry:
            require(pid not in (None, failed_pid, prior_pid) and
                    committed["manifest"] == retry_manifest and
                    ((work / "manifest.json").read_bytes(), config_identity((work / "manifest.json").lstat())) == root_image,
                    "S13_RECOVERY_RETRY_ROOT_OR_PROCESS_CHANGED")
            print("S13_NATIVE_RUNNING_AUTO_RECOVERY_RESTORED_RETRY=PASS", flush=True)
        require(committed_id() == resume_id and pid not in (None, prior_pid) and
                committed["detail"] == pending["detail"] and
                committed["previous"] == pending["previous"] and
                committed["previous_manifest"] == pending["previous_manifest"] and
                committed["manifest"]["seal_sha256"] == transfer["candidate_seal_sha256"] and
                verify_seal(work, owner=0) == sealed and
                tuple((name, (work / name).read_bytes(), config_identity((work / name).lstat()))
                      for name in files) == image and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                {p.name for p in EPOCHS.iterdir()} == epochs | {resume_id} and
                completed_history_snapshot() == archived and
                reusable_config_projection() == initial_config and
                g04_runtime.owned_rules() == owned and foreign_rules() == foreign,
                "S13_RUNNING_AUTO_PREPARED_RESUME_CHANGED_IDENTITY")
        verify_p1()
        new_learning, new_debug = schema3_receipts(resume_id, pid)
        print("S13_NATIVE_RUNNING_AUTO_RECOVERY_SAME_ID=PASS", flush=True)
        service_action("stop")
        check_process(False)
        stopped_receipts(resume_id, new_learning, new_debug)
        require(committed_id() == resume_id and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                reusable_config_projection() == initial_config and
                reusable_firewall_image() == ([], initial_foreign) and
                not g04_runtime.owned_rules() and
                all(completed_history_snapshot().get(k) == v for k,v in archived.items()),
                "S13_RUNNING_AUTO_PREPARED_FINAL_STOP")
        verify_p1()
        print("S13_NATIVE_RUNNING_AUTO_RECOVERY_FINAL_STOPPED=PASS", flush=True)
        return {"status": ("PASS_S13_NATIVE_RUNNING_AUTO_RECOVERY_RETRY" if recovery_retry else
                           "PASS_S13_NATIVE_RUNNING_AUTO_RECOVERY_LATE" if recovery_late else
                           "PASS_S13_NATIVE_RUNNING_AUTO_RECOVERY_PREPARED"),
                "physical_rollback_and_restored_retry": recovery_retry,
                "activating_reconciled_without_relaunch": recovery_late,
                "late_activated_and_finalizing": recovery_late,
                "same_pid_no_relaunch": recovery_late,
                "source_sha": os.environ["ZAPRET2_NATIVE_PROJECT_SHA"],
                "generation": resume_id, "previous_generation": prior_id,
                "failed_apply_not_success": True, "same_prepared_generation": True,
                "saved_config_preserved": True, "retired_p1_preserved": True,
                "foreign_config_preserved": True, "foreign_ipfw_preserved": True,
                "test_injected_native_event": True, "terminal_stopped": True,
                "disposable_fault_injection": True, "actual_reboot": False}

    reply = subprocess.run(
        [str(SERVICE), "shared-apply-run", "strategies",
         envelope({"general": {"autorestart": "off"}}, saved)],
        env=owner_service_environment(), capture_output=True, text=True,
        timeout=420, check=False)
    if reply.returncode != 0 or not re.fullmatch(
            r"apply-decision=RESTART\napplied-id=[a-f0-9]{32}\n", reply.stdout):
        # Actual public refusal, not an accepted NO_CHANGE or preflight result.
        # Bounded predicates only; no raw Config, argv or WAL.
        current = json.loads(JOURNAL.read_bytes())
        print("S13_NATIVE_RUNNING_CHANGED_AUTO_DIAGNOSTIC=" + json.dumps({
            "rc": reply.returncode,
            "config_exact": (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config,
            "wal_exact": (JOURNAL.read_bytes(), config_identity(JOURNAL.lstat())) == wal,
            "active_exact": _release_hash(ACTIVE, 0) == release,
            "history_exact": completed_history_snapshot() == history,
            "epochs_exact": {p.name for p in EPOCHS.iterdir()} == epochs,
            "owned_rules_exact": g04_runtime.owned_rules() == owned,
            "foreign_rules_exact": foreign_rules() == foreign,
            "prior_committed": current.get("phase") == "committed" and
                current.get("detail", {}).get("id") == prior_id,
            "success_receipt": bool(re.search(r"(?m)^applied-id=", reply.stdout)),
        }, sort_keys=True), flush=True)
        require(check_process(True) == prior_pid,
                "S13_NATIVE_RUNNING_CHANGED_AUTO_REFUSAL_LOST_OWNER")
        if diagnostic_context is not None:
            # Expected-red diagnostic only. Never return product acceptance.
            # Ordinary final Stop is allowed only after the actual refusal
            # preserved the full original running image; ambiguous state
            # remains untouched for the existing executor's failure review.
            require(reply.returncode == 69 and reply.stdout == "" and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                    (JOURNAL.read_bytes(), config_identity(JOURNAL.lstat())) == wal and
                    current == old and committed_id() == prior_id and
                    _release_hash(ACTIVE, 0) == release and
                    completed_history_snapshot() == history and
                    {p.name for p in EPOCHS.iterdir()} == epochs and
                    g04_runtime.owned_rules() == owned and foreign_rules() == foreign and
                    reusable_config_projection() == initial_config and
                    diagnostic_running_image() == diagnostic_before,
                    "S13_RUNNING_DIAGNOSTIC_UNQUALIFIED_REFUSAL")
            print("S13_NATIVE_RUNNING_CHANGED_AUTO_REFUSAL_ATTESTED=PASS", flush=True)
            service_action("stop")
            check_process(False)
            stopped_receipts(prior_id, prior_learning, prior_debug)
            require(committed_id() == prior_id and
                    (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == config and
                    reusable_firewall_image() == ([], initial_foreign) and
                    not g04_runtime.owned_rules() and
                    reusable_config_projection() == initial_config and
                    all(completed_history_snapshot().get(k) == v for k, v in history.items()) and
                    set(completed_history_snapshot()) == set(history) | {prior_id},
                    "S13_RUNNING_DIAGNOSTIC_FINAL_STOP_REFUSED")
            print("S13_NATIVE_RUNNING_CHANGED_AUTO_DIAGNOSTIC_STOPPED=PASS", flush=True)
            return {"status": "PASS_S13_RUNNING_CHANGED_AUTO_REFUSAL_DIAGNOSTIC",
                    "source_sha": os.environ["ZAPRET2_NATIVE_PROJECT_SHA"],
                    "generation": prior_id, "initial_generation": ident,
                    "refusal_attested": True, "product_apply_accepted": False,
                    "running_preimage_preserved": True, "terminal_stopped": True,
                    "foreign_config_preserved": True, "foreign_ipfw_preserved": True,
                    "disposable_fault_injection": False, "actual_reboot": False}
        raise Refused("S13_NATIVE_RUNNING_CHANGED_AUTO_APPLY_REFUSED:rc=" + str(reply.returncode))
    require(diagnostic_context is None, "S13_RUNNING_DIAGNOSTIC_UNEXPECTED_ACCEPTANCE")
    new_id, new_pid = committed_id(), check_process(True)
    record = json.loads(JOURNAL.read_bytes())
    new_model = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    new_history = completed_history_snapshot()
    require(reply.stdout.splitlines() == ["apply-decision=RESTART", "applied-id=" + new_id] and
            new_id not in (ident, prior_id) and new_pid is not None and new_pid != prior_pid and
            record["phase"] == "committed" and record["previous"] == old["detail"] and
            record["previous_manifest"] == old["manifest"] and record["manifest"]["schema"] == 2 and
            record["detail"]["base"] == old["detail"]["candidate"] and
            record["detail"]["candidate"] != record["detail"]["base"] and
            record["detail"]["changed_fields"] == ["general.autorestart"] and
            new_model is not None and new_model.findtext("general/autorestart") == "off" and
            new_model.findtext("general/enabled") == "1" and new_model.findtext("hostlist/mode") == "auto" and
            CONFIG.read_bytes() != config[0] and reusable_config_projection() == foreign_config and
            all(new_history.get(k) == v for k, v in history.items()) and
            set(new_history) == set(history) | {prior_id} and
            {p.name for p in EPOCHS.iterdir()} == epochs | {new_id} and
            g04_runtime.owned_rules() == owned and foreign_rules() == foreign,
            "S13_NATIVE_RUNNING_CHANGED_AUTO_OUTCOME")
    stopped_receipts(prior_id, prior_learning, prior_debug)
    new_learning, new_debug = schema3_receipts(new_id, new_pid)
    if learned is not None:
        managed, found, manual_before, owned_before, learned_root, p2c = learned
        require(set(managed.read_bytes().splitlines()) ==
                set(manual_before.splitlines()) | {learned_root} and
                set(found.read_bytes().splitlines()) ==
                set(owned_before.splitlines()) | {learned_root} and
                bool(p2c.ack_files(prior_id)) and
                reusable_config_projection() == initial_config and
                reusable_firewall_image()[1] == initial_foreign,
                "S13_RUNNING_CHANGED_AUTO_RETIRED_P1_NOT_PRESERVED")
        from shared_apply_seal import WORK
        require((WORK / new_id / "release" / "managed" / managed.name).read_bytes() ==
                managed.read_bytes(), "S13_RUNNING_CHANGED_AUTO_P1_NEW_SEAL_CHANGED")
        print("S13_NATIVE_RUNNING_CHANGED_AUTO_P1_PRESERVED=PASS", flush=True)
    print("S13_NATIVE_RUNNING_CHANGED_AUTO_RESTART=PASS", flush=True)
    service_action("stop")
    check_process(False)
    stopped_receipts(new_id, new_learning, new_debug)
    require(committed_id() == new_id and not g04_runtime.owned_rules() and
            foreign_rules() == foreign and
            all(completed_history_snapshot().get(k) == v for k, v in new_history.items()),
            "S13_NATIVE_RUNNING_CHANGED_AUTO_FINAL_STOP")
    if reusable_context is not None:
        require(reusable_firewall_image() == ([], initial_foreign) and
                reusable_config_projection() == initial_config and
                learned is not None and
                learned[4] in learned[0].read_bytes().splitlines() and
                learned[4] in learned[1].read_bytes().splitlines(),
                "S13_RUNNING_CHANGED_AUTO_REUSABLE_FINAL_DRIFT")
        print("S13_NATIVE_RUNNING_CHANGED_AUTO_FINAL_STOPPED=PASS", flush=True)
        return {"status": "PASS_S13_NATIVE_RUNNING_CHANGED_AUTO_RESTART",
                "source_sha": os.environ["ZAPRET2_NATIVE_PROJECT_SHA"],
                "generation": new_id, "previous_generation": prior_id,
                "focused_only": True, "product_apply_accepted": True,
                "retired_p1_preserved": True, "test_injected_native_event": True,
                "real_network_discovery": False, "terminal_stopped": True,
                "foreign_config_preserved": True, "foreign_ipfw_preserved": True,
                "disposable_fault_injection": False, "actual_reboot": False}
    return {"status": "PASS_S13_NATIVE_RUNNING_CHANGED_AUTO_RESTART",
            "source_sha": os.environ["ZAPRET2_NATIVE_PROJECT_SHA"],
            "generation": new_id, "previous_generation": prior_id, "focused_only": True}


def retired_changed_auto_journey(saved, prior_id, prior_pid, prior_wal,
                                 foreign_before, g04_runtime, _release_hash, *,
                                 recovery=False, verify_retry=False):
    """Shortest genuine changed STOPPED Auto Apply, with exact old/new owner proof.

    This is also the red oracle on the unmodified product: a detached
    candidate is not an applied Config, and no failure is reported as PASS.
    """
    require(not (recovery and verify_retry), "S13_CHANGED_AUTO_FIXTURE_MODE_CONFLICT")
    prior_learning, prior_debug = schema3_receipts(prior_id, prior_pid)
    original_rules = g04_runtime.owned_rules()
    service_action("stop")
    check_process(False)
    stopped_receipts(prior_id, prior_learning, prior_debug)
    history = completed_history_snapshot()
    epochs = {p.name for p in EPOCHS.iterdir()}
    old_config = CONFIG.read_bytes(), config_identity(CONFIG.lstat())
    old_wal = JOURNAL.read_bytes(), config_identity(JOURNAL.lstat())
    old_release = _release_hash(ACTIVE, 0)
    old_model = ET.fromstring(old_config[0]).find("./OPNsense/Zapret")
    require(old_model is not None and
            old_model.findtext("general/enabled") == "1" and
            old_model.findtext("hostlist/mode") == "auto" and
            old_model.findtext("general/autorestart") == "daily" and
            json.loads(old_wal[0]) == prior_wal and bool(original_rules) and
            not g04_runtime.owned_rules() and foreign_rules() == foreign_before,
            "S13_CHANGED_AUTO_STOPPED_PREIMAGE_REFUSED")
    request = envelope({"general": {"autorestart": "off"}}, saved)
    failed_id = None
    saved_witness = None
    if recovery:
        idle = {name: ((PRODUCERS / name).stat().st_ino,
                       (PRODUCERS / name).read_bytes())
                for name in ("inbox.txt", "debug.log", "worker.lock")}
        failed = changed_auto_fault_request(request, after_save=False)
        restored = json.loads(JOURNAL.read_bytes())
        failed_id = restored.get("detail", {}).get("id", "")
        require(failed.stderr.splitlines().count("S13_DISPOSABLE_CHANGED_AUTO_BEFORE_SAVE") == 1 and
                restored.get("phase") == "restored" and "linked_learning" not in restored and
                restored.get("previous") == prior_wal["detail"] and
                restored.get("previous_manifest") == prior_wal["manifest"] and
                restored.get("manifest", {}).get("schema") == 2 and
                re.fullmatch(r"[a-f0-9]{32}", failed_id) and failed_id != prior_id and
                restored["detail"]["changed_fields"] == ["general.autorestart"] and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == old_config and
                _release_hash(ACTIVE, 0) == old_release and
                completed_history_snapshot() == history and
                {p.name for p in EPOCHS.iterdir()} == epochs and
                {name: ((PRODUCERS / name).stat().st_ino, (PRODUCERS / name).read_bytes())
                 for name in idle} == idle and
                not g04_runtime.owned_rules() and foreign_rules() == foreign_before,
                "S13_NATIVE_CHANGED_AUTO_PRE_SAVE_RESTORE_REFUSED:rc=" +
                str(failed.returncode) + ":phase=" + str(restored.get("phase")))
        check_process(False)
        stopped_receipts(prior_id, prior_learning, prior_debug)
        print("S13_NATIVE_STOPPED_CHANGED_AUTO_ACTIVATED_RESTORE=PASS", flush=True)
        reply = changed_auto_fault_request(request, after_save=True)
        matches = [re.fullmatch(r"S13_DISPOSABLE_CHANGED_AUTO_AFTER_SAVE=([1-9][0-9]*):([1-9][0-9]*):([a-f0-9]{64})", line)
                   for line in reply.stderr.splitlines()]
        matches = [m for m in matches if m is not None]
        require(len(matches) == 1, "S13_NATIVE_CHANGED_AUTO_POST_SAVE_FAULT_NOT_REACHED")
        saved_witness = matches[0].groups()
    else:
        reply = subprocess.run(
            [str(SERVICE), "shared-apply-run", "strategies", request],
            env=owner_service_environment(), capture_output=True, text=True,
            timeout=420, check=False)
    if not recovery and reply.returncode != 0:
        # Keep the actual user-visible refusal red. Record only bounded
        # predicates, never raw Config, argv or firewall output.
        print("S13_NATIVE_STOPPED_CHANGED_AUTO_DIAGNOSTIC=" + json.dumps({
            "rc": reply.returncode,
            "config_exact": (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == old_config,
            "wal_exact": (JOURNAL.read_bytes(), config_identity(JOURNAL.lstat())) == old_wal,
            "active_exact": _release_hash(ACTIVE, 0) == old_release,
            "history_exact": completed_history_snapshot() == history,
            "epochs_exact": {p.name for p in EPOCHS.iterdir()} == epochs,
            "owned_rules_empty": not g04_runtime.owned_rules(),
            "foreign_rules_exact": foreign_rules() == foreign_before,
            "false_success": any(line.startswith(("apply-decision=", "applied-id="))
                                 for line in reply.stdout.splitlines()),
        }, sort_keys=True), flush=True)
        check_process(False)
        raise Refused("S13_NATIVE_STOPPED_CHANGED_AUTO_APPLY_REFUSED:rc=" + str(reply.returncode))
    ident, pid = committed_id(), check_process(True)
    record = json.loads(JOURNAL.read_bytes())
    model = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require((recovery or reply.stdout.splitlines() == ["apply-decision=START", "applied-id=" + ident]) and
            ident not in (prior_id, failed_id) and pid is not None and pid != prior_pid and
            record.get("phase") == "committed" and "linked_learning" not in record and
            record["previous"] == prior_wal["detail"] and
            record["previous_manifest"] == prior_wal["manifest"] and
            record["manifest"]["schema"] == 2 and
            record["detail"]["base"] == prior_wal["detail"]["candidate"] and
            record["detail"]["candidate"] != record["detail"]["base"] and
            record["detail"]["changed_fields"] == ["general.autorestart"] and
            model is not None and model.findtext("general/enabled") == "1" and
            model.findtext("hostlist/mode") == "auto" and
            model.findtext("general/autorestart") == "off" and
            CONFIG.read_bytes() != old_config[0] and
            completed_history_snapshot() == history and
            {p.name for p in EPOCHS.iterdir()} == epochs | {ident} and
            g04_runtime.owned_rules() == original_rules and
            foreign_rules() == foreign_before,
            "S13_NATIVE_STOPPED_CHANGED_AUTO_OUTCOME")
    learning, debug_inode = schema3_receipts(ident, pid)
    if recovery:
        require(saved_witness == (str(pid), str(CONFIG.stat().st_ino),
                                  hashlib.sha256(CONFIG.read_bytes()).hexdigest()),
                "S13_NATIVE_CHANGED_AUTO_POST_SAVE_REPLACED_PROCESS_OR_CONFIG")
        print("S13_NATIVE_STOPPED_CHANGED_AUTO_POST_SAVE_COMMIT=PASS", flush=True)
    else:
        print("S13_NATIVE_STOPPED_CHANGED_AUTO_START=PASS", flush=True)
    # Only the existing typed ZFS route requests the exact retry oracle.
    # The disposable recovery/normal UFS fixtures remain unchanged.
    if verify_retry:
        verify_auto_no_change(ident, pid, saved, changed_retry=True)
        require(completed_history_snapshot() == history and
                {p.name for p in EPOCHS.iterdir()} == epochs | {ident} and
                foreign_rules() == foreign_before,
                "S13_CHANGED_AUTO_RETRY_HISTORY_DRIFT")
    service_action("stop")
    check_process(False)
    stopped_receipts(ident, learning, debug_inode)
    require(committed_id() == ident and not g04_runtime.owned_rules() and
            foreign_rules() == foreign_before and
            all(completed_history_snapshot().get(k) == v for k, v in history.items()),
            "S13_NATIVE_STOPPED_CHANGED_AUTO_FINAL_STOP")
    return ident


def retired_disable_journey(saved, retry_id, retry_pid, retry_wal,
                           foreign_before, g04_runtime, _release_hash,
                           excluded_ids=(), post_save=False, restored_start=False,
                           enable=False):
    """Existing original PHP pre-save rollback and normal retry oracle."""
    require(not enable or not restored_start,
            "S13_RETIRED_ENABLE_FIXTURE_SCOPE")
    delta = ({"hostlist":{"mode":"list"}} if enable else
             {"general":{"enabled":"0"},"hostlist":{"mode":"list"}})
    expected_fields = ({"hostlist.mode"} if enable else
                       {"general.enabled", "hostlist.mode"})
    # One actual stopped Auto -> inert All/List transition.
    # Use the real stopped epoch produced by the just-tested
    # linked Start; no synthetic Found intent or new guest.
    disable_learning, disable_debug = schema3_receipts(retry_id, retry_pid)
    service_action("stop")
    check_process(False)
    stopped_receipts(retry_id, disable_learning, disable_debug)
    disable_history = completed_history_snapshot()
    disable_idle = {name: ((PRODUCERS / name).stat().st_ino,
                          (PRODUCERS / name).read_bytes())
                    for name in ("inbox.txt", "debug.log", "worker.lock")}
    disable_epochs = set(p.name for p in EPOCHS.iterdir())
    # Real original PHP exit before the only Config save. The
    # original outer FD9 must restore the retired owner and return
    # failure, not replay the request. Retry via the same GUI route.
    disable_base = CONFIG.read_bytes()
    disable_meta = config_identity(CONFIG.lstat())
    disable_old_release = _release_hash(ACTIVE, 0)
    php_path = SERVICE.with_name("shared_apply_config.php")
    php_repo = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php"
    native_root()
    require(php_path.is_file() and not php_path.is_symlink() and
            php_repo.is_file() and not php_repo.is_symlink() and
            php_path.read_bytes() == php_repo.read_bytes(),
            "S13_RETIRED_ACTIVATED_INSTALLED_PHP_NOT_EXACT")
    php_original = php_path.read_bytes()
    php_overlay = render_stopped_retired_activated_exit(php_original)
    _install_disposable_retirement_overlay(php_path, php_overlay, php_original)
    try:
        require(command("/usr/local/bin/php", "-l", str(php_path), timeout=20).returncode == 0,
                "S13_RETIRED_ACTIVATED_OVERLAY_LINT_REFUSED")
        failed_disable = subprocess.run(
            [str(SERVICE), "shared-apply-run", "strategies",
             envelope(delta, saved)],
            env=owner_service_environment(), capture_output=True, text=True,
            timeout=420, check=False)
    finally:
        _install_disposable_retirement_overlay(php_path, php_original, php_overlay)
    restored_disable = json.loads(JOURNAL.read_bytes())
    failed_disable_id = restored_disable.get("detail", {}).get("id", "")
    require(failed_disable.returncode != 0 and
            any(re.fullmatch(
                r"S13_STOPPED_APPLY_REFUSAL=S13_STOPPED_(?:ACTIVATED_[A-Z0-9]+|HANDOFF_OUTCOME_UNCERTAIN_ACTIVATED)",
                line) for line in failed_disable.stderr.splitlines()) and
            not any(line.startswith(("apply-decision=", "applied-id="))
                    for line in failed_disable.stdout.splitlines()) and
            restored_disable.get("phase") == "restored" and
            restored_disable.get("previous") == retry_wal["detail"] and
            restored_disable.get("previous_manifest") == retry_wal["manifest"] and
            restored_disable.get("manifest", {}).get("schema") == 1 and
            re.fullmatch(r"[a-f0-9]{32}", failed_disable_id) and
            failed_disable_id != retry_id and
            set(restored_disable["detail"]["changed_fields"]) == expected_fields and
            CONFIG.read_bytes() == disable_base and
            config_identity(CONFIG.lstat()) == disable_meta and
            _release_hash(ACTIVE, 0) == disable_old_release and
            completed_history_snapshot() == disable_history and
            set(p.name for p in EPOCHS.iterdir()) == disable_epochs and
            {name: ((PRODUCERS / name).stat().st_ino, (PRODUCERS / name).read_bytes())
             for name in disable_idle} == disable_idle and
            not g04_runtime.owned_rules() and foreign_rules() == foreign_before and
            php_path.read_bytes() == php_original,
            "S13_NATIVE_RETIRED_AUTO_DISABLE_ROLLBACK_REFUSED:rc=" +
            str(failed_disable.returncode) + ":phase=" +
            str(restored_disable.get("phase")))
    check_process(False)
    stopped_receipts(retry_id, disable_learning, disable_debug)
    print(("S13_NATIVE_RETIRED_AUTO_ENABLE_ACTIVATED_RESTORE=PASS" if enable else
           "S13_NATIVE_RETIRED_AUTO_DISABLE_ACTIVATED_RESTORE=PASS"), flush=True)
    if restored_start:
        # Exact red/green user journey: the rejected changed Apply restored
        # the previous real STOPPED Auto. Public Start must now use that
        # owner, not the abandoned disabled List successor.
        service_action("start")
        started_id, started_pid = committed_id(), check_process(True)
        started_wal = json.loads(JOURNAL.read_bytes())
        require(started_pid is not None and
                started_pid != retry_pid and
                started_id not in (retry_id, failed_disable_id, *excluded_ids) and
                started_wal["previous"] == retry_wal["detail"] and
                started_wal["previous_manifest"] == retry_wal["manifest"] and
                started_wal["manifest"]["schema"] == 2 and
                started_wal["detail"]["base"] == started_wal["detail"]["candidate"] ==
                    retry_wal["detail"]["candidate"] and
                started_wal["detail"]["changed_fields"] == [] and
                CONFIG.read_bytes() == disable_base and
                config_identity(CONFIG.lstat()) == disable_meta and
                completed_history_snapshot() == disable_history and
                set(p.name for p in EPOCHS.iterdir()) == disable_epochs | {started_id} and
                bool(g04_runtime.owned_rules()) and foreign_rules() == foreign_before,
                "S13_NATIVE_RESTORED_CHANGED_AUTO_START_WRONG_OWNER")
        schema3_receipts(started_id, started_pid)
        print("S13_NATIVE_RESTORED_CHANGED_AUTO_START=PASS", flush=True)
        return started_id
    if post_save:
        # Private complementary qualification: after the original pre-save
        # rollback, interrupt the retry AFTER Config save/readback. The
        # outer FD9 must adopt the candidate but never report Apply success.
        saved_overlay = render_stopped_retired_saved_exit(php_original)
        _install_disposable_retirement_overlay(php_path, saved_overlay, php_original)
        try:
            require(command("/usr/local/bin/php", "-l", str(php_path), timeout=20).returncode == 0,
                    "S13_RETIRED_SAVED_OVERLAY_LINT_REFUSED")
            disable_reply = subprocess.run(
                [str(SERVICE), "shared-apply-run", "strategies",
                 envelope(delta, saved)],
                env=owner_service_environment(), capture_output=True, text=True,
                timeout=420, check=False)
        finally:
            _install_disposable_retirement_overlay(php_path, php_original, saved_overlay)
        disable_wal = json.loads(JOURNAL.read_bytes())
        saved_disable_bytes = CONFIG.read_bytes()
        saved_disable_meta = config_identity(CONFIG.lstat())
        require(disable_reply.returncode != 0 and
                any(re.fullmatch(
                    r"S13_STOPPED_APPLY_REFUSAL=S13_STOPPED_(?:ACTIVATED_[A-Z0-9]+|HANDOFF_OUTCOME_UNCERTAIN_ACTIVATED)",
                    line) for line in disable_reply.stderr.splitlines()) and
                not any(line.startswith(("apply-decision=", "applied-id="))
                        for line in disable_reply.stdout.splitlines()) and
                disable_wal.get("phase") == "committed" and
                "stopped_predecessor" not in disable_wal and
                saved_disable_bytes != disable_base and
                php_path.read_bytes() == php_original,
                "S13_NATIVE_RETIRED_AUTO_DISABLE_SAVED_RECOVERY_REFUSED:rc=" +
                str(disable_reply.returncode) + ":phase=" +
                str(disable_wal.get("phase")))
        disable_id = committed_id()
        from shared_apply_seal import verify_seal as verify_disable_seal, WORK as disable_work
        disable_seal = verify_disable_seal(disable_work / disable_id, owner=0)
        saved_model = ET.fromstring(saved_disable_bytes).find("./OPNsense/Zapret")
        require(_release_hash(ACTIVE, 0) == disable_seal["sha256"]["release"] and
                disable_id not in (retry_id, failed_disable_id, *excluded_ids) and
                disable_wal["previous"] == retry_wal["detail"] and
                disable_wal["previous_manifest"] == retry_wal["manifest"] and
                disable_wal["manifest"]["schema"] == 1 and
                disable_wal["detail"]["base"] == retry_wal["detail"]["candidate"] and
                disable_wal["detail"]["candidate"] != disable_wal["detail"]["base"] and
                set(disable_wal["detail"]["changed_fields"]) == expected_fields and
                saved_model is not None and saved_model.findtext("general/enabled") == ("1" if enable else "0") and
                saved_model.findtext("hostlist/mode") == "list" and
                "found" not in disable_wal and not (ACTIVE / "auto-detect-generation.json").exists() and
                set(p.name for p in EPOCHS.iterdir()) == disable_epochs and
                completed_history_snapshot() == disable_history and
                {name: ((PRODUCERS / name).stat().st_ino, (PRODUCERS / name).read_bytes())
                 for name in disable_idle} == disable_idle and
                bool(g04_runtime.owned_rules()) is enable and foreign_rules() == foreign_before,
                "S13_NATIVE_RETIRED_AUTO_DISABLE_OUTCOME")
        recovered_pid = check_process(enable)
        if enable:
            require(recovered_pid is not None and recovered_pid != retry_pid,
                    "S13_RETIRED_ENABLE_SAVED_NEW_PROCESS_REQUIRED")
        recovered_rules = g04_runtime.owned_rules()
        stopped_receipts(retry_id, disable_learning, disable_debug)
        require(CONFIG.read_bytes() == saved_disable_bytes and
                config_identity(CONFIG.lstat()) == saved_disable_meta and
                json.loads(JOURNAL.read_bytes()) == disable_wal,
                "S13_NATIVE_RETIRED_AUTO_DISABLE_SAVED_READBACK_DRIFT")
        print(("S13_NATIVE_RETIRED_AUTO_ENABLE_POST_SAVE_COMMIT=PASS" if enable else
               "S13_NATIVE_RETIRED_AUTO_DISABLE_POST_SAVE_COMMIT=PASS"), flush=True)
        # Re-submit the same public request against the adopted List owner.
        # Recovery adopted the candidate: this must not perform a second
        # Config save, generate an owner, or launch a process.
        committed_wal_bytes = JOURNAL.read_bytes()
        committed_wal_meta = config_identity(JOURNAL.lstat())
        repeated_disable = subprocess.run(
            [str(SERVICE), "shared-apply-run", "strategies",
             envelope(delta, saved)],
            env=owner_service_environment(), capture_output=True, text=True,
            timeout=420, check=False)
        require(repeated_disable.returncode == 0 and
                repeated_disable.stdout.splitlines() ==
                ["apply-decision=" + ("NO_CHANGE" if enable else "SAVE_ONLY"), "applied-id=" + disable_id],
                "S13_NATIVE_RETIRED_AUTO_DISABLE_SAVED_RETRY_REFUSED:rc=" +
                str(repeated_disable.returncode))
        require(check_process(enable) == recovered_pid,
                "S13_RETIRED_SAVED_RETRY_PROCESS_CHANGED")
        require(CONFIG.read_bytes() == saved_disable_bytes and
                config_identity(CONFIG.lstat()) == saved_disable_meta and
                JOURNAL.read_bytes() == committed_wal_bytes and
                config_identity(JOURNAL.lstat()) == committed_wal_meta and
                _release_hash(ACTIVE, 0) == disable_seal["sha256"]["release"] and
                completed_history_snapshot() == disable_history and
                set(p.name for p in EPOCHS.iterdir()) == disable_epochs and
                {name: ((PRODUCERS / name).stat().st_ino, (PRODUCERS / name).read_bytes())
                 for name in disable_idle} == disable_idle and
                g04_runtime.owned_rules() == recovered_rules and
                bool(recovered_rules) is enable and foreign_rules() == foreign_before,
                "S13_NATIVE_RETIRED_AUTO_DISABLE_SAVED_RETRY_MUTATED_OWNER")
        print(("S13_NATIVE_RETIRED_AUTO_ENABLE_POST_SAVE_RETRY=PASS" if enable else
               "S13_NATIVE_RETIRED_AUTO_DISABLE_POST_SAVE_RETRY=PASS"), flush=True)
        return disable_id
    disable_reply = subprocess.run(
        [str(SERVICE), "shared-apply-run", "strategies",
         envelope(delta, saved)],
        env=owner_service_environment(), capture_output=True, text=True,
        timeout=420, check=False)
    require(disable_reply.returncode == 0,
            "S13_NATIVE_RETIRED_AUTO_DISABLE_REFUSED:rc=" +
            str(disable_reply.returncode) + ":" + disable_reply.stderr[-500:])
    disable_id = committed_id()
    disable_wal = json.loads(JOURNAL.read_bytes())
    saved_model = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(disable_reply.stdout.splitlines() ==
            ["apply-decision=" + ("START" if enable else "SAVE_ONLY"), "applied-id=" + disable_id] and
            disable_id not in (retry_id, failed_disable_id, *excluded_ids) and
            disable_wal["previous"] == retry_wal["detail"] and
            disable_wal["previous_manifest"] == retry_wal["manifest"] and
            disable_wal["manifest"]["schema"] == 1 and
            disable_wal["detail"]["base"] == retry_wal["detail"]["candidate"] and
            disable_wal["detail"]["candidate"] != disable_wal["detail"]["base"] and
            set(disable_wal["detail"]["changed_fields"]) == expected_fields and
            saved_model is not None and saved_model.findtext("general/enabled") == ("1" if enable else "0") and
            saved_model.findtext("hostlist/mode") == "list" and
            "found" not in disable_wal and not (ACTIVE / "auto-detect-generation.json").exists() and
            set(p.name for p in EPOCHS.iterdir()) == disable_epochs and
            completed_history_snapshot() == disable_history and
            {name: ((PRODUCERS / name).stat().st_ino, (PRODUCERS / name).read_bytes())
             for name in disable_idle} == disable_idle and
            bool(g04_runtime.owned_rules()) is enable and foreign_rules() == foreign_before,
            "S13_NATIVE_RETIRED_AUTO_DISABLE_OUTCOME")
    if enable:
        pid = check_process(True)
        require(pid is not None and pid != retry_pid, "S13_RETIRED_ENABLE_NEW_PROCESS_REQUIRED")
        from shared_apply_seal import verify_seal as verify_enable_seal, WORK as enable_work
        require(_release_hash(ACTIVE, 0) ==
                verify_enable_seal(enable_work / disable_id, owner=0)["sha256"]["release"],
                "S13_RETIRED_ENABLE_RELEASE_REQUIRED")
        print("S13_NATIVE_RETIRED_AUTO_ENABLE_START=PASS", flush=True)
    else:
        check_process(False)
        stopped_receipts(retry_id, disable_learning, disable_debug)
        print("S13_NATIVE_RETIRED_AUTO_DISABLE_SAVE_ONLY=PASS", flush=True)
    return disable_id


def execute(*, crash: bool = False, start_preflight: bool = False,
            start_physical: bool = False, stopped_p2c: bool = False,
            stopped_list: bool = False, first_on: bool = False,
            reusable_auto: bool = False, auto_no_change: bool = False,
            reusable_list: bool = False, retired_disable: bool = False,
            retired_enable: bool = False, retired_enable_saved: bool = False,
            retired_auto_change: bool = False, retired_auto_change_recovery: bool = False,
            running_auto_change: bool = False, running_auto_diagnostic: bool = False,
            running_auto_reusable: bool = False, running_auto_recovery_fault: bool = False,
            running_auto_recovery_late: bool = False, running_auto_recovery_retry: bool = False,
            running_auto_recovery_reboot: bool = False, reusable_remove: bool = False,
            remove_recovery: bool = False, remove_http: bool = False,
            wan_only: bool = False, known_only: bool = False, wan_change_only: bool = False) -> dict:
    require(not wan_change_only or wan_only, "S14_WAN_RELOAD_MODE_CONFLICT")
    require(not known_only or not any((crash, start_preflight, start_physical, stopped_p2c,
            stopped_list, first_on, reusable_auto, auto_no_change, reusable_list, retired_disable,
            retired_enable, retired_enable_saved, retired_auto_change, retired_auto_change_recovery,
            running_auto_change, running_auto_diagnostic, running_auto_reusable, running_auto_recovery_fault,
            running_auto_recovery_late, running_auto_recovery_retry, running_auto_recovery_reboot,
            reusable_remove, remove_recovery, remove_http, wan_only)), "S14_KNOWN_RELOAD_MODE_CONFLICT")
    require(not wan_only or not any((crash, start_preflight, start_physical, stopped_p2c,
            stopped_list, first_on, reusable_auto, auto_no_change, reusable_list, retired_disable,
            retired_enable, retired_enable_saved, retired_auto_change, retired_auto_change_recovery,
            running_auto_change, running_auto_diagnostic, running_auto_reusable, running_auto_recovery_fault,
            running_auto_recovery_late, running_auto_recovery_retry, running_auto_recovery_reboot,
            reusable_remove, remove_recovery, remove_http)), "S14_WAN_RELOAD_MODE_CONFLICT")
    if wan_only:
        require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
                "S14_WAN_RELOAD_REUSABLE_GUEST_FORBIDDEN")
    require(sum((reusable_remove, remove_recovery, remove_http)) <= 1, "NCE_REMOVE_MODE_CONFLICT")
    remove_mode = os.environ.get("ZAPRET2_S13_REMOVE_MODE","list")
    require(remove_mode in ("list","auto") and (not remove_http or remove_mode == "auto"),
            "S13_REMOVE_MODE_INVALID")
    remove_auto = (remove_recovery or remove_http) and remove_mode == "auto"
    if remove_http:
        require(os.environ.get("ZAPRET2_STAGE5_AUTHENTICATED_EXTRA_REMOVE") == "1" and
                os.environ.get("ZAPRET2_S13_REMOVE_DISPOSABLE_FAULT") != "1" and
                not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
                "S13_REMOVE_HTTP_DISPOSABLE_REQUIRED")
    if remove_recovery:
        require(os.environ.get("ZAPRET2_S13_REMOVE_DISPOSABLE_FAULT") == "1" and
                not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
                "S13_REMOVE_FAULT_DISPOSABLE_REQUIRED")
    require(not (reusable_remove or remove_recovery or remove_http) or not any((crash, start_preflight, start_physical, stopped_p2c,
            stopped_list, first_on, reusable_auto, auto_no_change, reusable_list, retired_disable,
            retired_enable, retired_enable_saved, retired_auto_change, retired_auto_change_recovery,
            running_auto_change, running_auto_diagnostic, running_auto_reusable, running_auto_recovery_fault,
            running_auto_recovery_late, running_auto_recovery_retry, running_auto_recovery_reboot)),
            "NCE_REUSABLE_REMOVE_MODE_CONFLICT")
    require((not (running_auto_diagnostic or running_auto_reusable or running_auto_recovery_fault)
             or running_auto_change) and
            sum((running_auto_diagnostic, running_auto_reusable, running_auto_recovery_fault)) <= 1 and
            (not (running_auto_recovery_late or running_auto_recovery_retry or running_auto_recovery_reboot) or running_auto_recovery_fault) and
            sum((running_auto_recovery_late, running_auto_recovery_retry, running_auto_recovery_reboot)) <= 1,
            "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT")
    require(not running_auto_change or not any((crash, start_preflight, start_physical,
                stopped_p2c, stopped_list, first_on, reusable_auto, auto_no_change,
                reusable_list, retired_disable, retired_enable, retired_enable_saved,
                retired_auto_change, retired_auto_change_recovery)),
            "S13_RUNNING_CHANGED_AUTO_MODE_CONFLICT")
    require(sum((retired_disable, retired_enable, retired_auto_change)) <= 1 and
            (not retired_enable_saved or retired_enable) and
            (not retired_auto_change_recovery or retired_auto_change), "S13_RETIRED_MODE_CONFLICT")
    require(not (reusable_auto or auto_no_change or reusable_list) or
            (sum((reusable_auto, auto_no_change, reusable_list)) == 1 and
             not any((crash, start_preflight, start_physical,
                      stopped_p2c, stopped_list, first_on, retired_disable, retired_enable, retired_auto_change))),
            "NCE_REUSABLE_MODE_CONFLICT")
    head = (reusable_auto_context("s14-known-reload-check") if known_only else
            reusable_auto_context("s13-list-remove") if reusable_remove else
            reusable_auto_context("s13-auto-running-diagnostic") if running_auto_diagnostic else
            reusable_auto_context("s13-auto-running-change") if running_auto_reusable else
            reusable_auto_context("s13-list-lifecycle") if reusable_list else
            reusable_auto_context("s13-auto-no-change") if auto_no_change else
            reusable_auto_context() if reusable_auto else native_root())
    if running_auto_recovery_reboot:
        require(os.environ.get("ZAPRET2_S13_AUTO_REAL_REBOOT") == "1",
                "S13_REBOOT_EXPLICIT_DISPOSABLE_OPT_IN_REQUIRED")
    if running_auto_recovery_fault:
        require(not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
                "S13_RUNNING_AUTO_FAULT_REUSABLE_GUEST_FORBIDDEN")
    g04 = module("stage2-opnsense-g04-native-config.py")
    # The SAME official-Mk physical archive, pkg installation and real
    # upstream v1.0.7 as ordinary G04/G07. No direct Config XML editing.
    g04.verify_native_pkg_and_first_config()
    require(not ENGINE.exists() and not JOURNAL.exists() and
            not PID.exists(), "CANARY_NOT_COLD_INSTALLED_NATIVE")
    # A native plugin .pkg intentionally does NOT bundle upstream dvtws2.
    # Reuse the already-accepted G04 genuine configctl setup/release witness,
    # without invoking its later ordinary GUI Apply or modifying Config.
    config_before_upstream = CONFIG.read_bytes()
    g04_runtime = module("stage2-opnsense-g04-native-runtime.py")
    # Same verified public tag used by the existing protected fixture;
    # actual installed G03 still clones, checks the tag and builds dvtws2.
    cache = module("stage5-native-protected-update.py")
    cache.seed_qualified_stable_tag_for_disposable_guest(
        module("stage2-opnsense-g03-first-install.py"), schema3_canary=True)
    try:
        engine_sha = g04_runtime.setup_upstream()
    except Exception as exc:
        # Never retry, skip or substitute the original G03 install owner.
        # A native setup failure must expose its actual bounded log/state,
        # not a misleading schema3 Apply failure or silent background task.
        g03 = module("stage2-opnsense-g03-first-install.py")
        g03.bounded_disposable_failure_evidence()
        raise Refused(
            "CANARY_ORIGINAL_G03_SETUP_FAILED:" +
            type(exc).__name__ + ":" + str(exc)[:200]) from exc
    require(ENGINE.is_file() and not ENGINE.is_symlink() and
            hashlib.sha256(ENGINE.read_bytes()).hexdigest() == engine_sha and
            CONFIG.read_bytes() == config_before_upstream and
            not JOURNAL.exists() and not PID.exists(),
            "CANARY_UPSTREAM_SETUP_CHANGED_ORIGINAL_COLD_OWNER")
    before = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(before is not None and
            before.findtext("general/enabled") == "0" and
            (before.findtext("general/waninterface") or "") == "" and
            before.findtext("hostlist/mode") == "list" and
            "<HOSTLIST:youtube>" in (before.findtext("strategy/trafficargs") or ""),
            "CANARY_DEFAULT_LIST_LEARNABLE_PROFILE_MISSING")
    baseline_code = (
        "require_once('script/load_phalcon.php');"
        "$m=new \\OPNsense\\Zapret\\Zapret();"
        "$n=$m->getNodes();"
        "echo json_encode($n['hostlist']['telegramips']??null, JSON_THROW_ON_ERROR);"
    )
    baseline = command("/usr/local/bin/php", "-r", baseline_code, timeout=30)
    require(baseline.returncode == 0, "CANARY_NATIVE_PHP_MODEL_UNREADABLE")
    saved = json.loads(baseline.stdout)
    require(isinstance(saved, str), "CANARY_IPSET_GUI_BASELINE_INVALID")
    if remove_recovery and not remove_auto:
        return stopped_list_matrix(head, saved, remove_recovery=True)
    if reusable_remove:
        return stopped_list_matrix(head, saved, reusable=True, remove_trial=True)
    if known_only:
        return stopped_list_matrix(head, saved, reusable=True, known_only=True)
    if reusable_list:
        return stopped_list_matrix(head, saved, reusable=True)
    if wan_only:
        return stopped_list_matrix(head, saved, wan_only=True, wan_change_only=wan_change_only)
    if stopped_list or first_on:
        return stopped_list_matrix(head, saved, first_on=first_on)
    if start_physical or auto_no_change or retired_disable or retired_enable or retired_auto_change or running_auto_change:
        # The installed backend is not on the canary script's import path.
        # Resolve the original read-only seal helper before starting the
        # expensive physical lifecycle, just as stopped_list_matrix does.
        installed_backend = SERVICE.parent / "backend"
        sys.path.insert(0, str(installed_backend))
        import shared_apply_seal as native_seal
        require(Path(native_seal.__file__).resolve() ==
                (installed_backend / "shared_apply_seal.py").resolve(),
                "CANARY_INSTALLED_SEAL_IMPORT_SCOPE")
        _release_hash = native_seal._release_hash
    if remove_auto:
        sys.path.insert(0,str(SERVICE.parent/"backend"))
        foreign_config = reusable_config_projection()
        require(before.findtext("general/autorestart","off") == "off",
                "S13_REMOVE_AUTO_SCHEDULER_NOT_OFF")
    if reusable_auto or running_auto_diagnostic or running_auto_reusable:
        # First clean Config must have the default scheduler Off. A diagnostic
        # deliberately enables daily only via the real subsequent first Apply.
        require(before.findtext("general/autorestart", "off") == "off",
                "NCE_AUTO_SCHEDULER_NOT_OFF")
        foreign_config = reusable_config_projection()
        initial_owned, nce_foreign_rules = reusable_firewall_image()
        require(not initial_owned and not g04_runtime.owned_rules(),
                "NCE_AUTO_INITIAL_IPFW_REFUSED")
    initial_fields = {"general": {"waninterface": "lo0", "enabled": "1"},
                      "hostlist": {"mode": "auto"}}
    if start_physical or auto_no_change or retired_disable or retired_enable:
        # Match the real push job preference for NO_CHANGE and retired-disable.
        # The installed push job executes --native-start-physical, not
        # --native. Enable the actual scheduler through this genuine first
        # Strategies Apply; never fake its PHP preference or drift the bound
        # Config after its immutable root was committed.
        initial_fields["general"]["autorestart"] = "daily"
    if retired_auto_change or running_auto_change:
        initial_fields["general"]["autorestart"] = "daily"
    request = envelope(initial_fields, saved)
    run = subprocess.run(
        [str(SERVICE), "shared-apply-run", "strategies", request],
        env=owner_service_environment(), capture_output=True, text=True,
        timeout=420, check=False)
    if run.returncode != 0 and JOURNAL.is_file() and not JOURNAL.is_symlink():
        try:
            wal = json.loads(JOURNAL.read_bytes()) if JOURNAL.stat().st_size <= 8192 else {}
            phase = wal.get("phase")
        except (OSError, ValueError, AttributeError):
            phase = None
        if phase not in ("prepared", "activating", "activated", "epoch-finalizing", "committed"):
            phase = "unknown"
        print("S11_FIRST_AUTO_WAL=" + phase, flush=True)
    require(run.returncode == 0 and
            re.search(r"(?m)^applied-id=[0-9a-f]{32}$", run.stdout),
            "CANARY_REAL_SHARED_APPLY_REFUSED:rc=" +
            str(run.returncode) + ":" + (run.stdout + run.stderr)[-700:])
    ident = committed_id()
    first_pid = check_process(True)
    require(first_pid is not None, "CANARY_START_PID_MISSING")
    learning, debug_inode = schema3_receipts(ident, first_pid)
    print("S11_NATIVE_FIRST_BOUND_AUTO_NO_REGRESSION=PASS", flush=True)
    if stopped_p2c:
        # Separate C3 witness: real installed engine / original Stop / PHP FD4.
        # No test override of P2c or product writer. The native-N event is
        # explicitly a disposable physical append, not a traffic claim.
        p2c = module("test-tz6v5-s13-c3-real-stopped-owner-native.py")
        p2c.prove_real_stopped_owner(
            generation=ident, engine_pid=first_pid, learning=learning,
            debug_inode=debug_inode, canary=sys.modules[__name__],
            runtime=g04_runtime)
        return {
            "status": "PASS_S13_C3_REAL_STOPPED_P2C_NATIVE_SOURCE_INJECTION",
            "source_sha": head, "original_bound_generation": ident,
            "original_stop_only": True, "test_injected_native_event": True,
            "real_network_discovery": False, "actual_power_reboot": False,
        }
    saved_root = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(saved_root is not None and
            saved_root.findtext("general/enabled") == "1" and
            saved_root.findtext("general/waninterface") == "lo0" and
            saved_root.findtext("hostlist/mode") == "auto" and
            (not (start_physical or auto_no_change or retired_disable or retired_enable) or saved_root.findtext("general/autorestart") == "daily"),
            "CANARY_SCHEMA3_NATIVE_CONFIG_NOT_COMMITTED")

    if remove_auto:
        prior = json.loads(JOURNAL.read_bytes())
        before_rules = stopped_list_kernel_census()
        previous = native_list_remove_trial("auto",prior,recovery=remove_recovery,
                                            public_http=remove_http)
        final_id = previous["detail"]["id"]
        final_pid = check_process(True)
        final_learning, final_debug = schema3_receipts(final_id,final_pid)
        config_image = CONFIG.read_bytes(),config_identity(CONFIG.lstat())
        wal = JOURNAL.read_bytes()
        service_action("stop")
        stopped_receipts(final_id,final_learning,final_debug)
        require(check_process(False) is None and JOURNAL.read_bytes() == wal and
                (CONFIG.read_bytes(),config_identity(CONFIG.lstat())) == config_image and
                reusable_config_projection() == foreign_config and
                stopped_list_kernel_census() == ([],before_rules[1]),
                "S13_REMOVE_RECOVERY_FINAL_STOP_DRIFT")
        if remove_http:
            print("S13_NATIVE_REMOVE_HTTP_FINAL_STOPPED=PASS",flush=True)
            return {"status":"PASS_S13_NATIVE_AUTO_PUBLIC_HTTP_REMOVE","source_sha":head,
                    "generation":final_id,"target_mode":"auto","authenticated_https":True,
                    "correlated_operation":True,"terminal_stopped":True,
                    "saved_config_preserved":True,"foreign_config_preserved":True,
                    "foreign_ipfw_preserved":True,"controlled_process_interruptions":False,
                    "actual_power_reboot":False}
        print("S13_NATIVE_REMOVE_RECOVERY_FINAL_STOPPED=PASS",flush=True)
        return {"status":"PASS_S13_NATIVE_REMOVE_INTERRUPTION_RECOVERY","source_sha":head,
                "generation":final_id,"precommit_original_inode":True,
                "postcommit_forward_only":True,"terminal_stopped":True,
                "saved_config_preserved":True,"foreign_config_preserved":True,
                "foreign_ipfw_preserved":True,"actual_power_reboot":False,
                "controlled_process_interruptions":True,"target_mode":"auto",
                "postcommit_stopped_successor":True}
    if retired_disable or retired_enable or retired_auto_change:
        # Focus only on the requested retired transition. Create an
        # actual linked Auto owner first, as in the full native journey.
        # NO_CHANGE is separately required and is not claimed by this mode.
        before = CONFIG.read_bytes(), config_identity(CONFIG.lstat())
        old = json.loads(JOURNAL.read_bytes())
        foreign = foreign_rules()
        service_action("stop")
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)
        service_action("start")
        linked_id, linked_pid = committed_id(), check_process(True)
        linked = json.loads(JOURNAL.read_bytes())
        require(linked_id != ident and linked_pid is not None and
                linked_pid != first_pid and linked["previous"] == old["detail"] and
                linked["previous_manifest"] == old["manifest"] and
                linked["detail"]["base"] == linked["detail"]["candidate"] ==
                    old["detail"]["candidate"] and
                not linked["detail"]["changed_fields"] and
                (CONFIG.read_bytes(), config_identity(CONFIG.lstat())) == before and
                foreign_rules() == foreign,
                "S13_RETIRED_DISABLE_FOCUSED_LINKED_PREDECESSOR")
        if retired_auto_change:
            changed_id = retired_changed_auto_journey(
                saved, linked_id, linked_pid, linked, foreign, g04_runtime, _release_hash,
                recovery=retired_auto_change_recovery)
            return {"status": ("PASS_S13_NATIVE_STOPPED_CHANGED_AUTO_RECOVERY"
                               if retired_auto_change_recovery else "PASS_S13_NATIVE_STOPPED_CHANGED_AUTO_START"),
                    "source_sha": head, "generation": changed_id,
                    "previous_generation": linked_id, "focused_only": True}
        disable_id = retired_disable_journey(
            saved, linked_id, linked_pid, linked, foreign,
            g04_runtime, _release_hash, (ident,),
            restored_start=not retired_enable, enable=retired_enable,
            post_save=retired_enable_saved)
        if retired_enable:
            return {"status": ("PASS_S13_NATIVE_RETIRED_AUTO_ENABLE_POST_SAVE"
                               if retired_enable_saved else
                               "PASS_S13_NATIVE_RETIRED_AUTO_ENABLE_START"),
                    "source_sha": head, "generation": disable_id,
                    "previous_generation": linked_id,
                    "retired_auto_enable_activated_restore": True,
                    "retired_auto_enable_start": not retired_enable_saved,
                    "retired_auto_enable_post_save_commit": retired_enable_saved,
                    "retired_auto_enable_post_save_retry": retired_enable_saved,
                    "focused_only": True}
        return {"status": "PASS_S13_NATIVE_RESTORED_CHANGED_AUTO_START",
                "source_sha": head, "generation": disable_id,
                "previous_generation": linked_id,
                "retired_auto_disable_activated_restore": True,
                "restored_changed_auto_start": True,
                "focused_only": True}

    if running_auto_change:
        return running_changed_auto_journey(saved, ident, first_pid, learning, debug_inode,
            g04_runtime, _release_hash, diagnostic_context=(
                (foreign_config, nce_foreign_rules) if running_auto_diagnostic else None),
            reusable_context=((foreign_config, nce_foreign_rules) if running_auto_reusable else None),
            recovery_fault=running_auto_recovery_fault, recovery_late=running_auto_recovery_late,
            recovery_retry=running_auto_recovery_retry, recovery_reboot=running_auto_recovery_reboot)

    if not crash:
        nc_after = verify_auto_no_change(ident, first_pid, saved)

    if auto_no_change:
        # Preserve the original daily-preference NO_CHANGE and Stop oracle.
        # Then create one genuine linked STOPPED Auto predecessor and change
        # daily to off, repeat that exact Apply and finish STOPPED on ZFS.
        # No PHP overlays, foreign interface fixtures, forced process or reboot.
        before_stop = stopped_list_kernel_census()
        require(before_stop is not None and bool(before_stop[0]),
                "S13_TNAS_AUTO_NO_CHANGE_KERNEL_UNAVAILABLE")
        service_action("stop")
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)
        after_stop = stopped_list_kernel_census()
        meta = CONFIG.stat()
        require(committed_id() == ident and
                (CONFIG.read_bytes(), meta.st_dev, meta.st_ino, meta.st_size,
                 meta.st_mtime_ns, meta.st_ctime_ns) == nc_after[0][0] and
                after_stop is not None and not after_stop[0] and
                after_stop[1] == before_stop[1],
                "S13_TNAS_AUTO_NO_CHANGE_STOP_PREIMAGE_CHANGED")
        prior_wal = json.loads(JOURNAL.read_bytes())
        prior_foreign = foreign_rules()
        prior_foreign_config = reusable_config_projection()
        service_action("start")
        linked_id, linked_pid = committed_id(), check_process(True)
        linked = json.loads(JOURNAL.read_bytes())
        require(linked_id != ident and linked_pid is not None and
                linked_pid != first_pid and linked["previous"] == prior_wal["detail"] and
                linked["previous_manifest"] == prior_wal["manifest"] and
                linked["detail"]["base"] == linked["detail"]["candidate"] ==
                    prior_wal["detail"]["candidate"] and not linked["detail"]["changed_fields"] and
                CONFIG.read_bytes() == nc_after[0][0][0] and
                foreign_rules() == prior_foreign and
                reusable_config_projection() == prior_foreign_config,
                "S13_CHANGED_AUTO_ZFS_LINKED_PREDECESSOR")
        changed_id = retired_changed_auto_journey(
            saved, linked_id, linked_pid, linked, prior_foreign, g04_runtime, _release_hash,
            verify_retry=True)
        require(changed_id not in (ident, linked_id) and
                reusable_config_projection() == prior_foreign_config and
                foreign_rules() == prior_foreign,
                "S13_CHANGED_AUTO_ZFS_FINAL_FOREIGN_DRIFT")
        print("S13_NATIVE_AUTO_NO_CHANGE_TERMINAL_STOPPED=PASS", flush=True)
        return {"status": "PASS_S13_NATIVE_AUTO_NO_CHANGE",
                "source_sha": head, "generation": ident, "changed_generation": changed_id,
                "same_running_owner": True, "exact_no_change_witness": True,
                "changed_successor_no_change": True,
                "terminal_stopped": True, "foreign_ipfw_preserved": True,
                "no_fault_overlay": True, "actual_reboot": False}

    if reusable_auto:
        require(run.stdout.splitlines().count("applied-id=" + ident) == 1
                and saved_root.findtext("general/autorestart", "off") == "off"
                and reusable_config_projection() == foreign_config,
                "NCE_AUTO_FIRST_APPLY_RECEIPT_OR_CONFIG_DRIFT")
        return ordinary_auto_lifecycle(head, ident, first_pid, learning, debug_inode,
                                       saved, g04_runtime, foreign_config, nce_foreign_rules)

    if start_physical:
        # The actual push native job comes here before its proven S11/S12
        # physical suite. A second native VM/workflow or a test-only PHP
        # scheduler override is not needed. All test actions are the normal
        # original installed service under its original FD9.
        def scheduled_tick(interval: str) -> subprocess.CompletedProcess:
            require(interval in ("daily", "hourly"), "S13_NATIVE_INTERVAL_UNTRUSTED")
            return subprocess.run([str(SERVICE), "auto-restart-tick", interval],
                                  env=owner_service_environment(),
                                  capture_output=True, text=True,
                                  timeout=420, check=False)

        original_daily_config = CONFIG.read_bytes()
        original_daily_wal = JOURNAL.read_bytes()
        original_daily_rules = g04_runtime.owned_rules()
        not_due = scheduled_tick("hourly")
        require(not_due.returncode == 0 and
                not_due.stdout.splitlines() == ["auto-restart=not-due"] and
                CONFIG.read_bytes() == original_daily_config and
                JOURNAL.read_bytes() == original_daily_wal and
                check_process(True) == first_pid and
                g04_runtime.owned_rules() == original_daily_rules,
                "S13_NATIVE_AUTO_RESTART_NOT_DUE_CHANGED_OWNER")
        print("S13_NATIVE_AUTO_RESTART_NOT_DUE_NOOP=PASS", flush=True)

        due_old_id, due_old_pid = ident, first_pid
        due_old_learning, due_old_debug = learning, debug_inode
        due = scheduled_tick("daily")
        new_id = committed_id()
        try:
            new_pid = check_process(True)
        except Refused:
            allowed = {"native-common-stopped=", "native-common-boot=",
                       "auto-restart=completed"}
            markers = due.stdout.splitlines()
            print("S13_NATIVE_DUE_TICK_STATUS_DIAGNOSTIC=" + json.dumps({
                "tick_rc": due.returncode,
                "tick_stderr_empty": due.stderr == "",
                "tick_expected_marker_count": sum(
                    item == "auto-restart=completed" or
                    any(item.startswith(prefix) for prefix in allowed if prefix.endswith("="))
                    for item in markers),
                "tick_completed_marker": markers[-1:] == ["auto-restart=completed"],
                "tick_line_count": len(markers),
            }, sort_keys=True), flush=True)
            raise
        due_lines = due.stdout.splitlines()
        require(due.returncode == 0 and new_pid is not None and
                new_id != due_old_id and new_pid != due_old_pid and
                due_lines.count("native-common-stopped=" + due_old_id) == 1 and
                due_lines.count("native-common-boot=" + new_id) == 1 and
                due_lines.count("auto-restart=completed") == 1 and
                due_lines[-1:] == ["auto-restart=completed"] and
                CONFIG.read_bytes() == original_daily_config and
                g04_runtime.owned_rules() == original_daily_rules,
                "S13_NATIVE_AUTO_RESTART_BOUND_RESTART_REFUSED:rc=" +
                str(due.returncode) + ":" + due.stderr[-500:])
        stopped_receipts(due_old_id, due_old_learning, due_old_debug)
        ident, first_pid = new_id, new_pid
        learning, debug_inode = schema3_receipts(ident, first_pid)
        print("S13_NATIVE_AUTO_RESTART_BOUND_RESTART=PASS", flush=True)

        service_action("stop")
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)
        stopped_id = ident
        stopped_wal = JOURNAL.read_bytes()
        stopped_due = scheduled_tick("daily")
        require(stopped_due.returncode == 0 and
                stopped_due.stdout.splitlines() == ["auto-restart=stopped"] and
                JOURNAL.read_bytes() == stopped_wal and
                CONFIG.read_bytes() == original_daily_config and
                not g04_runtime.owned_rules() and check_process(False) is None,
                "S13_NATIVE_AUTO_RESTART_STOPPED_AUTOSTARTED")
        print("S13_NATIVE_AUTO_RESTART_STOPPED_NOOP=PASS", flush=True)

        bound_lab = module("test-tz6v5-s13-bound-lab-native.py")
        # Separate owner-approved STOPPED contract: no automatic ordinary Start.
        # Any refusal aborts this native job before the explicit operator Start.
        bound_lab.verify_bound_stopped_lab(stopped_id)
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)
        bound_lab.verify_negative_stopped_lab(
            stopped_id, _install_disposable_retirement_overlay)
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)
        # Same guest, independently verified STOPPED preimage. Hold the
        # original FD9 while the disposable fixture binds real divert PCBs,
        # creates a harmless count rule and tests actual cleanup observer.
        # NEVER invoke a second Start/Stop or repair a failed observer.
        census = command(
            "/bin/sh", "-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s13-native-census",
            str(SERVICE.with_name("python_runtime.sh")),
            str(HERE / "test-tz6v5-s13-lab-cleanup-native.py"), "--native",
            timeout=120)
        expected_census = [
            "S13_NATIVE_LAB_CENSUS_FOREIGN_SOCKET_IGNORED=PASS",
            "S13_NATIVE_LAB_CENSUS_ALL_DIVERT_PORTS=PASS",
            "S13_NATIVE_LAB_CENSUS_UNBOUND_ALLOCATIONS=PASS",
            "S13_NATIVE_LAB_CENSUS_PRIVATE_PROCESS=PASS",
            "S13_NATIVE_LAB_CENSUS_PRIVATE_RULE=PASS",
            "S13_NATIVE_LAB_CLEANUP_GATE_REFUSAL=PASS",
            "S13_NATIVE_LAB_CENSUS_FULL=PASS",
        ]
        require(census.returncode == 0 and
                census.stdout.splitlines() == expected_census,
                "S13_NATIVE_LAB_CENSUS_REFUSED:rc=" +
                str(census.returncode) + ":" + census.stderr[-900:])
        for marker in expected_census:
            print(marker, flush=True)
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)

        service_action("start")
        ident, first_pid = committed_id(), check_process(True)
        require(first_pid is not None and ident != stopped_id and
                CONFIG.read_bytes() == original_daily_config and
                g04_runtime.owned_rules() == original_daily_rules,
                "S13_NATIVE_EXPLICIT_START_AFTER_STOPPED_REFUSED")
        learning, debug_inode = schema3_receipts(ident, first_pid)
        print("S13_NATIVE_OPERATOR_START_AFTER_SCHEDULED_STOPPED=PASS", flush=True)

        ident, first_pid, learning, debug_inode = verify_stopped_auto_apply(
            ident, learning, debug_inode, saved, g04_runtime, original_daily_rules)

    if crash:
        result = interrupted_original_retirement(
            ident, learning, debug_inode, CONFIG.read_bytes(), g04_runtime)
        return {"source_sha": head, **result}
    # S13: genuine bound RUNNING Lab before the private S11/S12 suite's
    # early return. Do not infer native Lab GO from a successful S12 receipt.
    if start_physical:
        prior_lab_id, prior_lab_pid = ident, first_pid
        prior_lab_learning, prior_lab_debug = learning, debug_inode
        ident, first_pid = bound_lab.verify_bound_running_lab(
            prior_lab_id, prior_lab_pid)
        stopped_receipts(prior_lab_id, prior_lab_learning, prior_lab_debug)
        learning, debug_inode = schema3_receipts(ident, first_pid)
        # Separate deliberate Stage90 refusal with a real stranded socket.
        # Existing disposable-only atomic overlay installer is reused for
        # a rendezvous, never for the original cleanup/Start/Stop gates.
        prior_lab_id, prior_lab_pid = ident, first_pid
        prior_lab_learning, prior_lab_debug = learning, debug_inode
        ident, first_pid = bound_lab.verify_negative_running_lab(
            prior_lab_id, prior_lab_pid, _install_disposable_retirement_overlay)
        stopped_receipts(prior_lab_id, prior_lab_learning, prior_lab_debug)
        learning, debug_inode = schema3_receipts(ident, first_pid)
        # C6: before/after Stop already accepted at 3a037eed.
        # Qualify the remaining post-Start pre-receipt boundary here.
        for boundary in ("after-start",):
            prior_lab_id, prior_lab_pid = ident, first_pid
            prior_lab_learning, prior_lab_debug = learning, debug_inode
            ident, first_pid = bound_lab.verify_crashed_running_lab(
                prior_lab_id, prior_lab_pid, _install_disposable_retirement_overlay,
                boundary=boundary)
            if boundary != "before-stop":
                stopped_receipts(prior_lab_id, prior_lab_learning, prior_lab_debug)
            learning, debug_inode = schema3_receipts(ident, first_pid)

    if start_preflight or start_physical:
        # Exercise operator Start independently of the linked Apply/Boot RED
        # canary. This scope proves the old owner only, not a fresh launch.
        journal_image = JOURNAL.read_bytes()
        config_image = CONFIG.read_bytes()
        installed_args = (ACTIVE / "dvtws.args").read_bytes()
        active_rules = g04_runtime.owned_rules()
        require(json.loads(journal_image).get("manifest", {}).get("schema") == 2,
                "S11_START_PREFLIGHT_BOUND_AUTO_REQUIRED")
        # Explicit force Start is now admitted for a verified bound Auto
        # owner. A healthy RUNNING owner MUST remain a no-op, not a Restart.
        kernel_before = command("/sbin/ipfw", "list", timeout=20)
        require(kernel_before.returncode == 0 and kernel_before.stdout.strip(),
                "S11_FIRST_FORCE_START_IPFW_CENSUS_FAILED")
        config_before = CONFIG.lstat()
        force = subprocess.run([str(SERVICE), "start", "--force"],
                               env=owner_service_environment(), capture_output=True,
                               text=True, timeout=90, check=False)
        kernel_after = command("/sbin/ipfw", "list", timeout=20)
        config_after = CONFIG.lstat()
        require(check_process(True) == first_pid and JOURNAL.read_bytes() == journal_image and
                CONFIG.read_bytes() == config_image and
                (config_after.st_dev, config_after.st_ino, config_after.st_mode,
                 config_after.st_uid, config_after.st_gid, config_after.st_nlink,
                 config_after.st_mtime_ns, config_after.st_ctime_ns) ==
                (config_before.st_dev, config_before.st_ino, config_before.st_mode,
                 config_before.st_uid, config_before.st_gid, config_before.st_nlink,
                 config_before.st_mtime_ns, config_before.st_ctime_ns) and
                (ACTIVE / "dvtws.args").read_bytes() == installed_args and
                kernel_after.returncode == 0 and kernel_after.stdout == kernel_before.stdout and
                g04_runtime.owned_rules() == active_rules and
                schema3_receipts(ident, first_pid) == (learning, debug_inode),
                "S11_FIRST_FORCE_START_MUTATED_OWNER")
        require(force.returncode == 0 and
                force.stdout.splitlines() == ["native-common-boot=" + ident],
                "S11_FIRST_FORCE_START_NOOP_REFUSED:rc=" + str(force.returncode) +
                ":" + (force.stdout + force.stderr)[-600:])
        print("S11_NATIVE_FIRST_FORCE_START_NOOP=PASS", flush=True)
        for arguments in ((), ("--configd-receipt",)):
            result = subprocess.run([str(SERVICE), "start", *arguments],
                                    env=owner_service_environment(), capture_output=True,
                                    text=True, timeout=180, check=False)
            expected = ("zapret-api-lifecycle-v1:start:running" if arguments == ("--configd-receipt",)
                        else "native-common-boot=" + ident)
            require(result.returncode == 0 and expected in result.stdout.splitlines(),
                    "S11_RUNNING_START_REFUSED:rc=" + str(result.returncode) + ":" + result.stderr[-400:])
            if arguments == ("--configd-receipt",):
                rows = result.stdout.splitlines()
                require(rows[-2:] == [
                    "zapret-api-lifecycle-before-v1:start:RUNNING",
                    "zapret-api-lifecycle-v1:start:running"] and
                    rows.count("zapret-api-lifecycle-before-v1:start:RUNNING") == 1,
                    "S11_NATIVE_FD9_BEFORE_RUNNING_START_UNVERIFIED")
            require(check_process(True) == first_pid and
                    JOURNAL.read_bytes() == journal_image and CONFIG.read_bytes() == config_image and
                    (ACTIVE / "dvtws.args").read_bytes() == installed_args and
                    g04_runtime.owned_rules() == active_rules,
                    "S11_RUNNING_START_CHANGED_OWNER")
        # The partial-stop gate must NOT claim the healthy RUNNING owner.
        continuation_running = command(
            "/bin/sh", "-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s12-continuation-running", str(SERVICE.with_name("python_runtime.sh")),
            str(SERVICE.parent / "backend/shared_apply_operation.py"), "native-gate",
            "common-bound-auto-stop-continuation", ident, timeout=90)
        require(continuation_running.returncode == 69 and
                not continuation_running.stdout.strip() and
                check_process(True) == first_pid and JOURNAL.read_bytes() == journal_image and
                CONFIG.read_bytes() == config_image and g04_runtime.owned_rules() == active_rules,
                "S12_NATIVE_CONTINUATION_ACCEPTED_RUNNING_OR_CHANGED_OWNER")
        print("S12_NATIVE_CONTINUATION_REFUSES_SUPERVISED_OWNER=PASS", flush=True)
        # Same real original service Stop under original FD9: before RUNNING,
        # terminal STOPPED. This is NOT a new Stop executor or restart test.
        stop_receipt = subprocess.run([str(SERVICE), "stop", "--configd-receipt"],
                                      env=owner_service_environment(), capture_output=True,
                                      text=True, timeout=180, check=False)
        require(stop_receipt.returncode == 0 and stop_receipt.stdout.splitlines()[-2:] == [
                    "zapret-api-lifecycle-before-v1:stop:RUNNING",
                    "zapret-api-lifecycle-v1:stop:stopped"],
                "S11_NATIVE_FD9_RUNNING_TO_STOPPED_UNVERIFIED:rc=" +
                str(stop_receipt.returncode) + ":" + stop_receipt.stderr[-400:])
        check_process(False)
        require(stop_receipt.stdout.splitlines().count(
                    "native-common-stop-continuation=qualified") == 1,
                "S12_NATIVE_POST_MONITOR_CONTINUATION_NOT_OBSERVED")
        print("S12_NATIVE_POST_MONITOR_CONTINUATION=PASS", flush=True)
        print("S11_NATIVE_ORIGINAL_FD9_BEFORE_AFTER_STATE=PASS", flush=True)
        stopped_receipts(ident, learning, debug_inode)
        stopped_rules = g04_runtime.owned_rules()
        stopped_journal = JOURNAL.read_bytes()
        stopped_start_projection(ident)
        candidate_id = stopped_saved_start_build_admission(ident, config_image)
        # Keep the existing private bind/rollback acceptance independent
        # of the NEW public Start tested below after force recovery.
        result = command("/bin/sh", "-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s11-stopped-preimage", str(SERVICE.with_name("python_runtime.sh")),
            str(SERVICE.parent / "backend/shared_apply_operation.py"), "native-gate",
            "common-bound-start", ident, "strategies", timeout=90)
        require(result.returncode == 0 and result.stdout.splitlines() == ["bound-start=stopped"],
                "S11_STOPPED_START_PREIMAGE_REFUSED:rc=" + str(result.returncode) + ":" + result.stderr[-400:])
        check_process(False)
        stopped_receipts(ident, learning, debug_inode)
        require(JOURNAL.read_bytes() == stopped_journal and CONFIG.read_bytes() == config_image and
                (ACTIVE / "dvtws.args").read_bytes() == installed_args and
                g04_runtime.owned_rules() == stopped_rules,
                "S11_STOPPED_START_PREFLIGHT_CHANGED_OWNER")
        # /conf/config.xml is the original native Config, NOT an
        # exclusively private (0600) detached PHP candidate. Check it
        # independently without downgrading its root/inode/write safety.
        config_stat = CONFIG.lstat()
        print("S11_NATIVE_CANONICAL_CONFIG_METADATA=" + json.dumps({
            "file_type": ("regular" if stat.S_ISREG(config_stat.st_mode)
                          else "symlink" if stat.S_ISLNK(config_stat.st_mode)
                          else "other"),
            "uid": config_stat.st_uid,
            "gid": config_stat.st_gid,
            "mode": oct(stat.S_IMODE(config_stat.st_mode)),
            "link_count": config_stat.st_nlink,
        }, sort_keys=True), flush=True)
        parent_config = CONFIG.parent.lstat()
        require(stat.S_ISDIR(parent_config.st_mode) and
                not parent_config.st_mode & 0o022 and
                stat.S_ISREG(config_stat.st_mode) and
                config_stat.st_uid == parent_config.st_uid and
                config_stat.st_gid == parent_config.st_gid == 0 and
                config_stat.st_nlink == 1 and
                not config_stat.st_mode & 0o022,
                "S11_NATIVE_CANONICAL_CONFIG_UNTRUSTED")
        config_identity_before = config_identity(config_stat)
        # One actual ORIGINAL service shell performs build -> source-consistent
        # PREPARED -> S10 immutable binding. The public Start remains denied.
        bound_reply = command(str(SERVICE), "shared-apply-saved-start-bind",
                              candidate_id, timeout=240)
        prepared = json.loads(JOURNAL.read_bytes())
        old = json.loads(stopped_journal)
        expected_detail = {"id": candidate_id, "page": "strategies",
                           "base": old["detail"]["candidate"],
                           "candidate": old["detail"]["candidate"],
                           "changed_fields": []}
        expected = {"schema": 1, "phase": "prepared", "detail": expected_detail,
                    "previous": old["detail"], "previous_manifest": old["manifest"]}
        pin = prepared.get("manifest", {})
        if bound_reply.returncode != 0:
            diagnostic = json.loads(JOURNAL.read_bytes()) if JOURNAL.is_file() else {}
            print("S11_NATIVE_BIND_FAILURE_SCOPE=" + json.dumps({
                "rc": bound_reply.returncode,
                "phase": diagnostic.get("phase"),
                "old_pin": "previous_manifest" in diagnostic,
                "new_pin": "manifest" in diagnostic,
                "old_owner_preserved": diagnostic.get("previous") == old.get("detail"),
                "config_unchanged": CONFIG.read_bytes() == config_image,
                "process_stopped": not PID.exists(),
                "ipfw_unchanged": g04_runtime.owned_rules() == stopped_rules,
                "stage": [s for s in bound_reply.stderr.splitlines()
                          if s.startswith("S11_SAVED_BIND_REFUSED=")],
                "epoch_causes": [s for s in bound_reply.stderr.splitlines()
                                 if s.startswith("S11_EPOCH_DIAGNOSTIC=")][-10:],
            }, sort_keys=True), flush=True)
        require(bound_reply.returncode == 0 and
                bound_reply.stdout.splitlines() ==
                ["bound-saved-start-bind=" + candidate_id] and
                {k: v for k, v in prepared.items() if k != "manifest"} == expected and
                type(pin) is dict and pin.get("schema") == 2 and
                pin.get("generation") == candidate_id and
                pin.get("candidate_sha256") == old["detail"]["candidate"] and
                (Path("/var/db/zapret2/shared-work") / candidate_id / "manifest.json").is_file() and
                CONFIG.read_bytes() == config_image and
                config_identity(CONFIG.lstat()) == config_identity_before and
                g04_runtime.owned_rules() == stopped_rules and
                (ACTIVE / "dvtws.args").read_bytes() == installed_args and
                not PID.exists(),
                "S11_NATIVE_SAVED_START_BIND_REFUSED:rc=" +
                str(bound_reply.returncode) + ":" +
                (bound_reply.stdout + bound_reply.stderr)[-850:])
        # Exact-WAL byte CAS: the new inherited FD3/FD4 path MUST be a
        # read-only prelaunch witness, even if a child internally succeeds.
        locked_preflight_wal_bytes = JOURNAL.read_bytes()
        php_lint = command("/usr/local/bin/php", "-l",
                           str(SERVICE.parent / "shared_apply_config.php"),
                           timeout=20)
        require(php_lint.returncode == 0,
                "S11_NATIVE_LOCKED_CONFIG_PHP_SYNTAX_INVALID")
        # Independent original FD9 native readback of BOTH immutable pins;
        # exact terminal stopped source projection, no new process or kernel
        # owner. A filename/rc alone is not a root authorization receipt.
        dual_probe = r'''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from voice_ipfw_adapter import require_lifecycle_lock
from shared_apply_operation import SharedApplyOperation
from neutral_root_stage import verify_original_operation_pins
from auto_detect_origin_map import verify_learning_start_successor
from shared_apply_seal import WORK

require_lifecycle_lock()
wal = SharedApplyOperation(owner=0).read()
if wal['phase'] != 'prepared' or wal['detail']['id'] != sys.argv[2] or wal['manifest']['schema'] != 2 or wal['previous_manifest']['schema'] != 2:
    raise RuntimeError('S11_BOUND_DUAL_ROOT_WAL_CHANGED')
verify_original_operation_pins(record=wal, parent=WORK, owner_uid=0)
verify_learning_start_successor(
    WORK / wal['previous']['id'], WORK / wal['detail']['id'],
    wal['detail']['candidate'])
if SharedApplyOperation(owner=0).read() != wal:
    raise RuntimeError('S11_BOUND_DUAL_ROOT_JOURNAL_RACED')
print('S11_NATIVE_BOUND_DUAL_ROOT_READBACK=PASS')
'''
        dual = command(
            "/bin/sh", "-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s11-dual-root-independent", str(SERVICE.with_name("python_runtime.sh")),
            "-c", dual_probe, str(SERVICE.parent / "backend"), candidate_id,
            timeout=90)
        if dual.returncode == 75:
            # A competing/stale FD9 owner after the bounded five-second
            # acquisition is RED. Never retry or reexecute the witness.
            # Use original repository's native kernel fstat command on the
            # hard-coded lifecycle inode. Report only sanitized process class,
            # numeric PID and descriptor, not paths or arbitrary argv.
            busy = command("/usr/bin/fstat", "-n", "-v", "-m",
                           "/var/run/zapret2-lifecycle.lock", timeout=8)
            safe_rows = []
            for line in busy.stdout.splitlines()[1:]:
                parts = line.split()
                if len(parts) < 4 or not parts[2].isdigit():
                    continue
                group = parts[1]
                label = ("php" if "php" in group else
                         "python" if "python" in group else
                         "sh" if group in ("sh", "bash") else
                         "lockf" if group == "lockf" else "other")
                if len(parts[3]) <= 12 and all(c.isalnum() or c in "_-" for c in parts[3]):
                    safe_rows.append([label, int(parts[2]), parts[3]])
            # A descriptive open-FD snapshot does not identify the flock
            # holder. Track ONLY coarse process roles, bounded ancestry and
            # whether these same descriptors survive a short read-only gap.
            pids = sorted({row[1] for row in safe_rows[:16]})
            ancestry = []
            if pids:
                detail = command("/bin/ps", "-ww", "-p",
                                 ",".join(map(str, pids)), "-o", "pid=",
                                 "-o", "ppid=", "-o", "stat=", "-o", "comm=",
                                 timeout=8)
                if detail.returncode == 0:
                    for line in detail.stdout.splitlines():
                        parts = line.split()
                        if len(parts) != 4 or not parts[0].isdigit() or not parts[1].isdigit():
                            continue
                        executable = parts[3]
                        kind = ("php" if "php" in executable else
                                "python" if "python" in executable else
                                "sh" if executable in ("sh", "bash") else
                                "lockf" if executable == "lockf" else "other")
                        ancestry.append([int(parts[0]), int(parts[1]), kind,
                                         "zombie" if "Z" in parts[2] else "live"])
            time.sleep(1)
            later = command("/usr/bin/fstat", "-n", "-v", "-m",
                            "/var/run/zapret2-lifecycle.lock", timeout=8)
            retained = []
            if later.returncode == 0:
                for line in later.stdout.splitlines()[1:]:
                    pieces = line.split()
                    if (len(pieces) >= 4 and pieces[2].isdigit() and
                            pieces[3] == "9"):
                        retained.append(int(pieces[2]))
            print("S11_NATIVE_FD9_REACQUIRE_BUSY=" +
                  json.dumps({"fstat_rc": busy.returncode,
                              "open_descriptors": safe_rows[:16],
                              "process_ancestry": ancestry[:16],
                              "retained_fd9_after_one_second": sorted(set(retained)),
                              "phase": json.loads(JOURNAL.read_bytes()).get("phase"),
                              "config_unchanged": CONFIG.read_bytes() == config_image,
                              "ipfw_unchanged": g04_runtime.owned_rules() == stopped_rules,
                              "pid_absent": not PID.exists()},
                             sort_keys=True), flush=True)
        require(dual.returncode == 0 and
                dual.stdout.splitlines() == ["S11_NATIVE_BOUND_DUAL_ROOT_READBACK=PASS"] and
                JOURNAL.read_bytes() == locked_preflight_wal_bytes and
                CONFIG.read_bytes() == config_image and
                g04_runtime.owned_rules() == stopped_rules and not PID.exists(),
                "S11_NATIVE_BOUND_DUAL_ROOT_READBACK_REFUSED:rc=" +
                str(dual.returncode) + ":" + dual.stderr[-400:])
        # The same native Config/P2a endpoint MUST refuse a child without
        # the exact original queue FD3. This cannot bind an alternative lock
        # or infer authorization from the already persisted PREPARED root.
        absent_fd3 = command(
            "/bin/sh", "-c",
            'exec 3<&-; exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s11-absent-borrowed-p2a", "/usr/local/bin/php",
            str(SERVICE.parent / "shared_apply_config.php"),
            "saved-start-locked-preflight", candidate_id, "strategies",
            "--queue-fd=3", timeout=40)
        require(absent_fd3.returncode == 69 and
                not absent_fd3.stdout.strip() and
                json.loads(JOURNAL.read_bytes()) == prepared and
                JOURNAL.read_bytes() == locked_preflight_wal_bytes and
                CONFIG.read_bytes() == config_image and
                g04_runtime.owned_rules() == stopped_rules and not PID.exists(),
                "S11_NATIVE_ABSENT_FD3_NOT_REFUSED:rc=" +
                str(absent_fd3.returncode) + ":" + absent_fd3.stderr[-350:])
        print("S11_NATIVE_ABSENT_QUEUE_FD3_REFUSED=PASS", flush=True)
        print("S11_NATIVE_SAVED_BUILD_SEALED_SUCCESSOR=PASS", flush=True)
        # A duplicate PREPARED attempt cannot manufacture another successor
        # or silently treat this as an authorized physical Start.
        duplicate = command(
            "/bin/sh", "-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s11-duplicate-prepared", str(SERVICE.with_name("python_runtime.sh")),
            str(SERVICE.parent / "backend/shared_apply_operation.py"),
            "native-gate", "common-bound-saved-start-record", candidate_id,
            timeout=30)
        require(duplicate.returncode == 69 and not duplicate.stdout.strip() and
                json.loads(JOURNAL.read_bytes()) == prepared and
                CONFIG.read_bytes() == config_image and
                g04_runtime.owned_rules() == stopped_rules and not PID.exists(),
                "S11_NATIVE_DUPLICATE_PREPARED_ALLOWED")
        print("S11_NATIVE_SAVED_START_ORIGINAL_WAL_PREPARED=PASS", flush=True)
        print("S11_NATIVE_SAVED_START_ORIGINAL_ROOT_BOUND=PASS", flush=True)
        print("S11_NATIVE_SAVED_START_QUIESCENT_PROPOSAL=PASS", flush=True)
        # The native FD3 owner verifies the original nested retired
        # (ready_digest, idle) receipt without inventing another P2a reader.
        print("S11_NATIVE_SAVED_START_ORIGINAL_FD3_FD4=PASS", flush=True)
        if start_physical:
            # Exact existing STOPPED fixture, no fake engine or public bypass.
            # Private execute is not a product Start admission; the final G2
            # public Apply/Boot and S11 early-exit evidence remain separate.
            old_ready = EPOCHS / ident / "learning-retirement" / "ready.json"
            old_ready_bytes = old_ready.read_bytes()
            idle_inodes = {name: (PRODUCERS / name).stat().st_ino
                           for name in ("inbox.txt", "debug.log", "worker.lock")}
            foreign_before = foreign_rules()
            # One original FD9 acquisition, then one original P2a acquisition.
            # PHP opens the actual native Config FD4. No retry of execute.
            def private_execute(operation: str):
                args = (
                    "/bin/sh", "-c",
                    'exec 9</var/run/zapret2-lifecycle.lock; '
                    '/usr/bin/lockf -s -t 5 9 || exit $?; '
                    'exec 3<>/var/db/zapret2-auto-detect/worker.lock; '
                    '/usr/bin/lockf -s -t 5 3 && exec "$@"',
                    "s11-real-private-start", "/usr/local/bin/php",
                    str(SERVICE.parent / "shared_apply_config.php"),
                    "saved-start-locked-execute", operation, "strategies",
                    "--queue-fd=3")
                # A test timeout must not kill PHP while it owns Config FD4.
                # Keep the existing disposable job deadline as the outer limit.
                with subprocess.Popen(args, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) as child:
                    try:
                        stdout, stderr = child.communicate(timeout=210)
                    except BaseException:
                        child.communicate()
                        raise
                    return subprocess.CompletedProcess(args, child.returncode, stdout, stderr)
            # G2 S11-B negative: terminate ONLY the fresh real disposable
            # engine during its original five-second launcher stability gate.
            # No production instrumentation, fake executable or owner FW.
            failed_generation = candidate_id
            stop_watcher = threading.Event()
            terminated_test_pid: list[int] = []
            watcher_errors: list[str] = []

            observed_restart_wal: list[dict] = []

            def terminate_only_new_disposable_engine(excluded_pid, max_wait=35, prior=None):
                deadline = time.monotonic() + max_wait
                while not stop_watcher.is_set() and time.monotonic() < deadline:
                    try:
                        if PID.is_file() and not PID.is_symlink():
                            raw = PID.read_text().strip()
                            if raw.isascii() and raw.isdigit() and int(raw) > 1:
                                fresh = int(raw)
                                if fresh != excluded_pid:
                                    # For public Restart, require the original new
                                    # linked activating WAL before touching its child.
                                    # The accepted private Start fixture is unchanged.
                                    record = None
                                    if prior is not None:
                                        record = json.loads(JOURNAL.read_bytes())
                                        if (record.get("phase") != "activating" or
                                                record.get("previous") != prior["detail"] or
                                                record.get("previous_manifest") != prior["manifest"] or
                                                record.get("detail", {}).get("id") == prior["detail"]["id"]):
                                            time.sleep(0.025)
                                            continue
                                    census = command("/bin/ps", "-ww", "-p", str(fresh),
                                                     "-o", "command=", timeout=5)
                                    argv = census.stdout.strip().splitlines()
                                    if (census.returncode == 0 and len(argv) == 1 and
                                            (argv[0] == str(ENGINE) or
                                             argv[0].startswith(str(ENGINE) + " ")) and
                                            PID.read_text().strip() == raw):
                                        # Only real PIDs from this disposable VM,
                                        # after independent exact executable proof.
                                        if record is not None:
                                            if json.loads(JOURNAL.read_bytes()) != record:
                                                continue
                                            observed_restart_wal.append(record)
                                        # Private early exit still uses TERM. The
                                        # public disposable Restart failure
                                        # uses KILL only after its new linked
                                        # WAL, exact argv and stable PID proof,
                                        # minimizing writes during pristine rollback.
                                        os.kill(fresh, signal.SIGKILL if prior is not None
                                                else signal.SIGTERM)
                                        terminated_test_pid.append(fresh)
                                        return
                    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                        watcher_errors.append(type(exc).__name__)
                        return
                    time.sleep(0.025)
                watcher_errors.append("new-native-pid-not-observed")

            watcher = threading.Thread(target=terminate_only_new_disposable_engine,
                                       args=(first_pid,),
                                       name="s11-disposable-early-exit", daemon=True)
            watcher.start()
            try:
                failed = private_execute(failed_generation)
            finally:
                stop_watcher.set()
                watcher.join(timeout=8)
            after_failure = json.loads(JOURNAL.read_bytes())
            # Current original FD9 restored Start now saves a typed bounded
            # failure event in this SAME journal. Validate the product's own
            # canonical event rather than requiring it to have disappeared.
            import shared_apply_operation as original_saved_start
            valid_saved_failure = False
            if type(after_failure.get("saved_start_failure")) is dict:
                try:
                    original_saved_start._validate_saved_start_failure(after_failure)
                except original_saved_start.SharedOperationError:
                    pass
                else:
                    event = after_failure["saved_start_failure"]
                    valid_saved_failure = (
                        event["code"] == "ENGINE_START_UNVERIFIED"
                        and event["cause"] in ("no-live-pid", "stability-unverified")
                        and event["operation_id"] == failed_generation)
            expected_restored = {**prepared, "phase": "restored"}
            saved_restored_exact = valid_saved_failure and {
                key: value for key, value in after_failure.items()
                if key != "saved_start_failure"} == expected_restored
            if not saved_restored_exact:
                # Disposable-VM read-only refusal evidence. Never include
                # native file contents, domains, Config values or full argv.
                def file_shape(path: Path) -> dict:
                    try:
                        st = path.lstat()
                        return {"present": True, "uid": st.st_uid,
                                "gid": st.st_gid, "mode": oct(stat.S_IMODE(st.st_mode)),
                                "size": st.st_size, "nlink": st.st_nlink,
                                "regular": stat.S_ISREG(st.st_mode)}
                    except OSError as exc:
                        return {"present": False, "reason": type(exc).__name__}

                failed_names = ("inbox.txt", "debug.log") + tuple(
                    "learning-" + failed_generation + "-" +
                    str(row["native_number"]) + ".txt" for row in learning)
                epoch = EPOCHS / failed_generation
                try:
                    epoch_shape = sorted(x.name for x in epoch.iterdir())[:20]
                except OSError as exc:
                    epoch_shape = ["unavailable:" + type(exc).__name__]
                name = ACTIVE.name
                residue = {
                    "stage": (ACTIVE.parent / ("." + name + ".stage." + failed_generation)).exists(),
                    "parked": (ACTIVE.parent / ("." + name + ".old." + failed_generation)).exists(),
                    "backup": (ACTIVE.parent / "runtime-v2-backups" /
                               (name + "-" + failed_generation)).exists(),
                }
                snapshot = {
                    "phase": after_failure.get("phase"),
                    "engine_pid": file_shape(PID),
                    "epoch_entries": epoch_shape,
                    "producer": {x: file_shape(PRODUCERS / x) for x in failed_names},
                    "residue": residue,
                    "watcher_count": len(terminated_test_pid),
                    "watcher_errors": watcher_errors,
                    "rc": failed.returncode,
                }
                print("S11_NATIVE_EARLY_EXIT_POSTMORTEM=" +
                      json.dumps(snapshot, sort_keys=True), flush=True)
            # This real early exit must report a genuine bounded D16 cause
            # only after independent RESTORED proof. No guessed dvtws2 rc.
            def canonical_start_result(operation, rc, code, stage):
                return {"schema": 1, "action": "start", "operation_id": operation,
                        "code": code, "stage": stage, "exit_status": rc,
                        "runtime_before": "STOPPED",
                        "runtime_after": "RUNNING" if rc == 0 else "STOPPED",
                        "active_generation": operation if rc == 0 else None,
                        "verification": "verified", "stderr_excerpt": None,
                        "log_ref": None}

            # The shipped PHP contract allows a bounded diagnostic pair
            # (stderr_excerpt, log_ref) following the original five fields.
            # Accept no other keys, codes, stages or opaque diagnostic values.
            try:
                received = json.loads(failed.stdout)
            except (TypeError, ValueError):
                received = None
            receipt_keys = tuple(received) if type(received) is dict else ()
            base_keys = ("result", "id", "stage",
                         "activation_exit_status", "cause")
            plain_keys = base_keys + ("lifecycle_result",)
            enriched_keys = base_keys + ("stderr_excerpt", "log_ref",
                                         "lifecycle_result")
            enriched = receipt_keys == enriched_keys
            known_keys = receipt_keys in (plain_keys, enriched_keys)
            excerpt = None
            log_ref = None
            diagnostic_ok = known_keys and not enriched
            if enriched:
                from engine_start_diagnostics import ENGINE_STDERR_EXCERPTS
                excerpt, log_ref = received["stderr_excerpt"], received["log_ref"]
                diagnostic_ok = (
                    (excerpt is None or
                     type(excerpt) is str and
                     excerpt in ENGINE_STDERR_EXCERPTS.values()) and
                    type(log_ref) is str and
                    re.fullmatch("original-shared-apply-journal:" +
                                 re.escape(failed_generation) +
                                 ":[a-f0-9]{64}", log_ref) is not None)
            stdout_canonical = (
                type(received) is dict and
                failed.stdout == json.dumps(received, ensure_ascii=False,
                                             separators=(",", ":")) + "\n")
            expected_failure = False
            if diagnostic_ok and stdout_canonical:
                for activation_rc in (1, 70):
                    for cause, code in (
                            ("no-live-pid", "ENGINE_START_NO_LIVE_PID"),
                            ("stability-unverified", "ENGINE_START_STABILITY_UNVERIFIED")):
                        expected = {
                            "result": "saved-start-restored-failure",
                            "id": failed_generation, "stage": "D16",
                            "activation_exit_status": activation_rc,
                            "cause": cause,
                        }
                        canonical = canonical_start_result(
                            failed_generation, 70, code, "D16")
                        if enriched:
                            expected["stderr_excerpt"] = excerpt
                            expected["log_ref"] = log_ref
                            canonical["stderr_excerpt"] = excerpt
                            canonical["log_ref"] = log_ref
                        expected["lifecycle_result"] = canonical
                        if received == expected:
                            expected_failure = True
                            break
                    if expected_failure:
                        break
            original_rollback_checks = {
                "watcher_finished": not watcher.is_alive(),
                "watcher_errors_empty": not watcher_errors,
                "one_new_pid_terminated": (len(terminated_test_pid) == 1 and
                    terminated_test_pid[0] != first_pid),
                "exit_rc70": failed.returncode == 70,
                "receipt_strict": expected_failure,
                "restored_wal_typed_event": saved_restored_exact,
                "config_bytes": CONFIG.read_bytes() == config_image,
                "config_identity": (
                    config_identity(CONFIG.lstat()) == config_identity_before),
                "old_retired_ready": old_ready.read_bytes() == old_ready_bytes,
                "idle_producer_inodes": {
                    name: (PRODUCERS / name).stat().st_ino for name in idle_inodes
                } == idle_inodes,
                "failed_epoch_absent": not (EPOCHS / failed_generation).exists(),
                "failed_learning_absent": not any(
                    (PRODUCERS / ("learning-" + failed_generation + "-" +
                     str(row["native_number"]) + ".txt")).exists()
                    for row in learning),
                "owned_ipfw_same": g04_runtime.owned_rules() == stopped_rules,
                "foreign_ipfw_same": foreign_rules() == foreign_before,
            }
            if not all(original_rollback_checks.values()):
                print("S14_NATIVE_EARLY_EXIT_PREDICATES=" +
                      json.dumps({
                          "checks": original_rollback_checks,
                          "receipt_known_keys": known_keys,
                          "receipt_enriched": enriched,
                          "diagnostic_ok": diagnostic_ok,
                          "stdout_canonical": stdout_canonical,
                          "receipt_field_count": len(receipt_keys),
                      }, sort_keys=True), flush=True)
            require(all(original_rollback_checks.values()),
                    "S11_NATIVE_EARLY_EXIT_PRISTINE_ROLLBACK_REFUSED:rc=" +
                    str(failed.returncode) + ":" + failed.stderr[-700:] +
                    ":phase=" + after_failure.get("phase", "unknown") +
                    ":watcher=" + repr(watcher_errors))
            check_process(False)
            print("S11_NATIVE_EARLY_EXIT_RESTORED=PASS", flush=True)
            print("S11_NATIVE_EARLY_EXIT_CAUSE_RECEIPT=PASS", flush=True)
            print("S11_NATIVE_CANONICAL_START_FAILURE_RESULT=PASS", flush=True)
            # A failed generation never becomes a reusable process owner.
            # The ORIGINAL saved Config and old sealed predecessor now
            # authorize a NEW detached generation via the same FD9 gates.
            candidate_id = stopped_saved_start_build_admission(ident, config_image)
            require(candidate_id not in (ident, failed_generation),
                    "S11_NATIVE_RETRY_REUSED_FAILED_GENERATION")
            rebound = command(str(SERVICE), "shared-apply-saved-start-bind",
                              candidate_id, timeout=240)
            prepared = json.loads(JOURNAL.read_bytes())
            require(rebound.returncode == 0 and
                    rebound.stdout.splitlines() ==
                    ["bound-saved-start-bind=" + candidate_id] and
                    prepared.get("phase") == "prepared" and
                    prepared.get("previous") == old["detail"] and
                    prepared.get("previous_manifest") == old["manifest"] and
                    prepared["detail"]["id"] == candidate_id and
                    prepared["manifest"]["schema"] == 2 and
                    not PID.exists() and CONFIG.read_bytes() == config_image and
                    g04_runtime.owned_rules() == stopped_rules,
                    "S11_NATIVE_RESTORED_NEW_START_BIND_REFUSED:rc=" +
                    str(rebound.returncode) + ":" + rebound.stderr[-700:])
            print("S11_NATIVE_RESTORED_RETRY_PREPARED=PASS", flush=True)
            physical = private_execute(candidate_id)
            require(physical.returncode == 0 and
                    physical.stdout.splitlines() == [json.dumps(
                        {"result": "saved-start-committed", "id": candidate_id,
                         "lifecycle_result": canonical_start_result(
                             candidate_id, 0, "TERMINAL_RUNNING_CONFIRMED",
                             "before-after-state")},
                        separators=(",", ":"))],
                    "S11_NATIVE_PRIVATE_PHYSICAL_START_REFUSED:rc=" +
                    str(physical.returncode) + ":" + physical.stderr[-1200:])
            new_pid = check_process(True)
            require(new_pid is not None and new_pid != first_pid and
                    committed_id() == candidate_id and
                    json.loads(JOURNAL.read_bytes()) == {**prepared, "phase": "committed"} and
                    CONFIG.read_bytes() == config_image and
                    config_identity(CONFIG.lstat()) == config_identity_before and
                    g04_runtime.owned_rules() == active_rules and
                    foreign_rules() == foreign_before,
                    "S11_NATIVE_PRIVATE_PHYSICAL_START_FINAL_STATE_CHANGED")
            new_learning, new_debug_inode = schema3_receipts(candidate_id, new_pid)
            require(len(new_learning) == len(learning) and
                    old_ready.read_bytes() == old_ready_bytes and
                    {name: (PRODUCERS / name).stat().st_ino for name in idle_inodes} == idle_inodes and
                    all(not Path(row["auto_inbox"]).exists() and
                        (old_ready.parent / ("old-" + Path(row["auto_inbox"]).name)).is_file()
                        for row in learning),
                    "S11_NATIVE_PRIVATE_PHYSICAL_START_OLD_HISTORY_CHANGED")
            # Independent exact native owner, not only rc/PID/receipt names.
            live_probe = r'''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from voice_ipfw_adapter import require_lifecycle_lock
from shared_apply_operation import SharedApplyOperation
from neutral_root_stage import verify_original_operation_pins
from auto_detect_origin_map import verify_learning_start_successor
from auto_detect_owner import attest_learning_running_generation
from shared_apply_seal import WORK
require_lifecycle_lock()
store = SharedApplyOperation(owner=0)
wal = store.read()
if wal['phase'] != 'committed' or wal['detail']['id'] != sys.argv[2]:
    raise RuntimeError('S11_NEW_COMMITTED_OWNER_CHANGED')
verify_original_operation_pins(record=wal, parent=WORK, owner_uid=0)
verify_learning_start_successor(WORK / wal['previous']['id'], WORK / wal['detail']['id'], wal['detail']['candidate'])
proof = attest_learning_running_generation()
if (proof.generation, proof.operation_id, proof.owner.pid) != (sys.argv[2], sys.argv[2], int(sys.argv[3])) or store.read() != wal:
    raise RuntimeError('S11_NEW_NATIVE_OWNER_CHANGED')
print('S11_NATIVE_LINKED_RUNNING_OWNER=PASS')
'''
            independent = command(
                "/bin/sh", "-c",
                'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
                "s11-new-running-independent", str(SERVICE.with_name("python_runtime.sh")),
                "-c", live_probe, str(SERVICE.parent / "backend"), candidate_id,
                str(new_pid), timeout=90)
            require(independent.returncode == 0 and independent.stdout.splitlines() ==
                    ["S11_NATIVE_LINKED_RUNNING_OWNER=PASS"],
                    "S11_NATIVE_LINKED_RUNNING_OWNER_REFUSED:" + independent.stderr[-500:])
            final_wal = JOURNAL.read_bytes()
            repeated = private_execute(candidate_id)
            require(repeated.returncode == 70 and not repeated.stdout.strip() and
                    check_process(True) == new_pid and JOURNAL.read_bytes() == final_wal and
                    CONFIG.read_bytes() == config_image and
                    config_identity(CONFIG.lstat()) == config_identity_before and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S11_NATIVE_PRIVATE_PHYSICAL_START_DUPLICATE_CHANGED_OWNER")
            print("S11_NATIVE_PRIVATE_PHYSICAL_START=PASS", flush=True)
            print("S11_NATIVE_EARLY_EXIT_RETRY_COMMITTED=PASS", flush=True)
            print("S11_NATIVE_CANONICAL_START_SUCCESS_RESULT=PASS", flush=True)
            # S12-A only on the disposable native VM: a genuine stock
            # OPNsense Config::save changes a preference while the old
            # sealed dvtws2 owner stays RUNNING. No direct XML file writer.
            native_edit = r'''require_once('script/load_phalcon.php');
$c = \OPNsense\Core\Config::getInstance();
$c->lock();
try {
  $m = new \OPNsense\Zapret\Zapret();
  if ($m->setNodeByReference('general.autorestart', 'daily') !== true ||
      count($m->performValidation(false)) !== 0 ||
      !$m->serializeToConfig(false, true)) {
    throw new \RuntimeException('S12 native editable preference rejected');
  }
  $c->save(['description'=>'S12 disposable original Config edit before Stop']);
} finally {
  $c->unlock();
}'''
            # S13 push-native first Apply already persisted daily. Use a
            # different legitimate preference for the original S12 Config
            # drift test, then restore the exact originally saved preference.
            drift_preference = "hourly" if start_physical else "daily"
            native_edit = native_edit.replace("'daily'", "'" + drift_preference + "'")
            drift = command("/usr/local/bin/php", "-r", native_edit, timeout=45)
            drift_image = CONFIG.read_bytes()
            require(drift.returncode == 0 and drift_image != config_image and
                    ET.fromstring(drift_image).findtext(
                        "./OPNsense/Zapret/general/autorestart") == drift_preference and
                    check_process(True) == new_pid and
                    JOURNAL.read_bytes() == final_wal and
                    g04_runtime.owned_rules() == active_rules and
                    foreign_rules() == foreign_before,
                    "S12_NATIVE_EDITABLE_CONFIG_DRIFT_NOT_ISOLATED:rc=" +
                    str(drift.returncode) + ":" + drift.stderr[-300:])
            # Disposable interruption exactly after original monitor Stop.
            # Reuse the installed supervisor helper, under original FD9;
            # do not create a new service route or signal the child.
            partial = command(
                "/bin/sh", "-c",
                'set -eu; exec 9</var/run/zapret2-lifecycle.lock; '
                '/usr/bin/lockf -s -t 5 9; '
                '"$1/python_runtime.sh" "$1/backend/shared_apply_operation.py" native-gate common-bound-auto-stop "$2"; '
                'SCRIPT_DIR="$1"; . "$1/backend/common.sh"; . "$1/backend/supervisor.sh"; '
                'SUPERVISOR_LOOP="$1/supervisor_loop.sh"; '
                'supervisor_stop /var/run/zapret2-supervisor-daemon.pid /var/run/zapret2-supervisor-monitor.pid; '
                '"$1/python_runtime.sh" "$1/backend/shared_apply_operation.py" native-gate common-bound-auto-stop-continuation "$2"',
                "s12-native-interrupted-stop", str(SERVICE.parent), candidate_id, timeout=90)
            require(partial.returncode == 0 and
                    partial.stdout.splitlines() == ["native-common-stop-continuation=qualified"] and
                    PID.is_file() and PID.read_text().strip() == str(new_pid) and
                    JOURNAL.read_bytes() == final_wal and CONFIG.read_bytes() == drift_image and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S12_NATIVE_PARTIAL_STOP_FIXTURE_REFUSED:rc=" +
                    str(partial.returncode) + ":" + partial.stderr[-400:])
            status = command(str(SERVICE), "status", timeout=45)
            require(status.returncode == 2 and "incomplete runtime state" in status.stdout,
                    "S12_NATIVE_PARTIAL_STOP_STATUS_NOT_INCOMPLETE")
            # The exited-owner admission must refuse the still-live child.
            dead_gate = (
                str(SERVICE.parent / "python_runtime.sh"),
                str(SERVICE.parent / "backend/shared_apply_operation.py"),
                "native-gate", "common-bound-auto-stop-finalization", candidate_id)
            def exited_gate():
                return command(
                    "/bin/sh", "-c",
                    'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
                    "s12-exited-gate", *dead_gate, timeout=90)
            refused = exited_gate()
            require(refused.returncode == 69 and not refused.stdout.strip() and
                    PID.read_text().strip() == str(new_pid) and
                    JOURNAL.read_bytes() == final_wal and g04_runtime.owned_rules() == active_rules,
                    "S12_NATIVE_EXITED_GATE_ACCEPTED_LIVE_CHILD")
            # Disposable isolated actual original engine, not owner hardware.
            # Freeze only the exact attested child AFTER monitor Stop, so
            # graceful TERM has a real bounded timeout. No production fault flag.
            os.kill(new_pid, signal.SIGSTOP)
            ordinary_timeout = command(str(SERVICE), "stop", "--configd-receipt", timeout=90)
            require(ordinary_timeout.returncode == 70 and
                    "qualified engine TERM timeout" in ordinary_timeout.stderr and
                    not ordinary_timeout.stdout.strip() and
                    PID.read_text().strip() == str(new_pid) and
                    JOURNAL.read_bytes() == final_wal and
                    g04_runtime.owned_rules() == active_rules and
                    foreign_rules() == foreign_before,
                    "S12_NATIVE_ORDINARY_TIMEOUT_NOT_REFUSED:rc=" +
                    str(ordinary_timeout.returncode) + ":" + ordinary_timeout.stderr[-500:])
            print("S12_NATIVE_ORDINARY_TERM_TIMEOUT_NO_FORCE=PASS", flush=True)
            # Faults belong to the disposable harness ONLY. Use installed
            # original code under original FD9. No production env hook,
            # fabricated intent, alternate launcher or alternate KILL.
            fault = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
import shared_apply_operation as op
from voice_ipfw_adapter import require_lifecycle_lock
require_lifecycle_lock()
mode = sys.argv[3]
if mode == "after-intent":
    original = op.SharedApplyOperation.record_bound_auto_force_intent
    def interrupt(self, operation, expected=None):
        result = original(self, operation, expected)
        if "stop_force" not in result:
            raise RuntimeError("force intent not persisted")
        os._exit(86)
    op.SharedApplyOperation.record_bound_auto_force_intent = interrupt
elif mode == "after-death":
    def interrupt(operation, store):
        # Called only AFTER production targeted KILL and bounded ESRCH wait.
        proof = op.native_bound_auto_stop_gate(
            operation, finalization=True, allow_force_intent=True)
        if proof.pid != int(sys.argv[4]):
            raise RuntimeError("wrong dead owner")
        os._exit(87)
    op._force_dead_to_cleanup = interrupt
else:
    raise RuntimeError("unknown disposable fault boundary")
op.native_bound_stop_force(sys.argv[2], "execute")
raise RuntimeError("force fault boundary not reached")
'''
            def force_fault(mode):
                return command(
                    "/bin/sh", "-c",
                    'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
                    "s12-force-crash", str(SERVICE.with_name("python_runtime.sh")),
                    "-c", fault, str(SERVICE.parent / "backend"), candidate_id,
                    mode, str(new_pid), timeout=120)

            def invariant_pending(wal):
                require(JOURNAL.read_bytes() == wal and CONFIG.read_bytes() == drift_image and
                        g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                        "S12_NATIVE_PENDING_FORCE_MUTATED_ORIGINAL")
                state = command(str(SERVICE), "status", timeout=45)
                require(state.returncode == 2 and "incomplete runtime state" in state.stdout,
                        "S12_NATIVE_PENDING_FORCE_STATUS_NOT_INCOMPLETE")

            crashed = force_fault("after-intent")
            pending_wal = JOURNAL.read_bytes()
            pending = json.loads(pending_wal)
            require(crashed.returncode == 86 and not crashed.stdout.strip() and
                    "stop_force" in pending and "stop_cleanup" not in pending and
                    pending["stop_force"]["operation_id"] == candidate_id and
                    pending["stop_force"]["pid"] == new_pid and
                    {k: v for k, v in pending.items() if k != "stop_force"} == json.loads(final_wal) and
                    PID.read_text().strip() == str(new_pid),
                    "S12_NATIVE_FORCE_INTENT_CRASH_REFUSED:rc=" +
                    str(crashed.returncode) + ":" + crashed.stderr[-500:])
            os.kill(new_pid, 0)
            invariant_pending(pending_wal)
            # An unheld lock, a non-force Stop, Start and Restart cannot
            # acquire a pending force owner. None may change WAL or kernel.
            without_lock = command(str(SERVICE.with_name("python_runtime.sh")),
                str(SERVICE.parent / "backend/shared_apply_operation.py"),
                "native-gate", "common-bound-auto-stop-force-execute", candidate_id, timeout=45)
            require(without_lock.returncode == 69 and not without_lock.stdout.strip(),
                    "S12_NATIVE_FORCE_WITHOUT_FD9_ACCEPTED")
            for action in ("stop", "start", "restart"):
                blocked = command(str(SERVICE), action, "--configd-receipt", timeout=90)
                require(blocked.returncode != 0 and
                        not any(line.startswith("zapret-api-lifecycle-v1:" + action + ":") and
                                line.endswith((":running", ":stopped"))
                                for line in blocked.stdout.splitlines()) and
                        PID.read_text().strip() == str(new_pid),
                        "S12_NATIVE_PENDING_FORCE_ACCEPTED_" + action.upper())
                os.kill(new_pid, 0)
                invariant_pending(pending_wal)
            blocked_force_restart = command(str(SERVICE), "restart", "--force", timeout=90)
            require(blocked_force_restart.returncode != 0 and
                    not any(line.startswith(("native-common-stopped=", "native-common-boot="))
                            for line in blocked_force_restart.stdout.splitlines()) and
                    PID.read_text().strip() == str(new_pid),
                    "S12_NATIVE_PENDING_FORCE_RESTART_ACCEPTED")
            os.kill(new_pid, 0)
            invariant_pending(pending_wal)
            blocked_force_start = command(str(SERVICE), "start", "--force", timeout=90)
            require(blocked_force_start.returncode != 0 and not blocked_force_start.stdout.strip() and
                    PID.read_text().strip() == str(new_pid),
                    "S11_NATIVE_PENDING_FORCE_START_ACCEPTED")
            os.kill(new_pid, 0)
            invariant_pending(pending_wal)
            print("S11_NATIVE_FORCE_START_PENDING_REFUSED=PASS", flush=True)
            print("S12_NATIVE_FORCE_RESTART_PENDING_REFUSED=PASS", flush=True)
            print("S12_NATIVE_FORCE_INTENT_CRASH_LIVE_REFUSALS=PASS", flush=True)

            # Retry the exact original force actuator. It repeats real TERM,
            # preserves the first durable intent, then really kills the
            # frozen original child. Interrupt before force->cleanup CAS.
            killed = force_fault("after-death")
            require(killed.returncode == 87 and not killed.stdout.strip(),
                    "S12_NATIVE_FORCE_DEATH_CRASH_REFUSED:rc=" +
                    str(killed.returncode) + ":" + killed.stderr[-500:])
            try:
                os.kill(new_pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise Refused("S12_NATIVE_FORCE_CRASH_CHILD_SURVIVED")
            invariant_pending(pending_wal)
            print("S12_NATIVE_FORCE_DEATH_CRASH=PASS", flush=True)

            # daemon(8) normally removes its child PID file. Deliberately
            # exercise both a foreign PID-file refusal and exact stale
            # PID-file recovery in this disposable fixture. The foreign
            # process is a private test-owned sleep, never router software.
            if PID.exists() or PID.is_symlink():
                require(PID.is_file() and not PID.is_symlink() and
                        PID.read_text().strip() == str(new_pid),
                        "S12_NATIVE_FORCE_UNEXPECTED_CHILD_PID_FILE")
            foreign = subprocess.Popen(["/bin/sleep", "120"])
            try:
                # Use exclusive create if the native daemon removed its file.
                # Test writes only, no production recovery policy bypass.
                if not PID.exists():
                    fd = os.open(PID, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    os.close(fd)
                PID.write_text(str(foreign.pid) + "\n")
                wrong_pid_bytes = PID.read_bytes()
                refused_force = command(str(SERVICE), "stop", "--force", timeout=90)
                require(refused_force.returncode != 0 and
                        not any(line.startswith("native-common-stopped=")
                                for line in refused_force.stdout.splitlines()) and
                        foreign.poll() is None and PID.read_bytes() == wrong_pid_bytes,
                        "S12_NATIVE_FORCE_FOREIGN_PID_FILE_ACCEPTED")
                invariant_pending(pending_wal)
                # Recreate only the exact stale root-owned original PID
                # evidence. Recovery must prove ESRCH before unlinking it.
                PID.write_text(str(new_pid) + "\n")
                PID.chmod(0o600)
                stopped = command(str(SERVICE), "stop", "--force", timeout=180)
                require(foreign.poll() is None and not PID.exists() and not PID.is_symlink(),
                        "S12_NATIVE_FORCE_STALE_PID_RECOVERY_CHANGED_FOREIGN")
            finally:
                if foreign.poll() is None:
                    foreign.terminate()
                foreign.wait(timeout=10)
            require(stopped.returncode == 0 and stopped.stdout.splitlines().count(
                        "native-common-stop-force=recovered") == 1 and
                    stopped.stdout.splitlines()[-1:] == ["native-common-stopped=" + candidate_id] and
                    check_process(False) is None and JOURNAL.read_bytes() == final_wal and
                    CONFIG.read_bytes() == drift_image and not g04_runtime.owned_rules() and
                    foreign_rules() == foreign_before,
                    "S12_NATIVE_EXPLICIT_FORCE_RECOVERY_REFUSED:rc=" +
                    str(stopped.returncode) + ":" + stopped.stderr[-600:])
            stopped_receipts(candidate_id, new_learning, new_debug_inode)
            print("S12_NATIVE_FORCE_FOREIGN_PID_REFUSAL_STALE_RECOVERY=PASS", flush=True)
            print("S12_NATIVE_FORCE_INTERRUPTED_TERMINAL=PASS", flush=True)
            print("S12_NATIVE_EDITED_CONFIG_ORIGINAL_FD9_STOP=PASS", flush=True)
            # The mutable Config still differs from the stopped original.
            # Public Start must not take this as permission to rebuild it.
            refused_start = command(str(SERVICE), "start", "--configd-receipt", timeout=90)
            require(refused_start.returncode != 0 and not refused_start.stdout.strip() and
                    JOURNAL.read_bytes() == final_wal and CONFIG.read_bytes() == drift_image and
                    check_process(False) is None and not g04_runtime.owned_rules() and
                    foreign_rules() == foreign_before,
                    "S11_NATIVE_PUBLIC_START_CONFIG_DRIFT_ACCEPTED")
            blocked_drift_force_start = command(str(SERVICE), "start", "--force", timeout=90)
            require(blocked_drift_force_start.returncode != 0 and not blocked_drift_force_start.stdout.strip() and
                    JOURNAL.read_bytes() == final_wal and CONFIG.read_bytes() == drift_image and
                    check_process(False) is None and not g04_runtime.owned_rules() and
                    foreign_rules() == foreign_before,
                    "S11_NATIVE_FORCE_START_CONFIG_DRIFT_ACCEPTED")
            print("S11_NATIVE_FORCE_START_CONFIG_DRIFT_REFUSED=PASS", flush=True)
            print("S11_NATIVE_PUBLIC_START_CONFIG_DRIFT_REFUSED=PASS", flush=True)
            # Test-only native Config preference restore, not a new writer.
            old_preference = ET.fromstring(config_image).findtext(
                "./OPNsense/Zapret/general/autorestart")
            require(old_preference in ("off", "hourly", "daily", "weekly", "monthly"),
                    "S11_NATIVE_OLD_PREFERENCE_MISSING")
            restored_edit = command("/usr/local/bin/php", "-r",
                native_edit.replace("'" + drift_preference + "'", "$argv[1]").replace(
                    "S12 disposable original Config edit before Stop",
                    "S11 disposable restore original preference before Start"),
                old_preference, timeout=45)
            saved_image = CONFIG.read_bytes()
            require(restored_edit.returncode == 0 and
                    ET.fromstring(saved_image).findtext(
                        "./OPNsense/Zapret/general/autorestart") == old_preference and
                    JOURNAL.read_bytes() == final_wal and check_process(False) is None,
                    "S11_NATIVE_PUBLIC_START_CONFIG_RESTORE_REFUSED:" + restored_edit.stderr[-400:])
            saved_meta = config_identity(CONFIG.lstat())
            retired_dir = EPOCHS / candidate_id / "learning-retirement"
            retired_history = {p.name: (p.stat().st_ino, p.read_bytes())
                               for p in retired_dir.iterdir() if p.is_file()}
            # This existing flag exposes ONLY bounded epoch diagnostics in
            # the original read-only gate; no traffic/owner authorization.
            start_env = owner_service_environment()
            start_env["ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE"] = "1"
            refused_restart = subprocess.run([str(SERVICE), "restart", "--configd-receipt"],
                                             env=start_env, capture_output=True,
                                             text=True, timeout=120, check=False)
            require(refused_restart.returncode != 0 and not refused_restart.stdout.strip() and
                    JOURNAL.read_bytes() == final_wal and CONFIG.read_bytes() == saved_image and
                    config_identity(CONFIG.lstat()) == saved_meta and
                    check_process(False) is None and not g04_runtime.owned_rules() and
                    foreign_rules() == foreign_before,
                    "S12_NATIVE_STOPPED_RESTART_MUTATED_OR_ACCEPTED")
            print("S12_NATIVE_STOPPED_RESTART_REFUSED=PASS", flush=True)
            stopped_force_restart = subprocess.run([str(SERVICE), "restart", "--force"],
                                                   env=start_env, capture_output=True,
                                                   text=True, timeout=120, check=False)
            require(stopped_force_restart.returncode != 0 and
                    not stopped_force_restart.stdout.strip() and
                    JOURNAL.read_bytes() == final_wal and CONFIG.read_bytes() == saved_image and
                    config_identity(CONFIG.lstat()) == saved_meta and
                    check_process(False) is None and not g04_runtime.owned_rules() and
                    foreign_rules() == foreign_before,
                    "S12_NATIVE_STOPPED_FORCE_RESTART_MUTATED_OR_ACCEPTED")
            print("S12_NATIVE_STOPPED_FORCE_RESTART_REFUSED=PASS", flush=True)
            public_start = subprocess.run([str(SERVICE), "start", "--configd-receipt"],
                                          env=start_env, capture_output=True,
                                          text=True, timeout=300, check=False)
            public_wal = json.loads(JOURNAL.read_bytes())
            if public_start.returncode:
                print("S11_NATIVE_PUBLIC_START_FAILURE_SCOPE=" + json.dumps({
                    "phase": public_wal.get("phase"),
                    "old_owner_unchanged": JOURNAL.read_bytes() == final_wal,
                    "config_unchanged": CONFIG.read_bytes() == saved_image,
                    "process_stopped": not PID.exists(),
                    "owned_rules_empty": not g04_runtime.owned_rules(),
                    "foreign_rules_unchanged": foreign_rules() == foreign_before,
                    "diagnostics": [line for line in public_start.stderr.splitlines()
                        if re.fullmatch(r"(?:S11_EPOCH_DIAGNOSTIC|S11_RETIRE_NATIVE_RC|S11_RETIRE_NATIVE_EXCEPTION|S11_RETIRE_CAUSE|auto-detect-retire-refused)=[A-Za-z0-9_:]{1,160}", line)][-20:],
                }, sort_keys=True), flush=True)
            public_id = public_wal["detail"]["id"]
            require(public_start.returncode == 0 and public_start.stdout.splitlines() == [
                        "native-common-boot=" + public_id,
                        "zapret-api-lifecycle-before-v1:start:STOPPED",
                        "zapret-api-lifecycle-v1:start:running"] and
                    public_id != candidate_id and public_wal["phase"] == "committed" and
                    public_wal["previous"] == json.loads(final_wal)["detail"] and
                    public_wal["previous_manifest"] == json.loads(final_wal)["manifest"] and
                    public_wal["detail"]["candidate"] == json.loads(final_wal)["detail"]["candidate"] and
                    CONFIG.read_bytes() == saved_image and config_identity(CONFIG.lstat()) == saved_meta and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S11_NATIVE_PUBLIC_START_REFUSED:rc=" + str(public_start.returncode) + ":" +
                    (public_start.stdout + public_start.stderr)[-900:])
            public_pid = check_process(True)
            require(public_pid not in (None, new_pid, first_pid) and
                    {p.name: (p.stat().st_ino, p.read_bytes())
                     for p in retired_dir.iterdir() if p.is_file()} == retired_history,
                    "S11_NATIVE_PUBLIC_START_OWNER_OR_HISTORY_CHANGED")
            public_learning, public_debug_inode = schema3_receipts(public_id, public_pid)
            repeat_wal = JOURNAL.read_bytes()
            repeated_public = command(str(SERVICE), "start", "--configd-receipt", timeout=120)
            require(repeated_public.returncode == 0 and repeated_public.stdout.splitlines()[-2:] == [
                        "zapret-api-lifecycle-before-v1:start:RUNNING",
                        "zapret-api-lifecycle-v1:start:running"] and
                    JOURNAL.read_bytes() == repeat_wal and check_process(True) == public_pid and
                    CONFIG.read_bytes() == saved_image and foreign_rules() == foreign_before,
                    "S11_NATIVE_PUBLIC_START_NOOP_CHANGED_OWNER")
            print("S11_NATIVE_PUBLIC_BOUND_START=PASS", flush=True)
            print("S11_NATIVE_PUBLIC_BOUND_START_RUNNING_NOOP=PASS", flush=True)
            restarted = subprocess.run([str(SERVICE), "restart", "--configd-receipt"],
                                       env=start_env, capture_output=True,
                                       text=True, timeout=420, check=False)
            restart_wal = json.loads(JOURNAL.read_bytes())
            restart_id = restart_wal["detail"]["id"]
            restart_lines = restarted.stdout.splitlines()
            require(restarted.returncode == 0 and
                    restart_lines.count("native-common-stopped=" + public_id) == 1 and
                    restart_lines[-3:] == [
                        "native-common-boot=" + restart_id,
                        "zapret-api-lifecycle-before-v1:restart:RUNNING",
                        "zapret-api-lifecycle-v1:restart:running"] and
                    restart_id not in (candidate_id, public_id) and
                    restart_wal["phase"] == "committed" and
                    restart_wal["previous"] == public_wal["detail"] and
                    restart_wal["previous_manifest"] == public_wal["manifest"] and
                    restart_wal["detail"]["candidate"] == public_wal["detail"]["candidate"] and
                    CONFIG.read_bytes() == saved_image and config_identity(CONFIG.lstat()) == saved_meta and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S12_NATIVE_PUBLIC_RESTART_REFUSED:rc=" + str(restarted.returncode) + ":" +
                    (restarted.stdout + restarted.stderr)[-900:])
            restart_pid = check_process(True)
            require(restart_pid not in (None, public_pid), "S12_NATIVE_RESTART_PID_NOT_REPLACED")
            restart_learning, restart_debug_inode = schema3_receipts(restart_id, restart_pid)
            public_retired = EPOCHS / public_id / "learning-retirement"
            retirement_intent = public_retired / "intent.json"
            retirement_ready = json.loads((public_retired / "ready.json").read_text())
            require(retirement_ready.get("generation") == public_id and
                    retirement_ready.get("intent_sha256") == hashlib.sha256(
                        retirement_intent.read_bytes()).hexdigest() and
                    (public_retired / "old-debug.log").stat().st_ino == public_debug_inode and
                    all(not Path(row["auto_inbox"]).exists() and
                        (public_retired / ("old-" + Path(row["auto_inbox"]).name)).is_file()
                        for row in public_learning) and
                    {p.name: (p.stat().st_ino, p.read_bytes())
                     for p in retired_dir.iterdir() if p.is_file()} == retired_history,
                    "S12_NATIVE_RESTART_ORIGINAL_RETIREMENT_CHANGED")
            print("S12_NATIVE_PUBLIC_BOUND_RESTART=PASS", flush=True)
            # Explicit force Restart must actually escalate only after the
            # accepted graceful Stop timeout on this disposable own child.
            ordinary_restart_id, ordinary_restart_pid = restart_id, restart_pid
            require(check_process(True) == restart_pid,
                    "S12_NATIVE_FORCE_RESTART_ORIGINAL_OWNER_MISSING")
            old_force_record = JOURNAL.read_bytes()
            require(json.loads(old_force_record) == restart_wal,
                    "S12_NATIVE_FORCE_RESTART_ORIGINAL_WAL_CHANGED")
            os.kill(restart_pid, signal.SIGSTOP)
            forced_restart = subprocess.run([str(SERVICE), "restart", "--force"],
                                            env=start_env, capture_output=True,
                                            text=True, timeout=420, check=False)
            force_wal = json.loads(JOURNAL.read_bytes())
            force_id = force_wal["detail"]["id"]
            force_lines = forced_restart.stdout.splitlines()
            require(forced_restart.returncode == 0 and
                    force_lines.count("native-common-stop-force=killed") == 1 and
                    force_lines.count("native-common-stopped=" + restart_id) == 1 and
                    force_lines[-1:] == ["native-common-boot=" + force_id] and
                    force_id not in (restart_id, public_id, candidate_id) and
                    force_wal["phase"] == "committed" and
                    force_wal["previous"] == restart_wal["detail"] and
                    force_wal["previous_manifest"] == restart_wal["manifest"] and
                    force_wal["detail"]["candidate"] == restart_wal["detail"]["candidate"] and
                    CONFIG.read_bytes() == saved_image and config_identity(CONFIG.lstat()) == saved_meta and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S12_NATIVE_PUBLIC_FORCE_RESTART_REFUSED:rc=" + str(forced_restart.returncode) + ":" +
                    (forced_restart.stdout + forced_restart.stderr)[-900:])
            force_pid = check_process(True)
            require(force_pid not in (None, restart_pid),
                    "S12_NATIVE_FORCE_RESTART_PID_NOT_REPLACED")
            force_retired = EPOCHS / restart_id / "learning-retirement"
            force_intent = force_retired / "intent.json"
            force_ready = json.loads((force_retired / "ready.json").read_text())
            require(force_ready.get("generation") == restart_id and
                    force_ready.get("intent_sha256") == hashlib.sha256(
                        force_intent.read_bytes()).hexdigest() and
                    (force_retired / "old-debug.log").stat().st_ino == restart_debug_inode and
                    all(not Path(row["auto_inbox"]).exists() and
                        (force_retired / ("old-" + Path(row["auto_inbox"]).name)).is_file()
                        for row in restart_learning),
                    "S12_NATIVE_FORCE_RESTART_RETIREMENT_NOT_TERMINAL")
            print("S12_NATIVE_PUBLIC_BOUND_FORCE_RESTART=PASS", flush=True)
            restart_id, restart_pid, restart_wal = force_id, force_pid, force_wal
            restart_learning, restart_debug_inode = schema3_receipts(restart_id, restart_pid)
            healthy_wal = JOURNAL.read_bytes()
            healthy_force_start = subprocess.run([str(SERVICE), "start", "--force"],
                                                  env=start_env, capture_output=True, text=True,
                                                  timeout=120, check=False)
            require(healthy_force_start.returncode == 0 and
                    healthy_force_start.stdout.splitlines() == ["native-common-boot=" + restart_id] and
                    JOURNAL.read_bytes() == healthy_wal and check_process(True) == restart_pid and
                    CONFIG.read_bytes() == saved_image and config_identity(CONFIG.lstat()) == saved_meta and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S11_NATIVE_HEALTHY_FORCE_START_CHANGED_OWNER")
            print("S11_NATIVE_HEALTHY_FORCE_START_NOOP=PASS", flush=True)

            # The existing pretraffic seed reclaims only fully ACKed
            # completed epochs outside the last four, with a rollback pin
            # for the original predecessor. Record the actual immutable
            # archives before every new seed; never require eternal history.

            def verify_completed_history(before, previous):
                after = completed_history_snapshot()
                require(previous in after, "S11_NATIVE_FORCE_START_PINNED_PRIOR_HISTORY_MISSING")
                eligible = dict(before)
                if previous not in eligible:
                    eligible[previous] = after[previous]
                newest = sorted(eligible, key=lambda name: (eligible[name][0], name))[-4:]
                expected = set(newest) | {previous}
                require(set(after) == expected and
                        all(after[name] == eligible[name] for name in expected) and
                        all(not (EPOCHS / name).exists() and not (EPOCHS / name).is_symlink()
                            for name in set(eligible) - expected),
                        "S11_NATIVE_FORCE_START_HISTORY_RETENTION_MISMATCH:" +
                        repr((sorted(eligible), sorted(expected), sorted(after))))
                return after

            def stopped_source_fd_diagnostic():
                """Read-only, CI/disposable-only post-refusal P2b census.

                Under the original FD9, report only fixed roles, counts and
                boolean inode/owner checks. NEVER print raw fstat, source
                names, arguments, Config contents or device IDs. No retries
                of Stop/Start, no queue mutation or Config writer.
                """
                probe = r'''
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
sys.path.insert(0, sys.argv[1])
from auto_detect_owner import attest_learning_stopped_generation
from auto_detect_fd import (
    _HEADER, _all_rows, probe_stopped_learning_pending_fd)
from auto_detect_storage import ROOT, ENGINE_USER
from voice_ipfw_adapter import require_lifecycle_lock

out = {"attested": False, "sources": []}
try:
    require_lifecycle_lock()
    proof = attest_learning_stopped_generation()
    out["attested"] = True
    writer_gid = pwd.getpwnam(ENGINE_USER).pw_gid
    entries = [("inbox", ROOT / "inbox.txt")]
    entries.extend(("learning", Path(row[2])) for row in proof.learning)
    entries.append(("debug", ROOT / "debug.log"))
    for role, path in entries:
        info = {"role": role, "regular": False}
        out["sources"].append(info)
        if path.is_symlink() or not path.is_file():
            continue
        st = path.lstat()
        info.update(regular=stat.S_ISREG(st.st_mode),
                    owner=st.st_uid == 0, gid=st.st_gid == writer_gid,
                    mode=stat.S_IMODE(st.st_mode) == 0o660,
                    links=st.st_nlink == 1, nonempty=st.st_size > 0)
        if not info["regular"]:
            continue
        # Original P2b attestation remains the actual security decision.
        state = probe_stopped_learning_pending_fd(
            path, st.st_dev, st.st_ino, owner=proof.owner,
            writer_gid=writer_gid)
        info["fd_state"] = state.value
        # Independently observe fstat framing WITHOUT logging actual FDs.
        ref = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            scan = subprocess.run(
                ["/usr/bin/fstat", "-n", "-v", "-m", str(path)],
                capture_output=True, text=True, timeout=8, check=False)
            lines = scan.stdout.splitlines()
            info.update(fstat_rc=scan.returncode, stderr=bool(scan.stderr),
                        header=bool(lines) and tuple(lines[0].split()) == _HEADER,
                        rows=min(4098, max(0, len(lines) - 1)),
                        all_rows=_all_rows(scan.stdout, st.st_dev, st.st_ino,
                            inspector_pid=os.getpid(), inspector_fd=ref).value)
            match = 0
            mismatch = 0
            malformed = 0
            for row in lines[1:4098]:
                fields = row.split()
                if len(fields) < 10 or not fields[5].isdigit():
                    malformed += 1
                elif int(fields[5]) == st.st_ino:
                    match += 1
                else:
                    mismatch += 1
            info.update(matched=min(4097, match), mismatched=min(4097, mismatch),
                        malformed=min(4097, malformed))
        finally:
            os.close(ref)
except BaseException as error:
    out["error"] = type(error).__name__
print(json.dumps(out, separators=(",", ":"), sort_keys=True))
'''
                reply = command(
                    "/bin/sh", "-c",
                    'exec 9</var/run/zapret2-lifecycle.lock; '
                    '/usr/bin/lockf -s -t 5 9 && exec "$@"',
                    "s13-disposable-readonly-fd-proof",
                    str(SERVICE.with_name("python_runtime.sh")), "-c",
                    probe, str(SERVICE.parent / "backend"), timeout=90)
                text = reply.stdout.strip()
                if len(text) > 16384:
                    text = '{"error":"diagnostic-overlong"}'
                if not text:
                    text = '{"error":"diagnostic-unavailable"}'
                print("S13_NATIVE_STOPPED_FD_DIAGNOSTIC=" + text, flush=True)
                print("S13_NATIVE_STOPPED_FD_DIAGNOSTIC_RC=" +
                      str(reply.returncode), flush=True)

            def force_start_replacement(label, predecessor, old_pid, expect_stop, prior_learning, prior_debug):
                history_before = completed_history_snapshot()
                result = subprocess.run([str(SERVICE), "start", "--force"], env=start_env,
                                        capture_output=True, text=True, timeout=420, check=False)
                record = json.loads(JOURNAL.read_bytes())
                operation = record["detail"]["id"]
                lines = result.stdout.splitlines()
                if result.returncode != 0:
                    # Report the actual failed physical boundary, not just
                    # an old stopped-epoch probe after a possible new launch.
                    # No retry, restoration, signal or Config write here.
                    evidence = {
                        "rc": result.returncode,
                        "wal_phase": record.get("phase"),
                        "same_owner": operation == predecessor["detail"]["id"],
                        "direct_predecessor": record.get("previous") == predecessor["detail"],
                        "same_candidate": record["detail"]["candidate"] == predecessor["detail"]["candidate"],
                        "config_unchanged": CONFIG.read_bytes() == saved_image,
                        "config_identity_unchanged": config_identity(CONFIG.lstat()) == saved_meta,
                        "pidfile_present": PID.exists(),
                        "monitor_pidfile_present": Path("/var/run/zapret2-supervisor-monitor.pid").exists(),
                        "candidate_epoch_present": (EPOCHS / operation).is_dir(),
                        "owned_rules_match": g04_runtime.owned_rules() == active_rules,
                        "foreign_rules_unchanged": foreign_rules() == foreign_before,
                        "status_rc": command(str(SERVICE), "status", timeout=60).returncode,
                        "markers": re.findall(
                            r"(?m)^(?:S11_FD3_FD4_TRACE=[0-9]{2}|"
                            r"S11_RUNTIME_REFUSAL_POINT=[a-z-]+:[a-z-]+|"
                            r"S11_EPOCH_REFUSAL_POINT=[a-z-]+|"
                            r"ERROR: shared Apply operation cannot advance: bound-start-preflight:[a-z-]+)$",
                            result.stderr)[-20:],
                    }
                    print("S11_NATIVE_FORCE_START_FAILURE_SCOPE=" +
                          json.dumps(evidence, sort_keys=True), flush=True)
                    if label == "STOPPED" and not evidence["pidfile_present"]:
                        stopped_source_fd_diagnostic()
                require(result.returncode == 0 and lines[-1:] == ["native-common-boot=" + operation] and
                        lines.count("native-common-stop-force=killed") == int(expect_stop) and
                        lines.count("native-common-stopped=" + predecessor["detail"]["id"]) == int(expect_stop) and
                        operation != predecessor["detail"]["id"] and record["phase"] == "committed" and
                        record["previous"] == predecessor["detail"] and
                        record["previous_manifest"] == predecessor["manifest"] and
                        record["detail"]["candidate"] == predecessor["detail"]["candidate"] and
                        CONFIG.read_bytes() == saved_image and config_identity(CONFIG.lstat()) == saved_meta and
                        g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                        "S11_NATIVE_FORCE_START_" + label + "_REFUSED:rc=" + str(result.returncode) +
                        ":" + (result.stdout + result.stderr)[-900:])
                pid = check_process(True)
                require(pid not in (None, old_pid), "S11_NATIVE_FORCE_START_PID_NOT_REPLACED")
                retired = EPOCHS / predecessor["detail"]["id"] / "learning-retirement"
                intent = retired / "intent.json"
                ready = json.loads((retired / "ready.json").read_text())
                require(ready.get("generation") == predecessor["detail"]["id"] and
                        ready.get("intent_sha256") == hashlib.sha256(intent.read_bytes()).hexdigest() and
                        (retired / "old-debug.log").stat().st_ino == prior_debug and
                        all(not Path(row["auto_inbox"]).exists() and
                            (retired / ("old-" + Path(row["auto_inbox"]).name)).is_file()
                            for row in prior_learning),
                        "S11_NATIVE_FORCE_START_RETIREMENT_NOT_TERMINAL")
                verify_completed_history(history_before, predecessor["detail"]["id"])
                print("S11_NATIVE_FORCE_START_" + label + "=PASS", flush=True)
                return operation, pid, record

            # Real kernel-stopped original with monitor still alive.
            os.kill(restart_pid, signal.SIGSTOP)
            restart_id, restart_pid, restart_wal = force_start_replacement(
                "SUSPENDED", restart_wal, restart_pid, True, restart_learning, restart_debug_inode)
            restart_learning, restart_debug_inode = schema3_receipts(restart_id, restart_pid)
            suspended_start_pid = restart_pid
            # Real partial owner: ordinary Stop cannot finish its own
            # frozen child. Explicit force Start must reuse the same actuator.
            partial_wal = JOURNAL.read_bytes()
            os.kill(restart_pid, signal.SIGSTOP)
            partial_stop = command(str(SERVICE), "stop", "--configd-receipt", timeout=120)
            require(partial_stop.returncode == 70 and
                    "qualified engine TERM timeout" in partial_stop.stderr and
                    JOURNAL.read_bytes() == partial_wal and
                    PID.read_text().strip() == str(restart_pid) and
                    g04_runtime.owned_rules() == active_rules and foreign_rules() == foreign_before,
                    "S11_NATIVE_FORCE_START_PARTIAL_FIXTURE_REFUSED")
            restart_id, restart_pid, restart_wal = force_start_replacement(
                "PARTIAL", restart_wal, restart_pid, True, restart_learning, restart_debug_inode)
            restart_learning, restart_debug_inode = schema3_receipts(restart_id, restart_pid)
            partial_start_pid = restart_pid
            # Already stopped: explicit force must be just ordinary Start.
            service_action("stop")
            check_process(False)
            restart_id, restart_pid, restart_wal = force_start_replacement(
                "STOPPED", restart_wal, restart_pid, False, restart_learning, restart_debug_inode)
            restart_learning, restart_debug_inode = schema3_receipts(restart_id, restart_pid)
            stopped_start_pid = restart_pid
            print("S11_NATIVE_FORCE_START_COMPLETED_HISTORY_RETENTION=PASS", flush=True)
            # Public negative: genuine Stop, then terminate only the next
            # fresh attested disposable child during original launch readiness.
            # Preserve the existing original FD9/FD3/FD4 path, no test hook.
            rollback_history = completed_history_snapshot()
            restart_active = {name: (ACTIVE / name).read_bytes()
                              for name in ("voice-plan.json", "dvtws.args",
                                           "auto-detect-generation.json")}
            stop_watcher.clear()
            terminated_test_pid.clear()
            watcher_errors.clear()
            watcher = threading.Thread(target=terminate_only_new_disposable_engine,
                                       args=(restart_pid, 180, restart_wal),
                                       name="s12-public-restart-early-exit", daemon=True)
            watcher.start()
            try:
                args = [str(SERVICE), "restart", "--configd-receipt"]
                with subprocess.Popen(args, env=start_env, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) as child:
                    try:
                        stdout, stderr = child.communicate(timeout=420)
                    except BaseException:
                        # Never interrupt the original Config/FD9 owner.
                        child.communicate()
                        raise
                    failed_restart = subprocess.CompletedProcess(
                        args, child.returncode, stdout, stderr)
            finally:
                stop_watcher.set()
                watcher.join(timeout=8)
            failed_wal = json.loads(JOURNAL.read_bytes())
            failure_lines = failed_restart.stdout.splitlines()
            # The original FD9 restored journal may carry the strictly typed
            # D16 event. Reuse product validation and compare EVERY other
            # field to the exact observed activating WAL before claiming GO.
            prior_activating = (observed_restart_wal[0]
                                if len(observed_restart_wal) == 1 else None)
            expected_restored = ({**prior_activating, "phase": "restored"}
                                 if prior_activating is not None else None)
            old_restored_exact = (
                expected_restored is not None and failed_wal == expected_restored)
            typed_restored_exact = False
            if (expected_restored is not None and
                    type(failed_wal.get("saved_start_failure")) is dict):
                import shared_apply_operation as original_saved_start
                try:
                    original_saved_start._validate_saved_start_failure(failed_wal)
                except original_saved_start.SharedOperationError:
                    pass
                else:
                    event = failed_wal["saved_start_failure"]
                    typed_restored_exact = (
                        event["code"] == "ENGINE_START_UNVERIFIED" and
                        event["cause"] in ("no-live-pid", "stability-unverified") and
                        event["operation_id"] == failed_wal["detail"]["id"] and
                        {key: value for key, value in failed_wal.items()
                         if key != "saved_start_failure"} == expected_restored)
            # Read-only original product verifier; never duplicate the
            # WAL's authority in the canary fixture or ignore trailing JSON.
            import status_error_original as original_status_error
            require(Path(original_status_error.__file__).resolve() ==
                    (SERVICE.parent / "backend" / "status_error_original.py").resolve(),
                    "S12_NATIVE_RESTART_ORIGINAL_DIAG_VERIFIER_UNQUALIFIED")
            native_public_failure_valid = s14_public_restart_failure_receipt(
                failure_lines, failed_wal,
                validator=original_status_error.verify_saved_start_failure_reply)
            failure_predicates = {
                "watcher_finished": not watcher.is_alive(),
                "watcher_errors_empty": not watcher_errors,
                "one_exact_new_pid": (
                    len(terminated_test_pid) == len(observed_restart_wal) == 1 and
                    terminated_test_pid[0] != restart_pid),
                "exit_rc70": failed_restart.returncode == 70,
                "one_original_stop_receipt": (
                    failure_lines.count("native-common-stopped=" + restart_id) == 1),
                "typed_public_refusal": native_public_failure_valid,
                "no_false_success": not any(line.startswith((
                    "native-common-boot=",
                    "zapret-api-lifecycle-before-v1:restart:",
                    "zapret-api-lifecycle-v1:restart:running"))
                    for line in failure_lines),
                "wal_original_restored_exact": old_restored_exact or typed_restored_exact,
            }
            rollback_good = all(failure_predicates.values())
            if not rollback_good:
                print("S12_NATIVE_PUBLIC_RESTART_FAILURE_PREDICATES=" +
                      json.dumps({
                          "checks": failure_predicates,
                          "wal_typed_failure_present": "saved_start_failure" in failed_wal,
                          "wal_typed_failure_valid_exact": typed_restored_exact,
                          "wal_old_restored_exact": old_restored_exact,
                          "receipt_line_count": len(failure_lines),
                      }, sort_keys=True), flush=True)
            if not rollback_good:
                # No automatic recovery/retry for an uncertain WAL. This
                # diagnostic reports only fixed codes and metadata counts.
                failed_id = failed_wal.get("detail", {}).get("id")
                epoch = EPOCHS / failed_id if (
                    isinstance(failed_id, str) and
                    re.fullmatch(r"[a-f0-9]{32}", failed_id)) else None
                producer_files = [p for p in PRODUCERS.iterdir()
                                  if p.name.startswith("learning-" + failed_id + "-")] if epoch else []
                require(all(not p.is_symlink() for p in producer_files),
                        "S12_NATIVE_FAILED_START_PRODUCER_SYMLINK")
                debug = PRODUCERS / "debug.log"
                status_after = command(str(SERVICE), "status", timeout=60)
                markers = re.findall(
                    r"(?m)^(?:S11_FD3_FD4_TRACE=[0-9]{2}|"
                    r"S11_EPOCH_DIAGNOSTIC=[0-2]:[A-Za-z0-9_]{1,40}:[A-Za-z0-9_]{1,80}|"
                    r"S11_ENGINE_DIAGNOSTIC=[0-2]:[A-Za-z0-9_]{1,80}|"
                    r"ERROR: original saved Start failed or outcome uncertain)$",
                    failed_restart.stderr)
                evidence = {
                    "rc": failed_restart.returncode,
                    "wal_phase": failed_wal.get("phase"),
                    "watcher": [x if x in ("new-native-pid-not-observed",
                                        "OSError", "ValueError", "TimeoutExpired")
                                else "UNKNOWN" for x in watcher_errors],
                    "observed": len(observed_restart_wal),
                    "terminated": len(terminated_test_pid),
                    "epoch_present": epoch is not None and epoch.exists(),
                    "epoch_items": len(tuple(epoch.iterdir())) if epoch and epoch.is_dir() else -1,
                    "producer_count": len(producer_files),
                    "producer_nonempty": sum(p.is_file() and p.stat().st_size > 0
                                              for p in producer_files),
                    "debug_nonempty": debug.is_file() and debug.stat().st_size > 0,
                    "status_rc": status_after.returncode,
                    "owned_rules": len(g04_runtime.owned_rules()),
                    "markers": markers[-12:],
                }
                raise RuntimeError("S12_NATIVE_PUBLIC_RESTART_FAILED_START_NOT_RESTORED:" +
                                   json.dumps(evidence, sort_keys=True))
            print("S12_NATIVE_PUBLIC_RESTART_TEST_ONLY_FRESH_SIGKILL=PASS", flush=True)
            aborted = failed_wal["detail"]["id"]
            require(aborted not in (restart_id, public_id, candidate_id) and
                    failed_wal["previous"] == restart_wal["detail"] and
                    failed_wal["previous_manifest"] == restart_wal["manifest"] and
                    failed_wal["detail"]["candidate"] == restart_wal["detail"]["candidate"] and
                    CONFIG.read_bytes() == saved_image and
                    config_identity(CONFIG.lstat()) == saved_meta and
                    {name: (ACTIVE / name).read_bytes()
                     for name in restart_active} == restart_active and
                    not (EPOCHS / aborted).exists() and
                    not any((PRODUCERS / ("learning-" + aborted + "-" +
                             str(row["native_number"]) + ".txt")).exists()
                            for row in restart_learning) and
                    not any(p.exists() or p.is_symlink() for p in (
                        ACTIVE.parent / ("." + ACTIVE.name + ".stage." + aborted),
                        ACTIVE.parent / ("." + ACTIVE.name + ".old." + aborted),
                        ACTIVE.parent / "runtime-v2-backups" / (ACTIVE.name + "-" + aborted))) and
                    not g04_runtime.owned_rules() and foreign_rules() == foreign_before,
                    "S12_NATIVE_PUBLIC_RESTART_FAILED_START_RESIDUE")
            check_process(False)
            stopped_receipts(restart_id, restart_learning, restart_debug_inode)
            verify_completed_history(rollback_history, restart_id)
            print("S12_NATIVE_PUBLIC_RESTART_ROLLBACK_HISTORY_RETENTION=PASS", flush=True)
            print("S12_NATIVE_PUBLIC_RESTART_FAILED_START_RESTORED=PASS", flush=True)
            print("S12_NATIVE_PUBLIC_RESTART_NO_FALSE_SUCCESS=PASS", flush=True)
            print("S11C_NATIVE_RESTART_TYPED_PHYSICAL_FAILURE=PASS", flush=True)

            # Reuse the actual RESTORED result of the original negative
            # Restart above. Do not repair, re-stage a saved Start manually
            # or run a second guest. The user's unchanged Apply is the only
            # action allowed to create the next linked Auto generation.
            retry_history = completed_history_snapshot()
            retry = subprocess.run(
                [str(SERVICE), "shared-apply-run", "strategies", envelope({}, saved)],
                env=owner_service_environment(), capture_output=True, text=True,
                timeout=420, check=False)
            require(retry.returncode == 0,
                    "S13_NATIVE_RESTORED_AUTO_APPLY_REFUSED:rc=" + str(retry.returncode))
            retry_id, retry_pid = committed_id(), check_process(True)
            retry_wal = json.loads(JOURNAL.read_bytes())
            require(retry.stdout.splitlines() ==
                    ["apply-decision=START", "applied-id=" + retry_id] and
                    retry_id not in (restart_id, aborted) and retry_pid is not None and
                    retry_pid not in (restart_pid, terminated_test_pid[0]) and
                    retry_wal["previous"] == restart_wal["detail"] and
                    retry_wal["previous_manifest"] == restart_wal["manifest"] and
                    retry_wal["detail"]["base"] == retry_wal["detail"]["candidate"] ==
                        restart_wal["detail"]["candidate"] and
                    retry_wal["detail"]["changed_fields"] == [] and
                    CONFIG.read_bytes() == saved_image and
                    config_identity(CONFIG.lstat()) == saved_meta and
                    g04_runtime.owned_rules() == active_rules and
                    foreign_rules() == foreign_before and not (EPOCHS / aborted).exists(),
                    "S13_NATIVE_RESTORED_AUTO_APPLY_WRONG_SUCCESSOR")
            schema3_receipts(retry_id, retry_pid)
            verify_completed_history(retry_history, restart_id)
            print("S13_NATIVE_RESTORED_AUTO_UNCHANGED_APPLY_START=PASS", flush=True)

            disable_id = retired_disable_journey(
                saved, retry_id, retry_pid, retry_wal, foreign_before,
                g04_runtime, _release_hash, (restart_id, aborted))
            return {"status": "PASS_S12_PUBLIC_BOUND_RESTART_ROLLBACK", "source_sha": head,
                    "previous_generation": ident, "generation": candidate_id,
                    "previous_pid": first_pid, "new_pid": new_pid,
                    "verified_original_queue_config_lock": True,
                    "verified_unchanged_config_before_test_edit": True,
                    "tested_editable_config_drift_stop": True,
                    "tested_original_force_intent_live_crash": True,
                    "tested_original_force_death_crash": True,
                    "tested_original_force_foreign_pid_file_refusal": True,
                    "tested_original_force_exact_stale_pid_recovery": True,
                    "verified_foreign_ipfw": True,
                    "verified_original_retired_history": True,
                    "verified_duplicate_refusal": True,
                    "physical_start_tested": True, "early_exit_rollback_tested": True,
                    "restored_start_retry_tested": True,
                    "public_start_tested": True, "public_generation": public_id,
                    "public_pid": public_pid, "restart_generation": ordinary_restart_id,
                    "restart_pid": ordinary_restart_pid, "stopped_restart_refused": True,
                    "force_restart_generation": force_id, "force_restart_pid": force_pid,
                    "force_restart_killed": True, "force_restart_stopped_refused": True,
                    "force_restart_pending_refused": True,
                    "force_start_healthy_noop": True, "force_start_pending_refused": True,
                    "force_start_config_drift_refused": True,
                    "force_start_suspended_pid": suspended_start_pid,
                    "force_start_partial_pid": partial_start_pid,
                    "force_start_stopped_pid": stopped_start_pid,
                    "force_start_completed_history_retention": True,
                    "public_restart_rollback_history_retention": True,
                    "public_restart_test_only_fresh_sigkill": True,
                    "public_restart_typed_physical_failure": True,
                    "public_restart_failed_start_restored": True,
                    "public_restart_aborted_generation": aborted,
                    "public_restart_failed_pid": terminated_test_pid[0],
                    "restored_auto_apply_start": True,
                    "restored_auto_apply_generation": retry_id,
                    "restored_auto_apply_pid": retry_pid,
                    "retired_auto_disable_save_only": True,
                    "retired_auto_disable_activated_restore": True,
                    "retired_auto_disable_generation": disable_id}
        return {"status": "PASS_S11_START_PREFLIGHT", "source_sha": head,
                "generation": ident, "verified_running_noop": True,
                "verified_stopped_preimage": True, "verified_detached_projection": True,
                "verified_borrowed_retirement_queue": True,
                "verified_original_saved_prepared_wal": True,
                "verified_original_saved_root_bound": True,
                "verified_stopped_start_proposal": True,
                "verified_original_queue_config_lock": True,
                "physical_start_tested": False}

    # A genuine first Auto Apply was not sufficient: reproduce the owner's
    # failing action while a REAL schema3 learner is already RUNNING.
    # The ordinary native FD9 path must accept both unchanged and changed
    # Settings submissions, safely retire the preceding N/debug epoch,
    # retain the saved Config, and start exactly one new real dvtws2.
    initial_generation = ident
    initial_pid = first_pid
    def running_auto_apply(fields: dict, gate: str, old_generation: str,
                           old_pid: int) -> tuple[str, int]:
        submit = envelope(fields, saved)
        attempt = subprocess.run(
            [str(SERVICE), "shared-apply-run", "strategies", submit],
            env=owner_service_environment(), capture_output=True, text=True,
            timeout=420, check=False)
        # Retain the actual public behavior before asserting the historical
        # lifecycle expectation. A new immutable owner may not be bypassed.
        state = json.loads(JOURNAL.read_bytes())
        print("CANARY_RUNNING_AUTO_DISPATCH=" + json.dumps({
            "case": gate, "rc": attempt.returncode,
            "phase": state.get("phase") if state.get("phase") in
                ("committed", "prepared", "activating", "activated", "restored", "requires-review") else "other",
            "bound": "manifest" in state,
            "original_generation": state.get("detail", {}).get("id") == old_generation,
            "applied": bool(re.search(r"(?m)^applied-id=[0-9a-f]{32}$", attempt.stdout)),
            "old_pidfile_present": PID.is_file() and not PID.is_symlink(),
        }, sort_keys=True), flush=True)
        require(attempt.returncode == 0 and
                re.search(r"(?m)^applied-id=[0-9a-f]{32}$", attempt.stdout),
                "CANARY_RUNNING_SCHEMA3_" + gate + "_APPLY_REFUSED:rc=" +
                str(attempt.returncode) + ":" +
                (attempt.stdout + attempt.stderr)[-700:])
        new_generation = committed_id()
        new_pid = check_process(True)
        require(new_pid is not None and
                new_pid != old_pid and new_generation != old_generation,
                "CANARY_RUNNING_SCHEMA3_" + gate + "_OWNER_NOT_REPLACED")
        # The original Stop must durably retire the preceding learning
        # sources before a new generation may own the same native paths.
        old_retired = EPOCHS / old_generation / "learning-retirement"
        require((old_retired / "intent.json").is_file() and
                (old_retired / "ready.json").is_file() and
                not (old_retired / "ready.json").is_symlink(),
                "CANARY_RUNNING_SCHEMA3_" + gate + "_OLD_EPOCH_NOT_TERMINAL")
        return new_generation, new_pid

    # Unchanged RUNNING Apply was already attested above, retaining the
    # original owner. The next changed Apply remains a separate required
    # positive acceptance case; never infer its success from NO_CHANGE.
    learning, debug_inode = schema3_receipts(ident, first_pid)
    require(ET.fromstring(CONFIG.read_bytes()).findtext(
                "./OPNsense/Zapret/hostlist/mode") == "auto",
            "CANARY_RUNNING_SCHEMA3_UNCHANGED_MODE_DRIFT")

    # A valid but harmless persisted preference change exercises the
    # other failed GUI case without changing WAN, profiles or target mode.
    ident, first_pid = running_auto_apply(
        {"general": {"autorestart": "daily"}}, "EDITED", ident, first_pid)
    learning, debug_inode = schema3_receipts(ident, first_pid)
    require(ET.fromstring(CONFIG.read_bytes()).findtext(
                "./OPNsense/Zapret/general/autorestart") == "daily",
            "CANARY_RUNNING_SCHEMA3_EDITED_CONFIG_NOT_SAVED")
    # S13: use the genuine daily preference committed by the existing
    # real edited Strategies Apply above. Never patch Config to fake the
    # schedule. The cron action must reuse operator's original FD9 bound
    # Restart and create exactly one new linked owner.
    def scheduled_tick(interval: str) -> subprocess.CompletedProcess:
        require(interval in ("daily", "hourly"), "S13_NATIVE_INTERVAL_UNTRUSTED")
        return subprocess.run([str(SERVICE), "auto-restart-tick", interval],
                              env=owner_service_environment(), capture_output=True,
                              text=True, timeout=420, check=False)

    daily_config = CONFIG.read_bytes()
    scheduled_wal = JOURNAL.read_bytes()
    scheduled_rules = g04_runtime.owned_rules()
    not_due = scheduled_tick("hourly")
    require(not_due.returncode == 0 and
            not_due.stdout.splitlines() == ["auto-restart=not-due"] and
            not_due.stderr == "" and
            CONFIG.read_bytes() == daily_config and
            JOURNAL.read_bytes() == scheduled_wal and
            check_process(True) == first_pid and
            g04_runtime.owned_rules() == scheduled_rules,
            "S13_NATIVE_AUTO_RESTART_NOT_DUE_CHANGED_OWNER")
    print("S13_NATIVE_AUTO_RESTART_NOT_DUE_NOOP=PASS", flush=True)

    previous_scheduled_id, previous_scheduled_pid = ident, first_pid
    previous_scheduled_learning, previous_scheduled_debug = learning, debug_inode
    scheduled = scheduled_tick("daily")
    ident, first_pid = committed_id(), check_process(True)
    schedule_lines = scheduled.stdout.splitlines()
    require(scheduled.returncode == 0 and first_pid is not None and
            previous_scheduled_id != ident and previous_scheduled_pid != first_pid and
            schedule_lines.count("native-common-stopped=" + previous_scheduled_id) == 1 and
            schedule_lines.count("native-common-boot=" + ident) == 1 and
            schedule_lines.count("auto-restart=completed") == 1 and
            schedule_lines[-1] == "auto-restart=completed" and
            CONFIG.read_bytes() == daily_config,
            "S13_NATIVE_AUTO_RESTART_BOUND_RESTART_REFUSED:rc=" +
            str(scheduled.returncode) + ":" + scheduled.stderr[-500:])
    stopped_receipts(previous_scheduled_id, previous_scheduled_learning,
                     previous_scheduled_debug)
    learning, debug_inode = schema3_receipts(ident, first_pid)
    print("S13_NATIVE_AUTO_RESTART_BOUND_RESTART=PASS", flush=True)

    # Even a DUE tick must not boot a deliberately STOPPED owner.
    service_action("stop")
    check_process(False)
    stopped_receipts(ident, learning, debug_inode)
    stopped_scheduled_wal = JOURNAL.read_bytes()
    stopped_tick = scheduled_tick("daily")
    require(stopped_tick.returncode == 0 and
            stopped_tick.stdout.splitlines() == ["auto-restart=stopped"] and
            JOURNAL.read_bytes() == stopped_scheduled_wal and
            CONFIG.read_bytes() == daily_config and
            not g04_runtime.owned_rules() and check_process(False) is None,
            "S13_NATIVE_AUTO_RESTART_STOPPED_AUTOSTARTED")
    print("S13_NATIVE_AUTO_RESTART_STOPPED_NOOP=PASS", flush=True)

    # Only an explicit operator Start may leave the accepted STOPPED state.
    stopped_id = ident
    service_action("start")
    ident, first_pid = committed_id(), check_process(True)
    require(first_pid is not None and stopped_id != ident and
            CONFIG.read_bytes() == daily_config,
            "S13_NATIVE_OPERATOR_START_AFTER_STOPPED_REFUSED")
    learning, debug_inode = schema3_receipts(ident, first_pid)
    print("S13_NATIVE_OPERATOR_START_AFTER_SCHEDULED_STOPPED=PASS", flush=True)

    # Return the original user preference before the ordinary lifecycle
    # Stop/Boot/Restart test, and attest the third safe transition.
    ident, first_pid = running_auto_apply(
        {"general": {"autorestart": "off"}}, "RESTORED", ident, first_pid)
    learning, debug_inode = schema3_receipts(ident, first_pid)
    saved_root = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    require(saved_root is not None and
            saved_root.findtext("general/autorestart") == "off" and
            saved_root.findtext("general/waninterface") == "lo0" and
            saved_root.findtext("hostlist/mode") == "auto",
            "CANARY_RUNNING_SCHEMA3_ORIGINAL_MODEL_NOT_RESTORED")

    # Operator-authorized Stop only, no SIGSTOP/SIGCONT, no second daemon.
    service_action("stop")
    check_process(False)
    stopped_receipts(ident, learning, debug_inode)
    require(committed_id() == ident, "CANARY_STOP_CHANGED_FD9_GENERATION")

    # The original Boot code deliberately creates a fresh operation/epoch
    # from the SAME persisted Config after terminal old-generation retirement.
    # Reusing a stopped PID/birth or the first generation ID would be unsafe.
    saved_model = ET.tostring(saved_root, encoding="utf-8")
    service_action("start")
    boot_pid = check_process(True)
    boot_id = committed_id()
    require(boot_pid is not None and boot_pid != first_pid and
            boot_id != ident and
            ET.tostring(ET.fromstring(CONFIG.read_bytes()).find(
                "./OPNsense/Zapret"), encoding="utf-8") == saved_model,
            "CANARY_BOOT_NEW_FD9_OWNER_DID_NOT_PRESERVE_SAVED_CONFIG")
    boot_learning, boot_debug_inode = schema3_receipts(boot_id, boot_pid)
    service_action("restart")
    restart_pid = check_process(True)
    restart_id = committed_id()
    require(restart_pid is not None and restart_pid != boot_pid and
            restart_id not in {ident, boot_id} and
            ET.tostring(ET.fromstring(CONFIG.read_bytes()).find(
                "./OPNsense/Zapret"), encoding="utf-8") == saved_model,
            "CANARY_RESTART_NEW_FD9_OWNER_DID_NOT_PRESERVE_SAVED_CONFIG")
    restart_learning, restart_debug_inode = schema3_receipts(
        restart_id, restart_pid)
    service_action("stop")
    check_process(False)
    stopped_receipts(restart_id, restart_learning, restart_debug_inode)
    require(committed_id() == restart_id,
            "CANARY_FINAL_STOP_LOST_LAST_SAVED_OWNER")
    return {
        "status": "PASS_TZ6V4_DISPOSABLE_REAL_SCHEMA3_APPLY_STOP_BOOT_RESTART",
        "source_sha": head, "initial_generation": ident,
        "boot_generation": boot_id, "restart_generation": restart_id,
        "real_engine_start_pid": first_pid,
        "real_engine_boot_pid": boot_pid,
        "real_engine_restart_pid": restart_pid,
        "native_learning_profiles": len(learning),
        "original_fd9_config_and_p2c_process": True,
        "terminal_n_debug_retirement": True,
        "running_unchanged_apply": True,
        "running_edited_apply": True,
        "running_original_preference_restored": True,
        "pre_existing_generation": initial_generation,
        "pre_existing_pid": initial_pid,
        "new_epoch_on_boot_and_restart": True,
        "one_engine_at_each_active_checkpoint": True,
        "real_isp_positive_attribution_tested": False,
        "powerloss_recovery_tested": False,
        "owner_firewall_touched": False,
    }


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return 0
    if sys.argv[1:] not in (["--native"], ["--native-crash"], ["--native-start-preflight"], ["--native-start-physical"], ["--native-stopped-p2c"], ["--native-stopped-list"], ["--native-static-ipv6-wan"], ["--native-static-ipv6-wan-change"], ["--native-first-on-list"], ["--native-reusable-auto"], ["--native-auto-no-change"], ["--native-reusable-list"], ["--native-known-reload-check"], ["--native-reusable-remove"], ["--native-remove-recovery"], ["--native-remove-http"], ["--native-retired-disable"], ["--native-retired-enable"], ["--native-retired-enable-saved"], ["--native-retired-auto-change"], ["--native-retired-auto-change-recovery"], ["--native-running-auto-change"], ["--native-reusable-running-auto-diagnostic"], ["--native-reusable-running-auto-change"], ["--native-running-auto-recovery-prepared"], ["--native-running-auto-recovery-late"], ["--native-running-auto-recovery-retry"], ["--native-running-auto-recovery-reboot-prepare"], ["--native-running-auto-recovery-reboot-verify"]):
        print("TZ6V4_SCHEMA3_NATIVE=REFUSED_INVALID_COMMAND", file=sys.stderr)
        return 2
    try:
        if sys.argv[1:] == ["--native-running-auto-recovery-reboot-verify"]:
            record = verify_running_auto_reboot()
            print("TZ6V4_SCHEMA3_NATIVE=" + json.dumps(record, sort_keys=True))
            return 0
        record = execute(crash=sys.argv[1:] == ["--native-crash"],
                         start_preflight=sys.argv[1:] == ["--native-start-preflight"],
                         start_physical=sys.argv[1:] == ["--native-start-physical"],
                         stopped_p2c=sys.argv[1:] == ["--native-stopped-p2c"],
                         stopped_list=sys.argv[1:] == ["--native-stopped-list"],
                         wan_only=sys.argv[1:] in (["--native-static-ipv6-wan"], ["--native-static-ipv6-wan-change"]),
                         wan_change_only=sys.argv[1:] == ["--native-static-ipv6-wan-change"],
                          first_on=sys.argv[1:] == ["--native-first-on-list"],
                          reusable_auto=sys.argv[1:] == ["--native-reusable-auto"],
                         auto_no_change=sys.argv[1:] == ["--native-auto-no-change"],
                         reusable_list=sys.argv[1:] == ["--native-reusable-list"],
                         known_only=sys.argv[1:] == ["--native-known-reload-check"],
                         reusable_remove=sys.argv[1:] == ["--native-reusable-remove"],
                         remove_recovery=sys.argv[1:] == ["--native-remove-recovery"],
                         remove_http=sys.argv[1:] == ["--native-remove-http"],
                         retired_disable=sys.argv[1:] == ["--native-retired-disable"],
                         retired_enable=sys.argv[1:] in (["--native-retired-enable"], ["--native-retired-enable-saved"]),
                         retired_enable_saved=sys.argv[1:] == ["--native-retired-enable-saved"],
                         retired_auto_change=sys.argv[1:] in (["--native-retired-auto-change"], ["--native-retired-auto-change-recovery"]),
                         retired_auto_change_recovery=sys.argv[1:] == ["--native-retired-auto-change-recovery"],
                         running_auto_change=sys.argv[1:] in (["--native-running-auto-change"],
                             ["--native-reusable-running-auto-diagnostic"], ["--native-reusable-running-auto-change"],
                             ["--native-running-auto-recovery-prepared"], ["--native-running-auto-recovery-late"], ["--native-running-auto-recovery-retry"], ["--native-running-auto-recovery-reboot-prepare"]),
                         running_auto_diagnostic=sys.argv[1:] == ["--native-reusable-running-auto-diagnostic"],
                         running_auto_reusable=sys.argv[1:] == ["--native-reusable-running-auto-change"],
                         running_auto_recovery_fault=sys.argv[1:] in (["--native-running-auto-recovery-prepared"], ["--native-running-auto-recovery-late"], ["--native-running-auto-recovery-retry"], ["--native-running-auto-recovery-reboot-prepare"]),
                         running_auto_recovery_late=sys.argv[1:] == ["--native-running-auto-recovery-late"],
                         running_auto_recovery_retry=sys.argv[1:] == ["--native-running-auto-recovery-retry"],
                         running_auto_recovery_reboot=sys.argv[1:] == ["--native-running-auto-recovery-reboot-prepare"])
    except (Refused, OSError, ValueError, KeyError, TypeError,
            ET.ParseError, subprocess.TimeoutExpired) as error:
        print("TZ6V4_SCHEMA3_NATIVE=REFUSED:" + str(error), file=sys.stderr)
        return 2
    print("TZ6V4_SCHEMA3_NATIVE=" + json.dumps(record, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
