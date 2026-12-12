<?php
/** Common GUI envelope and both unchanged Apply backend endpoints. */
require_once __DIR__ . '/../src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/SharedApplyEnvelope.php';
require_once __DIR__ . '/../src/opnsense/scripts/OPNsense/Zapret/shared_apply_request.php';
require_once __DIR__ . '/../src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/SettingsApply.php';
use OPNsense\Zapret\Api\SharedApplyEnvelope as Envelope;
use OPNsense\Zapret\Native\SharedApplyRequest as RootRequest;
use OPNsense\Zapret\Api\SettingsApply;

function must(bool $pass, string $message): void {
    if (!$pass) { fwrite(STDERR, "FAIL: $message\n"); exit(1); }
}
function invalid(callable $callback): void {
    try { $callback(); }
    catch (\InvalidArgumentException $error) { return; }
    throw new \RuntimeException('Invalid shared Apply form accepted');
}
foreach (['voice','strategies'] as $page) {
    $sync = $page === 'voice'
        ? ['snapshot'=>str_repeat('a',64)]
        : ['telegramips_baseline'=>'91.108.0.0/16'];
    $fields = $page === 'voice'
        ? ['voice'=>['telegram'=>['enabled'=>'1','args'=>'--filter-udp=*']],
           'hostlist'=>['telegramips'=>'91.108.13.10']]
        : ['strategy'=>['trafficargs'=>'--filter-tcp=443'],
           'hostlist'=>['telegramips'=>'91.108.0.0/16']];
    $token = Envelope::encode($page,$fields,$sync);
    must(strlen($token) <= 65536 && preg_match('/^[A-Za-z0-9_-]+$/D',$token) === 1,
         'Native configd parameter is not bounded base64url');
    $decoded = RootRequest::decode($token);
    must($decoded === ['page'=>$page,'fields'=>$fields,'sync'=>$sync],
         'Native root did not decode precisely the GUI page fields');
}
// Preview-only snapshot cannot be replayed as a state-changing Apply.
$previewSync = ['telegramips_baseline'=>'', 'preview_snapshot'=>str_repeat('c',64)];
$previewToken = Envelope::encode('strategies', [], $previewSync, true);
must(RootRequest::decode($previewToken, true)['sync'] === $previewSync,
    'Preview-only snapshot lost at native boundary');
invalid(fn()=>RootRequest::decode($previewToken));
invalid(fn()=>Envelope::encode('strategies', [], $previewSync));
invalid(fn()=>Envelope::encode('strategies', [], ['telegramips_baseline'=>''], true));
invalid(fn()=>Envelope::encode('voice', [], ['snapshot'=>str_repeat('c',64)], true));
invalid(fn()=>Envelope::encode('strategies', [], ['telegramips_baseline'=>'',
    'preview_snapshot'=>'bad'], true));
$applyId = str_repeat('a',32);
must(Envelope::decisionFromReceipt("apply-decision=NO_CHANGE\napplied-id=".$applyId) === 'NO_CHANGE',
     'Exact typed NO_CHANGE receipt refused');
must(Envelope::decisionFromReceipt("apply-decision=SAVE_ONLY\napplied-id=".$applyId) === 'SAVE_ONLY',
     'Exact typed SAVE_ONLY receipt refused');
must(Envelope::decisionFromReceipt("apply-decision=RELOAD\napplied-id=".$applyId) === 'RELOAD',
     'Exact typed RELOAD receipt refused');
must(Envelope::decisionFromReceipt("applied-id=".$applyId) === null &&
     Envelope::decisionFromReceipt("wan-saved=".str_repeat('a',64)) === null,
     'Legacy receipt was silently reclassified');
must(Envelope::decisionFromReceipt("apply-decision=RESTART\napplied-id=".$applyId) === 'RESTART',
     'Exact typed RESTART receipt refused');
must(Envelope::decisionFromReceipt("apply-decision=STOP\napplied-id=".$applyId) === 'STOP',
     'Exact typed STOP receipt refused');
must(Envelope::decisionFromReceipt("apply-decision=START\napplied-id=".$applyId) === 'START',
     'Exact typed START receipt refused');
