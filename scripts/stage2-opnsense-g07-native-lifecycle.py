#!/usr/bin/env python3
"""G07 S2 one installed OPNsense 26.7 GUI Start/Stop/Restart and lower Apply.

Reuses G04 first-install/reinstall of the same native pkg and actual dvtws2
v1.0.7. Only original authenticated HTTPS and stock original-FD9 service
actions mutate service runtime. Test-only nonterminating IPFW boundary
witnesses are installed and removed in this explicitly disposable guest;
no test-specific Config or daemon owner.
"""
from __future__ import annotations

import fcntl
from contextlib import contextmanager
import stat
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
BOUNDARY_NUMBERS = (18999, 19100, 19131, 19132, 19139, 19140, 19200, 19201, 65534)


class Refusal(RuntimeError):
    pass


def need(check, reason):
    if not check:
        raise Refusal(reason)


def load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "g07_" + name.replace("-", "_").replace(".", "_"), ROOT / name)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def status(web, expected):
    receipt = web.api("POST", "/api/zapret/service/runtime")
    need(receipt.get("status") == "ok" and
         receipt.get("installed") is True and
         receipt.get("busy") is False and
         receipt.get("service") == expected and
         receipt.get("version") == "v1.0.7" and
         receipt.get("setup") == "ready" and
         "reason" not in receipt,
         "G07_HTTPS_NATIVE_RUNTIME_NOT_" + expected.upper())
    return receipt


def runtime_classifier(data):
    if not isinstance(data, dict) or data.get("status") != "ok":
        return "error"
    if not isinstance(data.get("installed"), bool) or not isinstance(
        data.get("busy"), bool):
        return "error"
    if data["busy"]:
        return "installing" if data.get("setup") == "installing" else "error"
    if data.get("setup") == "installing":
        return "error"
    if not data["installed"]:
        return "not-installed" if data.get("service") == "error" and (
            data.get("setup") == "unknown" and data.get("version") == "") else "error"
    if data.get("service") not in ("started", "stopped") or not re.fullmatch(
        r"v[0-9]+(?:\.[0-9]+)+", str(data.get("version", ""))):
        return "error"
    return data["service"]


def boundary_rows(rows):
    """Test-only numeric witness; no production ownership or rule parser."""
    result = {}
    for row in rows:
        fields = row.split(None, 1)
        need(len(fields) == 2 and fields[0].isascii() and fields[0].isdecimal()
             and 0 <= int(fields[0]) <= 65535, "G07_BOUNDARY_INVALID_LISTING")
        result.setdefault(int(fields[0]), []).append(row)
    return result


def require_default_policy(g06):
    value = g06.run("/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept")
    need(value.returncode == 0 and value.stdout.strip() == "1" and
         not value.stderr.strip(), "G07_NATIVE_DEFAULT_POLICY_UNVERIFIED")


def require_disposable_boundary_scope():
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G07_NATIVE_LIFECYCLE") == "1" and
         os.geteuid() == 0 and os.uname().sysname == "FreeBSD" and
         Path("/usr/local/opnsense").is_dir(), "G07_BOUNDARY_DISPOSABLE_ONLY")


@contextmanager
def boundary_witnesses(g06, numbers, *, require_absent=False):
    """Install nonterminating count-only sentinels, never replace an existing rule.

    This is test preparation, not a production path. All kernel observations
    use the actual ipfw list. Delete only the exact newly created singleton
    row; if it differs or is duplicated, refuse cleanup rather than guessing.
    """
    require_disposable_boundary_scope()
    require_default_policy(g06)
    need(numbers in (BOUNDARY_NUMBERS, (19099,)), "G07_BOUNDARY_SCOPE_INVALID")
    def listing():
        return boundary_rows(g06.output("/sbin/ipfw", "-q", "list", timeout=15).splitlines())
    baseline = listing()
    if require_absent:
        need(all(number not in baseline for number in numbers),
             "G07_BOUNDARY_ALREADY_OCCUPIED")
    created = {}
    try:
        for number in numbers:
            if number in baseline:
                continue
            need(number not in listing(), "G07_BOUNDARY_CHANGED_BEFORE_ADD")
            g06.output("/sbin/ipfw", "-q", "add", str(number),
                       "count", "ip", "from", "any", "to", "any", timeout=15)
            row = f"{number:05d} count ip from any to any"
            created[number] = row
            need(listing().get(number) == [row], "G07_BOUNDARY_ADD_UNVERIFIED")
        expected = {**baseline, **{n: [row] for n, row in created.items()}}
        need(listing() == expected, "G07_BOUNDARY_INSTALL_CHANGED_OTHER_RULES")
        yield expected
    finally:
        # Do not silently restore or overwrite unexplained kernel changes.
        # Preserve the primary lifecycle failure if cleanup also fails.
        primary_failed = sys.exc_info()[0] is not None
        try:
            for number, row in reversed(tuple(created.items())):
                need(listing().get(number) == [row], "G07_BOUNDARY_CLEANUP_UNVERIFIED")
                g06.output("/sbin/ipfw", "-q", "delete", str(number), timeout=15)
                need(number not in listing(), "G07_BOUNDARY_CLEANUP_FAILED")
            need(listing() == baseline, "G07_BOUNDARY_FINAL_LISTING_CHANGED")
            require_default_policy(g06)
        except Exception:
            if not primary_failed:
                raise
            print("G07_BOUNDARY_SECONDARY_CLEANUP_UNCERTAIN", file=sys.stderr, flush=True)


def verify_upper_ordinary_refusal(g06):
    """A residual 19099 rule is not a qualified STOPPED service."""
    saved, journal = g06.CONFIG.read_bytes(), g06.JOURNAL.read_bytes()
    need(not g06.PID.exists() and not g06.PID.is_symlink(), "G07_BOUNDARY_STOPPED_REQUIRED")
    with boundary_witnesses(g06, (19099,), require_absent=True) as expected:
        check = g06.run(str(g06.SERVICE), "reload", "--check", "--json", timeout=180)
        request = g06.run(str(g06.SERVICE), "reload", timeout=180)
        check_row, request_row = json.loads(check.stdout), json.loads(request.stdout)
        need(check.returncode == 2 and check_row.get("decision") == "REFUSE" and
             check_row.get("runtime_state") == "FOREIGN_OR_UNVERIFIED" and
             request.returncode == 69 and request_row.get("code") == "RELOAD_REFUSED" and
             request_row.get("verification") == "refused", "G07_UPPER_ORDINARY_FALSE_ADMISSION")
        need(boundary_rows(g06.output("/sbin/ipfw", "-q", "list", timeout=15).splitlines()) == expected and
             g06.CONFIG.read_bytes() == saved and g06.JOURNAL.read_bytes() == journal and
             not g06.PID.exists() and not g06.PID.is_symlink(),
             "G07_UPPER_ORDINARY_REFUSAL_MUTATED_STATE")
    print("G07_UPPER_ORDINARY_19099_REFUSAL=PASS", flush=True)


# Test-only module-load fixture. Never switch hooks on a live appliance.
NEGATIVE_POLICY_TUNABLES = ("net.inet.ip.fw.default_to_accept",
                            "net.inet.ip.fw.enable",
                            "net.inet6.ip6.fw.enable", "net.link.ether.ipfw")
NEGATIVE_DEFAULT = "65535 deny ip from any to any"
ORPHAN_COUNTER = "65535 count ip from any to any not // orphaned dynamic states counter"


def negative_policy_baseline(values, rows):
    """Strict actual-kernel witness, independent of production parser."""
    return (values == ("0", "0", "0", "0") and
            rows.count(NEGATIVE_DEFAULT) == 1 and
            rows.count(ORPHAN_COUNTER) <= 1 and
            all(row in (NEGATIVE_DEFAULT, ORPHAN_COUNTER) for row in rows))


