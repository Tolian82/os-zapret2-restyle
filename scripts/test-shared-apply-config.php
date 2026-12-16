<?php
/** Validate native shared Config preflight and fixed owned plan paths. */
require_once __DIR__ . '/../src/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php';
require_once __DIR__ . '/../src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/SettingsApply.php';

use OPNsense\Zapret\Native\SharedApplyConfigWorker as Worker;
use OPNsense\Zapret\Api\SettingsApply;

function must(bool $ok, string $why): void {
    if (!$ok) { fwrite(STDERR, "FAIL: $why\n"); exit(1); }
}
function denies(callable $cb): void {
    try { $cb(); }
    catch (\InvalidArgumentException | \RuntimeException $expected) { return; }
    throw new \RuntimeException('Unexpected accepted native Config plan');
}
$root=sys_get_temp_dir().'/native-shared-'.bin2hex(random_bytes(8));
mkdir($root,0700);
chmod($root,0700);
$id=str_repeat('a',32);
// Actual final Config worker projection, not a mock result producer.
$projectStart = new \ReflectionMethod(Worker::class, 'savedStartLifecycleResult');
$success = ['result'=>'saved-start-committed', 'id'=>$id];
$expected = ['schema'=>1, 'action'=>'start', 'operation_id'=>$id,
    'code'=>'TERMINAL_RUNNING_CONFIRMED', 'stage'=>'before-after-state', 'exit_status'=>0,
    'runtime_before'=>'STOPPED', 'runtime_after'=>'RUNNING', 'active_generation'=>$id,
    'verification'=>'verified', 'stderr_excerpt'=>null, 'log_ref'=>null];
must($projectStart->invoke(null, $success, $id, 0) === $expected, 'success projection');
foreach ([['D16',1,'no-live-pid','ENGINE_START_NO_LIVE_PID'],
          ['D16',70,'no-live-pid','ENGINE_START_NO_LIVE_PID'],
          ['D16',1,'stability-unverified','ENGINE_START_STABILITY_UNVERIFIED'],
          ['D16',70,'stability-unverified','ENGINE_START_STABILITY_UNVERIFIED'],
          ['D17',1,'rule-add-rejected','IPFW_ATTACH_FAILED']] as [$stage,$activationRc,$cause,$code]) {
    $failure = ['result'=>'saved-start-restored-failure', 'id'=>$id, 'stage'=>$stage,
        'activation_exit_status'=>$activationRc, 'cause'=>$cause];
    $wanted = array_replace($expected, ['code'=>$code,'stage'=>$stage,'exit_status'=>70,
        'runtime_after'=>'STOPPED','active_generation'=>null]);
    must($projectStart->invoke(null, $failure, $id, 70) === $wanted, 'failure projection');
    denies(fn()=>$projectStart->invoke(null, $failure, $id, 0));
    denies(fn()=>$projectStart->invoke(null, $failure + ['raw'=>'secret'], $id, 70));
    denies(fn()=>$projectStart->invoke(null, array_replace($failure,['activation_exit_status'=>'1']), $id, 70));
    denies(fn()=>$projectStart->invoke(null, array_replace($failure,['cause'=>'unknown']), $id, 70));
    denies(fn()=>$projectStart->invoke(null, $failure, str_repeat('b',32), 70));
}
denies(fn()=>$projectStart->invoke(null, $success, $id, 70));
denies(fn()=>$projectStart->invoke(null, ['result'=>'saved-start-locked-attested','id'=>$id], $id, 0));
denies(fn()=>$projectStart->invoke(null, ['result'=>'saved-start-committed','id'=>'x'], 'x', 0));
echo "S11C_PRIVATE_CANONICAL_RESULT=PASS\n";

$work=$root.'/'.$id;
mkdir($work,0700);
chmod($work,0700);
$state=[
    'general'=>['enabled'=>'1','waninterface'=>'WAN','divertport'=>'989'],
    'strategy'=>['trafficargs'=>'--filter-tcp=443','extraargs'=>''],
    'hostlist'=>['mode'=>'list','telegramips'=>'91.108.0.0/16',
                 'youtubedomains'=>'','userdomains'=>'','excludedomains'=>'','excludeipset'=>''],
    'voice'=>['waninterface'=>'WAN'],
    'strategylab'=>['enablequic'=>'1'],
];
foreach (['telegram','discord','x','sip','custom'] as $name) {
    $state['voice'][$name]=['enabled'=>'0','args'=>''];
    if ($name!=='telegram') $state['hostlist'][$name.'ips']='';
}
$plan=SettingsApply::prepareStrategies(
    $state,['strategy'=>['trafficargs'=>'--filter-tcp=80']],'91.108.0.0/16'
);
$plan['page']='strategies';
file_put_contents($work.'/plan.json',json_encode($plan,JSON_THROW_ON_ERROR));
file_put_contents($work.'/candidate.xml','<opnsense/>');
chmod($work.'/plan.json',0600);
chmod($work.'/candidate.xml',0600);
$stored=Worker::readPlan($id,$root,posix_geteuid());
must(str_contains(Worker::postSaveReceipt(['result'=>'saved']), '"result":"saved"'),
     'post-save receipt serialization missing');
