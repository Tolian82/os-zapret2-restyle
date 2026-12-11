#!/usr/bin/env python3
"""Qualify stock configd around the disposable CI dependency transaction.

No product files or hooks are changed; never execute on an owner appliance.
A stock failure stops before the expensive package build. One stock daemon
restart is permitted only after an observed post-bootstrap stale-daemon
failure with a working fresh interpreter, in the same disposable guest.
"""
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
                     'lzma', '_lzma', 'socket', '_socket', 'unicodedata', 'idna'))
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


def exception_report(exc):
    # Fixed public module names and system-library families only.
    name = getattr(exc, 'name', None)
    message = str(exc)
    library = LIBRARY.search(message) if isinstance(exc, ImportError) else None
    return {'status': 'refused', 'exception': type(exc).__name__
            if type(exc).__name__ in EXCEPTIONS else 'unknown',
            'module': name if name in MODULES else 'unknown',
            'library': library.group(1) if library else 'unknown',
            'undefined_symbol': 'Undefined symbol' in message or 'undefined symbol' in message,
            'shared_object_missing': 'Shared object' in message and 'not found' in message}


def fresh_interpreter():
    try:
        sys.path.insert(0, str(STOCK))
        from modules import config, template
        tmpl = template.Template('/')
        tmpl.set_config(config.Config('/conf/config.xml').get())
        if 'OPNsense/Syslog' not in tmpl.list_modules():
            return {'status': 'refused', 'exception': 'stock-module-not-listed'}
        return {'status': 'pass'}
    except Exception as exc:
        return exception_report(exc)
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
    assert not passed({'list': 'pass', 'reload': 'execute-error'})
    print('S14_BOOTSTRAP_TEMPLATE_SELFTEST=PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    elif len(sys.argv) == 2 and sys.argv[1] in ('before', 'after'):
        sys.exit(main(sys.argv[1]))
    else:
        sys.exit(64)