def verify_negative_policy(g06, web, head):
    """S14.7: actual loaded default-deny, before any first-on Apply.

    This is a throwaway guest ONLY. Kernel hooks remain disabled so a
    default-deny rule cannot disconnect the runner. No live firewall unload,
    sysctl fallback, system allow rule or test of packet filtering.
    """
    need(os.environ.get("ZAPRET2_S14_NEGATIVE_POLICY_DISPOSABLE") == "1" and
         os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G07_NATIVE_LIFECYCLE") == "1" and
         os.geteuid() == 0 and sys.platform.startswith("freebsd") and
         os.uname().machine == "amd64" and
         re.fullmatch(r"[a-f0-9]{40}", head) is not None,
         "S14_NEGATIVE_POLICY_DISPOSABLE_REQUIRED")
    s04 = load("tz6v5-s04c-opnsense-native-inventory.py")
    need(g06.prestart_rule_sets() is None and not s04.snapshot_process() and
         not g06.PID.exists() and not g06.PID.is_symlink() and
         not g06.JOURNAL.exists() and not g06.JOURNAL.is_symlink(),
         "S14_NEGATIVE_POLICY_NOT_PRISTINE_COLD")
    saved = g06.CONFIG.read_bytes()
    model = ET.fromstring(saved).find("./OPNsense/Zapret")
    need(model is not None and model.findtext("general/enabled") == "0" and
         model.findtext("general/waninterface") == "lo0", "S14_NEGATIVE_POLICY_CONFIG_UNQUALIFIED")
    node = web.api("GET", "/api/zapret/settings/get").get("zapret")
    need(isinstance(node, dict) and isinstance(node.get("hostlist", {}).get("telegramips"), str),
         "S14_NEGATIVE_POLICY_FORM_UNQUALIFIED")
    form = [
        ("zapret[sync][telegramips_baseline]", node["hostlist"]["telegramips"]),
        ("zapret[strategy][trafficargs]", g06.ORDINARY),
        ("zapret[general][enabled]", "1"), ("zapret[general][waninterface]", "lo0"),
        ("zapret[hostlist][mode]", "all")]
    preview = web.api("POST", "/api/zapret/settings/preview", form)
    need(preview.get("result") == "preview" and preview.get("status") == "native_checked" and
         preview.get("native_validation", {}).get("mapped_validation") == "native_mapped_valid" and
         preview.get("native_validation", {}).get("engine_native_dry_run") == "passed" and
         preview.get("saved") is False and preview.get("applied") is False and
         g06.CONFIG.read_bytes() == saved and g06.prestart_rule_sets() is None and
         not s04.snapshot_process() and not g06.JOURNAL.exists() and not g06.JOURNAL.is_symlink(),
         "S14_NEGATIVE_POLICY_FORM_NATIVE_PREVIEW_UNQUALIFIED")
    print("S14_NATIVE_NEGATIVE_POLICY_FORM_PREVIEW=PASS", flush=True)
    # FreeBSD ipfw_attach_hooks fetches these three tunables before linking
    # any hooks. Verify the actual sysctl values after load; never fake them.
    for key in NEGATIVE_POLICY_TUNABLES:
        need(g06.run("/bin/kenv", key + "=0").returncode == 0,
             "S14_NEGATIVE_POLICY_KENV_SET_REFUSED")
        value = g06.run("/bin/kenv", "-qv", key)
        need(value.returncode == 0 and value.stdout.strip() in
             (key + '=0', key + '="0"'), "S14_NEGATIVE_POLICY_KENV_UNVERIFIED")
    for module in ("ipfw", "ipdivert"):
        need(g06.run("/sbin/kldload", module).returncode == 0,
             "S14_NEGATIVE_POLICY_MODULE_LOAD_REFUSED")

    def kernel():
        values = tuple(g06.output("/sbin/sysctl", "-n", key).strip()
                       for key in NEGATIVE_POLICY_TUNABLES)
        rows = g06.output("/sbin/ipfw", "-q", "list", timeout=15).splitlines()
        need(negative_policy_baseline(values, rows), "S14_NEGATIVE_POLICY_KERNEL_UNQUALIFIED")
        return (values, rows, s04.snapshot_kernel(),
                g06.output("/sbin/sysctl", "-n", "net.inet.ip.fw.one_pass"))

    before = kernel()
    # Invoke the exact installed guard, not a local mock or a substitute
    # syscall. This proves the causal refusal independently of HTTP status.
    backend = g06.SERVICE.parent / "backend"
    for name in ("common.sh", "firewall.sh"):
        installed = backend / name
        original = ROOT.parent / "src/opnsense/scripts/OPNsense/Zapret/backend" / name
        need(installed.is_file() and not installed.is_symlink() and
             installed.read_bytes() == original.read_bytes(), "S14_NEGATIVE_POLICY_SOURCE_MISMATCH")
    guard = g06.run("/bin/sh", "-c", '. "$1/common.sh"; . "$1/firewall.sh"; firewall_prepare',
                    "s14-policy", str(backend))
    need(guard.returncode == 1 and not guard.stdout.strip() and
         guard.stderr.strip() == "ERROR: IPFW default_to_accept is not 1; refusing to create system rule 65534" and
         kernel() == before and g06.CONFIG.read_bytes() == saved and not s04.snapshot_process(),
         "S14_NEGATIVE_POLICY_ORIGINAL_GUARD_FAILED")
    print("S14_NATIVE_NEGATIVE_POLICY_ORIGINAL_GUARD=PASS", flush=True)
    # One valid first-on Strategies request via the original installed API.
    # Do not retry an uncertain operation or count a network error as PASS.
    reply = web.api("POST", "/api/zapret/settings/apply", form)
    need(reply.get("result") == "failed" and reply.get("applied") is False and
         g06.CONFIG.read_bytes() == saved and kernel() == before and
         not s04.snapshot_process() and not g06.PID.exists() and not g06.PID.is_symlink(),
         "S14_NEGATIVE_POLICY_FIRST_APPLY_NOT_FAIL_CLOSED")
    # A failed operation may retain the original WAL for review; do not
    # repair, purge or assert a terminal rollback based on an HTTP error.
    return {"status": "PASS_S14_NATIVE_NEGATIVE_DEFAULT_POLICY", "source_sha": head,
            "actual_default_to_accept": 0, "test_hooks_disabled": True,
            "installed_guard_refused": True, "valid_native_preview": True,
            "first_https_apply_refused": True,
            "config_unchanged": True, "kernel_unchanged": True,
            "no_engine": True, "rule_65534_absent": True,
            "rollback_qualified": False, "operator_device_touched": False}


def render_batch_fault(original, old_id, witness):
    """One disposable-only error after the first real managed CAS checkpoint."""
    need(re.fullmatch(r"[a-f0-9]{32}", old_id) is not None and witness.is_absolute(),
         "S14_BATCH_FAULT_SCOPE")
    anchor = ("        record = _write_bound_managed_file_locked(store, record, preimage, parent=parent,\n"
              "            active=active, attest=attest, batch_index=i)\n")
    text = original.decode("utf-8")
    need(text.count(anchor) == 1 and "S14_BATCH_DISPOSABLE_FIRST_CAS" not in text,
         "S14_BATCH_FAULT_ANCHOR_REFUSED")
    injected = f'''        if i == 0 and record["previous"]["id"] == {old_id!r}:
            from shared_apply_operation import _managed_batch_rows
            rows = _managed_batch_rows(record)["rows"]
            if (store.read() != record or record["phase"] != "managed-writing" or
                    names != ("hostlist-user.txt", "hostlist-youtube.txt") or
                    set(record["detail"]["changed_fields"]) != {{"hostlist.userdomains", "hostlist.youtubedomains"}} or
                    "installed" not in rows[0] or "ready" in rows[1] or
                    _sha(_target(active / "managed" / names[0], store.owner)[0]) != rows[0]["after_sha256"] or
                    _sha(_target(active / "managed" / names[1], store.owner)[0]) != rows[1]["before_sha256"]):
                raise OSError("S14_BATCH_DISPOSABLE_UNQUALIFIED")
            fd = os.open({str(witness)!r}, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as stream:
                json.dump(record, stream, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            raise OSError("S14_BATCH_DISPOSABLE_FIRST_CAS")
'''
    result = text.replace(anchor, anchor + injected)
    compile(result, "<disposable-batch-fault>", "exec")
    return result.encode("utf-8")


