#!/usr/bin/env python3
"""TZ6v5 S03e2: execute real Strategies JS click handler with inert AJAX.

This is a SOURCE-EXTRACTED Node handler harness, not an OPNsense browser/GUI
click or physical lifecycle test. It must never dispatch configd or start/stop
a service. Only Start/Stop lifecycle failure text is under test (V5-12).
"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
GENERAL = ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/general.volt"
VOICE = ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/voice.volt"


def assert_source() -> tuple[str, str]:
    general = GENERAL.read_text(encoding="utf-8")
    voice = VOICE.read_text(encoding="utf-8")
    assert 'id="voiceServiceControl"' not in voice
    assert "voiceControlPending" not in voice
    assert "$('#voiceServiceControl').on('click'" not in voice
    assert "url:'/api/zapret/service/' + action" not in voice
    for marker in (
        'id="voiceServiceState"', 'id="voiceIPFWState"',
        'id="voiceApply"', "refreshVoiceHealthSettled().always(function ()",
        "/api/zapret/service/runtime", "/api/zapret/voice/inspect",
        "'/api/zapret/voice/apply'", "'/api/zapret/voice/saveDraft'",
    ):
        assert marker in voice, f"Voice read-only/Apply control lost: {marker}"
    assert "voiceRuntimeAligned()" in voice
    assert "voiceApplyNeedsReview" in voice
    assert "serviceError: isRussian ? 'Ошибка управления службой' : 'Service operation failed'" in general
    # A locale entry only counts when its original PHP producer is reachable.
    controller = (ROOT / "src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/ServiceController.php").read_text()
    for exact in ("Zapret2 Start refused: engine is not installed.",
                  "Zapret2 Start refused: configuration template generation failed.",
                  "Zapret2 Start refused: original lifecycle lock is busy.",
                  "no live engine PID was verified during readiness checks. Configuration preserved; service stopped.",
                  "engine stability was not verified. Configuration preserved; service stopped.",
                  "IPFW rejected the rule. Configuration preserved; service stopped.",
                  "Zapret2 Stop refused: original lifecycle lock is busy."):
        assert exact in controller, "S11C_GUI_PHP_ERROR_PRODUCER_MISSING: " + exact
    # Match the literal production selector without hand-escaped nested parens.
    prefix = "        $('#zapretServiceControl').off('click').on('click', function(event) {"
    click = re.search(
        r"^" + re.escape(prefix) + r".*?^        \}\);",
        general, re.MULTILINE | re.DOTALL,
    )
    assert click is not None, "Actual Strategies service click handler missing"
    locale = re.search(
        r"^" + re.escape("        function localizeStrategiesApplyError(message, reason) {") +
        r".*?^        \}",
        general, re.MULTILINE | re.DOTALL,
    )
    assert locale is not None, "Actual RU/EN lifecycle localizer missing"
    return click.group(0), locale.group(0)


def test_js_handler(click: str, localize: str, *, browser_cases=()) -> None:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("S03E2_NODE_REQUIRED: the actual handler must execute")
    script = r"""
"use strict";
let clickHandler = null, currentServiceState = 'started';
let strategiesApplyPending = false, strategiesApplyNeedsReview = false;
let runtimeWasBusy = false, extraBusy = false;
let extraInstallPending = false, extraNeedsReview = false;
let isRussian = true, runtimeText = { serviceError: 'Ошибка управления службой' };
let requests = [], shown = [], refreshCount = 0, successCount = 0;
const button = { disabled: false, prop(key, value) {
  if (key !== 'disabled') throw Error('unexpected button prop');
  if (value === undefined) return this.disabled;
  this.disabled = value; return this;
}};
function $(arg) {
  if (arg === button) return button;
  if (arg === '#zapretServiceControl') return {
    off(name){if (name !== 'click') throw Error('wrong event');return this;},
    on(name,fn){if(name !== 'click')throw Error('wrong event');clickHandler=fn;return this;}
  };
  throw Error('unexpected UI target ' + arg);
}
$.ajax = function(opts) {
  const task = {opts, done:null, fail:null};
  requests.push(task);
  return {done(fn){task.done=fn;return this;},
          fail(fn){task.fail=fn;return this;}};
};
""" + localize + r"""
function showRuntimeError(title, body) {shown.push([title, body]);}
function refreshRuntime() {refreshCount++;}
function updateServiceControlUI(svc) {if(svc!=='zapret')throw Error('wrong service');successCount++;}
function check(cond,msg){if(!cond)throw Error(msg);}
""" + click + r"""
check(typeof clickHandler === 'function', 'real handler not bound');

