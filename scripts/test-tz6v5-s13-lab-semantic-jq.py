#!/usr/bin/env python3
"""S13 original Lab jq semantic acceptance: execute the *real* predicates.

Tests reject forged epoch lineage, changed ordinary arguments, Config/IPFW,
untrusted/absent proof, stopped false autostart and malformed source evidence.
"""
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/strategy_lab/lifecycle.sh"
SHA = lambda character: character * 64
ID = lambda character: character * 32


def predicates():
    source = SOURCE.read_text()
    # Scope to the original production functions. Other lifecycle helpers
    # can have their own jq -e expressions and must never be captured.
    fetch_source = source.split("\nstrategy_lab_fetch_semantic_evidence()\n", 1)[1].split(
        "\nstrategy_lab_semantic_snapshot_valid()\n", 1)[0]
    verify_source = source.split("\nstrategy_lab_verify_semantic_restoration()\n", 1)[1].split(
        "\nstrategy_lab_restore_initial_service_state()\n", 1)[0]
    fetch = re.findall(
        r'"\$\{STRATEGY_LAB_JQ\}" -e \x27(.*?)\x27 "\$\{_strategy_lab_evidence_tmp\}"',
        fetch_source, re.S)
    verify = re.findall(
        r'if "\$\{STRATEGY_LAB_JQ\}" -e --slurpfile initial "\$\{_strategy_lab_initial\}" \x27(.*?)\x27 "\$\{_strategy_lab_final\}"',
        verify_source, re.S)
    if len(fetch) != 1 or len(verify) != 1:
        raise RuntimeError("S13_LAB_SEMANTIC_SOURCE_JQ_NOT_UNIQUE")
    return fetch[0], verify[0]


def base(raw="0", proof=True):
    row = dict(schema=1, source="zapret_service", state="RUNNING",
               child_running=True, supervisor_running=True,
               runtime_args_hash=SHA(raw), effective_config_hash=SHA("1"),
               normal_firewall_hash=SHA("2"))
    row["bound_auto"] = (dict(schema=1, owner_id=ID("a"),
                              previous_id=None, candidate_sha256=SHA("3"),
                              canonical_args_sha256=SHA("4"),
                              original_args_sha256=SHA("5"),
                              learning_roles_sha256=SHA("6"),
                              learning_count=2) if proof else None)
    return row


class OriginalJq(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jq = shutil.which("jq")
        if cls.jq is None:
            raise RuntimeError("S13_LAB_SEMANTIC_ORIGINAL_JQ_UNAVAILABLE")
        cls.fetch, cls.verify = predicates()

    def accept_snapshot(self, record):
        p = subprocess.run([self.jq, "-e", self.fetch],
                           input=json.dumps(record), capture_output=True, text=True)
        self.assertIn(p.returncode, (0, 1), p.stderr)
        return p.returncode == 0

    def compare(self, initial, final):
        with tempfile.TemporaryDirectory(prefix="s13-semantic-jq-") as temp:
            p = Path(temp) / "snapshot.json"
            p.write_text(json.dumps(initial))
            r = subprocess.run([self.jq, "-e", "--slurpfile", "initial", str(p),
                                self.verify], input=json.dumps(final),
                               capture_output=True, text=True)
            self.assertIn(r.returncode, (0, 1), r.stderr)
            return r.returncode == 0

    @staticmethod
    def linked():
        before = base()
        after = base("9")
        after["bound_auto"]["owner_id"] = ID("b")
        after["bound_auto"]["previous_id"] = ID("a")
        return before, after

    def test_verified_epoch_only_inbox_renaming_passes(self):
        old, new = self.linked()
        self.assertTrue(self.accept_snapshot(old))
        self.assertTrue(self.accept_snapshot(new))
        self.assertTrue(self.compare(old, new))

    def test_historical_byte_exact_legacy_retained(self):
        old, new = base(proof=False), base(proof=False)
        old.pop("bound_auto")
        self.assertTrue(self.accept_snapshot(old))
        self.assertTrue(self.accept_snapshot(new))
        self.assertTrue(self.compare(old, new))
        new["runtime_args_hash"] = SHA("9")
        self.assertFalse(self.compare(old, new))

    def test_bad_new_lineage_refused(self):
        old, new = self.linked()
        for value in (None, ID("c"), ID("b"), "", "a"):
            modified = copy.deepcopy(new)
            modified["bound_auto"]["previous_id"] = value
            self.assertFalse(self.compare(old, modified))

    def test_both_proof_and_new_owner_required(self):
        old, new = self.linked()
        modified = copy.deepcopy(new)
        modified["bound_auto"] = None
        self.assertFalse(self.compare(old, modified))
        modified = copy.deepcopy(old)
        modified["runtime_args_hash"] = SHA("9")
        self.assertFalse(self.compare(old, modified))

    def test_any_semantic_source_drift_refused(self):
        old, new = self.linked()
        for key in ("candidate_sha256", "canonical_args_sha256",
                    "original_args_sha256", "learning_roles_sha256"):
            bad = copy.deepcopy(new)
            bad["bound_auto"][key] = SHA("f")
            self.assertFalse(self.compare(old, bad), key)

    def test_profile_count_change_refused(self):
        old, new = self.linked()
        new["bound_auto"]["learning_count"] = 3
        self.assertFalse(self.compare(old, new))

    def test_config_ipfw_change_refused(self):
        old, new = self.linked()
        for key in ("effective_config_hash", "normal_firewall_hash"):
            bad = copy.deepcopy(new)
            bad[key] = SHA("f")
            self.assertFalse(self.compare(old, bad))

    def test_stopped_to_running_cannot_claim_semantic_match(self):
        old, new = self.linked()
        old["state"] = "STOPPED"
        self.assertFalse(self.compare(old, new))
        old, new = self.linked()
        new["state"] = "STOPPED"
        self.assertFalse(self.compare(old, new))

    def test_bound_witness_rejects_malformed_fields(self):
        reference = base()
        keys = ("owner_id", "previous_id", "candidate_sha256",
                "canonical_args_sha256", "original_args_sha256",
                "learning_roles_sha256", "learning_count", "schema")
        changes = ("A" * 32, "q" * 32, "f" * 60, None, "", 42, "2", 2)
        for key, value in zip(keys, changes):
            bad = copy.deepcopy(reference)
            bad["bound_auto"][key] = value
            self.assertFalse(self.accept_snapshot(bad), key)
        self.assertTrue(self.accept_snapshot(reference))

    def test_unbound_snapshot_and_old_schema_compatible(self):
        row = base(proof=False)
        self.assertTrue(self.accept_snapshot(row))
        row.pop("bound_auto")
        self.assertTrue(self.accept_snapshot(row))


if __name__ == "__main__":
    r = unittest.TextTestRunner(verbosity=1).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(OriginalJq))
    if not r.wasSuccessful():
        sys.exit(1)
    print("S13_LAB_ORIGINAL_JQ_SEMANTIC_GATE=PASS")
