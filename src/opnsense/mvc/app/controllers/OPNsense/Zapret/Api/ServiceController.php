<?php

/**
 *    Copyright (C) 2026 Umur Gorur
 *    All rights reserved.
 *
 *    Redistribution and use in source and binary forms, with or without
 *    modification, are permitted provided that the following conditions are met:
 *
 *    1. Redistributions of source code must retain the above copyright notice,
 *       this list of conditions and the following disclaimer.
 *
 *    2. Redistributions in binary form must reproduce the above copyright
 *       notice, this list of conditions and the following disclaimer in the
 *       documentation and/or other materials provided with the distribution.
 *
 *    THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 *    INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 *    AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 *    AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 *    OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 *    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 *    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 *    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 *    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 *    POSSIBILITY OF SUCH DAMAGE.
 */

namespace OPNsense\Zapret\Api;

use OPNsense\Base\ApiMutableServiceControllerBase;
use OPNsense\Base\UserException;
use OPNsense\Core\Backend;

class ServiceController extends ApiMutableServiceControllerBase
{
    protected static $internalServiceClass = '\OPNsense\Zapret\Zapret';
    protected static $internalServiceTemplate = 'OPNsense/Zapret';
    protected static $internalServiceEnabled = 'general.enabled';
    protected static $internalServiceName = 'zapret';

    /** Localized GUI guard; original FD9 repeats the native WAN-first test. */
    public function startAction(): array
    {
        // Match Stop/Restart's POST-only lifecycle entrypoint BEFORE the
        // WAN preflight. A GET must not dispatch even a read-only configd
        // command, nor turn a non-mutating request into a WAN error.
        if (!$this->request->isPost()) {
            return ['response' => []];
        }
        try {
            $result = trim((string)(new Backend())->configdRun('zapret wan_preflight', false, 20));
        } catch (\Throwable $exception) {
            // A transport error is not evidence of missing WAN or a safe
            // native cause. Never expose raw backend exception text.
            throw new UserException(gettext('Saved WAN preflight is unavailable'),
                gettext('Zapret configuration error'));
        }
        if ($result === 'wan-required') {
            throw new UserException(gettext('Select a WAN interface'),
                gettext('Zapret configuration error'));
        }
        if ($result === 'wan-invalid') {
            throw new UserException(gettext('Selected WAN interface is not assigned or unavailable'),
                gettext('Zapret configuration error'));
        }
        if ($result !== 'wan-ready') {
            throw new UserException(gettext('Saved WAN preflight is unavailable'),
                gettext('Zapret configuration error'));
        }
        // Stock parent returns transport acceptance without terminal RUNNING.
        return $this->verifiedLifecycleAction('start');
    }

    /**
     * Require a trusted terminal receipt from the SAME original FD9 holder.
     * configd type:script can return HTTP 200 even after a shell rc75. A
     * transport success, an empty output, and arbitrary upstream stdout are
     * NEVER evidence of a completed Start, Stop or Restart.
     */
    /**
     * Only native PHP typed D16/D17 RESTORED/STOPPED followed by original
     * FD9 re-attestation may produce one of these bounded fixed markers.
     * Bound Auto Restart may prefix its original verified Stop receipt with
     * exactly one canonical continuation acknowledgement; no other output.
     */
    private static function physicalStartFailureCause(string $action, string $raw): ?string
    {
        if (!in_array($action, ['start', 'restart'], true) || strlen($raw) > 256) {
            return null;
        }
        $stop = $action === 'restart'
            ? '(?:native-common-stop-continuation=qualified\n)?native-common-stopped=[a-f0-9]{32}\n'
            : '';
        $marker = preg_quote('zapret-api-lifecycle-v1:' . $action . ':refused:', '/');
        $matches = [];
        if (preg_match('/\A' . $stop . $marker .
                '(engine-start-no-live-pid|engine-start-stability-unverified|ipfw-attach-failed)\n?\z/D',
                $raw, $matches) !== 1) {
            return null;
        }
        return $matches[1];
    }

