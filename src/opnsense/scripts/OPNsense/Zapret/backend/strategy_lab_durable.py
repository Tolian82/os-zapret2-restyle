#!/usr/bin/env python3
"""One FD9 Strategy Lab durable lifecycle snapshot/verification owner.

The existing Strategy Lab snapshot/final/restoration JSON are the evidence
objects. /var/run job files remain GUI projections, never recovery authority.
No Config writer, parallel lifecycle journal, process manipulation or lock.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path('/var/db/zapret2-restyle/strategy-lab')
KINDS = ('automated', 'circular')
NAME = re.compile(r'job\.[A-Za-z0-9]{4,40}\Z')
HEX32 = re.compile(r'[0-9a-f]{32}\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')
MAX_SIZE = 65536
INTENTS = ('stop', 'start')


class DurableError(RuntimeError):
    pass


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise DurableError(reason)


def _bytes(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=True,
                       separators=(',', ':'), allow_nan=False) + '\n').encode('ascii')


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _object(data: bytes) -> dict:
    require(0 < len(data) <= MAX_SIZE, 'evidence-size')
    try:
        value = json.loads(data)
    except (UnicodeError, ValueError) as error:
        raise DurableError('evidence-json') from error
    require(type(value) is dict, 'evidence-object')
    return value


def _allowed_job(kind: str, job: str) -> None:
    require(kind in KINDS and NAME.fullmatch(job) is not None, 'job-identity')


def kernel_boot_id(runner=subprocess.run) -> str:
    """FreeBSD's immutable random 128-bit kernel boot identity, not wall time."""
    result = runner(['/sbin/sysctl', '-b', 'kern.boot_id'], capture_output=True,
                    timeout=5, check=False)
    require(result.returncode == 0 and not result.stderr and
            type(result.stdout) is bytes and len(result.stdout) == 16 and
            any(result.stdout), 'kernel-boot-id-unavailable')
    return result.stdout.hex()


def _valid_capture_context(context: dict) -> None:
    require(type(context.get('kernel_boot_id')) is str and
            HEX32.fullmatch(context['kernel_boot_id']) is not None and
            context['kernel_boot_id'] != '0' * 32 and
            'common_journal_sha256' in context and
            (context['common_journal_sha256'] is None or
             (type(context['common_journal_sha256']) is str and
              HEX64.fullmatch(context['common_journal_sha256']) is not None)),
            'snapshot-boot-context')


def native_capture_context() -> dict:
    from shared_apply_operation import SharedApplyOperation
    record = SharedApplyOperation(owner=0).read()
    return {'kernel_boot_id': kernel_boot_id(),
            'common_journal_sha256': _hash(_bytes(record)) if record is not None else None}


def _require_same_boot(initial: dict) -> None:
    # Preserve historical same-boot worker compatibility. Only new snapshots
    # with a sealed kernel identity may enter the dedicated cold path.
    if 'kernel_boot_id' in initial:
        require(initial['kernel_boot_id'] == kernel_boot_id(), 'cold-recovery-required')


def _native_cold_scope() -> None:
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    for path in (Path('/var/db/zapret2/pkg-update/operation.json'),
                 Path('/var/db/zapret2-restyle/extra-resources/transaction')):
        require(not path.exists() and not path.is_symlink(), 'foreign-pending-transaction')


def _native_cold_semantics() -> dict:
    import strategy_lab_cleanup_evidence as cleanup
    require(cleanup.main() == 0, 'cold-lab-residue')
    result = subprocess.run(['/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh',
        'strategy-lab-evidence'], capture_output=True, timeout=30, check=False,
        pass_fds=(9,), env={'PATH': '/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin',
                           'LC_ALL': 'C', 'STRATEGY_LAB_LIFECYCLE_OWNER': '1'})
    require(result.returncode == 0 and not result.stderr, 'cold-semantic-evidence')
    return _object(result.stdout)


def _pristine_owner_files(store, active: Path, backups: Path, producer: Path,
                          epochs: Path, work: Path, *, uid: int) -> tuple:
    """Existing first-install filesystem proof, with exact within-call identity.

    Absence of the WAL is not permission to overlook orphan work, old runtime,
    producer/history or interrupted atomic install. Never initialize or clean.
    """
    from neutral_schema3_quiescent_preimage import _cold_files, _safe_empty_directory

    def image(path):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and
                not info.st_mode & 0o022, 'pristine-directory-untrusted')
        return (info.st_dev, info.st_ino, info.st_uid, info.st_gid,
                info.st_mode, info.st_mtime_ns, info.st_ctime_ns)

    parents = tuple(dict.fromkeys((active.parent, producer.parent,
                                  work.parent.parent, work.parent, epochs.parent)))
    first = tuple(image(path) for path in parents)
    require(first[0] is not None, 'pristine-active-parent-missing')
    require(store.read() is None, 'pristine-common-owner-present')
    _cold_files(active, backups, producer, epochs, uid)
    _safe_empty_directory(work, uid)
    require(not any(item.name.startswith(active.name + '.rollback-old.')
                    for item in active.parent.iterdir()), 'pristine-rollback-residue')
    roots = tuple(image(path) for path in (active, backups, producer, epochs, work))
    require(tuple(image(path) for path in parents) == first and store.read() is None,
            'pristine-files-drift')
    return first, roots


def native_pristine_stopped_evidence_locked() -> dict:
    """Read-only qualification of never-started, disabled ordinary service.

    Caller must own original FD9 and native Config FD4. This observer is
    deliberately not an admission path: no queue, WAL, durable snapshot,
    rendered target or recovery receipt may be created by it.
    """
    import strategy_lab_cleanup_evidence as cleanup
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from config_projection_opnsense import xml_snapshot
    from neutral_schema3_quiescent_preimage import (PRODUCER_ROOT, EPOCH_ROOT,
        CHILD_PID, MONITOR_PID, DAEMON_PID, _zero_processes)
    from neutral_shared_apply_source_gate import _read
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_render import MAX_XML
    from shared_apply_seal import WORK
    from voice_firewall_transaction import verify_prior_state
    from voice_ipfw_adapter import FreeBSDIPFWAdapter
    from voice_live_inspect import COMMON_ACTIVE, _ipfw_kernel_confirmed_absent

    require(sys.platform.startswith('freebsd') and os.geteuid() == 0,
            'pristine-native-required')
    store = SharedApplyOperation(owner=0)

    def lock():
        _native_cold_scope()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)

    def files():
        return _pristine_owner_files(store, COMMON_ACTIVE,
            COMMON_ACTIVE.with_name('runtime-v2-backups'), PRODUCER_ROOT,
            EPOCH_ROOT, WORK, uid=0)

    def saved_xml():
        lock()
        raw = _read(CONFIG_PATH, CONFIG_PATH.parent.lstat().st_uid, MAX_XML)
        lock()
        return raw

    def observe():
        lock()
        preimage = files()
        saved = saved_xml()
        general = xml_snapshot(saved)['general']
        require(general.get('enabled') == '0', 'pristine-disabled-required')
        port = general.get('divertport', '989')
        require(type(port) is str and re.fullmatch(r'[1-9][0-9]{0,4}', port) is not None
                and int(port) <= 65535, 'pristine-divert-port-invalid')
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        # The existing empty-manifest comparison sees ALL ordinary/Voice
        # rules and all active/staged managed tables, not only a selected rule.
        if _ipfw_kernel_confirmed_absent():
            kernel = 'native-kernel-absent'
        else:
            empty = {'rule_base': 19000, 'rule_max': 19099, 'rules': {}, 'tables': {}}
            verify_prior_state(FreeBSDIPFWAdapter(19000, 19099), empty, empty)
            kernel = 'native-managed-kernel-empty'
        # Extend only the scope of the existing PCB census: no separate
        # parser or socket actuator. Include both configured and default port.
        require(cleanup.socket_evidence(owned_ports=cleanup.LAB_PORTS | {989, int(port)})
                is cleanup.Evidence.ABSENT, 'pristine-divert-residue')
        final = _native_cold_semantics()
        _valid_snapshot(final)
        require(final['source'] == 'zapret_service' and final['state'] == 'STOPPED' and
                final.get('bound_auto') is None and final['runtime_args_hash'] == 'missing' and
                HEX64.fullmatch(final['effective_config_hash']) is not None,
                'pristine-semantic-owner')
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        require(files() == preimage and saved_xml() == saved, 'pristine-preimage-drift')
        lock()
        return preimage, saved, kernel, final

    first = observe()
    require(observe() == first, 'pristine-observation-drift')
    # Return only bounded evidence. The raw Config remains in this invocation.
    return {'schema': 1, 'owner': 'absent', 'saved_xml_sha256': _hash(first[1]),
            'kernel': first[2], 'semantics': first[3]}


def native_cold_stopped_evidence() -> dict:
    """Use only original read-only native observers under inherited FD9."""
    from shared_apply_operation import (SharedApplyOperation, committed_owner,
                                        committed_manifest, native_lifecycle_gate,
                                        native_bound_start_preflight)
    from shared_apply_seal import WORK
    from neutral_schema3_previous_physical import _full_prior_tree
    from neutral_schema3_quiescent_preimage import (CHILD_PID, MONITOR_PID, DAEMON_PID,
        _zero_processes, _empty_kernel, _reject_cold_recovery_residue)
    from voice_live_inspect import COMMON_ACTIVE
    from voice_ipfw_adapter import require_lifecycle_lock
    _native_cold_scope()
    record = SharedApplyOperation(owner=0).read()
    require(type(record) is dict and record.get('phase') == 'committed' and
            not {'stop_force', 'stop_cleanup', 'found', 'failure'} & record.keys(),
            'cold-common-owner-required')
    owner = committed_owner(record)
    require(type(owner) is dict, 'cold-common-owner-required')
    work = WORK / owner['id']
    if committed_manifest(record) is not None:
        # Existing bound gate proves exact saved Config, release, engine,
        # retired Auto epoch and absence of the ordinary kernel owner.
        require(native_bound_start_preflight(owner['id'], owner['page']) == 'stopped',
                'cold-bound-owner-not-stopped')
    else:
        require(native_lifecycle_gate('strategy-lab-native').get('safe_to_mutate') is True,
                'cold-common-gate')
        _full_prior_tree(work, COMMON_ACTIVE, 0)
        config = subprocess.run(['/usr/local/bin/php',
            '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php',
            'saved', owner['id'], owner['page']], capture_output=True,
            timeout=12, check=False, pass_fds=(9,))
        require(config.returncode == 0 and not config.stderr, 'cold-saved-config')
        saved = _object(config.stdout)
        require(saved.get('result') == 'committed' and
                saved.get('snapshot') == owner['candidate'] and
                saved.get('enabled') in ('0', '1'), 'cold-saved-config')
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
        _empty_kernel(work / 'release')
    final = _native_cold_semantics()
    require_lifecycle_lock()
    require(SharedApplyOperation(owner=0).read() == record, 'cold-journal-drift')
    return final