function clickOne(state, locale, failure, expectedPhrase, native = false) {
  currentServiceState = state;
  isRussian = locale === 'ru';
  runtimeText.serviceError = isRussian ? 'Ошибка управления службой' : 'Service operation failed';
  button.disabled = false;
  let prevented = false;
  const initialCount = requests.length, initialShown = shown.length;
  const initialRefresh = refreshCount;
  clickHandler.call(button, { preventDefault(){prevented=true;} });
  check(prevented && button.disabled, 'service button click did not lock UI');
  check(requests.length === initialCount + 1, 'unexpected AJAX count');
  const req = requests[requests.length - 1];
  check(req.opts.url === '/api/zapret/service/' + (state==='started'?'stop':'start'), 'wrong action');
  check(req.opts.type === 'POST' && req.opts.timeout === 600000, 'wrong transport contract');
  check(typeof req.fail === 'function', 'failure consumer is unreachable');
  req.fail(failure === null ? {} :
    native ? {responseJSON:{errorMessage:failure,errorTitle:'Zapret configuration error'}} :
             {responseJSON:{message:failure}});
  check(shown.length === initialShown + 1, 'failure not visible');
  check(shown.at(-1)[0] === runtimeText.serviceError, 'wrong lifecycle error title');
  check(shown.at(-1)[1].includes(expectedPhrase), 'wrong RU/EN verb or message: '+shown.at(-1)[1]);
  check(refreshCount === initialRefresh + 1, 'failed service action did not refresh');
}
clickOne('started', 'ru', null, 'Остановка Zapret2 не подтверждена.');
clickOne('started', 'en', null, 'Zapret2 Stop was not confirmed.');
clickOne('stopped', 'ru', null, 'Запуск Zapret2 не подтверждён.');
clickOne('stopped', 'en', null, 'Zapret2 Start was not confirmed.');
clickOne('started', 'ru', 'Select a WAN interface', 'Остановка Zapret2 не подтверждена.');
// The genuine OPNsense PHP UserException producer has errorMessage/errorTitle;
// unknown server exception bytes MUST NOT be passed directly into the dialog.
clickOne('stopped', 'en', 'Select a WAN interface',
         'Select a WAN interface', true);
clickOne('stopped', 'ru', 'Select a WAN interface',
         'Укажите WAN интерфейс', true);
clickOne('stopped', 'ru', '/conf/config.xml:secret-backend-error',
         'Запуск Zapret2 не подтверждён.', true);
check(!shown.at(-1)[1].includes('/conf/config.xml') &&
      !shown.at(-1)[1].includes('WAN'),
      'unconfirmed original Start leaked raw diagnostic or falsely blamed WAN');
// Even a fixed server UNCONFIRMED response is not a native WAN cause.
clickOne('stopped','en',
         'Zapret2 Start was not confirmed. Check the service status and log.',
         'Zapret2 Start was not confirmed.', true);
check(!shown.at(-1)[1].includes('WAN'),
      'unconfirmed Start was misattributed to WAN');
// A Stop-side backend error or even a Start-only WAN cause must not be
// presented as a completed Stop or as a Start configuration failure.
clickOne('started','ru','Select a WAN interface',
         'Остановка Zapret2 не подтверждена.', true);
check(!shown.at(-1)[1].includes('WAN'),
      'unqualified Stop failure falsely blamed WAN');