    /** A second line is accepted only with the exact original refusal and canonical receipt. */
    private static function physicalStartFailureDiagnostic(string $action, string $raw): ?array
    {
        // Stock OPNsense 26.7 configd script_output can append exactly two
        // additional LF after the original shell's one terminal LF. The
        // observed physical D16 HTTP reply has three trailing LF, not
        // additional content. Accept ONLY 0, 1 or 3 LF; reject 2, 4+, CR,
        // prefixed text and any noncanonical original WAL diagnostic.
        if (strlen($raw) > 1400 || !preg_match('/\A(.+?[^\r\n])\nzapret-api-lifecycle-diagnostic-v1=([^\r\n]+)(?:\n?|\n{3})\z/sD', $raw, $matches) ||
            strlen($matches[2]) > 1024) {
            return null;
        }
        $cause = self::physicalStartFailureCause($action, $matches[1]);
        $codes = [
            'engine-start-no-live-pid' => ['D16', 'no-live-pid', 'ENGINE_START_NO_LIVE_PID'],
            'engine-start-stability-unverified' => ['D16', 'stability-unverified', 'ENGINE_START_STABILITY_UNVERIFIED'],
            'ipfw-attach-failed' => ['D17', 'rule-add-rejected', 'IPFW_ATTACH_FAILED'],
        ];
        if ($cause === null || !isset($codes[$cause])) {
            return null;
        }
        [$stage, $nativeCause, $code] = $codes[$cause];
        $reply = json_decode($matches[2], true);
        if (!is_array($reply)) {
            return null;
        }
        $id = $reply['id'] ?? null;
        $rc = $reply['activation_exit_status'] ?? null;
        $excerpt = $reply['stderr_excerpt'] ?? null;
        $ref = $reply['log_ref'] ?? null;
        $engine = ['hostlists load failed. this is fatal.', 'ipset load failed. this is fatal.',
            'out of memory', 'bind (DIVERT4): Address already in use',
            'socket (DIVERT4): Permission denied', 'socket (DIVERT4): Operation not permitted'];
        $ipfw = array_map(static function ($text) {
            return 'ipfw: getsockopt(IP_FW_XADD): ' . $text;
        }, ['Invalid argument', 'Operation not permitted', 'Permission denied',
            'No buffer space available', 'Cannot allocate memory', 'File exists', 'No such process']);
        if (!is_string($id) || !preg_match('/\A[a-f0-9]{32}\z/D', $id) ||
            !in_array($rc, $stage === 'D16' ? [1, 70] : [1], true) ||
            ($excerpt !== null && !in_array($excerpt, $stage === 'D16' ? $engine : $ipfw, true)) ||
            !is_string($ref) || !preg_match('/\Aoriginal-shared-apply-journal:' . $id . ':[a-f0-9]{64}\z/D', $ref)) {
            return null;
        }
        $terminal = [
            'schema' => 1, 'action' => 'start', 'operation_id' => $id,
            'code' => $code, 'stage' => $stage, 'exit_status' => 70,
            'runtime_before' => 'STOPPED', 'runtime_after' => 'STOPPED',
            'active_generation' => null, 'verification' => 'verified',
            'stderr_excerpt' => $excerpt, 'log_ref' => $ref,
        ];
        $expected = [
            'result' => 'saved-start-restored-failure', 'id' => $id, 'stage' => $stage,
            'activation_exit_status' => $rc, 'cause' => $nativeCause,
            'stderr_excerpt' => $excerpt, 'log_ref' => $ref, 'lifecycle_result' => $terminal,
        ];
        if (json_encode($expected, JSON_UNESCAPED_SLASHES) !== $matches[2]) {
            return null;
        }
        return ['cause' => $cause, 'terminal' => $terminal];
    }