def verify_batch_restore(g06, web, head, first, foreign):
    """Real original FD9 two-inactive-list SAVE_ONLY, one write then error.

    This is synchronous failure recovery, not abrupt process death or power loss.
    No fault seam in the shipped package and no manual restoration of runtime.
    """
    import tempfile
    import subprocess
    require_disposable_boundary_scope()
    need(os.environ.get("ZAPRET2_S14_BATCH_RESTORE_DISPOSABLE") == "1",
         "S14_BATCH_DISPOSABLE_REQUIRED")
    schema3 = load("stage2-opnsense-schema3-native-lifecycle.py")
    s04 = load("tz6v5-s04c-opnsense-native-inventory.py")
    backend = g06.SERVICE.parent / "backend"
    sys.path.insert(0, str(backend))
    from shared_apply_seal import WORK, verify_seal, _release_hash
    from shared_apply_operation import committed_owner, committed_manifest, _managed_batch_rows
    model = web.api("GET", "/api/zapret/settings/get")["zapret"]
    def apply(fields, baseline):
        return subprocess.run([str(g06.SERVICE), "shared-apply-run", "strategies",
                               schema3.envelope(fields, baseline)],
                              env=schema3.owner_service_environment(), capture_output=True,
                              text=True, timeout=420, check=False)
    # Same already-qualified seed strategy as the native RL4 journey, with
    # both authored HOSTLISTs present but unreferenced by the real argv.
    seed = {"strategy": {"trafficargs": schema3.MANAGED_SEED_STRATEGY.replace(
                "<HOSTLIST:youtube>", "<IPSET:telegram>")},
            "hostlist": {"mode": "list", "telegramips": "192.0.2.10",
                         "userdomains": "example.net", "youtubedomains": "example.org"}}
    reply = apply(seed, model["hostlist"]["telegramips"])
    need(reply.returncode == 0, "S14_BATCH_SEED_REFUSED:rc=" + str(reply.returncode))
    old_id = schema3.committed_id()
    need(old_id != first["id"] and reply.stdout.splitlines() ==
         ["apply-decision=RESTART", "applied-id=" + old_id], "S14_BATCH_SEED_RECEIPT")
    prior = json.loads(g06.JOURNAL.read_bytes())
    old = WORK / old_id
    old_seal = verify_seal(old, owner=0)
    old_hash = old_seal["sha256"]["release"]
    need(prior["manifest"]["schema"] == 1 and _release_hash(g06.ACTIVE, 0) == old_hash,
         "S14_BATCH_SEED_OWNER_UNQUALIFIED")
    saved = g06.CONFIG.read_bytes()
    node = ET.fromstring(saved).find("./OPNsense/Zapret")
    need(node.findtext("general/enabled") == "1" and node.findtext("hostlist/mode") == "list" and
         all(node.findtext("hostlist/" + k) == v for k, v in seed["hostlist"].items()),
         "S14_BATCH_SEED_CONFIG_UNQUALIFIED")
    names = ("hostlist-user.txt", "hostlist-youtube.txt")
    args = (g06.ACTIVE / "dvtws.args").read_bytes()
    need(b"--ipset=" + str(g06.ACTIVE / "managed/ipset-telegram.txt").encode() in args and
         all(str(g06.ACTIVE / "managed" / n).encode() not in args for n in names),
         "S14_BATCH_INACTIVE_SCOPE_UNQUALIFIED")
    pid = schema3.check_process(True)
    need(pid != first["pid"] and g06.rule_sets()[1] == foreign and g06.rule_sets()[0],
         "S14_BATCH_SEED_PHYSICAL_UNQUALIFIED")
    monitor_file = Path("/var/run/zapret2-supervisor-monitor.pid")
    def physical():
        mon = monitor_file.read_text().strip()
        need(mon.isdecimal() and int(mon) > 1 and int(mon) != pid,
             "S14_BATCH_MONITOR_UNQUALIFIED")
        return (schema3.check_process(True), s04.file_record(g06.PID),
                s04.file_record(monitor_file), s04.snapshot_process(), s04.snapshot_kernel(),
                tuple(g06.output("/bin/ps", "-ww", "-p", ident, "-o", "lstart=", "-o", "command=")
                      for ident in (str(pid), mon)), s04.file_record(g06.CONFIG))
    before = physical()
    old_bytes = {n: (g06.ACTIVE / "managed" / n).read_bytes() for n in names}
    source = backend / "auto_detect_destination_commit.py"
    original = (ROOT.parent / "src/opnsense/scripts/OPNsense/Zapret/backend" / source.name).read_bytes()
    need(source.is_file() and not source.is_symlink() and source.read_bytes() == original,
         "S14_BATCH_INSTALLED_SOURCE_MISMATCH")
    with tempfile.TemporaryDirectory(prefix="s14-batch-") as temp:
        witness = Path(temp) / "first-cas.json"
        overlay = render_batch_fault(original, old_id, witness)
        schema3._install_disposable_retirement_overlay(source, overlay, original)
        try:
            failed = apply({"hostlist": {"userdomains": "example.com", "youtubedomains": "example.edu"}},
                           "192.0.2.10")
        finally:
            schema3._install_disposable_retirement_overlay(source, original, overlay)
        need(witness.is_file() and not witness.is_symlink() and witness.stat().st_size <= 8192,
             "S14_BATCH_ACTUAL_FIRST_CAS_NOT_OBSERVED")
        pending = json.loads(witness.read_bytes())
    rows = _managed_batch_rows(pending)["rows"]
    aborted = pending["detail"]["id"]
    new = WORK / aborted
    candidate_seal = verify_seal(new, owner=0)
    expected = {**{k: v for k, v in pending.items() if k != "managed"}, "phase": "restored"}
    restored = json.loads(g06.JOURNAL.read_bytes())
    need(failed.returncode != 0 and not any(line.startswith(("apply-decision=", "applied-id="))
         for line in failed.stdout.splitlines()), "S14_BATCH_FALSE_SUCCESS")
    need(aborted != old_id and pending["phase"] == "managed-writing" and
         pending["previous"] == prior["detail"] and pending["previous_manifest"] == prior["manifest"] and
         tuple(row["name"] for row in rows) == names and "installed" in rows[0] and "ready" not in rows[1],
         "S14_BATCH_INTERRUPTION_WAL_NOT_EXACT")
    # Independent immutable full-release projection; the marker alone is not proof.
    replacements = tuple(("managed/" + name, hashlib.sha256(old_bytes[name]).hexdigest(),
        hashlib.sha256((new / "release/managed" / name).read_bytes()).hexdigest()) for name in names)
    need(all(a != b for _, a, b in replacements) and
         _release_hash(old / "release", 0, replacements=replacements) == candidate_seal["sha256"]["release"],
         "S14_BATCH_CANDIDATE_PROJECTION_MISMATCH")
    need(restored == expected and committed_owner(restored) == prior["detail"] and
         committed_manifest(restored) == prior["manifest"] and
         g06.CONFIG.read_bytes() == saved and physical() == before and
         _release_hash(g06.ACTIVE, 0) == old_hash and
         all((g06.ACTIVE / "managed" / n).read_bytes() == old_bytes[n] for n in names) and
         verify_seal(old, owner=0) == old_seal and verify_seal(new, owner=0) == candidate_seal and
         source.read_bytes() == original, "S14_BATCH_ORIGINAL_ROLLBACK_NOT_PROVEN")
    print("S14_NATIVE_BATCH_FIRST_CAS_ERROR_RESTORED=PASS", flush=True)
    # A real ordinary Stop only after the restoration verdict; no replay.
    schema3.service_action("stop")
    need(schema3.check_process(False) is None and g06.rule_sets() == ([], foreign) and
         g06.CONFIG.read_bytes() == saved and json.loads(g06.JOURNAL.read_bytes()) == restored,
         "S14_BATCH_FINAL_STOP_DRIFT")
    return {"status": "PASS_S14_NATIVE_BATCH_FIRST_CAS_ERROR_RESTORE", "source_sha": head,
            "first_real_cas_observed": True, "second_not_started": True,
            "old_owner_restored": True, "same_pid_and_supervisor": True,
            "config_and_kernel_unchanged": True, "both_files_restored": True,
            "original_seals_unchanged": True, "final_stopped": True,
            "abrupt_worker_death_tested": False, "power_loss_tested": False}


