#!/usr/bin/env python3
"""Offline tests of managed-resource preservation through upstream setup."""
from __future__ import annotations
import importlib.util
import json
import hashlib
import os
import shutil
import subprocess
from unittest.mock import patch
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret"
sys.path.insert(0, str(BACKEND))
spec = importlib.util.spec_from_file_location("extra_resources_upstream_guard", BACKEND / "extra_resources_upstream_guard.py")
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class InstalledEngineObservation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runtime = self.root / "runtime"
        self.state = self.root / "state"
        self.state.mkdir()
        self.runtime.mkdir()
        self.git = shutil.which("git")
        self.assertIsNotNone(self.git)
        self.run_git("init", "-q")
        self.run_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                     "commit", "--allow-empty", "-qm", "test original checkout")
        self.run_git("tag", "v1.0.7")
        self.marker = self.state / "runtime.release"
        self.marker.write_bytes(b"v1.0.7\n")
        self.engine = self.runtime / "binaries/my/dvtws2"
        self.engine.parent.mkdir(parents=True)
        # Reuse the existing original ABI fixture; it is NOT a native build.
        spec = importlib.util.spec_from_file_location(
            "engine_fixture", ROOT / "scripts/test-extra-resources-engine-abi.py")
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        self.binary = fixture.native_elf("libc.so.7", "libluajit-5.1.so.2")
        self.engine.write_bytes(self.binary)
        self.engine.chmod(0o755)

    def run_git(self, *args):
        return subprocess.check_output([self.git, "-C", str(self.runtime), *args],
                                       stderr=subprocess.DEVNULL).strip()

    def observe(self):
        return guard.observe_installed_engine_identity(
            runtime=self.runtime, state_dir=self.state, git=self.git,
            owner_uid=os.geteuid())

    def test_exact_original_marker_tag_head_and_elf_observation(self):
        before = self.marker.read_bytes(), self.engine.read_bytes()
        receipt = self.observe()
        self.assertEqual(receipt["release"], "v1.0.7")
        self.assertEqual(receipt["commit"], self.run_git("rev-parse", "HEAD").decode())
        self.assertEqual(receipt["engine_sha256"], hashlib.sha256(self.binary).hexdigest())
        self.assertFalse(receipt["build_provenance_verified"])
        self.assertFalse(receipt["physical_transition_allowed"])
        self.assertEqual(receipt["authorization"], "NONE")
        self.assertEqual(before, (self.marker.read_bytes(), self.engine.read_bytes()))

    def test_observation_distinguishes_directory_and_file_drift_without_admission(self):
        # The original public refusal remains identical. Only an internal
        # fixed cause distinguishes which immutable read changed.
        for path, directory, expected in (
                (self.runtime, True, "INSTALLED_ENGINE_RUNTIME_DIR_CHANGED"),
                (self.runtime / ".git", True, "INSTALLED_ENGINE_GIT_DIR_CHANGED"),
                (self.runtime / "binaries", True, "INSTALLED_ENGINE_BINARIES_DIR_CHANGED"),
                (self.engine.parent, True, "INSTALLED_ENGINE_MY_DIR_CHANGED"),
                (self.state, True, "INSTALLED_ENGINE_STATE_DIR_CHANGED"),
                (self.engine, False, "INSTALLED_ENGINE_FILE_IDENTITY_CHANGED")):
            with self.subTest(path=path):
                real_stat = guard._engine_identity_stat
                calls = []
                def changed(candidate, owner, *, directory=False):
                    result = real_stat(candidate, owner, directory=directory)
                    if candidate == path:
                        calls.append(candidate)
                        if len(calls) == 2:
                            result = (*result[:6], result[6] + 1, *result[7:])
                    return result
                with patch.object(guard, "_engine_identity_stat", side_effect=changed):
                    with self.assertRaisesRegex(guard.TransactionError,
                                                "^INSTALLED_ENGINE_IDENTITY_CHANGED$") as error:
                        self.observe()
                self.assertEqual(str(error.exception.__cause__), expected)
                self.assertEqual(len(calls), 2)
        self.assertEqual(self.observe()["engine_sha256"], hashlib.sha256(self.binary).hexdigest())

    def test_native_metadata_recheck_once_and_preserve_original_proof(self):
        # A real runtime root metadata change caused by a normal sibling
        # file write must not be confused with engine or checkout replacement.
        # The original observer still refuses outside the native FD9 path.
        real = guard._commit_sha
        def run(native):
            calls = []
            def change(ref, **kwargs):
                calls.append(ref)
                if len(calls) == 1:
                    sibling = self.runtime / "zapret.conf"
                    sibling.write_bytes(b"fixture")
                    info = self.runtime.stat()
                    os.utime(self.runtime, ns=(info.st_atime_ns, info.st_mtime_ns + 1000000))
                return real(ref, **kwargs)
            locks = []
            with patch.object(guard, "_commit_sha", side_effect=change):
                if native:
                    observed = guard.observe_installed_engine_identity(
                        runtime=self.runtime, state_dir=self.state, git=self.git,
                        owner_uid=os.geteuid(), _recheck_lock=lambda: locks.append(True))
                    self.assertEqual(observed["engine_sha256"], hashlib.sha256(self.binary).hexdigest())
                    self.assertEqual(observed["authorization"], "NONE")
                    self.assertEqual(len(calls), 8)
                    self.assertEqual(len(locks), 2)
                else:
                    with self.assertRaisesRegex(guard.TransactionError, "^INSTALLED_ENGINE_IDENTITY_CHANGED$"):
                        self.observe()
                    self.assertEqual(len(calls), 4)
                    self.assertEqual(locks, [])
        run(False)
        run(True)

    def test_native_metadata_recheck_refuses_protected_and_persistent_drift(self):
        real = guard._engine_identity_stat
        cases = ("root-inode", "root-mode", "git-directory", "persistent-root",
                 "between-passes", "engine-proof", "marker-proof")
        for case in cases:
            with self.subTest(case=case):
                counts = {}
                locks = []
                def changed(path, owner, *, directory=False):
                    result = real(path, owner, directory=directory)
                    counts[path] = counts.get(path, 0) + 1
                    n = counts[path]
                    if path == self.runtime and n >= 2:
                        if case == "root-inode":
                            return (result[0], result[1] + 1, *result[2:])
                        if case == "root-mode":
                            return (*result[:2], result[2] ^ 0o100, *result[3:])
                        delta = n - 1 if case == "persistent-root" else (2 if case == "between-passes" and n >= 3 else 1)
                        return (*result[:6], result[6] + delta, *result[7:])
                    if case == "git-directory" and path == self.runtime / ".git" and n >= 2:
                        return (*result[:6], result[6] + 1, *result[7:])
                    if case == "engine-proof" and path == self.engine and n >= 3:
                        return (*result[:6], result[6] + 1, *result[7:])
                    if case == "marker-proof" and path == self.marker and n >= 5:
                        return (*result[:6], result[6] + 1, *result[7:])
                    return result
                with patch.object(guard, "_engine_identity_stat", side_effect=changed):
                    with self.assertRaises(guard.TransactionError):
                        guard.observe_installed_engine_identity(
                            runtime=self.runtime, state_dir=self.state, git=self.git,
                            owner_uid=os.geteuid(), _recheck_lock=lambda: locks.append(True))
                self.assertLessEqual(counts[self.runtime], 4)
                self.assertLessEqual(len(locks), 1)
                if case in ("root-inode", "root-mode", "git-directory"):
                    self.assertEqual(len(locks), 0)
                    self.assertEqual(counts[self.runtime], 2)
        self.assertEqual(self.observe()["engine_sha256"], hashlib.sha256(self.binary).hexdigest())

    def test_native_metadata_recheck_refuses_lost_original_lock(self):
        real = guard._engine_identity_stat
        calls = []
        def changed(path, owner, *, directory=False):
            result = real(path, owner, directory=directory)
            if path == self.runtime:
                calls.append(path)
                if len(calls) == 2:
                    return (*result[:6], result[6] + 1, *result[7:])
            return result
        def lost_lock():
            raise guard.TransactionError("original lock lost")
        with patch.object(guard, "_engine_identity_stat", side_effect=changed):
            with self.assertRaisesRegex(guard.TransactionError, "original lock lost"):
                guard.observe_installed_engine_identity(
                    runtime=self.runtime, state_dir=self.state, git=self.git,
                    owner_uid=os.geteuid(), _recheck_lock=lost_lock)
        self.assertEqual(len(calls), 2)

    def test_original_build_draft_is_read_only_and_legacy_stays_unbound(self):
        original_marker = self.marker.read_bytes()
        candidate = guard.draft_original_setup_release_record(
            runtime=self.runtime, release="v1.0.7",
            git=self.git, owner_uid=os.geteuid())
        self.assertEqual(self.marker.read_bytes(), original_marker)
        release, commit, digest = guard.parse_original_setup_release_record(candidate)
        self.assertEqual(release, "v1.0.7")
        self.assertEqual(commit, self.run_git("rev-parse", "HEAD").decode())
        self.assertEqual(digest, hashlib.sha256(self.binary).hexdigest())
        self.assertEqual(guard.parse_original_setup_release_record(original_marker),
                         ("v1.0.7", None, None))
        self.assertEqual(self.observe()["record_schema"], "legacy-display-only")
        self.marker.write_bytes(candidate)
        self.assertEqual(self.observe()["record_schema"], "exact-bound-candidate")
        self.assertFalse(self.observe()["build_provenance_verified"])


    def test_s10_native_bound_version_readback_is_nonauthorizing(self):
        # Simulated FD9 wrapper calls the REAL immutable marker/Git/ELF reader.
        # Only the G03 FreeBSD guest proves a genuine original make.
        source = guard.draft_original_setup_release_record(
            runtime=self.runtime, release="v1.0.7",
            git=self.git, owner_uid=os.geteuid())
        self.marker.write_bytes(source)
        old = (self.marker.read_bytes(), self.engine.read_bytes())
        with patch.object(guard, "native_installed_engine_identity",
                          side_effect=self.observe):
            found = guard.native_bound_engine_for_s10_readback()
        self.assertEqual(found["engine_version"], "v1.0.7")
        self.assertEqual(found["source_commit"],
                         self.run_git("rev-parse", "HEAD").decode())
        self.assertEqual(found["engine_sha256"],
                         hashlib.sha256(self.binary).hexdigest())
        self.assertEqual(found["status"],
                         "S10_ORIGINAL_BOUND_ENGINE_VERSION_READ_ONLY")
        self.assertEqual(found["authorization"], "NONE")
        self.assertIs(found["physical_transition_allowed"], False)
        self.assertIs(found["build_provenance_verified"], False)
        self.assertEqual(old, (self.marker.read_bytes(),
                               self.engine.read_bytes()))

    def test_s10_bound_version_refuses_legacy_unfinished_and_tamper(self):
        with patch.object(guard, "native_installed_engine_identity",
                          side_effect=self.observe):
            with self.assertRaisesRegex(
                    guard.TransactionError, "S10_ORIGINAL_BOUND_ENGINE_REQUIRED"):
                guard.native_bound_engine_for_s10_readback()
        self.marker.write_bytes(guard.draft_original_setup_release_record(
            runtime=self.runtime, release="v1.0.7",
            git=self.git, owner_uid=os.geteuid()))
        intent = self.state / "first-install.intent"
        intent.write_bytes(b"version=v1.0.7\noriginal=0\n")
        with patch.object(guard, "native_installed_engine_identity",
                          side_effect=self.observe):
            with self.assertRaises(guard.TransactionError):
                guard.native_bound_engine_for_s10_readback()
        intent.unlink()
        self.engine.write_bytes(self.binary + b"unexpected")
        with patch.object(guard, "native_installed_engine_identity",
                          side_effect=self.observe):
            with self.assertRaises(guard.TransactionError):
                guard.native_bound_engine_for_s10_readback()

    def test_s10_bound_version_rejects_forged_authorization(self):
        bound = guard.draft_original_setup_release_record(
            runtime=self.runtime, release="v1.0.7",
            git=self.git, owner_uid=os.geteuid())
        self.marker.write_bytes(bound)
        observed = self.observe()
        for bad in (
            {"authorization": "START"},
            {"physical_transition_allowed": True},
            {"build_provenance_verified": True},
            {"record_schema": "legacy-display-only"},
            {"unexpected": "foreign"},
            {"engine_sha256": "not-a-digest"},
        ):
            with self.subTest(bad=bad):
                with patch.object(guard, "native_installed_engine_identity",
                                  return_value={**observed, **bad}):
                    with self.assertRaisesRegex(
                            guard.TransactionError,
                            "S10_ORIGINAL_BOUND_ENGINE_REQUIRED"):
                        guard.native_bound_engine_for_s10_readback()


    def test_first_install_original_reader_is_strictly_read_only(self):
        """Fixture FD9 is simulated; real native setup is qualified by G03."""
        env = {
            "SETUP_TRANSACTION_LOCK_OWNER": "1",
            "UPSTREAM_RUNTIME_LIFECYCLE_OWNER": "1",
            "STRATEGY_LAB_LIFECYCLE_OWNER": "1",
            "FIRST_INSTALL_ORIGINAL_PRODUCER": "1",
            "FIRST_INSTALL_ACTIVE_ROOT": str(self.runtime),
            "FIRST_INSTALL_STAGE_ROOT": str(self.runtime) + ".first-install",
        }
        # A nonexistent original FD9 may not accidentally authorize a reader.
        with patch.dict(os.environ, {**env, "FIRST_INSTALL_ORIGINAL_PRODUCER": "0"}):
            with self.assertRaises(guard.TransactionError):
                guard.original_setup_first_install_read_record("v1.0.7")
        original_fstat = os.fstat
        def controlled_fd9(fd):
            if fd == 9:
                return self.engine.stat()
            return original_fstat(fd)
        before = self.marker.read_bytes()
        with patch.dict(os.environ, env), patch.object(guard, "RUNTIME", self.runtime), \
             patch.object(guard, "GIT", self.git), \
             patch.object(guard.os, "fstat", side_effect=controlled_fd9):
            expected = guard.draft_original_setup_release_record(
                runtime=self.runtime, release="v1.0.7",
                git=self.git, owner_uid=os.geteuid())
            self.assertEqual(guard.original_setup_first_install_read_record("v1.0.7"), expected)
            with patch.dict(os.environ, {"FIRST_INSTALL_STAGE_ROOT": "/tmp/unrelated-root"}):
                with self.assertRaises(guard.TransactionError):
                    guard.original_setup_first_install_read_record("v1.0.7")
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertEqual(self.observe()["record_schema"], "legacy-display-only")

    def test_drafted_record_rejects_binary_drift_and_forged_data(self):
        record = guard.draft_original_setup_release_record(
            runtime=self.runtime, release="v1.0.7",
            git=self.git, owner_uid=os.geteuid())
        bad = (record.replace(b"engine_sha256=", b"engine_SHA256="),
               record + b"extra\n",
               record.replace(b"commit=", b"commit=0"),
               record.replace(b"engine_sha256=", b"engine_sha256=0"),
               b"v1.0.7\nengine_sha256=" + b"a"*64 + b"\n")
        for raw in bad:
            with self.subTest(raw=raw[:24]):
                with self.assertRaises(guard.TransactionError):
                    guard.parse_original_setup_release_record(raw)
        # A forged *well-formed* version is rejected by the consumer,
        # not by the record's grammar alone.
        self.marker.write_bytes(record.replace(b"v1.0.7", b"v1.0.8"))
        with self.assertRaises(guard.TransactionError):
            self.observe()
        self.marker.write_bytes(record)
        self.engine.write_bytes(self.binary + b"X")
        with self.assertRaises(guard.TransactionError):
            self.observe()

    def test_drafted_record_rejects_wrong_tag_and_linked_binary(self):
        with self.assertRaises(guard.TransactionError):
            guard.draft_original_setup_release_record(
                runtime=self.runtime, release="v1.0.8",
                git=self.git, owner_uid=os.geteuid())
        renamed = self.engine.with_name("engine.original")
        self.engine.rename(renamed)
        self.engine.symlink_to(renamed)
        with self.assertRaises(guard.TransactionError):
            guard.draft_original_setup_release_record(
                runtime=self.runtime, release="v1.0.7",
                git=self.git, owner_uid=os.geteuid())

    def test_no_marker_fallback_or_malformed_or_wrong_tag(self):
        self.marker.unlink()
        with self.assertRaises(guard.TransactionError):
            self.observe()
        for raw in (b"v1.0.7", b"v1.0.7\nextra\n", b"v9.9.9\n"):
            with self.subTest(raw=raw):
                self.marker.write_bytes(raw)
                with self.assertRaises(guard.TransactionError):
                    self.observe()
        self.marker.write_bytes(b"v1.0.7\n")
        self.run_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                     "commit", "--allow-empty", "-qm", "different checkout")
        with self.assertRaises(guard.TransactionError):
            self.observe()

    def test_setup_recovery_evidence_and_linked_paths_refuse(self):
        pending = self.state / "runtime-rollback"
        pending.mkdir()
        with self.assertRaises(guard.TransactionError):
            self.observe()
        pending.rmdir()
        self.marker.chmod(0o666)
        with self.assertRaises(guard.TransactionError):
            self.observe()
        self.marker.chmod(0o644)
        renamed = self.engine.with_name("original")
        self.engine.rename(renamed)
        self.engine.symlink_to(renamed)
        with self.assertRaises(guard.TransactionError):
            self.observe()

    def test_engine_replacement_between_original_observations_refuses(self):
        import extra_resources_engine_abi as abi
        real = abi.inspect_installed_engine_abi
        def replaced(path):
            result = real(path)
            fresh = path.with_name("replacement")
            fresh.write_bytes(self.binary)
            fresh.chmod(0o755)
            os.replace(fresh, path)
            return result
        with patch.object(abi, "inspect_installed_engine_abi", side_effect=replaced):
            with self.assertRaises(guard.TransactionError):
                self.observe()



