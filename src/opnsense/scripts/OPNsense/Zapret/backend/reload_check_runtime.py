#!/usr/bin/env python3
"""Private RL-2 candidate: detached, non-authorizing RUNNING observation.

Reuse original sealed-model, engine, runtime, IPFW and native owner readers.
No CLI, signal, Config writer or lifecycle lock acquisition. Public caller
may project explicit reread or the narrowly qualified ordinary known-list
candidate from two identical observations.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from reload_check_config import _observe_model_pair


@dataclass(frozen=True, repr=False)
class RunningObservation:
    generation: str
    model: object
    engine: dict
    effective: object
    active_tree: str
    process: object
    executable: tuple
    firewall: dict
    epoch: object
    wan: str
    wan_observation: object
    restored: bool
    restored_layout: object
    candidate: object = None
    authorization: str = 'NONE'
    physical_transition_allowed: bool = False


def _observe_bound_engine() -> dict:
    # Same original detached reader and pure version qualification. The
    # existing FD9-only S10 wrapper remains unchanged at its public boundary.
    parent = str(Path(__file__).resolve().parent.parent)
    sys.path.insert(0, parent)
    try:
        from extra_resources_upstream_guard import (
            observe_installed_engine_identity, _qualified_bound_engine_receipt)
        return _qualified_bound_engine_receipt(observe_installed_engine_identity(
            runtime=Path('/usr/local/etc/zapret2'),
            state_dir=Path('/var/db/zapret2-restyle'),
            git='/usr/local/bin/git', owner_uid=0))
    finally:
        sys.path.pop(0)


def _observe_sealed_or_ack_tree(work: Path, active: Path, generation: str, *,
                                owner_uid: int, schema: int, restored: bool) -> str:
    """Observe original seal or authorized Auto ACK without expected-failure diagnostics.

    Original full-tree mismatch deliberately emits a stderr diagnostic. A
    legitimate completed Auto ACK makes that old tree unequal by design.
    Qualify the exact sealed snapshot and real active hash first, and only
    for schema-2 committed (not restored) use the already-qualified original
    P2a/FD4 read-only preview. Arbitrary drift still fails closed.
    """
    from neutral_schema3_previous_physical import _full_prior_tree
    if schema != 2 or restored:
        return _full_prior_tree(work, active, owner_uid)
    from shared_apply_seal import verify_seal, _release_hash
    seal = verify_seal(work, owner=owner_uid)
    if (type(seal) is not dict or seal.get('schema') != 1 or
            type(seal.get('sha256')) is not dict or
            type(seal['sha256'].get('release')) is not str):
        raise ValueError('RELOAD_OBSERVATION_SEAL_UNVERIFIED')
    actual = _release_hash(active, owner_uid)
    if actual == seal['sha256']['release']:
        return _full_prior_tree(work, active, owner_uid)
    from auto_detect_original_lock_handoff import preview_native_running_learning_tree
    projected = preview_native_running_learning_tree(generation, detached=True)
    if (projected != actual or verify_seal(work, owner=owner_uid) != seal or
            _release_hash(active, owner_uid) != actual):
        raise ValueError('RELOAD_OBSERVATION_ACK_TREE_UNVERIFIED')
    return projected


def observe_native_running_pair() -> tuple[RunningObservation, RunningObservation]:
    """Observe exactly one terminal sealed RUNNING generation twice.

    This is detached observation only. The actual Reload must reacquire
    original FD9 and execute the full existing native owner gate afresh.
    Never use a previous observation as a signal or restart permit.
    """
    import pwd
    from auto_detect_minute import inspect_inert_release
    from auto_detect_owner import _attest_core, LearningGenerationProof
    from config_projection_opnsense import CONFIG
    from neutral_root_stage import verify_original_operation_pins
    from neutral_schema3_previous_physical import (
        _running_native, _running_executable_identity)
    from neutral_schema3_quiescent_preimage import (
        _observe_idle_producer, PRODUCER_ROOT)
    from reload_check_wan import observe_sealed_wan
    from neutral_shared_apply_source_gate import _read, _read_pinned_effective
    from shared_apply_operation import (
        DEFAULT_ROOT, SharedApplyOperation, committed_owner, committed_manifest,
        restored_inert_owner, _observe_restored_inert_layout)
    from reload_check_admission import observe_clear_obligations
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import shared_release_manifest
    from voice_live_inspect import (
        COMMON_ACTIVE, CHILD_EXEC, CHILD_PID, MONITOR_PID, examine_shared)

    if not sys.platform.startswith('freebsd') or os.geteuid() != 0:
        raise ValueError('RELOAD_OBSERVATION_NATIVE_REQUIRED')
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get('phase') not in ('committed','restored') or
            {'found','failure','stop_force','stop_cleanup'} & record.keys()):
        raise ValueError('RELOAD_OBSERVATION_OWNER_UNVERIFIED')
    restored = record['phase'] == 'restored'
    if restored and not restored_inert_owner(record):
        raise ValueError('RELOAD_OBSERVATION_RESTORED_SCOPE_UNVERIFIED')
    detail, pin = committed_owner(record), committed_manifest(record)
    if (type(detail) is not dict or type(pin) is not dict or
            type(detail.get('id')) is not str or
            re.fullmatch(r'[0-9a-f]{32}', detail['id']) is None or
            type(pin.get('schema')) is not int or pin['schema'] not in (1,2)):
        raise ValueError('RELOAD_OBSERVATION_PIN_UNVERIFIED')
    generation = detail['id']
    work, release = WORK / generation, WORK / generation / 'release'
    uid = pwd.getpwnam('wwwonly').pw_uid
    if type(uid) is not int or uid <= 0:
        raise ValueError('RELOAD_OBSERVATION_CONFIG_OWNER')

    def observe_tree():
        return _observe_sealed_or_ack_tree(
            work, COMMON_ACTIVE, generation,
            owner_uid=0, schema=pin['schema'], restored=restored)

    def observe():
        observe_clear_obligations()
        if store.read() != record:
            raise ValueError('RELOAD_OBSERVATION_JOURNAL_CHANGED')
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        restored_layout = _observe_restored_inert_layout(record) if restored else None
        model = _observe_model_pair(CONFIG, work / 'candidate.xml', uid)
        if model.enabled is not True or (not model.matches and (pin['schema'] != 1 or restored)):
            raise ValueError('RELOAD_OBSERVATION_CONFIG_CHANGED')
        engine = _observe_bound_engine()
        effective, enabled = _read_pinned_effective(
            detail=detail, binding=pin, parent=WORK,
            sources=Path(__file__).resolve().parent, owner_uid=0,
            engine_version=engine['engine_version'])
        if enabled is not True or effective.external_ref_count != 0:
            raise ValueError('RELOAD_OBSERVATION_EFFECTIVE_UNVERIFIED')
        tree = observe_tree()
        manifest = shared_release_manifest(release)
        if (manifest['rule_base'],manifest['rule_max']) != (19000,19099):
            raise ValueError('RELOAD_OBSERVATION_IPFW_RANGE')
        status = examine_shared(record)
        # Do not compare moving packet counters or present them as readiness.
        if (type(status) is not dict or status.get('state') != 'ready' or
                status.get('source') != 'native-common' or
                status.get('config_digest') != detail['candidate']):
            raise ValueError('RELOAD_OBSERVATION_RUNTIME_UNVERIFIED')
        running = _running_native(release, owner_uid=0, child_pidfile=CHILD_PID,
                                  monitor_pidfile=MONITOR_PID)
        executable = _running_executable_identity(
            running.pid, engine['engine_sha256'], executable=Path(CHILD_EXEC),
            runner=subprocess.run)
        capture = json.loads(_read(release / 'voice-plan.json', 0, 1048576))['capture']
        logical, device = capture['logical_wan'], capture['wan']
        if (type(logical) is not str or re.fullmatch(r'[A-Za-z][A-Za-z0-9_.:-]{0,31}',logical) is None):
            raise ValueError('RELOAD_OBSERVATION_WAN_UNVERIFIED')
        wan_observation = observe_sealed_wan(CONFIG, uid, model.saved_sha256,
                                              logical=logical, device=device)
        if pin['schema'] == 2:
            # Original read-only core, only its ordinary terminal scope;
            # never expose this observation as a P2 worker or ACK permit.
            epoch = _attest_core(journal=DEFAULT_ROOT, work_root=WORK,
                active=COMMON_ACTIVE, child_pidfile=CHILD_PID,
                monitor_pidfile=MONITOR_PID, runner=subprocess.run,
                owner_uid=0, learning_schema3=True)
            if (type(epoch) is not LearningGenerationProof or
                    (epoch.operation_id,epoch.generation,epoch.owner_candidate_sha256) !=
                    (generation,generation,detail['candidate']) or
                    (epoch.owner.pid,epoch.owner.started) != (running.pid,running.started)):
                raise ValueError('RELOAD_OBSERVATION_EPOCH_CHANGED')
        else:
            if inspect_inert_release(release, owner_uid=0) != 'inactive':
                raise ValueError('RELOAD_OBSERVATION_UNEXPECTED_AUTO')
            # Existing-only P2 lock; the original function cannot create a
            # producer/lock in this mode. It is not FD9 or a second owner.
            epoch = _observe_idle_producer(PRODUCER_ROOT, 0)
        candidate = None
        if not model.matches:
            from reload_check_config import _observe_known_candidate
            candidate = _observe_known_candidate(CONFIG, work / 'candidate.xml', uid,
                model, effective, Path(__file__).resolve().parent)
        verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
        if (store.read() != record or _observe_model_pair(CONFIG, work / 'candidate.xml', uid) != model or
                observe_tree() != tree):
            raise ValueError('RELOAD_OBSERVATION_JOURNAL_CHANGED')
        observe_clear_obligations()
        return RunningObservation(generation,model,engine,effective,tree,
            running,executable,manifest,epoch,device,wan_observation,restored,restored_layout,
            candidate=candidate)

    first = observe()
    second = observe()
    if second != first:
        raise ValueError('RELOAD_OBSERVATION_CHANGED')
    return first, second


def observe_native_running() -> RunningObservation:
    """Compatibility private observation; the public check consumes both reads."""
    return observe_native_running_pair()[0]
