#!/usr/bin/env python3
"""Stage10 locked capture ordering and exact shell selection (portable)."""
import hashlib
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'src/opnsense/scripts/OPNsense/Zapret/backend'
LIFECYCLE = BACKEND.parent / 'strategy_lab/lifecycle.sh'
sys.path.insert(0, str(BACKEND))
from strategy_lab_durable import (_capture_canonical_stopped, _bound_stopped_capture_owner,
                                  DurableError, _bytes)


class Store:
    def __init__(self):
        self.raw = None
        self.calls = 0

    def pending(self):
        return [] if self.raw is None else [('automated', 'job.ABCD')]

    def capture(self, kind, job, source):
        assert (kind, job) == ('automated', 'job.ABCD')
        assert self.raw is None
        assert source.stat().st_mode & 0o777 == 0o600
        self.raw = source.read_bytes()
        self.calls += 1

    def read_pending(self, kind, job):
        return self.raw


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.config = b'stale'
        self.image = b'canonical'
        self.before = (b'saved', b'candidate', 'kernel', 'tree', 'epoch', 'lists')
        self.ctx = {'kernel_boot_id': 'a' * 32, 'common_journal_sha256': 'b' * 64}
        self.state = 'STOPPED'
        self.calls = []
        self.publish_hook = None

    def observe(self):
        return self.before

    def semantics(self):
        return {'schema': 1, 'source': 'zapret_service', 'state': self.state,
                'child_running': self.state == 'RUNNING', 'supervisor_running': self.state == 'RUNNING',
                'runtime_args_hash': 'c' * 64, 'normal_firewall_hash': 'empty', 'bound_auto': None,
                'effective_config_hash': hashlib.sha256(self.config).hexdigest()}

    def render(self, saved, *, owner_xml):
        self.assertEqual((saved, owner_xml), self.before[:2])
        self.calls.append('render')
        return {'zapret.conf': self.image}

    def publish(self, images, *, attest):
        self.assertIsNone(self.store.raw)
        self.calls.append('publish')
        self.assertTrue(attest())
        if self.publish_hook:
            self.publish_hook()
        self.config = images['zapret.conf']
        return 'canonicalized'

    def run_capture(self):
        return _capture_canonical_stopped(self.store, 'automated', 'job.ABCD',
            observe=self.observe, semantics=self.semantics, context=lambda: self.ctx.copy(),
            render=self.render, publish=self.publish)

    def test_capture_is_after_canonical_publication(self):
        raw = self.run_capture()
        self.assertEqual(raw, self.store.raw)
        self.assertEqual(json.loads(raw), {**self.semantics(), **self.ctx})
        self.assertEqual(self.calls, ['render', 'publish'])
        self.assertEqual(self.store.calls, 1)

    def test_existing_obligation_refuses_without_render(self):
        self.store.raw = b'existing'
        with self.assertRaises(DurableError):
            self.run_capture()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.raw, b'existing')

    def test_running_refuses_before_render(self):
        self.state = 'RUNNING'
        with self.assertRaises(DurableError):
            self.run_capture()
        self.assertEqual(self.calls, [])
        self.assertIsNone(self.store.raw)

    def test_list_or_owner_drift_refuses_before_durable_capture(self):
        self.publish_hook = lambda: setattr(self, 'before', self.before[:-1] + ('foreign',))
        with self.assertRaises(DurableError):
            self.run_capture()
        self.assertIsNone(self.store.raw)

    def test_boot_or_wal_drift_refuses_before_durable_capture(self):
        self.publish_hook = lambda: self.ctx.update(common_journal_sha256='e' * 64)
        with self.assertRaises(DurableError):
            self.run_capture()
        self.assertIsNone(self.store.raw)

    def test_semantic_drift_refuses_before_durable_capture(self):
        self.publish_hook = lambda: setattr(self, 'state', 'RUNNING')
        with self.assertRaises(DurableError):
            self.run_capture()
        self.assertIsNone(self.store.raw)

    def test_post_capture_drift_preserves_existing_obligation(self):
        original = self.store.capture
        def changed(*args):
            original(*args)
            self.before = self.before[:-1] + ('foreign',)
        self.store.capture = changed
        with self.assertRaises(DurableError):
            self.run_capture()
        self.assertIsNotNone(self.store.raw)
        self.assertEqual(self.store.calls, 1)

    def test_only_exact_bound_owner_selected(self):
        module = SimpleNamespace(committed_owner=lambda r: r.get('detail'),
                                 committed_manifest=lambda r: r.get('manifest'))
        owner = {'id': 'a' * 32, 'page': 'strategies'}
        record = {'phase': 'committed', 'detail': owner, 'manifest': {'schema': 2}}
        with patch.dict(sys.modules, {'shared_apply_operation': module}):
            self.assertIsNone(_bound_stopped_capture_owner(None))
            self.assertIsNone(_bound_stopped_capture_owner({'phase': 'committed', 'detail': owner}))
            self.assertIsNone(_bound_stopped_capture_owner({**record, 'manifest': {'schema': 1}}))
            self.assertEqual(_bound_stopped_capture_owner(record), owner)
            for change in ({'phase': 'restored'}, {'stop_cleanup': {}}, {'failure': {}},
                           {'detail': {**owner, 'page': 'voice'}}):
                with self.subTest(change=change), self.assertRaises(DurableError):
                    _bound_stopped_capture_owner({**record, **change})


