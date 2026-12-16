<?php
/** One HTTP-request-scoped list transport; no file creation or Config writer. */
namespace OPNsense\Zapret\Api;

require_once __DIR__ . '/../../../../../../scripts/OPNsense/Zapret/shared_apply_found_intent.php';
require_once __DIR__ . '/VoiceSettingsSnapshot.php';
require_once __DIR__ . '/SharedApplyEnvelope.php';
require_once __DIR__ . '/DomainSetPolicyBridge.php';
require_once __DIR__ . '/IPSetPolicyBridge.php';

use OPNsense\Zapret\Native\SharedApplyFoundIntent;

final class SharedApplyListUpload
{
    private const DOMAINS = ['youtubedomains', 'userdomains', 'excludedomains'];
    private const STRATEGIES = ['youtubedomains', 'userdomains', 'excludedomains', 'telegramips', 'excludeipset'];
    private const VOICE = ['telegramips', 'discordips', 'xips', 'sipips', 'customips'];
    private const SHA = '/^[a-f0-9]{64}$/D';
    private const MARKER = '__zapret_list_upload';
    private const PART_BYTES = 1048576;

    private static function limit(string $page, string $field): int
    {
        $allowed = $page === 'strategies' ? self::STRATEGIES : ($page === 'voice' ? self::VOICE : []);
        if (!in_array($field, $allowed, true)) {
            throw new \InvalidArgumentException('Unexpected list upload field');
        }
        return in_array($field, self::DOMAINS, true) ? 4 * 1048576 : 262144;
    }

    /** Merge genuine PHP multipart list parts BEFORE the existing form validators.
     * Missing, unexpected, duplicate and failed parts cannot become empty edits.
     * Found intent remains a separate member of this SAME multipart request. */
    public static function fromHttp($fields, array $files, $manifest, string $page,
                                    bool $allowFound = false): array
    {
        if (!is_array($fields)) throw new \InvalidArgumentException('Invalid list upload form');
        $names = [];
        if ($manifest !== null) {
            if (!is_string($manifest) || strlen($manifest) > 1024) {
                throw new \InvalidArgumentException('Invalid list upload manifest');
            }
            $names = json_decode($manifest, true, 4, JSON_THROW_ON_ERROR);
            if (!is_array($names) || !array_is_list($names) || count($names) > 5) {
                throw new \InvalidArgumentException('Invalid list upload manifest');
            }
        }
        $metadata = [];
        foreach ($names as $entry) {
            // Single small file remains the compact original wire shape;
            // a large list may be split into bounded parts in THIS request.
            if (is_string($entry)) {
                $field = $entry;
                $count = 1;
            } elseif (is_array($entry) && array_keys($entry) === ['field', 'parts'] &&
                is_string($entry['field']) && is_int($entry['parts']) && $entry['parts'] >= 2 && $entry['parts'] <= 4) {
                $field = $entry['field'];
                $count = $entry['parts'];
            } else {
                throw new \InvalidArgumentException('Invalid list upload manifest entry');
            }
            $max = self::limit($page, $field);
            if (isset($metadata[$field]) || $count > (int)ceil($max / self::PART_BYTES) ||
                (isset($fields['hostlist']) && !is_array($fields['hostlist'])) ||
                array_key_exists($field, $fields['hostlist'] ?? [])) {
                throw new \InvalidArgumentException('Missing or duplicate list upload');
            }
            $parts = [];
            $content = '';
            for ($i = 0; $i < $count; ++$i) {
                $part = $count === 1 ? $field : $field . '_' . $i;
                $key = 'list_' . $part;
                if (!isset($files[$key])) throw new \InvalidArgumentException('Missing list upload part');
                $bytes = null;
                $meta = SharedApplyFoundIntent::uploadedMetadata([$key => $files[$key]], $part, $bytes);
                if ($meta === null || !is_string($bytes) || strlen($bytes) !== $meta['size'] ||
                    ($i < $count - 1 && $meta['size'] !== self::PART_BYTES) ||
                    strlen($content) + $meta['size'] > $max ||
                    !hash_equals($meta['sha256'], hash('sha256', $bytes))) {
                    throw new \InvalidArgumentException('List upload changed');
                }
                $parts[] = $meta;
                $content .= $bytes;
                unset($files[$key]);
            }
            $meta = $count === 1 ? $parts[0] : ['parts' => $parts];
            self::parts($meta, $max);
            $fields['hostlist'][$field] = $content;
            $metadata[$field] = $meta;
        }
        if ($files !== [] && (!$allowFound || array_keys($files) !== ['found_intent'])) {
            throw new \InvalidArgumentException('Unexpected multipart file');
        }
        return [$fields, $metadata, $files];
    }

