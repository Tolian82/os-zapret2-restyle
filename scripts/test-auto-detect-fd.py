#!/usr/bin/env python3
"""P2b FreeBSD native fstat parser and read-only FD lifecycle witness.

Portable cases are pure/injected. Native test is a disposable OPNsense guest
with a real kernel writer FD, NOT a production dvtws2 owner/map proof.
"""
from __future__ import annotations

import importlib.util
import os
import re
import select
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

MODULE = (Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/"
          "Zapret/backend/auto_detect_fd.py")
# Running this script standalone outside a repo is also useful for S0.
if not MODULE.is_file():
    MODULE = Path(__file__).with_name("auto_detect_fd.py")
spec = importlib.util.spec_from_file_location("p2b_fd", MODULE)
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)

STAMP = "Fri Nov 13 07:00:00 2026"
EXE = "/usr/local/bin/dvtws2"
HEADER = "USER CMD PID FD DEV INUM MODE SZ|DV R/W NAME\n"


class FakeRunner:
    def __init__(self, ps=None, fstat=None, rc=0, stderr=""):
        self.ps = ps or f"{STAMP} {EXE} --port=19899\n"
        self.fstat = HEADER if fstat is None else fstat
        self.rc = rc
        self.stderr = stderr
        self.commands = []

    def __call__(self, args, **_):
        self.commands.append(args)
        if args[0].endswith("/ps"):
            return subprocess.CompletedProcess(args, 0, self.ps, "")
        return subprocess.CompletedProcess(args, self.rc, self.fstat, self.stderr)


