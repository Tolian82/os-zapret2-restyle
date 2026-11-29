#!/usr/bin/env python3
"""S13/S15: fail-closed tests for the exact P2c-backed semantic projection.

These are inert byte fixtures; actual owner/epoch/FD9 remains an independent
disposable OPNsense acceptance and never delegated to this unit test.
"""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/strategy_lab_semantic_witness.py"
spec = importlib.util.spec_from_file_location("s13_lab_semantic_witness", SOURCE)
if spec is None or spec.loader is None:
    raise RuntimeError("SEMANTIC_ORIGINAL_SOURCE_MISSING")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
OLD = "a" * 32
NEW = "b" * 32


def case(owner, tcp="443", quic="443", host="youtube", auto_extra=""):
    learning = (
        (4, host, f"/usr/local/etc/zapret2/learning-{owner}-4.txt"),
        (5, "user", f"/usr/local/etc/zapret2/learning-{owner}-5.txt"),
    )
    contents = ("\n".join((
        "--port=989",
        "--filter-tcp=" + tcp,
        "--new",
        "--filter-udp=" + quic,
        "--hostlist=some-hostlist.txt",
        "--hostlist-auto=" + learning[0][2],
        "--hostlist-auto-retrans-reset=0",
        "--new",
        "--filter-tcp=80",
        "--hostlist=another-hostlist.txt",
        "--hostlist-auto=" + learning[1][2],
        "--hostlist-auto-debug=/usr/local/etc/zapret2/debug.log",
        auto_extra,
    ))).replace("\n\n", "\n") + "\n"
    return contents.encode(), learning


class SemanticSource(unittest.TestCase):
    def test_only_authorized_inboxes_change(self):
        b, bm = case(OLD)
        a, am = case(NEW)
        old_norm, old_roles, old_count = m.canonical_learning_argv(b, bm)
        new_norm, new_roles, new_count = m.canonical_learning_argv(a, am)
        self.assertNotEqual(a, b)
        self.assertEqual(old_norm, new_norm)
        self.assertEqual(old_roles, new_roles)
        self.assertEqual(old_count, new_count)
        self.assertEqual(old_count, 2)

    def test_changed_normal_filter_never_hidden(self):
        b, bm = case(OLD)
        a, am = case(NEW, tcp="8443")
        self.assertNotEqual(m.canonical_learning_argv(b, bm)[0],
                            m.canonical_learning_argv(a, am)[0])

    def test_changed_quic_filter_never_hidden(self):
        b, bm = case(OLD)
        a, am = case(NEW, quic="853")
        self.assertNotEqual(m.canonical_learning_argv(b, bm)[0],
                            m.canonical_learning_argv(a, am)[0])

    def test_learning_source_hostlist_not_ignored(self):
        b, bm = case(OLD, host="youtube")
        a, am = case(NEW, host="other")
        self.assertNotEqual(m.canonical_learning_argv(b, bm)[1],
                            m.canonical_learning_argv(a, am)[1])

    def test_debug_path_not_ignored(self):
        b, bm = case(OLD)
        a, am = case(NEW)
        a = a.replace(b"--hostlist-auto-debug=/usr/local/etc/zapret2/debug.log",
                      b"--hostlist-auto-debug=/var/foreign/debug.log")
        self.assertNotEqual(m.canonical_learning_argv(b, bm)[0],
                            m.canonical_learning_argv(a, am)[0])

    def test_extra_auto_inbox_refused(self):
        raw, rows = case(OLD, auto_extra="--hostlist-auto=/tmp/unattributed.txt")
        with self.assertRaises(m.SemanticRefused):
            m.canonical_learning_argv(raw, rows)

    def test_extra_duplicate_auto_refused(self):
        raw, rows = case(OLD)
        raw += ("--hostlist-auto=" + rows[0][2] + "\n").encode()
        with self.assertRaises(m.SemanticRefused):
            m.canonical_learning_argv(raw, rows)

    def test_missing_attested_inbox_refused(self):
        raw, rows = case(OLD)
        raw = raw.replace(rows[0][2].encode(), b"/tmp/forged-inbox.txt")
        with self.assertRaises(m.SemanticRefused):
            m.canonical_learning_argv(raw, rows)

    def test_duplicate_native_number_refused(self):
        raw, rows = case(OLD)
        rows = (rows[0], (4, rows[1][1], rows[1][2]))
        with self.assertRaises(m.SemanticRefused):
            m.canonical_learning_argv(raw, rows)

    def test_duplicate_native_path_refused(self):
        raw, rows = case(OLD)
        rows = (rows[0], (5, rows[1][1], rows[0][2]))
        with self.assertRaises(m.SemanticRefused):
            m.canonical_learning_argv(raw, rows)

    def test_unattested_extra_roles_refused(self):
        raw, rows = case(OLD)
        rows = rows + ((6, "user", "/tmp/random-inbox.txt"),)
        with self.assertRaises(m.SemanticRefused):
            m.canonical_learning_argv(raw, rows)

    def test_invalid_encoding_refused(self):
        raw, rows = case(OLD)
        for bad in (raw[:-1], raw + b"\x00", raw.replace(b"\n", b"\r\n"),
                    raw + b"\xff\n"):
            with self.subTest(bad=bad[-8:]):
                with self.assertRaises(m.SemanticRefused):
                    m.canonical_learning_argv(bad, rows)

    def test_bad_role_and_type_refused(self):
        raw, rows = case(OLD)
        for bad in (((4, "YouTube Domains", rows[0][2]), rows[1]),
                    ((True, "youtube", rows[0][2]), rows[1]),
                    ((4, "youtube", "/tmp/x\ninjected"), rows[1]),
                    ((4, "youtube", rows[0][2]), (5, None, rows[1][2])),
                    ()):
            with self.subTest(bad=repr(bad)[:30]):
                with self.assertRaises(m.SemanticRefused):
                    m.canonical_learning_argv(raw, bad)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SemanticSource)
    outcome = unittest.TextTestRunner(verbosity=1).run(suite)
    if not outcome.wasSuccessful():
        sys.exit(1)
    print("S13_LAB_SEMANTIC_P2C_MASK_SOURCE=PASS")
