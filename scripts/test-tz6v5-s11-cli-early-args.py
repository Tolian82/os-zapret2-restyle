#!/usr/bin/env python3
"""S11-C public command-line validation BEFORE module reads / FD9.

This is an actual subprocess test of the full shipped shell script using a
nonexistent module root. A valid help/refusal MUST terminate before source,
Config, kernel, lockfile or engine access, and must not create any files.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SERVICE = (Path(__file__).resolve().parents[1] /
    "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")


class EarlyArgs(unittest.TestCase):
    def call(self, *argv: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory(prefix="s11c-early-") as tmp:
            root = Path(tmp)
            env = dict(os.environ)
            env.update({"SCRIPT_DIR": str(root / "no-modules"),
                        "BACKEND_DIR": str(root / "no-modules"),
                        "LIFECYCLE_LOCK_FILE": str(root / "protected-fd9")})
            result = subprocess.run(("/bin/sh", str(SERVICE), *argv),
                capture_output=True, text=True, env=env, timeout=5)
            self.assertEqual(set(root.iterdir()), set(),
                "argument parsing touched disk before original lifecycle owner")
            return result

    def test_global_help_no_backend(self):
        result = self.call("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("start|stop|restart|reload|status", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_per_verb_help_no_backend(self):
        for verb in ("start", "stop", "restart", "reload", "status"):
            with self.subTest(verb=verb):
                r = self.call(verb, "--help")
                self.assertEqual(r.returncode, 0)
                self.assertIn(verb, r.stdout)
                self.assertEqual(r.stderr, "")

    def test_start_stop_restart_reject_unknown_and_unqualified_force_before_fd9(self):
        for verb in ("start", "stop", "restart"):
            for arg in (("--force", "--unknown", "--json") if verb == "start"
                        else ("--unknown", "--json")):
                with self.subTest(verb=verb, arg=arg):
                    r = self.call(verb, arg)
                    self.assertEqual((r.returncode, r.stdout.strip(), r.stderr.strip()),
                                     (64, "", "ERROR: INVALID_ARGUMENT"))

    def test_explicit_force_stop_and_restart_reach_original_bootstrap(self):
        for verb in ("stop", "restart"):
            with self.subTest(verb=verb):
                help_result = self.call(verb, "--help")
                self.assertIn("--force", help_result.stdout)
                r = self.call(verb, "--force")
                self.assertEqual(r.returncode, 1)
                self.assertIn("required backend module is missing", r.stderr)

    def test_extra_args_rejected_before_fd9(self):
        for verb in ("start", "stop", "restart"):
            for rest in (("--configd-receipt", "--force"),
                         ("--help", "--unknown"), ("junk", "junk")):
                with self.subTest(verb=verb, rest=rest):
                    r = self.call(verb, *rest)
                    self.assertEqual((r.returncode, r.stdout.strip(), r.stderr.strip()),
                                     (64, "", "ERROR: INVALID_ARGUMENT"))

    def test_global_invalid_help_arguments(self):
        r = self.call("--help", "--force")
        self.assertEqual((r.returncode, r.stdout.strip(), r.stderr.strip()),
                         (64, "", "ERROR: INVALID_ARGUMENT"))

    def test_configd_private_receipt_remains_reachable(self):
        # Existing internal request is not mistakenly rejected with rc64:
        # without real modules it must reach the original source bootstrap.
        for verb in ("start", "stop", "restart"):
            with self.subTest(verb=verb):
                r = self.call(verb, "--configd-receipt")
                self.assertEqual(r.returncode, 1)
                self.assertIn("required backend module is missing", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