def native_cold_bound_evidence(state: str, *, retirement_only: bool = False) -> tuple[str, dict]:
    """C3A: exact committed bound Strategies Auto owner; no repair actuator."""
    from shared_apply_operation import (SharedApplyOperation, committed_owner,
                                        committed_manifest, native_bound_start_preflight)
    from voice_ipfw_adapter import require_lifecycle_lock
    _native_cold_scope()
    store = SharedApplyOperation(owner=0)
    record = store.read()
    require(type(record) is dict and record.get('phase') == 'committed' and
            not {'stop_force', 'stop_cleanup', 'found', 'failure'} & record.keys(),
            'cold-bound-owner-required')
    owner, pin = committed_owner(record), committed_manifest(record)
    require(type(owner) is dict and owner.get('page') == 'strategies' and
            type(pin) is dict and pin.get('schema') == 2, 'cold-bound-auto-required')
    require(state in ('STOPPED', 'RUNNING') and
            (not retirement_only or state == 'STOPPED'), 'cold-bound-state-refused')
    result = native_bound_start_preflight(owner['id'], 'strategies',
                                         _retirement_only=retirement_only)
    require(result == ('retirement-only' if retirement_only else state.lower()),
            'cold-bound-state-refused')
    final = _native_cold_semantics()
    _valid_snapshot(final)
    require(final['state'] == state and final['source'] == 'zapret_service',
            'cold-bound-state-drift')
    require_lifecycle_lock()
    require(store.read() == record, 'cold-journal-drift')
    return owner['id'], final


def native_cold_terminal_repair(*, acked_terminal: bool = False) -> None:
    """Original terminal retirement only, never a stopped P1/ACK cycle."""
    _native_cold_scope()
    script = '/usr/local/opnsense/scripts/OPNsense/Zapret'
    action = '--retire-acked-terminal' if acked_terminal else '--retire-terminal-only'
    result = subprocess.run([script + '/python_runtime.sh',
        script + '/backend/auto_detect_minute.py', action],
        capture_output=True, timeout=120, check=False, pass_fds=(9,))
    require(result.returncode == 0 and result.stdout == b'auto-detect-retire=idle\n' and
            not result.stderr, 'cold-terminal-retirement-refused')
    _native_cold_scope()


def _bound_stopped_capture_owner(record):
    """Select only the qualified committed Strategies Auto scope.

    Other existing Lab admission routes are unchanged. A selected bound
    owner can never fall back to the old capture after a failed attestation.
    """
    from shared_apply_operation import committed_owner, committed_manifest
    if record is None:
        return None
    pin = committed_manifest(record)
    if pin is None or pin.get('schema') != 2:
        return None
    owner = committed_owner(record)
    require(record.get('phase') == 'committed' and type(owner) is dict and
            owner.get('page') == 'strategies' and
            not {'stop_force', 'stop_cleanup', 'found', 'failure'} & record.keys(),
            'bound-stopped-capture-owner')
    return owner


def _bound_capture_input_images() -> tuple[bytes, bytes]:
    """Fixed saved XML/WAL images; native Config account is not always root."""
    from auto_detect_original_lock_handoff import CONFIG_PATH
    from neutral_shared_apply_source_gate import _read
    from shared_apply_render import MAX_XML
    from shared_apply_operation import DEFAULT_ROOT, RECORD
    parent = CONFIG_PATH.parent.lstat()
    named = CONFIG_PATH.lstat()
    require(stat.S_ISDIR(parent.st_mode) and not parent.st_mode & 0o022 and
            named.st_uid == parent.st_uid and named.st_gid == parent.st_gid == 0,
            'bound-capture-config-owner')
    raw = _read(CONFIG_PATH, parent.st_uid, MAX_XML)
    after = CONFIG_PATH.lstat()
    pafter = CONFIG_PATH.parent.lstat()
    identity = lambda st: (st.st_dev, st.st_ino, st.st_uid, st.st_gid, st.st_mode,
                           st.st_nlink, st.st_size, st.st_ctime_ns, st.st_mtime_ns)
    require(identity(named) == identity(after) and identity(parent) == identity(pafter),
            'bound-capture-config-raced')
    return raw, _read(DEFAULT_ROOT / RECORD, 0, MAX_XML)


def _capture_canonical_stopped(store, kind: str, job: str, *, observe,
                               semantics, context, render, publish, pristine_identity=None,
                               running=False, nonauto_owner=None) -> bytes:
    """One existing durable capture, after selective derived Config CAS.

    All injected functions belong to the same locked native invocation.
    No durable snapshot is published before canonical readback. Once one
    exists, a failed receipt is uncertain and must not be retried blindly.
    """
    _allowed_job(kind, job)
    require(not store.pending(), 'pending-restoration')
    before = observe()
    initial = semantics()
    _valid_snapshot(initial)
    require(initial['state'] == ('RUNNING' if running else 'STOPPED') and
            initial['source'] == 'zapret_service' and
            (nonauto_owner is None or (running and initial.get('bound_auto') is None)) and
            (not running or (pristine_identity is None and
             (type(initial.get('bound_auto')) is dict or nonauto_owner is not None))),
            'bound-capture-not-stopped')
    original_context = context()
    _valid_capture_context(original_context)
    if pristine_identity is None:
        require(original_context['common_journal_sha256'] is not None, 'bound-capture-wal-required')
    else:
        require(type(pristine_identity) is str and HEX64.fullmatch(pristine_identity) is not None and
                original_context['common_journal_sha256'] is None and before[1] is None,
                'pristine-capture-context')
    images = render(before[0], owner_xml=before[1])

    def attest():
        return (not store.pending() and observe() == before and
                context() == original_context)

    require(attest(), 'bound-capture-preimage-drift')
    require(publish(images, attest=attest) in ('canonicalized', 'already-canonical'),
            'bound-capture-canonical-publication')
    final = semantics()
    _valid_snapshot(final)
    require({k: v for k, v in initial.items() if k != 'effective_config_hash'} ==
            {k: v for k, v in final.items() if k != 'effective_config_hash'} and
            final['effective_config_hash'] == _hash(images['zapret.conf']) and attest(),
            'bound-capture-semantic-drift')
    snapshot = {**final, **original_context}
    if nonauto_owner is not None:
        snapshot['nonauto_owner'] = nonauto_owner
    if pristine_identity is not None:
        snapshot['pristine_config_sha256'] = pristine_identity
    _valid_snapshot(snapshot)
    raw = _bytes(snapshot)
    with tempfile.TemporaryDirectory(prefix='zapret-lab-capture-') as tmp:
        source = Path(tmp) / 'snapshot.json'
        fd = os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        require(attest(), 'bound-capture-before-durable-drift')
        if pristine_identity is None:
            store.capture(kind, job, source)
        else:
            store._capture(kind, job, source, pristine=True)
    require(store.read_pending(kind, job) == raw and observe() == before and
            context() == original_context and semantics() == final,
            'bound-capture-durable-readback')
    return raw


def native_capture_pristine_stopped(kind: str, job: str) -> bytes | None:
    """Existing Config owner joins the FD9/FD4 child, without P2a creation."""
    from shared_apply_operation import SharedApplyOperation
    _allowed_job(kind, job)
    _native_cold_scope()
    durable = DurableStore()
    store = SharedApplyOperation(owner=0)
    require(store.read() is None and not durable.pending(), 'pristine-capture-owner')
    result = subprocess.run(['/usr/local/bin/php',
        '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php',
        'lab-pristine-stopped-capture', kind, job],
        capture_output=True, check=False, pass_fds=(9,))
    _native_cold_scope()
    require(store.read() is None and not result.stderr, 'pristine-capture-joined-owner')
    if result.returncode == 3:
        require(not result.stdout and not durable.pending(), 'pristine-unselected-mutated')
        return None
    require(result.returncode == 0 and result.stdout and
            durable.read_pending(kind, job) == result.stdout,
            'pristine-capture-joined-receipt')
    return result.stdout