try {
    Worker::postSaveReceipt(['unrepresentable'=>NAN]);
    must(false, 'unrepresentable post-save receipt was accepted as a pre-save error');
} catch (\OPNsense\Zapret\Native\SharedConfigSaveUncertain $expected) {
    // After Config::save the caller MUST return 70, not 69.
}

// Exercise actual process joining, not a simulated successful receipt.
$join = new \ReflectionMethod(Worker::class, 'joinOrdinaryRestoreChild');
foreach ([
    ['usleep(120000); file_put_contents($argv[1], "done"); echo "receipt\n";', 5.0, false, 0],
    ['usleep(120000); file_put_contents($argv[1], "done"); echo "receipt\n";', 0.01, true, 0],
    ['echo str_repeat("x", 50000); usleep(120000); file_put_contents($argv[1], "done");', 5.0, true, 0],
    ['fclose(STDOUT); usleep(120000); file_put_contents($argv[1], "done");', 0.01, true, 0],
    ['file_put_contents($argv[1], "done"); exit(7);', 5.0, false, 7],
] as [$program, $budget, $expectedFailed, $expectedCode]) {
    $marker = $work . '/join-marker';
    @unlink($marker);
    $pipes = [];
    $proc = proc_open([PHP_BINARY, '-r', $program, $marker],
        [0=>['file','/dev/null','r'], 1=>['pipe','w'], 2=>['file','/dev/null','a']], $pipes);
    must(is_resource($proc), 'ordinary child fixture unavailable');
    [$output, $failed, $code] = $join->invokeArgs(null, [$proc, &$pipes, $budget]);
    must(file_get_contents($marker) === 'done',
         'ordinary deadline terminated child before completion');
    must($failed === $expectedFailed && $code === $expectedCode,
         'ordinary joined receipt classification');
    must(strlen($output) <= 16384 && !$pipes, 'ordinary receipt bound or pipe cleanup');
    if (!$failed && $code === 0) {
        must($output === "receipt\n", 'ordinary joined receipt changed');
    }
    unlink($marker);
}

// Reproduce production OPNsense getNodes(): unchanged InterfaceField and
// OptionField arrive as selected-option dictionaries, unlike HTML POST.
$optionModel=$state;
$optionModel['general']['waninterface']=[
    'WAN'=>['value'=>'WAN','selected'=>1],
    'WAN2'=>['value'=>'WAN2','selected'=>0],
];
$optionModel['hostlist']['mode']=[
    'list'=>['value'=>'list','selected'=>1],
    'auto'=>['value'=>'auto','selected'=>0],
];
// Original RUNNING -> Auto handoff must be read-only even on short/foreign replies.
$learningStep = new \ReflectionMethod(Worker::class, 'runRunningLearningStep');
$learningPlan = SettingsApply::prepareStrategies($optionModel,
    ['hostlist'=>['mode'=>'auto']], '91.108.0.0/16');
$learningPlan['page']='strategies';
foreach (['prepare','launch','abort','stale','extra','off','bad-reply','invalid-model','late-drift'] as $fault) {
    $fixture = new class {
        public bool $held=false;
        public function lock(): void { must(!$this->held,'nested learning Config'); $this->held=true; }
        public function unlock(): void { must($this->held,'lost learning Config'); $this->held=false; }
        public function save(): void { must(false,'D16 must not save'); }
    };
    $current=$optionModel;
    $form=$learningPlan;
    if ($fault==='stale') $current['general']['divertport']='880';
    if ($fault==='extra') $form['changed_fields'][]='general.enabled';
    if ($fault==='off') $form['candidate']['general']['enabled']='0';
    $step=in_array($fault, ['prepare','launch','abort'], true) ? $fault : 'prepare';
    $calls=0;
    $modelFactory=static function () use (&$current,$fixture,$fault) {
        must($fixture->held,'learning Model outside FD4');
        return new class($current,$fault) {
            public function __construct(private array $values, private string $fault) {}
            public function getNodes(): array { return $this->values; }
            public function setNodeByReference($name,$value): bool {
                return $name==='hostlist.mode' && $value==='auto';
            }
            public function performValidation($full): array {
                return $this->fault==='invalid-model' ? ['bad'] : [];
            }
        };
    };
    $expect=['prepare'=>'installed','launch'=>'launched','abort'=>'restored'][$step];
    $joinLearning=static function ($mode, $witness) use (
            $fixture,$step,$form,$id,$fault,&$current,&$calls,$expect) {
        ++$calls;
        $configPin=hash('sha256',implode("\0",['strategies',$form['dependencies'],
            \OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($form['candidate']),
            str_repeat('c',64),'hostlist.mode']));
        must($fixture->held && $mode==='running-learning-'.$step.'-locked' &&
            $witness===hash('sha256',$configPin."\0".$form['dependencies']),'learning Config witness');
        if ($fault==='late-drift') $current['general']['divertport']='881';
        return ['result'=>$fault==='bad-reply' ? 'committed' : $expect,'id'=>$id];
    };
    $invokeLearning=static fn()=>$learningStep->invoke(null,'running-learning-'.$step,
        $form,str_repeat('c',64),$id,$fixture,$modelFactory,$joinLearning,true);
    if ($fault===$step) {
        must($invokeLearning()===['result'=>$expect,'id'=>$id],'learning step receipt');
    } else {
        denies($invokeLearning);
    }
    must(!$fixture->held && $calls===(in_array($fault, ['stale','extra','off','invalid-model'],true)?0:1),
        'learning lock lifetime or unexpected child');
}
echo "S14_RUNNING_LEARNING_LOCKED_CONFIG=PASS\n";
$unchangedForm=[
    'general'=>['waninterface'=>'WAN'],
    'hostlist'=>['mode'=>'list','telegramips'=>'91.108.0.0/16'],
    'strategy'=>['trafficargs'=>'--filter-tcp=443'],
];
$noOpPlan=SettingsApply::prepareStrategies(
    $optionModel,$unchangedForm,'91.108.0.0/16'
);
must($noOpPlan['changed_fields']===[],
    'unchanged selected-option form fabricated changed fields');
