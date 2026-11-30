#!/usr/bin/env python3
"""S13 C4-A: original FD9 Lab admission BEFORE durable transition intent.

Runs actual extracted production Strategy Lab dispatch functions with safe,
private mocked physical executors. No installed service, lock, Config, IPFW,
ordinary runtime or owner device is touched. The native original Stop/ACK
regression remains a separate physical test.
"""
from __future__ import annotations
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = (Path(__file__).resolve().parents[1] /
          "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")

STUBS = r'''
set -eu
strategy_lab_lock_owner_valid() { [ "${LAB_TEST_LOCK_FAIL:-0}" != 1 ]; }
shared_apply_has_record_service() { [ "${LAB_TEST_HAS_RECORD:-1}" = 1 ]; }
shared_apply_inspect_service() {
    case "${LAB_TEST_OWNER:-committed}" in
        committed) printf 'committed abcdef0123456789 strategies\n' ;;
        voice) printf 'committed abcdef0123456789 voice\n' ;;
        none) printf 'none\n' ;;
        foreign) printf 'foreign\n' ;;
        *) return 69 ;;
    esac
}
preflight_shared_apply_journal() {
    printf 'preflight\n' >> "$LAB_TEST_LOG"
    [ "${LAB_TEST_PREFLIGHT_FAIL:-0}" != 1 ]
}
wan_first_service() {
    printf 'wan\n' >> "$LAB_TEST_LOG"
    [ "${LAB_TEST_WAN_FAIL:-0}" != 1 ]
}
shared_apply_stop_service() { printf 'physical-stop\n' >> "$LAB_TEST_LOG"; }
shared_apply_boot_service() { printf 'physical-start\n' >> "$LAB_TEST_LOG"; }
stop_service() { printf 'physical-stop\n' >> "$LAB_TEST_LOG"; }
start_service() { printf 'physical-start\n' >> "$LAB_TEST_LOG"; }
service_dispatch() { printf 'status\n' >> "$LAB_TEST_LOG"; }
strategy_lab_semantic_evidence() { printf 'evidence\n' >> "$LAB_TEST_LOG"; }
strategy_lab_cold_running_service() { return 69; }
'''

WRITER = r'''#!/bin/sh
printf 'intent:%s\n' "${5:-invalid}" >> "${LAB_TEST_LOG:?}"
[ "${LAB_TEST_INTENT_FAIL:-0}" != 1 ] || exit 69
exit 0
'''


