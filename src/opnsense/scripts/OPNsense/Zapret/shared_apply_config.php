<?php

/**
 * The single shared Strategies/Voice native Config commit command.
 *
 * A service shell process must already own the original FD9. The staged
 * plan and detached XML are produced by shared_apply_request.php and
 * the complete release by shared-apply-build before this point.
 *
 * preflight => freshly locked native model, no save (before runtime switch)
 * save      => the existing SharedConfigCommit::persist, NOT a second writer
 *
 * This command does not control IPFW, start engines or edit the journal.
 * A failed save after an attempted Config::save is categorically UNCERTAIN.
 */
namespace OPNsense\Zapret\Native;

require_once __DIR__ . '/apply_settings.php';
require_once __DIR__ . '/shared_apply_lock.php';

use OPNsense\Zapret\Api\SettingsApply;
use OPNsense\Zapret\Api\VoiceSettingsSnapshot;
use OPNsense\Zapret\Api\VoiceSettingsPayload;
use OPNsense\Zapret\Api\VoiceModelValues;

final class SharedApplyConfigWorker
{
    public const ROOT = '/var/db/zapret2/shared-work';
    private const MAX_PLAN = 4 * 1024 * 1024;
    private const LEARNING_STEPS = [
        'running-learning-prepare' => 'running-learning-prepare-locked',
        'running-learning-launch' => 'running-learning-launch-locked',
        'running-learning-abort' => 'running-learning-abort-locked',
    ];

    private static function secureFile(string $path, bool $directory, int $owner): void
    {
        $s = @lstat($path);
        if ($s === false ||
            (($s['mode'] & 0170000) !== ($directory ? 0040000 : 0100000)) ||
            $s['uid'] !== $owner || ($s['mode'] & 0077) !== 0 ||
            (!$directory && ($s['nlink'] !== 1 || $s['size'] > self::MAX_PLAN))) {
            throw new \RuntimeException('Unsafe native common Apply evidence');
        }
    }

    public static function readPlan(
        string $id, string $root = self::ROOT, ?int $owner = null, ?string &$sha256 = null
    ): array {
        if (!preg_match('/^[a-f0-9]{32}$/D', $id)) {
            throw new \InvalidArgumentException('Invalid common Apply ID');
        }
        $owner = $owner ?? SharedApplyLifecycleLock::effectiveUid();
        self::secureFile($root, true, $owner);
        $dir = rtrim($root, '/') . '/' . $id;
        self::secureFile($dir, true, $owner);
        $file = $dir . '/plan.json';
        self::secureFile($file, false, $owner);
        $fp = @fopen($file, 'rb');
        if ($fp === false) {
            throw new \RuntimeException('Unable to open shared Apply plan');
        }
        try {
            $handle = fstat($fp);
            $named = @lstat($file);
            if ($named === false || $handle['ino'] !== $named['ino'] ||
                $handle['dev'] !== $named['dev']) {
                throw new \RuntimeException('Shared Apply plan changed inode');
            }
            $json = stream_get_contents($fp, self::MAX_PLAN + 1);
            if (!is_string($json) || strlen($json) > self::MAX_PLAN) {
                throw new \RuntimeException('Unsafe shared Apply plan size');
            }
        } finally {
            fclose($fp);
        }
        try {
            $plan = json_decode($json, true, 32, JSON_THROW_ON_ERROR);
        } catch (\JsonException $error) {
            throw new \RuntimeException('Corrupt stored native shared plan', 0, $error);
        }
        if (!is_array($plan) || ($plan['result'] ?? null) !== 'prepared' ||
            !isset($plan['candidate'], $plan['changed_fields'], $plan['dependencies']) ||
            !is_array($plan['candidate']) || !is_array($plan['changed_fields']) ||
            !in_array($plan['page'] ?? null, ['voice','strategies'], true)) {
            throw new \RuntimeException('Malformed stored native shared candidate');
        }
        // The Config and full release must have been staged together; a
        // symlinked/missing XML is not authority to persist its plan.
        self::secureFile($dir . '/candidate.xml', false, $owner);
        $sha256 = hash('sha256', $json);
        return $plan;
    }

    public static function preflight(
        array $plan, array $current, string $page, ?object $model = null
    ): array {
        $target = SettingsApply::mergeForCommit($current, $plan, $page);
        if ($model !== null && count($plan['changed_fields']) > 0) {
            // Full getNodes() contains selection-option arrays not suitable
            // for native setNodes(). Validate only form-owned scalar leaves,
            // using exactly the same write method as Config persist.
            SharedConfigCommit::validateOwnedModelFields(
                $model, $target, $plan['changed_fields']
            );
        }
        $mode = (string)($target['general']['enabled'] ?? '0');
        if (!in_array($mode, ['0', '1'], true)) {
            throw new \InvalidArgumentException('Invalid shared candidate runtime mode');
        }
        return [
            'result' => 'prepared',
            'snapshot' => VoiceSettingsSnapshot::digest($target),
            'enabled' => $mode,
            'changes' => count($plan['changed_fields']),
            'base' => $plan['dependencies'],
            'candidate' => VoiceSettingsSnapshot::digest($plan['candidate']),
            'fields' => $plan['changed_fields'],
        ];
    }

    /**
     * Boot may only replay the *saved* common candidate; unlike preflight,
     * its previous generation is necessarily obsolete after Config::save.
     * Compare the entire live Voice/Strategies dependency snapshot under the
     * actual native Config lock, not a stale GUI baseline or an XML file.
     */
    /**
     * Pure, read-only Config outcome classifier for the INTERNAL original
     * FD9 found recovery. The caller must supply the fresh getNodes() tree
     * obtained under the ONE native Config lock; it must independently
     * bind the original sealed plan and journal before invoking this.
     *
     * Config::save() releases the lock. Consequently matching candidate
     * values are evidence only, NOT causal proof of our native save or
     * permission to commit, restore or restart any engine.
     * This deliberately registers no CLI/configd/GUI action.
     */
    public static function classifyFoundConfigImage(
        array $plan, array $current, string $phase
    ): array {
        if (!in_array($phase, [
            'prepared', 'found-files-writing', 'found-files-written',
            'found-config-saving', 'found-config-saved'
        ], true) ||
            ($plan['page'] ?? null) !== 'strategies' ||
            ($plan['result'] ?? null) !== 'prepared' ||
            !isset($plan['candidate']) || !is_array($plan['candidate']) ||
            !isset($plan['dependencies']) || !is_string($plan['dependencies']) ||
            !preg_match('/^[a-f0-9]{64}$/D', $plan['dependencies']) ||
            !isset($plan['found_intent']) || !is_array($plan['found_intent']) ||
            ($plan['found_intent']['commit_authorized'] ?? null) !== false ||
            ($plan['found_intent']['config_revision'] ?? null) !==
                $plan['dependencies'] ||
            !isset($plan['found_batch']) || !is_array($plan['found_batch']) ||
            array_keys($plan['found_batch']) !== ['youtube', 'user', 'auto'] ||
            !isset($plan['changed_fields']) || !is_array($plan['changed_fields']) ||
            !is_array($current)) {
            throw new \RuntimeException('Unqualified original cold Config evidence');
        }
        $base = $plan['dependencies'];
        $candidate = VoiceSettingsSnapshot::digest($plan['candidate']);
        $observed = VoiceSettingsSnapshot::digest($current);
        $isBase = hash_equals($base, $observed);
        $isCandidate = hash_equals($candidate, $observed);
        if (!$isBase && !$isCandidate) {
            throw new \RuntimeException('Foreign native Config image during found recovery');
        }
        if (in_array($phase, ['prepared', 'found-files-writing',
                'found-files-written'], true) && !$isBase) {
            throw new \RuntimeException('Found files-only phase already changed Config');
        }
        if ($phase === 'found-config-saved' && !$isCandidate) {
            throw new \RuntimeException('Found Config-saved WAL does not match native Config');
        }
        // "Both" includes a found-only edit with no XML save, and cannot
        // tell whether an uncertain native save was attempted.
        $state = $isBase && $isCandidate
            ? 'base-equals-candidate'
            : ($isCandidate ? 'candidate-image' : 'base-image');
        return [
            'result' => 'read-only-found-config-classification',
            'phase' => $phase,
            'image' => $state,
            'snapshot' => $observed,
            'commit_authorized' => false,
            'restore_authorized' => false,
            'save_attested' => false,
            'runtime_attested' => false,
        ];
    }

    /**
     * Compose an explicitly NON-authorizing witness from the original
     * FD9→native Config→P2 read-only inspection. This helper is also used
     * by fake-native tests: only inspectFoundColdNative() may obtain its
     * real file evidence, under the ORIGINAL inherited descriptor.
     */
    public static function classifyFoundJointImages(
        array $plan, array $current, array $files
    ): array {
        // Python serializes sorted JSON keys, while the original source
        // stage map may be constructed in changed-source order. Do not
        // confuse key order with missing/foreign evidence.
        $expected = ['schema', 'result', 'journal_phase', 'image',
            'states', 'stage_evidence', 'previous_runtime',
            'commit_authorized', 'restore_authorized'];
        $keys = array_keys($files);
        sort($keys);
        sort($expected);
        if ($keys !== $expected) {
            throw new \RuntimeException('Unqualified original cold file evidence');
        }
        // Python's classify-locked JSON is sort_keys=True recursively:
        // legitimate source maps arrive auto,user,youtube on the wire.
        // Require EXACTLY these three keys but never confuse JSON map order
        // with missing/foreign source evidence.
        $states = $files['states'] ?? null;
        $stateKeys = is_array($states) ? array_keys($states) : [];
        sort($stateKeys);
        if (($files['schema'] ?? null) !== 1 ||
            ($files['result'] ?? null) !== 'read-only-cold-image-classification' ||
            !in_array($files['image'] ?? null,
                ['all-before', 'contains-unattributed-after'], true) ||
            ($files['commit_authorized'] ?? null) !== false ||
            ($files['restore_authorized'] ?? null) !== false ||
            !is_array($states) ||
            $stateKeys !== ['auto', 'user', 'youtube'] ||
            array_diff($states, ['before', 'after-image']) ||
            (!is_array($files['stage_evidence'] ?? null) &&
                ($files['journal_phase'] ?? null) !== 'prepared')) {
            throw new \RuntimeException('Original cold files cannot be attributed');
        }
        $phase = $files['journal_phase'];
        if ($phase !== 'prepared') {
            $stages = $files['stage_evidence'];
            $stageKeys = array_keys($stages);
            sort($stageKeys);
            if ($stageKeys !== ['auto', 'user', 'youtube'] ||
                array_diff($stages, [
                    'ready-but-before', 'ready-but-after', 'installed-after',
                    'not-started', 'unchanged-before'
                ])) {
                throw new \RuntimeException('Original staged file proof incomplete');
            }
        } elseif ($files['stage_evidence'] !== null) {
            throw new \RuntimeException('Prepared Config has no staged file writes');
        }

        // The parent must not trust a shaped JSON receipt alone. Bind every
        // file's BEFORE/AFTER and ready/installed state to the SAME sealed
        // found_batch and WAL phase before inspecting native Config. A
        // contradictory but well-formed child receipt must fail closed.
        $rows = $plan['found_batch'] ?? null;
        if (!is_array($rows) ||
            array_keys($rows) !== ['youtube', 'user', 'auto']) {
            throw new \RuntimeException('Original joint found plan incomplete');
        }
        $expectedImage = in_array('after-image', $files['states'], true)
            ? 'contains-unattributed-after' : 'all-before';
        if ($files['image'] !== $expectedImage) {
            throw new \RuntimeException('Original joint image summary contradicts sources');
        }
        foreach (['youtube', 'user', 'auto'] as $name) {
            $row = $rows[$name];
            if (!is_array($row) || !is_string($row['before'] ?? null) ||
                !is_string($row['after'] ?? null)) {
                throw new \RuntimeException('Original joint source not sealed');
            }
            $changed = $row['before'] !== $row['after'];
            $state = $files['states'][$name];
            $stage = $phase === 'prepared' ? null : $files['stage_evidence'][$name];
            if ($phase === 'prepared') {
                if ($state !== 'before') {
                    throw new \RuntimeException('Original prepared file was modified');
                }
            } elseif (!$changed) {
                if ($state !== 'before' || $stage !== 'unchanged-before') {
                    throw new \RuntimeException('Original unchanged source has staged mutation');
                }
            } elseif ($phase === 'found-files-writing') {
                $valid = ($state === 'before' && in_array(
                    $stage, ['not-started', 'ready-but-before'], true)) ||
                    ($state === 'after-image' && in_array(
                        $stage, ['ready-but-after', 'installed-after'], true));
                if (!$valid) {
                    throw new \RuntimeException('Original staged source contradicts physical image');
                }
            } elseif ($state !== 'after-image' || $stage !== 'installed-after') {
                throw new \RuntimeException('Original found checkpoint lacks installed source');
            }
        }
        // The child must have inspected the ORIGINAL previous sealed
        // common runtime and plugin IPFW through the existing Voice reader.
        // On an initial no-predecessor transaction, this does not prove
        // an empty machine; no mutation or terminalization is authorized.
        $prior = $files['previous_runtime'];
        if (!is_array($prior)) {
            throw new \RuntimeException('Original previous runtime evidence missing');
        }
        $priorKeys = array_keys($prior);
        sort($priorKeys);
        if ($priorKeys !== ['id', 'state'] ||
            !in_array($prior['state'] ?? null,
                ['ready', 'stopped', 'no-predecessor-proof'], true) ||
            (($prior['state'] === 'no-predecessor-proof') !== ($prior['id'] === null)) ||
            ($prior['id'] !== null && (
                !is_string($prior['id']) ||
                !preg_match('/^[a-f0-9]{32}$/D', $prior['id'])))) {
            throw new \RuntimeException('Unqualified previous native runtime owner');
        }
        $config = self::classifyFoundConfigImage($plan, $current, $phase);
        return [
            'result' => 'read-only-original-joint-classification',
            'journal_phase' => $phase,
            'config_image' => $config['image'],
            'file_image' => $files['image'],
            'file_states' => $files['states'],
            'stage_evidence' => $files['stage_evidence'],
            'previous_runtime' => $prior,
            'commit_authorized' => false,
            'restore_authorized' => false,
            'save_attested' => false,
            'runtime_attested' => false,
        ];
    }