    private function verifiedLifecycleAction(string $action): array
    {
        if (!$this->request->isPost()) {
            return ['response' => []];
        }
        $isStart = $action === 'start';
        $isStop = $action === 'stop';
        if (!$isStart && !$isStop && $action !== 'restart') {
            throw new \InvalidArgumentException('Unsupported lifecycle action');
        }
        $backendAction = $isStart ? 'zapret start_verified'
            : ($isStop ? 'zapret stop_verified' : 'zapret restart_verified');
        $expected = $isStart ? 'zapret-api-lifecycle-v1:start:running'
            : ($isStop
                ? 'zapret-api-lifecycle-v1:stop:stopped'
                : 'zapret-api-lifecycle-v1:restart:running');
        $state = $isStop ? 'stopped' : 'started';
        try {
            $raw = (string)(new Backend())->configdRun(
                $backendAction, false, $isStop ? 120 : 600
            );
        } catch (\Throwable $exception) {
            // A lost/failed configd transport cannot prove physical state
            // or attribute a native cause. The original FD9 may have run.
            // Use the same action-specific unconfirmed message as a
            // malformed terminal receipt; never return exception bytes.
            throw new UserException(
                $isStart
                    ? gettext('Zapret2 Start was not confirmed. Check the service status and log.')
                    : ($isStop
                        ? gettext('Zapret2 Stop was not confirmed. Check the service status and log.')
                        : gettext('Zapret2 Restart was not confirmed. Check the service status and log.')),
                gettext('Service operation failed')
            );
        }
        // Do not parse or return raw configd text. At most one exact receipt
        // must end the bounded output; all refusals are handled by gettext.
        // Only the EXACT fixed refusal from a real native lockf timeout
        // on this verb is a qualified cause. This remains an HTTP error,
        // never a terminal Stop/Restart success. No raw configd output.
        $fd9Refusal = 'zapret-api-lifecycle-v1:' . $action . ':refused:fd9-busy';
        if (strlen($raw) <= 128 && trim($raw) === $fd9Refusal) {
            throw new UserException(
                $isStart
                    ? 'Zapret2 Start refused: original lifecycle lock is busy.'
                    : ($isStop
                        ? 'Zapret2 Stop refused: original lifecycle lock is busy.'
                        : 'Zapret2 Restart refused: original lifecycle lock is busy.'),
                gettext('Service operation failed')
            );
        }
        // S11-C: fixed physical Start failures only after a verified rollback.
        // Restart failure means terminal STOPPED, never restored RUNNING.
        $diagnostic = self::physicalStartFailureDiagnostic($action, $raw);
        $physicalCause = $diagnostic !== null ? $diagnostic['cause'] : self::physicalStartFailureCause($action, $raw);
        if (!$isStop && $physicalCause !== null) {
            $texts = [
                'engine-start-no-live-pid' =>
                    'no live engine PID was verified during readiness checks. Configuration preserved; service stopped.',
                'engine-start-stability-unverified' =>
                    'engine stability was not verified. Configuration preserved; service stopped.',
                'ipfw-attach-failed' =>
                    'IPFW rejected the rule. Configuration preserved; service stopped.',
            ];
            $message = ($isStart ? 'Zapret2 Start failed: ' : 'Zapret2 Restart failed: ') . $texts[$physicalCause];
            if ($diagnostic !== null) {
                $message .= "\nZapret2 diagnostic: " . json_encode($diagnostic['terminal'], JSON_UNESCAPED_SLASHES);
            }
            throw new UserException($message, gettext('Service operation failed'));
        }
        // The GUI WAN preflight may become stale before FD9 acquisition.
        // Allow only the fixed same-action native refusal, never raw stderr.
        if (!$isStop && strlen($raw) <= 128) {
            $wanCauses = [
                'wan-required' => 'Select a WAN interface',
                'wan-invalid' => 'Selected WAN interface is not assigned or unavailable',
                'wan-unavailable' => 'Saved WAN preflight is unavailable',
            ];
            foreach ($wanCauses as $cause => $safeText) {
                if (trim($raw) === 'zapret-api-lifecycle-v1:' . $action . ':refused:' . $cause) {
                    throw new UserException($safeText, gettext('Zapret configuration error'));
                }
            }
        }
        // Only the genuine original missing-file Start producer qualifies
        // this fixed cause. Never reflect raw configd stderr or arguments.
        if ($isStart && strlen($raw) <= 128 &&
            trim($raw) === 'zapret-api-lifecycle-v1:start:refused:engine-not-installed') {
            throw new UserException(
                'Zapret2 Start refused: engine is not installed.',
                gettext('Service operation failed')
            );
        }
        // A real config reload failure persisted original stage 1/13 under
        // the inherited FD9. Only its exact private marker can cross HTTP.
        if ($isStart && strlen($raw) <= 128 &&
            trim($raw) === 'zapret-api-lifecycle-v1:start:refused:template-generation-failed') {
            throw new UserException(
                'Zapret2 Start refused: configuration template generation failed.',
                gettext('Service operation failed')
            );
        }
        // S05k: Legacy Restart prelaunch causes from original FD9 only.
        if ($action === 'restart' && strlen($raw) <= 128 &&
            trim($raw) === 'zapret-api-lifecycle-v1:restart:refused:engine-not-installed') {
            throw new UserException(
                'Zapret2 Restart refused: engine is not installed.',
                gettext('Service operation failed')
            );
        }
        if ($action === 'restart' && strlen($raw) <= 128 &&
            trim($raw) === 'zapret-api-lifecycle-v1:restart:refused:template-generation-failed') {
            throw new UserException(
                'Zapret2 Restart refused: configuration template generation failed.',
                gettext('Service operation failed')
            );
        }
        // Two fixed receipts from the SAME original FD9 holder: a bounded
        // pre-action physical observation and the existing terminal witness.
        // Neither a separate status call nor an HTTP 200 can provide this.
        $beforePrefix = 'zapret-api-lifecycle-before-v1:' . $action . ':';
        $beforeMatch = [];
        $valid = strlen($raw) <= 8192 &&
            substr_count($raw, 'zapret-api-lifecycle-v1:') === 1 &&
            substr_count($raw, 'zapret-api-lifecycle-before-v1:') === 1 &&
            preg_match('/(?:\\A|\\n)' . preg_quote($beforePrefix, '/') .
                '(RUNNING|STOPPED|UNKNOWN)\\n' . preg_quote($expected, '/') .
                '\\z/D', trim($raw), $beforeMatch) === 1;
        if (!$valid) {
            throw new UserException(
                $isStart
                    ? gettext('Zapret2 Start was not confirmed. Check the service status and log.')
                    : ($isStop
                        ? gettext('Zapret2 Stop was not confirmed. Check the service status and log.')
                        : gettext('Zapret2 Restart was not confirmed. Check the service status and log.')),
                gettext('Service operation failed')
            );
        }
        // Only the single original FD9 holder observed the pre-action
        // physical state. UNKNOWN remains possible for pending/foreign
        // evidence and is NEVER reclassified as STOPPED. This is a STATE
        // comparison only; no exact generation, PID/birth, or full restart
        // proof is inferred from two state observations.
        $beforeState = $beforeMatch[1];
        $beforeStage = $beforeState === 'UNKNOWN'
            ? 'terminal-only' : 'before-after-state';
        $terminalResult = [
            'schema' => 1,
            'action' => $action,
            'operation_id' => null,
            'code' => $isStop ? 'TERMINAL_STOPPED_CONFIRMED' : 'TERMINAL_RUNNING_CONFIRMED',
            'stage' => $beforeStage,
            'exit_status' => 0,
            'runtime_before' => $beforeState,
            'runtime_after' => $isStop ? 'STOPPED' : 'RUNNING',
            'active_generation' => null,
            'verification' => 'verified',
            'stderr_excerpt' => null,
            'log_ref' => null,
        ];
        return [
            'response' => 'OK',
            'status' => 'ok',
            'action' => $action,
            'state' => $state,
            'verified' => true,
            'lifecycle_result' => $terminalResult,
        ];
    }