// S11-C: fixed errors from the already reachable public PHP controller
// must be correctly localized in BOTH browser locales, without any
// fabricated new physical-Start bridge before S13.
const genuine = [
  ['stopped','ru','Zapret2 Start refused: engine is not installed.',
   'Движок Zapret2 не установлен.'],
  ['stopped','en','Zapret2 Start refused: engine is not installed.',
   'Zapret2 engine is not installed.'],
  ['stopped','ru','Zapret2 Start refused: configuration template generation failed.',
   'Не удалось сформировать конфигурацию Zapret2.'],
  ['stopped','en','Zapret2 Start refused: configuration template generation failed.',
   'Zapret2 could not generate its configuration.'],
  ['stopped','ru','Zapret2 Start refused: original lifecycle lock is busy.',
   'Запуск Zapret2 отклонён: другая операция удерживает блокировку службы.'],
  ['stopped','en','Zapret2 Start refused: original lifecycle lock is busy.',
   'Zapret2 Start refused: original lifecycle lock is busy.'],
  ['stopped','ru','Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.', 'Запуск Zapret2 не удался: при проверке готовности не подтверждён PID работающего процесса движка. Конфигурация сохранена; служба остановлена.'],
  ['stopped','en','Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.', 'Zapret2 Start failed: no live engine PID was verified during readiness checks.'],
  ['stopped','ru','Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.', 'Запуск Zapret2 не удался: стабильность движка не подтверждена. Конфигурация сохранена; служба остановлена.'],
  ['stopped','en','Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.', 'Zapret2 Start failed: engine stability was not verified.'],
  ['stopped','ru','Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.', 'Запуск Zapret2 не удался: IPFW отклонил правило. Конфигурация сохранена; служба остановлена.'],
  ['stopped','en','Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.', 'Zapret2 Start failed: IPFW rejected the rule.'],
  ['started','ru','Zapret2 Stop refused: original lifecycle lock is busy.',
   'Остановка Zapret2 отклонена: другая операция удерживает блокировку службы.'],
  ['started','en','Zapret2 Stop refused: original lifecycle lock is busy.',
   'Zapret2 Stop refused: original lifecycle lock is busy.']
];
for (const [state,locale,message,expected] of genuine) {
  clickOne(state,locale,message,expected,true);
}
// Same-request physical failure details: both locales, never a later Status error.
const diagnosticOperation = 'b'.repeat(32);
const diagnosticRef = 'original-shared-apply-journal:' + diagnosticOperation + ':' + 'd'.repeat(64);
for (const [base, stage, code, excerpt] of [
    ['Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.', 'D16', 'ENGINE_START_NO_LIVE_PID', 'bind (DIVERT4): Address already in use'],
    ['Zapret2 Start failed: engine stability was not verified. Configuration preserved; service stopped.', 'D16', 'ENGINE_START_STABILITY_UNVERIFIED', null],
    ['Zapret2 Start failed: IPFW rejected the rule. Configuration preserved; service stopped.', 'D17', 'IPFW_ATTACH_FAILED', 'ipfw: getsockopt(IP_FW_XADD): Invalid argument']
]) {
  const terminal = {schema:1, action:'start', operation_id:diagnosticOperation, code:code,
    stage:stage, exit_status:70, runtime_before:'STOPPED', runtime_after:'STOPPED',
    active_generation:null, verification:'verified', stderr_excerpt:excerpt, log_ref:diagnosticRef};
  const diagnostic = base + '\nZapret2 diagnostic: ' + JSON.stringify(terminal);
  for (const locale of ['ru', 'en']) {
    clickOne('stopped', locale, diagnostic, locale === 'ru' ? 'Диагностика: ' : 'Diagnostic: ', true);
    check(shown.at(-1)[1].includes(stage + ' / ' + code) && shown.at(-1)[1].includes(diagnosticRef) &&
      shown.at(-1)[1].includes(locale === 'ru' ? 'код возврата команды: 70' : 'command rc: 70') &&
      (excerpt === null ? !shown.at(-1)[1].includes('stderr:') : shown.at(-1)[1].includes(excerpt)),
      'S14_GUI_DIAGNOSTIC_LOST');
    const forged = [diagnostic + 'SECRET', diagnostic.replace(diagnosticRef, diagnosticRef.replace(diagnosticOperation,'a'.repeat(32))),
      diagnostic.replace('"runtime_after":"STOPPED"','"runtime_after":"RUNNING"'),
      base + '\nZapret2 diagnostic: ' + JSON.stringify({...terminal, stderr_excerpt:'private.example'})];
    for (const bad of forged) {
      clickOne('stopped',locale,bad,locale === 'ru' ? 'Запуск Zapret2 не подтверждён.' : 'Zapret2 Start was not confirmed.',true);
      check(!shown.at(-1)[1].includes('private.example') && !shown.at(-1)[1].includes(diagnosticRef),'S14_GUI_DIAGNOSTIC_FORGERY');
    }
    clickOne('started',locale,diagnostic,locale === 'ru' ? 'Остановка Zapret2 не подтверждена.' : 'Zapret2 Stop was not confirmed.',true);
  }
}
// A historical fixed message must not revive the unsupported process-exit claim.
clickOne('stopped','ru','Zapret2 Start failed: engine process exited before readiness. Configuration preserved; service stopped.','Запуск Zapret2 не удался: при проверке готовности не подтверждён PID работающего процесса движка. Конфигурация сохранена; служба остановлена.',true);
clickOne('stopped','en','Zapret2 Start failed: engine process exited before readiness. Configuration preserved; service stopped.','Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.',true);
clickOne('stopped','ru','Zapret2 Start failed: engine process exited before readiness. Configuration preserved; service stopped. SECRET','Запуск Zapret2 не подтверждён.',true);
clickOne('started','ru','Zapret2 Start refused: engine is not installed.',
         'Остановка Zapret2 не подтверждена.',true);
