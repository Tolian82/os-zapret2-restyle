#!/usr/bin/env python3
"""Package-only qualification; no plugin build, install or runtime test."""
import hashlib
import json
import os
import pathlib
import re
import selectors
import stat
import subprocess
import sys
import tempfile
import time

PKG = '/usr/local/sbin/pkg-static'
REPO = 'OPNsense'
FINGERPRINTS = '/usr/local/etc/pkg/fingerprints/OPNsense'
URL = ('https://mirror.level66.services/opnsense-dist/'
       'FreeBSD:15:amd64/26.7/MINT/26.7.10/latest')
EXPECTED = {'pkg': '2.8.4_1,1', 'git': '2.56.1', 'ca_root_nss': '3.134',
            'jq': '1.8.2', 'gmake': '4.4.1', 'pkgconf': '3.0.9,1',
            'luajit': '2.1.0.20260908', 'p5-Error': '0.17031'}
DEPENDENCIES = ('git', 'ca_root_nss', 'jq', 'gmake', 'pkgconf', 'luajit')
NEW = ('git', 'gmake', 'luajit', 'p5-Error', 'pkgconf')
PROMPT = b'Proceed with this action? [y/N]: '
LIMIT = 1048576


def environment():
    return dict(os.environ, LC_ALL='C', ASSUME_ALWAYS_YES='NO', DEFAULT_ALWAYS_YES='NO')


def command(args):
    if 'install' in args or '-y' in args:
        raise RuntimeError('package mutations require the separate guarded transaction')
    p = subprocess.run([PKG, *args], stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, timeout=120, check=False, env=environment())
    if p.stderr:
        print(p.stderr, file=sys.stderr, end='')
    if p.returncode:
        raise RuntimeError(f'{args[0]} rc={p.returncode}: {p.stdout}')
    return p.stdout


def inventory(run):
    rows = [line.split('|') for line in run(['query', '-a', '%n|%v|%o|%R|%a']).splitlines()]
    if not rows or any(len(row) != 5 or not row[0] or not row[1] for row in rows):
        raise RuntimeError('invalid installed inventory')
    result = {row[0]: tuple(row[1:]) for row in rows}
    if len(result) != len(rows):
        raise RuntimeError('duplicate installed package')
    return result


def catalogue(run, options):
    print(run([*options, 'update', '-f', '-r', REPO]), end='')
    for name, version in EXPECTED.items():
        actual = run([*options, 'rquery', '-U', '-r', REPO, '%n|%v|%R', name]).strip()
        if actual != f'{name}|{version}|{REPO}':
            raise RuntimeError(f'catalogue mismatch for {name}: {actual!r}')
    print('G07_ARCHIVE_CATALOGUE_VERSIONS=PASS', flush=True)


def check_prompt(data, phase):
    if (len(data) > LIMIT or not data.endswith(PROMPT) or data.count(PROMPT) != 1
            or any(c in data for c in (b'\x00', b'\x1b', b'\r'))):
        raise RuntimeError('missing or repeated default-no prompt')
    lines = [line for line in data[:-len(PROMPT)].decode('utf-8').splitlines() if line.strip()]
    if phase == 'bootstrap':
        if lines and lines[0] == 'New version of pkg detected; it needs to be installed first.':
            lines.pop(0)
        wanted = ['The following 1 package(s) will be affected (of 0 checked):',
                  'Installed packages to be UPGRADED:', '\tpkg: 2.3.1_1 -> 2.8.4_1,1',
                  'Number of packages to be upgraded: 1']
    elif phase == 'dependencies':
        wanted = ['The following 6 package(s) will be affected (of 0 checked):',
                  'New packages to be INSTALLED:',
                  *[f'\t{name}: {EXPECTED[name]}' for name in NEW],
                  'Installed packages to be UPGRADED:', '\tca_root_nss: 3.124 -> 3.134',
                  'Number of packages to be installed: 5', 'Number of packages to be upgraded: 1']
    else:
        raise RuntimeError('unknown phase')
    # pkg -r may omit its repo suffix. No other repository suffix is accepted.
    normalized = [line.removesuffix(' [OPNsense]') if line.startswith('\t') else line for line in lines]
    if normalized[:len(wanted)] != wanted:
        raise RuntimeError('transaction plan does not match exact historical package set')
    footer = normalized[len(wanted):]
    if len(footer) > 2 or any(not re.fullmatch(
            r'(?:The operation will free [0-9.]+ [KMGT]?i?B\.|The process will (?:require|free) [0-9.]+ [KMGT]?i?B(?: more)? space\.|[0-9.]+ [KMGT]?i?B to be downloaded\.)', line)
            for line in footer):
        raise RuntimeError('unexpected plan footer')


