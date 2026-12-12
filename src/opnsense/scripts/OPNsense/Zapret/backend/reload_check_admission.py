"""Observe original protected obligations; never recover or mutate them."""
from pathlib import Path
import subprocess

# Exactly the original service/pkg/Setup state paths. Setup can have
# a protected rollback/first-install obligation even with no live engine.
STATE=Path('/var/db/zapret2-restyle')
PKG=Path('/var/db/zapret2/pkg-update/operation.json')
SETUP=STATE/'extra-resources/transaction'
LAB=STATE/'strategy-lab'
SETUP_PID=Path('/var/run/zapret2-restyle/setup.pid')


def _exists(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def observe_clear_obligations() -> None:
    from strategy_lab_durable import DurableStore,persistent_fs
    pending = (PKG, SETUP, SETUP_PID, STATE / 'runtime-rollback',
               STATE / 'first-install.intent')
    if STATE.is_symlink() or any(_exists(p) for p in pending):
        raise ValueError('RELOAD_OBSERVATION_PENDING_OR_UNVERIFIED')
    if _exists(LAB):
        result=subprocess.run(['/sbin/mount','-p'], capture_output=True,
            text=True, timeout=5, check=False, close_fds=True, pass_fds=(),
            env={'PATH':'/sbin:/bin:/usr/sbin:/usr/bin','LC_ALL':'C'})
        if result.returncode!=0 or result.stderr or not persistent_fs(result.stdout) or DurableStore().pending():
            raise ValueError('RELOAD_OBSERVATION_PENDING_OR_UNVERIFIED')
    if STATE.is_symlink() or any(_exists(p) for p in pending):
        raise ValueError('RELOAD_OBSERVATION_PENDING_OR_UNVERIFIED')


def observe_native_stopped(expected_manifest: str) -> None:
    """Detached STOPPED witness, not a lifecycle or recovery permit."""
    import os
    import sys
    from component_inventory_opnsense import probe_owner
    from shared_apply_operation import SharedApplyOperation

    if (not sys.platform.startswith('freebsd') or os.geteuid() != 0 or
            expected_manifest not in ('valid', 'missing')):
        raise ValueError('RELOAD_STOPPED_SCOPE_UNVERIFIED')
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if record is not None and (record['phase'] not in ('committed', 'restored') or
            {'found', 'failure', 'stop_force', 'stop_cleanup'} & record.keys()):
        raise ValueError('RELOAD_STOPPED_PENDING_OWNER')
    for _ in range(2):
        observe_clear_obligations()
        if (store.read() != record or
                probe_owner(read_record=store.read) != (expected_manifest, 'STOPPED') or
                store.read() != record):
            raise ValueError('RELOAD_STOPPED_SCOPE_CHANGED')
    observe_clear_obligations()
    if store.read() != record:
        raise ValueError('RELOAD_STOPPED_SCOPE_CHANGED')
