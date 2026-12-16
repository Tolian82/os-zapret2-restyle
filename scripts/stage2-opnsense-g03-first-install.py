#!/usr/bin/env python3
"""G03 real configd → GUI-selected upstream first-install on disposable OPNsense."""
import base64
import hashlib
import json
import os
import re
import runpy
import secrets
import shlex
import stat
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path("/usr/local/etc/zapret2")
STATE = Path("/var/db/zapret2-restyle")
LAUNCHER = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/setup_launcher.sh")
RELEASE = "v1.0.7"


class Refusal(Exception):
    pass


def need(condition, message):
    if not condition:
        raise Refusal(message)


def run(argv, timeout=45):
    return subprocess.run(argv, text=True, capture_output=True,
                          timeout=timeout, check=False)


def status():
    p = run([str(LAUNCHER), "status"])
    need(p.returncode == 0, "G03_RUNTIME_STATUS_FAILED")
    data = dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)
    need(set(data) >= {"installed", "service", "version", "setup", "busy"},
         "G03_RUNTIME_STATUS_FIELDS_MISSING")
    return data


def dispatch_and_poll():
    # The actual selected-release action used by ServiceController.php.
    response = run(["/usr/local/sbin/configctl", "zapret", "setup_install", RELEASE])
    need(response.returncode == 0 and response.stdout.strip() == "OK",
         "G03_NATIVE_CONFIGD_DISPATCH_FAILED:" + response.stderr[-250:])
    deadline = time.monotonic() + 300
    saw_busy = False
    while time.monotonic() < deadline:
        current = status()
        saw_busy |= current["busy"] == "1" or current["setup"] == "installing"
        if (current["busy"] == "0" and current["setup"] == "ready" and
            current["installed"] == "1" and current["service"] == "stopped" and
            current["version"] == RELEASE and saw_busy):
            return current
        if current["busy"] == "0" and current["setup"] == "failed" and saw_busy:
            raise Refusal("G03_SETUP_WORKER_REPORTED_FAILURE")
        time.sleep(1)
    raise Refusal("G03_INSTALL_DID_NOT_REACH_VERIFIED_READY_STOPPED")


def await_original_fd9_idle(read_guard, snapshot, baseline, *, label, sleep, attempts=30):
    for _ in range(attempts):
        if snapshot() != baseline:
            raise ValueError(label + '_STATE_CHANGED')
        response = read_guard()
        if response.returncode != 0:
            raise ValueError(label + '_GUARD_DISPATCH_FAILED')
        try:
            row = json.loads(response.stdout.strip())
        except (ValueError, TypeError):
            raise ValueError(label + '_GUARD_INVALID') from None
        if type(row) is not dict or type(row.get('busy')) is not bool:
            raise ValueError(label + '_GUARD_INVALID')
        if snapshot() != baseline:
            raise ValueError(label + '_STATE_CHANGED')
        if (row['busy'] is False and row.get('owner') == 'none' and
                row.get('state') == 'idle' and row.get('reason') == 'available'):
            return
        if not (row['busy'] is True and row.get('owner') == 'lifecycle' and
                row.get('state') == 'locked' and row.get('reason') == 'lifecycle_lock_busy'):
            raise ValueError(label + '_GUARD_OTHER_OWNER')
        sleep(0.5)
    raise ValueError(label + '_FD9_NOT_RELEASED')


def five_list_guard_self_test():
    from types import SimpleNamespace
    import unittest

    idle = dict(busy=False, owner='none', state='idle', reason='available')
    locked = dict(busy=True, owner='lifecycle', state='locked', reason='lifecycle_lock_busy')

    class GuardBoundary(unittest.TestCase):
        def run_case(self, rows, snapshots=None, label='RUNNING', attempts=3):
            state = (b'config', b'wal', 'pid+birth+monitor')
            calls, pauses = [], []
            sequence = iter(rows)
            images = iter(snapshots) if snapshots is not None else None
            def read():
                calls.append(1)
                row = next(sequence)
                return row if isinstance(row, SimpleNamespace) else SimpleNamespace(returncode=0, stdout=json.dumps(row))
            def snapshot():
                return state if images is None else next(images)
            await_original_fd9_idle(read, snapshot, state, label=label, sleep=pauses.append, attempts=attempts)
            return len(calls), pauses
        def test_idle_running(self): self.assertEqual(self.run_case([idle]), (1, []))
        def test_idle_stopped(self): self.assertEqual(self.run_case([idle], label='STOPPED'), (1, []))
        def test_lifecycle_release(self): self.assertEqual(self.run_case([locked, locked, idle]), (3, [.5,.5]))
        def test_automated_busy(self):
            with self.assertRaisesRegex(ValueError, 'OTHER_OWNER'): self.run_case([{**locked,'owner':'automated','state':'running','reason':'strategy_lab_active'}])
        def test_circular_busy(self):
            with self.assertRaisesRegex(ValueError, 'OTHER_OWNER'): self.run_case([{**locked,'owner':'circular','state':'restore_failed','reason':'circular_active'}])
        def test_guard_invalid(self):
            with self.assertRaisesRegex(ValueError, 'INVALID'): self.run_case([{**idle,'busy':'false'}])
        def test_guard_failure(self):
            with self.assertRaisesRegex(ValueError, 'DISPATCH_FAILED'): self.run_case([SimpleNamespace(returncode=1,stdout='')])
        def test_state_change(self):
            with self.assertRaisesRegex(ValueError, 'STATE_CHANGED'): self.run_case([idle],[(b'config',b'wal','pid+birth+monitor'),(b'foreign',b'wal','pid+birth+monitor')])
        def test_not_released(self):
            with self.assertRaisesRegex(ValueError, 'FD9_NOT_RELEASED'): self.run_case([locked]*3)
        def test_unknown_busy(self):
            with self.assertRaisesRegex(ValueError, 'OTHER_OWNER'): self.run_case([{**locked,'reason':'unknown'}])

    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(GuardBoundary))
    need(result.wasSuccessful() and result.testsRun == 10,
         "FIVE_HOSTLIST_GUARD_SOURCE_FAILED")
    print("PASS_FIVE_HOSTLIST_FD9_GUARD_10_CASES")


def five_hostlist_wal_evidence(record):
    """Project a single WAL observation into fixed labels, not recovery authority.

    No paths, inode numbers, digests, Config values or raw journal data leave
    the disposable guest. Missing/malformed evidence never implies a clean
    transaction. A ready pin does not assert that a rename did not occur.
    """
    names = ("youtube", "user", "auto")
    unknown = {"phase": "unknown", "predecessor": "unknown",
               "stages": {name: "unknown" for name in names},
               "post_rows_recorded": False, "launch_claim_recorded": False}
    if type(record) is not dict:
        return unknown
    phase = record.get("phase")
    if phase not in ("prepared", "activating", "found-files-writing",
                     "found-files-written", "found-config-saving",
                     "found-config-saved", "found-restoring", "committed", "restored"):
        return unknown
    result = {**unknown, "phase": phase}
    running = record.get("running_predecessor")
    stopped = record.get("stopped_predecessor")
    if type(running) is dict and "stopped_predecessor" not in record:
        result["predecessor"] = "running"
        result["launch_claim_recorded"] = running.get("found_launch_claimed") is True
    elif type(stopped) is dict and "running_predecessor" not in record:
        result["predecessor"] = "stopped"
        result["launch_claim_recorded"] = stopped.get("found_launch_claimed") is True
    elif "running_predecessor" not in record and "stopped_predecessor" not in record:
        result["predecessor"] = "unmarked"
    found = record.get("found")
    if type(found) is not dict:
        return result
    stages = found.get("stages")
    if type(stages) is dict and set(stages) <= set(names):
        for name in names:
            row = stages.get(name)
            if name not in stages:
                result["stages"][name] = "not-recorded"
            elif type(row) is dict and row.get("state") in ("ready", "installed") and type(row.get("pin")) is dict:
                result["stages"][name] = row["state"]
    post = found.get("post")
    result["post_rows_recorded"] = (type(post) is dict and set(post) == set(names) and
                             all(type(post[n]) is dict for n in names))
    return result


def five_hostlist_wal_evidence_self_test():
    import unittest

    class Evidence(unittest.TestCase):
        def test_empty_prefix(self):
            value = five_hostlist_wal_evidence({"phase": "found-files-writing",
                "running_predecessor": {}, "found": {"stages": {}}})
            self.assertEqual(value["predecessor"], "running")
            self.assertEqual(set(value["stages"].values()), {"not-recorded"})
        def test_partial_prefix(self):
            value = five_hostlist_wal_evidence({"phase": "found-files-writing", "found": {
                "stages": {"youtube": {"state": "installed", "pin": {"inode": 123}},
                           "user": {"state": "ready", "pin": {"temp": "private"}}}}})
            self.assertEqual(value["stages"], {"youtube": "installed", "user": "ready", "auto": "not-recorded"})
            self.assertFalse(value["post_rows_recorded"])
            self.assertNotIn("private", json.dumps(value))
            self.assertNotIn("123", json.dumps(value))
        def test_all_installed(self):
            names = ("youtube", "user", "auto")
            value = five_hostlist_wal_evidence({"phase": "found-files-written", "found": {
                "stages": {n: {"state": "installed", "pin": {}} for n in names},
                "post": {n: {} for n in names}}, "stopped_predecessor": {"found_launch_claimed": True}})
            self.assertEqual(set(value["stages"].values()), {"installed"})
            self.assertTrue(value["post_rows_recorded"])
            self.assertTrue(value["launch_claim_recorded"])
            self.assertEqual(value["predecessor"], "stopped")
        def test_untrusted_fields(self):
            for record in (None, [], {"phase": "SECRET"}, {"phase": ["private"]},
                    {"phase": "found-files-writing", "found": {"stages": {"secret.example": {}}}},
                    {"phase": "found-files-writing", "found": {"stages": {"youtube": {"state": "SECRET", "pin": {}}}}}):
                value = five_hostlist_wal_evidence(record)
                self.assertEqual(value["stages"]["youtube"], "unknown")
                self.assertNotIn("SECRET", json.dumps(value))
                self.assertNotIn("secret.example", json.dumps(value))
        def test_ambiguous_marker(self):
            value = five_hostlist_wal_evidence({"phase": "found-files-writing",
                "running_predecessor": {"found_launch_claimed": True}, "stopped_predecessor": {}})
            self.assertEqual(value["predecessor"], "unknown")
            self.assertFalse(value["launch_claim_recorded"])
        def test_terminal_not_recovery_proof(self):
            value = five_hostlist_wal_evidence({"phase": "committed", "detail": {"id": "secret"}})
            self.assertEqual(value["phase"], "committed")
            self.assertEqual(set(value["stages"].values()), {"unknown"})
            self.assertNotIn("secret", json.dumps(value))
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(Evidence))
    need(result.wasSuccessful() and result.testsRun == 6,
         "FIVE_HOSTLIST_WAL_EVIDENCE_SOURCE_FAILED")
    print("PASS_FIVE_HOSTLIST_WAL_EVIDENCE_6_CASES")