    private static function openOriginalFoundQueue(int $fd, string $path = '/var/db/zapret2-auto-detect/worker.lock')
    {
        if ($fd < 3 || $fd > 1024 || $fd === 9) {
            throw new \RuntimeException('Invalid original Found queue descriptor');
        }
        $stream = @fopen('php://fd/' . $fd, 'r+b');
        if (!is_resource($stream)) {
            throw new \RuntimeException('Original Found queue descriptor unavailable');
        }
        $held = @fstat($stream);
        $named = @lstat($path);
        if (!is_array($held) || !is_array($named) ||
            $held['dev'] !== $named['dev'] || $held['ino'] !== $named['ino'] ||
            $held['uid'] !== 0 || $held['gid'] !== 0 || $held['nlink'] !== 1 ||
            $named['nlink'] !== 1 || ($held['mode'] & 0177777) !== 0100600 ||
            ($named['mode'] & 0177777) !== 0100600) {
            fclose($stream);
            throw new \RuntimeException('Foreign original Found queue descriptor');
        }
        // Python independently verifies the same locked open description.
        return $stream;
    }

    /**
     * Real cold inspection uses the ONE original PHP Config::lock and the
     * child inherited descriptors 4 + 9. No new lock owner and NO mutation.
     * It remains an unregistered internal FD9-only CLI, not a GUI Apply.
     */
    /**
     * Mutation child: a deadline refuses the receipt, never kills the child.
     * Drain bounded output (discard excess) and join before Config::unlock.
     * No extra writer, detached worker or second lock. The child must join
     * its synchronous physical commands before returning.
     */
    private static function joinOrdinaryRestoreChild($proc, array &$pipes, float $budget = 40.0): array
    {
        $output = '';
        $failed = false;
        $deadline = hrtime(true) + (int)($budget * 1000000000);
        try {
            if (!stream_set_blocking($pipes[1], false)) {
                $failed = true;
            }
            while (!feof($pipes[1])) {
                if (hrtime(true) >= $deadline) {
                    $failed = true;
                }
                $read = [$pipes[1]];
                $write = [];
                $except = [];
                $ready = @stream_select($read, $write, $except, 1);
                if ($ready === false) {
                    // An interrupted read is not permission to terminate
                    // the child. Fall back to a blocking drain and join.
                    $failed = true;
                    stream_set_blocking($pipes[1], true);
                } elseif ($ready === 0) {
                    continue;
                }
                $piece = @fread($pipes[1], 4096);
                if ($piece === false) {
                    $failed = true;
                    break;
                }
                if (!$failed && strlen($output) + strlen($piece) <= 16384) {
                    $output .= $piece;
                } else {
                    $failed = true;
                }
            }
        } finally {
            // Closing a broken receipt pipe is safe only because the
            // original child writes its result AFTER physical commands.
            foreach ($pipes as $key => $pipe) {
                if (is_resource($pipe)) {
                    fclose($pipe);
                }
                unset($pipes[$key]);
            }
        }
        $code = proc_close($proc);
        return [$output, $failed || hrtime(true) >= $deadline, $code];
    }

    private static function openFirstEnabledTrace()
    {
        // No extra journal and no named log: use an unlinked private stream.
        $trace = @tmpfile();
        if (!is_resource($trace)) {
            return false;
        }
        $meta = stream_get_meta_data($trace);
        if (!isset($meta['uri']) || !@unlink($meta['uri'])) {
            @fclose($trace);
            return false;
        }
        return $trace;
    }

    private static function firstEnabledTrace($trace, bool $stoppedDiagnostic = false): string
    {
        if (!is_resource($trace) || !@rewind($trace)) {
            return '';
        }
        $raw = @stream_get_contents($trace, 8193);
        if (!is_string($raw) || strlen($raw) > 8192) {
            return '';
        }
        $lines = explode("\n", $raw);
        array_pop($lines); // Only complete, newline-terminated fixed markers.
        $safe = '';
        foreach (array_slice($lines, 0, 64) as $line) {
            if (preg_match('/\AS10_FIRST_TRACE=D(?:0[3-9]|[12][0-9]|30)\z/D', $line) ||
                preg_match('/\AS10_MANAGED_TRACE=M(?:0[1-9]|1[0-4]):[1-9][0-9]{0,4}\z/D', $line) ||
                preg_match('/\AS13_STOPPED_TRACE=(?:[A-Z]{2}[0-9]{2}|[A-Z]{2}L[1-9][0-9]{0,4})\z/D', $line) ||
                ($stoppedDiagnostic && substr_count($raw, 'S13_STOPPED_DIAGNOSTIC=') === 1 &&
                 (preg_match('/\AS13_STOPPED_DIAGNOSTIC=SX2[12]:(?:1|70):(?:-|hostlists-load|ipset-load|out-of-memory|divert4-address-in-use|divert4-permission-denied|divert4-operation-not-permitted)\z/D', $line) ||
                preg_match('/\AS13_STOPPED_DIAGNOSTIC=SX23:1:(?:-|invalid-argument|operation-not-permitted|permission-denied|no-buffer-space|out-of-memory|file-exists|no-such-process)\z/D', $line))) ||
                preg_match('/\AS13_RUNNING_TRACE=(?:PH0[1-3]|PY0[1-6]|SH(?:0[1-3]|1[4-9]|20)|(?:PL|GL|WL|NL|RL|FL|EL|BL)L[1-9][0-9]{0,4})\z/D', $line)) {
                $safe .= $line . "\n";
            }
        }
        return $safe;
    }

    private static function managedPhpRefusalTrace(\Throwable $error): void
    {
        $files = ['shared_apply_config.php'=>'P01', 'apply_settings.php'=>'P02',
            'shared_apply_lock.php'=>'P03'];
        for ($i = 0; $error !== null && $i < 8; ++$i) {
            $code = $files[basename($error->getFile())] ?? null;
            $line = $error->getLine();
            if ($code !== null && $line > 0 && $line <= 99999) {
                @fwrite(STDERR, "S10_MANAGED_TRACE=$code:$line\n");
            }
            $error = $error->getPrevious();
        }
    }

    // Projection only, after original joined native and Config/plan readback.
    // Never grants permission to launch, stop, restore or commit.
    private static function savedStartLifecycleResult(array $reply, string $id, int $rc): array
    {
        if (!preg_match('/\A[a-f0-9]{32}\z/D', $id) || ($reply['id'] ?? null) !== $id) {
            throw new \RuntimeException('Original saved Start result identity mismatch');
        }
        $running = $rc === 0 && $reply === ['result'=>'saved-start-committed', 'id'=>$id];
        $baseKeys = ['result', 'id', 'stage', 'activation_exit_status', 'cause'];
        $enriched = array_keys($reply) === array_merge($baseKeys, ['stderr_excerpt', 'log_ref']);
        $stderr = null;
        $logRef = null;
        if ($running) {
            $code = 'TERMINAL_RUNNING_CONFIRMED';
            $stage = 'before-after-state';
        } elseif ($rc === 70 &&
            (array_keys($reply) === $baseKeys || $enriched) &&
            $reply['result'] === 'saved-start-restored-failure') {
            $stage = $reply['stage'];
            $cause = $reply['cause'];
            if ($stage === 'D16' && in_array($reply['activation_exit_status'], [1, 70], true) &&
                $cause === 'no-live-pid') {
                $code = 'ENGINE_START_NO_LIVE_PID';
            } elseif ($stage === 'D16' && in_array($reply['activation_exit_status'], [1, 70], true) &&
                $cause === 'stability-unverified') {
                $code = 'ENGINE_START_STABILITY_UNVERIFIED';
            } elseif ($stage === 'D17' && $reply['activation_exit_status'] === 1 &&
                $cause === 'rule-add-rejected') {
                $code = 'IPFW_ATTACH_FAILED';
            } else {
                throw new \RuntimeException('Original saved Start result cause mismatch');
            }
            if ($enriched) {
                $stderr = $reply['stderr_excerpt'];
                $logRef = $reply['log_ref'];
                $engine = ['hostlists load failed. this is fatal.', 'ipset load failed. this is fatal.',
                    'out of memory', 'bind (DIVERT4): Address already in use',
                    'socket (DIVERT4): Permission denied', 'socket (DIVERT4): Operation not permitted'];
                $ipfw = array_map(static function ($text) {
                    return 'ipfw: getsockopt(IP_FW_XADD): ' . $text;
                }, ['Invalid argument', 'Operation not permitted', 'Permission denied',
                    'No buffer space available', 'Cannot allocate memory', 'File exists', 'No such process']);
                if (($stderr !== null && !in_array($stderr, $stage === 'D16' ? $engine : $ipfw, true)) ||
                    !is_string($logRef) || !preg_match('/\Aoriginal-shared-apply-journal:' . $id .
                        ':[a-f0-9]{64}\z/D', $logRef)) {
                    throw new \RuntimeException('Original saved Start diagnostic mismatch');
                }
            }
        } else {
            throw new \RuntimeException('Original saved Start result outcome mismatch');
        }
        // rc is this command's exit status; activation rc stays separate.
        // Verified failure is NOT verified RUNNING; no live generation on STOPPED.
        return [
            'schema' => 1,
            'action' => 'start',
            'operation_id' => $id,
            'code' => $code,
            'stage' => $stage,
            'exit_status' => $rc,
            'runtime_before' => 'STOPPED',
            'runtime_after' => $running ? 'RUNNING' : 'STOPPED',
            'active_generation' => $running ? $id : null,
            'verification' => 'verified',
            'stderr_excerpt' => $stderr,
            'log_ref' => $logRef,
        ];
    }

    private static function savedStartJoinedFailure(string $output, string $id): bool
    {
        if (strlen($output) > 512) {
            return false;
        }
        $failure = json_decode($output, true, 12);
        if (!is_array($failure) ||
            $output !== json_encode($failure, JSON_UNESCAPED_SLASHES) . "\n") {
            return false;
        }
        try {
            self::savedStartLifecycleResult($failure, $id, 70);
            return true;
        } catch (\RuntimeException $error) {
            return false;
        }
    }

    /** Preserve only the exact Remove context across the joined FD4 child.
     * These flags are necessary, never sufficient: Python independently
     * proves native root, original FD9/FD4, immutable pins and resource WAL.
     */
    private static function originalLockedChildEnvironment(string $mode): array
    {
        $env = ['LC_ALL'=>'C', 'PATH'=>'/usr/bin:/bin:/usr/local/bin'];
        $trial = in_array($mode, ['write-stopped-bound-handoff-locked',
            'confirm-stopped-bound-config-locked'], true) &&
            getenv('EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL') === '1';
        $explicitTrial = $mode === 'execute-auto-remove-trial-locked';
        $trial = $trial || $explicitTrial;
        $rollback = in_array($mode, ['recover-inert-remove-locked', 'install-auto-remove-restore-locked', 'verify-auto-remove-restored-locked', 'resume-auto-remove-joined-locked', 'transfer-auto-remove-cold-retry-locked', 'rollback-auto-remove-pristine-locked'], true);
        if ($trial || $rollback) {
            $flag = $rollback ? 'EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE'
                              : 'EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL';
            if (getenv('EXTRA_RESOURCES_SETUP_LOCK_OWNER') !== '1' ||
                getenv($flag) !== '1' ||
                getenv($rollback ? 'EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL'
                                 : 'EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE') === '1') {
                throw new \RuntimeException('Original Remove context refused');
            }
            $env['EXTRA_RESOURCES_SETUP_LOCK_OWNER'] = '1';
            $env[$flag] = '1';
        }
        return $env;
    }

