#!/usr/bin/env python3
"""Disposable FreeBSD ZFS original P1 WAL-bound barrier SIGKILL fixture.

Only in a root-owned throwaway OPNsense CI VM: a private md-backed ZFS pool,
kill a child at original P1 barrier stages, export/import the pool and
verify durable replay or strict no-ACK refusal. Not installed public Stop,
not actual power loss, and never the owner's device.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
if not sys.platform.startswith("freebsd"):
    print("S13_C3_ZFS_REFUSED=DISPOSABLE_FREEBSD_ROOT_ONLY", flush=True)
    sys.exit(2)
import original_p1_inode_barrier as p1
from auto_detect_epoch_receipts import _canonical

BEFORE = b"youtube.com\nvideo.example.com\n"
AFTER = b"youtube.com\n"
CASES = ("ready_before_seed", "seed_before_wal", "seeded_before_rename",
         "renamed_before_finish", "finished_before_installed",
         "installed_after_wal", "normal")


def require_native():
    if (os.geteuid() != 0 or
            any(os.environ.get(k) not in ("1", "true") for k in (
                "GITHUB_ACTIONS", "ZAPRET2_S13_C3_ZFS_DISPOSABLE",
                "ZAPRET2_NATIVE_BUILD_CI")) or
            not re.fullmatch("[0-9a-f]{40}",
                             os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", ""))):
        raise RuntimeError("S13_C3_ZFS_REFUSED=NATIVE_IDENTITY")


def call(*args, timeout=45):
    return subprocess.run(args, check=True, text=True, capture_output=True,
                          timeout=timeout).stdout.strip()


def filesystem(path):
    rows = call("/bin/df", "-T", str(path), timeout=10).splitlines()
    if len(rows) < 2:
        raise RuntimeError("S13_C3_ZFS_REFUSED=UNVERIFIED_FILESYSTEM")
    return rows[-1].split()[1].lower()


@contextmanager
def disposable_zfs(base):
    name = "s13c3" + uuid.uuid4().hex[:10]
    image = base / "private-md.img"
    with image.open("wb") as f:
        f.truncate(512 * 1024 * 1024)
    image.chmod(0o600)
    mount = base / "volume"
    md = None
    created = False
    try:
        md = call("/sbin/mdconfig", "-a", "-t", "vnode",
                  "-f", str(image), timeout=20)
        if not re.fullmatch("md[0-9]+", md):
            raise RuntimeError("S13_C3_ZFS_REFUSED=FOREIGN_DEVICE")
        # Never -f an unrecognized disk; only this newly allocated md.
        call("/sbin/zpool", "create", "-o", "cachefile=none",
             "-O", "atime=off", "-m", str(mount), name, "/dev/" + md)
        created = True
        mount.chmod(0o700)
        if filesystem(mount) != "zfs":
            raise RuntimeError("S13_C3_ZFS_REFUSED=POOL_NOT_ZFS")
        yield name, mount
    finally:
        if created:
            try:
                call("/sbin/zpool", "destroy", name, timeout=30)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                try:
                    call("/sbin/zpool", "import", "-d", "/dev", name, timeout=30)
                    call("/sbin/zpool", "destroy", name, timeout=30)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    raise RuntimeError("S13_C3_ZFS_REFUSED=POOL_TEARDOWN")
        if md is not None and re.fullmatch("md[0-9]+", md):
            call("/sbin/mdconfig", "-d", "-u", md[2:], timeout=20)


def setup(mount, case):
    folder = mount / case
    managed = folder / "active" / "managed"
    managed.mkdir(parents=True, mode=0o700)
    path = managed / "hostlist-youtube.txt"
    path.write_bytes(BEFORE)
    path.chmod(0o600)
    st = path.lstat()
    row = {"path": str(path), "before": hashlib.sha256(BEFORE).hexdigest(),
           "after": hashlib.sha256(AFTER).hexdigest(),
           "before_device": st.st_dev, "before_inode": st.st_ino,
           "before_ctime_ns": st.st_ctime_ns, "before_mtime_ns": st.st_mtime_ns,
           "before_size": st.st_size}
    (folder / "destination").mkdir(mode=0o700)
    plan = {"schema": 3, "barrier_v1": True, "live": {"youtube": row}}
    (folder / "fixture.json").write_bytes(_canonical(plan))
    return folder


def info(folder):
    plan = json.loads((folder / "fixture.json").read_bytes())
    row = plan["live"]["youtube"]
    return plan, _canonical(plan), folder / "destination", Path(row["path"]), row


def apply(folder):
    plan, raw, journal, _, row = info(folder)
    return p1.apply(journal, plan, raw, "youtube", row, BEFORE, AFTER, os.geteuid())


def kill_at_wal():
    os.kill(os.getpid(), signal.SIGKILL)
    os._exit(93)


def interrupt(folder, case):
    if case == "ready_before_seed":
        with patch.object(p1, "barrier_seed", side_effect=lambda *a: kill_at_wal()):
            apply(folder)
    elif case in ("seed_before_wal", "finished_before_installed",
                  "installed_after_wal"):
        original = p1._write
        phase_to_kill = "seeded" if case == "seed_before_wal" else "installed"
        def cut(journal, name, phase, row, uid):
            if phase == phase_to_kill and case != "installed_after_wal":
                kill_at_wal()
            result = original(journal, name, phase, row, uid)
            if phase == phase_to_kill and case == "installed_after_wal":
                kill_at_wal()
            return result
        with patch.object(p1, "_write", side_effect=cut):
            apply(folder)
    elif case == "seeded_before_rename":
        import auto_detect_destination_commit as destination
        original = destination._replace
        def cut(path, before, after, uid, *, stage_fn=None, expected_identity=None):
            def stage(phase, item, data, meta):
                stage_fn(phase, item, data, meta)
                if phase == "ready":
                    kill_at_wal()  # after durable seeded; before os.replace
            return original(path, before, after, uid, stage_fn=stage,
                            expected_identity=expected_identity)
        with patch.object(destination, "_replace", side_effect=cut):
            apply(folder)
    elif case == "renamed_before_finish":
        with patch.object(p1, "barrier_finish",
                          side_effect=lambda *a: kill_at_wal()):
            apply(folder)
    elif case == "normal":
        apply(folder)
        return
    else:
        raise RuntimeError("S13_C3_ZFS_REFUSED=UNKNOWN_STAGE")
    raise RuntimeError("S13_C3_ZFS_REFUSED=NO_REAL_KILL")


def export_import(pool, mount):
    call("/sbin/zpool", "export", pool)
    call("/sbin/zpool", "import", "-d", "/dev", pool)
    if filesystem(mount) != "zfs":
        raise RuntimeError("S13_C3_ZFS_REFUSED=NOT_REMOUNTED")


def check(folder, case):
    plan, raw, journal, path, row = info(folder)
    if filesystem(path) != "zfs":
        raise RuntimeError("S13_C3_ZFS_REFUSED=NOT_ZFS_TARGET")
    pins = p1.load(journal, plan, raw, os.geteuid())["youtube"]
    complete = {"ready", "seeded", "installed"}
    phases = {"ready_before_seed": {"ready"},
              "seed_before_wal": {"ready"},
              "seeded_before_rename": {"ready", "seeded"},
              "renamed_before_finish": {"ready", "seeded"},
              "finished_before_installed": {"ready", "seeded"},
              "installed_after_wal": complete, "normal": complete}
    if set(pins) != phases[case]:
        raise RuntimeError("S13_C3_ZFS_REFUSED=INVALID_PERSISTED_PHASE")
    if case in ("seed_before_wal", "finished_before_installed"):
        old = (path.read_bytes(), {p.name for p in journal.iterdir()})
        try:
            apply(folder)
        except p1.P1BarrierRefused:
            pass
        else:
            raise RuntimeError("S13_C3_ZFS_REFUSED=UNAUTHORIZED_RECOVERY")
        if (old != (path.read_bytes(), {p.name for p in journal.iterdir()}) or
                (journal / "checkpoint.json").exists()):
            raise RuntimeError("S13_C3_ZFS_REFUSED=FALSE_ACK_OR_MUTATION")
        return "REFUSED_NO_ACK"
    apply(folder)
    after = p1.load(journal, plan, raw, os.geteuid(),
                    checkpoint=True)["youtube"]
    if (set(after) != complete or path.read_bytes() != AFTER or
            any(x.name.startswith(".s10-managed-barrier-")
                for x in folder.iterdir())):
        raise RuntimeError("S13_C3_ZFS_REFUSED=INCOMPLETE_RECOVERY")
    apply(folder)
    return "RECOVERED"


def cross_volume(base, pool):
    foreign = base / "cross"
    managed = foreign / "active" / "managed"
    managed.mkdir(parents=True, mode=0o700)
    call("/sbin/zfs", "create", "-o", f"mountpoint={managed}", pool + "/cross")
    managed.chmod(0o700)
    if (filesystem(foreign) == "zfs" or filesystem(managed) != "zfs" or
            foreign.lstat().st_dev == managed.lstat().st_dev):
        raise RuntimeError("S13_C3_ZFS_REFUSED=CROSS_VOLUME_UNPROVEN")
    path = managed / "hostlist-youtube.txt"
    path.write_bytes(BEFORE)
    path.chmod(0o600)
    st = path.lstat()
    row = {"path": str(path), "before": hashlib.sha256(BEFORE).hexdigest(),
           "after": hashlib.sha256(AFTER).hexdigest(),
           "before_device": st.st_dev, "before_inode": st.st_ino,
           "before_ctime_ns": st.st_ctime_ns, "before_mtime_ns": st.st_mtime_ns,
           "before_size": st.st_size}
    plan = {"schema": 3, "barrier_v1": True, "live": {"youtube": row}}
    journal = foreign / "destination"
    journal.mkdir(mode=0o700)
    try:
        p1.apply(journal, plan, _canonical(plan), "youtube",
                 row, BEFORE, AFTER, os.geteuid())
    except p1.P1BarrierRefused:
        if path.read_bytes() != BEFORE or list(journal.iterdir()):
            raise RuntimeError("S13_C3_ZFS_REFUSED=CROSS_VOLUME_MUTATED")
        return "REFUSED_NO_ACK"
    raise RuntimeError("S13_C3_ZFS_REFUSED=CROSS_VOLUME_ACCEPTED")


def main():
    require_native()
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        case, folder = sys.argv[2], Path(sys.argv[3])
        if case not in CASES or not folder.is_absolute():
            raise RuntimeError("S13_C3_ZFS_REFUSED=INVALID_CHILD")
        interrupt(folder, case)
        return
    if len(sys.argv) != 1:
        raise RuntimeError("S13_C3_ZFS_REFUSED=INVALID_ARGUMENTS")
    with tempfile.TemporaryDirectory(prefix="s13-c3-zfs-", dir="/var/tmp") as d:
        base = Path(d)
        base.chmod(0o700)
        with disposable_zfs(base) as (pool, volume):
            for case in CASES:
                print("S13_C3_ZFS_CASE=" + case, flush=True)
                folder = setup(volume, case)
                cmd = [sys.executable, str(Path(__file__).resolve()), "--child",
                       case, str(folder)]
                result = subprocess.run(cmd, timeout=35, check=False)
                wanted = 0 if case == "normal" else -signal.SIGKILL
                if result.returncode != wanted:
                    raise RuntimeError("S13_C3_ZFS_REFUSED=CHILD_NOT_SIGKILL")
                export_import(pool, volume)
                print("S13_C3_ZFS_" + case.upper() + "=" + check(folder, case),
                      flush=True)
            print("S13_C3_ZFS_CROSS_VOLUME=" + cross_volume(base, pool),
                  flush=True)
            print("S13_C3_ZFS_NATIVE=PASS_REAL_MD_ZFS_SIGKILL_EXPORT_IMPORT",
                  flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError,
            subprocess.TimeoutExpired):
        print("S13_C3_ZFS_NATIVE=REFUSED", flush=True)
        sys.exit(1)