must($noOpPlan['candidate']===$optionModel,
    'unchanged selected-option form must preserve native model identity');
must(SettingsApply::mergeForCommit($optionModel,$noOpPlan,'strategies')===$optionModel,
    'native no-op Config preflight rejected selected-option input');
$changedForm=$unchangedForm;
$changedForm['strategy']['trafficargs']='--filter-tcp=80';
$changedPlan=SettingsApply::prepareStrategies(
    $optionModel,$changedForm,'91.108.0.0/16'
);
must($changedPlan['changed_fields']===['strategy.trafficargs'],
    'strategy edit must change only one owned scalar leaf');
$merged=SettingsApply::mergeForCommit($optionModel,$changedPlan,'strategies');
must($merged['strategy']['trafficargs']==='--filter-tcp=80' &&
    $merged['general']['waninterface']===$optionModel['general']['waninterface'] &&
    $merged['hostlist']['mode']===$optionModel['hostlist']['mode'],
    'edited Strategy must preserve unchanged selected-option and Voice fields');

// A real WAN/interface dropdown change arrives as a scalar POST but live
// native getNodes() still has the previously selected interface options.
// Reproduce the published stable GUI failure before making any Config write.
$wanEdit=$unchangedForm;
$wanEdit['general']['waninterface']='WAN2';
$wanPlan=SettingsApply::prepareStrategies(
    $optionModel,$wanEdit,'91.108.0.0/16'
);
must($wanPlan['changed_fields']===['general.waninterface'],
    'changed native WAN dropdown not detected as one genuine edit');
$wanMerged=SettingsApply::mergeForCommit($optionModel,$wanPlan,'strategies');
must($wanMerged['general']['waninterface']==='WAN2' &&
     $wanMerged['hostlist']['mode']===$optionModel['hostlist']['mode'] &&
     $wanMerged['strategy']===$optionModel['strategy'],
    'changed native WAN dropdown failed scoped Config preflight');

// An optional InterfaceField with no saved WAN exposes the empty option
// as selected=1. Its first genuine selection must also reach native Config.
$emptyWanModel=$optionModel;
$emptyWanModel['general']['waninterface']=[
    ''=>['value'=>'None','selected'=>1],
    'WAN'=>['value'=>'WAN','selected'=>0],
    'WAN2'=>['value'=>'WAN2','selected'=>0],
];
$firstWanEdit=$unchangedForm;
$firstWanEdit['general']['waninterface']='WAN';
$firstWanPlan=SettingsApply::prepareStrategies(
    $emptyWanModel,$firstWanEdit,'91.108.0.0/16'
);
must($firstWanPlan['changed_fields']===['general.waninterface'],
    'first WAN selection from empty native option not detected');
$firstWanMerged=SettingsApply::mergeForCommit(
    $emptyWanModel,$firstWanPlan,'strategies'
);
must($firstWanMerged['general']['waninterface']==='WAN' &&
     $firstWanMerged['hostlist']['mode']===$emptyWanModel['hostlist']['mode'],
    'first WAN selection from empty native Config refused');

// OptionField mode uses the same native selected-option representation.
$modeEdit=$unchangedForm;
$modeEdit['hostlist']['mode']='auto';
$modePlan=SettingsApply::prepareStrategies(
    $optionModel,$modeEdit,'91.108.0.0/16'
);
must($modePlan['changed_fields']===['hostlist.mode'],
    'changed native list mode not detected as one genuine edit');
