#!/usr/bin/env python3
"""Exercise the actual shell context loader against an isolated DurableStore."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
ZAPRET = ROOT / 'src/opnsense/scripts/OPNsense/Zapret'
LIFECYCLE = ZAPRET / 'strategy_lab/lifecycle.sh'
BACKEND = ZAPRET / 'backend'


def main():
    source = LIFECYCLE.read_text()
    first = source.index('strategy_lab_durable_command()\n{')
    last = source.index('\nstrategy_lab_record_json_field()', first)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'loader.sh').write_text(source[first:last] + '\n')
        env = {**os.environ, 'ROOT': tmp, 'PYTHONPATH': str(BACKEND),
               'TEST_PYTHON': sys.executable}
        script = r'''
set -eu
JOB_ID=job.ABCD
JOB_DIR="$ROOT/job.ABCD"
mkdir -p "$JOB_DIR"
STRATEGY_LAB_JQ=$(command -v jq)
status="$JOB_DIR/status.json"
fixture="$ROOT/fixture.json"
export ROOT fixture
printf '%s\n' '{}' > "$status"
strategy_lab_status_file(){ printf '%s\n' "$status"; }
strategy_lab_lifecycle_snapshot_file(){ printf '%s/lifecycle-snapshot.json\n' "$JOB_DIR"; }
. "$ROOT/loader.sh"
# Replace only the native FD9/mount endpoint; actual shell loader and store.
strategy_lab_durable_command(){
    "$TEST_PYTHON" - "$@" <<'PYBRIDGE'
import os, sys
from pathlib import Path
from strategy_lab_durable import DurableStore, DurableError
store=DurableStore(Path(os.environ['ROOT'])/'persist',uid=os.getuid())
try:
    action=sys.argv[1]
    if action=='read-pending':
        data=store.read_pending('automated','job.ABCD')
        if data is None: sys.exit(3)
        sys.stdout.buffer.write(data)
    elif action=='capture':
        store.capture('automated','job.ABCD',Path(os.environ['fixture']))
    else: sys.exit(64)
except (DurableError,OSError): sys.exit(69)
PYBRIDGE
}
strategy_lab_load_durable_context
[ -z "$STRATEGY_LAB_INITIAL_SERVICE_STATE" ]
printf '%s\n' '{"initial_service_state":"RUNNING"}' > "$status"
if strategy_lab_load_durable_context; then exit 10; fi
printf '%s\n' '{}' > "$status"
printf '%s\n' '{"schema":1,"source":"zapret_service","state":"RUNNING","child_running":true,"supervisor_running":true,"runtime_args_hash":"abc","effective_config_hash":"abc","normal_firewall_hash":"empty","bound_auto":null}' > "$fixture"
strategy_lab_durable_command capture
printf '%s\n' '{"initial_service_state":"STOPPED"}' > "$status"
strategy_lab_load_durable_context
[ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = RUNNING ]
[ "$STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE" = zapret_service ]
rm "$(strategy_lab_lifecycle_snapshot_file)"
strategy_lab_load_durable_context
[ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = RUNNING ]
[ -s "$(strategy_lab_lifecycle_snapshot_file)" ]
printf '%s\n' broken > "$ROOT/persist/automated/job.ABCD/lifecycle-snapshot.json"
if strategy_lab_load_durable_context; then exit 11; fi
printf 'PASS: actual shell loader + actual durable store; no obligation, missing authority, stale GUI, missing projection, corrupt snapshot\n'
'''
        subprocess.run(['sh', '-c', script], env=env, check=True)


if __name__ == '__main__':
    main()