def five_hostlist_start_postconditions(reply, *, config_matches, previous_editors,
                                       actual_editors, expected_shared, service_state,
                                       native_status_rc):
    """Fixed postcondition labels only; never export the observed user data.

    One successful HTTPS response/committed WAL is not independent proof of
    the expected Config, editor or physical Start. Keep these facts separate.
    """
    unchanged = ("youtube_manual", "user_manual", "youtube_found", "user_found")
    shared_row = actual_editors.get("shared_found")
    return {
        "reply_saved": reply.get("result") == "saved",
        "reply_applied": reply.get("applied") is True,
        "config_matches": config_matches is True,
        "shared_found_matches": (type(shared_row) is dict and shared_row.get("content") == expected_shared),
        **{name + "_matches": (name not in previous_editors or
                              (name in actual_editors and actual_editors[name] == previous_editors[name]))
           for name in unchanged},
        # Preserve the original comparison of every other snapshot row,
        # without exposing future editor names or changing the registry.
        "other_snapshot_rows_match": all(key in actual_editors and actual_editors[key] == row
            for key, row in previous_editors.items() if key not in (*unchanged, "shared_found")),
        "setup_service_started": service_state == "started",
        "native_status_running": type(native_status_rc) is int and native_status_rc == 0,
    }


# Keep independent registrable roots for the two real START operations.
# P1 canonicalizes Found subdomains to their PSL registrable root, unlike
# manual editor text. Deliberately submit a subdomain to exercise that policy.
FIVE_HOSTLIST_START_DRAFTS = (
    ("stopped-enable.example.org\n", "example.org\n"),
    ("stopped-on.example.net\n", "example.net\n"),
)


def five_hostlist_start_drafts_self_test():
    """Use the shipped, hash-verified P1 PSL, not a local suffix approximation."""
    backend = (Path(__file__).resolve().parents[1] /
        "src/opnsense/scripts/OPNsense/Zapret/backend/domain_policy.py")
    policy = runpy.run_path(str(backend))
    psl = policy["PublicSuffixList"].load()
    canonicalize = policy["normalize_found_editor"]
    # The old fixtures expected raw subdomains and collapsed into the same
    # registrable root. Prove the actual parser's result for both old inputs.
    old = ("stopped-enable.example.org\n", "stopped-on.example.org\n")
    old_roots = [canonicalize(text, "auto", psl=psl)["normalized"] for text in old]
    need(old_roots == ["example.org", "example.org"],
         "FIVE_HOSTLIST_OLD_DRAFT_PSL_BASELINE_CHANGED")
    roots = []
    for draft, expected in FIVE_HOSTLIST_START_DRAFTS:
        normalized = canonicalize(draft, "auto", psl=psl)["normalized"] + "\n"
        need(normalized == expected and draft != expected,
             "FIVE_HOSTLIST_START_DRAFT_NOT_CANONICAL")
        roots.append(normalized)
    need(len(set(roots)) == 2, "FIVE_HOSTLIST_START_DRAFT_ROOTS_COLLIDE")
    print("PASS_FIVE_HOSTLIST_START_DISTINCT_CANONICAL_ROOTS")


def five_hostlist_config_evidence(expected, actual):
    """Fixed, independent comparisons only. Never log XML keys, values or digests."""
    def image(node, *, values=True, attributes=True, ordered=True):
        if node is None:
            return None
        children = list(node)
        text = node.text or ""
        content = "" if not values or (children and not text.strip()) else text
        rows = [(image(child, values=values, attributes=attributes, ordered=ordered),
                 (child.tail or "").strip() if values else "") for child in children]
        return (node.tag, tuple(sorted(node.attrib.items())) if attributes else (),
                content, tuple(rows if ordered else sorted(rows)))

    present = actual is not None and expected is not None
    def same(**options):
        return present and image(actual, **options) == image(expected, **options)
    return {
        "config_matches": same(),
        "structure_matches": same(values=False, attributes=False),
        "values_and_order_match": same(attributes=False),
        "attributes_and_order_match": same(values=False),
        "unordered_match": same(ordered=False),
        "enabled_matches": present and expected.findtext("./general/enabled") in ("0","1") and
                           actual.findtext("./general/enabled") == expected.findtext("./general/enabled"),
        "general_matches": present and image(expected.find("./general")) == image(actual.find("./general")),
        "hostlist_matches": present and image(expected.find("./hostlist")) == image(actual.find("./hostlist")),
    }


def five_hostlist_start_lineage_evidence(before, record, plan, snapshot, physical_shared,
                                        expected_shared, *, enabled):
    """Fixed comparisons, not a second Config or Found commit authority."""
    detail = record["detail"]
    old = before["detail"]
    after = plan["found_batch"]["auto"]["after"]
    editor = snapshot["editors"]["shared_found"]["content"]
    return {
        "wal_new_committed": (record["phase"] == "committed" and detail["id"] != old["id"]),
        "wal_base_matches_previous": detail["base"] == old["candidate"],
        "wal_enable_only": detail["changed_fields"] == ["general.enabled"],
        "snapshot_revision_matches_wal": snapshot["config_revision"] == detail["candidate"],
        "sealed_plan_enable_only": plan["changed_fields"] == ["general.enabled"],
        "sealed_plan_base_matches_wal": plan["dependencies"] == detail["base"],
        "sealed_plan_enabled_on": plan["candidate"]["general"]["enabled"] == "1",
        "saved_enabled_on": enabled == "1",
        "sealed_found_matches_expected": after == expected_shared,
        "sealed_found_matches_editor": after == editor,
        "physical_found_matches_editor": physical_shared == editor.encode("utf-8"),
    }


def five_hostlist_start_lineage_self_test():
    import unittest
    from copy import deepcopy

    class StartLineage(unittest.TestCase):
        def test_config_comparison_stays_strict(self):
            expected = ET.fromstring("<Zapret ver='1'><general><enabled>1</enabled></general>"
                                     "<hostlist>private.example</hostlist></Zapret>")
            for fault, hint in (("indent", "config_matches"), ("attribute","values_and_order_match"),
                                ("order","unordered_match"), ("leaf","attributes_and_order_match"),
                                ("off","structure_matches"), ("missing",None)):
                current = deepcopy(expected)
                if fault == "indent":
                    ET.indent(current)
                elif fault == "attribute":
                    current.set("ver","2")
                elif fault == "order":
                    current[:] = reversed(list(current))
                elif fault == "leaf":
                    current.find("./hostlist").text += " "
                elif fault == "off":
                    current.find("./general/enabled").text = "0"
                else:
                    current = None
                evidence = five_hostlist_config_evidence(expected, current)
                self.assertEqual(evidence["config_matches"], fault == "indent")
                self.assertEqual(evidence["enabled_matches"], fault not in ("off","missing"))
                if hint:
                    self.assertTrue(evidence[hint])
                self.assertTrue(all(type(v) is bool for v in evidence.values()))
                self.assertNotIn("private", json.dumps(evidence))

        def test_fixed_comparisons(self):
            previous = {"detail": {"id": "private-old", "candidate": "private-base"}}
            current = {"phase": "committed", "detail": {"id": "private-new",
                "base": "private-base", "candidate": "private-next",
                "changed_fields": ["general.enabled"]}}
            plan = {"dependencies": "private-base", "changed_fields": ["general.enabled"],
                    "candidate": {"general": {"enabled": "1"}},
                    "found_batch": {"auto": {"after": "example.org\n"}}}
            snapshot = {"config_revision": "private-next", "editors": {
                "shared_found": {"content": "example.org\n"}}}
            args = dict(before=previous, record=current, plan=plan, snapshot=snapshot,
                        physical_shared=b"example.org\n", expected_shared="example.org\n", enabled="1")
            self.assertTrue(all(five_hostlist_start_lineage_evidence(**args).values()))
            for field, override, failures in (
                ("physical", {"physical_shared": b"private.example\n"}, {"physical_found_matches_editor"}),
                ("expected", {"expected_shared": "other.example\n"}, {"sealed_found_matches_expected"}),
                ("enabled", {"enabled": "0"}, {"saved_enabled_on"}),
                ("revision", {"snapshot": {**snapshot, "config_revision": "private-drift"}},
                    {"snapshot_revision_matches_wal"}),
            ):
                with self.subTest(field=field):
                    evidence = five_hostlist_start_lineage_evidence(**(args | override))
                    self.assertEqual({k for k, v in evidence.items() if not v}, failures)
                    self.assertTrue(all(type(v) is bool for v in evidence.values()))
                    self.assertNotIn("private", json.dumps(evidence))
                    self.assertNotIn("example", json.dumps(evidence))
            changed = deepcopy(plan)
            changed["found_batch"]["auto"]["after"] = "private.example\n"
            evidence = five_hostlist_start_lineage_evidence(**(args | {"plan": changed}))
            self.assertEqual({k for k, v in evidence.items() if not v},
                             {"sealed_found_matches_expected", "sealed_found_matches_editor"})

    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(StartLineage))
    need(result.wasSuccessful(), "FIVE_HOSTLIST_START_LINEAGE_SOURCE_FAILED")
    print("PASS_FIVE_HOSTLIST_START_LINEAGE_FIXED_COMPARISONS")