    private static function originalLockedFileEvidence(
        object $config, string $id, string $mode = 'classify-locked',
        ?string $configDigest = null, ?string $runtimeMode = null,
        ?callable $whileP2Held = null, $queueStream = null, ?string $baseDigest = null
    ): array {
        $managedStep = ['write-managed-handoff-locked'=>'write',
            'begin-managed-config-save-locked'=>'begin', 'confirm-managed-config-save-locked'=>'confirm',
            'recover-managed-config-locked'=>'recover'][$mode] ?? null;
        $stoppedTrace = ['write-stopped-bound-handoff-locked'=>'PH01',
            'confirm-stopped-bound-config-locked'=>'PH02', 'recover-stopped-bound-config-locked'=>'PH03'][$mode] ?? null;
        if ($stoppedTrace !== null) { @fwrite(STDERR, "S13_STOPPED_TRACE=$stoppedTrace\n"); }
        $runningTrace = ['write-running-bound-handoff-locked'=>'PH01',
            'confirm-running-bound-config-locked'=>'PH02', 'recover-running-bound-config-locked'=>'PH03'][$mode] ?? null;
        if ($runningTrace !== null) { @fwrite(STDERR, "S13_RUNNING_TRACE=$runningTrace\n"); }
        $firstTrace = in_array($mode, ['write-first-enabled-handoff-locked', 'recover-first-config-locked', 'archive-first-restored-locked', 'prepare-first-retry-locked', 'recover-first-retry-prepared-locked'], true) || $managedStep !== null || $stoppedTrace !== null || $runningTrace !== null;
        if ($managedStep !== null) { @fwrite(STDERR, "S10_MANAGED_STEP=$managedStep\n"); }
        if ($firstTrace) { @fwrite(STDERR, "S10_FIRST_TRACE=D01\n"); }
        $boundBegin = in_array($mode, ['begin-bound-found-save-locked',
            'begin-stopped-found-save-locked'], true);
        $begin = $mode === 'begin-found-save-locked' || $boundBegin;
        $runningFoundBegin = $boundBegin && $runtimeMode === '1';
        $learningStep = in_array($mode, self::LEARNING_STEPS, true);
        $runningBoundWrite = in_array($mode, ['write-running-bound-handoff-locked',
            'write-stopped-bound-handoff-locked'], true);
        $managedWrite = $mode === 'running-learning-prepare-locked' || in_array($mode, ['write-managed-handoff-locked',
            'write-first-disabled-handoff-locked', 'write-first-enabled-handoff-locked',
            'write-running-bound-handoff-locked', 'write-stopped-bound-handoff-locked'], true);
        $changedAuto = in_array($mode, ['write-changed-auto-handoff-locked',
            'confirm-changed-auto-config-locked', 'recover-changed-auto-config-locked'], true);
        $savedStartExecute = $mode === 'execute-saved-start-locked';
        $savedStartReconcile = $mode === 'reconcile-saved-auto-running-locked';
        $joined = $learningStep || $changedAuto || in_array($mode, ['confirm-running-found-save-locked', 'confirm-stopped-found-save-locked', 'recover-bound-found-locked', 'finish-bound-found-locked', 'finish-ordinary-restore-locked', 'recover-managed-config-locked',
            'begin-managed-config-save-locked', 'confirm-managed-config-save-locked',
            'write-managed-handoff-locked', 'write-first-disabled-handoff-locked',
            'write-first-enabled-handoff-locked', 'recover-first-config-locked', 'archive-first-restored-locked', 'prepare-first-retry-locked', 'recover-first-retry-prepared-locked',
            'attest-saved-start-locked', 'execute-saved-start-locked', 'reconcile-saved-auto-running-locked',
            'write-running-bound-handoff-locked', 'confirm-running-bound-config-locked',
            'recover-running-bound-config-locked', 'write-stopped-bound-handoff-locked',
            'confirm-stopped-bound-config-locked', 'recover-stopped-bound-config-locked', 'recover-inert-remove-locked', 'install-auto-remove-restore-locked', 'verify-auto-remove-restored-locked', 'resume-auto-remove-joined-locked', 'transfer-auto-remove-cold-retry-locked', 'rollback-auto-remove-pristine-locked', 'execute-auto-remove-trial-locked'], true);
        if (($mode === 'classify-locked' ? $configDigest !== null :
                (!is_string($configDigest) ||
                 !preg_match('/^[a-f0-9]{64}$/D', $configDigest))) ||
            ($begin ? (!in_array($runtimeMode, ['0', '1'], true) || $whileP2Held === null ||
                        $baseDigest === null || !preg_match('/^[a-f0-9]{64}$/D', $baseDigest))
                    : ($runtimeMode !== null || $whileP2Held !== null || $baseDigest !== null)) ||
            ($queueStream !== null && (!is_resource($queueStream) ||
                !$learningStep && !in_array($mode, ['write-managed-handoff-locked', 'begin-managed-config-save-locked',
                    'confirm-managed-config-save-locked', 'begin-bound-found-save-locked',
                    'finish-bound-found-locked', 'recover-bound-found-locked', 'recover-found-locked',
                    'confirm-found-save-locked',
                    'finish-ordinary-restore-locked', 'recover-managed-config-locked',
                    'recover-first-config-locked', 'archive-first-restored-locked', 'prepare-first-retry-locked', 'recover-first-retry-prepared-locked', 'write-first-enabled-handoff-locked',
                    'attest-saved-start-locked', 'execute-saved-start-locked', 'reconcile-saved-auto-running-locked',
                    'write-stopped-bound-handoff-locked', 'confirm-stopped-bound-config-locked',
                    'recover-stopped-bound-config-locked', 'recover-inert-remove-locked', 'install-auto-remove-restore-locked', 'verify-auto-remove-restored-locked', 'resume-auto-remove-joined-locked', 'transfer-auto-remove-cold-retry-locked', 'rollback-auto-remove-pristine-locked', 'execute-auto-remove-trial-locked', 'write-running-bound-handoff-locked', 'confirm-running-bound-config-locked',
                    'recover-running-bound-config-locked', 'write-changed-auto-handoff-locked',
                    'confirm-changed-auto-config-locked', 'recover-changed-auto-config-locked'], true))) ||
            (($savedStartExecute || $savedStartReconcile || $changedAuto || $mode === 'running-learning-launch-locked' ||
                in_array($mode, ['install-auto-remove-restore-locked', 'verify-auto-remove-restored-locked', 'resume-auto-remove-joined-locked', 'transfer-auto-remove-cold-retry-locked', 'rollback-auto-remove-pristine-locked', 'execute-auto-remove-trial-locked'], true)) && !is_resource($queueStream))) {
            throw new \RuntimeException('Unqualified original cold native mode');
        }
        if ($boundBegin) {
            $source = @fstat(STDIN);
            if (!in_array($runtimeMode, ['0', '1'], true) ||
                ($runningFoundBegin && $queueStream !== null) || !is_array($source) ||
                ($source['mode'] & 0170000) !== 0010000) {
                throw new \RuntimeException('Original bound Found FIFO required');
            }
        }
        SharedApplyLifecycleLock::assertHeld();
        $reflection = new \ReflectionObject($config);
        if (!$reflection->hasProperty('config_file_handle') ||
            !$reflection->hasProperty('config_file')) {
            throw new \RuntimeException('Native Config locked descriptor missing');
        }
        $handle = $reflection->getProperty('config_file_handle')->getValue($config);
        $path = $reflection->getProperty('config_file')->getValue($config);
        $named = @lstat('/conf/config.xml');
        $opened = is_resource($handle) ? @fstat($handle) : false;
        if ($path !== '/conf/config.xml' || !is_array($named) ||
            !is_array($opened) || $opened['dev'] !== $named['dev'] ||
            $opened['ino'] !== $named['ino']) {
            throw new \RuntimeException('Original native Config lock inode changed');
        }
        $fd9 = @fopen('php://fd/9', 'r+b');
        if (!is_resource($fd9)) {
            throw new \RuntimeException('Original FD9 descriptor missing');
        }
        $trace = false;
        try {
            if ($firstTrace) { $trace = self::openFirstEnabledTrace(); }
            $pipes = [];
            $command = [
                '/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh',
                '/usr/local/opnsense/scripts/OPNsense/Zapret/backend/auto_detect_effective_known.py',
                $mode, $id
            ];
            if ($configDigest !== null) {
                $command[] = $configDigest;
            }
            if ($begin) {
                $command[] = $runtimeMode;
                $command[] = $baseDigest;
            }
            $descriptors = [0 => $managedWrite ? STDIN : ($begin ? ['pipe', 'r'] : ['file', '/dev/null', 'r']),
                1 => ['pipe', 'w'], 2 => is_resource($trace) ? $trace :
                    ($changedAuto || in_array($mode, ['resume-auto-remove-joined-locked', 'transfer-auto-remove-cold-retry-locked', 'rollback-auto-remove-pristine-locked', 'execute-auto-remove-trial-locked'], true) || in_array($mode, ['attest-saved-start-locked', 'execute-saved-start-locked', 'reconcile-saved-auto-running-locked'], true)
                        ? STDERR : ['file', '/dev/null', 'a']),
                4 => $handle, 9 => $fd9];
            if ($boundBegin) {
                // Keep source FIFO separate from the existing ready/save stdin.
                $descriptors[5] = STDIN;
            }
            if ($queueStream !== null) {
                $descriptors[3] = $queueStream;
                $command[] = '--inherited-queue';
            }
            $proc = @proc_open(
                $command, $descriptors,
                $pipes, null, self::originalLockedChildEnvironment($mode)
            );
            if (!is_resource($proc)) {
                if ($firstTrace) { @fwrite(STDERR, "S10_FIRST_TRACE=D34\n"); }
                throw new \RuntimeException('Original cold native child unavailable');
            }
            if ($firstTrace) { @fwrite(STDERR, "S10_FIRST_TRACE=D02\n"); }
            try {
                if ($joined) {
                    [$output, $failed, $code] = self::joinOrdinaryRestoreChild($proc, $pipes,
                        ($learningStep || $mode === 'recover-bound-found-locked') ? 300.0 :
                        (($changedAuto || $savedStartExecute || $savedStartReconcile || $runningBoundWrite || in_array($mode, ['recover-running-bound-config-locked', 'recover-stopped-bound-config-locked', 'recover-inert-remove-locked', 'install-auto-remove-restore-locked', 'verify-auto-remove-restored-locked', 'resume-auto-remove-joined-locked', 'transfer-auto-remove-cold-retry-locked', 'rollback-auto-remove-pristine-locked', 'execute-auto-remove-trial-locked', 'archive-first-restored-locked', 'prepare-first-retry-locked', 'recover-first-retry-prepared-locked'], true)) ? 150.0 : 40.0));
                    $proc = null;
                    if ($firstTrace) {
                        if (is_resource($trace)) {
                            @fwrite(STDERR, self::firstEnabledTrace($trace,
                                $mode === 'write-stopped-bound-handoff-locked' &&
                                !$failed && $code === 69 && $output === ''));
                            @fclose($trace);
                            $trace = false;
                        }
                        @fwrite(STDERR, "S10_FIRST_TRACE=D25\n");
                        if ($code !== 0) { @fwrite(STDERR, "S10_FIRST_TRACE=D31\n"); }
                        if ($failed) { @fwrite(STDERR, "S10_FIRST_TRACE=D32\n"); }
                        if ($output === '') { @fwrite(STDERR, "S10_FIRST_TRACE=D33\n"); }
                    }
                    $savedStartFailure = !$failed && $savedStartExecute && $code === 70 &&
                        self::savedStartJoinedFailure($output, $id);
                    if ($failed || ($code !== 0 && !$savedStartFailure) || $output === '') {
                        throw new \RuntimeException('Original locked operation outcome uncertain after join');
                    }
                } else {
                    stream_set_blocking($pipes[1], false);
                    $output = '';
                    // RUNNING Found joins two bounded original physical segments.
                    $deadline = microtime(true) + ($runningFoundBegin ? 300.0 : 40.0);
                    while (!feof($pipes[1])) {
                        if (microtime(true) >= $deadline || strlen($output) > 16384) {
                            throw new \RuntimeException('Original cold native child timeout');
                        }
                        $read = [$pipes[1]];
                        $write = [];
                        $except = [];
                        $ready = @stream_select($read, $write, $except, 1);
                        if ($ready === false) {
                            throw new \RuntimeException('Original cold native child read failed');
                        }
                        if ($ready > 0) {
                            $piece = @fread($pipes[1], 16385 - strlen($output));
                            if ($piece === false) {
                                throw new \RuntimeException('Original cold native child interrupted');
                            }
                            $output .= $piece;
                            if ($begin && $output === "ready\n" && isset($pipes[0])) {
                                // The original Python child keeps P2 held from
                                // physical writes through the only native save.
                                // Even a throwing save releases this scope.
                                try {
                                    $whileP2Held();
                                } finally {
                                    fclose($pipes[0]);
                                    unset($pipes[0]);
                                }
                            }
                        }
                    }
                    fclose($pipes[1]);
                    unset($pipes[1]);
                    $code = proc_close($proc);
                    $proc = null;
                    if ($code !== 0 || strlen($output) > 16384 || $output === '') {
                        throw new \RuntimeException('Original FD9/P2 staged image unknown');
                    }
                }
                $reply = $begin && $output === "ready\n" && !isset($pipes[0])
                    ? ['result' => 'ready']
                    : json_decode($output, true, 12, JSON_THROW_ON_ERROR);
                if (!is_array($reply) || ($savedStartExecute &&
                    ($reply['result'] ?? null) === 'saved-start-restored-failure' &&
                    !$savedStartFailure)) {
                    throw new \RuntimeException('Original native cold image malformed');
                }
                $namedAgain = @lstat('/conf/config.xml');
                $heldAgain = @fstat($handle);
                if (!is_array($namedAgain) || !is_array($heldAgain) ||
                    $namedAgain['dev'] !== $heldAgain['dev'] ||
                    $namedAgain['ino'] !== $heldAgain['ino'] ||
                    $namedAgain['dev'] !== $named['dev'] ||
                    $namedAgain['ino'] !== $named['ino']) {
                    throw new \RuntimeException('Native Config replaced during cold files proof');
                }
                SharedApplyLifecycleLock::assertHeld();
                if ($firstTrace) { @fwrite(STDERR, "S10_FIRST_TRACE=D26\n"); }
                return $reply;
            } finally {
                foreach ($pipes as $pipe) {
                    if (is_resource($pipe)) { fclose($pipe); }
                }
                if (is_resource($proc)) {
                    if (!$joined && !$runningFoundBegin) {
                        @proc_terminate($proc);
                    }
                    // Never release Config while a synchronous ordinary
                    // physical child is still running, even on read error.
                    @proc_close($proc);
                }
            }
        } finally {
            if (is_resource($trace)) {
                @fwrite(STDERR, self::firstEnabledTrace($trace));
                @fclose($trace);
            }
            fclose($fd9);
        }
    }

