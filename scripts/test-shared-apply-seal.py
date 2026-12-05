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


    def test_retired_remove_predecessor_preserves_exact_managed_postimages(self):
        from shared_apply_seal import _project_retired_remove_predecessor, _release_hash
        for fault in ("empty","learned","foreign-active","foreign-backup","missing-backup",
                      "wrong-digest","different-base","changed-seal","symlink"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                previous, active = self.projection_fixture(root)
                trial = previous.with_name("c"*32)
                shutil.copytree(previous, trial)
                (trial / "bundle-seal.json").unlink()
                (trial / "release/voice-plan.json").write_text('{"trial":1}\n')
                if fault == "different-base":
                    (trial / "release/managed/hostlist-user.txt").write_text("foreign.example\n")
                create_seal(trial)
                backup = active.with_name("runtime-v2-backups") / f"{active.name}-{trial.name}"
                backup.parent.mkdir()
                shutil.copytree(previous / "release", backup)
                shutil.rmtree(active)
                shutil.copytree(trial / "release", active)
                if fault != "empty":
                    for name in ("youtube","user"):
                        (active / "managed" / ("hostlist-"+name+".txt")).write_text(
                            "original.example\nlearned-"+name+".example\n")
                expected = root / "expected"
                shutil.copytree(previous / "release", expected)
                for name in ("youtube","user"):
                    relative = "managed/hostlist-"+name+".txt"
                    (expected / relative).write_bytes((active / relative).read_bytes())
                if fault == "foreign-active":
                    (active / "voice-plan.json").write_text("foreign")
                if fault == "foreign-backup":
                    (backup / "voice-plan.json").write_text("foreign")
                if fault == "missing-backup":
                    shutil.rmtree(backup)
                if fault == "changed-seal":
                    (trial / "plan.json").write_text("foreign")
                uid = os.geteuid()
                qualified = _release_hash(active, uid)
                if fault == "wrong-digest":
                    qualified = "0"*64
                if fault == "symlink":
                    item = active / "managed/hostlist-user.txt"
                    item.unlink()
                    item.symlink_to(previous / "release/managed/hostlist-user.txt")
                if fault in ("empty","learned"):
                    old_before = verify_seal(previous)
                    trial_before = verify_seal(trial)
                    result = _project_retired_remove_predecessor(
                        previous, trial, active, qualified, owner=uid)
                    self.assertEqual(result[0], old_before["sha256"]["release"])
                    self.assertEqual(result[1], _release_hash(expected, uid))
                    self.assertEqual(len(result[2]), 2)
                    self.assertEqual(verify_seal(previous), old_before)
                    self.assertEqual(verify_seal(trial), trial_before)
                    self.assertEqual(_release_hash(backup, uid), result[0])
                    self.assertEqual(_release_hash(active, uid), qualified)
                else:
                    with self.assertRaises(SharedBundleError):
                        _project_retired_remove_predecessor(
                            previous, trial, active, qualified, owner=uid)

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


    def partial_projection_fixture(self, root):
        job, active = self.projection_fixture(root)
        original = b"original.example\n"
        earlier = b"earlier.example\n"
        after = b"next.example\n"
        youtube = active / "managed/hostlist-youtube.txt"
        youtube.write_bytes(earlier)
        plans = ({"live": {"youtube": self.projection_row(
            active, "youtube", original, earlier)}},)
        pending = {"schema": 3, "live": {}}
        for name, before in (("user", original), ("youtube", earlier)):
            row = self.projection_row(active, name, before, after)
            st = Path(row["path"]).stat()
            row.update(before_device=st.st_dev, before_inode=st.st_ino,
                       before_ctime_ns=st.st_ctime_ns,
                       before_mtime_ns=st.st_mtime_ns, before_size=st.st_size)
            pending["live"][name] = row
        return job, active, plans, pending, after

    def test_partial_projection_exact_order_and_checkpoint(self):
        from shared_apply_seal import _project_partial_learning_tree, _release_hash
        with tempfile.TemporaryDirectory() as tmp:
            job, active, plans, pending, after = self.partial_projection_fixture(Path(tmp))
            seal = verify_seal(job)
            for count in range(3):
                if count:
                    name = ("user", "youtube")[count - 1]
                    path = Path(pending["live"][name]["path"])
                    new = path.with_suffix(".tmp")
                    new.write_bytes(after)
                    new.chmod(0o600)
                    os.replace(new, path)
                before = {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                          for p in Path(tmp).rglob("*") if p.is_file()}
                result = _project_partial_learning_tree(
                    job, active, plans, pending, owner=os.geteuid())
                self.assertEqual(result, dict(
                    tree_sha256=_release_hash(active, os.geteuid()),
                    installed_live=("user", "youtube")[:count],
                    remaining_live=("user", "youtube")[count:],
                    checkpointed=False, commit_authorized=False, ack_authorized=False))
                if count < 2:
                    with self.assertRaises(SharedBundleError):
                        _project_partial_learning_tree(job, active, plans, pending,
                            owner=os.geteuid(), checkpointed=True)
                else:
                    checked = _project_partial_learning_tree(job, active, plans, pending,
                        owner=os.geteuid(), checkpointed=True)
                    self.assertEqual(checked, dict(result, checkpointed=True))
                self.assertEqual(verify_seal(job), seal)
                self.assertEqual(before, {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                                         for p in before})

    def test_partial_projection_rejects_unsafe_intermediate_states(self):
        from shared_apply_seal import _project_partial_learning_tree
        for case in ("order", "foreign", "replaced-before", "rewritten-before", "wrong-chain",
                     "wrong-path", "foreign-target", "invalid-inode", "missing-live", "schema",
                     "immutable", "symlink", "hardlink", "extra", "too-many-plans"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                job, active, plans, pending, after = self.partial_projection_fixture(Path(tmp))
                row = pending["live"]["user"]
                user = Path(row["path"])
                youtube = Path(pending["live"]["youtube"]["path"])
                if case == "order": youtube.write_bytes(after)
                if case == "foreign": user.write_bytes(b"foreign.example\n")
                if case == "replaced-before":
                    new = user.with_suffix(".tmp")
                    new.write_bytes(user.read_bytes())
                    os.replace(new, user)
                if case == "rewritten-before":
                    os.utime(user, ns=(user.stat().st_atime_ns, user.stat().st_mtime_ns + 1000000))
                if case == "wrong-chain": row["before"] = "a" * 64
                if case == "wrong-path": row["path"] = str(youtube)
                if case == "foreign-target": pending["live"]["telegram"] = row
                if case == "invalid-inode": row["before_inode"] = 0
                if case == "missing-live": del pending["live"]
                if case == "schema": pending["schema"] = 2
                if case == "immutable": (active / "voice-plan.json").write_bytes(after)
                if case == "symlink":
                    user.unlink()
                    user.symlink_to(job / "release/managed/hostlist-user.txt")
                if case == "hardlink":
                    user.unlink()
                    os.link(job / "release/managed/hostlist-user.txt", user)
                if case == "extra": (active / "extra.txt").write_bytes(after)
                if case == "too-many-plans": plans = ({},) * 512
                with self.assertRaises(SharedBundleError):
                    _project_partial_learning_tree(job, active, plans, pending,
                                                   owner=os.geteuid())

    def test_partial_projection_rereads_target_identity(self):
        from unittest.mock import patch
        import shared_apply_seal as module
        with tempfile.TemporaryDirectory() as tmp:
            job, active, plans, pending, _ = self.partial_projection_fixture(Path(tmp))
            original_hash = module._release_hash
            target = Path(pending["live"]["user"]["path"])
            hits = 0
            def replace_after_hash(path, *args, **kwargs):
                nonlocal hits
                answer = original_hash(path, *args, **kwargs)
                if path == active:
                    hits += 1
                    if hits == 2:
                        new = target.with_suffix(".tmp")
                        new.write_bytes(target.read_bytes())
                        os.replace(new, target)
                return answer
            with patch.object(module, "_release_hash", side_effect=replace_after_hash):
                with self.assertRaisesRegex(SharedBundleError, "changed after projection"):
                    module._project_partial_learning_tree(job, active, plans, pending,
                                                          owner=os.geteuid())
            self.assertEqual(hits, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
