"""RL4 candidate: pure managed batch WAL transitions; not an actuator.

Used by original shared_apply_operation.py. Existing
single-row validator is supplied unchanged; callers must retain native FD9,
Config and P2 attestation and original _persist_managed_checkpoint.
"""
from __future__ import annotations

import json
import re

BASE = {'name', 'before_sha256', 'after_sha256', 'before_identity'}
REF = re.compile(r'(?:hostlist|ipset)-[a-z][a-z0-9-]{0,63}\.txt\Z')
DIGEST = re.compile(r'[a-f0-9]{64}\Z')


class BatchRefused(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise BatchRefused(code)


def validate_batch(batch, phase, validate_row):
    """Use legacy row validation; strict ordered forward/reverse stages."""
    require(type(batch) is dict and set(batch) == {'rows', 'running_sha256', 'rollback'}, 'BATCH_SHAPE')
    rows = batch['rows']
    require(type(rows) is list and 2 <= len(rows) <= 5 and
            type(batch['running_sha256']) is str and DIGEST.fullmatch(batch['running_sha256']) is not None and
            type(batch['rollback']) is bool and phase in ('managed-writing', 'managed-config-saving'), 'BATCH_SCOPE')
    require(all(type(row) is dict and type(row.get('name')) is str and REF.fullmatch(row['name']) is not None for row in rows), 'BATCH_NAMES')
    names = [row['name'] for row in rows]
    require(names == sorted(set(names)), 'BATCH_ORDER')
    forward = []
    before_ids, temps = [], []
    for row in rows:
        legacy = {key: value for key, value in row.items() if key != 'restored'}
        validate_row(legacy)
        require("running_sha256" not in legacy, 'BATCH_MEMBER_OWNER')
        def bounded(value):
            if type(value) is int:
                require(0 <= value < 1 << 64, 'BATCH_IDENTITY_RANGE')
            elif type(value) is list:
                for item in value:
                    bounded(item)
            elif type(value) is dict:
                for item in value.values():
                    bounded(item)
        bounded(legacy)
        before_ids.append(tuple(row['before_identity'][:2]))
        temps.extend(row[key]['temp'] for key in ('ready', 'restore') if key in row)
        require('restore' not in row or batch['rollback'], 'BATCH_RESTORE_SCOPE')
        require('restored' not in row or (batch['rollback'] and row['restored'] is True), 'BATCH_RESTORED_SCOPE')
        if 'restored' in row and 'ready' in row:
            # A ready-only row can be restored without any replacement.
            # Installed rows require a durable restore inode pin.
            require('installed' not in row or 'restore' in row, 'BATCH_RESTORED_PIN')
        forward.append(4 if 'installed' in row else 3 if 'barrier' in row else 2 if 'ready' in row else 1)
    require(len(before_ids) == len(set(before_ids)) and len(temps) == len(set(temps)), 'BATCH_ALIAS')
    # Installed prefix, at most one partially staged member, untouched suffix.
    require(forward == sorted(forward, reverse=True) and sum(x in (2, 3) for x in forward) <= 1, 'BATCH_FORWARD_ORDER')
    restored = ['restored' in row for row in rows]
    require(restored == sorted(restored), 'BATCH_REVERSE_ORDER')
    if batch['rollback']:
        pending = [i for i, done in enumerate(restored) if not done]
        require(all('restore' not in rows[i] or i == pending[-1] for i in pending), 'BATCH_RESTORE_ORDER')
    if phase == 'managed-config-saving':
        require(all('installed' in row for row in rows), 'BATCH_CONFIG_NOT_INSTALLED')
    return batch


def advance_batch(batch, *, phase, validate_row, index=None, key=None, value=None, rollback=False):
    """One immutable, validated transition; no persistence or I/O here."""
    validate_batch(batch, phase, validate_row)
    rows = [dict(row) for row in batch['rows']]
    result = {**batch, 'rows': rows}
    if rollback:
        require(not batch['rollback'] and index is None and key is None and value is None, 'BATCH_ROLLBACK_REPLAY')
        result['rollback'] = True
    else:
        require(type(index) is int and 0 <= index < len(rows) and type(key) is str and (key not in rows[index] or
                batch['rollback'] and key == 'restore' and value != rows[index][key]), 'BATCH_CHECKPOINT_SCOPE')
        row = rows[index]
        if batch['rollback']:
            target = next((i for i in reversed(range(len(rows))) if 'restored' not in rows[i]), None)
            require(target == index and key in ('restore', 'restored'), 'BATCH_REVERSE_CHECKPOINT')
            require(key != 'restored' or value is True, 'BATCH_RESTORED_VALUE')
            require(key != 'restore' or 'ready' in row, 'BATCH_RESTORE_NO_READY')
        else:
            target = next((i for i, item in enumerate(rows) if 'installed' not in item), None)
            next_key = 'ready' if 'ready' not in row else 'barrier' if 'barrier' not in row else 'installed'
            require(phase == 'managed-writing' and index == target and key == next_key, 'BATCH_FORWARD_CHECKPOINT')
        row[key] = value
    return validate_batch(result, phase, validate_row)


def require_config_ready(batch, phase, validate_row):
    validate_batch(batch, phase, validate_row)
    require(not batch['rollback'] and all('installed' in row for row in batch['rows']), 'BATCH_CONFIG_REFUSED')


def require_rollback_ready(batch, phase, validate_row):
    validate_batch(batch, phase, validate_row)
    require(batch['rollback'] and all(row.get('restored') is True for row in batch['rows']), 'BATCH_ROLLBACK_INCOMPLETE')


def check_record_budget(record, limit):
    """Check actual serialized size, same format as original WAL writer."""
    require(len((json.dumps(record, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('ascii')) <= limit, 'BATCH_WAL_BUDGET')


def pack_batch(batch):
    """Lossless canonical representation of existing exact pins in one WAL.

    Ready/restore digest is fixed by the row. Installed device/inode/mtime/
    size and mode/uid/gid/nlink are already pinned by ready and before.
    Caller must validate full rows BEFORE packing, and decode/revalidate on
    every original WAL read. No general-purpose compression or new file.
    """
    import hashlib
    packed = []
    for row in batch['rows']:
        out = {k: row[k] for k in ('name','before_sha256','after_sha256','before_identity')}
        for k, digest in (('ready', 'after_sha256'), ('restore', 'before_sha256')):
            if k in row:
                p = row[k]
                require(p['sha256'] == row[digest], 'BATCH_PIN_DIGEST')
                out[k] = [p[f] for f in ('device','inode','mtime_ns','size','temp')]
        if 'barrier' in row:
            p = row['barrier']
            token = row['ready']['temp']
            derived = hashlib.sha256(hashlib.sha256(('s10-managed-barrier:' + token).encode('ascii')).hexdigest().encode('ascii')).hexdigest()
            require(p['sha256'] == derived, 'BATCH_BARRIER_DIGEST')
            out['barrier'] = [p['directory'], p['record']]
        if 'installed' in row:
            p = row['installed']
            require([p[i] for i in (0,1,3,4)] == [row['ready'][f] for f in ('device','inode','mtime_ns','size')] and p[5:] == row['before_identity'][5:], 'BATCH_INSTALLED_PIN')
            out['installed'] = p[2]
        if 'restored' in row:
            out['restored'] = row['restored']
        packed.append(out)
    return {**batch,'rows':packed}


def unpack_batch(batch, phase, validate_row):
    import hashlib
    require(type(batch) is dict and set(batch) == {'rows','running_sha256','rollback'} and type(batch['rows']) is list and 2 <= len(batch['rows']) <= 5, 'BATCH_PACKED_SHAPE')
    rows = []
    for row in batch['rows']:
        require(type(row) is dict and BASE <= set(row) <= BASE | {'ready','barrier','installed','restore','restored'}, 'BATCH_PACKED_ROW')
        out = {k:row[k] for k in BASE}
        for k, digest in (('ready','after_sha256'),('restore','before_sha256')):
            if k in row:
                p=row[k]
                require(type(p) is list and len(p)==5, 'BATCH_PACKED_STAGE')
                out[k]={**dict(zip(('device','inode','mtime_ns','size','temp'),p)), 'sha256':row[digest]}
        if 'barrier' in row:
            p=row['barrier']
            require(type(p) is list and len(p)==2 and 'ready' in out and type(out['ready']['temp']) is str and re.fullmatch(r'\.auto-detect-[a-f0-9]{32}\.tmp',out['ready']['temp']) is not None, 'BATCH_PACKED_BARRIER')
            token=out['ready']['temp']
            derived=hashlib.sha256(hashlib.sha256(('s10-managed-barrier:'+token).encode('ascii')).hexdigest().encode('ascii')).hexdigest()
            out['barrier']={'directory':p[0], 'record':p[1], 'sha256':derived}
        if 'installed' in row:
            require('ready' in out and type(out['before_identity']) is list and len(out['before_identity'])==9 and type(row['installed']) is int, 'BATCH_PACKED_INSTALLED')
            p=out['ready']
            out['installed']=[p['device'],p['inode'],row['installed'],p['mtime_ns'],p['size'],*out['before_identity'][5:]]
        if 'restored' in row:
            out['restored']=row['restored']
        rows.append(out)
    full=validate_batch({**batch,'rows':rows},phase,validate_row)
    require(pack_batch(full)==batch, 'BATCH_NONCANONICAL')
    return full


def reserve_batch_budget(prepared_record, batch, limit):
    """Conservative maximum serialized checkpoint BEFORE first rename.

    Reserve every forward and reverse pin for all rows, with unsigned
    64-bit decimal upper bounds. The installed writer must reject out-of-
    range identities; this proof does not enlarge the existing WAL limit.
    """
    maximum=(1<<64)-1
    dummy_id=[maximum]*9
    dummy_pin=[maximum]*4+['.auto-detect-'+'f'*32+'.tmp']
    worst=[]
    for row in batch['rows']:
        require(type(row['before_identity']) is list and all(type(n) is int and 0<=n<=maximum for n in row['before_identity']), 'BATCH_IDENTITY_RANGE')
        worst.append({**{k:row[k] for k in BASE},'before_identity':dummy_id,
            'ready':dummy_pin,'barrier':[dummy_id,dummy_id], 'installed':maximum,
            'restore':dummy_pin,'restored':True})
    check_record_budget({**prepared_record,'phase':'managed-config-saving',
        'managed':{**batch,'rollback':False,'rows':worst}},limit)