def five_hostlist_start_postconditions_self_test():
    from copy import deepcopy
    import unittest

    class StartPostconditions(unittest.TestCase):
        def test_each_gate_remains_independent(self):
            previous = {name: {"revision": "private-revision", "content": "private.example"}
                        for name in ("youtube_manual", "user_manual", "youtube_found", "user_found", "shared_found")}
            actual = deepcopy(previous)
            actual["shared_found"]["content"] = "expected.example"
            args = dict(reply={"result": "saved", "applied": True}, config_matches=True,
                        previous_editors=previous, actual_editors=actual,
                        expected_shared="expected.example", service_state="started", native_status_rc=0)
            cases = [("reply_saved", {"reply": {"result": "failed", "applied": True}}),
                     ("reply_applied", {"reply": {"result": "saved", "applied": False}}),
                     ("config_matches", {"config_matches": False}),
                     ("shared_found_matches", {"expected_shared": "other.example"}),
                     ("setup_service_started", {"service_state": "stopped"}),
                     ("native_status_running", {"native_status_rc": 2})]
            for name in ("youtube_manual", "user_manual", "youtube_found", "user_found"):
                modified = deepcopy(actual)
                modified[name]["revision"] = "different-private-revision"
                cases.append((name + "_matches", {"actual_editors": modified}))
            expanded = dict(previous, private_extra={"content": "secret.example"})
            cases.append(("other_snapshot_rows_match", {"previous_editors": expanded}))
            # Extra returned rows were not part of the old snapshot; keep
            # the original acceptance predicate and do not invent a limit.
            extra = dict(actual, private_extra={"content": "secret.example"})
            self.assertTrue(all(five_hostlist_start_postconditions(**(args | {"actual_editors": extra})).values()))
            self.assertTrue(all(five_hostlist_start_postconditions(**args).values()))
            for gate, override in cases:
                with self.subTest(gate=gate):
                    evidence = five_hostlist_start_postconditions(**(args | override))
                    self.assertEqual([key for key, value in evidence.items() if not value], [gate])
                    self.assertTrue(all(type(value) is bool for value in evidence.values()))
                    self.assertNotIn("private", json.dumps(evidence))
                    self.assertNotIn("example", json.dumps(evidence))

    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(StartPostconditions))
    need(result.wasSuccessful() and result.testsRun == 1,
         "FIVE_HOSTLIST_START_POSTCONDITIONS_SOURCE_FAILED")
    print("PASS_FIVE_HOSTLIST_START_POSTCONDITIONS_11_INDEPENDENT_GATES")


