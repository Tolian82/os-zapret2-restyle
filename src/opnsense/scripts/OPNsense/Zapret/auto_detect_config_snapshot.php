<?php

/**
 * #1052 P2k8a — native, deliberately read-only Config + shared HOSTLIST
 * snapshot. No standalone parser for config.xml and no Config writer.
 *
 * The one original Config lock remains held while the existing P2k5 native
 * reader obtains its own checked HOSTLIST lock for both the final file and
 * root-owned known-list components. A later file transaction MAY
 * NOT use this returned snapshot as authorization: the file lock has been
 * released and no trusted owner is installed to authorize an auto-owned update.
 *
 * There is no configd action for this CLI, no timer, no FD9 ownership claim,
 * no pending acknowledgement and no runtime or IPFW change.
 */
namespace OPNsense\Zapret\Native;

require_once __DIR__ . '/../../../mvc/app/controllers/OPNsense/Zapret/Api/VoiceSettingsSnapshot.php';
require_once __DIR__ . '/../../../mvc/app/controllers/OPNsense/Zapret/Api/StrategiesHostlistCatalog.php';
require_once __DIR__ . '/shared_apply_lock.php';

use OPNsense\Zapret\Api\VoiceSettingsSnapshot;
use OPNsense\Zapret\Api\StrategiesHostlistCatalog;

final class AutoDetectConfigSnapshot
{
    // Same finite per-manual HOSTLIST bound as the native editor and P1 parser.
    // The legacy 1 MiB exclusion bound is deliberately unchanged.
    private const MAX_MODEL_TEXT = 4 * 1048576;
    private const MAX_EXCLUDE_TEXT = 1048576;
    private const MAX_EDITOR_TOTAL = 4 * 1048576;
    private const MAX_NATIVE_REPLY = 150000;
    private const NATIVE_PYTHON = '/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh';
    private const FINAL_READER = '/usr/local/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_owned_sources.py';
    private const FD_COMMIT = '/usr/local/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_original_lock_handoff.py';

    /** Only the original disposable FreeBSD CI runner may see typed failures. */
    private static function s13CiDiagnostic(): bool
    {
        return PHP_OS_FAMILY === 'BSD' && PHP_SAPI === 'cli' &&
            self::nativeRootAllowed() &&
            getenv('GITHUB_ACTIONS') === 'true' &&
            getenv('ZAPRET2_NATIVE_BUILD_CI') === '1' &&
            getenv('ZAPRET2_STAGE2_REAL_CLEAN_INSTALL') === '1' &&
            // These two test authorization flags are intentionally removed
            // by the real service boundary. Never pass them to Stop.
            in_array(getenv('ZAPRET2_S13_C3_TYPED_DIAGNOSTIC'), ['1', '2'], true);
    }

    /**
     * Extract exactly the MANUAL HOSTLIST owners currently registered by the
     * original native registry.sh: youtube and user. IPSETs are not HOSTLISTs.
     * The historical hostlist.domains field is not a registered destination.
     * Any new registered HOSTLIST requires an explicit update plus drift test.
     */
    public static function manualFromModel(array $model, bool $editorRead = false): array
    {
        $fields = $model['hostlist'] ?? null;
        if (!is_array($fields)) {
            throw new \RuntimeException('Native Hostlist model unavailable');
        }
        $textFields = StrategiesHostlistCatalog::manualModelFields();
        $fieldCap = $editorRead ? self::MAX_EDITOR_TOTAL : self::MAX_MODEL_TEXT;
        $totalCap = $editorRead ? self::MAX_EDITOR_TOTAL : self::MAX_MODEL_TEXT * 3;
        $lists = [];
        $total = 0;
        foreach ($textFields as $field => $name) {
            if (!array_key_exists($field, $fields) || !is_string($fields[$field]) ||
                strlen($fields[$field]) > $fieldCap) {
                throw new \RuntimeException('Required native manual Hostlist missing or oversized');
            }
            $lists[$name] = $fields[$field];
            $total += strlen($fields[$field]);
        }
        if (!array_key_exists('excludedomains', $fields) ||
            !is_string($fields['excludedomains']) ||
            strlen($fields['excludedomains']) > self::MAX_EXCLUDE_TEXT ||
            $total + strlen($fields['excludedomains']) > $totalCap) {
            throw new \RuntimeException('Native global domain exclusion unavailable');
        }
        return ['lists' => $lists, 'global_exclude' => $fields['excludedomains']];
    }

