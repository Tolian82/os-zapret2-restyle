#!/usr/bin/env python3
"""G08 S2: real Standard and Extended Lab BEFORE any ordinary Zapret2 Start.

ONE disposable OPNsense 26.7: G05 authentic WAN Save without upstream,
G03 authentic upstream setup while STOPPED, then two real stock HTTPS Lab
jobs. Never start the normal service to prepare this witness.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
CONFIG = Path("/conf/config.xml")
ENGINE = Path("/usr/local/etc/zapret2/binaries/my/dvtws2")
PID = Path("/var/run/dvtws2.pid")
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")
ACTIVE = Path("/usr/local/etc/zapret2/runtime-v2")
LAB_PATH = "/api/zapret/strategy_lab/"
TARGET = "yandex.ru"
OWNED = re.compile(r"^19(?:0[0-9]{2}|1(?:0[0-9]|[12][0-9]|3[01]))\s")
JOB = re.compile(r"job\.[A-Za-z0-9]{4,40}\Z")
TIMEOUT_SECONDS = 440

# One disposable guest; only the original Lab 19100..19131 may be active.
S14_LAB_RANGE = frozenset(range(19100, 19132))


def s14_lab_rule_numbers(rows):
    observed = set()
    for row in rows:
        first = row.split(None, 1)
        if (len(first) != 2 or not first[0].isascii() or
                not first[0].isdecimal() or len(first[0]) > 5):
            raise ValueError("S14_LAB_NATIVE_IPFW_ROW_UNQUALIFIED")
        number = int(first[0])
        if not 0 <= number <= 65535:
            raise ValueError("S14_LAB_NATIVE_IPFW_NUMBER_UNQUALIFIED")
        observed.add(number)
    return observed


def s14_observe_active_lab_rules(stop_event, state):
    """Read-only /sbin/ipfw list; no FD9, firewall write, or process signals."""
    while not stop_event.is_set():
        try:
            result = command("/sbin/ipfw", "-q", "list", timeout=8)
            # ipfw may be physically unloaded before original Lab starts.
            if result.returncode != 0 and not result.stdout.strip():
                stop_event.wait(0.12)
                continue
            if result.returncode != 0:
                state["inspection_failed"] = True
                return
            numbers = s14_lab_rule_numbers(result.stdout.splitlines())
            state["samples"] += 1
            state["seen_lab"].update(numbers & S14_LAB_RANGE)
            if numbers - S14_LAB_RANGE - {65535}:
                state["foreign_rule_seen"] = True
                return
        except (OSError, ValueError, subprocess.TimeoutExpired):
            state["inspection_failed"] = True
            return
        stop_event.wait(0.12)


class Refusal(RuntimeError):
    pass


def need(ok, message):
    if not ok:
        raise Refusal(message)


def module(name):
    spec = importlib.util.spec_from_file_location(
        "g08_" + name.replace("-", "_").replace(".", "_"),
        ROOT / name)
    target = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(target)
    return target


def command(*argv, timeout=30):
    return subprocess.run(list(argv), check=False, capture_output=True,
                          text=True, timeout=timeout)


def observed_rules():
    result = command("/sbin/ipfw", "-q", "list", timeout=15)
    # IPFW may be unloaded until Lab loads it. Native 71 is not a rule.
    if result.returncode and not result.stdout.strip():
        return None
    need(result.returncode == 0, "G08_IPFW_CANNOT_BE_INSPECTED")
    return result.stdout.splitlines()


def partition_rules(rows):
    if rows is None:
        return [], []
    return ([line for line in rows if OWNED.match(line)],
            [line for line in rows if not OWNED.match(line)])


def state(web, expected):
    record = web.api("POST", "/api/zapret/service/runtime")
    need(record.get("status") == "ok" and
         record.get("installed") is True and record.get("busy") is False and
         record.get("service") == expected and
         record.get("setup") == "ready" and
         record.get("version") == "v1.0.7" and
         "reason" not in record,
         "G08_GENUINE_NATIVE_STATUS_NOT_" + expected.upper())


def stopped_truth(web, saved, foreign_before):
    state(web, "stopped")
    result = command(str(SERVICE), "status")
    need(result.returncode == 1 and "not running" in result.stdout,
         "G08_NATIVE_SERVICE_NOT_STOPPED")
    need(all(not p.exists() and not p.is_symlink() for p in
             (PID, JOURNAL, ACTIVE)) and
         CONFIG.read_bytes() == saved,
         "G08_LAB_CHANGED_SAVED_CONFIG_OR_NORMAL_PID")
    ps = command("/bin/ps", "-ax", "-o", "command=")
    need(ps.returncode == 0 and
         not any(line.startswith(str(ENGINE)) for line in ps.stdout.splitlines()),
         "G08_LAB_LEFT_REAL_DVTWS_ENGINE")
    owned, foreign = partition_rules(observed_rules())
    need(not owned, "G08_LAB_LEFT_19000_19131_IPFW")
    # The kernel's default allow line may first appear when Lab loads IPFW.
    if foreign_before:
        need(foreign == foreign_before, "G08_LAB_CHANGED_FOREIGN_IPFW")
    else:
        need(all(row.startswith("65535 ") for row in foreign),
             "G08_LAB_ADDED_UNOWNED_FIREWALL_RULES")


def stage(result, number):
    stages = result.get("stages")
    need(isinstance(stages, list) and len(stages) < 64,
         "G08_TERMINAL_STAGES_MISSING")
    entries = [row for row in stages if isinstance(row, dict) and
               row.get("number") == number]
    need(len(entries) == 1, "G08_MISSING_NATIVE_STAGE_" + number)
    return entries[0]


def terminal(result, job, mode, language):
    need(result.get("job_id") == job and
         result.get("state") == "completed" and
         result.get("current_stage") == "99" and
         result.get("initial_service_state") == "STOPPED" and
         result.get("mode") == mode and
         result.get("target") == TARGET and
         result.get("target_type") == "domain" and
         result.get("ipv6_enabled") is False,
         "G08_TERMINAL_NOT_PRESTART_" + mode.upper())
    # Same genuine public verified-TLS control used by accepted Stage5
    # running-service job. It may legitimately be accessible before search:
    # do NOT claim Strategy Search/Stage-50 or DPI bypass in that branch.
    need(result.get("outcome") == "TARGET_ACCESSIBLE" and
         stage(result, "50").get("status") == "SKIPPED",
         "G08_REAL_BASELINE_NOT_ACCESSIBLE_" + mode.upper())
    # S03c2 requires stage99 terminal evidence as well as Stage90 recovery.
    for n in ("00", "10", "20", "30", "40", "90", "99"):
        need(stage(result, n).get("status") == "PASS",
             "G08_NATIVE_STAGE_" + n + "_FAILED_" + mode.upper())
    restoration = result.get("restoration")
    need(isinstance(restoration, dict) and
         restoration.get("verified") is True and
         restoration.get("initial_state") == "STOPPED" and
         restoration.get("final_state") == "STOPPED" and
         restoration.get("strategy_unchanged") is True and
         restoration.get("temporary_runtime_clean") is True,
         "G08_NATIVE_STAGE90_STOPPED_NOT_VERIFIED_" + mode.upper())
    network = result.get("network")
    baseline = result.get("baseline")
    need(isinstance(network, dict) and network.get("ipv4") == "available" and
         isinstance(baseline, dict) and
         baseline.get("all_accessible") is True and
         baseline.get("target") == TARGET,
         "G08_NATIVE_EXTERNAL_TLS_CONTROL_NOT_QUALIFIED")
    return {"mode": mode, "language": language, "job_id": job,
            "outcome": result["outcome"], "restore": "STOPPED",
            "stage30": "PASS", "stage40": "PASS",
            "stage90": "PASS", "stage99": "PASS",
            "stage50_search_performed": False}


def poll(web, job, mode, language):
    deadline = time.monotonic() + TIMEOUT_SECONDS
    failures = 0
    while time.monotonic() < deadline:
        try:
            response = web.api("POST", LAB_PATH + "status", {"job_id": job})
        except (OSError, RuntimeError, ValueError):
            failures += 1
            need(failures < 3, "G08_READONLY_JOB_STATUS_UNAVAILABLE")
            time.sleep(2)
            continue
        failures = 0
        need(isinstance(response, dict) and response.get("job_id") == job,
             "G08_JOB_STATUS_WRONG_ID")
        current = response.get("state")
        need(current in ("queued", "running", "cancel_requested",
                         "completed", "error"),
             "G08_JOB_UNTRUSTED_STATE")
        if current in ("completed", "error"):
            return terminal(web.api("POST", LAB_PATH + "result",
                                    {"job_id": job}), job, mode, language)
        time.sleep(2)
    raise Refusal("G08_NATIVE_JOB_TIMED_OUT_" + mode.upper())


def run_job(web, mode, language, saved, foreign):
    need(web.api("POST", LAB_PATH + "status", {"job_id": "@active"}).get("status")
         == "idle", "G08_PREVIOUS_JOB_STILL_ACTIVE")
    job = None
    finished = False
    witness_enabled = os.environ.get("ZAPRET2_S14_LAB_IPFW_ACTIVE_WITNESS") == "1"
    if witness_enabled:
        need(os.environ.get("GITHUB_ACTIONS") == "true" and
             os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
             os.environ.get("ZAPRET2_G08_NATIVE_PRESTART") == "1" and
             os.geteuid() == 0 and os.uname().sysname == "FreeBSD" and
             Path("/usr/local/opnsense").is_dir(),
             "S14_LAB_RANGE_DISPOSABLE_ONLY")
        before_rules = observed_rules()
        before_numbers = s14_lab_rule_numbers(before_rules or [])
        need(before_numbers <= {65535}, "S14_LAB_RANGE_INITIAL_IPFW_NOT_PRISTINE")
        witness_state = {"samples": 0, "seen_lab": set(),
                         "foreign_rule_seen": False, "inspection_failed": False}
        witness_stop = threading.Event()
        witness_thread = threading.Thread(
            target=s14_observe_active_lab_rules, args=(witness_stop, witness_state),
            name="s14-readonly-native-ipfw", daemon=True)
        witness_thread.start()
    try:
        started = web.api("POST", LAB_PATH + "start", {
            "target": TARGET, "mode": mode, "language": language,
            "enable_quic": "0", "ipv6_enabled": "0",
        })
        need(started.get("status") == "ok" and
             started.get("state") == "queued" and
             isinstance(started.get("job_id"), str) and
             JOB.fullmatch(started["job_id"]) is not None,
             "G08_PRESTART_JOB_NOT_CREATED_" + mode.upper())
        job = started["job_id"]
        report = poll(web, job, mode, language)
        finished = True
    finally:
        if witness_enabled:
            witness_stop.set()
            witness_thread.join(timeout=12)
        if job is not None and not finished:
            try:
                web.api("POST", LAB_PATH + "cancel", {"job_id": job})
            except (RuntimeError, OSError):
                pass
            # A failed or ambiguous job stays a native failure: never
            # label a cancel request as verified recovery.
    need(web.api("POST", LAB_PATH + "status", {"job_id": "@active"}).get("status")
         == "idle", "G08_JOB_ACTIVE_POINTER_NOT_RELEASED")
    stopped_truth(web, saved, foreign)
    if witness_enabled:
        observed_at_least_one = bool(witness_state["seen_lab"])
        positive = (
            not witness_thread.is_alive() and
            witness_state["samples"] > 0 and observed_at_least_one and
            not witness_state["foreign_rule_seen"] and
            not witness_state["inspection_failed"])
        print("S14_NATIVE_LAB_ACTIVE_RANGE_READONLY=" +
              json.dumps({
                  "mode": mode,
                  "observed_active_lab_rule": observed_at_least_one,
                  "observed_numbers": sorted(witness_state["seen_lab"]),
                  "samples": witness_state["samples"],
                  "foreign_rule_seen": witness_state["foreign_rule_seen"],
                  "inspection_failed": witness_state["inspection_failed"],
                  "thread_finished": not witness_thread.is_alive(),
                  "initial_no_foreign": before_numbers <= {65535},
                  "after_stopped": True,
              }, sort_keys=True), flush=True)
        need(positive, "S14_NATIVE_LAB_ACTIVE_RANGE_NOT_PROVEN_" + mode.upper())
        print("S14_NATIVE_LAB_ACTIVE_RANGE_" + mode.upper() + "=PASS", flush=True)
    return report


def self_test():
    # Parser boundary: native default policy can expose the orphan counter
    # at 65535. Never treat 19099, 19132, 19140 or 65534 as Lab-owned.
    need(s14_lab_rule_numbers([
        "19100 count ip from any to any", "19131 count ip from any to any",
        "65535 allow ip from any to any",
        "65535 count ip from any to any not // orphaned dynamic states counter",
    ]) == {19100, 19131, 65535}, "S14_LAB_RANGE_SELF_TEST_VALID")
    for n in (18999, 19000, 19099, 19132, 19139, 19140, 19200, 65534):
        need(n not in S14_LAB_RANGE, "S14_LAB_RANGE_SELF_TEST_FOREIGN")
    need(min(S14_LAB_RANGE) == 19100 and max(S14_LAB_RANGE) == 19131,
         "S14_LAB_RANGE_SELF_TEST_LIMITS")
    known = {"job_id": "job.Abc123", "state": "completed",
             "outcome": "TARGET_ACCESSIBLE", "current_stage": "99",
             "initial_service_state": "STOPPED", "mode": "standard",
             "target": TARGET, "target_type": "domain", "ipv6_enabled": False,
             "network": {"ipv4": "available"},
             "baseline": {"all_accessible": True, "target": TARGET},
             "restoration": {"verified": True, "initial_state": "STOPPED",
                             "final_state": "STOPPED", "strategy_unchanged": True,
                             "temporary_runtime_clean": True},
             "stages": [{"number": n, "status": ("SKIPPED" if n == "50" else "PASS")}
                        for n in ("00", "10", "20", "30", "40", "50", "90", "99")]}
    need(terminal(known, "job.Abc123", "standard", "en")["restore"] == "STOPPED",
         "G08_SOURCE_POSITIVE_NOT_VERIFIED")
    for fake in (
        {**known, "initial_service_state": "RUNNING"},
        {**known, "outcome": "ERROR"},
        {**known, "restoration": {**known["restoration"], "verified": False}},
        {**known, "stages": [{**x, "status": "FAIL"} if x["number"] == "90" else x
                             for x in known["stages"]]},
        {**known, "stages": [{**x, "status": "FAIL"} if x["number"] == "99" else x
                             for x in known["stages"]]},
        {**known, "mode": "extended"},
    ):
        try:
            terminal(fake, "job.Abc123", "standard", "en")
        except Refusal:
            continue
        raise AssertionError("G08_UNVERIFIED_NATIVE_JOB_ACCEPTED")
    print("G08_PRESTART_NATIVE_SOURCE=PASS")



def verify_native_release(g03, phase):
    """Require the same exact post-make binding as standalone G03."""
    release = g03.STATE / "runtime.release"
    need(ENGINE.is_file() and not ENGINE.is_symlink() and
         os.access(ENGINE, os.X_OK),
         "S03C2_G03_NATIVE_ENGINE_MISSING_" + phase)
    git = "/usr/local/bin/git"
    current = command(git, "-C", str(g03.ROOT), "rev-parse", "HEAD")
    tagged = command(git, "-C", str(g03.ROOT), "rev-parse",
                     "refs/tags/v1.0.7^{commit}")
    commit = current.stdout.strip()
    need(current.returncode == 0 and tagged.returncode == 0 and
         re.fullmatch(r"[0-9a-f]{40}", commit) is not None and
         commit == tagged.stdout.strip(),
         "S03C2_G03_NATIVE_TAG_NOT_EXACT_" + phase)
    expected = (f"v1.0.7\ncommit={commit}\n"
                f"engine_sha256={hashlib.sha256(ENGINE.read_bytes()).hexdigest()}\n"
                ).encode("ascii")
    need(release.is_file() and not release.is_symlink() and
         release.read_bytes() == expected,
         "S03C2_G03_RELEASE_MARKER_NOT_NATIVE_" + phase)
    need(all(not p.exists() and not p.is_symlink() for p in
             (Path(str(g03.ROOT) + ".first-install"),
              g03.STATE / "first-install.intent",
              g03.STATE / "runtime-rollback")),
         "S03C2_G03_SETUP_RESIDUE_" + phase)
    print("G08_G03_BUILD_BOUND_" + phase + "=PASS", flush=True)
    return commit


def actual_g03_upstream_install_without_ordinary_start(g03):
    """Reuse G03's stock configd setup/reinstall, never its five-list Start.

    G03.main() intentionally continues with five_hostlist_native_apply(),
    which starts and restarts dvtws2. An authentic *pre-first-Start* G08
    must call the same production G03 dispatch/poll functions, but stop at
    two verified upstream installs without invoking that later test.
    """
    need(not ENGINE.exists() and not ENGINE.is_symlink() and
         not PID.exists() and not JOURNAL.exists(),
         "S03C2_G03_STARTED_WITH_AN_ORDINARY_OWNER")
    need(all(not p.exists() and not p.is_symlink() for p in
             (ACTIVE, g03.STATE / "runtime.release",
              g03.STATE / "first-install.intent",
              g03.STATE / "runtime-rollback")),
         "S03C2_G03_NOT_PRISTINE_PRESTART")
    initial_config = CONFIG.read_bytes()
    initial_ipfw = observed_rules()
    before_templates = g03.native_template_snapshot()
    initial = g03.status()
    need(initial.get("installed") == "0" and
         initial.get("busy") == "0",
         "S03C2_G03_ENGINE_ALREADY_INSTALLED")
    # Preserve the STOCK G03 bounded, redacted failure witness on this
    # disposable guest. Native setup failure must never be relabelled
    # as successful G08 restoration or silently retried under new runtime.
    # The original installer still clones, verifies and compiles the
    # actual selected tag; only the disposable release-list metadata is
    # seeded, using the already accepted stable-cache helper.
    cache = module("stage5-native-protected-update.py")
    cache.seed_qualified_stable_tag_for_disposable_guest(g03, prestart_lab=True)
    try:
        first = g03.dispatch_and_poll()
    except g03.Refusal:
        g03.bounded_disposable_failure_evidence()
        raise Refusal("S03C2_G03_FIRST_CONFIGD_INSTALL_REFUSED") from None
    first_commit = verify_native_release(g03, "FIRST")
    need(CONFIG.read_bytes() == initial_config and
         observed_rules() == initial_ipfw and
         all(not p.exists() and not p.is_symlink() for p in
             (PID, JOURNAL, ACTIVE)),
         "S03C2_G03_FIRST_INSTALL_CHANGED_CONFIG_IPFW_OR_RUNTIME")
    try:
        second = g03.dispatch_and_poll()
    except g03.Refusal:
        g03.bounded_disposable_failure_evidence()
        raise Refusal("S03C2_G03_SAME_RELEASE_REINSTALL_REFUSED") from None
    need(second == first and first.get("installed") == "1" and
         first.get("setup") == "ready" and
         first.get("service") == "stopped" and
         first.get("version") == "v1.0.7",
         "S03C2_G03_INSTALLED_UPSTREAM_NOT_STOPPED")
    need(ENGINE.is_file() and not ENGINE.is_symlink() and
         CONFIG.read_bytes() == initial_config and
         observed_rules() == initial_ipfw and
         all(not p.exists() and not p.is_symlink() for p in
             (PID, JOURNAL, ACTIVE)),
         "S03C2_G03_INSTALL_CHANGED_CONFIG_IPFW_OR_RUNTIME")
    need(verify_native_release(g03, "REINSTALL") == first_commit,
         "S03C2_G03_REINSTALL_CHANGED_TAG_COMMIT")
    for name, old_hash in before_templates.items():
        candidate = g03.ROOT / name
        need(candidate.is_file() and not candidate.is_symlink() and
             g03.hashlib.sha256(candidate.read_bytes()).hexdigest() == old_hash,
             "S03C2_G03_CHANGED_EXISTING_STOCK_TEMPLATE")
    ps = command("/bin/ps", "-ax", "-o", "command=")
    need(ps.returncode == 0 and
         not any(line.startswith(str(ENGINE))
                 for line in ps.stdout.splitlines()),
         "S03C2_G03_LEFT_ORDINARY_ENGINE_PROCESS")
    print("S03C2_G03_NATIVE_INSTALL_ONLY_BEFORE_FIRST_START=PASS", flush=True)


def execute(*, pristine_only=False, committed=None):
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G08_NATIVE_PRESTART") == "1" and
         os.geteuid() == 0 and os.uname().sysname == "FreeBSD" and
         Path("/usr/local/opnsense").is_dir(),
         "G08_ONE_DISPOSABLE_OPNSENSE_ROOT_REQUIRED")
    head = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
    need(re.fullmatch(r"[a-f0-9]{40}", head) is not None,
         "G08_EXACT_GITHUB_SOURCE_ID_REQUIRED")
    g05 = module("stage2-opnsense-g05-wan-save.py")
    g03 = module("stage2-opnsense-g03-first-install.py")
    voice = module("stage2-opnsense-real-native-voice-http.py")
    # G05 builds the real Mk archive, proves no-WAN precedence, then SAVES
    # a real WAN with genuinely no upstream or ordinary engine Start.
    g05.main(prestart_lab=True)
    need(not ENGINE.exists() and not JOURNAL.exists(),
         "G08_G05_DID_NOT_LEAVE_NEVER_STARTED_RUNTIME")
    # G03.main() includes a *separate* legacy five-list Start/Restart
    # acceptance and cannot be called here. Use the real stock configd
    # install/reinstall via G03's existing native dispatch/poll functions.
    actual_g03_upstream_install_without_ordinary_start(g03)
    need(ENGINE.is_file() and not ENGINE.is_symlink() and
         not JOURNAL.exists() and not PID.exists(),
         "G08_G03_ENGINE_NOT_CLEAN_STOPPED_PRESTART")
    initial = CONFIG.read_bytes()
    model = ET.fromstring(initial).find("./OPNsense/Zapret")
    need(model is not None and model.findtext("general/enabled") == "0" and
         model.findtext("general/waninterface") == "wan" and
         not (model.findtext("strategy/trafficargs") or "") and
         not (model.findtext("hostlist/youtubedomains") or "") and
         not (model.findtext("hostlist/userdomains") or ""),
         "G08_LAB_DOES_NOT_START_WITH_TRULY_EMPTY_STOPPED_CONFIG")

    if committed is not None:
        import base64
        import runpy
        import shutil
        need(committed in ('unbound', 'bound', 'unbound-running'), 'G08_COMMITTED_SCOPE')
        # The same authentic G03 fixture supplies the ordinary lo0 Config.
        # G05 intentionally leaves manual lists empty. The ordinary List
        # fixture explicitly references a content-required YouTube target.
        # Seed only the disposable native Model, not the derived HOSTLIST.
        runpy.run_path(str(ROOT / 'p5b2b-native-witness.py'))['set_guest_lo0'](
            target_mode='all', youtube_domain='example.org')
        fixture_model = ET.fromstring(CONFIG.read_bytes()).find('./OPNsense/Zapret')
        need(fixture_model.findtext('hostlist/youtubedomains') == 'example.org',
             'G08_NONAUTO_REQUIRED_TARGET_NOT_SAVED')
        if committed == 'bound':
            # Reuse the already qualified native first-disabled coordinator;
            # no fabricated WAL, pins, queues or active release.
            source = ROOT / 'stage2-opnsense-g03-native-prepared.php'
            fixture = Path('/root/g03-native-prepared.php')
            shutil.copyfile(source, fixture)
            fixture.chmod(0o600)
            os.environ.update(ZAPRET2_G03_FIRST_DISABLED='1', ZAPRET2_G03_BOUND_FOUND='1',
                              ZAPRET2_G03_PRISTINE_FIRST_COMMIT='1', ZAPRET2_G03_PRISTINE_COLD='1')
            module('stage2-opnsense-g03-native-prepared.py').bound_manifest_main(cold=True, first_commit=True)
        else:
            model = ET.fromstring(CONFIG.read_bytes()).find('./OPNsense/Zapret')
            request = {'page': 'strategies', 'fields': {'hostlist': {'mode': 'list'}},
                       'sync': {'telegramips_baseline': model.findtext('hostlist/telegramips') or ''}}
            token = base64.urlsafe_b64encode(json.dumps(request, separators=(',', ':')).encode()).decode().rstrip('=')
            result = command('/usr/local/sbin/configctl', 'zapret', 'shared_apply', 'strategies', token, timeout=180)
            current = command(str(SERVICE), 'status')
            observed = json.loads(JOURNAL.read_bytes()) if JOURNAL.is_file() else {}
            receipt = result.stdout.strip()
            if re.fullmatch(r'preflight-rejected=[a-z0-9-]{1,80}', receipt):
                detail = receipt
            elif re.fullmatch(r'applied-id=[a-f0-9]{32}', receipt):
                detail = 'applied-id'
            else:
                detail = 'unclassified'
            phase = observed.get('phase')
            phase = phase if phase in ('committed', 'prepared', 'restored', 'requires-review') else 'other-or-absent'
            print(f'G08_NONAUTO_APPLY=rc:{result.returncode};status:{current.returncode};phase:{phase};receipt:{detail}', flush=True)
            need(result.returncode == 0 and phase == 'committed' and 'manifest' not in observed and
                 current.returncode in (0, 1), 'G08_NONAUTO_NATIVE_APPLY_REFUSED')
            if committed == 'unbound-running':
                need(current.returncode == 0, 'G08_NONAUTO_GENUINE_RUNNING_REQUIRED')
            elif current.returncode == 0:
                need(command(str(SERVICE), 'stop', timeout=180).returncode == 0, 'G08_NONAUTO_NATIVE_STOP_REFUSED')
        record = json.loads(JOURNAL.read_bytes())
        running = committed == 'unbound-running'
        need(record.get('phase') == 'committed' and command(str(SERVICE), 'status').returncode == (0 if running else 1) and
             PID.exists() == running, 'G08_NONAUTO_GENUINE_OWNER_REQUIRED')
        result = subprocess.run(['/bin/sh', '-c',
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 || exit $?; exec "$@"',
            'c4-nonauto', '/usr/local/bin/python3', str(ROOT / 'test-s13-c4-pristine-capture.py'),
            '--prepare-nonauto-boot', committed], check=False)
        need(result.returncode == 0, 'G08_NONAUTO_STAGE10_REFUSED')
        return

    if pristine_only:
        # Reuse the authentic G05/G03 first-install setup, without ordinary
        # Start, HTTP Lab traffic or any test-created runtime/queue/WAL.
        result = subprocess.run(['/bin/sh', '-c',
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 || exit $?; exec "$@"',
            'c4-pristine', '/usr/local/bin/python3',
            str(ROOT / 'test-s13-c4-pristine-stopped.py'), '--native'], check=False)
        need(result.returncode == 0, 'G08_PRISTINE_NATIVE_OBSERVATION_REFUSED')
        need(CONFIG.read_bytes() == initial and not JOURNAL.exists() and not PID.exists(),
             'G08_PRISTINE_NATIVE_OBSERVATION_MUTATED')
        print('G08_PRISTINE_NATIVE=PASS_G05_G03_NO_ORDINARY_START', flush=True)
        result = subprocess.run(['/bin/sh', '-c',
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 || exit $?; exec "$@"',
            'c4-pristine-capture', '/usr/local/bin/python3',
            str(ROOT / 'test-s13-c4-pristine-capture.py'), '--native'], check=False)
        need(result.returncode == 0, 'G08_PRISTINE_PRODUCT_CAPTURE_REFUSED')
        need(CONFIG.read_bytes() == initial and not JOURNAL.exists() and not PID.exists(),
             'G08_PRISTINE_PRODUCT_CAPTURE_MUTATED_OWNER')
        return

    web = voice.GuestHttps()
    voice.login(web)
    state(web, "stopped")
    owned, foreign = partition_rules(observed_rules())
    need(not owned and not PID.exists(), "G08_PRESTART_OWNED_IPFW_OR_PID")
    stopped_truth(web, initial, foreign)
    standard = run_job(web, "standard", "ru", initial, foreign)
    extended = run_job(web, "extended", "en", initial, foreign)
    need(standard["job_id"] != extended["job_id"] and
         not JOURNAL.exists(), "G08_LAB_FABRICATED_COMMON_APPLY_OWNER")
    stopped_truth(web, initial, foreign)
    print("G08_NATIVE_PRESTART=" + json.dumps({
        "status": "PASS_G08_REAL_STANDARD_EXTENDED_BEFORE_FIRST_NORMAL_START",
        "source_sha": head,
        "g05_wan_first_and_engine_second_proven": True,
        "g03_native_upstream_installed_without_first_start": True,
        "ordinary_enabled": False,
        "ordinary_strategy": "user_empty",
        "initial_and_final_service": "STOPPED",
        "real_auth_https_jobs": [standard, extended],
        "stock_fd9_no_foreign_config_ipfw_mutation": True,
        "real_strategy_search_tested": False,
        "real_DPI_bypass_tested": False,
        "physical_owner_browser_tested": False,
        "IPv6_and_reboot_tested": False,
    }, sort_keys=True))
    # S03c2 is an authentic installed source-only native baseline with
    # an ephemeral, unpublished guest-local .pkg; do not call it the new
    # unified-launcher GREEN or owner-physical acceptance.
    print("S03C2_AUTHENTIC_G05_G03_G08_BEFORE_FIRST_START=PASS", flush=True)
    print("S03C2_UNIFIED_LAUNCHER_AND_OWNER_LIVE_NOT_CLAIMED=1", flush=True)


def main():
    try:
        if sys.argv[1:] == ["--self-test"]:
            self_test()
        elif sys.argv[1:] == ["run"]:
            execute()
        elif sys.argv[1:] == ["pristine"]:
            execute(pristine_only=True)
        elif sys.argv[1:] in (["nonauto-unbound"], ["nonauto-bound"], ["nonauto-unbound-running"]):
            execute(committed=sys.argv[1].removeprefix("nonauto-"))
        else:
            raise Refusal("G08_SELF_TEST_OR_RUN_REQUIRED")
    except (Refusal, OSError, ValueError, TypeError, KeyError,
            subprocess.TimeoutExpired, ET.ParseError) as error:
        print("G08_NATIVE_PRESTART=REFUSED:" + str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
