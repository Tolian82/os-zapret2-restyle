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


def force_seed_rules(manifest):
    """Fixed fixture seed: no Voice, exactly TCP/443 and Auto RST feedback."""
    expected = {
        19000: "divert 989 tcp from any to any 443 out not diverted not sockarg xmit lo0".split(),
        19001: "divert 989 tcp from any 443 to any tcpflags rst in not diverted recv lo0".split(),
    }
    need(manifest == {"rule_base": 19000, "rule_max": 19099,
                      "rules": expected, "tables": {}},
         "S14_FORCE_BOUNDARY_SEED_MANIFEST_UNQUALIFIED")
    return [f"{n:05d} " + " ".join(argv) for n, argv in expected.items()]


def verify_force_boundaries(g06, web, head, before):
    """S14.7: actual bound Auto Force with exact foreign boundary witnesses.

    Reuse the native Auto owner/retirement checks; suspend only the attested
    child in the disposable guest to exercise the already specified force path.
    No production signal or alternate service owner is introduced.
    """
    import subprocess
    require_disposable_boundary_scope()
    need(os.environ.get("ZAPRET2_S14_FORCE_BOUNDARY_DISPOSABLE") == "1" and
         not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
         "S14_FORCE_BOUNDARY_DISPOSABLE_REQUIRED")
    schema3 = load("stage2-opnsense-schema3-native-lifecycle.py")
    node = web.api("GET", "/api/zapret/settings/get")["zapret"]
    baseline = node["hostlist"]["telegramips"]
    need(isinstance(baseline, str), "S14_FORCE_BOUNDARY_FORM_UNQUALIFIED")
    fields = {"general": {"enabled": "1", "waninterface": "lo0"},
              "strategy": {"trafficargs": schema3.MANAGED_SEED_STRATEGY},
              "hostlist": {"mode": "auto", "youtubedomains": "example.org"}}
    reply = subprocess.run([str(g06.SERVICE), "shared-apply-run", "strategies",
                           schema3.envelope(fields, baseline)],
                          env=schema3.owner_service_environment(), capture_output=True,
                          text=True, timeout=420, check=False)
    need(reply.returncode == 0, "S14_FORCE_BOUNDARY_AUTO_SEED_REFUSED:rc=" + str(reply.returncode))
    initial = schema3.committed_id()
    need(reply.stdout.splitlines().count("applied-id=" + initial) == 1,
         "S14_FORCE_BOUNDARY_AUTO_SEED_RECEIPT")
    saved = g06.CONFIG.read_bytes(), schema3.config_identity(g06.CONFIG.lstat())
    model = ET.fromstring(saved[0]).find("./OPNsense/Zapret")
    need(model is not None and model.findtext("general/enabled") == "1" and
         model.findtext("general/waninterface") == "lo0" and model.findtext("hostlist/mode") == "auto" and
         model.findtext("hostlist/youtubedomains") == "example.org" and
         model.findtext("strategy/trafficargs") == schema3.MANAGED_SEED_STRATEGY,
         "S14_FORCE_BOUNDARY_SEED_CONFIG")
    # TCP Auto has the ordinary outbound rule AND the original narrowly
    # scoped inbound RST rule. Attest both from the installed sealed release,
    # rather than treating the latter as an unexpected ordinary rule.
    sys.path.insert(0, str(g06.SERVICE.parent / "backend"))
    from voice_ipfw_adapter import shared_release_manifest
    from shared_apply_seal import WORK, verify_seal
    work = WORK / initial
    verify_seal(work, owner=0)
    manifest = shared_release_manifest(work / "release")
    expected = force_seed_rules(manifest)
    owned, foreign = g06.rule_sets()
    foreign_ok = g06.cold_default_rules(foreign) if before is None else before == ([], foreign)
    print("S14_FORCE_BOUNDARY_SEED_KERNEL_SCOPE=" + json.dumps({
        "owned_count": len(owned), "expected_count": len(expected),
        "owned_exact": owned == expected, "foreign_count": len(foreign),
        "foreign_unchanged": foreign_ok, "cold": before is None,
    }, sort_keys=True), flush=True)
    need(owned == expected and foreign_ok, "S14_FORCE_BOUNDARY_SEED_KERNEL")
    require_default_policy(g06)

    def unchanged_config():
        return (g06.CONFIG.read_bytes(), schema3.config_identity(g06.CONFIG.lstat())) == saved

    def running(expected_foreign):
        ident = schema3.committed_id()
        pid = schema3.check_process(True)
        wal = json.loads(g06.JOURNAL.read_bytes())
        need(wal["phase"] == "committed" and wal["detail"]["id"] == ident and
             wal["manifest"]["schema"] == 2 and pid is not None and
             g06.rule_sets() == (owned, expected_foreign) and unchanged_config(),
             "S14_FORCE_BOUNDARY_RUNNING_OWNER")
        learning, debug = schema3.schema3_receipts(ident, pid)
        return ident, pid, wal, learning, debug

    def retired(prior):
        ident, _, _, learning, debug = prior
        archive = schema3.EPOCHS / ident / "learning-retirement"
        ready = json.loads((archive / "ready.json").read_bytes())
        need(ready.get("generation") == ident and ready.get("intent_sha256") ==
             hashlib.sha256((archive / "intent.json").read_bytes()).hexdigest() and
             (archive / "old-debug.log").stat().st_ino == debug and
             all(not Path(row["auto_inbox"]).exists() and
                 (archive / ("old-" + Path(row["auto_inbox"]).name)).is_file()
                 for row in learning), "S14_FORCE_BOUNDARY_RETIREMENT")

    # The independent owner attestation and test-only suspension both occur
    # inside the original FD9. No caller-supplied PID is signalled directly.
    def suspend(prior):
        ident, pid, wal, _, _ = prior
        probe = r'''
import os, signal, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from auto_detect_owner import attest_learning_running_generation
from neutral_root_stage import verify_original_operation_pins
from shared_apply_operation import SharedApplyOperation
from shared_apply_seal import WORK
from voice_ipfw_adapter import require_lifecycle_lock
require_lifecycle_lock()
if (os.environ.get('ZAPRET2_S14_FORCE_BOUNDARY_DISPOSABLE') != '1' or
        os.environ.get('GITHUB_ACTIONS') != 'true' or
        os.path.lexists('/root/zapret2-ci-tools/universal-v1')):
    raise RuntimeError('S14_FORCE_SUSPEND_SCOPE')
store = SharedApplyOperation(owner=0)
record = store.read()
verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
proof = attest_learning_running_generation()
if (record['phase'] != 'committed' or record['manifest']['schema'] != 2 or
        record['detail']['id'] != sys.argv[2] or
        proof.operation_id != sys.argv[2] or proof.generation != sys.argv[2] or
        proof.owner_candidate_sha256 != record['detail']['candidate'] or
        proof.owner.pid != int(sys.argv[3]) or store.read() != record or
        attest_learning_running_generation() != proof):
    raise RuntimeError('S14_FORCE_SUSPEND_OWNER_CHANGED')
os.kill(proof.owner.pid, signal.SIGSTOP)
print('S14_FORCE_SUSPENDED_EXACT_OWNER=PASS')
'''
        result = g06.run("/bin/sh", "-c",
            'exec 9</var/run/zapret2-lifecycle.lock; /usr/bin/lockf -s -t 5 9 && exec "$@"',
            "s14-force-boundary", str(g06.SERVICE.with_name("python_runtime.sh")),
            "-c", probe, str(g06.SERVICE.parent / "backend"), ident, str(pid), timeout=90)
        need(result.returncode == 0 and result.stdout.splitlines() ==
             ["S14_FORCE_SUSPENDED_EXACT_OWNER=PASS"] and
             g06.output("/bin/ps", "-p", str(pid), "-o", "state=").strip().startswith("T") and
             json.loads(g06.JOURNAL.read_bytes()) == wal and unchanged_config(),
             "S14_FORCE_BOUNDARY_SUSPEND_REFUSED")

    def force(verb):
        need(verb in ("start", "restart", "stop"), "S14_FORCE_BOUNDARY_VERB")
        return subprocess.run([str(g06.SERVICE), verb, "--force"],
                              env=schema3.owner_service_environment(), capture_output=True,
                              text=True, timeout=420, check=False)

    def replacement(verb, prior, expected_foreign, *, killed):
        result = force(verb)
        need(result.returncode == 0, "S14_FORCE_BOUNDARY_" + verb.upper() + "_REFUSED:rc=" + str(result.returncode))
        current = running(expected_foreign)
        ident, pid, wal, _, _ = current
        lines = result.stdout.splitlines()
        need(ident != prior[0] and pid != prior[1] and wal["previous"] == prior[2]["detail"] and
             wal["previous_manifest"] == prior[2]["manifest"] and
             wal["detail"]["candidate"] == prior[2]["detail"]["candidate"] and
             lines[-1:] == ["native-common-boot=" + ident] and
             lines.count("native-common-stop-force=killed") == int(killed) and
             lines.count("native-common-stopped=" + prior[0]) == int(killed),
             "S14_FORCE_BOUNDARY_" + verb.upper() + "_RECEIPT")
        retired(prior)
        return current

    prior = running(foreign)
    schema3.service_action("stop")
    schema3.stopped_receipts(prior[0], prior[3], prior[4])
    need(schema3.check_process(False) is None and g06.rule_sets() == ([], foreign) and
         json.loads(g06.JOURNAL.read_bytes()) == prior[2] and unchanged_config(),
         "S14_FORCE_BOUNDARY_SEED_STOP")
    with boundary_witnesses(g06, BOUNDARY_NUMBERS):
        _, boundary_foreign = g06.rule_sets()
        # Unqualified residual ordinary upper bound must not be repaired by force.
        with boundary_witnesses(g06, (19099,), require_absent=True) as expected:
            refused = force("start")
            need(refused.returncode != 0 and not any(line.startswith("native-common-boot=")
                 for line in refused.stdout.splitlines()) and not g06.PID.exists() and
                 json.loads(g06.JOURNAL.read_bytes()) == prior[2] and unchanged_config() and
                 boundary_rows(g06.output("/sbin/ipfw", "-q", "list", timeout=15).splitlines()) == expected,
                 "S14_FORCE_BOUNDARY_UPPER_ORDINARY_FALSE_ADMISSION")
        print("S14_NATIVE_FORCE_19099_REFUSAL=PASS", flush=True)
        prior = replacement("start", prior, boundary_foreign, killed=False)
        print("S14_NATIVE_FORCE_START_STOPPED_BOUNDARIES=PASS", flush=True)
        suspend(prior)
        prior = replacement("restart", prior, boundary_foreign, killed=True)
        print("S14_NATIVE_FORCE_RESTART_BOUNDARIES=PASS", flush=True)
        suspend(prior)
        prior = replacement("start", prior, boundary_foreign, killed=True)
        print("S14_NATIVE_FORCE_START_BLOCKER_BOUNDARIES=PASS", flush=True)
        suspend(prior)
        result = force("stop")
        lines = result.stdout.splitlines()
        need(result.returncode == 0 and lines.count("native-common-stop-force=killed") == 1 and
             lines.count("native-common-stopped=" + prior[0]) == 1 and
             schema3.check_process(False) is None and g06.rule_sets() == ([], boundary_foreign) and
             json.loads(g06.JOURNAL.read_bytes()) == prior[2] and unchanged_config(),
             "S14_FORCE_BOUNDARY_STOP_REFUSED:rc=" + str(result.returncode))
        schema3.stopped_receipts(prior[0], prior[3], prior[4])
        print("S14_NATIVE_FORCE_STOP_BOUNDARIES=PASS", flush=True)
    need(g06.rule_sets() == ([], foreign) and unchanged_config(), "S14_FORCE_BOUNDARY_FINAL_BASELINE")
    return {"status": "PASS_S14_NATIVE_FORCE_IPFW_BOUNDARIES", "source_sha": head,
            "forced_stop": True, "forced_restart": True, "forced_start_blocker": True,
            "stopped_force_start": True, "unqualified_19099_refused": True,
            "own_19000_attested": True, "foreign_boundary_numbers": list(BOUNDARY_NUMBERS),
            "foreign_ipfw_and_config_unchanged": True, "native_default_accept_confirmed": True,
            "final_stopped": True, "operator_device_touched": False}


