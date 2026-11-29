<?php
/* S11-C: execute the original private PHP fixed-refusal parser, no configd. */
namespace OPNsense\Base {
    class ApiMutableServiceControllerBase {}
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
    echo "S11C_PHP_FIXED_PHYSICAL_FAILURE=PASS\n";
}
