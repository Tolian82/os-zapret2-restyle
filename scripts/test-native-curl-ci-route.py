"""Source-only transport and fail-closed regression; never contacts a repository."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("build-curl-impersonate.sh")

class CurlRouteTests(unittest.TestCase):
    def exercise(self, direct, ci):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Fake pkg stops at the very first actual update. A signature,
            # network or any nonzero update must never enter query/fetch.
            pkg = root / "pkg"
            pkg.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
repo = next(a.split("=", 1)[1] for a in args if a.startswith("REPOS_DIR="))
with open(os.environ["CAPTURE"], "a") as out:
    out.write(json.dumps({"argv": args, "config": (Path(repo)/"FreeBSD.conf").read_text(),
        "env": {k: os.environ.get(k) for k in ("PKG_DBDIR", "PKG_CACHEDIR", "FETCH_TIMEOUT", "FETCH_RETRY", "REPO_AUTOUPDATE")}}) + "\\n")
sys.exit(42)
""")
            pkg.chmod(0o755)
            sha = root / "sha256"
            sha.write_text("#!/bin/sh\nexit 99\n")
            sha.chmod(0o755)
            env = dict(os.environ, PATH=td + os.pathsep + os.environ["PATH"],
                       CAPTURE=str(root/"capture"), ZAPRET2_CURL_CI_DIRECT=str(int(direct)),
                       ZAPRET2_CURL_CI_PROGRESS="1", GITHUB_ACTIONS="true" if ci else "false",
                       ZAPRET2_NATIVE_BUILD_CI="1" if ci else "0")
            for key in ("PKG_DBDIR", "PKG_CACHEDIR", "FETCH_TIMEOUT", "FETCH_RETRY",
                        "REPO_AUTOUPDATE", "ZAPRET2_CURL_PIN_VERSION"):
                env.pop(key, None)
            result = subprocess.run(["sh", str(SCRIPT), str(root/"dest")],
                                    env=env, capture_output=True, text=True, timeout=15)
            self.assertFalse((root/"dest").exists())
            if direct and not ci:
                self.assertEqual(result.returncode, 1)
                self.assertFalse((root/"capture").exists())
                return
            self.assertEqual(result.returncode, 42, result.stderr)
            rows = (root/"capture").read_text().splitlines()
            self.assertEqual(len(rows), 1)
            rec = json.loads(rows[0])
            self.assertEqual(rec["argv"][-4:], ["update", "-f", "-r", "FreeBSD"])
            for fragment in ('signature_type: "fingerprints"', 'fingerprints: "/usr/share/keys/pkg"',
                             'enabled: yes', '${ABI}/latest'):
                self.assertIn(fragment, rec["config"])
            if direct:
                self.assertIn('url: "https://pkg.FreeBSD.org/', rec["config"])
                self.assertIn('mirror_type: "none"', rec["config"])
                self.assertTrue(rec["env"]["PKG_DBDIR"].endswith("/db"))
                self.assertTrue(rec["env"]["PKG_CACHEDIR"].endswith("/cache"))
                self.assertEqual(rec["env"]["FETCH_TIMEOUT"], "30")
                self.assertEqual(rec["env"]["FETCH_RETRY"], "2")
                self.assertEqual(rec["env"]["REPO_AUTOUPDATE"], "no")
                self.assertIn("CURL_CI_PROGRESS=route-direct", result.stderr)
            else:
                self.assertIn('url: "pkg+https://pkg.FreeBSD.org/', rec["config"])
                self.assertIn('mirror_type: "srv"', rec["config"])
                self.assertTrue(all(v is None for v in rec["env"].values()))
            self.assertNotIn("catalog-query", result.stderr)

    def test_default_srv_unchanged(self):
        self.exercise(False, False)
    def test_ci_direct_signed_and_isolated(self):
        self.exercise(True, True)
    def test_direct_outside_ci_refused(self):
        self.exercise(True, False)

if __name__ == "__main__":
    unittest.main()