class C4IntentAdmission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        full = SOURCE.read_text()
        start = full.index('strategy_lab_authorize_transition_service()\n{')
        end = full.index('\nrun_strategy_lab_worker()\n{', start)
        cls.extracted = full[start:end]
        # Exactly the physical Stop/Start paths, not status or a cold
        # receipt-only observation, may consume new Lab intent.
        assert cls.extracted.count('strategy_lab_authorize_transition_service stop') == 2
        assert cls.extracted.count('strategy_lab_authorize_transition_service start') == 2
        assert cls.extracted.count('strategy_lab_durable.py" authorize') == 1

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='s13-c4-admission-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.log = self.base / 'dispatch.log'
        self.log.touch()
        self.writer = self.base / 'writer'
        self.writer.write_text(WRITER)
        self.writer.chmod(0o700)
        self.marker = self.base / 'pkg-update-operation.json'

    def dispatch(self, action, *args, **fields):
        env = {**os.environ, 'LAB_TEST_LOG': str(self.log),
               'LAB_TEST_WRITER': str(self.writer),
               'LAB_TEST_PACKAGE_MARKER': str(self.marker)}
        env.update({str(key): str(value) for key, value in fields.items()})
        functions = (
            STUBS
            + '\nPYTHON_RUNTIME="$LAB_TEST_WRITER"\n'
            + 'BACKEND_DIR=/private-fake-backend\n'
            + 'PKG_UPDATE_RECORD="$LAB_TEST_PACKAGE_MARKER"\n'
            + 'STRATEGY_LAB_DURABLE_KIND=automated\n'
            + 'STRATEGY_LAB_DURABLE_OWNER="${LAB_TEST_DURABLE_OWNER:-1}"\n'
            + 'JOB_ID=job.ABCD\n'
            + self.extracted + '\nstrategy_lab_internal_dispatch "$@"\n'
        )
        ran = subprocess.run(['/bin/sh', '-c', functions, 'c4', action, *args],
                             env=env, capture_output=True, text=True,
                             timeout=5, check=False)
        lines = self.log.read_text().splitlines()
        return ran.returncode, lines

    def test_committed_stop_after_successful_preflight(self):
        rc, operations = self.dispatch('strategy-lab-stop')
        self.assertEqual((rc, operations),
                         (0, ['preflight', 'intent:stop', 'physical-stop']))

    def test_committed_start_after_wan_and_preflight(self):
        rc, operations = self.dispatch('strategy-lab-start')
        self.assertEqual((rc, operations),
                         (0, ['wan', 'preflight', 'intent:start', 'physical-start']))

    def test_preflight_refused_stop_does_not_consume_intent(self):
        rc, operations = self.dispatch('strategy-lab-stop',
                                       LAB_TEST_PREFLIGHT_FAIL=1)
        self.assertEqual((rc, operations), (69, ['preflight']))

    def test_preflight_refused_start_does_not_consume_intent(self):
        rc, operations = self.dispatch('strategy-lab-start',
                                       LAB_TEST_PREFLIGHT_FAIL=1)
        self.assertEqual((rc, operations), (69, ['wan', 'preflight']))

    def test_wan_refused_start_never_seals_intent(self):
        rc, operations = self.dispatch('strategy-lab-start', LAB_TEST_WAN_FAIL=1)
        self.assertEqual((rc, operations), (1, ['wan']))

    def test_package_transaction_refuses_before_intent(self):
        self.marker.touch()
        for action in ('strategy-lab-start', 'strategy-lab-stop'):
            with self.subTest(action=action):
                self.log.write_text('')
                rc, operations = self.dispatch(action)
                self.assertEqual((rc, operations), (69, []))

    def test_unknown_shared_owner_refuses_before_intent(self):
        for action in ('strategy-lab-start', 'strategy-lab-stop'):
            with self.subTest(action=action):
                self.log.write_text('')
                rc, operations = self.dispatch(action, LAB_TEST_OWNER='foreign')
                self.assertEqual((rc, operations),
                                 (69, ['wan'] if action.endswith('start') else []))

    def test_no_shared_owner_both_admissions(self):
        rc, operations = self.dispatch('strategy-lab-stop',
                                       LAB_TEST_HAS_RECORD=0)
        self.assertEqual((rc, operations),
                         (0, ['preflight', 'intent:stop', 'physical-stop']))
        self.log.write_text('')
        rc, operations = self.dispatch('strategy-lab-start',
                                       LAB_TEST_HAS_RECORD=0)
        self.assertEqual((rc, operations),
                         (0, ['wan', 'preflight', 'intent:start', 'physical-start']))

    def test_preflight_and_intent_stay_separate_on_legacy(self):
        rc, operations = self.dispatch('strategy-lab-stop',
                                       LAB_TEST_DURABLE_OWNER=0)
        self.assertEqual((rc, operations), (0, ['preflight', 'physical-stop']))

    def test_authorize_refusal_never_invokes_physical_executor(self):
        for action in ('strategy-lab-start', 'strategy-lab-stop'):
            with self.subTest(action=action):
                self.log.write_text('')
                rc, operations = self.dispatch(action, LAB_TEST_INTENT_FAIL=1)
                self.assertEqual(rc, 69)
                self.assertTrue(operations[-1].startswith('intent:'))
                self.assertFalse(any(p.startswith('physical-') for p in operations))

    def test_fd9_owner_required_before_preflight_and_intent(self):
        rc, operations = self.dispatch('strategy-lab-stop', LAB_TEST_LOCK_FAIL=1)
        self.assertEqual((rc, operations), (77, []))

    def test_nonmutating_status_never_records_intent(self):
        rc, operations = self.dispatch('strategy-lab-status')
        self.assertEqual((rc, operations), (0, ['status']))

    def test_upstream_install_and_recovery_use_same_actuators_without_lab_intent(self):
        for owner in ('UPSTREAM_RUNTIME_LIFECYCLE_OWNER',
                      'UPSTREAM_RECOVERY_LIFECYCLE_OWNER'):
            fields = {'SETUP_TRANSACTION_LOCK_OWNER': '1',
                      'LAB_TEST_DURABLE_OWNER': '0', owner: '1'}
            for action, expected in (
                ('upstream-service-stop', ['preflight', 'physical-stop']),
                ('upstream-service-start', ['wan', 'preflight', 'physical-start']),
                ('upstream-service-status', ['status']),
            ):
                with self.subTest(owner=owner, action=action):
                    self.log.write_text('')
                    self.assertEqual(self.dispatch(action, **fields), (0, expected))

    def test_upstream_mixed_or_missing_context_refuses_before_action(self):
        valid = dict(SETUP_TRANSACTION_LOCK_OWNER='1',
                     UPSTREAM_RUNTIME_LIFECYCLE_OWNER='1',
                     LAB_TEST_DURABLE_OWNER='0')
        for action in ('upstream-service-start', 'upstream-service-stop',
                       'upstream-service-status'):
            for bad in (dict(SETUP_TRANSACTION_LOCK_OWNER='0'),
                        dict(UPSTREAM_RUNTIME_LIFECYCLE_OWNER='0'),
                        dict(UPSTREAM_RECOVERY_LIFECYCLE_OWNER='1'),
                        dict(LAB_TEST_DURABLE_OWNER='1')):
                with self.subTest(action=action, bad=bad):
                    self.log.write_text('')
                    self.assertEqual(self.dispatch(action, **{**valid, **bad}), (75, []))
            self.log.write_text('')
            self.assertEqual(self.dispatch(action, 'extra', **valid), (64, []))
            self.assertEqual(self.dispatch(action, **valid, LAB_TEST_LOCK_FAIL='1'), (77, []))

    def test_upstream_cannot_use_lab_transport_or_bypass_package_fence(self):
        fields = dict(SETUP_TRANSACTION_LOCK_OWNER='1',
                      UPSTREAM_RUNTIME_LIFECYCLE_OWNER='1',
                      LAB_TEST_DURABLE_OWNER='0')
        self.marker.touch()
        for verb in ('start', 'stop', 'status'):
            with self.subTest(verb=verb):
                self.log.write_text('')
                self.assertEqual(self.dispatch('strategy-lab-' + verb, **fields), (75, []))
                self.assertEqual(self.dispatch('upstream-service-' + verb, **fields),
                                 (0, ['status']) if verb == 'status' else (69, []))


if __name__ == '__main__':
    unittest.main(verbosity=2)