foreach (["apply-decision=START\napplied-id=bad",
          "apply-decision=NO_CHANGE", "apply-decision=NO_CHANGE\napplied-id=bad",
          "unexpected\napply-decision=NO_CHANGE\napplied-id=".$applyId,
          "apply-decision=NO_CHANGE\napply-decision=NO_CHANGE\napplied-id=".$applyId] as $badReceipt) {
    invalid(fn()=>Envelope::decisionFromReceipt($badReceipt));
}
// A native Apply refusal must never be treated as a successful commit.
foreach (['strategies','voice'] as $page) {
    foreach ([['D16','ENGINE_START_NO_LIVE_PID','bind (DIVERT4): Address already in use'],
              ['D16','ENGINE_START_STABILITY_UNVERIFIED',null],
              ['D17','IPFW_ATTACH_FAILED','ipfw: getsockopt(IP_FW_XADD): Invalid argument']] as [$stage,$code,$excerpt]) {
        $ref = 'original-shared-apply-journal:' . $applyId . ':' . str_repeat('d',64);
        $d = ['schema'=>1,'action'=>$page === 'voice' ? 'voice-apply' : 'apply',
            'operation_id'=>$applyId,'code'=>$code,'stage'=>$stage,'exit_status'=>70,
            'runtime_before'=>'UNKNOWN','runtime_after'=>'UNKNOWN','active_generation'=>null,
            'verification'=>'uncertain','stderr_excerpt'=>$excerpt,'log_ref'=>$ref];
        $prefix = 'zapret-api-apply-diagnostic-v1=';
        $wire = $prefix.json_encode($d,JSON_UNESCAPED_SLASHES);
        must(Envelope::failureFromReceipt($wire,$page) === $d, 'Original Apply diagnostic lost');
        foreach ([$wire."\napplied-id=".$applyId, $wire."\n".$wire, $wire.'secret',
                  $prefix.json_encode(array_replace($d,['verification'=>'verified']),JSON_UNESCAPED_SLASHES),
                  $prefix.json_encode(array_replace($d,['stderr_excerpt'=>'secret.example']),JSON_UNESCAPED_SLASHES),
                  str_replace($ref,str_replace($applyId,str_repeat('b',32),$ref),$wire)] as $bad) {
            invalid(fn()=>Envelope::failureFromReceipt($bad,$page));
        }
        $restored = array_replace($d, ['runtime_before'=>'STOPPED', 'runtime_after'=>'STOPPED', 'verification'=>'verified']);
        $restoredWire = $prefix.json_encode($restored,JSON_UNESCAPED_SLASHES);
        if ($page === 'strategies') {
            must(Envelope::failureFromReceipt($restoredWire,$page) === $restored, 'Linked Saved Start diagnostic lost');
            foreach (['runtime_before'=>'UNKNOWN', 'runtime_after'=>'RUNNING', 'verification'=>'uncertain'] as $key=>$value) {
                invalid(fn()=>Envelope::failureFromReceipt($prefix.json_encode(array_replace($restored,[$key=>$value]),JSON_UNESCAPED_SLASHES),$page));
            }
        } else {
            invalid(fn()=>Envelope::failureFromReceipt($restoredWire,$page));
        }
        invalid(fn()=>Envelope::failureFromReceipt($wire,$page === 'voice' ? 'strategies' : 'voice'));
    }
}
must(Envelope::failureFromReceipt('ipfw-attach-failure=rule-add-rejected','voice') === null &&
     Envelope::failureFromReceipt('applied-id='.$applyId,'strategies') === null,
     'Historical Apply receipts changed');
invalid(fn()=>Envelope::encode('unknown',[],['snapshot'=>'x']));
invalid(fn()=>Envelope::encode('voice',[],['telegramips_baseline'=>'old']));
invalid(fn()=>Envelope::encode('strategies',[],['snapshot'=>'bad']));
invalid(fn()=>Envelope::encode('voice',['hostlist'=>['customips'=>str_repeat('x',100000)]],
                             ['snapshot'=>str_repeat('a',64)]));
// Real Voice form with a valid saved IPv6 IPSET larger than the configd
// envelope. Keep the complete form for the original Python validator, use
// the existing exact SHA splice in both directions, and repeat the original
// whole-model snapshot gate. Nothing is written and no XML is fabricated.
$voiceSaved = ['general'=>['enabled'=>'1','waninterface'=>'WAN'],
    'strategy'=>[], 'voice'=>[], 'hostlist'=>[]];
$voiceForm = ['voice'=>[], 'hostlist'=>[]];
foreach (['telegram','discord','x','sip','custom'] as $service) {
    $voiceSaved['voice'][$service] = $voiceForm['voice'][$service] = ['enabled'=>'0','args'=>''];
    $voiceSaved['hostlist'][$service.'ips'] = $voiceForm['hostlist'][$service.'ips'] = '';
}
$voiceLarge = implode("\n", array_map(static fn(int $i): string =>
    sprintf('2001:db8:%x:1:1234:5678:9abc:def0', $i), range(1,3000)));
