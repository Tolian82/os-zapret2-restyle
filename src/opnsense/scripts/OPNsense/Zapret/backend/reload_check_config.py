#!/usr/bin/env python3
"""Candidate RL-2: detached Config equality evidence, not Reload eligibility.

Reuse original source readers. No public CLI, PHP, FD9 acquisition, write,
recovery, renderer, or signal. The caller must still prove runtime, engine,
WAN, effective references and original owner. A different saved model is
not a compiled candidate and cannot by itself imply RESTART_REQUIRED.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True


@dataclass(frozen=True)
class SavedModelEvidence:
    matches: bool
    enabled: bool | None
    saved_sha256: str
    sealed_sha256: str
    authorization: str = "NONE"
    physical_transition_allowed: bool = False


def _parse_model(raw):
    from config_projection_opnsense import xml_snapshot
    # Do not let a UTF-16/NUL representation bypass the original XML
    # parser's byte-level DTD/entity guards. Native Config uses UTF-8.
    text = raw.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("RELOAD_CONFIG_ENCODING")
    declaration = re.match(r"<\?xml\s+([^?]*)\?>", text)
    if declaration:
        encoding = re.search(r'''\bencoding\s*=\s*(['"])([^'"]+)\1''', declaration[1])
        if encoding and encoding[2].lower() not in ("utf-8", "utf8"):
            raise ValueError("RELOAD_CONFIG_ENCODING")
    return xml_snapshot(raw)


def _observe_model_pair(saved: Path, sealed: Path, saved_uid: int,
                        *, sealed_uid: int = 0) -> SavedModelEvidence:
    from config_projection_opnsense import MAX_CONFIG
    from neutral_shared_apply_source_gate import _read

    saved_raw = _read(saved, saved_uid, MAX_CONFIG)
    sealed_raw = _read(sealed, sealed_uid, MAX_CONFIG)
    actual, expected = _parse_model(saved_raw), _parse_model(sealed_raw)
    # Compare complete original model scalars, NOT RequestedConfig's
    # TextPresence/size projection. Metadata is handled by xml_snapshot.
    if (_read(saved, saved_uid, MAX_CONFIG) != saved_raw or
            _read(sealed, sealed_uid, MAX_CONFIG) != sealed_raw):
        raise ValueError("RELOAD_CONFIG_CHANGED")
    enabled = actual["general"].get("enabled")
    return SavedModelEvidence(actual == expected,
        {"0": False, "1": True}.get(enabled),
        hashlib.sha256(saved_raw).hexdigest(),
        hashlib.sha256(sealed_raw).hexdigest())


def _known_template_inputs(images: dict[str, bytes], model: dict) -> tuple[dict, dict]:
    """Extract exact original list quoted-heredoc inputs, not shell code.

    All other rendered bytes must remain identical. Match the native shell
    command substitution / printf trailing-LF behavior without executing it.
    """
    from shared_apply_render import TARGETS
    from ipset_policy import LISTS
    if type(images) is not dict or set(images) != set(TARGETS):
        raise ValueError("RELOAD_KNOWN_TEMPLATE_TARGETS")
    other = dict(images)
    conf = other['zapret.conf']
    prepared = {}
    fields = (('youtube', 'youtubedomains', 'YOUTUBE_DOMAINS'),
                               ('user', 'userdomains', 'USER_DOMAINS'),
                               ('exclude', 'excludedomains', 'EXCLUDE_DOMAINS'),
                               ('exclude_ipset', 'excludeipset', 'EXCLUDE_IPSET')) + tuple(
        ('ipset_' + name, name + 'ips', name.upper() + '_IPS')
        for name in LISTS if name != 'exclude')
    for name, field, upper in fields:
        marker = '__ZAPRET_' + upper + '__'
        start = (upper + "=$(cat <<'" + marker + "'\n").encode('ascii')
        end = ('\n' + marker + '\n)\n').encode('ascii')
        if conf.count(start) != 1 or conf.count(end) != 1:
            raise ValueError("RELOAD_KNOWN_TEMPLATE_INPUT")
        prefix, _, tail = conf.partition(start)
        value, sep, suffix = tail.partition(end)
        if not sep or value != model['hostlist'].get(field, '').encode('utf-8'):
            raise ValueError("RELOAD_KNOWN_TEMPLATE_INPUT")
        # The quoted heredoc terminator is never a domain input line.
        if marker.encode('ascii') in value.splitlines():
            raise ValueError("RELOAD_KNOWN_TEMPLATE_INPUT")
        prepared[name] = value.rstrip(b'\n') + b'\n'
        conf = prefix + start + end + suffix
    other['zapret.conf'] = conf
    # The original fixed companion target renders the same Exclude input
    # verbatim plus LF when nonempty. Attest it before masking its bytes.
    raw_exclude = model['hostlist'].get('excludedomains', '').encode('utf-8')
    if other['hostlist-exclude.txt'] != (raw_exclude + b'\n' if raw_exclude else b''):
        raise ValueError("RELOAD_KNOWN_EXCLUDE_TEMPLATE_UNVERIFIED")
    other['hostlist-exclude.txt'] = b''
    return prepared, other


def _observe_known_candidate(saved: Path, sealed: Path, saved_uid: int,
                             model: SavedModelEvidence, effective, sources: Path,
                             *, sealed_uid: int = 0, render=None, owned_reader=None):
    """All/List, stable known list content diff; Voice requires fixed IPSet.

    The already attested old native snapshot is reused only after proving
    that its original managed list bytes equal the existing compiler output and all
    other native template inputs remain unchanged. No generation is built
    or authorized here. Structural changes and unknown sources fail closed.
    """
    from dataclasses import replace
    from config_projection_opnsense import MAX_CONFIG
    from neutral_shared_apply_source_gate import _read
    from neutral_resource_compiler import compile_known_hostlists, parse_original_storage, _canonical_domain, _canonical_ipset
    from auto_detect_owned_sources import observe_owned_readonly, KNOWN_HOSTLISTS
    from shared_apply_render import observe_rendered_images
    from neutral_effective_diff import EffectiveSnapshot
    from ipset_policy import LISTS
    if (type(effective) is not EffectiveSnapshot or effective.external_ref_count != 0 or
            model.matches is not False or model.enabled is not True):
        raise ValueError("RELOAD_KNOWN_OWNER_UNVERIFIED")
    old_raw = _read(sealed, sealed_uid, MAX_CONFIG)
    new_raw = _read(saved, saved_uid, MAX_CONFIG)
    if (hashlib.sha256(old_raw).hexdigest() != model.sealed_sha256 or
            hashlib.sha256(new_raw).hexdigest() != model.saved_sha256):
        raise ValueError("RELOAD_KNOWN_CONFIG_CHANGED")
    old, new = _parse_model(old_raw), _parse_model(new_raw)
    if (old['general'].get('enabled') != '1' or old['hostlist'].get('mode') not in ('all', 'list') or
            any(v.get('enabled') not in (None, '0', '1') for v in old['voice'].values())):
        raise ValueError("RELOAD_KNOWN_SCOPE_UNVERIFIED")
    # Full scalar comparison except the known registered and fixed list inputs.
    registered = tuple(name for name in LISTS if name != 'exclude')
    known_fields = ('youtubedomains', 'userdomains', 'excludedomains')
    # The common Voice producer uses the saved Voice settings and IPSet
    # inputs, not HOSTLIST content (including the omitted XML digest in
    # stage_common_runtime). Changing a Voice-enabled IPSet can also change
    # profile/capture metadata. Do not reuse the old structure in that case.
    if not any(v.get('enabled') == '1' for v in old['voice'].values()):
        known_fields += ('excludeipset',) + tuple(name + 'ips' for name in registered)
    def without_known(tree):
        return {**tree, 'hostlist': {k: v for k, v in tree['hostlist'].items()
                if k not in known_fields}}
    if without_known(old) != without_known(new):
        raise ValueError("RELOAD_KNOWN_STRUCTURE_UNVERIFIED")
    render = observe_rendered_images if render is None else render
    old_input, old_other = _known_template_inputs(render(sealed, old_raw, sealed_uid), old)
    new_input, new_other = _known_template_inputs(render(saved, new_raw, saved_uid), new)
    if old_other != new_other:
        raise ValueError("RELOAD_KNOWN_STRUCTURE_UNVERIFIED")
    read_owned = observe_owned_readonly if owned_reader is None else owned_reader
    owned = read_owned()
    old_images, old_manual_empty, old_empty, _ = compile_known_hostlists(
        old_input['youtube'], old_input['user'], owned)
    new_images, new_manual_empty, new_empty, _ = compile_known_hostlists(
        new_input['youtube'], new_input['user'], owned)
    old_images['exclude'], _ = _canonical_domain(old_input['exclude'], 'exclude')
    new_images['exclude'], _ = _canonical_domain(new_input['exclude'], 'exclude')
    old_images['exclude_ipset'], _ = _canonical_ipset(old_input['exclude_ipset'], 'exclude')
    new_images['exclude_ipset'], _ = _canonical_ipset(new_input['exclude_ipset'], 'exclude')
    for name in registered:
        key = 'ipset_' + name
        old_images[key], _ = _canonical_ipset(old_input[key], name)
        new_images[key], _ = _canonical_ipset(new_input[key], name)
    # Global Exclude uses the original fixed root resource, not P1 or
    # the editor storage catalog. Its presence controls emitted references.
    # Changes in presence require the original structural builder; never
    # claim unchanged selectors when a formerly empty resource becomes live.
    if (old_manual_empty != new_manual_empty or old_empty != new_empty or
            bool(old_images['exclude']) != bool(new_images['exclude']) or
            bool(old_images['exclude_ipset']) != bool(new_images['exclude_ipset']) or
            any(bool(old_images['ipset_' + name]) != bool(new_images['ipset_' + name])
                for name in registered) or
            read_owned() != owned):
        raise ValueError("RELOAD_KNOWN_RESOURCE_PRESENCE_OR_OWNER_CHANGED")
    storage = parse_original_storage(_read(sources / 'storage.sh', sealed_uid, 128 * 1024))
    locators = {row.storage_key: row.locator for row in storage.entries if row.provider == 'managed'}
    names = {name: locators['hostlist.' + name] for name in KNOWN_HOSTLISTS}
    names['exclude'] = 'hostlist-exclude.txt'
    names['exclude_ipset'] = 'ipset-exclude.txt'
    names.update({'ipset_' + name: locators['ipset.' + name] for name in registered})
    if len(set(names.values())) != len(names):
        raise ValueError("RELOAD_KNOWN_STORAGE_UNVERIFIED")
    prior = dict(effective.linked + effective.unlinked)
    if any(prior.get(names[name]) != hashlib.sha256(old_images[name]).hexdigest()
           for name in names):
        raise ValueError("RELOAD_KNOWN_OLD_BYTES_UNVERIFIED")
    # The ordinary decision adapter forces registered active IPSet changes
    # to Restart because its batch also changes the sealed sidecars. This
    # detached fingerprint is not a single-file release projection.
    updated = {names[name]: hashlib.sha256(new_images[name]).hexdigest() for name in names}
    if (_read(saved, saved_uid, MAX_CONFIG) != new_raw or
            _read(sealed, sealed_uid, MAX_CONFIG) != old_raw):
        raise ValueError("RELOAD_KNOWN_CONFIG_CHANGED")
    return replace(effective,
        linked=tuple((name, updated.get(name, digest)) for name, digest in effective.linked),
        unlinked=tuple((name, updated.get(name, digest)) for name, digest in effective.unlinked))


def observe_native_saved_model() -> SavedModelEvidence:
    """Fixed paths, current sealed owner; no user-supplied generation/path."""
    import os
    import pwd
    from config_projection_opnsense import CONFIG
    from shared_apply_operation import (
        SharedApplyOperation, committed_owner, committed_manifest,
    )
    from shared_apply_seal import WORK
    from neutral_root_stage import verify_original_operation_pins

    if not sys.platform.startswith("freebsd") or os.geteuid() != 0:
        raise ValueError("RELOAD_CONFIG_NATIVE_REQUIRED")
    store = SharedApplyOperation(owner=0)
    record = store.read()
    if (type(record) is not dict or record.get("phase") not in ("committed", "restored") or
            {"found", "failure", "stop_force", "stop_cleanup"} & record.keys()):
        raise ValueError("RELOAD_CONFIG_OWNER_UNVERIFIED")
    detail, pin = committed_owner(record), committed_manifest(record)
    if (type(detail) is not dict or type(pin) is not dict or
            type(detail.get("id")) is not str or
            re.fullmatch(r"[0-9a-f]{32}", detail["id"]) is None or
            pin.get("schema") not in (1, 2)):
        raise ValueError("RELOAD_CONFIG_PIN_UNVERIFIED")
    uid = pwd.getpwnam("wwwonly").pw_uid
    if uid <= 0:
        raise ValueError("RELOAD_CONFIG_OWNER_UNVERIFIED")
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    result = _observe_model_pair(CONFIG, WORK / detail["id"] / "candidate.xml", uid)
    verify_original_operation_pins(record=record, parent=WORK, owner_uid=0)
    if store.read() != record:
        raise ValueError("RELOAD_CONFIG_JOURNAL_CHANGED")
    return result
