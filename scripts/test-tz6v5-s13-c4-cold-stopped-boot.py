#!/usr/bin/env python3
"""C4-B1: test the actual production OPNsense boot hook in a private shell.

Only its absolute installed paths and persistent namespace are mapped to a
temporary harmless fixture. Never touch installed Config, FD9, IPFW or engine.
"""
from __future__ import annotations
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOOT = ROOT / "src/etc/rc.syshook.d/start/20-zapret"
SERVICE = ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
ORIGINAL = "/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
DURABLE = "/var/db/zapret2-restyle/strategy-lab"
PARENT = "/var/db/zapret2-restyle"


class ColdStoppedBoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hook = BOOT.read_text()
        cls.service = SERVICE.read_text()
        assert cls.hook.count(ORIGINAL + " strategy-lab-cold-stopped") == 1
        assert cls.hook.count(DURABLE) == 2
        assert cls.hook.count(PARENT) == 3
        assert cls.hook.index("strategy-lab-cold-stopped") < cls.hook.index(
            '[ -x "${DVTWS_BIN}" ] || exit 0') < cls.hook.index(
            'exec "${CONFIGCTL}" zapret start')
        fd9 = cls.service.index('if "${LOCKF_BIN}" -s -t "${_service_lock_timeout}" 9; then')
        marker = cls.service.index('if [ "${1:-}" = strategy-lab-cold-stopped ]; then')
        gate = cls.service.index('# Original FD9 also protects unresolved Lab obligations.')
        assert fd9 < marker < gate
        bridge = cls.service[marker:gate]
        assert bridge.count('strategy_lab_durable.py" complete-cold-stopped') == 1
        assert 'return $?' in bridge
        assert 'start_service' not in bridge and 'stop_service' not in bridge
        assert 'shared_apply_saved_start_public_service' not in bridge
        assert 'service_with_lifecycle_lock "${LIFECYCLE_LOCK_TIMEOUT}" "$@"' in cls.service

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s13-c4-cold-boot-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.service_stub = self.base / "cold.sh"
        self.configctl = self.base / "configctl"
        self.engine = self.base / "dvtws2"
        self.state = self.base / "zapret2-restyle"
        self.log = self.base / "log"
        self.log.touch()
        self.service_stub.write_text(
            '#!/bin/sh\nprintf "cold:%s\\n" "$1" >> "$LAB_TEST_LOG"\n'
            'exit "$LAB_TEST_COLD_RC"\n')
        self.configctl.write_text(
            '#!/bin/sh\nprintf "start:%s:%s\\n" "$1" "$2" >> "$LAB_TEST_LOG"\n'
            'exit "$LAB_TEST_CONFIGCTL_RC"\n')
        self.service_stub.chmod(0o700)
        self.configctl.chmod(0o700)
        self.engine.write_bytes(b"fixture only\n")
        self.engine.chmod(0o700)
        hook = self.hook.replace(ORIGINAL, str(self.service_stub))
        hook = hook.replace(DURABLE, str(self.state / "strategy-lab"))
        hook = hook.replace(PARENT, str(self.state))
        self.test_hook = self.base / "boot.sh"
        self.test_hook.write_text(hook)
        self.test_hook.chmod(0o700)

    def run_boot(self, *, cold=3, engine=True, durable="absent", parent="regular",
                 normal=0):
        if parent == "symlink":
            foreign = self.base / "foreign-root"
            foreign.mkdir()
            self.state.symlink_to(foreign, target_is_directory=True)
        elif durable == "directory":
            (self.state / "strategy-lab").mkdir(parents=True)
        elif durable == "symlink":
            self.state.mkdir()
            (self.state / "strategy-lab").symlink_to(self.base / "foreign")
        elif parent == "regular":
            self.state.mkdir()
        if not engine:
            self.engine.unlink()
        return self.invoke(cold=cold, normal=normal)

    def invoke(self, *, cold=3, normal=0):
        env = {**os.environ, "CONFIGCTL": str(self.configctl),
               "DVTWS_BIN": str(self.engine), "LAB_TEST_LOG": str(self.log),
               "LAB_TEST_COLD_RC": str(cold), "LAB_TEST_CONFIGCTL_RC": str(normal)}
        p = subprocess.run(['/bin/sh', str(self.test_hook)], env=env,
                           text=True, capture_output=True, timeout=5)
        self.assertEqual(p.stderr, "")
        return p.returncode, self.log.read_text().splitlines()

    def test_clean_boot_without_durable_state(self):
        self.assertEqual(self.run_boot(), (0, ["start:zapret:start"]))

    def test_clean_boot_without_engine_is_noop(self):
        self.assertEqual(self.run_boot(engine=False), (0, []))

    def test_proven_stopped_consumes_boot_no_start(self):
        self.assertEqual(self.run_boot(durable="directory", cold=0),
                         (0, ["cold:strategy-lab-cold-stopped"]))

    def test_proven_stopped_missing_engine_still_never_starts(self):
        self.assertEqual(self.run_boot(durable="directory", cold=0, engine=False),
                         (0, ["cold:strategy-lab-cold-stopped"]))

    def test_resolved_history_normal_start(self):
        self.assertEqual(self.run_boot(durable="directory", cold=3),
                         (0, ["cold:strategy-lab-cold-stopped", "start:zapret:start"]))

    def test_no_pending_no_engine_preserves_noop(self):
        self.assertEqual(self.run_boot(durable="directory", cold=3, engine=False),
                         (0, ["cold:strategy-lab-cold-stopped"]))

    def test_unknown_running_or_corrupt_refuses_no_start(self):
        (self.state / "strategy-lab").mkdir(parents=True)
        for rc in (1, 2, 64, 69, 70, 75, 127):
            with self.subTest(rc=rc):
                self.log.write_text("")
                self.assertEqual(self.invoke(cold=rc),
                                 (rc, ["cold:strategy-lab-cold-stopped"]))

    def test_symlink_namespace_refused(self):
        self.assertEqual(self.run_boot(durable="symlink", cold=69),
                         (69, ["cold:strategy-lab-cold-stopped"]))

    def test_symlink_parent_refused(self):
        self.assertEqual(self.run_boot(parent="symlink", cold=69),
                         (69, ["cold:strategy-lab-cold-stopped"]))

    def test_normal_configctl_failure_propagates(self):
        self.assertEqual(self.run_boot(durable="directory", cold=3, normal=70),
                         (70, ["cold:strategy-lab-cold-stopped", "start:zapret:start"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