def self_test():
    from subprocess import CompletedProcess
    def minute_receipt(rc, stdout, stderr=""):
        return ack_minute_diagnostic(CompletedProcess([], rc, stdout, stderr))
    need(minute_receipt(0, "auto-detect-minute=processed\n")["processed"],
         "S14_ACK_MINUTE_RECEIPT_REJECTED")
    for rc, stdout in ((0, "Execute error\n"), (0, "auto-detect-minute=idle\n"),
                       (69, "auto-detect-minute=processed\n"),
                       (0, "auto-detect-minute=processed\nauto-detect-minute=idle\n")):
        need(not minute_receipt(rc, stdout)["processed"], "S14_ACK_MINUTE_FALSE_SUCCESS")
    rejected = minute_receipt(69, "private model data", "private content\n"
        "auto-detect-minute-refused=OriginalLockRefused\n"
        "S13_C3_NATIVE_ORIGINAL_CHILD_GUARD=v2:v2:123:learning_original_generation_changed_in_child\n")
    need(rejected["refusal_class"] == "OriginalLockRefused" and
         rejected["original_child_guard"] == "v2:v2:123:learning_original_generation_changed_in_child" and
         "private" not in json.dumps(rejected), "S14_ACK_MINUTE_DIAGNOSTIC_SCOPE")
    good = "123 python kill(55,SIGHUP) = 0 (0x0)\n123 python kill(55,0) = 0 (0x0)\n"
    need(exact_reload_signal(good, 55), "S14_ACK_RELOAD_SIGNAL_TRACE_REJECTED")
    for wrong in (good.replace("55,SIGHUP", "56,SIGHUP"), good + good, good + "123 python kill(-1,SIGHUP) = 0 (0x0)\n",
                  good.replace("SIGHUP", "SIGTERM"), good.replace("0 (0x0)", "ERR#3"), ""):
        need(not exact_reload_signal(wrong, 55), "S14_ACK_RELOAD_BAD_TRACE_ACCEPTED")
    original = (ROOT.parent / "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_destination_commit.py").read_bytes()
    altered = render_batch_fault(original, "a" * 32, Path("/tmp/s14-fixture-only/first-cas.json"))
    need(altered.count(b'S14_BATCH_DISPOSABLE_FIRST_CAS') == 1 and altered != original,
         "S14_BATCH_FAST_OVERLAY_MISSING")
    try:
        render_batch_fault(altered, "a" * 32, Path("/tmp/s14-fixture-only/first-cas.json"))
    except Refusal:
        pass
    else:
        raise AssertionError("S14_BATCH_FAST_DOUBLE_OVERLAY_ACCEPTED")
    for values, rows, expected in (
        (("0", "0", "0", "0"), [NEGATIVE_DEFAULT], True),
        (("0", "0", "0", "0"), [ORPHAN_COUNTER, NEGATIVE_DEFAULT], True),
        (("1", "0", "0", "0"), [NEGATIVE_DEFAULT], False),
        (("0", "1", "0", "0"), [NEGATIVE_DEFAULT], False),
        (("0", "0", "0", "0"), ["65535 allow ip from any to any"], False),
        (("0", "0", "0", "0"), [NEGATIVE_DEFAULT, "65534 allow ip from any to any"], False),
        (("0", "0", "0", "0"), [NEGATIVE_DEFAULT, NEGATIVE_DEFAULT], False),
    ):
        need(negative_policy_baseline(values, rows) is expected, "S14_NEGATIVE_POLICY_ORACLE")
    g06 = load("stage2-opnsense-g06-native-shared-voice.py")
    rows = [f"{n:05d} count ip from any to any" for n in
            sorted((*BOUNDARY_NUMBERS, 19000, 19099, 65535))]
    need([row for row in rows if g06.OWNED.match(row)] ==
         ["19000 count ip from any to any", "19099 count ip from any to any"],
         "G07_OBSOLETE_ORDINARY_RANGE")
    need([row for row in rows if g06.LAB.match(row)] ==
         ["19100 count ip from any to any", "19131 count ip from any to any"],
         "G07_LAB_BOUNDARY_RANGE_CHANGED")
    need(set(boundary_rows(rows)) == {*BOUNDARY_NUMBERS, 19000, 19099, 65535},
         "G07_BOUNDARY_FIXTURE_NUMBERS_CHANGED")
    try:
        boundary_rows(["unknown count ip from any to any"])
    except Refusal:
        pass
    else:
        raise AssertionError("G07_INVALID_BOUNDARY_ROW_ACCEPTED")
    # Exercise the actual fixture helper without any native host mutations.
    from types import SimpleNamespace
    from unittest.mock import patch
    class TestKernel:
        def __init__(self):
            self.rows = {65534: ["65534 deny ip from any to any"],
                         65535: ["65535 allow ip from any to any"]}
            self.deleted = []
        def run(self, *args):
            need(args == ("/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept"),
                 "G07_FAST_UNEXPECTED_SYSCTL")
            return SimpleNamespace(returncode=0, stdout="1\n", stderr="")
        def output(self, *args, timeout):
            need(args[:2] == ("/sbin/ipfw", "-q"), "G07_FAST_UNEXPECTED_IPFW")
            if args[2:] == ("list",):
                return "\n".join(row for n in sorted(self.rows) for row in self.rows[n]) + "\n"
            number = int(args[3])
            if args[2] == "add":
                need(number not in self.rows and args[4:] == ("count", "ip", "from", "any", "to", "any"),
                     "G07_FAST_SENTINEL_REPLACED_EXISTING_RULE")
                self.rows[number] = [f"{number:05d} count ip from any to any"]
            else:
                need(args[2] == "delete" and number in self.rows, "G07_FAST_INVALID_CLEANUP")
                self.deleted.append(number)
                del self.rows[number]
            return ""
    fake = TestKernel()
    with patch(__name__ + ".require_disposable_boundary_scope"):
        with boundary_witnesses(fake, BOUNDARY_NUMBERS) as expected:
            need(fake.rows == expected and set(BOUNDARY_NUMBERS) <= set(fake.rows),
                 "G07_FAST_BOUNDARY_WITNESSES_MISSING")
        need(set(fake.rows) == {65534, 65535} and
             set(fake.deleted) == set(BOUNDARY_NUMBERS) - {65534},
             "G07_FAST_EXISTING_SYSTEM_RULE_DELETED")
        with boundary_witnesses(fake, (19099,), require_absent=True):
            need(19099 in fake.rows, "G07_FAST_UPPER_RULE_NOT_CREATED")
        need(19099 not in fake.rows and fake.deleted[-1] == 19099,
             "G07_FAST_UPPER_RULE_NOT_CLEANED")
        try:
            with boundary_witnesses(fake, (19099,), require_absent=True):
                fake.rows[19099] = ["19099 deny ip from any to any"]
        except Refusal:
            pass
        else:
            raise AssertionError("G07_FAST_ALTERED_RULE_CLEANUP_ACCEPTED")
        need(fake.rows[19099] == ["19099 deny ip from any to any"] and
             fake.deleted.count(19099) == 1, "G07_FAST_ALTERED_RULE_DELETED")
    seed = {"status": "ok", "installed": False, "busy": False,
            "setup": "unknown", "service": "error", "version": ""}
    for args, expected in ((seed, "not-installed"),
                           ({**seed, "busy": True, "setup": "installing"}, "installing"),
                           ({**seed, "installed": True, "setup": "ready",
                             "service": "stopped", "version": "v1.0.7"}, "stopped"),
                           ({**seed, "installed": True, "setup": "ready",
                             "service": "started", "version": "v1.0.7"}, "started"),
                           ({**seed, "installed": None}, "error"),
                           ({**seed, "installed": True, "service": "started",
                             "version": ""}, "error")):
        need(runtime_classifier(args) == expected, "G07_FAST_STATUS_INCONSISTENT")
    stop = {"response": "OK", "status": "ok", "verified": True,
            "action": "stop", "state": "stopped"}
    restart = {"response": "OK", "status": "ok", "verified": True,
               "action": "restart", "state": "started"}
    start = {"response": "OK", "status": "ok", "verified": True,
             "action": "start", "state": "started"}
    need(verified_lifecycle_response("stop", stop) and
         verified_lifecycle_response("restart", restart) and
         verified_lifecycle_response("start", start),
         "G07_FAST_VALID_TERMINAL_RECEIPT_REJECTED")
    for name, candidate in (
        ("stop", {**stop, "verified": False}),
        ("stop", {**stop, "state": "started"}),
        ("stop", {**stop, "action": "restart"}),
        ("stop", {"response": "OK"}),
        ("restart", {**restart, "verified": False}),
        ("restart", {**restart, "state": "stopped"}),
        ("restart", {**restart, "action": "stop"}),
        ("restart", {"response": "OK"}),
        ("start", {**start, "verified": False}),
        ("start", {**start, "state": "stopped"}),
        ("start", {**start, "action": "restart"}),
        ("start", {"response": "OK"}),
    ):
        need(not verified_lifecycle_response(name, candidate),
             "G07_FAST_FALSE_TERMINAL_PROOF_ACCEPTED")
    import subprocess
    for generation in (None, "a" * 32):
        for check in (False, True):
            stopped = generation is None
            state = "STOPPED" if stopped else "RUNNING"
            rc = 1 if stopped else 0
            code = "NOT_RUNNING" if stopped else "RELOAD_SAFE" if check else "RELOAD_REQUESTED"
            row = {"schema": 1, "action": "reload", "operation_id": None,
                   "code": code, "stage": "preflight" if check or stopped else "signal",
                   "exit_status": rc, "runtime_before": state, "runtime_after": state,
                   "active_generation": generation,
                   "verification": "refused" if stopped else "verified" if check else "requested",
                   "stderr_excerpt": None, "log_ref": None}
            def response(receipt):
                value = {"decision": code, "authorization": "NONE",
                         "physical_transition_allowed": False,
                         "semantic_diff_verified": not stopped,
                         "lifecycle_result": receipt} if check else receipt
                return subprocess.CompletedProcess([], rc, json.dumps(value) + "\n", "")
            diagnostic = []
            need(reload_result(response(row), generation, check=check, diagnostic=diagnostic)
                 and not diagnostic, "G07_FAST_RELOAD_RECEIPT_REJECTED")
            need(not reload_result(response({**row, "verification": "uncertain"}),
                 generation, check=check, diagnostic=diagnostic)
                 and diagnostic == ["verification"], "G07_FAST_FALSE_RELOAD_RECEIPT_ACCEPTED")
            diagnostic = []
            rejected = response(row)
            rejected.stderr = "private test value"
            need(not reload_result(rejected, generation, check=check, diagnostic=diagnostic)
                 and diagnostic == ["stderr_nonempty"], "G07_FAST_RELOAD_DIAGNOSTIC_SCOPE")
    for raw, expected in (
        ("", "empty"),
        ("/private/example.py:12: RuntimeWarning: private", "python_warning"),
        ("Traceback (most recent call last):\nprivate", "python_traceback,unclassified"),
        ("PHP Warning: private", "php_or_generic_warning"),
        ("/bin/sh: private", "shell_diagnostic"),
        ("/sbin/sysctl: private", "system_utility_diagnostic"),
        ("ERROR: private", "explicit_error"),
        ("private", "unclassified"),
        ("x" * 65537, "oversize"),
    ):
        need(stderr_diagnostic(raw) == expected, "G07_FAST_STDERR_CLASSIFICATION")
    print("G07_NATIVE_LIFECYCLE_FAST=PASS")