    private static function saveFoundNative(
        array $plan, string $id, string $mode, object $config, callable $factory,
        bool $bound = false, $queueStream = null, bool $stoppedBound = false
    ): array {
        if (($stoppedBound && (!$bound || $mode !== '1' || $queueStream !== null)) ||
            ($queueStream !== null && (!$bound || !is_resource($queueStream)))) {
            throw new \InvalidArgumentException('Original bound Found queue scope required');
        }
        $scopes = 0;
        $candidate = VoiceSettingsSnapshot::digest($plan['candidate']);
        try {
            return SharedConfigCommit::persistFoundUnderOriginalOwner(
                $plan, 'strategies', $config, $factory,
                static function (callable $saveScope, string $observedDigest) use (
                    &$scopes, $config, $mode, $id, $candidate, $plan, $bound,
                    $queueStream, $stoppedBound
                ): string {
                    if (++$scopes === 1) {
                        if (!hash_equals($plan['dependencies'], $observedDigest)) {
                            throw new \RuntimeException('Original Found base Config changed');
                        }
                        $status = null;
                        $ready = self::originalLockedFileEvidence(
                            $config, $id, $stoppedBound ? 'begin-stopped-found-save-locked' :
                                ($bound ? 'begin-bound-found-save-locked' : 'begin-found-save-locked'),
                            $candidate, $mode,
                            static function () use ($saveScope, &$status): void {
                                $status = $saveScope();
                            }, $queueStream, $observedDigest
                        );
                        if (($ready['result'] ?? null) !== 'ready' || !is_string($status)) {
                            throw new \RuntimeException('Original found save scope unavailable');
                        }
                        return $status;
                    }
                    if ($scopes !== 2 || !hash_equals($candidate, $observedDigest)) {
                        throw new \RuntimeException('Original Found saved Config changed');
                    }
                    $receipt = self::originalLockedFileEvidence(
                        $config, $id, $stoppedBound ? 'confirm-stopped-found-save-locked' :
                            (($bound && $mode === '1') ? 'confirm-running-found-save-locked' :
                                'confirm-found-save-locked'), $observedDigest,
                        null, null, $queueStream
                    );
                    if ($receipt !== ['result' => 'found-config-saved', 'mode' => $mode]) {
                        throw new \RuntimeException('Original found save readback unavailable');
                    }
                    return $saveScope();
                },
                // The child proves the sealed files and fsyncs the relevant
                // phase before either callback can execute.
                static fn(string $stage, string $digest): bool =>
                    hash_equals($candidate, $digest),
                static fn(string $phase): bool => in_array(
                    $phase, ['found-config-saving', 'found-config-saved'], true
                )
            );
        } catch (\Throwable $error) {
            // Even an error before the ready handshake can leave PREPARED
            // or partial HOSTLIST bytes. Recovery reads the original WAL.
            throw new SharedConfigSaveUncertain(
                'Original found settings require joint recovery', 0, $error
            );
        }
    }

    private static function foundPhaseNative(
        string $action, string $id, object $config, callable $factory, $queueStream = null
    ): array {
        $config->lock();
        try {
            $digest = VoiceSettingsSnapshot::digest($factory()->getNodes());
            return self::originalLockedFileEvidence(
                $config, $id, $action === 'found-recover' ? 'recover-found-locked' :
                    ($action === 'found-bound-finish' ? 'finish-bound-found-locked' :
                        ($action === 'found-bound-recover' ? 'recover-bound-found-locked' : $action)),
                $digest, null, null, $queueStream
            );
        } finally {
            $config->unlock();
        }
    }

    private static function requireReadableConfig(): void
    {
        // Core Config initializes from a backup if the live XML is invalid.
        // An interrupted save must keep its evidence for native review.
        $xml = @simplexml_load_file('/conf/config.xml', \SimpleXMLElement::class,
            LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING);
        if ($xml === false || $xml->getName() !== 'opnsense') {
            throw new SharedConfigSaveUncertain('Native Config image is unreadable');
        }
    }

    private static function inspectFoundColdNative(
        array $plan, string $id, object $config, callable $factory
    ): array {
        SharedApplyLifecycleLock::assertHeld();
        $config->lock();
        try {
            $before = $factory()->getNodes();
            $files = self::originalLockedFileEvidence($config, $id);
            $after = $factory()->getNodes();
            if (!is_array($before) || !is_array($after) ||
                VoiceSettingsSnapshot::digest($before) !==
                    VoiceSettingsSnapshot::digest($after)) {
                throw new \RuntimeException('Native Config changed during cold inspection');
            }
            $joint = self::classifyFoundJointImages($plan, $after, $files);
            // Re-attest the named original plan before allowing ANY receipt
            // out of the protected scope (not an Apply/restore receipt).
            if (self::readPlan($id, self::ROOT, 0) !== $plan) {
                throw new \RuntimeException('Original cold sealed plan changed');
            }
            return $joint;
        } finally {
            $config->unlock();
        }
    }

    /**
     * ORIGINAL native Config owner -> already held FD9 -> P2 -> SAME journal.
     *
     * This is a narrowly restricted cold no-write recovery of found PREPARED
     * with physically proven predecessor. Not wired to configd/GUI or normal
     * Apply/Start. No second Config writer and never call Config::save().
     */
    private static function recoverFoundPreparedNative(
        array $plan, string $id, object $config, callable $factory
    ): array {
        SharedApplyLifecycleLock::assertHeld();
        $config->lock();
        try {
            $fresh = $factory()->getNodes();
            if (!is_array($fresh) || !is_string($plan['dependencies'] ?? null) ||
                !preg_match('/^[a-f0-9]{64}$/D', $plan['dependencies'])) {
                throw new \RuntimeException('Original found Config baseline unavailable');
            }
            $base = VoiceSettingsSnapshot::digest($fresh);
            if (!hash_equals($plan['dependencies'], $base)) {
                throw new \RuntimeException('Original found pristine Config changed');
            }
            // Python independently checks the native inherited Config fd4,
            // original FD9, same sealed plan and PREPARED WAL, three exact
            // BEFORE files and same physical previous runtime/IPFW TWICE.
            // Its ONLY write is original operation.json restored fsync.
            $receipt = self::originalLockedFileEvidence(
                $config, $id, 'recover-prepared-locked', $base);
            $keys = array_keys($receipt);
            sort($keys);
            $expected = ['config_saved', 'files_written', 'phase', 'previous_id',
                'result', 'runtime_state', 'service_restarted'];
            sort($expected);
            if ($keys !== $expected ||
                ($receipt['result'] ?? null) !==
                    'original-found-prepared-pristine-restored' ||
                ($receipt['phase'] ?? null) !== 'restored' ||
                !is_string($receipt['previous_id'] ?? null) ||
                !preg_match('/^[a-f0-9]{32}$/D', $receipt['previous_id']) ||
                !in_array($receipt['runtime_state'] ?? null, ['ready', 'stopped'], true) ||
                ($receipt['config_saved'] ?? null) !== false ||
                ($receipt['files_written'] ?? null) !== false ||
                ($receipt['service_restarted'] ?? null) !== false) {
                throw new \RuntimeException('Unqualified original found pristine terminal receipt');
            }
            $again = $factory()->getNodes();
            if (!is_array($again) ||
                !hash_equals($base, VoiceSettingsSnapshot::digest($again))) {
                throw new \RuntimeException('Native Config changed after pristine closure');
            }
            return $receipt;
        } finally {
            $config->unlock();
        }
    }

    /**
     * Classify only the original ordinary shared model image after interruption.
     * Equal base/candidate is deliberately ambiguous. Matching bytes are not
     * proof of a Config::save call, runtime ownership or permission to recover.
     */
    public static function classifyOrdinaryConfigImage(array $plan, array $current): array
    {
        if (($plan['result'] ?? null) !== 'prepared' ||
            !in_array($plan['page'] ?? null, ['strategies', 'voice'], true) ||
            !is_array($plan['candidate'] ?? null) ||
            !is_array($plan['changed_fields'] ?? null) ||
            !is_string($plan['dependencies'] ?? null) ||
            !preg_match('/^[a-f0-9]{64}$/D', $plan['dependencies']) ||
            array_key_exists('found_intent', $plan) ||
            array_key_exists('found_batch', $plan)) {
            throw new \RuntimeException('Unqualified ordinary cold Config plan');
        }
        $base = $plan['dependencies'];
        $candidate = VoiceSettingsSnapshot::digest($plan['candidate']);
        $observed = VoiceSettingsSnapshot::digest($current);
        $enabled = $current['general']['enabled'] ?? null;
        if (!in_array($enabled, ['0', '1'], true)) {
            throw new \RuntimeException('Unqualified ordinary cold enabled image');
        }
        $isBase = hash_equals($base, $observed);
        $isCandidate = hash_equals($candidate, $observed);
        if (!$isBase && !$isCandidate) {
            throw new \RuntimeException('Foreign ordinary cold Config image');
        }
        return [
            'result' => 'read-only-ordinary-config-classification',
            'image' => $isBase && $isCandidate ? 'base-equals-candidate'
                : ($isCandidate ? 'candidate-image' : 'base-image'),
            'base' => $base,
            'candidate' => $candidate,
            'snapshot' => $observed,
            'enabled' => $enabled,
            'commit_authorized' => false,
            'restore_authorized' => false,
            'save_attested' => false,
            'runtime_attested' => false,
        ];
    }

    /**
     * Read-only Config image for original managed recovery. A validation-only
     * P1 preview is not a Found write. The original sealed plan is retained
     * and hashed by the caller; the FD4/P2 child revalidates the full batch
     * and physical preimages in _managed_write_images before any recovery.
     */
    public static function classifyManagedConfigImage(array $plan, array $current): array
    {
        return self::classifyOrdinaryConfigImage(self::managedModelPlan($plan), $current);
    }

    /**
     * Validation-only Found preview is not a request to persist Found files.
     * Strip only from the model-only copy. The full sealed plan and its
     * digest remain with the original locked FD9/FD4/P2 handoff callback.
     * Never use this projection with the generic save action.
     */
    private static function managedModelPlan(array $plan): array
    {
        if (array_key_exists('found_intent', $plan) || array_key_exists('found_batch', $plan)) {
            $intent = $plan['found_intent'] ?? null;
            $batch = $plan['found_batch'] ?? null;
            if (($plan['page'] ?? null) !== 'strategies' ||
                !is_array($intent) || ($intent['commit_authorized'] ?? null) !== false ||
                ($intent['config_revision'] ?? null) !== ($plan['dependencies'] ?? null) ||
                !is_array($batch) || array_keys($batch) !== ['youtube', 'user', 'auto']) {
                throw new \RuntimeException('Unqualified managed Found preview');
            }
            foreach ($batch as $row) {
                if (!is_array($row) || !is_string($row['before'] ?? null) ||
                    !is_string($row['after'] ?? null) || $row['before'] !== $row['after']) {
                    throw new \RuntimeException('Managed recovery requires unchanged Found sources');
                }
            }
            // All three unchanged source preimages are independently
            // attested by the original locked child BEFORE the model save.
            unset($plan['found_intent'], $plan['found_batch']);
        }
        return $plan;
    }

    /**
     * Original RUNNING handoff, scoped to the page whose sealed plan owns
     * the transaction. This is a model-only validation, NOT an admission
     * grant. Keep the existing Strategies/Found projection unchanged.
     *
     * Voice must not acquire Strategies, Found, or Enabled/WAN authority.
     * Reuse the production Voice overlay rather than a second whitelist.
     */
    private static function runningBoundModelPlan(array $plan): array
    {
        if (($plan['page'] ?? null) !== 'voice') {
            return self::managedModelPlan($plan);
        }
        $candidate = $plan['candidate'] ?? null;
        $fields = $plan['changed_fields'] ?? null;
        $base = $plan['dependencies'] ?? null;
        if (($plan['result'] ?? null) !== 'prepared' ||
            !is_array($candidate) || !is_array($fields) || !array_is_list($fields) ||
            $fields === [] || count($fields) > 32 ||
            !is_string($base) || !preg_match('/^[a-f0-9]{64}$/D', $base) ||
            array_key_exists('found_intent', $plan) || array_key_exists('found_batch', $plan) ||
            ($candidate['general']['enabled'] ?? null) !== '1' ||
            !in_array(VoiceModelValues::text($candidate['hostlist']['mode'] ?? ''), ['all', 'list'], true) ||
            hash_equals($base, VoiceSettingsSnapshot::digest($candidate))) {
            throw new \RuntimeException('Unqualified RUNNING bound Voice plan');
        }
        $submitted = [];
        $seen = [];
        foreach ($fields as $field) {
            if (!is_string($field) || !preg_match('/^[a-z]+(?:\.[a-z]+){1,2}$/D', $field) ||
                isset($seen[$field])) {
                throw new \RuntimeException('Malformed RUNNING bound Voice field');
            }
            $seen[$field] = true;
            $value = $candidate;
            $entry = &$submitted;
            foreach (explode('.', $field) as $part) {
                if (!is_array($value) || !array_key_exists($part, $value)) {
                    throw new \RuntimeException('Missing RUNNING bound Voice field');
                }
                $value = $value[$part];
                if (!isset($entry[$part])) {
                    $entry[$part] = [];
                }
                $entry = &$entry[$part];
            }
            if (!is_string($value) || $entry !== []) {
                throw new \RuntimeException('Noncanonical RUNNING bound Voice field');
            }
            $entry = $value;
            unset($entry);
        }
        if (VoiceSettingsPayload::overlay($candidate, $submitted) !== $candidate) {
            throw new \RuntimeException('RUNNING bound Voice projection changed');
        }
        return $plan;
    }

    /** Read-only classification of the exact old/new image; no save or restore authority. */
    public static function classifyRunningBoundConfigImage(array $plan, array $current): array
    {
        $modelPlan = self::runningBoundModelPlan($plan);
        $image = self::classifyOrdinaryConfigImage($modelPlan, $current);
        if (($modelPlan['page'] ?? null) === 'voice') {
            if ($image['enabled'] !== '1' || !in_array($image['image'], ['base-image', 'candidate-image'], true)) {
                throw new \RuntimeException('Unqualified RUNNING bound Voice image');
            }
            if ($image['image'] === 'base-image') {
                // With the original preimage still available, independently
                // prove all actual deltas are precisely the declared Voice
                // fields. The candidate image remains subject to the same
                // sealed plan, page-bound witness and original locked child.
                SettingsApply::mergeForCommit($current, $modelPlan, 'voice');
            }
        }
        return $image;
    }

