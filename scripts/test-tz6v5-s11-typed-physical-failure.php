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
    echo "S14_PHP_READINESS_DIAGNOSTIC=PASS\n";
    echo "S11C_PHP_FIXED_PHYSICAL_FAILURE=PASS\n";
}
