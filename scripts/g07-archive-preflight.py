#!/usr/bin/env python3
"""Diagnostic-only package catalogue/plan inspection in a disposable CI VM.
Does not install packages or authorize a later installation.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

PKG = '/usr/local/sbin/pkg-static'
REPO = 'OPNsense'
FINGERPRINTS = '/usr/local/etc/pkg/fingerprints/OPNsense'
URL = ('https://mirror.level66.services/opnsense-dist/'
       'FreeBSD:15:amd64/26.7/MINT/26.7.10/latest')
EXPECTED = {'pkg': '2.8.4_1,1', 'git': '2.56.1', 'ca_root_nss': '3.134',
            'jq': '1.8.2', 'gmake': '4.4.1', 'pkgconf': '3.0.9,1',
            'luajit': '2.1.0.20260908', 'p5-Error': '0.17031'}
DEPENDENCIES = ('git', 'ca_root_nss', 'jq', 'gmake', 'pkgconf', 'luajit')


def command(args):
    # Never allow affirmative mode for a real installation. Only the two
    # fixed diagnostic dry-runs may use -y, with -n and -U mandatory.
    if 'install' in args or '-y' in args:
        if (len(args) < 11 or args[0] != '-R' or args[2:10] !=
                ['-o', 'REPO_AUTOUPDATE=false', 'install', '-n', '-U', '-y', '-r', REPO]
                or tuple(args[10:]) not in (('pkg',), DEPENDENCIES)):
            raise RuntimeError('unsupported diagnostic package command')
    p = subprocess.run([PKG, *args], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, timeout=120, check=False,
                       env=dict(os.environ, LC_ALL='C',
                                ASSUME_ALWAYS_YES='NO', DEFAULT_ALWAYS_YES='NO'))
    if p.stderr:
        print(p.stderr, file=sys.stderr, end='')
    if p.returncode:
        raise RuntimeError(f'{args[0]} rc={p.returncode}: {p.stdout}')
    return p.stdout


def dry_run(run, options, packages):
    if tuple(packages) not in (('pkg',), DEPENDENCIES):
        raise RuntimeError('unsupported diagnostic package plan')
    # pkg 2.3.1 assigns rc=yes before the dry-run break and returns 1
    # if yes is false. -n still exits before pkg_jobs_apply; -U disables
    # repository refresh. No real install is admitted by command().
    return run([*options, 'install', '-n', '-U', '-y', '-r', REPO, *packages])


def inventory(run):
    lines = run(['query', '-a', '%n|%v|%o|%R|%a']).splitlines()
    if not lines or any(len(row.split('|')) != 5 for row in lines):
        raise RuntimeError('invalid installed inventory')
    names = [row.split('|')[0] for row in lines]
    if len(set(names)) != len(names):
        raise RuntimeError('duplicate installed package')
    return sorted(lines)


def inspect(run, directory):
    config = pathlib.Path(directory) / 'OPNsense.conf'
    config.write_text('OPNsense: {\n'
                      f'  fingerprints: "{FINGERPRINTS}",\n'
                      f'  url: "{URL}",\n'
                      '  signature_type: "fingerprints",\n'
                      '  priority: 11,\n  enabled: yes\n}\n', encoding='utf-8')
    options = ['-R', str(directory), '-o', 'REPO_AUTOUPDATE=false']
    before = inventory(run)
    try:
        print(run([*options, 'update', '-f', '-r', REPO]), end='')
        for name, version in EXPECTED.items():
            actual = run([*options, 'rquery', '-r', REPO, '%n|%v|%R', name]).strip()
            if actual != f'{name}|{version}|{REPO}':
                raise RuntimeError(f'catalogue mismatch for {name}: {actual!r}')
        print('G07_ARCHIVE_CATALOGUE_VERSIONS=PASS')
        print('G07_ARCHIVE_BOOTSTRAP_PLAN_BEGIN')
        print(dry_run(run, options, ('pkg',)), end='')
        print('G07_ARCHIVE_BOOTSTRAP_PLAN_END')
        print('G07_ARCHIVE_OLD_PKG_DEPENDENCY_PLAN_BEGIN')
        print(dry_run(run, options, DEPENDENCIES), end='')
        print('G07_ARCHIVE_OLD_PKG_DEPENDENCY_PLAN_END')
    finally:
        if inventory(run) != before:
            raise RuntimeError('installed inventory changed during diagnostic')
        print('G07_ARCHIVE_INSTALLED_INVENTORY_UNCHANGED=PASS')


def main():
    if not sys.platform.startswith('freebsd') or os.environ.get('GITHUB_ACTIONS') != 'true':
        raise RuntimeError('disposable FreeBSD CI only')
    if not (pathlib.Path(FINGERPRINTS) / 'trusted').is_dir():
        raise RuntimeError('stock OPNsense trusted fingerprint directory missing')
    with tempfile.TemporaryDirectory(prefix='g07-archive-') as directory:
        inspect(command, directory)
    print('G07_ARCHIVE_DIAGNOSTIC_COMPLETE: NO_INSTALL; ACK_RELOAD_NOT_RUN')
    return 78  # deliberate non-success: this is not a functional G07 acceptance


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'G07_ARCHIVE_DIAGNOSTIC_REFUSED: {error}', file=sys.stderr)
        sys.exit(1)
