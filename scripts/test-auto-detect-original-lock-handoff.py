#!/usr/bin/env python3
"""P2k8f: original queue lock -> actual PHP Config flock -> child Python FD.

Portable real-process test of the unchanged open-file descriptions; synthetic
model/owner evidence is NOT installed OPNsense/FD9 acceptance.
"""
from __future__ import annotations

import json
from io import BytesIO
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

BACKEND = Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/Zapret/backend'
sys.path.insert(0, str(BACKEND))
from auto_detect_queue import DurableInbox, QueueSafetyError
from auto_detect_original_lock_handoff import (
    OriginalLockRefused, assert_inherited_config_fd,
    inherited_original_locks, _original_completion_locked,
    read_bounded_original_model, MAX_ORIGINAL_MODEL_WIRE,
)

PHP_FIXTURE = Path(__file__).with_suffix('.php')


def probe_main(argv: list[str]) -> int:
    if len(argv) not in (2, 3) or (len(argv) == 3 and not re.fullmatch(r"[0-9a-f]{32}", argv[2])):
        return 64
    root, config = map(Path, argv[:2])
    preview = argv[2] if len(argv) == 3 else None
    stage = 'payload'
    try:
        payload = json.loads(sys.stdin.read(3 * 1048576 + 1))
        if (not isinstance(payload, dict) or
                set(payload) != {'manual_hostlists', 'global_exclude',
                                 'config_snapshot_sha256'} or
                set(payload['manual_hostlists']) != {'youtube', 'user'} or
                len(payload['config_snapshot_sha256']) != 64):
            return 65
        stage = 'original-inherited-locks'
        queue = DurableInbox(root, owner_uid=os.geteuid())
        with inherited_original_locks(queue, 3, 4, config, owner_uid=os.geteuid()):
            stage = 'native-model-assertion'
            assert queue._held and queue.locked_fd == 3
            assert payload['manual_hostlists']['youtube'] == 'youtube.com\n'
            assert payload['global_exclude'] == '!blocked.example\n'
            # P2k8g: optional disposable-native parent-death witness.
            # The grandchild reports its PID after both real inherited kernel
            # locks have been validated and holds them until the test releases.
            stage = 'child-hold'
            ready = os.environ.get('P2K8G_HOLD_READY')
            release = os.environ.get('P2K8G_HOLD_RELEASE')
            if ready or release:
                if (not ready or not release or
                        Path(ready).parent != Path(release).parent or
                        not Path(ready).parent.is_dir()):
                    return 69
                Path(ready).write_text(str(os.getpid()))
                for _ in range(200):
                    if Path(release).is_file():
                        break
                    time.sleep(0.05)
                else:
                    return 69
            # This fixture does not write destinations or ACK.
            print(json.dumps({'kind': 'original-learning-running-preview',
                              'generation': preview, 'tree_sha256': 'b'*64,
                              'ack_authorized': False} if preview is not None else
                             {'kind': 'destination-and-cursor-committed',
                              'ack_authorized': False}))
        return 0
    except (OriginalLockRefused, QueueSafetyError, KeyError, ValueError,
            AssertionError, OSError, TypeError) as exc:
        # Only private disposable-test diagnostics, never raw Config,
        # pending domains, Python argv or stderr of a real service.
        diagnostic = os.environ.get('P2K8G_CHILD_DIAG')
        if diagnostic:
            reason = str(exc)
            if not re.fullmatch(r'[a-z_]{1,100}', reason):
                reason = 'refused'
            try:
                Path(diagnostic).write_text(
                    f'{stage}:{type(exc).__name__}:{reason}\n')
            except OSError:
                pass
        return 69


class OriginalLockHandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='p2k8f-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.base.chmod(0o700)
        self.producer = self.base / 'producer'
        self.producer.mkdir(mode=0o700)
        (self.producer / 'pending').mkdir(mode=0o700)
        self.config_dir = self.base / 'conf'
        self.config_dir.mkdir(mode=0o700)
        self.config = self.config_dir / 'config.xml'
        self.config.write_text('<opnsense/>')
        self.config.chmod(0o600)
        self.queue = DurableInbox(self.producer, owner_uid=os.geteuid())
        inbox = self.producer / 'inbox.txt'
        inbox.write_text('')
        inbox.chmod(0o600)
        self.segment = self.queue.pending / ('a'*32 + '-' + 'c'*32 + '.txt')
        self.segment.write_text('video.example.co.uk\n')
        self.segment.chmod(0o600)

    def environment(self, *, unlocked_config=False):
        return {**os.environ, 'P2K8F_PYTHON': sys.executable,
                'P2K8F_TEST_SCRIPT': str(Path(__file__).resolve()),
                'P2K8F_QUEUE_PATH': str(self.queue.lock),
                'P2K8F_QUEUE_ROOT': str(self.producer),
                'P2K8F_CONFIG_PATH': str(self.config),
                'P2K8F_UNLOCKED_CONFIG': '1' if unlocked_config else '0'}

    def invoke(self, fd, *, unlocked_config=False):
        return subprocess.run(
            ['php', str(PHP_FIXTURE), 'commit-with-fds', str(fd), self.segment.name],
            pass_fds=(fd,), env=self.environment(unlocked_config=unlocked_config),
            capture_output=True, text=True, timeout=15)

    def test_owner_sized_original_model_fd_wire_and_finite_cap(self):
        data = (b"a.com\n" * 295684) + b"x.io\n"
        self.assertEqual(len(data), 1774109)
        stream = BytesIO(data)
        self.assertEqual(read_bounded_original_model(
            lambda fd, n: stream.read(n)), data)
        too_large = BytesIO(b"x" * (MAX_ORIGINAL_MODEL_WIRE + 1))
        with self.assertRaisesRegex(OriginalLockRefused,
                                    "oversized_original_model"):
            read_bounded_original_model(lambda fd, n: too_large.read(n))

    def test_actual_three_process_handoff_and_retained_pending(self):
        # The same original queue FD stays open across two exec boundaries,
        # while the Config FD remains held during the P1 child transaction.
        with self.queue.exclusive():
            fd = self.queue.locked_fd
            result = self.invoke(fd)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(json.loads(result.stdout)['ack_authorized'])
            self.assertEqual(self.queue.locked_fd, fd)
            self.assertTrue(self.segment.exists())
        self.assertTrue(self.segment.exists())
        self.assertFalse(self.queue._held)

    def test_whole_original_queue_owner_function_not_a_new_daemon(self):
        # This invokes the production outer queue owner helper; no native
        # observer and no cron/configd enrollment is implied by the fixture.
        from unittest.mock import patch
        with patch.dict(os.environ, self.environment()):
            with self.queue.exclusive():
                result = _original_completion_locked(
                    self.queue, self.segment, php_bin='php',
                    php_script=PHP_FIXTURE, timeout=15)
        self.assertFalse(result['ack_authorized'])
        self.assertTrue(self.segment.exists())

    def test_stopped_learning_reuses_same_fd9_config_bridge_only(self):
        from unittest.mock import patch
        generation = "a" * 32
        pending = self.queue.pending / generation
        accepted = {
            "kind": "original-learning-minute-completed",
            "processed": True, "generation": generation,
            "ack_authorized": False,
        }
        with self.queue.exclusive():
            with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                 patch("auto_detect_original_lock_handoff.subprocess.run",
                       return_value=subprocess.CompletedProcess(
                           ["php"], 0, json.dumps(accepted).encode(), b"")) as run:
                result = _original_completion_locked(
                    self.queue, pending, php_bin="php",
                    php_script=PHP_FIXTURE, timeout=15,
                    learning=True, stopped_learning=True)
            self.assertEqual(result, accepted)
            kwargs = run.call_args.kwargs
            self.assertEqual(
                run.call_args.args[0][2], "commit-stopped-learning-with-fds")
            self.assertIn(self.queue.locked_fd, kwargs["pass_fds"])
            self.assertIn(9, kwargs["pass_fds"])
            with self.assertRaisesRegex(
                    OriginalLockRefused, "invalid_original_pending_cycle"):
                _original_completion_locked(
                    self.queue, pending, php_bin="php",
                    php_script=PHP_FIXTURE, timeout=15,
                    stopped_learning=True)
            with self.assertRaisesRegex(
                    OriginalLockRefused, "invalid_original_pending_cycle"):
                _original_completion_locked(
                    self.queue, pending, php_bin="php",
                    php_script=PHP_FIXTURE, timeout=15,
                    retired=True, learning=True, stopped_learning=True)

    def test_pending_auto_learning_bridge_pins_exact_wal_and_original_fds(self):
        from unittest.mock import patch
        from auto_detect_owner import PendingAutoLearningScope
        generation = "a" * 32
        scope = PendingAutoLearningScope(generation, "b" * 64)
        pending = self.queue.pending / generation
        accepted = {"kind": "original-learning-minute-completed", "processed": True,
                    "generation": generation, "ack_authorized": False}
        with self.queue.exclusive(), patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                patch.object(PendingAutoLearningScope, "require_empty_ipfw",
                             return_value="exact-proof") as check, \
                patch("auto_detect_original_lock_handoff.subprocess.run",
                      return_value=subprocess.CompletedProcess(
                          ["php"], 0, json.dumps(accepted).encode(), b"")) as run:
            kwargs = dict(php_bin="php", php_script=PHP_FIXTURE, timeout=15,
                          learning=True, stopped_learning=True, _pending_auto_scope=scope)
            self.assertEqual(_original_completion_locked(self.queue, pending, **kwargs), accepted)
            self.assertEqual(run.call_args.args[0][2:], [
                "commit-pending-auto-learning-with-fds", str(self.queue.locked_fd),
                generation, scope.wal_sha256])
            self.assertEqual(run.call_args.kwargs["pass_fds"], (self.queue.locked_fd, 9))
            self.assertEqual(check.call_count, 2)
            for change in ({"stopped_learning": False}, {"preview_stop": True},
                           {"_pending_auto_scope": object()},
                           {"_pending_auto_scope": PendingAutoLearningScope("c"*32, "b"*64)}):
                with self.assertRaises(OriginalLockRefused):
                    _original_completion_locked(self.queue, pending, **{**kwargs, **change})
            check.side_effect = ["exact-proof", "changed-proof"]
            with self.assertRaisesRegex(OriginalLockRefused, "pending_auto_learning_owner_raced"):
                _original_completion_locked(self.queue, pending, **kwargs)

    def test_stop_preview_uses_original_bridge_and_never_accepts_commit_receipt(self):
        from unittest.mock import patch
        generation = "a" * 32
        pending = self.queue.pending / generation
        accepted = {"kind": "original-learning-stop-preview", "generation": generation,
                    "tree_sha256": "b" * 64, "ack_authorized": False}
        with self.queue.exclusive():
            for reply in (accepted, {**accepted, "ack_authorized": True},
                          {**accepted, "generation": "c" * 32},
                          {**accepted, "kind": "original-learning-minute-completed"},
                          {**accepted, "tree_sha256": "not-a-digest"}):
                with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                     patch("auto_detect_original_lock_handoff.subprocess.run",
                           return_value=subprocess.CompletedProcess(
                               ["php"], 0, json.dumps(reply).encode(), b"")) as run:
                    kwargs = dict(php_bin="php", php_script=PHP_FIXTURE, timeout=15,
                                  learning=True, stopped_learning=True, preview_stop=True)
                    if reply == accepted:
                        self.assertEqual(_original_completion_locked(
                            self.queue, pending, **kwargs), accepted)
                        self.assertEqual(run.call_args.args[0][2], "preview-stopped-learning-with-fds")
                        self.assertIn(9, run.call_args.kwargs["pass_fds"])
                        self.assertIn(self.queue.locked_fd, run.call_args.kwargs["pass_fds"])
                    else:
                        with self.assertRaisesRegex(OriginalLockRefused, "unqualified_original_stop_preview"):
                            _original_completion_locked(self.queue, pending, **kwargs)
            with self.assertRaisesRegex(OriginalLockRefused, "invalid_original_pending_cycle"):
                _original_completion_locked(self.queue, pending, php_bin="php",
                    php_script=PHP_FIXTURE, timeout=15, learning=True, preview_stop=True)

    def test_running_preview_preserves_original_fds_and_refuses_mutation_receipts(self):
        from unittest.mock import patch
        generation = "a" * 32
        pending = self.queue.pending / generation
        accepted = {"kind": "original-learning-running-preview", "generation": generation,
                    "tree_sha256": "b" * 64, "ack_authorized": False}
        kwargs = dict(php_bin="php", php_script=PHP_FIXTURE, timeout=15, learning=True)
        with self.queue.exclusive():
            before = tuple((p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns,
                            p.stat().st_ctime_ns) for p in (self.config, self.segment))
            # Actual PHP -> Python descriptor transport, with fixture owner/model.
            if not sys.platform.startswith("freebsd"):
                with patch.dict(os.environ, self.environment()), \
                     patch("voice_ipfw_adapter.require_lifecycle_lock", side_effect=AssertionError("FD9")):
                    self.assertEqual(_original_completion_locked(self.queue, pending, **kwargs,
                                         running_preview="detached"), accepted)
            for mode in ("locked", "detached"):
                for reply in (accepted, {**accepted, "ack_authorized": True},
                              {**accepted, "generation": "c" * 32},
                              {**accepted, "kind": "original-learning-minute-completed"}):
                    with patch("voice_ipfw_adapter.require_lifecycle_lock") as fd9, \
                         patch("auto_detect_original_lock_handoff.subprocess.run",
                               return_value=subprocess.CompletedProcess([], 0,
                                   json.dumps(reply).encode(), b"")) as run:
                        if reply == accepted:
                            self.assertEqual(_original_completion_locked(self.queue, pending, **kwargs,
                                                 running_preview=mode), accepted)
                            self.assertEqual(run.call_args.args[0][2],
                                "preview-running-learning-with-fds" if mode == "locked" else
                                "observe-running-learning-with-fds")
                            self.assertEqual(run.call_args.kwargs["pass_fds"],
                                (self.queue.locked_fd, 9) if mode == "locked" else (self.queue.locked_fd,))
                        else:
                            with self.assertRaisesRegex(OriginalLockRefused, "unqualified_original_running_preview"):
                                _original_completion_locked(self.queue, pending, **kwargs, running_preview=mode)
                        self.assertEqual(fd9.call_count, int(mode == "locked"))
            for change in ({"learning": False}, {"stopped_learning": True},
                           {"retired": True}, {"preview_stop": True}, {"running_preview": "invalid"}):
                with self.assertRaisesRegex(OriginalLockRefused, "invalid_original_pending_cycle"):
                    _original_completion_locked(self.queue, pending,
                        **{**kwargs, "running_preview": "detached", **change})
            self.assertEqual(before, tuple((p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns,
                            p.stat().st_ctime_ns) for p in (self.config, self.segment)))

    def test_prepared_preview_is_distinct_and_never_grants_ack(self):
        import contextlib
        import types
        from unittest.mock import patch, MagicMock
        import auto_detect_original_lock_handoff as handoff
        import auto_detect_original_v2_model as model
        import shared_apply_operation as operation
        generation, candidate = "a" * 32, "b" * 64
        proof = types.SimpleNamespace(generation=generation, operation_id=generation,
                                      owner_candidate_sha256=candidate)
        record = {"phase": "prepared", "previous": {"id": generation, "candidate": candidate}}
        reply = {"kind": "original-learning-prepared-preview", "generation": generation,
                 "tree_sha256": "c" * 64, "ack_authorized": False}
        payload = {"manual_hostlists": {"youtube": "", "user": ""}, "global_exclude": "",
                   "config_snapshot_sha256": candidate}
        writer = MagicMock()
        with self.queue.exclusive():
            args = dict(php_bin="php", php_script=PHP_FIXTURE, timeout=15,
                        learning=True, running_preview="prepared")
            for response in (reply, {**reply, "kind": "original-learning-running-preview"},
                             {**reply, "ack_authorized": True}, {**reply, "generation": "d" * 32}):
                with patch("voice_ipfw_adapter.require_lifecycle_lock") as fd9, \
                     patch.object(handoff.subprocess, "run", return_value=subprocess.CompletedProcess(
                         [], 0, json.dumps(response).encode(), b"")) as run:
                    if response == reply:
                        self.assertEqual(_original_completion_locked(self.queue, self.queue.pending / generation,
                                                                     **args), reply)
                        self.assertEqual(run.call_args.args[0][2], "preview-prepared-learning-with-fds")
                        self.assertEqual(run.call_args.kwargs["pass_fds"], (self.queue.locked_fd, 9))
                        fd9.assert_called_once()
                    else:
                        with self.assertRaises(OriginalLockRefused):
                            _original_completion_locked(self.queue, self.queue.pending / generation, **args)
        with contextlib.ExitStack() as stack:
            for name, value in (("sys.platform", "freebsd15"), ("os.geteuid", lambda: 0),
                                ("pwd.getpwnam", lambda name: types.SimpleNamespace(pw_gid=1))):
                stack.enter_context(patch(name, value))
            stack.enter_context(patch.object(handoff, "inherited_original_locks",
                return_value=contextlib.nullcontext()))
            stack.enter_context(patch.object(handoff, "DestinationCommit", return_value=writer))
            stack.enter_context(patch.object(operation, "SharedApplyOperation",
                return_value=types.SimpleNamespace(read=lambda: record)))
            attest = stack.enter_context(patch.object(handoff, "_prepared_preview_owner", return_value=proof))
            terminal = stack.enter_context(patch.object(handoff, "_running_preview_owner",
                side_effect=AssertionError("terminal owner")))
            locked = stack.enter_context(patch.object(model, "preview_original_acked_learning_tree_locked",
                return_value="c" * 64))
            mutate = stack.enter_context(patch.object(model, "process_original_learning_cycle",
                side_effect=AssertionError("P1 writer")))
            self.assertEqual(handoff._native_fd_child(generation, payload, learning=True,
                                                     running_preview="prepared"), reply)
            writer.exclusive_targets.assert_called_once_with(existing_only=True)
            locked.assert_called_once(); mutate.assert_not_called(); terminal.assert_not_called()
            self.assertTrue(all(call.args == (record,) and call.kwargs == {"config_fd": 4}
                                for call in attest.call_args_list))
            locked.reset_mock()
            for bad_id, bad_payload in (("d"*32, payload), (generation, {**payload,
                    "config_snapshot_sha256": "d"*64})):
                with self.assertRaises(OriginalLockRefused):
                    handoff._native_fd_child(bad_id, bad_payload, learning=True, running_preview="prepared")
            locked.assert_not_called(); mutate.assert_not_called()

    def test_prepared_locked_observation_borrows_original_fds(self):
        import fcntl
        from contextlib import ExitStack
        from types import SimpleNamespace
        from unittest.mock import patch
        import auto_detect_original_lock_handoff as handoff
        import auto_detect_original_v2_model as model
        import auto_detect_post_drop as post_drop
        import auto_detect_owned_sources as owned
        prior, candidate = "a" * 32, "b" * 64
        record = {"schema":1, "phase":"prepared",
            "detail":{"id":"d" * 32,"base":candidate,"candidate":"e" * 64,
                      "page":"strategies","changed_fields":["hostlist.youtubedomains"]},
            "previous":{"id":prior,"candidate":candidate,"page":"strategies"},
            "manifest":{"schema":2},"previous_manifest":{"schema":2}}
        proof = SimpleNamespace(generation=prior,operation_id=prior,
            learning=((1,"youtube","/owned/youtube.txt"),))
        lock = self.base / "target.lock"
        lock.touch(mode=0o600)
        owned_root = self.base / "owned"
        queue = DurableInbox(self.producer, owner_uid=os.geteuid())
        data = {"youtube":"learned.example.org\n","user":""}
        with ExitStack() as stack:
            stack.enter_context(self.queue.exclusive())
            config = stack.enter_context(self.config.open("rb"))
            fcntl.flock(config.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fd9 = stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch.object(handoff,"CONFIG_PATH",self.config))
            # Portable real kernel locks; only native owner and ACK evidence
            # are substituted. No nested PHP process is permitted.
            stack.enter_context(patch.object(handoff,"_prepared_preview_owner",return_value=proof))
            stack.enter_context(patch.object(handoff,"AUTO_LOCK",lock))
            stack.enter_context(patch.object(handoff,"OWNED_ROOT",owned_root))
            stack.enter_context(patch.object(post_drop,"_original_epoch_queue",
                return_value=(queue,SimpleNamespace(uid=os.geteuid()))))
            stack.enter_context(patch.object(handoff,"assert_inherited_config_fd",
                side_effect=lambda fd,path,**kw: assert_inherited_config_fd(fd,path,owner_uid=os.geteuid())))
            read = stack.enter_context(patch.object(owned,"read_owned",side_effect=lambda *a,**kw: dict(data)))
            nested = stack.enter_context(patch.object(handoff.subprocess,"run",side_effect=AssertionError("nested PHP")))
            def project(writer, actual, work, **kw):
                self.assertIs(writer.queue,queue)
                self.assertTrue(queue._held and writer._gui_held)
                self.assertEqual(queue.locked_fd,self.queue.locked_fd)
                self.assertEqual(kw["config_fd"],config.fileno())
                with lock.open("rb") as foreign:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(foreign,fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(kw["attest"](),proof)
                return "c" * 64
            ack = stack.enter_context(patch.object(model,"preview_original_acked_learning_tree_locked",side_effect=project))
            args = dict(queue_fd=self.queue.locked_fd,config_fd=config.fileno())
            with handoff.prepared_learning_observation_locked(record,**args) as (tree, sources):
                self.assertEqual((tree,sources),("c" * 64,{k:v.encode() for k,v in data.items()}))
                sources["youtube"] = b"different"
            self.assertEqual(ack.call_count,2)
            self.assertFalse(queue._held)
            self.assertTrue(self.queue._held)
            with self.assertRaises(OriginalLockRefused):
                with handoff.prepared_learning_observation_locked(record,**args):
                    data["user"] = "raced.example.org\n"
            for fd in (9,config.fileno(),True,2):
                with self.assertRaises(OriginalLockRefused):
                    with handoff.prepared_learning_observation_locked(record,queue_fd=fd,config_fd=config.fileno()):
                        self.fail("foreign scope")
            with self.queue.lock.open("rb") as other:
                with self.assertRaises(QueueSafetyError):
                    with handoff.prepared_learning_observation_locked(record,queue_fd=other.fileno(),config_fd=config.fileno()):
                        self.fail("foreign queue description")
            nested.assert_not_called()
            self.assertTrue(fd9.called)
            self.assertTrue(read.called)

    def test_prepared_preview_owner_is_exact_and_private(self):
        import contextlib
        from dataclasses import replace
        from unittest.mock import patch, Mock
        import auto_detect_original_lock_handoff as handoff
        import auto_detect_owner as owner
        import shared_apply_operation as operation
        generation, candidate = "a"*32, "b"*64
        prior = {"id": generation, "candidate": candidate, "page": "strategies"}
        detail = {"id": "d"*32, "base": candidate, "candidate": "c"*64,
                  "page": "strategies", "changed_fields": ["hostlist.youtubedomains"]}
        record = {"schema": 1, "phase": "prepared", "detail": detail, "previous": prior,
                  "manifest": {"schema": 2}, "previous_manifest": {"schema": 2}}
        proof = owner.LearningGenerationProof(owner.OwnerToken(1234, "birth", owner.CHILD_EXEC),
            generation, generation, candidate, "e"*64, "f"*64, ())
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("sys.platform", "freebsd15"))
            stack.enter_context(patch("os.geteuid", return_value=0))
            fd9 = stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            store = Mock(read=Mock(return_value=record))
            stack.enter_context(patch.object(operation, "SharedApplyOperation", return_value=store))
            pins = stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            native = stack.enter_context(patch.object(owner, "_attest_core", return_value=proof))
            child = stack.enter_context(patch.object(owner, "attest_prepared_ordinary_learning_predecessor",
                                                      return_value=(proof, "1"*64)))
            self.assertEqual(handoff._prepared_preview_owner(record), proof)
            self.assertEqual(native.call_args.kwargs["pending_ordinary_record"], record)
            child.assert_not_called()
            self.assertEqual(handoff._prepared_preview_owner(record, config_fd=4), proof)
            child.assert_called_once_with(record, 4)
            self.assertEqual(pins.call_count, 4)
            for invalid in ({**record, "phase": "committed"}, {**record, "found": {}},
                            {**record, "previous_manifest": {"schema": 1}},
                            {**record, "detail": {**detail, "changed_fields": ["general.waninterface"]}},
                            {**record, "detail": {**detail, "changed_fields": ["hostlist.youtubedomains"]*2}}):
                self.assertFalse(handoff._prepared_preview_scope(invalid))
                with self.assertRaises(OriginalLockRefused):
                    handoff._prepared_preview_owner(invalid)
            native.return_value = replace(proof, owner_candidate_sha256="9"*64)
            with self.assertRaises(OriginalLockRefused):
                handoff._prepared_preview_owner(record)
            native.return_value = proof
            store.read.side_effect = (record, {**record, "phase": "restored"})
            with self.assertRaises(OriginalLockRefused):
                handoff._prepared_preview_owner(record)
            store.read.side_effect = None
            fd9.side_effect = RuntimeError("no FD9")
            native.reset_mock()
            with self.assertRaises(RuntimeError):
                handoff._prepared_preview_owner(record)
            native.assert_not_called()

    def test_running_preview_child_never_enters_writer_or_ack_path(self):
        import contextlib
        import types
        from unittest.mock import patch, MagicMock
        import auto_detect_original_lock_handoff as handoff
        import auto_detect_original_v2_model as model
        import shared_apply_operation as operation
        generation = "a" * 32
        candidate = "b" * 64
        proof = types.SimpleNamespace(generation=generation, operation_id=generation,
                                      owner_candidate_sha256=candidate)
        payload = {"manual_hostlists": {"youtube": "", "user": ""},
                   "global_exclude": "", "config_snapshot_sha256": candidate}
        record = {"phase": "committed", "detail": {"id": generation, "candidate": candidate}}
        writer = MagicMock()
        for mode in ("locked", "detached"):
            with contextlib.ExitStack() as stack:
                for name, value in (("sys.platform", "freebsd15"),
                                    ("os.geteuid", lambda: 0),
                                    ("pwd.getpwnam", lambda name: types.SimpleNamespace(pw_gid=1))):
                    stack.enter_context(patch(name, value))
                stack.enter_context(patch.object(handoff, "inherited_original_locks",
                    return_value=contextlib.nullcontext()))
                stack.enter_context(patch.object(handoff, "DestinationCommit", return_value=writer))
                stack.enter_context(patch.object(operation, "SharedApplyOperation",
                    return_value=types.SimpleNamespace(read=lambda: record)))
                attest = stack.enter_context(patch.object(handoff, "_running_preview_owner", return_value=proof))
                locked = stack.enter_context(patch.object(model, "preview_original_acked_learning_tree_locked",
                                                          return_value="c" * 64))
                detached = stack.enter_context(patch.object(model, "observe_original_acked_learning_tree_locked",
                                                            return_value="c" * 64))
                mutate = stack.enter_context(patch.object(model, "process_original_learning_cycle",
                                                         side_effect=AssertionError("P1 writer")))
                writer.reset_mock()
                reply = handoff._native_fd_child(generation, payload, learning=True, running_preview=mode)
                self.assertEqual(reply, {"kind": "original-learning-running-preview", "generation": generation,
                    "tree_sha256": "c" * 64, "ack_authorized": False})
                writer.exclusive_targets.assert_called_once_with(existing_only=True)
                called, unused = (locked, detached) if mode == "locked" else (detached, locked)
                called.assert_called_once(); unused.assert_not_called(); mutate.assert_not_called()
                self.assertTrue(all(call.kwargs == {"detached": mode == "detached"}
                                    for call in attest.call_args_list))
                called.reset_mock()
                with self.assertRaisesRegex(OriginalLockRefused, "original_running_preview_config_changed"):
                    handoff._native_fd_child(generation, {**payload, "config_snapshot_sha256": "d"*64},
                                             learning=True, running_preview=mode)
                called.assert_not_called(); mutate.assert_not_called()

    def test_running_managed_terminal_preview_consumes_logical_config_physical_epoch(self):
        import contextlib
        from types import SimpleNamespace
        from unittest.mock import patch, MagicMock
        import auto_detect_original_lock_handoff as handoff
        import auto_detect_original_v2_model as model
        import auto_detect_owner as owner
        import shared_apply_operation as operation
        generation, logical = "a"*32, "d"*32
        physical_candidate, logical_candidate, epoch = "b"*64, "e"*64, "f"*64
        proof = owner.LearningGenerationProof(owner.OwnerToken(1234,"birth",owner.CHILD_EXEC),
            generation,generation,physical_candidate,"1"*64,"2"*64,())
        prior = dict(id=generation,candidate=physical_candidate)
        detail = dict(id=logical,candidate=logical_candidate)
        record = dict(phase="committed",detail=detail,previous=prior,manifest={"schema":2},
                      previous_manifest={"schema":2},managed_learning_terminal={"learning":{"epoch_sha256":epoch}})
        pair = ((detail,record["manifest"]),(prior,record["previous_manifest"]),object(),(0,epoch))
        payload = {"manual_hostlists":{"youtube":"","user":""},"global_exclude":"",
                   "config_snapshot_sha256":logical_candidate}
        writer = MagicMock()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("sys.platform","freebsd15"))
            stack.enter_context(patch("os.geteuid",return_value=0))
            stack.enter_context(patch("pwd.getpwnam",return_value=SimpleNamespace(pw_gid=1)))
            stack.enter_context(patch.object(handoff,"inherited_original_locks",return_value=contextlib.nullcontext()))
            stack.enter_context(patch.object(handoff,"DestinationCommit",return_value=writer))
            store = MagicMock(read=MagicMock(return_value=record))
            stack.enter_context(patch.object(operation,"SharedApplyOperation",return_value=store))
            stack.enter_context(patch.object(operation,"_managed_learning_terminal_pair",return_value=pair))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            stack.enter_context(patch.object(owner,"_attest_core",return_value=proof))
            observe = stack.enter_context(patch.object(owner,"attest_managed_learning_terminal",return_value=(proof,epoch)))
            project = stack.enter_context(patch.object(model,"preview_original_acked_learning_tree_locked",return_value="c"*64))
            mutate = stack.enter_context(patch.object(model,"process_original_learning_cycle",side_effect=AssertionError("P1 writer")))
            self.assertEqual(handoff._running_preview_owner(generation,detached=False),proof)
            observe.assert_not_called()
            self.assertEqual(handoff._native_fd_child(generation,payload,learning=True,running_preview="locked"),
                dict(kind="original-learning-running-preview",generation=generation,tree_sha256="c"*64,ack_authorized=False))
            project.assert_called_once()
            self.assertIs(project.call_args.kwargs["managed_terminal_record"],record)
            self.assertTrue(all(call.args==(record,4) for call in observe.call_args_list))
            project.reset_mock()
            for name,data,mode in ((logical,payload,"locked"),
                    (generation,{**payload,"config_snapshot_sha256":physical_candidate},"locked"),
                    (generation,payload,"detached")):
                with self.assertRaises(OriginalLockRefused):
                    handoff._native_fd_child(name,data,learning=True,running_preview=mode)
            project.assert_not_called()
            mutate.assert_not_called()

    def test_stopped_learning_config_child_timeout_and_return_code_are_bounded(self):
        from unittest.mock import patch
        generation = "a" * 32
        pending = self.queue.pending / generation
        with self.queue.exclusive():
            with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                 patch("auto_detect_original_lock_handoff.subprocess.run",
                       side_effect=subprocess.TimeoutExpired(["php"], 25)):
                with self.assertRaisesRegex(OriginalLockRefused,
                                            "original_config_child_deadline"):
                    _original_completion_locked(
                        self.queue, pending, php_bin="php", php_script=PHP_FIXTURE,
                        timeout=25, learning=True, stopped_learning=True)
            with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                 patch("auto_detect_original_lock_handoff.subprocess.run",
                       return_value=subprocess.CompletedProcess(["php"], 69, b"", b"")):
                with self.assertRaisesRegex(OriginalLockRefused,
                                            "original_config_child_rc69"):
                    _original_completion_locked(
                        self.queue, pending, php_bin="php", php_script=PHP_FIXTURE,
                        timeout=25, learning=True, stopped_learning=True)

    def test_unlocked_or_foreign_queue_fd_refuses(self):
        fd = os.open(self.queue.lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            result = self.invoke(fd)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(self.segment.exists())
        finally:
            os.close(fd)
        unrelated = self.base / 'unrelated.lock'
        unrelated.write_text('')
        unrelated.chmod(0o600)
        fd = os.open(unrelated, os.O_RDWR)
        try:
            with self.queue.exclusive():
                result = self.invoke(fd)
                self.assertNotEqual(result.returncode, 0)
        finally:
            os.close(fd)
        self.assertTrue(self.segment.exists())

    def test_config_save_style_early_unlock_refuses_without_ack(self):
        with self.queue.exclusive():
            result = self.invoke(self.queue.locked_fd, unlocked_config=True)
            self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.segment.exists())

    def test_config_wrong_inode_and_unlocked_are_not_lock_proof(self):
        with self.queue.exclusive():
            with self.assertRaises(OriginalLockRefused):
                assert_inherited_config_fd(self.queue.locked_fd, self.config,
                                            owner_uid=os.geteuid())
        with open(self.config, 'rb') as unlocked:
            with self.assertRaisesRegex(OriginalLockRefused, 'unlocked'):
                assert_inherited_config_fd(unlocked.fileno(), self.config,
                                            owner_uid=os.geteuid())

    def test_dynamic_native_config_uid_restricted_to_original_path(self):
        with open(self.config, 'rb') as fake:
            with self.assertRaisesRegex(OriginalLockRefused, 'invalid_original_config_fd'):
                assert_inherited_config_fd(fake.fileno(), self.config,
                                            owner_uid=None)
        self.assertTrue(self.segment.exists())

    def test_native_writer_cli_is_restricted_and_never_accepts_fake_origin(self):
        from auto_detect_original_lock_handoff import main
        self.assertEqual(main([]), 64)
        self.assertEqual(main(['commit-fds','anything']), 64)
        self.assertTrue(self.segment.exists())

    def test_only_current_v2_native_composer_is_disabled_off_platform(self):
        from auto_detect_original_lock_handoff import run_native_original_v2_cycle_once
        with self.assertRaisesRegex(OriginalLockRefused, 'original_native_fd9_required'):
            run_native_original_v2_cycle_once()
        self.assertTrue(self.segment.exists())


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == '--child-probe':
        raise SystemExit(probe_main(sys.argv[2:]))
    unittest.main()