def transaction(options, phase):
    if phase not in ('bootstrap', 'dependencies'):
        raise RuntimeError('unknown phase')
    packages = ('pkg',) if phase == 'bootstrap' else DEPENDENCIES
    proc = subprocess.Popen([PKG, *options, 'install', '-U', '-r', REPO, *packages],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=environment(), start_new_session=True)
    buf = bytearray()
    approved = False
    deadline = time.monotonic() + 180
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not sel.select(remaining):
                    raise RuntimeError('package transaction timed out')
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
                buf.extend(chunk)
                if len(buf) > LIMIT:
                    raise RuntimeError('package output exceeded limit')
                if approved and buf.count(b'Proceed with this action?') > 1:
                    raise RuntimeError('recomputed plan refused; guest must be discarded')
                if not approved and PROMPT in buf:
                    check_prompt(bytes(buf), phase)
                    proc.stdin.write(b'y\n')
                    proc.stdin.flush()
                    proc.stdin.close()
                    approved = True
            rc = proc.wait(timeout=max(0.1, deadline-time.monotonic()))
        # pkg 2.3.1 EX_NEEDRESTART=4 is admitted only at bootstrap;
        # caller must still verify the installed version and entire inventory.
        if not approved or rc not in ((0, 4) if phase == 'bootstrap' else (0,)):
            raise RuntimeError(f'{phase} unconfirmed; rc={rc}; guest must be discarded')
        print(f'G07_ARCHIVE_{phase.upper()}_TRANSACTION_RC={rc}', flush=True)
    finally:
        if not proc.stdin.closed:
            proc.stdin.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


def check_initial(before):
    for name, version in {'pkg': '2.3.1_1', 'ca_root_nss': '3.124', 'jq': EXPECTED['jq']}.items():
        if before.get(name, (None,))[0] != version:
            raise RuntimeError(f'unexpected initial version: {name}')
    if before['pkg'][1] != 'ports-mgmt/pkg' or before['pkg'][3] != '0':
        raise RuntimeError('unexpected initial pkg origin or automatic flag')
    if any(name in before for name in NEW):
        raise RuntimeError('expected fresh guest without build dependencies')


def check_delta(before, after, phase):
    changed = {'pkg'} if phase == 'bootstrap' else {'ca_root_nss', *NEW}
    if {k: v for k, v in before.items() if k not in changed} != {
            k: v for k, v in after.items() if k not in changed}:
        raise RuntimeError('unrelated installed package metadata changed')
    for name in changed:
        row = after.get(name)
        if not row or row[0] != EXPECTED[name] or row[2] != REPO:
            raise RuntimeError(f'expected installed version/repository missing: {name}')
        if phase == 'bootstrap' and name == 'pkg':
            previous = before.get(name)
            if (not previous or previous[0] != '2.3.1_1' or
                    previous[1] != 'ports-mgmt/pkg' or previous[3] != '0' or
                    row[1] != 'opnsense/pkg' or row[3] != '0'):
                raise RuntimeError('unexpected pkg origin transition or automatic flag')
            print('G07_ARCHIVE_PKG_ORIGIN_TRANSITION=PASS', flush=True)
            continue
        if name in before and (row[1] != before[name][1] or row[3] != before[name][3]):
            previous = before[name]
            print(f'G07_ARCHIVE_METADATA_DRIFT package={name} '
                  f'origin_before={previous[1]!r} origin_after={row[1]!r} '
                  f'automatic_before={previous[3]!r} automatic_after={row[3]!r}', flush=True)
            raise RuntimeError(f'origin or automatic flag changed: {name}')
    print(f'G07_ARCHIVE_{phase.upper()}_INVENTORY=PASS', flush=True)


def qualify(run, apply, directory):
    config = pathlib.Path(directory) / 'OPNsense.conf'
    config.write_text('OPNsense: {\n'
                      f'  fingerprints: "{FINGERPRINTS}",\n'
                      f'  url: "{URL}",\n'
                      '  signature_type: "fingerprints",\n'
                      '  priority: 11,\n  enabled: yes\n}\n', encoding='utf-8')
    options = ['-R', str(directory), '-o', 'REPO_AUTOUPDATE=false']
    before = inventory(run)
    check_initial(before)
    catalogue(run, options)
    if inventory(run) != before:
        raise RuntimeError('installed inventory changed during catalogue update')
    apply(options, 'bootstrap')
    boot = inventory(run)
    check_delta(before, boot, 'bootstrap')
    # New pkg may require its own catalogue schema. Re-verify signed catalogue.
    catalogue(run, options)
    if inventory(run) != boot:
        raise RuntimeError('installed inventory changed during upgraded catalogue update')
    apply(options, 'dependencies')
    check_delta(boot, inventory(run), 'dependencies')