class FDPortable(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.segment = Path(self.tmp.name) / "pending.txt"
        self.segment.write_bytes(b"ok.test\n")
        self.segment.chmod(0o600)
        self.stat = self.segment.stat()
        self.owner = mod.OwnerToken(123, STAMP, EXE)
        self.devid = hex(self.stat.st_dev)

    def probe(self, runner, **kwargs):
        # Portable Linux CI runs unprivileged. Preserve production root-only
        # semantics while injecting a synthetic root-owned inode for parsing.
        original_fstat = os.fstat
        def as_root(fd):
            st = original_fstat(fd)
            return SimpleNamespace(st_uid=0, st_gid=st.st_gid, st_mode=st.st_mode, st_dev=st.st_dev,
                                   st_ino=st.st_ino, st_nlink=st.st_nlink,
                                   st_size=st.st_size, st_mtime_ns=st.st_mtime_ns)
        with mock.patch.object(mod.os, "geteuid", return_value=0), \
             mock.patch.object(mod.os, "fstat", side_effect=as_root):
            return mod.probe_pending_fd(self.segment, self.stat.st_dev, self.stat.st_ino,
                                        owner=self.owner, runner=runner,
                                        platform="freebsd15", **kwargs)

    def stopped_probe(self, runner, attest, *, learning=False, retiring=False,
                      scope_type=None, **kwargs):
        # The original FD9 epoch witness is injected only in this portable
        # parser fixture; the real method always imports the native one.
        original_fstat = os.fstat

        def as_root(fd):
            st = original_fstat(fd)
            return SimpleNamespace(st_uid=0, st_gid=st.st_gid,
                                   st_mode=st.st_mode, st_dev=st.st_dev,
                                   st_ino=st.st_ino, st_nlink=st.st_nlink,
                                   st_size=st.st_size, st_mtime_ns=st.st_mtime_ns)

        with mock.patch.object(mod.os, "geteuid", return_value=0), \
             mock.patch.object(mod.os, "fstat", side_effect=as_root), \
             mock.patch.dict(sys.modules, {
                 "auto_detect_owner": SimpleNamespace(
                     PendingAutoLearningScope=scope_type,
                     attest_stopped_generation=(
                         attest if not learning else
                         mock.Mock(side_effect=AssertionError("schema2_stop_called"))),
                     attest_learning_stopped_generation=(
                         attest if learning and not retiring else
                         mock.Mock(side_effect=AssertionError("schema3_stop_called"))),
                     attest_retiring_learning_predecessor=(
                         attest if retiring else
                         mock.Mock(side_effect=AssertionError("predecessor_called"))))
             }):
            probe = (mod.probe_retiring_learning_pending_fd if retiring
                     else mod.probe_stopped_learning_pending_fd if learning
                     else mod.probe_stopped_pending_fd)
            return probe(
                self.segment, self.stat.st_dev, self.stat.st_ino,
                owner=self.owner, runner=runner, platform="freebsd15", **kwargs)

    def test_stopped_old_epoch_uses_same_global_kernel_fd_scan(self):
        from unittest.mock import Mock
        attest = Mock(return_value=SimpleNamespace(owner=self.owner))
        runner = FakeRunner()
        self.assertEqual(self.stopped_probe(runner, attest), mod.FDState.DRAINED)
        self.assertEqual(attest.call_count, 2)
        self.assertEqual([x[0] for x in runner.commands], ["/usr/bin/fstat"])

    def test_stopped_old_owner_with_foreign_open_writer_remains_busy(self):
        from unittest.mock import Mock
        attest = Mock(return_value=SimpleNamespace(owner=self.owner))
        row = (f"root previous 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 w {self.segment}\n")
        self.assertEqual(self.stopped_probe(FakeRunner(fstat=HEADER + row),
                                            attest), mod.FDState.BUSY)

    def test_stopped_refuses_changed_or_missing_epoch_owner(self):
        from unittest.mock import Mock
        stale = SimpleNamespace(owner=mod.OwnerToken(
            self.owner.pid + 1, self.owner.started, self.owner.executable))
        runner = FakeRunner()
        self.assertEqual(self.stopped_probe(runner, Mock(return_value=stale)),
                         mod.FDState.UNKNOWN)
        self.assertEqual(runner.commands, [])  # no FD access until proof
        runner = FakeRunner()
        attest = Mock(side_effect=[SimpleNamespace(owner=self.owner), stale])
        self.assertEqual(self.stopped_probe(runner, attest), mod.FDState.UNKNOWN)
        self.assertEqual(len(runner.commands), 1)

    def test_stopped_learning_uses_exact_schema3_attester_not_legacy(self):
        from unittest.mock import Mock
        attest = Mock(return_value=SimpleNamespace(owner=self.owner))
        runner = FakeRunner()
        self.assertEqual(
            self.stopped_probe(runner, attest, learning=True), mod.FDState.DRAINED)
        self.assertEqual(attest.call_count, 2)
        self.assertEqual([x[0] for x in runner.commands], ["/usr/bin/fstat"])

    def test_pending_auto_learning_census_rechecks_exact_scope(self):
        # This standalone parser fixture injects the owner module. The
        # actual scope and WAL checks are exercised in test-auto-detect-owner.
        class Scope:
            def __call__(self):
                raise AssertionError("unpatched scope")
        scope = Scope()
        proof = SimpleNamespace(owner=self.owner)
        ordinary = mock.Mock(side_effect=AssertionError("ordinary owner called"))
        def probe(runner):
            return self.stopped_probe(runner, ordinary, learning=True,
                                      scope_type=Scope, _pending_auto_scope=scope)
        with mock.patch.object(Scope, "__call__", return_value=proof) as attest:
            runner = FakeRunner()
            self.assertEqual(probe(runner), mod.FDState.DRAINED)
            self.assertEqual(attest.call_count, 2)
            self.assertEqual([x[0] for x in runner.commands], ["/usr/bin/fstat"])
            row = (f"root previous 991 7 {self.devid} {self.stat.st_ino} "
                   f"100600 8 w {self.segment}\n")
            self.assertEqual(probe(FakeRunner(fstat=HEADER + row)), mod.FDState.BUSY)
            attest.side_effect = [proof, ValueError("changed WAL")]
            self.assertEqual(probe(FakeRunner()), mod.FDState.UNKNOWN)
            ordinary.assert_not_called()

    def test_schema3_prepared_predecessor_uses_same_global_fd_scan(self):
        from unittest.mock import Mock
        attest = Mock(return_value=SimpleNamespace(owner=self.owner))
        runner = FakeRunner()
        self.assertEqual(
            self.stopped_probe(runner, attest, learning=True, retiring=True),
            mod.FDState.DRAINED)
        self.assertEqual(attest.call_count, 2)
        self.assertEqual([x[0] for x in runner.commands], ["/usr/bin/fstat"])
        old = self.owner
        self.owner = mod.OwnerToken(old.pid + 3, old.started, old.executable)
        self.assertEqual(
            self.stopped_probe(FakeRunner(), attest,
                               learning=True, retiring=True), mod.FDState.UNKNOWN)

    def test_retiring_refusal_diagnostics_preserve_fail_closed(self):
        proof = SimpleNamespace(owner=self.owner)
        # The real attester returns a typed proof or raises; it never
        # returns None. Exercise a mismatched owner and refused attestation.
        stale = SimpleNamespace(owner=mod.OwnerToken(
            self.owner.pid + 1, self.owner.started, self.owner.executable))
        for runner, attest, expected in (
                (FakeRunner(rc=1), mock.Mock(return_value=proof), "fd-census-rc"),
                (FakeRunner(stderr="private.example"), mock.Mock(return_value=proof), "fd-census-stderr"),
                (FakeRunner(fstat="bad header\n"), mock.Mock(return_value=proof), "fd-census-header"),
                (FakeRunner(fstat=HEADER + "private.example\n"), mock.Mock(return_value=proof), "fd-census-row"),
                (FakeRunner(), mock.Mock(return_value=stale), "fd-owner-pre"),
                (FakeRunner(), mock.Mock(side_effect=[proof, stale]), "fd-owner-post"),
                (FakeRunner(), mock.Mock(side_effect=RuntimeError("attestation refused")), "fd-owner-pre"),
                (FakeRunner(), mock.Mock(side_effect=[proof, RuntimeError("attestation refused")]), "fd-owner-post")):
            with self.subTest(expected=expected):
                codes = []
                state = self.stopped_probe(runner, attest, learning=True, retiring=True,
                                           refusal=codes.append)
                self.assertEqual(state, mod.FDState.UNKNOWN)
                self.assertIn(expected, codes)
                self.assertNotIn("private.example", repr(codes))
        codes = []
        self.assertEqual(self.stopped_probe(FakeRunner(), mock.Mock(return_value=proof),
                         learning=True, retiring=True, refusal=codes.append), mod.FDState.DRAINED)
        self.assertEqual(codes, [])

    def test_schema3_prepared_predecessor_preserves_foreign_open_fd(self):
        from unittest.mock import Mock
        attest = Mock(return_value=SimpleNamespace(owner=self.owner))
        row = (f"root previous 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 w {self.segment}\n")
        self.assertEqual(
            self.stopped_probe(FakeRunner(fstat=HEADER + row), attest,
                               learning=True, retiring=True), mod.FDState.BUSY)

    def test_stopped_learning_preserves_foreign_open_inode(self):
        from unittest.mock import Mock
        attest = Mock(return_value=SimpleNamespace(owner=self.owner))
        row = (f"root previous 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 w {self.segment}\n")
        self.assertEqual(
            self.stopped_probe(FakeRunner(fstat=HEADER + row), attest,
                               learning=True), mod.FDState.BUSY)

    def test_stopped_learning_refuses_changed_owner_during_census(self):
        from unittest.mock import Mock
        stale = SimpleNamespace(owner=mod.OwnerToken(
            self.owner.pid + 1, self.owner.started, self.owner.executable))
        runner = FakeRunner()
        attest = Mock(side_effect=[SimpleNamespace(owner=self.owner), stale])
        self.assertEqual(
            self.stopped_probe(runner, attest, learning=True), mod.FDState.UNKNOWN)
        self.assertEqual(len(runner.commands), 1)

    def test_closed_inode_with_exact_owner_and_header(self):
        r = FakeRunner()
        self.assertEqual(self.probe(r), mod.FDState.DRAINED)
        self.assertEqual(len(r.commands), 3)
        self.assertNotIn("-p", r.commands[1])
        self.assertIn("-m", r.commands[1])
        self.assertEqual(r.commands[1][-1], str(self.segment))

    def test_qualified_group_writer_requires_explicit_engine_group(self):
        self.segment.chmod(0o660)
        self.stat = self.segment.stat()
        self.assertEqual(self.probe(FakeRunner()), mod.FDState.UNKNOWN)
        if self.stat.st_gid > 0:
            self.assertEqual(self.probe(FakeRunner(), writer_gid=self.stat.st_gid),
                             mod.FDState.DRAINED)
            self.assertEqual(self.probe(FakeRunner(), writer_gid=self.stat.st_gid + 1),
                             mod.FDState.UNKNOWN)
        self.segment.chmod(0o666)
        self.assertEqual(self.probe(FakeRunner(), writer_gid=max(self.stat.st_gid, 1)),
                         mod.FDState.UNKNOWN)

    def test_open_writer_blocks_acknowledgement(self):
        body = f"root dvtws2 123 4 {self.devid} {self.stat.st_ino} 100600 8 w {self.segment}\n"
        self.assertEqual(self.probe(FakeRunner(fstat=HEADER + body)), mod.FDState.BUSY)

    def test_historical_pid_writer_blocks_when_current_pid_has_no_fd(self):
        # PRE-FIX reproducer: -p 123 sees no current engine writer, but
        # the previous process PID 991 still holds this original inode.
        row = (f"root previous 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 w {self.segment}\n")
        self.assertEqual(self.probe(FakeRunner(fstat=HEADER + row)),
                         mod.FDState.BUSY)

    def test_unrelated_pid_reader_also_conservatively_blocks(self):
        row = (f"root reader 992 6 {self.devid} {self.stat.st_ino} "
               f"100600 8 r {self.segment}\n")
        self.assertEqual(self.probe(FakeRunner(fstat=HEADER + row)),
                         mod.FDState.BUSY)

    def test_only_own_pinned_read_fd_may_be_skipped(self):
        own_pid, pinned_fd = 1333, 17
        own = (f"root inspector {own_pid} {pinned_fd} {self.devid} "
               f"{self.stat.st_ino} 100600 8 r {self.segment}\n")
        old = (f"root oldengine 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 rw {self.segment}\n")
        scan = lambda rows: mod._all_rows(HEADER + rows, self.stat.st_dev,
                                         self.stat.st_ino,
                                         inspector_pid=own_pid,
                                         inspector_fd=pinned_fd)
        self.assertEqual(scan(own), mod.FDState.DRAINED)
        self.assertEqual(scan(own + old), mod.FDState.BUSY)
        self.assertEqual(scan(own.replace(" 8 r ", " 8 w ")), mod.FDState.BUSY)
        self.assertEqual(scan(own.replace(f" {pinned_fd} ", " 18 ")),
                         mod.FDState.BUSY)
        self.assertEqual(scan(own.replace(" 1333 ", " 1334 ")),
                         mod.FDState.BUSY)

    def test_kernel_scan_corruption_never_grants_drain(self):
        old = (f"root oldengine 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 w {self.segment}\n")
        for invalid in ("root bad 0 7 " + old.split(" 7 ", 1)[1],
                        old.replace(" 991 ", " x "),
                        old.replace(" 7 ", " mmap "),
                        old.replace(" 100600 ", " badmode "),
                        old.replace(f" {self.devid} ", " 0xdead "),
                        old + "unparsed remainder\n"):
            with self.subTest(row=invalid[:70]):
                self.assertEqual(self.probe(FakeRunner(fstat=HEADER + invalid)),
                                 mod.FDState.UNKNOWN)

    def test_open_reader_is_conservatively_busy(self):
        body = f"root dvtws2 123 5 {self.devid} {self.stat.st_ino} 100600 8 r {self.segment}\n"
        self.assertEqual(self.probe(FakeRunner(fstat=HEADER + body)), mod.FDState.BUSY)

    def test_bad_owner_birth_or_executable_is_unknown(self):
        self.assertEqual(self.probe(FakeRunner(ps=f"{STAMP} /tmp/dvtws2 --port=19899\n")), mod.FDState.UNKNOWN)
        self.owner = mod.OwnerToken(123, "Fri Nov 13 07:00:01 2026", EXE)
        self.assertEqual(self.probe(FakeRunner()), mod.FDState.UNKNOWN)

    def test_missing_or_truncated_native_header_is_unknown(self):
        for text in ("", "wrong header\n", HEADER + "broken line\n"):
            with self.subTest(text=text):
                self.assertEqual(self.probe(FakeRunner(fstat=text)), mod.FDState.UNKNOWN)

    def test_foreign_inode_or_dev_in_filtered_rows_is_unknown(self):
        for dev, inode in ((self.devid, self.stat.st_ino + 1), ("0xdeadbeef", self.stat.st_ino)):
            row = f"root dvtws2 123 4 {dev} {inode} 100600 8 rw {self.segment}\n"
            self.assertEqual(self.probe(FakeRunner(fstat=HEADER + row)), mod.FDState.UNKNOWN)

    def test_fstat_error_or_verbose_warning_is_unknown(self):
        self.assertEqual(self.probe(FakeRunner(rc=1)), mod.FDState.UNKNOWN)
        self.assertEqual(self.probe(FakeRunner(stderr="incomplete vnode\n")), mod.FDState.UNKNOWN)

    def test_stopped_census_warning_categories_never_grant_drain(self):
        proof = SimpleNamespace(owner=self.owner)
        gone = "fstat: kinfo_getfile(): No such process"
        for stderr, category in (
            (gone + "\n", "process_gone"),
            (gone + "\n" + gone + "\n", "process_gone"),
            ("fstat: kinfo_getfile(): No such file or directory\n", "file_gone"),
            ("fstat: kinfo_getfile(): Permission denied\n", "permission"),
            ("fstat: kinfo_getfile(): Cannot allocate memory\n", "memory"),
            ("unknown file type 12 for file 3 of pid 123\n", "file_type"),
            ("fstat: sysctl(kern.proc): No such process\n", "process_table"),
            (gone + "\nunknown file type 12 for file 3 of pid 123\n", "mixed"),
            (gone + " private.example\n", ""),
            (gone + "\n/private/path\n", ""),
            ("x" * 8193, ""),
        ):
            with self.subTest(category=category):
                stages = []
                state = self.stopped_probe(FakeRunner(stderr=stderr),
                    mock.Mock(return_value=proof), learning=True,
                    _s13_ci_step=stages.append)
                expected = "fd_census_stderr" + ("_" + category if category else "")
                self.assertEqual(state, mod.FDState.UNKNOWN)
                self.assertEqual(stages[-1], expected)
                self.assertNotIn("private.example", repr(stages))
                self.assertNotIn("/private/path", repr(stages))
                self.assertNotIn("123", repr(stages))
        codes = []
        self.assertEqual(self.stopped_probe(FakeRunner(stderr=gone),
            mock.Mock(return_value=proof), learning=True, retiring=True,
            refusal=codes.append), mod.FDState.UNKNOWN)
        self.assertIn("fd-census-stderr", codes)
        self.assertNotIn("fd-census-stderr-process-gone", codes)

    def test_exact_process_gone_requires_fresh_complete_global_scan(self):
        proof = SimpleNamespace(owner=self.owner)
        gone = "fstat: kinfo_getfile(): No such process\n"
        first = subprocess.CompletedProcess([], 0, HEADER, gone)
        clean = subprocess.CompletedProcess([], 0, HEADER, "")
        attest = mock.Mock(return_value=proof)
        runner = mock.Mock(side_effect=[first, clean])
        codes = []
        self.assertEqual(self.stopped_probe(runner, attest, learning=True,
                         retiring=True, refusal=codes.append), mod.FDState.DRAINED)
        self.assertEqual(attest.call_count, 3)
        self.assertEqual(runner.call_count, 2)
        for call in runner.call_args_list:
            self.assertEqual(call.args[0], ["/usr/bin/fstat", "-n", "-v", "-m", str(self.segment)])
        self.assertEqual(codes, [])

    def test_retry_is_bounded_and_never_uses_incomplete_evidence(self):
        proof = SimpleNamespace(owner=self.owner)
        gone = "fstat: kinfo_getfile(): No such process\n"
        clean = subprocess.CompletedProcess([], 0, HEADER, "")
        warned = subprocess.CompletedProcess([], 0, HEADER, gone)
        row = (f"root previous 991 7 {self.devid} {self.stat.st_ino} "
               f"100600 8 w {self.segment}\n")
        busy = subprocess.CompletedProcess([], 0, HEADER + row, "")
        for first, second, expected, calls in (
            (warned, warned, mod.FDState.UNKNOWN, 2),
            (warned, busy, mod.FDState.BUSY, 2),
            (warned, subprocess.CompletedProcess([], 0, HEADER, "other warning"), mod.FDState.UNKNOWN, 2),
            (warned, subprocess.CompletedProcess([], 0, "bad header", ""), mod.FDState.UNKNOWN, 2),
            (warned, subprocess.TimeoutExpired("fstat", 5), mod.FDState.UNKNOWN, 2),
            (subprocess.CompletedProcess([], 0, HEADER + row, gone), clean, mod.FDState.UNKNOWN, 1),
            (subprocess.CompletedProcess([], 0, "bad header", gone), clean, mod.FDState.UNKNOWN, 1),
            (subprocess.CompletedProcess([], 1, HEADER, gone), clean, mod.FDState.UNKNOWN, 1),
            (subprocess.CompletedProcess([], 0, HEADER, gone + "other warning\n"), clean, mod.FDState.UNKNOWN, 1),
            (busy, clean, mod.FDState.BUSY, 1),
        ):
            with self.subTest(first=first, second=second):
                runner = mock.Mock(side_effect=[first, second])
                self.assertEqual(self.stopped_probe(runner,
                    mock.Mock(return_value=proof), learning=True), expected)
                self.assertEqual(runner.call_count, calls)

    def test_retry_rechecks_owner_and_pinned_file_before_and_after(self):
        proof = SimpleNamespace(owner=self.owner)
        stale = SimpleNamespace(owner=mod.OwnerToken(
            self.owner.pid + 1, self.owner.started, self.owner.executable))
        warned = subprocess.CompletedProcess([], 0, HEADER,
            "fstat: kinfo_getfile(): No such process\n")
        clean = subprocess.CompletedProcess([], 0, HEADER, "")
        for owners, calls in (([proof, stale], 1), ([proof, proof, stale], 2)):
            with self.subTest(calls=calls):
                runner = mock.Mock(side_effect=[warned, clean])
                self.assertEqual(self.stopped_probe(runner,
                    mock.Mock(side_effect=owners), learning=True), mod.FDState.UNKNOWN)
                self.assertEqual(runner.call_count, calls)
        def changed_file(*args, **kwargs):
            with self.segment.open("ab") as stream:
                stream.write(b"changed\n")
            return warned
        runner = mock.Mock(side_effect=changed_file)
        self.assertEqual(self.stopped_probe(runner,
            mock.Mock(return_value=proof), learning=True), mod.FDState.UNKNOWN)
        self.assertEqual(runner.call_count, 1)

    def test_platform_and_bad_owner_refuse(self):
        r = FakeRunner()
        self.assertEqual(mod.probe_pending_fd(self.segment, self.stat.st_dev, self.stat.st_ino,
                         owner=self.owner, runner=r, platform="linux"), mod.FDState.UNKNOWN)
        self.assertEqual(r.commands, [])
        self.owner = mod.OwnerToken(0, STAMP, EXE)
        self.assertEqual(self.probe(r), mod.FDState.UNKNOWN)

    def test_symlink_or_modified_inode_refuses(self):
        target = self.segment.with_name("renamed.txt")
        self.segment.rename(target)
        self.segment.symlink_to(target)
        self.assertEqual(self.probe(FakeRunner()), mod.FDState.UNKNOWN)
        self.segment.unlink()
        self.segment.write_bytes(b"new inode\n")
        self.segment.chmod(0o600)
        self.assertEqual(self.probe(FakeRunner()), mod.FDState.UNKNOWN)


# Test-only filesystem-scope census. Do not use absence of a match as
# production DRAINED: fstat may omit a vnode if libprocstat cannot decode it.
_FS_HEADER = tuple(HEADER.split())[:-1]
_FS_ROW = re.compile(r"^.{8} .+ +([0-9]+) +(text|wd|root|tr|mmap|jail|ctty|[0-9]+) +"
                     r"(0x[0-9a-fA-F]+|0) +([0-9]+) +([0-7]+) +"
                     r"([0-9]+|0x[0-9a-fA-F]+) *(r|w|rw)? *$", re.ASCII)


def _numeric_filesystem_rows(output, device, *, filtered):
    if not isinstance(output, str) or not 0 < len(output) <= 2 * 1024 * 1024:
        raise ValueError("UNLINKED_FSTAT_SIZE")
    lines = output.splitlines()
    if tuple(lines[0].split()) != _FS_HEADER or len(lines) > 32769:
        raise ValueError("UNLINKED_FSTAT_HEADER")
    rows, opaque = [], 0
    for line in lines[1:]:
        match = _FS_ROW.fullmatch(line) if len(line) <= 256 else None
        if match is None:
            if filtered:
                raise ValueError("UNLINKED_FSTAT_ROW")
            # Unfiltered output includes sockets, pipes and opaque vnode
            # errors. Count, never print or treat these as negative proof.
            opaque += 1
            continue
        pid, fd, dev, ino, mode, size, access = match.groups()
        if int(ino) >= 1 << 64:
            raise ValueError("UNLINKED_FSTAT_IDENTITY")
        if int(dev, 16) != device:
            if filtered:
                raise ValueError("UNLINKED_FSTAT_IDENTITY")
            continue
        rows.append((int(pid), fd, int(ino)))
    return rows, opaque


def filesystem_rows(output, device):
    return _numeric_filesystem_rows(output, device, filtered=True)[0]


def observed_unlinked_rows(anchor, anchor_fd, device, inode, child_pid, *,
                           report=lambda opaque: None):
    # -f filters on the *filesystem*, not a target filename; -m includes
    # mappings. No PID filter. Preserve a positive control on the same fs.
    reply = subprocess.run(["/usr/bin/fstat", "-f", "-n", "-v", "-m", str(anchor)],
                           capture_output=True, text=True, timeout=5, check=False)
    if reply.returncode != 0 or reply.stderr:
        raise RuntimeError("UNLINKED_FSTAT_UNQUALIFIED")
    rows = filesystem_rows(reply.stdout, device)
    if (os.getpid(), str(anchor_fd), os.fstat(anchor_fd).st_ino) not in rows:
        raise RuntimeError("UNLINKED_FSTAT_CONTROL_NOT_OBSERVED")
    filtered = {(pid, fd) for pid, fd, ino in rows if ino == inode}
    # Compare the same observation with no filesystem filter. In FreeBSD
    # 15.1 fstat's filtered branch can omit a failed vnode decode silently.
    raw = subprocess.run(["/usr/bin/fstat", "-n", "-v", "-m"],
                         capture_output=True, text=True, timeout=5, check=False)
    if raw.returncode != 0 or raw.stderr:
        raise RuntimeError("UNLINKED_GLOBAL_FSTAT_UNQUALIFIED")
    rows, opaque = _numeric_filesystem_rows(raw.stdout, device, filtered=False)
    if (os.getpid(), str(anchor_fd), os.fstat(anchor_fd).st_ino) not in rows:
        raise RuntimeError("UNLINKED_GLOBAL_CONTROL_NOT_OBSERVED")
    report(opaque)
    if {(pid, fd) for pid, fd, ino in rows if ino == inode} != filtered:
        raise RuntimeError("UNLINKED_FSTAT_SCOPE_DISAGREES")
    return filtered


def exercise_unlinked(base, observe, receipt=lambda phase: None):
    """One private file and child, with an FD then mapping-only reference.

    Return observations, not a lifecycle/recovery authorization. The child
    is ours; it neither touches plugin state nor accesses another process.
    """
    code = """import mmap, os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOFOLLOW)
print('OPEN', fd, flush=True)
if sys.stdin.readline().strip() != 'map':
    raise SystemExit(2)
view = mmap.mmap(fd, 0, access=mmap.ACCESS_READ, trackfd=False)
os.close(fd)
if view[0] != 65:
    raise SystemExit(2)
print('MAPPED', flush=True)
if sys.stdin.readline().strip() != 'unmap':
    raise SystemExit(2)
view.close()
print('UNMAPPED', flush=True)
if sys.stdin.readline().strip() != 'exit':
    raise SystemExit(2)
"""
    with tempfile.TemporaryDirectory(prefix="p2b-unlinked-", dir=base) as dirname:
        anchor = Path(dirname)
        target = anchor / "segment.txt"
        target.write_bytes(b"A" * 4096)
        target.chmod(0o600)
        original = target.stat()
        anchor_fd = os.open(anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if os.fstat(anchor_fd).st_dev != original.st_dev:
                raise RuntimeError("UNLINKED_FSTAT_CONTROL_DEVICE")
            child = subprocess.Popen([sys.executable, "-c", code, str(target)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True)
            def read_reply():
                if not select.select([child.stdout], [], [], 5)[0]:
                    raise RuntimeError("UNLINKED_CHILD_TIMEOUT")
                return child.stdout.readline().strip()
            def send(command, expected):
                child.stdin.write(command + "\n")
                child.stdin.flush()
                if read_reply() != expected:
                    raise RuntimeError("UNLINKED_CHILD_TRANSITION_REFUSED")
            def check(expected, reason):
                if child.poll() is not None:
                    raise RuntimeError("UNLINKED_CHILD_EXITED")
                observed = observe(anchor, anchor_fd, original.st_dev,
                                   original.st_ino, child.pid)
                if observed != expected:
                    raise RuntimeError(reason)
            try:
                opened = read_reply().split()
                if len(opened) != 2 or opened[0] != "OPEN" or not opened[1].isdigit():
                    raise RuntimeError("UNLINKED_CHILD_NOT_OPEN")
                held = {(child.pid, opened[1])}
                check(held, "UNLINKED_NAMED_FD_NOT_OBSERVED")
                receipt("NAMED_FD_VISIBLE")
                target.unlink()
                os.fsync(anchor_fd)
                if os.path.lexists(target):
                    raise RuntimeError("UNLINKED_PATH_STILL_PRESENT")
                check(held, "UNLINKED_HELD_FD_NOT_OBSERVED")
                receipt("UNLINKED_FD_VISIBLE")
                send("map", "MAPPED")
                check({(child.pid, "mmap")}, "UNLINKED_MMAP_ONLY_NOT_OBSERVED")
                receipt("UNLINKED_MMAP_ONLY_VISIBLE")
                send("unmap", "UNMAPPED")
                check(set(), "UNLINKED_CLOSED_REFERENCE_STILL_OBSERVED")
                receipt("UNLINKED_NO_MATCH_AFTER_UNMAP")
                child.stdin.write("exit\n")
                child.stdin.flush()
                child.communicate(timeout=5)
                if child.returncode != 0:
                    raise RuntimeError("UNLINKED_CHILD_EXIT_REFUSED")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate(timeout=5)
        finally:
            os.close(anchor_fd)


class UnlinkedPortable(unittest.TestCase):
    def test_filesystem_rows_requires_exact_numeric_scope(self):
        header = " ".join(_FS_HEADER) + "\n"
        rows = ("root     python 3      123    4  0x20  99 100600 4096 rw\n"
                "root     python 3      123 mmap  0x20  99 100600 4096 r\n"
                "root     init            1 root  0x20   2 40755 512  \n")
        self.assertEqual(filesystem_rows(header + rows, 0x20),
                         [(123, "4", 99), (123, "mmap", 99), (1, "root", 2)])
        global_rows, opaque = _numeric_filesystem_rows(
            header + rows + "root     other 124 5 0x21 88 100600 4096 r\n"
            + "root     pipe 124 6 * pipe opaque\n", 0x20, filtered=False)
        self.assertEqual(global_rows, filesystem_rows(header + rows, 0x20))
        self.assertEqual(opaque, 1)
        for invalid in (HEADER + rows, header + rows.replace("0x20", "0x21"),
                        header + rows + "unreadable vnode\n", header + "x" * (2 * 1024 * 1024)):
            with self.subTest(case=len(invalid)), self.assertRaises(ValueError):
                filesystem_rows(invalid, 0x20)

    def test_filesystem_observation_requires_positive_control_and_clean_command(self):
        with tempfile.TemporaryDirectory() as dirname:
            anchor = Path(dirname)
            fd = os.open(anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                header = " ".join(_FS_HEADER) + "\n"
                row = f"root     python {os.getpid()} {fd} {info.st_dev:#x} {info.st_ino} 40700 512 r\n"
                args = ["/usr/bin/fstat", "-f", "-n", "-v", "-m", str(anchor)]
                global_args = ["/usr/bin/fstat", "-n", "-v", "-m"]
                good = subprocess.CompletedProcess(args,0,header+row,"")
                global_good = subprocess.CompletedProcess(global_args,0,header+row,"")
                cases = (
                    ([good, global_good], None),
                    ([subprocess.CompletedProcess(args,0,header,"")], "CONTROL_NOT_OBSERVED"),
                    ([subprocess.CompletedProcess(args,0,header+row,"partial warning")], "UNQUALIFIED"),
                    ([subprocess.CompletedProcess(args,1,header+row,"")], "UNQUALIFIED"),
                    ([good, subprocess.CompletedProcess(global_args,0,header,"")], "GLOBAL_CONTROL_NOT_OBSERVED"),
                    ([good, subprocess.CompletedProcess(global_args,0,header+row+row.replace(str(info.st_ino)+" 40700",str(info.st_ino+1)+" 40700"),"")], "SCOPE_DISAGREES"),
                )
                for replies, expected in cases:
                    with self.subTest(expected=expected), mock.patch.object(subprocess,"run",side_effect=replies) as runner:
                        if expected:
                            with self.assertRaisesRegex(RuntimeError, expected):
                                observed_unlinked_rows(anchor, fd, info.st_dev, info.st_ino + 1, 123)
                        else:
                            self.assertEqual(observed_unlinked_rows(anchor, fd, info.st_dev, info.st_ino + 1, 123), set())
                        self.assertEqual(runner.call_args_list, [mock.call(a,capture_output=True,text=True,timeout=5,check=False) for a in (args,global_args)[:len(replies)]])
            finally:
                os.close(fd)

    @unittest.skipUnless(sys.platform.startswith("linux"), "portable Linux /proc fixture")
    def test_actual_child_unlink_and_mapping_only_lifecycle(self):
        # Only the test-owned child is inspected; this is NOT a FreeBSD
        # all-process census. It checks the real fixture transition ordering.
        def observe(anchor, anchor_fd, device, inode, child_pid):
            found = set()
            for fd in (Path("/proc") / str(child_pid) / "fd").iterdir():
                info = fd.stat()
                if (info.st_dev, info.st_ino) == (device, inode):
                    found.add((child_pid, fd.name))
            for row in (Path("/proc") / str(child_pid) / "maps").read_text().splitlines():
                fields = row.split(maxsplit=5)
                major, minor = (int(x, 16) for x in fields[3].split(":"))
                if (os.makedev(major, minor), int(fields[4])) == (device, inode):
                    found.add((child_pid, "mmap"))
            return found
        exercise_unlinked(None, observe)


def require_native() -> None:
    if not (sys.platform.startswith("freebsd") and os.geteuid() == 0 and
            os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("ZAPRET_P2B_DISPOSABLE") == "1" and
            Path("/usr/local/opnsense").is_dir()):
        raise RuntimeError("P2B_DISPOSABLE_OPNSENSE_GUEST_REQUIRED")


def native() -> None:
    require_native()
    code = """import sys
f = open(sys.argv[1], 'ab', buffering=0)
print('OPEN', flush=True)
sys.stdin.readline()
f.close()
print('CLOSED', flush=True)
sys.stdin.readline()
"""
    with tempfile.TemporaryDirectory(prefix="p2b-fstat-") as dirname:
        segment = Path(dirname) / "segment.txt"
        segment.write_bytes(b"example.test\n")
        segment.chmod(0o600)
        process = subprocess.Popen([sys.executable, "-c", code, str(segment)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        try:
            if process.stdout.readline().strip() != "OPEN":
                raise RuntimeError("NATIVE_CHILD_NOT_OPEN")
            raw = subprocess.check_output(["/bin/ps", "-ww", "-p", str(process.pid),
                                           "-o", "lstart=", "-o", "command="],
                                          text=True, timeout=5).strip()
            fields = raw.split(maxsplit=5)
            if len(fields) != 6 or fields[5].split()[0] != sys.executable:
                raise RuntimeError("NATIVE_OWNER_STAMP_UNREADABLE")
            token = mod.OwnerToken(process.pid, " ".join(fields[:5]), sys.executable)
            stat_before = segment.stat()
            probe = lambda: mod.probe_pending_fd(segment, stat_before.st_dev,
                                                   stat_before.st_ino, owner=token)
            held = probe()
            if held != mod.FDState.BUSY:
                # This test has only synthetic input and a disposable child.
                # Report the native kernel formatting, not any user traffic.
                inspected = subprocess.run(["/usr/bin/fstat", "-n", "-v", "-m",
                                            str(segment)],
                                           capture_output=True, text=True, timeout=5)
                print(f"P2B_TEST_FSTAT_DIAGNOSTIC={inspected.returncode}:"
                      f"{inspected.stdout[:1024]!r}:{inspected.stderr[:256]!r}",
                      file=sys.stderr, flush=True)
                raise RuntimeError(f"NATIVE_HELD_WRITER_WAS_NOT_DETECTED:{held.value}")
            process.stdin.write("close\n")
            process.stdin.flush()
            if process.stdout.readline().strip() != "CLOSED":
                raise RuntimeError("NATIVE_CHILD_DID_NOT_CLOSE")
            if probe() != mod.FDState.DRAINED:
                raise RuntimeError("NATIVE_CLOSED_WRITER_NOT_DETECTED")
            # With the current P2c owner alive but its FD CLOSED, emulate
            # the old generation still writing the very same raw inode.
            # The old -p owner-only probe returned DRAINED: data-loss gate.
            historical = subprocess.Popen(
                [sys.executable, "-c", code, str(segment)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            try:
                if historical.stdout.readline().strip() != "OPEN":
                    raise RuntimeError("NATIVE_HISTORICAL_WRITER_NOT_OPEN")
                if probe() != mod.FDState.BUSY:
                    raise RuntimeError("NATIVE_OLD_PID_STILL_OPEN_WAS_NOT_DETECTED")
                historical.stdin.write("close\n")
                historical.stdin.flush()
                if historical.stdout.readline().strip() != "CLOSED":
                    raise RuntimeError("NATIVE_OLD_PID_DID_NOT_CLOSE")
                if probe() != mod.FDState.DRAINED:
                    raise RuntimeError("NATIVE_OLD_PID_CLOSE_NOT_DETECTED")
            finally:
                if historical.poll() is None:
                    historical.stdin.write("exit\n")
                    historical.stdin.flush()
                try:
                    historical.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    historical.kill()
                    historical.communicate(timeout=5)
            bad = mod.OwnerToken(process.pid, "Fri Nov 13 00:00:00 2000", sys.executable)
            if mod.probe_pending_fd(segment, stat_before.st_dev, stat_before.st_ino,
                                    owner=bad) != mod.FDState.UNKNOWN:
                raise RuntimeError("NATIVE_WRONG_BIRTH_WAS_ACCEPTED")
        finally:
            if process.poll() is None:
                process.stdin.write("exit\n")
                process.stdin.flush()
            try:
                process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=5)
        if probe() != mod.FDState.UNKNOWN:
            raise RuntimeError("NATIVE_REAPED_OWNER_WAS_ACCEPTED")
    print("P2B_NATIVE_FSTAT=PASS_FREEBSD_ALL_PID_HISTORICAL_WRITER_FD_CLOSED", flush=True)


def native_unlinked() -> None:
    require_native()
    vm = subprocess.run(["/sbin/sysctl", "-n", "kern.vm_guest"],
                        capture_output=True, text=True, timeout=5, check=False)
    if (os.uname().machine != "amd64" or not os.uname().release.startswith("15.") or
            os.path.lexists("/root/zapret2-ci-tools/universal-v1") or
            vm.returncode != 0 or vm.stderr or vm.stdout.strip().lower() in ("", "none", "unknown") or
            sys.version_info < (3, 13)):
        raise RuntimeError("P2B_UNLINKED_DISPOSABLE_GUEST_REQUIRED")
    fs = subprocess.run(["/bin/df", "-T", "/var/db"], capture_output=True,
                        text=True, timeout=5, check=False)
    rows = fs.stdout.splitlines()
    if (fs.returncode != 0 or fs.stderr or len(rows) != 2 or
            len(rows[1].split()) < 2 or rows[1].split()[1] not in ("ufs", "zfs")):
        raise RuntimeError("P2B_UNLINKED_FILESYSTEM_UNQUALIFIED")
    print("P2B_UNLINKED_FILESYSTEM=" + rows[1].split()[1], flush=True)
    def observe(*args):
        return observed_unlinked_rows(*args, report=lambda n: print(
            "P2B_UNLINKED_GLOBAL_OPAQUE_ROWS=" + str(n), flush=True))
    exercise_unlinked("/var/db", observe,
                      lambda phase: print("P2B_UNLINKED_PHASE=" + phase, flush=True))
    print("P2B_UNLINKED_NATIVE_OBSERVATION=PASS_NAMED_FD_UNLINKED_FD_MMAP_ONLY_NO_MATCH", flush=True)
    print("P2B_UNLINKED_RECOVERY_AUTHORIZATION=NONE", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--native"]:
        native()
    elif sys.argv[1:] == ["--native-unlinked"]:
        native_unlinked()
    elif sys.argv[1:] in ([], ["--self-test"]):
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    else:
        raise SystemExit("usage: --self-test | --native | --native-unlinked")