must(strlen($voiceLarge) > 65536, 'Voice large IPSET fixture too small');
$voiceSaved['hostlist']['telegramips'] = $voiceLarge;
$voiceForm['hostlist']['telegramips'] = $voiceLarge;
$voiceForm['voice']['custom']['args'] = '--filter-udp=3478';
$voiceSync = ['snapshot'=>\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($voiceSaved)];
$voicePlan = SettingsApply::prepareVoice($voiceSaved,$voiceForm,$voiceSync['snapshot']);
must($voicePlan['result']==='prepared' && $voicePlan['changed_fields']===['voice.custom.args'],
    'Original Voice Python validator rejected large unchanged IPSET');
invalid(fn()=>Envelope::encode('voice',$voiceForm,$voiceSync));
foreach ([$voiceLarge, $voiceLarge . "\n2001:db8:ffff:1:1234:5678:9abc:def0"] as $target) {
    $voiceForm['hostlist']['telegramips'] = $target;
    $compacted = Envelope::compactStrategies($voiceForm,$voiceSaved);
    must(isset($compacted['hostlist']['telegramips']['__zapret_list_delta']), 'Voice IPSET delta missing');
    $wire = Envelope::encode('voice',$compacted,$voiceSync);
    $root = RootRequest::decode($wire);
    $expanded = Envelope::expandStrategies($root['fields'],$voiceSaved);
    must($expanded===$voiceForm && strlen($wire)<8192, 'Voice list bytes lost across native envelope');
    must(SettingsApply::prepareVoice($voiceSaved,$expanded,$root['sync']['snapshot'])===
        SettingsApply::prepareVoice($voiceSaved,$voiceForm,$voiceSync['snapshot']), 'Voice root revalidation changed');
    $stale = $voiceSaved;
    $stale['hostlist']['telegramips'] .= "\n2001:db8:ffff:2:1234:5678:9abc:def0";
    invalid(fn()=>Envelope::expandStrategies($root['fields'],$stale));
}
printf("PASS: Voice large IPSET %d bytes; exact original validator and bounded SHA delta\n", strlen($voiceLarge));
// A completely unrelated, valid list replacement cannot fit as a splice.
// Verify the real normalizers and wire codec, using an injected upload
// reader only for the portable test (native reader is exercised separately).
$upload = \OPNsense\Zapret\Api\SharedApplyListUpload::class;
$metaFor = static fn(string $text, string $suffix='AaBbCc'): array => [
    'path'=>'/var/lib/php/tmp/php'.$suffix, 'size'=>strlen($text),
    'sha256'=>hash('sha256',$text), 'owner_uid'=>0,
];
$voiceForm['hostlist']['telegramips'] = str_replace('2001:db8:', '2001:db9:', $voiceLarge);
// Make the first and last differing prefixes far apart, so a splice cannot help.
$replacement = $voiceForm['hostlist']['telegramips'];
$compacted = Envelope::compactStrategies($voiceForm, $voiceSaved);
invalid(fn()=>Envelope::encode('voice',$compacted,$voiceSync));
$wireFields = $upload::compact($compacted,$voiceForm,['telegramips'=>$metaFor($replacement)],$voiceSaved,'voice');
$wire = Envelope::encode('voice',$wireFields,$voiceSync);
$root = RootRequest::decode($wire);
$reader = static fn(array $meta): string => $replacement;
$expanded = $upload::expand($root['fields'],$voiceSaved,'voice',false,$reader);
must(strlen($wire)<8192 && $expanded===$voiceForm, 'Full replacement lost Voice list bytes');
must(SettingsApply::prepareVoice($voiceSaved,$expanded,$voiceSync['snapshot'])===
    SettingsApply::prepareVoice($voiceSaved,$voiceForm,$voiceSync['snapshot']), 'Voice replacement validator diverged');
invalid(fn()=>$upload::expand($root['fields'],$stale,'voice',false,$reader));
invalid(fn()=>$upload::expand($root['fields'],$voiceSaved,'voice',false,static fn($m)=>$replacement.'x'));
$foreign = $root['fields'];
$foreign['hostlist']['youtubedomains'] = $foreign['hostlist']['telegramips'];
invalid(fn()=>$upload::expand($foreign,$voiceSaved,'voice',false,$reader));
// Strategy manual Apply sorts/deduplicates using the ORIGINAL Python policy.
// Preview does not sort; both must reconstruct the exact PHP-validated image.
$raw = implode("\n",array_reverse(array_map(static fn(int $i):string=>
    sprintf('node%05d.new.example.org',$i), range(1,6000))));
