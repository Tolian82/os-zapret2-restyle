#!/usr/bin/env python3
"""Private launcher log streams; only the original FD9 caller may use CLI."""
from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import stat
import sys

LOG = Path('/var/log/zapret2/dvtws2.log')
MAX_EXCERPT_INPUT = 4096
# Exact full lines from upstream v1.0.7/1.0.8 nfq2/nfqws.c and DLOG_PERROR.
# Never interpolate native arguments, paths or errno text.
ENGINE_STDERR_EXCERPTS = {
    'hostlists-load': 'hostlists load failed. this is fatal.',
    'ipset-load': 'ipset load failed. this is fatal.',
    'out-of-memory': 'out of memory',
    'divert4-address-in-use': 'bind (DIVERT4): Address already in use',
    'divert4-permission-denied': 'socket (DIVERT4): Permission denied',
    'divert4-operation-not-permitted': 'socket (DIVERT4): Operation not permitted',
}


def _names(log: Path) -> tuple[str, str]:
    return log.name, log.stem + '.stderr' + log.suffix


def _directory(log: Path, owner: int) -> int:
    fd = os.open(log.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != owner or info.st_mode & 0o022:
            raise ValueError('untrusted log directory')
        return fd
    except BaseException:
        os.close(fd)
        raise


def _regular(info, owner: int, *, private: bool) -> None:
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_nlink != 1 or
            info.st_mode & (0o077 if private else 0o022)):
        raise ValueError('untrusted launcher log')


def _identity(info) -> str:
    return f'{info.st_dev}:{info.st_ino}'


def prepare(log: Path, owner: int) -> str:
    """Replace both original stream names; stale daemon fds keep OLD inodes."""
    fd = _directory(log, owner)
    names = _names(log)
    temporary = []
    try:
        # Validate both old names before replacing either. Never follow links.
        for name in names:
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            _regular(info, owner, private=False)
        for name in names:
            temp = '.' + name + '.' + secrets.token_hex(16)
            out = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                          0o600, dir_fd=fd)
            temporary.append((temp, name))
            try:
                os.fchmod(out, 0o600)
                _regular(os.fstat(out), owner, private=True)
            finally:
                os.close(out)
        for temp, name in temporary:
            os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
        info = os.stat(names[1], dir_fd=fd, follow_symlinks=False)
        _regular(info, owner, private=True)
        return _identity(info)
    finally:
        for temp, _ in temporary:
            try:
                os.unlink(temp, dir_fd=fd)
            except FileNotFoundError:
                pass
        os.close(fd)


def excerpt_code(log: Path, token: str, owner: int) -> str | None:
    """Read bounded current stderr only; ambiguity is absence, not failure."""
    if type(token) is not str or re.fullmatch(r'[0-9]{1,20}:[0-9]{1,20}', token) is None:
        return None
    fd = _directory(log, owner)
    name = _names(log)[1]
    try:
        stream = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            before = os.fstat(stream)
            _regular(before, owner, private=True)
            if _identity(before) != token or not 0 < before.st_size <= MAX_EXCERPT_INPUT:
                return None
            data = os.read(stream, MAX_EXCERPT_INPUT + 1)
            snapshot = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mode, s.st_uid,
                                  s.st_nlink, s.st_mtime_ns, s.st_ctime_ns)
            if (len(data) != before.st_size or not data.endswith(b'\n') or
                    snapshot(before) != snapshot(os.fstat(stream)) or
                    snapshot(before) != snapshot(os.stat(name, dir_fd=fd, follow_symlinks=False))):
                return None
        finally:
            os.close(stream)
    finally:
        os.close(fd)
    # Unknown lines never leave this reader. Refuse multiple distinct known
    # causes rather than choosing an arbitrary one from the same observation.
    lines = set(data.split(b'\n'))
    matches = [code for code, line in ENGINE_STDERR_EXCERPTS.items()
               if line.encode('ascii') in lines]
    return matches[0] if len(matches) == 1 else None


def main(argv: list[str]) -> int:
    try:
        from voice_ipfw_adapter import require_lifecycle_lock
        require_lifecycle_lock()
        if argv == ['prepare', str(LOG)]:
            print(prepare(LOG, 0))
        elif len(argv) == 3 and argv[:2] == ['excerpt', str(LOG)]:
            code = excerpt_code(LOG, argv[2], 0)
            if code is not None:
                print(code)
        else:
            return 64
    except (OSError, ValueError, RuntimeError, TypeError):
        # This command is never a channel for raw log data or filesystem paths.
        return 69
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