clickOne('stopped','en','Zapret2 Start refused: engine is not installed. SECRET',
         'Zapret2 Start was not confirmed.',true);
clickOne('stopped','ru','saved-start-restored-failure:D16:private.example',
         'Запуск Zapret2 не подтверждён.',true);
clickOne('stopped','ru','Zapret2 Start failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped. SECRET',
         'Запуск Zapret2 не подтверждён.',true);
check(!shown.at(-1)[1].includes('private.example'),
      'S11C_PRIVATE_RESULT_LEAKED_BEFORE_PUBLIC_MIGRATION');
// S05l: genuine pre-fix RED on this extracted production click handler:
 // arbitrary response.message leaked backend Config/path/secret text in EN,
 // and made RU show an unrelated Strategies preflight error.
clickOne('stopped', 'en', '/conf/config.xml:SECRET_FROM_BACKEND',
         'Zapret2 Start was not confirmed.');
check(!shown.at(-1)[1].includes('SECRET_FROM_BACKEND'),
      'S05L_START_EN_LEGACY_MESSAGE_LEAK');
clickOne('stopped', 'ru', '/conf/config.xml:SECRET_FROM_BACKEND',
         'Запуск Zapret2 не подтверждён.');
check(!shown.at(-1)[1].includes('SECRET_FROM_BACKEND'),
      'S05L_START_RU_LEGACY_MESSAGE_LEAK');
// Even if a real allowlisted native cause is present alongside hostile
// legacy bytes, only its bounded PHP errorMessage is consumed.
currentServiceState = 'stopped'; isRussian = false; button.disabled = false;
const beforeMixed = shown.length;
clickHandler.call(button, {preventDefault(){}});
requests.at(-1).fail({responseJSON:{
  message:'/conf/config.xml:SECRET_FROM_BACKEND',
  errorMessage:'Select a WAN interface',
  errorTitle:'Zapret configuration error'
}});
check(shown.length === beforeMixed + 1 &&
      shown.at(-1)[1] === 'Select a WAN interface',
      'S05L_ALLOWLISTED_PRIMARY_ERROR_LOST_OR_UNTRUSTED_MESSAGE_WON');
strategiesApplyPending = true;
const before = requests.length;
clickHandler.call(button, {preventDefault(){}});
check(requests.length === before, 'busy-guard allowed a mutation');
strategiesApplyPending = false;
currentServiceState = 'started';
// Restore the RU locale expected by the original unconfirmed-200 assertion
// after the new S05l mixed EN untrusted-legacy case.
isRussian = true;
clickHandler.call(button, {preventDefault(){}});
const req = requests.at(-1), beforeSuccess = successCount, beforeRefresh = refreshCount;
const afterOnly = {
    schema:1, action:'stop', operation_id:null,
    code:'TERMINAL_STOPPED_CONFIRMED', stage:'terminal-only', exit_status:0,
    runtime_before:'UNKNOWN', runtime_after:'STOPPED', active_generation:null,
    verification:'verified', stderr_excerpt:null, log_ref:null
};
req.done({status:'ok',action:'stop',state:'stopped',verified:true,
          lifecycle_result:afterOnly});
check(successCount === beforeSuccess + 1 && refreshCount === beforeRefresh + 1,
      'verified Stop success no longer refreshes common service');
// Former HTTP 200 successful facade, absent the real same-FD9 typed result,
// must now stay unconfirmed despite verified:true in outer JSON.
button.disabled = false;
let badStart = shown.length, badSuccess = successCount;
clickHandler.call(button, {preventDefault(){}});
requests.at(-1).done({status:'ok',action:'stop',state:'stopped',verified:true});
check(shown.length === badStart+1 && successCount === badSuccess,
      'S11C_BEFORE_ONLY_HTTP200_WRONGLY_CONFIRMED');
// A status witness captured under original FD9 can prove the before
// state, but neither an exact generation nor a PID/birth transition.
button.disabled = false;
const goodBefore = successCount;
clickHandler.call(button, {preventDefault(){}});
requests.at(-1).done({status:'ok',action:'stop',state:'stopped',verified:true,
  lifecycle_result:{...afterOnly, runtime_before:'RUNNING', stage:'before-after-state'}});
