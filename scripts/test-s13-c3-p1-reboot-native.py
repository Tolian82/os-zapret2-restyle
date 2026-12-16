#!/usr/bin/env python3
"""S13 C3 original P1 WAL after a genuine disposable OPNsense guest reboot.

The pinned opnsense-vm cache-after-prepare two-boot mechanism: prepare writes
private ZFS WAL and SIGKILLs writers on a writable guest; action shuts guest
down and starts a new boot of its persisted qcow2, then tests replay/refusal.
This is NOT an unexpected power-loss test, nor an owner-device operation.
"""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if not sys.platform.startswith("freebsd"):
    print("S13_C3_REBOOT_REFUSED=DISPOSABLE_FREEBSD_ROOT_ONLY", flush=True)
    sys.exit(2)

HERE = Path(__file__).resolve()
spec = importlib.util.spec_from_file_location(
    "p1_zfs_guest", HERE.with_name("test-s13-c3-p1-zfs-native.py"))
if spec is None or spec.loader is None:
    raise RuntimeError("S13_C3_REBOOT_REFUSED=SOURCE_MISSING")
zfs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(zfs)

CASES = ("ready_before_seed", "seed_before_wal", "seeded_before_rename",
         "finished_before_installed", "installed_after_wal")


def scope():
    zfs.require_native()
    sha = os.environ["ZAPRET2_NATIVE_PROJECT_SHA"]
    base = Path("/var/tmp/s13c3-reboot-" + sha[:12])
    pool = "s13rb" + sha[:10]
    return sha, base, pool


def boot_identity():
    result = zfs.call("/sbin/sysctl", "-n", "kern.boottime", timeout=10)
    if not re.search(r"\bsec\s*=\s*\d+", result):
        raise RuntimeError("S13_C3_REBOOT_REFUSED=BOOTTIME_UNKNOWN")
    return result


def record_path(base):
    return base / "original-p1-reboot.json"


def prepare():
    sha, base, pool = scope()
    base.mkdir(mode=0o700)  # Refuse a prior or foreign root.
    image = base / "private-md.img"
    with image.open("xb") as f:
        f.truncate(512 * 1024 * 1024)
    image.chmod(0o600)
    md = zfs.call("/sbin/mdconfig", "-a", "-t", "vnode", "-f", str(image), timeout=20)
    if not re.fullmatch(r"md[0-9]+", md):
        raise RuntimeError("S13_C3_REBOOT_REFUSED=FOREIGN_MD_DEVICE")
    volume = base / "volume"
    zfs.call("/sbin/zpool", "create", "-o", "cachefile=none", "-O", "atime=off",
             "-m", str(volume), pool, "/dev/" + md)
    volume.chmod(0o700)
    if zfs.filesystem(volume) != "zfs":
        raise RuntimeError("S13_C3_REBOOT_REFUSED=NOT_ZFS")
    for case in CASES:
        folder = zfs.setup(volume, case)
        result = subprocess.run([
            sys.executable, str(HERE.with_name("test-s13-c3-p1-zfs-native.py")),
            "--child", case, str(folder)], timeout=35, check=False)
        if result.returncode != -zfs.signal.SIGKILL:
            raise RuntimeError("S13_C3_REBOOT_REFUSED=NO_REAL_PREBOOT_SIGKILL")
    state = {"schema": 1, "sha": sha, "pool": pool,
             "before_boot": boot_identity(), "cases": list(CASES)}
    record_path(base).write_bytes(zfs._canonical(state))
    record_path(base).chmod(0o600)
    os.sync()
    print("S13_C3_REBOOT_PREPARED=ORIGINAL_P1_SIGKILL_WAL_ON_ZFS", flush=True)


def after_reboot():
    sha, base, pool = scope()
    path = record_path(base)
    if (base.is_symlink() or base.stat().st_uid != 0 or
            base.stat().st_mode & 0o022 or path.is_symlink()):
        raise RuntimeError("S13_C3_REBOOT_REFUSED=FOREIGN_PREPARED_ROOT")
    state = json.loads(path.read_bytes())
    if (set(state) != {"schema", "sha", "pool", "before_boot", "cases"} or
            state["schema"] != 1 or state["sha"] != sha or
            state["pool"] != pool or state["cases"] != list(CASES) or
            state["before_boot"] == boot_identity()):
        raise RuntimeError("S13_C3_REBOOT_REFUSED=BOOT_NOT_DISTINCT_OR_WRONG_PLAN")
    print("S13_C3_REBOOT_REAL_GUEST_BOOT=PASS", flush=True)
    image = base / "private-md.img"
    if (image.is_symlink() or not image.is_file() or
            image.stat().st_uid != 0 or image.stat().st_size != 512 * 1024 * 1024):
        raise RuntimeError("S13_C3_REBOOT_REFUSED=FOREIGN_MD_IMAGE")
    md = zfs.call("/sbin/mdconfig", "-a", "-t", "vnode", "-f", str(image), timeout=20)
    if not re.fullmatch(r"md[0-9]+", md):
        raise RuntimeError("S13_C3_REBOOT_REFUSED=FOREIGN_NEW_MD")
    imported = False
    try:
        zfs.call("/sbin/zpool", "import", "-d", "/dev", pool)
        imported = True
        volume = base / "volume"
        if zfs.filesystem(volume) != "zfs":
            raise RuntimeError("S13_C3_REBOOT_REFUSED=POOL_NOT_REMOUNTED")
        for case in CASES:
            result = zfs.check(volume / case, case)
            print("S13_C3_REBOOT_" + case.upper() + "=" + result, flush=True)
        print("S13_C3_REBOOT_P1_NATIVE=PASS_REAL_GUEST_REBOOT_ZFS_WAL", flush=True)
    finally:
        if imported:
            zfs.call("/sbin/zpool", "destroy", pool, timeout=30)
        zfs.call("/sbin/mdconfig", "-d", "-u", md[2:], timeout=20)
        if imported:
            shutil.rmtree(base)


def main():
    if len(sys.argv) != 2:
        raise RuntimeError("S13_C3_REBOOT_REFUSED=ARGUMENTS")
    if sys.argv[1] == "--prepare":
        prepare()
    elif sys.argv[1] == "--after-reboot":
        after_reboot()
    else:
        raise RuntimeError("S13_C3_REBOOT_REFUSED=ARGUMENTS")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError,
            subprocess.TimeoutExpired):
        print("S13_C3_REBOOT_NATIVE=REFUSED", flush=True)
        sys.exit(1)