def five_hostlist_native_apply(config_path: Path):
    """Exercise the installed configd/FD9 path on the existing G03 guest."""
    service = LAUNCHER.with_name("zapret_service.sh")
    configctl = "/usr/local/sbin/configctl"
    journal = Path("/var/db/zapret2/shared-apply/operation.json")
    pidfile = Path("/var/run/dvtws2.pid")
    editor_names = {"youtube": "youtube_found", "user": "user_found", "auto": "shared_found"}
    # G03 deliberately exercises all -> list; do not depend on the product default.
    runpy.run_path(str(Path(__file__).with_name("p5b2b-native-witness.py")))["set_guest_lo0"](target_mode="all")

    if os.environ.get("ZAPRET2_G03_PRISTINE_FIRST_COMMIT") == "1":
        need(os.environ.get("ZAPRET2_G03_PRISTINE_COLD") == "1" and
             os.environ.get("ZAPRET2_G03_DISPOSABLE_NATIVE") == "1" and
             os.environ.get("GITHUB_ACTIONS") == "true" and
             sys.platform.startswith("freebsd") and os.geteuid() == 0,
             "G03_FIRST_BOUND_DISPOSABLE_SCOPE_REQUIRED")
        checked = subprocess.run(
            [sys.executable, "/root/g03-native-prepared.py", "pristine-first-commit"],
            env={**os.environ, "ZAPRET2_G03_COLD_PREPARED": "1"},
            timeout=1200, check=False)
        need(checked.returncode == 0, "G03_TWO_BOUND_NATIVE_COMMITS_REFUSED")
        # The committed bound owner is not a legacy baseline. Do not run
        # legacy GUI/Found fixtures over it or remove its genuine journal.
        return

    gui = runpy.run_path(str(Path(__file__).with_name("stage2-opnsense-real-native-voice-http.py")))
    web = gui["GuestHttps"]()
    try:
        gui["login"](web)
    except gui["Refusal"] as error:
        raise Refusal("FIVE_HOSTLIST_HTTPS_LOGIN_REFUSED:" + str(error)) from None

    def read():
        try:
            data = web.api("POST", "/api/zapret/settings/hostlistEditorsRead")
        except gui["Refusal"] as error:
            raise Refusal("FIVE_HOSTLIST_HTTPS_READ_REFUSED:" + str(error)) from None
        need(data.get("result") == "ok", "FIVE_HOSTLIST_READ_REFUSED")
        return data

    def manual_attested(row, text):
        """S2: verify the saved manual Config bytes without a root JSON echo."""
        raw = text.encode("utf-8")
        return (
            isinstance(row, dict) and row.get("owner") == "config"
            and "content" not in row
            and row.get("status") == ("empty" if not raw else "populated")
            and type(row.get("length_bytes")) is int
            and row["length_bytes"] == len(raw)
            and row.get("revision") == hashlib.sha256(
                b"present\0" + raw).hexdigest()
        )

    def apply(fields, snapshot=None, drafts=None):
        root = ET.fromstring(config_path.read_bytes())
        baseline = root.findtext("./OPNsense/Zapret/hostlist/telegramips") or ""
        if snapshot is None:
            request = json.dumps({"page": "strategies", "fields": fields,
                                  "sync": {"telegramips_baseline": baseline}},
                                 separators=(",", ":")).encode()
            token = base64.urlsafe_b64encode(request).decode().rstrip("=")
            result = run([configctl, "zapret", "shared_apply", "strategies", token], timeout=180)
            need(result.returncode == 0, "FIVE_HOSTLIST_CONFIGD_UNAVAILABLE")
            return
        sources = {}
        for short, key in editor_names.items():
            editor = snapshot["editors"][key]
            sources[short] = {
                "base": {name: editor[name] for name in ("status", "revision", "content")},
                "draft": drafts.get(short, editor["content"]),
            }
        payload = {"schema_version": 1, "kind": "tz6v2-found-form-intent",
                   "config_revision": snapshot["config_revision"], "sources": sources}
        raw = json.dumps(payload, separators=(",", ":")).encode()
        boundary = "zapret-" + secrets.token_hex(16)
        parts = []

        def part(name, value, file_upload=False):
            headers = ['Content-Disposition: form-data; name="' + name + '"']
            if file_upload:
                headers[0] += '; filename="found-intent.json"'
                headers.append('Content-Type: application/json')
            parts.extend([("--" + boundary).encode(), *(h.encode() for h in headers), b"", value])

        part("zapret[sync][telegramips_baseline]", baseline.encode())
        part("found_intent_expected", b"1")
        for group, values in fields.items():
            for field, value in values.items():
                part(f"zapret[{group}][{field}]", value.encode())
        part("found_intent", raw, file_upload=True)
        parts.extend([("--" + boundary + "--").encode(), b""])
        req = urllib.request.Request(
            gui["ORIGIN"] + "/api/zapret/settings/apply", data=b"\r\n".join(parts),
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary,
                     "X-CSRFToken": web.csrf_token, "Accept": "application/json",
                     "Referer": gui["ORIGIN"] + "/ui/zapret/general"}, method="POST")
        try:
            with web.client.open(req, timeout=180) as response:
                reply = json.loads(response.read(2 * 1024 * 1024))
        except urllib.error.HTTPError as error:
            raise Refusal("FIVE_HOSTLIST_HTTPS_APPLY_STATUS_" + str(error.code)) from None
        need(isinstance(reply, dict), "FIVE_HOSTLIST_HTTPS_APPLY_NOT_OBJECT")
        observed_record = json.loads(journal.read_bytes())
        phase = observed_record.get("phase")
        reason = str(reply.get("reason", ""))
        message = str(reply.get("message", ""))
        fixed_messages = (
            "Missing or invalid Strategies baseline", "Select a WAN interface",
            "Untrusted found upload", "Untrusted native PHP upload", "Invalid native PHP upload",
            "Native PHP upload", "Not a native PHP upload", "Unqualified native PHP upload",
            "Untrusted PHP upload location",
            "The discovered lists upload was not received",
            "Shared Strategies request", "Voice or shared Strategies settings changed",
        )
        print("FIVE_HOSTLIST_HTTPS=" + json.dumps({
            "result": reply.get("result") if reply.get("result") in ("saved", "failed") else "unknown",
            "reason": reason if re.fullmatch(r"[a-z0-9-]{1,100}", reason) else "unspecified",
            "runtime_preflight_stage": (reply.get("runtime_preflight_stage")
                if reply.get("runtime_preflight_stage") in ("input", "candidate-shape", "candidate-modes", "candidate-observer",
                    "candidate-engine", "owner-pair", "owner-census", "owner-legacy",
                    "owner-ipfw", "stopped-ipfw", "first-inert-owner", "previous-observer")
                else "unknown"),
            "phase": phase, "requires_review": reply.get("requires_review") is True,
            "field_error": reply.get("found_error") == {"source": "auto", "line": 1},
            "message_code": next((prefix for prefix in fixed_messages if message.startswith(prefix)),
                                 "other" if message else "none"),
            "validation_fields": sorted((reply.get("validations") or {}).keys()),
        }), flush=True)
        if reply.get("result") != "saved":
            print("FIVE_HOSTLIST_WAL_EVIDENCE=" + json.dumps(
                five_hostlist_wal_evidence(observed_record), sort_keys=True), flush=True)
        if reason == "native-preflight-found-intent-upload-directory":
            temp = Path("/var/lib/php/tmp").lstat()
            print(f"FIVE_HOSTLIST_PHP_TMP=mode:{stat.S_IMODE(temp.st_mode):04o},root:{temp.st_uid == 0}",
                  flush=True)
        return reply

    # Establish the prior owner independently of configctl's output. Check
    # the durable owner, saved mode and service status before any test edit.
    need(not journal.exists() and not journal.is_symlink(),
         "FIVE_HOSTLIST_LIST_BASELINE_ALREADY_PRESENT")
    # Only the G03 workflow opts in. Stage5 Guest D retains its old sequence.
    if os.environ.get("ZAPRET2_G03_PRISTINE_COLD") == "1":
        checked = subprocess.run(
            [sys.executable, "/root/g03-native-prepared.py", "pristine-cold"],
            env={**os.environ, "ZAPRET2_G03_COLD_PREPARED": "1"},
            timeout=240, check=False)
        need(checked.returncode == 0,
             "G03_PRISTINE_COLD_ORIGINAL_FD9_PROOF_REFUSED")
        aborted = json.loads(journal.read_bytes())
        need(aborted.get("phase") == "restored" and
             "previous" not in aborted and "previous_manifest" not in aborted and
             isinstance(aborted.get("manifest"), dict) and
             status()["service"] == "stopped" and not pidfile.exists(),
             "G03_PRISTINE_COLD_TERMINAL_OWNER_UNPROVEN")
        # Retain the original WAL and aborted work; never manufacture a
        # first install by deleting either. The legacy Apply must proceed
        # from this genuinely restored no-predecessor terminal record.
    apply({"hostlist": {"mode": "list"}})
    record = json.loads(journal.read_bytes())
    detail = record.get("detail", {})
    need(record.get("phase") == "committed" and detail.get("page") == "strategies" and
         re.fullmatch(r"[0-9a-f]{32}", detail.get("id", "")) and
         ET.fromstring(config_path.read_bytes()).findtext("./OPNsense/Zapret/hostlist/mode") == "list" and
         status()["service"] == "started", "FIVE_HOSTLIST_LIST_BASELINE_NOT_RUNNING")
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid")

    def runtime_image(*, running):
        raw = journal.read_bytes()
        need(json.loads(raw).get("phase") == "committed",
             "FIVE_HOSTLIST_GUARD_OWNER_NOT_COMMITTED")
        process = []
        for path in (pidfile, monitor):
            if running:
                need(path.is_file() and not path.is_symlink(),
                     "FIVE_HOSTLIST_GUARD_PID_MISSING")
                pin = path.stat()
                content = path.read_bytes()
                ident = content.decode("ascii").strip()
                need(re.fullmatch(r"[1-9][0-9]*", ident) is not None,
                     "FIVE_HOSTLIST_GUARD_PID_INVALID")
                observed = run(["/bin/ps", "-p", ident, "-o", "lstart=",
                                "-o", "command="], timeout=15)
                need(observed.returncode == 0 and bool(observed.stdout.strip()),
                     "FIVE_HOSTLIST_GUARD_PROCESS_MISSING")
                process.append((content, pin.st_dev, pin.st_ino,
                                pin.st_mtime_ns, pin.st_ctime_ns, observed.stdout))
            else:
                need(not path.exists() and not path.is_symlink(),
                     "FIVE_HOSTLIST_GUARD_STOPPED_PROCESS_PRESENT")
        return (config_path.read_bytes(), raw, tuple(process))

    def guard():
        return run([configctl, "zapret", "strategy_lab_guard"], timeout=15)

    def await_stable_owner(label, *, running, baseline=None):
        def snapshot():
            return runtime_image(running=running)
        if baseline is None:
            baseline = snapshot()
        await_original_fd9_idle(guard, snapshot, baseline,
                                label=label, sleep=time.sleep)
        print(label + "_FD9_IDLE=PASS", flush=True)

    # Await the original lock, never repeat a rejected HTTP submission.
    # Preserve the same committed owner through the invalid draft and its
    # subsequent independent valid five-editor request.
    prior_running = runtime_image(running=True)
    await_stable_owner("FIVE_HOSTLIST_BEFORE_INVALID", running=True,
                       baseline=prior_running)
    initial_pid = pidfile.read_text().split()[0]
    base = read()
    old_config = hashlib.sha256(config_path.read_bytes()).hexdigest()
    old_operation = journal.read_bytes()
    invalid = apply({}, base, {"auto": "!example.net\n"})
    need(pidfile.read_text().split()[0] == initial_pid and
         hashlib.sha256(config_path.read_bytes()).hexdigest() == old_config and
         journal.read_bytes() == old_operation and read() == base,
         "FIVE_HOSTLIST_INVALID_DRAFT_CHANGED_SAVED_STATE_OR_PROCESS")
    invalid_confirmed = (invalid.get("result") == "failed" and
                         invalid.get("found_error") == {"source": "auto", "line": 1})
    need(invalid_confirmed, "FIVE_HOSTLIST_INVALID_DRAFT_LACKS_FIELD_ERROR")
    await_stable_owner("FIVE_HOSTLIST_BEFORE_RUNNING", running=True,
                       baseline=prior_running)

    manual = {"youtubedomains": "!blocked.example.com\nmanual-youtube.example.org",
              "userdomains": "^exact.example.org\nmanual-user.example.com"}
    drafts = {"youtube": "sub.zapret-youtube.org\n", "user": "zapret-user.com\n",
              "auto": "zapret-auto.net\n"}
    running_reply = apply({"hostlist": manual}, base, drafts)
    need(running_reply.get("result") == "saved" and running_reply.get("applied") is True and
         json.loads(journal.read_bytes()).get("phase") == "committed" and
         journal.read_bytes() != old_operation, "FIVE_HOSTLIST_RUNNING_NOT_COMMITTED")
    running = read()["editors"]
    need(run([str(service), "status"]).returncode == 0 and
         pidfile.read_text().split()[0] != initial_pid and
         manual_attested(running["youtube_manual"], manual["youtubedomains"]) and
         manual_attested(running["user_manual"], manual["userdomains"]) and
         running["youtube_found"]["content"] == "zapret-youtube.org\n" and
         running["user_found"]["content"] == drafts["user"] and
         running["shared_found"]["content"] == drafts["auto"],
         "FIVE_HOSTLIST_RUNNING_RESTART_OR_PERSISTENCE_UNVERIFIED")

    # Manual Stop preserves saved Enabled=ON. Under TZ6v5 §5.2 an Apply
    # with requested ON must START; it is not the STOPPED SAVE_ONLY case.
    def saved_enabled():
        return ET.fromstring(config_path.read_bytes()).findtext("./OPNsense/Zapret/general/enabled")

    def committed_new(before, label):
        after = json.loads(journal.read_bytes())
        need(after.get("phase") == "committed" and
             re.fullmatch(r"[a-f0-9]{32}", after.get("detail", {}).get("id", "")) and
             after["detail"]["id"] != json.loads(before)["detail"]["id"] and
             "found" not in after and "stopped_predecessor" not in after and
             "running_predecessor" not in after, label + "_WAL_NOT_COMMITTED")

    def stop_preserving_config(label):
        saved = config_path.read_bytes()
        need(saved_enabled() == "1", label + "_ENABLED_NOT_ON")
        need(run([str(service), "stop"]).returncode == 0 and
             status()["service"] == "stopped" and config_path.read_bytes() == saved,
             label + "_STOP_FAILED_OR_CONFIG_CHANGED")
        await_stable_owner(label, running=False)

    def set_enabled(enabled, label):
        snapshot = read()
        before = journal.read_bytes()
        reply = apply({"general": {"enabled": enabled}}, snapshot, {})
        # Do not short circuit independent readbacks on a failed HTTPS receipt.
        checks = {"reply_saved": reply.get("result") == "saved",
                  "reply_applied": reply.get("applied") is True}
        for name, observe in (
            ("saved_enabled", lambda: saved_enabled() == enabled),
            ("editors", lambda: read()["editors"] == snapshot["editors"]),
            ("service", lambda: status()["service"] == ("started" if enabled == "1" else "stopped")),
        ):
            try:
                checks[name] = observe()
            except (Refusal, OSError, ValueError, RuntimeError, TypeError, KeyError, ET.ParseError,
                    subprocess.SubprocessError):
                checks[name] = None
        if not all(checks.values()):
            print(label + "_POSTCONDITIONS=" + json.dumps(checks, sort_keys=True), flush=True)
            raise Refusal(label + "_NOT_SAVED_OR_EDITORS_CHANGED")
        committed_new(before, label)
        await_stable_owner(label, running=(enabled == "1"))

    stop_preserving_config("FIVE_HOSTLIST_INITIAL_MANUAL_STOP")
    set_enabled("0", "FIVE_HOSTLIST_EXPLICIT_OFF")
    same_config = hashlib.sha256(config_path.read_bytes()).hexdigest()

    # TZ6V2 approved three-way user intent: two actual HTTPS submissions
    # from the same stale browser snapshot. An independent later addition
    # must survive the stale tab's explicit removal of the viewed domain.
    # Exercise this while deliberately STOPPED: no extra engine restarts,
    # mock minute writer, new VM, or background traffic interruption.
    stale_tab = read()
    previous_shared = stale_tab["editors"]["shared_found"]["content"]
    need(previous_shared == "zapret-auto.net\n",
         "FIVE_HOSTLIST_STALE_TAB_UNEXPECTED_ORIGINAL")
    later_domain = "parallel-tab.org\n"
    expected_first = "\n".join(sorted((previous_shared + later_domain).splitlines())) + "\n"
    first_tab = apply({}, stale_tab, {"auto": previous_shared + later_domain})
    need(first_tab.get("result") == "saved" and first_tab.get("applied") is True and
         read()["editors"]["shared_found"]["content"] == expected_first,
         "FIVE_HOSTLIST_FIRST_TAB_ADDITION_NOT_SAVED_OR_CANONICAL_SORTED")
    # Reuse the same bounded original guard for the stopped stale-tab case.
    await_stable_owner("FIVE_HOSTLIST_STALE_TAB", running=False)
    need(status()["service"] == "stopped",
         "FIVE_HOSTLIST_STALE_TAB_CHANGED_WHILE_WAITING")
    stale_remove = apply({}, stale_tab, {"auto": ""})
    rebased = read()["editors"]
    need(stale_remove.get("result") == "saved" and
         stale_remove.get("applied") is True and
         rebased["shared_found"]["content"] == later_domain and
         rebased["youtube_found"]["content"] == running["youtube_found"]["content"] and
         rebased["user_found"]["content"] == running["user_found"]["content"] and
         manual_attested(rebased["youtube_manual"], manual["youtubedomains"]) and
         manual_attested(rebased["user_manual"], manual["userdomains"]) and
         json.loads(journal.read_bytes()).get("phase") == "committed" and
         status()["service"] == "stopped" and not pidfile.exists() and
         hashlib.sha256(config_path.read_bytes()).hexdigest() == same_config,
         "FIVE_HOSTLIST_STALE_TAB_LOST_INDEPENDENT_ADDITION_OR_STARTED_SERVICE")
    print("FIVE_HOSTLIST_NATIVE_STALE_TAB=PASS_DELETE_WINS_NEW_ADD_SURVIVES",
          flush=True)

    await_stable_owner("FIVE_HOSTLIST_BEFORE_STOPPED", running=False)
    before_stopped_apply = journal.read_bytes()
    stopped_reply = apply({}, read(), {"auto": ""})
    need(stopped_reply.get("result") == "saved" and stopped_reply.get("applied") is True and
         json.loads(journal.read_bytes()).get("phase") == "committed" and
         journal.read_bytes() != before_stopped_apply, "FIVE_HOSTLIST_STOPPED_NOT_COMMITTED")
    need(status()["service"] == "stopped" and not pidfile.exists() and
         read()["editors"]["shared_found"]["content"] == "" and
         hashlib.sha256(config_path.read_bytes()).hexdigest() == same_config,
         "FIVE_HOSTLIST_STOPPED_APPLY_STARTED_SERVICE_OR_CHANGED_CONFIG")
    need(invalid_confirmed, "FIVE_HOSTLIST_INVALID_DRAFT_LACKS_FIELD_ERROR")
    print("FIVE_HOSTLIST_NATIVE_STOPPED_OFF=PASS_SAVE_ONLY", flush=True)

    # Combine the explicit OFF -> ON Config change and changed Found in
    # ONE genuine HTTPS request. Do not separately enable, then edit Found:
    # that would leave the joined START + Config save route unqualified.
    expected_plugin = ET.fromstring(config_path.read_bytes()).find("./OPNsense/Zapret")
    need(expected_plugin is not None, "FIVE_HOSTLIST_COMBINED_MODEL_MISSING")
    enabled_node = expected_plugin.find("./general/enabled")
    need(enabled_node is not None and enabled_node.text == "0" and
         status()["service"] == "stopped" and not pidfile.exists(),
         "FIVE_HOSTLIST_COMBINED_OFF_PRECONDITION_FAILED")
    await_stable_owner("FIVE_HOSTLIST_BEFORE_COMBINED", running=False)
    enabled_node.text = "1"
    combined_before = journal.read_bytes()
    combined_snapshot = read()
    combined_domain, combined_expected = FIVE_HOSTLIST_START_DRAFTS[0]
    combined_reply = apply({"general": {"enabled": "1"}}, combined_snapshot,
                           {"auto": combined_domain})
    combined_plugin = ET.fromstring(config_path.read_bytes()).find("./OPNsense/Zapret")
    combined_readback = read()
    combined_editors = combined_readback["editors"]
    config_evidence = five_hostlist_config_evidence(expected_plugin, combined_plugin)
    combined_evidence = five_hostlist_start_postconditions(combined_reply,
        config_matches=config_evidence["config_matches"],
        previous_editors=combined_snapshot["editors"], actual_editors=combined_editors,
        expected_shared=combined_expected, service_state=status()["service"],
        native_status_rc=run([str(service), "status"]).returncode)
    if not all(combined_evidence.values()):
        print("FIVE_HOSTLIST_COMBINED_ON_FOUND_POSTCONDITIONS=" + json.dumps(
            combined_evidence, sort_keys=True), flush=True)
        print("FIVE_HOSTLIST_COMBINED_CONFIG=" + json.dumps(config_evidence, sort_keys=True), flush=True)
        # Diagnostic only, after refusal. Bind the plan and physical shared
        # file to the already-read WAL/API observations; never replay Apply.
        stage = "backend-import"
        sys.path.insert(0, str(LAUNCHER.parent / "backend"))
        old_bytecode = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            from neutral_shared_apply_source_gate import _read
            from shared_apply_operation import _validate_record
            from shared_apply_seal import _stat
            stage = "wal"
            observed = _read(journal, 0, 4 * 1024 * 1024)
            record = _validate_record(json.loads(observed))
            operation = record["detail"]["id"]
            need(re.fullmatch(r"[a-f0-9]{32}", operation) is not None and
                 record["phase"] == "committed", "FIVE_HOSTLIST_LINEAGE_NOT_TERMINAL")
            stage = "work"
            work = Path("/var/db/zapret2/shared-work") / operation
            _stat(work.parent, 0, directory=True)
            _stat(work, 0, directory=True)
            stage = "seal"
            seal = _read(work / "bundle-seal.json", 0, 1024)
            stage = "plan"
            plan = _read(work / "plan.json", 0, 4 * 1024 * 1024)
            stage = "seal-comparison"
            sealed = json.loads(seal)
            need(hashlib.sha256(seal).hexdigest() == record["manifest"]["seal_sha256"] and
                 sealed["id"] == operation and
                 sealed["sha256"]["plan.json"] == hashlib.sha256(plan).hexdigest(),
                 "FIVE_HOSTLIST_LINEAGE_SEAL_CHANGED")
            stage = "shared-file"
            shared = _read(ROOT / "ipset/auto-domains.txt", 0, 40960, allow_empty=True)
            stage = "comparison"
            evidence = five_hostlist_start_lineage_evidence(json.loads(combined_before),
                record, json.loads(plan), combined_readback, shared, combined_expected,
                enabled=combined_plugin.findtext("./general/enabled") if combined_plugin is not None else None)
            stage = "wal-recheck"
            need(_read(journal, 0, 4 * 1024 * 1024) == observed,
                 "FIVE_HOSTLIST_LINEAGE_WAL_CHANGED")
            print("FIVE_HOSTLIST_COMBINED_ON_FOUND_LINEAGE=" + json.dumps(
                evidence, sort_keys=True), flush=True)
        except (Refusal, OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError):
            print("FIVE_HOSTLIST_COMBINED_ON_FOUND_LINEAGE=DIAGNOSTIC_UNAVAILABLE", flush=True)
            print("FIVE_HOSTLIST_LINEAGE_STAGE=" + stage, flush=True)
        finally:
            sys.dont_write_bytecode = old_bytecode
            sys.path.pop(0)
    need(all(combined_evidence.values()),
         "FIVE_HOSTLIST_COMBINED_ON_FOUND_NOT_COMMITTED_OR_STARTED")
    committed_new(combined_before, "FIVE_HOSTLIST_COMBINED_ON_FOUND")
    combined_record = json.loads(journal.read_bytes())
    need(combined_record["detail"]["base"] == json.loads(combined_before)["detail"]["candidate"] and
         combined_record["detail"]["base"] != combined_record["detail"]["candidate"] and
         combined_record["detail"]["changed_fields"] == ["general.enabled"],
         "FIVE_HOSTLIST_COMBINED_CONFIG_LINEAGE_UNVERIFIED")
    await_stable_owner("FIVE_HOSTLIST_COMBINED_ON_FOUND", running=True)
    print("FIVE_HOSTLIST_NATIVE_COMBINED_ON_FOUND=PASS_START", flush=True)

    # Independently exercise changed Found with unchanged Enabled=ON after
    # manual Stop. The same public HTTPS endpoint must commit and START.
    stop_preserving_config("FIVE_HOSTLIST_ON_MANUAL_STOP")
    on_config = config_path.read_bytes()
    on_before = journal.read_bytes()
    on_snapshot = read()
    new_domain, new_expected = FIVE_HOSTLIST_START_DRAFTS[1]
    need(on_snapshot["editors"]["shared_found"]["content"] == combined_expected and
         combined_expected != new_expected, "FIVE_HOSTLIST_STOPPED_ON_CHANGE_REQUIRED")
    on_reply = apply({}, on_snapshot, {"auto": new_domain})
    expected_editors = on_snapshot["editors"]
    actual_editors = read()["editors"]
    on_evidence = five_hostlist_start_postconditions(on_reply,
        config_matches=(saved_enabled() == "1" and config_path.read_bytes() == on_config),
        previous_editors=expected_editors, actual_editors=actual_editors,
        expected_shared=new_expected, service_state=status()["service"],
        native_status_rc=run([str(service), "status"]).returncode)
    if not all(on_evidence.values()):
        print("FIVE_HOSTLIST_STOPPED_ON_POSTCONDITIONS=" + json.dumps(
            on_evidence, sort_keys=True), flush=True)
    need(all(on_evidence.values()),
         "FIVE_HOSTLIST_STOPPED_ON_APPLY_NOT_STARTED_OR_EDITORS_CHANGED")
    committed_new(on_before, "FIVE_HOSTLIST_STOPPED_ON")
    await_stable_owner("FIVE_HOSTLIST_STOPPED_ON", running=True)
    print("FIVE_HOSTLIST_NATIVE_STOPPED_ON=PASS_START", flush=True)
    stop_preserving_config("FIVE_HOSTLIST_BEFORE_EXPLICIT_START")
    # Read-only diagnostics after the actual refusal. Do not repeat Restart,
    # alter guards, stage another candidate, or print Config/list/argv bytes.
    work_root = Path("/var/db/zapret2/shared-work")
    stage_file = Path("/var/run/zapret2-execution.status")

    def work_ids():
        need(work_root.is_dir() and not work_root.is_symlink(),
             "FIVE_HOSTLIST_DIAGNOSTIC_WORK_ROOT_UNQUALIFIED")
        ids = {p.name for p in work_root.iterdir()
               if re.fullmatch(r"[a-f0-9]{32}", p.name)}
        need(len(ids) <= 256, "FIVE_HOSTLIST_DIAGNOSTIC_WORK_LIMIT")
        return ids

    def stage_bytes():
        if not stage_file.exists() and not stage_file.is_symlink():
            return b""
        need(stage_file.is_file() and not stage_file.is_symlink() and
             stage_file.stat().st_size <= 4096,
             "FIVE_HOSTLIST_DIAGNOSTIC_STAGE_UNQUALIFIED")
        return stage_file.read_bytes()

    def tree_image(root):
        if not root.is_dir() or root.is_symlink():
            return None
        image = {}
        budget = 16 * 1024 * 1024
        for directory, dirs, files in os.walk(root, followlinks=False):
            for name in sorted(dirs + files):
                path = Path(directory) / name
                rel = str(path.relative_to(root))
                meta = path.lstat()
                if len(image) >= 128:
                    return None
                if stat.S_ISLNK(meta.st_mode):
                    image[rel] = ("link", os.readlink(path))
                elif stat.S_ISDIR(meta.st_mode):
                    image[rel] = ("dir",)
                elif stat.S_ISREG(meta.st_mode) and meta.st_size <= budget:
                    budget -= meta.st_size
                    image[rel] = ("file", meta.st_size,
                                  hashlib.sha256(path.read_bytes()).digest())
                else:
                    return None
        return image

    def restart_refusal(before_ids, before_stage, before_journal, completed):
        try:
            after_stage = stage_bytes()
            parts = after_stage.decode("utf-8", "replace").strip().split("|", 5)
            stage = parts[2] if len(parts) == 6 and parts[2] in (
                "source-gate", "release-modes", "runtime-build", "config",
                "validate", "stop", "start", "prepare", "commit", "runtime",
                "firewall", "rollback", "verify", "complete") else "other"
            phase = parts[3] if len(parts) == 6 and parts[3] in (
                "running", "ok", "failed", "stopped") else "unknown"
            codes = []
            for line in completed.stderr.splitlines() + completed.stdout.splitlines():
                match = re.fullmatch(
                    r"(?:ORIGINAL_SOURCE_GATE_REFUSAL|S13_(?:RUNNING|STOPPED)_APPLY_REFUSAL|S11_SAVED_BIND_SOURCE_REASON)=([A-Z0-9_]{1,64})",
                    line)
                if match:
                    codes.append(match.group(1))
                elif re.fullmatch(r"preflight-rejected=[a-z0-9-]{1,80}", line):
                    codes.append(line)
            new_ids = work_ids() - before_ids
            old_id = json.loads(before_journal).get("detail", {}).get("id", "")
            old_image = (tree_image(work_root / old_id / "release")
                         if re.fullmatch(r"[a-f0-9]{32}", old_id) else None)
            active = tree_image(ROOT / "runtime-v2")
            candidate = (tree_image(work_root / next(iter(new_ids)) / "release")
                         if len(new_ids) == 1 else None)
            comparison = {}
            if old_image is not None and candidate is not None:
                shared = old_image.keys() & candidate.keys()
                comparison = {
                    "old_candidate_equal": old_image == candidate,
                    "added": len(candidate.keys() - old_image.keys()),
                    "removed": len(old_image.keys() - candidate.keys()),
                    "changed": sum(old_image[key] != candidate[key] for key in shared),
                }
            print("FIVE_HOSTLIST_RESTART_REFUSAL=" + json.dumps({
                "stage_changed": after_stage != before_stage,
                "stage": stage, "stage_state": phase, "fixed_codes": codes[:8],
                "stderr_nonempty": bool(completed.stderr),
                "journal_unchanged": journal.read_bytes() == before_journal,
                "new_work_count": len(new_ids),
                "old_active_equal": (old_image == active if old_image is not None
                                     and active is not None else None),
                "release_comparison": comparison,
            }, sort_keys=True), flush=True)
        except (Refusal, OSError, ValueError, TypeError):
            print("FIVE_HOSTLIST_RESTART_REFUSAL=DIAGNOSTIC_UNAVAILABLE", flush=True)

    def lifecycle(action):
        diagnostic = None
        if action == "restart":
            try:
                diagnostic = (work_ids(), stage_bytes(), journal.read_bytes())
            except (Refusal, OSError):
                pass
        completed = run([str(service), action], timeout=120)
        if completed.returncode != 0 and diagnostic is not None:
            restart_refusal(*diagnostic, completed)
        setup_state = status()["service"]
        native_status = run([str(service), "status"]).returncode
        receipt = bool(re.search(r"^native-common-boot=[0-9a-f]{32}$", completed.stdout,
                                 re.MULTILINE))
        print("FIVE_HOSTLIST_LIFECYCLE=" + json.dumps({
            "action": action, "returncode": completed.returncode,
            "service": setup_state, "native_status": native_status, "boot_receipt": receipt,
        }), flush=True)
        return completed.returncode == 0 and setup_state == "started" and native_status == 0

    need(lifecycle("start"), "FIVE_HOSTLIST_START_AFTER_STOPPED_APPLY_FAILED")
    start_pid = pidfile.read_text().split()[0]
    need(lifecycle("restart") and pidfile.read_text().split()[0] != start_pid and
         read()["editors"]["shared_found"]["content"] == new_domain and
         config_path.read_bytes() == on_config,
         "FIVE_HOSTLIST_EXPLICIT_RESTART_OR_PERSISTENCE_UNVERIFIED")
    print("FIVE_HOSTLIST_NATIVE=PASS_HTTPS_RUNNING_STOPPED_APPLY_START_RESTART", flush=True)