check(successCount === goodBefore+1, 'verified FD9 before/after state refused');
// Real unknown/partial and adversarial results never become terminal.
for (const fake of [
  {...afterOnly, code:'ENGINE_EXIT_EARLY'},
  {...afterOnly, action:'start'},
  {...afterOnly, stage:'preflight'},
  {...afterOnly, verification:'uncertain'},
  {...afterOnly, runtime_before:'RUNNING'},
  {...afterOnly, stage:'before-after-state'},
  {...afterOnly, runtime_before:'FOREIGN', stage:'before-after-state'},
  {...afterOnly, runtime_before:'STOPPED', stage:'terminal-only'},
  {...afterOnly, runtime_after:'RUNNING'},
  {...afterOnly, exit_status:70},
  {...afterOnly, operation_id:'f'.repeat(32)},
  {...afterOnly, secret:'secret.example'},
]) {
  button.disabled = false;
  badStart = shown.length; badSuccess = successCount;
  clickHandler.call(button, {preventDefault(){}});
  requests.at(-1).done({status:'ok',action:'stop',state:'stopped',verified:true,
                        lifecycle_result:fake});
  check(shown.length === badStart+1 && successCount === badSuccess,
        'S11C_UNQUALIFIED_TYPED_TERMINAL_ACCEPTED:' + JSON.stringify(fake));
}
// A genuine Start must carry the same typed after-only proof; no second
// startup action or engine process is created by this inert JS test.
currentServiceState = 'stopped';
button.disabled = false;
const goodStartSuccess = successCount, goodStartRefresh = refreshCount;
clickHandler.call(button, {preventDefault(){}});
requests.at(-1).done({status:'ok',action:'start',state:'started',verified:true,
   lifecycle_result:{...afterOnly, action:'start',
       code:'TERMINAL_RUNNING_CONFIRMED', runtime_after:'RUNNING'}});
check(successCount === goodStartSuccess+1 && refreshCount === goodStartRefresh+1,
      'typed same-FD9 Start terminal proof refused');
currentServiceState = 'started';
// Transport-200 without the original-FD9 terminal proof MUST be visible
// uncertainty, not an apparently successful Stop (inert JS source test).
button.disabled = false;
const beforeBad = shown.length, successBeforeBad = successCount;
clickHandler.call(button, {preventDefault(){}});
requests.at(-1).done({status:'ok',action:'stop',state:'stopped',verified:false});
check(shown.length === beforeBad+1 && successCount === successBeforeBad &&
      shown.at(-1)[1].includes('Остановка Zapret2 не подтверждена.'),
      'unconfirmed 200 accepted as stopped');
// Raw legacy configd stderr on Stop must never be reflected.
clickOne('started','en','/conf/config.xml:secret-backend-error',
         'Zapret2 Stop was not confirmed.');
check(!shown.at(-1)[1].includes('/conf/config.xml'),
      'Stop leaked backend diagnostic');
console.log('S03E2_ACTUAL_STRATEGIES_HANDLER_INERT_RU_EN_PASS');
console.log('S03E3D_UNCONFIRMED_HTTP_200_FAIL_CLOSED_INERT_PASS');
console.log('S05L_REAL_HANDLER_RU_EN_UNTRUSTED_MESSAGE_FAIL_CLOSED=PASS');
console.log('S11C_REACHABLE_LIFECYCLE_ERRORS_RU_EN=PASS');
"""
    if browser_cases:
        script += "\nconst browserCases = " + json.dumps(browser_cases, ensure_ascii=False) + ";\n"
        script += r"""
