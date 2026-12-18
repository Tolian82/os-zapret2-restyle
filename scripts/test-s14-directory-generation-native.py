#!/usr/bin/env python3
"""Disposable native feasibility only. Never grants recovery authority."""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


def generation(info):
    g = getattr(info, 'st_gen', None)
    birth = getattr(info, 'st_birthtime_ns', None)
    if (not stat.S_ISDIR(info.st_mode) or type(g) is not int or
            not 0 < g < 2**64 or type(birth) is not int or not 0 < birth < 2**64):
        raise RuntimeError('S14_DIRECTORY_GENERATION_UNQUALIFIED')
    return (info.st_dev, info.st_ino, g, birth)


def require_native():
    if (not sys.platform.startswith('freebsd') or os.geteuid() != 0 or
            os.uname().machine != 'amd64' or not os.uname().release.startswith('15.') or sys.version_info < (3, 13) or
            os.environ.get('GITHUB_ACTIONS') != 'true' or
            os.environ.get('ZAPRET_P2B_DISPOSABLE') != '1' or
            os.path.lexists('/root/zapret2-ci-tools/universal-v1')):
        raise RuntimeError('S14_DISPOSABLE_NATIVE_REQUIRED')
    def command(args):
        p = subprocess.run(args, capture_output=True, text=True, timeout=5)
        if p.returncode or p.stderr:
            raise RuntimeError('S14_NATIVE_PROBE_COMMAND_REFUSED')
        return p.stdout.strip()
    if command(['/sbin/sysctl', '-n', 'kern.vm_guest']).lower() in ('', 'none', 'unknown'):
        raise RuntimeError('S14_DISPOSABLE_NATIVE_REQUIRED')
    return command


def same_object(before, after):
    # Device numbers can change on remount. Record that separately; do not
    # grant authority to recover across a different device from this test.
    if before[1:] != after[1:]:
        raise RuntimeError('S14_GENERATION_CHANGED_DURING_REMOUNT')
    return before[0] == after[0]


def probe(base, expected_fs, command, remount=None):
    rows = command(['/bin/df', '-T', str(base)]).splitlines()
    if len(rows) != 2 or len(rows[1].split()) < 2 or rows[1].split()[1] != expected_fs:
        raise RuntimeError('S14_FILESYSTEM_UNQUALIFIED')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with tempfile.TemporaryDirectory(prefix='s14-generation-', dir=base) as temp:
        parent = Path(temp)
        root = parent / 'producer'
        root.mkdir()
        for name in ('inbox.txt', 'debug.log', 'worker.lock'):
            (root / name).touch()
        (root / 'pending').mkdir()
        pfd = os.open(parent, flags)
        fd = os.open(root.name, flags, dir_fd=pfd)
        try:
            ppin, pin = generation(os.fstat(pfd)), generation(os.fstat(fd))
            def check():
                if (generation(parent.lstat()) != ppin or generation(os.fstat(pfd)) != ppin or
                        generation(root.lstat()) != pin or generation(os.fstat(fd)) != pin or
                        generation(os.stat(root.name, dir_fd=pfd, follow_symlinks=False)) != pin):
                    raise RuntimeError('S14_GENERATION_CHANGED_DURING_MUTATION')
            check()
            for name in ('inbox.txt', 'debug.log', 'pending', 'worker.lock'):
                if name == 'pending':
                    os.rmdir(name, dir_fd=fd)
                else:
                    os.unlink(name, dir_fd=fd)
                os.fsync(fd)
                check()
        finally:
            os.close(fd)
            os.close(pfd)
        remount_device_stable = None
        if remount is not None:
            # All directory descriptors have been closed. Sync then export/import
            # the fixture-owned pool with its existing tested helper.
            remount()
            if command(['/bin/df', '-T', str(root)]).splitlines()[-1].split()[1] != expected_fs:
                raise RuntimeError('S14_REMOUNT_FILESYSTEM_UNQUALIFIED')
            new_ppin, new_pin = generation(parent.lstat()), generation(root.lstat())
            if list(root.iterdir()):
                raise RuntimeError('S14_REMOUNT_EMPTY_ROOT_CHANGED')
            parent_dev = same_object(ppin, new_ppin)
            root_dev = same_object(pin, new_pin)
            remount_device_stable = parent_dev and root_dev
            # Reopen by name and independently re-observe both exact objects.
            pfd = os.open(parent, flags)
            try:
                fd = os.open(root.name, flags, dir_fd=pfd)
                try:
                    if (generation(os.fstat(pfd)) != new_ppin or
                            generation(os.fstat(fd)) != new_pin):
                        raise RuntimeError('S14_REMOUNT_DESCRIPTOR_MISMATCH')
                finally:
                    os.close(fd)
            finally:
                os.close(pfd)
            pin = new_pin
        root.rmdir()
        reuse = False
        for _ in range(1024):
            root.mkdir()
            try:
                actual = generation(root.lstat())
                if actual == pin:
                    raise RuntimeError('S14_GENERATION_REPLACEMENT_COLLISION')
                if actual[:2] == pin[:2]:
                    if actual[2] == pin[2]:
                        raise RuntimeError('S14_GENERATION_REUSED_WITH_INODE')
                    reuse = True
                    break
            finally:
                root.rmdir()
        print('S14_DIRECTORY_GENERATION=' + json.dumps({'filesystem': expected_fs, 'stable_through_erase': True,
                          'remount_object_stable': True if remount else None,
                          'remount_device_stable': remount_device_stable,
                          'same_inode_reuse_observed': reuse, 'actual_reboot': False,
                          'recovery_authorization': 'NONE'}, sort_keys=True))