def native_capture_pristine_stopped_locked(kind: str, job: str) -> bytes | None:
    """Select a pristine scope before any mutation; attest under FD9/FD4."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from config_projection_opnsense import (xml_snapshot, cold_saved_config_identity,
                                            NativeProjectionError)
    from neutral_schema3_quiescent_preimage import (PRODUCER_ROOT, EPOCH_ROOT,
        _safe_empty_directory, QuiescentPreimageRefused)
    from neutral_shared_apply_source_gate import _read
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_render import MAX_XML, TARGETS, canonical_rendered_images, publish_canonical_config_locked
    from shared_apply_seal import WORK
    from voice_live_inspect import COMMON_ACTIVE
    from auto_detect_destination_commit import _target, _target_identity

    _allowed_job(kind, job)
    require(sys.platform.startswith('freebsd') and os.geteuid() == 0,
            'pristine-native-required')
    durable = DurableStore()
    store = SharedApplyOperation(owner=0)
    schema_path = Path('/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml')

    def lock():
        _native_cold_scope()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        require(store.read() is None, 'pristine-capture-owner-drift')

    def input_images():
        lock()
        saved = _read(CONFIG_PATH, CONFIG_PATH.parent.lstat().st_uid, MAX_XML)
        schema = _read(schema_path, 0, 65536)
        lock()
        return saved, schema

    lock()
    require(not durable.pending(), 'pending-restoration')
    saved, schema = input_images()
    # Known non-pristine scopes retain their previous same-boot admission.
    # In particular, enabled/legacy runtime or unmatched model metadata does
    # not gain the new proof. A failed selected physical proof is never rc3.
    try:
        general = xml_snapshot(saved)['general']
        _safe_empty_directory(schema_path.parent / 'Migrations', 0)
        identity = cold_saved_config_identity(saved, schema, pristine_zero_version=True)
    except (NativeProjectionError, QuiescentPreimageRefused):
        # Unsupported XML identity is not a new cold authorization. Retain
        # the historical same-boot route, before selecting or writing anything.
        return None
    if general.get('enabled') != '0':
        return None
    for path in (COMMON_ACTIVE, COMMON_ACTIVE.with_name('runtime-v2-backups'),
                 PRODUCER_ROOT, EPOCH_ROOT, WORK):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and
                not info.st_mode & 0o022, 'pristine-capture-root-untrusted')
        if any(path.iterdir()):
            return None

    def list_images():
        result = []
        for name in ('hostlist.txt', 'hostlist-exclude.txt'):
            path = Path(TARGETS[name])
            try:
                path.lstat()
            except FileNotFoundError:
                result.append(None)
                continue
            data, info = _target(path, 0)
            result.append((data, _target_identity(info)))
        return tuple(result)

    def observe():
        before = input_images()
        _safe_empty_directory(schema_path.parent / 'Migrations', 0)
        require(before == (saved, schema), 'pristine-capture-input-drift')
        proof = native_pristine_stopped_evidence_locked()
        require(proof['owner'] == 'absent' and proof['saved_xml_sha256'] == _hash(saved),
                'pristine-capture-proof-drift')
        semantic = dict(proof['semantics'])
        semantic.pop('effective_config_hash')
        lists = list_images()
        require(input_images() == before, 'pristine-capture-input-drift')
        # Only the derived Config hash is permitted to change at CAS.
        return saved, None, schema, proof['kernel'], semantic, lists

    return _capture_canonical_stopped(durable, kind, job, observe=observe,
        semantics=_native_cold_semantics, context=native_capture_context,
        render=canonical_rendered_images, publish=publish_canonical_config_locked,
        pristine_identity=identity)


def _nonauto_stopped_owner(record, saved):
    """Select only genuine committed inert All/List owners, never Auto fallback."""
    from config_projection_opnsense import xml_snapshot, NativeProjectionError
    from shared_apply_operation import committed_manifest, committed_owner
    if (type(record) is not dict or record.get('phase') != 'committed' or
            {'stop_force', 'stop_cleanup', 'found', 'failure'} & record.keys()):
        return None
    pin = committed_manifest(record)
    if pin is not None and pin.get('schema') != 1:
        return None
    owner = committed_owner(record)
    if type(owner) is not dict or owner.get('page') not in ('strategies', 'voice'):
        return None
    try:
        model = xml_snapshot(saved)
    except NativeProjectionError:
        return None  # Unselected historical scope, before any publication.
    if (model['hostlist'].get('mode') not in ('all', 'list') or
            model['general'].get('enabled') not in ('0', '1')):
        return None
    return owner


def _nonauto_running_scope(record, owner, saved):
    """Only enabled historical or exact inert Strategies schema1 owners."""
    from config_projection_opnsense import xml_snapshot
    from shared_apply_operation import committed_manifest
    pin = committed_manifest(record)
    return (xml_snapshot(saved)['general']['enabled'] == '1' and
            (pin is None or (pin.get('schema') == 1 and owner['page'] == 'strategies')))


def _native_nonauto_preflight(record, saved, *, expected='stopped'):
    """Before FD4: reuse exact bound physical admission, never a fallback."""
    from config_projection_opnsense import xml_snapshot
    from shared_apply_operation import (committed_manifest, native_lifecycle_gate,
        native_bound_stopped_gui_gate, native_bound_start_preflight)
    _native_cold_scope()
    owner = _nonauto_stopped_owner(record, saved)
    require(owner is not None, 'nonauto-stopped-owner-required')
    require(expected in ('running', 'stopped', 'either'), 'nonauto-expected-state')
    if committed_manifest(record) is None:
        require(native_lifecycle_gate('strategy-lab-native').get('safe_to_mutate') is True,
                'nonauto-original-gate')
    elif xml_snapshot(saved)['general']['enabled'] == '0':
        require(expected != 'running' and native_bound_stopped_gui_gate() == 1,
                'nonauto-disabled-preflight')
    else:
        observed = native_bound_start_preflight(owner['id'], owner['page'])
        require(observed in ('running', 'stopped') and
                (expected == 'either' or observed == expected) and
                (observed != 'running' or _nonauto_running_scope(record, owner, saved)),
                'nonauto-enabled-preflight')
    return owner


def native_nonauto_stopped(kind: str, job: str, *, complete: bool = False,
                           running=False, probe=False) -> bytes | None:
    """Join original FD9 -> existing-only optional P2a -> native Config FD4."""
    from contextlib import nullcontext
    from shared_apply_operation import SharedApplyOperation, committed_manifest
    from config_projection_opnsense import xml_snapshot
    from neutral_schema3_quiescent_preimage import PRODUCER_ROOT, _observe_idle_producer, _verify_idle_producer
    from auto_detect_post_drop import _original_epoch_queue
    _allowed_job(kind, job)
    _native_cold_scope()
    common = SharedApplyOperation(owner=0)
    record = common.read()
    if type(record) is not dict or record.get('phase') != 'committed':
        return None
    pin = committed_manifest(record)
    if pin is not None and pin.get('schema') != 1:
        return None
    before = _bound_capture_input_images()
    owner = _nonauto_stopped_owner(record, before[0])
    if owner is None:
        return None
    require(not (complete and (running or probe)), 'nonauto-action-scope')
    if running or probe:
        # No unbound fallback: an ON schema1 Strategies owner must pass
        # exact bound physical preflight before FD4 and pin checks under FD4.
        require(_nonauto_running_scope(record, owner, before[0]),
                'nonauto-running-owner-required')
    durable = DurableStore()
    pending = complete or probe
    raw = durable.read_pending(kind, job) if pending else None
    require(durable.pending() == ([(kind, job)] if pending else []) and
            (not pending or raw is not None), 'nonauto-pending-scope')
    if probe:
        require(_object(raw).get('nonauto_owner') == {k: owner[k] for k in ('id', 'page', 'candidate')},
                'nonauto-probe-owner')
    require(_native_nonauto_preflight(record, before[0],
                expected='running' if running else 'stopped') == owner and
            common.read() == record and _bound_capture_input_images() == before,
            'nonauto-preflight-drift')
    idle = _observe_idle_producer(PRODUCER_ROOT, 0)
    queue, receipts = _original_epoch_queue() if idle is not None else (None, None)
    with queue.exclusive(existing_only=True) if queue is not None else nullcontext():
        if queue is not None:
            require(_verify_idle_producer(queue, receipts) == idle, 'nonauto-idle-drift')
        require(common.read() == record and _bound_capture_input_images() == before,
                'nonauto-before-config-lock')
        fd = queue.locked_fd if queue is not None else 0
        result = subprocess.run(['/usr/local/bin/php',
            '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php',
            ('lab-nonauto-stopped-complete' if complete else
             'lab-nonauto-' + ('running' if running else 'stopped') + ('-observe' if probe else '-capture')),
            kind, job, owner['id'], _hash(before[0]), _hash(before[1]), str(fd)],
            capture_output=True, check=False, pass_fds=(9, fd) if fd else (9,))
        _native_cold_scope()
        require(result.returncode == 0 and not result.stderr and common.read() == record and
                _bound_capture_input_images() == before, 'nonauto-joined-outcome')
        if complete:
            initial, after = durable._snapshot(kind, job)
            folder = durable._jobdir(kind, job)
            final = _object(durable._file(folder / 'lifecycle-final.json'))
            receipt = _object(durable._file(folder / 'lifecycle-restoration.json'))
            require(result.stdout == b'lab-durable=cold-nonauto-verified\n' and
                    after == raw and not durable.pending() and
                    receipt.get('cold_recovery_boot_id') == kernel_boot_id() and
                    durable._resolved(kind, job, initial, raw, final, receipt), 'nonauto-joined-readback')
        elif probe:
            require(result.stdout and durable.read_pending(kind, job) == raw,
                    'nonauto-probe-readback')
        else:
            require(result.stdout and durable.read_pending(kind, job) == result.stdout,
                    'nonauto-capture-readback')
        return result.stdout


def native_nonauto_stopped_locked(kind: str, job: str, operation: str, config_digest: str,
                                  wal_digest: str, saved_digest: str, borrowed: str, *,
                                  complete: bool = False, running=False, probe=False) -> bytes:
    """Same Stage10/C4-B1 coordinator; native Config digest comes from PHP under FD4."""
    from contextlib import nullcontext
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_minute import inspect_inert_release
    from auto_detect_post_drop import _original_epoch_queue
    from auto_detect_destination_commit import _target, _target_identity
    from neutral_root_stage import verify_original_operation_pins
    from neutral_shared_apply_source_gate import _read
    from neutral_schema3_previous_physical import _full_prior_tree
    from neutral_schema3_quiescent_preimage import (PRODUCER_ROOT, CHILD_PID, MONITOR_PID,
        DAEMON_PID, _safe_empty_directory, _verify_idle_producer, _zero_processes,
        _empty_kernel, _reject_cold_recovery_residue)
    from shared_apply_operation import SharedApplyOperation, committed_manifest
    from shared_apply_seal import WORK, verify_seal
    from shared_apply_render import MAX_XML, TARGETS, canonical_rendered_images, publish_canonical_config_locked
    from voice_live_inspect import COMMON_ACTIVE, _ipfw_kernel_confirmed_absent, examine_shared
    from config_projection_opnsense import xml_snapshot
    _allowed_job(kind, job)
    require(HEX32.fullmatch(operation) is not None and all(HEX64.fullmatch(v) is not None
            for v in (config_digest, wal_digest, saved_digest)) and borrowed in ('0', '3'),
            'nonauto-lock-input')
    _native_cold_scope()
    assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
    common = SharedApplyOperation(owner=0)
    record = common.read()
    saved, wal = _bound_capture_input_images()
    owner = _nonauto_stopped_owner(record, saved)
    require(owner is not None and owner['id'] == operation and owner['candidate'] == saved_digest and
            _hash(saved) == config_digest and _hash(wal) == wal_digest, 'nonauto-owner-drift')
    require(not (complete and (running or probe)), 'nonauto-action-scope')
    witness = {k: owner[k] for k in ('id', 'page', 'candidate')}
    if running or probe:
        require(_nonauto_running_scope(record, owner, saved),
                'nonauto-running-owner-required')
    work = WORK / operation
    queue, receipts = _original_epoch_queue() if borrowed == '3' else (None, None)
    durable = DurableStore()

    def image(name):
        path = Path(TARGETS[name])
        try:
            path.lstat()
        except FileNotFoundError:
            return None
        data, info = _target(path, 0)
        return data, _target_identity(info)

    def observe():
        _native_cold_scope()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        require(common.read() == record and _bound_capture_input_images() == (saved, wal),
                'nonauto-config-wal-drift')
        if committed_manifest(record) is not None:
            verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        seal = verify_seal(work, owner=0)
        candidate = _read(work / 'candidate.xml', 0, MAX_XML)
        require(_hash(candidate) == seal['sha256']['candidate.xml'], 'nonauto-candidate-drift')
        _reject_cold_recovery_residue(COMMON_ACTIVE)
        require(inspect_inert_release(work / 'release', owner_uid=0) == 'inactive',
                'nonauto-active-learner')
        full = _full_prior_tree(work, COMMON_ACTIVE, 0)
        if running:
            state = examine_shared(record)
            require(type(state) is dict and state.get('source') == 'native-common' and
                    state.get('state') == 'ready' and state.get('config_digest') == owner['candidate'],
                    'nonauto-running-physical-owner')
            kernel = 'native-kernel-running'
        else:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            kernel = _empty_kernel(work / 'release')
        if queue is None:
            _safe_empty_directory(PRODUCER_ROOT, 0)
            idle = None
        else:
            idle = _verify_idle_producer(queue, receipts)
        fw = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
        require((fw.returncode == 0 and not fw.stderr) or
                (kernel == 'native-kernel-absent' and _ipfw_kernel_confirmed_absent()),
                'nonauto-ipfw-evidence')
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        require(common.read() == record and _bound_capture_input_images() == (saved, wal),
                'nonauto-observation-drift')
        return (saved, candidate, kernel, full, seal, idle, (fw.returncode, fw.stdout, fw.stderr),
                image('hostlist.txt'), image('hostlist-exclude.txt'))

    with queue.inherited_exclusive(3) if queue is not None else nullcontext():
        if probe:
            raw = durable.read_pending(kind, job)
            require(raw is not None and _object(raw).get('nonauto_owner') == witness,
                    'nonauto-probe-owner')
            before = observe()
            derived = image('zapret.conf')
            final = _native_cold_semantics()
            _valid_snapshot(final)
            require(derived is not None and derived[0] == canonical_rendered_images(saved, owner_xml=before[1])['zapret.conf'] and
                    final['effective_config_hash'] == _hash(derived[0]) and
                    final['bound_auto'] is None and final['state'] == ('RUNNING' if running else 'STOPPED') and
                    observe() == before and image('zapret.conf') == derived and
                    durable.read_pending(kind, job) == raw, 'nonauto-cold-observation-drift')
            return _bytes({'owner': operation, 'semantics': {**final, **({'nonauto_owner': witness} if running else {})}})
        if not complete:
            return _capture_canonical_stopped(durable, kind, job, observe=observe,
                semantics=_native_cold_semantics, context=native_capture_context,
                render=canonical_rendered_images, publish=publish_canonical_config_locked,
                running=running, nonauto_owner=witness if running else None)
        require(durable.pending() == [(kind, job)], 'nonauto-cold-pending-scope')
        baseline = observe()
        derived = image('zapret.conf')
        require(derived is not None and canonical_rendered_images(saved, owner_xml=baseline[1])['zapret.conf'] == derived[0],
                'nonauto-cold-render-drift')

        def context():
            require(observe() == baseline and image('zapret.conf') == derived, 'nonauto-cold-preimage-drift')
            return native_capture_context()

        def evidence():
            final = _native_cold_semantics()
            require(final['effective_config_hash'] == _hash(derived[0]), 'nonauto-cold-semantics')
            return final

        require(durable.complete_cold_stopped(context, evidence), 'nonauto-cold-not-pending')
        context()
        require(not durable.pending(), 'nonauto-cold-readback')
        return b'lab-durable=cold-nonauto-verified\n'


def native_nonauto_cold_running_evidence(state: str) -> tuple[str, dict]:
    """The same original FD9/optional FD3/FD4 readback, never a new executor."""
    require(state in ('RUNNING', 'STOPPED'), 'nonauto-observation-state')
    store = DurableStore()
    pending = store.pending()
    require(len(pending) == 1, 'nonauto-cold-owner-required')
    raw = native_nonauto_stopped(*pending[0], running=state == 'RUNNING', probe=True)
    require(raw is not None, 'nonauto-cold-owner-required')
    result = _object(raw)
    require(set(result) == {'owner', 'semantics'}, 'nonauto-observation-shape')
    return result['owner'], result['semantics']


def _bound_capture_queue(owner, *, running):
    """Use only the original attested N-source set; STOPPED admits no N files."""
    from auto_detect_post_drop import _original_epoch_queue, _qualified_learning_sources, ROOT as producer_root
    if not running:
        return _original_epoch_queue()
    from auto_detect_owner import attest_learning_running_generation
    proof = attest_learning_running_generation()
    require(proof.operation_id == owner['id'] and proof.generation == owner['id'] and
            proof.owner_candidate_sha256 == owner['candidate'], 'bound-capture-queue-owner')
    generation, names = _qualified_learning_sources(proof.learning, producer_root)
    require(generation == owner['id'], 'bound-capture-queue-generation')
    return _original_epoch_queue(names)


def native_capture_bound_stopped(kind: str, job: str, *, running=False) -> bytes | None:
    """Outer original FD9 -> P2a -> existing PHP Config worker, joined."""
    from shared_apply_operation import SharedApplyOperation, native_bound_start_preflight
    _allowed_job(kind, job)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if record is None:
        return None if running else native_capture_pristine_stopped(kind, job)
    owner = _bound_stopped_capture_owner(record)
    if owner is None:
        return native_nonauto_stopped(kind, job, running=running)
    _native_cold_scope()
    durable = DurableStore()
    require(not durable.pending(), 'pending-restoration')
    before = _bound_capture_input_images()
    require(native_bound_start_preflight(owner['id'], owner['page']) == ('running' if running else 'stopped') and
            store.read() == record and _bound_capture_input_images() == before,
            'bound-capture-original-preflight')
    queue, _ = _bound_capture_queue(owner, running=running)
    with queue.exclusive(existing_only=True):
        require(store.read() == record and _bound_capture_input_images() == before,
                'bound-capture-before-config-lock')
        # Never kill a joined native mutation child or drop FD3 while it
        # might still publish. Existing PHP join bounds receipt acceptance.
        result = subprocess.run(['/usr/local/bin/php',
            '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php',
            'lab-bound-running-capture' if running else 'lab-bound-stopped-capture', kind, job, owner['id'],
            _hash(before[0]), _hash(before[1]), str(queue.locked_fd)],
            capture_output=True, check=False, pass_fds=(9, queue.locked_fd))
        require(result.returncode == 0 and not result.stderr and
                durable.read_pending(kind, job) == result.stdout and
                store.read() == record and _bound_capture_input_images() == before,
                'bound-capture-joined-receipt')
        _native_cold_scope()
        return result.stdout


def native_capture_bound_stopped_locked(kind: str, job: str, operation: str,
                                        config_digest: str, wal_digest: str, *, running=False) -> bytes:
    """Actual Stage10 native capture under the borrowed original FD9/3/4."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from auto_detect_learning_gc import qualified_completed_learning
    from auto_detect_owner import attest_learning_stopped_generation, attest_learning_running_generation
    from shared_apply_operation import SharedApplyOperation
    from shared_apply_seal import WORK, verify_seal
    from neutral_root_stage import verify_original_operation_pins
    from neutral_shared_apply_source_gate import _read
    from neutral_schema3_previous_physical import _full_prior_tree
    from neutral_schema3_quiescent_preimage import (_zero_processes, _empty_kernel,
        _verify_idle_producer, CHILD_PID, MONITOR_PID, DAEMON_PID)
    from voice_live_inspect import COMMON_ACTIVE, _ipfw_kernel_confirmed_absent, examine_shared
    from shared_apply_render import MAX_XML, TARGETS, canonical_rendered_images, publish_canonical_config_locked
    from auto_detect_destination_commit import _target, _target_identity
    _allowed_job(kind, job)
    require(HEX32.fullmatch(operation) is not None and
            all(HEX64.fullmatch(v) is not None for v in (config_digest, wal_digest)),
            'bound-capture-lock-input')
    _native_cold_scope()
    assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
    store = SharedApplyOperation(owner=0)
    record = store.read()
    owner = _bound_stopped_capture_owner(record)
    require(type(owner) is dict and owner['id'] == operation, 'bound-capture-owner-drift')
    work = WORK / operation
    queue, receipts = _bound_capture_queue(owner, running=running)

    def list_images():
        result = []
        for name in ('hostlist.txt', 'hostlist-exclude.txt'):
            path = Path(TARGETS[name])
            try:
                path.lstat()
            except FileNotFoundError:
                result.append(None)
                continue
            data, info = _target(path, 0)
            result.append((data, _target_identity(info)))
        return tuple(result)

    def observe():
        _native_cold_scope()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        saved, wal = _bound_capture_input_images()
        require(store.read() == record and _hash(saved) == config_digest and
                _hash(wal) == wal_digest, 'bound-capture-config-wal-drift')
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        candidate = _read(work / 'candidate.xml', 0, MAX_XML)
        require(_hash(candidate) == verify_seal(work, owner=0)['sha256']['candidate.xml'],
                'bound-capture-candidate-drift')
        full = _full_prior_tree(work, COMMON_ACTIVE, 0)
        if running:
            # Native running owner is attested without taking another FD4.
            # Live Auto producer bytes may grow; no source is read for ACK,
            # retired, or rewritten in this capture.
            proof = attest_learning_running_generation()
            state = examine_shared(record)
            require(proof.operation_id == operation and proof.owner_candidate_sha256 == owner['candidate'] and
                    state.get('source') == 'native-common' and state.get('state') == 'ready' and
                    state.get('config_digest') == owner['candidate'], 'bound-capture-running-owner')
            kernel, retired, idle = 'native-kernel-running', None, None
        else:
            _zero_processes((CHILD_PID, MONITOR_PID, DAEMON_PID))
            kernel = _empty_kernel(work / 'release')
            proof = attest_learning_stopped_generation()
            retired = qualified_completed_learning(receipts, queue, operation,
                                                  expected_candidate=owner['candidate'])
            idle = _verify_idle_producer(queue, receipts)
        fw = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
        require((fw.returncode == 0 and not fw.stderr) or
                (kernel == 'native-kernel-absent' and _ipfw_kernel_confirmed_absent()),
                'bound-capture-ipfw-evidence')
        _native_cold_scope()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)
        return (saved, candidate, kernel, full, proof, retired, idle,
                (fw.returncode, fw.stdout, fw.stderr), list_images())

    with queue.inherited_exclusive(3):
        return _capture_canonical_stopped(DurableStore(), kind, job, observe=observe,
            semantics=_native_cold_semantics, context=native_capture_context,
            render=canonical_rendered_images, publish=publish_canonical_config_locked, running=running)


