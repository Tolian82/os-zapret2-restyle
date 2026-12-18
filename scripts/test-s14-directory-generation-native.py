#!/usr/bin/env python3
"""Disposable native feasibility only. Never grants recovery authority."""
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


def basic(info):
    g = getattr(info, 'st_gen', None)
    if (not stat.S_ISDIR(info.st_mode) or type(g) is not int or not 0 < g < 2**64):
        raise RuntimeError('S14_DIRECTORY_GENERATION_UNQUALIFIED')
    return (info.st_dev, info.st_ino, g)


def generation(info, raw):
    # CPython 3.13 BSD exposes only float st_birthtime. stat(1) formats
    # seconds and nanoseconds separately; never round through a float.
    m = re.fullmatch(rb'([0-9]{1,20}) ([0-9]{1,20}) ([0-9]{1,20}) ([0-9]{1,11})\.([0-9]{9})\n', raw)
    if not m:
        raise RuntimeError('S14_NATIVE_STAT_FORMAT_REFUSED')
    dev, ino, gen, sec, ns = map(int, m.groups())
    birth = sec * 10**9 + ns
    if not (0 < sec and 0 < birth < 2**64):
        raise RuntimeError('S14_NATIVE_BIRTH_UNQUALIFIED')
    if (dev, ino, gen) != basic(info):
        raise RuntimeError('S14_NATIVE_STAT_PYTHON_MISMATCH')
    return (dev, ino, gen, birth)


def descriptor_generation(fd):
    before = os.fstat(fd)
    # No pathname operands: FreeBSD stat(1) calls fstat(STDIN_FILENO).
    result = subprocess.run(['/usr/bin/stat', '-f', '%Ud %Ui %Uv %.9FB'],
                            stdin=fd, capture_output=True, timeout=5,
                            env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'})
    if result.returncode or result.stderr:
        raise RuntimeError('S14_NATIVE_STAT_COMMAND_REFUSED')
    pin = generation(before, result.stdout)
    if generation(os.fstat(fd), result.stdout) != pin:
        raise RuntimeError('S14_NATIVE_STAT_DESCRIPTOR_CHANGED')
    return pin


def path_generation(path, *, dir_fd=None):
    before = basic(os.stat(path, dir_fd=dir_fd, follow_symlinks=False))
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
    try:
        pin = descriptor_generation(fd)
        if pin[:3] != before or basic(os.stat(path, dir_fd=dir_fd, follow_symlinks=False)) != before:
            raise RuntimeError('S14_NATIVE_STAT_PATH_CHANGED')
        return pin
    finally:
        os.close(fd)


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
            ppin, pin = descriptor_generation(pfd), descriptor_generation(fd)
            def check():
                if (path_generation(parent) != ppin or descriptor_generation(pfd) != ppin or
                        path_generation(root) != pin or descriptor_generation(fd) != pin or
                        path_generation(root.name, dir_fd=pfd) != pin):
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
            new_ppin, new_pin = path_generation(parent), path_generation(root)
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
                    if (descriptor_generation(pfd) != new_ppin or
                            descriptor_generation(fd) != new_pin):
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
                actual = path_generation(root)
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
                                   'st_ino': 2, 'st_gen': 3} | kw))

    def test_exact(self):
        self.assertEqual(generation(self.image(), b'1 2 3 1700000000.000000004\n'), (1, 2, 3, 1700000000000000004))

    def test_missing_or_invalid_generation(self):
        for g in (None, True, 0, -1, 2**64, '3'):
            with self.subTest(g=g), self.assertRaises(RuntimeError):
                generation(self.image(st_gen=g), b'1 2 3 1700000000.000000004\n')

    def test_missing_or_invalid_birth(self):
        for raw in (b'', b'1 2 3 0.000000000\n', b'1 2 3 -1.000000000\n',
                    b'1 2 3 1700000000.4\n', b'1 2 3 1700000000.000000004\nextra',
                    b'1 2 3 99999999999.999999999\n'):
            with self.subTest(raw=raw), self.assertRaises(RuntimeError):
                generation(self.image(), raw)

    def test_wrong_type(self):
        with self.assertRaises(RuntimeError):
            generation(self.image(st_mode=stat.S_IFREG | 0o600), b'1 2 3 1700000000.000000004\n')

    def test_reused_inode_is_distinct(self):
        self.assertNotEqual(generation(self.image(), b'1 2 3 1700000000.000000004\n'),
                            generation(self.image(st_gen=4), b'1 2 4 1700000000.000000004\n'))

    def test_exact_nanoseconds_not_float(self):
        a = generation(self.image(), b'1 2 3 1700000000.000000004\n')
        b = generation(self.image(), b'1 2 3 1700000000.000000005\n')
        self.assertEqual(b[3] - a[3], 1)

    def test_stat_python_cross_check(self):
        for raw in (b'9 2 3 1700000000.000000004\n', b'1 9 3 1700000000.000000004\n',
                    b'1 2 9 1700000000.000000004\n'):
            with self.subTest(raw=raw), self.assertRaises(RuntimeError):
                generation(self.image(), raw)

    def test_descriptor_native_stat_no_path(self):
        raw = b'1 2 3 1700000000.000000004\n'
        with mock.patch.object(os, 'fstat', return_value=self.image()) as fstat, \
                mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, raw, b'')) as run:
            self.assertEqual(descriptor_generation(7), (1, 2, 3, 1700000000000000004))
        self.assertEqual(fstat.call_count, 2)
        self.assertEqual(run.call_args.args[0], ['/usr/bin/stat', '-f', '%Ud %Ui %Uv %.9FB'])
        self.assertEqual(run.call_args.kwargs['stdin'], 7)

    def test_descriptor_failure_and_drift_refused(self):
        raw = b'1 2 3 1700000000.000000004\n'
        for rc, stderr in ((1, b''), (0, b'warning')):
            with mock.patch.object(os, 'fstat', return_value=self.image()), \
                    mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], rc, raw, stderr)), \
                    self.assertRaises(RuntimeError):
                descriptor_generation(7)
        with mock.patch.object(os, 'fstat', side_effect=[self.image(), self.image(st_gen=4)]), \
                mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, raw, b'')), \
                self.assertRaises(RuntimeError):
            descriptor_generation(7)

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