def native_template_snapshot():
    """Stock configd may have rendered three non-engine outputs already."""
    names = {"zapret.conf", "hostlist.txt", "hostlist-exclude.txt"}
    need(not ROOT.is_symlink(), "G03_UPSTREAM_ROOT_IS_SYMLINK")
    if not ROOT.exists():
        return {}
    need(ROOT.is_dir(), "G03_UPSTREAM_ROOT_NOT_DIRECTORY")
    found = {}
    for p in ROOT.iterdir():
        need(p.name in names and p.is_file() and not p.is_symlink(),
             "G03_FOREIGN_UPSTREAM_ROOT_ENTRY:" + p.name)
        found[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return found



# S14.2: fault only the test guest's build command, after the ORIGINAL
# setup transaction has sealed its predecessor and target. No production
# test switch, mock service, second Config writer or recovery implementation.
SETUP_BUILD_FAULT_RC = 42
SETUP_BUILD_FAULT_MARKER = "G03_SETUP_BUILD_FAULT_AFTER_REAL_CLEAN"


def _build_fault_evidence(root, state, commit, engine_sha):
    need(re.fullmatch(r"[0-9a-f]{40}", commit) is not None and
         re.fullmatch(r"[0-9a-f]{64}", engine_sha) is not None,
         "G03_SETUP_FAULT_EXPECTED_ID_INVALID")
    rollback = state / "runtime-rollback"
    checkpoint = rollback / "checkpoint"
    target = rollback / "target-identity.json"
    backup = rollback / "binaries/my/dvtws2"
    engine = root / "binaries/my/dvtws2"
    for path in (checkpoint, target, backup, rollback / "backup-attestation.json"):
        need(path.is_file() and not path.is_symlink() and
             path.stat().st_nlink == 1, "G03_SETUP_FAULT_ORIGINAL_EVIDENCE_MISSING")
    need(checkpoint.read_text(encoding="ascii") == (
        f"schema=2\nprevious_commit={commit}\nprevious_release={RELEASE}\n"
        "service_was_running=0\nprevious_binaries=1\nphase=mutating\n"),
        "G03_SETUP_FAULT_CHECKPOINT_UNQUALIFIED")
    need(json.loads(target.read_bytes()) == {
        "schema": 1, "previous_commit": commit, "target_release": RELEASE,
        "target_commit": commit}, "G03_SETUP_FAULT_TARGET_UNQUALIFIED")
    need(hashlib.sha256(backup.read_bytes()).hexdigest() == engine_sha,
         "G03_SETUP_FAULT_BACKUP_CHANGED")
    # The pinned upstream make clean really removes binaries/my. Never
    # manufacture a fault witness if the real clean failed or did not run.
    need(not engine.exists() and not engine.is_symlink(),
         "G03_SETUP_FAULT_CLEAN_NOT_OBSERVED")


def _build_fault_native():
    need(sys.platform.startswith("freebsd") and os.geteuid() == 0 and
         os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_G03_DISPOSABLE_NATIVE") == "1" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G03_SETUP_ROLLBACK") == "1" and
         os.environ.get("SETUP_TRANSACTION_LOCK_OWNER") == "1" and
         os.environ.get("UPSTREAM_RUNTIME_LIFECYCLE_OWNER") == "1" and
         os.environ.get("STRATEGY_LAB_LIFECYCLE_OWNER") == "1",
         "G03_SETUP_FAULT_DISPOSABLE_NATIVE_REQUIRED")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(LAUNCHER.parent / "backend"))
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    _build_fault_evidence(ROOT, STATE, os.environ.get("G03_FAULT_COMMIT", ""),
                          os.environ.get("G03_FAULT_ENGINE_SHA", ""))
    require_lifecycle_lock()
    print(SETUP_BUILD_FAULT_MARKER, flush=True)
    return SETUP_BUILD_FAULT_RC


