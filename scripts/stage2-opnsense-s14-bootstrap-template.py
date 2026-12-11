#!/usr/bin/env python3
"""Qualify stock configd around the disposable CI dependency transaction.

No product files or hooks are changed; never execute on an owner appliance.
A stock failure stops before the expensive package build. One stock daemon
restart is permitted only after an observed post-bootstrap stale-daemon
failure with a working fresh interpreter, in the same disposable guest.
"""
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

STOCK = Path('/usr/local/opnsense/service')
CONFIGCTL = '/usr/local/sbin/configctl'
MODULES = frozenset(('jinja2', 'jinja2.ext', 'markupsafe', 'decimal', '_decimal',
                     'xml', 'xml.etree.ElementTree', '_elementtree', 'pyexpat',
                     'ssl', '_ssl', '_hashlib', 'hashlib', 'cryptography',
                     'ctypes', '_ctypes', 'json', 'zlib', 'bz2', '_bz2',
                     'lzma', '_lzma', 'socket', '_socket', 'unicodedata', 'idna',
                     'modules', 'modules.config', 'modules.template',
                     'modules.addons.template_helpers', 'syslog', 'typing',
                     'typing_extensions', 'collections', 'collections.abc',
                     'enum', 'functools', 'inspect', 're', 'copy', 'datetime',
                     'ipaddress', 'shlex', 'glob', 'traceback', '_datetime',
                     '_typing', 'markupsafe._speedups', 'jinja2.environment',
                     'jinja2.utils', 'jinja2.nodes', 'jinja2.runtime',
                     'jinja2.defaults', 'jinja2.filters', 'jinja2.tests',
                     'jinja2.compiler', 'jinja2.visitor', 'jinja2.parser',
                     'jinja2.lexer', 'jinja2.async_utils', 'jinja2.bccache'))
LIBRARY = re.compile(r'\b(lib(?:ssl|crypto|expat|mpdec|ffi|python3\.13|xml2|z|bz2|lzma|intl|iconv|c|m|thr)\.so(?:\.[0-9]+){0,3})\b')
EXCEPTIONS = frozenset(('ImportError', 'ModuleNotFoundError', 'ParseError',
                        'OSError', 'FileNotFoundError', 'PermissionError',
                        'AttributeError', 'TypeError', 'ValueError', 'RuntimeError'))


def run(args, timeout=30):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           check=False)
        return p.returncode, p.stdout.rstrip('\n'), p.stderr
    except (OSError, subprocess.SubprocessError):
        return -1, '', ''


def reply(rc, output, mode):
    if rc == 0 and ((mode == 'reload' and output == 'OK') or
                    (mode == 'list' and re.search(r'(?m)^OPNsense[/.]Syslog \[[1-9][0-9]*\]$', output))):
        return 'pass'
    if 'Execute error' in output:
        return 'execute-error'
    return 'refused'


def public_module_path(path):
    # Only actual stock code and interpreter/package files are eligible.
    # Do not publish arbitrary filesystem paths or inspect saved Config.
    if not isinstance(path, str) or not path.startswith('/usr/local/'):
        return None
    item = Path(path)
    try:
        resolved = item.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if resolved.is_relative_to(STOCK.resolve()):
        return resolved if resolved.suffix in ('.py', '.so') else None
    if re.fullmatch(r'/usr/local/lib/python[0-9]+\.[0-9]+/(?:[A-Za-z0-9_.+-]+/)*[A-Za-z0-9_.+-]+\.(?:py|so)', str(resolved)):
        return resolved
    return None


def provider_for(path):
    # pkg owns system files; no guessed package origin or version.
    rc, owner, _ = run(['/usr/sbin/pkg', 'which', '-q', str(path)])
    return owner if rc == 0 and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+,-]{0,119}', owner) else 'unknown'


def exception_report(exc, stage='unknown', inspect_providers=False):
    name = getattr(exc, 'name', None)
    message = str(exc)
    library = LIBRARY.search(message) if isinstance(exc, ImportError) else None
    report = {'status': 'refused', 'stage': stage, 'exception': type(exc).__name__
              if type(exc).__name__ in EXCEPTIONS else 'unknown',
              'module': name if name in MODULES else 'unknown',
              'library': library.group(1) if library else 'unknown',
              'undefined_symbol': 'Undefined symbol' in message or 'undefined symbol' in message,
              'shared_object_missing': 'Shared object' in message and 'not found' in message}
    if isinstance(exc, ImportError):
        match = re.search(r"cannot import name '([A-Za-z_][A-Za-z0-9_]{0,79})' from '([A-Za-z_][A-Za-z0-9_.]{0,119})'", message)
        if match and match.group(2) in MODULES:
            report['import_kind'] = 'missing-export'
            report['import_from'] = match.group(2)
            # Symbol is a public Python identifier from a known module only.
            report['import_symbol'] = match.group(1)
        elif 'bad magic number' in message:
            report['import_kind'] = 'bytecode-magic'
        elif 'dynamic module does not define' in message:
            report['import_kind'] = 'extension-init'
        elif isinstance(exc, ModuleNotFoundError):
            report['import_kind'] = 'module-not-found'
        elif 'undefined symbol' in message.lower():
            report['import_kind'] = 'undefined-symbol'
        elif report['shared_object_missing']:
            report['import_kind'] = 'shared-object-missing'
        else:
            report['import_kind'] = 'other'
    if inspect_providers:
        paths = []
        direct = public_module_path(getattr(exc, 'path', None))
        if direct:
            paths.append(direct)
        tb = exc.__traceback__
        while tb:
            path = public_module_path(tb.tb_frame.f_code.co_filename)
            if path and path not in paths:
                paths.append(path)
            tb = tb.tb_next
        report['stock_frames'] = [
            {'file': path.name, 'provider': provider_for(path)}
            for path in paths[-8:]]
    return report


