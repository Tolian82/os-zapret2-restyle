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


def _valid_snapshot(s: dict) -> None:
    require(s.get('schema') == 1 and s.get('source') in ('zapret_service', 'legacy-status')
            and s.get('state') in ('RUNNING', 'STOPPED'), 'snapshot-state')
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
                self._check_intents(kind, path.name, initial, raw, path)
                receipt_path = path / 'lifecycle-restoration.json'
                final_path = path / 'lifecycle-final.json'
                if receipt_path.exists() or receipt_path.is_symlink():
                    require(final_path.exists() and not final_path.is_symlink(), 'final-missing')
                    receipt = _object(self._file(receipt_path))
                    final = _object(self._file(final_path))
                    _valid_snapshot(final)
                    require(self._resolved(kind, path.name, initial, raw, final, receipt),
                            'invalid-restoration-receipt')
                else:
                    outstanding.append((kind, path.name))
        require(len(outstanding) <= 1, 'multiple-unresolved')
        return outstanding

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
        _allowed_job(kind, job)
        existing = self.pending()
        require(not existing, 'pending-restoration')
        # Job-local file is read-only input; it is not durable recovery authority.
        initial = _object(self._file(source))
        _valid_snapshot(initial)
        require(not {'lab_job_id', 'lab_kind', 'lab_origin_sha256'} & initial.keys(),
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
        initial, raw = self._snapshot(kind, job)
        require((kind, job) in self.pending(), 'not-unresolved')
        final = _object(self._file(final_path))
        _valid_snapshot(final)
        receipt = _object(self._file(receipt_path))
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
            return 0
        if action == 'authorize' and len(argv) == 5:
            store.authorize(argv[2], argv[3], argv[4])
        elif action in ('capture', 'verify') and len(argv) == 5:
            kind, job, path = argv[2], argv[3], Path(argv[4])
            if action == 'capture':
                require(_object(store._file(path)).get('source') == 'zapret_service',
                        'native-evidence-required')
                store.capture(kind, job, path)
            else:
                store.verify(kind, job, path)
        elif action == 'complete' and len(argv) == 6:
            store.complete(argv[2], argv[3], Path(argv[4]), Path(argv[5]))
        else:
            return 64
        print('lab-durable=' + ('published' if action == 'capture' else action + '-verified'))
        return 0
    except (OSError, ValueError, DurableError, subprocess.SubprocessError):
        print('ERROR: STRATEGY_LAB_DURABLE_UNVERIFIED', file=sys.stderr)
        return 69


if __name__ == '__main__':
    raise SystemExit(_cli(sys.argv))