$modeMerged=SettingsApply::mergeForCommit($optionModel,$modePlan,'strategies');
must($modeMerged['hostlist']['mode']==='auto' &&
     $modeMerged['general']['waninterface']===$optionModel['general']['waninterface'],
    'changed native list mode lost unchanged WAN selection');

// A forged changed-field map cannot turn an unchanged value into a write.
$fakeWanChange=$wanPlan;
$fakeWanChange['candidate']['general']['waninterface']='WAN';
denies(fn()=>SettingsApply::mergeForCommit(
    $optionModel,$fakeWanChange,'strategies'
));

$savedCandidate=$plan['candidate'];
$savedRow=Worker::saved($plan,$savedCandidate);
must($savedRow['result']==='committed' && $savedRow['enabled']==='1',
     'native committed reboot witness rejected saved model');
$drifted=$savedCandidate;
$drifted['hostlist']['telegramips']='91.108.13.10';
denies(fn()=>Worker::saved($plan,$drifted));

// An uncertain ordinary save is classified, never authorized by digest equality.
foreach ([
    [$plan, $state, 'base-image'],
    [$plan, $savedCandidate, 'candidate-image'],
    [array_merge($noOpPlan, ['page'=>'strategies']), $optionModel, 'base-equals-candidate'],
] as [$coldPlan, $image, $expected]) {
    $cold = Worker::classifyOrdinaryConfigImage($coldPlan, $image);
    must($cold['image'] === $expected, 'ordinary cold Config image mismatch');
    foreach (['commit_authorized', 'restore_authorized', 'save_attested', 'runtime_attested'] as $flag) {
        must($cold[$flag] === false, 'ordinary cold Config granted authority');
    }
}
denies(fn()=>Worker::classifyOrdinaryConfigImage($plan, $drifted));
denies(fn()=>Worker::classifyOrdinaryConfigImage($plan + ['found_intent'=>null], $state));
denies(fn()=>Worker::classifyOrdinaryConfigImage($plan + ['found_batch'=>[]], $state));
denies(fn()=>Worker::classifyOrdinaryConfigImage(
    array_merge($plan, ['dependencies'=>'invalid']), $state
));

// Managed recovery may classify an unchanged P1 preview, but ordinary
// recovery and any changed/partial P1 preview must still refuse it.
$preview = $plan;
$preview['page'] = 'strategies';
$preview['found_intent'] = ['commit_authorized'=>false, 'config_revision'=>$plan['dependencies']];
$preview['found_batch'] = [
    'youtube'=>['before'=>'example.com' . "\n", 'after'=>'example.com' . "\n"],
    'user'=>['before'=>'', 'after'=>''], 'auto'=>['before'=>'', 'after'=>''],
];
must(Worker::classifyManagedConfigImage($preview, $state)['image'] === 'base-image',
     'managed unchanged Found base observation refused');
must(Worker::classifyManagedConfigImage($preview, $savedCandidate)['image'] === 'candidate-image',
     'managed unchanged Found candidate observation refused');
denies(fn()=>Worker::classifyOrdinaryConfigImage($preview, $state));
$changedPreview = $preview;
$changedPreview['found_batch']['user']['after'] = "example.net\n";
denies(fn()=>Worker::classifyManagedConfigImage($changedPreview, $state));
$partialPreview = $preview;
unset($partialPreview['found_intent']);
denies(fn()=>Worker::classifyManagedConfigImage($partialPreview, $state));
$foreignPreview = $preview;
$foreignPreview['found_intent']['config_revision'] = str_repeat('0',64);
denies(fn()=>Worker::classifyManagedConfigImage($foreignPreview, $state));
$projectManaged = new \ReflectionMethod(Worker::class, 'managedModelPlan');
$originalPreview = $preview;
must($projectManaged->invoke(null, $preview) === $plan,
     'managed model-only plan projection differs from sealed ordinary fields');
must($preview === $originalPreview, 'sealed Found preview was mutated');
must($projectManaged->invoke(null, $plan) === $plan, 'ordinary model plan changed');
foreach ([$changedPreview, $partialPreview, $foreignPreview] as $untrustedPreview) {
    denies(fn()=>$projectManaged->invoke(null, $untrustedPreview));
}
echo "S13_MANAGED_MODEL_PLAN_UNCHANGED_FOUND_PREVIEW=PASS\n";