    public static function saved(array $plan, array $current): array
    {
        $expected = VoiceSettingsSnapshot::digest($plan['candidate']);
        $actual = VoiceSettingsSnapshot::digest($current);
        if (!hash_equals($expected, $actual)) {
            throw new \RuntimeException('Saved native Config differs from shared owner');
        }
        $enabled = (string)($current['general']['enabled'] ?? '0');
        if (!in_array($enabled, ['0','1'], true)) {
            throw new \RuntimeException('Invalid saved native runtime mode');
        }
        return ['result'=>'committed','snapshot'=>$actual,'enabled'=>$enabled];
    }

    /** Keep Found, managed and STOPPED/learning actions Strategies-only.
     * The private RUNNING actions still require exact native FD9, page-bound
     * sealed plan, locked Config image and original Python WAL/FD4 proof.
     */
    private static function nativeConfigActionPages(string $action, bool $found, bool $savedStart): array
    {
        return $found || $savedStart || isset(self::LEARNING_STEPS[$action]) || in_array($action, [
            'managed-save', 'managed-save-recover', 'managed-apply',
            'stopped-bound-apply', 'stopped-bound-recover', 'inert-remove-recover', 'auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-trial-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback',
        ], true) ? ['strategies'] : ['voice', 'strategies'];
    }

    private static function configSaveWitness(array $plan, string $planSha,
                                              string $base, string $candidate): string
    {
        return hash('sha256', implode("\0", [
            $plan['page'], $base, $candidate, $planSha, implode(',', $plan['changed_fields']),
        ]));
    }

    /** Private D15/D16 under the original lock. No Config save or Apply receipt. */
    private static function runRunningLearningStep(string $action, array $plan, string $planSha,
        string $id, object $config, callable $factory, callable $joined, bool $hasQueue): array
    {
        $mode = self::LEARNING_STEPS[$action] ?? null;
        if ($mode === null || ($action === 'running-learning-launch' && !$hasQueue) ||
            ($plan['page'] ?? null) !== 'strategies' || ($plan['result'] ?? null) !== 'prepared' ||
            ($plan['changed_fields'] ?? null) !== ['hostlist.mode'] ||
            ($plan['candidate']['general']['enabled'] ?? null) !== '1' ||
            ($plan['candidate']['hostlist']['mode'] ?? null) !== 'auto' ||
            !preg_match('/^[a-f0-9]{64}$/D', $planSha) || !preg_match('/^[a-f0-9]{32}$/D', $id)) {
            throw new \RuntimeException('Unqualified RUNNING learning step');
        }
        $projection = self::managedModelPlan($plan);
        $config->lock();
        try {
            $model = $factory();
            $current = $model->getNodes();
            $base = VoiceSettingsSnapshot::digest($current);
            if (($current['general']['enabled'] ?? null) !== '1' ||
                !in_array(VoiceModelValues::text($current['hostlist']['mode'] ?? ''), ['list','all'], true) ||
                $base !== ($plan['dependencies'] ?? null)) {
                throw new \RuntimeException('Original learning Config base changed');
            }
            $proof = self::preflight($projection, $current, 'strategies', $model);
            if ($proof['snapshot'] !== $proof['candidate'] || $proof['candidate'] === $base) {
                throw new \RuntimeException('Original learning Config projection changed');
            }
            $digest = self::configSaveWitness($plan, $planSha, $base, $proof['candidate']);
            $reply = $joined($mode, hash('sha256', $digest . "\0" . $base));
            $allowed = match ($action) {
                'running-learning-prepare' => [$hasQueue ? 'installed' : 'claimed'],
                'running-learning-launch' => ['launched'],
                'running-learning-abort' => $hasQueue ? ['closing','restored'] : ['restored'],
            };
            if (!in_array($reply['result'] ?? null, $allowed, true) ||
                $reply !== ['result'=>$reply['result'], 'id'=>$id] ||
                VoiceSettingsSnapshot::digest($factory()->getNodes()) !== $base) {
                throw new \RuntimeException('Original learning step requires recovery');
            }
            return $reply;
        } finally {
            $config->unlock();
        }
    }

    /** Reuse the sole original Config writer for managed Apply.
     * A future qualified learning caller must retain its borrowed P2a
     * stream across write, begin, native save and fresh-lock confirm.
     * This adapter is not admission: the current native argv route does
     * not accept a queue for managed-apply, and the original child must
     * independently authorize every physical checkpoint.
     */
    private static function persistManagedApply(array $plan, string $planSha,
        string $id, object $config, callable $factory, callable $joined, $queueStream = null): array
    {
        $modelPlan = self::managedModelPlan($plan);
        if ($queueStream !== null) {
            $fields = $modelPlan['changed_fields'] ?? null;
            $candidate = $modelPlan['candidate'] ?? null;
            if (!is_resource($queueStream) || ($modelPlan['result'] ?? null) !== 'prepared' ||
                ($modelPlan['page'] ?? null) !== 'strategies' || !is_array($candidate) ||
                ($candidate['general']['enabled'] ?? null) !== '1' ||
                VoiceModelValues::text($candidate['hostlist']['mode'] ?? '') !== 'auto' ||
                !is_array($fields) || !array_is_list($fields) || $fields === [] || count($fields) > 2 ||
                !is_string($modelPlan['dependencies'] ?? null) ||
                !preg_match('/^[a-f0-9]{64}$/D', $modelPlan['dependencies']) ||
                hash_equals($modelPlan['dependencies'], VoiceSettingsSnapshot::digest($candidate))) {
                throw new \RuntimeException('Unqualified managed learning Config plan');
            }
            $seen = [];
            foreach ($fields as $field) {
                if (!in_array($field, ['hostlist.youtubedomains', 'hostlist.userdomains'], true) ||
                    isset($seen[$field])) {
                    throw new \RuntimeException('Unqualified managed learning Config field');
                }
                $seen[$field] = true;
            }
        }
        return SharedConfigCommit::persist($modelPlan, $plan['page'], $config, $factory,
            static function (string $base, string $candidate) use ($plan, $planSha, $id, $joined, $queueStream): bool {
                $witness = self::configSaveWitness($plan, $planSha, $base, $candidate);
                if ($joined('write-managed-handoff-locked', $witness, $queueStream)
                    !== ['result'=>'managed-writing', 'id'=>$id]) {
                    throw new \RuntimeException('Original managed write outcome uncertain');
                }
                return $joined('begin-managed-config-save-locked', $witness, $queueStream)
                    === ['result'=>'managed-config-saving', 'id'=>$id];
            },
            static function (string $snapshot) use ($plan, $planSha, $id, $joined, $queueStream): bool {
                $witness = self::configSaveWitness($plan, $planSha, $plan['dependencies'], $snapshot);
                return $joined('confirm-managed-config-save-locked', $witness, $queueStream)
                    === ['result'=>'committed', 'id'=>$id];
            });
    }

    /** Original Config lock across one unchanged STOPPED Remove trial.
     * The joined FD4 child independently requires the original durable
     * Remove checkpoint; this method grants no physical authority.
     */
    private static function runStoppedRemoveWithoutSave(
        object $config, array $plan, callable $readCurrent, callable $attest
    ): array {
        if (($plan['page'] ?? null) !== 'strategies' ||
            ($plan['changed_fields'] ?? null) !== [] ||
            array_key_exists('found_intent', $plan) || array_key_exists('found_batch', $plan)) {
            throw new \RuntimeException('Original unchanged Remove plan refused');
        }
        $config->lock();
        try {
            $observe = static fn(): array => self::classifyOrdinaryConfigImage($plan, $readCurrent());
            $image = $observe();
            if ($image['image'] !== 'base-equals-candidate' || $image['enabled'] !== '1' ||
                $observe() !== $image) {
                throw new \RuntimeException('Original unchanged Remove Config refused');
            }
            $digest = $image['snapshot'];
            if (!$attest('begin-managed-config-save-locked', $digest, $digest, 'activated') ||
                $observe() !== $image ||
                !$attest('confirm-managed-config-save-locked', $digest, $digest, 'committed') ||
                $observe() !== $image) {
                throw new \RuntimeException('Original unchanged Remove outcome uncertain');
            }
            // No SharedConfigCommit::persist, Config::save or Model write.
            return ['result'=>'unchanged', 'saved'=>false, 'applied'=>false,
                'snapshot'=>$digest, 'change_count'=>0];
        } finally {
            $config->unlock();
        }
    }

    /** Read actual unchanged Config under its original lock. Only the
     * private joined Remove child may close the old physical lineage.
     * No model mutation or Config::save, including on retry.
     */
    private static function runInertRemoveRecoveryWithoutSave(
        object $config, array $plan, callable $readCurrent, callable $restore
    ): array {
        if (($plan['page'] ?? null) !== 'strategies' ||
            ($plan['changed_fields'] ?? null) !== [] ||
            array_key_exists('found_intent', $plan) || array_key_exists('found_batch', $plan)) {
            throw new \RuntimeException('Original Remove recovery plan refused');
        }
        $config->lock();
        try {
            $observe = static fn(): array => self::classifyOrdinaryConfigImage($plan, $readCurrent());
            $image = $observe();
            if ($image['image'] !== 'base-equals-candidate' || $image['enabled'] !== '1' ||
                $observe() !== $image) {
                throw new \RuntimeException('Original Remove recovery Config refused');
            }
            $reply = $restore($image['snapshot']);
            if ($reply !== true || $observe() !== $image) {
                throw new \RuntimeException('Original Remove recovery outcome uncertain');
            }
            return ['result'=>'restored', 'snapshot'=>$image['snapshot']];
        } finally {
            $config->unlock();
        }
    }

    /** The saved Config cannot be labelled pre-save if output encoding fails. */
    public static function postSaveReceipt(array $result): string
    {
        try {
            return json_encode(
                $result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES
            ) . "\n";
        } catch (\Throwable $error) {
            throw new SharedConfigSaveUncertain(
                'Native saved Config receipt encoding requires review', 0, $error
            );
        }
    }

    /**
     * Read the native persisted Auto Restart preference under the SAME
     * original FD9 and short standard OPNsense Config lock, without saving.
     * This is a scheduler gate, never a second Config writer.
     */
    public static function autoRestartPreference(): string
    {
        if (PHP_OS_FAMILY !== 'BSD' ||
            SharedApplyLifecycleLock::effectiveUid() !== 0) {
            throw new \RuntimeException('Native root scheduler owner required');
        }
        SharedApplyLifecycleLock::assertHeld();
        require_once('script/load_phalcon.php');
        $config = \OPNsense\Core\Config::getInstance();
        $config->lock();
        try {
            $model = new \OPNsense\Zapret\Zapret();
            // OptionField::getNodeData() (and thus getNodes()) is a GUI
            // options/selected map, NOT the saved enum. The stock OPNsense
            // getNodeContent() reads the exact underlying field values.
            $nodes = $model->getNodeContent();
            $general = $nodes['general'] ?? null;
            if (!is_array($general)) {
                throw new \RuntimeException('Native general Config unavailable');
            }
            $enabled = (string)($general['enabled'] ?? '');
            $interval = (string)($general['autorestart'] ?? 'off');
            if (!in_array($enabled, ['0', '1'], true) ||
                !in_array($interval, ['off', 'hourly', 'daily', 'weekly', 'monthly'], true)) {
                throw new \RuntimeException('Invalid native Auto Restart preference');
            }
            return $enabled . ':' . $interval;
        } finally {
            $config->unlock();
        }
    }

