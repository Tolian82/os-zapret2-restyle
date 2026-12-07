<?php
/* S11-C: execute the original private PHP fixed-refusal parser, no configd. */
namespace OPNsense\Base {
    class ApiMutableServiceControllerBase { public $request; }
    class UserException extends \Exception {
        public function __construct($message, $title) { parent::__construct($message); }
    }
}
namespace OPNsense\Core {
    class Backend {
        public static $raw;
        public function configdRun($action, $flag, $timeout) { return self::$raw; }
    }
}
namespace {
    require __DIR__ . '/../src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/ServiceController.php';
    $method = new \ReflectionMethod(
        \OPNsense\Zapret\Api\ServiceController::class, 'physicalStartFailureCause');
    $prefix = 'zapret-api-lifecycle-v1:';
    $id = str_repeat('a', 32);
    $causes = ['engine-start-no-live-pid', 'engine-start-stability-unverified',
               'ipfw-attach-failed'];
    foreach ($causes as $cause) {
        foreach (['start', 'restart'] as $verb) {
            $header = $verb === 'restart' ? "native-common-stopped={$id}\n" : '';
            $raw = $header . $prefix . $verb . ':refused:' . $cause . "\n";
            if ($method->invoke(null, $verb, $raw) !== $cause) {
                throw new \RuntimeException('S11C_PHP_QUALIFIED_FAILURE_REJECTED');
            }
        }
    }
    $bad = [
        ['start', $prefix . "start:refused:engine-start-no-live-pid\nsecret"],
        ['start', "native-common-stopped={$id}\n" . $prefix . "start:refused:ipfw-attach-failed\n"],
        ['restart', $prefix . "restart:refused:ipfw-attach-failed\n"],
        ['restart', 'native-common-stopped=' . str_repeat('g', 32) . "\n" .
                    $prefix . "restart:refused:engine-start-no-live-pid\n"],
        ['restart', "native-common-stopped={$id}\n" . $prefix .
                    "start:refused:engine-start-no-live-pid\n"],
        ['start', $prefix . "start:refused:engine-start-no-live-pid:SECRET\n"],
        ['stop', $prefix . "stop:refused:engine-start-no-live-pid\n"],
        ['start', str_repeat('x', 257)],
    ];
    foreach ($bad as [$verb, $raw]) {
        if ($method->invoke(null, $verb, $raw) !== null) {
            throw new \RuntimeException('S11C_PHP_UNTRUSTED_FAILURE_ACCEPTED');
        }
    }
    // Execute the same original PHP producer of HTTP errorMessage. A missing
    // live PID is not proof of process exit; unknown/raw replies stay uncertain.
    $controller = new \OPNsense\Zapret\Api\ServiceController();
    $controller->request = new class { public function isPost() { return true; } };
    $action = new \ReflectionMethod($controller, 'verifiedLifecycleAction');
    foreach (['start', 'restart'] as $verb) {
        $header = $verb === 'restart' ? "native-common-stopped={$id}\n" : '';
        $raw = $header . $prefix . $verb . ":refused:engine-start-no-live-pid\n";
        $label = 'Zapret2 ' . ucfirst($verb);
        foreach ([[$raw, $label . ' failed: no live engine PID was verified during readiness checks. ' .
                   'Configuration preserved; service stopped.'],
                  [$raw . 'SECRET', $label . ' was not confirmed. Check the service status and log.']]
                 as [$reply, $expected]) {
            \OPNsense\Core\Backend::$raw = $reply;
            try {
                $action->invoke($controller, $verb);
                throw new \RuntimeException('S14_PHP_FAILURE_ACCEPTED');
            } catch (\OPNsense\Base\UserException $exc) {
                if ($exc->getMessage() !== $expected) {
                    throw new \RuntimeException('S14_PHP_READINESS_DIAGNOSTIC_MISMATCH');
                }
            }
        }
    }
    // Real joined PHP projection: diagnostic fields originate in the
    // validated native event; old receipts stay byte-compatible.
    require __DIR__ . '/../src/opnsense/scripts/OPNsense/Zapret/shared_apply_config.php';
    $worker = \OPNsense\Zapret\Native\SharedApplyConfigWorker::class;
    $projection = new \ReflectionMethod($worker, 'savedStartLifecycleResult');
    $joined = new \ReflectionMethod($worker, 'savedStartJoinedFailure');
    foreach ([
        ['D16', 70, 'no-live-pid', 'ENGINE_START_NO_LIVE_PID', 'bind (DIVERT4): Address already in use'],
        ['D16', 1, 'stability-unverified', 'ENGINE_START_STABILITY_UNVERIFIED', null],
        ['D17', 1, 'rule-add-rejected', 'IPFW_ATTACH_FAILED', 'ipfw: getsockopt(IP_FW_XADD): Invalid argument'],
    ] as [$stage, $activation, $cause, $code, $excerpt]) {
        $ref = 'original-shared-apply-journal:' . $id . ':' . str_repeat('b', 64);
        $reply = ['result'=>'saved-start-restored-failure', 'id'=>$id, 'stage'=>$stage,
            'activation_exit_status'=>$activation, 'cause'=>$cause,
            'stderr_excerpt'=>$excerpt, 'log_ref'=>$ref];
        $canonical = json_encode($reply, JSON_UNESCAPED_SLASHES) . "\n";
        $result = $projection->invoke(null, $reply, $id, 70);
        if (!$joined->invoke(null, $canonical, $id) ||
            $result['code'] !== $code || $result['runtime_after'] !== 'STOPPED' ||
            $result['stderr_excerpt'] !== $excerpt || $result['log_ref'] !== $ref) {
            throw new \RuntimeException('S14_PHP_JOINED_DIAGNOSTIC_LOST');
        }
        foreach ([
            array_replace($reply, ['log_ref'=>null]),
            array_replace($reply, ['log_ref'=>'original-shared-apply-journal:' . str_repeat('c', 32) . ':' . str_repeat('b', 64)]),
            array_replace($reply, ['stderr_excerpt'=>'secret.example']),
            array_replace($reply, ['stderr_excerpt'=>$stage === 'D16' ? 'ipfw: getsockopt(IP_FW_XADD): Invalid argument' : 'out of memory']),
            array_replace($reply, ['extra'=>0]),
        ] as $bad) {
            if ($joined->invoke(null, json_encode($bad, JSON_UNESCAPED_SLASHES) . "\n", $id)) {
                throw new \RuntimeException('S14_PHP_JOINED_FORGERY_ACCEPTED');
            }
        }
        foreach ([$canonical . "secret", rtrim($canonical), $canonical . "\n"] as $bad) {
            if ($joined->invoke(null, $bad, $id)) {
                throw new \RuntimeException('S14_PHP_JOINED_NONCANONICAL_ACCEPTED');
            }
        }
    }
    echo "S14_PHP_JOINED_DIAGNOSTIC=PASS\n";
    echo "S14_PHP_READINESS_DIAGNOSTIC=PASS\n";
    echo "S11C_PHP_FIXED_PHYSICAL_FAILURE=PASS\n";
}