// S13: prepare the existing locked RUNNING Config boundary for a real
// Voice owner, without admitting it to the physical executor yet.
$voiceBase = $state;
$voiceCandidate = $voiceBase;
$voiceCandidate['voice']['telegram']['enabled'] = '1';
$voiceCandidate['voice']['telegram']['args'] = '--filter-udp=3478';
$voiceCandidate['hostlist']['telegramips'] = '192.0.2.42/32';
$voicePlan = [
    'result'=>'prepared', 'page'=>'voice',
    'dependencies'=>\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($voiceBase),
    'candidate'=>$voiceCandidate,
    'changed_fields'=>['voice.telegram.enabled','voice.telegram.args','hostlist.telegramips'],
];
$projectRunning = new \ReflectionMethod(Worker::class, 'runningBoundModelPlan');
must($projectRunning->invoke(null, $voicePlan) === $voicePlan, 'Voice running plan changed');
must($projectRunning->invoke(null, $preview) === $plan, 'Strategies running plan regression');
foreach ([[$voiceBase,'base-image'],[$voiceCandidate,'candidate-image']] as [$image,$kind]) {
    $observed = Worker::classifyRunningBoundConfigImage($voicePlan, $image);
    must($observed['image'] === $kind && $observed['enabled'] === '1', 'Voice RUNNING image mismatch');
    foreach (['commit_authorized','restore_authorized','save_attested','runtime_attested'] as $flag) {
        must($observed[$flag] === false, 'Voice image granted authority');
    }
}
foreach (['general.enabled','general.waninterface','strategy.trafficargs',
          'hostlist.mode','hostlist.youtubedomains','hostlist.userdomains',
          'voice.waninterface','strategylab.enablequic','voice.telegram.enabled',
          'voice.unknown.enabled','hostlist.unknownips'] as $field) {
    $bad = $voicePlan;
    $bad['changed_fields'][] = $field;
    denies(fn()=>$projectRunning->invoke(null, $bad));
}
$bad = $voicePlan;
$bad['candidate']['strategy']['trafficargs'] = '--filter-tcp=81';
denies(fn()=>Worker::classifyRunningBoundConfigImage($bad, $voiceBase));
$bad = $voicePlan;
$bad['candidate']['general']['enabled'] = '0';
denies(fn()=>$projectRunning->invoke(null, $bad));
$bad = $voicePlan;
$bad['candidate']['hostlist']['mode'] = 'auto';
denies(fn()=>$projectRunning->invoke(null, $bad));
$bad = $voicePlan;
$bad['candidate']['hostlist']['mode'] = [
    'all'=>['selected'=>1,'value'=>'All'], 'list'=>['selected'=>1,'value'=>'List']];
denies(fn()=>$projectRunning->invoke(null, $bad));
denies(fn()=>$projectRunning->invoke(null, $voicePlan + ['found_intent'=>null]));
denies(fn()=>$projectRunning->invoke(null, $voicePlan + ['found_batch'=>[]]));
denies(fn()=>$projectRunning->invoke(null, array_replace($voicePlan,['changed_fields'=>[]])));
denies(fn()=>$projectRunning->invoke(null, array_replace($voicePlan,[
    'dependencies'=>\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($voiceCandidate)])));
$foreign = $voiceCandidate;
$foreign['hostlist']['userdomains'] = 'unexpected.example';
denies(fn()=>Worker::classifyRunningBoundConfigImage($voicePlan, $foreign));
// Native OptionField representation must not force a string conversion of
// an untouched mode or change the Config snapshot identity.
$voiceOptionsBase = $voiceBase;
$voiceOptionsBase['hostlist']['mode'] = [
    'all'=>['selected'=>0,'value'=>'All'], 'list'=>['selected'=>1,'value'=>'List']];
$voiceOptions = $voicePlan;
$voiceOptions['dependencies'] = \OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($voiceOptionsBase);
$voiceOptions['candidate']['hostlist']['mode'] = $voiceOptionsBase['hostlist']['mode'];
must(Worker::classifyRunningBoundConfigImage($voiceOptions, $voiceOptionsBase)['image'] === 'base-image',
     'Voice OptionField running plan refused');
$nativePages = new \ReflectionMethod(Worker::class, 'nativeConfigActionPages');
foreach (['running-bound-apply', 'running-bound-recover'] as $action) {
    must($nativePages->invoke(null, $action, false, false) === ['voice', 'strategies'],
         'Voice private RUNNING page routing refused');
}
foreach (['managed-save','managed-save-recover','managed-apply','stopped-bound-apply','stopped-bound-recover','inert-remove-recover','auto-remove-restore-tree','auto-remove-verify-restored','auto-remove-recovery-join','auto-remove-trial-join'] as $action) {
    must($nativePages->invoke(null, $action, false, false) === ['strategies'],
         'Voice acquired unrelated private page route');
}
must($nativePages->invoke(null, 'found-bound-save', true, false) === ['strategies'], 'Voice Found action admitted');
must($nativePages->invoke(null, 'saved-start-locked-execute', false, true) === ['strategies'], 'Voice learning action admitted');
echo "S13_RUNNING_BOUND_VOICE_CONFIG_SCOPE=PASS\n";