def fresh_interpreter():
    # Keep one original stock import path. Distinguish the actual failing
    # module or constructor; do not assume an incompatible Python branch.
    stage = 'stock-import'
    try:
        sys.path.insert(0, str(STOCK))
        for name in ('xml.etree.ElementTree', 'jinja2', 'jinja2.ext',
                     'modules.config', 'modules.template'):
            stage = name
            importlib.import_module(name)
        from modules import config, template
        stage = 'Template-constructor'
        tmpl = template.Template('/')
        stage = 'Config-load'
        tmpl.set_config(config.Config('/conf/config.xml').get())
        stage = 'module-list'
        if 'OPNsense/Syslog' not in tmpl.list_modules():
            return {'status': 'refused', 'stage': stage,
                    'exception': 'stock-module-not-listed'}
        return {'status': 'pass'}
    except Exception as exc:
        return exception_report(exc, stage, inspect_providers=True)
    finally:
        sys.path.pop(0)


def stock_actions():
    results = {}
    for mode, args in (('list', ['template', 'list']),
                       ('reload', ['template', 'reload', 'OPNsense/Syslog'])):
        rc, output, stderr = run([CONFIGCTL, *args], timeout=45)
        results[mode] = reply(rc, output, mode) if not stderr.strip() else 'refused'
    return results


def passed(result):
    return result == {'list': 'pass', 'reload': 'pass'}


def guard():
    if (os.environ.get('GITHUB_ACTIONS') != 'true' or
            os.environ.get('ZAPRET2_S14_BOOTSTRAP_PROBE') != '1' or
            os.geteuid() != 0 or os.uname().sysname != 'FreeBSD' or
            not STOCK.is_dir()):
        return False
    return run(['/usr/sbin/pkg', 'info', '-e', 'os-zapret2-restyle'])[0] == 1


def main(phase):
    if not guard():
        print('S14_BOOTSTRAP_TEMPLATE=REFUSED:DISPOSABLE_PRISTINE_ONLY')
        return 2
    fresh = fresh_interpreter()
    stock = stock_actions()
    receipt = {'phase': phase, 'fresh_interpreter': fresh, 'stock': stock,
               'plugin_installed': False, 'stock_daemon_restart': False}
    if phase == 'after' and fresh['status'] == 'pass' and not passed(stock):
        # Only the isolated CI guest, after its real dependency update. This
        # does not alter the production hook or excuse a failed installed test.
        receipt['stock_daemon_restart'] = True
        restart_rc, _, _ = run(['/usr/local/etc/rc.d/configd', 'restart'], timeout=30)
        receipt['stock_daemon_restart_rc'] = restart_rc
        if restart_rc == 0:
            stock = stock_actions()
            receipt['stock_after_restart'] = stock
    ok = fresh['status'] == 'pass' and passed(stock)
    receipt['status'] = 'PASS_STOCK_TEMPLATE_BOOTSTRAP' if ok else 'REFUSED_STOCK_TEMPLATE_BOOTSTRAP'
    print('S14_BOOTSTRAP_TEMPLATE=' + json.dumps(receipt, sort_keys=True), flush=True)
    return 0 if ok else 2


def self_test():
    assert reply(0, 'OPNsense/Syslog [4]\nOPNsense/Other [1]', 'list') == 'pass'
    assert reply(0, 'OPNsense/SyslogOther [4]', 'list') == 'refused'
    assert reply(0, 'OK', 'reload') == 'pass'
    assert reply(0, 'Execute error', 'reload') == 'execute-error'
    assert reply(1, 'OK', 'reload') == 'refused'
    result = exception_report(ImportError('Shared object "libcrypto.so.35" not found secret-value', name='_ssl'))
    assert result['library'] == 'libcrypto.so.35' and result['module'] == '_ssl'
    assert result['shared_object_missing'] and 'secret-value' not in json.dumps(result)
    assert exception_report(ImportError('private-secret', name='private.secret'))['module'] == 'unknown'
    report = exception_report(ImportError("cannot import name 'escape' from 'markupsafe' (secret-path)", name='markupsafe'), 'jinja2')
    assert report['import_kind'] == 'missing-export' and report['import_symbol'] == 'escape'
    assert report['import_from'] == 'markupsafe' and report['stage'] == 'jinja2'
    assert 'secret-path' not in json.dumps(report)
    report = exception_report(ImportError("cannot import name 'secret' from 'unknown.private'"))
    assert report['import_kind'] == 'other' and 'secret' not in json.dumps(report)
    assert public_module_path('/conf/config.xml') is None
    assert public_module_path('/tmp/secret.py') is None
    assert not passed({'list': 'pass', 'reload': 'execute-error'})
    print('S14_BOOTSTRAP_TEMPLATE_SELFTEST=PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    elif len(sys.argv) == 2 and sys.argv[1] in ('before', 'after'):
        sys.exit(main(sys.argv[1]))
    else:
        sys.exit(64)