$manualSaved = $voiceSaved;
$manualSaved['hostlist']['userdomains'] = 'old.example.net';
foreach ([false,true] as $preview) {
    $normalized = \OPNsense\Zapret\Api\DomainSetPolicyBridge::inspect($raw,'userdomains',sortManual:!$preview)['normalized'];
    $target = ['hostlist'=>['userdomains'=>$normalized]];
    $sync = Envelope::compactStrategiesSync(['telegramips_baseline'=>$voiceLarge] +
        ($preview ? ['preview_snapshot'=>\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($manualSaved)] : []));
    invalid(fn()=>Envelope::encode('strategies',Envelope::compactStrategies($target,$manualSaved),$sync,$preview));
    $wireFields = $upload::compact(Envelope::compactStrategies($target,$manualSaved),$target,
        ['userdomains'=>$metaFor($raw)],$manualSaved,'strategies');
    $wire = Envelope::encode('strategies',$wireFields,$sync,$preview);
    $root = RootRequest::decode($wire,$preview);
    must(strlen($wire)<8192 && $upload::expand($root['fields'],$manualSaved,'strategies',$preview,
        static fn($m)=>$raw)===$target, 'Full manual list replacement lost original normalized image');
    $bad=$root['fields'];
    $bad['hostlist']['userdomains']['__zapret_list_upload']['after']=str_repeat('0',64);
    invalid(fn()=>$upload::expand($bad,$manualSaved,'strategies',$preview,static fn($m)=>$raw));
}
printf("PASS: arbitrary full replacement Voice %d bytes / Strategies %d bytes, exact upload reference and normalized image\n",strlen($replacement),strlen($raw));
// A valid existing large shared Telegram baseline must not by itself fill
// argv for an unrelated Strategies edit. Preserve the old CRLF/trailing-LF
// comparison, carry only the normalized digest, and reject stale root data.
$rawSync = ['telegramips_baseline'=>str_replace("\n", "\r\n", $voiceLarge) . "\r\n"];
$edit = ['strategy'=>['trafficargs'=>'--filter-tcp=443']];
$expectedPlan = SettingsApply::prepareStrategies($voiceSaved, $edit, $rawSync['telegramips_baseline']);
invalid(fn()=>Envelope::encode('strategies', $edit, $rawSync));
foreach ([false, true] as $preview) {
    $sync = $rawSync;
    if ($preview) $sync['preview_snapshot'] = $voiceSync['snapshot'];
    $compactedSync = Envelope::compactStrategiesSync($sync);
    $token = Envelope::encode('strategies',$edit,$compactedSync,$preview);
    must(strlen($token)<1024, 'Large shared baseline still crosses configd argv');
    $native = RootRequest::decode($token,$preview);
    $baseline = Envelope::strategiesBaseline($native['sync'],$voiceSaved);
    must(SettingsApply::prepareStrategies($voiceSaved,$native['fields'],$baseline)===$expectedPlan,
        'Strategies SHA baseline changed existing text semantics');
    invalid(fn()=>Envelope::strategiesBaseline($native['sync'],$stale));
    $both = $compactedSync + $rawSync;
    invalid(fn()=>Envelope::encode('strategies',$edit,$both,$preview));
    if ($preview) invalid(fn()=>RootRequest::decode($token));
}
$smallSync = ['telegramips_baseline'=>'192.0.2.1'];
must(Envelope::compactStrategiesSync($smallSync)===$smallSync,'Small legacy baseline changed');
echo "PASS: large shared Strategies Telegram baseline; compact SHA guard and stale refusal\n";

// A single new Exclude IPSet entry must never implicitly normalize a huge
// unchanged domain list (e.g. the user's saved file ends with a newline).
// Previously, eager normalization expanded the changed map past 64 KiB.
$largeUnchangedDomains = implode("\n", array_map(
    static fn(int $index): string => sprintf('node%05d.example.org', $index),
    range(1, 4400)
)) . "\n";
$previous = [
    'general' => ['enabled'=>'1','waninterface'=>'WAN','divertport'=>'989'],
    'strategy' => ['trafficargs'=>'--filter-tcp=443','extraargs'=>''],
    'hostlist' => [
        'mode'=>'all', 'telegramips'=>'91.108.0.0/16',
        'youtubedomains'=>$largeUnchangedDomains, 'excludeipset'=>'',
    ],
    'voice' => ['waninterface'=>'WAN'],
];
$posted = ['hostlist'=>[
    'youtubedomains'=>$largeUnchangedDomains,
    'excludeipset'=>'192.0.2.0/24',
]];
$plan = SettingsApply::prepareStrategies($previous, $posted, '91.108.0.0/16');
must($plan['changed_fields'] === ['hostlist.excludeipset'],
     'Exclude-only POST unexpectedly changes unchanged saved domain data');