def native(expected_fs):
    command = require_native()
    if expected_fs == 'ufs':
        probe('/var/db', 'ufs', command)
        return
    if expected_fs != 'zfs':
        raise RuntimeError('S14_FILESYSTEM_UNQUALIFIED')
    # Reuse the repository's existing private md/ZFS lifecycle, not another
    # disk selection or cleanup mechanism. No import before native admission.
    spec = importlib.util.spec_from_file_location(
        's13_c3_zfs_fixture', Path(__file__).with_name('test-s13-c3-p1-zfs-native.py'))
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.require_native()
    with tempfile.TemporaryDirectory(prefix='s14-generation-zfs-', dir='/var/db') as temp:
        with fixture.disposable_zfs(Path(temp)) as (pool, mount):
            probe(mount, 'zfs', command, lambda: fixture.export_import(pool, mount))
    print('S14_DIRECTORY_GENERATION_ZFS_TEARDOWN=PASS', flush=True)


class GenerationTest(unittest.TestCase):
    def image(self, **kw):
        return SimpleNamespace(**({'st_mode': stat.S_IFDIR | 0o700, 'st_dev': 1,
                                   'st_ino': 2, 'st_gen': 3, 'st_birthtime_ns': 4} | kw))

    def test_exact(self):
        self.assertEqual(generation(self.image()), (1, 2, 3, 4))

    def test_missing_or_invalid_generation(self):
        for g in (None, True, 0, -1, 2**64, '3'):
            with self.subTest(g=g), self.assertRaises(RuntimeError):
                generation(self.image(st_gen=g))

    def test_missing_or_invalid_birth(self):
        for b in (None, True, 0, -1, 2**64, 4.0):
            with self.subTest(b=b), self.assertRaises(RuntimeError):
                generation(self.image(st_birthtime_ns=b))

    def test_wrong_type(self):
        with self.assertRaises(RuntimeError):
            generation(self.image(st_mode=stat.S_IFREG | 0o600))

    def test_reused_inode_is_distinct(self):
        self.assertNotEqual(generation(self.image()), generation(self.image(st_gen=4)))

    def test_remount_device_change_not_mislabeled_stable(self):
        self.assertTrue(same_object((1, 2, 3, 4), (1, 2, 3, 4)))
        self.assertFalse(same_object((1, 2, 3, 4), (9, 2, 3, 4)))

    def test_remount_replacement_refused(self):
        for changed in ((1, 9, 3, 4), (1, 2, 9, 4), (1, 2, 3, 9)):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                same_object((1, 2, 3, 4), changed)


if __name__ == '__main__':
    if sys.argv[1:] in (['--native', 'ufs'], ['--native', 'zfs']):
        native(sys.argv[2])
    elif sys.argv[1:] == ['--self-test']:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    else:
        raise SystemExit('usage: --self-test | --native ufs|zfs')
