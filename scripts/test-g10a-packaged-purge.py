#!/usr/bin/env python3
"""Fast, read-only G10A packaged purge safety and distribution contract."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent
CANONICAL = ROOT / "scripts/purge-os-zapret2-restyle.sh"
RELATIVE = "src/opnsense/share/zapret2-restyle/purge-os-zapret2-restyle.sh"
OLD_OWNED = ROOT / "src/opnsense/scripts/OPNsense/Zapret/purge-os-zapret2-restyle.sh"
PACKAGED = ROOT / RELATIVE
LOCAL = "/usr/local/opnsense/scripts/OPNsense/Zapret/purge-os-zapret2-restyle.sh"

class PackagedPurgeTest(unittest.TestCase):
    def test_packaged_script_is_exact_canonical_bytes(self):
        self.assertEqual(CANONICAL.read_bytes(), PACKAGED.read_bytes())
        self.assertTrue(PACKAGED.read_bytes().startswith(b"#!/bin/sh\n"))

    def test_persistent_purge_is_unowned_but_template_is_pkg_owned(self):
        self.assertFalse(OLD_OWNED.exists(), "old pkg-owned path will vanish on uninstall")
        hook = (ROOT / "pkg/+POST_INSTALL").read_text()
        self.assertIn('source = Path("/usr/local/opnsense/share/zapret2-restyle/purge-os-zapret2-restyle.sh")', hook)
        self.assertIn('target = Path("' + LOCAL + '")', hook)
        self.assertIn("os.replace(temp, target)", hook)
        self.assertIn("trusted_file(target)", hook)
        self.assertIn("hashlib.sha256(target.read_bytes()).digest() != expected", hook)
        self.assertIn("O_DIRECTORY", hook)
        self.assertNotIn("rm -f " + LOCAL, (ROOT / "pkg/+POST_DEINSTALL").read_text())

    def test_installed_purge_is_executable_in_git_index(self):
        out = subprocess.run(["git", "ls-files", "--stage", "--", RELATIVE],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
        self.assertTrue(out.startswith("100755 "), out)

    def test_shell_and_embedded_python_parse_without_execution(self):
        for path in (CANONICAL, PACKAGED):
            r = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(0, r.returncode, r.stderr)
            body = path.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
            compile(body, str(path), "exec")

    def test_interactive_purge_confirmation_reads_controlling_tty_not_stdin(self):
        """Real PTY input is accepted; absent/wrong TTY fails before any deletion."""
        import ast
        import errno
        import os
        import pty
        import stat
        from unittest import mock

        text = CANONICAL.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        tree = ast.parse(text)
        functions = [node for node in tree.body
                     if isinstance(node, ast.FunctionDef)
                     and node.name == "read_confirmation_from_tty"]
        self.assertEqual(len(functions), 1)
        class Refusal(Exception):
            pass
        namespace = {"os": os, "stat": stat, "Refusal": Refusal}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "<tty-only>", "exec"),
             namespace)
        confirm = namespace["read_confirmation_from_tty"]
        with mock.patch.object(os, "open", side_effect=OSError(errno.ENXIO, "no tty")):
            with self.assertRaisesRegex(Refusal, "controlling terminal required"):
                confirm()
        for entry, allowed in ((b"PURGE OS-ZAPRET2-RESTYLE\\n", True),
                               (b"WRONG\\n", False)):
            master, slave = pty.openpty()
            try:
                os.write(master, entry.replace(b"\\n", b"\n"))
                with mock.patch.object(os, "open", return_value=os.dup(slave)):
                    got = confirm()
                self.assertEqual(got == "PURGE OS-ZAPRET2-RESTYLE", allowed)
            finally:
                os.close(slave)
                os.close(master)

    def test_survives_removal_of_its_own_package_file(self):
        code = PACKAGED.read_text()
        self.assertIn('exec /usr/bin/env python3 - "$@" <<', code)
        self.assertIn('run(["/usr/sbin/pkg", "delete", "-y", PACKAGE]', code)
        self.assertIn('"/usr/local/opnsense/scripts/OPNsense/Zapret",', code)
        self.assertIn('backup = backup_config()', code)
        self.assertIn('phrase != "PURGE OS-ZAPRET2-RESTYLE"', code)
        self.assertIn('phrase = read_confirmation_from_tty()', code)
        self.assertNotIn('phrase = input(', code)
        self.assertIn('os.open("/dev/tty"', code)
        self.assertIn('if processes():', code)

    def test_strategies_gui_does_not_expose_purge_links_or_commands(self):
        """Owner decision: remove the purge help UI, not the packaged CLI script."""
        ui = (ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/general.volt").read_text()
        for marker in ("zapretUsefulLinks", "zapretPurgeSourceLink",
                       "zapretPurgeInstructions", "zapretPurgeWarning",
                       "purgeText", "Полезные ссылки", "Full purge script source",
                       LOCAL, "PURGE OS-ZAPRET2-RESTYLE"):
            self.assertNotIn(marker, ui, "Unexpected purge UI: " + marker)
        self.assertIn('id="zapretExtraInstall"', ui)
        self.assertIn('id="zapretExtraRemove"', ui)
        self.assertIn('id="reconfigureAct"', ui)

    def test_cli_only_policy_remains_in_spec_and_plan(self):
        for path in ("docs/architecture/OPNSENSE_CLEAN_INSTALL_LIFECYCLE_RECOVERY_SPEC.md",
                     "docs/history/stages/lifecycle-2026-11-11/OPNSENSE_CLEAN_INSTALL_LIFECYCLE_RECOVERY_PLAN.md"):
            doc = (ROOT / path).read_text()
            self.assertIn("не отображать", doc)
            self.assertIn("Полезные ссылки", doc)
            self.assertIn(LOCAL, doc)
            self.assertIn("--dry-run", doc)
            self.assertIn("--purge", doc)

    def test_package_verify_checks_exact_bytes_and_execute_mode(self):
        code = (ROOT / "scripts/native-opnsense-package.py").read_text()
        self.assertIn('PURGE_SCRIPT = "opnsense/share/zapret2-restyle/purge-os-zapret2-restyle.sh"', code)
        self.assertIn('archived_file(pkg, PURGE_SCRIPT)', code)
        self.assertIn('for rel in (SERVICE, PURGE_SCRIPT, BINARY', code)

    def test_native_installed_g01_runs_package_executable_and_checks_self_delete(self):
        native = (ROOT / "scripts/stage2-opnsense-real-native-purge.py").read_text()
        self.assertIn('def attest_installed_purger():', native)
        self.assertIn('def attest_package_purger_removed():', native)
        self.assertIn('PACKAGED_PURGER.read_bytes() == PURGER.read_bytes()', native)
        self.assertIn('stat.S_IMODE(details.st_mode) == 0o755', native)
        self.assertIn('not os.path.lexists(PACKAGED_PURGER)', native)
        self.assertEqual(native.count('str(PACKAGED_PURGER), "--purge"'), 3)
        self.assertEqual(native.count('str(PURGER), "--purge"'), 0)
        self.assertIn("G01_PHASE2_REAL_FIRMWARE_UNINSTALL_PERSISTENT_PURGE=PASS", native)
        self.assertIn("postuninstall_real_firmware_retained_cli_purge_tested", native)
        self.assertIn('str(PACKAGED_PURGER), "--dry-run"', native)
        self.assertIn('G10A_INSTALLED_PACKAGE_PURGER_SELF_DELETE=PASS', native)
        self.assertIn('G01_REAL_CLEAN_INSTALL_DEFAULT_CONFIG_MISMATCH', native)
        self.assertIn('setup_transaction.sh', native)
        self.assertNotIn('NOT_EMPTY_FOR_G01_CONFIG_SEED', native)

    def test_g01_dry_run_fd9_drift_is_classified_and_refused(self):
        import contextlib
        import importlib.util
        import io
        import json
        import os
        import tempfile
        from unittest import mock
        spec = importlib.util.spec_from_file_location("g01_fd9", ROOT / "scripts/stage2-opnsense-real-native-purge.py")
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "private-lock"
            for case in ("absent", "unchanged", "created", "removed", "truncated", "mode", "replaced"):
                with self.subTest(case=case):
                    lock.unlink(missing_ok=True)
                    if case not in ("absent", "created"):
                        lock.write_bytes(b"private-lock-bytes")
                    def run_dry(argv, marker):
                        self.assertEqual(argv, ["/bin/sh", str(native.PACKAGED_PURGER), "--dry-run"])
                        self.assertEqual(marker, "DRY RUN:")
                        if case == "created":
                            lock.touch()
                        elif case == "removed":
                            lock.unlink()
                        elif case == "truncated":
                            lock.write_bytes(b"")
                        elif case == "mode":
                            lock.chmod(0o600 if lock.stat().st_mode & 0o077 else 0o644)
                        elif case == "replaced":
                            replacement = lock.with_suffix(".new")
                            replacement.write_bytes(lock.read_bytes())
                            os.replace(replacement, lock)
                        return "DRY RUN:"
                    with mock.patch.object(native, "FD9", lock), \
                         mock.patch.dict(os.environ, {"ZAPRET2_G01_FD9_TRACE": "0"}), \
                         mock.patch.object(native, "require_run", side_effect=run_dry) as run, \
                         contextlib.redirect_stdout(io.StringIO()) as out:
                        if case in ("absent", "unchanged"):
                            self.assertEqual(native.checked_dry_run(), "DRY RUN:")
                            self.assertEqual(out.getvalue(), "")
                        else:
                            with self.assertRaisesRegex(native.Refusal, "G01_DRY_RUN_CREATED_OR_MUTATED_NATIVE_FD9"):
                                native.checked_dry_run()
                            line = out.getvalue().strip()
                            self.assertTrue(line.startswith("G01_DRY_RUN_FD9_DRIFT="))
                            row = json.loads(line.split("=", 1)[1])
                            expected = {"created": "presence", "removed": "presence", "truncated": "st_size",
                                        "mode": "st_mode", "replaced": "st_ino"}[case]
                            self.assertIn(expected, row["changed_fields"])
                            self.assertNotIn("private", line)
                        run.assert_called_once()
        target = str(native.FD9)
        rows = [f'1 10 python CALL fstatat(0,0x1,0x2,0)',
                f'1 10 python NAMI "{target}"', '1 10 python RET fstatat 0',
                '2 20 sh CALL openat(0,0x1,O_WRONLY|O_TRUNC,0)',
                '2 21 sh CALL openat(0,0x2,O_RDONLY,0)',
                f'2 20 sh NAMI "{target}"', f'2 21 sh NAMI "{target}"',
                '2 21 sh NAMI "/private/secret"',
                '2 20 sh RET openat -1', '2 21 sh RET openat 3',
                '3 30 sh CALL unlink(0x1)', f'3 30 sh NAMI "{target}"',
                '4 40 sh CALL open(0x1,0x0)', f'4 40 sh NAMI "{target}"']
        summary = native.fd9_trace_summary("\n".join(rows))
        self.assertEqual(summary["status"], "decoded")
        self.assertEqual(summary["exact_path_lookups"], 5)
        self.assertEqual(summary["classes"], {"inspect": 1, "open-write-intent": 1,
                         "open-read-intent": 1, "mutation-intent": 1, "open-flags-unknown": 1})
        self.assertNotIn("private", json.dumps(summary))
        self.assertEqual(native.fd9_trace_summary("unparsed")["status"], "unrecognized-format")

    def test_g01_fd9_trace_is_ephemeral_child_only_and_never_replays(self):
        import importlib.util
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        spec = importlib.util.spec_from_file_location("g01_trace", ROOT / "scripts/stage2-opnsense-real-native-purge.py")
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        real_path = Path
        for case in ("unavailable", "decoded", "decode-error", "oversize", "dry-refused"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                lock = root / "fd9"
                lock.touch()
                tools = {name: root / name for name in ("ktrace", "kdump")}
                if case != "unavailable":
                    for p in tools.values():
                        p.touch(mode=0o700)
                def path(value):
                    return tools[real_path(value).name] if str(value).startswith("/usr/bin/") else real_path(value)
                traces = []
                def child(argv, marker):
                    self.assertEqual(marker, "DRY RUN:")
                    self.assertEqual(argv[-3:], ["/bin/sh", str(native.PACKAGED_PURGER), "--dry-run"])
                    if case == "unavailable":
                        self.assertEqual(len(argv), 3)
                    else:
                        self.assertEqual(argv[:5], [str(tools["ktrace"]), "-i", "-t", "cn", "-f"])
                        trace = real_path(argv[5]); traces.append(trace)
                        self.assertEqual(trace.parent.stat().st_mode & 0o777, 0o700)
                        self.assertEqual(trace.stat().st_mode & 0o777, 0o600)
                        with trace.open("wb") as stream:
                            stream.truncate(8 * 1024 * 1024 + 1 if case == "oversize" else 1)
                    if case == "dry-refused":
                        raise native.Refusal("real dry run refused")
                    return "DRY RUN:"
                def decode(argv, timeout):
                    self.assertEqual(argv, [str(tools["kdump"]), "-H", "-t", "cn", "-f", str(traces[0])])
                    self.assertEqual(timeout, 30)
                    if case == "decode-error":
                        raise native.Refusal("decoder unavailable")
                    return SimpleNamespace(returncode=0, stdout=f'1 2 python CALL fstatat(0,0x1,0x2,0)\n1 2 python NAMI "{lock}"')
                with mock.patch.object(native, "Path", side_effect=path), \
                     mock.patch.object(native, "FD9", lock), \
                     mock.patch.dict(os.environ, {"ZAPRET2_G01_FD9_TRACE": "1"}), \
                     mock.patch.object(native, "require_run", side_effect=child) as invoke, \
                     mock.patch.object(native, "run", side_effect=decode) as observer:
                    if case == "dry-refused":
                        with self.assertRaisesRegex(native.Refusal, "real dry run refused"):
                            native.dry_run_with_trace()
                    else:
                        output, result, after = native.dry_run_with_trace()
                        self.assertEqual(output, "DRY RUN:")
                        self.assertEqual(after, native.fd9_image(lock))
                        self.assertEqual(result["status"], {"unavailable": "unavailable", "decoded": "decoded",
                            "decode-error": "decode-unavailable", "oversize": "empty-or-oversize"}[case])
                    invoke.assert_called_once()
                    self.assertEqual(observer.call_count, int(case in ("decoded", "decode-error")))
                self.assertTrue(all(not trace.parent.exists() for trace in traces))

    def test_g01_release_cache_is_scoped_and_reused_for_both_real_setups(self):
        import ast
        import importlib.util
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock

        def load(name):
            spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        protected = load("stage5-native-protected-update")
        purge = load("stage2-opnsense-real-native-purge")
        upstream = SimpleNamespace(RELEASE="v1.0.7")
        flags = {"GITHUB_ACTIONS": "true", "ZAPRET2_NATIVE_BUILD_CI": "1",
                 "ZAPRET2_G01_DISPOSABLE_NATIVE": "1", "ZAPRET2_PURGE_DISPOSABLE_GUEST": "1"}
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "state"
            def safe_path(value):
                self.assertEqual(value, "/var/db/zapret2-restyle")
                return base
            with mock.patch.object(protected, "Path", side_effect=safe_path) as path, \
                 mock.patch.object(protected.os, "geteuid", return_value=0), \
                 mock.patch.object(protected.os, "uname", return_value=SimpleNamespace(sysname="FreeBSD", machine="amd64")), \
                 mock.patch.object(protected.os.path, "lexists", return_value=False) as reusable:
                for key in flags:
                    with self.subTest(missing=key), mock.patch.dict(os.environ,
                            {k:v for k,v in flags.items() if k != key}, clear=True):
                        with self.assertRaisesRegex(RuntimeError, "NOT_QUALIFIED"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                with mock.patch.dict(os.environ, flags, clear=True):
                    for extra in ({"inventory": True}, {"g01_purge": 1}):
                        with self.assertRaisesRegex(RuntimeError, "SCOPE_INVALID"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, **({"g01_purge": True} | extra))
                    reusable.return_value = True
                    with self.assertRaisesRegex(RuntimeError, "NOT_QUALIFIED"):
                        protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                    reusable.return_value = False
                    with mock.patch.object(protected.os, "uname", return_value=SimpleNamespace(sysname="Linux", machine="amd64")):
                        with self.assertRaisesRegex(RuntimeError, "NOT_QUALIFIED"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                    with mock.patch.object(protected.os, "uname", return_value=SimpleNamespace(sysname="FreeBSD", machine="arm64")):
                        with self.assertRaisesRegex(RuntimeError, "NOT_QUALIFIED"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                    with mock.patch.object(protected.os, "geteuid", return_value=1000):
                        with self.assertRaisesRegex(RuntimeError, "NOT_QUALIFIED"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                    with self.assertRaisesRegex(RuntimeError, "NOT_QUALIFIED"):
                        protected.seed_qualified_stable_tag_for_disposable_guest(SimpleNamespace(RELEASE="v9.9.9"), g01_purge=True)
                    path.assert_not_called()
                    # Production-independent fixture uses real temporary bytes and exclusive creation.
                    # Non-root runners cannot create a root-owned fixture: prove
                    # their qualified scope reaches the fixed cache path only.
                    if os.stat(tmp).st_uid == 0:
                        protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                        cache = base / "releases.cache"
                        self.assertEqual(cache.read_bytes(), b"v1.0.7\n")
                        original = cache.stat()
                        with self.assertRaisesRegex(RuntimeError, "PREEXISTS"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                        self.assertEqual(cache.stat().st_ino, original.st_ino)
                        cache.unlink()
                        base.rmdir()
                        protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                        self.assertEqual(cache.read_bytes(), b"v1.0.7\n")
                        cache.unlink()
                        cache.symlink_to(base / "missing")
                        with self.assertRaisesRegex(RuntimeError, "PREEXISTS"):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                        self.assertTrue(cache.is_symlink())
                    else:
                        class BeforeCacheAccess(Exception):
                            pass
                        path.side_effect = BeforeCacheAccess
                        with self.assertRaises(BeforeCacheAccess):
                            protected.seed_qualified_stable_tag_for_disposable_guest(upstream, g01_purge=True)
                        path.assert_called_once_with("/var/db/zapret2-restyle")
        with mock.patch.object(purge, "original_fixture", side_effect=[protected, upstream]), \
             mock.patch.object(protected, "seed_qualified_stable_tag_for_disposable_guest") as seed:
            purge.seed_g01_release_cache()
            seed.assert_called_once_with(upstream, g01_purge=True)
        with mock.patch.object(purge, "original_fixture", side_effect=[protected, upstream]), \
             mock.patch.object(protected, "seed_qualified_stable_tag_for_disposable_guest", side_effect=RuntimeError("NATIVE_STABLE_RELEASE_CACHE_PREEXISTS")):
            with self.assertRaisesRegex(purge.Refusal, "NATIVE_STABLE_RELEASE_CACHE_PREEXISTS"):
                purge.seed_g01_release_cache()
        tree = ast.parse((ROOT / "scripts/stage2-opnsense-real-native-purge.py").read_text())
        for name in ("seed", "verify_running_purge_after_reinstall"):
            function = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == name)
            source = ast.unparse(function)
            self.assertEqual(source.count("seed_g01_release_cache()"), 1)
            self.assertLess(source.index("seed_g01_release_cache()"), source.index("run(['/bin/sh', str(setup), 'install', 'v1.0.7']"))
            self.assertIn("'describe', '--tags', '--exact-match'", source)

    def test_readme_includes_local_safety_instructions(self):
        readme = (ROOT / "README.md").read_text()
        self.assertIn(LOCAL + " --dry-run", readme)
        self.assertIn(LOCAL + " --purge", readme)
        self.assertIn("PURGE OS-ZAPRET2-RESTYLE", readme)
        self.assertIn("Normal GUI uninstall is not purge", readme)

if __name__ == "__main__":
    unittest.main()