class ShellTests(unittest.TestCase):
    def test_stage10_selected_no_fallback_and_other_scope_unchanged(self):
        source = LIFECYCLE.read_text()
        start = source.index('strategy_lab_capture_initial_service_state()\n{')
        end = source.index('\nstrategy_lab_timed_service_action()', start)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'capture.sh').write_text(source[start:end])
            script = r'''
set -eu
JOB_ID=job.ABCD
JOB_DIR="$ROOT"
STRATEGY_LAB_DURABLE_OWNER=1
STRATEGY_LAB_JQ=$(command -v jq)
SCRIPT_DIR="$ROOT"
mkdir -p "$ROOT/backend"
cat > "$ROOT/python_runtime.sh" <<'EOF'
#!/bin/sh
printf '%s\n' '{"kernel_boot_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","common_journal_sha256":null}'
EOF
chmod +x "$ROOT/python_runtime.sh"
. "$ROOT/capture.sh"
strategy_lab_service_status_code(){ return 1; }
strategy_lab_lifecycle_snapshot_file(){ printf '%s/lifecycle-snapshot.json\n' "$ROOT"; }
strategy_lab_semantic_snapshot_valid(){ test -s "$1" && test "$2" = STOPPED; }
strategy_lab_record_json_field(){ printf '%s\n' project >> "$ROOT/calls"; }
strategy_lab_fetch_semantic_evidence(){ printf '%s\n' legacy >> "$ROOT/calls"; printf '%s\n' '{"state":"STOPPED"}' > "$1"; }
strategy_lab_durable_command(){
    printf '%s\n' "$1" >> "$ROOT/calls"
    if [ "$1" = capture-bound-stopped ]; then
        [ "$MODE" = 0 ] || return "$MODE"
        printf '%s\n' '{"state":"STOPPED","source":"zapret_service"}'
    fi
}
case "$MODE" in
    0) strategy_lab_capture_initial_service_state ;;
    3) strategy_lab_capture_initial_service_state ;;
    69) if strategy_lab_capture_initial_service_state; then exit 9; fi
        [ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = INCOMPLETE ] ;;
esac
'''
            for mode, expected in [('0', ['capture-bound-stopped', 'project']),
                                   ('3', ['capture-bound-stopped', 'legacy', 'capture', 'project']),
                                   ('69', ['capture-bound-stopped'])]:
                with self.subTest(mode=mode):
                    (root / 'calls').write_text('')
                    subprocess.run(['sh', '-c', script], env={**os.environ, 'ROOT': tmp, 'MODE': mode}, check=True)
                    self.assertEqual((root / 'calls').read_text().splitlines(), expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