    public function stopAction(): array
    {
        return $this->verifiedLifecycleAction('stop');
    }

    public function restartAction(): array
    {
        return $this->verifiedLifecycleAction('restart');
    }

    private const RELEASE_PATTERN = '/^v[0-9]+(?:\\.[0-9]+)+$/D';
    private const SETUP_OPERATION_PATTERN = '/^[0-9a-f]{32}$/D';

    private function getReleaseList(Backend $backend): array
    {
        $response = trim((string)$backend->configdRun('zapret setup_releases', false, 90));
        $releases = [];

        foreach (preg_split('/\\R/u', $response) as $release) {
            $release = trim($release);
            if ($release !== '' && preg_match(self::RELEASE_PATTERN, $release)) {
                $releases[] = $release;
            }
        }

        $releases = array_values(array_unique($releases));
        if (empty($releases)) {
            throw new \RuntimeException('no stable bol-van/zapret2 releases were returned');
        }

        return array_slice($releases, 0, 4);
    }

    private function getRuntimeState(Backend $backend): array
    {
        $response = trim((string)$backend->configdRun('zapret setup_status', false, 30));
        $unavailable = [
            // A missing or malformed native status is NOT a clean install.
            // Null is intentional: consumers must not confuse uncertainty
            // with the independently witnessed installed=0 status.
            'installed' => null,
            'service' => 'error',
            'version' => '',
            'setup' => 'unknown',
            'busy' => false,
            'reason' => 'status-unavailable',
        ];
        $state = $unavailable;
        unset($state['reason']);
        $state['lastsetupfailure'] = null;
        $state['lastsetupoperation'] = null;
        $seen = [];

        foreach (preg_split('/\\R/u', $response) as $line) {
            if (!preg_match('/^([a-z]+)=(.*)$/D', trim($line), $matches)) {
                return $unavailable;
            }
            $field = $matches[1];
            $value = $matches[2];
            if (!array_key_exists($field, $state) || isset($seen[$field])) {
                return $unavailable;
            }
            $seen[$field] = true;
            switch ($field) {
                case 'installed':
                case 'busy':
                    if ($value !== '0' && $value !== '1') {
                        return $unavailable;
                    }
                    $state[$field] = $value === '1';
                    break;
                case 'service':
                    if (!in_array($value, ['started', 'stopped', 'error'], true)) {
                        return $unavailable;
                    }
                    $state[$field] = $value;
                    break;
                case 'version':
                    if ($value !== '' && !preg_match(self::RELEASE_PATTERN, $value)) {
                        return $unavailable;
                    }
                    $state[$field] = $value;
                    break;
                case 'lastsetupfailure':
                    if ($value !== 'release-list-unavailable') {
                        return $unavailable;
                    }
                    $state[$field] = $value;
                    break;
                case 'lastsetupoperation':
                    if (!preg_match(self::SETUP_OPERATION_PATTERN, $value)) {
                        return $unavailable;
                    }
                    $state[$field] = $value;
                    break;
                case 'setup':
                    if (!in_array($value, ['ready', 'installing', 'failed', 'unknown'], true)) {
                        return $unavailable;
                    }
                    $state[$field] = $value;
                    break;
            }
        }

        if (array_diff(['installed', 'service', 'version', 'setup', 'busy'], array_keys($seen)) ||
            (isset($seen['lastsetupoperation']) && !isset($seen['lastsetupfailure']))) {
            return $unavailable;
        }
        if (isset($seen['lastsetupfailure'])) {
            if ($state['installed'] || $state['busy'] || $state['setup'] !== 'failed' ||
                $state['service'] !== 'error' || $state['version'] !== '') {
                return $unavailable;
            }
        }
        // A live setup always has BOTH native busy=1 and setup=installing.
        if ($state['busy'] !== ($state['setup'] === 'installing')) {
            return $unavailable;
        }
        // Contradictory installed=0 evidence is an error, not Not installed.
        if (!$state['installed'] &&
            ($state['service'] !== 'error' || $state['version'] !== '')) {
            return $unavailable;
        }
        return array_intersect_key($state, $seen);
    }