def self_test():
    # Original manifest compiler produces two rules for the exact TCP Auto
    # fixture. Reject an absent RST or any extra rule, not just wrong count.
    sys.path.insert(0, str(ROOT.parent / "src/opnsense/scripts/OPNsense/Zapret/backend"))
    from voice_firewall_transaction import prepare_desired
    capture = {"schema": 1, "rule_base": 19000, "rule_max": 19099,
               "ordinary_rule_base": 19000, "divert_port": 989,
               "wan": "lo0", "voice": []}
    seed = prepare_desired(capture, "443", "", auto_rst_tcp="443")
    need(len(force_seed_rules(seed)) == 2, "S14_FORCE_SEED_RST_EXPECTED")
    for wrong in (prepare_desired(capture, "443", ""),
                  prepare_desired(capture, "443", "53", auto_rst_tcp="443"),
                  prepare_desired(capture, "80", "", auto_rst_tcp="80")):
        try:
            force_seed_rules(wrong)
        except Refusal:
            pass
        else:
            raise AssertionError("S14_FORCE_WRONG_SEED_ACCEPTED")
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
            need(reload_result(response(row), generation, check=check),
                 "G07_FAST_RELOAD_RECEIPT_REJECTED")
            need(not reload_result(response({**row, "verification": "uncertain"}), generation, check=check),
                 "G07_FAST_FALSE_RELOAD_RECEIPT_ACCEPTED")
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