    /** STOPPED capture or cold completion: original FD9, optional borrowed P2a, native Config. */
    private static function labStoppedCapture(array $argv): int
    {
        $nonauto = in_array($argv[1], ['lab-nonauto-stopped-capture', 'lab-nonauto-stopped-complete',
            'lab-nonauto-running-capture', 'lab-nonauto-stopped-observe', 'lab-nonauto-running-observe'], true);
        $complete = in_array($argv[1], ['lab-pristine-stopped-complete', 'lab-nonauto-stopped-complete'], true);
        $pristine = in_array($argv[1], ['lab-pristine-stopped-capture', 'lab-pristine-stopped-complete'], true);
        if (count($argv) !== ($pristine ? 4 : 8) ||
            !in_array($argv[2], ['automated', 'circular'], true) ||
            !preg_match('/^job\.[A-Za-z0-9]{4,40}$/D', $argv[3]) ||
            (!$pristine && (!preg_match('/^[a-f0-9]{32}$/D', $argv[4]) ||
            !preg_match('/^[a-f0-9]{64}$/D', $argv[5]) ||
            !preg_match('/^[a-f0-9]{64}$/D', $argv[6]) ||
            (!( $nonauto && $argv[7] === '0') && !preg_match('/^[1-9][0-9]{0,3}$/D', $argv[7]))))) {
            return 64;
        }
        $queue = null;
        try {
            SharedApplyLifecycleLock::assertHeld();
            if (!$pristine && !($nonauto && $argv[7] === '0')) {
                $queue = self::openOriginalFoundQueue((int)$argv[7]);
            }
            self::requireReadableConfig();
            require_once('script/load_phalcon.php');
            $config = \OPNsense\Core\Config::getInstance();
            $config->lock();
            try {
                self::requireReadableConfig();
                $reflection = new \ReflectionObject($config);
                $handle = $reflection->getProperty('config_file_handle')->getValue($config);
                $fd9 = @fopen('php://fd/9', 'rb');
                if (!is_resource($handle) || !is_resource($fd9) ||
                    $reflection->getProperty('config_file')->getValue($config) !== '/conf/config.xml') {
                    throw new \RuntimeException('Original Lab Config descriptors missing');
                }
                $pipes = [];
                $command = [
                    '/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh',
                    '/usr/local/opnsense/scripts/OPNsense/Zapret/backend/strategy_lab_durable.py',
                    $nonauto ? ([
                        'lab-nonauto-stopped-capture' => 'capture-nonauto-stopped-locked',
                        'lab-nonauto-running-capture' => 'capture-nonauto-running-locked',
                        'lab-nonauto-stopped-observe' => 'observe-nonauto-stopped-locked',
                        'lab-nonauto-running-observe' => 'observe-nonauto-running-locked',
                        'lab-nonauto-stopped-complete' => 'complete-cold-nonauto-locked'
                    ][$argv[1]]) :
                        ($complete ? 'complete-cold-pristine-locked' :
                        ($pristine ? 'capture-pristine-stopped-locked' :
                            ($argv[1] === 'lab-bound-running-capture' ? 'capture-bound-running-locked' : 'capture-bound-stopped-locked'))),
                    $argv[2], $argv[3]
                ];
                $descriptors = [0=>['file','/dev/null','r'], 1=>['pipe','w'],
                    2=>['file','/dev/null','a'], 4=>$handle, 9=>$fd9];
                if (!$pristine) {
                    array_push($command, $argv[4], $argv[5], $argv[6]);
                    if (is_resource($queue)) {
                        $descriptors[3] = $queue;
                    }
                }
                if ($nonauto) {
                    $planSha = null;
                    $plan = self::readPlan($argv[4], self::ROOT, 0, $planSha);
                    $saved = self::saved($plan, (new \OPNsense\Zapret\Zapret())->getNodes());
                    array_push($command, $saved['snapshot'], is_resource($queue) ? '3' : '0');
                }
                $proc = @proc_open($command, $descriptors, $pipes, null,
                    ['LC_ALL'=>'C', 'PATH'=>'/usr/bin:/bin:/usr/local/bin']);
                if (!is_resource($proc)) {
                    throw new \RuntimeException('Original Lab capture child unavailable');
                }
                [$output, $failed, $code] = self::joinOrdinaryRestoreChild($proc, $pipes, 120.0);
                self::requireReadableConfig();
                SharedApplyLifecycleLock::assertHeld();
                if ($nonauto) {
                    $afterSha = null;
                    if (self::readPlan($argv[4], self::ROOT, 0, $afterSha) !== $plan ||
                        $afterSha !== $planSha ||
                        self::saved($plan, (new \OPNsense\Zapret\Zapret())->getNodes()) !== $saved) {
                        throw new \RuntimeException('Original Lab saved owner changed');
                    }
                }
                if ($pristine && !$complete && !$failed && $code === 3 && $output === '') {
                    return 3; // Explicit unselected scope before any publication.
                }
                if ($failed || $code !== 0 || $output === '') {
                    throw new \RuntimeException('Original Lab capture outcome refused');
                }
            } finally {
                $config->unlock();
            }
            echo $output;
            return 0;
        } catch (\Throwable $error) {
            fwrite(STDERR, "ERROR: original Lab capture unverified\n");
            return 69;
        } finally {
            if (is_resource($queue)) {
                fclose($queue);
            }
        }
    }