    /**
     * Read-only status of manually installed Lua/BIN resources. No service
     * restarts or downloads are made by the status endpoint.
     */
    private function getExtraResourceState(Backend $backend): array
    {
        $response = trim((string)$backend->configdRun('zapret extra_resources_status', false, 20));
        $state = [
            'busy' => false,
            'phase' => 'unknown',
            'installed' => null,
            'operation' => '',
            'revision' => '',
            'lua' => 0,
            'bin' => 0,
            'detail' => '',
        ];
        foreach (preg_split('/\R/u', $response) as $line) {
            if (!preg_match('/^([a-z]+)=(.*)$/D', trim($line), $matches)) {
                continue;
            }
            $value = $matches[2];
            switch ($matches[1]) {
                case 'installed':
                    if ($value === '1' || $value === '0') {
                        $state['installed'] = $value === '1';
                    }
                    break;
                case 'busy':
                    $state['busy'] = $value === '1';
                    break;
                case 'operation':
                    if ($value === '' || preg_match('/^[a-f0-9]{32}$/D', $value)) {
                        $state['operation'] = $value;
                    }
                    break;
                case 'phase':
                    if (in_array($value, [
                        'unknown', 'downloading', 'verifying', 'installing',
                        'ready', 'failed', 'restore_failed', 'recovery_required',
                        'recovering', 'restored', 'no_recovery_needed',
                        'removing', 'not_installed'
                    ], true)) {
                        $state['phase'] = $value;
                    }
                    break;
                case 'revision':
                    if ($value === '' || preg_match('/^[a-f0-9]{40}$/D', $value)) {
                        $state['revision'] = $value;
                    }
                    break;
                case 'lua':
                case 'bin':
                    if (preg_match('/^[0-9]{1,5}$/D', $value) && (int)$value <= 10000) {
                        $state[$matches[1]] = (int)$value;
                    }
                    break;
                case 'detail':
                    $state['detail'] = substr($value, 0, 300);
                    break;
            }
        }
        return $state;
    }