def reload_result(response, generation, *, check):
    """Strict installed receipt contract; never equate a request with reread."""
    stopped = generation is None
    if response.returncode != (1 if stopped else 0) or response.stderr.strip():
        return False
    try:
        row = json.loads(response.stdout)
    except (ValueError, TypeError):
        return False
    if not isinstance(row, dict) or response.stdout.count("\n") != 1:
        return False
    if check:
        if (row.get("decision") != ("NOT_RUNNING" if stopped else "RELOAD_SAFE") or
                row.get("authorization") != "NONE" or
                row.get("physical_transition_allowed") is not False or
                row.get("semantic_diff_verified") is not (not stopped)):
            return False
        row = row.get("lifecycle_result")
    if not isinstance(row, dict) or set(row) != {
            "schema", "action", "operation_id", "code", "stage", "exit_status",
            "runtime_before", "runtime_after", "active_generation", "verification",
            "stderr_excerpt", "log_ref"}:
        return False
    state = "STOPPED" if stopped else "RUNNING"
    expected_code = "NOT_RUNNING" if stopped else "RELOAD_SAFE" if check else "RELOAD_REQUESTED"
    return (row["schema"] == 1 and row["action"] == "reload" and
            row["code"] == expected_code and row["exit_status"] == response.returncode and
            row["stage"] == ("preflight" if check or stopped else "signal") and
            row["verification"] == ("refused" if stopped else "verified" if check else "requested") and
            row["runtime_before"] == state and row["runtime_after"] == state and
            row["active_generation"] == generation and row["operation_id"] is None and
            row["stderr_excerpt"] is None and row["log_ref"] is None)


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


