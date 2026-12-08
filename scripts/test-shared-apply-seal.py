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


    def test_retired_remove_atomic_restore_layout_and_original_shell_resume(self):
        import subprocess
        import json
        from contextlib import ExitStack
        from unittest.mock import patch
        import neutral_schema3_quiescent_preimage as native
        import shared_apply_operation as op
        import shared_apply_seal as seal
        import auto_detect_original_lock_handoff as handoff
        import auto_detect_origin_map as origin
        from shared_apply_seal import (
            _project_retired_remove_predecessor, _release_hash,
            _retired_remove_restore_paths, _attest_retired_remove_restore_layout,
            _sync_retired_remove_tree)
        uid = os.geteuid()
        for state in ("pristine","source-ready","staged","parked","backed-up","installed",
                      "partial-source","partial-stage","foreign-backup","foreign-residue",
                      "missing-archive","duplicate-trial","symlink-source","wrong-postimage"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                previous, active = self.projection_fixture(root)
                trial = previous.with_name("c"*32)
                shutil.copytree(previous, trial)
                (trial / "bundle-seal.json").unlink()
                (trial / "release/voice-plan.json").write_text('{"trial":1}\n')
                create_seal(trial)
                prior = active.with_name("runtime-v2-backups") / f"{active.name}-{trial.name}"
                prior.parent.mkdir()
                shutil.copytree(previous / "release", prior)
                shutil.rmtree(active)
                shutil.copytree(trial / "release", active)
                for name in ("youtube","user"):
                    (active / "managed" / ("hostlist-"+name+".txt")).write_text(
                        "original.example\nlearned-"+name+".example\n")
                trial_sha = _release_hash(active, uid)
                old_sha, restored_sha, images = _project_retired_remove_predecessor(
                    previous, trial, active, trial_sha, owner=uid)
                detail = lambda ident: {"id":ident,"page":"strategies","base":"a"*64,
                    "candidate":"a"*64,"changed_fields":[]}
                pin = lambda ident: {"schema":2,"generation":ident,"root_sha256":"b"*64,
                    "seal_sha256":"c"*64,"candidate_sha256":"a"*64}
                empty=hashlib.sha256(b"").hexdigest()
                record={"schema":1,"phase":"auto-remove-restoring","detail":detail(trial.name),
                    "previous":detail(previous.name),"manifest":pin(trial.name),
                    "previous_manifest":pin(previous.name),"auto_remove_restore":{
                    "schema":1,"operation_id":trial.name,"previous_id":previous.name,
                    "candidate_sha256":"a"*64,"resource_scope_sha256":"d"*64,
                    "previous_tree_sha256":old_sha,"trial_tree_sha256":trial_sha,
                    "restored_tree_sha256":restored_sha,
                    "managed_postimages":json.loads(json.dumps(images)),
                    "previous_ready_sha256":"e"*64,"trial_ready_sha256":"f"*64,
                    "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}}
                token, observed_prior, source, stage, parked, archive = _retired_remove_restore_paths(record,active)
                self.assertEqual(observed_prior,prior)
                self.assertNotIn(token,(trial.name,previous.name))
                old_seal, new_seal = verify_seal(previous),verify_seal(trial)
                if state != "pristine":
                    shutil.copytree(prior, source)
                    for relative, _, _ in images:
                        (source/relative).write_bytes((active/relative).read_bytes())
                if state in ("staged","parked","backed-up","installed","partial-stage","duplicate-trial","missing-archive"):
                    shutil.copytree(source,stage)
                if state in ("parked","backed-up","installed","missing-archive"):
                    active.rename(parked)
                if state in ("backed-up","installed","missing-archive"):
                    parked.rename(archive)
                if state in ("installed","missing-archive"):
                    stage.rename(active)
                if state=="partial-source":
                    (source/"voice-plan.json").unlink()
                if state=="partial-stage":
                    (stage/"voice-plan.json").unlink()
                if state=="foreign-backup":
                    (prior/"voice-plan.json").write_text("foreign")
                if state=="foreign-residue":
                    (root/".runtime-v2.old.foreign").mkdir()
                if state=="missing-archive":
                    shutil.rmtree(archive)
                if state=="duplicate-trial":
                    shutil.copytree(active,archive)
                if state=="symlink-source":
                    shutil.rmtree(source)
                    source.symlink_to(prior,target_is_directory=True)
                if state=="wrong-postimage":
                    record["auto_remove_restore"]["managed_postimages"][0][2]="0"*64
                if state in ("pristine","source-ready","staged","parked","backed-up","installed"):
                    self.assertEqual(_attest_retired_remove_restore_layout(
                        record,previous,trial,active,owner=uid),state)
                    # Exercise the actual physical helper and original shell
                    # installer, not a second mock tree-rename implementation.
                    # Linux source runner has no FreeBSD pax/FD9/Config/P2;
                    # these narrow fixture seams are not native qualification.
                    binaries=root/"fixture-bin"
                    binaries.mkdir()
                    pax=binaries/"pax"
                    pax.write_text('#!/bin/sh\n[ "$#" -eq 4 ] && [ "$1" = -rw ] && '
                                   '[ "$2" = -pe ] && [ "$3" = . ] || exit 64\n'
                                   'exec cp -pR . "$4"\n')
                    pax.chmod(0o700)
                    environment={**os.environ,"PATH":str(binaries)+":"+os.environ["PATH"]}
                    commands=[]
                    real_stat=seal._stat
                    real_capture=origin._capture_file
                    def joined(command, *, pass_fds, budget, capture_output):
                        self.assertEqual(pass_fds,(9,3,4))
                        self.assertTrue(capture_output)
                        self.assertEqual(budget,60)
                        commands.append(command[2])
                        return subprocess.run(command,env=environment,capture_output=True,check=False)
                    with ExitStack() as stack:
                        for module, name, value in (
                            (native,"WORK",previous.parent),(native,"COMMON_ACTIVE",active),
                            (native,"SCRIPT",BACKEND.parent),(native,"require_lifecycle_lock",lambda:None),
                            (native,"_zero_processes",lambda *a:None),
                            (native,"_empty_kernel",lambda *a:"native-managed-kernel-empty"),
                            (native,"_run_bound_restore_joined",joined),
                            (op,"native_read_auto_remove_restore_checkpoint",lambda *a:record),
                            (handoff,"assert_inherited_config_fd",lambda *a,**kw:None),
                            (seal,"_stat",lambda path, owner, directory=False:real_stat(path,uid,directory)),
                            (origin,"_capture_file",lambda path,limit,owner_uid:real_capture(path,limit,uid)),
                            (sys,"platform","freebsd-fixture"),(os,"geteuid",lambda:0)):
                            stack.enter_context(patch.object(module,name,value))
                        result=native._install_auto_remove_restore_tree_locked(
                            record,config_fd=4,queue_fd=3,attest=lambda:True)
                        self.assertEqual(result,{"operation_id":trial.name,"state":"installed",
                            "restore_token":token,"restored_tree_sha256":restored_sha,
                            "retired_trial_tree_sha256":trial_sha})
                        self.assertEqual(_attest_retired_remove_restore_layout(
                            record,previous,trial,active,owner=uid),"installed")
                        self.assertEqual(_release_hash(active,uid),restored_sha)
                        self.assertEqual(_release_hash(archive,uid),trial_sha)
                        self.assertEqual(_release_hash(prior,uid),old_sha)
                        command_count=len(commands)
                        self.assertEqual(native._install_auto_remove_restore_tree_locked(
                            record,config_fd=4,queue_fd=3,attest=lambda:True),result)
                        self.assertEqual(len(commands),command_count)
                        with self.assertRaises((ValueError,RuntimeError)):
                            native._install_auto_remove_restore_tree_locked(
                                record,config_fd=4,queue_fd=3,attest=lambda:False)
                        self.assertEqual(len(commands),command_count)
                    expected_calls={"pristine":2,"source-ready":1,"staged":1,
                                    "parked":1,"backed-up":1,"installed":0}
                    self.assertEqual(len(commands),expected_calls[state])
                    if state == "installed":
                        history={**record,"phase":op.AUTO_REMOVE_TREE_RESTORED}
                        fresh=previous.with_name("9"*32)
                        shutil.copytree(previous,fresh)
                        (fresh/"bundle-seal.json").unlink()
                        (fresh/"release/voice-plan.json").write_text('{"fresh":1}\n')
                        create_seal(fresh)
                        seal_sha=hashlib.sha256((fresh/"bundle-seal.json").read_bytes()).hexdigest()
                        recovery={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,
                            "detail":detail(fresh.name),"previous":history["previous"],
                            "previous_manifest":history["previous_manifest"],
                            "manifest":{**pin(fresh.name),"seal_sha256":seal_sha},
                            "auto_remove_recovery":{"schema":1,"restored_record":history,
                                "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                                "candidate_seal_sha256":seal_sha,
                                "activation":{"wan":"em0","kernel":"native-managed-kernel-empty"}}}
                        backup=prior.with_name(f"{active.name}-{fresh.name}")
                        def check():
                            return _attest_retired_remove_restore_layout(
                                history,previous,trial,active,owner=uid,recovery_record=recovery)
                        with self.assertRaises((ValueError,RuntimeError)):
                            check()
                        active.rename(backup)
                        shutil.copytree(fresh/"release",active)
                        self.assertEqual(check(),"installed")
                        for path in (backup,active,archive,source,prior):
                            with self.subTest(drift=str(path)):
                                item=path/"voice-plan.json"
                                original=item.read_bytes()
                                item.write_bytes(b"foreign")
                                with self.assertRaises((ValueError,RuntimeError)):
                                    check()
                                item.write_bytes(original)
                        residue=active.parent/f".{active.name}.stage.{fresh.name}"
                        residue.mkdir()
                        with self.assertRaises((ValueError,RuntimeError)):
                            check()
                        residue.rmdir()
                        self.assertEqual(check(),"installed")
                    if state in ("staged","parked","backed-up"):
                        self.assertIn("atomic_resume_tree",commands[0])
                    elif state=="pristine":
                        self.assertIn("atomic_copy_tree",commands[0])
                        self.assertIn("atomic_install_tree",commands[1])
                    elif state=="source-ready":
                        self.assertIn("atomic_install_tree",commands[0])
                else:
                    with self.assertRaises((SharedBundleError,RuntimeError)):
                        _attest_retired_remove_restore_layout(record,previous,trial,active,owner=uid)
                self.assertEqual(verify_seal(previous),old_seal)
                self.assertEqual(verify_seal(trial),new_seal)


    def test_retired_remove_ack_projection_uses_original_logical_path(self):
        from shared_apply_seal import _project_learning_tree, _release_hash
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            trial, active=self.projection_fixture(root)
            logical=Path("/usr/local/etc/zapret2/runtime-v2")
            old=b"original.example\n"
            after=b"original.example\nlearned.example\n"
            (active/"managed/hostlist-user.txt").write_bytes(after)
            archive=active.with_name("retired-trial")
            active.rename(archive)
            plans=({"live":{"user":self.projection_row(logical,"user",old,after)}},)
            uid=os.geteuid()
            self.assertEqual(_project_learning_tree(trial,archive,plans,owner=uid,
                _retired_logical_active=logical)[0],_release_hash(archive,uid))
            with self.assertRaises(SharedBundleError):
                _project_acked_learning_tree(trial,archive,plans,owner=uid)
            with self.assertRaises(SharedBundleError):
                _project_learning_tree(trial,archive,plans,owner=uid,_retired_logical_active=archive)
            with self.assertRaises(SharedBundleError):
                _project_learning_tree(trial,archive,plans,owner=uid,
                    _retired_logical_active=logical,pending={"schema":3,"live":{}})
            (archive/"voice-plan.json").write_text("foreign")
            with self.assertRaises(SharedBundleError):
                _project_learning_tree(trial,archive,plans,owner=uid,_retired_logical_active=logical)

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

    def test_managed_learning_projection_across_ack_boundary(self):
        from dataclasses import replace
        from neutral_shared_apply_source_gate import LearningSingleEditPreimage
        from shared_apply_seal import _project_managed_learning_tree, _release_hash
        uid = os.geteuid()
        digest = lambda data: hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            job, active = self.projection_fixture(Path(tmp))
            target = active / "managed/hostlist-youtube.txt"
            user = active / "managed/hostlist-user.txt"
            original, learned, manual, later = (b"original.example\n", b"learned.example\n",
                b"manual.example\n", b"later.example\n")
            target.write_bytes(learned)
            before = _release_hash(active, uid)
            target.write_bytes(manual)
            after = _release_hash(active, uid)
            successor = job.with_name("c" * 32)
            shutil.copytree(job, successor)
            (successor / "bundle-seal.json").unlink()
            (successor / "release/managed/hostlist-youtube.txt").write_bytes(manual)
            create_seal(successor)
            edit = LearningSingleEditPreimage(job.name,"a"*64,
                digest((job/"bundle-seal.json").read_bytes()), successor.name,"b"*64,
                digest((successor/"bundle-seal.json").read_bytes()),before,after,
                (("managed/hostlist-youtube.txt",digest(learned)),
                 ("managed/hostlist-user.txt",digest(original))),(),
                "hostlist-youtube.txt",digest(learned),digest(manual),(),())
            epoch, ack1, ack2 = "1"*64, "2"*64, "3"*64
            prefix = {"live":{"youtube":self.projection_row(active,"youtube",original,learned)}}
            suffix = {"live":{"youtube":self.projection_row(active,"youtube",manual,later)}}
            tip = dict(cycle=0,sequence=1,slot=None,intent=None,epoch_sha256=epoch,
                previous_ack_sha256=ack1,acked_plans=(prefix,),acked_sha256=(ack1,))
            def run(observation=tip, receipt=edit, anchor=(1,ack1)):
                return _project_managed_learning_tree(job,active,observation,owner=uid,
                    edit=receipt,epoch=epoch,anchor=anchor)
            self.assertEqual(run(),after)
            target.write_bytes(later)
            continued = dict(tip,sequence=2,previous_ack_sha256=ack2,
                acked_plans=(prefix,suffix),acked_sha256=(ack1,ack2))
            self.assertEqual(run(continued),_release_hash(active,uid))
            with self.assertRaises(SharedBundleError):
                _project_acked_learning_tree(job,active,continued["acked_plans"],owner=uid)
            for bad in (dict(continued,acked_sha256=("4"*64,ack2)),
                        dict(continued,previous_ack_sha256="4"*64),
                        dict(continued,cycle=1),dict(continued,slot=job),
                        dict(continued,acked_plans=(prefix,dict(live={"youtube":
                            self.projection_row(active,"youtube",learned,later)})))):
                with self.assertRaises(SharedBundleError):
                    run(bad)
            for bad in (replace(edit,before_tree_sha256="0"*64),
                        replace(edit,after_tree_sha256="0"*64),
                        replace(edit,logical_seal_sha256="0"*64),
                        replace(edit,acked_postimages=tuple(reversed(edit.acked_postimages)))):
                with self.assertRaises(SharedBundleError):
                    run(continued,bad)
            with self.assertRaises(SharedBundleError):
                run(continued,anchor=(0,epoch))
            user.write_bytes(b"foreign.example\n")
            with self.assertRaises(SharedBundleError):
                run(continued)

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
