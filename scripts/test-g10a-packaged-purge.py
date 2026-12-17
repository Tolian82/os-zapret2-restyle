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
