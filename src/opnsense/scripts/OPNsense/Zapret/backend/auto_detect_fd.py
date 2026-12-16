#!/usr/bin/env python3
"""P2b read-only FreeBSD inode/FD evidence; NOT an acknowledgement adapter.

Require a real P2c-bound current owner, then check ALL open references to
the exact detached inode. Inspecting only that current PID misses a still
open writer FD inherited from an older generation or an unrelated process.
The existing original v2 caller uses this inspector; no separate worker,
queue, Config writer, ACK grant or process owner is created here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


class FDState(str, Enum):
    BUSY = "busy"          # The target inode is still open, even for reading.
    DRAINED = "drained"    # Qualified process still exists, target FD absent.
    UNKNOWN = "unknown"    # Never means permission to acknowledge pending.


@dataclass(frozen=True)
class OwnerToken:
    pid: int
    started: str          # Exact native ps lstart token, fixed at engine launch.
    executable: str       # Exact absolute binary from qualified common owner.


_HEADER = ("USER", "CMD", "PID", "FD", "DEV", "INUM", "MODE", "SZ|DV", "R/W", "NAME")
_START = re.compile(r"^[A-Z][a-z]{2} [A-Z][a-z]{2}\s+\d{1,2} "
                    r"\d{2}:\d{2}:\d{2} \d{4}$", re.ASCII)
_DEVICE = re.compile(r"^0x[0-9a-fA-F]+$", re.ASCII)
_FD = re.compile(r"^\d+$", re.ASCII)


def _census_stderr_category(stderr: str) -> str:
    """Fixed diagnostic only; never authorize a partial kernel census.

    FreeBSD 15 fstat/libprocstat can warn while enumerating processes.
    Match the complete lines, not substrings; no PID, filename, errno text,
    or arbitrary warning can be transported through this classification.
    """
    if not isinstance(stderr, str) or not stderr or len(stderr) > 8192:
        return "fd_census_stderr"
    lines = stderr.splitlines()
    if not lines or len(lines) > 32:
        return "fd_census_stderr"
    categories = set()
    for line in lines:
        if line == "fstat: kinfo_getfile(): No such process":
            categories.add("fd_census_stderr_process_gone")
        elif line == "fstat: kinfo_getfile(): No such file or directory":
            categories.add("fd_census_stderr_file_gone")
        elif re.fullmatch(r"fstat: kinfo_getfile\(\): (?:Permission denied|Operation not permitted)", line):
            categories.add("fd_census_stderr_permission")
        elif line == "fstat: kinfo_getfile(): Cannot allocate memory":
            categories.add("fd_census_stderr_memory")
        elif re.fullmatch(r"unknown file type [0-9]+ for file -?[0-9]+ of pid [0-9]+", line):
            categories.add("fd_census_stderr_file_type")
        elif line == "fstat: sysctl(kern.proc): No such process":
            categories.add("fd_census_stderr_process_table")
        else:
            return "fd_census_stderr"
    return next(iter(categories)) if len(categories) == 1 else "fd_census_stderr_mixed"


class _CensusProcessGone(ValueError):
    """Private retry eligibility, never a successful census or an ACK."""
    def __init__(self, partial: str):
        super().__init__("native_census_process_gone")
        self.partial = partial


def _command(args: list[str], runner, *, diagnostic=None,
             retry_process_gone=False) -> str:
    reply = runner(args, capture_output=True, text=True, timeout=5, check=False)
    if (retry_process_gone and reply.returncode == 0 and
            0 < len(reply.stdout) <= 131072 and
            _census_stderr_category(reply.stderr) == "fd_census_stderr_process_gone"):
        raise _CensusProcessGone(reply.stdout)
    if reply.returncode != 0 or reply.stderr or len(reply.stdout) > 131072 or not reply.stdout:
        if diagnostic is not None:
            diagnostic("fd_census_rc" if reply.returncode != 0 else
                       _census_stderr_category(reply.stderr) if reply.stderr else
                       "fd_census_size" if len(reply.stdout) > 131072 else "fd_census_empty")
        raise ValueError("native_command_untrusted")
    return reply.stdout


def _owner_snapshot(token: OwnerToken, runner) -> bool:
    output = _command(["/bin/ps", "-ww", "-p", str(token.pid),
                       "-o", "lstart=", "-o", "command="], runner)
    lines = output.strip().splitlines()
    if len(lines) != 1:
        return False
    fields = lines[0].split(maxsplit=5)
    if len(fields) != 6:
        return False
    born, executable = " ".join(fields[:5]), fields[5].split(maxsplit=1)[0]
    return born == token.started and executable == token.executable


def _all_rows(output: str, device: int, inode: int, *,
              inspector_pid: int, inspector_fd: int, refusal=None) -> FDState:
    """FreeBSD -n -v -m <file>: inspect every process, not just P2c PID.

    The inspector deliberately holds one read-only FD to pin the inode.
    Skip ONLY that exact own read FD; any other open reference (including
    former dvtws2 writer PID, children, readers, mmap) blocks or refuses.
    Unknown/partial rows, mismatched inodes or kernel warnings never drain.
    """
    def unknown(code):
        if refusal is not None:
            refusal(code)
        return FDState.UNKNOWN
    lines = output.splitlines()
    if (not lines or tuple(lines[0].split()) != _HEADER or
            len(lines) > 4097 or type(inspector_pid) is not int or
            inspector_pid <= 1 or type(inspector_fd) is not int or
            inspector_fd < 0):
        return unknown("fd-census-header")
    busy = False
    for line in lines[1:]:
        columns = line.split()
        if (len(columns) < 10 or not columns[2].isdigit() or
                int(columns[2]) <= 1 or not _FD.fullmatch(columns[3])):
            return unknown("fd-census-row")
        found_dev = _DEVICE.fullmatch(columns[4])
        if (not found_dev or not columns[5].isdigit() or
                not columns[6].isdigit() or
                int(found_dev.group(0), 16) != device or
                int(columns[5]) != inode or
                columns[8] not in {"r", "w", "rw"}):
            return unknown("fd-census-identity")
        if (int(columns[2]) == inspector_pid and
                int(columns[3]) == inspector_fd and columns[8] == "r"):
            continue
        busy = True
    return FDState.BUSY if busy else FDState.DRAINED

def _probe_original_inode(segment: Path, device_id: int, inode: int, *,
                     owner: OwnerToken, runner=subprocess.run,
                     platform: str | None = None,
                     writer_gid: int | None = None,
                     attest_owner=None, _s13_ci_step=None, refusal=None) -> FDState:
    """Verify exact pending inode and ALL global FreeBSD open descriptors.

    Running and stopped lifecycle owners supply separate, strictly defined
    predicates; neither can skip the kernel-wide all-PID fstat scan.
    Never call the P2a ACK directly: original Config/v2 checkpoints rule.
    """
    if (not isinstance(owner, OwnerToken) or type(owner.pid) is not int or
            owner.pid <= 1 or not isinstance(owner.started, str) or
            not _START.fullmatch(owner.started) or
            not isinstance(owner.executable, str) or
            not owner.executable.startswith("/") or "\x00" in owner.executable or
            any(c.isspace() for c in owner.executable)):
        return FDState.UNKNOWN
    return _probe_attested_original_inode(segment, device_id, inode,
        runner=runner, platform=platform, writer_gid=writer_gid,
        attest_owner=attest_owner, _s13_ci_step=_s13_ci_step, refusal=refusal)


def _probe_attested_original_inode(segment: Path, device_id: int, inode: int, *,
        runner=subprocess.run, platform: str | None = None,
        writer_gid: int | None = None, attest_owner=None,
        _s13_ci_step=None, refusal=None) -> FDState:
    """Same read-only census; private callers must independently attest ownership.

    First unsaved Auto has no published stopped epoch or recoverable OwnerToken.
    Only its original FD9/P2a/FD4 zero-cut scope can use this private primitive.
    Public P2b/ACK routes still require the original token above.
    """
    if not callable(attest_owner):
        return FDState.UNKNOWN
    if platform is None:
        platform = sys.platform
    if not platform.startswith("freebsd") or os.geteuid() != 0:
        return FDState.UNKNOWN
    if (type(device_id) is not int or type(inode) is not int or
            device_id < 0 or inode <= 0):
        return FDState.UNKNOWN
    path = Path(segment)
    fd = None
    point = "fd-open"
    def unknown(code):
        if refusal is not None:
            refusal(code)
        return FDState.UNKNOWN
    def observe(tag):
        if _s13_ci_step is not None:
            _s13_ci_step(tag)
    try:
        observe("fd_open_pre")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
        before = os.fstat(fd)
        observe("fd_open")
        if (not stat.S_ISREG(before.st_mode) or before.st_dev != device_id or
                before.st_ino != inode or before.st_nlink != 1 or before.st_uid != 0):
            return unknown("fd-inode-pre")
        if writer_gid is None:
            if before.st_mode & 0o022:
                return unknown("fd-group")
        elif (type(writer_gid) is not int or writer_gid <= 0 or
              before.st_gid != writer_gid or
              stat.S_IMODE(before.st_mode) != 0o660):
            return unknown("fd-group")
        point = "fd-owner-pre"
        observe("fd_owner_pre")
        if not attest_owner():
            return unknown(point)
        observe("fd_owner")
        # -m includes memory maps; -n produces a native hex dev_t (0x...).
        # Crucially NO -p filter: an older engine/child with a retained FD
        # is not the current P2c process, yet it can still append after ACK.
        observe("fd_census_pre")
        point = "fd-exception"
        def census_diagnostic(tag):
            observe(tag)
            if refusal is not None:
                # Keep the existing ordinary refusal vocabulary stable;
                # fine-grained warning categories belong to CI tracing only.
                refusal("fd-census-stderr" if tag.startswith("fd_census_stderr_")
                        else tag.replace("_", "-"))
        diagnostic = {"diagnostic": census_diagnostic} if (
            _s13_ci_step is not None or refusal is not None) else {}
        census_args = ["/usr/bin/fstat", "-n", "-v", "-m", str(path)]
        try:
            evidence = _command(census_args, runner, retry_process_gone=True,
                                **diagnostic)
        except _CensusProcessGone as incomplete:
            # FreeBSD can lose an unrelated process between global process
            # enumeration and its descriptor query (native churn reproduced).
            # The incomplete census can ONLY veto a retry: never use it to
            # grant DRAINED, even if its parsed rows appear clear.
            if _all_rows(incomplete.partial, before.st_dev, inode,
                         inspector_pid=os.getpid(), inspector_fd=fd) != FDState.DRAINED:
                census_diagnostic("fd_census_stderr_process_gone")
                return unknown("fd-exception")
            # At most ONE fresh all-PID census. Keep the same pinned read FD,
            # re-attest the original owner and verify the full pin again.
            # Do not retry a BUSY result, other warning, malformed output,
            # nonzero rc, timeout, owner loss or inode/path drift.
            point = "fd-owner-pre"
            observe("fd_owner_pre")
            if not attest_owner():
                return unknown(point)
            observe("fd_owner")
            point = "fd-inode-post"
            retry_pin, retry_path = os.fstat(fd), path.lstat()
            fields = ("st_dev", "st_ino", "st_nlink", "st_size",
                      "st_mtime_ns", "st_mode", "st_uid", "st_gid")
            if any(getattr(retry_pin, key) != getattr(before, key) for key in fields):
                return unknown(point)
            if (retry_path.st_dev, retry_path.st_ino, retry_path.st_nlink,
                    retry_path.st_size, retry_path.st_mtime_ns) != (
                    before.st_dev, before.st_ino, before.st_nlink,
                    before.st_size, before.st_mtime_ns):
                return unknown("fd-path-post")
            observe("fd_census_pre")
            point = "fd-exception"
            # Deliberately omit retry_process_gone: any second warning is
            # UNKNOWN. The only possible positive evidence is this complete,
            # warning-free global scan plus the normal post-attestation.
            evidence = _command(census_args, runner, **diagnostic)
        observe("fd_census")
        state = _all_rows(evidence, before.st_dev, inode,
                          inspector_pid=os.getpid(), inspector_fd=fd, refusal=refusal)
        observe("fd_owner2_pre")
        if state == FDState.UNKNOWN:
            return FDState.UNKNOWN
        point = "fd-owner-post"
        if not attest_owner():
            return unknown(point)
        observe("fd_owner2")
        point = "fd-inode-post"
        after = os.fstat(fd)
        pathname = path.lstat()
        if (after.st_dev, after.st_ino, after.st_nlink, after.st_size,
                after.st_mtime_ns) != (before.st_dev, before.st_ino, before.st_nlink,
                                       before.st_size, before.st_mtime_ns):
            return unknown("fd-inode-post")
        if (pathname.st_dev, pathname.st_ino, pathname.st_nlink) != (
                before.st_dev, before.st_ino, 1):
            return unknown("fd-path-post")
        observe("fd_inode")
        if state == FDState.BUSY and refusal is not None:
            refusal("fd-busy")
        return state
    except (OSError, ValueError, RuntimeError, TypeError,
            subprocess.SubprocessError, UnicodeError) as exc:
        return unknown("fd-timeout" if isinstance(exc, subprocess.TimeoutExpired) else point)
    finally:
        if fd is not None:
            os.close(fd)


def probe_pending_fd(segment: Path, device_id: int, inode: int, *,
                     owner: OwnerToken, runner=subprocess.run,
                     platform: str | None = None,
                     writer_gid: int | None = None) -> FDState:
    """Normal minute: the true currently RUNNING owner must still exist."""
    return _probe_original_inode(
        segment, device_id, inode, owner=owner, runner=runner,
        platform=platform, writer_gid=writer_gid,
        attest_owner=lambda: _owner_snapshot(owner, runner))


def probe_stopped_pending_fd(segment: Path, device_id: int, inode: int, *,
                             owner: OwnerToken, runner=subprocess.run,
                             platform: str | None = None,
                             writer_gid: int | None = None) -> FDState:
    """Post-Stop ONLY: original FD9, sealed OLD epoch and zero live engines.

    No retired raw source can be freed merely because its original PID died.
    The exact stopped owner is re-attested around the same global inode scan.
    No extra lock, daemon, port, list writer or FD9 bypass exists here.
    """
    def old_owner_still_quiescent() -> bool:
        from auto_detect_owner import attest_stopped_generation
        return attest_stopped_generation().owner == owner

    return _probe_original_inode(
        segment, device_id, inode, owner=owner, runner=runner,
        platform=platform, writer_gid=writer_gid,
        attest_owner=old_owner_still_quiescent)


def probe_stopped_learning_pending_fd(
        segment: Path, device_id: int, inode: int, *,
        owner: OwnerToken, runner=subprocess.run,
        platform: str | None = None,
        writer_gid: int | None = None,
        _s13_ci_step=None, _pending_auto_scope=None) -> FDState:
    """Exact schema3 STOPPED owner around the SAME global P2b FD census.

    Schema2's old stopped attester intentionally rejects native-N schema3.
    Never borrow its proof or treat a dead engine PID as sufficient: the
    existing independent original schema3 stopped attester must prove the
    sealed N map, unchanged FD9 journal and zero real engine/supervisor.
    """
    def learning_owner_still_quiescent() -> bool:
        if _pending_auto_scope is not None:
            from auto_detect_owner import PendingAutoLearningScope
            if type(_pending_auto_scope) is not PendingAutoLearningScope:
                return False
            return _pending_auto_scope().owner == owner
        from auto_detect_owner import attest_learning_stopped_generation
        return attest_learning_stopped_generation().owner == owner

    return _probe_original_inode(
        segment, device_id, inode, owner=owner, runner=runner,
        platform=platform, writer_gid=writer_gid,
        attest_owner=learning_owner_still_quiescent,
        _s13_ci_step=_s13_ci_step)


def probe_retiring_learning_pending_fd(
        segment: Path, device_id: int, inode: int, *,
        owner: OwnerToken, runner=subprocess.run,
        platform: str | None = None,
        writer_gid: int | None = None, refusal=None) -> FDState:
    """Same global all-PID P2b for original schema3 prepared predecessor.

    After an explicit Stop, the next original Apply moves the *journal*
    from committed into prepared/activating. The current old-generation
    attester must accept only that exact independently sealed predecessor:
    a plain committed-only stopped proof cannot authenticate this phase.
    No process restart or independent file owner is introduced.
    """
    def predecessor_still_quiescent() -> bool:
        from auto_detect_owner import attest_retiring_learning_predecessor
        return attest_retiring_learning_predecessor().owner == owner

    return _probe_original_inode(
        segment, device_id, inode, owner=owner, runner=runner,
        platform=platform, writer_gid=writer_gid,
        attest_owner=predecessor_still_quiescent, refusal=refusal)


def main() -> int:
    raise SystemExit("P2b native FD probe is not a standalone production worker")


if __name__ == "__main__":
    main()