def _render_setup_build_fault(original, script, python):
    # Use the existing SETUP_SCRIPT test seam, not PATH or a replacement
    # of /usr/bin/make. Only the exact second command is substituted;
    # the real clean and the original setup/rollback locks remain intact.
    anchor = ('    /usr/bin/make -C "${ZAPRET_DIR}" clean >/dev/null 2>&1 || true\n'
              '    /usr/bin/make -C "${ZAPRET_DIR}"\n')
    need(original.count(anchor) == 1 and
         original.count('    /usr/bin/make -C "${ZAPRET_DIR}"\n') == 1 and
         '--rollback-build-fault' not in original and
         script.is_absolute() and python.is_absolute(),
         "G03_SETUP_FAULT_SOURCE_UNQUALIFIED")
    replacement = anchor.splitlines(keepends=True)[0] + (
        '    ' + shlex.quote(str(python)) + ' ' + shlex.quote(str(script)) +
        ' --rollback-build-fault\n')
    return original.replace(anchor, replacement)


def _setup_binary_snapshot():
    base = ROOT / "binaries/my"
    need(base.is_dir() and not base.is_symlink(), "G03_SETUP_BINARY_ROOT_INVALID")
    result = {}
    for path in sorted(base.iterdir()):
        info = path.lstat()
        need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1,
             "G03_SETUP_BINARY_UNQUALIFIED")
        result[path.name] = (stat.S_IMODE(info.st_mode), hashlib.sha256(path.read_bytes()).hexdigest())
    need("dvtws2" in result and len(result) <= 64, "G03_SETUP_BINARY_SET_INVALID")
    return result