    /**
     * The caller supplies a *real fresh native Model factory* and a read-only
     * P2k8b single-locked final/known-owned file reader. Both are under
     * Config::lock. Missing unbootstrapped ownership never becomes {}.
     */
    public static function capture(object $config, callable $modelFactory,
                                   callable $finalReader, bool $editorRead = false): array
    {
        $config->lock();
        try {
            $model = $modelFactory();
            if (!is_object($model) || !method_exists($model, 'getNodes')) {
                throw new \RuntimeException('Native Config model factory unavailable');
            }
            $nodes = $model->getNodes();
            if (!is_array($nodes)) {
                throw new \RuntimeException('Native Config model invalid');
            }
            $manual = self::manualFromModel($nodes, $editorRead);
            $final = $finalReader();
            if (!is_array($final) || ($final['result'] ?? null) !== 'ok' ||
                !in_array($final['status'] ?? null, ['missing', 'empty', 'populated'], true) ||
                !is_string($final['revision'] ?? null) ||
                preg_match('/^[0-9a-f]{64}$/D', $final['revision']) !== 1 ||
                !is_string($final['content'] ?? null) ||
                strlen($final['content']) > 40960) {
                throw new \RuntimeException('Untrusted native final Auto Hostlist snapshot');
            }
            $content = $final['content'];
            $status = $final['status'];
            $expectedRevision = hash('sha256', $status === 'missing'
                ? "missing\0" : "present\0" . $content);
            if (!hash_equals($expectedRevision, $final['revision']) ||
                ($status === 'missing' && $content !== '') ||
                ($status === 'empty' && $content !== '') ||
                ($status === 'populated' && $content === '')) {
                throw new \RuntimeException('Native final Hostlist revision mismatch');
            }
            $complete = $final['auto_owned_complete'] ?? false;
            $owned = $final['auto_owned_components'] ?? null;
            if (!is_bool($complete) ||
                ($complete && (!is_array($owned) || array_keys($owned) !== StrategiesHostlistCatalog::ownedTargets())) ||
                (!$complete && $owned !== null)) {
                throw new \RuntimeException('Untrusted automatic owned-source snapshot');
            }
            if ($complete) {
                foreach ($owned as $value) {
                    if (!is_string($value) || strlen($value) > 40960 ||
                        preg_match('/(?:^|\n)[!^]/', $value) === 1 ||
                        str_contains($value, "\r")) {
                        throw new \RuntimeException('Unsafe owned-source component');
                    }
                }
            }
            return [
                'schema_version' => 1,
                'status' => 'read_only_unqualified',
                'manual_hostlists' => $manual['lists'],
                'shared_auto' => $content,
                'shared_auto_status' => $status,
                'shared_auto_revision' => $final['revision'],
                'global_exclude' => $manual['global_exclude'],
                'config_snapshot_sha256' => VoiceSettingsSnapshot::digest($nodes),
                // Strictly distinguish a proven sealed empty baseline from
                // uninitialized/missing ownership; neither authorizes writes.
                'auto_owned_components' => $owned,
                'auto_owned_complete' => $complete,
                'commit_authorized' => false,
            ];
        } finally {
            $config->unlock();
        }
    }