def refused_first_start(web, core):
    # Test the real inherited service/start API with its G05 WAN-first
    # controller guard, before ANY user WAN is persisted. No retry on loss.
    need(web.csrf_token is not None, "G07_NATIVE_HTTPS_CSRF_MISSING")
    headers = {"X-CSRFToken": web.csrf_token, "Accept": "application/json",
               "Referer": core.ORIGIN + "/ui/zapret"}
    request = urllib.request.Request(
        core.ORIGIN + "/api/zapret/service/start", data=b"", method="POST",
        headers=headers)
    try:
        with web.client.open(request, timeout=40):
            raise Refusal("G07_MISSING_WAN_GUI_START_UNEXPECTEDLY_ACCEPTED")
    except urllib.error.HTTPError as error:
        body = error.read(65536).decode("utf-8", "replace")
        need(error.code in (400, 409, 422, 500) and
             "Select a WAN interface" in body,
             "G07_MISSING_WAN_API_DID_NOT_EXPLAIN_WAN_FIRST")
    return True


def apply_wan_only(web, g05):
    old, baseline = g05.gui_wan(web)
    need(old in ("", None), "G07_G04_WAN_ALREADY_CONFIGURED")
    reply = g05.request(web, "lo0", baseline)
    # A genuinely pristine stopped owner saves only WAN, without a runtime
    # transaction or new shared journal. A prior sealed owner is not this fixture.
    need(reply.get("result") == "saved" and
         reply.get("status") == "ok" and reply.get("applied") is False,
         "G07_DISABLED_WAN_SAVE_NOT_COMMITTED:" +
         str(reply.get("message", "no native receipt"))[:120])
    after, _ = g05.gui_wan(web)
    need(after == "lo0", "G07_SAVED_WAN_NOT_READABLE_AFTER_GUI_REFRESH")


def verified_lifecycle_response(name, payload):
    """The _142 PHP success envelope requires original-FD9 terminal proof.

    This is NOT a synthetic receipt: the native G07 caller verifies the
    unmocked installed HTTPS response and independently checks real process,
    generation, scoped IPFW and stopped/running state after the request.
    """
    if name not in ("start", "stop", "restart") or not isinstance(payload, dict):
        return False
    state = "stopped" if name == "stop" else "started"
    return (payload.get("response") == "OK" and
            payload.get("status") == "ok" and
            payload.get("verified") is True and
            payload.get("action") == name and
            payload.get("state") == state)


def action(web, name):
    need(name in ("stop", "start", "restart"), "G07_UNTRUSTED_NATIVE_ACTION")
    # Actual installed authenticated HTTP, no mocked mutation route.
    response = web.api("POST", "/api/zapret/service/" + name)
    need(isinstance(response, dict), "G07_SERVICE_ACTION_NOT_JSON")
    if name in ("start", "stop", "restart"):
        need(verified_lifecycle_response(name, response),
             "G07_REAL_COMMON_" + name.upper() + "_TERMINAL_RECEIPT_MISSING")
    return response


def verify_stock_configd(web, g06, engine_sha, foreign, current):
    """Exercise the stock System Services commands, not GUI receipt aliases."""
    saved = g06.CONFIG.read_bytes()

    def stock(name):
        need(name in ("start", "stop", "restart", "reconfigure"),
             "G07_STOCK_ACTION_SCOPE")
        result = g06.run("/usr/local/sbin/configctl", "zapret", name, timeout=420)
        need(result.returncode == 0, "G07_STOCK_CONFIGD_" + name.upper() + "_REFUSED")
        need(g06.CONFIG.read_bytes() == saved, "G07_STOCK_CONFIGD_CHANGED_CONFIG")

    def running():
        status(web, "started")
        return g06.running(engine_sha, foreign, voice=0, ordinary=1, page="strategies")

    def stopped():
        status(web, "stopped")
        need(g06.rule_sets() == ([], foreign) and not g06.PID.exists() and
             not g06.PID.is_symlink(), "G07_STOCK_CONFIGD_STOP_LEFT_RUNTIME")

    stock("stop")
    stopped()
    stock("start")
    resumed = running()
    need(resumed["id"] == current["id"] and resumed["pid"] != current["pid"],
         "G07_STOCK_CONFIGD_START_OWNER_MISMATCH")
    stock("restart")
    restarted = running()
    need(restarted["id"] != resumed["id"] and restarted["pid"] != resumed["pid"],
         "G07_STOCK_CONFIGD_RESTART_OWNER_MISMATCH")
    print("G07_STOCK_SYSTEM_SERVICES=PASS", flush=True)

    journal = g06.JOURNAL.read_bytes()
    stock("reconfigure")
    need(running() == restarted and g06.JOURNAL.read_bytes() == journal,
         "G07_STOCK_RECONFIGURE_RUNNING_MUTATED_OWNER")
    stock("stop")
    stopped()
    stock("reconfigure")
    final = running()
    need(final["id"] == restarted["id"] and final["pid"] != restarted["pid"],
         "G07_STOCK_RECONFIGURE_STOPPED_ON_OWNER_MISMATCH")
    print("G07_STOCK_RECONFIGURE_RUNNING_STOPPED_ON=PASS", flush=True)
    return final


def stderr_diagnostic(stderr):
    """Finite diagnostic categories only; never export the input or captures."""
    if len(stderr) > 65536:
        return "oversize"
    categories = set()
    for line in stderr.splitlines():
        if not line.strip():
            continue
        if line.startswith("Traceback (most recent call last):"):
            categories.add("python_traceback")
        elif re.search(r":\d+: (?:DeprecationWarning|PendingDeprecationWarning|"
                       r"ResourceWarning|RuntimeWarning|SyntaxWarning|UserWarning|"
                       r"FutureWarning|ImportWarning|EncodingWarning|BytesWarning):", line):
            categories.add("python_warning")
        elif re.match(r"(?:PHP )?(?:Warning|Notice|Deprecated|Fatal error|Parse error):", line):
            categories.add("php_or_generic_warning")
        elif re.match(r"(?:/bin/)?(?:sh|dash|bash):", line):
            categories.add("shell_diagnostic")
        elif re.match(r"(?:/sbin/|/usr/bin/|/bin/)?(?:sysctl|ps|stat|find|pgrep):", line):
            categories.add("system_utility_diagnostic")
        elif line.startswith("ERROR:"):
            categories.add("explicit_error")
        else:
            categories.add("unclassified")
    return ",".join(sorted(categories)) or "empty"


def diagnose_reload_stderr_routes(g06):
    """Failure-only read-only triage; publish bounded classes, not private output."""
    root = g06.SERVICE.parent
    runtime = str(root / "python_runtime.sh")
    checker = str(root / "backend/reload_check_readonly.py")
    probes = (
        ("python_runtime_policy", (runtime, "--check")),
        ("python_readonly_check", (runtime, checker, "--json")),
        ("public_status_readonly", (str(g06.SERVICE), "status", "--json")),
    )
    receipts = []
    for label, command in probes:
        try:
            observed = g06.run(*command, timeout=180)
            receipts.append({"route": label, "rc": observed.returncode,
                             "stderr_class": stderr_diagnostic(observed.stderr),
                             "stderr_present": bool(observed.stderr.strip()),
                             "stderr_size": min(len(observed.stderr), 65537)})
        except (OSError, UnicodeError, TimeoutError) as error:
            receipts.append({"route": label, "failure": type(error).__name__})
    print("S14_ACK_RELOAD_STDERR_ROUTE=" + json.dumps(receipts, sort_keys=True), flush=True)