// The actual no-save coordinator holds the same lock through both
// joined receipts, refuses changed/disabled/foreign models and never saves.
$removeWorker = new \ReflectionMethod(Worker::class, 'runStoppedRemoveWithoutSave');
$removePlan = ['result'=>'prepared','page'=>'strategies',
    'dependencies'=>\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($state),
    'candidate'=>$state,'changed_fields'=>[]];
foreach (['ok','changed-plan','found-plan','off','drift-before','drift-after-begin',
          'drift-after-confirm','begin-refused','confirm-refused'] as $fault) {
    $fixture = new class {
        public bool $held = false;
        public int $locks = 0;
        public int $saves = 0;
        public function lock(): void { must(!$this->held,'duplicate Config lock'); $this->held=true; ++$this->locks; }
        public function unlock(): void { must($this->held,'unowned unlock'); $this->held=false; }
        public function save(): void { ++$this->saves; throw new \RuntimeException('unexpected Config write'); }
    };
    $candidate = $removePlan;
    if ($fault === 'changed-plan') $candidate['changed_fields'] = ['general.enabled'];
    if ($fault === 'found-plan') $candidate['found_intent'] = null;
    $observations=0;
    $calls=[];
    $current=$state;
    if ($fault==='off') {
        $current['general']['enabled']='0';
        $candidate['candidate']=$current;
        $candidate['dependencies']=\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($current);
    }
    $read = static function () use ($fixture, &$observations, &$current, $fault): array {
        must($fixture->held, 'Remove Config read outside lock');
        ++$observations;
        if ($fault==='drift-before' && $observations===2) $current['strategy']['trafficargs']='foreign';
        return $current;
    };
    $attest = static function ($mode, $base, $digest, $phase) use ($fixture, &$calls, &$current, $fault): bool {
        must($fixture->held && $base===$digest,'Remove FD4 witness outside exact Config');
        $calls[]=$phase;
        if (($phase==='activated' && $fault==='drift-after-begin') ||
            ($phase==='committed' && $fault==='drift-after-confirm')) $current['strategy']['trafficargs']='foreign';
        return !($phase==='activated' && $fault==='begin-refused') &&
               !($phase==='committed' && $fault==='confirm-refused');
    };
    if ($fault==='ok') {
        $result=$removeWorker->invoke(null,$fixture,$candidate,$read,$attest);
        must($result===['result'=>'unchanged','saved'=>false,'applied'=>false,
            'snapshot'=>$candidate['dependencies'],'change_count'=>0],'Remove exact no-save receipt');
        must($calls===['activated','committed'],'Remove duplicate or missing joined receipt');
    } else {
        denies(fn()=>$removeWorker->invoke(null,$fixture,$candidate,$read,$attest));
        $expected=in_array($fault,['drift-after-confirm','confirm-refused'],true)?['activated','committed']:
            (in_array($fault,['drift-after-begin','begin-refused'],true)?['activated']:[]);
        must($calls===$expected,'Remove refusal reached wrong physical checkpoint');
    }
    must(!$fixture->held && $fixture->saves===0 && $fixture->locks<=1,'Remove lock or Config save regression');
}
echo "S13_REMOVE_ORIGINAL_CONFIG_NO_SAVE=PASS\n";

