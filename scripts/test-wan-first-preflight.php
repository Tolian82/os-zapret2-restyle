<?php
require_once __DIR__ . '/../src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/WanRequirement.php';
require_once __DIR__ . '/../src/opnsense/scripts/OPNsense/Zapret/shared_apply_request.php';
use OPNsense\Zapret\Api\WanRequirement;
use OPNsense\Zapret\Native\SharedApplyRequest;
function wanAssert(bool $condition, string $message): void {
    if (!$condition) { fwrite(STDERR, "FAIL WAN-FIRST: $message\n"); exit(1); }
}
$empty=['general'=>['enabled'=>'0','waninterface'=>''],
    'voice'=>['telegram'=>['enabled'=>'0']]];
wanAssert(!WanRequirement::missingBeforeActivation($empty),'disabled settings Save blocked');
$active=$empty; $active['general']['enabled']='1';
wanAssert(WanRequirement::missingBeforeActivation($active),'missing WAN bypassed');
wanAssert(!WanRequirement::missingBeforeActivation($active,
    ['general'=>['waninterface'=>'wan']]),'same-Apply WAN blocked');
wanAssert(WanRequirement::missingBeforeActivation($empty,
    ['voice'=>['telegram'=>['enabled'=>'1']]]),'Voice-only bypassed');
wanAssert(WanRequirement::effectiveWan($empty,
    ['general'=>['waninterface'=>'opt0']])==='opt0','TUN selection lost');
$native = $active;
$native['general']['waninterface'] = [
    'wan'=>['selected'=>'0'], 'lo0'=>['selected'=>'1'],
    'opt0'=>['selected'=>'0'],
];
wanAssert(WanRequirement::effectiveWan($native)==='lo0',
    'native OPNsense selected-option InterfaceField was misread');
wanAssert(!WanRequirement::missingBeforeActivation($native),
    'native selected WAN incorrectly reported missing');
$native['general']['waninterface'] = [
    'wan'=>['selected'=>'0'], 'lo0'=>['selected'=>'0'],
];
wanAssert(WanRequirement::missingBeforeActivation($native),
    'no native selected WAN incorrectly accepted');
$phase=null;
try {
    SharedApplyRequest::prepare(['page'=>'strategies','fields'=>[],
        'sync'=>['telegramips_baseline'=>'']],$active,'<broken-strategy',$phase);
    wanAssert(false,'invalid candidate masked missing WAN');
} catch (\InvalidArgumentException $e) {
    wanAssert($phase==='wan-required','WAN not first candidate preflight');
}
// Internal inherited-FD9 Lab start must not skip the same prerequisite.
$serviceSource = file_get_contents(__DIR__ .
    '/../src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh');
$labStart = strpos($serviceSource, "        strategy-lab-start|upstream-service-start)\n");
wanAssert($labStart !== false, 'internal Laboratory start entry is missing');
$labEnd = strpos($serviceSource, "\n            ;;", $labStart);
wanAssert($labEnd !== false, 'internal Laboratory start branch is incomplete');
$labTail = substr($serviceSource, $labStart, $labEnd - $labStart);
$labGate = strpos($labTail, 'wan_first_service require || return $?');
$labOwner = strpos($labTail, '$(ordinary_service_owner_service terminal)');
wanAssert($labGate !== false && $labOwner !== false && $labGate < $labOwner,
    'inherited-FD9 Laboratory start can bypass WAN-first before runtime');
$earlyVoice = strpos($serviceSource, 'telegram-voice-enable) wan_first_service require');
wanAssert($earlyVoice !== false,
    'explicit Voice-only ENABLE must require WAN even when saved Enabled=OFF');
$labSource = file_get_contents(__DIR__ .
    '/../src/opnsense/scripts/OPNsense/Zapret/strategy_lab/launch.sh');
wanAssert(strpos($labSource, 'wan_first=$("${SCRIPT_DIR}/wan_preflight.sh" require)') !== false,
    'Standard/Extended Lab WAN check missing');
wanAssert(strpos($labSource, '[ ! -x "${STRATEGY_LAB_DVTWS_BIN}" ]') >
    strpos($labSource, '_wan_first=') &&
    strpos($labSource, '[ ! -x "${STRATEGY_LAB_DVTWS_BIN}" ]') <
    strpos($labSource, '_strategy_lab_jobdir=$(mktemp'),
    'Standard/Extended Lab must check engine before allocating Job');
$actionFile = file_get_contents(__DIR__ .
    '/../src/opnsense/service/conf/actions.d/actions_zapret.conf');
foreach (['strategy_lab_start', 'strategy_lab_circular_start'] as $action) {
    $pos = strpos($actionFile, '[' . $action . "]\n");
    wanAssert($pos !== false, 'native Laboratory action missing: ' . $action);
    $end = strpos($actionFile, "\n[", $pos + 1);
    $section = substr($actionFile, $pos, $end === false ? null : $end - $pos);
    wanAssert(strpos($section, "type:script_output\nerrors:no\n") !== false,
        'configd masks typed WAN/engine refusal in ' . $action);
}
echo "PASS: WAN-first inactive Save, candidate, Voice, TUN, Lab, engine before Job and configd structured refusal\n";
