<?php

/**
 * Restrict the future Voice Apply to Voice-owned persisted model fields.
 * This is deliberately pure: no Config writes, configd invocation or
 * runtime changes. The backend must validate the complete Voice candidate
 * and the shared Telegram-IPSET baseline before committing this overlay.
 */
namespace OPNsense\Zapret\Api;

require_once __DIR__ . '/VoiceSettingsSnapshot.php';

final class VoiceSettingsPayload
{
    private const SERVICES = ['telegram', 'discord', 'x', 'sip', 'custom'];

    /** Decode only the HTTP transport. The original form whitelist and
     * Config-locked snapshot validation still own all semantic decisions. */
    public static function fromHttp($fields, $manifest, string $action): ?array
    {
        if (!is_array($fields)) {
            return null;
        }
        if ($manifest === null) {
            return is_array($fields['sync'] ?? null) && array_key_exists('unchanged_lists', $fields['sync'])
                ? null : $fields; // legacy native clients retain the original shape
        }
        if (!is_string($manifest) || strlen($manifest) > 8192 ||
            array_key_exists('sync', $fields)) {
            return null;
        }
        try {
            $wire = json_decode($manifest, true, 8, JSON_THROW_ON_ERROR);
        } catch (\JsonException $error) {
            return null;
        }
        if (!is_array($wire) || !in_array(array_keys($wire), [
            ['schema_version', 'kind', 'action', 'snapshot'],
            ['schema_version', 'kind', 'action', 'snapshot', 'unchanged_lists'],
        ], true) ||
            $wire['schema_version'] !== 1 ||
            $wire['kind'] !== 'tz6v5-voice-form-manifest' ||
            !in_array($action, ['validate', 'previewDraft', 'saveDraft', 'apply'], true) ||
            $wire['action'] !== $action ||
            !is_string($wire['snapshot']) ||
            preg_match('/^[a-f0-9]{64}$/D', $wire['snapshot']) !== 1) {
            return null;
        }
        $fields['sync'] = ['snapshot' => $wire['snapshot']];
        if (array_key_exists('unchanged_lists', $wire)) {
            $names = $wire['unchanged_lists'];
            if (!is_array($names) || !array_is_list($names) || count($names) > 5 ||
                !is_array($fields['hostlist'] ?? []) ||
                array_filter($names, static fn($n) => !is_string($n)) !== [] ||
                count(array_unique($names)) !== count($names)) return null;
            foreach ($names as $name) {
                if (!in_array($name, array_map(static fn($s) => $s . 'ips', self::SERVICES), true) ||
                    array_key_exists($name, $fields['hostlist'] ?? [])) return null;
            }
            $fields['sync']['unchanged_lists'] = $names;
        }
        return $fields;
    }

    /** Called under the original Config lock; no sparse form reaches the
     * original Voice validator or the native Apply envelope. */
    public static function restoreHttpLists(array $fields, array $current): array
    {
        $sync = $fields['sync'] ?? null;
        if (!is_array($sync) || !array_key_exists('unchanged_lists', $sync)) return $fields;
        VoiceSettingsSnapshot::requireFresh($current, $sync['snapshot'] ?? null);
        $names = $sync['unchanged_lists'];
        if (!is_array($names) || !array_is_list($names) || count($names) > 5 ||
            !is_array($fields['hostlist'] ?? []) ||
            array_filter($names, static fn($n) => !is_string($n)) !== [] ||
            count(array_unique($names)) !== count($names)) {
            throw new \InvalidArgumentException('Invalid unchanged Voice list manifest');
        }
        foreach ($names as $name) {
            if (!in_array($name, array_map(static fn($s) => $s . 'ips', self::SERVICES), true) ||
                array_key_exists($name, $fields['hostlist'] ?? []) ||
                !is_string($current['hostlist'][$name] ?? null)) {
                throw new \InvalidArgumentException('Invalid unchanged Voice list manifest');
            }
            $fields['hostlist'][$name] = $current['hostlist'][$name];
        }
        unset($fields['sync']['unchanged_lists']);
        return $fields;
    }

    public static function overlay(array $current, array $submitted): array
    {
        foreach (array_keys($submitted) as $section) {
            if (!in_array($section, ['voice', 'hostlist'], true)) {
                throw new \InvalidArgumentException('Unexpected Voice configuration group');
            }
        }
        $result = $current;
        if (array_key_exists('voice', $submitted)) {
            if (!is_array($submitted['voice'])) {
                throw new \InvalidArgumentException('Voice configuration must be an object');
            }
            foreach ($submitted['voice'] as $key => $value) {
                if (!in_array($key, self::SERVICES, true) || !is_array($value)) {
                    throw new \InvalidArgumentException('Unexpected Voice service');
                }
                foreach ($value as $field => $text) {
                    if (!in_array($field, ['enabled', 'args'], true) || !is_scalar($text)) {
                        throw new \InvalidArgumentException('Unexpected Voice service field');
                    }
                    if ($field === 'enabled' && !in_array((string)$text, ['0', '1'], true)) {
                        throw new \InvalidArgumentException('Voice service checkbox must be 0 or 1');
                    }
                    $result['voice'][$key][$field] = (string)$text;
                }
            }
        }
        if (array_key_exists('hostlist', $submitted)) {
            if (!is_array($submitted['hostlist'])) {
                throw new \InvalidArgumentException('Voice IPSET group must be an object');
            }
            foreach ($submitted['hostlist'] as $key => $text) {
                if (!is_scalar($text) ||
                    !in_array($key, array_map(static function ($s) { return $s . 'ips'; }, self::SERVICES), true)
                ) {
                    throw new \InvalidArgumentException('Unexpected Voice IPSET field');
                }
                $result['hostlist'][$key] = (string)$text;
            }
        }
        return $result;
    }

    /**
     * Both pages edit the same Telegram IPSET, so both must compare the
     * exact original field value while Config is locked before any mutation.
     */
    public static function requireFreshTelegram(array $current, $baseline): void
    {
        StrategySettingsPayload::requireFreshTelegram($current, $baseline);
    }
}