    public function resourcesStatusAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }
        try {
            return array_merge(['status' => 'ok'], $this->getExtraResourceState(new Backend()));
        } catch (\Throwable $exception) {
            return ['status' => 'unavailable', 'busy' => true, 'phase' => 'unknown'];
        }
    }

    /**
     * Cached Lua/BIN names only. The configd action performs no Git or
     * directory scan; enumeration happens when resource sets change.
     */
    public function resourcesInventoryAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }
        try {
            $raw = (string)(new Backend())->configdRun(
                'zapret extra_resources_inventory', false, 10
            );
            if (strlen($raw) > 1048576) {
                throw new \RuntimeException('inventory cache response too large');
            }
            $data = json_decode(trim($raw), true);
            if (!is_array($data) || ($data['status'] ?? '') !== 'ok' ||
                !is_bool($data['installed'] ?? null)) {
                throw new \RuntimeException('inventory cache unavailable');
            }
            foreach (['lua', 'bin'] as $kind) {
                if (!isset($data[$kind]) || !is_array($data[$kind]) ||
                    count($data[$kind]) > 4096) {
                    throw new \RuntimeException('invalid inventory list');
                }
                $suffix = $kind === 'lua' ? 'lua' : 'bin';
                foreach ($data[$kind] as $entry) {
                    if (!is_array($entry) ||
                        !in_array($entry['origin'] ?? '', ['upstream', 'other'], true) ||
                        !is_string($entry['name'] ?? null) ||
                        !preg_match('/^[A-Za-z0-9_.+\\-]+\\.' . $suffix . '$/D', $entry['name'])) {
                        throw new \RuntimeException('invalid cached resource');
                    }
                }
            }
            return $data;
        } catch (\Throwable $exception) {
            return ['status' => 'unavailable'];
        }
    }

    /**
     * Read-only, owner-locked exact upstream HEAD Remove plan. Never an
     * authorization to mutate: the native common GUI Apply trial is not yet
     * connected, and the server explicitly returns ready=false.
     */
    public function resourcesRemovePlanAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }
        $backend = new Backend();
        $runtime = $this->getRuntimeState($backend);
        $extras = $this->getExtraResourceState($backend);
        if (!$runtime['installed'] || $runtime['service'] !== 'started' ||
            $runtime['busy'] || $extras['busy'] ||
            in_array($extras['phase'], ['restore_failed', 'recovery_required'], true)) {
            throw new UserException(
                gettext('Start Zapret2 and finish any pending runtime operation or recovery first.'),
                gettext('Additional Resources unavailable')
            );
        }
        $raw = trim((string)$backend->configdRun(
            'zapret extra_resources_remove_plan', false, 120
        ));
        $prefix = 'extra-resources-remove-plan=';
        if (strlen($raw) > 4096 || !str_starts_with($raw, $prefix)) {
            return ['status' => 'unavailable', 'ready' => false];
        }
        $plan = json_decode(substr($raw, strlen($prefix)), true);
        if (!is_array($plan) || ($plan['status'] ?? '') !== 'dry_run_only' ||
            ($plan['ready'] ?? null) !== false ||
            !is_string($plan['inventory_sha256'] ?? null) ||
            !preg_match('/^[a-f0-9]{64}$/D', $plan['inventory_sha256'])) {
            return ['status' => 'unavailable', 'ready' => false];
        }
        foreach (['lua', 'bin', 'total'] as $key) {
            if (!isset($plan[$key]) || !is_int($plan[$key]) ||
                $plan[$key] < 0 || $plan[$key] > 10000) {
                return ['status' => 'unavailable', 'ready' => false];
            }
        }
        if ($plan['lua'] + $plan['bin'] !== $plan['total']) {
            return ['status' => 'unavailable', 'ready' => false];
        }
        return [
            'status' => 'ok',
            'ready' => false,
            'lua' => $plan['lua'],
            'bin' => $plan['bin'],
            'total' => $plan['total'],
            'inventory_sha256' => $plan['inventory_sha256'],
        ];
    }


    /**
     * Authenticated POST only. The 64-hex plan digest binds the exact HEAD,
     * Lua/BIN inodes and full persisted Config generation. The confirmation
     * additionally names the positive number of files being deleted.
     * This is NOT the GUI handler; Stage 7 must add its own modal and polling.
     */
    public function resourcesRemoveAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }

        // A declined destructive request is not an internal server failure.
        // Return a predictable JSON receipt rather than throwing UserException
        // (the OPNsense API exception renderer gives those HTTP 500).
        $witness = $this->request->getPost('inventory_sha256');
        $confirmation = $this->request->getPost('confirmation');
        if (!is_string($witness) || !preg_match('/^[a-f0-9]{64}$/D', $witness) ||
            !is_string($confirmation) || strlen($confirmation) > 40) {
            return ['status' => 'rejected', 'started' => false,
                    'reason' => 'invalid_confirmation'];
        }

        $backend = new Backend();
        try {
            $runtime = $this->getRuntimeState($backend);
            $extras = $this->getExtraResourceState($backend);
            if (!$runtime['installed'] || $runtime['service'] !== 'started' ||
                $runtime['busy'] || $extras['busy'] ||
                in_array($extras['phase'], ['restore_failed', 'recovery_required'], true)) {
                return ['status' => 'rejected', 'started' => false,
                        'reason' => 'not_ready'];
            }

            // This must remain the existing native Git HEAD/Config/inode plan.
            // The worker repeats the same exact digest under setup.lock -> FD9.
            $plan = $this->resourcesRemovePlanAction();
        } catch (\Throwable $e) {
            // No configd mutation has been requested: fail closed.
            return ['status' => 'unavailable', 'started' => false,
                    'reason' => 'preflight_unavailable'];
        }

        if (($plan['status'] ?? '') !== 'ok') {
            return ['status' => 'unavailable', 'started' => false,
                    'reason' => 'preflight_unavailable'];
        }
        if (($plan['total'] ?? 0) < 1) {
            return ['status' => 'rejected', 'started' => false,
                    'reason' => 'nothing_to_remove'];
        }
        if (($plan['inventory_sha256'] ?? '') !== $witness ||
            $confirmation !== 'REMOVE ' . (string)$plan['total']) {
            return ['status' => 'rejected', 'started' => false,
                    'reason' => 'plan_changed'];
        }

        $operation = bin2hex(random_bytes(16));
        try {
            $response = trim((string)$backend->configdpRun(
                'zapret extra_resources_remove',
                [$operation, $witness, 'REMOVE_ADDITIONAL_RESOURCES'], false, 30
            ));
        } catch (\Throwable $e) {
            return ['status' => 'uncertain', 'started' => false,
                    'operation' => $operation];
        }
        if ($response !== 'OK') {
            // A timeout or lost acknowledgement does not prove a job did not
            // start. Never retry this destructive request without reconciling
            // the correlated operation status.
            return ['status' => 'uncertain', 'started' => false,
                    'operation' => $operation];
        }
        return ['status' => 'ok', 'started' => true, 'operation' => $operation];
    }

    public function resourcesInstallAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }

        $backend = new Backend();
        $runtime = $this->getRuntimeState($backend);
        $extras = $this->getExtraResourceState($backend);
        if (!$runtime['installed'] || $runtime['service'] !== 'started' ||
            $runtime['busy'] || $extras['busy'] ||
            in_array($extras['phase'], ['restore_failed', 'recovery_required'], true)) {
            throw new UserException(
                gettext('Start Zapret2 and finish any pending runtime operation or recovery first.'),
                gettext('Additional Resources unavailable')
            );
        }

        // A token is tied to this request, not a transient daemon PID.
        $operation = bin2hex(random_bytes(16));
        $response = trim((string)$backend->configdpRun(
            'zapret extra_resources_install', [$operation], false, 30
        ));
        if ($response !== 'OK') {
            throw new UserException(
                gettext('The Additional Resources installation could not be started.'),
                gettext('Additional Resources error')
            );
        }

        return ['status' => 'ok', 'started' => true, 'operation' => $operation];
    }

    public function releasesAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }

        try {
            return [
                'status' => 'ok',
                'releases' => $this->getReleaseList(new Backend()),
            ];
        } catch (\Throwable $exception) {
            return [
                'status' => 'unavailable',
                'releases' => [],
            ];
        }
    }

    public function runtimeAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }

        $state = $this->getRuntimeState(new Backend());
        // An invalid, incomplete or unavailable native receipt is never a
        // verified clean install. Expose a stable failure status to the GUI.
        $status = isset($state['reason']) ? 'unavailable' : 'ok';
        return array_merge(['status' => $status], $state);
    }

    public function installAction(): array
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }

        $version = trim((string)$this->request->getPost('version'));
        if (!preg_match(self::RELEASE_PATTERN, $version)) {
            throw new UserException(
                gettext('Select a valid published bol-van/zapret2 release.'),
                gettext('Zapret2 release error')
            );
        }

        $backend = new Backend();
        try {
            $releases = $this->getReleaseList($backend);
        } catch (\Throwable $exception) {
            throw new UserException(
                // Fixed pre-dispatch reason for the existing RU/EN GUI allowlist.
                'No stable bol-van/zapret2 releases could be obtained.',
                gettext('Zapret2 release error')
            );
        }

        if (!in_array($version, $releases, true)) {
            throw new UserException(
                gettext('The selected bol-van/zapret2 release is no longer available.'),
                gettext('Zapret2 release error')
            );
        }

        $runtime = $this->getRuntimeState($backend);
        if (isset($runtime['reason'])) {
            throw new UserException(
                gettext('The zapret2 runtime status cannot be verified. Reload and inspect before trying installation again.'),
                gettext('Zapret2 setup error')
            );
        }
        if ($runtime['busy']) {
            throw new UserException(
                gettext('A zapret2 runtime operation is already in progress.'),
                gettext('Zapret2 runtime busy')
            );
        }
        if ($runtime['installed'] === true && $runtime['service'] === 'error') {
            throw new UserException(
                gettext('The installed zapret2 service is in an error state. Inspect runtime recovery before reinstalling.'),
                gettext('Zapret2 setup error')
            );
        }

        $operation = bin2hex(random_bytes(16));
        $response = trim((string)$backend->configdpRun(
            'zapret setup_install_verified',
            [$version, $operation],
            false,
            30
        ));
        if ($response !== 'OK') {
            throw new UserException(
                gettext('The zapret2 runtime operation could not be started.'),
                gettext('Zapret2 setup error')
            );
        }

        return [
            'status' => 'ok',
            'version' => $version,
            'operationid' => $operation,
        ];
    }

    /**
     * Build and validate a candidate release before replacing the live runtime.
     * Backend failures are translated to a user-visible OPNsense exception.
     */
    public function reconfigureAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed'];
        }

        $backend = new Backend();
        try {
            $response = trim((string)$backend->configdRun('zapret reconfigure', false, 180));
            if ($response !== 'OK') {
                throw new \RuntimeException(
                    'backend returned: ' . ($response !== '' ? $response : 'empty response')
                );
            }
        } catch (\Throwable $exception) {
            // The legacy stage record has no action or operation ID.
            // It can belong to a previous Start, Stop, or Apply and may
            // contain an unsanitized last log line. A failed configd
            // transport cannot correlate it with THIS reconfigure.
            // Keep the protected native stage available for diagnosis;
            // never promote its raw text or an unverified rollback claim
            // into an HTTP UserException.
            throw new UserException(
                gettext('Zapret2 reconfigure was not confirmed. Check service status and recovery before retrying.'),
                gettext('Zapret configuration error')
            );
        }

        return ['status' => 'ok', 'response' => $response];
    }
}
