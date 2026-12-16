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


def xml_probe():
    # Separate fresh processes; ElementTree can mask the original C-extension
    # ImportError by attempting its pure Python parser. No saved Config read.
    probes = (
        ('pyexpat', "import pyexpat; assert pyexpat.ParserCreate()"),
        ('_elementtree', "import _elementtree"),
        ('xml-parse', "import xml.etree.ElementTree as E; assert E.fromstring('<probe/>').tag == 'probe'"),
    )
    result = {}
    for name, code in probes:
        rc, _, stderr = run([sys.executable, '-I', '-B', '-c', code])
        kind = 'pass' if rc == 0 else 'refused'
        if rc != 0:
            if 'pyexpat version is incompatible' in stderr:
                kind = 'expat-version-incompatible'
            elif 'undefined symbol' in stderr.lower():
                kind = 'undefined-symbol'
            elif 'Shared object' in stderr and 'not found' in stderr:
                kind = 'shared-object-missing'
            elif 'ImportError' in stderr or 'ModuleNotFoundError' in stderr:
                kind = 'import-error'
        result[name] = kind
    return result


def expat_record(output):
    rows = output.splitlines()
    if len(rows) != 1:
        return None
    parts = rows[0].split('|')
    if (len(parts) != 3 or parts[0] != 'expat' or
            parts[2] != 'textproc/expat2' or
            not re.fullmatch(r'[0-9][A-Za-z0-9_.+,]{0,39}', parts[1])):
        return None
    return {'name': parts[0], 'version': parts[1], 'origin': parts[2]}


def expat_facts():
    # Native package metadata is the authority for the provider and version.
    branch = f'{sys.version_info.major}{sys.version_info.minor}'
    rc, deps, _ = run(['/usr/sbin/pkg', 'query', '%dn|%do', 'python' + branch])
    declared = rc == 0 and 'expat|textproc/expat2' in deps.splitlines()
    rc, installed, _ = run(['/usr/sbin/pkg', 'query', '%n|%v|%o', 'expat'])
    rc2, remote, _ = run(['/usr/sbin/pkg', 'rquery', '-r', 'OPNsense', '%n|%v|%o', 'expat'])
    local = expat_record(installed) if rc == 0 else None
    target = expat_record(remote) if rc2 == 0 else None
    newer = False
    if local and target:
        compare_rc, order, _ = run(['/usr/sbin/pkg', 'version', '-t',
                                    local['version'], target['version']])
        newer = compare_rc == 0 and order == '<'
    return {'declared_python_dependency': declared, 'installed': local,
            'official_candidate': target, 'official_candidate_newer': newer}


def repair_eligible(probe, facts):
    return (probe.get('xml-parse') != 'pass' and
            (probe.get('pyexpat') != 'pass' or probe.get('_elementtree') != 'pass') and
            facts.get('declared_python_dependency') is True and
            facts.get('official_candidate_newer') is True)