    /** Strict original metadata for every part; at most 4 MiB of list
     * content, without expanding PHP's per-file or total POST limit. */
    private static function parts(array $metadata, int $maximum): array
    {
        $parts = array_keys($metadata) === ['parts'] ? $metadata['parts'] : [$metadata];
        if (!is_array($parts) || !array_is_list($parts) || count($parts) < 1 ||
            count($parts) > (int)ceil($maximum / self::PART_BYTES)) {
            throw new \InvalidArgumentException('Invalid list upload part count');
        }
        $size = 0;
        $paths = [];
        $uid = null;
        foreach ($parts as $index => $part) {
            if (!is_array($part)) throw new \InvalidArgumentException('Invalid list upload part');
            $meta = SharedApplyFoundIntent::metadata($part, true);
            if ($meta['size'] > self::PART_BYTES ||
                ($index < count($parts) - 1 && $meta['size'] !== self::PART_BYTES) ||
                isset($paths[$meta['path']]) || ($uid !== null && $uid !== $meta['owner_uid'])) {
                throw new \InvalidArgumentException('Invalid list upload part');
            }
            $paths[$meta['path']] = true;
            $uid = $meta['owner_uid'];
            $size += $meta['size'];
        }
        if ($size > $maximum) throw new \InvalidArgumentException('List upload size invalid');
        return $parts;
    }

    /** Keep compact ordinary/delta values; use the actual HTTP upload only
     * when the normalized/validated value would make argv too large. */
    public static function compact(array $compacted, array $actual, array $uploads,
                                   array $current, string $page): array
    {
        foreach ($uploads as $field => $metadata) {
            $maximum = self::limit($page, $field);
            $value = $actual['hostlist'][$field] ?? null;
            if ($value === null) continue; // unchanged field omitted by Strategies plan
            if (!is_string($value) || strlen($value) > $maximum) {
                throw new \InvalidArgumentException('Invalid bounded uploaded list');
            }
            if (strlen(json_encode($compacted['hostlist'][$field], JSON_THROW_ON_ERROR)) < 4096) continue;
            self::parts($metadata, $maximum);
            $compacted['hostlist'][$field] = [self::MARKER => [
                'metadata' => $metadata,
                'snapshot' => VoiceSettingsSnapshot::digest($current),
                'after' => hash('sha256', $value),
            ]];
        }
        return $compacted;
    }

    /** Native caller only: original FD9 and fresh Config lock already held.
     * Reuse existing Python parsers for Strategies normalization; Voice uses
     * the original complete raw form validator after expansion. */
    public static function expand(array $fields, array $current, string $page,
                                  bool $preview = false, ?callable $read = null): array
    {
        $refs = [];
        foreach (($fields['hostlist'] ?? []) as $field => $value) {
            if (!is_array($value) || !array_key_exists(self::MARKER, $value)) continue;
            $maximum = self::limit($page, $field);
            $ref = $value[self::MARKER];
            if (array_keys($value) !== [self::MARKER] || !is_array($ref) ||
                array_keys($ref) !== ['metadata', 'snapshot', 'after'] ||
                !is_array($ref['metadata']) || !is_string($ref['snapshot']) ||
                !is_string($ref['after']) || !preg_match(self::SHA, $ref['after'])) {
                throw new \InvalidArgumentException('Invalid list upload reference');
            }
            VoiceSettingsSnapshot::requireFresh($current, $ref['snapshot']);
            $content = '';
            foreach (self::parts($ref['metadata'], $maximum) as $meta) {
                $bytes = $read === null ? SharedApplyFoundIntent::readUpload($meta, true) : $read($meta);
                if (!is_string($bytes) || strlen($bytes) !== $meta['size'] ||
                    !hash_equals($meta['sha256'], hash('sha256', $bytes))) {
                    throw new \InvalidArgumentException('List upload changed');
                }
                $content .= $bytes;
            }
            $fields['hostlist'][$field] = $content;
            $refs[$field] = $ref['after'];
        }
        $fields = SharedApplyEnvelope::expandStrategies($fields, $current);
        $ipset = null;
        foreach ($refs as $field => $after) {
            $text = $fields['hostlist'][$field];
            if ($page === 'strategies') {
                if (in_array($field, self::DOMAINS, true)) {
                    $text = DomainSetPolicyBridge::inspect($text, $field, sortManual: !$preview)['normalized'];
                } else {
                    if ($ipset === null) {
                        $all = array_replace($current['hostlist'] ?? [], $fields['hostlist']);
                        $ipset = IPSetPolicyBridge::inspect(IPSetPolicyBridge::allFromHostlist($all));
                    }
                    $text = $ipset['lists'][$field === 'telegramips' ? 'telegram' : 'exclude']['normalized'];
                }
            }
            if (!hash_equals($after, hash('sha256', $text))) {
                throw new \InvalidArgumentException('List upload normalized image changed');
            }
            $fields['hostlist'][$field] = $text;
        }
        return $fields;
    }
}