def catalogue_snapshot(options, *, refresh=False, scoped_env=None):
    # Match the ordinary pkg executable used by downstream queries, not pkg-static.
    args = ['pkg', *options, 'rquery', *([] if refresh else ['-U']),
            '-r', REPO, '%n|%o|%v']
    env = environment()
    if scoped_env is not None:
        env.update(scoped_env)
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=120, check=False, env=env)
    if p.returncode:
        return {'rc': p.returncode}
    rows = {}
    for line in p.stdout.splitlines():
        fields = line.strip().split('|')
        if len(fields) != 3 or not all(fields) or fields[0] in rows:
            raise RuntimeError('invalid catalogue snapshot')
        rows[fields[0]] = '|'.join(fields)
    canonical = '\n'.join(sorted(rows.values())) + '\n'
    return {'rc': 0, 'count': len(rows),
            'sha256': hashlib.sha256(canonical.encode()).hexdigest(),
            'gmake': rows.get('gmake')}


def observe_catalogue(label, options, *, refresh=False, scoped_env=None):
    print('G07_CATALOGUE_SNAPSHOT_BEGIN ' + label, flush=True)
    snapshot = catalogue_snapshot(options, refresh=refresh, scoped_env=scoped_env)
    print('G07_CATALOGUE_SNAPSHOT ' + label + ' ' + json.dumps(snapshot, sort_keys=True), flush=True)
    return snapshot


def verify_context(directory):
    # Compare explicit and inherited settings only, within the temporary scope.
    archive = observe_catalogue('archive', ['-R', directory, '-o', 'REPO_AUTOUPDATE=false'])
    if (archive.get('rc') != 0 or archive.get('count') != 940 or
            archive.get('gmake') != 'gmake|devel/gmake|4.4.1' or
            archive.get('sha256') != '73682e34f3ad8a8c8538d9991db3743ea1b540c0d6a7b9d47e57cb5820f111c7'):
        raise RuntimeError('qualified archive snapshot changed')
    scoped_env = {'REPOS_DIR': directory, 'REPO_AUTOUPDATE': 'false'}
    for label, refresh in (('inherited_cached', False), ('inherited_ordinary', True)):
        observed = observe_catalogue(label, [], refresh=refresh, scoped_env=scoped_env)
        if observed != archive:
            raise RuntimeError('inherited repository context differs: ' + label)
    print('G07_CATALOGUE_CONTEXT=PASS', flush=True)


def qualify_context(directory):
    qualify(command, transaction, directory)
    installed = inventory(command)
    verify_context(directory)
    if inventory(command) != installed:
        raise RuntimeError('installed inventory changed during catalogue observation')


def checked_handoff_directory(value):
    # The disposable guest shell owns this directory and its cleanup.
    directory = pathlib.Path(value)
    if (str(directory) != value or directory.parent != pathlib.Path('/tmp') or
            not re.fullmatch(r'g07-archive\.[A-Za-z0-9]{8}', directory.name)):
        raise RuntimeError('invalid handoff directory path')
    metadata = directory.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o700 or
            metadata.st_uid != os.geteuid() or any(directory.iterdir())):
        raise RuntimeError('handoff directory must be private, owned and empty')
    return str(directory)


def main():
    if not sys.platform.startswith('freebsd') or os.environ.get('GITHUB_ACTIONS') != 'true':
        raise RuntimeError('disposable FreeBSD CI only')
    if not (pathlib.Path(FINGERPRINTS) / 'trusted').is_dir():
        raise RuntimeError('stock OPNsense trusted fingerprint directory missing')
    args = sys.argv[1:]
    if not args:
        with tempfile.TemporaryDirectory(prefix='g07-archive-') as directory:
            qualify_context(directory)
    elif len(args) == 2 and args[0] == '--handoff-dir':
        qualify_context(checked_handoff_directory(args[1]))
    else:
        raise RuntimeError('unsupported qualification mode')
    print('G07_CATALOGUE_CONTEXT_COMPLETE; NO_PRODUCT_TEST', flush=True)
    return 78  # deliberate non-success: not a functional G07 acceptance


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, UnicodeError, subprocess.SubprocessError) as error:
        print(f'G07_ARCHIVE_PACKAGE_ONLY_REFUSED: {error}', file=sys.stderr)
        sys.exit(1)
