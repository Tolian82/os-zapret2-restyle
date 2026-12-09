#!/usr/bin/env python3
"""S05f1 source RED→GREEN: unsupported reload --check to read-only refusal."""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
from component_inventory import classify
from lifecycle_result import FIELDS
import reload_check_readonly as cli


class OriginalReloadCheck(unittest.TestCase):
    @staticmethod
    def facts(runtime, **updates):
        d = {"plugin": "installed", "engine": "valid", "config": "initialized",
             "manifest": "valid", "runtime": runtime}
        d.update(updates)
        return classify(d)

    def output(self, fact, *, json_mode=True):
        with patch.object(cli, "collect", return_value=fact), \
                patch.object(cli, "observe_native_stopped", return_value=None):
            with patch("builtins.print") as emit:
                rc = cli.main(["reload_check_readonly.py"] +
                              (["--json"] if json_mode else []))
        return rc, emit.call_args.args[0]

    def test_stopped_always_not_running_without_start(self):
        for edits in ({}, {"plugin": "absent", "engine": "absent",
                           "config": "absent", "manifest": "missing"},
                      {"engine": "absent", "manifest": "missing"},
                      {"config": "absent", "manifest": "missing"}):
            with self.subTest(edits=edits):
                rc, raw = self.output(self.facts("STOPPED", **edits))
                row = json.loads(raw)
                self.assertEqual((rc, row["decision"], row["code"]),
                                 (1, "NOT_RUNNING", "NOT_RUNNING"))
                self.assertEqual(row["runtime_state"], "STOPPED")
                self.assertEqual(row["authorization"], "NONE")
                self.assertFalse(row["physical_transition_allowed"])
                self.assertFalse(row["semantic_diff_verified"])

    def test_stopped_preflight_refuses_unfinished_protected_operation(self):
        # A genuine protected package record may coexist with a physically
        # stopped process. No FD9 or mutation is needed to refuse admission.
        import reload_check_admission as admission
        import component_inventory_opnsense as inventory
        import shared_apply_operation as operation
        import voice_ipfw_adapter as ipfw
        import contextlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pending = root / 'operation.json'
            pending.write_bytes(b'protected original obligation')
            before = (pending.read_bytes(), pending.stat().st_ino,
                      pending.stat().st_mtime_ns, pending.stat().st_ctime_ns)
            facts = self.facts('STOPPED', manifest='missing')
            with contextlib.ExitStack() as stack:
                for name, value in (('STATE', root), ('PKG', pending),
                                    ('SETUP', root / 'setup'), ('LAB', root / 'lab'),
                                    ('SETUP_PID', root / 'setup.pid')):
                    stack.enter_context(patch.object(admission, name, value))
                stack.enter_context(patch.object(cli, 'collect', return_value=facts))
                stack.enter_context(patch.object(inventory, 'probe_owner', return_value=('missing', 'STOPPED')))
                stack.enter_context(patch.object(operation.SharedApplyOperation, 'read', return_value=None))
                stack.enter_context(patch.object(sys, 'platform', 'freebsd15'))
                stack.enter_context(patch.object(os, 'geteuid', return_value=0))
                fd9 = stack.enter_context(patch.object(ipfw, 'require_lifecycle_lock', side_effect=AssertionError('FD9')))
                with patch('builtins.print') as emit:
                    rc = cli.main(['reload_check_readonly.py', '--json'])
                row = json.loads(emit.call_args.args[0])
                self.assertEqual((rc, row['decision']), (2, 'REFUSE'))
                self.assertFalse(row['physical_transition_allowed'])
                self.assertEqual(before, (pending.read_bytes(), pending.stat().st_ino,
                    pending.stat().st_mtime_ns, pending.stat().st_ctime_ns))
                pending.unlink()
                # Setup's original rollback/first-install state may remain
                # after its launcher PID disappears. No active engine is
                # required for those protected obligations to block Reload.
                for name in ('runtime-rollback', 'first-install.intent'):
                    marker = root / name
                    marker.write_bytes(b'protected Setup obligation')
                    with self.subTest(marker=name), patch('builtins.print') as emit:
                        rc = cli.main(['reload_check_readonly.py', '--json'])
                        self.assertEqual((rc, json.loads(emit.call_args.args[0])['decision']),
                                         (2, 'REFUSE'))
                        self.assertEqual(marker.read_bytes(), b'protected Setup obligation')
                    marker.unlink()
                with patch('builtins.print') as emit:
                    rc = cli.main(['reload_check_readonly.py', '--json'])
                self.assertEqual((rc, json.loads(emit.call_args.args[0])['decision']),
                                 (1, 'NOT_RUNNING'))
                fd9.assert_not_called()

    def test_running_observation_race_does_not_infer_stopped(self):
        # A concurrent operation can remove the running process after the
        # initial inventory. The failed RUNNING witness must not bypass the
        # independent STOPPED admission or imply a clean terminal owner.
        import reload_check_runtime as runtime
        first = self.facts('RUNNING')
        later = self.facts('STOPPED', manifest='missing')
        with patch.object(cli, 'collect', side_effect=[first, later]), \
                patch.object(runtime, 'observe_native_running_pair',
                             side_effect=ValueError('RACING_OWNER')), \
                patch.object(cli, 'observe_native_stopped',
                             side_effect=ValueError('PENDING_OPERATION')), \
                patch('builtins.print') as emit:
            rc = cli.main(['reload_check_readonly.py', '--json'])
        row = json.loads(emit.call_args.args[0])
        self.assertEqual((rc, row['decision']), (2, 'REFUSE'))
        self.assertFalse(row['physical_transition_allowed'])
        self.assertFalse(row['semantic_diff_verified'])

    def test_running_and_unverified_never_infer_safe_or_restart(self):
        for runtime, changes in (("RUNNING", {}), ("RUNNING", {"config": "invalid"}),
                                 ("INCOMPLETE", {}), ("FOREIGN_OR_UNVERIFIED", {}),
                                 ("UNKNOWN", {})):
            with self.subTest(runtime=runtime):
                rc, raw = self.output(self.facts(runtime, **changes))
                data = json.loads(raw)
                self.assertEqual((rc, data["decision"]), (2, "REFUSE"))
                self.assertEqual(data["runtime_state"], runtime)
                self.assertEqual(data["verification"], "refused")
                self.assertFalse(data["semantic_diff_verified"])
                for forbidden in ("RELOAD_SAFE", "RESTART_REQUIRED", "--filter-"):
                    self.assertNotIn(forbidden, raw)

    def test_unknown_errors_redacted(self):
        for error in (RuntimeError("IPFW 192.0.2.11"),
                      ValueError("token=private /conf/config.xml"),
                      OSError("--filter-tcp=443")):
            with self.subTest(error=type(error).__name__):
                with patch.object(cli, "collect", side_effect=error):
                    with patch("builtins.print") as emit:
                        rc = cli.main(["reload_check_readonly.py", "--json"])
                raw = emit.call_args.args[0]
                self.assertEqual(rc, 2)
                self.assertEqual(json.loads(raw)["runtime_state"], "UNKNOWN")
                for leak in ("192.0.2.11", "token=", "/conf/", "--filter-"):
                    self.assertNotIn(leak, raw)
        with self.assertRaises(ValueError):
            cli.project_preflight({"components": {"runtime": "RUNNING"}})

    def test_plain_output_and_invalid_options_before_probe(self):
        rc, raw = self.output(self.facts("STOPPED"), json_mode=False)
        self.assertEqual((rc, raw), (1, "reload-check=NOT_RUNNING"))
        rc, raw = self.output(self.facts("RUNNING"), json_mode=False)
        self.assertEqual((rc, raw), (2, "reload-check=REFUSE"))
        with patch.object(cli, "collect", side_effect=AssertionError("no read")):
            self.assertEqual(cli.main(["reload_check_readonly.py", "--force"]), 64)
        shell = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "no-new-FD9"
            env = {**os.environ, "SCRIPT_DIR": str(shell.parent),
                   "BACKEND_DIR": str(BACKEND),
                   "PYTHONDONTWRITEBYTECODE": "1",
                   "LIFECYCLE_LOCK_FILE": str(lock)}
            for argv, expected in (
                (["reload", "--json"], 64),
                (["reload", "--force"], 64),
                (["reload", "--check", "--force"], 64),
                (["reload", "--check", "--json", "--force"], 64),
                (["reload", "--check", "--json", "--json"], 64),
                (["reload", "--check", "/conf/config.xml"], 64),
            ):
                with self.subTest(argv=argv):
                    p = subprocess.run(["/bin/sh", str(shell), *argv],
                                       capture_output=True, text=True,
                                       env=env, timeout=15)
                    self.assertEqual(p.returncode, expected, (argv, p.stderr))
                    self.assertEqual(p.stdout, "")
                    self.assertFalse(lock.exists())

    def test_direct_reload_reaches_original_fd9_dispatch_not_check(self):
        shell = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
        # Portable source harness: the actual complete FD9 function is used.
        # Only the OS lockf and backend boundaries are replaced, no real signal.
        source = shell.read_text()
        start = source.index("service_with_lifecycle_lock()\n{")
        end = source.index("\n}\n", start) + 3
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "test-FD9"
            pkg = Path(tmp) / "operation.json"
            lab = Path(tmp) / "state" / "strategy-lab"
            # Redirect only the original Lab existence guard to the disposable
            # root. The pending command and refusal branch remain actual code.
            function = source[start:end]
            old = ("if [ -e /var/db/zapret2-restyle/strategy-lab ] ||\n"
                   "           [ -L /var/db/zapret2-restyle/strategy-lab ] ||\n"
                   "           [ -L /var/db/zapret2-restyle ]; then")
            self.assertEqual(function.count(old), 1)
            function = function.replace(old, 'if [ -e "$TEST_LAB" ] || [ -L "$TEST_LAB" ]; then')
            harness = function + r'''
# The production -x gate requires a file. Use a fixed temporary executable.
LOCKF_BIN="$TEST_LOCKF"
LIFECYCLE_LOCK_FILE="$TEST_LOCK"
PKG_UPDATE_RECORD="$TEST_PKG"
BACKEND_DIR=/test-backend
PYTHON_RUNTIME=python_stub
python_stub() {
    case "$*" in
        --check) return "${PYTHON_RC:-0}" ;;
        "/test-backend/strategy_lab_durable.py pending") return "${LAB_RC:-0}" ;;
        "/test-backend/reload_request.py")
            [ -e "$TEST_LOCK" ] || return 99
            printf '%s\n' 'direct-request'
            return 0 ;;
        *) return 99 ;;
    esac
}
extra_resources_block_pending_start_service() { return "${EXTRA_RC:-0}"; }
service_dispatch() { echo unexpected-dispatch; return 99; }
service_with_lifecycle_lock 1 reload
'''
            stub = Path(tmp) / "lockf"
            stub.write_text("#!/bin/sh\n[ \"$1:$2:$3:$4\" = \"-s:-t:1:9\" ] || exit 64\nexit \"${LOCK_RC:-0}\"\n")
            stub.chmod(0o700)
            env = {**os.environ, "TEST_LOCK": str(lock), "TEST_PKG": str(pkg),
                   "TEST_LOCKF": str(stub), "TEST_LAB": str(lab)}
            for lock_rc, extra_rc, pending, python_rc, lab_rc, rc, code, stage in (
                (0, 0, False, 0, 0, 0, None, None),
                (75, 0, False, 0, 0, 75, "FD9_BUSY", "lock"),
                (74, 0, False, 0, 0, 75, "RELOAD_LOCK_UNVERIFIED", "lock"),
                (None, 0, False, 0, 0, 1, "RELOAD_LOCK_UNAVAILABLE", "lock"),
                (0, 69, False, 0, 0, 69, "RELOAD_RESOURCES_PENDING", "preflight"),
                (0, 0, True, 0, 0, 69, "RELOAD_PKG_PENDING", "preflight"),
                (0, 0, False, 70, 0, 69, "RELOAD_RUNTIME_UNAVAILABLE", "preflight"),
                (0, 0, False, 0, 69, 69, "RELOAD_LAB_UNVERIFIED", "preflight"),
            ):
                stub.chmod(0o600 if lock_rc is None else 0o700)
                if lab_rc:
                    lab.mkdir(parents=True)
                if pending:
                    pkg.write_text("fixture")
                p = subprocess.run(["/bin/sh"], input=harness, text=True,
                                   capture_output=True, timeout=8,
                                   env={**env, "LOCK_RC": str(lock_rc or 0), "EXTRA_RC": str(extra_rc),
                                        "PYTHON_RC": str(python_rc), "LAB_RC": str(lab_rc)})
                self.assertEqual(p.returncode, rc, p.stderr)
                if code is None:
                    self.assertEqual(p.stdout, "direct-request\n")
                else:
                    row = json.loads(p.stdout)
                    self.assertEqual(set(row), FIELDS)
                    self.assertEqual(row, {
                        "schema": 1, "action": "reload", "operation_id": None,
                        "code": code, "stage": stage, "exit_status": rc,
                        "runtime_before": "UNKNOWN", "runtime_after": "UNKNOWN",
                        "active_generation": None, "verification": "refused",
                        "stderr_excerpt": None, "log_ref": None,
                    })
                if pending:
                    self.assertEqual(pkg.read_text(), "fixture")
                    pkg.unlink()
                if lab_rc:
                    lab.rmdir()

    def test_sealed_wan_static_ipv6_readonly(self):
        import hashlib
        import reload_check_wan as wan
        import voice_ipfw_adapter as ipfw

        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.xml"
            for v6, names, address, stale, allowed in (
                ("2001:db8::1", "em0 tun0 lo0", "inet6 2001:db8::1", False, True),
                ("2001:0db8:0:0:0:0:0:1", "em0 tun0 lo0", "inet6 2001:db8::1", False, True),
                ("fd00::1", "em0 tun0 lo0", "inet6 fd00::1", False, True),
                ("dhcp6", "em0 tun0 lo0", "inet 192.0.2.1", False, True),
                ("6rd", "em0 tun0 opt1_stf lo0", "inet6 2001:db8::1", False, False),
                ("6to4", "em0 tun0 opt1_stf lo0", "inet6 2001:db8::1", False, False),
                ("2001:db8::invalid", "em0 tun0 lo0", "inet6 2001:db8::1", False, False),
                ("2001:db8::1%tun0", "em0 tun0 lo0", "inet6 2001:db8::1", False, False),
                ("2001:db8::1", "em0 tun0 lo0", "inet6 ::", False, False),
                ("2001:db8::1", "em0 tun0 lo0", "inet6 2001:db8::1", True, False),
            ):
                with self.subTest(v6=v6, names=names, address=address, stale=stale):
                    raw = (f"<opnsense><interfaces><opt1><if>tun0</if><ipaddrv6>{v6}"
                           "</ipaddrv6></opt1></interfaces><OPNsense><Zapret><general>"
                           "<waninterface>opt1</waninterface></general></Zapret></OPNsense>"
                           "</opnsense>").encode()
                    config.write_bytes(raw)
                    before = config.stat()
                    digest = "0" * 64 if stale else hashlib.sha256(raw).hexdigest()

                    def ifconfig(argv, **kwargs):
                        self.assertTrue(kwargs["close_fds"])
                        self.assertEqual(kwargs["pass_fds"], ())
                        if argv == ("/sbin/ifconfig", "-l"):
                            data = names + "\n"
                        elif argv == ("/sbin/ifconfig", "tun0"):
                            data = "tun0: flags=1\n    " + address + "\n"
                        else:
                            self.fail("unexpected native command")
                        return subprocess.CompletedProcess(argv, 0, data.encode(), b"")

                    with patch.object(subprocess, "run", side_effect=ifconfig) as run, \
                            patch.object(ipfw, "require_lifecycle_lock", side_effect=AssertionError("FD9")) as lock:
                        if allowed:
                            result = wan.observe_sealed_wan(config, os.getuid(), digest,
                                                           logical="opt1", device="tun0")
                            self.assertEqual((result.logical, result.device, result.source,
                                              result.config_sha256, result.authorization,
                                              result.physical_transition_allowed),
                                             ("opt1", "tun0", "assignment", digest, "NONE", False))
                            self.assertEqual(run.call_count, 4)
                        else:
                            with self.assertRaises(ValueError):
                                wan.observe_sealed_wan(config, os.getuid(), digest,
                                                       logical="opt1", device="tun0")
                        lock.assert_not_called()
                    after = config.stat()
                    self.assertEqual(config.read_bytes(), raw)
                    self.assertEqual((before.st_ino, before.st_mtime_ns, before.st_ctime_ns, before.st_mode),
                                     (after.st_ino, after.st_mtime_ns, after.st_ctime_ns, after.st_mode))

    def test_original_python_entrypoint_never_writes_import_bytecode(self):
        entry = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/python_runtime.sh").read_text()
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", entry)
        self.assertIn("export PYTHONDONTWRITEBYTECODE", entry)
        # Preserve the exact interpreter argv; no additional -B CLI flag.
        self.assertIn('exec "${PYTHON_BIN}" "$@"', entry)


    def test_running_auto_ack_tree_uses_original_preview_without_expected_stderr(self):
        # Portable source regression for the real four x 87-byte native
        # PREVIOUS_TREE_DIAG leak. Do not mask stderr, weaken full-tree
        # admission, add an FD9 lock, or trust a fabricated projected hash.
        import io
        import contextlib
        from types import ModuleType
        from unittest.mock import Mock
        import reload_check_runtime as runtime
        import voice_ipfw_adapter as ipfw

        def module(name, **contents):
            value = ModuleType(name)
            for key, entry in contents.items():
                setattr(value, key, entry)
            return value

        work, active = Path("/not-present/previous"), Path("/not-present/active")
        seal = {"schema": 1, "sha256": {"release": "old"}}
        full = Mock(return_value="old")
        verify = Mock(return_value=seal)
        release_hash = Mock(return_value="new")
        preview = Mock(return_value="new")
        fake = {
            "neutral_schema3_previous_physical": module(
                "neutral_schema3_previous_physical", _full_prior_tree=full),
            "shared_apply_seal": module("shared_apply_seal",
                                       verify_seal=verify, _release_hash=release_hash),
            "auto_detect_original_lock_handoff": module(
                "auto_detect_original_lock_handoff",
                preview_native_running_learning_tree=preview),
        }
        def read(schema=2, restored=False):
            return runtime._observe_sealed_or_ack_tree(
                work, active, "a" * 32, owner_uid=0,
                schema=schema, restored=restored)

        with patch.dict(sys.modules, fake), patch.object(
                ipfw, "require_lifecycle_lock", side_effect=AssertionError("FD9")) as fd9:
            for schema, restored in ((1, False), (2, True)):
                full.reset_mock()
                verify.reset_mock()
                preview.reset_mock()
                self.assertEqual(read(schema, restored), "old")
                full.assert_called_once_with(work, active, 0)
                verify.assert_not_called()
                preview.assert_not_called()
            full.reset_mock()
            verify.reset_mock()
            preview.reset_mock()
            release_hash.return_value = "old"
            self.assertEqual(read(), "old")
            full.assert_called_once_with(work, active, 0)
            preview.assert_not_called()
            full.reset_mock()
            verify.reset_mock()
            preview.reset_mock()
            release_hash.return_value = "new"
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(read(), "new")
            self.assertEqual(stderr.getvalue(), "")
            full.assert_not_called()
            preview.assert_called_once_with("a" * 32, detached=True)
            preview.return_value = "foreign"
            with self.assertRaisesRegex(ValueError, "RELOAD_OBSERVATION_ACK_TREE_UNVERIFIED"):
                read()
            preview.return_value = "new"
            release_hash.side_effect = ["new", "raced"]
            with self.assertRaisesRegex(ValueError, "RELOAD_OBSERVATION_ACK_TREE_UNVERIFIED"):
                read()
            fd9.assert_not_called()

    def test_original_fd9_reload_ack_tree_retains_original_locked_preview(self):
        # Original FD9 preimage (not detached CLI) must never emit a known
        # benign prior-seal diagnostic for a correctly acknowledged Auto tree.
        # All other verbs still use the original full-tree attestor.
        import io
        import contextlib
        from types import ModuleType
        from unittest.mock import Mock
        import shared_apply_operation as operation
        import voice_ipfw_adapter as ipfw

        def module(name, **contents):
            value = ModuleType(name)
            for key, entry in contents.items():
                setattr(value, key, entry)
            return value

        work, active, generation = Path("/not-present/previous"), Path("/not-present/active"), "a" * 32
        seal = {"schema": 1, "sha256": {"release": "old"}}
        full = Mock(return_value="old")
        verify = Mock(return_value=seal)
        release_hash = Mock(return_value="new")
        preview = Mock(return_value="new")
        fake = {
            "neutral_schema3_previous_physical": module(
                "neutral_schema3_previous_physical", _full_prior_tree=full),
            "shared_apply_seal": module("shared_apply_seal",
                                       verify_seal=verify, _release_hash=release_hash),
            "auto_detect_original_lock_handoff": module(
                "auto_detect_original_lock_handoff",
                preview_native_running_learning_tree=preview),
        }
        def read():
            return operation._bound_fd9_running_acked_tree(
                generation, work, active, owner_uid=0)

        with patch.dict(sys.modules, fake), patch.object(
                ipfw, "require_lifecycle_lock", return_value=None) as fd9:
            release_hash.return_value = "old"
            self.assertEqual(read(), "old")
            full.assert_called_once_with(work, active, 0)
            preview.assert_not_called()
            self.assertTrue(fd9.called)
            full.reset_mock()
            fd9.reset_mock()
            release_hash.return_value = "new"
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(read(), "new")
            self.assertEqual(stderr.getvalue(), "")
            full.assert_not_called()
            preview.assert_called_once_with(generation, detached=False)
            self.assertEqual(fd9.call_count, 2)
            preview.return_value = "foreign"
            with self.assertRaises(operation.SharedOperationError):
                read()
            preview.return_value = "new"
            release_hash.side_effect = ["new", "raced"]
            with self.assertRaises(operation.SharedOperationError):
                read()

    def test_original_running_auto_stop_is_exact_fd9_ack_warm_scope(self):
        # The source branch may only replace the initial warm Auto-Stop tree
        # observation; no finalization, force, continuation, cleanup or
        # pending owner can inherit its running preview proof.
        import inspect
        import shared_apply_operation as operation
        source = inspect.getsource(operation.native_bound_auto_stop_gate)
        self.assertIn(
            "not (pending or continuation or finalization or cleanup or allow_force_intent)",
            source)
        self.assertIn(
            "physical = _bound_fd9_running_acked_tree(",
            source)
        self.assertIn(
            "elif finalization and cleanup and _exists(terminal_ready):",
            source)
        self.assertIn("physical = _full_prior_tree(old_work, COMMON_ACTIVE, 0)", source)
        self.assertIn("require_lifecycle_lock()", source)


    def test_stop_partial_exited_fd9_ack_tree_refuses_foreign_and_races(self):
        # The completed ACK may modify the managed HOSTLIST. Never infer that
        # monitor-less partial Stop has a RUNNING proof; use its own FD9 phase.
        import contextlib
        import io
        from types import ModuleType
        from unittest.mock import Mock
        import shared_apply_operation as op
        import voice_ipfw_adapter as ipfw

        def module(name, **contents):
            value = ModuleType(name)
            for key, entry in contents.items():
                setattr(value, key, entry)
            return value

        work, active, generation = Path("/not-present/work"), Path("/not-present/active"), "a" * 32
        seal = {"schema": 1, "sha256": {"release": "old"}}
        full = Mock(return_value="old")
        verify = Mock(return_value=seal)
        release_hash = Mock(return_value="new")
        preview = Mock(return_value="new")
        fake = {
            "neutral_schema3_previous_physical": module(
                "neutral_schema3_previous_physical", _full_prior_tree=full),
            "shared_apply_seal": module("shared_apply_seal",
                                       verify_seal=verify, _release_hash=release_hash),
            "auto_detect_original_lock_handoff": module(
                "auto_detect_original_lock_handoff",
                preview_native_stop_phase_acked_tree=preview),
        }
        def read(phase):
            return op._bound_fd9_stopping_acked_tree(
                generation, work, active, owner_uid=0, phase=phase)

        with patch.dict(sys.modules, fake), patch.object(
                ipfw, "require_lifecycle_lock", return_value=None) as fd9:
            for phase in ("partial", "exited"):
                with self.subTest(phase=phase), contextlib.redirect_stderr(io.StringIO()) as stderr:
                    self.assertEqual(read(phase), "new")
                    self.assertEqual(stderr.getvalue(), "")
                    preview.assert_called_with(generation, phase=phase)
                self.assertGreaterEqual(fd9.call_count, 2)
            preview.return_value = "foreign"
            with self.assertRaises(op.SharedOperationError):
                read("partial")
            preview.return_value = "new"
            release_hash.side_effect = ["new", "raced"]
            with self.assertRaises(op.SharedOperationError):
                read("exited")
            release_hash.side_effect = None
            release_hash.return_value = "old"
            preview.reset_mock()
            self.assertEqual(read("partial"), "old")
            full.assert_called_with(work, active, 0)
            preview.assert_not_called()
            with self.assertRaises(op.SharedOperationError):
                read("force")

    def test_stop_phase_projection_requires_actual_original_pid_epoch(self):
        # The historical source receipt is NOT owner authority by itself.
        # The original Stop phase witness, immutable WAL and canonical epoch
        # must all match before PHP FD4 may project a fully ACKed active tree.
        import hashlib
        import pwd
        from types import ModuleType, SimpleNamespace
        from unittest.mock import Mock
        import auto_detect_original_lock_handoff as handoff
        import voice_ipfw_adapter as ipfw

        def module(name, **contents):
            value = ModuleType(name)
            for key, entry in contents.items():
                setattr(value, key, entry)
            return value

        generation = "a" * 32
        epoch_raw = b'{"a":1}\n'
        owner = SimpleNamespace(pid=421, started="native-birth")
        proof = SimpleNamespace(
            operation_id=generation, generation=generation,
            owner_candidate_sha256="b" * 64, final_args_sha256="c" * 64,
            owner=owner)
        witness = SimpleNamespace(
            operation_id=generation, candidate_sha256="b" * 64,
            pid=421, started="native-birth", argv_sha256="c" * 64,
            epoch_sha256=hashlib.sha256(epoch_raw[:-1]).hexdigest())
        record = {"phase": "committed", "manifest": {"schema": 2},
                  "detail": {"id": generation, "page": "strategies"}}
        saved = Mock(return_value=record)
        partial = Mock(return_value=witness)
        exited = Mock(return_value=witness)
        fake = {
            "auto_detect_learning_gc": module("auto_detect_learning_gc", _proof=Mock(return_value=proof)),
            "auto_detect_epoch_receipts": module("auto_detect_epoch_receipts", _read=Mock(return_value=epoch_raw)),
            "auto_detect_owner": module(
                "auto_detect_owner", attest_learning_stop_continuation=partial,
                attest_learning_stop_finalization=exited),
            "auto_detect_storage": module("auto_detect_storage", ENGINE_USER="nobody"),
            "shared_apply_operation": module(
                "shared_apply_operation",
                SharedApplyOperation=Mock(return_value=SimpleNamespace(read=saved))),
        }
        with patch.dict(sys.modules, fake), patch.object(
                handoff, "EpochReceipts", return_value=SimpleNamespace(
                    _generation=Mock(return_value=Path("/not-present/epoch")))), \
                patch.object(ipfw, "require_lifecycle_lock", return_value=None) as fd9, \
                patch.object(sys, "platform", "freebsd15"), \
                patch.object(os, "geteuid", return_value=0), \
                patch.object(pwd, "getpwnam", return_value=SimpleNamespace(pw_gid=11)):
            self.assertIs(handoff._original_stopping_learning_phase_proof(generation, "partial"), proof)
            partial.assert_called_with(generation)
            self.assertIs(handoff._original_stopping_learning_phase_proof(generation, "exited"), proof)
            exited.assert_called_with(generation)
            self.assertGreaterEqual(fd9.call_count, 4)
            with self.assertRaises(handoff.OriginalLockRefused):
                handoff._original_stopping_learning_phase_proof(generation, "running")
            saved.return_value = {**record, "stop_force": {"untrusted": True}}
            with self.assertRaises(handoff.OriginalLockRefused):
                handoff._original_stopping_learning_phase_proof(generation, "partial")
            saved.return_value = record
            exited.return_value = SimpleNamespace(**{**vars(witness), "pid": 422})
            with self.assertRaises(handoff.OriginalLockRefused):
                handoff._original_stopping_learning_phase_proof(generation, "exited")
            exited.return_value = witness
            saved.return_value = {**record, "stop_cleanup": {"pid": 0}}
            with self.assertRaises(handoff.OriginalLockRefused):
                handoff._original_stopping_learning_phase_proof(generation, "exited")

    def test_s14_original_stop_phase_bridge_and_shell_remain_scoped(self):
        import inspect
        import shared_apply_operation as op
        import auto_detect_original_lock_handoff as bridge

        gate = inspect.getsource(op.native_bound_auto_stop_gate)
        self.assertIn("physical = _bound_fd9_running_acked_tree(", gate)
        self.assertIn("physical = _bound_fd9_stopping_acked_tree(", gate)
        self.assertIn("phase=\"partial\" if continuation else \"exited\"", gate)
        self.assertIn("original_incomplete_p1_cleanup_preview()", gate)
        self.assertIn("allow_force_intent", gate)
        self.assertIn("_native_bound_terminal_acked_tree(", gate)
        self.assertIn("physical = _full_prior_tree(old_work, COMMON_ACTIVE, 0)", gate)

        source = inspect.getsource(bridge.preview_native_stop_phase_acked_tree)
        self.assertIn("queue.exclusive(existing_only=True)", source)
        self.assertIn("running_preview=\"stop-\" + phase", source)
        self.assertIn("_original_stopping_learning_phase_proof", source)
        self.assertNotIn("os.kill(", source)
        self.assertNotIn("Config::save", source)

        shell = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh").read_text()
        self.assertIn("shared_apply_stop_acked_tree_guard_service before || return 69", shell)
        self.assertIn("shared_apply_stop_acked_tree_guard_service after || return 70", shell)
        self.assertIn('common-bound-auto-stop-cleanup-inspect "$_shared_stop_id"', shell)
        self.assertIn('common-bound-auto-stop-continuation "$_shared_stop_id"', shell)
        self.assertIn('common-bound-auto-stop-finalization "$_shared_stop_id"', shell)
        self.assertIn('atomic_verify_tree "$_shared_stop_dir/release" "$ACTIVE_DIR" || return 69', shell)
        self.assertIn('atomic_verify_tree "$_shared_stop_dir/release" "$ACTIVE_DIR" || return 70', shell)

        php = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/auto_detect_config_snapshot.php").read_text()
        for verb in ("stop-partial", "stop-exited", "preview-stop-partial-learning-fds",
                     "preview-stop-exited-learning-fds", "original-learning-stop-phase-preview"):
            self.assertIn(verb, php)
        for verb in ("preview-stop-partial-learning-fds",
                     "preview-stop-exited-learning-fds"):
            self.assertIn(verb, Path(bridge.__file__).read_text())

    def test_no_independent_writer_in_reader(self):
        src = Path(cli.__file__).read_text()
        for forbidden in ("subprocess", "os.kill(", "flock(", "lockf ",
                          "O_CREAT", "os.open(", "os.rename(", "SIGHUP",
                          ".write_bytes(", ".write_text(", "Config::save"):
            self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
