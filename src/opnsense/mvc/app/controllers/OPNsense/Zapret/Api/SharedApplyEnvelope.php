<?php
/**
 * One bounded, canonical transport envelope for the native common Apply.
 *
 * This is NOT a second Config writer. Form validation and the authoritative
 * model snapshot are repeated by the original-FD9 root backend.
 */
namespace OPNsense\Zapret\Api;

require_once __DIR__ . '/StrategySettingsPayload.php';

final class SharedApplyEnvelope
{
    private const LIMIT = 65536;

    /**
     * A changed large form value must not require a huge configd argv.
     * Encode the minimal single-splice edit against the saved Model value.
     * Nothing is stored by the GUI. Root expands this under FD9 against a
     * fresh, SHA-256 checked Config snapshot before normal validation.
     */
    private const MAX_LIST_BYTES = 4 * 1024 * 1024;
    private const LISTS = [
        'youtubedomains', 'userdomains', 'excludedomains', 'telegramips',
        'discordips', 'xips', 'sipips', 'customips', 'excludeipset',
    ];

    public static function compactStrategies(array $fields, array $saved): array
    {
        foreach (($fields['hostlist'] ?? []) as $name => $updated) {
            if (!in_array($name, self::LISTS, true) || !is_string($updated) ||
                strlen($updated) < 4096) {
                continue;
            }
            $old = $saved['hostlist'][$name] ?? null;
            if (!is_string($old)) {
                continue;
            }
            $before = strlen($old);
            $after = strlen($updated);
            if ($before > self::MAX_LIST_BYTES || $after > self::MAX_LIST_BYTES) {
                throw new \InvalidArgumentException('Changed domain list exceeds safe size');
            }
            $prefix = 0;
            $common = min($before, $after);
            while ($prefix < $common && $old[$prefix] === $updated[$prefix]) {
                ++$prefix;
            }
            $suffix = 0;
            $remaining = $common - $prefix;
            while ($suffix < $remaining &&
                $old[$before - $suffix - 1] === $updated[$after - $suffix - 1]) {
                ++$suffix;
            }
            $delta = ['__zapret_list_delta' => [
                'base' => hash('sha256', $old),
                'prefix' => $prefix,
                'delete' => $before - $prefix - $suffix,
                'insert' => substr($updated, $prefix, $after - $prefix - $suffix),
            ]];
            // Small/unchanged fields use the established ordinary envelope.
            if (strlen(json_encode($delta, JSON_THROW_ON_ERROR)) < $after) {
                $fields['hostlist'][$name] = $delta;
            }
        }
        return $fields;
    }

    public static function expandStrategies(array $fields, array $saved): array
    {
        foreach (($fields['hostlist'] ?? []) as $name => $value) {
            if (is_string($value)) {
                continue;
            }
            if (!in_array($name, self::LISTS, true) || !is_array($value) ||
                array_keys($value) !== ['__zapret_list_delta'] ||
                !is_array($delta = $value['__zapret_list_delta']) ||
                array_keys($delta) !== ['base', 'prefix', 'delete', 'insert'] ||
                !is_string($delta['base']) ||
                !preg_match('/^[a-f0-9]{64}$/D', $delta['base']) ||
                !is_int($delta['prefix']) || $delta['prefix'] < 0 ||
                !is_int($delta['delete']) || $delta['delete'] < 0 ||
                !is_string($delta['insert'])) {
                throw new \InvalidArgumentException('Invalid changed domain delta');
            }
            $old = $saved['hostlist'][$name] ?? null;
            if (!is_string($old) || strlen($old) > self::MAX_LIST_BYTES ||
                !hash_equals(hash('sha256', $old), $delta['base'])) {
                throw new \InvalidArgumentException('Stale domain edit; reload the page');
            }
            $oldLength = strlen($old);
            if ($delta['prefix'] > $oldLength ||
                $delta['delete'] > $oldLength - $delta['prefix']) {
                throw new \InvalidArgumentException('Changed domain delta out of bounds');
            }
            $result = substr($old, 0, $delta['prefix']) . $delta['insert'] .
                substr($old, $delta['prefix'] + $delta['delete']);
            if (strlen($result) > self::MAX_LIST_BYTES) {
                throw new \InvalidArgumentException('Changed domain list exceeds safe size');
            }
            $fields['hostlist'][$name] = $result;
        }
        return $fields;
    }

