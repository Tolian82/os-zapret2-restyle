#!/usr/bin/env python3
"""S13 C3: original P1 WAL-bound barrier crash windows (portable strict gates).

All writes occur only in a disposable private fixture; no owner appliance,
Config.xml, FD9, IPFW, real native N/ACK, or external scratch is touched.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))

import original_p1_inode_barrier as barrier
from auto_detect_destination_commit import _target_identity, _target
from auto_detect_epoch_receipts import _canonical


class OriginalP1Barrier(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="s13-original-p1-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.base.chmod(0o700)
        self.active = self.base / "active"
        self.active.mkdir(mode=0o700)
        managed = self.active / "managed"
        managed.mkdir(mode=0o700)
        self.path = managed / "hostlist-youtube.txt"
        self.before = b"youtube.com\nvideo.example.com\n"
        self.after = b"youtube.com\n"
        self.path.write_bytes(self.before)
        self.path.chmod(0o600)
        self.uid = os.geteuid()
        self.journal = self.base / "destination"
        self.journal.mkdir(mode=0o700)
        st = self.path.lstat()
        self.row = {
            "path": str(self.path),
            "before": hashlib.sha256(self.before).hexdigest(),
            "after": hashlib.sha256(self.after).hexdigest(),
            "before_device": st.st_dev, "before_inode": st.st_ino,
            "before_ctime_ns": st.st_ctime_ns,
            "before_mtime_ns": st.st_mtime_ns, "before_size": st.st_size,
        }
        self.plan = {"schema": 3, "barrier_v1": True, "live": {"youtube": self.row}}
        self.raw = _canonical(self.plan)

    def apply(self, before=None):
        return barrier.apply(self.journal, self.plan, self.raw, "youtube",
                             self.row, self.before if before is None else before,
                             self.after, self.uid)

    def state(self, *, checkpoint=False):
        return barrier.load(self.journal, self.plan, self.raw, self.uid,
                            checkpoint=checkpoint)["youtube"]

    def test_original_ready_seeded_installed_and_replay_noop(self):
        old_inode = self.path.lstat().st_ino
        self.apply()
        receipts = self.state(checkpoint=True)
        self.assertEqual(set(receipts), {"ready", "seeded", "installed"})
        self.assertNotEqual(self.path.lstat().st_ino, old_inode)
        self.assertEqual(self.path.read_bytes(), self.after)
        self.assertFalse(any(p.name.startswith(".s10-managed-barrier-")
                             for p in self.base.iterdir()))
        identity = _target_identity(_target(self.path, self.uid)[1])
        self.assertEqual(tuple(receipts["installed"]["identity"]), identity)
        self.apply(before=b"")
        self.assertEqual(tuple(self.state(checkpoint=True)["installed"]["identity"]),
                         identity)

    def test_original_ready_without_seed_must_not_guess_stage(self):
        with patch.object(barrier, "barrier_seed", side_effect=OSError("cut-before-seed")):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(set(self.state()), {"ready"})
        self.assertFalse((self.journal / "barrier-youtube-seeded.json").exists())
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "p1_barrier_unpinned_scratch_or_stage"):
            self.apply()
        self.assertEqual(self.path.read_bytes(), self.before)
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "checkpoint_without_installed"):
            self.state(checkpoint=True)

    def test_seed_after_scratch_before_wal_refuses_unknown_pin(self):
        original_write = barrier._write
        def interrupted(journal, name, phase, row, uid):
            if phase == "seeded":
                raise OSError("crash-before-original-seed-pin")
            return original_write(journal, name, phase, row, uid)
        with patch.object(barrier, "_write", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(set(self.state()), {"ready"})
        self.assertTrue(any(p.name.startswith(".s10-managed-barrier-")
                            for p in self.base.iterdir()))
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "p1_barrier_unpinned_scratch_or_stage"):
            self.apply()
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_after_rename_before_finish_is_recovered_exact_once(self):
        with patch.object(barrier, "barrier_recover",
                          side_effect=OSError("crash-after-rename")):
            with self.assertRaises(barrier.P1BarrierRefused):
                self.apply()
        self.assertEqual(self.path.read_bytes(), self.after)
        self.assertEqual(set(self.state()), {"ready", "seeded"})
        barrier.apply(self.journal, self.plan, self.raw, "youtube",
                      self.row, None, self.after, self.uid)
        self.assertEqual(set(self.state(checkpoint=True)),
                         {"ready", "seeded", "installed"})

    def test_after_scratch_retirement_before_installed_wal_refuses(self):
        original_write = barrier._write
        def interrupted(journal, name, phase, row, uid):
            if phase == "installed":
                raise OSError("crash-before-installed-WAL")
            return original_write(journal, name, phase, row, uid)
        with patch.object(barrier, "_write", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(self.path.read_bytes(), self.after)
        self.assertEqual(set(self.state()), {"ready", "seeded"})
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "p1_barrier_seeded_scratch_missing"):
            barrier.apply(self.journal, self.plan, self.raw, "youtube",
                          self.row, None, self.after, self.uid)
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "checkpoint_without_installed"):
            self.state(checkpoint=True)

    def test_foreign_scratch_replacement_refuses_without_ack(self):
        with patch.object(barrier, "barrier_recover",
                          side_effect=OSError("crash-after-rename")):
            with self.assertRaises(barrier.P1BarrierRefused):
                self.apply()
        scratch = next(p for p in self.base.iterdir()
                       if p.name.startswith(".s10-managed-barrier-"))
        (scratch / "record").write_bytes(b"x" * 64)
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "p1_barrier_recovery_or_finish_refused"):
            barrier.apply(self.journal, self.plan, self.raw, "youtube",
                          self.row, None, self.after, self.uid)
        self.assertFalse((self.journal / "barrier-youtube-installed.json").exists())

    def test_foreign_receipts_and_wrong_plan_sha_refuse(self):
        (self.journal / "barrier-user-ready.json").write_bytes(b"{}")
        with self.assertRaisesRegex(barrier.P1BarrierRefused,
                                    "foreign_target_receipt"):
            self.state()
        (self.journal / "barrier-user-ready.json").unlink()
        self.apply()
        other = _canonical({**self.plan, "untrusted": True})
        with self.assertRaisesRegex(barrier.P1BarrierRefused, "invalid_ready"):
            barrier.load(self.journal, self.plan, other, self.uid)

    def test_wrong_fs_gate_and_no_unowned_scratch(self):
        from managed_inode_barrier import ManagedBarrierRefused
        with patch.object(barrier, "barrier_seed",
                          side_effect=ManagedBarrierRefused("different filesystem")):
            with self.assertRaises(ManagedBarrierRefused):
                self.apply()
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertFalse((self.journal / "barrier-youtube-installed.json").exists())


if __name__ == "__main__":
    unittest.main()