// Remove rollback's exact Config observation and joined receipt.
$removeRecovery = new \ReflectionMethod(Worker::class, 'runInertRemoveRecoveryWithoutSave');
foreach (['ok','changed-plan','found-plan','off','drift-before','drift-after','child-refused'] as $fault) {
    $fixture = new class {
        public bool $held=false;
        public int $locks=0;
        public int $saves=0;
        public function lock(): void { must(!$this->held,'duplicate recovery lock'); $this->held=true; ++$this->locks; }
        public function unlock(): void { must($this->held,'unowned recovery unlock'); $this->held=false; }
        public function save(): void { ++$this->saves; throw new \RuntimeException('unexpected recovery save'); }
    };
    $candidate=$removePlan;
    $current=$state;
    if ($fault==='changed-plan') $candidate['changed_fields']=['general.enabled'];
    if ($fault==='found-plan') $candidate['found_intent']=null;
    if ($fault==='off') {
        $current['general']['enabled']='0';
        $candidate['candidate']=$current;
        $candidate['dependencies']=\OPNsense\Zapret\Api\VoiceSettingsSnapshot::digest($current);
    }
    $reads=0;
    $calls=0;
    $read=static function() use ($fixture,&$current,&$reads,$fault): array {
        must($fixture->held,'Remove recovery read outside lock');
        if (++$reads===2 && $fault==='drift-before') $current['strategy']['trafficargs']='foreign';
        return $current;
    };
    $restore=static function(string $snapshot) use ($fixture,$candidate,&$current,&$calls,$fault): bool {
        must($fixture->held && $snapshot===$candidate['dependencies'],'Remove recovery wrong Config witness');
        ++$calls;
        if ($fault==='drift-after') $current['strategy']['trafficargs']='foreign';
        return $fault!=='child-refused';
    };
    if ($fault==='ok') {
        must($removeRecovery->invoke(null,$fixture,$candidate,$read,$restore)===
            ['result'=>'restored','snapshot'=>$candidate['dependencies']], 'Remove recovery receipt');
    } else {
        denies(fn()=>$removeRecovery->invoke(null,$fixture,$candidate,$read,$restore));
    }
    must($calls===(in_array($fault,['ok','drift-after','child-refused'],true)?1:0),
        'Remove recovery called wrong child count');
    must(!$fixture->held && $fixture->saves===0 && $fixture->locks<=1,'Remove recovery lock/save regression');
}
$childEnv=new \ReflectionMethod(Worker::class,'originalLockedChildEnvironment');
$envKeys=['EXTRA_RESOURCES_SETUP_LOCK_OWNER','EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL','EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'];
$originalEnv=[];
foreach ($envKeys as $key) { $originalEnv[$key]=getenv($key); putenv($key); }
try {
    $clean=['LC_ALL'=>'C','PATH'=>'/usr/bin:/bin:/usr/local/bin'];
    denies(fn()=>$childEnv->invoke(null,'recover-inert-remove-locked'));
    denies(fn()=>$childEnv->invoke(null,'install-auto-remove-restore-locked'));
    denies(fn()=>$childEnv->invoke(null,'verify-auto-remove-restored-locked'));
    denies(fn()=>$childEnv->invoke(null,'resume-auto-remove-joined-locked'));
    denies(fn()=>$childEnv->invoke(null,'transfer-auto-remove-cold-retry-locked'));
    denies(fn()=>$childEnv->invoke(null,'execute-auto-remove-trial-locked'));
    putenv('EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL=1');
    denies(fn()=>$childEnv->invoke(null,'write-stopped-bound-handoff-locked'));
    putenv('EXTRA_RESOURCES_SETUP_LOCK_OWNER=1');
    $trialEnv=$clean+['EXTRA_RESOURCES_SETUP_LOCK_OWNER'=>'1','EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL'=>'1'];
    must($childEnv->invoke(null,'execute-auto-remove-trial-locked')===$trialEnv,'explicit Auto trial flags lost');
    foreach (['write-stopped-bound-handoff-locked','confirm-stopped-bound-config-locked'] as $mode) {
        must($childEnv->invoke(null,$mode)===$trialEnv,'Remove trial flags lost at joined child');
    }
    must($childEnv->invoke(null,'recover-stopped-bound-config-locked')===$clean,'generic recovery inherited Remove flags');
    putenv('EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE=1');
    denies(fn()=>$childEnv->invoke(null,'recover-inert-remove-locked'));
    denies(fn()=>$childEnv->invoke(null,'install-auto-remove-restore-locked'));
    denies(fn()=>$childEnv->invoke(null,'verify-auto-remove-restored-locked'));
    denies(fn()=>$childEnv->invoke(null,'resume-auto-remove-joined-locked'));
    denies(fn()=>$childEnv->invoke(null,'transfer-auto-remove-cold-retry-locked'));
    denies(fn()=>$childEnv->invoke(null,'execute-auto-remove-trial-locked'));
    denies(fn()=>$childEnv->invoke(null,'confirm-stopped-bound-config-locked'));
    putenv('EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL');
    must($childEnv->invoke(null,'recover-inert-remove-locked')===$clean+
        ['EXTRA_RESOURCES_SETUP_LOCK_OWNER'=>'1','EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'=>'1'],
        'Remove rollback flags lost at joined child');
    must($childEnv->invoke(null,'install-auto-remove-restore-locked')===$clean+
        ['EXTRA_RESOURCES_SETUP_LOCK_OWNER'=>'1','EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'=>'1'],
        'Auto Remove tree rollback flags lost at joined child');
    must($childEnv->invoke(null,'verify-auto-remove-restored-locked')===$clean+
        ['EXTRA_RESOURCES_SETUP_LOCK_OWNER'=>'1','EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'=>'1'],
        'Auto Remove restored read-only flags lost at joined child');
    must($childEnv->invoke(null,'resume-auto-remove-joined-locked')===$clean+
        ['EXTRA_RESOURCES_SETUP_LOCK_OWNER'=>'1','EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'=>'1'],
        'Auto Remove joined recovery flags lost');
    must($childEnv->invoke(null,'transfer-auto-remove-cold-retry-locked')===$clean+
        ['EXTRA_RESOURCES_SETUP_LOCK_OWNER'=>'1','EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'=>'1'],
        'Auto Remove retry transfer flags lost');
    denies(fn()=>$childEnv->invoke(null,'execute-auto-remove-trial-locked'));
    must($childEnv->invoke(null,'confirm-stopped-bound-config-locked')===$clean,'ordinary STOPPED inherited restore flags');
} finally {
    foreach ($originalEnv as $key=>$value) putenv($value===false?$key:$key.'='.$value);
}
// Wrong queue/page/shape must refuse before any native Config load.
foreach ([['running-learning-launch',$id,'strategies'],
          ['running-learning-launch',$id,'strategies','--queue-fd=9'],
          ['running-learning-launch',$id,'voice','--queue-fd=3'],
          ['running-learning-prepare',$id,'strategies','--queue-fd=2'],
          ['running-learning-abort',$id,'strategies','--queue-fd=1025'],
          ['running-learning-prepare',$id,'voice'],
          ['running-learning-save',$id,'strategies','--queue-fd=3'],
          ['auto-remove-recovery-join',$id,'strategies'],
          ['auto-remove-recovery-join',$id,'strategies','--queue-fd=4'],
          ['auto-remove-recovery-join',$id,'voice','--queue-fd=3'],
          ['auto-remove-recovery-join',$id,'strategies','--queue-fd=3','foreign'],
          ['auto-remove-trial-join',$id,'strategies'],
          ['auto-remove-trial-join',$id,'strategies','--queue-fd=2'],
          ['auto-remove-trial-join',$id,'strategies','--queue-fd=9'],
          ['auto-remove-trial-join',$id,'strategies','--queue-fd=1025'],
          ['auto-remove-trial-join',$id,'voice','--queue-fd=3'],
          ['auto-remove-trial-join',$id,'strategies','--queue-fd=3','foreign'],
          ['auto-remove-cold-retry',$id,'strategies'],
          ['auto-remove-cold-retry',$id,'strategies','--queue-fd=4'],
          ['auto-remove-cold-retry',$id,'voice','--queue-fd=3'],
          ['auto-remove-cold-retry',$id,'strategies','--queue-fd=3','foreign']] as $args) {
    must(Worker::main(array_merge(['shared_apply_config.php'],$args))===64,
        'Private CLI accepted foreign descriptor/page');
}
// A non-FD3 outer handoff is valid syntax, not native authority.
// On Linux it must still stop at the existing BSD/root/FD9 gate.
if (PHP_OS_FAMILY !== 'BSD') {
    must(Worker::main(['shared_apply_config.php','auto-remove-trial-join',$id,'strategies','--queue-fd=4'])===70,
        'Auto Remove valid alternate outer descriptor rejected as CLI syntax');
}
echo "S13_REMOVE_RECOVERY_CONFIG_JOIN=PASS\n";