def reload_result(response, generation, *, check, diagnostic=None):
    """Strict installed receipt contract; never equate a request with reread."""
    def refused(category):
        if diagnostic is not None:
            diagnostic.append(category)
        return False

    stopped = generation is None
    if response.returncode != (1 if stopped else 0):
        return refused("returncode")
    if response.stderr.strip():
        return refused("stderr_nonempty")
    try:
        row = json.loads(response.stdout)
    except (ValueError, TypeError):
        return refused("json_parse")
    if not isinstance(row, dict) or response.stdout.count("\n") != 1:
        return refused("json_framing")
    if check:
        if row.get("decision") != ("NOT_RUNNING" if stopped else "RELOAD_SAFE"):
            return refused("decision")
        if row.get("authorization") != "NONE":
            return refused("authorization")
        if row.get("physical_transition_allowed") is not False:
            return refused("physical_transition_allowed")
        if row.get("semantic_diff_verified") is not (not stopped):
            return refused("semantic_diff_verified")
        row = row.get("lifecycle_result")
    if not isinstance(row, dict) or set(row) != {
            "schema", "action", "operation_id", "code", "stage", "exit_status",
            "runtime_before", "runtime_after", "active_generation", "verification",
            "stderr_excerpt", "log_ref"}:
        return refused("lifecycle_schema")
    state = "STOPPED" if stopped else "RUNNING"
    expected_code = "NOT_RUNNING" if stopped else "RELOAD_SAFE" if check else "RELOAD_REQUESTED"
    for key, expected in (
        ("schema", 1), ("action", "reload"), ("code", expected_code),
        ("exit_status", response.returncode),
        ("stage", "preflight" if check or stopped else "signal"),
        ("verification", "refused" if stopped else "verified" if check else "requested"),
        ("runtime_before", state), ("runtime_after", state),
        ("active_generation", generation), ("operation_id", None),
        ("stderr_excerpt", None), ("log_ref", None),
    ):
        if row[key] != expected:
            return refused(key)
    return True

def verify_explicit_reload(g06, current):
    """Reuse actual G07 owner; no upstream traffic/reload experiment."""
    s04 = load("tz6v5-s04c-opnsense-native-inventory.py")
    s04.ROOTS = (*s04.ROOTS, g06.SERVICE.parent / "backend")
    generation = current["id"] if current is not None else None
    if current is not None:
        record = json.loads(g06.JOURNAL.read_bytes())
        need(record.get("phase") == "committed" and
             record.get("detail", {}).get("id") == generation and
             record.get("manifest", {}).get("schema") == 1,
             "G07_RELOAD_BOUND_OWNER_REQUIRED")
    lock = "/var/run/zapret2-lifecycle.lock"
    def image():
        snapshot = s04.snapshot()
        if current is not None:
            monitor = Path("/var/run/zapret2-supervisor-monitor.pid").read_text().strip()
            need(monitor.isdecimal(), "G07_RELOAD_MONITOR_INVALID")
            snapshot["birth"] = tuple(g06.output("/bin/ps", "-p", ident,
                "-o", "lstart=", "-o", "command=") for ident in (str(current["pid"]), monitor))
        return snapshot
    before = image()
    result = g06.run(str(g06.SERVICE), "reload", "--check", "--json", timeout=180)
    need(reload_result(result, generation, check=True), "G07_RELOAD_CHECK_RESULT_INVALID")
    need(image() == before, "G07_RELOAD_CHECK_MUTATED_STATE")
    result = g06.run(str(g06.SERVICE), "reload", timeout=180)
    need(reload_result(result, generation, check=False), "G07_RELOAD_REQUEST_RESULT_INVALID")
    after = image()
    # The original FD9 mutator may update its lock metadata; it is not a
    # Config, generation or runtime mutation. Its inode must remain the same.
    old_lock, new_lock = before["tree"].pop(lock, None), after["tree"].pop(lock, None)
    need(isinstance(old_lock, list) and isinstance(new_lock, list) and
         old_lock[:8] == new_lock[:8], "G07_RELOAD_FD9_IDENTITY_CHANGED")
    need(after == before, "G07_RELOAD_REQUEST_MUTATED_OWNER")
    print("G07_EXPLICIT_RELOAD_" + ("STOPPED" if current is None else "RUNNING") + "=PASS", flush=True)


def exact_reload_signal(trace, pid):
    """Test-only syscall witness, never log the raw trace."""
    calls = re.findall(r"\bkill\((-?\d+),\s*([^,)]+)\)\s*=\s*([^\n]+)", trace)
    signals = [(int(target), sig.strip(), result.strip()) for target, sig, result in calls
               if sig.strip() not in ("0", "SIG0")]
    return (len(signals) == 1 and signals[0][:2] in ((pid, "SIGHUP"), (pid, "1")) and
            re.fullmatch(r"0(?:\s+\(0x0\))?", signals[0][2]) is not None)


def ack_minute_diagnostic(result):
    """Only fixed receipts from the original service; never log raw output."""
    lines = result.stdout.splitlines()
    known = [label for label in ("processed", "idle", "inactive")
             if "auto-detect-minute=" + label in lines]
    refusal = [m.group(1) for line in result.stderr.splitlines()
               if (m := re.fullmatch(r"auto-detect-minute-refused=([A-Za-z]{3,64})", line))]
    guard = [m.group(1) for line in result.stderr.splitlines()
             if (m := re.fullmatch(r"S13_C3_NATIVE_ORIGINAL_CHILD_GUARD="
                 r"((?:v2|cursor|original|queue|receipt|destination|runtime|value|os|type|key|unknown):"
                 r"(?:v2|cursor|bridge|queue|receipt|destination|owner|history|fd|unknown):"
                 r"[0-9]{1,5}:[a-z_]{3,85})", line))]
    return {"rc": result.returncode, "receipt": known[0] if len(known) == 1 else "unknown",
            "processed": result.returncode == 0 and lines == ["auto-detect-minute=processed"],
            "refusal_class": refusal[-1] if refusal else None,
            "original_child_guard": guard[-1] if guard else None,
            "stderr_present": bool(result.stderr.strip())}