    public static function main(array $argv): int
    {
        if (in_array(($argv[1] ?? ''), ['lab-bound-stopped-capture', 'lab-bound-running-capture', 'lab-pristine-stopped-capture', 'lab-pristine-stopped-complete',
            'lab-nonauto-stopped-capture', 'lab-nonauto-stopped-complete',
            'lab-nonauto-running-capture', 'lab-nonauto-stopped-observe', 'lab-nonauto-running-observe'], true)) {
            return self::labStoppedCapture($argv);
        }
        if (count($argv) === 2 && $argv[1] === 'auto-restart') {
            try {
                echo self::autoRestartPreference(), "\n";
                return 0;
            } catch (\Throwable $error) {
                fwrite(STDERR, "ERROR: original native Auto Restart Config unavailable\n");
                return 69;
            }
        }
        $action = $argv[1] ?? '';
        $learningStep = isset(self::LEARNING_STEPS[$action]);
        $savedStart = in_array($action, ['saved-start-locked-preflight', 'saved-start-locked-execute', 'saved-start-locked-reconcile'], true);
        $changedAuto = in_array($action, ['changed-auto-apply','changed-auto-recover'], true);
        $savedStartAttempted = false;
        $foundActions = ['found-cold', 'found-recover-prepared', 'found-save', 'found-bound-save', 'found-bound-finish', 'found-bound-recover', 'found-recover',
            'found-runtime-activating', 'found-runtime-activated', 'found-runtime-config-saved',
            'found-runtime-epoch-finalizing', 'found-runtime-committed'];
        $found = in_array($action, $foundActions, true);
        $queueFd = null;
        // Explicit internal predecessor selector. Never switch from a refused
        // RUNNING transition to STOPPED or accept an inherited queue here.
        $stoppedBound = ($action === 'found-bound-save' && count($argv) === 6 &&
            $argv[4] === '1' && $argv[5] === '--stopped-predecessor');
        $queueSave = ($action === 'found-bound-save' && count($argv) === 6 &&
            preg_match('/^--queue-fd=([1-9][0-9]{0,3})$/D',
                (string)$argv[5], $matches) === 1);
        $queueOther = (($learningStep || in_array($action, ['found-recover', 'found-bound-finish', 'found-bound-recover',
                'ordinary-restore-finish', 'managed-save-recover',
                'ordinary-first-recover', 'ordinary-first-archive', 'first-enabled-apply',
                'saved-start-locked-preflight', 'saved-start-locked-execute', 'saved-start-locked-reconcile',
                'stopped-bound-apply', 'stopped-bound-recover', 'inert-remove-recover', 'auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-trial-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback', 'running-bound-apply', 'running-bound-recover',
                'changed-auto-apply','changed-auto-recover'], true)) &&
            count($argv) === 5 &&
            preg_match('/^--queue-fd=([1-9][0-9]{0,3})$/D',
                (string)$argv[4], $matches) === 1);
        $retryRecover = $action === 'ordinary-first-retry-recover';
        $retry = $action === 'ordinary-first-retry' || $retryRecover;
        $queueRetry = $retry && count($argv) === 6 &&
            preg_match('/^--queue-fd=([1-9][0-9]{0,3})$/D', (string)$argv[4], $matches) === 1 &&
            preg_match('/^[a-f0-9]{32}$/D', (string)$argv[5]) === 1 && $argv[5] !== $argv[2];
        if ($queueSave || $queueOther || $queueRetry) {
            $queueFd = (int)$matches[1];
        }
        $expectedCount = ($queueSave || $queueRetry || $stoppedBound) ? 6 :
            ((in_array($action, ['found-save', 'found-bound-save'], true) ||
                $queueOther) ? 5 : 4);
        // The outer trial and learning steps borrow dynamically numbered OFDs.
        // openOriginalFoundQueue verifies it; originalLockedFileEvidence
        // maps the same stream to the locked Python child's fixed FD3.
        if (($action === 'auto-remove-trial-join' &&
                (!$queueOther || $queueFd < 3 || $queueFd > 1024 || $queueFd === 9)) ||
            ((in_array($action, ['saved-start-locked-execute', 'saved-start-locked-reconcile', 'auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback'], true) || $changedAuto) && (!$queueOther || $queueFd !== 3)) ||
            ($learningStep && (($action === 'running-learning-launch' && !$queueOther) ||
                ($queueOther && ($queueFd < 3 || $queueFd > 1024 || $queueFd === 9)))) ||
            ($changedAuto && $argv[3] !== 'strategies') ||
            ($retry && (!$queueRetry || $argv[3] !== 'strategies')) || count($argv) !== $expectedCount ||
            (!$learningStep && !in_array($action, ['preflight', 'save', 'saved', 'managed-save', 'managed-apply', 'first-disabled-apply', 'first-enabled-apply', 'running-bound-apply', 'running-bound-recover', 'stopped-bound-apply', 'stopped-bound-recover', 'inert-remove-recover', 'auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-trial-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback',
                'ordinary-cold', 'ordinary-restore-finish', 'ordinary-first-recover', 'ordinary-first-archive', 'ordinary-first-retry', 'ordinary-first-retry-recover', 'managed-save-recover',
                'saved-start-locked-preflight', 'saved-start-locked-execute', 'saved-start-locked-reconcile', 'changed-auto-apply','changed-auto-recover', ...$foundActions], true)) ||
            !in_array($argv[3], self::nativeConfigActionPages($action, $found, $savedStart), true)) {
            fwrite(STDERR, "usage: shared_apply_config.php preflight|save ID voice|strategies\n");
            return 64;
        }
        $queueStream = null;
        try {
            if (PHP_OS_FAMILY !== 'BSD' || SharedApplyLifecycleLock::effectiveUid() !== 0) {
                throw new \RuntimeException('Root OPNsense native Config required');
            }
            SharedApplyLifecycleLock::assertHeld();
            $planRoot = self::ROOT;
            $archive = $action === 'ordinary-first-archive';
            if ($retry) {
                $queueStream = self::openOriginalFoundQueue($queueFd,
                    '/var/db/zapret2/shared-aborted-first/' . $argv[5] . '/producer-parent/producer/worker.lock');
                if ($retryRecover && @lstat(self::ROOT . '/' . $argv[2]) === false) {
                    $planRoot = '/var/db/zapret2/shared-aborted-first/' . $argv[2] . '/work';
                }
            } elseif ($archive) {
                if ($queueFd === null || !preg_match('/^[a-f0-9]{32}$/D', $argv[2])) {
                    throw new \RuntimeException('Original archive scope required');
                }
                $historical = '/var/db/zapret2/shared-aborted-first/' . $argv[2];
                // Select only the fixed original/archive paths. The FD4
                // child independently proves the unique prefix and full WAL.
                $planRoot = @lstat(self::ROOT . '/' . $argv[2]) !== false
                    ? self::ROOT : $historical . '/work';
                $lockPath = @lstat('/var/db/zapret2-auto-detect') !== false
                    ? '/var/db/zapret2-auto-detect/worker.lock'
                    : $historical . '/producer-parent/producer/worker.lock';
                $queueStream = self::openOriginalFoundQueue($queueFd, $lockPath);
            } elseif ($queueFd !== null) {
                $queueStream = self::openOriginalFoundQueue($queueFd);
            }
            if ($learningStep || $retry || $archive || $found || $savedStart || $changedAuto || in_array($action, ['ordinary-cold', 'ordinary-restore-finish', 'ordinary-first-recover',
                'save', 'saved', 'managed-save', 'managed-save-recover', 'managed-apply',
                'first-disabled-apply', 'first-enabled-apply', 'running-bound-apply', 'running-bound-recover', 'stopped-bound-apply', 'stopped-bound-recover', 'inert-remove-recover', 'auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-trial-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback'], true)) {
                // Core may repair unreadable Config from a backup on load.
                // A recovery reader must not trigger such implicit mutation.
                self::requireReadableConfig();
            }
            require_once('script/load_phalcon.php');
            $planSha = null;
            $plan = self::readPlan($argv[2], $planRoot, 0, $planSha);
            if ($plan['page'] !== $argv[3]) {
                throw new \InvalidArgumentException('Stored native Apply page differs from request');
            }
            $config = \OPNsense\Core\Config::getInstance();
            $factory = static fn() => new \OPNsense\Zapret\Zapret();
            if ($learningStep) {
                if ($action === 'running-learning-prepare' &&
                    ((@fstat(STDIN)['mode'] ?? 0) & 0170000) !== 0010000) {
                    throw new \RuntimeException('Original learning FIFO required');
                }
                $id = $argv[2];
                $result = self::runRunningLearningStep($action, $plan, $planSha, $id, $config, $factory,
                    static fn(string $mode, string $proof): array => self::originalLockedFileEvidence(
                        $config, $id, $mode, $proof, null, null, $queueStream), is_resource($queueStream));
                $receipt = json_encode($result, JSON_THROW_ON_ERROR) . "\n";
                return fwrite(STDOUT, $receipt) === strlen($receipt) ? 0 : 70;
            }
            if (in_array($action, ['found-save', 'found-bound-save'], true)) {
                $bound = $action === 'found-bound-save';
                if ($bound) {
                    // Internal FD9-only checkpoint, not configd/GUI or
                    // terminal promotion. An optional inherited P2a comes
                    // ONLY from original outer FD9 BEFORE native Config.
                    $source = @fstat(STDIN);
                    if (!in_array($argv[4], ['0', '1'], true) ||
                        ($plan['candidate']['general']['enabled'] ?? null) !== $argv[4] ||
                        ($argv[4] === '1' && $queueStream !== null) ||
                        !is_array($source) || ($source['mode'] & 0170000) !== 0010000) {
                        throw new \RuntimeException('Original bound Found scope refused');
                    }
                }
                if (!in_array($argv[4], ['0', '1'], true) ||
                    ($argv[4] === '1' &&
                     (string)($plan['candidate']['general']['enabled'] ?? '') !== '1')) {
                    throw new \InvalidArgumentException('Invalid planned found runtime mode');
                }
                $result = self::saveFoundNative(
                    $plan, $argv[2], $argv[4], $config, $factory,
                    $bound, $queueStream, $stoppedBound);
                $receipt = self::postSaveReceipt($result);
                if (fwrite(STDOUT, $receipt) !== strlen($receipt)) {
                    throw new SharedConfigSaveUncertain('Original Found save receipt unavailable');
                }
                return 0;
            }
            if ($argv[1] === 'found-cold') {
                $joint = self::inspectFoundColdNative(
                    $plan, $argv[2], $config, $factory);
                echo json_encode($joint, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if ($argv[1] === 'found-recover-prepared') {
                $receipt = self::recoverFoundPreparedNative(
                    $plan, $argv[2], $config, $factory);
                echo json_encode($receipt, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if ($found) {
                echo self::postSaveReceipt(self::foundPhaseNative(
                    $action, $argv[2], $config, $factory, $queueStream
                ));
                return 0;
            }
            if ($retry) {
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $model = $factory();
                    $fresh = $model->getNodes();
                    $image = self::classifyOrdinaryConfigImage($plan, $fresh);
                    $preview = self::preflight($plan, $fresh, 'strategies', $model);
                    $sha = null;
                    if ($image['image'] !== 'base-image' || $image['enabled'] !== '0' ||
                        $preview['enabled'] !== '1' || $preview['snapshot'] !== $image['candidate'] ||
                        !in_array('general.enabled', $plan['changed_fields'], true) ||
                        self::readPlan($argv[2], $planRoot, 0, $sha) !== $plan || $sha !== $planSha ||
                        self::classifyOrdinaryConfigImage($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original retry Config image changed');
                    }
                    $digest = self::configSaveWitness($plan, $planSha, $image['base'], $image['candidate']);
                    $reply = self::originalLockedFileEvidence($config, $argv[2],
                        $retryRecover ? 'recover-first-retry-prepared-locked' : 'prepare-first-retry-locked',
                        hash('sha256', $digest . "\0" . $image['snapshot']),
                        null, null, $queueStream);
                    $sha = null;
                    $result = $retryRecover ? 'original-first-retry-restored' : 'original-first-retry-prepared';
                    $afterRoot = $retryRecover ? '/var/db/zapret2/shared-aborted-first/' . $argv[2] . '/work' : self::ROOT;
                    if ($reply !== ['result'=>$result, 'id'=>$argv[2]] ||
                        self::readPlan($argv[2], $afterRoot, 0, $sha) !== $plan || $sha !== $planSha ||
                        self::classifyOrdinaryConfigImage($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original retry PREPARED receipt changed');
                    }
                    self::requireReadableConfig();
                } finally {
                    $config->unlock();
                }
                echo json_encode($reply, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if ($archive) {
                // Preserve the saved base under the only native Config lock.
                // The joined original FD9/P2a child moves only the canceled
                // zero-cut artifacts. No Config::save and no WAL advance.
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $image = self::classifyOrdinaryConfigImage($plan, $factory()->getNodes());
                    $sha = null;
                    if ($image['image'] !== 'base-image' || $image['enabled'] !== '0' ||
                        self::readPlan($argv[2], $planRoot, 0, $sha) !== $plan || $sha !== $planSha ||
                        self::classifyOrdinaryConfigImage($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original archive base image changed');
                    }
                    $planWitness = self::configSaveWitness($plan, $planSha, $image['base'], $image['candidate']);
                    $witness = hash('sha256', $planWitness . "\0" . $image['snapshot']);
                    $reply = self::originalLockedFileEvidence($config, $argv[2],
                        'archive-first-restored-locked', $witness, null, null, $queueStream);
                    $sha = null;
                    if ($reply !== ['result'=>'original-first-restored-archived', 'id'=>$argv[2]] ||
                        self::readPlan($argv[2], $historical . '/work', 0, $sha) !== $plan || $sha !== $planSha ||
                        self::classifyOrdinaryConfigImage($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original archive receipt changed');
                    }
                    self::requireReadableConfig();
                } finally {
                    $config->unlock();
                }
                echo json_encode($reply, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if ($changedAuto) {
                if ($plan['page'] !== 'strategies' || $plan['changed_fields'] !== ['general.autorestart'] ||
                    array_key_exists('found_intent',$plan) || array_key_exists('found_batch',$plan) ||
                    ($plan['candidate']['general']['enabled'] ?? null) !== '1' ||
                    !in_array($plan['candidate']['general']['autorestart'] ?? null,
                        ['off','hourly','daily','weekly','monthly'],true)) {
                    throw new \RuntimeException('Original changed Auto plan refused');
                }
                if ($action === 'changed-auto-recover') {
                    $config->lock();
                    try {
                        self::requireReadableConfig();
                        $image = self::classifyOrdinaryConfigImage($plan,$factory()->getNodes());
                        $sha = null;
                        if (!in_array($image['image'],['base-image','candidate-image'],true) ||
                            $image['enabled'] !== '1' ||
                            self::readPlan($argv[2],self::ROOT,0,$sha) !== $plan || $sha !== $planSha) {
                            throw new \RuntimeException('Original changed Auto recovery image refused');
                        }
                        $digest = self::configSaveWitness($plan,$planSha,$image['base'],$image['candidate']);
                        $reply = self::originalLockedFileEvidence($config,$argv[2],'recover-changed-auto-config-locked',
                            hash('sha256',$digest . "\0" . $image['snapshot']),null,null,$queueStream);
                        $expected = $image['image'] === 'candidate-image' ? 'committed' : 'restored';
                        if ($reply !== ['result'=>$expected,'id'=>$argv[2]] ||
                            self::classifyOrdinaryConfigImage($plan,$factory()->getNodes()) !== $image) {
                            throw new \RuntimeException('Original changed Auto recovery receipt changed');
                        }
                        self::requireReadableConfig();
                    } finally {
                        $config->unlock();
                    }
                    echo json_encode($reply,JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                    return 0;
                }
                // Sole original Config writer; pre-save and post-save children
                // borrow FD9/P2a/FD4, never acquire a new lock or save again.
                $id = $argv[2];
                $result = SharedConfigCommit::persist($plan,'strategies',$config,$factory,
                    static function(string $base,string $candidate) use ($config,$id,$plan,$planSha,$queueStream): bool {
                        $digest = self::configSaveWitness($plan,$planSha,$base,$candidate);
                        return self::originalLockedFileEvidence($config,$id,'write-changed-auto-handoff-locked',
                            $digest,null,null,$queueStream) === ['result'=>'activated','id'=>$id];
                    },
                    static function(string $snapshot) use ($config,$id,$plan,$planSha,$queueStream): bool {
                        self::requireReadableConfig();
                        $digest = self::configSaveWitness($plan,$planSha,$plan['dependencies'],$snapshot);
                        return self::originalLockedFileEvidence($config,$id,'confirm-changed-auto-config-locked',
                            hash('sha256',$digest . "\0" . $snapshot),null,null,$queueStream) === ['result'=>'committed','id'=>$id];
                    });
                $receipt = self::postSaveReceipt($result);
                if (fwrite(STDOUT,$receipt) !== strlen($receipt)) {
                    throw new SharedConfigSaveUncertain('Original changed Auto receipt uncertain');
                }
                return 0;
            }
            if (in_array($action, ['inert-remove-recover','auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-trial-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback'], true)) {
                $verifyOnly = $action === 'auto-remove-verify-restored';
                $treeOnly = $action === 'auto-remove-restore-tree';
                $joinedRecovery = $action === 'auto-remove-recovery-join';
                $joinedTrial = $action === 'auto-remove-trial-join';
                $coldRetry = $action === 'auto-remove-cold-retry';
                $pristine = $action === 'auto-remove-pristine-rollback';
                $mode = $pristine ? 'rollback-auto-remove-pristine-locked' :
                    ($coldRetry ? 'transfer-auto-remove-cold-retry-locked' :
                    ($joinedTrial ? 'execute-auto-remove-trial-locked' :
                    ($joinedRecovery ? 'resume-auto-remove-joined-locked' :
                    ($verifyOnly ? 'verify-auto-remove-restored-locked' :
                    ($treeOnly ? 'install-auto-remove-restore-locked' : 'recover-inert-remove-locked')))));
                $expected = $coldRetry ? 'auto-remove-cold-prepared' :
                    ($joinedTrial ? 'auto-remove-trial-committed' :
                    ($joinedRecovery ? 'auto-remove-recovery-complete' :
                    ($verifyOnly ? 'resources-qualified' : ($treeOnly ? 'resources-restored' : 'restored'))));
                // Refuse the wrong context before acquiring Config. The
                // child independently proves the resource intent and FD9.
                self::originalLockedChildEnvironment($mode);
                $id = $argv[2];
                $readCurrent = static function () use ($id, $plan, $planSha, $factory): array {
                    self::requireReadableConfig();
                    $sha = null;
                    if (self::readPlan($id, self::ROOT, 0, $sha) !== $plan || $sha !== $planSha) {
                        throw new \RuntimeException('Original Remove recovery plan changed');
                    }
                    return $factory()->getNodes();
                };
                $restore = static function (string $snapshot) use ($config, $id, $plan, $planSha, $queueStream, $mode, $expected, $joinedRecovery, $joinedTrial, $coldRetry, $pristine): bool {
                    // The joined successor uses the saved model digest, not
                    // the earlier tree-restoration composite plan witness.
                    $digest = ($joinedRecovery || $joinedTrial || $coldRetry || $pristine) ? $snapshot : hash('sha256',
                        self::configSaveWitness($plan, $planSha, $snapshot, $snapshot) . "\0" . $snapshot);
                    return self::originalLockedFileEvidence($config, $id, $mode,
                        $digest, null, null, $queueStream)
                        === ['result'=>$expected, 'id'=>$id];
                };
                // The original helper only classifies/locks the unchanged
                // Config; it does not write a WAL or save Config. For Auto
                // the tree child returns resources-restored, NOT terminal RESTORED.
                // The joined successor returns only after actual terminal/resource proof.
                self::runInertRemoveRecoveryWithoutSave($config, $plan, $readCurrent, $restore);
                echo json_encode(['result'=>$expected, 'id'=>$id],
                    JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if (in_array($action, ['running-bound-recover', 'stopped-bound-recover'], true)) {
                $stoppedRecovery = $action === 'stopped-bound-recover';
                // Observe actual saved Config under the original lock, never
                // call Config::save again. Keep the full sealed P1 plan.
                $classify = $stoppedRecovery
                    ? static fn(array $p, array $m): array => self::classifyManagedConfigImage($p, $m)
                    : static fn(array $p, array $m): array => self::classifyRunningBoundConfigImage($p, $m);
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $image = $classify($plan, $factory()->getNodes());
                    $sha = null;
                    $unchanged = !$stoppedRecovery && $image['image'] === 'base-equals-candidate' &&
                        $image['enabled'] === '1' && $plan['changed_fields'] === [];
                    if ((!$unchanged && !in_array($image['image'], ['base-image', 'candidate-image'], true)) ||
                        self::readPlan($argv[2], self::ROOT, 0, $sha) !== $plan || $sha !== $planSha ||
                        $classify($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original RUNNING recovery Config changed');
                    }
                    $digest = self::configSaveWitness($plan, $planSha, $image['base'], $image['candidate']);
                    $reply = self::originalLockedFileEvidence($config, $argv[2],
                        $stoppedRecovery ? 'recover-stopped-bound-config-locked' : 'recover-running-bound-config-locked',
                        hash('sha256', $digest . "\0" . $image['snapshot']),
                        null, null, $queueStream);
                    $expected = $image['image'] === 'candidate-image' ? 'committed' : 'restored';
                    if (($unchanged
                            ? !in_array($reply, [['result'=>'committed', 'id'=>$argv[2]],
                                                ['result'=>'restored', 'id'=>$argv[2]]], true)
                            : $reply !== ['result'=>$expected, 'id'=>$argv[2]]) ||
                        $classify($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original RUNNING recovery receipt changed');
                    }
                    self::requireReadableConfig();
                } finally {
                    $config->unlock();
                }
                echo json_encode($reply, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if (in_array($action, ['ordinary-restore-finish', 'managed-save-recover', 'ordinary-first-recover'], true)) {
                // The outer original FD9 caller borrowed P2a first if
                // necessary. Keep Config locked during the SAME WAL fsync.
                $recoverManaged = $action === 'managed-save-recover';
                $recoverFirst = $action === 'ordinary-first-recover';
                // Managed-writing recovery uses the existing ordinary restore
                // child; that child independently checks the original WAL
                // phase and P2 preimages. First/Voice remain strict ordinary.
                $classify = !$recoverFirst && $argv[3] === 'strategies'
                    ? static fn(array $p, array $m): array => self::classifyManagedConfigImage($p, $m)
                    : static fn(array $p, array $m): array => self::classifyOrdinaryConfigImage($p, $m);
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $image = $classify($plan, $factory()->getNodes());
                    $admitted = ($recoverManaged || $recoverFirst) ? ['base-image', 'candidate-image']
                        : ['base-image', 'base-equals-candidate'];
                    $recoverySha = null;
                    if (!in_array($image['image'], $admitted, true) ||
                        self::readPlan($argv[2], self::ROOT, 0, $recoverySha) !== $plan ||
                        (($recoverManaged || $recoverFirst) && $recoverySha !== $planSha) ||
                        $classify($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original ordinary restore Config changed');
                    }
                    $witness = $image['snapshot'];
                    $expected = 'original-bound-cold-restored';
                    if ($recoverManaged) {
                        $planWitness = self::configSaveWitness($plan, $planSha, $image['base'], $image['candidate']);
                        $witness = hash('sha256', $planWitness . "\0" . $image['snapshot']);
                        $expected = $image['image'] === 'candidate-image'
                            ? 'original-managed-config-committed' : 'original-managed-config-restored';
                    }
                    if ($recoverFirst) {
                        // The original FD4 child checks the pinned running owner
                        // and exact native kernel before any publication.
                        $planWitness = self::configSaveWitness($plan, $planSha, $image['base'], $image['candidate']);
                        $witness = hash('sha256', $planWitness . "\0" . $image['snapshot']);
                        if ($image['image'] === 'candidate-image') {
                            $expected = 'original-first-config-committed';
                        }
                    }
                    $reply = self::originalLockedFileEvidence(
                        $config, $argv[2], $recoverFirst ? 'recover-first-config-locked'
                            : ($recoverManaged ? 'recover-managed-config-locked'
                                : 'finish-ordinary-restore-locked'), $witness, null, null, $queueStream);
                    if ($reply !== ['result'=>$expected, 'id'=>$argv[2]] ||
                        $classify($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original ordinary restore receipt changed');
                    }
                    self::requireReadableConfig();
                } finally {
                    $config->unlock();
                }
                echo json_encode($reply, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if ($action === 'ordinary-cold') {
                // Internal original FD9 reader, not a configd action. The
                // caller checks the exact bound journal and both root pins.
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $result = self::classifyOrdinaryConfigImage($plan, $factory()->getNodes());
                    $again = self::classifyOrdinaryConfigImage($plan, $factory()->getNodes());
                    if ($again !== $result || self::readPlan($argv[2], self::ROOT, 0) !== $plan) {
                        throw new \RuntimeException('Original ordinary cold Config changed');
                    }
                    self::requireReadableConfig();
                    SharedApplyLifecycleLock::assertHeld();
                } finally {
                    $config->unlock();
                }
                echo json_encode($result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            if ($savedStart) {
                if ($queueFd !== 3 || !is_resource($queueStream) ||
                    $plan['page'] !== 'strategies' ||
                    ($plan['changed_fields'] ?? null) !== []) {
                    throw new \RuntimeException('Original saved Start queue/plan scope refused');
                }
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $model = $factory();
                    $first = self::preflight($plan, $model->getNodes(), 'strategies', $model);
                    if (($first['result'] ?? null) !== 'prepared' ||
                        ($first['enabled'] ?? null) !== '1' ||
                        ($first['fields'] ?? null) !== [] ||
                        ($first['base'] ?? null) !== ($first['candidate'] ?? null) ||
                        ($first['snapshot'] ?? null) !== $first['candidate']) {
                        throw new \RuntimeException('Original saved Start Config image changed');
                    }
                    // Keep original Config locked until the joined native
                    // coordinator returns after terminal WAL proof. No save.
                    $savedStartAttempted = $action === 'saved-start-locked-execute';
                    $reconcileSaved = $action === 'saved-start-locked-reconcile';
                    $mode = $reconcileSaved ? 'reconcile-saved-auto-running-locked' :
                        ($savedStartAttempted ? 'execute-saved-start-locked' : 'attest-saved-start-locked');
                    $expectedResult = $reconcileSaved ? 'committed' :
                        ($savedStartAttempted ? 'saved-start-committed' : 'saved-start-locked-attested');
                    $reply = self::originalLockedFileEvidence(
                        $config, $argv[2], $mode,
                        $first['snapshot'], null, null, $queueStream);
                    $again = $factory();
                    $restoredFailure = $savedStartAttempted &&
                        ($reply['result'] ?? null) === 'saved-start-restored-failure';
                    if ((!$restoredFailure && $reply !== ['result'=>$expectedResult, 'id'=>$argv[2]]) ||
                        self::preflight($plan, $again->getNodes(), 'strategies', $again) !== $first ||
                        self::readPlan($argv[2], self::ROOT, 0) !== $plan) {
                        throw new \RuntimeException('Original saved Start locked readback changed');
                    }
                    self::requireReadableConfig();
                    if ($savedStartAttempted) {
                        // Only the completed original FD9/FD3/FD4 physical
                        // path may receive a canonical mutating result.
                        $reply['lifecycle_result'] = self::savedStartLifecycleResult(
                            $reply, $argv[2], $restoredFailure ? 70 : 0);
                    }
                } finally {
                    $config->unlock();
                }
                echo json_encode($reply, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return $restoredFailure ? 70 : 0;
            }
            if ($argv[1] === 'preflight' || $argv[1] === 'saved') {
                $config->lock();
                try {
                    $model = $factory();
                    $fresh = $model->getNodes();
                    $result = $argv[1] === 'preflight'
                        ? self::preflight($plan, $fresh, $argv[3], $model)
                        : self::saved($plan, $fresh);
                } finally {
                    $config->unlock();
                }
                echo json_encode($result, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), "\n";
                return 0;
            }
            $id = $argv[2];
            $page = $argv[3];
            $managedApply = $action === 'managed-apply';
            $runningBound = $action === 'running-bound-apply';
            $stoppedBound = $action === 'stopped-bound-apply';
            $firstDisabled = $action === 'first-disabled-apply';
            $firstEnabled = $action === 'first-enabled-apply';
            $attest = static function (string $mode, string $base, string $candidate, string $phase)
                use ($config, $id, $plan, $planSha, $firstDisabled, $firstEnabled, $runningBound, $stoppedBound, $queueStream): bool {
                // Hash the same parsed plan bytes and native Model snapshots on both sides of FD4.
                if ($mode === 'confirm-managed-config-save-locked') {
                    self::requireReadableConfig();
                }
                $digest = self::configSaveWitness($plan, $planSha, $base, $candidate);
                if ($stoppedBound && $mode === 'begin-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, 'write-stopped-bound-handoff-locked', $digest, null, null, $queueStream)
                        === ['result'=>'activated', 'id'=>$id];
                }
                if ($stoppedBound && $mode === 'confirm-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, 'confirm-stopped-bound-config-locked',
                        hash('sha256', $digest . "\0" . $candidate), null, null, $queueStream)
                        === ['result'=>'committed', 'id'=>$id];
                }
                if ($runningBound && $mode === 'begin-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, 'write-running-bound-handoff-locked', $digest, null, null, $queueStream)
                        === ['result'=>'activated', 'id'=>$id];
                }
                if ($runningBound && $mode === 'confirm-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, 'confirm-running-bound-config-locked',
                        hash('sha256', $digest . "\0" . $candidate), null, null, $queueStream)
                        === ['result'=>'committed', 'id'=>$id];
                }
                if (($firstDisabled || $firstEnabled) && $mode === 'begin-managed-config-save-locked') {
                    return self::originalLockedFileEvidence(
                        $config, $id, $firstEnabled ? 'write-first-enabled-handoff-locked'
                            : 'write-first-disabled-handoff-locked', $digest, null, null, $queueStream)
                        === ['result'=>($firstEnabled ? 'first-enabled-activated'
                            : 'first-disabled-activated'), 'id'=>$id];
                }
                if (($firstDisabled || $firstEnabled) && $mode === 'confirm-managed-config-save-locked') {
                    self::requireReadableConfig();
                    return self::originalLockedFileEvidence(
                        $config, $id, 'recover-first-config-locked',
                        hash('sha256', $digest . "\0" . $candidate), null, null, $queueStream)
                        === ['result'=>'original-first-config-committed', 'id'=>$id];
                }
                return self::originalLockedFileEvidence($config, $id, $mode, $digest) ===
                    ['result'=>$phase, 'id'=>$id];
            };
            if ($stoppedBound && getenv('EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL') === '1') {
                if (getenv('EXTRA_RESOURCES_SETUP_LOCK_OWNER') !== '1') {
                    throw new \RuntimeException('Original Remove setup owner required');
                }
                $readCurrent = static function () use ($id, $plan, $planSha, $factory): array {
                    self::requireReadableConfig();
                    $sha = null;
                    if (self::readPlan($id, self::ROOT, 0, $sha) !== $plan || $sha !== $planSha) {
                        throw new \RuntimeException('Original unchanged Remove plan changed');
                    }
                    return $factory()->getNodes();
                };
                $result = self::runStoppedRemoveWithoutSave($config, $plan, $readCurrent, $attest);
                $receipt = self::postSaveReceipt($result);
                if (fwrite(STDOUT, $receipt) !== strlen($receipt)) {
                    throw new SharedConfigSaveUncertain('Original unchanged Remove receipt uncertain');
                }
                return 0;
            }
            if ($runningBound && $plan['changed_fields'] === [] &&
                hash_equals($plan['dependencies'], VoiceSettingsSnapshot::digest($plan['candidate']))) {
                // Explicit unchanged Restart: the same original physical
                // WAL coordinator, but never invoke Config::save. Hold the
                // real Config lock across both child receipts.
                $config->lock();
                try {
                    self::requireReadableConfig();
                    $image = self::classifyManagedConfigImage($plan, $factory()->getNodes());
                    $sha = null;
                    if ($image['image'] !== 'base-equals-candidate' || $image['enabled'] !== '1' ||
                        self::readPlan($id, self::ROOT, 0, $sha) !== $plan || $sha !== $planSha) {
                        throw new \RuntimeException('Original unchanged Restart Config refused');
                    }
                    $digest = $image['snapshot'];
                    if (!$attest('begin-managed-config-save-locked', $digest, $digest, 'activated') ||
                        self::classifyManagedConfigImage($plan, $factory()->getNodes()) !== $image ||
                        !$attest('confirm-managed-config-save-locked', $digest, $digest, 'committed') ||
                        self::classifyManagedConfigImage($plan, $factory()->getNodes()) !== $image) {
                        throw new \RuntimeException('Original unchanged Restart outcome uncertain');
                    }
                    self::requireReadableConfig();
                    $result = ['result'=>'unchanged', 'saved'=>false, 'applied'=>false,
                        'snapshot'=>$digest, 'change_count'=>0];
                } finally {
                    $config->unlock();
                }
                $receipt = self::postSaveReceipt($result);
                if (fwrite(STDOUT, $receipt) !== strlen($receipt)) {
                    throw new SharedConfigSaveUncertain('Original unchanged Restart receipt uncertain');
                }
                return 0;
            }
            $managed = $action === 'managed-save' || $firstDisabled || $firstEnabled || $runningBound || $stoppedBound;
            if ($firstEnabled) { @fwrite(STDERR, "S10_FIRST_TRACE=D00\n"); }
            if ($stoppedBound) { @fwrite(STDERR, "S13_STOPPED_TRACE=PH00\n"); }
            $modelPlan = $runningBound ? self::runningBoundModelPlan($plan)
                : ($stoppedBound ? self::managedModelPlan($plan) : $plan);
            $result = $managedApply ? self::persistManagedApply($plan, $planSha, $id, $config, $factory,
                static function (string $mode, string $witness, $borrowed) use ($config, $id): array {
                    if ($mode === 'confirm-managed-config-save-locked') {
                        self::requireReadableConfig();
                    }
                    return self::originalLockedFileEvidence($config, $id, $mode, $witness, null, null, $borrowed);
                }, $queueStream) : SharedConfigCommit::persist($modelPlan, $page, $config, $factory,
                $managed
                    ? static fn(string $base, string $candidate): bool => $attest(
                        'begin-managed-config-save-locked', $base, $candidate, 'managed-config-saving')
                    : static fn(string $base, string $candidate): bool => $attest(
                        'attest-ordinary-save-locked', $base, $candidate, 'original-ordinary-save-verified'),
                $managed ? static fn(string $snapshot): bool => $attest(
                    'confirm-managed-config-save-locked', $plan['dependencies'], $snapshot, 'committed') : null
            );
            $receipt = self::postSaveReceipt($result);
            // Even a short response write is uncertain to the caller:
            // Config is already persisted and runtime must not be rolled back.
            if (fwrite(STDOUT, $receipt) !== strlen($receipt)) {
                throw new SharedConfigSaveUncertain(
                    'Native saved Config receipt could not be delivered'
                );
            }
            return 0;
        } catch (SharedConfigSaveUncertain $error) {
            if (in_array($action, ['managed-apply', 'managed-save-recover'], true)) {
                self::managedPhpRefusalTrace($error);
            }
            fwrite(STDERR, "ERROR: native shared Config save uncertain; retain recovery evidence\n");
            return 70;
        } catch (\Throwable $error) {
            if ($learningStep) {
                fwrite(STDERR, "ERROR: original RUNNING learning step requires journal review\n");
                return 70;
            }
            if ($changedAuto) {
                fwrite(STDERR, "ERROR: original changed Auto outcome requires journal review\n");
                return 70;
            }
            if ($savedStartAttempted) {
                fwrite(STDERR, "ERROR: original saved Start failed or outcome uncertain; inspect journal\n");
                return 70;
            }
            if (in_array($action, ['managed-apply', 'managed-save-recover', 'ordinary-first-recover', 'ordinary-first-archive', 'ordinary-first-retry', 'ordinary-first-retry-recover'], true)) {
                self::managedPhpRefusalTrace($error);
            }
            if (in_array($action, ['managed-save', 'managed-save-recover', 'managed-apply',
                    'first-disabled-apply', 'first-enabled-apply', 'running-bound-apply', 'running-bound-recover', 'stopped-bound-apply', 'stopped-bound-recover', 'inert-remove-recover', 'auto-remove-restore-tree', 'auto-remove-verify-restored', 'auto-remove-recovery-join', 'auto-remove-trial-join', 'auto-remove-cold-retry', 'auto-remove-pristine-rollback', 'ordinary-first-recover', 'ordinary-first-archive', 'ordinary-first-retry', 'ordinary-first-retry-recover', 'found-bound-finish', 'found-bound-recover'], true)) {
                // A joined child may have fsynced its phase before losing the receipt.
                fwrite(STDERR, "ERROR: original managed Config outcome requires journal review\n");
                return 70;
            }
            fwrite(STDERR, "ERROR: native shared Config refused before save: " .
                $error->getMessage() . "\n");
            return 69;
        } finally {
            if (is_resource($queueStream)) {
                fclose($queueStream);
            }
        }
    }
}

if (PHP_SAPI === 'cli' && isset($argv) &&
    realpath((string)($argv[0] ?? '')) === __FILE__) {
    exit(SharedApplyConfigWorker::main($argv));
}