def repair_xml_provider():
    if not guard():
        print('S14_XML_PROVIDER_REPAIR=REFUSED:DISPOSABLE_PRISTINE_ONLY')
        return 2
    probes = xml_probe()
    facts = expat_facts()
    receipt = {'before': probes, 'provider_before': facts,
               'plugin_installed': False, 'pkg_transaction': False}
    if not repair_eligible(probes, facts):
        receipt['status'] = 'REFUSED_UNPROVEN_XML_PROVIDER_DRIFT'
        print('S14_XML_PROVIDER_REPAIR=' + json.dumps(receipt, sort_keys=True))
        return 2
    # A single targeted official package-manager transaction in disposable CI.
    # No old Python pin, forced install, external repository or file override.
    receipt['pkg_transaction'] = True
    rc, _, _ = run(['/usr/sbin/pkg', 'install', '-y', '-r', 'OPNsense', 'expat'],
                   timeout=180)
    receipt['pkg_rc'] = rc
    receipt['after'] = xml_probe()
    receipt['provider_after'] = expat_facts()
    ok = (rc == 0 and all(value == 'pass' for value in receipt['after'].values())
          and receipt['provider_after']['installed'] == facts['official_candidate'])
    receipt['status'] = 'PASS_XML_PROVIDER_REFRESH' if ok else 'REFUSED_XML_PROVIDER_REFRESH'
    print('S14_XML_PROVIDER_REPAIR=' + json.dumps(receipt, sort_keys=True), flush=True)
    return 0 if ok else 2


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
    probes = xml_probe()
    receipt = {'phase': phase, 'fresh_interpreter': fresh, 'stock': stock,
               'plugin_installed': False, 'stock_daemon_restart': False,
               'xml_probe': probes, 'expat_provider': expat_facts()}
    if phase == 'after' and fresh['status'] == 'pass' and not passed(stock):
        # Only the isolated CI guest, after its real dependency update. This
        # does not alter the production hook or excuse a failed installed test.
        receipt['stock_daemon_restart'] = True
        restart_rc, _, _ = run(['/usr/local/etc/rc.d/configd', 'restart'], timeout=30)
        receipt['stock_daemon_restart_rc'] = restart_rc
        if restart_rc == 0:
            stock = stock_actions()
            receipt['stock_after_restart'] = stock
    ok = (fresh['status'] == 'pass' and passed(stock) and
          all(value == 'pass' for value in probes.values()))
    receipt['status'] = 'PASS_STOCK_TEMPLATE_BOOTSTRAP' if ok else 'REFUSED_STOCK_TEMPLATE_BOOTSTRAP'
    print('S14_BOOTSTRAP_TEMPLATE=' + json.dumps(receipt, sort_keys=True), flush=True)
    return 0 if ok else 2


def qualify_after_bootstrap(invoke):
    # The already-qualified after / conditional repair / after sequence.
    # Every phase is a separate process: never reuse failed imports after pkg.
    rc = invoke('after')
    if rc != 2:
        return rc
    rc = invoke('--repair-xml-provider')
    if rc != 0:
        return rc
    return invoke('after')


def invoke_fresh_phase(phase):
    try:
        return subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()),
                               phase], timeout=360, check=False).returncode
    except (OSError, subprocess.SubprocessError):
        print('S14_BOOTSTRAP_TEMPLATE=REFUSED:FRESH_PHASE_FAILED', flush=True)
        return 2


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
    assert expat_record('expat|2.10.0|textproc/expat2')['version'] == '2.10.0'
    assert expat_record('expat|2.10.0|foreign/expat') is None
    assert expat_record('expat|2.10.0|textproc/expat2\nexpat|2.9.0|textproc/expat2') is None
    failing = {'pyexpat': 'import-error', '_elementtree': 'import-error', 'xml-parse': 'import-error'}
    facts = {'declared_python_dependency': True, 'official_candidate_newer': True}
    assert repair_eligible(failing, facts)
    assert not repair_eligible(dict(failing, **{'xml-parse': 'pass'}), facts)
    assert not repair_eligible(failing, dict(facts, official_candidate_newer=False))
    assert not repair_eligible(failing, dict(facts, declared_python_dependency=False))
    for codes, expected, phases in (
            ([0], 0, ['after']),
            ([2, 0, 0], 0, ['after', '--repair-xml-provider', 'after']),
            ([2, 2], 2, ['after', '--repair-xml-provider']),
            ([2, 0, 2], 2, ['after', '--repair-xml-provider', 'after']),
            ([1], 1, ['after'])):
        calls = []
        values = iter(codes)
        def fake(phase):
            calls.append(phase)
            return next(values)
        assert qualify_after_bootstrap(fake) == expected
        assert calls == phases
    print('S14_BOOTSTRAP_TEMPLATE_SELFTEST=PASS')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    elif sys.argv[1:] == ['--qualify-after-bootstrap']:
        if not guard():
            print('S14_BOOTSTRAP_TEMPLATE=REFUSED:DISPOSABLE_PRISTINE_ONLY')
            sys.exit(2)
        sys.exit(qualify_after_bootstrap(invoke_fresh_phase))
    elif sys.argv[1:] == ['--repair-xml-provider']:
        sys.exit(repair_xml_provider())
    elif len(sys.argv) == 2 and sys.argv[1] in ('before', 'after'):
        sys.exit(main(sys.argv[1]))
    else:
        sys.exit(64)
