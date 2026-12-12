#!/usr/bin/env python3
"""Detached witness for the already-sealed WAN, never a WAN resolver/permit.

For the ordinary assignment with one possible physical device, the original
config_resolve_interface's IPv4 and Config fallback must agree on that device
(OPNsense 26.7.10 get_real_interface). Prove equality; do not invoke PHP or
return a replacement interface for activation. Ambiguous special mappings
remain refused pending native parity qualification.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import ipaddress
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_.:-]{0,63}\Z')
_LOGICAL = re.compile(r'(?:wan|lan|opt[0-9]+)\Z')


@dataclass(frozen=True, repr=False)
class WanObservation:
    logical: str
    device: str
    source: str
    config_sha256: str
    authorization: str = 'NONE'
    physical_transition_allowed: bool = False


def _refuse():
    raise ValueError('RELOAD_WAN_ASSIGNMENT_UNVERIFIED')


def _interfaces() -> frozenset[str]:
    result = subprocess.run(('/sbin/ifconfig', '-l'), stdin=subprocess.DEVNULL,
        capture_output=True, timeout=5, check=False, close_fds=True, pass_fds=(),
        env={'LC_ALL':'C','PATH':'/sbin:/bin:/usr/sbin:/usr/bin'})
    if (result.returncode != 0 or result.stderr or type(result.stdout) is not bytes or
            not 0 < len(result.stdout) <= 65536 or result.stdout.count(b'\n') != 1 or
            not result.stdout.endswith(b'\n')):
        _refuse()
    names = result.stdout.decode('ascii').split()
    if not names or len(set(names)) != len(names) or any(not _NAME.fullmatch(n) for n in names):
        _refuse()
    return frozenset(names)


def _assigned_device(raw: bytes, logical: str, names: frozenset[str]) -> str:
    if not _LOGICAL.fullmatch(logical):
        _refuse()
    root = ET.fromstring(raw)
    groups = root.findall('interfaces')
    if len(groups) != 1 or groups[0].attrib:
        _refuse()
    rows = groups[0].findall(logical)
    if len(rows) != 1 or rows[0].attrib:
        _refuse()

    def scalar(key, *, optional=False):
        nodes = rows[0].findall(key)
        if optional and not nodes:
            return ''
        if len(nodes) != 1 or nodes[0].attrib or len(nodes[0]):
            _refuse()
        return nodes[0].text or ''

    device = scalar('if')
    if not _NAME.fullmatch(device):
        _refuse()
    # The original get_real_interface can additionally select the logical
    # *_stf device for 6rd/6to4. If it exists as a distinct device, this
    # single-device proof is insufficient. No substitute resolver/guess.
    v6 = scalar('ipaddrv6', optional=True)
    if v6 and re.fullmatch(r'[A-Za-z0-9_-]+',v6) is None:
        # Static IPv6 assignments use literal addresses, not mode keywords.
        # Reject scopes, prefixes and malformed literals; only the existing
        # assigned device is eligible, never a new inferred device.
        if re.fullmatch(r'[0-9A-Fa-f:.]+', v6) is None:
            _refuse()
        try:
            ipaddress.IPv6Address(v6)
        except ValueError:
            _refuse()
    if v6 in ('6rd','6to4'):
        alternate = logical + '_stf'
        if alternate != device and alternate in names:
            _refuse()
    return device


def observe_sealed_wan(saved: Path, uid: int, expected_sha256: str, *,
                       logical: str, device: str) -> WanObservation:
    from config_projection_opnsense import MAX_CONFIG
    from neutral_shared_apply_source_gate import _read
    from neutral_schema3_quiescent_preimage import _require_candidate_wan_address
    from reload_check_config import _parse_model
    if (type(logical) is not str or not _NAME.fullmatch(logical) or len(logical)>32 or
            type(device) is not str or not _NAME.fullmatch(device) or
            type(expected_sha256) is not str or re.fullmatch(r'[0-9a-f]{64}',expected_sha256) is None):
        _refuse()

    def observe():
        raw = _read(saved, uid, MAX_CONFIG)
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            _refuse()
        model = _parse_model(raw)
        if model['general'].get('waninterface','').strip() != logical:
            _refuse()
        names = _interfaces()
        # Original direct physical name branch wins over a logical assignment.
        source = 'direct' if logical in names else 'assignment'
        resolved = logical if source == 'direct' else _assigned_device(raw,logical,names)
        if resolved != device or device not in names:
            _refuse()
        _require_candidate_wan_address(device)
        if _read(saved,uid,MAX_CONFIG) != raw:
            _refuse()
        return WanObservation(logical,device,source,expected_sha256)

    before = observe()
    if observe() != before:
        _refuse()
    return before