def verify_setup_build_rollback(cfg, first, commit):
    need(sys.platform.startswith("freebsd") and os.geteuid() == 0 and
         os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_G03_DISPOSABLE_NATIVE") == "1" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G03_SETUP_ROLLBACK") == "1",
         "G03_SETUP_ROLLBACK_DISPOSABLE_NATIVE_REQUIRED")
    need(first["busy"] == "0" and first["service"] == "stopped" and
         first["setup"] == "ready", "G03_SETUP_ROLLBACK_STOPPED_REQUIRED")
    journal = Path("/var/db/zapret2/shared-apply/operation.json")
    pidfiles = tuple(Path("/var/run") / n for n in (
        "dvtws2.pid", "zapret2-supervisor-monitor.pid", "zapret2-supervisor-daemon.pid"))
    residue = (STATE / "runtime-rollback", STATE / "first-install.intent", journal, *pidfiles)
    need(all(not p.exists() and not p.is_symlink() for p in residue),
         "G03_SETUP_ROLLBACK_FOREIGN_OWNER")
    binaries = _setup_binary_snapshot()
    release = (STATE / "runtime.release").read_bytes()
    config = cfg.read_bytes()
    kernel = run(["/sbin/ipfw", "list"], timeout=15)
    module = run(["/sbin/kldstat", "-n", "ipfw"], timeout=15)
    installed_setup = LAUNCHER.with_name("setup.sh")
    repository_setup = Path(__file__).resolve().parents[1] / (
        "src/opnsense/scripts/OPNsense/Zapret/setup.sh")
    need(installed_setup.is_file() and not installed_setup.is_symlink() and
         installed_setup.lstat().st_uid == 0 and installed_setup.lstat().st_nlink == 1 and
         repository_setup.is_file() and not repository_setup.is_symlink() and
         installed_setup.read_bytes() == repository_setup.read_bytes(),
         "G03_SETUP_FAULT_INSTALLED_SOURCE_MISMATCH")
    original = installed_setup.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="g03-build-fault-") as temporary:
        fixture = Path(temporary) / "setup.sh"
        fixture.write_text(_render_setup_build_fault(original, Path(__file__).resolve(),
                           Path(sys.executable).resolve()), encoding="utf-8")
        fixture.chmod(0o700)
        need(run(["/bin/sh", "-n", str(fixture)]).returncode == 0,
             "G03_SETUP_FAULT_OVERLAY_INVALID")
        # Enter the real installed transaction normally. Its existing
        # SETUP_SCRIPT seam selects a private copy for this invocation only;
        # the installed backend and system make are never modified.
        failed = subprocess.run([str(LAUNCHER.with_name("setup_transaction.sh")), "install", RELEASE],
            env={**os.environ, "SETUP_SCRIPT": str(fixture),
                 "G03_FAULT_COMMIT": commit, "G03_FAULT_ENGINE_SHA": binaries["dvtws2"][1]},
            capture_output=True, text=True, timeout=300, check=False)
    need(installed_setup.read_bytes() == repository_setup.read_bytes(),
         "G03_SETUP_FAULT_INSTALLED_SOURCE_CHANGED")
    need(failed.returncode == SETUP_BUILD_FAULT_RC and
         failed.stdout.splitlines().count(SETUP_BUILD_FAULT_MARKER) == 1,
         "G03_SETUP_ROLLBACK_FAULT_NOT_REACHED")
    need("Previous bol-van/zapret2 runtime and service state restored." in failed.stdout.splitlines(),
         "G03_SETUP_ROLLBACK_ORIGINAL_RESTORE_UNCONFIRMED")
    observed = status()
    need(observed == {**first, "setup": "failed"}, "G03_SETUP_ROLLBACK_TERMINAL_STATE_INVALID")
    head = run(["/usr/local/bin/git", "-C", str(ROOT), "rev-parse", "HEAD"])
    after_kernel = run(["/sbin/ipfw", "list"], timeout=15)
    after_module = run(["/sbin/kldstat", "-n", "ipfw"], timeout=15)
    need(head.returncode == 0 and head.stdout.strip() == commit and
         _setup_binary_snapshot() == binaries and
         (STATE / "runtime.release").read_bytes() == release and cfg.read_bytes() == config and
         (after_kernel.returncode, after_kernel.stdout) == (kernel.returncode, kernel.stdout) and
         (after_module.returncode, after_module.stdout) == (module.returncode, module.stdout) and
         all(not p.exists() and not p.is_symlink() for p in residue),
         "G03_SETUP_ROLLBACK_PREDECESSOR_NOT_RESTORED")
    print("G03_SETUP_ROLLBACK=PASS_REAL_BUILD_FAULT_PREVIOUS_STOPPED_RESTORED", flush=True)


def _rollback_fault_self_test():
    # Portable source gate only; not a native rollback claim.
    commit, data = "a" * 40, b"fixture-original-engine"
    digest = hashlib.sha256(data).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        root, state = Path(tmp) / "runtime", Path(tmp) / "state"
        rollback = state / "runtime-rollback"
        backup = rollback / "binaries/my/dvtws2"
        backup.parent.mkdir(parents=True)
        backup.write_bytes(data)
        (rollback / "backup-attestation.json").write_text("{}")
        (rollback / "checkpoint").write_text(f"schema=2\nprevious_commit={commit}\nprevious_release={RELEASE}\nservice_was_running=0\nprevious_binaries=1\nphase=mutating\n")
        target = rollback / "target-identity.json"
        target.write_text(json.dumps({"schema": 1, "previous_commit": commit,
                                    "target_release": RELEASE, "target_commit": commit}))
        _build_fault_evidence(root, state, commit, digest)
        for path, replacement in ((backup, b"wrong"), (target, b"{}")):
            old = path.read_bytes()
            path.write_bytes(replacement)
            try:
                _build_fault_evidence(root, state, commit, digest)
            except Refusal:
                pass
            else:
                raise Refusal("G03_SETUP_FAULT_FALSE_WITNESS")
            path.write_bytes(old)
        engine = root / "binaries/my/dvtws2"
        engine.parent.mkdir(parents=True)
        engine.write_bytes(data)
        try:
            _build_fault_evidence(root, state, commit, digest)
        except Refusal:
            pass
        else:
            raise Refusal("G03_SETUP_FAULT_FALSE_CLEAN_WITNESS")
        # Exact source projection and real clean ordering, with a portable
        # fixture Makefile; no native rollback or FD9 claim from this test.
        original = (Path(__file__).resolve().parents[1] /
                    "src/opnsense/scripts/OPNsense/Zapret/setup.sh").read_text()
        worker = Path(tmp) / "fault worker.py"
        worker.write_text("import sys\nfrom pathlib import Path\n"
                          f"assert not Path({str(engine)!r}).exists()\n"
                          "assert sys.argv[1:] == ['--rollback-build-fault']\n"
                          f"print({SETUP_BUILD_FAULT_MARKER!r})\n"
                          f"sys.exit({SETUP_BUILD_FAULT_RC})\n")
        python = Path(sys.executable).resolve()
        overlay = _render_setup_build_fault(original, worker, python)
        need(subprocess.run(["/bin/sh", "-n"], input=overlay, text=True,
                            capture_output=True).returncode == 0,
             "G03_SETUP_FAULT_OVERLAY_INVALID")
        for invalid in (overlay, original.replace('/usr/bin/make -C', 'make -C'),
                        original + original):
            try:
                _render_setup_build_fault(invalid, worker, python)
            except Refusal:
                pass
            else:
                raise Refusal("G03_SETUP_FAULT_UNQUALIFIED_SOURCE_ACCEPTED")
        (root / "Makefile").write_text("all:\n\t@touch build-ran\n"
                                      "clean:\n\t@rm -f binaries/my/dvtws2\n")
        start = overlay.index('    /usr/bin/make -C "${ZAPRET_DIR}" clean')
        fragment = overlay[start:].splitlines(keepends=True)[:2]
        trial = subprocess.run(["/bin/sh", "-ec", "".join(fragment)],
            env={**os.environ, "ZAPRET_DIR": str(root)}, capture_output=True, text=True)
        need(trial.returncode == SETUP_BUILD_FAULT_RC and
             trial.stdout.splitlines() == [SETUP_BUILD_FAULT_MARKER] and
             not engine.exists() and not (root / "build-ran").exists(),
             "G03_SETUP_FAULT_CLEAN_ORDER_REFUSED")
    print("G03_SETUP_ROLLBACK_SOURCE=PASS", flush=True)

