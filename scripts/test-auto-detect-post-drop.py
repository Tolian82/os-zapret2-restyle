#!/usr/bin/env python3
"""P2k8h: original protected inode pre/post-drop refusal before IPFW.

No native service, Model, dvtws2, IPFW or scheduler changes. The existing
single disposable P2i VM covers actual dropped-credential fchown.
"""
from __future__ import annotations
from dataclasses import replace
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/Zapret/backend'
sys.path.insert(0, str(BACKEND))
from auto_detect_post_drop import _capture, _reattest, _witness_line, _witness_read, original_fd9_command, PostDropRefused, native_capture_before_launch, native_restore_before_ipfw
from auto_detect_post_drop import (_witness_line_learning, _witness_decode_learning,
    _witness_read_learning, _qualified_learning_sources)
from auto_detect_queue import DurableInbox
from auto_detect_original_v2_source import (LearningCursor, OriginalSourceRefused,
    preview_original_learning_windows_locked, preview_learning_pretraffic_cursors_locked)


class PostDropContract(unittest.TestCase):
    def setUp(self):
        if os.getegid() <= 0:
            self.skipTest("portable fixture requires a non-root group; native FreeBSD root is covered separately")
        self.temp = tempfile.TemporaryDirectory(prefix='p2k8h-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'producer'
        # Match the real /var/db root traversal policy required by P2a.
        self.root.parent.chmod(0o711)
        self.root.mkdir(mode=0o700)
        self.root.chmod(0o710)
        (self.root / 'pending').mkdir(mode=0o700)
        for name in ('inbox.txt', 'debug.log'):
            p = self.root / name
            p.write_bytes(b'')
            p.chmod(0o660)
        self.owner = os.geteuid()
        self.gid = os.getegid()
        self.engine = self.owner + 1 if self.owner > 0 else 65534
        self.assertNotEqual(self.owner, self.engine)

    def capture(self):
        return _capture(self.root, root_uid=self.owner,
                        root_gid=self.gid, engine_uid=self.engine,
                        engine_gid=self.gid)

    def test_first_learning_base_zero_cut_preserves_original_queue(self):
        import json
        from auto_detect_post_drop import match_zero_cut, PROVENANCE_FIELDS
        generation = "a" * 32
        names = tuple(f"learning-{generation}-{n}.txt" for n in (3, 4))
        sources = tuple((n, "youtube", str(self.root / name))
                        for n, name in zip((3, 4), names))
        paths = tuple(self.root / name for name in ("inbox.txt", "debug.log", *names))
        for path in paths[2:]:
            path.touch()
            path.chmod(0o660)
        queue = DurableInbox(self.root, owner_uid=self.owner, writer_gid=self.gid)
        with queue.exclusive():
            def capture():
                return _capture(self.root, root_uid=self.owner, root_gid=self.gid,
                    engine_uid=self.engine, engine_gid=self.gid, learning_names=names,
                    queue_fd=queue.locked_fd)
            original = capture()
            provenance = {key: hashlib.sha256(key.encode()).hexdigest()
                          for key in PROVENANCE_FIELDS}
            seed = dict(schema=3, kind="original-fd9-learning-pretraffic-zero",
                generation=generation, owner_candidate_sha256="b" * 64,
                ack_authorized=False, **provenance,
                files=[dict(name=p.name, device=d, inode=i, nlink=l)
                       for p, (d, i, l) in zip(paths, original.identities)],
                learning=[dict(native_number=n, hostlist=h, path=p, device=d, inode=i,
                               offset=0, prefix_sha256=hashlib.sha256(b"").hexdigest())
                          for (n, h, p), (d, i, _) in zip(sources, original.identities[2:])])
            raw = (json.dumps(seed, sort_keys=True, separators=(",", ":")) + "\n").encode()
            record = dict(phase="activated", manifest={"schema": 2},
                detail={"id": generation, "base": "c" * 64, "candidate": "b" * 64},
                first_running_sha256="d" * 64,
                first_pretraffic_sha256=hashlib.sha256(raw).hexdigest())
            def check():
                return match_zero_cut(record, sources, capture(), raw, provenance)
            self.assertEqual(check(), raw)
            self.assertEqual(check(), raw)
            for path in paths:
                with self.subTest(nonempty=path.name):
                    path.write_bytes(b"fixture\n")
                    with self.assertRaises(PostDropRefused):
                        check()
                    self.assertEqual(path.read_bytes(), b"fixture\n")
                    path.write_bytes(b"")
            for key in PROVENANCE_FIELDS:
                with self.subTest(provenance=key), self.assertRaises(ValueError):
                    match_zero_cut(record, sources, capture(), raw,
                                   {**provenance, key: "f" * 64})
            paths[-1].rename(self.root.parent / "old-original")
            paths[-1].touch()
            paths[-1].chmod(0o660)
            with self.assertRaises(ValueError):
                check()
            self.assertTrue((self.root.parent / "old-original").is_file())

    def test_learning_inboxes_preserve_prelaunch_and_postdrop_inodes(self):
        names = ("learning-" + "a" * 32 + "-3.txt",
                 "learning-" + "a" * 32 + "-4.txt")
        for name in names:
            p = self.root / name
            p.write_bytes(b"")
            p.chmod(0o660)
        witness = _capture(
            self.root, root_uid=self.owner, root_gid=self.gid,
            engine_uid=self.engine, engine_gid=self.gid,
            learning_names=names)
        self.assertEqual(witness.learning_names, names)
        self.assertEqual(len(witness.identities), 4)
        (self.root / names[0]).write_bytes(b"video.example.com\n")
        self.assertEqual(_reattest(witness, lambda: True), ())
        self.assertEqual((self.root / names[0]).read_bytes(),
                         b"video.example.com\n")
        # The old six-u64 witness must refuse, never silently drop N inodes.
        with self.assertRaisesRegex(
                PostDropRefused, "legacy_fd9_witness_cannot_encode_learning_inboxes"):
            _witness_line(witness)
        temp = self.root / "replacement"
        temp.write_bytes(b"")
        temp.chmod(0o660)
        temp.replace(self.root / names[1])
        with patch("auto_detect_post_drop.os.fchown") as chown:
            with self.assertRaisesRegex(
                    PostDropRefused, "original_producer_inode_drift"):
                _reattest(witness, lambda: True)
            chown.assert_not_called()

    def test_learning_inboxes_refuse_unexpected_generation_before_changes(self):
        names = ("learning-" + "a" * 32 + "-3.txt",)
        p = self.root / names[0]
        p.write_bytes(b"")
        p.chmod(0o660)
        def capture(names_to_check):
            return _capture(
                self.root, root_uid=self.owner, root_gid=self.gid,
                engine_uid=self.engine, engine_gid=self.gid,
                learning_names=names_to_check)
        for invalid in (
            (), ("../escape",), (names[0], names[0]),
            ("learning-" + "b" * 32 + "-3.txt",),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(PostDropRefused):
                capture(invalid)
        self.assertEqual(capture(names).learning_names, names)
        self.assertEqual(p.read_bytes(), b"")


    def test_tz6v4_versioned_full_fd9_witness_roundtrip_and_original_unchanged(self):
        generation = "a" * 32
        names = (
            f"learning-{generation}-3.txt",
            f"learning-{generation}-4.txt",
        )
        sources = ((3, "youtube", str(self.root / names[0])),
                   (4, "user", str(self.root / names[1])))
        for name in names:
            p = self.root / name
            p.write_bytes(b"")
            p.chmod(0o660)
        captured = _capture(
            self.root, root_uid=self.owner, root_gid=self.gid,
            engine_uid=self.engine, engine_gid=self.gid, learning_names=names)
        wire = _witness_line_learning(captured, sources)
        self.assertTrue(wire.startswith("p2k8i3:" + generation + ":2:"))
        self.assertEqual(len(wire.split(":")), 4 + 4 * 3)
        restored = _witness_decode_learning(
            wire, sources, root=self.root, root_uid=self.owner,
            root_gid=self.gid, engine_uid=self.engine, engine_gid=self.gid)
        self.assertEqual(restored, captured)
        self.assertEqual(_reattest(restored, lambda: True), ())
        with self.assertRaises(PostDropRefused):
            _witness_read(wire)
        with self.assertRaises(PostDropRefused):
            _witness_line(captured)
        # The root production helper additionally takes only ROOT + known
        # nobody identity; no alternate path accepted by the public CLI.
        with patch("auto_detect_post_drop.ROOT", self.root), \
             patch("auto_detect_post_drop._parent"), \
             patch("auto_detect_post_drop.pwd.getpwnam") as nobody:
            nobody.return_value.pw_uid = self.engine
            nobody.return_value.pw_gid = self.gid
            native = _witness_read_learning(wire, sources)
            self.assertEqual(native.identities, captured.identities)
            self.assertEqual(native.learning_names, names)

    def test_tz6v4_fd9_witness_refuses_cross_profile_or_partial_evidence(self):
        generation = "a" * 32
        names = (f"learning-{generation}-3.txt",
                 f"learning-{generation}-4.txt")
        sources = ((3, "youtube", str(self.root / names[0])),
                   (4, "user", str(self.root / names[1])))
        for name in names:
            p = self.root / name
            p.write_bytes(b"")
            p.chmod(0o660)
        captured = _capture(
            self.root, root_uid=self.owner, root_gid=self.gid,
            engine_uid=self.engine, engine_gid=self.gid, learning_names=names)
        wire = _witness_line_learning(captured, sources)
        wrong_sources = (
            ("same-path-other-hostlist", ((3, "user", str(self.root / names[0])),
                                          (4, "user", str(self.root / names[1])))),
            ("wrong-owner", ((3, "youtube", str(self.root / names[0])),
                             (5, "user", str(self.root / names[1])))),
            ("wrong-path", ((3, "youtube", str(self.root / names[0])),
                            (4, "user", str(self.root / "inbox.txt")))),
            ("wrong-generation", ((3, "youtube",
                                   str(self.root / ("learning-" + "b"*32 + "-3.txt"))),
                                  (4, "user",
                                   str(self.root / ("learning-" + "b"*32 + "-4.txt"))))),
            ("reordered", tuple(reversed(sources))),
            ("one-missing", sources[:1]),
        )
        for kind, invalid in wrong_sources:
            with self.subTest(kind=kind), self.assertRaises(PostDropRefused):
                _witness_decode_learning(
                    wire, invalid, root=self.root, root_uid=self.owner,
                    root_gid=self.gid, engine_uid=self.engine,
                    engine_gid=self.gid)
        for kind, corrupted in (
            ("extra inode", wire + ":1:1:1"),
            ("shortened", wire.rsplit(":", 1)[0]),
            ("bad generation", wire.replace(generation, "b"*32, 1)),
            ("bad count", wire.replace(":2:", ":1:", 1)),
            ("no count", wire.replace(":2:", ":0:", 1)),
            ("leading zero", wire.replace(":2:", ":02:", 1)),
            ("negative", wire.replace(":2:", ":2:-", 1)),
            ("too long", wire + "0" * 17000),
            ("foreign old format", "p2k8i:" + ":".join(
                str(v) for identity in captured.identities[:2] for v in identity)),
        ):
            with self.subTest(kind=kind), self.assertRaises(PostDropRefused):
                _witness_decode_learning(
                    corrupted, sources, root=self.root, root_uid=self.owner,
                    root_gid=self.gid, engine_uid=self.engine,
                    engine_gid=self.gid)
        # The exact pre-drop bytes have no side effect: corrupted wire
        # cannot mutate or remove any of the four native files.
        self.assertTrue(all((self.root / n).exists()
                            for n in ("inbox.txt", "debug.log", *names)))
        self.assertTrue(all((self.root / n).read_bytes() == b""
                            for n in ("inbox.txt", "debug.log", *names)))
        # A valid envelope cannot pass its protected inode to a new file.
        restored = _witness_decode_learning(
            wire, sources, root=self.root, root_uid=self.owner,
            root_gid=self.gid, engine_uid=self.engine, engine_gid=self.gid)
        replacement = self.root / "replacement"
        replacement.write_bytes(b"")
        replacement.chmod(0o660)
        replacement.replace(self.root / names[1])
        with self.assertRaisesRegex(PostDropRefused, "original_producer_inode_drift"):
            _reattest(restored, lambda: True)

    def learning_files(self):
        names = ("learning-" + "a" * 32 + "-3.txt",
                 "learning-" + "a" * 32 + "-4.txt")
        sources = (
            (3, "youtube", str(self.root / names[0])),
            (4, "user", str(self.root / names[1])),
        )
        cursors = {}
        for number, hostlist, filename in sources:
            p = Path(filename)
            p.write_bytes(b"")
            p.chmod(0o660)
            physical = p.stat()
            cursors[filename] = LearningCursor(
                "a" * 32, number, hostlist, filename,
                physical.st_dev, physical.st_ino, 0,
                hashlib.sha256(b"").hexdigest())
        return DurableInbox(self.root, owner_uid=self.owner,
                            writer_gid=self.gid), sources, cursors


    def test_learning_pretraffic_fd9_seed_to_physical_append(self):
        queue, sources, _ = self.learning_files()
        names = tuple(Path(path).name for _, _, path in sources)
        captured = _capture(
            self.root, root_uid=self.owner, root_gid=self.gid,
            engine_uid=self.engine, engine_gid=self.gid,
            learning_names=names)
        wire = _witness_line_learning(captured, sources)
        def seeded(*, source_rows=sources, wire_data=wire, attest=lambda: True):
            return preview_learning_pretraffic_cursors_locked(
                queue, wire_data, source_rows, root_gid=self.gid,
                engine_uid=self.engine, attest=attest)
        with self.assertRaisesRegex(
                OriginalSourceRefused, "learning_pretraffic_original_fd9_queue_required"):
            seeded()
        with queue.exclusive():
            start = seeded()
            self.assertEqual(set(start), {path for _, _, path in sources})
            self.assertEqual([v.native_number for v in start.values()], [3, 4])
            self.assertEqual([v.hostlist for v in start.values()],
                             ["youtube", "user"])
            self.assertEqual([v.offset for v in start.values()], [0, 0])
            self.assertTrue(all(v.prefix_sha256 ==
                                hashlib.sha256(b"").hexdigest()
                                for v in start.values()))
            first, second = (Path(row[2]) for row in sources)
            first.write_bytes(b"video.example.co.uk\n")
            second.write_bytes(b"cdn.example.com\n")
            captured_window = preview_original_learning_windows_locked(
                queue, sources, start, attest=lambda: True)
            self.assertEqual(captured_window[str(first)].rows,
                             b"video.example.co.uk\n")
            self.assertEqual(captured_window[str(second)].rows,
                             b"cdn.example.com\n")
            # A second attempt to mint new zero cursors AFTER launch
            # cannot forget already-appended bytes.
            with self.assertRaises(OriginalSourceRefused):
                seeded()
            self.assertEqual(first.read_bytes(), b"video.example.co.uk\n")

    def test_learning_pretraffic_rejects_foreign_map_inode_and_raw(self):
        queue, sources, _ = self.learning_files()
        names = tuple(Path(path).name for _, _, path in sources)
        captured = _capture(
            self.root, root_uid=self.owner, root_gid=self.gid,
            engine_uid=self.engine, engine_gid=self.gid,
            learning_names=names)
        wire = _witness_line_learning(captured, sources)
        def seeded(source_rows=sources, wire_data=wire, attest=lambda: True):
            return preview_learning_pretraffic_cursors_locked(
                queue, wire_data, source_rows, root_gid=self.gid,
                engine_uid=self.engine, attest=attest)
        with queue.exclusive():
            swapped = ((3, "user", sources[0][2]),
                       (4, "youtube", sources[1][2]))
            with self.assertRaises(OriginalSourceRefused):
                seeded(swapped)
            with self.assertRaises(OriginalSourceRefused):
                seeded(wire_data=wire.rsplit(":", 1)[0])
            with self.assertRaises(OriginalSourceRefused):
                seeded(attest=lambda: False)
            # Stale native file swap must refuse without resetting it.
            source = Path(sources[1][2])
            replacement = self.root / "replacement"
            replacement.write_bytes(b"")
            replacement.chmod(0o660)
            replacement.replace(source)
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "learning_pretraffic_inode_not_empty_or_same"):
                seeded()
            self.assertTrue(source.exists())
            self.assertEqual(source.read_bytes(), b"")

    def test_learning_pretraffic_refuses_concurrent_native_append(self):
        queue, sources, _ = self.learning_files()
        names = tuple(Path(path).name for _, _, path in sources)
        captured = _capture(
            self.root, root_uid=self.owner, root_gid=self.gid,
            engine_uid=self.engine, engine_gid=self.gid,
            learning_names=names)
        wire = _witness_line_learning(captured, sources)
        from auto_detect_debug_window import _read_exact
        calls = [0]
        first = Path(sources[0][2])
        def raced(path, **kw):
            item = _read_exact(path, **kw)
            calls[0] += 1
            if path == first and calls[0] == 3:
                with first.open("ab") as out:
                    out.write(b"appended.example.com\n")
            return item
        with queue.exclusive():
            with patch("auto_detect_debug_window._read_exact",
                       side_effect=raced):
                with self.assertRaises(OriginalSourceRefused):
                    preview_learning_pretraffic_cursors_locked(
                        queue, wire, sources, root_gid=self.gid,
                        engine_uid=self.engine, attest=lambda: True)
            self.assertEqual(first.read_bytes(), b"appended.example.com\n")
            self.assertTrue(all(Path(path).exists()
                                for _, _, path in sources))

    def test_learning_physical_native_inboxes_are_read_under_original_queue(self):
        queue, sources, cursors = self.learning_files()
        with self.assertRaisesRegex(
                OriginalSourceRefused, "original_learning_queue_and_epoch_required"):
            preview_original_learning_windows_locked(
                queue, sources, cursors, attest=lambda: True)
        with queue.exclusive():
            empty = preview_original_learning_windows_locked(
                queue, sources, cursors, attest=lambda: True)
            self.assertTrue(all(v.rows == b"" for v in empty.values()))
            self.assertEqual({p: v.after for p, v in empty.items()}, cursors)

            first, second = (Path(s[2]) for s in sources)
            first.write_bytes(b"video.example.com\n")
            second.write_bytes(b"cdn.example.net\n")
            changed = preview_original_learning_windows_locked(
                queue, sources, cursors, attest=lambda: True)
            self.assertEqual(changed[str(first)].rows, b"video.example.com\n")
            self.assertEqual(changed[str(second)].rows, b"cdn.example.net\n")
            next_cursor = {p: w.after for p, w in changed.items()}
            self.assertEqual(changed[str(first)].after.offset, first.stat().st_size)
            self.assertEqual(
                changed[str(first)].after.prefix_sha256,
                hashlib.sha256(first.read_bytes()).hexdigest())
            again = preview_original_learning_windows_locked(
                queue, sources, next_cursor, attest=lambda: True)
            self.assertEqual([w.rows for w in again.values()], [b"", b""])

            with first.open("ab") as out:
                out.write(b"later.example.com\n")
            fresh = preview_original_learning_windows_locked(
                queue, sources, next_cursor, attest=lambda: True)
            self.assertEqual(fresh[str(first)].rows, b"later.example.com\n")
            self.assertEqual(fresh[str(second)].rows, b"")
            self.assertEqual(first.read_bytes(),
                             b"video.example.com\nlater.example.com\n")
            # A same-inode overwrite after the persisted cursor is fatal.
            first.write_bytes(b"forged.example.com\nlater.example.com\n")
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "native_learning_content_or_prefix_changed"):
                preview_original_learning_windows_locked(
                    queue, sources, next_cursor, attest=lambda: True)
            self.assertTrue(first.exists())  # No implicit source cleanup.

    def test_learning_physical_partial_and_forged_cursor_rejected(self):
        queue, sources, cursors = self.learning_files()
        first, second = (Path(s[2]) for s in sources)
        first.write_bytes(b"video.example.com\n")
        second.write_bytes(b"cdn.example.net")  # Native writer not finished.
        with queue.exclusive():
            with self.assertRaises(OriginalSourceRefused):
                preview_original_learning_windows_locked(
                    queue, sources, cursors, attest=lambda: True)
            self.assertEqual(second.read_bytes(), b"cdn.example.net")
            second.write_bytes(b"cdn.example.net\n")
            damaged = dict(cursors)
            damaged[str(first)] = replace(
                cursors[str(first)], generation="b" * 32)
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "unqualified_learning_sealed_cursor"):
                preview_original_learning_windows_locked(
                    queue, sources, damaged, attest=lambda: True)
            mismatched = (
                (3, "user", str(first)), (4, "youtube", str(second)))
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "unqualified_learning_sealed_cursor"):
                preview_original_learning_windows_locked(
                    queue, mismatched, cursors, attest=lambda: True)
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "unqualified_learning_current_owner"):
                preview_original_learning_windows_locked(
                    queue, sources, cursors, attest=lambda: False)

    def test_learning_physical_inode_swap_and_foreign_generation_refused(self):
        queue, sources, cursors = self.learning_files()
        first, second = (Path(s[2]) for s in sources)
        with queue.exclusive():
            outsider = self.root / ("learning-" + "b" * 32 + "-5.txt")
            outsider.write_bytes(b"")
            outsider.chmod(0o660)
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "foreign_learning_producer_entry"):
                preview_original_learning_windows_locked(
                    queue, sources, cursors, attest=lambda: True)
            outsider.unlink()
            replacement = self.root / "replacement"
            replacement.write_bytes(b"")
            replacement.chmod(0o660)
            replacement.replace(second)
            with self.assertRaisesRegex(
                    OriginalSourceRefused, "native_learning_inode_or_cursor_drift"):
                preview_original_learning_windows_locked(
                    queue, sources, cursors, attest=lambda: True)
            self.assertEqual(first.read_bytes(), b"")
            self.assertEqual(second.read_bytes(), b"")

    def test_learning_physical_racing_native_append_is_retained(self):
        queue, sources, cursors = self.learning_files()
        first = Path(sources[0][2])
        first.write_bytes(b"video.example.com\n")
        original_read = os.read
        raced = [False]
        def concurrent_append(fd, length):
            data = original_read(fd, length)
            if not raced[0]:
                raced[0] = True
                with first.open("ab") as out:
                    out.write(b"later.example.com\n")
            return data
        with queue.exclusive():
            with patch("auto_detect_original_v2_source.os.read",
                       side_effect=concurrent_append):
                with self.assertRaisesRegex(
                        OriginalSourceRefused, "native_learning_content_or_prefix_changed"):
                    preview_original_learning_windows_locked(
                        queue, sources, cursors, attest=lambda: True)
            # No cleanup and no fabricated cursor: both lines remain.
            self.assertEqual(first.read_bytes(),
                             b"video.example.com\nlater.example.com\n")
            accepted = preview_original_learning_windows_locked(
                queue, sources, cursors, attest=lambda: True)
            self.assertEqual(accepted[str(first)].rows, first.read_bytes())

    def test_existing_protected_files_before_and_after_same_owner(self):
        stamp = self.capture()
        raw = (self.root / 'inbox.txt').lstat()
        done = _reattest(stamp, lambda: True)
        self.assertEqual(done, ())
        self.assertEqual(((self.root / 'inbox.txt').stat().st_dev,
                          (self.root / 'inbox.txt').stat().st_ino),
                         (raw.st_dev, raw.st_ino))
        self.assertEqual((self.root / 'inbox.txt').stat().st_size, 0)

    def test_changed_debug_inode_refuses_before_first_chown(self):
        stamp = self.capture()
        old = self.root / 'debug.log'
        replacement = self.root / 'replacement'
        replacement.write_bytes(b'')
        replacement.chmod(0o660)
        # The ORIGINAL inode still exists while the foreign inode is created:
        # atomically swap afterwards so inode reuse cannot fake no change.
        replacement.replace(old)
        with patch('auto_detect_post_drop.os.fchown') as change:
            with self.assertRaisesRegex(PostDropRefused, "original_producer_inode_drift"):
                _reattest(stamp, lambda: True)
            change.assert_not_called()
        self.assertEqual((self.root / 'inbox.txt').read_bytes(), b'')

    def test_symlink_and_foreign_inode_refuse(self):
        stamp = self.capture()
        path = self.root / 'inbox.txt'
        path.unlink()
        path.symlink_to(self.root / 'debug.log')
        with self.assertRaises(PostDropRefused):
            _reattest(stamp, lambda: True)

    def test_bad_group_or_mode_refuses_not_repaired(self):
        stamp = self.capture()
        p = self.root / 'debug.log'
        p.chmod(0o666)
        with patch('auto_detect_post_drop.os.fchown') as change:
            with self.assertRaisesRegex(PostDropRefused, "original_producer_inode_drift"):
                _reattest(stamp, lambda: True)
            change.assert_not_called()
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o666)

    def test_changed_process_denied_before_any_chown(self):
        stamp = self.capture()
        with patch('auto_detect_post_drop.os.fchown') as change:
            with self.assertRaisesRegex(PostDropRefused, "original_engine_owner_changed"):
                _reattest(stamp, lambda: False)
            change.assert_not_called()

    def test_process_changed_during_final_attestation_refuses(self):
        stamp = self.capture()
        calls = [True, True, True, False]
        with self.assertRaisesRegex(PostDropRefused, "original_engine_owner_changed"):
            _reattest(stamp, lambda: calls.pop(0))

    def test_untrusted_lock_and_foreign_extra_entry_refuse(self):
        lock = self.root / 'worker.lock'
        lock.write_bytes(b'')
        lock.chmod(0o666)
        with self.assertRaisesRegex(PostDropRefused, "unsafe_original_producer_lock"):
            self.capture()
        lock.unlink()
        (self.root / 'foreign').write_bytes(b'')
        with self.assertRaisesRegex(PostDropRefused, "unsafe_original_producer_layout"):
            self.capture()

    def test_pretraffic_rejects_existing_raw_without_truncation(self):
        raw = self.root / 'inbox.txt'
        raw.write_bytes(b'video.example.com\n')
        with self.assertRaisesRegex(PostDropRefused, 'nonempty_or_changed_original_pretraffic_inode'):
            self.capture()
        self.assertEqual(raw.read_bytes(), b'video.example.com\n')

    def test_pretraffic_rejects_existing_debug_without_truncation(self):
        debug = self.root / 'debug.log'
        debug.write_bytes(b'old-generation event\n')
        with self.assertRaisesRegex(PostDropRefused, 'nonempty_or_changed_original_pretraffic_inode'):
            self.capture()
        self.assertEqual(debug.read_bytes(), b'old-generation event\n')

    def test_pretraffic_rejects_unacknowledged_original_pending(self):
        old = self.root / 'pending' / ('f' * 32 + '-' + 'e' * 32 + '.txt')
        old.write_bytes(b'blocked.example.com\n')
        old.chmod(0o660)
        with self.assertRaisesRegex(PostDropRefused, 'unprocessed_original_pending_prelaunch'):
            self.capture()
        self.assertEqual(old.read_bytes(), b'blocked.example.com\n')

    def test_pretraffic_rejects_foreign_pending_without_deletion(self):
        bad = self.root / 'pending' / 'untrusted.tmp'
        bad.write_bytes(b'unknown\n')
        with self.assertRaisesRegex(PostDropRefused, 'original_pretraffic_queue_or_inode_unavailable'):
            self.capture()
        self.assertEqual(bad.read_bytes(), b'unknown\n')

    def test_original_queue_new_lock_is_private_and_group_exact(self):
        stamp = self.capture()
        path = self.root / 'worker.lock'
        lock = path.lstat()
        self.assertEqual(lock.st_uid, self.owner)
        self.assertEqual(lock.st_gid, (self.root / 'pending').lstat().st_gid)
        self.assertEqual(stat.S_IMODE(lock.st_mode), 0o600)
        self.assertEqual(self.capture().identities, stamp.identities)
        self.assertEqual(path.lstat().st_ino, lock.st_ino)

    def test_pretraffic_respects_original_queue_busy_without_second_owner(self):
        witness = self.capture()
        original_lock = self.root / 'worker.lock'
        self.assertTrue(original_lock.is_file())
        fd = os.open(original_lock, os.O_RDWR | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(PostDropRefused, 'original_pretraffic_queue_or_inode_unavailable'):
                self.capture()
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(self.capture().identities, witness.identities)

    def test_running_learning_fresh_inherited_producer_only(self):
        from auto_detect_storage import prepare_inherited_learning_inboxes, StorageRefused
        names = tuple(f"learning-{'a'*32}-{n}.txt" for n in (3,4))
        queue = DurableInbox(self.root, owner_uid=self.owner, writer_gid=self.gid)
        with queue.exclusive():
            base = {name:(self.root/name).lstat() for name in ("pending","worker.lock","inbox.txt","debug.log")}
            # Missing base data is never provisioned by this private path.
            (self.root/"debug.log").rename(self.root.parent/"saved-debug")
            with self.assertRaises((StorageRefused,OSError)):
                prepare_inherited_learning_inboxes(queue,names)
            self.assertFalse((self.root/"debug.log").exists())
            (self.root.parent/"saved-debug").rename(self.root/"debug.log")
            base = {name:(self.root/name).lstat() for name in base}
            prepare_inherited_learning_inboxes(queue,names)
            for name, old in base.items():
                now = (self.root/name).lstat()
                self.assertEqual((now.st_dev,now.st_ino,now.st_mtime_ns,now.st_ctime_ns),
                                 (old.st_dev,old.st_ino,old.st_mtime_ns,old.st_ctime_ns))
            proof = _capture(self.root,root_uid=self.owner,root_gid=self.gid,
                engine_uid=self.engine,engine_gid=self.gid,learning_names=names,queue_fd=queue.locked_fd)
            self.assertEqual(len(proof.identities),4)
            with self.assertRaises(StorageRefused):
                prepare_inherited_learning_inboxes(queue,names)
            self.assertEqual(queue.segments(),[])

    def test_running_learning_partial_prepare_not_replayable(self):
        import auto_detect_storage as storage
        names = tuple(f"learning-{'a'*32}-{n}.txt" for n in (3,4))
        queue = DurableInbox(self.root, owner_uid=self.owner, writer_gid=self.gid)
        with queue.exclusive():
            prior = tuple((self.root/name).lstat().st_ino
                                                     for name in ("inbox.txt","debug.log","worker.lock"))
            entry = storage._entry
            def fail_second(root,name,**kw):
                if name == names[1]:
                    raise OSError("fixture lost second inode creation")
                return entry(root,name,**kw)
            with patch.object(storage,"_entry",side_effect=fail_second):
                with self.assertRaises(OSError):
                    storage.prepare_inherited_learning_inboxes(queue,names)
            self.assertTrue((self.root/names[0]).exists())
            self.assertFalse((self.root/names[1]).exists())
            with self.assertRaises(storage.StorageRefused):
                storage.prepare_inherited_learning_inboxes(queue,names)
            self.assertEqual(tuple((self.root/name).lstat().st_ino
                                   for name in ("inbox.txt","debug.log","worker.lock")),prior)

    def test_bound_learning_capture_borrows_exact_original_queue(self):
        name = "learning-" + "a" * 32 + "-3.txt"
        path = self.root / name
        path.write_bytes(b"")
        path.chmod(0o660)
        def capture(fd=None):
            return _capture(self.root, root_uid=self.owner, root_gid=self.gid,
                engine_uid=self.engine, engine_gid=self.gid,
                learning_names=(name,), queue_fd=fd)
        queue = DurableInbox(self.root, owner_uid=self.owner, writer_gid=self.gid)
        baseline = capture()
        with queue.exclusive(existing_only=True):
            fd = queue.locked_fd
            self.assertEqual(capture(fd), baseline)
            duplicate = os.dup(fd)
            try:
                self.assertEqual(capture(duplicate), baseline)
            finally:
                os.close(duplicate)
            foreign = os.open(queue.lock, os.O_RDWR | os.O_NOFOLLOW)
            try:
                with self.assertRaises(PostDropRefused):
                    capture(foreign)
                # Neither rejected descriptor nor borrowed-child exit releases
                # the original owner's actual flock.
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(foreign, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(foreign)
            with self.assertRaises(PostDropRefused):
                capture()  # a second acquisition is forbidden
            path.write_bytes(b"unexpected.example\n")
            with self.assertRaises(PostDropRefused):
                capture(fd)
            self.assertEqual(path.read_bytes(), b"unexpected.example\n")
            path.write_bytes(b"")
            self.assertEqual(capture(fd), baseline)
        unlocked = os.open(queue.lock, os.O_RDWR | os.O_NOFOLLOW)
        try:
            with self.assertRaises(PostDropRefused):
                capture(unlocked)
        finally:
            os.close(unlocked)
        self.assertEqual(capture(), baseline)

    def test_first_bound_learning_owner_scope_requires_original_queue(self):
        from auto_detect_post_drop import _learning_pretraffic_owner
        from shared_apply_seal import WORK
        generation, candidate = "a" * 32, "b" * 64
        record = {"phase": "activating", "detail": {"id": generation,
                    "candidate": candidate}, "manifest": {"schema": 2}}
        workspace = WORK / generation
        # Only native identity and the original root/WAL reads are isolated.
        # Real OFD acceptance/refusal is exercised by the preceding test.
        with (patch("auto_detect_post_drop.sys.platform", "freebsd"),
              patch("auto_detect_post_drop.os.geteuid", return_value=0),
              patch("voice_ipfw_adapter.require_lifecycle_lock"),
              patch("shared_apply_operation.SharedApplyOperation") as factory,
              patch("neutral_root_stage.verify_original_operation_pins") as verify):
            store = factory.return_value
            store.read.return_value = record
            self.assertEqual(_learning_pretraffic_owner(workspace, candidate, 3), (record, None))
            verify.assert_called_once_with(record=record, parent=WORK, owner_uid=0)
            for fd in (None, 4, 9, -1, True):
                with self.subTest(fd=fd), self.assertRaises(PostDropRefused):
                    _learning_pretraffic_owner(workspace, candidate, fd)
            with self.assertRaises(PostDropRefused):
                _learning_pretraffic_owner(workspace, "c" * 64, 3)
            with self.assertRaises(PostDropRefused):
                _learning_pretraffic_owner(WORK / ("c" * 32), candidate, 3)
            for wrong in ({**record, "phase": "prepared"},
                          {**record, "previous": {}},
                          {**record, "found": {}},
                          {**record, "manifest": {"schema": 1}}):
                store.read.return_value = wrong
                with self.assertRaises(PostDropRefused):
                    _learning_pretraffic_owner(workspace, candidate, 3)
            store.read.return_value = None
            self.assertIsNone(_learning_pretraffic_owner(workspace, candidate, None))
            with self.assertRaises(PostDropRefused):
                _learning_pretraffic_owner(workspace, candidate, 3)
            store.read.side_effect = [record, {**record, "phase": "activated"}]
            with self.assertRaises(PostDropRefused):
                _learning_pretraffic_owner(workspace, candidate, 3)

    def test_borrowed_successor_prepares_only_after_retired_base_checks(self):
        from auto_detect_post_drop import native_prepare_learning_producer
        from shared_apply_seal import WORK
        from voice_live_inspect import COMMON_ACTIVE
        from unittest.mock import MagicMock

        generation, previous, candidate = "a" * 32, "b" * 32, "c" * 64
        workspace = WORK / generation
        names = (f"learning-{generation}-3.txt",)
        sources = ((3, "youtube", str(self.root / names[0])),)
        record = {"phase": "activating", "manifest": {"schema": 2},
                  "detail": {"id": generation, "page": "strategies",
                             "base": candidate, "candidate": candidate,
                             "changed_fields": []},
                  "previous": {"id": previous, "candidate": candidate},
                  "previous_manifest": {"schema": 2}}
        ready = "d" * 64
        events = []
        queue = MagicMock()

        def check_owner(work, sha, fd, *, learning_names=(), preparing=False):
            self.assertEqual((work, sha, fd, learning_names),
                             (workspace, candidate, 3, names))
            events.append("retired" if preparing else "new")
            return record, ready

        def create(found):
            self.assertEqual(found, names)
            events.append("create")

        with (patch("auto_detect_post_drop._learning_release_sources",
                    return_value=(workspace, candidate, sources)) as source,
              patch("auto_detect_post_drop._qualified_learning_sources",
                    return_value=(generation, names)),
              patch("shared_apply_operation.SharedApplyOperation") as factory,
              patch("auto_detect_post_drop._learning_pretraffic_owner",
                    side_effect=check_owner) as owner,
              patch("auto_detect_post_drop._original_epoch_queue",
                    return_value=(queue, MagicMock())) as original,
              patch("auto_detect_storage.prepare_native_learning",
                    side_effect=create) as prepare):
            factory.return_value.read.return_value = record
            for fd in (None, 4, 9, True):
                with self.subTest(fd=fd), self.assertRaises(PostDropRefused):
                    native_prepare_learning_producer(COMMON_ACTIVE, queue_fd=fd)
            self.assertEqual(events, [])
            native_prepare_learning_producer(COMMON_ACTIVE, queue_fd=3)
            self.assertEqual(events, ["retired", "retired", "create", "new"])
            original.assert_not_called()
            self.assertEqual(prepare.call_count, 1)

            # A changed retirement receipt must refuse before any mutation.
            events.clear()
            prepare.reset_mock()
            owner.side_effect = [(record, ready), (record, "e" * 64)]
            with self.assertRaisesRegex(PostDropRefused, "preimage_changed"):
                native_prepare_learning_producer(COMMON_ACTIVE, queue_fd=3)
            prepare.assert_not_called()

            # The first bound generation already has its inboxes and may
            # reattest them, but must not create another set under FD4.
            events.clear()
            owner.side_effect = check_owner
            factory.return_value.read.return_value = {
                key: value for key, value in record.items()
                if key not in ("previous", "previous_manifest")}
            with self.assertRaisesRegex(PostDropRefused, "scope_required"):
                native_prepare_learning_producer(COMMON_ACTIVE, queue_fd=3)
            self.assertEqual(events, [])
            prepare.assert_not_called()
            original.assert_not_called()
            self.assertEqual(source.call_count, 8)

    def test_first_bound_learning_prepare_keeps_original_preconfig_route(self):
        from auto_detect_post_drop import native_prepare_learning_producer
        from shared_apply_seal import WORK
        from voice_live_inspect import COMMON_ACTIVE

        generation, candidate = "a" * 32, "b" * 64
        workspace = WORK / generation
        names = (f"learning-{generation}-3.txt",)
        sources = ((3, "youtube", str(self.root / names[0])),)
        first = {"phase": "activating", "manifest": {"schema": 2},
                 "detail": {"id": generation, "candidate": candidate}}
        with (patch("auto_detect_post_drop._learning_release_sources",
                    return_value=(workspace, candidate, sources)),
              patch("auto_detect_post_drop._qualified_learning_sources",
                    return_value=(generation, names)),
              patch("shared_apply_operation.SharedApplyOperation") as factory,
              patch("auto_detect_storage.prepare_native_learning") as prepare):
            factory.return_value.read.return_value = first
            native_prepare_learning_producer(COMMON_ACTIVE)
            prepare.assert_called_once_with(names)
            factory.return_value.read.return_value = {
                **first, "previous": {"id": "c" * 32, "candidate": candidate}}
            with self.assertRaisesRegex(PostDropRefused, "requires_inherited_queue"):
                native_prepare_learning_producer(COMMON_ACTIVE)
            self.assertEqual(prepare.call_count, 1)

    def test_linked_capture_prepares_before_original_zero_cut_only(self):
        from auto_detect_post_drop import native_capture_learning_before_launch
        from shared_apply_seal import WORK
        from voice_live_inspect import COMMON_ACTIVE
        from unittest.mock import MagicMock

        generation, candidate = "a" * 32, "b" * 64
        workspace = WORK / generation
        names = (f"learning-{generation}-3.txt",)
        sources = ((3, "youtube", str(self.root / names[0])),)
        record = {"phase": "activating", "manifest": {"schema": 2},
                  "detail": {"id": generation, "candidate": candidate},
                  "previous": {"id": "c" * 32, "candidate": candidate}}
        events = []

        def prepare(path, *, queue_fd=None):
            self.assertEqual((path, queue_fd), (COMMON_ACTIVE, 3))
            events.append("prepare")

        def owner(*args, **kwargs):
            events.append("owner")
            return record, "d" * 64

        def capture(*args, **kwargs):
            events.append("capture")
            return object()

        with (patch("auto_detect_post_drop._learning_release_sources",
                    return_value=(workspace, candidate, sources)),
              patch("auto_detect_post_drop._qualified_learning_sources",
                    return_value=(generation, names)),
              patch("shared_apply_operation.SharedApplyOperation") as factory,
              patch("auto_detect_post_drop.native_prepare_learning_producer",
                    side_effect=prepare) as preparer,
              patch("auto_detect_post_drop._learning_pretraffic_owner",
                    side_effect=owner),
              patch("auto_detect_post_drop._parent"),
              patch("auto_detect_post_drop.pwd.getpwnam",
                    return_value=MagicMock(pw_uid=1, pw_gid=2)),
              patch("auto_detect_post_drop._capture", side_effect=capture),
              patch("auto_detect_post_drop._witness_line_learning", return_value="wire")):
            factory.return_value.read.return_value = record
            self.assertEqual(native_capture_learning_before_launch(
                COMMON_ACTIVE, queue_fd=3), "wire")
            self.assertEqual(events, ["prepare", "owner", "capture", "owner"])
            preparer.assert_called_once_with(COMMON_ACTIVE, queue_fd=3)
            events.clear()
            factory.return_value.read.return_value = {
                key: value for key, value in record.items() if key != "previous"}
            self.assertEqual(native_capture_learning_before_launch(
                COMMON_ACTIVE, queue_fd=3), "wire")
            self.assertEqual(events, ["owner", "capture", "owner"])
            self.assertEqual(preparer.call_count, 1)

    def test_bound_learning_start_requires_retired_owner_under_same_queue(self):
        from auto_detect_post_drop import _learning_pretraffic_owner
        from shared_apply_seal import WORK
        from unittest.mock import MagicMock

        generation, previous, candidate = "a" * 32, "b" * 32, "c" * 64
        ready = "d" * 64
        record = {"phase": "activating", "detail": {"id": generation,
                    "page": "strategies", "base": candidate, "candidate": candidate,
                    "changed_fields": []}, "manifest": {"schema": 2},
                  "previous": {"id": previous, "candidate": candidate},
                  "previous_manifest": {"schema": 2}}
        names = (f"learning-{generation}-3.txt",)
        workspace = WORK / generation
        queue = MagicMock()
        receipts = MagicMock()
        driver = "neutral_schema3_quiescent_preimage."
        with (patch("auto_detect_post_drop.sys.platform", "freebsd"),
              patch("auto_detect_post_drop.os.geteuid", return_value=0),
              patch("voice_ipfw_adapter.require_lifecycle_lock"),
              patch("shared_apply_operation.SharedApplyOperation") as factory,
              patch("neutral_root_stage.verify_original_operation_pins"),
              patch("auto_detect_origin_map.verify_learning_start_successor") as verify_release,
              patch("auto_detect_post_drop._original_epoch_queue",
                    return_value=(queue, receipts)) as original_queue,
              patch(driver + "_retired_ready_digest", return_value=ready) as read_ready,
              patch(driver + "_verify_retired_history") as verify_history):
            store = factory.return_value
            store.read.return_value = record

            def observe(fd=3):
                return _learning_pretraffic_owner(workspace, candidate, fd, learning_names=names)

            self.assertEqual(observe(), (record, ready))
            verify_release.assert_called_once_with(WORK / previous, workspace, candidate)
            queue.inherited_exclusive.assert_called_once_with(3)
            queue.exclusive.assert_not_called()
            original_queue.assert_called_once_with(names)
            verify_history.assert_called_once_with(record, queue, receipts, ready)
            self.assertEqual([call.args[1] for call in read_ready.call_args_list], [previous, previous])
            with patch(driver + "_verify_idle_producer") as idle:
                original_queue.reset_mock()
                self.assertEqual(
                    _learning_pretraffic_owner(workspace, candidate, 3,
                        learning_names=names, preparing=True), (record, ready))
                original_queue.assert_called_once_with(())
                idle.assert_called_once_with(queue, receipts)
            for wrong in ({**record, "phase": "prepared"},
                          {**record, "previous_manifest": {"schema": 1}},
                          {**record, "previous": {"id": generation, "candidate": candidate}},
                          {**record, "detail": {**record["detail"], "base": "f" * 64}},
                          {**record, "detail": {**record["detail"], "changed_fields": ["general.enabled"]}}):
                with self.subTest(wrong=wrong):
                    store.read.return_value = wrong
                    with self.assertRaises(PostDropRefused):
                        observe()
            store.read.return_value = record
            with self.assertRaises(PostDropRefused):
                observe(None)
            verify_release.side_effect = ValueError("changed release")
            with self.assertRaises(PostDropRefused):
                observe()
            verify_release.side_effect = None
            verify_history.side_effect = ValueError("invalid terminal ACK")
            with self.assertRaises(PostDropRefused):
                observe()
            verify_history.side_effect = None
            read_ready.side_effect = [ready, "e" * 64]
            with self.assertRaises(PostDropRefused):
                observe()
            store._persist_record.assert_not_called()

    def test_auto_remove_recovery_pretraffic_historical_pins(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        import shared_apply_operation as op
        import auto_detect_post_drop as post
        from shared_apply_seal import WORK
        from voice_live_inspect import COMMON_ACTIVE
        generation, previous, trial = "a"*32, "b"*32, "c"*32
        candidate, ready, trial_ready = "d"*64, "e"*64, "f"*64
        detail=lambda ident: {"id":ident,"page":"strategies","base":candidate,
            "candidate":candidate,"changed_fields":[]}
        pin=lambda ident: {"schema":2,"generation":ident,"root_sha256":"1"*64,
            "seal_sha256":"2"*64,"candidate_sha256":candidate}
        empty=hashlib.sha256(b"").hexdigest()
        idle=((1,2,0,empty),(1,3,0,empty))
        marker={"schema":1,"operation_id":trial,"previous_id":previous,
            "candidate_sha256":candidate,"resource_scope_sha256":"3"*64,
            "previous_tree_sha256":"4"*64,"trial_tree_sha256":"5"*64,
            "restored_tree_sha256":"6"*64,
            "managed_postimages":[["managed/hostlist-youtube.txt","7"*64,"8"*64],
                ["managed/hostlist-user.txt","9"*64,"0"*64]],
            "previous_ready_sha256":ready,"trial_ready_sha256":trial_ready,
            "idle_producer":[list(row) for row in idle]}
        history={"schema":1,"phase":op.AUTO_REMOVE_TREE_RESTORED,
            "detail":detail(trial),"previous":detail(previous),"manifest":pin(trial),
            "previous_manifest":pin(previous),"auto_remove_restore":marker}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,
            "detail":detail(generation),"previous":history["previous"],
            "manifest":pin(generation),"previous_manifest":history["previous_manifest"],
            "auto_remove_recovery":{"schema":1,"restored_record":history,
                "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                "candidate_seal_sha256":"2"*64,
                "activation":{"wan":"em0","kernel":"native-managed-kernel-empty"}}}
        names=(f"learning-{generation}-3.txt",)
        proof=SimpleNamespace(generation=trial,operation_id=trial,
            owner_candidate_sha256=candidate)
        archive=Path("/fixture-retired-trial")
        found=b"learned.example\n"
        found_sha=hashlib.sha256(found).hexdigest()
        tip={"cycle":0,"root":WORK/trial/"cursor-chain-v2","sequence":1,
            "slot":None,"intent":None,"previous_ack_sha256":"a"*64,
            "acked_plans":[{"writes":{"auto":{"after":found_sha}}}]}
        driver="neutral_schema3_quiescent_preimage."
        for fault in ("prepare","capture","old-ready","trial-ready","trial-history",
                      "idle","inode","backup","found","resource-race","ack","wal"):
            with self.subTest(fault=fault), ExitStack() as stack:
                def mock(name, **kwargs):
                    return stack.enter_context(patch(name,**kwargs))
                mock("voice_ipfw_adapter.require_lifecycle_lock")
                store=mock("shared_apply_operation.SharedApplyOperation").return_value
                store.read.return_value=record if fault!="wal" else history
                mock("neutral_root_stage.verify_original_operation_pins")
                resource=mock("shared_apply_operation._attest_auto_remove_returned_history",
                    side_effect=([{"inode":1},{"inode":2}] if fault=="resource-race" else None),
                    return_value={"inode":1})
                layout=mock("shared_apply_seal._attest_retired_remove_restore_layout",
                    return_value="pristine" if fault=="backup" else "installed")
                mock("shared_apply_seal._retired_remove_restore_paths",
                    return_value=(None,None,None,None,None,archive))
                project=mock("shared_apply_seal._project_learning_tree",
                    return_value=(marker["trial_tree_sha256"],None,None))
                queue, receipts=MagicMock(),MagicMock()
                queue.segments.return_value=[]
                original_queue=mock("auto_detect_post_drop._original_epoch_queue",
                    return_value=(queue,receipts))
                writer=mock("auto_detect_destination_commit.DestinationCommit").return_value
                writer.targets={"auto":Path("/fixture-found")}
                mock("auto_detect_destination_commit._target",
                    return_value=(b"foreign" if fault=="found" else found,object()))
                mock("auto_detect_destination_commit._file_identity",return_value=(1,2))
                old_check=mock(driver+"_verify_retired_history")
                trial_check=mock("auto_detect_learning_gc.qualified_completed_learning",
                    side_effect=ValueError("archive drift") if fault=="trial-history" else None)
                mock("auto_detect_learning_gc._proof",return_value=proof)
                mock(driver+"_retired_ready_digest",side_effect=lambda _,ident,uid:
                    "0"*64 if (ident==previous and fault=="old-ready") or
                    (ident==trial and fault=="trial-ready") else (ready if ident==previous else trial_ready))
                idle_check=mock(driver+"_verify_idle_producer",
                    return_value=() if fault=="idle" else idle)
                inode_check=mock(driver+"_verify_prior_idle_inode_identity",
                    side_effect=ValueError("inode drift") if fault=="inode" else None)
                chain=mock("auto_detect_cursor_chain.CursorChain").return_value
                chain.learning_tip.return_value={**tip,"slot":"foreign"} if fault=="ack" else tip
                preparing=fault not in ("capture","inode")
                def observe():
                    return post._auto_remove_recovery_pretraffic_history(
                        record,WORK/generation,3,names,preparing=preparing)
                if fault in ("prepare","capture"):
                    self.assertEqual(observe(),ready)
                    self.assertEqual(old_check.call_count,2)
                    old_check.assert_called_with(history,queue,receipts,ready)
                    self.assertEqual(trial_check.call_count,2)
                    trial_check.assert_called_with(receipts,queue,trial,
                        expected_candidate=candidate,expected_ready_sha256=trial_ready)
                    layout.assert_called_with(history,WORK/previous,WORK/trial,COMMON_ACTIVE,
                        owner=0,recovery_record=record)
                    project.assert_called_with(WORK/trial,archive,tip["acked_plans"],
                        owner=0,_retired_logical_active=COMMON_ACTIVE)
                    resource.assert_called_with(record,history)
                    original_queue.assert_called_once_with(() if preparing else names)
                    if preparing:
                        self.assertEqual(idle_check.call_count,2)
                        inode_check.assert_not_called()
                    else:
                        idle_check.assert_not_called()
                        self.assertEqual(inode_check.call_count,2)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        observe()
                queue.inherited_exclusive.assert_called_once_with(3)
                queue.exclusive.assert_not_called()
                writer.exclusive_targets.assert_called_once_with()
                store._persist_record.assert_not_called()

    def test_auto_remove_recovery_pretraffic_dispatch_is_private(self):
        from auto_detect_post_drop import _learning_pretraffic_owner
        from shared_apply_operation import AUTO_REMOVE_RECOVERY_ACTIVATING, AUTO_REMOVE_RECOVERY_PREPARED
        from shared_apply_seal import WORK
        generation, candidate = "a"*32, "b"*64
        record={"phase":AUTO_REMOVE_RECOVERY_ACTIVATING,"manifest":{"schema":2},
            "detail":{"id":generation,"candidate":candidate},"previous":{"id":"c"*32}}
        names=(f"learning-{generation}-3.txt",)
        with (patch("auto_detect_post_drop.sys.platform","freebsd"),
              patch("auto_detect_post_drop.os.geteuid",return_value=0),
              patch("voice_ipfw_adapter.require_lifecycle_lock"),
              patch("shared_apply_operation.SharedApplyOperation") as factory,
              patch("neutral_root_stage.verify_original_operation_pins"),
              patch("auto_detect_post_drop._auto_remove_recovery_pretraffic_history",
                    return_value="d"*64) as history):
            store=factory.return_value
            store.read.return_value=record
            for preparing in (True,False):
                self.assertEqual(_learning_pretraffic_owner(WORK/generation,candidate,3,
                    learning_names=names,preparing=preparing),(record,"d"*64))
                history.assert_called_with(record,WORK/generation,3,names,preparing=preparing)
            history.reset_mock()
            for phase in (AUTO_REMOVE_RECOVERY_PREPARED,"committed","restored"):
                store.read.return_value={**record,"phase":phase}
                with self.assertRaises(PostDropRefused):
                    _learning_pretraffic_owner(WORK/generation,candidate,3,learning_names=names)
            store.read.return_value=record
            for fd in (None,2,4,5,9):
                with self.assertRaises(PostDropRefused):
                    _learning_pretraffic_owner(WORK/generation,candidate,fd,learning_names=names)
            history.assert_not_called()
            history.side_effect=ValueError("invalid retired archive")
            with self.assertRaises(PostDropRefused):
                _learning_pretraffic_owner(WORK/generation,candidate,3,learning_names=names)
            store._persist_record.assert_not_called()

    def test_pretraffic_does_not_reject_native_append_after_start(self):
        # The original prelaunch witness stays valid after raw/debug append.
        # It is NOT permission to seed an epoch after traffic started.
        witness = self.capture()
        (self.root / 'inbox.txt').write_bytes(b'discovery.example.com\n')
        (self.root / 'debug.log').write_bytes(b'native adding event\n')
        self.assertEqual(_reattest(witness, lambda: True), ())
        with self.assertRaises(PostDropRefused):
            self.capture()

    def test_original_fd9_witness_token_and_malformed_refusal(self):
        # Pure envelope serialization; actual original root/FD9 identity is
        # covered by the exact real FreeBSD-native P2i packet scenario.
        line = _witness_line(self.capture())
        self.assertRegex(line, r"^p2k8i:(?:[0-9]+:){5}[0-9]+$")
        for bad in ("", "p2k8i:", "p2k8i:0:0:0:0:0:0",
                    "p2k8i:0:0:1:0:0:2", "p2k8i:0:0:1:0:0:1;touch /tmp/x",
                    "p2k8i:" + "9" * 90):
            with self.subTest(bad=bad[:30]):
                with self.assertRaisesRegex(PostDropRefused,
                                            "invalid_original_fd9_prelaunch_witness"):
                    _witness_read(bad)

    def test_original_fd9_cli_rejects_off_target(self):
        if sys.platform.startswith("freebsd"):
            self.skipTest("real original held FD9 is in disposable native P2i")
        self.assertEqual(original_fd9_command(["capture"]), 64)
        self.assertEqual(original_fd9_command(["restore", "x", "2", "/tmp/dvtws2"]), 64)
        self.assertEqual(original_fd9_command(["authorize", "/tmp/test"]), 64)

    def test_native_real_fd9_entry_refuses_on_non_freebsd(self):
        if sys.platform.startswith('freebsd'):
            self.skipTest("real native coverage is in the single P2i disposable VM")
        with self.assertRaisesRegex(PostDropRefused, "native_root_fd9_only"):
            native_capture_before_launch()


if __name__ == '__main__':
    unittest.main(verbosity=2)