    /** Avoid a huge unchanged baseline in argv after the original HTTP
     * text-baseline check. The actual edited list still travels as bytes/delta. */
    public static function compactStrategiesSync(array $sync): array
    {
        $baseline = $sync['telegramips_baseline'] ?? null;
        if (is_string($baseline) && strlen($baseline) >= 4096) {
            unset($sync['telegramips_baseline']);
            $sync = ['telegramips_baseline_sha256' => StrategySettingsPayload::telegramDigest($baseline)] + $sync;
        }
        return $sync;
    }

    /** Accept exactly one baseline form and only the existing page-specific
     * optional member. Preview and mutation envelopes cannot be confused. */
    public static function validateStrategiesSync(array $sync, bool $preview = false,
                                                 bool $legacyPreview = false): void
    {
        $key = array_key_exists('telegramips_baseline_sha256', $sync)
            ? 'telegramips_baseline_sha256' : 'telegramips_baseline';
        $allowed = $preview ? [[$key, 'preview_snapshot']] : [[$key], [$key, 'found_upload']];
        if ($preview && $legacyPreview && $key === 'telegramips_baseline') {
            $allowed[] = [$key];
        }
        if (!in_array(array_keys($sync), $allowed, true) || !is_string($sync[$key]) ||
            ($key === 'telegramips_baseline_sha256' && preg_match('/^[a-f0-9]{64}$/D', $sync[$key]) !== 1) ||
            (array_key_exists('preview_snapshot', $sync) &&
                (!is_string($sync['preview_snapshot']) ||
                preg_match('/^[a-f0-9]{64}$/D', $sync['preview_snapshot']) !== 1))) {
            throw new \InvalidArgumentException('Missing or invalid Strategies form baseline');
        }
    }

    /** Resolve under the original fresh Config lock, never from browser data. */
    public static function strategiesBaseline(array $sync, array $saved): string
    {
        if (array_key_exists('telegramips_baseline', $sync) &&
            !array_key_exists('telegramips_baseline_sha256', $sync) &&
            is_string($sync['telegramips_baseline'])) {
            return $sync['telegramips_baseline'];
        }
        $current = $saved['hostlist']['telegramips'] ?? null;
        if (array_key_exists('telegramips_baseline', $sync) || !is_string($current) ||
            !is_string($sync['telegramips_baseline_sha256'] ?? null) ||
            !hash_equals(StrategySettingsPayload::telegramDigest($current), $sync['telegramips_baseline_sha256'])) {
            throw new \InvalidArgumentException('Telegram IPSET changed in another page. Reload the Strategies page before applying.');
        }
        return $current;
    }