class UpstreamResources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.runtime = self.base / "zapret2"
        (self.runtime / "lua").mkdir(parents=True)
        (self.runtime / "files/fake").mkdir(parents=True)
        self.state = self.base / "state/extra-resources"
        self.state.mkdir(parents=True)
        self.backup = self.base / "rollback/extra-managed"
        self.lua = self.runtime / "lua/a-dynamic.lua"
        self.lua.write_bytes(b"function extra() end\n")
        self.original = self.lua.read_bytes()
        self.manifest = self.state / "installed.json"
        self.manifest.write_text(json.dumps({
            "schema": 1, "source_commit": "a" * 40,
            "files": {"lua/a-dynamic.lua": guard.sha256(self.original)},
        }))
        self.git = self.base / "git"
        self.git.write_text("#!/bin/sh\necho lua/zapret-lib.lua\n")
        self.git.chmod(0o755)
        self.previous = (guard.RUNTIME, guard.STATE, guard.ROLLBACK, guard.GIT,
                         guard.BACKUP_ROOT, guard.ATTESTATION)
        guard.RUNTIME, guard.STATE, guard.ROLLBACK, guard.GIT = (
            self.runtime, self.state, self.backup, str(self.git))
        guard.BACKUP_ROOT = self.backup.parent
        guard.ATTESTATION = guard.BACKUP_ROOT / "backup-attestation.json"
        self.addCleanup(self.restore_globals)

    def restore_globals(self):
        (guard.RUNTIME, guard.STATE, guard.ROLLBACK, guard.GIT,
         guard.BACKUP_ROOT, guard.ATTESTATION) = self.previous

    def test_unrelated_upstream_file(self):
        guard.preflight()
        guard.verify()

    def test_upstream_collision_fails_before_checkout(self):
        self.git.write_text("#!/bin/sh\necho lua/a-dynamic.lua\n")
        with self.assertRaisesRegex(guard.TransactionError, "conflicts"):
            guard.preflight()

    def test_snapshot_and_restore_preserve_user_file(self):
        guard.snapshot()
        user = self.runtime / "lua/user-file.lua"
        user.write_bytes(b"user file")
        self.lua.unlink()
        guard.restore()
        self.assertEqual(self.lua.read_bytes(), self.original)
        self.assertEqual(user.read_bytes(), b"user file")
        guard.verify()

    def test_modified_owned_resource_blocks_snapshot(self):
        self.lua.write_bytes(b"tampered")
        with self.assertRaisesRegex(guard.TransactionError, "missing or changed"):
            guard.snapshot()
        self.assertFalse(self.backup.exists())

    def test_modified_backup_blocks_restore(self):
        guard.snapshot()
        self.lua.unlink()
        (self.backup / "lua/a-dynamic.lua").write_bytes(b"bad backup")
        with self.assertRaisesRegex(guard.TransactionError, "RESTORE_FAILED"):
            guard.restore()
        self.assertFalse(self.lua.exists())

    def test_snapshot_attestation_after_upstream_deletes_live_resource(self):
        guard.snapshot()
        self.lua.unlink()
        # The original checkout may have removed a managed Lua file during a
        # power cut. The complete saved snapshot is still independently valid.
        guard.verify_snapshot()
        with self.assertRaisesRegex(guard.TransactionError, "missing or changed"):
            guard.verify()
        self.assertEqual((self.backup / "lua/a-dynamic.lua").read_bytes(), self.original)

    def test_snapshot_attestation_after_upstream_modifies_live_resource(self):
        guard.snapshot()
        self.lua.write_bytes(b"candidate checkout")
        guard.verify_snapshot()
        with self.assertRaisesRegex(guard.TransactionError, "missing or changed"):
            guard.verify()
        (self.backup / "lua/a-dynamic.lua").write_bytes(b"corrupt backup")
        with self.assertRaisesRegex(guard.TransactionError, "backup missing or changed"):
            guard.verify_snapshot()

    def test_snapshot_attestation_rejects_pending_transaction_without_live_files(self):
        guard.snapshot()
        self.lua.unlink()
        (self.state / "transaction").mkdir()
        with self.assertRaisesRegex(guard.TransactionError, "unfinished"):
            guard.verify_snapshot()
        self.assertTrue(self.backup.exists())

    def test_snapshot_attestation_before_prepared_cleanup(self):
        guard.snapshot()
        guard.verify_snapshot()
        saved = self.backup / "lua/a-dynamic.lua"
        saved.write_bytes(b"tampered backup")
        with self.assertRaisesRegex(guard.TransactionError, "backup missing or changed"):
            guard.verify_snapshot()

    def test_snapshot_attestation_rejects_symlinked_parent(self):
        guard.snapshot()
        lua_backup = self.backup / "lua"
        saved = self.base / "foreign-backup"
        lua_backup.rename(saved)
        lua_backup.symlink_to(saved, target_is_directory=True)
        with self.assertRaisesRegex(guard.TransactionError, "backup symlink"):
            guard.verify_snapshot()
        self.assertEqual(self.lua.read_bytes(), self.original)

    def test_snapshot_attestation_rejects_extra_file(self):
        guard.snapshot()
        foreign = self.backup / "lua/foreign.lua"
        foreign.write_bytes(b"not part of manifest")
        with self.assertRaisesRegex(guard.TransactionError, "unexpected managed backup"):
            guard.verify_snapshot()
        self.assertEqual(foreign.read_bytes(), b"not part of manifest")

    def test_empty_manifest_rejects_unexpected_backup(self):
        self.manifest.unlink()
        guard.verify_snapshot()
        self.backup.mkdir(parents=True)
        with self.assertRaisesRegex(guard.TransactionError, "unexpected managed backup"):
            guard.verify_snapshot()


    def _compiled_backup(self):
        saved = self.backup.parent / "binaries/my/dvtws2"
        saved.parent.mkdir(parents=True)
        saved.write_bytes(b"compiled binary from original checkout")
        return saved

    def test_sealed_binary_backup_survives_missing_live_managed_lua(self):
        guard.snapshot()
        saved = self._compiled_backup()
        guard.create_backup_attestation(True)
        guard.verify_backup_attestation(True)
        self.lua.unlink()
        guard.verify_backup_attestation(True)
        saved.write_bytes(b"tampered compiled binary")
        with self.assertRaisesRegex(guard.TransactionError, "compiled binary backup changed"):
            guard.verify_backup_attestation(True)
        self.assertTrue(guard.ATTESTATION.exists())

    def test_sealed_manifest_identity_rejects_mutation_and_presence_change(self):
        guard.snapshot()
        self._compiled_backup()
        guard.create_backup_attestation(True)
        self.manifest.write_text(json.dumps({
            "schema": 1, "files": {"lua/a-dynamic.lua": guard.sha256(self.original)},
            "source_commit": "b" * 40,
        }))
        with self.assertRaisesRegex(guard.TransactionError, "managed resource manifest changed"):
            guard.verify_backup_attestation(True)
        self.assertTrue(guard.ATTESTATION.exists())

    def test_sealed_binary_backup_rejects_foreign_entry_and_symlink(self):
        guard.snapshot()
        saved = self._compiled_backup()
        guard.create_backup_attestation(True)
        foreign = saved.parent / "unexpected"
        foreign.write_bytes(b"foreign")
        with self.assertRaisesRegex(guard.TransactionError, "compiled binary backup changed"):
            guard.verify_backup_attestation(True)
        foreign.unlink()
        saved.unlink()
        saved.symlink_to(self.lua)
        with self.assertRaisesRegex(guard.TransactionError, "binary backup symlink"):
            guard.verify_backup_attestation(True)

    def test_sealed_binary_backup_rejects_manifest_absence_change(self):
        self.manifest.unlink()
        # A real setup transaction created runtime-rollback before evidence.
        guard.BACKUP_ROOT.mkdir()
        guard.create_backup_attestation(False)
        guard.verify_backup_attestation(False)
        self.manifest.write_text(json.dumps({"schema": 1, "files": {}}))
        with self.assertRaisesRegex(guard.TransactionError, "managed resource manifest changed"):
            guard.verify_backup_attestation(False)

    def test_sealed_backup_presence_requires_explicit_binary_identity(self):
        guard.snapshot()
        self._compiled_backup()
        with self.assertRaisesRegex(guard.TransactionError, "presence differs"):
            guard.create_backup_attestation(False)
        self.assertFalse(guard.ATTESTATION.exists())
        guard.create_backup_attestation(True)
        with self.assertRaisesRegex(guard.TransactionError, "compiled binary backup changed"):
            guard.verify_backup_attestation(False)

    def test_pending_extra_transaction_refuses_upstream(self):
        (self.state / "transaction").mkdir()
        with self.assertRaisesRegex(guard.TransactionError, "unfinished"):
            guard.preflight()

    def test_unmanaged_files_are_not_assumed_owned(self):
        self.manifest.unlink()
        self.git.write_text("#!/bin/sh\necho lua/a-dynamic.lua\n")
        guard.preflight()
        self.assertEqual(guard._owned(), {})




