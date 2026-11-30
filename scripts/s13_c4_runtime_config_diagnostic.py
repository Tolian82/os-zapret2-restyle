#!/usr/bin/env python3
"""S13 C4-B1 test-only rendered zapret.conf diff; never prints field values.

The canonical service's *effective_config_hash* is from rendered zapret.conf,
NOT from OPNsense's /conf/config.xml. Classify changed generated variables
without storing their contents or printing raw/private user strings.
The classification is diagnostic only, never a restoration authority.
"""
from __future__ import annotations
import hashlib
import re

MAX = 1048576
KNOWN = frozenset((
    'ZAPRET_ENABLED', 'WAN_IF', 'DIVERT_PORT', 'TRAFFIC_ARGS', 'EXTRA_ARGS',
    'HOSTLIST_MODE', 'YOUTUBE_DOMAINS', 'TELEGRAM_IPS', 'DISCORD_IPS',
    'X_IPS', 'SIP_IPS', 'CUSTOM_IPS', 'USER_DOMAINS', 'EXCLUDE_DOMAINS',
    'EXCLUDE_IPSET', 'VOICE_TELEGRAM_REQUESTED', 'VOICE_DISCORD_REQUESTED',
    'VOICE_X_REQUESTED', 'VOICE_SIP_REQUESTED', 'VOICE_CUSTOM_REQUESTED',
))
ASSIGN = re.compile(rb'^([A-Z_][A-Z0-9_]*)=')
HEREDOC = re.compile(rb"^[A-Z_][A-Z0-9_]*=\$\(cat <<'([A-Z_][A-Z0-9_]*)'\r?\n?$")


class RenderedConfigRefused(ValueError):
    pass


def need(value, reason):
    if not value:
        raise RenderedConfigRefused(reason)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def inventory(data: bytes) -> dict:
    need(type(data) is bytes and 0 < len(data) <= MAX, 'rendered-size')
    # No execution, expansion, evaluation or interpolation of any source text.
    lines = data.splitlines(keepends=True)
    need(lines and len(lines) <= 40000, 'rendered-line-bounds')
    groups: dict[str, bytearray] = {'header': bytearray()}
    order: list[str] = ['header']
    current = 'header'
    heredoc = None
    await_close = False
    unknown = 0
    for line in lines:
        need(len(line) <= 65536, 'rendered-line-size')
        name = ASSIGN.match(line) if heredoc is None and not await_close else None
        if name:
            label = name.group(1).decode('ascii')
            if label not in KNOWN:
                label = f'unknown-{unknown}'
                unknown += 1
            need(label not in groups, 'rendered-duplicate-key')
            groups[label] = bytearray()
            order.append(label)
            current = label
            match = HEREDOC.match(line)
            heredoc = match.group(1) if match is not None else None
        groups[current].extend(line)
        if heredoc is not None and not name:
            if line.strip() == heredoc:
                heredoc = None
                await_close = True
        elif await_close:
            need(line.strip() == b')', 'rendered-heredoc-close')
            await_close = False
    need(heredoc is None and not await_close, 'rendered-unclosed-heredoc')
    return {'schema': 1, 'full_sha256': sha(data),
            'order': order,
            'groups': {key: sha(bytes(value)) for key, value in groups.items()}}



FIXTURE = {
    'ZAPRET_ENABLED': b'ZAPRET_ENABLED="1"',
    'WAN_IF': b'WAN_IF="lo0"',
    'HOSTLIST_MODE': b'HOSTLIST_MODE="auto"',
}


def controlled_fixture_predicates(data: bytes) -> dict:
    """Compare only the fixed, public disposable-VM inputs, never output data."""
    need(type(data) is bytes and 0 < len(data) <= MAX, 'rendered-size')
    lines = data.splitlines()
    result = {}
    for key, expected in FIXTURE.items():
        prefix = key.encode('ascii') + b'='
        entries = [row for row in lines if row.startswith(prefix)]
        result[key] = len(entries) == 1 and entries[0] == expected
    return result


def changed(before: dict, after: dict) -> dict:
    for item in (before, after):
        need(type(item) is dict and set(item) == {
            'schema', 'full_sha256', 'order', 'groups'} and item['schema'] == 1
            and type(item['order']) is list and type(item['groups']) is dict,
            'rendered-inventory')
        need(len(item['groups']) <= 70 and len(item['order']) <= 70,
             'rendered-inventory-bounds')
        need(set(item['order']) == set(item['groups']), 'rendered-inventory-order')
        need(all(type(key) is str and
                 (key in KNOWN or key == 'header' or
                  re.fullmatch(r'unknown-[0-9]{1,2}', key) is not None)
                 and type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value)
                 for key, value in item['groups'].items()), 'rendered-inventory-data')
    keys = set(before['groups']) | set(after['groups'])
    differences = sorted(x for x in keys
                         if before['groups'].get(x) != after['groups'].get(x))
    sanitized = sorted(set('unknown' if x.startswith('unknown-') else x
                           for x in differences))
    return {'schema': 1, 'full_equal':
            before['full_sha256'] == after['full_sha256'],
            'variable_order_equal': before['order'] == after['order'],
            'changed_keys': sanitized, 'changed_blocks': len(differences)}
