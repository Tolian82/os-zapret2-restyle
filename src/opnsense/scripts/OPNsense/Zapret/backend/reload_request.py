#!/usr/bin/env python3
"""Explicit native Reload. One original FD9; no Apply, writer or restart."""
from __future__ import annotations
import json
import os
import signal
import subprocess
import sys
sys.dont_write_bytecode = True

from lifecycle_result import project_reload_request, RELOAD_REFUSAL_STAGES

_ERRORS = (OSError, ValueError, RuntimeError, TypeError, KeyError,
           AttributeError, ImportError, subprocess.SubprocessError)


class _OriginalPreflightRefused(ValueError):
    """Only a fixed stage from the actual original S11 preimage gate."""


def _original_preimage():
    """Read exact terminal original owner under the original lifecycle lock."""
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_operation import (SharedApplyOperation, SharedOperationError,
        committed_owner, committed_manifest, _native_bound_start_preimage)
    from component_inventory_opnsense import probe_owner
    from reload_check_admission import observe_clear_obligations
    require_lifecycle_lock()
    observe_clear_obligations()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    manifest, state = probe_owner(read_record=store.read)
    if store.read() != record:
        raise ValueError('RELOAD_OWNER_CHANGED')
    # STOPPED may have no committed generation. It is not a Start permit.
    if record is not None and (record['phase'] not in ('committed', 'restored') or
            {'found', 'failure', 'stop_force', 'stop_cleanup'} & record.keys()):
        raise ValueError('RELOAD_PENDING_OWNER')
    if state == 'STOPPED':
        if manifest not in ('valid', 'missing'):
            raise ValueError('RELOAD_STOPPED_UNVERIFIED')
        observe_clear_obligations()
        require_lifecycle_lock()
        if store.read() != record:
            raise ValueError('RELOAD_OWNER_CHANGED')
        return None
    if (manifest, state) != ('valid', 'RUNNING'):
        raise ValueError('RELOAD_OWNER_UNVERIFIED')
    detail, pin = committed_owner(record), committed_manifest(record)
    if detail is None or pin is None:
        raise ValueError('RELOAD_OWNER_UNBOUND')
    try:
        witness = _native_bound_start_preimage(detail['id'], detail['page'], _reload_only=True)
    except SharedOperationError as exc:
        # The original S11 gate exposes only bound-start-preflight:<stage>.
        # Do not translate arbitrary lower-layer exception strings into causes.
        prefix = 'bound-start-preflight:'
        token = str(exc)
        if type(exc) is SharedOperationError and token.startswith(prefix):
            stage = token[len(prefix):]
            if stage in RELOAD_REFUSAL_STAGES - {'preflight'}:
                raise _OriginalPreflightRefused(stage) from None
        raise
    if witness[0][0] != 'running' or witness[3].external_ref_count != 0:
        raise ValueError('RELOAD_OWNER_UNVERIFIED')
    observe_clear_obligations()
    require_lifecycle_lock()
    if store.read() != record:
        raise ValueError('RELOAD_OWNER_CHANGED')
    return record, detail['id'], witness


def _last_target(before):
    """Final original PID/birth/argv/executable observation immediately before signal."""
    from pathlib import Path
    from voice_ipfw_adapter import require_lifecycle_lock
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_seal import WORK
    from neutral_schema3_quiescent_preimage import CHILD_PID, MONITOR_PID
    from neutral_schema3_previous_physical import _running_native, _running_executable_identity
    from voice_live_inspect import CHILD_EXEC
    record, generation, witness = before
    require_lifecycle_lock()
    if SharedApplyOperation(owner=0).read() != record:
        raise ValueError('RELOAD_OWNER_CHANGED')
    current = _running_native(WORK / generation / 'release', owner_uid=0,
        child_pidfile=CHILD_PID, monitor_pidfile=MONITOR_PID)
    exe = _running_executable_identity(current.pid, witness[1]['engine_sha256'],
        executable=Path(CHILD_EXEC), runner=subprocess.run)
    if (current, exe) != witness[0][1:3]:
        raise ValueError('RELOAD_OWNER_CHANGED')
    return current.pid


def request():
    """Return typed result; do not retry an uncertain signal or replace runtime."""
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
            raise ValueError('RELOAD_NATIVE_ROOT_REQUIRED')
        before = _original_preimage()
        if _original_preimage() != before:
            return project_reload_request('RELOAD_REFUSED')
        if before is None:
            return project_reload_request('NOT_RUNNING')
        generation, pid = before[1], _last_target(before)
        if type(pid) is not int or not 1 < pid < (1 << 31):
            raise ValueError('RELOAD_PID_INVALID')
        require_lifecycle_lock()
    except _OriginalPreflightRefused as exc:
        return project_reload_request('RELOAD_REFUSED', refusal_stage=str(exc))
    except _ERRORS:
        return project_reload_request('RELOAD_REFUSED')
    # The last full owner attestation supplies exactly this PID and birth/argv.
    # As with original lifecycle transitions, no arbitrary PID, signal or path
    # is accepted from a caller. The syscall acknowledges delivery only.
    rejected = False
    try:
        os.kill(pid, signal.SIGHUP)
    except (PermissionError, ProcessLookupError):
        rejected = True
    except OSError:
        return project_reload_request('RELOAD_UNCERTAIN')
    try:
        if _original_preimage() != before:
            return project_reload_request('RELOAD_UNCERTAIN')
    except _ERRORS:
        return project_reload_request('RELOAD_UNCERTAIN')
    return project_reload_request('RELOAD_FAILED' if rejected else 'RELOAD_REQUESTED',
                                  generation=generation)


def main(argv):
    if argv:
        print('ERROR: INVALID_ARGUMENT', file=sys.stderr)
        return 64
    receipt = request()
    print(json.dumps(receipt, sort_keys=True, separators=(',', ':'), ensure_ascii=True))
    return receipt['exit_status']


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
