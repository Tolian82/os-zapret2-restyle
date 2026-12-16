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
    // The verified failure stays an HTTP error, carrying only its canonical event.
    $diagnosticMethod = new \ReflectionMethod(
        \OPNsense\Zapret\Api\ServiceController::class, 'physicalStartFailureDiagnostic');
    foreach ([
        ['D16', 70, 'no-live-pid', 'ENGINE_START_NO_LIVE_PID', 'engine-start-no-live-pid', 'bind (DIVERT4): Address already in use', 'no live engine PID was verified during readiness checks.'],
        ['D16', 1, 'stability-unverified', 'ENGINE_START_STABILITY_UNVERIFIED', 'engine-start-stability-unverified', null, 'engine stability was not verified.'],
        ['D17', 1, 'rule-add-rejected', 'IPFW_ATTACH_FAILED', 'ipfw-attach-failed', 'ipfw: getsockopt(IP_FW_XADD): Invalid argument', 'IPFW rejected the rule.'],
    ] as [$stage, $activation, $cause, $code, $marker, $excerpt, $reason]) {
        $operation = str_repeat('b', 32);
        $ref = 'original-shared-apply-journal:' . $operation . ':' . str_repeat('d', 64);
        $terminal = ['schema'=>1, 'action'=>'start', 'operation_id'=>$operation, 'code'=>$code,
            'stage'=>$stage, 'exit_status'=>70, 'runtime_before'=>'STOPPED', 'runtime_after'=>'STOPPED',
            'active_generation'=>null, 'verification'=>'verified', 'stderr_excerpt'=>$excerpt, 'log_ref'=>$ref];
        $reply = ['result'=>'saved-start-restored-failure', 'id'=>$operation, 'stage'=>$stage,
            'activation_exit_status'=>$activation, 'cause'=>$cause, 'stderr_excerpt'=>$excerpt,
            'log_ref'=>$ref, 'lifecycle_result'=>$terminal];
        $line = 'zapret-api-lifecycle-diagnostic-v1=' . json_encode($reply, JSON_UNESCAPED_SLASHES) . "\n";
        foreach (['start', 'restart'] as $verb) {
            $header = $verb === 'restart' ? "native-common-stopped={$id}\n" : '';
            $wire = $header . $prefix . $verb . ':refused:' . $marker . "\n";
            if ($diagnosticMethod->invoke(null, $verb, $wire . $line) !== ['cause'=>$marker, 'terminal'=>$terminal]) {
                throw new \RuntimeException('S14_PUBLIC_DIAGNOSTIC_LOST');
            }
            \OPNsense\Core\Backend::$raw = $wire . $line;
            try {
                $action->invoke($controller, $verb);
                throw new \RuntimeException('S14_PUBLIC_DIAGNOSTIC_FALSE_SUCCESS');
            } catch (\OPNsense\Base\UserException $exc) {
                $expected = 'Zapret2 ' . ucfirst($verb) . ' failed: ' . $reason .
                    " Configuration preserved; service stopped.\nZapret2 diagnostic: " . json_encode($terminal, JSON_UNESCAPED_SLASHES);
                if ($exc->getMessage() !== $expected) {
                    throw new \RuntimeException('S14_PUBLIC_DIAGNOSTIC_MESSAGE_MISMATCH');
                }
            }
            // Genuine installed OPNsense 26.7 configd appends two extra LF
            // after the shell's own LF. Preserve exactly the same typed
            // refusal and metadata: only terminal transport whitespace differs.
            $nativeConfigd = $wire . $line . "\n\n";
            if ($diagnosticMethod->invoke(null, $verb, $nativeConfigd) !==
                    ['cause'=>$marker, 'terminal'=>$terminal]) {
                throw new \RuntimeException('S14_PHP_CONFIGD_THREE_TRAILING_LF_LOST');
            }
            \OPNsense\Core\Backend::$raw = $nativeConfigd;
            try {
                $action->invoke($controller, $verb);
                throw new \RuntimeException('S14_CONFIGD_LF_FALSE_SUCCESS');
            } catch (\OPNsense\Base\UserException $exc) {
                if ($exc->getMessage() !== $expected) {
                    throw new \RuntimeException('S14_CONFIGD_LF_TYPED_CAUSE_LOST');
                }
            }
            foreach ([$wire . $line . 'SECRET', $wire . $line . "\n",
                $wire . $line . "\n\n\n", $wire . $line . "\r\n",
                $wire . "\n" . $line,
                $wire . str_replace($ref, str_replace($operation, $id, $ref), $line),
                $wire . str_replace('"exit_status":70', '"exit_status":0', $line),
                $wire . str_replace('"schema":1', '"schema":1,"schema":1', $line)] as $bad) {
                if ($diagnosticMethod->invoke(null, $verb, $bad) !== null || $method->invoke(null, $verb, $bad) !== null) {
                    throw new \RuntimeException('S14_PUBLIC_DIAGNOSTIC_FORGERY_ACCEPTED');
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
    // Real original bound Auto Stop emits its qualified continuation BEFORE
    // the old-epoch Stop seal. Restart's typed D16 MUST survive this prefix
    // through the original installed PHP consumer; unknown shapes fail closed.
    $continuation = "native-common-stop-continuation=qualified\nnative-common-stopped={$id}\n";
    $reason = $prefix . "restart:refused:engine-start-no-live-pid\n";
    $op = str_repeat('c', 32);
    $journalRef = 'original-shared-apply-journal:' . $op . ':' . str_repeat('e', 64);
    $terminal = [
        'schema'=>1, 'action'=>'start', 'operation_id'=>$op, 'code'=>'ENGINE_START_NO_LIVE_PID',
        'stage'=>'D16', 'exit_status'=>70, 'runtime_before'=>'STOPPED',
        'runtime_after'=>'STOPPED', 'active_generation'=>null, 'verification'=>'verified',
        'stderr_excerpt'=>null, 'log_ref'=>$journalRef
    ];
    $joined = [
        'result'=>'saved-start-restored-failure', 'id'=>$op, 'stage'=>'D16',
        'activation_exit_status'=>70, 'cause'=>'no-live-pid',
        'stderr_excerpt'=>null, 'log_ref'=>$journalRef, 'lifecycle_result'=>$terminal
    ];
    $diagnosticLine = 'zapret-api-lifecycle-diagnostic-v1=' .
        json_encode($joined, JSON_UNESCAPED_SLASHES) . "\n";
    $extended = $continuation . $reason . $diagnosticLine;
    if ($method->invoke(null, 'restart', $continuation . $reason) !== 'engine-start-no-live-pid' ||
        $diagnosticMethod->invoke(null, 'restart', $extended) !==
            ['cause'=>'engine-start-no-live-pid', 'terminal'=>$terminal]) {
        throw new \RuntimeException('S14_RESTART_NATIVE_CONTINUATION_LOST');
    }
    \OPNsense\Core\Backend::$raw = $extended;
    try {
        $action->invoke($controller, 'restart');
        throw new \RuntimeException('S14_RESTART_NATIVE_CONTINUATION_FALSE_SUCCESS');
    } catch (\OPNsense\Base\UserException $exc) {
        $expected = "Zapret2 Restart failed: no live engine PID was verified during readiness checks. Configuration preserved; service stopped.\n" .
            'Zapret2 diagnostic: ' . json_encode($terminal, JSON_UNESCAPED_SLASHES);
        if ($exc->getMessage() !== $expected) {
            throw new \RuntimeException('S14_RESTART_NATIVE_CONTINUATION_CAUSE_LOST');
        }
    }
    foreach ([
        "native-common-stop-continuation=unqualified\nnative-common-stopped={$id}\n",
        "native-common-stop-continuation=qualified\nnative-common-stop-continuation=qualified\nnative-common-stopped={$id}\n",
        "native-common-stopped={$id}\nnative-common-stop-continuation=qualified\n",
        "native-common-stop-force=killed\nnative-common-stopped={$id}\n",
        "native-common-stop-continuation=qualified\nnative-common-stopped=" . str_repeat('g',32) . "\n",
    ] as $invalidPrefix) {
        if ($method->invoke(null, 'restart', $invalidPrefix . $reason) !== null ||
            $diagnosticMethod->invoke(null, 'restart', $invalidPrefix . $reason . $diagnosticLine) !== null) {
            throw new \RuntimeException('S14_RESTART_CONTINUATION_UNTRUSTED_PREFIX_ACCEPTED');
        }
    }
    foreach ([
        $extended . "SECRET",
        str_replace('"code":"ENGINE_START_NO_LIVE_PID"', '"code":"TERMINAL_RUNNING_CONFIRMED"', $extended),
        str_replace($journalRef, 'original-shared-apply-journal:' . str_repeat('f', 32) . ':' . str_repeat('e', 64), $extended)
    ] as $invalidDiagnostic) {
        if ($diagnosticMethod->invoke(null, 'restart', $invalidDiagnostic) !== null) {
            throw new \RuntimeException('S14_RESTART_CONTINUATION_INVALID_DIAGNOSTIC_ACCEPTED');
        }
    }
    echo "S14_PHP_CONFIGD_THREE_TRAILING_LF=PASS\n";
    echo "S14_PHP_RESTART_TYPED_CONTINUATION=PASS\n";
    echo "S14_PHP_JOINED_DIAGNOSTIC=PASS\n";
    echo "S14_PHP_READINESS_DIAGNOSTIC=PASS\n";
    echo "S11C_PHP_FIXED_PHYSICAL_FAILURE=PASS\n";
}