def execute(*, negative_policy=False, batch_restore=False, force_boundaries=False):
    if force_boundaries:
        need(not (negative_policy or batch_restore) and
             os.environ.get("ZAPRET2_S14_FORCE_BOUNDARY_DISPOSABLE") == "1" and
             not os.path.lexists("/root/zapret2-ci-tools/universal-v1"),
             "S14_FORCE_BOUNDARY_DISPOSABLE_REQUIRED")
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
    if not (batch_restore or force_boundaries):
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
    if force_boundaries:
        return verify_force_boundaries(g06, web, head, before)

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
        need(sys.argv[1:] in (["run"], ["run-negative-policy"], ["run-batch-restore"], ["run-force-boundaries"]),
             "G07_RUN_OR_SELF_TEST_REQUIRED")
        record = execute(negative_policy=sys.argv[1:] == ["run-negative-policy"],
                         batch_restore=sys.argv[1:] == ["run-batch-restore"],
                         force_boundaries=sys.argv[1:] == ["run-force-boundaries"])
    except (Refusal, OSError, ValueError, KeyError, TypeError,
            urllib.error.URLError, ET.ParseError) as error:
        print("G07_NATIVE_LIFECYCLE=REFUSED:" + str(error), file=sys.stderr)
        return 2
    print("G07_NATIVE_LIFECYCLE=" + json.dumps(record, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
