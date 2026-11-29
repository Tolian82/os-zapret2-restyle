#!/usr/bin/env python3
"""Bundle-level tests: full release must match the pinned Config and plan."""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
import sys
import unittest

BACKEND = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
from shared_apply_seal import (SharedBundleError, create_seal, verify_seal,
                               fingerprint, _project_acked_learning_tree)


class TestBundleSeal(unittest.TestCase):
    def fixture(self, root):
        base = root / "shared-work"
        base.mkdir(mode=0o700)
        job = base / ("b" * 32)
        job.mkdir(mode=0o700)
        for name, data in (("candidate.xml", "<opnsense/>"),
                           ("plan.json", '{"candidate":"test"}')):
            path = job / name
            path.write_text(data)
            path.chmod(0o600)
        release = job / "release"
        release.mkdir(mode=0o700)
        managed = release / "managed"
        managed.mkdir(mode=0o700)
        (managed / "ipset-telegram.txt").write_text("91.108.0.0/16\n")
        (managed / "ipset-telegram.txt").chmod(0o600)
        (release / "voice-plan.json").write_text('{"telegram":1}\n')
        (release / "voice-plan.json").chmod(0o600)
        return job

    def test_sealed_shared_candidate_round_trip_and_no_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = self.fixture(Path(tmp))
            initial = fingerprint(job)
            created = create_seal(job)
            self.assertEqual(initial, created)
            self.assertEqual(initial, verify_seal(job))
            self.assertEqual(0o600, (job / "bundle-seal.json").stat().st_mode & 0o777)
            with self.assertRaisesRegex(SharedBundleError, "already sealed"):
                create_seal(job)

    def test_candidates_and_release_are_all_bound(self):
        for name in ("candidate.xml", "plan.json", "release/voice-plan.json",
                     "release/managed/ipset-telegram.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                job = self.fixture(Path(tmp))
                create_seal(job)
                (job / name).write_text("changed contents")
                with self.assertRaisesRegex(SharedBundleError, "changed after seal"):
                    verify_seal(job)

    def test_symlinks_and_missing_entries_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = self.fixture(Path(tmp))
            create_seal(job)
            f = job / "release/voice-plan.json"
            f.unlink()
            f.symlink_to(job / "candidate.xml")
            with self.assertRaises(SharedBundleError):
                verify_seal(job)
        with tempfile.TemporaryDirectory() as tmp:
            job = self.fixture(Path(tmp))
            (job / "candidate.xml").unlink()
            (job / "candidate.xml").symlink_to(job / "plan.json")
            with self.assertRaises(SharedBundleError):
                create_seal(job)
        with tempfile.TemporaryDirectory() as tmp:
            job = self.fixture(Path(tmp))
            (job / ".bundle-seal.pending").write_text("partial write")
            with self.assertRaisesRegex(SharedBundleError, "interrupted"):
                create_seal(job)

    def test_renamed_deleted_and_added_release_files(self):
        for action in ("rename", "delete", "add"):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                job = self.fixture(Path(tmp))
                create_seal(job)
                file = job / "release/voice-plan.json"
                if action == "rename":
                    file.rename(job / "release/other.json")
                elif action == "delete":
                    file.unlink()
                else:
                    (job / "release/foreign.txt").write_text("extra")
                with self.assertRaisesRegex(SharedBundleError, "changed after seal"):
                    verify_seal(job)

    def projection_fixture(self, root):
        job = self.fixture(root)
        for name in ("youtube", "user"):
            file = job / "release" / "managed" / ("hostlist-" + name + ".txt")
            file.write_bytes(b"original.example\n")
            file.chmod(0o600)
        create_seal(job)
        active = root / "runtime-v2"
        shutil.copytree(job / "release", active)
        return job, active

    def projection_row(self, active, name, before, after):
        digest = lambda data: hashlib.sha256(data).hexdigest()
        return {"path": str(active / "managed" / ("hostlist-" + name + ".txt")),
                "before": digest(before), "after": digest(after)}

    def test_acked_projection_exact_chain_and_original_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            job, active = self.projection_fixture(Path(tmp))
            initial = verify_seal(job)
            original = b"original.example\n"
            interim = b"first.example\n"
            final = b"second.example\n"
            other = b"third.example\n"
            plans = (
                {"live": {"youtube": self.projection_row(active, "youtube", original, interim)}},
                {"writes": {}},
                {"live": {"youtube": self.projection_row(active, "youtube", interim, final),
                          "user": self.projection_row(active, "user", original, other)}},
            )
            (active / "managed/hostlist-youtube.txt").write_bytes(final)
            (active / "managed/hostlist-user.txt").write_bytes(other)
            before = {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                      for p in Path(tmp).rglob("*") if p.is_file()}
            digest = _project_acked_learning_tree(job, active, plans, owner=os.geteuid())
            self.assertNotEqual(digest, initial["sha256"]["release"])
            self.assertEqual(verify_seal(job), initial)
            self.assertEqual(before, {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                                     for p in before})

    def test_acked_projection_refuses_unproven_and_foreign_changes(self):
        for case in ("missing-history", "broken-chain", "wrong-path", "foreign-target",
                     "bad-digest", "unexpected-managed", "unexpected-other", "missing-file",
                     "extra-file", "symlink", "hardlink", "changed-seal", "no-op-row",
                     "wrong-type", "too-many-plans"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                job, active = self.projection_fixture(Path(tmp))
                original = b"original.example\n"
                final = b"changed.example\n"
                file = active / "managed/hostlist-youtube.txt"
                file.write_bytes(final)
                row = self.projection_row(active, "youtube", original, final)
                plans = ({"live": {"youtube": row}},)
                if case == "missing-history": plans = ()
                if case == "broken-chain": row["before"] = "a" * 64
                if case == "wrong-path": row["path"] = str(job / "release/managed/hostlist-youtube.txt")
                if case == "foreign-target": plans = ({"live": {"telegram": row}},)
                if case == "bad-digest": row["after"] = "not-a-hash"
                if case == "unexpected-managed": (active / "managed/hostlist-user.txt").write_bytes(final)
                if case == "unexpected-other": (active / "voice-plan.json").write_bytes(final)
                if case == "missing-file": file.unlink()
                if case == "extra-file": (active / "extra.txt").write_bytes(final)
                if case == "symlink":
                    file.unlink()
                    file.symlink_to(job / "release/managed/hostlist-youtube.txt")
                if case == "hardlink":
                    file.unlink()
                    os.link(job / "release/managed/hostlist-youtube.txt", file)
                if case == "changed-seal": (job / "candidate.xml").write_bytes(final)
                if case == "no-op-row": row["after"] = row["before"]
                if case == "wrong-type": plans = list(plans)
                if case == "too-many-plans": plans = ({},) * 513
                with self.assertRaises(SharedBundleError):
                    _project_acked_learning_tree(job, active, plans, owner=os.geteuid())

    def test_acked_projection_empty_history_keeps_exact_tree_requirement(self):
        with tempfile.TemporaryDirectory() as tmp:
            job, active = self.projection_fixture(Path(tmp))
            self.assertEqual(_project_acked_learning_tree(job, active, (), owner=os.geteuid()),
                             verify_seal(job)["sha256"]["release"])
            (active / "voice-plan.json").write_bytes(b"foreign")
            with self.assertRaises(SharedBundleError):
                _project_acked_learning_tree(job, active, (), owner=os.geteuid())

    def test_invalid_id_and_world_writable_tree_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = self.fixture(Path(tmp))
            (job / "release").chmod(0o777)
            with self.assertRaisesRegex(SharedBundleError, "untrusted"):
                create_seal(job)
            (job / "release").chmod(0o700)
            fake = job.parent / "non-canonical"
            fake.mkdir()
            with self.assertRaisesRegex(SharedBundleError, "invalid shared"):
                fingerprint(fake)


if __name__ == "__main__":
    unittest.main(verbosity=2)