def main():
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_G03_DISPOSABLE_NATIVE") == "1" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1",
         "G03_DISPOSABLE_OPNSENSE_ONLY")
    need(Path("/usr/local/opnsense").is_dir() and LAUNCHER.is_file(),
         "G03_NOT_AN_INSTALLED_OPNSENSE_PLUGIN")
    template_before = native_template_snapshot()
    need(not (ROOT / ".git").exists() and
         not (ROOT / "binaries/my/dvtws2").exists(),
         "G03_ALREADY_HAS_UPSTREAM_ENGINE")
    need(not (STATE / "runtime.release").exists() and
         not (STATE / "first-install.intent").exists() and
         not (STATE / "runtime-rollback").exists(),
         "G03_OLD_RELEASE_OR_RECOVERY_PRESENT")
    initial = status()
    need(initial["installed"] == "0" and initial["busy"] == "0",
         "G03_ENGINE_ALREADY_INSTALLED")
    cfg = Path("/conf/config.xml")
    need(cfg.is_file() and not cfg.is_symlink(), "G03_CONFIG_MISSING")
    config_before = hashlib.sha256(cfg.read_bytes()).hexdigest()
    # A freshly installed disposable OPNsense guest may not have loaded
    # the IPFW kernel module yet. That is an acceptable baseline: this
    # first-runtime setup must not activate IPFW or create rules by itself.
    ipfw_before = run(["/sbin/ipfw", "list"], timeout=15)
    module_before = run(["/sbin/kldstat", "-n", "ipfw"], timeout=15)

    first = dispatch_and_poll()
    need((ROOT / "binaries/my/dvtws2").is_file() and
         os.access(ROOT / "binaries/my/dvtws2", os.X_OK),
         "G03_COMPILED_DVTWS2_MISSING")
    for relative, target in {
        "nfq2/dvtws2": "../binaries/my/dvtws2",
        "ip2net/ip2net": "../binaries/my/ip2net",
        "mdig/mdig": "../binaries/my/mdig",
    }.items():
        symlink = ROOT / relative
        need(symlink.is_symlink() and os.readlink(symlink) == target,
             "G03_EXPECTED_COMPILER_LINK_MISSING_OR_UNSAFE:" + relative)
    commit = run(["/usr/local/bin/git", "-C", str(ROOT), "rev-parse", "HEAD"])
    tag = run(["/usr/local/bin/git", "-C", str(ROOT), "rev-parse",
               "refs/tags/" + RELEASE + "^{commit}"])
    need(commit.returncode == 0 and tag.returncode == 0 and
         commit.stdout.strip() == tag.stdout.strip(),
         "G03_GIT_TARGET_NOT_EXACT_RELEASE")
    expected_first_record = (
        f"{RELEASE}\ncommit={commit.stdout.strip()}\n"
        f"engine_sha256={hashlib.sha256((ROOT / 'binaries/my/dvtws2').read_bytes()).hexdigest()}\n"
    ).encode("ascii")
    need((STATE / "runtime.release").read_bytes() == expected_first_record,
         "G03_FIRST_INSTALL_MAKE_PROVENANCE_UNBOUND")
    need(not Path(str(ROOT) + ".first-install").exists() and
         not (STATE / "first-install.intent").exists() and
         not (STATE / "runtime-rollback").exists(),
         "G03_FIRST_INSTALL_RESIDUE")
    for name, expected in template_before.items():
        candidate = ROOT / name
        need(candidate.is_file() and not candidate.is_symlink() and
             hashlib.sha256(candidate.read_bytes()).hexdigest() == expected,
             "G03_STOCK_CONFIGD_TEMPLATE_NOT_PRESERVED:" + name)
    # One genuine same-release reinstall tests the existing old-runtime path,
    # not a second package build or a separate VM.
    if os.environ.get("ZAPRET2_G03_SETUP_ROLLBACK") == "1":
        verify_setup_build_rollback(cfg, first, commit.stdout.strip())
    second = dispatch_and_poll()
    need(second == first, "G03_SAME_RELEASE_REINSTALL_STATE_CHANGED")
    # Both the genuine first make and same-release reinstall now bind the
    # exact compiled binary through the same original shell marker writer.
    # This is build provenance, not a physical S10 Apply authorization.
    expected_record = (
        f"{RELEASE}\ncommit={commit.stdout.strip()}\n"
        f"engine_sha256={hashlib.sha256((ROOT / 'binaries/my/dvtws2').read_bytes()).hexdigest()}\n"
    ).encode("ascii")
    need((STATE / "runtime.release").read_bytes() == expected_record,
         "G03_REINSTALL_BUILD_RECORD_NOT_BOUND")
    need(hashlib.sha256(cfg.read_bytes()).hexdigest() == config_before,
         "G03_UNEXPECTED_OPNSENSE_CONFIG_MUTATION")
    after = run(["/sbin/ipfw", "list"], timeout=15)
    module_after = run(["/sbin/kldstat", "-n", "ipfw"], timeout=15)
    need(after.returncode == ipfw_before.returncode and
         after.stdout == ipfw_before.stdout and
         module_after.returncode == module_before.returncode and
         module_after.stdout == module_before.stdout,
         "G03_FIRST_INSTALL_CHANGED_IPFW_STATE")
    print("G03_NATIVE=" + json.dumps({
        "status": "PASS_G03_REAL_CONFIGD_FIRST_INSTALL_AND_REINSTALL",
        "engine_release": RELEASE,
        "installed": True,
        "service_stopped": True,
        "same_release_reinstalled": True,
        "original_fd9_transaction": True,
        "stock_configd_templates_preserved": True,
        "ipfw_initially_loaded": ipfw_before.returncode == 0,
        "no_foreign_config_or_ipfw_change": True,
        "owner_browser_tested": False
    }, sort_keys=True))
    five_hostlist_native_apply(cfg)


def bounded_disposable_failure_evidence():
    """Only on this disposable CI guest; never print Config or secrets."""
    log = Path("/var/log/zapret2/setup.log")
    if not log.is_file() or log.is_symlink():
        print("G03_SETUP_LOG=missing", file=sys.stderr)
    else:
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-36:]
        print("G03_SETUP_LOG_TAIL_BEGIN", file=sys.stderr)
        for line in tail:
            line = re.sub(r"https?://\S+", "[external-url]", line)
            line = re.sub(r"\b[A-Fa-f0-9]{40,}\b", "[digest]", line)
            if re.search(r"token|authorization|password|secret|api[_-]?key|credential", line, re.I):
                line = "[redacted sensitive log line]"
            print("G03_SETUP_LOG: " + line[:220], file=sys.stderr)
        print("G03_SETUP_LOG_TAIL_END", file=sys.stderr)
    for path in (STATE / "setup.status", STATE / "first-install.intent"):
        if path.is_file() and not path.is_symlink():
            # Intent/status contain only a bounded release identity/phase.
            values = path.read_text(errors="replace").splitlines()[:3]
            print(f"G03_STATE:{path.name}=" + "|".join(v[:65] for v in values),
                  file=sys.stderr)
    for item in (ROOT / ".git", Path(str(ROOT) + ".first-install"),
                 STATE / "runtime.release"):
        print(f"G03_PATH:{item.name} present={item.exists()} linked={item.is_symlink()}",
              file=sys.stderr)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--rollback-build-fault"]:
            sys.exit(_build_fault_native())
        if sys.argv[1:] == ["--five-list-guard-self-test"]:
            five_list_guard_self_test()
            five_hostlist_wal_evidence_self_test()
            five_hostlist_start_postconditions_self_test()
            five_hostlist_start_drafts_self_test()
            five_hostlist_start_lineage_self_test()
            sys.exit(0)
        if sys.argv[1:] == ["--rollback-fault-self-test"]:
            _rollback_fault_self_test()
            sys.exit(0)
        main()
    except (Refusal, OSError, subprocess.TimeoutExpired, ValueError) as exc:
        print("G03_NATIVE=REFUSED:" + str(exc), file=sys.stderr)
        if os.environ.get("ZAPRET2_G03_DISPOSABLE_NATIVE") == "1":
            bounded_disposable_failure_evidence()
        sys.exit(1)
