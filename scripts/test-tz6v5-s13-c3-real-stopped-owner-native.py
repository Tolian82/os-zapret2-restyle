#!/usr/bin/env python3
"""S13 C3: one disposable installed STOPPED P2c/PHP original-P1 proof.

This is TEST DATA, not a claim that dvtws2 discovered a real domain.
The original engine, journal, FD9 Stop and PHP->Python FD4 writer are real.
Only a disposable source overlay interrupts the worker after the genuine
P1 checkpoint and before ACK; restored before the explicit public Stop retry.
No second worker, Config writer or WAL.
Never run against an operator appliance or outside the bounded CI VM.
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

CONFIG = Path("/conf/config.xml")
ACTIVE = Path("/usr/local/etc/zapret2/runtime-v2")
PRODUCERS = Path("/var/db/zapret2-auto-detect")
OWNED = Path("/var/db/zapret2/auto-detect-owned")
EPOCHS = Path("/var/db/zapret2/auto-detect-epochs")
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")
HOST = "cdn.s13c3p2c-20261130.org"
ROOT = "s13c3p2c-20261130.org"


def require(state: bool, code: str) -> None:
    if not state:
        raise RuntimeError(code)


def event(number: int, host: str, native: Path) -> bytes:
    require(type(number) is int and 1 <= number <= 255 and
            re.fullmatch(r"[a-z0-9.-]{4,100}", host) is not None and
            native.parent == PRODUCERS and
            re.fullmatch(r"learning-[0-9a-f]{32}-[1-9][0-9]{0,2}\.txt",
                         native.name) is not None,
            "S13_C3_UNQUALIFIED_DISPOSABLE_NATIVE_EVENT")
    return (f"12:00 : {host} : profile {number} (learn) "
            f": client 198.51.100.1 : proto tls : adding to {native}\n").encode("ascii")


def identity(path: Path) -> tuple:
    info = path.lstat()
    # Read-only fingerprint, NOT a second security policy for Config.
    # PHP Config::lock + inherited original FD4 impose the production
    # ownership/perms/nlink constraints; this witness only detects drift.
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 16 * 1024 * 1024,
            "S13_C3_UNREADABLE_ORIGINAL_CONFIG_PREIMAGE")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_mode, info.st_uid, info.st_gid,
            hashlib.sha256(path.read_bytes()).hexdigest())


def append_once(path: Path, payload: bytes) -> None:
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and
            before.st_size == 0 and len(payload) <= 4096,
            "S13_C3_UNQUALIFIED_PRODUCER_PREIMAGE")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
    try:
        actual = os.fstat(fd)
        require((actual.st_dev, actual.st_ino) == (before.st_dev, before.st_ino),
                "S13_C3_PRODUCER_INODE_RACED")
        require(os.write(fd, payload) == len(payload),
                "S13_C3_NATIVE_SHORT_APPEND")
        os.fsync(fd)
        after = os.fstat(fd)
        require((after.st_dev, after.st_ino, after.st_size) ==
                (before.st_dev, before.st_ino, len(payload)),
                "S13_C3_NATIVE_APPEND_RACED")
    finally:
        os.close(fd)


def ack_files(generation: str, *, pristine_ok: bool = False) -> dict[str, bytes]:
    folder = EPOCHS / generation / "cursor-chain-v2"
    if not folder.exists() and not folder.is_symlink():
        require(pristine_ok, "S13_C3_ORIGINAL_CURSOR_CHAIN_UNAVAILABLE")
        return {}  # Brand-new original epoch, BEFORE the first P1.
    require(folder.is_dir() and not folder.is_symlink(),
            "S13_C3_ORIGINAL_CURSOR_CHAIN_UNAVAILABLE")
    entries = {}
    for p in folder.glob("*/ack.json"):
        require(p.parent.name.isdecimal() and len(p.parent.name) == 8 and
                not p.is_symlink() and p.is_file(),
                "S13_C3_FOREIGN_ACK_OBJECT")
        entries[p.parent.name] = p.read_bytes()
    return entries


def foreign_rules() -> tuple[str, ...]:
    result = subprocess.run(["/sbin/ipfw", "list"], capture_output=True,
                            text=True, timeout=20, check=False)
    require(result.returncode == 0 and bool(result.stdout.strip()),
            "S13_C3_IPFW_CENSUS_UNAVAILABLE")
    rows = []
    for line in result.stdout.splitlines():
        words = line.split()
        require(words and words[0].isdigit(), "S13_C3_UNTRUSTED_IPFW_CENSUS")
        if not 19000 <= int(words[0]) <= 19099:
            rows.append(line)
    return tuple(rows)


def snapshot_only_service_environment(canary) -> dict:
    """Use only existing original snapshot evidence, with zero phase lstat.

    Mode 2 retains typed *refusal* markers in the one-use native CI VM,
    but never inserts the mode 1 extra phase probes. Normal original
    FD9/P2b/Config/P1/strict ctime CAS and Stop remain unchanged.
    """
    env = canary.owner_service_environment().copy()
    env["ZAPRET2_S13_C3_TYPED_DIAGNOSTIC"] = "2"
    return env


def original_ufs_private_ctime_probe() -> dict:
    """Disposable native-only writer/reader reproduction on PRIVATE files.

    Same UFS volume, outside the verified installed active release. Reuse
    the existing original DestinationCommit _replace + _target implementation
    and original FreeBSD global fstat invocation; never touch actual
    Config, Found, managed, queue, WAL, engine or IPFW. This experiment is
    diagnostic only and has no authority to authorize Stop/P1/N/ACK.
    """
    native_root()
    # This canary is invoked from scripts/ by the installed packaging
    # driver, unlike original Python workers that already have backend
    # on sys.path. The fixed installed backend path is root-owned.
    sys.path.insert(0, "/usr/local/opnsense/scripts/OPNsense/Zapret/backend")
    outcome = {"status": "unavailable"}
    try:
        from auto_detect_destination_commit import (
            _replace, _target, _file_identity)
    except (ImportError, OSError):
        return outcome
    # Only the native installed active directory's filesystem is relevant.
    # Do not create probe objects inside the sealed active release.
    try:
        managed_stat = (ACTIVE / "managed").lstat()
        parent = ACTIVE.parent
        parent_stat = parent.lstat()
        # FreeBSD stat(1) -f %T reports FILE type, not filesystem type.
        # FreeBSD df(1) -T prints the mounted FS type in column two.
        fs = subprocess.run(
            ["/bin/df", "-T", str(parent)],
            capture_output=True, text=True, timeout=10, check=False)
        rows = [line.split() for line in fs.stdout.splitlines()]
        if (not stat.S_ISDIR(managed_stat.st_mode) or
                not stat.S_ISDIR(parent_stat.st_mode) or
                managed_stat.st_dev != parent_stat.st_dev):
            return {"status": "different_fs"}
        if (fs.returncode != 0 or len(rows) != 2 or
                len(rows[1]) < 2 or rows[1][1] != "ufs"):
            return {"status": "non_ufs_or_unavailable"}
        examined, changed_ctime, changed_other = 0, 0, 0
        # Six fresh private inodes; no retries of the original Stop.
        with tempfile.TemporaryDirectory(
                prefix=".s13-c3-private-ufs-", dir=str(parent)) as name:
            folder = Path(name)
            for index in range(6):
                target = folder / f"private-managed-{index}.txt"
                pending = folder / f"private-native-{index}.txt"
                original = b"example.org\n"
                replacement = original + (
                    f"cdn{index}.example.org\n".encode("ascii"))
                for file, data in ((target, original),
                                   (pending, b"fixed-native\n")):
                    fd = os.open(file, os.O_WRONLY | os.O_CREAT |
                                 os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    try:
                        require(os.write(fd, data) == len(data),
                                "S13_C3_PRIVATE_UFS_SHORT_WRITE")
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                # Production stage uses the SAME code path, but the callback
                # only records private test state; it never writes a WAL.
                _replace(target, original, replacement, 0,
                         stage_fn=lambda *_: None)
                def snapshot():
                    # Match the original stopped P2b global FD census before
                    # reading the already-installed managed postimage.
                    for _ in range(2):
                        result = subprocess.run(
                            ["/usr/bin/fstat", "-n", "-v", "-m",
                             str(pending)], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=10,
                            check=False)
                        if result.returncode != 0:
                            raise RuntimeError("private_native_fstat_refused")
                    data, info = _target(target, 0)
                    if data != replacement:
                        raise RuntimeError("private_target_postimage_changed")
                    return _file_identity(info)
                before, after = snapshot(), snapshot()
                examined += 1
                if before != after:
                    if (before[:2] == after[:2] and
                            before[3:] == after[3:]):
                        changed_ctime += 1
                    else:
                        changed_other += 1
        outcome = {"status": "sampled", "samples": examined,
                   "ctime_only": changed_ctime,
                   "other_identity": changed_other}
    except (OSError, ValueError, RuntimeError, TypeError,
            subprocess.SubprocessError):
        # Probe must never obscure the real original public Stop result.
        outcome = {"status": "unavailable"}
    return outcome


def private_fstat_process_churn_probe() -> dict:
    """Bounded, post-acceptance experiment on a private inode only.

    Compare quiet and process-churn global fstat scans. A warning category
    is evidence of this experiment, not proof of the historical cause or
    permission to commit a real P1/ACK. Never publish raw native output.
    """
    native_root()
    import threading
    import time
    from collections import Counter
    sys.path.insert(0, "/usr/local/opnsense/scripts/OPNsense/Zapret/backend")
    from auto_detect_fd import (_census_stderr_category, _all_rows, FDState,
                                _probe_attested_original_inode)
    outcomes = {}
    try:
        with tempfile.TemporaryDirectory(prefix="s13-c3-fstat-churn-") as name:
            path = Path(name) / "private.txt"
            path.write_bytes(b"private diagnostic only\n")
            path.chmod(0o600)
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                initial = os.fstat(fd)
                for mode, count in (("quiet", 8), ("churn", 48)):
                    stop = threading.Event()
                    errors = []
                    spawned = [0]
                    def churn():
                        try:
                            # Single short-lived child at a time; finite
                            # budget and no long-lived guest workload.
                            deadline = time.monotonic() + 30
                            while (not stop.is_set() and spawned[0] < 1024 and
                                   time.monotonic() < deadline):
                                reply = subprocess.run(["/usr/bin/true"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=2, check=False)
                                if reply.returncode != 0:
                                    errors.append("child_rc")
                                    return
                                spawned[0] += 1
                        except (OSError, subprocess.SubprocessError):
                            errors.append("child_error")
                    worker = None
                    counts = Counter()
                    try:
                        if mode == "churn":
                            worker = threading.Thread(target=churn)
                            worker.start()
                        for _ in range(count):
                            if mode == "churn" and not worker.is_alive():
                                break
                            reply = subprocess.run(
                                ["/usr/bin/fstat", "-n", "-v", "-m", str(path)],
                                capture_output=True, text=True, timeout=5, check=False)
                            if reply.returncode != 0:
                                counts["rc"] += 1
                            elif reply.stderr:
                                counts[_census_stderr_category(reply.stderr)] += 1
                            elif not reply.stdout or len(reply.stdout) > 131072:
                                counts["invalid_output"] += 1
                            else:
                                state = _all_rows(reply.stdout, initial.st_dev, initial.st_ino,
                                                  inspector_pid=os.getpid(), inspector_fd=fd)
                                counts[state.value] += 1
                    finally:
                        stop.set()
                        if worker is not None:
                            worker.join(timeout=5)
                            if worker.is_alive():
                                raise RuntimeError("private churn worker not joined")
                    outcomes[mode] = {"samples": sum(counts.values()), "classes": dict(counts),
                                      "children": spawned[0], "worker_error": bool(errors)}
                after = os.fstat(fd)
                if (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns) != (
                        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                    return {"status": "private_inode_changed"}
            finally:
                os.close(fd)
            # Exercise the actual retry implementation on the same private
            # inode, using only real kernel replies. Stop our short-lived
            # child workload after the first eligible warning to give the
            # fresh scan a chance to complete. This attests a private test
            # inode, NOT a real lifecycle owner or authority to ACK.
            retry_outcomes = []
            for _ in range(8):
                stop = threading.Event()
                errors = []
                spawned = [0]
                seen = []
                worker = threading.Thread(target=churn)
                def private_attestation():
                    st = path.lstat()
                    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) == (
                        initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)
                def real_census(args, **kwargs):
                    require(args == ["/usr/bin/fstat", "-n", "-v", "-m", str(path)],
                            "S13_C3_PRIVATE_RETRY_NOT_GLOBAL")
                    reply = subprocess.run(args, **kwargs)
                    category = ("rc" if reply.returncode != 0 else
                                _census_stderr_category(reply.stderr) if reply.stderr else
                                "invalid_output" if not reply.stdout or len(reply.stdout) > 131072 else
                                "clean")
                    seen.append(category)
                    if len(seen) == 1 and category == "fd_census_stderr_process_gone":
                        stop.set()
                        worker.join(timeout=5)
                        require(not worker.is_alive(), "S13_C3_PRIVATE_RETRY_WORKER_NOT_JOINED")
                    return reply
                try:
                    worker.start()
                    state = _probe_attested_original_inode(
                        path, initial.st_dev, initial.st_ino,
                        runner=real_census, attest_owner=private_attestation)
                finally:
                    stop.set()
                    worker.join(timeout=5)
                    require(not worker.is_alive(), "S13_C3_PRIVATE_RETRY_WORKER_NOT_JOINED")
                require(len(seen) <= 2, "S13_C3_PRIVATE_RETRY_NOT_BOUNDED")
                if state == FDState.DRAINED:
                    require(seen in (["clean"], ["fd_census_stderr_process_gone", "clean"]),
                            "S13_C3_PRIVATE_RETRY_GRANTED_PARTIAL_CENSUS")
                retry_outcomes.append({"scans": seen, "state": state.value,
                                       "children": spawned[0], "worker_error": bool(errors)})
                if seen == ["fd_census_stderr_process_gone", "clean"] and state == FDState.DRAINED:
                    break
            outcomes["retry"] = {"attempts": retry_outcomes,
                                 "real_warning_then_clean_drain": any(
                                     x["scans"] == ["fd_census_stderr_process_gone", "clean"] and
                                     x["state"] == "drained" for x in retry_outcomes)}
        return {"status": "sampled", **outcomes}
    except (OSError, ValueError, RuntimeError, TypeError, UnicodeError,
            subprocess.SubprocessError):
        return {"status": "unavailable", **outcomes}


def native_root() -> None:
    require(sys.platform.startswith("freebsd") and os.geteuid() == 0 and
            os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
            os.environ.get("ZAPRET2_STAGE2_REAL_CLEAN_INSTALL") == "1" and
            os.environ.get("ZAPRET2_TZ6V4_SCHEMA3_NATIVE_TRIAL") == "1" and
            os.environ.get("ZAPRET2_STAGE2_SCHEMA3_DISPOSABLE_NATIVE") == "1" and
            Path("/usr/local/opnsense").is_dir(),
            "S13_C3_NOT_DISPOSABLE_NATIVE_OPNSENSE")


def selected_learning_profile(learning: list[dict]) -> dict:
    """Only a real SOURCE-QUALIFIED native learning profile, never observer."""
    choices = [row for row in learning if (
        isinstance(row, dict) and row.get("role") == "learning" and
        row.get("hostlist") in ("youtube", "user") and
        type(row.get("native_number")) is int)]
    require(bool(choices) and all(
        isinstance(row.get("auto_inbox"), str) for row in choices),
        "S13_C3_CANONICAL_LEARNING_PROFILE_REQUIRED")
    # The fresh installed default may have only YouTube. Never forge User
    # learning by guessing from an authored (non-learning) strategy profile.
    return sorted(choices, key=lambda row: (
        row["hostlist"] != "user", row["native_number"]))[0]


def render_checkpoint_interrupt(original: bytes) -> bytes:
    """Disposable interruption of the existing stopped P1->ACK handoff."""
    anchor = (b'    slot = prepared["slot"]\n'
              b'    intent = json.loads(_read(slot / "intent.json", writer.receipts.uid))\n'
              b'    with writer.exclusive_targets():\n')
    require(original.count(anchor) == 1, "S13_C3_CHECKPOINT_INTERRUPT_ANCHOR")
    replacement = anchor[:-len(b'    with writer.exclusive_targets():\n')] + (
        b'    if stopped:\n'
        b'        raise V2OriginalConfigRefused("learning_disposable_checkpoint_interrupt")\n'
        b'    with writer.exclusive_targets():\n')
    overlay = original.replace(anchor, replacement)
    compile(overlay, "<disposable-p1-checkpoint-interruption>", "exec")
    return overlay


def prove_real_stopped_owner(*, generation: str, engine_pid: int,
                             learning: list[dict], debug_inode: int,
                             canary, runtime) -> None:
    native_root()
    require(re.fullmatch(r"[0-9a-f]{32}", generation) is not None and
            type(engine_pid) is int and engine_pid > 1,
            "S13_C3_REAL_ENGINE_OR_GENERATION_REQUIRED")
    row = selected_learning_profile(learning)
    selected = row["hostlist"]
    number, native = row["native_number"], Path(row["auto_inbox"])
    require(native == PRODUCERS / ("learning-" + generation + "-" +
                                    str(number) + ".txt"),
            "S13_C3_NATIVE_ROW_NOT_ORIGINAL_GENERATION")
    managed = ACTIVE / "managed" / ("hostlist-" + selected + ".txt")
    found = OWNED / (selected + ".txt")
    print("S13_C3_NATIVE_SELECTED_VERIFIED_LEARNING=" + selected, flush=True)
    debug = PRODUCERS / "debug.log"
    require(managed.is_file() and found.is_file() and debug.is_file() and
            not managed.is_symlink() and not found.is_symlink() and
            not debug.is_symlink() and debug.stat().st_ino == debug_inode,
            "S13_C3_REAL_USER_FOUND_DEBUG_MISSING")
    manual_before, owned_before = managed.read_bytes(), found.read_bytes()
    marker = (ROOT + "\n").encode("ascii")
    require(marker not in manual_before.splitlines(keepends=True) and
            marker not in owned_before.splitlines(keepends=True) and
            b"\r" not in manual_before + owned_before,
            "S13_C3_DOMAIN_ALREADY_KNOWN")
    config_before, journal_before = identity(CONFIG), JOURNAL.read_bytes()
    argv_before = (ACTIVE / "dvtws.args").read_bytes()
    map_before = (ACTIVE / "auto-detect-generation.json").read_bytes()
    rules_before = foreign_rules()
    ack_before = ack_files(generation, pristine_ok=True)
    require(canary.check_process(True) == engine_pid and
            canary.committed_id() == generation and
            bool(runtime.owned_rules()) and
            native.stat().st_size == 0 and debug.stat().st_size == 0,
            "S13_C3_NATIVE_PRETRAFFIC_NOT_PRISTINE")

    # A one-use test append is deliberately visible in both real producer
    # inodes. Never touch Config/managed/Found or any original WAL directly.
    append_once(native, (HOST + "\n").encode("ascii"))
    append_once(debug, event(number, HOST, native))
    require(canary.check_process(True) == engine_pid and
            identity(CONFIG) == config_before and
            JOURNAL.read_bytes() == journal_before and
            foreign_rules() == rules_before,
            "S13_C3_DISPOSABLE_EVENT_CHANGED_OWNER")
    print("S13_C3_NATIVE_TEST_EVENT_IN_ORIGINAL_INODES=PASS", flush=True)

    # One-use, fail-inert, separate private UFS micro-reproduction. It
    # cannot authorize or alter the original FD9/P1/ACK/Stop.
    print("S13_C3_NATIVE_ISOLATED_UFS_CTIME=" +
          json.dumps(original_ufs_private_ctime_probe(), sort_keys=True),
          flush=True)

    # The installed service owns physical Stop, genuine stopped P2c proof,
    # original FD9 -> P2a -> PHP Config::lock/FD4 -> original P1/ACK.
    # Do NOT import/call P1 or pass a synthetic owner to this test.
    source = canary.SERVICE.parent / "backend/auto_detect_original_v2_model.py"
    original = (Path(__file__).resolve().parents[1] /
        "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_original_v2_model.py").read_bytes()
    require(source.read_bytes() == original and not source.is_symlink(),
            "S13_C3_CHECKPOINT_ORIGINAL_SOURCE_DRIFT")
    overlay = render_checkpoint_interrupt(original)
    canary._install_disposable_retirement_overlay(source, overlay, original)
    try:
        interrupted = subprocess.run([str(canary.SERVICE), "stop", "--configd-receipt"],
            env=snapshot_only_service_environment(canary),
            capture_output=True, text=True, timeout=180, check=False)
    finally:
        canary._install_disposable_retirement_overlay(source, original, overlay)
    require(source.read_bytes() == original, "S13_C3_CHECKPOINT_OVERLAY_LEFT")
    require(interrupted.returncode == 70 and any(
        re.fullmatch(r"S13_C3_NATIVE_ORIGINAL_CHILD_GUARD=v2:v2:[0-9]{1,5}:learning_disposable_checkpoint_interrupt", line)
        for line in interrupted.stderr.splitlines()),
        "S13_C3_EXPECTED_CHECKPOINT_INTERRUPTION_NOT_REACHED")
    pending_record = json.loads(JOURNAL.read_bytes())
    slot_root = EPOCHS / generation / "cursor-chain-v2"
    open_slots = [p.parent.parent for p in slot_root.glob("*/destination/checkpoint.json")
                  if not (p.parent.parent / "ack.json").exists()]
    status = subprocess.run([str(canary.SERVICE), "status"], capture_output=True,
                            text=True, timeout=30, check=False)
    require(len(open_slots) == 1 and
            not (open_slots[0] / "progress").exists() and
            "stop_cleanup" in pending_record and pending_record.get("phase") == "committed" and
            pending_record.get("detail", {}).get("id") == generation and
            status.returncode == 2 and not canary.PID.exists() and not canary.PID.is_symlink() and
            not runtime.owned_rules() and identity(CONFIG) == config_before and
            foreign_rules() == rules_before and ack_files(generation) == ack_before and
            marker in found.read_bytes().splitlines(keepends=True) and
            marker in managed.read_bytes().splitlines(keepends=True),
            "S13_C3_CHECKPOINT_INTERRUPTED_PREIMAGE_UNQUALIFIED")
    print("S13_C3_NATIVE_REAL_POST_P1_PRE_ACK_INTERRUPTION=PASS", flush=True)
    # Explicit public Stop, after the test-only overlay has been removed.
    stop = subprocess.run([str(canary.SERVICE), "stop", "--configd-receipt"],
                          env=snapshot_only_service_environment(canary),
                          capture_output=True, text=True, timeout=180,
                          check=False)
    if stop.returncode != 0:
        # On failure, disclose only fixed typed guard values and bounded
        # structural booleans/counts. Never disclose user domains, Config
        # bytes, engine argv or arbitrary untrusted shell/PHP stderr.
        allowed_receipts = {
            "native-common-stop-continuation=qualified",
            "zapret-api-lifecycle-before-v1:stop:RUNNING",
            "zapret-api-lifecycle-v1:stop:stopped",
        }
        typed_guards = []
        original_child = []
        cleanup_failure = []
        # These are EXACT fixed source codes emitted by the existing
        # shared_apply_operation.main() boundary. Unknown stderr stays
        # private, never forward arbitrary strings, domains or Config.
        known_cleanup_errors = {
            "original Stop cleanup retirement incomplete",
            "original Stop cleanup terminal owner changed",
            "original Stop cleanup journal changed",
            "original Stop cleanup checkpoint mismatch",
            "original Stop cleanup owner raced",
            "original Stop cleanup requires protected recovery",
            "original Stop cleanup/force owner changed",
            "original Stop cleanup terminal owner changed",
            "original schema2 Stop owner raced",
            "original schema2 committed Stop owner required",
            "original exited Stop owner changed",
            "original Stop finalization requires owned rules",
            "original schema2 Stop runtime not verified",
            "original Stop cleanup intent missing",
            "original Stop cleanup requires protected recovery",
            "original Stop cleanup owner changed after IPFW",
            "original terminal ACK full-tree scope required",
            "original terminal ACK predecessor changed",
            "original terminal ACK writer gid invalid",
            "original terminal ACK owner raced",
            "original terminal ACK projection incomplete",
            "original terminal ACK foreign Found target",
            "original terminal ACK Found postimage changed",
            "original terminal ACK sealed owner changed",
            "original terminal ACK full-tree observation raced",
            "original terminal ACK owner after release changed",
        }
        for line in stop.stderr.splitlines():
            prefix = "ERROR: shared Apply operation cannot advance: "
            if line.startswith(prefix) and line[len(prefix):] in known_cleanup_errors:
                cleanup_failure.append(line[len(prefix):])
            if re.fullmatch(
                    r"S13_C3_NATIVE_ORIGINAL_CHILD_GUARD="
                    r"(?:v2|cursor|original|queue|receipt|destination|"
                    r"runtime|value|os|type|key|unknown):"
                    r"(?:v2|cursor|bridge|queue|receipt|destination|"
                    r"owner|history|fd|unknown):[0-9]{1,5}:[a-z_]{3,85}",
                    line):
                original_child.append(line)
            if re.fullmatch(
                    r"auto-detect-retire-(?:guard|original-guard|refused)="
                    r"[A-Za-z0-9_-]{1,90}", line):
                typed_guards.append(line)
        # Stage evidence MUST distinguish the original physical terminal
        # from the outer shell/API return code. No second writer/owner.
        journal_state = json.loads(JOURNAL.read_bytes())
        require(type(journal_state) is dict,
                "S13_C3_ORIGINAL_JOURNAL_SHAPE_UNAVAILABLE")
        qualified_phase = journal_state.get("phase")
        if qualified_phase not in (
                "committed", "prepared", "activating", "restored"):
            qualified_phase = "other"
        native_stopped_line = "native-common-stopped=" + generation
        status = subprocess.run(
            [str(canary.SERVICE), "status"],
            env=canary.owner_service_environment(),
            capture_output=True, text=True, timeout=25, check=False)
        status_text = status.stdout.strip()
        if status_text not in (
                "zapret is not running", "zapret is running",
                "zapret is in an incomplete runtime state"):
            status_text = "unclassified"
        # Built-in read-only observer; never infer physical STOP success
        # merely from a completed cursor-chain or a missing engine PID.
        inspector = subprocess.run(
            ["/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh",
             "/usr/local/opnsense/scripts/OPNsense/Zapret/backend/voice_live_inspect.py"],
            env=canary.owner_service_environment(),
            capture_output=True, text=True, timeout=25, check=False)
        inspector_state, inspector_runtime = "unclassified", "unclassified"
        try:
            inspected = json.loads(inspector.stdout)
            if type(inspected) is dict:
                if inspected.get("state") in (
                        "stopped", "ready", "interrupted", "inspection-error",
                        "foreign-or-modified-rules", "uninitialized"):
                    inspector_state = inspected["state"]
                observed_runtime = inspected.get("runtime")
                if isinstance(observed_runtime, dict) and (
                        observed_runtime.get("state") in (
                        "stopped", "running", "partial", "unverified-release")):
                    inspector_runtime = observed_runtime["state"]
        except (ValueError, UnicodeError, TypeError):
            pass
        slots = []
        folder = EPOCHS / generation / "cursor-chain-v2"
        if folder.is_dir() and not folder.is_symlink():
            for slot in sorted(folder.iterdir()):
                if not (slot.is_dir() and not slot.is_symlink() and
                        len(slot.name) == 8 and slot.name.isdecimal()):
                    continue
                progress = slot / "progress"
                slots.append({
                    "intent": (slot / "intent.json").is_file(),
                    "checkpoint": (slot / "destination/checkpoint.json").is_file(),
                    "ack": (slot / "ack.json").is_file(),
                    "progress_present": progress.is_dir() and not progress.is_symlink(),
                    "rebind_present": any(slot.glob("rebind-*.json")),
                    "progress_count": len(list(progress.glob("*.json")))
                        if progress.is_dir() and not progress.is_symlink() else 0,
                })
                if len(slots) == 4:
                    break
        retired = EPOCHS / generation / "learning-retirement"
        diagnostic = {
            "stop_rc": stop.returncode,
            "typed_retire_guards": typed_guards[:8],
            "original_typed_child": original_child[:2],
            "original_cleanup_guards": cleanup_failure[:2],
            "stderr_lines": len(stop.stderr.splitlines()),
            "stderr_classes": [
                "error" if line.startswith("ERROR:") else
                "warning" if line.startswith(("WARNING:", "WARN:")) else
                "original_diagnostic" if line.startswith("S13_C3_NATIVE_") else
                "unknown" for line in stop.stderr.splitlines()][:8],
            "stdout_line_count": len(stop.stdout.splitlines()),
            "stdout_native_common_stopped": native_stopped_line in stop.stdout.splitlines(),
            "fixed_stop_receipts": [
                line for line in stop.stdout.splitlines()
                if line in allowed_receipts][:8],
            "journal_phase": qualified_phase,
            "journal_stop_cleanup_pending": "stop_cleanup" in journal_state,
            "journal_stop_force_pending": "stop_force" in journal_state,
            "status_rc": status.returncode,
            "status_fixed": status_text,
            "observer_rc": inspector.returncode,
            "observer_state": inspector_state,
            "observer_runtime": inspector_runtime,
            "config_identical": identity(CONFIG) == config_before,
            "journal_identical": JOURNAL.read_bytes() == journal_before,
            "foreign_ipfw_identical": foreign_rules() == rules_before,
            "engine_pidfile_present": canary.PID.is_file(),
            "original_native_present": native.is_file(),
            "original_native_bytes": native.stat().st_size if native.is_file() else None,
            "original_debug_bytes": debug.stat().st_size if debug.is_file() else None,
            "found_modified": found.read_bytes() != owned_before,
            "managed_modified": managed.read_bytes() != manual_before,
            "ack_slot_states": slots,
            "retirement_intent_present": (retired / "intent.json").is_file(),
            "retirement_ready_present": (retired / "ready.json").is_file(),
        }
        # Read only the ORIGINAL managed inode before/after five bounded
        # readbacks. Never print actual names, content, times or hashes.
        points = []
        for _ in range(5):
            first = managed.lstat()
            contents = managed.read_bytes()
            second = managed.lstat()
            points.append((
                first.st_ino, first.st_ctime_ns, first.st_atime_ns,
                first.st_mtime_ns, first.st_size,
                second.st_ino, second.st_ctime_ns, second.st_atime_ns,
                second.st_mtime_ns, second.st_size,
                hashlib.sha256(contents).hexdigest(),
            ))
        fs_type = "unknown"
        try:
            mounted = subprocess.run(
                ["/bin/df", "-T", str(managed)],
                capture_output=True, text=True, timeout=10, check=False)
            if mounted.returncode == 0 and len(mounted.stdout) < 4096:
                for candidate in ("ufs", "zfs", "tmpfs", "fusefs", "9p"):
                    if re.search(r"\b" + candidate + r"\b",
                                 mounted.stdout.lower()):
                        fs_type = candidate
                        break
        except (OSError, subprocess.SubprocessError):
            pass
        diagnostic["managed_filesystem_type"] = fs_type
        diagnostic["post_stop_meta_readback"] = {
            "inode_stable": len({v[0] for v in points} |
                                {v[5] for v in points}) == 1,
            "sha_stable": len({v[10] for v in points}) == 1,
            "ctime_changed_between_reads": sum(v[1] != v[6] for v in points),
            "atime_changed_between_reads": sum(v[2] != v[7] for v in points),
            "ctime_changed_between_rounds": sum(
                points[i][6] != points[i+1][1]
                for i in range(len(points)-1)),
        }
        # Independent idle-phase UFS observation: run precisely the same
        # read-only global fstat CLI, but after the original Stop has fully
        # returned. No FD9/ACK/GUI/Config authority is borrowed or acquired.
        # Do not print fstat output (it contains host process paths).
        fstat_probe = native if native.is_file() else debug
        require(fstat_probe.is_file() and fstat_probe.parent == PRODUCERS,
                "S13_C3_DISPOSABLE_FSTAT_SOURCE_UNAVAILABLE")
        fstat_checks = []
        for _ in range(3):
            st_a = managed.lstat()
            probe_result = subprocess.run(
                ["/usr/bin/fstat", "-n", "-v", "-m", str(fstat_probe)],
                capture_output=True, text=True, timeout=20, check=False)
            st_b = managed.lstat()
            fstat_checks.append({
                "rc_zero": probe_result.returncode == 0,
                "ctime_changed": st_a.st_ctime_ns != st_b.st_ctime_ns,
                "mtime_changed": st_a.st_mtime_ns != st_b.st_mtime_ns,
                "atime_changed": st_a.st_atime_ns != st_b.st_atime_ns,
                "identity_changed": (
                    st_a.st_dev, st_a.st_ino, st_a.st_mode,
                    st_a.st_uid, st_a.st_gid, st_a.st_nlink, st_a.st_size) != (
                    st_b.st_dev, st_b.st_ino, st_b.st_mode,
                    st_b.st_uid, st_b.st_gid, st_b.st_nlink, st_b.st_size),
            })
        diagnostic["idle_original_fstat_probe"] = {
            "n": len(fstat_checks),
            "all_rc_zero": all(x["rc_zero"] for x in fstat_checks),
            "any_ctime_changed": any(x["ctime_changed"] for x in fstat_checks),
            "any_mtime_changed": any(x["mtime_changed"] for x in fstat_checks),
            "any_atime_changed": any(x["atime_changed"] for x in fstat_checks),
            "any_identity_changed": any(x["identity_changed"] for x in fstat_checks),
        }
        print("S13_C3_NATIVE_STOP_REFUSAL_DIAGNOSTIC=" +
              json.dumps(diagnostic, sort_keys=True), flush=True)
        # A completed original chain cannot be retested as an *open*
        # checkpoint: the pre-ACK inspector should rightly refuse it.
        # Separately attest terminal inode/archive receipts READ-ONLY.
        original_acks = ack_files(generation)
        if original_acks and (retired / "ready.json").is_file():
            terminal_readback = False
            try:
                canary.stopped_receipts(generation, learning, debug_inode)
                terminal_readback = (
                    identity(CONFIG) == config_before and
                    foreign_rules() == rules_before and
                    not canary.PID.is_file() and
                    marker in found.read_bytes().splitlines(keepends=True) and
                    marker in managed.read_bytes().splitlines(keepends=True))
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                terminal_readback = False
            print("S13_C3_NATIVE_TERMINAL_AFTER_STOP_REFUSAL=" +
                  ("ATTESTED" if terminal_readback else "REFUSED"),
                  flush=True)
            print("S13_C3_NATIVE_TERMINAL_FULL_TREE_READONLY=" +
                  json.dumps(run_original_terminal_readonly_probe(generation),
                             sort_keys=True), flush=True)
        else:
            # Read-only original source qualification, under fresh FD9/P2a
            # and the real Config flock; no P1 or ACK call.
            print("S13_C3_NATIVE_CHECKPOINT_SOURCE_PROBE=" +
                  json.dumps(run_original_checkpoint_readonly_probe(generation),
                             sort_keys=True), flush=True)
    require(stop.returncode == 0 and stop.stdout.splitlines()[-2:] == [
                "zapret-api-lifecycle-before-v1:stop:UNKNOWN",
                "zapret-api-lifecycle-v1:stop:stopped"] and
            "native-common-stop-cleanup-resumed=qualified" in stop.stdout.splitlines(),
            "S13_C3_ORIGINAL_SERVICE_STOP_RETRY_REFUSED:rc=" + str(stop.returncode))
    print("S13_C3_NATIVE_REAL_POST_P1_PRE_ACK_STOP_RETRY=PASS", flush=True)
    require(canary.check_process(False) is None and
            canary.committed_id() == generation and
            JOURNAL.is_file() and
            identity(CONFIG) == config_before and
            foreign_rules() == rules_before and
            not runtime.owned_rules() and
            (ACTIVE / "dvtws.args").read_bytes() == argv_before and
            (ACTIVE / "auto-detect-generation.json").read_bytes() == map_before,
            "S13_C3_STOP_CHANGED_CONFIG_WAL_IPFW_OR_OWNER")
    canary.stopped_receipts(generation, learning, debug_inode)
    stopped_journal = JOURNAL.read_bytes()
    final_record = json.loads(stopped_journal)
    require(type(final_record) is dict and
            final_record.get("phase") == "committed" and
            final_record.get("detail", {}).get("id") == generation and
            "stop_cleanup" not in final_record and
            "stop_force" not in final_record,
            "S13_C3_REAL_STOP_DID_NOT_CLOSE_ORIGINAL_WAL")
    require(marker in found.read_bytes().splitlines(keepends=True) and
            marker in managed.read_bytes().splitlines(keepends=True) and
            set(found.read_bytes().splitlines()) ==
                set(owned_before.splitlines()) | {marker.rstrip(b"\n")} and
            set(managed.read_bytes().splitlines()) ==
                set(manual_before.splitlines()) | {marker.rstrip(b"\n")},
            "S13_C3_REAL_STOPPED_P1_FOUND_CAS_MISSING")
    ack_after = ack_files(generation)
    new_acks = sorted(set(ack_after) - set(ack_before))
    require(bool(new_acks) and
            all(ack_after[k] == v for k, v in ack_before.items()),
            "S13_C3_ORIGINAL_ACK_CHAIN_NOT_EXTENDED")
    for key in new_acks:
        row = json.loads(ack_after[key])
        require(row.get("schema") == 3 and
                row.get("kind") == "original-learning-cursor-acked" and
                row.get("generation") == generation and
                row.get("ack_authorized") is False,
                "S13_C3_UNQUALIFIED_ORIGINAL_ACK")
    print("S13_C3_NATIVE_REAL_P2C_PHP_FD4_P1_ACK=PASS", flush=True)

    # Exact same post-Stop original owner must not create a new ACK on a
    # repeated operator Stop, nor write Config, managed files or firewall.
    found_after = found.read_bytes()
    managed_after = managed.read_bytes()
    repeated = subprocess.run([str(canary.SERVICE), "stop"],
                              env=snapshot_only_service_environment(canary),
                              capture_output=True, text=True, timeout=180,
                              check=False)
    repeat_readback = {
        "return_code": repeated.returncode,
        "ack_unchanged": ack_files(generation) == ack_after,
        "found_unchanged": found.read_bytes() == found_after,
        "managed_unchanged": managed.read_bytes() == managed_after,
        "journal_unchanged": JOURNAL.read_bytes() == stopped_journal,
        "config_unchanged": identity(CONFIG) == config_before,
        "foreign_ipfw_unchanged": foreign_rules() == rules_before,
        "owned_ipfw_empty": not runtime.owned_rules(),
        "engine_absent": canary.check_process(False) is None,
    }
    if not (repeat_readback["return_code"] == 0 and
            all(value is True for name, value in repeat_readback.items()
                if name != "return_code")):
        print("S13_C3_NATIVE_REPEATED_STOP_READBACK=" +
              json.dumps(repeat_readback, sort_keys=True), flush=True)
    require(repeat_readback["return_code"] == 0 and
            all(value is True for name, value in repeat_readback.items()
                if name != "return_code"),
            "S13_C3_REPEATED_STOP_NOT_IDEMPOTENT")
    print("S13_C3_NATIVE_REAL_STOPPED_SECOND_STOP_NOOP=PASS", flush=True)
    print("S13_C3_NATIVE_PRIVATE_FSTAT_CHURN=" +
          json.dumps(private_fstat_process_churn_probe(), sort_keys=True), flush=True)



def original_terminal_readonly_probe(generation: str) -> int:
    """Read only terminal original ACK projection, not P1/Stop/cleanup.

    Strictly gated to the disposable native VM and the original lifecycle
    FD9. No queue writer, Config owner, journal writer or mutation.
    """
    native_root()
    require(os.environ.get("ZAPRET2_S13_C3_READONLY_PROBE") == "1" and
            re.fullmatch(r"[0-9a-f]{32}", generation) is not None,
            "S13_C3_TERMINAL_READONLY_UNQUALIFIED")
    import contextlib
    import io
    sys.path.insert(0, "/usr/local/opnsense/scripts/OPNsense/Zapret/backend")
    from shared_apply_operation import (
        SharedApplyOperation, _native_bound_terminal_acked_tree)
    from shared_apply_seal import WORK
    from voice_ipfw_adapter import require_lifecycle_lock
    from auto_detect_minute import native_retired_ready

    known_errors = {
        "original terminal ACK full-tree scope required",
        "original terminal ACK predecessor changed",
        "original terminal ACK writer gid invalid",
        "original terminal ACK owner raced",
        "original terminal ACK projection incomplete",
        "original terminal ACK Found postimage changed",
        "original terminal ACK foreign Found target",
        "original terminal ACK sealed owner changed",
        "original terminal ACK full-tree observation raced",
        "original terminal ACK owner after release changed",
        "historical_learning_unfinished_rollover",
        "historical_learning_unacknowledged_tip",
        "historical_learning_candidate_changed",
        "historical_learning_terminal_receipts_changed",
        "learning_cycle_cursor_predecessor_changed",
        "learning_cycle_ack_not_original_checkpoint",
        "active tree differs from ACK projection",
        "shared Config/release bundle changed after seal",
        "PREVIOUS_FULL_ACTIVE_TREE_CHANGED",
        "PREVIOUS_FULL_SEAL_INVALID",
    }
    try:
        require_lifecycle_lock()
        original = SharedApplyOperation(owner=0).read()
        require(type(original) is dict and
                original.get("phase") == "committed" and
                original.get("detail", {}).get("id") == generation and
                "stop_cleanup" in original and
                "stop_force" not in original,
                "S13_C3_TERMINAL_READONLY_JOURNAL_NOT_PENDING")
        result = {"journal_stop_cleanup": True}
        try:
            full_tree = _native_bound_terminal_acked_tree(
                generation, original["detail"]["candidate"],
                WORK / generation, ACTIVE, 0)
            result["tree"] = (
                "PASS" if type(full_tree) is str and
                re.fullmatch(r"[0-9a-f]{64}", full_tree) else "REFUSED")
        except Exception as exc:
            reason = str(exc)
            result["tree"] = "REFUSED"
            result["reason"] = (
                reason if reason in known_errors else "unclassified")
            name = type(exc).__name__
            result["exception"] = (
                name if re.fullmatch(r"[A-Za-z]{1,64}", name)
                else "unclassified")
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(
                    io.StringIO()):
                ready_rc = native_retired_ready()
            result["ready_rc"] = ready_rc
            result["ready_receipt"] = (
                out.getvalue() == "auto-detect-retire=ready\n")
        except Exception:
            result["ready_rc"] = -1
            result["ready_receipt"] = False
        require_lifecycle_lock()
        require(SharedApplyOperation(owner=0).read() == original,
                "S13_C3_TERMINAL_READONLY_MODIFIED_JOURNAL")
    except Exception:
        result = {"tree": "NOT_AVAILABLE"}
    print("S13_C3_TERMINAL_READONLY=" + json.dumps(result, sort_keys=True),
          flush=True)
    return 0


def run_original_terminal_readonly_probe(generation: str) -> dict:
    # Same original lifecycle FD9 admission as existing checkpoint probe.
    cmd = [
        "/bin/sh", "-c",
        'exec 9</var/run/zapret2-lifecycle.lock; '
        '/usr/bin/lockf -s -t 8 9 && exec "$@"',
        "s13-c3-terminal-readonly",
        "/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh",
        str(Path(__file__).resolve()), "--terminal-probe", generation,
    ]
    env = os.environ.copy()
    env["ZAPRET2_S13_C3_READONLY_PROBE"] = "1"
    run = subprocess.run(cmd, env=env, capture_output=True, text=True,
                         timeout=60, check=False)
    markers = [line.removeprefix("S13_C3_TERMINAL_READONLY=")
               for line in run.stdout.splitlines()
               if line.startswith("S13_C3_TERMINAL_READONLY=")]
    if run.returncode != 0 or len(markers) != 1:
        return {"tree": "NOT_AVAILABLE", "probe_rc": run.returncode}
    try:
        value = json.loads(markers[0])
        return value if type(value) is dict and value.get("tree") in (
            "PASS", "REFUSED", "NOT_AVAILABLE") else {"tree": "INVALID"}
    except (TypeError, ValueError):
        return {"tree": "INVALID"}


def original_checkpoint_readonly_probe(generation: str) -> int:
    """Bounded independent check with genuine FD9/P2a/Config/GUI locks.

    This probe is non-authorizing and may never invoke P1 or ACK. It is
    called only after the unmodified installed service has already failed.
    """
    native_root()
    require(os.environ.get("ZAPRET2_S13_C3_READONLY_PROBE") == "1" and
            re.fullmatch(r"[0-9a-f]{32}", generation) is not None,
            "S13_C3_READONLY_PROBE_NOT_QUALIFIED")
    import fcntl
    import pwd
    sys.path.insert(0, "/usr/local/opnsense/scripts/OPNsense/Zapret/backend")
    from voice_ipfw_adapter import require_lifecycle_lock
    from auto_detect_owner import attest_learning_stopped_generation, WORK
    from auto_detect_queue import DurableInbox
    from auto_detect_storage import ROOT as QUEUE_ROOT, ENGINE_USER
    from auto_detect_destination_commit import DestinationCommit
    from auto_detect_epoch_receipts import EpochReceipts
    from auto_detect_gui_hostlist import AUTO_HOSTLIST, AUTO_LOCK
    from auto_detect_owned_sources import OWNED_ROOT
    from auto_detect_original_v2_model import (
        preview_original_checkpointed_learning_tree_locked,
        _preflight_original_stopped_learning_resume_locked,
    )
    from auto_detect_cursor_chain import (
        CursorChain, _learning_native_records, learning_cycle_checkpoint,
    )
    from auto_detect_fd import probe_stopped_learning_pending_fd
    wire = sys.stdin.buffer.read((8 << 20) + 1)
    model = json.loads(wire) if wire and len(wire) <= (8 << 20) else {}
    manual = model.get("manual_hostlists") if type(model) is dict else None
    exclude = model.get("global_exclude") if type(model) is dict else None
    if (type(manual) is not dict or set(manual) != {"youtube", "user"} or
            any(type(v) is not str for v in manual.values()) or
            type(exclude) is not str):
        manual, exclude = None, None

    def safe(exc: BaseException) -> dict:
        detail = str(exc)
        if not re.fullmatch(r"[a-z0-9_]{1,100}", detail):
            detail = "not_source_defined"
        name = type(exc).__name__
        if not re.fullmatch(r"[A-Za-z]{1,100}", name):
            name = "Unexpected"
        return {"kind": name, "reason": detail}

    try:
        require_lifecycle_lock()
        proof = attest_learning_stopped_generation()
        require(proof.generation == generation,
                "S13_C3_READONLY_GENERATION_CHANGED")
        gid = pwd.getpwnam(ENGINE_USER).pw_gid
        queue = DurableInbox(QUEUE_ROOT, owner_uid=0, writer_gid=gid)
        receipts = EpochReceipts(owner_uid=0, writer_gid=gid)
        writer = DestinationCommit(
            receipts, queue, {
                "auto": AUTO_HOSTLIST,
                "youtube": OWNED_ROOT / "youtube.txt",
                "user": OWNED_ROOT / "user.txt",
            }, AUTO_LOCK)
        with queue.exclusive(existing_only=True):
            fd = os.open(CONFIG, os.O_RDWR | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with writer.exclusive_targets():
                    view = preview_original_checkpointed_learning_tree_locked(
                        writer, proof, WORK / proof.operation_id,
                        config_fd=fd, config_path=CONFIG,
                        owned_root=OWNED_ROOT,
                        attest=attest_learning_stopped_generation,
                        inspect=probe_stopped_learning_pending_fd)
                    result = {
                        "outcome": "PASS",
                        "source_prefix_attested":
                            view.get("source_prefix_attested") is True,
                        "checkpointed": view.get("checkpointed") is True,
                        "commit_authorized":
                            view.get("commit_authorized") is True,
                        "ack_authorized": view.get("ack_authorized") is True,
                    }
                    # Read only: qualify the unchanged original prepared
                    # checkpoint/native receipts and the exact C3 preflight.
                    try:
                        chain = CursorChain(receipts, queue)
                        tip = chain.learning_tip(
                            proof, WORK / proof.operation_id,
                            reclaim_unsealed=False,
                            _projection_targets=writer.targets,
                            _projection_open=True)
                        slot, intent = tip["slot"], tip["intent"]
                        require(slot is not None and intent is not None,
                                "S13_C3_READONLY_ORIGINAL_INTENT_MISSING")
                        checkpoint, _ = learning_cycle_checkpoint(
                            slot, intent, receipts.uid, targets=writer.targets)
                        native_rows = _learning_native_records(
                            slot / "native", intent, receipts.uid)
                        result["native_receipts"] = {
                            "outcome": "PASS",
                            "n_count": len(native_rows),
                            "checkpoint_kind": (
                                "destination-and-cursor-committed"
                                if checkpoint.get("kind") ==
                                    "destination-and-cursor-committed"
                                else "other"),
                        }
                    except Exception as exc:
                        result["native_receipts"] = {
                            "outcome": "REFUSED", **safe(exc)}
                    if manual is not None:
                        try:
                            mode = _preflight_original_stopped_learning_resume_locked(
                                writer, proof, WORK / proof.operation_id,
                                config_fd=fd, config_path=CONFIG,
                                owned_root=OWNED_ROOT,
                                manual_hostlists=manual,
                                global_exclude=exclude,
                                attest=attest_learning_stopped_generation,
                                inspect=probe_stopped_learning_pending_fd,
                                psl=None)
                            result["preflight"] = {
                                "outcome": "PASS",
                                "state": mode if mode in {
                                    "complete-ack-prefix", "prepared-intent",
                                    "partial-p1", "checkpoint",
                                    "empty-progress-before-first-action",
                                    "progress", "rebind"} else "other"}
                        except Exception as exc:
                            result["preflight"] = {
                                "outcome": "REFUSED", **safe(exc)}
                    else:
                        result["preflight"] = {"outcome": "MODEL_UNAVAILABLE"}
            finally:
                os.close(fd)
    except Exception as exc:
        result = {"outcome": "REFUSED", **safe(exc)}
    print("S13_C3_CHECKPOINT_READONLY=" +
          json.dumps(result, sort_keys=True), flush=True)
    return 0


def run_original_checkpoint_readonly_probe(generation: str) -> dict:
    cmd = [
        "/bin/sh", "-c",
        'exec 9</var/run/zapret2-lifecycle.lock; '
        '/usr/bin/lockf -s -t 8 9 && exec "$@"',
        "s13-c3-cold-readonly",
        "/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh",
        str(Path(__file__).resolve()), "--checkpoint-probe", generation,
    ]
    env = os.environ.copy()
    env["ZAPRET2_S13_C3_READONLY_PROBE"] = "1"
    # The original PHP Model is read-only and itself locks Config. Pass
    # only the two manual lists/exclusions in process memory; never log
    # or persist them. This does not grant a second Config writer.
    source_wire = "{}"
    try:
        capture = subprocess.run([
            "/usr/local/bin/php",
            "/usr/local/opnsense/scripts/OPNsense/Zapret/auto_detect_config_snapshot.php",
            "read"], env=env, capture_output=True, text=True,
            timeout=25, check=False)
        if capture.returncode == 0 and len(capture.stdout) <= (8 << 20):
            record = json.loads(capture.stdout)
            if (type(record) is dict and
                    record.get("status") == "read_only_unqualified" and
                    type(record.get("manual_hostlists")) is dict and
                    type(record.get("global_exclude")) is str and
                    set(record["manual_hostlists"]) == {"youtube", "user"}):
                source_wire = json.dumps({
                    "manual_hostlists": record["manual_hostlists"],
                    "global_exclude": record["global_exclude"],
                }, separators=(",", ":"))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    result = subprocess.run(cmd, env=env, input=source_wire,
                            capture_output=True, text=True, timeout=45,
                            check=False)
    markers = [line.removeprefix("S13_C3_CHECKPOINT_READONLY=")
               for line in result.stdout.splitlines()
               if line.startswith("S13_C3_CHECKPOINT_READONLY=")]
    if result.returncode != 0 or len(markers) != 1:
        return {"outcome": "NOT_AVAILABLE", "probe_rc": result.returncode}
    try:
        parsed = json.loads(markers[0])
        if (type(parsed) is not dict or
                parsed.get("outcome") not in {"PASS", "REFUSED"}):
            raise ValueError("unrecognized")
        return parsed
    except (ValueError, TypeError):
        return {"outcome": "INVALID_READBACK"}


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--terminal-probe":
        return original_terminal_readonly_probe(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "--checkpoint-probe":
        return original_checkpoint_readonly_probe(sys.argv[2])
    if sys.argv[1:] == ["--self-test"]:
        class Dummy:
            @staticmethod
            def owner_service_environment():
                return {"TEST_TOKEN": "unchanged",
                        "ZAPRET2_S13_C3_TYPED_DIAGNOSTIC": "1"}
        assert snapshot_only_service_environment(Dummy()) == {
            "TEST_TOKEN": "unchanged",
            "ZAPRET2_S13_C3_TYPED_DIAGNOSTIC": "2"}
        try:
            original_ufs_private_ctime_probe()
        except RuntimeError as exc:
            assert str(exc) == "S13_C3_NOT_DISPOSABLE_NATIVE_OPNSENSE"
        else:
            return 1
        try:
            private_fstat_process_churn_probe()
        except RuntimeError as exc:
            assert str(exc) == "S13_C3_NOT_DISPOSABLE_NATIVE_OPNSENSE"
        else:
            return 1
        original = (Path(__file__).resolve().parents[1] /
            "src/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_original_v2_model.py").read_bytes()
        overlay = render_checkpoint_interrupt(original)
        assert overlay.count(b"learning_disposable_checkpoint_interrupt") == 1
        try:
            render_checkpoint_interrupt(b"pass")
        except RuntimeError as exc:
            assert str(exc) == "S13_C3_CHECKPOINT_INTERRUPT_ANCHOR"
        else:
            return 1
        expected = PRODUCERS / "learning-" / "bad.txt"
        try:
            event(0, HOST, expected)
        except RuntimeError:
            pass
        else:
            return 1
        sample = [
            {"role": "working", "hostlist": "user", "native_number": 3,
             "auto_inbox": str(PRODUCERS / "learning-abc-3.txt")},
            {"role": "learning", "hostlist": "youtube", "native_number": 4,
             "auto_inbox": str(PRODUCERS / "learning-abc-4.txt")},
        ]
        if selected_learning_profile(sample)["hostlist"] != "youtube":
            return 1
        sample.append({
            "role": "learning", "hostlist": "user", "native_number": 5,
            "auto_inbox": str(PRODUCERS / "learning-abc-5.txt")})
        if selected_learning_profile(sample)["hostlist"] != "user":
            return 1
        print("S13_C3_SOURCE_REAL_LEARNING_SELECTION=PASS")
        return 0
    native_root()
    print("S13_C3_ONLY_IN_EXISTING_NATIVE_LIFECYCLE_CANARY", file=sys.stderr)
    return 69


if __name__ == "__main__":
    sys.exit(main())