def _cold_direct_successor(initial: dict, final: dict) -> bool:
    x, y = initial.get('bound_auto'), final.get('bound_auto')
    return (initial.get('state') == final.get('state') == 'RUNNING' and
            type(x) is dict and type(y) is dict and
            y.get('owner_id') != x.get('owner_id') and
            y.get('previous_id') == x.get('owner_id') and
            _same_semantics(initial, final))


def _valid_snapshot(s: dict) -> None:
    require(s.get('schema') == 1 and s.get('source') in ('zapret_service', 'legacy-status')
            and s.get('state') in ('RUNNING', 'STOPPED'), 'snapshot-state')
    if {'kernel_boot_id', 'common_journal_sha256'} & s.keys():
        require(s['source'] == 'zapret_service', 'native-boot-context-required')
        _valid_capture_context(s)
    if 'pristine_config_sha256' in s:
        _valid_capture_context(s)
        require(s['source'] == 'zapret_service' and s['state'] == 'STOPPED' and
                s['common_journal_sha256'] is None and s.get('bound_auto') is None and
                s.get('runtime_args_hash') == 'missing' and
                type(s['pristine_config_sha256']) is str and
                HEX64.fullmatch(s['pristine_config_sha256']) is not None,
                'snapshot-pristine-proof')
    if s['source'] == 'legacy-status':
        require(s.get('child_running') is None and s.get('supervisor_running') is None,
                'legacy-source')
        return
    running = s['state'] == 'RUNNING'
    require(s.get('child_running') is running and s.get('supervisor_running') is running,
            'snapshot-process')
    require(type(s.get('effective_config_hash')) is str and
            s['effective_config_hash'] not in ('', 'missing', 'unavailable') and
            type(s.get('runtime_args_hash')) is str and
            type(s.get('normal_firewall_hash')) is str, 'snapshot-digest')
    require(s['normal_firewall_hash'] != 'missing' if running else
            s['normal_firewall_hash'] == 'empty', 'snapshot-firewall')
    require(s['runtime_args_hash'] != 'missing' if running else True, 'snapshot-args')
    witness = s.get('bound_auto')
    if 'nonauto_owner' in s:
        owner = s['nonauto_owner']
        require(running and witness is None and type(owner) is dict and
                set(owner) == {'id', 'page', 'candidate'} and
                type(owner['id']) is str and HEX32.fullmatch(owner['id']) is not None and
                owner['page'] in ('strategies', 'voice') and
                type(owner['candidate']) is str and HEX64.fullmatch(owner['candidate']) is not None,
                'snapshot-nonauto-owner')
    if witness is not None:
        require(running, 'stopped-with-live-witness')
        require(type(witness) is dict and witness.get('schema') == 1 and
                isinstance(witness.get('owner_id'), str) and
                HEX32.fullmatch(witness['owner_id']) is not None and
                (witness.get('previous_id') is None or
                 (type(witness['previous_id']) is str and HEX32.fullmatch(witness['previous_id']))) and
                all(type(witness.get(k)) is str and HEX64.fullmatch(witness[k])
                    for k in ('candidate_sha256', 'canonical_args_sha256',
                              'original_args_sha256', 'learning_roles_sha256')) and
                type(witness.get('learning_count')) is int and
                1 <= witness['learning_count'] <= 64, 'snapshot-auto')