check(browserCases.length === 4, 'P3_BROWSER_LIFECYCLE_CASE_COUNT');
for (const [state, locale, expected] of browserCases) {
    // Match Playwright's intercepted HTTP 503 {"message":""} response.
    clickOne(state, locale, '', expected);
}
console.log('P3_BROWSER_LIFECYCLE_EXPECTATIONS_SOURCE_PASS');
"""
    result = subprocess.run([node, "-"], input=script, text=True,
                            capture_output=True, timeout=20, check=False)
    if result.returncode != 0:
        raise RuntimeError("S03E2_HANDLER_FAILED: " + result.stderr[-3000:])
    if "S03E2_ACTUAL_STRATEGIES_HANDLER_INERT_RU_EN_PASS" not in result.stdout:
        raise RuntimeError("S03E2_HANDLER_MISSING_WITNESS")
    if "S05L_REAL_HANDLER_RU_EN_UNTRUSTED_MESSAGE_FAIL_CLOSED=PASS" not in result.stdout:
        raise RuntimeError("S05L_SAFE_START_DIAGNOSTIC_NOT_VERIFIED")
    if "S11C_REACHABLE_LIFECYCLE_ERRORS_RU_EN=PASS" not in result.stdout:
        raise RuntimeError("S11C_REACHABLE_ERROR_LOCALE_NOT_VERIFIED")
    if browser_cases and "P3_BROWSER_LIFECYCLE_EXPECTATIONS_SOURCE_PASS" not in result.stdout:
        raise RuntimeError("P3_BROWSER_LIFECYCLE_EXPECTATIONS_NOT_VERIFIED")
    print(result.stdout.strip())


def test_lab_restoration_summary() -> None:
    """S05s: real terminal summary, without a native Lab mutation or raw fields."""
    view = (GENERAL.parent / "diagnostics.volt").read_text(encoding="utf-8")
    summary = re.search(r"(?ms)^    function renderResultSummary\(data\) \{.*?^    \}", view)
    assert summary is not None, "S05S_REAL_LAB_SUMMARY_MISSING"
    # Read both actual translations from the view, not a substitute dictionary.
    passes = re.findall(r"restorationPass:'([^']+)'", view)
    refusals = re.findall(r"restorationUnconfirmed:'([^']+)'", view)
    assert passes == ["Успешно", "Pass"]
    assert refusals == ["Восстановление не подтверждено", "Restoration not verified"]
    import json
    locales = json.dumps([dict(restorationPass=p, restorationUnconfirmed=r)
                          for p, r in zip(passes, refusals)], ensure_ascii=False)
    script = r'''
"use strict";
const assert = require('node:assert/strict');
const locales = ''' + locales + r''';
let fields, isRussian, ui;
function $(id) { return {
    toggle(value) { fields[id + ':visible'] = value; },
    text(value) { fields[id] = value; }
}; }
function terminal(state) { return state === 'completed' || state === 'error'; }
function label(labels, key) { return labels[key] || key; }
const modeLabels = {}, outcomeLabels = {};
''' + summary.group(0) + r'''
const cases = [
    [{state:'error', outcome:'RESTORE_FAILED', restoration:{verified:false,final_state:'unknown',temporary_runtime_clean:false}}, 'restorationUnconfirmed'],
    [{state:'error', outcome:'RESTORE_FAILED'}, 'restorationUnconfirmed'],
    [{state:'error', outcome:'RESTORE_FAILED', restoration:{verified:true}}, 'restorationUnconfirmed'],
    [{state:'error', outcome:'ERROR', restoration:{verified:false}}, 'restorationUnconfirmed'],
    [{state:'completed', outcome:'SUCCESS', restoration:{verified:true}}, 'restorationPass'],
    [{state:'completed', outcome:'SUCCESS'}, '—'],
    [{state:'completed', outcome:'SUCCESS', restoration:{verified:'true'}}, '—'],
    [{state:'error', outcome:'ERROR', restoration:{verified:'false',message:'secret.example'}}, '—'],
    [{state:'running', outcome:'RESTORE_FAILED', restoration:{verified:false}}, undefined]
];
for (let i=0; i<locales.length; ++i) {
    isRussian = i === 0; ui = locales[i];
    for (const [data,key] of cases) {
        fields = {};
        renderResultSummary(data);
        assert.equal(fields['#strategyLabResultRestoration'], ui[key] ?? key);
        assert.equal(fields['#strategyLabResultBox:visible'], terminal(data.state));
    }
}
console.log('S05S_REAL_LAB_RESTORATION_SUMMARY_RU_EN_PASS');
'''
    node = shutil.which("node")
    assert node, "S05S_NODE_REQUIRED"
    result = subprocess.run([node, "-"], input=script, text=True,
                            capture_output=True, timeout=20, check=False)
    if result.returncode != 0:
        raise RuntimeError("S05S_SUMMARY_FAILED: " + result.stderr[-2000:])
    assert "S05S_REAL_LAB_RESTORATION_SUMMARY_RU_EN_PASS" in result.stdout
    print(result.stdout.strip())



def main() -> None:
    handler, localizer = assert_source()
    test_js_handler(handler, localizer)
    test_lab_restoration_summary()
    print("S03E2_VOICE_READONLY_SOURCE_CONTRACT_PASS")
    print("S03E2_NATIVE_GUI_RU_EN_CLICK_NOT_TESTED=1")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"S03E2_FAIL={type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