def verify_auto_acked_reload(g06, web, head, before):
    """One original P1/ACK input, public check/request, no packet experiment."""
    import subprocess
    import tempfile
    require_disposable_boundary_scope()
    need(os.environ.get("ZAPRET2_S14_ACK_RELOAD_DISPOSABLE") == "1" and
         not os.path.lexists("/root/zapret2-ci-tools/universal-v1"), "S14_ACK_RELOAD_DISPOSABLE_ONLY")
    schema3 = load("stage2-opnsense-schema3-native-lifecycle.py")
    c3 = load("test-tz6v5-s13-c3-real-stopped-owner-native.py")
    node = web.api("GET", "/api/zapret/settings/get")["zapret"]
    baseline = node["hostlist"]["telegramips"]
    fields = {"general": {"enabled": "1", "waninterface": "lo0", "autorestart": "off"},
              "strategy": {"trafficargs": schema3.MANAGED_SEED_STRATEGY},
              "hostlist": {"mode": "auto", "youtubedomains": "example.org"}}
    reply = subprocess.run([str(g06.SERVICE), "shared-apply-run", "strategies",
                           schema3.envelope(fields, baseline)],
                          env=schema3.owner_service_environment(), capture_output=True,
                          text=True, timeout=420, check=False)
    need(reply.returncode == 0, "S14_ACK_RELOAD_SEED_REFUSED:rc=" + str(reply.returncode))
    generation = schema3.committed_id()
    need(reply.stdout.splitlines().count("applied-id=" + generation) == 1,
         "S14_ACK_RELOAD_SEED_RECEIPT")
    pid = schema3.check_process(True)
    learning, debug_inode = schema3.schema3_receipts(generation, pid)
    row = c3.selected_learning_profile(learning)
    need(len(learning) == 1 and row["hostlist"] == "youtube", "S14_ACK_RELOAD_SEED_PROFILE")
    saved = g06.CONFIG.read_bytes(), schema3.config_identity(g06.CONFIG.lstat())
    wal = g06.JOURNAL.read_bytes(), schema3.config_identity(g06.JOURNAL.lstat())
    need(json.loads(wal[0])["manifest"]["schema"] == 2, "S14_ACK_RELOAD_SEED_WAL")
    rules = g06.rule_sets()
    need(len(rules[0]) == 2 and [int(r.split()[0]) for r in rules[0]] == [19000, 19001] and
         (g06.cold_default_rules(rules[1]) if before is None else before == ([], rules[1])),
         "S14_ACK_RELOAD_SEED_KERNEL")
    sys.path.insert(0, str(g06.SERVICE.parent / "backend"))
    from shared_apply_seal import WORK, verify_seal, _release_hash
    work = WORK / generation
    seal = verify_seal(work, owner=0)
    active = schema3.ACTIVE
    old_tree = _release_hash(active, 0)
    need(old_tree == seal["sha256"]["release"], "S14_ACK_RELOAD_SEED_TREE")
    native = Path(row["auto_inbox"])
    debug = c3.PRODUCERS / "debug.log"
    managed = active / "managed/hostlist-youtube.txt"
    found = c3.OWNED / "youtube.txt"
    domain = c3.ROOT.encode("ascii")
    need(domain not in managed.read_bytes().splitlines() and domain not in found.read_bytes().splitlines()
         and not c3.ack_files(generation, pristine_ok=True) and debug.stat().st_ino == debug_inode,
         "S14_ACK_RELOAD_SEED_NOT_PRISTINE")
    c3.append_once(native, (c3.HOST + "\n").encode("ascii"))
    c3.append_once(debug, c3.event(row["native_number"], c3.HOST, native))
    # Same original launcher named by actions_zapret.conf. Invoke it once,
    # not configctl followed by a retry: the transport can hide the actual
    # child status. Existing C3 mode 2 gives bounded refusal evidence only.
    minute = subprocess.run([str(g06.SERVICE), "auto-detect-minute"],
                            env=c3.snapshot_only_service_environment(schema3),
                            capture_output=True, text=True, timeout=85, check=False)
    diagnostic = ack_minute_diagnostic(minute)
    print("S14_ACK_RELOAD_MINUTE=" + json.dumps(diagnostic, sort_keys=True), flush=True)
    need(diagnostic["processed"], "S14_ACK_RELOAD_MINUTE_REFUSED")
    ack = c3.ack_files(generation)
    new_tree = _release_hash(active, 0)
    need(ack and domain in managed.read_bytes().splitlines() and domain in found.read_bytes().splitlines()
         and new_tree != old_tree and verify_seal(work, owner=0) == seal and
         schema3.check_process(True) == pid and g06.rule_sets() == rules and
         (g06.CONFIG.read_bytes(), schema3.config_identity(g06.CONFIG.lstat())) == saved and
         (g06.JOURNAL.read_bytes(), schema3.config_identity(g06.JOURNAL.lstat())) == wal,
         "S14_ACK_RELOAD_LEARNED_TREE_NOT_PROVEN")
    print("S14_NATIVE_ACK_RELOAD_P1=PASS", flush=True)
    s04 = load("tz6v5-s04c-opnsense-native-inventory.py")
    s04.ROOTS = (*s04.ROOTS, g06.SERVICE.parent / "backend")
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid").read_text().strip()
    need(monitor.isdecimal(), "S14_ACK_RELOAD_MONITOR")
    def image():
        value = s04.snapshot()
        value["birth"] = tuple(g06.output("/bin/ps", "-ww", "-p", ident,
            "-o", "lstart=", "-o", "command=") for ident in (str(pid), monitor))
        value["acks"] = c3.ack_files(generation)
        return value
    prior = image()
    result = g06.run(str(g06.SERVICE), "reload", "--check", "--json", timeout=180)
    diagnostic = []
    accepted = reload_result(result, generation, check=True, diagnostic=diagnostic)
    if not accepted and diagnostic == ["stderr_nonempty"]:
        diagnose_reload_stderr_routes(g06)
    need(accepted, "S14_ACK_RELOAD_CHECK_REFUSED:rc=" + str(result.returncode) +
         ":predicate=" + (diagnostic[0] if diagnostic else "none") +
         (":stderr_class=" + stderr_diagnostic(result.stderr)
          if diagnostic == ["stderr_nonempty"] else ""))
    need(image() == prior, "S14_ACK_RELOAD_CHECK_MUTATED")
    print("S14_NATIVE_ACK_RELOAD_CHECK=PASS", flush=True)
    with tempfile.TemporaryDirectory(prefix="s14-ack-reload-", dir="/root") as folder:
        trace = Path(folder) / "syscalls"
        result = g06.run("/usr/bin/truss", "-f", "-o", str(trace), str(g06.SERVICE), "reload", timeout=300)
        diagnostic = []
        accepted = reload_result(result, generation, check=False, diagnostic=diagnostic)
        if not accepted and diagnostic == ["stderr_nonempty"]:
            # Failure-only finite evidence; never print native stderr or trace.
            rows = result.stderr.splitlines()
            safe = re.compile(r'PREVIOUS_TREE_DIAG \\{"added": [0-9]{1,5}, '
                              r'"content_changed": [0-9]{1,5}, "removed": [0-9]{1,5}, '
                              r'"type_changed": [0-9]{1,5}\\}')
            known = sum(bool(safe.fullmatch(row)) for row in rows)
            print("S14_ACK_RELOAD_REQUEST_STDERR_ROUTE=" + json.dumps(
                {"stderr_size": min(len(result.stderr), 65537),
                 "stderr_lines": min(len(rows), 128), "known_tree_diag_lines": known,
                 "other_lines": min(len(rows) - known, 128),
                 "stderr_class": stderr_diagnostic(result.stderr)}, sort_keys=True),
                flush=True)
        need(accepted, "S14_ACK_RELOAD_REQUEST_REFUSED:rc=" + str(result.returncode) +
             ":predicate=" + (diagnostic[0] if diagnostic else "none"))
        need(trace.is_file() and not trace.is_symlink() and 0 < trace.stat().st_size <= 64 * 1024 * 1024,
             "S14_ACK_RELOAD_TRACE_UNAVAILABLE")
        need(exact_reload_signal(trace.read_text(errors="replace"), pid), "S14_ACK_RELOAD_SIGNAL_NOT_ATTESTED")
    after = image()
    lock = "/var/run/zapret2-lifecycle.lock"
    old_lock, new_lock = prior["tree"].pop(lock, None), after["tree"].pop(lock, None)
    need(isinstance(old_lock, list) and isinstance(new_lock, list) and old_lock[:8] == new_lock[:8] and
         prior == after and schema3.check_process(True) == pid and _release_hash(active, 0) == new_tree,
         "S14_ACK_RELOAD_REQUEST_CHANGED_OWNER")
    print("S14_NATIVE_ACK_RELOAD_EXACT_SIGNAL=PASS", flush=True)
    schema3.service_action("stop")
    schema3.stopped_receipts(generation, learning, debug_inode)
    need(schema3.check_process(False) is None and g06.rule_sets() == ([], rules[1]) and
         (g06.CONFIG.read_bytes(), schema3.config_identity(g06.CONFIG.lstat())) == saved,
         "S14_ACK_RELOAD_FINAL_STOP")
    return {"status": "PASS_S14_NATIVE_AUTO_ACKED_RELOAD", "source_sha": head,
            "original_p1_ack": True, "check_readonly": True, "exact_sighup_syscall": True,
            "unchanged_owner_config_ipfw_epoch": True, "final_stopped": True,
            "upstream_packet_behavior_tested": False}


def execute(*, negative_policy=False, batch_restore=False, ack_reload=False):
    if ack_reload:
        need(not (negative_policy or batch_restore) and
             os.environ.get("ZAPRET2_S14_ACK_RELOAD_DISPOSABLE") == "1" and
             not os.path.lexists("/root/zapret2-ci-tools/universal-v1"), "S14_ACK_RELOAD_DISPOSABLE_ONLY")
    if batch_restore:
        need(not negative_policy and os.environ.get("ZAPRET2_S14_BATCH_RESTORE_DISPOSABLE") == "1",
             "S14_BATCH_DISPOSABLE_REQUIRED")
    if negative_policy:
        need(os.environ.get("ZAPRET2_S14_NEGATIVE_POLICY_DISPOSABLE") == "1",
             "S14_NEGATIVE_POLICY_DISPOSABLE_REQUIRED")
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G07_NATIVE_LIFECYCLE") == "1" and
         os.geteuid() == 0 and os.uname().sysname == "FreeBSD" and
         Path("/usr/local/opnsense").is_dir(),
         "G07_DISPOSABLE_OPNSENSE_ROOT_REQUIRED")
    head = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
    need(re.fullmatch(r"[a-f0-9]{40}", head) is not None,
         "G07_CI_SOURCE_SHA_NOT_ATTESTED")
    g06 = load("stage2-opnsense-g06-native-shared-voice.py")
    g05 = load("stage2-opnsense-g05-wan-save.py")
    core = load("stage2-opnsense-real-native-voice-http.py")
    boot = load("stage2-opnsense-real-native-boot-syshook.py")
    # G04 earlier in this SAME disposable VM installed and reinstalled
    # the exact real Mk archive and upstream engine with saved user-empty
    # Traffic Strategy/YouTube Domains.
    need(g06.ENGINE.is_file() and not g06.ENGINE.is_symlink(),
         "G07_REAL_INSTALLED_V1_0_7_ENGINE_REQUIRED")
    engine_sha = hashlib.sha256(g06.ENGINE.read_bytes()).hexdigest()
    original = g06.CONFIG.read_bytes()
    node = ET.fromstring(original).find("./OPNsense/Zapret")
    need(node is not None and node.findtext("general/enabled") == "0" and
         not (node.findtext("general/waninterface") or "") and
         not (node.findtext("strategy/trafficargs") or "") and
         not (node.findtext("hostlist/youtubedomains") or ""),
         "G07_G04_COLD_EMPTY_USER_CONFIG_NOT_QUALIFIED")
    before = g06.prestart_rule_sets()
    need(not g06.PID.exists() and not g06.PID.is_symlink() and
         not g06.JOURNAL.exists() and not g06.JOURNAL.is_symlink(),
         "G07_G04_LEFT_ACTIVE_OR_SEALED_OWNER")
    foreign_config = boot.config_except_model(original)
    web = core.GuestHttps()
    core.login(web)
    status(web, "stopped")
    if not (batch_restore or ack_reload):
        refused_first_start(web, core)
    need(g06.CONFIG.read_bytes() == original and
         g06.prestart_rule_sets() == before and not g06.PID.exists() and
         not g06.JOURNAL.exists() and not g06.JOURNAL.is_symlink(),
         "G07_MISSING_WAN_REFUSAL_MUTATED_NATIVE_OWNER")

    apply_wan_only(web, g05)
    status(web, "stopped")
    need(g06.prestart_rule_sets() == before and not g06.PID.exists() and
         not g06.JOURNAL.exists() and not g06.JOURNAL.is_symlink(),
         "G07_WAN_ONLY_SAVE_STARTED_SERVICE")

    if negative_policy:
        return verify_negative_policy(g06, web, head)
    if ack_reload:
        return verify_auto_acked_reload(g06, web, head, before)

    # First real lower GUI Apply with valid saved WAN and enabled=1.
    # The later ordinary profile is deliberately unscoped by HOSTLIST.
    # The saved-empty fixture must not rely on implicit default List.
    g06.strategies(web, "", first=True, target_mode="all")
    g06.require_all_target_mode()
    foreign = g06.first_foreign_rules(before)
    first = g06.running(engine_sha, foreign, voice=0, ordinary=0,
                        page="strategies")
    status(web, "started")

    if batch_restore:
        return verify_batch_restore(g06, web, head, first, foreign)

    with boundary_witnesses(g06, BOUNDARY_NUMBERS):
        _, boundary_foreign = g06.rule_sets()
        result = execute_lifecycle(web, g06, core, boot, foreign_config, engine_sha,
                                   head, first, boundary_foreign)
        verify_upper_ordinary_refusal(g06)
        result["ordinary_upper_boundary_19099_refusal"] = True
    need(g06.rule_sets() == ([], foreign), "G07_BOUNDARY_FOREIGN_BASELINE_NOT_RESTORED")
    result["ordinary_lifecycle_foreign_boundary_witnesses_preserved"] = True
    result["native_default_accept_confirmed"] = True
    return result