class ExactReleaseSwitch(unittest.TestCase):
    """Two real immutable local Git commits; no network or service mutation."""

    def setUp(self):
        import subprocess
        self.sp = subprocess
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.runtime = self.base / "upstream"
        (self.runtime / "lua").mkdir(parents=True)
        (self.runtime / "files/fake").mkdir(parents=True)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.native = self.runtime / "lua/native.lua"
        self.native.write_bytes(b"function native_old() end\n")
        (self.runtime / "files/fake/legacy.bin").write_bytes(b"legacy")
        (self.runtime / "README").write_bytes(b"original non-resource tracked data\n")
        self.git("add", "lua", "files", "README")
        self.git("commit", "-qm", "upstream v1")
        self.old = self.git_out("rev-parse", "HEAD")
        self.git("tag", "v1.0.4")
        (self.runtime / "files/fake/legacy.bin").unlink()
        (self.runtime / "files/fake/next.bin").write_bytes(b"new native")
        self.native.write_bytes(b"function native_new() end\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "upstream v2")
        self.new = self.git_out("rev-parse", "HEAD")
        self.git("tag", "v1.0.3")
        self.git("checkout", "-q", "--detach", self.old)
        self.extra = self.runtime / "lua/managed.lua"
        self.extra.write_bytes(b"function managed() end\n")
        self.state = self.base / "state/extra-resources"
        self.state.mkdir(parents=True)
        self.manifest = self.state / "installed.json"
        self.manifest.write_text(json.dumps({
            "schema": 1, "files": {"lua/managed.lua": guard.sha256(self.extra.read_bytes())},
            "source_commit": "f" * 40,
        }))
        self.before = (guard.RUNTIME, guard.STATE, guard.ROLLBACK,
                       guard.GIT, guard.BACKUP_ROOT, guard.ATTESTATION, guard.TARGET_IDENTITY)
        guard.RUNTIME = self.runtime
        guard.STATE = self.state
        guard.GIT = self.sp.run(["which", "git"], capture_output=True,
                                text=True, check=True).stdout.strip()
        guard.ROLLBACK = self.base / "rollback/extra-managed"
        guard.BACKUP_ROOT = guard.ROLLBACK.parent
        guard.ATTESTATION = guard.BACKUP_ROOT / "backup-attestation.json"
        guard.TARGET_IDENTITY = guard.BACKUP_ROOT / "target-identity.json"
        self.addCleanup(self.restore_globals)

    def restore_globals(self):
        (guard.RUNTIME, guard.STATE, guard.ROLLBACK,
         guard.GIT, guard.BACKUP_ROOT, guard.ATTESTATION, guard.TARGET_IDENTITY) = self.before

    def git(self, *args):
        self.sp.run(["git", "-C", str(self.runtime), *args], check=True,
                    capture_output=True)

    def git_out(self, *args):
        return self.sp.run(["git", "-C", str(self.runtime), *args],
                           check=True, capture_output=True, text=True).stdout.strip()

    def test_exact_old_and_target_reconcile_by_git_checkout(self):
        guard.preflight_exact(self.old)
        guard.preflight_exact(self.new)
        self.git("checkout", "-q", "--detach", self.new)
        guard.verify_exact()
        self.assertFalse((self.runtime / "files/fake/legacy.bin").exists())
        self.assertTrue((self.runtime / "files/fake/next.bin").exists())
        self.assertTrue(self.extra.exists())

    def test_orphan_refuses_before_snapshot_and_checkout(self):
        (self.runtime / "lua/orphan.lua").write_bytes(b"foreign")
        with self.assertRaisesRegex(guard.TransactionError, "exact upstream/extras"):
            guard.preflight_exact(self.new)
        self.assertEqual(self.git_out("rev-parse", "HEAD"), self.old)

    def test_target_new_conflict_with_extra_refuses_without_checkout(self):
        self.git("checkout", "-q", "--detach", self.new)
        (self.runtime / "lua/managed.lua").write_bytes(b"new upstream content")
        self.git("add", "lua/managed.lua")
        self.git("commit", "-qm", "target collision")
        conflicted = self.git_out("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", self.old)
        # Checkout removes the tracked target-only file; restore the original
        # untracked managed copy before old-HEAD resource validation.
        self.extra.write_bytes(b"function managed() end\n")
        with self.assertRaisesRegex(guard.TransactionError, "target upstream conflicts"):
            guard.preflight_exact(conflicted)
        self.assertEqual(self.git_out("rev-parse", "HEAD"), self.old)

    def test_upstream_modified_bytes_refused_pre_mutation(self):
        self.native.write_bytes(b"corrupt tracked")
        with self.assertRaisesRegex(Exception, "Git-tracked resource changed"):
            guard.preflight_exact(self.new)

    def test_post_checkout_untracked_drift_refused(self):
        guard.preflight_exact(self.new)
        self.git("checkout", "-q", "--detach", self.new)
        (self.runtime / "files/fake/orphan.bin").write_bytes(b"unexpected")
        with self.assertRaisesRegex(guard.TransactionError, "exact upstream/extras"):
            guard.verify_exact()

    def test_post_checkout_missing_extra_refused(self):
        self.git("checkout", "-q", "--detach", self.new)
        self.extra.unlink()
        with self.assertRaisesRegex(guard.TransactionError, "missing or changed"):
            guard.verify_exact()


    def test_untracked_snapshot_restores_lost_managed_lua(self):
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        record = json.loads(guard.ATTESTATION.read_text())
        self.assertEqual(record["schema"], 3)
        self.assertEqual(record["original_release_marker"], {"state": "absent"})
        self.assertIn("lua/managed.lua", record["untracked"])
        self.extra.unlink()
        guard.verify_backup_attestation(False)
        with self.assertRaisesRegex(guard.TransactionError, "live untracked"):
            guard.verify_live_untracked()
        guard.restore_untracked()
        self.assertEqual(self.extra.read_bytes(), b"function managed() end\n")
        guard.verify_live_untracked()

    def test_same_original_release_marker_bytes_are_in_existing_backup(self):
        marker = self.state.parent / "runtime.release"
        original = b"v1.0.4\n"
        marker.write_bytes(original)
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        record = json.loads(guard.ATTESTATION.read_text())
        self.assertEqual(record["schema"], 3)
        evidence = record["original_release_marker"]
        self.assertEqual(evidence["state"], "present")
        self.assertEqual(guard._verified_original_release_preimage(evidence), original)
        self.assertEqual(evidence["sha256"], guard.sha256(original))
        marker.write_bytes(b"v1.0.3\n")  # Future new release does not rewrite saved old evidence.
        guard.verify_backup_attestation(False)
        self.assertEqual(guard._verified_original_release_preimage(
            json.loads(guard.ATTESTATION.read_text())["original_release_marker"]), original)

    def test_original_release_preimage_tamper_refuses_without_touching_live(self):
        marker = self.state.parent / "runtime.release"
        marker.write_bytes(b"v1.0.4\n")
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        saved = json.loads(guard.ATTESTATION.read_text())
        saved["original_release_marker"]["raw"] = "v1.0.3\n"
        guard.ATTESTATION.write_text(json.dumps(saved))
        with self.assertRaisesRegex(guard.TransactionError, "preimage digest mismatch"):
            guard.verify_backup_attestation(False)
        self.assertEqual(marker.read_bytes(), b"v1.0.4\n")

    def test_original_release_preimage_refuses_link_and_invalid_bytes(self):
        marker = self.state.parent / "runtime.release"
        guard.snapshot()
        guard.snapshot_untracked()
        marker.symlink_to(self.manifest)
        with self.assertRaises(guard.TransactionError):
            guard.create_backup_attestation(False)
        self.assertFalse(guard.ATTESTATION.exists())
        marker.unlink()
        marker.write_bytes(b"v1.0.4\nforged\n")
        with self.assertRaises(guard.TransactionError):
            guard.create_backup_attestation(False)
        self.assertFalse(guard.ATTESTATION.exists())

    def test_prepared_marker_requires_exact_original_bytes(self):
        marker = self.state.parent / "runtime.release"
        marker.write_bytes(b"v1.0.4\n")
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        self.assertEqual(guard._original_release_evidence_frame(
            False, "v1.0.4", self.old), b"PRESENT\nv1.0.4\n")
        guard.verify_prepared_original_release(False, "v1.0.4", self.old)
        marker.write_bytes(b"v1.0.3\n")
        with self.assertRaisesRegex(guard.TransactionError, "changed before mutation"):
            guard.verify_prepared_original_release(False, "v1.0.4", self.old)

    def test_prepared_marker_exact_absence_cannot_be_forged(self):
        marker = self.state.parent / "runtime.release"
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        self.assertEqual(guard._original_release_evidence_frame(
            False, "v1.0.4", self.old), b"ABSENT\n")
        guard.verify_prepared_original_release(False, "v1.0.4", self.old)
        marker.write_bytes(b"v1.0.4\n")
        with self.assertRaisesRegex(guard.TransactionError, "unexpectedly appeared"):
            guard.verify_prepared_original_release(False, "v1.0.4", self.old)

    def test_bound_old_release_cannot_avoid_saved_binary_hash_check(self):
        marker = self.state.parent / "runtime.release"
        marker.write_bytes((f"v1.0.4\ncommit={self.old}\n"
                            f"engine_sha256={'a'*64}\n").encode("ascii"))
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        with self.assertRaisesRegex(guard.TransactionError, "backed-up binary"):
            guard._original_release_evidence_frame(False, "v1.0.4", self.old)

    def test_preexisting_schema_two_can_only_restore_legacy_unbound_tag(self):
        marker = self.state.parent / "runtime.release"
        marker.write_bytes(b"v1.0.4\n")
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        legacy = json.loads(guard.ATTESTATION.read_text())
        self.assertEqual(legacy.pop("original_release_marker")["state"], "present")
        legacy["schema"] = 2
        guard.ATTESTATION.write_text(json.dumps(legacy))
        self.assertEqual(guard._original_release_evidence_frame(
            False, "v1.0.4", self.old), b"LEGACY\n")
        guard.verify_prepared_original_release(False, "v1.0.4", self.old)

    def test_untracked_snapshot_tampering_refuses_recovery(self):
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        self.extra.unlink()
        saved = guard.BACKUP_ROOT / "untracked-resources/lua/managed.lua"
        saved.write_bytes(b"corrupted")
        with self.assertRaisesRegex(guard.TransactionError, "untracked snapshot bytes changed"):
            guard.verify_backup_attestation(False)
        with self.assertRaisesRegex(guard.TransactionError, "untracked snapshot bytes changed"):
            guard.restore_untracked()
        self.assertFalse(self.extra.exists())

    def test_untracked_snapshot_rejects_foreign_backup_entry(self):
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        (guard.BACKUP_ROOT / "untracked-resources/lua/foreign.lua").write_bytes(b"foreign")
        with self.assertRaisesRegex(guard.TransactionError, "untracked snapshot bytes changed"):
            guard.verify_backup_attestation(False)

    def test_untracked_snapshot_rejects_symlink(self):
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        saved = guard.BACKUP_ROOT / "untracked-resources/lua/managed.lua"
        saved.unlink()
        saved.symlink_to(self.extra)
        with self.assertRaisesRegex(guard.TransactionError, "untracked backup symlink"):
            guard.verify_backup_attestation(False)

    def test_untracked_snapshot_preserves_orphan_without_deletion(self):
        orphan = self.runtime / "files/fake/old-unowned.bin"
        orphan.write_bytes(b"owner orphan content")
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        self.assertEqual(orphan.read_bytes(), b"owner orphan content")
        self.assertEqual(
            (guard.BACKUP_ROOT / "untracked-resources/files/fake/old-unowned.bin").read_bytes(),
            b"owner orphan content",
        )
        guard.verify_backup_attestation(False)

    def test_untracked_snapshot_rejects_live_conflict(self):
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        self.extra.write_bytes(b"user changed after snapshot")
        with self.assertRaisesRegex(guard.TransactionError, "live untracked conflict"):
            guard.restore_untracked()
        self.assertEqual(self.extra.read_bytes(), b"user changed after snapshot")

    def test_untracked_snapshot_rejects_corrupt_git_blob(self):
        guard.BACKUP_ROOT.mkdir(parents=True)
        self.native.write_bytes(b"corrupted upstream file")
        with self.assertRaisesRegex(Exception, "Git-tracked resource changed"):
            guard.snapshot_untracked()
        self.assertFalse((guard.BACKUP_ROOT / "untracked-resources").exists())

    def _seal_switch_snapshot(self):
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        checkpoint = guard.BACKUP_ROOT / "checkpoint"
        checkpoint.write_text(
            "schema=2\nprevious_commit=" + self.old
            + "\nprevious_release=v1.0.4\nservice_was_running=1\n"
            + "previous_binaries=0\nphase=mutating\n"
        )
        guard.TARGET_IDENTITY.write_text(json.dumps({
            "schema": 1, "previous_commit": self.old,
            "target_release": "v1.0.3", "target_commit": self.new,
        }))

    def test_orphan_is_reconciled_and_target_checkout_remains_exact(self):
        orphan = self.runtime / "files/fake/unowned.bin"
        orphan.write_bytes(b"unowned original bytes")
        self.assertEqual(guard.preflight_switch(self.new), ["files/fake/unowned.bin"])
        self._seal_switch_snapshot()
        guard.prune_orphans(self.new)
        self.assertFalse(orphan.exists())
        self.assertTrue(self.extra.exists())
        guard.preflight_exact(self.new)
        self.git("checkout", "-q", "--detach", self.new)
        guard.verify_switch_complete()
        self.assertFalse(orphan.exists())
        self.assertTrue((self.runtime / "files/fake/next.bin").exists())

    def test_failed_switch_restores_unowned_and_managed_bytes(self):
        orphan = self.runtime / "files/fake/unowned.bin"
        orphan.write_bytes(b"owner's original bytes")
        self._seal_switch_snapshot()
        guard.prune_orphans(self.new)
        self.git("checkout", "-q", "--detach", self.new)
        self.extra.unlink()  # interrupted target activation lost the extra Lua
        self.git("checkout", "-q", "--detach", self.old)
        guard.restore()
        guard.restore_untracked()
        guard.verify_live_untracked()
        self.assertEqual(orphan.read_bytes(), b"owner's original bytes")
        self.assertEqual(self.extra.read_bytes(), b"function managed() end\n")

    def test_pruning_requires_sealed_original(self):
        orphan = self.runtime / "lua/unowned.lua"
        orphan.write_bytes(b"function x() end")
        guard.BACKUP_ROOT.mkdir(parents=True)
        with self.assertRaisesRegex(guard.TransactionError, "attestation"):
            guard.prune_orphans(self.new)
        self.assertEqual(orphan.read_bytes(), b"function x() end")

    def test_pruning_requires_mutating_checkpoint(self):
        orphan = self.runtime / "lua/unowned.lua"
        orphan.write_bytes(b"function x() end")
        guard.snapshot()
        guard.snapshot_untracked()
        guard.create_backup_attestation(False)
        with self.assertRaisesRegex(guard.TransactionError, "checkpoint"):
            guard.prune_orphans(self.new)
        self.assertTrue(orphan.exists())

    def test_pruning_rejects_modified_original_without_partial_deletion(self):
        a = self.runtime / "lua/unowned.lua"
        b = self.runtime / "files/fake/unowned.bin"
        a.write_bytes(b"unowned old")
        b.write_bytes(b"unowned blob")
        self._seal_switch_snapshot()
        b.write_bytes(b"user modified")
        with self.assertRaisesRegex(guard.TransactionError, "changed after snapshot"):
            guard.prune_orphans(self.new)
        self.assertEqual(a.read_bytes(), b"unowned old")
        self.assertEqual(b.read_bytes(), b"user modified")

    def test_pruning_rejects_corrupt_saved_orphan(self):
        orphan = self.runtime / "lua/unowned.lua"
        orphan.write_bytes(b"unowned old")
        self._seal_switch_snapshot()
        (guard.BACKUP_ROOT / "untracked-resources/lua/unowned.lua").write_bytes(b"tamper")
        with self.assertRaisesRegex(guard.TransactionError, "untracked snapshot bytes changed"):
            guard.prune_orphans(self.new)
        self.assertEqual(orphan.read_bytes(), b"unowned old")

    def test_pruning_rejects_target_managed_collision_before_deletion(self):
        self.git("checkout", "-q", "--detach", self.new)
        self.extra.write_bytes(b"new upstream content")
        self.git("add", "lua/managed.lua")
        self.git("commit", "-qm", "upstream introduces managed file")
        conflict = self.git_out("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", self.old)
        self.extra.write_bytes(b"function managed() end\n")
        orphan = self.runtime / "files/fake/unowned.bin"
        orphan.write_bytes(b"unowned")
        self._seal_switch_snapshot()
        with self.assertRaisesRegex(guard.TransactionError, "target upstream conflicts"):
            guard.prune_orphans(conflict)
        self.assertEqual(orphan.read_bytes(), b"unowned")

    def test_failed_target_name_adoption_restores_original_orphan(self):
        orphan = self.runtime / "files/fake/next.bin"
        orphan.write_bytes(b"pre-existing user BIN on target path")
        self._seal_switch_snapshot()
        guard.prune_orphans(self.new)
        self.assertFalse(orphan.exists())
        self.git("checkout", "-q", "--detach", self.new)
        self.git("checkout", "-q", "--detach", self.old)
        guard.restore_untracked()
        self.assertEqual(orphan.read_bytes(), b"pre-existing user BIN on target path")
        guard.verify_live_untracked()

    def test_prune_cannot_resume_without_recovery(self):
        orphan = self.runtime / "lua/unowned.lua"
        orphan.write_bytes(b"original")
        self._seal_switch_snapshot()
        guard.prune_orphans(self.new)
        with self.assertRaisesRegex(guard.TransactionError, "changed after snapshot"):
            guard.prune_orphans(self.new)
        self.assertFalse(orphan.exists())

    def test_preflight_refuses_modified_unrelated_tracked_source(self):
        orphan = self.runtime / "files/fake/unowned.bin"
        orphan.write_bytes(b"untracked and intact")
        (self.runtime / "README").write_bytes(b"user edited upstream file\n")
        with self.assertRaisesRegex(guard.TransactionError, "modified tracked files"):
            guard.preflight_switch(self.new)
        self.assertEqual(orphan.read_bytes(), b"untracked and intact")
        self.assertEqual(self.git_out("rev-parse", "HEAD"), self.old)

    def test_prune_refuses_wrong_previous_commit_checkpoint(self):
        orphan = self.runtime / "lua/unowned.lua"
        orphan.write_bytes(b"unowned")
        self._seal_switch_snapshot()
        checkpoint = guard.BACKUP_ROOT / "checkpoint"
        checkpoint.write_text(checkpoint.read_text().replace(self.old, "0" * 40))
        with self.assertRaisesRegex(guard.TransactionError, "contradictory upstream target identity"):
            guard.prune_orphans(self.new)
        self.assertEqual(orphan.read_bytes(), b"unowned")

    def test_preflight_symlinked_extra_refused(self):
        self.extra.unlink()
        self.extra.symlink_to(self.native)
        with self.assertRaisesRegex(Exception, "symlink"):
            guard.preflight_exact(self.new)

if __name__ == "__main__":
    unittest.main()