$smallFields = ['hostlist'=>['excludeipset'=>$plan['candidate']['hostlist']['excludeipset']]];
$small = Envelope::encode('strategies', $smallFields,
                          ['telegramips_baseline'=>'91.108.0.0/16']);
must(RootRequest::decode($small)['fields'] === $smallFields,
     'Excluded-only native envelope did not preserve the real edited field');
$eagerNormalized = rtrim($largeUnchangedDomains, "\n");
must($eagerNormalized !== $largeUnchangedDomains && strlen($eagerNormalized) > 65536,
     'Oversized unchanged fixture is not an eager-normalization regression');
invalid(fn()=>Envelope::encode('strategies', [
    'hostlist'=>['excludeipset'=>'192.0.2.0/24',
                 'youtubedomains'=>$eagerNormalized],
], ['telegramips_baseline'=>'91.108.0.0/16']));
$root=dirname(__DIR__).'/src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/';
$voice=file_get_contents($root.'VoiceController.php');
$settings=file_get_contents($root.'SettingsController.php');
must(str_contains($settings,
     "if (!in_array('hostlist.' . \$field, \$plan['changed_fields'], true)) {"),
     'Strategies controller can normalize untouched large lists into configd argv');
foreach (['voice'=>$voice,'strategies'=>$settings] as $page=>$source) {
    $start=strpos($source,'public function applyAction()');
    must($start!==false,'Existing '.$page.' GUI Apply action was renamed');
    $end=strpos($source,'public function ', $start+20);
    $apply=$end===false?substr($source,$start):substr($source,$start,$end-$start);
    must(str_contains($apply,"configdpRun(") &&
         str_contains($apply,"'zapret shared_apply'") &&
         str_contains($apply,"SharedApplyEnvelope::encode('$page'"),
         'GUI Apply not wired to the same native FD9 action');
    must(!str_contains($apply,"configdRun('zapret reconfigure'") &&
         !str_contains($apply,'$config->save(') &&
         !str_contains($apply,'serializeToConfig('),
         'GUI save-then-reconfigure remained in '.$page.' Apply');
    must(str_contains($apply,'throwReadOnly()'), 'Read-only RBAC check absent');
    must(str_contains($apply,'$config->unlock();'), 'GUI Config lock may leak into FD9');
}
$action=file_get_contents(dirname(__DIR__).'/src/opnsense/service/conf/actions.d/actions_zapret.conf');
must(str_contains($action,"[shared_apply]\n") &&
     str_contains($action,'zapret_service.sh shared-apply-run') &&
     str_contains($action,'parameters:%s %s'),
     'Shared configd action contract missing');
foreach (['shared_apply', 'shared_apply_wan'] as $name) {
    must(preg_match('/^\['.$name.'\]\n([^\[]*)/m', $action, $section) === 1 &&
         preg_match('/^type:script_output$/m', $section[1]) === 1 &&
         preg_match('/^errors:no$/m', $section[1]) === 1,
         'Native Apply configd refuses to carry qualified nonzero stdout');
}
foreach (['input', 'candidate-shape', 'candidate-modes', 'candidate-observer', 'candidate-engine', 'owner-pair', 'owner-census', 'owner-legacy', 'owner-ipfw', 'stopped-ipfw', 'first-inert-owner', 'previous-observer'] as $stage) {
    must(Envelope::runtimePreflightStage('preflight-rejected=runtime-preflight:' . $stage) === $stage,
        'Original runtime preflight stage lost');
}
foreach (['preflight-rejected=runtime-preflight', 'preflight-rejected=runtime-preflight:private.example',
    "preflight-rejected=runtime-preflight:owner-ipfw\n",
    "preflight-rejected=runtime-preflight:owner-ipfw\nsecret",
    'preflight-rejected=runtime-preflight:owner-ipfw:extra', 'applied-id=' . str_repeat('a',32)] as $bad) {
    must(Envelope::runtimePreflightStage($bad) === null, 'Unqualified runtime preflight accepted');
}
must(str_contains($settings, 'SharedApplyEnvelope::runtimePreflightStage($response)') &&
    str_contains($settings, "'runtime_preflight_stage' => \$runtimePreflightStage"),
    'Original Strategies API does not expose bounded stage');
echo "S14_RUNTIME_PREFLIGHT_STAGE_PHP_SOURCE=PASS\n";
echo "PASS: both unchanged GUI Apply endpoints use same bounded native FD9 envelope\n";