    /** Same-request Apply failure; no later Status lookup or raw stderr. */
    public static function failureFromReceipt(string $receipt, string $page): ?array
    {
        $prefix = 'zapret-api-apply-diagnostic-v1=';
        if (!str_contains($receipt, $prefix)) {
            return null;
        }
        if (!in_array($page, ['strategies', 'voice'], true) || strlen($receipt) > 1024 ||
            !str_starts_with($receipt, $prefix)) {
            throw new \InvalidArgumentException('Malformed native Apply failure receipt');
        }
        $raw = substr($receipt, strlen($prefix));
        $d = json_decode($raw, true);
        $stages = ['ENGINE_START_NO_LIVE_PID' => 'D16', 'ENGINE_START_STABILITY_UNVERIFIED' => 'D16',
            'IPFW_ATTACH_FAILED' => 'D17'];
        $code = $d['code'] ?? null;
        $id = $d['operation_id'] ?? null;
        $ref = $d['log_ref'] ?? null;
        $excerpt = $d['stderr_excerpt'] ?? null;
        $engine = ['hostlists load failed. this is fatal.', 'ipset load failed. this is fatal.',
            'out of memory', 'bind (DIVERT4): Address already in use',
            'socket (DIVERT4): Permission denied', 'socket (DIVERT4): Operation not permitted'];
        $ipfw = array_map(static function ($s) { return 'ipfw: getsockopt(IP_FW_XADD): ' . $s; },
            ['Invalid argument', 'Operation not permitted', 'Permission denied', 'No buffer space available',
                'Cannot allocate memory', 'File exists', 'No such process']);
        if (!is_array($d) || !is_string($code) || !isset($stages[$code]) ||
            !is_string($id) || !preg_match('/\A[a-f0-9]{32}\z/D', $id) ||
            !is_string($ref) || !preg_match('/\Aoriginal-shared-apply-journal:' . $id . ':[a-f0-9]{64}\z/D', $ref) ||
            ($excerpt !== null && !in_array($excerpt, $stages[$code] === 'D16' ? $engine : $ipfw, true))) {
            throw new \InvalidArgumentException('Malformed native Apply failure receipt');
        }
        // Verified STOPPED is admitted only for the linked Strategies Saved Start.
        $restored = $page === 'strategies' && ($d['verification'] ?? null) === 'verified';
        $state = $restored ? 'STOPPED' : 'UNKNOWN';
        $expected = ['schema'=>1, 'action'=>$page === 'voice' ? 'voice-apply' : 'apply',
            'operation_id'=>$id, 'code'=>$code, 'stage'=>$stages[$code], 'exit_status'=>70,
            'runtime_before'=>$state, 'runtime_after'=>$state, 'active_generation'=>null,
            'verification'=>$restored ? 'verified' : 'uncertain', 'stderr_excerpt'=>$excerpt, 'log_ref'=>$ref];
        if (json_encode($expected, JSON_UNESCAPED_SLASHES) !== $raw) {
            throw new \InvalidArgumentException('Malformed native Apply failure receipt');
        }
        return $expected;
    }

    /** Accept only an exact typed native receipt; legacy receipts stay legacy. */
    /** Only the original same-request, pre-mutation fixed stage receipt. */
    public static function runtimePreflightStage(string $receipt): ?string
    {
        if (preg_match('/^preflight-rejected=runtime-preflight:(input|candidate-shape|candidate-modes|candidate-observer|candidate-engine|owner-pair|owner-census|owner-legacy|owner-ipfw|stopped-ipfw|first-inert-owner|previous-observer)$/D',
            $receipt, $match) !== 1) {
            return null;
        }
        return $match[1];
    }

    public static function decisionFromReceipt(string $receipt): ?string
    {
        if (preg_match('/^apply-decision=(NO_CHANGE|SAVE_ONLY|RELOAD|RESTART|START|STOP)\napplied-id=[a-f0-9]{32}$/D', $receipt, $match) === 1) {
            return $match[1];
        }
        if (str_contains($receipt, 'apply-decision=')) {
            throw new \InvalidArgumentException('Malformed native Apply decision receipt');
        }
        return null;
    }

    public static function encode(string $page, array $fields, array $sync, bool $preview = false): string
    {
        if (!in_array($page, ['voice', 'strategies'], true)) {
            throw new \InvalidArgumentException('Invalid shared Apply page');
        }
        if ($page === 'strategies') {
            self::validateStrategiesSync($sync, $preview);
        } elseif ($preview || array_keys($sync) !== ['snapshot'] || !is_string($sync['snapshot'])) {
            throw new \InvalidArgumentException('Missing shared Apply form baseline');
        }
        if ($page === 'strategies' && array_key_exists('found_upload', $sync)) {
            $upload = $sync['found_upload'];
            if (!is_array($upload) ||
                array_keys($upload) !== ['path', 'size', 'sha256', 'owner_uid'] ||
                !is_string($upload['path']) || !is_int($upload['size']) ||
                !is_string($upload['sha256']) || !is_int($upload['owner_uid'])) {
                throw new \InvalidArgumentException('Invalid found upload reference');
            }
        }
        $raw = json_encode(
            ['page' => $page, 'fields' => $fields, 'sync' => $sync],
            JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES
        );
        $encoded = rtrim(strtr(base64_encode($raw), '+/', '-_'), '=');
        if ($encoded === '' || strlen($encoded) > self::LIMIT) {
            throw new \InvalidArgumentException(
                'Shared Apply request is too large; shorten the destination lists'
            );
        }
        return $encoded;
    }
}