    /**
     * TZ6v2 STEP 4 read-only projection of ONE original Config+destination
     * snapshot. Never read a second, unlocked source or grant Apply authority.
     * Per-source SHA covers exact original bytes, including unchanged manual
     * order/flags. Uninitialized owned sources remain explicitly UNKNOWN.
     */
    public static function fiveEditorsFromCapture(array $snapshot): array
    {
        if (($snapshot['schema_version'] ?? null) !== 1 ||
            ($snapshot['status'] ?? null) !== 'read_only_unqualified' ||
            ($snapshot['commit_authorized'] ?? null) !== false ||
            !is_array($snapshot['manual_hostlists'] ?? null) ||
            array_keys($snapshot['manual_hostlists']) !== StrategiesHostlistCatalog::manualTargets() ||
            !is_string($snapshot['config_snapshot_sha256'] ?? null) ||
            preg_match('/^[a-f0-9]{64}$/D', $snapshot['config_snapshot_sha256']) !== 1 ||
            !is_bool($snapshot['auto_owned_complete'] ?? null) ||
            !is_string($snapshot['shared_auto'] ?? null) ||
            !is_string($snapshot['shared_auto_revision'] ?? null) ||
            preg_match('/^[a-f0-9]{64}$/D', $snapshot['shared_auto_revision']) !== 1 ||
            !in_array($snapshot['shared_auto_status'] ?? null,
                ['missing', 'empty', 'populated'], true)) {
            throw new \RuntimeException('Incomplete original five-source snapshot');
        }

        $manualRows = [];
        foreach (StrategiesHostlistCatalog::manualTargets() as $name) {
            $contents = $snapshot['manual_hostlists'][$name];
            if (!is_string($contents) || strlen($contents) > self::MAX_EDITOR_TOTAL) {
                throw new \RuntimeException('Unsafe original manual Hostlist');
            }
            // Native Model already supplies saved text to the GUI textarea.
            // Keep only the byte-exact proof in root's configd reply.
            $manualRows[$name] = [
                'owner' => 'config',
                'status' => $contents === '' ? 'empty' : 'populated',
                'length_bytes' => strlen($contents),
                'revision' => hash('sha256', "present\0" . $contents),
            ];
        }

        $known = $snapshot['auto_owned_components'] ?? null;
        $complete = $snapshot['auto_owned_complete'];
        if (($complete && (!is_array($known) ||
                array_keys($known) !== StrategiesHostlistCatalog::ownedTargets())) ||
            (!$complete && $known !== null)) {
            throw new \RuntimeException('Unqualified original automatic ownership');
        }
        $ownedRows = [];
        foreach (StrategiesHostlistCatalog::ownedTargets() as $name) {
            if (!$complete) {
                $ownedRows[$name] = [
                    'owner' => 'auto-owned',
                    'status' => 'uninitialized',
                    'content' => '',
                    'revision' => null,
                ];
                continue;
            }
            $contents = $known[$name];
            if (!is_string($contents) || strlen($contents) > 40960 ||
                preg_match('/(?:^|\n)[!^]/', $contents) === 1 ||
                str_contains($contents, "\r")) {
                throw new \RuntimeException('Unsafe original automatic Hostlist');
            }
            $ownedRows[$name] = [
                'owner' => 'auto-owned',
                'status' => $contents === '' ? 'empty' : 'populated',
                'content' => $contents,
                'revision' => hash('sha256', "present\0" . $contents),
            ];
        }

        $shared = $snapshot['shared_auto'];
        $sharedStatus = $snapshot['shared_auto_status'];
        $expected = hash('sha256', $sharedStatus === 'missing'
            ? "missing\0" : "present\0" . $shared);
        if (!hash_equals($expected, $snapshot['shared_auto_revision']) ||
            ($sharedStatus === 'missing' && $shared !== '') ||
            ($sharedStatus === 'empty' && $shared !== '') ||
            ($sharedStatus === 'populated' && $shared === '') ||
            strlen($shared) > 40960) {
            throw new \RuntimeException('Unsafe original shared Hostlist');
        }
        // One catalogue determines presentation order; no second read or writer.
        $editors = [];
        foreach (StrategiesHostlistCatalog::sources() as $id => $source) {
            if ($source['owner'] === 'config') {
                $editors[$id] = $manualRows[$source['target']];
            } elseif ($source['owner'] === 'auto-owned') {
                $editors[$id] = $ownedRows[$source['target']];
            } else {
                $editors[$id] = [
                    'owner' => 'shared-auto',
                    'status' => $sharedStatus,
                    'content' => $shared,
                    'revision' => $snapshot['shared_auto_revision'],
                ];
            }
        }
        return [
            'schema_version' => 3,
            'result' => 'ok',
            'kind' => 'tz6v3-five-hostlist-snapshot',
            'config_revision' => $snapshot['config_snapshot_sha256'],
            'editors' => $editors,
            'auto_owned_complete' => $complete,
            // A reader cannot authorize the future combined Config/files
            // transaction after its original locks are released.
            'commit_authorized' => false,
        ];
    }

