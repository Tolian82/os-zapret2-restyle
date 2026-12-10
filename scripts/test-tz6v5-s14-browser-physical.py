#!/usr/bin/env python3
"""S14.4 disposable original-FD9 physical Start → actual installed Chromium RU/EN.

Test-only: no intercepts for mutating HTTP; no second lifecycle writer/lock.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import subprocess
import sys
import time

ENGINE = Path('/usr/local/etc/zapret2/binaries/my/dvtws2')
PID = Path('/var/run/dvtws2.pid')
JOURNAL = Path('/var/db/zapret2/shared-apply/operation.json')
CONFIG = Path('/conf/config.xml')
SERVICE = Path('/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh')


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def native_watcher():
    need(sys.platform.startswith('freebsd') and os.geteuid() == 0 and
         os.environ.get('GITHUB_ACTIONS') == 'true' and
         os.environ.get('ZAPRET2_S14_BROWSER_NATIVE') == '1' and
         Path('/usr/local/opnsense').is_dir(),
         'S14_BROWSER_DISPOSABLE_GUEST_REQUIRED')
    before = JOURNAL.read_bytes()
    prior = json.loads(before)
    need(prior.get('phase') in ('committed', 'restored') and
         prior.get('manifest', {}).get('schema') == 2 and
         re.fullmatch('[a-f0-9]{32}', prior['detail']['id']) is not None and
         not PID.exists() and not PID.is_symlink() and
         ENGINE.is_file() and not ENGINE.is_symlink(),
         'S14_BROWSER_STOPPED_BOUND_AUTO_PREIMAGE_REFUSED')
    original_config = hashlib.sha256(CONFIG.read_bytes()).digest()
    pinned_config = Path('/root/s14-browser-preimage.sha256')
    need(pinned_config.is_file() and not pinned_config.is_symlink() and
         pinned_config.stat().st_uid == 0 and
         stat.S_IMODE(pinned_config.stat().st_mode) == 0o600 and
         pinned_config.read_text(encoding='ascii') ==
            hashlib.sha256(CONFIG.read_bytes()).hexdigest() + '\n',
         'S14_BROWSER_EXTERNAL_CONFIG_DRIFT_AFTER_SEAL')
    status = subprocess.run([str(SERVICE), 'status'], capture_output=True, timeout=30)
    need(status.returncode == 1 and b'not running' in status.stdout,
         'S14_BROWSER_REAL_STOPPED_STATUS_REQUIRED')
    print('S14_BROWSER_NATIVE_WATCHER_READY', flush=True)
    deadline = time.monotonic() + 210
    candidate = None
    victim = None
    while time.monotonic() < deadline:
        record = None
        try:
            if PID.is_file() and not PID.is_symlink():
                raw = PID.read_text().strip()
                if raw.isascii() and raw.isdecimal() and int(raw) > 1:
                    trial = json.loads(JOURNAL.read_bytes())
                    if (trial.get('phase') == 'activating' and
                            trial.get('previous') == prior['detail'] and
                            trial.get('previous_manifest') == prior['manifest'] and
                            trial.get('detail', {}).get('id') != prior['detail']['id'] and
                            re.fullmatch('[a-f0-9]{32}', trial['detail']['id'])):
                        fresh = int(raw)
                        proc = subprocess.run(['/bin/ps', '-ww', '-p', str(fresh),
                            '-o', 'command='], capture_output=True, text=True, timeout=5)
                        argv = proc.stdout.strip().splitlines()
                        if (proc.returncode == 0 and len(argv) == 1 and
                                (argv[0] == str(ENGINE) or
                                 argv[0].startswith(str(ENGINE) + ' ')) and
                                PID.read_text().strip() == raw and
                                json.loads(JOURNAL.read_bytes()) == trial):
                            record = trial
                            victim = fresh
        except (OSError, ValueError, subprocess.TimeoutExpired):
            record = None
        if record is not None:
            candidate = record
            os.kill(victim, signal.SIGKILL)
            break
        time.sleep(0.025)
    need(candidate is not None, 'S14_BROWSER_NEW_ATTESTED_ENGINE_NOT_OBSERVED')
    # The original FD9 is the ONLY owner that can restore this real failure.
    deadline = time.monotonic() + 160
    restored = None
    while time.monotonic() < deadline:
        try:
            observed = json.loads(JOURNAL.read_bytes())
            if (observed.get('phase') == 'restored' and
                    observed.get('detail', {}).get('id') == candidate['detail']['id'] and
                    isinstance(observed.get('saved_start_failure'), dict)):
                restored = observed
                break
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    need(restored is not None, 'S14_BROWSER_ORIGINAL_WAL_NOT_RESTORED')
    event = restored['saved_start_failure']
    need(event.get('code') == 'ENGINE_START_UNVERIFIED' and
         event.get('cause') in ('no-live-pid', 'stability-unverified') and
         event.get('operation_id') == candidate['detail']['id'] and
         {k:v for k,v in restored.items() if k != 'saved_start_failure'} ==
            {**candidate, 'phase':'restored'} and
         hashlib.sha256(CONFIG.read_bytes()).digest() == original_config,
         'S14_BROWSER_RESTORED_WAL_OR_CONFIG_NOT_EXACT')
    no_pid = not PID.exists() and not PID.is_symlink()
    census = subprocess.run(['/bin/ps','-axww','-o','pid=','-o','command='],
                            capture_output=True, text=True, timeout=15)
    active = [row for row in census.stdout.splitlines()
              if len(row.strip().split(None, 1)) == 2 and
              (row.strip().split(None, 1)[1] == str(ENGINE) or
               row.strip().split(None, 1)[1].startswith(str(ENGINE) + ' '))]
    result = subprocess.run([str(SERVICE),'status'], capture_output=True, text=True, timeout=30)
    fw = subprocess.run(['/sbin/ipfw','list'], capture_output=True, text=True, timeout=15)
    owned = [row for row in fw.stdout.splitlines() if row.split() and
             row.split()[0].isdigit() and 19000 <= int(row.split()[0]) <= 19099]
    need(no_pid and census.returncode == 0 and not active and
         result.returncode == 1 and 'not running' in result.stdout and
         fw.returncode == 0 and not owned,
         'S14_BROWSER_ORIGINAL_STOPPED_PROCESS_IPFW_RESIDUE')
    print('S14_BROWSER_NATIVE_ORIGINAL_D16_RESTORED=PASS:' +
          candidate['detail']['id'], flush=True)



def install_test_only_php_trace():
    """Instrument only a disposable guest with read-only, bounded PHP input metadata.

    This is NOT a native product acceptance witness. Never change FD9,
    Config, backend request, output, or application error handling.
    """
    need(sys.platform.startswith('freebsd') and os.geteuid() == 0 and
         os.environ.get('GITHUB_ACTIONS') == 'true' and
         os.environ.get('ZAPRET2_S14_BROWSER_NATIVE') == '1' and
         Path('/root/s14-browser-preimage.sha256').is_file(),
         'S14_PHP_TRACE_DISPOSABLE_ROOT_REQUIRED')
    rel='mvc/app/controllers/OPNsense/Zapret/Api/ServiceController.php'
    installed=Path('/usr/local/opnsense')/rel
    tracked=Path('src/opnsense')/rel
    need(tracked.is_file() and not tracked.is_symlink() and
         installed.is_file() and not installed.is_symlink() and
         installed.stat().st_uid == 0 and installed.stat().st_nlink == 1 and
         installed.read_bytes() == tracked.read_bytes(),
         'S14_PHP_TRACE_INSTALLED_EXACT_SOURCE_REQUIRED')
    before=installed.read_bytes()
    original=before.decode('utf-8')
    exception_anchor="""        } catch (\\Throwable $exception) {
            // A lost/failed configd transport cannot prove physical state"""
    exception_add="""        } catch (\\Throwable $exception) {
            if ($action === 'start' && !headers_sent()) {
                header('X-S14-Trace: ' . base64_encode('{"mode":"backend-exception"}'));
            }
            // A lost/failed configd transport cannot prove physical state"""
    raw_anchor="        // S11-C: fixed physical Start failures only after a verified rollback."
    raw_add=r"""        if ($action === 'start' && !headers_sent()) {
            // Test-only metadata: NOT raw stdout, secrets, config or argv.
            $s14LineKinds = [];
            foreach (explode("\n", rtrim($raw, "\n")) as $s14Line) {
                if (preg_match('/\Azapret-api-lifecycle-v1:start:refused:(engine-start-no-live-pid|engine-start-stability-unverified)\z/D', $s14Line)) {
                    $s14Kind = 'physical-refusal';
                } elseif (str_starts_with($s14Line, 'zapret-api-lifecycle-diagnostic-v1=')) {
                    $s14Kind = 'typed-diagnostic';
                } elseif (preg_match('/\A[a-z0-9_-]+(?:=[a-z0-9_-]+)?\z/D', $s14Line)) {
                    $s14Kind = 'fixed-lowercase-token';
                } elseif (preg_match('/\A(?:[a-z0-9_-]+)=([a-f0-9]{32}|[a-f0-9]{64})\z/D', $s14Line)) {
                    $s14Kind = 'fixed-hex-token';
                } elseif ($s14Line === '') {
                    $s14Kind = 'empty';
                } else {
                    $s14Kind = 'other';
                }
                $s14LineKinds[] = [$s14Kind, strlen($s14Line)];
            }
            $s14 = [
                'line_kinds' => $s14LineKinds,
                'mode' => 'raw', 'len' => strlen($raw),
                'lines' => substr_count($raw, "\n"),
                'start_refusals' => substr_count($raw, 'zapret-api-lifecycle-v1:start:refused:'),
                'diagnostic_lines' => substr_count($raw, 'zapret-api-lifecycle-diagnostic-v1='),
                'before_lines' => substr_count($raw, 'zapret-api-lifecycle-before-v1:start:'),
                'boot_lines' => substr_count($raw, 'native-common-boot='),
                'execute_error' => trim($raw) === 'Execute error',
                'parsed_cause' => self::physicalStartFailureCause($action, $raw) !== null,
                'parsed_typed' => self::physicalStartFailureDiagnostic($action, $raw) !== null,
            ];
            header('X-S14-Trace: ' . base64_encode(json_encode($s14, JSON_THROW_ON_ERROR)));
        }
        // S11-C: fixed physical Start failures only after a verified rollback."""
    need(original.count(exception_anchor)==1 and original.count(raw_anchor)==1,
         'S14_PHP_TRACE_SOURCE_ANCHOR_CHANGED')
    amended=original.replace(exception_anchor,exception_add).replace(raw_anchor,raw_add).encode('utf-8')
    temp=installed.with_name('.s14-trace-servicecontroller-ci.php')
    need(not temp.exists() and not temp.is_symlink(),'S14_PHP_TRACE_TEMP_NOT_CLEAN')
    old=installed.stat()
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        os.fchown(fd,old.st_uid,old.st_gid)
        os.fchmod(fd,stat.S_IMODE(old.st_mode))
        with os.fdopen(fd,'wb',closefd=False) as handle:
            handle.write(amended)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        os.close(fd)
    syntax=subprocess.run(['/usr/local/bin/php','-l',str(temp)],capture_output=True,timeout=30)
    need(syntax.returncode==0,'S14_PHP_TRACE_NATIVE_SYNTAX_REFUSED')
    os.replace(temp,installed)
    dirfd=os.open(installed.parent,os.O_RDONLY|os.O_DIRECTORY)
    try: os.fsync(dirfd)
    finally: os.close(dirfd)
    need(installed.read_bytes()==amended,'S14_PHP_TRACE_ATOMIC_IMAGE_REFUSED')
    print('S14_DIAGNOSTIC_ONLY_INSTALLED_PHP_TRACE=READY',flush=True)


def actual_browser(locale):
    from playwright.sync_api import sync_playwright
    need(locale in ('en','ru') and os.environ.get('GITHUB_ACTIONS') == 'true' and
         os.environ.get('ZAPRET2_S14_BROWSER_NATIVE') == '1',
         'S14_BROWSER_QUALIFIED_HOST_ONLY')
    folder = Path(os.environ['RUNNER_TEMP']) / 'zapret2-browser-ssh'
    key,known = folder/'key',folder/'known_hosts'
    need(key.is_file() and known.is_file(), 'S14_BROWSER_DISPOSABLE_SSH_KEY_REQUIRED')
    ssh = ['ssh','-T','-i',str(key),'-p','32222','-o','BatchMode=yes',
           '-o','ConnectTimeout=20','-o','StrictHostKeyChecking=accept-new',
           '-o','UserKnownHostsFile='+str(known),'root@127.0.0.1',
           'env','GITHUB_ACTIONS=true','ZAPRET2_S14_BROWSER_NATIVE=1',
           '/usr/local/bin/python3','/root/s14-browser-physical.py','--native-watch']
    watcher = subprocess.Popen(ssh,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               text=True,bufsize=1)
    payload = None
    observed = None
    try:
        ready,_,_ = select.select([watcher.stdout],[],[],60)
        need(bool(ready) and watcher.stdout.readline().strip() ==
             'S14_BROWSER_NATIVE_WATCHER_READY' and watcher.poll() is None,
             'S14_BROWSER_REAL_ORIGINAL_WATCHER_NOT_READY')
        with sync_playwright() as pw:
            kwargs = {'executable_path':os.environ['STAGE5_LOCAL_CHROMIUM']} if os.environ.get('STAGE5_LOCAL_CHROMIUM') else {}
            browser = pw.chromium.launch(headless=True,**kwargs)
            try:
                ctx = browser.new_context(ignore_https_errors=True)
                page = ctx.new_page()
                actions = []
                page.on('request',lambda req: actions.append(req.url.split('?')[0].rsplit('/',1)[-1])
                    if req.method=='POST' and req.url.split('?')[0].endswith((
                        '/api/zapret/service/start','/api/zapret/service/stop',
                        '/api/zapret/service/restart')) else None)
                origin='https://127.0.0.1:18443'
                page.goto(origin+'/index.php',wait_until='domcontentloaded',timeout=45000)
                page.locator('input[name="usernamefld"]').fill('root')
                page.locator('input[name="passwordfld"]').fill('opnsense')
                submit=page.locator('button[type="submit"],input[type="submit"]')
                if submit.count(): submit.first.click()
                else: page.locator('input[name="passwordfld"]').press('Enter')
                with page.expect_response(lambda r:'/api/zapret/settings/get' in r.url and r.status==200,timeout=45000):
                    page.goto(origin+'/ui/zapret',wait_until='domcontentloaded',timeout=45000)
                need(page.evaluate('document.documentElement.lang || ""').lower().startswith(locale),
                     'S14_BROWSER_INSTALLED_LOCALE_WRONG_'+locale)
                page.locator('form#frm_GeneralSettings').wait_for(timeout=45000)
                page.wait_for_function("() => {let b=document.querySelector('#zapretServiceControl'); return !!b && !b.disabled && b.offsetWidth>0 && b.textContent.trim().length>0;}",timeout=30000)
                need(page.locator('#zapretServiceControl').inner_text().strip().lower() in
                     ('start','запустить','старт'), 'S14_BROWSER_SERVICE_CONTROL_NOT_START')
                with page.expect_response(lambda r:r.request.method=='POST' and
                    r.url.split('?')[0].endswith('/api/zapret/service/start'),timeout=220000) as reply:
                    page.locator('#zapretServiceControl').click(timeout=15000)
                result=reply.value
                need(400 <= result.status < 600,'S14_BROWSER_PHYSICAL_START_HTTP_NOT_REFUSED')
                # Read only one explicitly test-only bounded header from the
                # same real HTTP request; no additional mutating dispatch.
                trace_header=result.headers.get('x-s14-trace')
                if trace_header:
                    try:
                        summary=json.loads(base64.b64decode(
                            trace_header,validate=True).decode('ascii'))
                        mode=summary.get('mode') if isinstance(summary,dict) else None
                        if mode == 'raw':
                            keys=('mode','len','lines','start_refusals',
                                  'diagnostic_lines','before_lines','boot_lines',
                                  'execute_error','parsed_cause','parsed_typed',
                                  'line_kinds')
                            need(set(summary)==set(keys) and
                                 all(type(summary[k]) is int and 0<=summary[k]<=8192
                                     for k in ('len','lines','start_refusals',
                                               'diagnostic_lines','before_lines','boot_lines')) and
                                 all(type(summary[k]) is bool
                                     for k in ('execute_error','parsed_cause','parsed_typed')) and
                                 isinstance(summary['line_kinds'],list) and
                                 len(summary['line_kinds'])<=8 and
                                 all(isinstance(item,list) and len(item)==2 and
                                     item[0] in ('physical-refusal','typed-diagnostic',
                                                 'fixed-lowercase-token','fixed-hex-token',
                                                 'empty','other') and
                                     type(item[1]) is int and 0<=item[1]<=1024
                                     for item in summary['line_kinds']),
                                 'S14_PHP_TRACE_UNTRUSTED_STRUCTURE')
                        elif mode != 'backend-exception':
                            raise ValueError('S14_PHP_TRACE_UNKNOWN_MODE')
                        print('S14_BROWSER_PHP_BOUNDARY_SCOPE=' +
                              json.dumps(summary,sort_keys=True),flush=True)
                    except (ValueError,TypeError):
                        print('S14_BROWSER_PHP_BOUNDARY_SCOPE=INVALID',flush=True)
                else:
                    print('S14_BROWSER_PHP_BOUNDARY_SCOPE=UNAVAILABLE',flush=True)
                payload=result.json()
                msg=payload.get('errorMessage') if isinstance(payload,dict) else None
                if not isinstance(msg,str) or '\nZapret2 diagnostic: ' not in msg:
                    fixed = {
                        'Zapret2 Start was not confirmed. Check the service status and log.':'UNCONFIRMED_START',
                        'Saved WAN preflight is unavailable':'WAN_PREFLIGHT_UNKNOWN',
                        'Select a WAN interface':'WAN_MISSING',
                        'Selected WAN interface is not assigned or unavailable':'WAN_INVALID',
                        'Zapret2 Start refused: original lifecycle lock is busy.':'FD9_BUSY',
                        'Zapret2 Start refused: engine is not installed.':'ENGINE_MISSING',
                    }
                    category = fixed.get(msg, 'UNKNOWN')
                    if isinstance(msg,str) and msg.startswith('Zapret2 Start failed:'):
                        category = ('TYPED_WITHOUT_DIAGNOSTIC' if msg in (
                            'Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.',
                            'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.'
                        ) else 'UNEXPECTED_PHYSICAL_CAUSE')
                    print('S14_BROWSER_HTTP_DIAGNOSTIC_SCOPE=' + json.dumps({
                        'http_status':result.status,'category':category,
                        'has_error_title':bool(payload.get('errorTitle')) if isinstance(payload,dict) else False,
                        'response_keys':sorted(k for k in payload if k in ('errorTitle','errorMessage','status','response')) if isinstance(payload,dict) else [],
                        'mutating_start_requests':actions.count('start'),
                    },sort_keys=True),flush=True)
                need(isinstance(msg,str) and '\nZapret2 diagnostic: ' in msg,
                     'S14_BROWSER_ORIGINAL_PHP_DIAGNOSTIC_NOT_HTTP')
                prefix,raw=msg.split('\nZapret2 diagnostic: ',1)
                cases={
                    'Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.':'ENGINE_START_NO_LIVE_PID',
                    'Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.':'ENGINE_START_STABILITY_UNVERIFIED',
                }
                diag=json.loads(raw)
                need(prefix in cases and isinstance(diag,dict) and
                     diag.get('schema')==1 and diag.get('action')=='start' and
                     diag.get('code')==cases[prefix] and diag.get('stage')=='D16' and
                     diag.get('exit_status')==70 and
                     diag.get('runtime_before')=='STOPPED' and
                     diag.get('runtime_after')=='STOPPED' and
                     diag.get('active_generation') is None and
                     diag.get('verification')=='verified' and
                     isinstance(diag.get('operation_id'),str) and
                     re.fullmatch('[a-f0-9]{32}',diag['operation_id']) is not None and
                     isinstance(diag.get('log_ref'),str) and
                     re.fullmatch('original-shared-apply-journal:'+diag['operation_id']+':[a-f0-9]{64}',diag['log_ref']) is not None,
                     'S14_BROWSER_PHP_START_D16_NOT_CANONICAL')
                visible='Диагностика: D16 /' if locale=='ru' else 'Diagnostic: D16 /'
                page.get_by_text(visible,exact=False).first.wait_for(state='visible',timeout=15000)
                page.get_by_text(diag['log_ref'],exact=False).first.wait_for(state='visible',timeout=15000)
                title='Ошибка управления службой' if locale=='ru' else 'Service operation failed'
                page.get_by_text(title,exact=False).first.wait_for(state='visible',timeout=15000)
                need(actions==['start'],'S14_BROWSER_UNEXPECTED_MUTATING_ACTION')
                observed=diag['operation_id']
                ctx.close()
            finally:
                browser.close()
    finally:
        try:
            output,err=watcher.communicate(timeout=190)
        except subprocess.TimeoutExpired:
            raise RuntimeError('S14_BROWSER_ORIGINAL_WATCHER_TIMEOUT') from None
        # Always expose finite, safely redacted watcher outcome even when
        # Chromium rejects the HTTP response before cross-checking the WAL.
        guest_lines=output.splitlines()
        guest_refusals=[line.split(':',1)[1] for line in guest_lines
            if re.fullmatch('S14_BROWSER=REFUSED:[A-Z0-9_]{5,100}',line)]
        print('S14_BROWSER_GUEST_FAILURE_SCOPE=' + json.dumps({
            'watcher_rc':watcher.returncode,
            'wal_verified_receipt':len(guest_lines)==1 and
                guest_lines[0].startswith('S14_BROWSER_NATIVE_ORIGINAL_D16_RESTORED=PASS:') and
                re.fullmatch('[a-f0-9]{32}',guest_lines[0].split(':')[-1]) is not None,
            'guest_refusal_code':guest_refusals[-1] if guest_refusals else None,
            'guest_lines_count':len(guest_lines)
        },sort_keys=True),flush=True)
    need(observed is not None and watcher.returncode==0 and
         output.splitlines()==['S14_BROWSER_NATIVE_ORIGINAL_D16_RESTORED=PASS:'+observed],
         'S14_BROWSER_PHP_GUI_AND_WAL_CAUSE_NOT_SAME_OPERATION')
    receipt={'locale':locale,'physical_start_http_failed':True,'visible_d16':True,
             'original_fd9_wal_restored':True,'mutating_requests':['start'],
             'diagnostic_operation_matched':True,'source':'real-installed-opnsense-chromium'}
    path=Path('dist/s14-browser-physical-'+locale+'.json')
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(receipt,sort_keys=True)+'\n')
    print('S14_NATIVE_BROWSER_PHYSICAL_D16_'+locale.upper()+'=PASS',flush=True)


def main():
    modes={'--guest-instrument':install_test_only_php_trace,
           '--native-watch':native_watcher,'--browser-en':lambda:actual_browser('en'),
           '--browser-ru':lambda:actual_browser('ru')}
    if sys.argv[1:] not in ([item] for item in modes):
        print('S14_BROWSER=REFUSED_INVALID_MODE',file=sys.stderr)
        return 2
    try:
        modes[sys.argv[1]]()
    except (OSError,RuntimeError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired) as exc:
        text=str(exc)
        if not re.fullmatch('[A-Z0-9_]{5,100}',text): text='UNKNOWN'
        print('S14_BROWSER=REFUSED:'+text,file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