def execute_lifecycle(web, g06, core, boot, foreign_config, engine_sha, head, first, foreign):
    # The actual lower service button (stock API), not direct kernel edits.
    action(web, "stop")
    status(web, "stopped")
    rules, unchanged = g06.rule_sets()
    need(not rules and unchanged == foreign and not g06.PID.exists(),
         "G07_GUI_STOP_LEFT_NATIVE_PID_OR_IPFW")

    verify_explicit_reload(g06, None)

    # S05c2b: WAN is saved, owner is STOPPED, engine is installed. Hold
    # precisely the ORIGINAL FD9, then send an unmocked authenticated HTTP
    # Start and require the real bounded lockf rc75 refusal, no side effects.
    lock = Path("/var/run/zapret2-lifecycle.lock")
    marker = lock.lstat()
    need(stat.S_ISREG(marker.st_mode) and marker.st_uid == 0 and
         marker.st_nlink == 1 and not (marker.st_mode & 0o022),
         "G07_ORIGINAL_FD9_UNQUALIFIED")
    before_busy = g06.CONFIG.read_bytes()
    with lock.open("r+b", buffering=0) as holder:
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            req = urllib.request.Request(
                core.ORIGIN + "/api/zapret/service/start",
                data=b"", method="POST",
                headers={"X-CSRFToken": web.csrf_token,
                         "Accept": "application/json",
                         "Referer": core.ORIGIN + "/ui/zapret"})
            try:
                with web.client.open(req, timeout=90):
                    raise Refusal("G07_FD9_BUSY_START_FALSE_HTTP_200")
            except urllib.error.HTTPError as error:
                try:
                    result = json.loads(error.read(8192))
                except ValueError:
                    raise Refusal("G07_FD9_BUSY_START_NOT_JSON") from None
                need(400 <= error.code < 600 and isinstance(result, dict)
                     and result.get("errorMessage") ==
                     "Zapret2 Start refused: original lifecycle lock is busy.",
                     "G07_FD9_BUSY_START_CAUSE_NOT_DELIVERED")
        finally:
            fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
    need(g06.CONFIG.read_bytes() == before_busy and
         g06.rule_sets() == ([], foreign) and not g06.PID.exists(),
         "G07_FD9_BUSY_START_MUTATED_CONFIG_IPFW_ENGINE")

    action(web, "start")
    again = g06.running(engine_sha, foreign, voice=0, ordinary=0,
                        page="strategies")
    status(web, "started")
    need(again["id"] == first["id"] and again["pid"] != first["pid"],
         "G07_GUI_START_DID_NOT_RESTORE_COMMON_OWNER")

    action(web, "restart")
    restart = g06.running(engine_sha, foreign, voice=0, ordinary=0,
                          page="strategies")
    status(web, "started")
    # S13 explicit Restart creates a new committed generation, unlike Start.
    need(restart["id"] != again["id"] and restart["pid"] != again["pid"],
         "G07_GUI_RESTART_DID_NOT_ROTATE_ONE_ENGINE")

    # Lower Apply adds one actual scoped ordinary rule to the same owner.
    g06.strategies(web, g06.ORDINARY)
    combined = g06.running(engine_sha, foreign, voice=0, ordinary=1,
                           page="strategies")
    need(combined["id"] != restart["id"] and combined["pid"] != restart["pid"],
         "G07_LOWER_APPLY_DID_NOT_COMMIT_ORDINARY")
    status(web, "started")

    verify_explicit_reload(g06, combined)

    # Invalid strategy must fail with explicit native validation and no
    # change to saved Config, PID or IPFW; no auto-retry of ambiguous Apply.
    saved = g06.CONFIG.read_bytes()
    model = web.api("GET", "/api/zapret/settings/get")["zapret"]
    baseline = model["hostlist"]["telegramips"]
    bad = web.api("POST", "/api/zapret/settings/apply", [
        ("zapret[sync][telegramips_baseline]", baseline),
        ("zapret[strategy][trafficargs]", "--not-a-real-dvtws2-option")])
    need(bad.get("result") == "failed" and bad.get("applied") is False and
         bad.get("requires_review") is not True and
         g06.CONFIG.read_bytes() == saved and
         g06.running(engine_sha, foreign, 0, 1, "strategies") == combined,
         "G07_INVALID_LOWER_APPLY_MUTATED_NATIVE_OWNER")

    combined = verify_stock_configd(web, g06, engine_sha, foreign, combined)
    g06.strategies(web, "")
    cleared = g06.running(engine_sha, foreign, voice=0, ordinary=0,
                          page="strategies")
    need(cleared["id"] != combined["id"] and not cleared["rules"],
         "G07_REMOVING_LAST_ORDINARY_DID_NOT_CLEAR_IPFW")
    action(web, "stop")
    status(web, "stopped")
    owned, after_foreign = g06.rule_sets()
    need(not owned and not g06.PID.exists() and after_foreign == foreign and
         boot.config_except_model(g06.CONFIG.read_bytes()) == foreign_config,
         "G07_FINAL_GUI_STOP_CHANGED_FOREIGN_CONFIG_OR_IPFW")
    return {
        "status": "PASS_G07_REAL_HTTPS_GUI_LIFECYCLE_AND_LOWER_APPLY",
        "source_sha": head, "real_engine_sha256": engine_sha,
        "missing_wan_first_start_refused_no_mutation": True,
        "disabled_wan_save_preserves_stopped_state": True,
        "first_https_lower_apply_real_process": True,
        "https_stop_start_restart_real_one_engine": True,
        "common_real_http_start_stop_restart_terminal_receipts": True,
        "stock_system_services_configd_start_stop_restart": True,
        "stock_reconfigure_running_noop_stopped_on_start": True,
        "real_wan_ready_held_original_fd9_start_refusal": True,
        "lower_apply_ordinary_add_remove_exact_ipfw": True,
        "invalid_profile_apply_refused_unchanged": True,
        "saved_wan_and_foreign_config_ipfw_preserved": True,
        "original_fd9_shared_owner": True,
        "explicit_reload_check_and_request_running_stopped": True,
        "physical_owner_browser_tested": False,
        "real_network_dpi_or_voice_media_tested": False,
        "power_loss_recovery_tested": False,
    }


def main():
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return 0
    try:
        need(sys.argv[1:] in (["run"], ["run-negative-policy"], ["run-batch-restore"], ["run-ack-reload"]),
             "G07_RUN_OR_SELF_TEST_REQUIRED")
        record = execute(negative_policy=sys.argv[1:] == ["run-negative-policy"],
                         batch_restore=sys.argv[1:] == ["run-batch-restore"],
                         ack_reload=sys.argv[1:] == ["run-ack-reload"])
    except (Refusal, OSError, ValueError, KeyError, TypeError,
            urllib.error.URLError, ET.ParseError) as error:
        print("G07_NATIVE_LIFECYCLE=REFUSED:" + str(error), file=sys.stderr)
        return 2
    print("G07_NATIVE_LIFECYCLE=" + json.dumps(record, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