    /**
     * P2k8e: the original OPNsense Config owner remains locked across the
     * complete synchronous P1 -> P2k2b operation. The native queue lock must
     * already belong to the caller (queue -> Config -> HOSTLIST order).
     *
     * There is deliberately NO public 'commit' CLI: the only current native
     * command remains 'read'. A future qualified worker must call this from
     * its original queue/FD9 owner, not from a detached stale read snapshot.
     * The operation receives original Model values, NOT a second XML parser
     * or permission to call Config::save().
     */
    public static function withLockedOriginalModel(
        object $config, callable $modelFactory, callable $operation,
        bool $learning = false, bool $previewStop = false, string $runningPreview = ''
    ): array {
        if (($previewStop && !$learning) ||
            !in_array($runningPreview, ['', 'locked', 'detached', 'prepared', 'stop-partial', 'stop-exited'], true) ||
            ($runningPreview !== '' && (!$learning || $previewStop))) {
            throw new \RuntimeException('Unqualified original Stop preview');
        }
        $config->lock();
        try {
            $model = $modelFactory();
            if (!is_object($model) || !method_exists($model, 'getNodes')) {
                throw new \RuntimeException('Original Config model unavailable');
            }
            $nodes = $model->getNodes();
            if (!is_array($nodes)) {
                throw new \RuntimeException('Original Config model invalid');
            }
            $manual = self::manualFromModel($nodes);
            $digest = VoiceSettingsSnapshot::digest($nodes);
            // The synchronous child must acquire the shared destination lock
            // *after* native Config; no preliminary final-file lock here.
            $result = $operation([
                'manual_hostlists' => $manual['lists'],
                'global_exclude' => $manual['global_exclude'],
                'config_snapshot_sha256' => $digest,
            ]);
            $preview = $previewStop || $runningPreview !== '';
            $kind = $previewStop ? 'original-learning-stop-preview' :
                (str_starts_with($runningPreview, 'stop-') ? 'original-learning-stop-phase-preview' :
                ($runningPreview === 'prepared' ? 'original-learning-prepared-preview' :
                    ($runningPreview !== '' ? 'original-learning-running-preview' :
                        ($learning ? 'original-learning-minute-completed' : 'destination-and-cursor-committed'))));
            if (!is_array($result) ||
                ($result['kind'] ?? null) !== $kind ||
                ($learning && preg_match('/^[0-9a-f]{32}$/D', $result['generation'] ?? '') !== 1) ||
                ($learning && !$preview && !is_bool($result['processed'] ?? null)) ||
                ($preview && (count($result) !== 4 ||
                    !is_string($result['tree_sha256'] ?? null) ||
                    preg_match('/^[0-9a-f]{64}$/D', $result['tree_sha256']) !== 1)) ||
                ($result['ack_authorized'] ?? null) !== false) {
                throw new \RuntimeException('Unqualified destination checkpoint');
            }
            // No Config::save() in this method. A child that changes the
            // original Model generation cannot claim a valid final decision.
            $after = $modelFactory();
            if (!is_object($after) || !method_exists($after, 'getNodes')) {
                throw new \RuntimeException('Original Config model changed');
            }
            $afterNodes = $after->getNodes();
            if (!is_array($afterNodes) ||
                !hash_equals($digest, VoiceSettingsSnapshot::digest($afterNodes))) {
                throw new \RuntimeException('Original Config changed during transaction');
            }
            return $result;  // always unacknowledged; no source deletion here
        } finally {
            $config->unlock();
        }
    }