def _same_semantics(initial: dict, final: dict) -> bool:
    if initial['state'] != final.get('state') or initial['source'] != final.get('source'):
        return False
    if initial['source'] == 'legacy-status':
        return True  # Only the existing legacy status path can authorize this.
    if not (initial['effective_config_hash'] == final.get('effective_config_hash') and
            initial['normal_firewall_hash'] == final.get('normal_firewall_hash')):
        return False
    x, y = initial.get('bound_auto'), final.get('bound_auto')
    if x is None and y is None:
        return initial['runtime_args_hash'] == final.get('runtime_args_hash')
    if type(x) is not dict or type(y) is not dict:
        return False
    if x.get('owner_id') == y.get('owner_id'):
        return x == y and initial['runtime_args_hash'] == final.get('runtime_args_hash')
    return (initial['state'] == 'RUNNING' and type(x) is dict and type(y) is dict and
            x.get('schema') == y.get('schema') == 1 and
            x.get('owner_id') != y.get('owner_id') and
            y.get('previous_id') == x.get('owner_id') and
            all(x.get(k) == y.get(k) for k in
                ('candidate_sha256', 'canonical_args_sha256',
                 'original_args_sha256', 'learning_roles_sha256', 'learning_count')) and
            type(x.get('learning_count')) is int and x['learning_count'] > 0)


def persistent_fs(mount_output: str, root: Path = ROOT) -> bool:
    """Qualify the mount of the selected root, including nested tmpfs mounts."""
    matches = []
    for row in mount_output.splitlines():
        parts = row.split()
        if len(parts) < 3 or not parts[1].startswith('/'):
            continue
        mountpoint = parts[1].rstrip('/') or '/'
        if str(root) == mountpoint or str(root).startswith(mountpoint.rstrip('/') + '/'):
            if len(parts) < 4:
                return False
            options = parts[3].split(',')
            matches.append((len(mountpoint), parts[2], 'rw' in options and 'ro' not in options))
        elif mountpoint.startswith(str(root).rstrip('/') + '/'):
            # A separate nested mount can invalidate the evidence boundary.
            return False
    return bool(matches) and max(matches)[1] in ('ufs', 'zfs') and max(matches)[2]


def native_complete_pristine_stopped(kind: str, job: str) -> None:
    """Join the original Config owner; no P2a or Common owner is created."""
    _allowed_job(kind, job)
    _native_cold_scope()
    store = DurableStore()
    raw = store.read_pending(kind, job)
    require(raw is not None and 'pristine_config_sha256' in _object(raw),
            'cold-pristine-owner-required')
    result = subprocess.run(['/usr/local/bin/php',
        '/usr/local/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php',
        'lab-pristine-stopped-complete', kind, job],
        capture_output=True, check=False, pass_fds=(9,))
    _native_cold_scope()
    require(result.returncode == 0 and not result.stderr and
            result.stdout == b'lab-durable=cold-pristine-verified\n' and
            not store.pending(), 'cold-pristine-joined-receipt')
    initial, after = store._snapshot(kind, job)
    folder = store._jobdir(kind, job)
    final = _object(store._file(folder / 'lifecycle-final.json'))
    receipt = _object(store._file(folder / 'lifecycle-restoration.json'))
    require(after == raw and receipt.get('cold_recovery_boot_id') == kernel_boot_id() and
            receipt.get('cold_pristine_config_sha256') == initial['pristine_config_sha256'] and
            store._resolved(kind, job, initial, raw, final, receipt), 'cold-pristine-joined-readback')


def native_complete_pristine_stopped_locked(kind: str, job: str) -> None:
    """Cold receipt only, while the original FD9 and Config FD4 are held."""
    from auto_detect_original_lock_handoff import CONFIG_PATH, assert_inherited_config_fd
    from config_projection_opnsense import cold_saved_config_identity
    from neutral_schema3_quiescent_preimage import _safe_empty_directory
    from neutral_shared_apply_source_gate import _read
    from shared_apply_render import MAX_XML, TARGETS, canonical_rendered_images
    from auto_detect_destination_commit import _target, _target_identity

    _allowed_job(kind, job)
    require(sys.platform.startswith('freebsd') and os.geteuid() == 0,
            'pristine-native-required')
    store = DurableStore()
    schema_path = Path('/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml')

    def lock():
        _native_cold_scope()
        assert_inherited_config_fd(4, CONFIG_PATH, owner_uid=None)

    def inputs():
        lock()
        _safe_empty_directory(schema_path.parent / 'Migrations', 0)
        saved = _read(CONFIG_PATH, CONFIG_PATH.parent.lstat().st_uid, MAX_XML)
        schema = _read(schema_path, 0, 65536)
        data, info = _target(Path(TARGETS['zapret.conf']), 0)
        lock()
        return saved, schema, data, _target_identity(info)

    lock()
    require(store.pending() == [(kind, job)], 'cold-pristine-owner-required')
    baseline = inputs()

    def evidence():
        require(inputs() == baseline, 'cold-pristine-input-drift')
        saved, schema, derived, _ = baseline
        proof = native_pristine_stopped_evidence_locked()
        identity = cold_saved_config_identity(saved, schema, pristine_zero_version=True)
        require(proof['owner'] == 'absent' and proof['saved_xml_sha256'] == _hash(saved),
                'cold-pristine-proof-drift')
        require(canonical_rendered_images(saved)['zapret.conf'] == derived and
                proof['semantics']['effective_config_hash'] == _hash(derived) and
                inputs() == baseline, 'cold-pristine-render-drift')
        return identity, proof['semantics']

    require(store.complete_cold_stopped(native_capture_context, native_cold_stopped_evidence,
                                        pristine_reader=evidence), 'cold-pristine-not-pending')
    lock()
    require(inputs() == baseline and not store.pending(), 'cold-pristine-readback')