// Current-format candidate and live Config require the same sealed digest.
$previousShape = $plan;
unset($previousShape['candidate']['hostlist']['excludeipset']);
denies(fn()=>Worker::saved($previousShape, $savedCandidate));
$missingCurrentField = $savedCandidate;
unset($missingCurrentField['hostlist']['excludeipset']);
denies(fn()=>Worker::saved($plan, $missingCurrentField));
$nonemptyExclude = $savedCandidate;
$nonemptyExclude['hostlist']['excludeipset'] = '2001:db8::/32';
$nonemptyPlan = $plan;
$nonemptyPlan['candidate'] = $nonemptyExclude;
must(Worker::saved($nonemptyPlan, $nonemptyExclude)['result'] === 'committed',
     'current nonempty exclusion requires exact committed digest');
denies(fn()=>Worker::saved($nonemptyPlan, $savedCandidate));
must(!array_key_exists('legacy_empty_excludeipset', $savedRow),
     'previous-schema boot exception leaked into current receipt');

must($stored['dependencies']===$plan['dependencies'],'stored plan lost dependency');
$unrelated=$state;
$unrelated['strategylab']['enablequic']='0';
$prepared=Worker::preflight($stored,$unrelated,'strategies');
must($prepared['result']==='prepared' && $prepared['enabled']==='1' &&
     $prepared['changes']===1,'fresh native Config preflight refused owned field');
$stale=$unrelated;
$stale['hostlist']['telegramips']='91.108.13.10';
denies(fn()=>Worker::preflight($stored,$stale,'strategies'));
denies(fn()=>Worker::readPlan('../evil',$root,posix_geteuid()));
file_put_contents($work.'/plan.json','{broken');
denies(fn()=>Worker::readPlan($id,$root,posix_geteuid()));
file_put_contents($work.'/plan.json',json_encode($plan,JSON_THROW_ON_ERROR));
$foreign=$root.'/foreign';
file_put_contents($foreign,'bad');
unlink($work.'/plan.json');
symlink($foreign,$work.'/plan.json');
denies(fn()=>Worker::readPlan($id,$root,posix_geteuid()));
unlink($work.'/plan.json');
unlink($work.'/candidate.xml');
unlink($foreign);
rmdir($work);
rmdir($root);
echo "PASS: native shared Config plan inode ownership and locked-model preflight\n";