    /**
     * #1052 P2k8f: real queue-lock descriptor -> native PHP Config lock
     * -> Python same-open-description destination transaction.
     *
     * No second queue lock, Config parser, daemon or Config writer. The
     * original worker already holds queue/worker.lock before invoking PHP.
     * Only the fixed native CLI uses this; injected file/argv parameters are
     * for portable source tests, NOT a registered configd action.
     */
    public static function commitWithInheritedOriginalLocks(
        object $config, callable $modelFactory, int $queueFd,
        string $queuePath, string $configPath, array $pythonCommand,
        bool $retired = false, bool $learning = false, bool $previewStop = false,
        string $runningPreview = ''
    ): array {
        if (!in_array($runningPreview, ['', 'locked', 'detached', 'prepared', 'stop-partial', 'stop-exited'], true) ||
            ($runningPreview !== '' && (!$learning || $retired || $previewStop)) ||
            ($previewStop && !$learning) || ($retired && $learning) || $queueFd < 3 || $queueFd > 1024 || $queuePath === '' ||
            $configPath === '' || !str_starts_with($queuePath, '/') ||
            !str_starts_with($configPath, '/') ||
            !$pythonCommand || !array_is_list($pythonCommand) ||
            array_filter($pythonCommand, static fn($arg) => !is_string($arg) || $arg === '')) {
            throw new \RuntimeException('Unqualified original queue/Config bridge');
        }
        // The detached preview can never invoke a mutation child without FD9.
        if ($runningPreview !== '' && PHP_OS_FAMILY === 'BSD' &&
            (count($pythonCommand) !== 4 || $pythonCommand[0] !== self::NATIVE_PYTHON ||
                $pythonCommand[1] !== self::FD_COMMIT ||
                $pythonCommand[2] !== (match ($runningPreview) {
                    'detached' => 'observe-running-learning-fds',
                    'prepared' => 'preview-prepared-learning-fds',
                    'stop-partial' => 'preview-stop-partial-learning-fds',
                    'stop-exited' => 'preview-stop-exited-learning-fds',
                    default => 'preview-running-learning-fds',
                }) ||
                preg_match('/^[0-9a-f]{32}$/D', $pythonCommand[3]) !== 1)) {
            throw new \RuntimeException('Unqualified original running preview');
        }
        $s13Diagnostic = $learning && self::s13CiDiagnostic();
        $useLifecycle = ($retired || $learning) && $runningPreview !== 'detached';
        return self::withLockedOriginalModel(
            $config, $modelFactory,
            static function (array $source) use ($config, $queueFd, $queuePath, $configPath, $pythonCommand, $useLifecycle, $s13Diagnostic): array {
                // Both descriptors come from their ORIGINAL owners. The
                // child receives duped open-file descriptions, not newly
                // opened paths or guessed flock ownership.
                $original = new \ReflectionObject($config);
                if (!$original->hasProperty('config_file_handle') ||
                    !$original->hasProperty('config_file')) {
                    throw new \RuntimeException('Original Config handle unavailable');
                }
                $handle = $original->getProperty('config_file_handle')->getValue($config);
                $path = $original->getProperty('config_file')->getValue($config);
                if (!is_resource($handle) || $path !== $configPath ||
                    !is_array($cfgSt = @fstat($handle)) ||
                    !is_array($namedSt = @lstat($configPath)) ||
                    $cfgSt['dev'] !== $namedSt['dev'] ||
                    $cfgSt['ino'] !== $namedSt['ino']) {
                    throw new \RuntimeException('Original Config descriptor replaced');
                }
                $queueStream = @fopen('php://fd/' . $queueFd, 'r+');
                if (!is_resource($queueStream)) {
                    throw new \RuntimeException('Inherited original queue descriptor unavailable');
                }
                try {
                    $queueSt = @fstat($queueStream);
                    $namedQueue = @lstat($queuePath);
                    if (!is_array($queueSt) || !is_array($namedQueue) ||
                        $queueSt['dev'] !== $namedQueue['dev'] ||
                        $queueSt['ino'] !== $namedQueue['ino']) {
                        throw new \RuntimeException('Foreign original queue descriptor');
                    }
                    // On the post-Stop route the same ORIGINAL FD9 must
                    // reach the Config-locked child, not a freshly acquired
                    // lifecycle lock. Normal running-minute descriptors
                    // remain unchanged.
                    $lifecycle = null;
                    if ($useLifecycle) {
                        SharedApplyLifecycleLock::assertHeld();
                        $lifecycle = @fopen('php://fd/9', 'r+b');
                        if (!is_resource($lifecycle)) {
                            throw new \RuntimeException('Original retired lifecycle FD9 unavailable');
                        }
                    }
                    $descriptors = [0 => ['pipe', 'r'], 1 => ['pipe', 'w'],
                                    2 => ['file', '/dev/null', 'a'],
                                    3 => $queueStream, 4 => $handle];
                    if ($useLifecycle) {
                        $descriptors[9] = $lifecycle;
                    }
                    $childEnvironment = ['LC_ALL' => 'C'];
                    if ($s13Diagnostic) {
                        // Keep the ordinary child environment exactly as
                        // before; only the authenticated CI invocation
                        // receives the bounded diagnostic switch.
                        $childEnvironment += [
                            'GITHUB_ACTIONS' => 'true',
                            'ZAPRET2_NATIVE_BUILD_CI' => '1',
                            'ZAPRET2_STAGE2_REAL_CLEAN_INSTALL' => '1',
                            'ZAPRET2_S13_C3_TYPED_DIAGNOSTIC' =>
                                (string)getenv('ZAPRET2_S13_C3_TYPED_DIAGNOSTIC'),
                        ];
                    }
                    $pipes = [];
                    $process = @proc_open(
                        $pythonCommand, $descriptors,
                        $pipes, null, $childEnvironment
                    );
                    if (!is_resource($process)) {
                        if (is_resource($lifecycle)) {
                            fclose($lifecycle);
                        }
                        throw new \RuntimeException('Original locked Python child unavailable');
                    }
                    try {
                        $input = json_encode($source, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES);
                        if (strlen($input) > 3 * 1048576) {
                            throw new \RuntimeException('Original Model transport oversized');
                        }
                        $view = $input;
                        while ($view !== '') {
                            $n = fwrite($pipes[0], $view);
                            if ($n === false || $n === 0) {
                                throw new \RuntimeException('Original Model transport interrupted');
                            }
                            $view = substr($view, $n);
                        }
                        fclose($pipes[0]);
                        unset($pipes[0]);

                        // A bounded native child: no abandoned PHP Config
                        // lock or unbounded 60-second worker overlap.
                        stream_set_blocking($pipes[1], false);
                        $reply = '';
                        $deadline = microtime(true) + 120;
                        while (!feof($pipes[1])) {
                            if (microtime(true) >= $deadline || strlen($reply) > 16384) {
                                throw new \RuntimeException('Original locked child timed out');
                            }
                            $read = [$pipes[1]];
                            $write = [];
                            $except = [];
                            $ready = @stream_select($read, $write, $except, 1);
                            if ($ready === false) {
                                throw new \RuntimeException('Original locked child I/O failure');
                            }
                            if ($ready > 0) {
                                $part = fread($pipes[1], 16385 - strlen($reply));
                                if ($part === false) {
                                    throw new \RuntimeException('Original locked child read failure');
                                }
                                $reply .= $part;
                            }
                        }
                        fclose($pipes[1]);
                        unset($pipes[1]);
                        $exit = proc_close($process);
                        $process = null;
                        if ($exit !== 0 || $reply === '' || strlen($reply) > 16384) {
                            if ($s13Diagnostic && $exit !== 0) {
                                // NEVER forward untrusted stdout, traceback,
                                // domains or Config. Only this exact grammar.
                                $tag = 'unknown:unknown:0:unclassified';
                                if (preg_match(
                                    '/^S13C3PY:(v2|cursor|original|queue|receipt|destination|runtime|value|os|type|key|unknown):(v2|cursor|bridge|queue|receipt|destination|owner|history|fd|unknown):[0-9]{1,5}:[a-z_]{3,85}\n$/D',
                                    $reply
                                ) === 1) {
                                    $tag = substr($reply, strlen('S13C3PY:'));
                                    $tag = rtrim($tag, "\n");
                                }
                                fwrite(STDOUT, "S13C3PHPFAIL:" . $tag . "\n");
                            }
                            throw new \RuntimeException('Original locked child refused');
                        }
                        $value = json_decode($reply, true, 8, JSON_THROW_ON_ERROR);
                        if (!is_array($value)) {
                            throw new \RuntimeException('Unqualified original child result');
                        }
                        return $value;  // validated by withLockedOriginalModel()
                    } finally {
                        foreach ($pipes as $pipe) {
                            if (is_resource($pipe)) {
                                fclose($pipe);
                            }
                        }
                        if (is_resource($process)) {
                            proc_terminate($process);
                            proc_close($process);
                        }
                        if (is_resource($lifecycle)) {
                            fclose($lifecycle);
                        }
                    }
                } finally {
                    fclose($queueStream);
                }
            }, $learning, $previewStop, $runningPreview
        );
    }