class DurableStore:
    def __init__(self, root: Path = ROOT, uid: int = 0):
        self.root = root
        self.uid = uid

    def _dir(self, path: Path, create: bool = False) -> bool:
        # Never create a missing directory on an inspection-only path.
        if not path.exists() and not path.is_symlink():
            if not create:
                return False
            parent = path.parent
            require(parent != path and self._dir(parent, create=False), 'parent-missing')
            path.mkdir(mode=0o700)
            self._sync(parent)
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == self.uid and
                not (stat.S_IMODE(info.st_mode) & 0o022), 'directory-owner')
        return True

    @staticmethod
    def _sync(path: Path) -> None:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _root(self, create: bool = False) -> bool:
        if self.root == ROOT:
            for parent in (Path('/'), Path('/var'), Path('/var/db')):
                require(self._dir(parent), 'storage-parent')
        else:
            # Injectable only for pure unit tests. Production CLI never takes
            # a storage root parameter or environment override.
            require(self._dir(self.root.parent), 'test-parent')
        if not self._dir(self.root.parent):
            if not create:
                return False
            self.root.parent.mkdir(mode=0o700)
            self._sync(self.root.parent.parent)
            require(self._dir(self.root.parent), 'plugin-parent')
        if create and not self.root.exists() and not self.root.is_symlink():
            self.root.mkdir(mode=0o700)
            self._sync(self.root.parent)
        return self._dir(self.root)

    def _file(self, path: Path) -> bytes:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as error:
            raise DurableError('file-unreadable') from error
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == self.uid and
                    info.st_nlink == 1 and 0 < info.st_size <= MAX_SIZE and
                    not (stat.S_IMODE(info.st_mode) & 0o022), 'file-owner')
            data = stream.read(MAX_SIZE + 1)
            require(len(data) == info.st_size, 'file-race')
            return data

    def _write(self, path: Path, data: bytes) -> None:
        require(len(data) <= MAX_SIZE, 'write-size')
        require(not path.exists() and not path.is_symlink(), 'immutable-record')
        fd, name = tempfile.mkstemp(prefix='.lab-durable-', dir=path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'wb') as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            require(not path.exists() and not path.is_symlink(), 'immutable-record')
            os.replace(name, path)
            self._sync(path.parent)
            require(self._file(path) == data, 'write-readback')
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
            if os.path.exists(name):
                os.unlink(name)

    def _jobdir(self, kind: str, job: str, create: bool = False) -> Path:
        _allowed_job(kind, job)
        require(self._root(create=create), 'storage-missing')
        namespace = self.root / kind
        if not self._dir(namespace):
            require(create, 'namespace-missing')
            namespace.mkdir(mode=0o700)
            self._sync(self.root)
            require(self._dir(namespace), 'namespace-owner')
        path = namespace / job
        if not self._dir(path):
            require(create, 'job-missing')
            path.mkdir(mode=0o700)
            self._sync(namespace)
            require(self._dir(path), 'job-owner')
        return path

    def _snapshot(self, kind: str, job: str) -> tuple[dict, bytes]:
        path = self._jobdir(kind, job) / 'lifecycle-snapshot.json'
        doc = _object(self._file(path))
        require(doc.get('lab_job_id') == job and doc.get('lab_kind') == kind and
                type(doc.get('lab_origin_sha256')) is str, 'snapshot-identity')
        digest = doc.pop('lab_origin_sha256')
        doc.pop('lab_kind')
        doc.pop('lab_job_id')
        _valid_snapshot(doc)
        require(_hash(_bytes(doc)) == digest, 'snapshot-integrity')
        return doc, _bytes(doc)

    def pending(self) -> list[tuple[str, str]]:
        if not self._root():
            return []
        outstanding = []
        for kind in KINDS:
            folder = self.root / kind
            if not self._dir(folder):
                continue
            for path in folder.iterdir():
                require(path.name.startswith('job.') and NAME.fullmatch(path.name) is not None,
                        'namespace-foreign-entry')
                require(self._dir(path), 'job-owner')
                snapshot_path = path / 'lifecycle-snapshot.json'
                if not snapshot_path.exists() and not snapshot_path.is_symlink():
                    # An interrupted *pre-publication* write could never
                    # authorize ordinary Stop. Refuse any unexplained file.
                    for item in path.iterdir():
                        require(item.name.startswith('.lab-durable-') and
                                item.is_file() and not item.is_symlink() and
                                item.stat().st_uid == self.uid and
                                item.stat().st_nlink == 1,
                                'orphan-evidence')
                    continue
                initial, raw = self._snapshot(kind, path.name)
                intents = self._check_intents(kind, path.name, initial, raw, path)
                receipt_path = path / 'lifecycle-restoration.json'
                final_path = path / 'lifecycle-final.json'
                if receipt_path.exists() or receipt_path.is_symlink():
                    require(final_path.exists() and not final_path.is_symlink(), 'final-missing')
                    receipt = _object(self._file(receipt_path))
                    final = _object(self._file(final_path))
                    _valid_snapshot(final)
                    if 'cold_recovery_boot_id' in receipt and initial['state'] == 'RUNNING':
                        require(intents == {'stop', 'start'}, 'cold-running-intents')
                    require(self._resolved(kind, path.name, initial, raw, final, receipt),
                            'invalid-restoration-receipt')
                else:
                    outstanding.append((kind, path.name))
        require(len(outstanding) <= 1, 'multiple-unresolved')
        return outstanding

    def _retention_files(self, path: Path) -> list[Path]:
        """Only fixed, owned lifecycle evidence; never recursive deletion."""
        require(self._dir(path), 'retention-directory')
        allowed = {'lifecycle-snapshot.json', 'lifecycle-final.json',
                   'lifecycle-restoration.json'} | {
                   'lifecycle-' + action + '-intent.json' for action in INTENTS}
        files = sorted(path.iterdir())
        require(all(item.name in allowed for item in files), 'retention-foreign-entry')
        for item in files:
            self._file(item)
        return files

    def _finish_retired_group(self, kind: str, folder: Path) -> None:
        _allowed_job(kind, folder.name)
        original = self.root / kind / folder.name
        require(not original.exists() and not original.is_symlink(),
                'retention-original-still-present')
        files = self._retention_files(folder)
        # Re-establish the detached namespace boundary even after a crash
        # between rename and fsync. No authoritative group is deleted in place.
        self._sync(folder.parent)
        self._sync(self.root / kind)
        for item in files:
            item.unlink()
        self._sync(folder)
        folder.rmdir()
        self._sync(folder.parent)

    def prune_resolved(self, incoming_kind: str, limit: int = 20) -> None:
        """Before a new native capture, under its original FD9.

        Retain up to limit resolved groups per kind, reserving a slot for
        the incoming job. A detached group has no recovery authority.
        No volatile pointer, timestamp, or status can authorize deletion.
        """
        require(incoming_kind in KINDS and type(limit) is int and
                1 <= limit <= 1000, 'retention-limit')
        require(not self.pending(), 'retention-pending')
        if not self._root():
            return
        staging = self.root / '.retention'
        if self._dir(staging):
            require(all(p.name in KINDS for p in staging.iterdir()),
                    'retention-foreign-namespace')
            for kind in KINDS:
                retired = staging / kind
                if self._dir(retired):
                    for folder in sorted(retired.iterdir()):
                        self._finish_retired_group(kind, folder)

        for kind in KINDS:
            namespace = self.root / kind
            if not self._dir(namespace):
                continue
            eligible = []
            for folder in namespace.iterdir():
                receipt = folder / 'lifecycle-restoration.json'
                if not receipt.exists():
                    continue  # Pre-publication orphan: never a resolved group.
                # pending() already verified every receipt, including cold
                # semantics and intents. Re-check the exact group before move.
                initial, raw = self._snapshot(kind, folder.name)
                intents = self._check_intents(kind, folder.name, initial, raw, folder)
                final = _object(self._file(folder / 'lifecycle-final.json'))
                _valid_snapshot(final)
                proof = _object(self._file(receipt))
                require(self._resolved(kind, folder.name, initial, raw, final, proof) and
                        ('cold_recovery_boot_id' not in proof or initial['state'] != 'RUNNING' or
                         intents == {'stop', 'start'}), 'retention-unverified')
                # Unexpected extra artifacts are preserved, not interpreted.
                try:
                    self._retention_files(folder)
                except DurableError:
                    continue
                eligible.append((receipt.lstat().st_mtime_ns, folder.name))
            keep = limit - (kind == incoming_kind)
            for _, job in sorted(eligible, reverse=True)[keep:]:
                folder = self._jobdir(kind, job)
                self._retention_files(folder)
                self._dir(staging, create=True)
                retired = staging / kind
                self._dir(retired, create=True)
                target = retired / job
                require(not target.exists() and not target.is_symlink(),
                        'retention-target-exists')
                require(folder.lstat().st_dev == retired.lstat().st_dev,
                        'retention-cross-device')
                os.rename(folder, target)
                self._finish_retired_group(kind, target)
        require(not self.pending(), 'retention-readback')

    def pending_context(self) -> dict:
        """Discover the exact unresolved owner; no volatile job or action authority.

        The CLI requires the original FD9 and persistent mount before entering.
        Intent presence means an action may have been attempted, not that it
        completed. Never interpret this descriptor as permission to replay.
        """
        outstanding = self.pending()
        if not outstanding:
            return {'schema': 1, 'pending': None}
        kind, job = outstanding[0]
        initial, raw = self._snapshot(kind, job)
        require(initial['source'] == 'zapret_service', 'native-evidence-required')
        intents = self._check_intents(kind, job, initial, raw, self._jobdir(kind, job))
        return {'schema': 1, 'pending': {
            'kind': kind, 'job': job, 'initial_state': initial['state'],
            'origin_sha256': _hash(raw), 'intents': [a for a in INTENTS if a in intents]}}

    @staticmethod
    def _resolved(kind: str, job: str, initial: dict, raw: bytes, final: dict, receipt: dict) -> bool:
        pristine = receipt.get('cold_pristine_config_sha256')
        if 'cold_pristine_config_sha256' in receipt and not (
                'cold_recovery_boot_id' in receipt and initial['state'] == 'STOPPED' and
                initial.get('common_journal_sha256') is None and
                type(pristine) is str and pristine == initial.get('pristine_config_sha256')):
            return False
        if 'cold_recovery_boot_id' in receipt:
            boot = receipt['cold_recovery_boot_id']
            if not (initial['source'] == 'zapret_service' and
                    (initial['state'] == 'STOPPED' or _cold_direct_successor(initial, final) or
                     (type(initial.get('nonauto_owner')) is dict and initial.get('nonauto_owner') == final.get('nonauto_owner'))) and
                    initial.get('kernel_boot_id') and
                    (initial.get('common_journal_sha256') or
                     (pristine is not None and pristine == initial.get('pristine_config_sha256'))) and
                    type(boot) is str and HEX32.fullmatch(boot) and
                    boot != '0' * 32 and boot != initial['kernel_boot_id']):
                return False
        return (receipt.get('lab_job_id') == job and receipt.get('lab_kind') == kind and
                receipt.get('lab_origin_sha256') == _hash(raw) and
                receipt.get('lab_final_sha256') == _hash(_bytes(final)) and
                receipt.get('verified') is True and
                receipt.get('strategy_unchanged') is True and
                receipt.get('temporary_runtime_clean') is True and
                receipt.get('source') == initial['source'] and
                receipt.get('initial_state') == initial['state'] and
                receipt.get('final_state') == initial['state'] and
                _same_semantics(initial, final))

    def capture(self, kind: str, job: str, source: Path) -> None:
        self._capture(kind, job, source, pristine=False)

    def _capture(self, kind: str, job: str, source: Path, *, pristine: bool) -> None:
        _allowed_job(kind, job)
        existing = self.pending()
        require(not existing, 'pending-restoration')
        # Job-local file is read-only input; it is not durable recovery authority.
        initial = _object(self._file(source))
        _valid_snapshot(initial)
        require(not {'lab_job_id', 'lab_kind', 'lab_origin_sha256'} & initial.keys() and
                ('pristine_config_sha256' in initial) is pristine,
                'reserved-snapshot-fields')
        raw = _bytes(initial)
        doc = {**initial, 'lab_job_id': job, 'lab_kind': kind,
               'lab_origin_sha256': _hash(raw)}
        jobdir = self._jobdir(kind, job, create=True)
        self._write(jobdir / 'lifecycle-snapshot.json', _bytes(doc))
        require(self.verify(kind, job, source), 'capture-readback')

    def verify(self, kind: str, job: str, source: Path) -> bool:
        initial, raw = self._snapshot(kind, job)
        require(_bytes(_object(self._file(source))) == raw, 'snapshot-drift')
        require((kind, job) in self.pending(), 'not-unresolved')
        return True

    def read_pending(self, kind: str, job: str) -> bytes | None:
        """Only exact durable ownership can supply a recovery snapshot."""
        _allowed_job(kind, job)
        outstanding = self.pending()
        if not outstanding:
            return None
        require(outstanding == [(kind, job)], 'different-pending-owner')
        return self._snapshot(kind, job)[1]

    @staticmethod
    def _intent(kind: str, job: str, action: str, raw: bytes) -> dict:
        return {'schema': 1, 'lab_kind': kind, 'lab_job_id': job,
                'lab_origin_sha256': _hash(raw), 'action': action}

    def _check_intents(self, kind: str, job: str, initial: dict, raw: bytes,
                       path: Path) -> set[str]:
        present = set()
        for action in INTENTS:
            item = path / ('lifecycle-' + action + '-intent.json')
            if item.exists() or item.is_symlink():
                require(initial['state'] == 'RUNNING' and
                        self._file(item) == _bytes(self._intent(kind, job, action, raw)),
                        'invalid-transition-intent')
                present.add(action)
        require('start' not in present or 'stop' in present, 'start-without-stop-intent')
        return present

    def authorize(self, kind: str, job: str, action: str) -> None:
        """Single-use, durable intent before the existing physical action.

        A crash after publishing an intent is deliberately uncertain; it
        never grants an automatic second invocation of that transition.
        """
        require(action in INTENTS, 'invalid-action')
        require(self.read_pending(kind, job) is not None, 'not-unresolved')
        initial, raw = self._snapshot(kind, job)
        require(initial['source'] == 'zapret_service' and initial['state'] == 'RUNNING',
                'transition-not-authorized')
        path = self._jobdir(kind, job)
        present = self._check_intents(kind, job, initial, raw, path)
        require(action not in present, 'transition-already-attempted')
        require(action != 'start' or 'stop' in present, 'start-without-stop-intent')
        require(action != 'stop' or not present, 'stop-after-transition')
        self._write(path / ('lifecycle-' + action + '-intent.json'),
                    _bytes(self._intent(kind, job, action, raw)))
        require(action in self._check_intents(kind, job, initial, raw, path),
                'transition-readback')

    def complete(self, kind: str, job: str, final_path: Path, receipt_path: Path) -> None:
        final = _object(self._file(final_path))
        receipt = _object(self._file(receipt_path))
        require(not {'cold_recovery_boot_id', 'cold_pristine_config_sha256'} & receipt.keys(),
                'reserved-cold-receipt-field')
        self._complete(kind, job, final, receipt)

    def complete_cold_stopped(self, context_reader, evidence_reader, *, pristine_reader=None) -> bool:
        """Finish the exact STOPPED obligation without any transition intent.

        Production CLI supplies only fixed kernel/native observers. The two
        readers are injectable solely for deterministic portable unit tests.
        """
        pending = self.pending()
        if not pending:
            return False
        kind, job = pending[0]
        initial, raw = self._snapshot(kind, job)
        require(initial['source'] == 'zapret_service' and initial['state'] == 'STOPPED',
                'cold-stopped-required')
        _valid_capture_context(initial)
        context = context_reader()
        _valid_capture_context(context)
        require(initial['kernel_boot_id'] != context['kernel_boot_id'], 'same-kernel-boot')
        pristine = initial.get('pristine_config_sha256')
        require(initial['common_journal_sha256'] == context['common_journal_sha256'] and
                (initial['common_journal_sha256'] is not None or
                 (pristine is not None and callable(pristine_reader))), 'cold-journal-drift')
        require(pristine_reader is None if pristine is None else callable(pristine_reader),
                'cold-pristine-reader-scope')
        require(not self._check_intents(kind, job, initial, raw, self._jobdir(kind, job)),
                'cold-stopped-has-intents')
        if pristine is None:
            final = evidence_reader()
        else:
            identity, final = pristine_reader()
            require(identity == pristine, 'cold-pristine-config-drift')
            require(pristine_reader() == (identity, final), 'cold-pristine-evidence-drift')
        _valid_snapshot(final)
        require(_same_semantics(initial, final), 'semantic-drift')
        require(context_reader() == context and self.pending() == pending and
                self._snapshot(kind, job)[1] == raw, 'cold-context-drift')
        receipt = {'verified': True, 'source': 'zapret_service', 'initial_state': 'STOPPED',
                   'final_state': 'STOPPED', 'strategy_unchanged': True,
                   'temporary_runtime_clean': True,
                   'cold_recovery_boot_id': context['kernel_boot_id']}
        if pristine is not None:
            receipt['cold_pristine_config_sha256'] = pristine
        self._complete(kind, job, final, receipt)
        return True

    def cold_boot_route(self, context_reader) -> str:
        """Read-only selection; never itself grants physical action authority."""
        pending = self.pending()
        if not pending:
            return 'none'
        initial, _ = self._snapshot(*pending[0])
        require(initial['source'] == 'zapret_service', 'native-evidence-required')
        if initial['state'] == 'STOPPED':
            return 'stopped'  # The existing STOPPED completion reattests.
        nonauto = 'nonauto_owner' in initial
        found = self._cold_running_context(context_reader, nonauto=nonauto)
        require(found is not None, 'cold-running-owner-required')
        kind, job, initial, raw, context, folder, intents = found
        self._cold_running_recheck(context_reader, kind, job, raw, context, folder, initial, intents)
        if intents == {'stop'}:
            require(initial['common_journal_sha256'] == context['common_journal_sha256'],
                    'cold-journal-drift')
            return 'running-nonauto-start' if nonauto else 'running-start'
        require(intents == {'stop', 'start'}, 'cold-running-intents')
        return 'running-nonauto-receipt' if nonauto else 'running-receipt'  # Observation only; never retry a Start.

    def _cold_running_context(self, context_reader, *, nonauto=False):
        pending = self.pending()
        if not pending:
            return None
        kind, job = pending[0]
        initial, raw = self._snapshot(kind, job)
        require(initial['source'] == 'zapret_service' and initial['state'] == 'RUNNING' and
                (type(initial.get('nonauto_owner')) is dict if nonauto else
                 type(initial.get('bound_auto')) is dict), 'cold-running-bound-required')
        _valid_capture_context(initial)
        context = context_reader()
        _valid_capture_context(context)
        require(initial['kernel_boot_id'] != context['kernel_boot_id'], 'same-kernel-boot')
        require(initial['common_journal_sha256'] is not None and
                context['common_journal_sha256'] is not None, 'cold-common-owner-required')
        folder = self._jobdir(kind, job)
        intents = self._check_intents(kind, job, initial, raw, folder)
        return kind, job, initial, raw, context, folder, intents

    def _cold_running_recheck(self, context_reader, kind, job, raw, context, folder, initial, intents):
        require(context_reader() == context and self.pending() == [(kind, job)] and
                self._snapshot(kind, job)[1] == raw and
                self._check_intents(kind, job, initial, raw, folder) == intents,
                'cold-context-drift')

    def repair_cold_retirement(self, context_reader, preimage_reader,
                               repair, retired_reader) -> bool:
        """C3B: resume or create the original terminal archive, never Start.

        An already durable Stop intent, identical common owner and new boot
        are mandatory. The original archive executor verifies the terminal
        intent, or exact already-ACKed source bytes under P2a; no P1 path.
        """
        found = self._cold_running_context(context_reader)
        if found is None:
            return False
        kind, job, initial, raw, context, folder, intents = found
        require(intents == {'stop'}, 'cold-retirement-intents')
        require(initial['common_journal_sha256'] == context['common_journal_sha256'],
                'cold-journal-drift')
        final_path = folder / 'lifecycle-final.json'
        require(not final_path.exists() and not final_path.is_symlink(), 'cold-final-already-present')
        owner, stopped = preimage_reader()
        _valid_snapshot(stopped)
        require(owner == initial['bound_auto']['owner_id'] and
                stopped['source'] == 'zapret_service' and stopped['state'] == 'STOPPED' and
                stopped['effective_config_hash'] == initial['effective_config_hash'] and
                stopped['runtime_args_hash'] == initial['runtime_args_hash'],
                'cold-running-predecessor-drift')
        self._cold_running_recheck(context_reader, kind, job, raw, context, folder, initial, intents)
        repair()
        require(retired_reader() == (owner, stopped), 'cold-retired-preimage-drift')
        self._cold_running_recheck(context_reader, kind, job, raw, context, folder, initial, intents)
        require(not final_path.exists() and not final_path.is_symlink(), 'cold-final-already-present')
        return True

    def authorize_cold_running(self, context_reader, stopped_reader, *, nonauto=False) -> str | None:
        """C3A: one original Start intent after proven completed Stop.

        Before Stop or after any Start intent there is no action authority.
        Only the original service may consume the returned owner immediately
        under the same FD9. A crash leaves the intent, never a replay token.
        """
        found = self._cold_running_context(context_reader, nonauto=nonauto)
        if found is None:
            return None
        kind, job, initial, raw, context, folder, intents = found
        require(intents == {'stop'}, 'cold-running-start-not-admitted')
        require(initial['common_journal_sha256'] == context['common_journal_sha256'],
                'cold-journal-drift')
        final_path = folder / 'lifecycle-final.json'
        require(not final_path.exists() and not final_path.is_symlink(), 'cold-final-already-present')
        owner, stopped = stopped_reader()
        _valid_snapshot(stopped)
        require(owner == (initial['nonauto_owner']['id'] if nonauto else initial['bound_auto']['owner_id']) and
                stopped['source'] == 'zapret_service' and stopped['state'] == 'STOPPED' and
                stopped['effective_config_hash'] == initial['effective_config_hash'] and
                stopped['runtime_args_hash'] == initial['runtime_args_hash'],
                'cold-running-predecessor-drift')
        self._cold_running_recheck(context_reader, kind, job, raw, context, folder, initial, intents)
        self.authorize(kind, job, 'start')
        return owner

    def complete_cold_running(self, context_reader, running_reader, *, nonauto=False) -> bool:
        """Observe an already live direct successor; never invoke Start here."""
        found = self._cold_running_context(context_reader, nonauto=nonauto)
        if found is None:
            return False
        kind, job, initial, raw, context, folder, intents = found
        require(intents == {'stop', 'start'}, 'cold-running-intents')
        owner, final = running_reader()
        _valid_snapshot(final)
        if nonauto:
            require(initial['nonauto_owner'] == final.get('nonauto_owner') and
                    owner == initial['nonauto_owner']['id'] and
                    initial['common_journal_sha256'] == context['common_journal_sha256'] and
                    _same_semantics(initial, final), 'cold-nonauto-running-owner-drift')
        else:
            require(_cold_direct_successor(initial, final) and
                    final['bound_auto']['owner_id'] == owner and
                    initial['common_journal_sha256'] != context['common_journal_sha256'],
                    'cold-running-successor-drift')
        self._cold_running_recheck(context_reader, kind, job, raw, context, folder, initial, intents)
        receipt = {'verified': True, 'source': 'zapret_service', 'initial_state': 'RUNNING',
                   'final_state': 'RUNNING', 'strategy_unchanged': True,
                   'temporary_runtime_clean': True,
                   'cold_recovery_boot_id': context['kernel_boot_id']}
        self._complete(kind, job, final, receipt)
        return True

    def _complete(self, kind: str, job: str, final: dict, receipt: dict) -> None:
        initial, raw = self._snapshot(kind, job)
        require((kind, job) in self.pending(), 'not-unresolved')
        _valid_snapshot(final)
        require(_same_semantics(initial, final), 'semantic-drift')
        # This is a sealed copy of the existing verified restoration receipt,
        # never a separately owned status decision.
        sealed = {**receipt, 'lab_kind': kind, 'lab_job_id': job,
                  'lab_origin_sha256': _hash(raw),
                  'lab_final_sha256': _hash(_bytes(final))}
        require(self._resolved(kind, job, initial, raw, final, sealed),
                'restoration-unverified')
        root = self._jobdir(kind, job)
        persisted_final = root / 'lifecycle-final.json'
        if persisted_final.exists() or persisted_final.is_symlink():
            require(self._file(persisted_final) == _bytes(final), 'final-drift')
        else:
            self._write(persisted_final, _bytes(final))
        self._write(root / 'lifecycle-restoration.json', _bytes(sealed))
        require(not self.pending(), 'completion-readback')


