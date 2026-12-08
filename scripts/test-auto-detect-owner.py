#!/usr/bin/env python3
"""#1052 P2c focused read-only common owner and generation gate (portable S0).

A synthetic *sealed* fixture checks the verification protocol; a fixture does
not prove the actual source generator writes a map or that a real dvtws2 owns it.
"""
from __future__ import annotations

import importlib.util
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
import auto_detect_owner as owner_mod
from shared_apply_seal import SharedBundleError, create_seal
from shared_apply_operation import SharedOperationError
from auto_detect_epoch_receipts import EpochReceipts, ReceiptRefused
from auto_detect_queue import DurableInbox

EXE = owner_mod.CHILD_EXEC
MONITOR = owner_mod.MONITOR_EXEC
START = "Fri Nov 13 07:00:00 2026"
UID = os.geteuid()
OP_ID = "0123456789abcdef0123456789abcdef"
CANDIDATE = "b" * 64
BASE = "a" * 64
RAW = "/var/db/zapret2-restyle/auto-detect/inbox.txt"
DEBUG = "/var/db/zapret2-restyle/auto-detect/debug.log"
PID = 1733
MONITOR_PID = 1833


class FakePS:
    def __init__(self, args: str, child_pidfile: Path):
        self.args = args
        self.child_pidfile = child_pidfile
        self.birth = START
        self.monitor_exe = MONITOR
        self.extra = False
        self.stopped = False
        self.stopped_rows = "0 [kernel]\\n1 /sbin/init\\n77 /bin/ps\\n".replace("\\n", "\n")
        self.commands: list[list[str]] = []
        self.fail = False
        self.truncate_child_at = 0

    def __call__(self, argv, **_):
        self.commands.append(argv)
        if self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "")
        if "-A" in argv:
            if self.stopped:
                return subprocess.CompletedProcess(argv, 0, self.stopped_rows, "")
            lines = [f"{PID} {EXE} {self.args} --sockarg=0x200 --user=nobody"]
            if self.extra:
                lines.append(f"9999 {EXE} --port=9999")
            return subprocess.CompletedProcess(argv, 0, "\n".join(lines) + "\n", "")
        if str(PID) in argv:
            data = f"{self.birth} {EXE} {self.args} --sockarg=0x200 --user=nobody\n"
            if self.truncate_child_at:
                data = data[:self.truncate_child_at].rstrip("\n") + "\n"
        elif str(MONITOR_PID) in argv:
            data = (f"{self.birth} {self.monitor_exe} {self.child_pidfile} "
                    f"{Path(MONITOR).with_name('zapret_service.sh')} {EXE}\n")
        else:
            return subprocess.CompletedProcess(argv, 1, "", "")
        return subprocess.CompletedProcess(argv, 0, data, "")


class FakeArgvSysctl:
    """Fixture preserves kernel NUL boundaries past ps text truncation."""

    def __init__(self, argv):
        self.raw = b"\x00".join(x.encode("utf-8") for x in argv) + b"\x00"

    def __call__(self, mib, miblen, pointer, length_ptr, new_ptr, new_len):
        assert miblen == 4 and list(mib) == [1, 14, 7, PID]
        n = ctypes.cast(length_ptr, ctypes.POINTER(ctypes.c_size_t))
        if pointer is None:
            n[0] = len(self.raw)
        else:
            if n[0] < len(self.raw):
                ctypes.set_errno(errno.ENOMEM)
                return -1
            ctypes.memmove(pointer, self.raw, len(self.raw))
            n[0] = len(self.raw)
        return 0


class OwnerGenerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.journal = root / "journal"
        self.journal.mkdir(mode=0o700)
        self.work_root = root / "work"
        self.work_root.mkdir(mode=0o700)
        self.work = self.work_root / OP_ID
        self.work.mkdir(mode=0o700)
        self.release = self.work / "release"
        self.release.mkdir(mode=0o700)
        self.active = root / "active"
        self.active.mkdir(mode=0o700)
        self.run = root / "run"
        self.run.mkdir(mode=0o700)
        self.child = self.run / "dvtws2.pid"
        self.monitor = self.run / "monitor.pid"
        self._write(self.child, f"{PID}\n")
        self._write(self.monitor, f"{MONITOR_PID}\n")
        self.argv = ("--port=989\n--lua-init=@/usr/local/etc/zapret2/lua/zapret-lib.lua\n"
                     "--filter-tcp=443\n--hostlist=/usr/local/etc/zapret2/ipset/youtube.txt\n"
                     "--new\n--filter-tcp=443\n"
                     f"--hostlist-auto={RAW}\n"
                     f"--hostlist-auto-debug={DEBUG}\n"
                     "--hostlist-auto-retrans-reset=0\n")
        self.map = {
            "schema": 2, "generation": OP_ID,
            "evidence": "ORIGINAL_SHARED_GENERATOR_CAPTURE",
            "owner_operation_id": OP_ID, "owner_candidate_sha256": CANDIDATE,
            "final_args_sha256": __import__("hashlib").sha256(self.argv.encode()).hexdigest(),
            "mode": "auto", "raw_path": RAW, "debug_path": DEBUG,
            "observer_native_number": 2,
            "profiles": [
                {"native_number": 1, "status": "known-hostlist", "hostlist": "youtube"},
                {"native_number": 2, "status": "observer", "hostlist": None},
                {"native_number": 0, "status": "unknown-native-default", "hostlist": None},
            ],
        }
        self.record = {
            "schema": 1, "phase": "committed",
            "detail": {"id": OP_ID, "page": "strategies", "base": BASE,
                       "candidate": CANDIDATE, "changed_fields": []},
        }
        self._write(self.journal / "operation.json", json.dumps(self.record) + "\n")
        self._write(self.work / "candidate.xml", "<root/>\n")
        self._write(self.work / "plan.json",
                    json.dumps({"page": "strategies", "dependencies": BASE,
                                "changed_fields": []}) + "\n")
        self.ps = FakePS(" ".join(self.argv.split()), self.child)
        self.refresh()

    @staticmethod
    def _write(path, data):
        path.write_text(data, encoding="utf-8")
        path.chmod(0o600)

    def refresh(self):
        self._write(self.release / "dvtws.args", self.argv)
        self._write(self.release / owner_mod.MAP_NAME, json.dumps(self.map) + "\n")
        for name in ("dvtws.args", owner_mod.MAP_NAME):
            shutil.copyfile(self.release / name, self.active / name)
            (self.active / name).chmod(0o600)
        seal = self.work / "bundle-seal.json"
        if seal.exists():
            seal.unlink()
        create_seal(self.work, owner=UID)
        self.ps.args = " ".join(self.argv.split())

    def witness(self, *, epoch_finalizing_operation=None,
                reviewed_operation=None, learning_schema3=False,
                pending_found_record=None, pending_ordinary_record=None,
                bound_staged_record=None, managed_learning=False, managed_terminal_record=None):
        return owner_mod._attest_core(
            journal=self.journal, work_root=self.work_root, active=self.active,
            child_pidfile=self.child, monitor_pidfile=self.monitor,
            runner=self.ps, owner_uid=UID,
            epoch_finalizing_operation=epoch_finalizing_operation,
            reviewed_operation=reviewed_operation,
            pending_found_record=pending_found_record,
            pending_ordinary_record=pending_ordinary_record,
            bound_staged_record=bound_staged_record,
            learning_schema3=learning_schema3, managed_learning=managed_learning,
            **({} if managed_terminal_record is None else {"managed_terminal_record": managed_terminal_record}),
            argv_reader=lambda pid: [EXE, *self.ps.args.split(),
                                     "--sockarg=0x200", "--user=nobody"],
        )

    def refuses(self):
        with self.assertRaises((owner_mod.GenerationRefused, SharedBundleError,
                                SharedOperationError, ValueError, OSError)):
            self.witness()

    def test_qualified_synthetic_owner_and_source_profiles(self):
        proof = self.witness()
        self.assertEqual(proof.owner.pid, PID)
        self.assertEqual(proof.owner.started, START)
        self.assertEqual(proof.generation, OP_ID)
        self.assertEqual(proof.observer_native_number, 2)
        self.assertEqual(proof.profiles[0], (1, "known-hostlist", "youtube"))
        self.assertTrue(any("-A" in cmd for cmd in self.ps.commands))

    def test_uncommitted_journal_or_owner_change_refused(self):
        self.record["phase"] = "activated"
        self._write(self.journal / "operation.json", json.dumps(self.record))
        self.refuses()
        self.record["phase"] = "committed"
        self.record["detail"]["candidate"] = "c" * 64
        self._write(self.journal / "operation.json", json.dumps(self.record))
        self.refuses()

    def test_seal_tampering_and_active_copy_refused(self):
        with (self.release / owner_mod.MAP_NAME).open("a") as file:
            file.write(" ")
        self.refuses()
        self.refresh()
        self._write(self.active / "dvtws.args", "--port=other\n")
        self.refuses()

    def test_pid_reuse_or_wrong_argv_refused(self):
        self.ps.birth = "Fri Nov 13 07:01:00 2026"
        # An internally consistent newer birth can only be accepted if the
        # original launch record pinned it; P2c currently cannot know it.
        self.ps.args += " --unknown"
        self.refuses()
        self.ps.args = "--port=989"
        self.refuses()

    def test_foreign_engine_and_lost_monitor_refused(self):
        self.ps.extra = True
        self.refuses()
        self.ps.extra = False
        self.ps.monitor_exe = "/tmp/foreign-monitor"
        self.refuses()

    def test_exact_native_freebsd_shebang_monitor_and_foreign_argv_refusal(self):
        # The real OPNsense monitor is a #!/bin/sh script started via
        # /usr/sbin/daemon -f. Its ps(1) argv can start with /bin/sh.
        self.ps.monitor_exe = "/bin/sh " + MONITOR
        self.assertEqual(self.witness().operation_id, OP_ID)
        # Exact executable, callback, child PIDfile and child binary still
        # matter. No shell -c, alternate interpreter, or trailing tokens.
        for foreign in (
            "/bin/sh -c " + MONITOR,
            "/usr/bin/env sh " + MONITOR,
            "/bin/sh " + MONITOR + " --foreign",
            "/bin/sh /tmp/foreign-monitor",
        ):
            self.ps.monitor_exe = foreign
            self.refuses()
        self.ps.monitor_exe = "/bin/sh " + MONITOR
        self.ps.child_pidfile = self.run / "other-child.pid"
        self.refuses()

    def test_missing_map_or_map_from_other_generation_refused(self):
        (self.active / owner_mod.MAP_NAME).unlink()
        self.refuses()
        self.map["generation"] = "f" * 32
        self.refresh()
        self.refuses()

    def test_ambiguous_profiles_or_import_refused(self):
        self.map["profiles"][0]["status"] = "excluded-ipset"
        self.refresh()
        self.refuses()
        self.map["profiles"][0]["status"] = "known-hostlist"
        self.map["profiles"].insert(1, {"native_number": 1, "status": "known-hostlist", "hostlist": "user"})
        self.refresh()
        self.refuses()

    def test_mismatched_auto_paths_and_unsafe_observer_refused(self):
        self.map["raw_path"] += ".changed"
        self.refresh()
        self.refuses()
        self.map["raw_path"] = RAW
        self.argv += "--lua-desync=fake\n"
        self.map["final_args_sha256"] = __import__("hashlib").sha256(self.argv.encode()).hexdigest()
        self.refresh()
        self.refuses()

    def test_corrupt_or_unrecognized_producer_metadata_refused(self):
        self.map["evidence"] = "P0_DETACHED_GENERATOR_ONLY"
        self.refresh()
        self.refuses()
        self.map["evidence"] = "ORIGINAL_SHARED_GENERATOR_CAPTURE"
        self.map["observer_native_number"] = 1
        self.refresh()
        self.refuses()

    def test_epoch_finalizing_is_not_a_public_current_owner(self):
        self.record["phase"] = "epoch-finalizing"
        self._write(self.journal / "operation.json", json.dumps(self.record))
        self.refuses()  # ordinary P2c / minute worker cannot accept it
        proof = self.witness(epoch_finalizing_operation=OP_ID)
        self.assertEqual(proof.generation, OP_ID)
        self.assertEqual(proof.owner.pid, PID)
        with self.assertRaises(owner_mod.GenerationRefused):
            self.witness(epoch_finalizing_operation="f" * 32)
        self.record["phase"] = "activated"
        self._write(self.journal / "operation.json", json.dumps(self.record))
        with self.assertRaises(owner_mod.GenerationRefused):
            self.witness(epoch_finalizing_operation=OP_ID)
        self.record["phase"] = "committed"
        self._write(self.journal / "operation.json", json.dumps(self.record))
        with self.assertRaises(owner_mod.GenerationRefused):
            self.witness(epoch_finalizing_operation=OP_ID)
        self.assertEqual(self.witness().generation, OP_ID)

    def test_schema3_uses_the_same_exact_original_process_attester(self):
        """Only the map validator is stubbed; full FD9/native owner path runs.

        A separate real-generator fixture verifies the actual schema3
        attribution. This test ensures schema3 CANNOT bypass original
        journal, sealed bundle, active files, argv, PID/birth and census.
        """
        from auto_detect_origin_map import ORIGIN_FILE
        source = '{"schema":1,"evidence":"source-only"}\n'
        original = "--port=989\n--filter-tcp=443\n"
        self._write(self.release / "dvtws.original.args", original)
        self._write(self.release / ORIGIN_FILE, source)
        self._write(self.active / "dvtws.original.args", original)
        self._write(self.active / ORIGIN_FILE, source)
        self.argv = self.argv.replace(
            f"--hostlist-auto={RAW}",
            "--hostlist-auto=/var/db/zapret2-restyle/auto-detect/"
            f"learning-{OP_ID}-2.txt")
        self.map = {
            "schema": 3, "activation_authorized": True,
            "generation": OP_ID, "evidence": owner_mod.LEARNING_ACTIVE,
            "native_test": "fixture-only",
        }
        self.refresh()
        self.record["phase"] = "epoch-finalizing"
        self._write(self.journal / "operation.json", json.dumps(self.record))
        learning = (
            (2, "youtube", "/var/db/zapret2-restyle/auto-detect/"
             f"learning-{OP_ID}-2.txt"),
        )
        with patch.object(owner_mod, "_valid_learning_active",
                          return_value=learning) as verified:
            proof = self.witness(
                epoch_finalizing_operation=OP_ID, learning_schema3=True)
            self.assertIsInstance(proof, owner_mod.LearningGenerationProof)
            self.assertEqual(proof.owner.pid, PID)
            self.assertEqual(proof.owner.started, START)
            self.assertEqual(proof.generation, OP_ID)
            self.assertEqual(proof.learning, learning)
            self.assertEqual(proof.native_map_sha256,
                             hashlib.sha256((self.release / owner_mod.MAP_NAME).
                                            read_bytes()).hexdigest())
            self.assertEqual(proof.final_args_sha256,
                             hashlib.sha256(self.argv.encode()).hexdigest())
            self.assertTrue(verified.called)
            self.assertTrue(any("-A" in cmd for cmd in self.ps.commands))
            # Legacy schema2 cannot take this exact schema3 runtime owner.
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(epoch_finalizing_operation=OP_ID)
            # Genuine exact-PID reuse, wrong full argv, foreign engine,
            # wrong original source and broken supervisor still refuse.
            self.ps.birth = "Sat Nov 14 07:00:00 2026"
            self.ps.args += " --unknown"
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(
                    epoch_finalizing_operation=OP_ID, learning_schema3=True)
            self.ps.birth = START
            self.ps.args = " ".join(self.argv.split())
            self.ps.extra = True
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(
                    epoch_finalizing_operation=OP_ID, learning_schema3=True)
            self.ps.extra = False
            self._write(self.active / ORIGIN_FILE,
                        '{"schema":1,"unexpected":true}')
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(
                    epoch_finalizing_operation=OP_ID, learning_schema3=True)
            self._write(self.active / ORIGIN_FILE, source)
            self.assertEqual(
                self.witness(
                    epoch_finalizing_operation=OP_ID,
                    learning_schema3=True), proof)
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(
                    reviewed_operation=OP_ID, learning_schema3=True)

    def test_managed_learning_terminal_physical_owner_is_not_logical_config(self):
        import stat
        from auto_detect_origin_map import ORIGIN_FILE
        from managed_inode_barrier import _payload
        from neutral_shared_apply_source_gate import LearningSingleEditPreimage
        from shared_apply_operation import _managed_learning_intent
        source = '{"schema":1,"evidence":"source-only"}\n'
        original = "--port=989\n--filter-tcp=443\n"
        for path in (self.release,self.active):
            self._write(path/"dvtws.original.args",original)
            self._write(path/ORIGIN_FILE,source)
        self.map = dict(schema=3,generation=OP_ID,activation_authorized=True,
                        evidence=owner_mod.LEARNING_ACTIVE)
        self.refresh()
        prior = self.record["detail"]
        detail = dict(id="d"*32,page="strategies",base=prior["candidate"],
                      candidate="e"*64,changed_fields=["hostlist.youtubedomains"])
        successor = self.work_root/detail["id"]
        shutil.copytree(self.work,successor)
        (successor/"bundle-seal.json").unlink()
        self._write(successor/"candidate.xml","<root>new logical config</root>\n")
        self._write(successor/"plan.json",json.dumps(dict(page="strategies",dependencies=detail["base"],
                                             changed_fields=detail["changed_fields"])))
        self._write(successor/"release"/owner_mod.MAP_NAME,json.dumps(dict(self.map,generation=detail["id"])))
        create_seal(successor,owner=UID)
        def manifest(owner):
            return dict(schema=2,generation=owner["id"],candidate_sha256=owner["candidate"],
                        root_sha256="f"*64,seal_sha256=hashlib.sha256(
                            (self.work_root/owner["id"]/"bundle-seal.json").read_bytes()).hexdigest())
        prepared=dict(schema=1,phase="prepared",detail=detail,previous=prior,
                      manifest=manifest(detail),previous_manifest=manifest(prior))
        def identity(inode, ctime=1, mtime=1, filemode=stat.S_IFREG|0o600, links=1):
            return [1,inode,ctime,mtime,7,filemode,UID,os.getegid(),links]
        edit=LearningSingleEditPreimage(OP_ID,prior["candidate"],prepared["previous_manifest"]["seal_sha256"],
            detail["id"],detail["candidate"],prepared["manifest"]["seal_sha256"],"1"*64,"2"*64,
            (("managed/hostlist-youtube.txt","3"*64),("managed/hostlist-user.txt","4"*64)),
            (("user","5"*64),("youtube","6"*64)),"hostlist-youtube.txt","3"*64,"7"*64,
            tuple(identity(11)),tuple(identity(12)))
        row=_managed_learning_intent(prepared,edit,running_sha256="8"*64,
                                    epoch_sha256="9"*64,ack_anchor=(1,"0"*64))
        token=".auto-detect-"+"a"*32+".tmp"
        row.update(ready=dict(device=1,inode=13,mtime_ns=2,size=7,sha256=edit.after_sha256,temp=token),
                   barrier=dict(directory=identity(14,filemode=stat.S_IFDIR|0o700,links=2),
                                record=identity(15),sha256=hashlib.sha256(_payload(token)).hexdigest()),
                   installed=identity(13,ctime=3,mtime=2))
        terminal=dict(prepared,phase="committed",managed_learning_terminal=row)
        learning=((2,"youtube","/var/db/zapret2-restyle/auto-detect/learning-"+OP_ID+"-2.txt"),)
        def verify_pins(*,record,parent,owner_uid):
            self.assertEqual(parent,self.work_root)
            self.assertEqual(owner_uid,UID)
            for k,owner in (("manifest","detail"),("previous_manifest","previous")):
                work=parent/record[owner]["id"]
                owner_mod.verify_seal(work,owner=UID)
                if hashlib.sha256((work/"bundle-seal.json").read_bytes()).hexdigest()!=record[k]["seal_sha256"]:
                    raise owner_mod.GenerationRefused("fixture root pin changed")
        with patch.object(owner_mod,"_valid_learning_active",return_value=learning) as mapping, \
             patch("neutral_root_stage.verify_original_operation_pins",side_effect=verify_pins) as pins:
            before=self.witness(learning_schema3=True)
            self._write(self.journal/"operation.json",json.dumps(terminal))
            def run(record=terminal,**kw):
                return self.witness(learning_schema3=True,managed_terminal_record=record,**kw)
            self.assertEqual(run(),before)
            self.assertEqual(pins.call_count,2)
            self.assertEqual(mapping.call_args.args[1],prior)
            with self.assertRaises((owner_mod.GenerationRefused,SharedOperationError)):
                self.witness(learning_schema3=True)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(self.record)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(reviewed_operation=OP_ID)
            self.ps.birth="Sat Nov 14 07:00:00 2026"
            self.ps.args += " --foreign"
            with self.assertRaises(owner_mod.GenerationRefused):
                run()
            self.ps.birth=START
            self.ps.args=" ".join(self.argv.split())
            self._write(successor/"candidate.xml","<root>foreign</root>\n")
            with self.assertRaises(SharedBundleError):
                run()
            self._write(successor/"candidate.xml","<root>new logical config</root>\n")
            self.assertEqual(run(),before)

    def test_schema3_committed_original_fd9_running_owner_gate(self):
        """Running P2c uses original terminal owner; never epoch-finalizing.

        The full process check is the existing original _attest_core with
        a stubbed schema3 map validator; the wrapper independently insists
        on FreeBSD root and the existing lifecycle FD9.
        """
        from auto_detect_origin_map import ORIGIN_FILE
        self._write(self.release / "dvtws.original.args", "--port=989\n")
        self._write(self.active / "dvtws.original.args", "--port=989\n")
        self._write(self.release / ORIGIN_FILE, "{}\n")
        self._write(self.active / ORIGIN_FILE, "{}\n")
        learning = ((2, "youtube", "/var/db/zapret2-restyle/auto-detect/"
                     f"learning-{OP_ID}-2.txt"),)
        self.map = {"schema": 3, "activation_authorized": True,
                    "generation": OP_ID, "evidence": owner_mod.LEARNING_ACTIVE}
        self.refresh()
        with patch.object(owner_mod, "_valid_learning_active",
                          return_value=learning):
            confirmed = self.witness(learning_schema3=True)
            self.assertIsInstance(confirmed, owner_mod.LearningGenerationProof)
            self.assertEqual(confirmed.learning, learning)
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness()
            for phase in ("mutating", "epoch-finalizing"):
                self.record["phase"] = phase
                self._write(self.journal / "operation.json",
                            json.dumps(self.record) + "\n")
                with self.assertRaises(
                        (owner_mod.GenerationRefused, SharedOperationError)):
                    self.witness(learning_schema3=True)
            self.record["phase"] = "committed"
            self._write(self.journal / "operation.json",
                        json.dumps(self.record) + "\n")
            self.assertEqual(self.witness(learning_schema3=True), confirmed)
            # Same actual sealed fixture, now a pending successor in the
            # one original journal. The private comparison may inspect the
            # previous owner; the public worker must still refuse.
            from shared_apply_operation import FOUND_KIND, FOUND_NAMES
            successor = "f" * 32
            def pin(detail):
                return dict(schema=2, generation=detail["id"],
                            root_sha256="c" * 64, seal_sha256="d" * 64,
                            candidate_sha256=detail["candidate"])
            prior = self.record["detail"]
            detail = dict(id=successor, page="strategies", base=CANDIDATE,
                          candidate="e" * 64, changed_fields=[])
            pending = dict(schema=1, phase="prepared", detail=detail,
                           previous=prior, manifest=pin(detail),
                           previous_manifest=pin(prior),
                           found=dict(schema=1, kind=FOUND_KIND,
                                      plan_sha256="a" * 64,
                                      sources=list(FOUND_NAMES)))
            self._write(self.journal / "operation.json", json.dumps(pending))
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(learning_schema3=True)
            self.assertEqual(self.witness(learning_schema3=True,
                                          pending_found_record=pending), confirmed)
            wrong = {**pending, "detail": {**detail, "id": "9" * 32}}
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(learning_schema3=True, pending_found_record=wrong)
            # Ordinary PREPARED may inspect the same old learning owner,
            # including a schema1 (List/All) successor. No worker authority.
            ordinary = {key: value for key, value in pending.items() if key != "found"}
            with self.assertRaises(owner_mod.GenerationRefused):
                self.witness(learning_schema3=True, pending_ordinary_record=ordinary)
            for schema in (1, 2):
                current = {**ordinary, "manifest": {**ordinary["manifest"], "schema": schema}}
                self._write(self.journal / "operation.json", json.dumps(current))
                self.assertEqual(self.witness(learning_schema3=True,
                                              pending_ordinary_record=current), confirmed)
                for scope in ({}, {"pending_found_record": current},
                              {"pending_ordinary_record": current, "pending_found_record": current},
                              {"pending_ordinary_record": current, "bound_staged_record": current},
                              {"pending_ordinary_record": current, "epoch_finalizing_operation": OP_ID},
                              {"pending_ordinary_record": current, "reviewed_operation": OP_ID}):
                    with self.assertRaises(owner_mod.GenerationRefused):
                        self.witness(learning_schema3=True, **scope)
                with self.assertRaises(owner_mod.GenerationRefused):
                    self.witness(pending_ordinary_record=current)
                stale = {**current, "phase": "activated"}
                with self.assertRaises(owner_mod.GenerationRefused):
                    self.witness(learning_schema3=True, pending_ordinary_record=stale)
            # Private managed-writing scope retains the exact prior epoch;
            # the public worker and ordinary PREPARED attester still refuse.
            from shared_apply_operation import _validate_record
            managed = {**ordinary, "phase":"managed-writing",
                "detail":{**detail,"changed_fields":["hostlist.youtubedomains"]},
                "managed":{"name":"hostlist-youtube.txt","before_sha256":"1"*64,
                    "after_sha256":"2"*64,"running_sha256":"3"*64,
                    "before_identity":[1,2,3,4,5,0o100600,UID,0,1],
                    "learning":{"schema":1,"epoch_sha256":"4"*64,
                        "ack_sequence":0,"ack_sha256":"4"*64,
                        "before_tree_sha256":"5"*64,"after_tree_sha256":"6"*64,
                        "acked_postimages":[["managed/hostlist-youtube.txt","1"*64],
                            ["managed/hostlist-user.txt","7"*64]],
                        "owned_source_sha256":[["user","8"*64],["youtube","9"*64]],
                        "candidate_identity":[1,20,3,4,5,0o100600,UID,0,1]}}}
            _validate_record(managed)
            self._write(self.journal / "operation.json",json.dumps(managed))
            self.assertEqual(self.witness(learning_schema3=True,
                pending_ordinary_record=managed,managed_learning=True),confirmed)
            for scope in ({}, {"pending_ordinary_record":managed},
                          {"pending_ordinary_record":managed,"managed_learning":True,
                           "pending_found_record":managed},
                          {"pending_ordinary_record":ordinary,"managed_learning":True}):
                with self.assertRaises(owner_mod.GenerationRefused):
                    self.witness(learning_schema3=True,**scope)
            with patch.object(owner_mod,"_attest_prepared_learning_predecessor",
                    return_value=(confirmed,"4"*64)) as wrapper:
                self.assertEqual(owner_mod.attest_managed_learning_predecessor(managed,4),
                                 (confirmed,"4"*64))
                wrapper.assert_called_once_with(managed,4,ordinary=True,managed_learning=True)
                wrapper.return_value=(confirmed,"0"*64)
                with self.assertRaises(owner_mod.GenerationRefused):
                    owner_mod.attest_managed_learning_predecessor(managed,4)
                with self.assertRaises(owner_mod.GenerationRefused):
                    owner_mod.attest_managed_learning_predecessor(ordinary,4)
            self._write(self.journal / "operation.json",
                        json.dumps(self.record) + "\n")
        with patch.object(owner_mod.sys, "platform", "linux"):
            with self.assertRaises(owner_mod.GenerationRefused):
                owner_mod.attest_learning_running_generation()
        with patch.object(owner_mod.sys, "platform", "freebsd15"):
            with patch.object(owner_mod.os, "geteuid", return_value=0):
                with patch("voice_ipfw_adapter.require_lifecycle_lock") as held:
                    with patch.object(owner_mod, "_attest_core",
                                      return_value=confirmed) as core:
                        self.assertEqual(
                            owner_mod.attest_learning_running_generation(),
                            confirmed)
                        self.assertTrue(held.called)
                        self.assertTrue(
                            core.call_args.kwargs["learning_schema3"])
                        self.assertNotIn(
                            "epoch_finalizing_operation",
                            core.call_args.kwargs)
                        core.return_value = object()
                        with self.assertRaises(owner_mod.GenerationRefused):
                            owner_mod.attest_learning_running_generation()
                        held.side_effect = RuntimeError("FD9_missing")
                        with self.assertRaises(RuntimeError):
                            owner_mod.attest_learning_running_generation()

    def test_prepared_ordinary_learning_epoch_private_wrapper(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from auto_detect_epoch_receipts import _canonical
        prior = {"id": OP_ID, "candidate": CANDIDATE}
        record = {"phase": "prepared", "previous": prior}
        proof = owner_mod.LearningGenerationProof(
            owner_mod.OwnerToken(PID, START, EXE), OP_ID, OP_ID, CANDIDATE,
            "c" * 64, "d" * 64, ())
        epoch = {"generation": OP_ID, "files": []}
        with ExitStack() as stack:
            stack.enter_context(patch.object(owner_mod.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(owner_mod.os, "geteuid", return_value=0))
            held = stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            config = stack.enter_context(patch(
                "auto_detect_original_lock_handoff.assert_inherited_config_fd"))
            pins = stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            core = stack.enter_context(patch.object(owner_mod, "_attest_core", return_value=proof))
            store = stack.enter_context(patch.object(owner_mod, "SharedApplyOperation",
                return_value=Mock(read=Mock(return_value=record))))
            receipts = stack.enter_context(patch("auto_detect_epoch_receipts.EpochReceipts"))
            verify = receipts.return_value.verify_learning_stopped_epoch
            verify.return_value = epoch
            run = owner_mod.attest_prepared_ordinary_learning_predecessor
            self.assertEqual(run(record, 4),
                             (proof, hashlib.sha256(_canonical(epoch)).hexdigest()))
            self.assertEqual(core.call_count, 2)
            self.assertEqual(pins.call_count, 3)
            self.assertEqual(held.call_count, 3)
            self.assertEqual(config.call_count, 3)
            self.assertEqual(core.call_args.kwargs["pending_ordinary_record"], record)
            self.assertNotIn("pending_found_record", core.call_args.kwargs)
            core.reset_mock()
            for invalid, fd in ((record, 9), (record, 2), ({**record, "found": {}}, 4)):
                with self.assertRaises(owner_mod.GenerationRefused):
                    run(invalid, fd)
            core.assert_not_called()
            with self.assertRaises(owner_mod.GenerationRefused):
                owner_mod.attest_prepared_found_learning_predecessor(record, 4)
            core.assert_not_called()
            verify.side_effect = (epoch, {**epoch, "generation": "f" * 32})
            with self.assertRaises(owner_mod.GenerationRefused):
                run(record, 4)
            verify.side_effect = None
            pins.side_effect = (None, None, ValueError("pin changed"))
            with self.assertRaises(owner_mod.GenerationRefused):
                run(record, 4)
            pins.side_effect = None
            store.return_value.read.return_value = {**record, "phase": "activated"}
            with self.assertRaises(owner_mod.GenerationRefused):
                run(record, 4)

    def test_managed_learning_reads_actual_held_config_base(self):
        from contextlib import ExitStack
        import fcntl
        from unittest.mock import Mock
        from auto_detect_epoch_receipts import _canonical
        from auto_detect_original_lock_handoff import assert_inherited_config_fd
        xml = ('<opnsense><OPNsense><Zapret><general><enabled>1</enabled></general>'
               '<hostlist><mode>auto</mode><youtubedomains>example.org</youtubedomains>'
               '</hostlist></Zapret></OPNsense></opnsense>')
        self._write(self.work / "candidate.xml", xml)
        self.refresh()
        seal = (self.work / "bundle-seal.json").read_bytes()
        record = {"phase": "managed-writing", "previous": {"id": OP_ID},
                  "previous_manifest": {"seal_sha256": hashlib.sha256(seal).hexdigest()}}
        proof = owner_mod.LearningGenerationProof(
            owner_mod.OwnerToken(PID, START, EXE), OP_ID, OP_ID, CANDIDATE,
            "c" * 64, "d" * 64, ())
        epoch = {"generation": OP_ID, "files": []}
        live = self.journal.parent / "config.xml"
        self._write(live, xml)
        with ExitStack() as stack:
            fd = stack.enter_context(live.open("r+b")).fileno()
            fcntl.flock(fd, fcntl.LOCK_EX)
            stack.enter_context(patch.object(owner_mod.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(owner_mod.os, "geteuid", return_value=0))
            stack.enter_context(patch.object(owner_mod, "WORK", self.work_root))
            secure = owner_mod._secure_bytes
            stack.enter_context(patch.object(owner_mod, "_secure_bytes",
                side_effect=lambda path, limit, uid: secure(path, limit, UID)))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd",
                side_effect=lambda n, p, **kw: assert_inherited_config_fd(n, live, owner_uid=UID)))
            stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            stack.enter_context(patch.object(owner_mod, "SharedApplyOperation",
                return_value=Mock(read=Mock(return_value=record))))
            core = stack.enter_context(patch.object(owner_mod, "_attest_core", return_value=proof))
            receipts = stack.enter_context(patch("auto_detect_epoch_receipts.EpochReceipts"))
            verify = receipts.return_value.verify_learning_stopped_epoch
            verify.return_value = epoch
            def run():
                return owner_mod._attest_prepared_learning_predecessor(
                    record, fd, ordinary=True, managed_learning=True)
            expected = (proof, hashlib.sha256(_canonical(epoch)).hexdigest())
            self.assertEqual(run(), expected)
            self._write(live, xml.replace('example.org', 'foreign.net'))
            core.reset_mock()
            with self.assertRaises(owner_mod.GenerationRefused):
                run()
            core.assert_not_called()
            self._write(live, xml)
            self.assertEqual(run(), expected)
            def race(*args, **kwargs):
                self._write(live, xml.replace('example.org', 'foreign.net'))
                return epoch
            verify.side_effect = race
            with self.assertRaises(owner_mod.GenerationRefused):
                run()
            verify.side_effect = None
            self._write(live, xml)
            self.assertEqual(run(), expected)
            with live.open('rb') as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_managed_learning_saved_config_keeps_physical_owner(self):
        import fcntl
        import stat
        from contextlib import ExitStack
        from auto_detect_epoch_receipts import _canonical
        from auto_detect_origin_map import ORIGIN_FILE
        from auto_detect_original_lock_handoff import assert_inherited_config_fd
        from managed_inode_barrier import _payload
        from neutral_shared_apply_source_gate import LearningSingleEditPreimage
        from shared_apply_operation import SharedApplyOperation, _managed_learning_intent
        base_xml = ('<opnsense><OPNsense><Zapret><general><enabled>1</enabled></general>'
                    '<hostlist><mode>auto</mode><youtubedomains>old.example</youtubedomains>'
                    '</hostlist></Zapret></OPNsense></opnsense>')
        saved_xml = base_xml.replace('old.example', 'new.example')
        self._write(self.work/'candidate.xml',base_xml)
        for path in (self.release,self.active):
            self._write(path/'dvtws.original.args','--port=989\n')
            self._write(path/ORIGIN_FILE,'{"schema":1}\n')
        self.map = dict(schema=3,generation=OP_ID,activation_authorized=True,
                        evidence=owner_mod.LEARNING_ACTIVE)
        self.refresh()
        prior = self.record['detail']
        detail = dict(id='d'*32,page='strategies',base=prior['candidate'],candidate='e'*64,
                      changed_fields=['hostlist.youtubedomains'])
        successor = self.work_root/detail['id']
        shutil.copytree(self.work,successor)
        (successor/'bundle-seal.json').unlink()
        self._write(successor/'candidate.xml',saved_xml)
        self._write(successor/'plan.json',json.dumps(dict(page='strategies',dependencies=detail['base'],
                                                        changed_fields=detail['changed_fields'])))
        create_seal(successor,owner=UID)
        def manifest(owner):
            return dict(schema=2,generation=owner['id'],candidate_sha256=owner['candidate'],
                        root_sha256='f'*64,seal_sha256=hashlib.sha256(
                            (self.work_root/owner['id']/'bundle-seal.json').read_bytes()).hexdigest())
        prepared = dict(schema=1,phase='prepared',detail=detail,previous=prior,
                        manifest=manifest(detail),previous_manifest=manifest(prior))
        def identity(inode, ctime=1, mtime=1, filemode=stat.S_IFREG|0o600, links=1):
            return [1,inode,ctime,mtime,7,filemode,UID,os.getegid(),links]
        epoch = dict(generation=OP_ID,files=[])
        epoch_sha = hashlib.sha256(_canonical(epoch)).hexdigest()
        edit = LearningSingleEditPreimage(OP_ID,prior['candidate'],prepared['previous_manifest']['seal_sha256'],
            detail['id'],detail['candidate'],prepared['manifest']['seal_sha256'],'1'*64,'2'*64,
            (('managed/hostlist-youtube.txt','3'*64),('managed/hostlist-user.txt','4'*64)),
            (('user','5'*64),('youtube','6'*64)),'hostlist-youtube.txt','3'*64,'7'*64,
            tuple(identity(11)),tuple(identity(12)))
        row = _managed_learning_intent(prepared,edit,running_sha256='8'*64,
                                      epoch_sha256=epoch_sha,ack_anchor=(0,epoch_sha))
        token = '.auto-detect-'+'a'*32+'.tmp'
        row.update(ready=dict(device=1,inode=13,mtime_ns=2,size=7,sha256=edit.after_sha256,temp=token),
                   barrier=dict(directory=identity(14,filemode=stat.S_IFDIR|0o700,links=2),
                                record=identity(15),sha256=hashlib.sha256(_payload(token)).hexdigest()),
                   installed=identity(13,ctime=3,mtime=2))
        writing = dict(prepared,phase='managed-writing',managed=row)
        saving = dict(writing,phase='managed-config-saving')
        live = self.journal.parent/'config.xml'
        self._write(live,base_xml)
        store = SharedApplyOperation(self.journal,owner=UID)
        store._persist_record(writing)
        core = owner_mod._attest_core
        with ExitStack() as stack:
            fd = stack.enter_context(live.open('r+b')).fileno()
            fcntl.flock(fd,fcntl.LOCK_EX)
            stack.enter_context(patch.object(owner_mod.sys,'platform','freebsd15'))
            stack.enter_context(patch.object(owner_mod.os,'geteuid',return_value=0))
            stack.enter_context(patch.object(owner_mod,'WORK',self.work_root))
            secure = owner_mod._secure_bytes
            stack.enter_context(patch.object(owner_mod,'_secure_bytes',
                side_effect=lambda path,limit,uid:secure(path,limit,UID)))
            stack.enter_context(patch('voice_ipfw_adapter.require_lifecycle_lock'))
            stack.enter_context(patch('auto_detect_original_lock_handoff.assert_inherited_config_fd',
                side_effect=lambda n,p,**kw:assert_inherited_config_fd(n,live,owner_uid=UID)))
            stack.enter_context(patch('neutral_root_stage.verify_original_operation_pins'))
            stack.enter_context(patch.object(owner_mod,'SharedApplyOperation',return_value=store))
            stack.enter_context(patch.object(owner_mod,'_valid_learning_active',return_value=()))
            def physical(**kw):
                return core(**dict(kw,journal=self.journal,work_root=self.work_root,active=self.active,
                    child_pidfile=self.child,monitor_pidfile=self.monitor,runner=self.ps,owner_uid=UID,
                    argv_reader=lambda pid:[EXE,*self.ps.args.split(),'--sockarg=0x200','--user=nobody']))
            stack.enter_context(patch.object(owner_mod,'_attest_core',side_effect=physical))
            verify = stack.enter_context(patch('auto_detect_epoch_receipts.EpochReceipts')).return_value.verify_learning_stopped_epoch
            verify.return_value = epoch
            run = owner_mod.attest_managed_learning_predecessor
            before = run(writing,fd)
            self.assertEqual(before[0].generation,OP_ID)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(writing,fd,saved=True)
            self.assertEqual(store._checkpoint_managed_config(writing,saved=False,
                attest=lambda:run(writing,fd)==before,shared_work_parent=self.work_root,
                managed_learning=True),saving)
            def confirm():
                return store._checkpoint_managed_config(saving,saved=True,
                    attest=lambda:run(saving,fd,saved=True)==before,
                    shared_work_parent=self.work_root,managed_learning=True)
            with self.assertRaises(owner_mod.GenerationRefused):
                confirm()  # base is not a saved candidate
            self.assertEqual(store.read(),saving)
            self._write(live,saved_xml)
            self.assertEqual(run(saving,fd,saved=True),before)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd)
            self._write(live,saved_xml.replace('new.example','foreign.example'))
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd,saved=True)
            self._write(live,saved_xml)
            def race(*args,**kwargs):
                self._write(live,base_xml)
                return epoch
            verify.side_effect = race
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd,saved=True)
            verify.side_effect = None
            self._write(live,saved_xml)
            self._write(successor/'candidate.xml',base_xml)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd,saved=True)
            self._write(successor/'candidate.xml',saved_xml)
            self.assertEqual(run(saving,fd,saved=True),before)
            self.assertEqual(store.read(),saving)
            terminal = confirm()
            self.assertEqual(terminal['phase'],'committed')
            self.assertEqual(terminal['managed_learning_terminal'],row)
            self.assertEqual(store.read(),terminal)
            self.assertEqual(live.read_text(),saved_xml)
            # The existing held Config is the new logical image, but the
            # immutable producer epoch and process remain the predecessor.
            observe = owner_mod.attest_managed_learning_terminal
            self.assertEqual(observe(terminal,fd),before)
            self._write(live,base_xml)
            with self.assertRaises(owner_mod.GenerationRefused):
                observe(terminal,fd)
            self._write(live,saved_xml)
            verify.return_value = dict(epoch, generation='f'*32)
            with self.assertRaises(owner_mod.GenerationRefused):
                observe(terminal,fd)
            verify.return_value = epoch
            verify.side_effect = race
            with self.assertRaises(owner_mod.GenerationRefused):
                observe(terminal,fd)
            verify.side_effect = None
            self._write(live,saved_xml)
            for wrong in (9,True,2):
                with self.assertRaises(owner_mod.GenerationRefused):
                    observe(terminal,wrong)
            self.assertEqual(observe(terminal,fd),before)
            self.assertEqual(store.read(),terminal)
            with live.open('rb') as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_managed_learning_recovery_attests_saved_base_without_phase_substitution(self):
        import fcntl
        import stat
        from contextlib import ExitStack
        from auto_detect_epoch_receipts import _canonical
        from auto_detect_origin_map import ORIGIN_FILE
        from auto_detect_original_lock_handoff import assert_inherited_config_fd
        from managed_inode_barrier import _payload
        from neutral_shared_apply_source_gate import LearningSingleEditPreimage
        from shared_apply_operation import SharedApplyOperation, _managed_learning_intent
        base = ('<opnsense><OPNsense><Zapret><general><enabled>1</enabled></general>'
                '<hostlist><mode>auto</mode><youtubedomains>old.example</youtubedomains>'
                '</hostlist></Zapret></OPNsense></opnsense>')
        saved = base.replace('old.example', 'new.example')
        self._write(self.work/'candidate.xml',base)
        for path in (self.release,self.active):
            self._write(path/'dvtws.original.args','--port=989\n')
            self._write(path/ORIGIN_FILE,'{"schema":1}\n')
        self.map = dict(schema=3,generation=OP_ID,activation_authorized=True,
                        evidence=owner_mod.LEARNING_ACTIVE)
        self.refresh()
        prior = self.record['detail']
        detail = dict(id='d'*32,page='strategies',base=prior['candidate'],candidate='e'*64,
                      changed_fields=['hostlist.youtubedomains'])
        successor = self.work_root/detail['id']
        shutil.copytree(self.work,successor)
        (successor/'bundle-seal.json').unlink()
        self._write(successor/'candidate.xml',saved)
        self._write(successor/'plan.json',json.dumps(dict(page='strategies',dependencies=detail['base'],
                                                        changed_fields=detail['changed_fields'])))
        create_seal(successor,owner=UID)
        def manifest(owner):
            return dict(schema=2,generation=owner['id'],candidate_sha256=owner['candidate'],
                        root_sha256='f'*64,seal_sha256=hashlib.sha256(
                            (self.work_root/owner['id']/'bundle-seal.json').read_bytes()).hexdigest())
        prepared = dict(schema=1,phase='prepared',detail=detail,previous=prior,
                        manifest=manifest(detail),previous_manifest=manifest(prior))
        def identity(inode, ctime=1, mtime=1, filemode=stat.S_IFREG|0o600, links=1):
            return [1,inode,ctime,mtime,7,filemode,UID,os.getegid(),links]
        epoch = dict(generation=OP_ID,files=[])
        epoch_sha = hashlib.sha256(_canonical(epoch)).hexdigest()
        edit = LearningSingleEditPreimage(OP_ID,prior['candidate'],prepared['previous_manifest']['seal_sha256'],
            detail['id'],detail['candidate'],prepared['manifest']['seal_sha256'],'1'*64,'2'*64,
            (('managed/hostlist-youtube.txt','3'*64),('managed/hostlist-user.txt','4'*64)),
            (('user','5'*64),('youtube','6'*64)),'hostlist-youtube.txt','3'*64,'7'*64,
            tuple(identity(11)),tuple(identity(12)))
        row = _managed_learning_intent(prepared,edit,running_sha256='8'*64,
                                      epoch_sha256=epoch_sha,ack_anchor=(0,epoch_sha))
        token = '.auto-detect-'+'a'*32+'.tmp'
        row.update(ready=dict(device=1,inode=13,mtime_ns=2,size=7,sha256=edit.after_sha256,temp=token),
                   barrier=dict(directory=identity(14,filemode=stat.S_IFDIR|0o700,links=2),
                                record=identity(15),sha256=hashlib.sha256(_payload(token)).hexdigest()),
                   installed=identity(13,ctime=3,mtime=2))
        writing = dict(prepared,phase='managed-writing',managed=row)
        saving = dict(writing,phase='managed-config-saving')
        live = self.journal.parent/'config.xml'
        self._write(live,base)
        store = SharedApplyOperation(self.journal,owner=UID)
        store._persist_record(writing)
        core = owner_mod._attest_core
        with ExitStack() as stack:
            fd = stack.enter_context(live.open('r+b')).fileno()
            fcntl.flock(fd,fcntl.LOCK_EX)
            stack.enter_context(patch.object(owner_mod.sys,'platform','freebsd15'))
            stack.enter_context(patch.object(owner_mod.os,'geteuid',return_value=0))
            stack.enter_context(patch.object(owner_mod,'WORK',self.work_root))
            secure = owner_mod._secure_bytes
            stack.enter_context(patch.object(owner_mod,'_secure_bytes',
                side_effect=lambda path,limit,uid:secure(path,limit,UID)))
            stack.enter_context(patch('voice_ipfw_adapter.require_lifecycle_lock'))
            stack.enter_context(patch('auto_detect_original_lock_handoff.assert_inherited_config_fd',
                side_effect=lambda n,p,**kw:assert_inherited_config_fd(n,live,owner_uid=UID)))
            stack.enter_context(patch('neutral_root_stage.verify_original_operation_pins'))
            stack.enter_context(patch.object(owner_mod,'SharedApplyOperation',return_value=store))
            stack.enter_context(patch.object(owner_mod,'_valid_learning_active',return_value=()))
            def physical(**kw):
                return core(**dict(kw,journal=self.journal,work_root=self.work_root,active=self.active,
                    child_pidfile=self.child,monitor_pidfile=self.monitor,runner=self.ps,owner_uid=UID,
                    argv_reader=lambda pid:[EXE,*self.ps.args.split(),'--sockarg=0x200','--user=nobody']))
            stack.enter_context(patch.object(owner_mod,'_attest_core',side_effect=physical))
            verify = stack.enter_context(patch('auto_detect_epoch_receipts.EpochReceipts')).return_value.verify_learning_stopped_epoch
            verify.return_value = epoch
            run = owner_mod.attest_managed_learning_predecessor
            before = run(writing,fd)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(writing,fd,recover_base=True)
            store._persist_record(saving)
            self.assertEqual(run(saving,fd,recover_base=True),before)
            self.assertEqual(store.read(),saving)
            for kw in ({},{'saved':True},{'saved':True,'recover_base':True},{'recover_base':1}):
                with self.assertRaises(owner_mod.GenerationRefused):
                    run(saving,fd,**kw)
            self._write(live,saved)
            self.assertEqual(run(saving,fd,saved=True),before)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd,recover_base=True)
            self._write(live,base.replace('old.example','foreign.example'))
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd,recover_base=True)
            self._write(live,base)
            restore = dict(device=1,inode=16,mtime_ns=4,size=7,sha256=edit.before_sha256,
                           temp='.auto-detect-'+'b'*32+'.tmp')
            pending = dict(saving,managed=dict(row,restore=restore))
            store._persist_record(pending)
            self.assertEqual(run(pending,fd,recover_base=True),before)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(saving,fd,recover_base=True)
            def race(*args,**kwargs):
                self._write(live,saved)
                return epoch
            verify.side_effect = race
            with self.assertRaises(owner_mod.GenerationRefused):
                run(pending,fd,recover_base=True)
            verify.side_effect = None
            self._write(live,base)
            self.assertEqual(run(pending,fd,recover_base=True),before)
            self._write(live,saved)
            with self.assertRaises(owner_mod.GenerationRefused):
                run(pending,fd,saved=True)
            self.assertEqual(store.read(),pending)
            with live.open('rb') as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_freebsd_kernel_argv_above_ps_limit_and_malformed_refusal(self):
        long_argv = [EXE, "--port=989", "--lua-init=@" + "x" * 2200,
                     "--sockarg=0x200", "--user=nobody"]
        kernel = FakeArgvSysctl(long_argv)
        self.assertGreater(len(kernel.raw), 2048)
        self.assertEqual(owner_mod._freebsd_argv(PID, sysctl_call=kernel), long_argv)
        for bad in (b"\x00", b"/bin/foo", b"/bin/foo\x00\x00",
                    b"/bin/foo\xff\x00"):
            malformed = FakeArgvSysctl([EXE])
            malformed.raw = bad
            with self.assertRaises(owner_mod.GenerationRefused):
                owner_mod._freebsd_argv(PID, sysctl_call=malformed)
        with self.assertRaises(owner_mod.GenerationRefused):
            owner_mod._freebsd_argv(PID, sysctl_call=lambda *args: -1)

    def test_realistic_long_ps_display_is_not_kernel_argv(self):
        # Owner FreeBSD: ps -ww 2049 bytes; sealed args 2410;
        # procstat -c 2582 bytes, including both mandatory suffix flags.
        self.argv = self.argv.replace(
            "--filter-tcp=443\n",
            "--lua-init=@" + "x" * 2200 + "\n--filter-tcp=443\n", 1)
        self.map["final_args_sha256"] = hashlib.sha256(self.argv.encode()).hexdigest()
        self.refresh()
        self.ps.truncate_child_at = 2048
        self.assertEqual(self.witness().generation, OP_ID)
        self.ps.args += " --foreign-hidden-after-2048"
        self.refuses()

    def test_reviewed_native_is_never_public_minute_owner(self):
        # Owner _70 auto-mode failure: one previous committed owner, the new
        # sealed process/monitor present, but no terminal shared journal.
        prior = {"id": "a" * 32, "page": "strategies",
                 "base": "c" * 64, "candidate": BASE, "changed_fields": []}
        self.record["phase"] = "requires-review"
        self.record["previous"] = prior
        self.record["detail"]["page"] = "strategies"
        self.record["detail"]["changed_fields"] = ["hostlist.mode"]
        self._write(self.journal / "operation.json", json.dumps(self.record))
        self._write(self.work / "plan.json",
                    json.dumps({"page": "strategies", "dependencies": BASE,
                                "changed_fields": ["hostlist.mode"]}) + "\n")
        self.refresh()
        self.refuses()
        reviewed = self.witness(reviewed_operation=OP_ID)
        self.assertEqual(reviewed.operation_id, OP_ID)
        for bad in ("activated", "epoch-finalizing", "committed", "restored"):
            self.record["phase"] = bad
            self._write(self.journal / "operation.json", json.dumps(self.record))
            with self.assertRaises((owner_mod.GenerationRefused, SharedOperationError)):
                self.witness(reviewed_operation=OP_ID)
        self.record["phase"] = "requires-review"
        self.record["detail"]["changed_fields"] = ["voice.telegram.enabled"]
        self._write(self.journal / "operation.json", json.dumps(self.record))
        with self.assertRaises((owner_mod.GenerationRefused, SharedOperationError)):
            self.witness(reviewed_operation=OP_ID)
        self.record["detail"]["changed_fields"] = ["hostlist.mode"]
        self._write(self.journal / "operation.json", json.dumps(self.record))
        self.ps.args += " --foreign-after-verified-tail"
        with self.assertRaises(owner_mod.GenerationRefused):
            self.witness(reviewed_operation=OP_ID)
        self.ps.args = " ".join(self.argv.split())
        self.assertEqual(self.witness(reviewed_operation=OP_ID), reviewed)
        with self.assertRaises(owner_mod.GenerationRefused):
            self.witness(reviewed_operation="f" * 32)

    def test_reviewed_native_service_uses_real_fd9_and_postcommit_proof(self):
        service = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
        shell = service.read_text(encoding="utf-8")
        prefix = "shared_apply_recover_reviewed_native_service()\n{\n"
        start = shell.index(prefix)
        end = shell.index("\n}\n", start) + 3
        recovery = shell[start:end]
        syntax = subprocess.run(["/bin/sh", "-n", str(service)],
                                capture_output=True, text=True, check=False)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        required = (
            'ZAPRET_OWNER_REVIEW_RECOVERY',
            'preflight_shared_apply_journal common-recover-reviewed-native',
            'shared_apply_native_config saved',
            'atomic_verify_tree',
            'apply_runtime_probe',
            'firewall_shared_runtime verify - "$ACTIVE_DIR"',
            'finish-reviewed-epoch',
            'finish-reviewed-native',
            'shared_apply_status_observe_service',
        )
        for token in required:
            self.assertIn(token, recovery)
        self.assertLess(recovery.index('wan_first_service require'),
                        recovery.index('finish-reviewed-epoch'))
        self.assertLess(recovery.index('firewall_shared_runtime verify - "$ACTIVE_DIR"'),
                        recovery.index('finish-reviewed-epoch'))
        self.assertLess(recovery.index('finish-reviewed-epoch'),
                        recovery.index('finish-reviewed-native'))
        for forbidden in ("supervisor_stop", "launcher_stop", "ipfw delete",
                          "rm -f", "SIGSTOP", "SIGCONT", "configctl"):
            self.assertNotIn(forbidden, recovery)
        self.assertIn('shared-apply-recover-reviewed-native)', shell)

    def stopped_fixture(self):
        # Physically persist the same original root-private pretraffic/epoch
        # receipt that binds the old PID/birth to a real sealed release.
        self.producer = self.work_root.parent / "producer"
        self.producer.mkdir(mode=0o700)
        (self.producer / "pending").mkdir(mode=0o700)
        raw = self.producer / "inbox.txt"
        debug = self.producer / "debug.log"
        self._write(raw, "")
        self._write(debug, "")
        self.queue = DurableInbox(self.producer, owner_uid=UID)
        self.epochs = self.work_root.parent / "epochs"
        self.receipts = EpochReceipts(self.epochs, owner_uid=UID)
        # The original test map must reference exactly those native inodes.
        self.argv = self.argv.replace(RAW, str(raw)).replace(DEBUG, str(debug))
        self.map["raw_path"], self.map["debug_path"] = str(raw), str(debug)
        self.map["final_args_sha256"] = __import__("hashlib").sha256(
            self.argv.encode()).hexdigest()
        self.refresh()
        current = self.witness()
        with self.queue.exclusive():
            self.receipts.seal_pretraffic(
                self.queue, workspace=self.work, candidate_sha256=CANDIDATE)
            self.receipts.finish_running(
                current, self.queue, attest=lambda: current)
        self.child.unlink()
        self.monitor.unlink()
        self.ps.stopped = True
        return current

    def stopped_witness(self):
        return owner_mod._attest_stopped_core(
            journal=self.journal, work_root=self.work_root, active=self.active,
            child_pidfile=self.child, monitor_pidfile=self.monitor,
            epoch_root=self.epochs, runner=self.ps, owner_uid=UID)

    def test_stopped_exact_prior_epoch_is_not_new_engine_owner(self):
        previous = self.stopped_fixture()
        stopped = self.stopped_witness()
        self.assertEqual(stopped, previous)
        # The same proof cannot be used as a new running process.
        # _attest_core is the raw fixture primitive: absent pidfiles cause
        # its underlying protected read to raise OSError. The public native
        # attester wraps that as GenerationRefused.
        with self.assertRaises((owner_mod.GenerationRefused, OSError)):
            self.witness()
        self.assertTrue(any("-A" in cmd for cmd in self.ps.commands))

    def test_stopped_native_ps_includes_kernel_init_but_refuses_owners(self):
        previous = self.stopped_fixture()
        # Actual FreeBSD ps -A lists PID 0/1 as well as user processes.
        self.assertEqual(self.stopped_witness(), previous)
        for rows in (
            "0 " + EXE + "\\n",
            "1 " + MONITOR + "\\n",
            "82 /bin/sh " + MONITOR + " /var/run/dvtws2.pid\\n",
            "82 " + EXE + " --port=989\\n",
            "82\\n",
            "invalid /bin/ps\\n",
        ):
            self.ps.stopped_rows = rows.replace("\\n", "\n")
            with self.assertRaises(owner_mod.GenerationRefused):
                self.stopped_witness()

    def test_stopped_refuses_old_engine_or_pidfile_or_changed_journal(self):
        self.stopped_fixture()
        self.ps.stopped = False
        with self.assertRaises(owner_mod.GenerationRefused):
            self.stopped_witness()
        self.ps.stopped = True
        self._write(self.child, f"{PID}\\n".replace("\\n", "\n"))
        with self.assertRaises(owner_mod.GenerationRefused):
            self.stopped_witness()
        self.child.unlink()
        self.record["phase"] = "prepared"
        self._write(self.journal / "operation.json", json.dumps(self.record))
        with self.assertRaises(owner_mod.GenerationRefused):
            self.stopped_witness()

    def test_stopped_refuses_invalid_prior_birth_or_active_release(self):
        self.stopped_fixture()
        epoch = self.epochs / OP_ID / "epoch.json"
        recorded = json.loads(epoch.read_text())
        recorded["owner_start"] = "not-a-native-process-start"
        self._write(epoch, json.dumps(recorded))
        with self.assertRaises(owner_mod.GenerationRefused):
            self.stopped_witness()
        self._write(epoch, json.dumps({**recorded, "owner_start": START}))
        self.assertEqual(self.stopped_witness().owner.started, START)
        self._write(self.active / "dvtws.args", "--port=999\n")
        with self.assertRaises(owner_mod.GenerationRefused):
            self.stopped_witness()

    def _stopped_learning_fixture(self):
        """Source fixture: immutable *original-format* schema3 receipts."""
        from auto_detect_epoch_receipts import _canonical, EMPTY_HASH
        from shared_apply_seal import verify_seal
        from auto_detect_origin_map import ORIGIN_FILE

        producer = self.work_root.parent / "native-learning"
        producer.mkdir(mode=0o700)
        (producer / "pending").mkdir(mode=0o700)
        paths = [producer / "inbox.txt", producer / "debug.log",
                 producer / f"learning-{OP_ID}-2.txt"]
        for path in paths:
            self._write(path, "")
        learning = ((2, "youtube", str(paths[2])),)
        self.argv = self.argv.replace(f"--hostlist-auto={RAW}",
                                      f"--hostlist-auto={paths[2]}")
        self.map = {
            "schema": 3, "activation_authorized": True,
            "generation": OP_ID, "evidence": owner_mod.LEARNING_ACTIVE,
        }
        original = "--port=989\n--filter-tcp=443\n"
        source = '{"schema":1,"evidence":"source-only"}\n'
        for root in (self.active, self.release):
            self._write(root / "dvtws.original.args", original)
            self._write(root / ORIGIN_FILE, source)
        self.refresh()
        seal = verify_seal(self.work, owner=UID)
        zero_files = [
            {"name": path.name, "device": path.stat().st_dev,
             "inode": path.stat().st_ino, "nlink": 1}
            for path in paths]
        self.epochs = self.work_root.parent / "epochs"
        self.epochs.mkdir(mode=0o700)
        folder = self.epochs / OP_ID
        folder.mkdir(mode=0o700)
        zero = {
            "schema": 3, "kind": "original-fd9-learning-pretraffic-zero",
            "generation": OP_ID, "owner_candidate_sha256": CANDIDATE,
            "release_seal_sha256": hashlib.sha256(
                _canonical(seal)).hexdigest(),
            "original_args_sha256": hashlib.sha256(
                original.encode()).hexdigest(),
            "final_args_sha256": hashlib.sha256(
                self.argv.encode()).hexdigest(),
            "native_map_sha256": hashlib.sha256(
                (self.release / owner_mod.MAP_NAME).read_bytes()).hexdigest(),
            "source_map_sha256": hashlib.sha256(
                source.encode()).hexdigest(),
            "witness_sha256": "c" * 64,
            "files": zero_files,
            "learning": [
                {"native_number": 2, "hostlist": "youtube",
                 "path": str(paths[2]),
                 "device": zero_files[2]["device"],
                 "inode": zero_files[2]["inode"],
                 "offset": 0, "prefix_sha256": EMPTY_HASH}],
            "ack_authorized": False,
        }
        zero_bytes = _canonical(zero)
        self._write(folder / "pretraffic.json", zero_bytes.decode())
        proof = owner_mod.LearningGenerationProof(
            owner_mod.OwnerToken(PID, START, EXE), OP_ID, OP_ID,
            CANDIDATE, zero["final_args_sha256"],
            zero["native_map_sha256"], learning)
        epoch = {
            "schema": 3, "kind": "original-native-learning-epoch",
            "generation": OP_ID, "operation_id": OP_ID,
            "owner_candidate_sha256": CANDIDATE,
            "final_args_sha256": proof.final_args_sha256,
            "native_map_sha256": proof.native_map_sha256,
            "pretraffic_sha256": hashlib.sha256(zero_bytes).hexdigest(),
            "owner_pid": PID, "owner_start": START,
            "owner_executable": EXE, "files": zero_files,
            "learning": zero["learning"], "ack_authorized": False,
        }
        self._write(folder / "epoch.json", _canonical(epoch).decode())
        self.child.unlink()
        self.monitor.unlink()
        self.ps.stopped = True
        return proof, producer, folder

    def _stopped_learning_witness(self, producer, learning, **scope):
        with patch("auto_detect_storage.ROOT", producer):
            with patch.object(owner_mod, "_valid_learning_active",
                              return_value=learning):
                return owner_mod._attest_stopped_core(
                    journal=self.journal, work_root=self.work_root,
                    active=self.active, child_pidfile=self.child,
                    monitor_pidfile=self.monitor, epoch_root=self.epochs,
                    runner=self.ps, owner_uid=UID, learning_schema3=True, **scope)

    def test_stopped_learning_original_epoch_and_no_process_reattested(self):
        proof, producer, folder = self._stopped_learning_fixture()
        before = {n: (folder / n).read_bytes()
                  for n in ("pretraffic.json", "epoch.json")}
        self.assertEqual(
            self._stopped_learning_witness(producer, proof.learning), proof)
        self.assertTrue(any("-A" in cmd for cmd in self.ps.commands))
        self.assertEqual(
            {n: (folder / n).read_bytes() for n in before}, before)
        with self.assertRaises(owner_mod.GenerationRefused):
            # Legacy schema2 NEVER accepts a schema3 stopped epoch.
            self.stopped_witness()
        self.ps.stopped = False
        with self.assertRaises(owner_mod.GenerationRefused):
            self._stopped_learning_witness(producer, proof.learning)
        self.ps.stopped = True
        self._write(self.child, str(PID) + "\n")
        with self.assertRaises(owner_mod.GenerationRefused):
            self._stopped_learning_witness(producer, proof.learning)
        self.child.unlink()
        self.ps.stopped_rows = f"777 {MONITOR}\n"
        with self.assertRaises(owner_mod.GenerationRefused):
            self._stopped_learning_witness(producer, proof.learning)
        self.ps.stopped_rows = "0 [kernel]\n1 /sbin/init\n77 /bin/ps\n"
        self.assertEqual(
            self._stopped_learning_witness(producer, proof.learning), proof)
        # No OLD or NEW archive bytes are opened; this is a historical
        # PID/epoch check, not a cleanup/ACK or active-engine operation.
        for entry in producer.iterdir():
            if entry.is_file():
                entry.unlink()
        self.assertEqual(
            self._stopped_learning_witness(producer, proof.learning), proof)

    def test_stopped_learning_refuses_foreign_receipt_map_and_phase(self):
        from auto_detect_epoch_receipts import _canonical
        proof, producer, folder = self._stopped_learning_fixture()
        def refuses():
            with self.assertRaises((owner_mod.GenerationRefused,
                                    ReceiptRefused)):
                self._stopped_learning_witness(producer, proof.learning)
        epoch_path = folder / "epoch.json"
        zero_path = folder / "pretraffic.json"
        original_epoch = epoch_path.read_bytes()
        original_zero = zero_path.read_bytes()
        altered = json.loads(original_epoch)
        altered["ack_authorized"] = True
        self._write(epoch_path, _canonical(altered).decode())
        refuses()
        self._write(epoch_path, original_epoch.decode())
        altered = json.loads(original_zero)
        altered["learning"][0]["native_number"] = 3
        self._write(zero_path, _canonical(altered).decode())
        refuses()
        self._write(zero_path, original_zero.decode())
        self._write(self.active / "dvtws.original.args", "--port=999\n")
        refuses()
        self._write(self.active / "dvtws.original.args",
                    (self.release / "dvtws.original.args").read_text())
        self.record["phase"] = "prepared"
        self._write(self.journal / "operation.json",
                    json.dumps(self.record) + "\n")
        refuses()

    def test_bound_partial_stop_original_epoch_not_a_running_or_stopped_proof(self):
        proof, producer, folder = self._stopped_learning_fixture()
        self._write(self.child, str(PID) + "\n")
        self.ps.stopped = False
        daemon = self.run / "daemon.pid"
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        # This fixture isolates the bound-owner selector, not the journal
        # validator: retain the full original manifest pin shape.
        record = dict(self.record, manifest={
            "schema": 2, "generation": OP_ID, "root_sha256": "d" * 64,
            "seal_sha256": "e" * 64, "candidate_sha256": CANDIDATE,
        })
        extra_monitor = False
        binary = EXE
        vector = [EXE, *self.ps.args.split(), "--sockarg=0x200", "--user=nobody"]

        def runner(argv, **kwargs):
            if argv[0] == "/usr/bin/procstat":
                return subprocess.CompletedProcess(argv, 0,
                    f"PID COMM OSREL PATH\n{PID} dvtws2 1500000 {binary}\n", "")
            answer = self.ps(argv, **kwargs)
            if "-A" in argv and extra_monitor:
                answer.stdout += f"{MONITOR_PID} /bin/sh {MONITOR}\n"
            return answer

        def witness(**scope):
            return owner_mod._attest_stopped_core(
                journal=self.journal, work_root=self.work_root, active=self.active,
                child_pidfile=self.child, monitor_pidfile=self.monitor,
                epoch_root=self.epochs, runner=runner, owner_uid=UID,
                learning_schema3=True, daemon_pidfile=daemon,
                argv_reader=lambda pid: vector, **scope)

        with patch("auto_detect_storage.ROOT", producer), \
                patch.object(owner_mod, "_valid_learning_active", return_value=proof.learning), \
                patch.object(owner_mod.SharedApplyOperation, "read", return_value=record) as wal:
            def continuation():
                return witness(stop_continuation_operation=OP_ID)
            result = continuation()
            self.assertIs(type(result), owner_mod.StopContinuationProof)
            self.assertEqual((result.pid, result.started, result.operation_id),
                             (PID, START, OP_ID))
            self.assertEqual(result.argv_sha256, proof.final_args_sha256)
            with self.assertRaises(owner_mod.GenerationRefused):
                witness()  # never a STOPPED/ACK proof while child survives
            with self.assertRaises((owner_mod.GenerationRefused, OSError)):
                self.witness(learning_schema3=True)  # never RUNNING without monitor
            self.ps.birth = "Sat Nov 14 07:00:00 2026"
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            self.ps.birth = START
            vector.append("--foreign")
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            vector.pop()
            binary = "/bin/false"
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            binary = EXE
            self.ps.extra = True
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            self.ps.extra = False
            extra_monitor = True
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            extra_monitor = False
            daemon.symlink_to(self.run / "missing")
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            daemon.unlink()
            self._write(self.child, "9999\n")
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            self._write(self.child, str(PID) + "\n")
            for wrong in (dict(record, phase="prepared"), dict(record, manifest={"schema": 1}),
                          dict(record, found={}), dict(record, failure={})):
                wal.return_value = wrong
                with self.assertRaises(owner_mod.GenerationRefused):
                    continuation()
            wal.return_value = record
            for scope in ({"stop_continuation_operation": "f" * 32},
                          {"stop_continuation_operation": OP_ID, "allow_transition": True},
                          {"stop_continuation_operation": OP_ID, "restored_record": record}):
                with self.assertRaises(owner_mod.GenerationRefused):
                    witness(**scope)
            self.assertEqual(continuation(), result)
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)
            epoch = folder / "epoch.json"
            damaged = json.loads(epoch.read_bytes())
            damaged["owner_pid"] = 9999
            self._write(epoch, json.dumps(damaged, sort_keys=True, separators=(",", ":")) + "\n")
            with self.assertRaises((ReceiptRefused, owner_mod.GenerationRefused)):
                continuation()


    def test_bound_exited_stop_finalization_is_distinct_and_refuses_pid_reuse(self):
        proof, producer, folder = self._stopped_learning_fixture()
        daemon = self.run / "daemon.pid"
        record = dict(self.record, manifest={
            "schema": 2, "generation": OP_ID, "root_sha256": "d" * 64,
            "seal_sha256": "e" * 64, "candidate_sha256": CANDIDATE,
        })
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        with patch.object(owner_mod.SharedApplyOperation, "read", return_value=record) as wal:
            def finalization(**scope):
                return self._stopped_learning_witness(
                    producer, proof.learning, daemon_pidfile=daemon,
                    stop_finalization_operation=OP_ID, **scope)
            result = finalization()
            self.assertIs(type(result), owner_mod.StopFinalizationProof)
            self.assertEqual((result.operation_id, result.pid, result.started),
                             (OP_ID, PID, START))
            self.assertEqual(result.argv_sha256, proof.final_args_sha256)
            self.assertEqual(finalization(), result)
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)
            for rows in (f"{PID} /bin/sleep 20\n",
                         f"777 {EXE}\n", f"777 /bin/sh {MONITOR}\n"):
                self.ps.stopped_rows = rows
                with self.assertRaises(owner_mod.GenerationRefused):
                    finalization()
            self.ps.stopped_rows = "0 [kernel]\n1 /sbin/init\n77 /bin/ps\n"
            for path in (self.child, self.monitor, daemon):
                path.symlink_to(self.run / "missing")
                with self.assertRaises(owner_mod.GenerationRefused):
                    finalization()
                path.unlink()
            for wrong in (dict(record, phase="prepared"), dict(record, stop_force={}),
                          dict(record, manifest={"schema": 1})):
                wal.return_value = wrong
                with self.assertRaises(owner_mod.GenerationRefused):
                    finalization()
            wal.return_value = record
            with self.assertRaises(owner_mod.GenerationRefused):
                finalization(stop_continuation_operation=OP_ID)
            self.assertEqual(finalization(), result)

    def test_pending_auto_stop_reuses_exact_prior_epoch_without_terminal_projection(self):
        from shared_apply_operation import (
            RUNNING_AUTO_RETIRING, _running_auto_retirement_digest, SharedApplyOperation)
        proof, producer, folder = self._stopped_learning_fixture()
        daemon = self.run / "daemon.pid"
        previous = dict(self.record, manifest={
            "schema": 2, "generation": OP_ID, "root_sha256": "d" * 64,
            "seal_sha256": "e" * 64, "candidate_sha256": CANDIDATE,
        })
        epoch = json.loads((folder / "epoch.json").read_bytes())
        pending = {"schema": 1, "phase": RUNNING_AUTO_RETIRING,
            "detail": {"id": "f" * 32, "page": "strategies",
                       "base": CANDIDATE, "candidate": "9" * 64,
                       "changed_fields": ["general.autorestart"]},
            "previous": previous["detail"], "previous_manifest": previous["manifest"],
            "running_auto_retirement": {"schema": 1, "previous_record": previous,
                "candidate_seal_sha256": "8" * 64,
                "running_proof_sha256": _running_auto_retirement_digest(proof, epoch)}}
        store = SharedApplyOperation(self.journal, owner=UID)
        store._persist_record(pending)
        original = (self.journal / "operation.json").read_bytes()
        def final(**scope):
            return self._stopped_learning_witness(producer, proof.learning,
                daemon_pidfile=daemon, stop_finalization_operation=OP_ID, **scope)
        with self.assertRaises(owner_mod.GenerationRefused):
            final()
        result = final(pending_auto_retirement_record=pending)
        self.assertIs(type(result), owner_mod.StopFinalizationProof)
        self.assertEqual((result.pid, result.started, result.operation_id), (PID, START, OP_ID))
        with self.assertRaises(owner_mod.GenerationRefused):
            self._stopped_learning_witness(producer, proof.learning,
                pending_auto_retirement_record=pending)
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_retirement_record=pending, force_finalization=True)
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_retirement_record=previous)
        bad = {**pending, "running_auto_retirement": {
            **pending["running_auto_retirement"], "running_proof_sha256": "0"*64}}
        store._persist_record(bad)
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_retirement_record=pending)
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_retirement_record=bad)
        store._persist_record(pending)
        self.ps.stopped_rows = f"{PID} /bin/sleep 20\n"
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_retirement_record=pending)
        self.ps.stopped_rows = "0 [kernel]\n1 /sbin/init\n77 /bin/ps\n"
        self.assertEqual(final(pending_auto_retirement_record=pending), result)
        # Existing continuation proof must bind the same original child
        # and epoch even after the monitor has exited.
        self._write(self.child, str(PID) + "\n")
        self.ps.stopped = False
        vector = [EXE, *self.ps.args.split(), "--sockarg=0x200", "--user=nobody"]
        def runner(argv, **kwargs):
            if argv[0] == "/usr/bin/procstat":
                return subprocess.CompletedProcess(argv, 0,
                    f"PID COMM OSREL PATH\n{PID} dvtws2 1500000 {EXE}\n", "")
            return self.ps(argv, **kwargs)
        with patch("auto_detect_storage.ROOT", producer), \
                patch.object(owner_mod, "_valid_learning_active", return_value=proof.learning):
            def continuation():
                return owner_mod._attest_stopped_core(
                    journal=self.journal, work_root=self.work_root, active=self.active,
                    child_pidfile=self.child, monitor_pidfile=self.monitor,
                    epoch_root=self.epochs, runner=runner, owner_uid=UID,
                    learning_schema3=True, daemon_pidfile=daemon,
                    argv_reader=lambda pid: vector, stop_continuation_operation=OP_ID,
                    pending_auto_retirement_record=pending)
            partial = continuation()
            self.assertIs(type(partial), owner_mod.StopContinuationProof)
            self.assertEqual((partial.pid, partial.started, partial.epoch_sha256),
                             (result.pid, result.started, result.epoch_sha256))
            vector.append("--foreign")
            with self.assertRaises(owner_mod.GenerationRefused):
                continuation()
            vector.pop()
            self.assertEqual(continuation(), partial)
        self.assertEqual((self.journal / "operation.json").read_bytes(), original)
        self.assertEqual(store.read(), pending)

        # Original P1/P2 may use the stopped identity only after the durable
        # exact old-owner cleanup checkpoint. No generic terminal projection.
        self.child.unlink()
        self.ps.stopped = True
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_retirement_record=pending, pending_auto_learning=True)
        cleanup = {key: getattr(result, key) for key in (
            "operation_id", "candidate_sha256", "pid", "started",
            "argv_sha256", "epoch_sha256")}
        cleanup.update(schema=1, stage="cleanup", seal_sha256=previous["manifest"]["seal_sha256"],
                       observed_at="2026-12-03T07:20:00Z")
        checkpoint = {**pending, "stop_cleanup": cleanup}
        store._persist_record(checkpoint)
        def learning(record):
            return final(pending_auto_retirement_record=record, pending_auto_learning=True)
        self.assertEqual(learning(checkpoint), proof)
        with self.assertRaises(owner_mod.GenerationRefused):
            learning(pending)
        with self.assertRaises(owner_mod.GenerationRefused):
            final(pending_auto_learning=True)
        with self.assertRaises(owner_mod.GenerationRefused):
            self._stopped_learning_witness(producer, proof.learning)
        for key, value in (("pid", PID + 1), ("argv_sha256", "0"*64),
                           ("epoch_sha256", "0"*64)):
            wrong = {**checkpoint, "stop_cleanup": {**cleanup, key: value}}
            store._persist_record(wrong)
            with self.assertRaises(owner_mod.GenerationRefused):
                learning(wrong)
        store._persist_record(checkpoint)
        self.ps.stopped_rows = f"{PID} /bin/sleep 20\n"
        with self.assertRaises(owner_mod.GenerationRefused):
            learning(checkpoint)
        self.ps.stopped_rows = "0 [kernel]\n1 /sbin/init\n77 /bin/ps\n"
        self.assertEqual(learning(checkpoint), proof)
        self.assertEqual(store.read(), checkpoint)

        # The real cross-process scope re-reads the exact actual WAL under
        # FD9; only the native environment and physical witnesses are mocked.
        scope_type = owner_mod.PendingAutoLearningScope
        with patch.object(owner_mod.sys, "platform", "freebsd15"), \
                patch.object(owner_mod.os, "geteuid", return_value=0), \
                patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                patch.object(owner_mod.SharedApplyOperation, "read") as wal, \
                patch.object(owner_mod, "attest_pending_auto_stopped_learning", return_value=proof) as actual, \
                patch.object(owner_mod, "attest_learning_stopped_generation", side_effect=owner_mod.GenerationRefused("ordinary")):
            wal.return_value = checkpoint
            scope = scope_type.from_record(checkpoint)
            self.assertEqual(scope.generation, OP_ID)
            self.assertEqual(scope(), proof)
            self.assertEqual(owner_mod.attest_original_stopped_learning_for_scope(scope), proof)
            actual.assert_called_with(checkpoint)
            with self.assertRaises(owner_mod.GenerationRefused):
                owner_mod.attest_original_stopped_learning_for_scope(lambda: proof)
            for stale in (scope_type("f"*32, scope.wal_sha256),
                          scope_type(OP_ID, "0"*64)):
                with self.assertRaises(owner_mod.GenerationRefused):
                    stale()
            wal.return_value = pending
            with self.assertRaises(owner_mod.GenerationRefused):
                scope()
            wal.return_value = checkpoint
            with patch("neutral_root_stage.verify_original_operation_pins"), \
                    patch("voice_ipfw_adapter.shared_release_manifest",
                          return_value={"rule_base":19000, "rule_max":19099}), \
                    patch("voice_ipfw_adapter.FreeBSDIPFWAdapter"), \
                    patch("voice_firewall_transaction.verify_prior_state") as verify:
                self.assertEqual(scope.require_empty_ipfw(), proof)
                self.assertEqual(verify.call_args.args[1:],
                    ({"rule_base":19000, "rule_max":19099, "rules":{}, "tables":{}},)*2)
                verify.side_effect = RuntimeError("foreign IPFW")
                with self.assertRaises(RuntimeError):
                    scope.require_empty_ipfw()
        self.assertEqual(store.read(), checkpoint)

    def test_bound_staged_learning_owner_private_exact_scope(self):
        proof, _, _ = self._stopped_learning_fixture()
        self._write(self.child, str(PID) + "\n")
        self._write(self.monitor, str(MONITOR_PID) + "\n")
        self.ps.stopped = False
        for phase in ("activating", "activated"):
            current = dict(self.record, phase=phase, manifest={"schema": 2})
            with patch.object(owner_mod.SharedApplyOperation, "read", return_value=current), \
                    patch.object(owner_mod, "_valid_learning_active", return_value=proof.learning):
                self.assertEqual(self.witness(learning_schema3=True,
                                             bound_staged_record=current), proof)
                for scope in ({}, {"bound_staged_record": dict(current, phase="prepared")},
                              {"bound_staged_record": current, "epoch_finalizing_operation": OP_ID},
                              {"bound_staged_record": current, "pending_found_record": current}):
                    with self.assertRaises(owner_mod.GenerationRefused):
                        self.witness(learning_schema3=True, **scope)
        for current in (dict(self.record, phase="prepared", manifest={"schema": 2}),
                        dict(self.record, phase="activated", manifest={"schema": 1}),
                        dict(self.record, phase="activated", manifest={"schema": 2}, found={})):
            with patch.object(owner_mod.SharedApplyOperation, "read", return_value=current):
                with self.assertRaises(owner_mod.GenerationRefused):
                    self.witness(learning_schema3=True, bound_staged_record=current)

    def test_bound_staged_learning_seed_is_read_only_and_refuses_finished_epoch(self):
        from auto_detect_epoch_receipts import _canonical
        proof, producer, folder = self._stopped_learning_fixture()
        epoch = folder / "epoch.json"
        epoch_bytes = epoch.read_bytes()
        epoch.unlink()
        gid = os.getegid() or 65534
        # Portable fixture with genuine files. Inject only the native
        # layout/credential reader and exact running P2c owner.
        queue = DurableInbox(producer, owner_uid=UID, writer_gid=gid)
        receipts = EpochReceipts(self.epochs, owner_uid=UID, writer_gid=gid)
        seed = (folder / "pretraffic.json").read_bytes()
        def read_file(path, **kw):
            return path.lstat(), path.read_bytes()
        with patch.object(queue, "_verify"), patch.object(queue, "segments", return_value=[]), \
                patch.object(owner_mod, "_valid_learning_active", return_value=proof.learning), \
                patch("auto_detect_debug_window._read_exact", side_effect=read_file), \
                patch("sys.platform", "linux"):
            queue._held = True
            try:
                def verify():
                    return receipts.verify_learning_running_pretraffic(
                        proof, queue, workspace=self.work, attest=lambda: proof)
                self.assertEqual(verify(), hashlib.sha256(seed).hexdigest())
                self.assertEqual(set(os.listdir(folder)), {"pretraffic.json"})
                path = Path(proof.learning[0][2])
                path.write_bytes(b"native append")
                self.assertEqual(verify(), hashlib.sha256(seed).hexdigest())
                moved = path.with_suffix(".old")
                path.rename(moved)
                path.write_bytes(b"native append")
                with self.assertRaises(ReceiptRefused):
                    verify()
                path.unlink()
                moved.rename(path)
                epoch.write_bytes(epoch_bytes)
                epoch.chmod(0o600)
                with self.assertRaises(ReceiptRefused):
                    verify()
                self.assertEqual(epoch.read_bytes(), epoch_bytes)
                epoch.unlink()
                result = receipts.finish_learning_running(
                    proof, queue, workspace=self.work, attest=lambda: proof)
                self.assertEqual(epoch.read_bytes(), _canonical(result))
                self.assertEqual(epoch.read_bytes(), epoch_bytes)
            finally:
                queue._held = False

    def test_stopped_learning_pending_found_private_scope(self):
        # Only the pending-owner selector is isolated here; the existing
        # immutable epoch, active release and process census fixture is real.
        proof, producer, _ = self._stopped_learning_fixture()
        prior = dict(self.record["detail"])
        pending = {
            "phase": "found-config-saving",
            "previous": prior,
            "detail": dict(prior, id="f" * 32, base=prior["candidate"]),
            "found": {}, "manifest": {"schema": 1},
            "previous_manifest": {"schema": 2},
        }
        def witness(**scope):
            return self._stopped_learning_witness(producer, proof.learning, **scope)

        for phase in ("prepared", "found-files-writing", "found-files-written",
                      "found-config-saving", "found-config-saved", "found-restoring"):
            current = dict(pending, phase=phase)
            with patch.object(owner_mod.SharedApplyOperation, "read", return_value=current):
                self.assertEqual(witness(pending_found_record=current), proof)
                with self.assertRaises(owner_mod.GenerationRefused):
                    witness()
                with self.assertRaises(owner_mod.GenerationRefused):
                    witness(pending_found_record=pending if current != pending
                            else dict(pending, manifest={"schema": 2}))
                with self.assertRaises(owner_mod.GenerationRefused):
                    witness(pending_found_record=current, allow_transition=True)
        for phase in ("activating", "activated", "committed"):
            current = dict(pending, phase=phase)
            with patch.object(owner_mod.SharedApplyOperation, "read", return_value=current):
                with self.assertRaises(owner_mod.GenerationRefused):
                    witness(pending_found_record=current)
        for change in ({"previous_manifest": {"schema": 1}},
                       {"detail": dict(prior)},
                       {"detail": dict(pending["detail"], base="0" * 64)}):
            current = dict(pending, **change)
            with patch.object(owner_mod.SharedApplyOperation, "read", return_value=current):
                with self.assertRaises(owner_mod.GenerationRefused):
                    witness(pending_found_record=current)
        self.ps.stopped = False
        with patch.object(owner_mod.SharedApplyOperation, "read", return_value=pending):
            with self.assertRaises(owner_mod.GenerationRefused):
                witness(pending_found_record=pending)

    def test_stopped_learning_public_attester_never_authorizes_cleanup(self):
        proof, _, _ = self._stopped_learning_fixture()
        with patch.object(owner_mod.sys, "platform", "linux"):
            with self.assertRaises(owner_mod.GenerationRefused):
                owner_mod.attest_learning_stopped_generation()
        with patch.object(owner_mod.sys, "platform", "freebsd15"):
            with patch.object(owner_mod.os, "geteuid", return_value=0):
                with patch("voice_ipfw_adapter.require_lifecycle_lock") as held:
                    with patch.object(owner_mod, "_attest_stopped_core",
                                      return_value=proof) as core:
                        self.assertEqual(
                            owner_mod.attest_learning_stopped_generation(),
                            proof)
                        self.assertTrue(held.called)
                        self.assertTrue(
                            core.call_args.kwargs["learning_schema3"])
                        core.return_value = object()
                        with self.assertRaises(owner_mod.GenerationRefused):
                            owner_mod.attest_learning_stopped_generation()

    def test_nonroot_or_offtarget_public_api_refuses(self):
        # The public path is strict; these positive synthetic fixture checks
        # do not imply permission to run on a user appliance.
        with self.assertRaises(owner_mod.GenerationRefused):
            owner_mod.attest_running_generation(journal=self.journal, work_root=self.work_root,
                   active=self.active, child_pidfile=self.child, monitor_pidfile=self.monitor,
                   runner=self.ps)


if __name__ == "__main__":
    unittest.main(verbosity=2)