    /** Original Config remains held during one shared final/owned file lock. */
    public static function nativeFinalRead(): array
    {
        $pipes = [];
        $process = @proc_open(
            [self::NATIVE_PYTHON, self::FINAL_READER, 'read'],
            [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']],
            $pipes, null, ['LC_ALL' => 'C']
        );
        if (!is_resource($process)) {
            throw new \RuntimeException('Native root Hostlist/ownership reader unavailable');
        }
        try {
            fclose($pipes[0]);
            $text = stream_get_contents($pipes[1], self::MAX_NATIVE_REPLY + 1);
            fclose($pipes[1]);
            // Never surface child diagnostics or domains in an error message.
            stream_get_contents($pipes[2], 1024);
            fclose($pipes[2]);
            $exit = proc_close($process);
            $process = null;
            if ($exit !== 0 || !is_string($text) || strlen($text) > self::MAX_NATIVE_REPLY) {
                throw new \RuntimeException('Native root Hostlist/ownership read failed');
            }
            $result = json_decode($text, true, 8, JSON_THROW_ON_ERROR);
            if (!is_array($result)) {
                throw new \RuntimeException('Native Hostlist response invalid');
            }
            return $result;
        } finally {
            foreach ($pipes as $pipe) {
                if (is_resource($pipe)) {
                    fclose($pipe);
                }
            }
            if (is_resource($process)) {
                proc_terminate($process);
                proc_close($process);
            }
        }
    }

    /**
     * Original OPNsense PHP CLI can omit the optional POSIX extension.
     * A non-root CLI must never read Config or inherit FD authorization.
     * Query the kernel's effective UID through native /usr/bin/id -u only
     * when posix_geteuid() is not available. No shell, PATH or environment
     * identity tokens; reject errors, extra output and unsafe executable.
     */
    /**
     * Seed only the FIRST original known-list automatic ownership under the
     * SAME real FD9 and original Config lock. Never alter manual Hostlists,
     * config.xml or re-import the obsolete legacy auto-hosts file.
     */
    /** Map the exact existing native bootstrap receipt to the Apply wire status. */
    public static function parseNativeBootstrapReceipt(string $reply): string
    {
        return match ($reply) {
            "auto-owned-bootstrap=created\n" => 'created',
            "auto-owned-bootstrap=existing\n" => 'existing',
            default => throw new \RuntimeException('Unqualified original automatic baseline'),
        };
    }

    public static function bootstrapKnownInitial(
        object $config, callable $modelFactory, string $expectedDigest
    ): string {
        if (preg_match('/^[0-9a-f]{64}$/D', $expectedDigest) !== 1) {
            throw new \RuntimeException('Invalid original initial Config digest');
        }
        SharedApplyLifecycleLock::assertHeld();
        $config->lock();
        try {
            $model = $modelFactory();
            if (!is_object($model) || !method_exists($model, 'getNodes') ||
                !is_array($nodes = $model->getNodes()) ||
                !hash_equals($expectedDigest, VoiceSettingsSnapshot::digest($nodes))) {
                throw new \RuntimeException('Original initial Config changed');
            }
            $fd9 = @fopen('php://fd/9', 'r+b');
            if (!is_resource($fd9)) {
                throw new \RuntimeException('Original native FD9 unavailable');
            }
            $pipes = [];
            $process = null;
            try {
                $process = @proc_open(
                    [self::NATIVE_PYTHON, self::FINAL_READER,
                     'bootstrap', $expectedDigest],
                    [0 => ['file', '/dev/null', 'r'],
                     1 => ['pipe', 'w'],
                     2 => ['file', '/dev/null', 'w'],
                     9 => $fd9],
                    $pipes, null, ['LC_ALL' => 'C']
                );
                if (!is_resource($process)) {
                    throw new \RuntimeException('Native owned initialization unavailable');
                }
                stream_set_blocking($pipes[1], false);
                $reply = '';
                $deadline = microtime(true) + 25;
                while (!feof($pipes[1])) {
                    if (microtime(true) >= $deadline || strlen($reply) > 128) {
                        throw new \RuntimeException('Initial native ownership timeout');
                    }
                    $read = [$pipes[1]];
                    $write = [];
                    $except = [];
                    $ready = @stream_select($read, $write, $except, 1);
                    if ($ready === false) {
                        throw new \RuntimeException('Initial native ownership read failed');
                    }
                    if ($ready > 0) {
                        $chunk = fread($pipes[1], 129 - strlen($reply));
                        if ($chunk === false) {
                            throw new \RuntimeException('Initial native ownership child error');
                        }
                        $reply .= $chunk;
                    }
                }
                fclose($pipes[1]);
                unset($pipes[1]);
                $exit = proc_close($process);
                $process = null;
                if ($exit !== 0) {
                    throw new \RuntimeException('Original automatic baseline refused');
                }
                $state = self::parseNativeBootstrapReceipt($reply);
            } finally {
                foreach ($pipes as $pipe) {
                    if (is_resource($pipe)) {
                        fclose($pipe);
                    }
                }
                if (is_resource($process)) {
                    proc_terminate($process);
                    proc_close($process);
                }
                fclose($fd9);
            }
            $after = $modelFactory();
            if (!is_object($after) || !method_exists($after, 'getNodes') ||
                !is_array($afterNodes = $after->getNodes()) ||
                !hash_equals($expectedDigest, VoiceSettingsSnapshot::digest($afterNodes))) {
                throw new \RuntimeException('Original Config changed after empty baseline');
            }
            return $state;
        } finally {
            $config->unlock();
        }
    }

    public static function nativeRootAllowed(): bool
    {
        if (PHP_OS_FAMILY !== 'BSD' || PHP_SAPI !== 'cli') {
            return false;
        }
        if (function_exists('posix_geteuid')) {
            return posix_geteuid() === 0;
        }
        $idPath = '/usr/bin/id';
        $info = @lstat($idPath);
        if (!is_array($info) || $info['uid'] !== 0 ||
            ($info['mode'] & 0o022) !== 0 || !is_executable($idPath)) {
            return false;
        }
        $pipes = [];
        $process = @proc_open(
            [$idPath, '-u'],
            [0 => ['file', '/dev/null', 'r'],
             1 => ['pipe', 'w'],
             2 => ['file', '/dev/null', 'w']],
            $pipes, null, ['LC_ALL' => 'C']
        );
        if (!is_resource($process)) {
            return false;
        }
        try {
            $response = stream_get_contents($pipes[1], 8);
            fclose($pipes[1]);
            unset($pipes[1]);
            $exit = proc_close($process);
            $process = null;
            return $exit === 0 && $response === "0\n";
        } catch (\Throwable $error) {
            return false;
        } finally {
            foreach ($pipes as $pipe) {
                if (is_resource($pipe)) {
                    fclose($pipe);
                }
            }
            if (is_resource($process)) {
                proc_terminate($process);
                proc_close($process);
            }
        }
    }

    public static function main(array $argv): int
    {
        $pendingAuto = count($argv) === 5 &&
            $argv[1] === 'commit-pending-auto-learning-with-fds' &&
            preg_match('/^[0-9a-f]{64}$/D', $argv[4]) === 1;
        if (!self::nativeRootAllowed() ||
            (!$pendingAuto && count($argv) !== 2 && count($argv) !== 3 && count($argv) !== 4)) {
            fwrite(STDERR, "ERROR: root native original Config required\n");
            return 64;
        }
        try {
            require_once('script/load_phalcon.php');
            $config = \OPNsense\Core\Config::getInstance();
            if (count($argv) === 2 && $argv[1] === 'read-editors') {
                $result = self::fiveEditorsFromCapture(self::capture(
                    $config, static fn() => new \OPNsense\Zapret\Zapret(),
                    static fn() => self::nativeFinalRead(), true
                ));
            } elseif (count($argv) === 2 && $argv[1] === 'read') {
                $result = self::capture(
                    $config, static fn() => new \OPNsense\Zapret\Zapret(),
                    static fn() => self::nativeFinalRead()
                );
            } elseif (count($argv) === 3 && $argv[1] === 'bootstrap-known' &&
                      preg_match('/^[0-9a-f]{64}$/D', $argv[2]) === 1) {
                $state = self::bootstrapKnownInitial(
                    $config, static fn() => new \OPNsense\Zapret\Zapret(), $argv[2]
                );
                $result = ['result' => $state];
            } elseif (($pendingAuto || count($argv) === 4) &&
                      in_array($argv[1], [
                          'commit-with-fds', 'commit-retired-with-fds',
                          'commit-learning-with-fds', 'commit-stopped-learning-with-fds',
                          'preview-stopped-learning-with-fds',
                          'preview-stop-partial-learning-with-fds', 'preview-stop-exited-learning-with-fds',
                          'preview-running-learning-with-fds', 'observe-running-learning-with-fds',
                          'preview-prepared-learning-with-fds',
                          'commit-pending-auto-learning-with-fds',
                      ], true) &&
                      ($pendingAuto || $argv[1] !== 'commit-pending-auto-learning-with-fds') &&
                      preg_match('/^[0-9]{1,4}$/D', $argv[2]) === 1 &&
                      preg_match(in_array($argv[1], [
                          'commit-learning-with-fds', 'commit-stopped-learning-with-fds',
                          'preview-stopped-learning-with-fds',
                          'preview-stop-partial-learning-with-fds', 'preview-stop-exited-learning-with-fds',
                          'preview-running-learning-with-fds', 'observe-running-learning-with-fds',
                          'preview-prepared-learning-with-fds',
                          'commit-pending-auto-learning-with-fds',
                      ], true) ? '/^[0-9a-f]{32}$/D' :
                        '/^[0-9a-f]{32}-[0-9a-f]{32}\.txt$/D', $argv[3]) === 1) {
                // No direct worker, no independent Config/XML writer. A
                // native parent must already hold the P2a worker.lock.
                $result = self::commitWithInheritedOriginalLocks(
                    $config, static fn() => new \OPNsense\Zapret\Zapret(),
                    (int)$argv[2], '/var/db/zapret2-auto-detect/worker.lock',
                    '/conf/config.xml',
                    array_merge([self::NATIVE_PYTHON, self::FD_COMMIT,
                     match ($argv[1]) {
                         'commit-pending-auto-learning-with-fds' => 'commit-pending-auto-learning-fds',
                         'preview-stopped-learning-with-fds' => 'preview-stopped-learning-fds',
                         'preview-stop-partial-learning-with-fds' => 'preview-stop-partial-learning-fds',
                         'preview-stop-exited-learning-with-fds' => 'preview-stop-exited-learning-fds',
                         'preview-running-learning-with-fds' => 'preview-running-learning-fds',
                         'observe-running-learning-with-fds' => 'observe-running-learning-fds',
                         'preview-prepared-learning-with-fds' => 'preview-prepared-learning-fds',
                         'commit-stopped-learning-with-fds' => 'commit-stopped-learning-fds',
                         'commit-learning-with-fds' => 'commit-learning-fds',
                         'commit-retired-with-fds' => 'commit-retired-fds',
                         'commit-with-fds' => 'commit-fds',
                     },
                     $argv[3]], $pendingAuto ? [$argv[4]] : []),
                    $argv[1] === 'commit-retired-with-fds',
                    in_array($argv[1], [
                        'commit-learning-with-fds', 'commit-stopped-learning-with-fds',
                        'preview-stopped-learning-with-fds',
                        'preview-stop-partial-learning-with-fds', 'preview-stop-exited-learning-with-fds',
                          'preview-running-learning-with-fds', 'observe-running-learning-with-fds',
                        'preview-prepared-learning-with-fds',
                        'commit-pending-auto-learning-with-fds',
                    ], true),
                    $argv[1] === 'preview-stopped-learning-with-fds',
                    match ($argv[1]) {
                        'preview-running-learning-with-fds' => 'locked',
                        'observe-running-learning-with-fds' => 'detached',
                        'preview-prepared-learning-with-fds' => 'prepared',
                         'preview-stop-partial-learning-with-fds' => 'stop-partial',
                         'preview-stop-exited-learning-with-fds' => 'stop-exited',
                        default => '',
                    }
                );
            } else {
                return 64;
            }
            echo json_encode($result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
            return 0;
        } catch (\Throwable $error) {
            // No domains, FD details, original Config or Python stderr.
            fwrite(STDERR, "ERROR: original native Config/Hostlist operation unavailable\n");
            return 69;
        }
    }
}

if (PHP_SAPI === 'cli' &&
    realpath((string)($argv[0] ?? '')) === __FILE__) {
    exit(AutoDetectConfigSnapshot::main($argv));
}