def _cli(argv: list[str]) -> int:
    # No root/path override or standalone lock: the original parent FD9 is
    # the only authority for all production actions, including read-only ones.
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()
    try:
        output = subprocess.run(['/sbin/mount', '-p'], capture_output=True,
                                text=True, timeout=5, check=False)
        require(output.returncode == 0 and not output.stderr and
                persistent_fs(output.stdout), 'nonpersistent-storage')
        store = DurableStore()
        action = argv[1] if len(argv) >= 2 else ''
        if action == 'pending' and len(argv) == 2:
            pending = store.pending()
            print('lab-durable=' + ('clear' if not pending else 'pending'))
            return 0 if not pending else 69
        if action in ('capture-bound-stopped', 'capture-bound-running') and len(argv) == 4:
            _allowed_job(argv[2], argv[3])
            store.prune_resolved(argv[2])
            raw = native_capture_bound_stopped(argv[2], argv[3], running=action == 'capture-bound-running')
            if raw is None:
                return 3  # Unselected scope, never a failed bound proof.
            sys.stdout.buffer.write(raw)
            return 0
        if action == 'capture-pristine-stopped-locked' and len(argv) == 4:
            raw = native_capture_pristine_stopped_locked(argv[2], argv[3])
            if raw is None:
                return 3
            sys.stdout.buffer.write(raw)
            return 0
        if action in ('capture-bound-stopped-locked', 'capture-bound-running-locked') and len(argv) == 7:
            raw = native_capture_bound_stopped_locked(*argv[2:], running=action == 'capture-bound-running-locked')
            sys.stdout.buffer.write(raw)
            return 0
        if action in ('capture-nonauto-stopped-locked', 'capture-nonauto-running-locked',
                      'observe-nonauto-stopped-locked', 'observe-nonauto-running-locked',
                      'complete-cold-nonauto-locked') and len(argv) == 9:
            raw = native_nonauto_stopped_locked(*argv[2:], complete=action == 'complete-cold-nonauto-locked',
                running=action in ('capture-nonauto-running-locked', 'observe-nonauto-running-locked'),
                probe=action.startswith('observe-'))
            sys.stdout.buffer.write(raw)
            return 0
        if action == 'capture-context' and len(argv) == 2:
            sys.stdout.buffer.write(_bytes(native_capture_context()))
            return 0
        if action in ('repair-cold-retirement', 'repair-cold-acked') and len(argv) == 2:
            if not store.repair_cold_retirement(native_capture_context,
                    lambda: native_cold_bound_evidence('STOPPED', retirement_only=True),
                    lambda: native_cold_terminal_repair(acked_terminal=action == 'repair-cold-acked'),
                    lambda: native_cold_bound_evidence('STOPPED')):
                return 3
            print('lab-durable=cold-retirement-verified')
            return 0
        if action in ('authorize-cold-running', 'authorize-cold-nonauto') and len(argv) == 2:
            nonauto = action == 'authorize-cold-nonauto'
            observer = native_nonauto_cold_running_evidence if nonauto else native_cold_bound_evidence
            owner = store.authorize_cold_running(native_capture_context,
                lambda: observer('STOPPED'), nonauto=nonauto)
            if owner is None:
                return 3
            print(owner)
            return 0
        if action in ('complete-cold-running', 'complete-cold-nonauto-running') and len(argv) == 2:
            nonauto = action == 'complete-cold-nonauto-running'
            observer = native_nonauto_cold_running_evidence if nonauto else native_cold_bound_evidence
            if not store.complete_cold_running(native_capture_context,
                    lambda: observer('RUNNING'), nonauto=nonauto):
                return 3
            print('lab-durable=cold-running-verified')
            return 0
        if action == 'complete-cold-pristine-locked' and len(argv) == 4:
            native_complete_pristine_stopped_locked(argv[2], argv[3])
            print('lab-durable=cold-pristine-verified')
            return 0
        if action == 'complete-cold-stopped' and len(argv) == 2:
            pending = store.pending()
            if pending and 'pristine_config_sha256' in store._snapshot(*pending[0])[0]:
                native_complete_pristine_stopped(*pending[0])
                print('lab-durable=cold-stopped-verified')
                return 0
            if pending and native_nonauto_stopped(*pending[0], complete=True) is not None:
                print('lab-durable=cold-stopped-verified')
                return 0
            if not store.complete_cold_stopped(native_capture_context, native_cold_stopped_evidence):
                return 3
            print('lab-durable=cold-stopped-verified')
            return 0
        if action == 'cold-boot-route' and len(argv) == 2:
            print(store.cold_boot_route(native_capture_context))
            return 0
        if action == 'pending-context' and len(argv) == 2:
            sys.stdout.buffer.write(_bytes(store.pending_context()))
            return 0
        if action == 'read-pending' and len(argv) == 4:
            data = store.read_pending(argv[2], argv[3])
            if data is None:
                return 3
            sys.stdout.buffer.write(data)
            return 0
        if action == 'recover-owner' and len(argv) == 3:
            pending = store.pending()
            require(not pending or pending[0][1] == argv[2], 'different-pending-owner')
            if pending:
                _require_same_boot(store._snapshot(*pending[0])[0])
            return 0
        if action == 'authorize' and len(argv) == 5:
            _require_same_boot(store._snapshot(argv[2], argv[3])[0])
            store.authorize(argv[2], argv[3], argv[4])
        elif action in ('capture', 'verify') and len(argv) == 5:
            kind, job, path = argv[2], argv[3], Path(argv[4])
            if action == 'capture':
                initial = _object(store._file(path))
                require(initial.get('source') == 'zapret_service', 'native-evidence-required')
                require(all(initial.get(key) == value for key, value in
                            native_capture_context().items()), 'capture-context-drift')
                _valid_capture_context(initial)
                store.capture(kind, job, path)
            else:
                store.verify(kind, job, path)
        elif action == 'complete' and len(argv) == 6:
            _require_same_boot(store._snapshot(argv[2], argv[3])[0])
            store.complete(argv[2], argv[3], Path(argv[4]), Path(argv[5]))
        else:
            return 64
        print('lab-durable=' + ('published' if action == 'capture' else action + '-verified'))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        if locals().get('action') in ('capture-bound-running', 'capture-bound-stopped',
                                      'capture-bound-running-locked', 'capture-bound-stopped-locked',
                                      'authorize'):
            # Fixed source-owned refusal, not an extra observer or a
            # change to the original durable transition policy.
            reason = str(error) if isinstance(error, DurableError) else ''
            if reason not in {
                'bound-capture-original-preflight',
                'bound-capture-before-config-lock',
                'bound-capture-joined-receipt',
                'bound-capture-queue-owner',
                'bound-capture-queue-generation',
                'bound-capture-lock-input',
                'bound-capture-owner-drift',
                'bound-capture-config-wal-drift',
                'bound-capture-candidate-drift',
                'bound-capture-running-owner',
                'bound-capture-ipfw-evidence',
                'bound-capture-config-owner',
                'bound-capture-config-raced',
                'bound-capture-not-stopped',
                'bound-capture-wal-required',
                'bound-capture-preimage-drift',
                'bound-capture-canonical-publication',
                'bound-capture-semantic-drift',
                'bound-capture-before-durable-drift',
                'bound-capture-durable-readback',
                'foreign-pending-transaction',
                'cold-lab-residue',
                'cold-semantic-evidence',
                'pending-restoration',
                'kernel-boot-id-unavailable',
                'cold-recovery-required',
                'invalid-action',
                'not-unresolved',
                'transition-not-authorized',
                'invalid-transition-intent',
                'transition-already-attempted',
                'start-without-stop-intent',
                'stop-after-transition',
                'transition-readback',
                'nonpersistent-storage',
            }:
                reason = 'native-error'
            label = 'AUTHORIZE' if action == 'authorize' else 'CAPTURE'
            print('S13_LAB_DURABLE_' + label + '_REFUSED=' + reason, file=sys.stderr)
        if locals().get('action') == 'complete':
            reason = str(error) if isinstance(error, DurableError) else ''
            if not re.fullmatch(r'[a-z][a-z0-9-]{0,80}', reason):
                reason = 'native-error'
            print('S13_LAB_DURABLE_COMPLETE_REFUSED=' + reason, file=sys.stderr)
        print('ERROR: STRATEGY_LAB_DURABLE_UNVERIFIED', file=sys.stderr)
        return 69


if __name__ == '__main__':
    raise SystemExit(_cli(sys.argv))
