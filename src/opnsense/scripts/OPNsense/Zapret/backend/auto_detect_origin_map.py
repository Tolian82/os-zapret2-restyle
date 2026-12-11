#!/usr/bin/env python3
"""#1052 original-generator source attribution; nonactivating P2d capture.

The P0 full-generator proof has been promoted to the canonical installed
backend, preserving exact source→native ancestry and fail-closed semantics.
The only P2d producer is called from the ORIGINAL shared candidate builder
before original FD9 seal, after the actual final exclusion policy. It does
not append a native observer or authorize queue processing.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import sys

from auto_detect_storage import RAW_PATH, DEBUG_PATH

import profile_policy
from global_exclusions import (ARGS_LIMIT, BASE, ExclusionError,
                               GLOBAL_POLICY_REFERENCE, GLOBAL_POLICY_TRAILING,
                               is_stun, segments, templates_and_imports, visible)


class AttributionError(ValueError):
    pass


def _text(data: bytes) -> str:
    if not isinstance(data, bytes) or len(data) > ARGS_LIMIT or b"\x00" in data:
        raise AttributionError("invalid or oversized generation artifact")
    try:
        return data.decode("utf-8")
    except UnicodeError as exc:
        raise AttributionError("generation artifact is not UTF-8") from exc


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _has_ipset(data: bytes) -> bool:
    return (any(kind == "IPSET" for kind, _ in profile_policy._supported(data)) or
            any(t.partition("=")[0] in {"--ipset", "--ipset-ip"} for t in _text(data).split()))


def _native_list(tokens: list[str]) -> bool:
    return any(t.partition("=")[0] in {"--hostlist", "--hostlist-domains", "--hostlist-auto"}
               for t in tokens)


def _without_blob_shorthand(tokens: list[str]) -> list[str]:
    # The only token-removal transformation performed by existing blobs.sh.
    return [t for t in tokens if not (t.startswith("--blob=") and ":" not in t[7:])]


def build_map(*, generation: str, mode: str, strategy: bytes, bindings: bytes,
              effective: list[bytes], normalized: list[bytes], resolved: list[bytes],
              ordinary: bytes, voice: bytes, extra: bytes, preamble: bytes,
              assembled: bytes, final: bytes, overlays: tuple[str, ...]) -> dict:
    """Bind actual pipeline captures to final native numbers, without writes.

    ``effective`` is captured after Target Mode, ``normalized`` after Python
    expansion, ``resolved`` from the resolver's per-profile outputs BEFORE
    blobs, and ``assembled`` before the existing final exclusion pass.
    ``overlays`` names only that pass's exact generated exclusion tokens.
    Invalid/misaligned stages refuse the whole map rather than align by text.
    """
    if not isinstance(generation, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", generation):
        raise AttributionError("missing or invalid generation identity")
    if mode not in {"all", "list", "auto"}:
        raise AttributionError("invalid Target Mode")
    captures = [strategy, bindings, ordinary, voice, extra, preamble, assembled, final,
                *effective, *normalized, *resolved]
    for capture in captures:
        _text(capture)
    if any(len(group) > profile_policy.MAX_PROFILES for group in (effective, normalized, resolved)):
        raise AttributionError("too many captured profiles")
    selector_bindings = {}
    for line in _text(bindings).splitlines():
        selector, tab, native = line.partition("\t")
        if (not tab or not profile_policy.SELECTOR.fullmatch(selector)
                or selector in selector_bindings or len(native.split()) != 1):
            raise AttributionError("invalid captured registry/storage binding")
        selector_bindings[selector] = native
    try:
        originals = profile_policy.split_profiles(strategy)
        if len(originals) != len(effective):
            raise AttributionError("source/Target Mode profile count mismatch")
        expected = []
        origins = []
        for source_no, (source, targeted) in enumerate(zip(originals, effective), 1):
            # Target Mode can append selectors, never rewrite an authored profile.
            if not targeted.startswith(source):
                raise AttributionError("Target Mode capture changed source identity")
            suffix = _text(targeted[len(source):]).split()
            if any(not profile_policy.SELECTOR.fullmatch(t) for t in suffix):
                raise AttributionError("unrecognized Target Mode transformation")
            for expanded in profile_policy.expand_profiles([targeted]):
                expected.append(expanded)
                selected = profile_policy._supported(expanded)
                origins.append(dict(
                    source_number=source_no, source_sha256=_sha(source),
                    source_selectors=[f"<{kind}:{name}>" for kind, name in profile_policy._supported(source)],
                    authored_has_ipset=_has_ipset(source), source_has_ipset=_has_ipset(targeted),
                    selector=f"<{selected[0][0]}:{selected[0][1]}>" if len(selected) == 1 else None,
                    raw_native_list=_native_list(_text(targeted).split()),
                ))
        if expected != normalized or len(resolved) != len(expected):
            raise AttributionError("normalized capture lost source order or profile identity")

        resolved_rows = []
        for original, native in zip(normalized, resolved):
            tokens, replacements = _text(original).split(), _text(native).split()
            if len(tokens) != len(replacements):
                raise AttributionError("target resolution changed token count")
            bindings = {}
            for token, replacement in zip(tokens, replacements):
                if profile_policy.SELECTOR.fullmatch(token):
                    kind = token[1:].partition(":")[0]
                    option = "--hostlist=" if kind == "HOSTLIST" else "--ipset="
                    if (not replacement.startswith(option) or not replacement[len(option):].startswith("/")
                            or selector_bindings.get(token) != replacement):
                        raise AttributionError("unverifiable native selector replacement")
                    if token in bindings and bindings[token] != replacement:
                        raise AttributionError("inconsistent native selector replacement")
                    bindings[token] = replacement
                elif token != replacement:
                    raise AttributionError("target resolution changed an authored argument")
            row = _without_blob_shorthand(replacements)
            if len(segments("\n".join(row))) != 1:
                raise AttributionError("untracked inline native profile boundary")
            resolved_rows.append(row)
        ordinary_tokens = []
        for row in resolved_rows:
            if ordinary_tokens:
                ordinary_tokens.append("--new")
            ordinary_tokens.extend(row)
        if ordinary_tokens != _text(ordinary).split():
            raise AttributionError("blob/ordinary capture changed profile order or content")

        base = _text(preamble).split()
        if not base or any(t.partition("=")[0] not in BASE for t in base):
            raise AttributionError("unverifiable generated argument preamble")
        if any(not t.startswith(("--hostlist-exclude=/", "--ipset-exclude=/")) for t in overlays):
            raise AttributionError("unverifiable generated exclusion overlay")
        if len(overlays) != len(set(overlays)):
            raise AttributionError("duplicate generated exclusion identity")

        voice_tokens, extra_tokens = _text(voice).split(), _text(extra).split()
        traffic = voice_tokens + (["--new"] if voice_tokens and ordinary_tokens else []) + ordinary_tokens
        actual = _text(assembled).split()
        expected_tokens = base + traffic + extra_tokens
        # generator_build_args_mapped appends the synthetic domain exclusion.
        domain_tail = [t for t in overlays if t.startswith("--hostlist-exclude=")]
        if actual != expected_tokens + domain_tail:
            raise AttributionError("generator assembly is not the captured generation")
        before_rows, after_rows = segments(_text(assembled)), segments(_text(final))
        if len(before_rows) != len(after_rows) or any(
            [t for t in left if t not in overlays] != [t for t in right if t not in overlays]
            for left, right in zip(before_rows, after_rows)
        ):
            raise AttributionError("final policy changed native profile identity")
        _, kinds = templates_and_imports(after_rows)
        labels = [dict(role="voice") for _ in (segments(_text(voice)) if voice_tokens else [])]
        labels += [dict(origin, role="strategy") for origin in origins]
        if not labels:
            labels = [dict(role="engine-base")]
        if extra_tokens and extra_tokens[0] != "--new" and not extra_tokens[0].startswith("--new="):
            labels[-1] = dict(labels[-1], extra_modified=True)
        labels.extend(dict(role="extra") for token in extra_tokens
                      if token == "--new" or token.startswith("--new="))
        if len(labels) != len(after_rows):
            raise AttributionError("Voice/Extra composition changed native profile count")
    except (profile_policy.ProfilePolicyError, ExclusionError) as exc:
        raise AttributionError("unverifiable canonical profile structure") from exc

    records = []
    native_number = 0
    for ordinal, (row, kind, origin) in enumerate(zip(after_rows, kinds, labels), 1):
        tokens = visible(row)
        skip = "--skip" in tokens
        number = None
        if kind != "template" and not skip:
            native_number += 1
            number = native_number
        hostlist = None
        if skip or kind == "template":
            status = "non-executable-skip" if skip else "non-executable-template"
        elif origin["role"] == "voice":
            status = "excluded-voice"
        elif is_stun(tokens):
            status = "excluded-stun"
        elif origin.get("source_has_ipset") or _has_ipset("\n".join(tokens).encode()):
            status = "excluded-ipset"
        elif any(t == "--import" or t.startswith("--import=") for t in tokens):
            # Native dp_copy can replace targets and identity; never approximate it.
            status = "unknown-import"
        elif origin.get("raw_native_list"):
            status = "unknown-native-list"
        elif origin.get("extra_modified") or origin["role"] == "extra":
            status = "unknown-extra"
        elif (origin.get("selector") or "").startswith("<HOSTLIST:"):
            hostlist = origin["selector"][10:-1]
            status = "known-hostlist"
        else:
            status = "unknown-source"
        records.append(dict(
            id=f"{generation}:{ordinal}", native_number=number, role=origin["role"],
            source_number=origin.get("source_number"), source_sha256=origin.get("source_sha256"),
            source_selectors=origin.get("source_selectors", []),
            authored_has_ipset=origin.get("authored_has_ipset", False),
            source_has_ipset=origin.get("source_has_ipset", False),
            selector=origin.get("selector"), hostlist=hostlist, status=status,
            native_row_sha256=_sha("\x00".join(row).encode("utf-8")),
            native_hostlist_token=(selector_bindings.get(origin.get("selector"))
                                   if status == "known-hostlist" else None),
        ))
    # Upstream appends a separate low-priority no_action profile numbered 0.
    records.append(dict(id=f"{generation}:default", native_number=0,
                        role="native-default", source_number=None, source_sha256=None,
                        source_selectors=[], authored_has_ipset=False, source_has_ipset=False,
                        selector=None, hostlist=None, status="unknown-native-default",
                        native_row_sha256=None, native_hostlist_token=None))
    digest = hashlib.sha256()
    for capture in captures:
        digest.update(len(capture).to_bytes(8, "big"))
        digest.update(capture)
    return dict(schema=1, generation=generation, mode=mode,
                evidence="P0_DETACHED_GENERATOR_ONLY", final_args_sha256=_sha(final),
                strategy_sha256=_sha(strategy), captures_sha256=digest.hexdigest(),
                native_selector_bindings=selector_bindings, profiles=records)


def _original_global_policy_paths(release: Path) -> tuple:
    """Reuse the one Stage 3 manifest and canonical global exclusion policy."""
    reference = GLOBAL_POLICY_REFERENCE
    return (release / "managed/hostlist-exclude.txt",
            str(reference / "managed/hostlist-exclude.txt"),
            release / "managed/ipset-exclude.txt",
            str(reference / "managed/ipset-exclude.txt"),
            reference, release, Path("/usr/local/etc/zapret2"))


def _attach_original_global_exclusions(release: Path, original: bytes,
                                        planned: bytes) -> bytes:
    """Append only Stage 3 global exclusions to the new observer profile.

    The original generated argv, native IPSET manifest, and global-policy
    marker must already agree. Never silently drop an exclusion just to
    activate Auto-detect, or change earlier Voice/Strategies profiles.
    This is read-only; the existing original FD9 promotes the output.
    """
    from global_exclusions import audit, compose
    release = Path(release)
    witness = release / "dvtws.args.global-policy.json"
    if not witness.exists() and not witness.is_symlink():
        return planned  # Historical marker-less releases keep legacy proof.
    try:
        proof = json.loads(_capture_file(
            witness, limit=16384, owner_uid=os.geteuid()))
        original_text, proposed_text = _text(original), _text(planned)
        if (not isinstance(proof, dict) or set(proof) !=
                {"schema", "argv_sha256", "profiles"} or
                type(proof["schema"]) is not int or proof["schema"] != 1 or
                proof["argv_sha256"] != _sha(original) or
                type(proof["profiles"]) is not int or
                proof["profiles"] != len(segments(original_text))):
            raise AttributionError("untrusted original global exclusion witness")
        arguments = _original_global_policy_paths(release)
        audit(original_text, *arguments)
        final_text = compose(proposed_text, *arguments)
        old_rows, new_rows = segments(proposed_text), segments(final_text)
        if (len(old_rows) != len(new_rows) or old_rows[:-1] != new_rows[:-1]
                or new_rows[-1][:len(old_rows[-1])] != old_rows[-1]
                or any(t not in {
                    "--hostlist-exclude=" + arguments[1],
                    "--ipset-exclude=" + arguments[3],
                } for t in new_rows[-1][len(old_rows[-1]):])):
            raise AttributionError("global policy changed prior native profile")
        audit(final_text, *arguments)
        return final_text.encode("utf-8")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise AttributionError("observer global exclusion proof unavailable") from exc



# TZ6v4 STEP 2: offline-only learning-tier projection. The running owner
# deliberately does not accept this proposal schema: the original FD9/P2
# and native inbox lifecycle must be cut over in the SAME #1052 PR first.
LEARNING_PROPOSAL = "TZ6V4_OFFLINE_LEARNING_PROPOSAL_ONLY"


def plan_learning_tier(mapping: dict, original: bytes, *,
                       owner_id: str, owner_candidate_sha256: str) -> tuple[bytes, dict]:
    """Project exact ordinary native argv followed by qualified learning copies.

    The original source map is produced by the one real generator AFTER
    expansion, native --new, Voice/Extra and global exclusions. This function
    neither edits that generation nor provisions files, signs an epoch, starts
    the service or authorizes any native owner. Its planned raw paths are
    *reservations*, not trustworthy filesystem artifacts or ACK permissions.
    """
    from auto_detect_owned_sources import KNOWN_HOSTLISTS

    if (not isinstance(original, bytes) or not original
            or len(original) > ARGS_LIMIT or b"\x00" in original
            or not isinstance(mapping, dict)
            or mapping.get("schema") != 1
            or mapping.get("evidence") != NONACTIVATING
            or mapping.get("activation_authorized") is not False
            or mapping.get("observer_attached") is not False
            or mapping.get("mode") not in {"auto", "list", "all"}
            or mapping.get("final_args_sha256") != _sha(original)
            or not re.fullmatch(r"[0-9a-f]{32}", owner_id)
            or mapping.get("generation") != owner_id
            or not re.fullmatch(r"[0-9a-f]{64}", owner_candidate_sha256)):
        raise AttributionError("unqualified original generator learning input")

    try:
        original_text = _text(original)
        rows = segments(original_text)
    except ExclusionError as exc:
        raise AttributionError("invalid final native profile sequence") from exc
    if any(t.startswith("--hostlist-auto") for t in original_text.split()):
        raise AttributionError("original native argv already includes auto detector")
    bindings = mapping.get("native_selector_bindings")
    if (not isinstance(bindings, dict) or any(
            not isinstance(k, str) or not profile_policy.SELECTOR.fullmatch(k)
            or not isinstance(v, str) or not v.startswith((
                "--hostlist=/", "--ipset=/"))
            for k, v in bindings.items())):
        raise AttributionError("unqualified canonical target bindings")
    records = mapping.get("profiles")
    if (not isinstance(records, list) or len(records) != len(rows) + 1
            or not isinstance(records[-1], dict)
            or records[-1].get("native_number") != 0
            or records[-1].get("status") != "unknown-native-default"):
        raise AttributionError("original source map and final argv disagree")

    next_number = 0
    working = []
    learning = []
    seen = set()
    for ordinal, (row, source) in enumerate(zip(rows, records), 1):
        if (not isinstance(source, dict)
                or source.get("id") != f"{owner_id}:{ordinal}"):
            raise AttributionError("stale original source profile identity")
        if source.get("native_row_sha256") != _sha("\x00".join(row).encode("utf-8")):
            raise AttributionError("native source row changed after mapping")
        if (source.get("status") == "known-hostlist" and
                (source.get("native_hostlist_token") !=
                 bindings.get(source.get("selector")) or
                 source.get("native_hostlist_token") not in row)):
            raise AttributionError("source hostlist differs from native binding")
        number = source.get("native_number")
        if number is not None:
            if (type(number) is not int or number != next_number + 1
                    or number in seen):
                raise AttributionError("unqualified final executable numbering")
            next_number = number
            seen.add(number)
        hostlist = source.get("hostlist")
        eligible = (
            mapping["mode"] == "auto"
            and number is not None
            and source.get("status") == "known-hostlist"
            and source.get("role") == "strategy"
            and source.get("authored_has_ipset") is False
            and source.get("source_has_ipset") is False
            and isinstance(hostlist, str)
            and hostlist in KNOWN_HOSTLISTS
            and source.get("selector") == f"<HOSTLIST:{hostlist}>"
            and source.get("native_hostlist_token") == bindings.get(
                f"<HOSTLIST:{hostlist}>")
            and source.get("source_selectors") == [f"<HOSTLIST:{hostlist}>"]
            and sum(t.startswith("--hostlist=") for t in row) == 1
            and not any(t.startswith(("--ipset=", "--ipset-ip=",
                                      "--hostlist-domains=", "--import",
                                      "--template", "--skip")) for t in row)
            and not is_stun(visible(row))
            and not any(t.startswith("--name=") for t in row)
        )
        found = f"{hostlist}_found" if eligible else None
        working.append({
            "native_number": number,
            "role": "working" if source.get("status") == "known-hostlist" else "excluded",
            "source_profile": source.get("id"),
            "source_sha256": source.get("source_sha256"),
            "selector": source.get("selector"),
            "hostlist": hostlist,
            "found_source_id": found,
            "auto_inbox": None,
            "debug_identity": None,
            "origin_status": source.get("status"),
        })
        if not eligible:
            continue
        # Never copy global --port/other engine preamble or named --new
        # boundaries. Preserve the exact effective filters, exclusions,
        # payload and desync arguments of this one ordinary native row.
        clone = [t for t in visible(row)
                 if t.partition("=")[0] not in BASE]
        if not clone:
            raise AttributionError("empty original learning profile")
        # Stage-3 canonical global exclusions are terminal on each executable
        # row. They are the only generated tokens allowed to move within a
        # LEARNING copy: new --hostlist-auto arguments belong before them.
        # Preserve authored filter order, user exclusions and every ordinary
        # profile byte-for-byte. The original global_exclusions.audit remains
        # mandatory and independently rejects a noncanonical final ordering.
        global_tail = []
        while clone and clone[-1] in GLOBAL_POLICY_TRAILING:
            global_tail.insert(0, clone.pop())
        learning.append((source, hostlist, found, clone, global_tail))
    # Native numbers account for *all* regular executable profiles, including
    # Voice/IPSET and unknown profiles skipped for learning.
    ordinary_numbers = [r["native_number"] for r in working
                        if r["native_number"] is not None]
    if ordinary_numbers != list(range(1, len(ordinary_numbers) + 1)):
        raise AttributionError("nonsequential native ordinary profiles")
    next_number = len(ordinary_numbers)

    projected = original_text.split()
    result = list(working)
    for source, hostlist, found, clone, global_tail in learning:
        next_number += 1
        native_inbox = str(RAW_PATH.parent /
                           f"learning-{owner_id}-{next_number}.txt")
        projected.extend(["--new", *clone,
                          f"--hostlist-auto={native_inbox}",
                          "--hostlist-auto-retrans-reset=0",
                          *global_tail])
        result.append({
            "native_number": next_number,
            "role": "learning",
            "source_profile": source["id"],
            "source_sha256": source["source_sha256"],
            "selector": source["selector"],
            "hostlist": hostlist,
            "found_source_id": found,
            "auto_inbox": native_inbox,
            "debug_identity": str(DEBUG_PATH),
            "origin_status": "qualified-source-proposal",
        })
    if learning:
        # The original global option is inserted exactly once, not into
        # every learning profile; provenance comes from its unique inbox.
        if not projected[0].startswith("--port="):
            raise AttributionError("original native preamble not qualified")
        projected.insert(1, f"--hostlist-auto-debug={DEBUG_PATH}")
        planned = ("\n".join(projected) + "\n").encode("utf-8")
    else:
        planned = original  # all/list and no-eligible auto must not change argv
    try:
        final_rows = segments(_text(planned))
    except ExclusionError as exc:
        raise AttributionError("learning tier exceeds native profile limit") from exc
    if len(final_rows) != len(rows) + len(learning) or len(planned) > ARGS_LIMIT:
        raise AttributionError("unbounded or misaligned native learning tier")
    result.append({
        "native_number": 0, "role": "excluded",
        "source_profile": records[-1].get("id"),
        "source_sha256": None, "selector": None, "hostlist": None,
        "found_source_id": None, "auto_inbox": None, "debug_identity": None,
        "origin_status": "unknown-native-default",
    })
    return planned, {
        "schema": 3, "evidence": LEARNING_PROPOSAL,
        "activation_authorized": False,
        "generation": owner_id, "owner_operation_id": owner_id,
        "owner_candidate_sha256": owner_candidate_sha256,
        "mode": mapping["mode"],
        "original_args_sha256": _sha(original),
        "final_args_sha256": _sha(planned),
        "profiles": result,
    }



def plan_trailing_observer(mapping: dict, original: bytes, *, owner_id: str,
                           owner_candidate_sha256: str, raw_path: str,
                           debug_path: str, tcp_ports: str,
                           policy_release: Path | None = None) -> tuple[bytes, dict]:
    """Plan the P0 no-action tail from the original same-build source map.

    This is strictly an OFFLINE proposal: it never edits the sealed release,
    creates input/debug files, starts dvtws2, or authorizes a committed owner.
    Its schema-2-shaped output deliberately uses a non-authorizing marker.
    The original FD9 integration must separately validate file ownership,
    final native argv, real process and raw/debug identity before sealing an
    authorized schema-2 map. A proposed map MUST NOT reach the running owner.
    """
    if (not isinstance(original, bytes) or not original or len(original) > 256 * 1024
            or b"\x00" in original):
        raise AttributionError("invalid original argv")
    try:
        args = original.decode("utf-8").split()
    except UnicodeError as exc:
        raise AttributionError("invalid original encoding") from exc
    if (not isinstance(mapping, dict) or mapping.get("schema") != 1
            or mapping.get("mode") != "auto"
            or mapping.get("evidence") != NONACTIVATING
            or mapping.get("observer_attached") is not False
            or mapping.get("activation_authorized") is not False
            or mapping.get("final_args_sha256") != hashlib.sha256(original).hexdigest()
            or not isinstance(owner_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", owner_id)
            or mapping.get("generation") != owner_id
            or not isinstance(owner_candidate_sha256, str)
            or not re.fullmatch(r"[a-f0-9]{64}", owner_candidate_sha256)):
        raise AttributionError("untrusted original source map or owner")
    if (len(args) < 2 or not args[0].startswith("--port=")
            or any(a.startswith("--hostlist-auto") for a in args)):
        raise AttributionError("existing auto observer or unsupported argv")
    if raw_path != str(RAW_PATH) or debug_path != str(DEBUG_PATH):
        raise AttributionError("unqualified observation file paths")
    if (not isinstance(tcp_ports, str) or
            not re.fullmatch(r"[0-9]+(?:-[0-9]+)?(?:,[0-9]+(?:-[0-9]+)?)*", tcp_ports)):
        raise AttributionError("invalid TCP observer ports")
    items = tcp_ports.split(",")
    if len(items) > 256:
        raise AttributionError("too many TCP observer port selectors")
    seen_ports: set[int] = set()
    for item in items:
        start, dash, stop = item.partition("-")
        first, last = int(start), int(stop) if dash else int(start)
        if not 1 <= first <= last <= 65535:
            raise AttributionError("invalid TCP observer port range")
        selected = set(range(first, last + 1))
        if selected & seen_ports:
            raise AttributionError("overlapping TCP observer ports")
        seen_ports.update(selected)

    source_profiles = mapping.get("profiles")
    if not isinstance(source_profiles, list) or not 1 <= len(source_profiles) <= 255:
        raise AttributionError("invalid original native profiles")
    rows = []
    numbers = []
    defaults = 0
    for row in source_profiles:
        if not isinstance(row, dict):
            raise AttributionError("invalid original profile row")
        no, status, hostlist = row.get("native_number"), row.get("status"), row.get("hostlist")
        if no is not None:
            if type(no) is not int or not 0 <= no <= 254:
                raise AttributionError("invalid original profile number")
            numbers.append(no)
        if no == 0:
            defaults += 1
            if status != "unknown-native-default" or hostlist is not None:
                raise AttributionError("invalid implicit native default")
        if status == "known-hostlist":
            if (row.get("role") != "strategy" or row.get("authored_has_ipset")
                    or row.get("source_has_ipset") or not isinstance(hostlist, str)
                    or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", hostlist)
                    or row.get("selector") != f"<HOSTLIST:{hostlist}>"):
                raise AttributionError("untrusted known HOSTLIST provenance")
        elif hostlist is not None:
            raise AttributionError("non-HOSTLIST origin unexpectedly labeled")
        rows.append({"native_number": no, "status": status, "hostlist": hostlist})
    positives = [no for no in numbers if no > 0]
    if (defaults != 1 or len(numbers) != len(set(numbers))
            or set(positives) != set(range(1, len(positives) + 1))
            or len(positives) >= 255):
        raise AttributionError("nonsequential original executable profile order")

    observer = len(positives) + 1
    planned = [args[0], f"--hostlist-auto-debug={debug_path}", *args[1:],
               "--new", f"--filter-tcp={tcp_ports}", "--filter-l7=http,tls",
               f"--hostlist-auto={raw_path}", "--hostlist-auto-fail-threshold=1",
               "--hostlist-auto-retrans-reset=0"]
    output = ("\n".join(planned) + "\n").encode("utf-8")
    if policy_release is not None:
        output = _attach_original_global_exclusions(policy_release, original, output)
    if len(output) > 256 * 1024:
        raise AttributionError("planned native arguments exceed safety limit")
    rows.append({"native_number": observer, "status": "observer", "hostlist": None})
    proposal = {"schema": 2, "generation": owner_id,
                "evidence": "P2F_OFFLINE_PLAN_ONLY",
                "owner_operation_id": owner_id,
                "owner_candidate_sha256": owner_candidate_sha256,
                "final_args_sha256": hashlib.sha256(output).hexdigest(),
                "mode": "auto", "raw_path": raw_path, "debug_path": debug_path,
                "observer_native_number": observer, "profiles": rows}
    return output, proposal


def lookup(mapping: dict, generation: str, final: bytes, native_number: int) -> dict | None:
    """A stale/missing number is unknown; the future worker uses shared fallback.

    Excluded records are returned as excluded, never converted to HOSTLIST.
    Protected map/process/debug/pending publication is a separate P2 boundary.
    """
    if (not isinstance(mapping, dict) or type(native_number) is not int or native_number < 0 or mapping.get("schema") != 1
            or mapping.get("generation") != generation
            or mapping.get("final_args_sha256") != _sha(final)):
        return None
    records = mapping.get("profiles")
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        return None
    matches = [row for row in records if row.get("native_number") == native_number]
    return dict(matches[0]) if len(matches) == 1 else None

# P2d same-build read-only provenance capture. Only the original orchestrator
# calls the CLI; the original FD9 may now promote a source-verified
# native candidate before sealing, while the launcher/epoch safety gate
# still refuses an unqualified active owner.
import json
import os


ORIGIN_FILE = "auto-detect-source-map.json"
CAPTURE = "auto-detect-capture"
NONACTIVATING = "ORIGINAL_SHARED_GENERATOR_CAPTURE_NONACTIVATING"


def _capture_file(path: Path, limit: int = ARGS_LIMIT, owner_uid: int | None = None) -> bytes:
    import stat
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or before.st_mode & 0o022 or before.st_size > limit
            or (owner_uid is not None and before.st_uid != owner_uid)):
        raise AttributionError("unsafe staged original-generator artifact")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        actual = os.fstat(fd)
        if (before.st_ino, before.st_dev, before.st_size) != (
                actual.st_ino, actual.st_dev, actual.st_size):
            raise AttributionError("changed original-generator stage")
        content = os.read(fd, limit + 1)
        final = os.fstat(fd)
        if (len(content) > limit or
                (actual.st_dev, actual.st_ino, actual.st_size, actual.st_mtime_ns) !=
                (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns)):
            raise AttributionError("racing original-generator stage")
        return content
    finally:
        os.close(fd)


def _capture_profiles(trace: Path, name: str) -> list[bytes]:
    folder = trace / name
    if folder.is_symlink() or not folder.is_dir():
        raise AttributionError("missing original-generator profile stage")
    entries = sorted(folder.iterdir(), key=lambda x: int(x.name) if x.name.isdecimal() else -1)
    if any(not x.name.isdecimal() or x.name.startswith("0") for x in entries):
        raise AttributionError("unknown original-generator stage artifact")
    if len(entries) > profile_policy.MAX_PROFILES or (
            {int(x.name) for x in entries} != set(range(1, len(entries) + 1))):
        raise AttributionError("missing or duplicate profile stage")
    return [_capture_file(folder / str(n)) for n in range(1, len(entries) + 1)]


def publish_origin_map(workspace: Path, release: Path, mode: str) -> dict:
    """Bounded same-build source map; no mutation to engine args or Config.

    This is *not* auto_detect_owner.py's schema=2 generation authorization.
    Missing/mismatched origin data MUST never be interpreted as known HOSTLIST.
    """
    workspace, release = Path(workspace), Path(release)
    if (not re.fullmatch(r"[a-f0-9]{32}", workspace.name)
            or release != workspace / "release" or mode != "auto"
            or workspace.is_symlink() or release.is_symlink()
            or not workspace.is_dir() or not release.is_dir()):
        raise AttributionError("not an original common Auto-detect candidate")
    trace = workspace / CAPTURE
    if trace.is_symlink() or not trace.is_dir():
        raise AttributionError("original generator capture is missing")
    final = _capture_file(release / "dvtws.args")
    assembled = _capture_file(trace / "assembled")
    # Captured overlay tokens identify the only permitted generated exclusion
    # mutations (they are never reused as inclusion/HOSTLIST origins).
    overlay_bytes = _capture_file(trace / "overlays")
    overlays = tuple(overlay_bytes.decode("utf-8").splitlines())
    if len(overlays) > 2 or len(set(overlays)) != len(overlays):
        raise AttributionError("invalid original-generator exclusion overlay")
    voice_path = release / "voice.conf"
    if not voice_path.exists() or voice_path.is_symlink():
        raise AttributionError("missing explicit native Voice split artifact")
    result = build_map(
        generation=workspace.name, mode=mode,
        strategy=_capture_file(workspace / "traffic.input"),
        bindings=_capture_file(trace / "bindings"),
        effective=_capture_profiles(trace, "effective"),
        normalized=_capture_profiles(trace, "normalized"),
        resolved=_capture_profiles(trace, "resolved"),
        ordinary=_capture_file(release / "traffic-user.conf"),
        voice=_capture_file(voice_path),
        extra=_capture_file(release / "extra.conf"),
        preamble=_capture_file(trace / "preamble"),
        assembled=assembled, final=final, overlays=overlays,
    )
    result["evidence"] = NONACTIVATING
    result["observer_attached"] = False
    result["activation_authorized"] = False
    # The P2c consumer requires a DIFFERENT (not yet emitted) schema=2 map
    # and an actual trailing native observer. This file cannot pass that gate.
    destination = release / ORIGIN_FILE
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    if len(raw) > 262144:
        raise AttributionError("original generator map size exceeded")
    # Never expose an incomplete source map or silently replace a previous
    # generation's evidence. Both links are inside the same sealed release.
    pending = release / ("." + ORIGIN_FILE + ".pending")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("original generator map already exists")
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            with os.fdopen(fd, "wb", closefd=False) as output:
                output.write(raw)
                output.flush()
                os.fsync(fd)
        finally:
            os.close(fd)
        os.link(pending, destination)
    finally:
        pending.unlink(missing_ok=True)
    parent = os.open(release, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(parent)
    finally:
        os.close(parent)
    return result



def preflight_original_observer(workspace: Path, candidate_digest: str) -> dict:
    """Read-only preflight under the *existing* FD9 after native PHP Config proof.

    A verified source map and plan belong to the same shared-work ID; the
    candidate digest is obtained by the caller from native
    shared_apply_config preflight, never recomputed from a second parser.
    This returns a bounded proof *only to the caller*. No files are written,
    and it cannot create an authorized schema-2 map or process owner.
    """
    work = Path(workspace)
    uid = os.geteuid()
    if (not re.fullmatch(r"[a-f0-9]{32}", work.name)
            or not re.fullmatch(r"[a-f0-9]{64}", candidate_digest)
            or work.is_symlink() or not work.is_dir()
            or work.stat().st_uid != uid or work.stat().st_mode & 0o077):
        raise AttributionError("untrusted original common candidate workspace")
    release = work / "release"
    if (release.is_symlink() or not release.is_dir()
            or release.stat().st_uid != uid):
        raise AttributionError("untrusted shared release")
    plan = json.loads(_capture_file(work / "plan.json",
                                    limit=4 * 1024 * 1024, owner_uid=uid))
    if (not isinstance(plan, dict) or plan.get("page") not in {"voice", "strategies"}
            or not isinstance(plan.get("candidate"), dict)
            or not isinstance(plan.get("changed_fields"), list)
            or not isinstance(plan.get("dependencies"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", plan["dependencies"])):
        raise AttributionError("untrusted original native Apply plan")
    source = json.loads(_capture_file(release / ORIGIN_FILE, owner_uid=uid))
    original = _capture_file(release / "dvtws.args", owner_uid=uid)
    tcp = _capture_file(release / "tcp-ports.txt", owner_uid=uid).decode("ascii").strip()
    proposed, mapping = plan_trailing_observer(
        source, original, owner_id=work.name,
        owner_candidate_sha256=candidate_digest,
        raw_path=str(RAW_PATH),
        debug_path=str(DEBUG_PATH),
        tcp_ports=tcp, policy_release=release,
    )
    if mapping["evidence"] != "P2F_OFFLINE_PLAN_ONLY":
        raise AttributionError("observer proposal unexpectedly authorizes activation")
    return {
        "evidence": "P2F_ORIGINAL_FD9_PREFLIGHT_NONACTIVATING",
        "generation": work.name,
        "native_candidate_sha256": candidate_digest,
        "original_args_sha256": hashlib.sha256(original).hexdigest(),
        "proposed_args_sha256": hashlib.sha256(proposed).hexdigest(),
        "observer_native_number": mapping["observer_native_number"],
    }



def preflight_learning_tier(workspace: Path, candidate_digest: str) -> dict:
    """Read-only, candidate-locked TZ6v4 projection under the original FD9.

    This is deliberately separate from promote_original_preview(): it cannot
    create an executable generation map, native producer or runtime epoch.
    Existing FD9 source/Config preflight is reused, never relaxed.
    """
    original_proof = preflight_original_observer(workspace, candidate_digest)
    work = Path(workspace)
    release = work / "release"
    source = json.loads(_capture_file(release / ORIGIN_FILE, owner_uid=os.geteuid()))
    original = _capture_file(release / "dvtws.args", owner_uid=os.geteuid())
    if _sha(original) != original_proof["original_args_sha256"]:
        raise AttributionError("original FD9 source changed during preflight")
    planned, proposal = plan_learning_tier(
        source, original, owner_id=work.name,
        owner_candidate_sha256=candidate_digest)
    if (proposal["evidence"] != LEARNING_PROPOSAL
            or proposal["activation_authorized"] is not False
            or proposal["final_args_sha256"] != _sha(planned)):
        raise AttributionError("learning preflight unexpectedly authorized runtime")
    from auto_detect_owner import _valid_learning_proposal
    serialized = json.dumps(proposal, sort_keys=True, separators=(",", ":")).encode()
    # A second exact native-order reader independently rejects map/argv
    # mismatches. It cannot unlock the installed schema-2 production owner.
    verified = _valid_learning_proposal(
        serialized, {"id": work.name, "candidate": candidate_digest},
        original, planned)
    learning = [row for row in proposal["profiles"] if row["role"] == "learning"]
    if [row["native_number"] for row in learning] != [n for n, _, _ in verified]:
        raise AttributionError("learning proposal differs from native attestation")
    return {
        "evidence": "TZ6V4_ORIGINAL_FD9_LEARNING_PREFLIGHT_NONACTIVATING",
        "generation": work.name,
        "native_candidate_sha256": candidate_digest,
        "original_args_sha256": original_proof["original_args_sha256"],
        "proposed_args_sha256": _sha(planned),
        "learning_native_numbers": [row["native_number"] for row in learning],
        "learning_hostlists": [row["hostlist"] for row in learning],
    }



def _secure_new_file(path: Path, content: bytes) -> None:
    """Sealed-candidate workspace only; never replace an existing witness."""
    if path.exists() or path.is_symlink() or not isinstance(content, bytes):
        raise AttributionError("original generation output already exists")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)


def _authorized_projection(work: Path, digest: str) -> tuple[bytes, bytes, bytes, dict]:
    # Use the exact P2f original-FD9 gate; never infer origin from final argv.
    preflight_original_observer(work, digest)
    release = work / "release"
    original = _capture_file(release / "dvtws.args", owner_uid=os.geteuid())
    source = json.loads(_capture_file(release / ORIGIN_FILE, owner_uid=os.geteuid()))
    tcp = _capture_file(release / "tcp-ports.txt", owner_uid=os.geteuid()).decode("ascii").strip()
    proposed, record = plan_trailing_observer(
        source, original, owner_id=work.name,
        owner_candidate_sha256=digest, raw_path=str(RAW_PATH),
        debug_path=str(DEBUG_PATH), tcp_ports=tcp, policy_release=release)
    record["evidence"] = "ORIGINAL_SHARED_GENERATOR_CAPTURE"
    encoded = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
    # The production owner's schema-2 verifier remains the one authority.
    from auto_detect_owner import _valid_map
    _valid_map(encoded, {"id": work.name, "candidate": digest}, proposed)
    return original, proposed, encoded, record


def stage_original_preview(workspace: Path, candidate_digest: str) -> dict:
    """Seal a real common-FD9 *inert* observer candidate, not a running map.

    Original engine argv is never changed. Unlike a live --hostlist-auto,
    this cannot collect raw events while the minute worker is absent.
    """
    work = Path(workspace)
    original, proposed, encoded, record = _authorized_projection(work, candidate_digest)
    release = work / "release"
    if _capture_file(release / "dvtws.args", owner_uid=os.geteuid()) != original:
        raise AttributionError("original engine argv changed during preview")
    record["evidence"] = "P2H_ORIGINAL_FD9_SEALED_PREVIEW_NONACTIVATING"
    record["activation_authorized"] = False
    raw = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
    # There is deliberately no auto-detect-generation.json: the running-owner
    # consumer MUST reject the preview and ordinary dvtws.args is unchanged.
    names = ("auto-detect-observer-preview.args", "auto-detect-observer-preview.json")
    for name in names:
        if (release / name).exists() or (release / name).is_symlink():
            raise AttributionError("observer preview already staged")
    _secure_new_file(release / names[0], proposed)
    _secure_new_file(release / names[1], raw)
    folder = os.open(release, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                     getattr(os, "O_NOFOLLOW", 0))
    try:
        os.fsync(folder)
    finally:
        os.close(folder)
    verify_original_preview(work, candidate_digest)
    return record


def verify_original_preview(workspace: Path, candidate_digest: str) -> dict:
    """Regenerate and compare this sealed inert proposal with original bytes."""
    work = Path(workspace)
    original, proposed, _, expected = _authorized_projection(work, candidate_digest)
    release = work / "release"
    observed_args = _capture_file(release / "auto-detect-observer-preview.args",
                                  owner_uid=os.geteuid())
    observed = json.loads(_capture_file(release / "auto-detect-observer-preview.json",
                                        owner_uid=os.geteuid()))
    expected["evidence"] = "P2H_ORIGINAL_FD9_SEALED_PREVIEW_NONACTIVATING"
    expected["activation_authorized"] = False
    if (observed_args != proposed or observed != expected
            or _capture_file(release / "dvtws.args", owner_uid=os.geteuid()) != original
            or (release / "auto-detect-generation.json").exists()
            or (release / "auto-detect-generation.json").is_symlink()):
        raise AttributionError("original FD9 preview is stale, changed, or activated")
    # The real running-owner gate must refuse a nonactivating preview.
    from auto_detect_owner import _valid_map, GenerationRefused
    try:
        _valid_map(json.dumps(expected).encode(), {"id": work.name,
                   "candidate": candidate_digest}, proposed)
    except GenerationRefused:
        pass
    else:
        raise AttributionError("preview incorrectly authorizes running engine")
    return expected



def verify_original_promotion(workspace: Path, candidate_digest: str) -> dict:
    """Recheck the SAME original source-profile map and final authorized argv.

    Only source-verified, generation-bound original FD9 output is accepted.
    This is a read-only prelaunch verifier, not a second process owner or
    permission to bypass the original epoch/queue/FD9 pretraffic gates.
    """
    from auto_detect_owner import _valid_map, MAP_NAME
    work = Path(workspace)
    if (not re.fullmatch(r"[a-f0-9]{32}", work.name) or
            not re.fullmatch(r"[a-f0-9]{64}", candidate_digest)):
        raise AttributionError("invalid original promoted generation")
    release = work / "release"
    final = _capture_file(release / "dvtws.args", owner_uid=os.geteuid())
    raw = _capture_file(release / MAP_NAME, owner_uid=os.geteuid())
    source = json.loads(_capture_file(release / ORIGIN_FILE, owner_uid=os.geteuid()))
    if (not isinstance(source, dict) or source.get("generation") != work.name
            or source.get("mode") != "auto"
            or source.get("evidence") != NONACTIVATING
            or source.get("activation_authorized") is not False
            or source.get("observer_attached") is not False
            or not isinstance(source.get("profiles"), list)
            or any(not isinstance(row, dict) or
                   not {"native_number", "status", "hostlist"} <= set(row)
                   for row in source["profiles"])):
        raise AttributionError("untrusted original source for promoted observer")
    record, _ = _valid_map(raw, {"id": work.name,
                                 "candidate": candidate_digest}, final)
    witness = release / "dvtws.args.global-policy.json"
    if witness.exists() or witness.is_symlink():
        from global_exclusions import audit
        policy = json.loads(_capture_file(
            witness, limit=16384, owner_uid=os.geteuid()))
        if (not isinstance(policy, dict) or set(policy) !=
                {"schema", "argv_sha256", "profiles"} or
                type(policy["schema"]) is not int or policy["schema"] != 1 or
                policy["argv_sha256"] != _sha(final) or
                type(policy["profiles"]) is not int or
                policy["profiles"] != len(segments(_text(final)))):
            raise AttributionError("promoted observer global policy witness changed")
        audit(_text(final), *_original_global_policy_paths(release))
    expected_profiles = [
        {"native_number": row["native_number"], "status": row["status"],
         "hostlist": row["hostlist"]}
        for row in source["profiles"]
    ]
    expected_profiles.append({
        "native_number": record["observer_native_number"],
        "status": "observer", "hostlist": None,
    })
    if (record["profiles"] != expected_profiles or
            not re.fullmatch(r"[a-f0-9]{64}",
                             str(source.get("final_args_sha256", ""))) or
            any((release / name).exists() or (release / name).is_symlink()
                for name in (
                    "auto-detect-observer-preview.args",
                    "auto-detect-observer-preview.json",
                    ".auto-detect-final.args.pending",
                    ".auto-detect-generation.json.pending",
                ))):
        raise AttributionError("promoted native owner differs from original source")
    return record


def promote_original_preview(workspace: Path, candidate_digest: str) -> dict:
    """Promote an already reverified P2h original-FD9 preview BEFORE seal.

    Both files are staged as root-owned write-once regular files. No engine,
    kernel, Config, producer inode or user HOSTLIST is touched here. A torn
    candidate remains unsealed and cannot be executed by shared Apply.
    """
    from auto_detect_owner import MAP_NAME
    work = Path(workspace)
    verify_original_preview(work, candidate_digest)
    original, planned, encoded, record = _authorized_projection(
        work, candidate_digest)
    release = work / "release"
    live_args = release / "dvtws.args"
    final_map = release / MAP_NAME
    staged_args = release / ".auto-detect-final.args.pending"
    staged_map = release / ".auto-detect-generation.json.pending"
    policy_path = release / "dvtws.args.global-policy.json"
    staged_policy = release / ".dvtws.args.global-policy.json.pending"
    has_policy = policy_path.exists() or policy_path.is_symlink()
    if has_policy and (staged_policy.exists() or staged_policy.is_symlink()):
        raise AttributionError("partial original global policy promotion")
    if (_capture_file(live_args, owner_uid=os.geteuid()) != original or
            any(path.exists() or path.is_symlink() for path in
                (final_map, staged_args, staged_map))):
        raise AttributionError("original observer promotion already modified")
    _secure_new_file(staged_args, planned)
    _secure_new_file(staged_map, encoded)
    if has_policy:
        # Existing Stage 3 digest/count applies to the original generator.
        # Only the new, audited native observer is allowed to change it.
        proof = json.loads(_capture_file(
            policy_path, limit=16384, owner_uid=os.geteuid()))
        if (proof.get("argv_sha256") != _sha(original) or
                proof.get("profiles") != len(segments(_text(original)))):
            raise AttributionError("stale original global policy during promotion")
        renewed = {"schema": 1, "argv_sha256": _sha(planned),
                   "profiles": len(segments(_text(planned)))}
        _secure_new_file(staged_policy, (
            json.dumps(renewed, sort_keys=True,
                                    separators=(",", ":")) + "\n").encode())
    if (_capture_file(live_args, owner_uid=os.geteuid()) != original or
            _capture_file(staged_args, owner_uid=os.geteuid()) != planned or
            _capture_file(staged_map, owner_uid=os.geteuid()) != encoded):
        raise AttributionError("changed original observer promotion candidate")
    os.replace(staged_args, live_args)
    os.replace(staged_map, final_map)
    if has_policy:
        os.replace(staged_policy, policy_path)
    for name in ("auto-detect-observer-preview.args",
                 "auto-detect-observer-preview.json"):
        (release / name).unlink()
    directory = os.open(release, os.O_RDONLY |
                        getattr(os, "O_DIRECTORY", 0) |
                        getattr(os, "O_NOFOLLOW", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    if verify_original_promotion(work, candidate_digest) != record:
        raise AttributionError("original observer promotion verification failed")
    return record




# TZ6v4: sealed candidate promotion now has an exact *schema3* counterpart.
# This is the original shared release candidate writer (BEFORE bundle seal),
# not a second runtime launcher, public Config writer or background worker.
# No installed flow invokes it until the same original FD9/P2a/P2c/ACK
# lifecycle can fully own the promoted native generation.
def _learning_promotion_projection(
    workspace: Path, candidate_digest: str,
) -> tuple[bytes, bytes, bytes, dict, dict]:
    from auto_detect_owner import _valid_learning_active, LEARNING_ACTIVE
    work = Path(workspace)
    # The original source/Config-candidate gate still runs first. It proves
    # the original candidate BEFORE any promotion or executable argv edits.
    original_preflight = preflight_learning_tier(work, candidate_digest)
    release = work / "release"
    original = _capture_file(release / "dvtws.args", owner_uid=os.geteuid())
    if _sha(original) != original_preflight["original_args_sha256"]:
        raise AttributionError("learning_original_candidate_changed")
    source = json.loads(_capture_file(
        release / ORIGIN_FILE, owner_uid=os.geteuid()))
    projected, proposal = plan_learning_tier(
        source, original, owner_id=work.name,
        owner_candidate_sha256=candidate_digest)
    learning = [row for row in proposal["profiles"]
                if row["role"] == "learning"]
    if (not learning or proposal["mode"] != "auto" or
            [row["native_number"] for row in learning] !=
            original_preflight["learning_native_numbers"] or
            _sha(projected) != original_preflight["proposed_args_sha256"]):
        raise AttributionError("learning_active_candidate_is_not_qualified")
    # Reuse Stage 3 global IPSET/domain exclusion audit; ordinary working
    # profiles and clones must retain the same effective global exclusion.
    policy_file = release / "dvtws.args.global-policy.json"
    has_policy = policy_file.exists() or policy_file.is_symlink()
    if has_policy:
        from global_exclusions import audit
        details = json.loads(_capture_file(
            policy_file, limit=16384, owner_uid=os.geteuid()))
        if (not isinstance(details, dict) or set(details) !=
                {"schema", "argv_sha256", "profiles"} or
                details["schema"] != 1 or
                details["argv_sha256"] != _sha(original) or
                details["profiles"] != len(segments(_text(original)))):
            raise AttributionError("learning_original_global_policy_mismatch")
        args = _original_global_policy_paths(release)
        audit(_text(original), *args)
        audit(_text(projected), *args)
    active = {
        **proposal, "evidence": LEARNING_ACTIVE,
        "activation_authorized": True,
    }
    encoded = (json.dumps(
        active, sort_keys=True, separators=(",", ":")) + "\n").encode()
    independent = _valid_learning_active(
        encoded, {"id": work.name, "candidate": candidate_digest},
        source, original, projected)
    if ([row["native_number"] for row in learning] !=
            [number for number, _, _ in independent]):
        raise AttributionError("learning_active_not_independently_verified")
    return original, projected, encoded, active, details if has_policy else None


def verify_learning_promotion(workspace: Path, candidate_digest: str) -> dict:
    """Read-only exact verification of one *promoted* schema3 release.

    This does not grant process or FD9 permission. The live attester must
    independently verify the SAME sealed candidate and active runtime.
    """
    from auto_detect_owner import _valid_learning_active, MAP_NAME
    work = Path(workspace)
    if (not re.fullmatch(r"[0-9a-f]{32}", work.name) or
            not re.fullmatch(r"[0-9a-f]{64}", candidate_digest)):
        raise AttributionError("invalid_learning_promoted_generation")
    release = work / "release"
    old = _capture_file(release / "dvtws.original.args",
                        owner_uid=os.geteuid())
    final = _capture_file(release / "dvtws.args",
                          owner_uid=os.geteuid())
    mapping_raw = _capture_file(release / MAP_NAME,
                                owner_uid=os.geteuid())
    source = json.loads(_capture_file(
        release / ORIGIN_FILE, owner_uid=os.geteuid()))
    from auto_detect_owner import LEARNING_ACTIVE
    projected, expected = plan_learning_tier(
        source, old, owner_id=work.name,
        owner_candidate_sha256=candidate_digest)
    expected = {**expected, "evidence": LEARNING_ACTIVE,
                "activation_authorized": True}
    if (final != projected or
            json.loads(mapping_raw) != expected or
            not _valid_learning_active(
                mapping_raw,
                {"id": work.name, "candidate": candidate_digest},
                source, old, final)):
        raise AttributionError("learning_promotion_differs_from_original_native_source")
    forbidden = (
        ".dvtws.original.args.learning.pending",
        ".dvtws.args.learning.pending",
        ".auto-detect-generation.learning.pending",
        ".dvtws.args.global-policy.learning.pending",
        "auto-detect-observer-preview.args",
        "auto-detect-observer-preview.json",
    )
    if any((release / name).exists() or (release / name).is_symlink()
           for name in forbidden):
        raise AttributionError("incomplete_learning_candidate_promotion")
    # If Stage3 created a global policy marker, the existing one remains
    # binding for all ordinary and learning native profiles.
    policy_path = release / "dvtws.args.global-policy.json"
    if policy_path.exists() or policy_path.is_symlink():
        from global_exclusions import audit
        policy = json.loads(_capture_file(
            policy_path, limit=16384, owner_uid=os.geteuid()))
        if (not isinstance(policy, dict) or set(policy) !=
                {"schema", "argv_sha256", "profiles"} or
                policy["schema"] != 1 or
                policy["argv_sha256"] != _sha(final) or
                policy["profiles"] != len(segments(_text(final)))):
            raise AttributionError("learning_promoted_global_policy_mismatch")
        audit(_text(final), *_original_global_policy_paths(release))
    return expected


def _learning_successor_projection(previous: Path, generation: str,
                                  previous_digest: str,
                                  candidate_digest: str) -> dict[str, bytes]:
    """Project identity rebinding; callers must separately qualify Config scope."""
    from auto_detect_owner import LEARNING_ACTIVE, MAP_NAME, MAX_MAP

    if not re.fullmatch(r"[0-9a-f]{32}", generation) or previous.name == generation:
        raise AttributionError("learning_start_requires_fresh_generation")
    verify_learning_promotion(previous, previous_digest)
    release = previous / "release"
    original = _capture_file(release / "dvtws.original.args", owner_uid=os.geteuid())
    source = json.loads(_capture_file(release / ORIGIN_FILE, limit=MAX_MAP,
                                     owner_uid=os.geteuid()))
    profiles = []
    for index, row in enumerate(source["profiles"]):
        ordinal = index + 1 if index < len(source["profiles"]) - 1 else "default"
        if row["id"] != f"{previous.name}:{ordinal}":
            raise AttributionError("learning_start_source_identity_changed")
        profiles.append({**row, "id": f"{generation}:{ordinal}"})
    source = {**source, "generation": generation, "profiles": profiles}
    args, mapping = plan_learning_tier(source, original, owner_id=generation,
                                      owner_candidate_sha256=candidate_digest)
    mapping.update(evidence=LEARNING_ACTIVE, activation_authorized=True)

    def encode(value: dict) -> bytes:
        return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()

    projection = {ORIGIN_FILE: encode(source), MAP_NAME: encode(mapping), "dvtws.args": args}
    policy = release / "dvtws.args.global-policy.json"
    if policy.exists() or policy.is_symlink():
        projection[policy.name] = encode({"schema": 1, "argv_sha256": _sha(args),
                                          "profiles": len(segments(_text(args)))})
    return projection


def _learning_start_projection(previous: Path, generation: str,
                              candidate_digest: str) -> dict[str, bytes]:
    """Saved-unchanged Start retains its exact single-digest contract."""
    return _learning_successor_projection(
        previous, generation, candidate_digest, candidate_digest)


def verify_learning_start_successor(previous: Path, successor: Path,
                                    candidate_digest: str) -> None:
    """Require the exact sealed predecessor with only epoch identity rebinding."""
    from auto_detect_owner import MAX_MAP
    from shared_apply_seal import _release_hash, verify_seal

    uid = os.geteuid()
    before = verify_seal(previous, owner=uid)
    after = verify_seal(successor, owner=uid)
    projection = _learning_start_projection(previous, successor.name, candidate_digest)
    verify_learning_promotion(successor, candidate_digest)
    replacements = tuple(
        (name, _sha(_capture_file(previous / "release" / name, limit=MAX_MAP, owner_uid=uid)),
         _sha(raw)) for name, raw in projection.items())
    if (_release_hash(previous / "release", uid, replacements=replacements) !=
            after["sha256"]["release"] or verify_seal(previous, owner=uid) != before or
            verify_seal(successor, owner=uid) != after):
        raise AttributionError("learning_start_successor_release_changed")


def verify_learning_changed_successor(previous: Path, successor: Path,
                                      previous_digest: str,
                                      candidate_digest: str, *,
                                      owned_known: dict | None = None,
                                      qualified_candidate_seal_sha256: str | None = None) -> None:
    """Read-only Auto successor proof; never an activation permit.

    The native Config owner independently supplies the old/new logical
    digests. Both complete original seals and their XML/plan sources must
    agree. Do not treat a changed runtime profile, managed file, WAN, port
    or Found write as a scheduler-only edit. An explicit known-list edit
    requires the original compiler or an exact seal already qualified by
    that compiler and bound by the caller's original transaction. This
    detached check does not attest live P1, Config or the WAL authority.
    """
    from auto_detect_owner import MAX_MAP
    from shared_apply_operation import _changed_auto_plan_scope, _changed_auto_model_scope
    from shared_apply_seal import _release_hash, _hash_file, verify_seal, MAX_BYTES

    if (type(previous_digest) is not str or type(candidate_digest) is not str or
            not re.fullmatch(r"[a-f0-9]{64}", previous_digest) or
            not re.fullmatch(r"[a-f0-9]{64}", candidate_digest) or
            previous_digest == candidate_digest or previous.parent != successor.parent or
            previous == successor):
        raise AttributionError("learning_changed_successor_scope_required")
    historical = qualified_candidate_seal_sha256 is not None
    if historical and (owned_known is not None or
            type(qualified_candidate_seal_sha256) is not str or
            not re.fullmatch(r"[a-f0-9]{64}", qualified_candidate_seal_sha256)):
        raise AttributionError("learning_known_edit_historical_scope_required")
    uid = os.geteuid()
    before = verify_seal(previous, owner=uid)
    after = verify_seal(successor, owner=uid)

    def observe():
        if historical and _sha(_capture_file(successor / "bundle-seal.json", 1024, uid)) != qualified_candidate_seal_sha256:
            raise AttributionError("learning_known_edit_historical_seal_changed")
        plan_raw = _capture_file(successor / "plan.json", 65536, uid)
        old_xml = _capture_file(previous / "candidate.xml", 16777216, uid)
        new_xml = _capture_file(successor / "candidate.xml", 16777216, uid)
        if (_sha(plan_raw) != after["sha256"]["plan.json"] or
                _sha(old_xml) != before["sha256"]["candidate.xml"] or
                _sha(new_xml) != after["sha256"]["candidate.xml"]):
            raise AttributionError("learning_changed_successor_sources_changed")
        plan = json.loads(plan_raw)
        managed = ()
        if owned_known is not None or historical:
            _learning_known_edit_models(old_xml, new_xml, plan, previous_digest)
            paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")
            postimages = tuple((path, _hash_file(successor / "release" / path, uid, MAX_BYTES))
                               for path in paths)
            if owned_known is not None:
                _, expected = _learning_known_edit_postimages(old_xml, new_xml, plan,
                                                              previous_digest, owned_known)
                if postimages != expected:
                    raise AttributionError("learning_known_edit_compiler_postimage_changed")
            managed = tuple((path, _hash_file(previous / "release" / path, uid, MAX_BYTES), digest)
                            for path, digest in postimages)
            value = plan
        else:
            value = _changed_auto_plan_scope(plan, previous_digest)
            _changed_auto_model_scope(old_xml, new_xml, value)
        projection = _learning_successor_projection(
            previous, successor.name, previous_digest, candidate_digest)
        verify_learning_promotion(successor, candidate_digest)
        replacements = managed + tuple(
            (name, _sha(_capture_file(previous / "release" / name,
                                     limit=MAX_MAP, owner_uid=uid)), _sha(data))
            for name, data in projection.items())
        if (_release_hash(previous / "release", uid, replacements=replacements) !=
                after["sha256"]["release"] or verify_seal(previous, owner=uid) != before or
                verify_seal(successor, owner=uid) != after):
            raise AttributionError("learning_changed_successor_release_changed")
        if historical and _sha(_capture_file(successor / "bundle-seal.json", 1024, uid)) != qualified_candidate_seal_sha256:
            raise AttributionError("learning_known_edit_historical_seal_changed")
        return value, managed, tuple(sorted(projection.items()))

    if observe() != observe():
        raise AttributionError("learning_changed_successor_witness_changed")


def _retired_managed_projection(release: Path, postimages: tuple,
                                retired_tree_sha256: str, *, owner: int) -> tuple:
    """Project independently supplied retired P1 hashes; no write or authority.

    An ACK-qualified retired full-tree digest is a caller prerequisite. The
    candidate's managed files are not the authority for the old live image.
    """
    from shared_apply_seal import _release_hash, _hash_file, MAX_BYTES

    paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")
    if (type(postimages) is not tuple or len(postimages) != len(paths) or
            type(retired_tree_sha256) is not str or
            not re.fullmatch(r"[a-f0-9]{64}", retired_tree_sha256) or
            any(type(row) is not tuple or len(row) != 2 or row[0] != path or
                type(row[1]) is not str or not re.fullmatch(r"[a-f0-9]{64}", row[1])
                for path, row in zip(paths, postimages))):
        raise AttributionError("learning_retired_successor_managed_projection_invalid")
    replacements = tuple((path, _hash_file(release / path, owner, MAX_BYTES), digest)
                         for path, digest in postimages)
    if _release_hash(release, owner, replacements=replacements) != retired_tree_sha256:
        raise AttributionError("learning_retired_successor_managed_postimage_changed")
    return replacements


def observe_retired_managed_postimages(previous: Path, active: Path,
                                       retired_tree_sha256: str, *, owner: int) -> tuple:
    """Observe the exact ACK-qualified retired tree, never grant authority."""
    from shared_apply_seal import _release_hash, _hash_file, verify_seal, MAX_BYTES

    before = verify_seal(previous, owner=owner)
    paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")

    def observe():
        pins = tuple((path, _hash_file(active / path, owner, MAX_BYTES)) for path in paths)
        _retired_managed_projection(previous / "release", pins,
                                    retired_tree_sha256, owner=owner)
        if (_release_hash(active, owner) != retired_tree_sha256 or
                verify_seal(previous, owner=owner) != before):
            raise AttributionError("learning_retired_managed_observation_changed")
        return pins

    first = observe()
    if observe() != first:
        raise AttributionError("learning_retired_managed_observation_raced")
    return first


def _learning_known_edit_models(old_xml: bytes, new_xml: bytes, plan: dict,
                                 previous_digest: str) -> tuple:
    """Verify exact declared manual known-list delta, without reading P1."""
    from auto_detect_owned_sources import KNOWN_HOSTLISTS
    from config_projection_opnsense import xml_snapshot
    from shared_apply_operation import _saved_start_plan_scope

    if type(plan) is not dict:
        raise AttributionError("learning_known_edit_scope_required")
    fields = plan.get("changed_fields")
    allowed = {"hostlist." + name + "domains" for name in KNOWN_HOSTLISTS}
    if (type(fields) is not list or not fields or
            any(type(field) is not str or field not in allowed for field in fields) or
            len(set(fields)) != len(fields)):
        raise AttributionError("learning_known_edit_scope_required")
    _saved_start_plan_scope({**plan, "changed_fields": []}, previous_digest)
    old, new = xml_snapshot(old_xml), xml_snapshot(new_xml)
    old_host, new_host = old["hostlist"], new["hostlist"]
    if (old["general"].get("enabled") != "1" or new["general"].get("enabled") != "1" or
            old_host.get("mode") != "auto" or new_host.get("mode") != "auto"):
        raise AttributionError("learning_known_edit_scope_required")
    fields_expected = {"hostlist." + name + "domains" for name in KNOWN_HOSTLISTS
                       if old_host.get(name + "domains") != new_host.get(name + "domains")}
    planned = plan["candidate"]["hostlist"]
    if (fields_expected != set(fields) or any(
            type(old_host.get(name + "domains")) is not str or
            type(new_host.get(name + "domains")) is not str or
            planned.get(name + "domains") != new_host.get(name + "domains")
            for name in KNOWN_HOSTLISTS) or
            {**old, "hostlist": {**old_host, **{
                name + "domains": new_host[name + "domains"] for name in KNOWN_HOSTLISTS}}} != new):
        raise AttributionError("learning_known_edit_model_changed")

    return old_host, new_host


def _learning_known_edit_images(old_xml: bytes, new_xml: bytes, plan: dict,
                                     previous_digest: str, owned_known: dict) -> tuple:
    """Use the original compiler to reconstruct exact before/after bytes.

    This is detached byte parity only. The caller must attest the native
    Config digests and owned snapshot under the original locks. Do not use
    mutable current P1 sources to validate a historical candidate.
    """
    from auto_detect_owned_sources import KNOWN_HOSTLISTS
    from neutral_resource_compiler import compile_known_hostlists

    if type(owned_known) is not dict:
        raise AttributionError("learning_known_edit_owned_snapshot_required")
    old_host, new_host = _learning_known_edit_models(old_xml, new_xml, plan, previous_digest)

    def compile_pair(host):
        effective, _, _, supplied = compile_known_hostlists(
            host["youtubedomains"].encode("utf-8"), host["userdomains"].encode("utf-8"),
            owned_known)
        if not supplied:
            raise AttributionError("learning_known_edit_owned_snapshot_required")
        return tuple(("managed/hostlist-" + name + ".txt", effective[name])
                     for name in KNOWN_HOSTLISTS)

    return compile_pair(old_host), compile_pair(new_host)


def _learning_known_edit_postimages(old_xml: bytes, new_xml: bytes, plan: dict,
                                     previous_digest: str, owned_known: dict) -> tuple:
    """Digest projection of the same original compiler, not a second composer."""
    return tuple(tuple((path, _sha(data)) for path, data in image)
                 for image in _learning_known_edit_images(
                     old_xml, new_xml, plan, previous_digest, owned_known))


def verify_learning_retired_successor(previous: Path, successor: Path,
                                     previous_digest: str, candidate_digest: str,
                                     retired_tree_sha256: str, *,
                                     retired_postimages: tuple | None = None,
                                     owned_known: dict | None = None,
                                     qualified_candidate_seal_sha256: str | None = None) -> tuple:
    """Immutable successor of the *qualified* retired P1 tree.

    The caller must independently obtain the full ACK-qualified old tree
    digest from original FD9 WAL/Config/P2 evidence. Legacy schedule/saved
    Start requires unchanged managed postimages. An explicit detached known
    edit requires independent retired pins plus a caller-attested P1 snapshot
    and verifies both compiler outputs separately. No native admission or
    physical authorization follows from this byte proof. Historical proof
    requires the exact seal previously qualified by the original live compiler
    and pinned by the original transaction. A caller-supplied hash alone is
    not evidence of that qualification; this helper does not grant authority.
    """
    from auto_detect_owner import MAX_MAP
    from shared_apply_operation import _saved_start_plan_scope, _changed_auto_plan_scope, _changed_auto_model_scope
    from shared_apply_seal import _release_hash, _hash_file, verify_seal, MAX_BYTES

    if (any(type(value) is not str or not re.fullmatch(r"[a-f0-9]{64}", value)
            for value in (previous_digest, candidate_digest, retired_tree_sha256)) or
            previous.parent != successor.parent or previous == successor):
        raise AttributionError("learning_retired_successor_scope_required")
    historical = qualified_candidate_seal_sha256 is not None
    if historical and (owned_known is not None or
            type(qualified_candidate_seal_sha256) is not str or
            not re.fullmatch(r"[a-f0-9]{64}", qualified_candidate_seal_sha256)):
        raise AttributionError("learning_known_edit_historical_scope_required")
    if (owned_known is not None or historical) and (retired_postimages is None or previous_digest == candidate_digest):
        raise AttributionError("learning_known_edit_scope_required")
    uid = os.geteuid()
    before = verify_seal(previous, owner=uid)
    after = verify_seal(successor, owner=uid)
    paths = ("managed/hostlist-youtube.txt", "managed/hostlist-user.txt")

    def observe():
        if historical and _sha(_capture_file(successor / "bundle-seal.json", 1024, uid)) != qualified_candidate_seal_sha256:
            raise AttributionError("learning_known_edit_historical_seal_changed")
        plan_raw = _capture_file(successor / "plan.json", 65536, uid)
        old_xml = _capture_file(previous / "candidate.xml", 16777216, uid)
        new_xml = _capture_file(successor / "candidate.xml", 16777216, uid)
        if (_sha(plan_raw) != after["sha256"]["plan.json"] or
                _sha(old_xml) != before["sha256"]["candidate.xml"] or
                _sha(new_xml) != after["sha256"]["candidate.xml"]):
            raise AttributionError("learning_retired_successor_sources_changed")
        plan = json.loads(plan_raw)
        compiled = None
        if owned_known is not None:
            compiled = _learning_known_edit_postimages(old_xml, new_xml, plan,
                                                        previous_digest, owned_known)
        elif historical:
            _learning_known_edit_models(old_xml, new_xml, plan, previous_digest)
        elif previous_digest == candidate_digest:
            _saved_start_plan_scope(plan, previous_digest)
        else:
            value = _changed_auto_plan_scope(plan, previous_digest)
            _changed_auto_model_scope(old_xml, new_xml, value)
        identity = _learning_successor_projection(
            previous, successor.name, previous_digest, candidate_digest)
        verify_learning_promotion(successor, candidate_digest)
        postimages = tuple((path, _hash_file(successor / "release" / path, uid, MAX_BYTES))
                           for path in paths)
        retired = postimages if retired_postimages is None else retired_postimages
        managed = _retired_managed_projection(previous / "release", retired,
                                              retired_tree_sha256, owner=uid)
        if compiled is None and not historical:
            if retired != postimages:
                raise AttributionError("learning_retired_successor_managed_postimage_changed")
        elif compiled is not None and compiled != (retired, postimages):
            raise AttributionError("learning_known_edit_compiler_postimage_changed")
        candidate_managed = tuple((path, before_hash, new_hash)
                                  for (path, before_hash, _), (_, new_hash)
                                  in zip(managed, postimages))
        replacements = candidate_managed + tuple(
            (name, _sha(_capture_file(previous / "release" / name, limit=MAX_MAP, owner_uid=uid)),
             _sha(raw)) for name, raw in identity.items())
        if (_release_hash(previous / "release", uid, replacements=replacements) !=
                after["sha256"]["release"] or verify_seal(previous, owner=uid) != before or
                verify_seal(successor, owner=uid) != after):
            raise AttributionError("learning_retired_successor_full_tree_changed")
        if historical and _sha(_capture_file(successor / "bundle-seal.json", 1024, uid)) != qualified_candidate_seal_sha256:
            raise AttributionError("learning_known_edit_historical_seal_changed")
        return tuple((name, digest) for name, _, digest in managed)

    result = observe()
    if observe() != result:
        raise AttributionError("learning_retired_successor_witness_changed")
    return result


def verify_learning_recovery_successor(record: dict, parent: Path) -> tuple:
    """Only the exact rebuilt or saved recovery WAL selects its retired projection.

    Caller must independently hold original FD9 and observe the native
    Config/retirement/physical witnesses; this only verifies immutable bytes.
    """
    from shared_apply_operation import _validate_record, _running_auto_retired_projection
    _validate_record(record)
    if not _running_auto_retired_projection(record):
        raise AttributionError("learning_recovery_successor_scope_required")
    detail = record["detail"]
    marker = record["running_auto_origin"]
    pins = (tuple(tuple(row) for row in marker["retired_postimages"])
            if marker["schema"] == 2 else None)
    result = verify_learning_retired_successor(parent / record["previous"]["id"],
        parent / detail["id"], detail["base"], detail["candidate"],
        marker["retired_tree_sha256"], **({"retired_postimages": pins} if pins is not None else {}))
    if pins is not None and result != pins:
        raise AttributionError("learning_recovery_retired_postimages_changed")
    return result


def promote_learning_release(workspace: Path, candidate_digest: str) -> dict:
    """Promote native two-tier candidate in the ORIGINAL shared workspace.

    Before the original bundle is sealed, save the original argv, install
    final argv and the exact active schema3 map. The existing shared Apply
    owns later atomic tree activation, process, Config, and IPFW. A crash
    leaves an unsealed/torn candidate that the verifier rejects. The old
    P2f observer promoter stays a separate unchanged schema2 path.
    """
    from auto_detect_owner import MAP_NAME
    work = Path(workspace)
    original, projected, encoded, active, policy = (
        _learning_promotion_projection(work, candidate_digest))
    release = work / "release"
    old_args = release / "dvtws.original.args"
    argv = release / "dvtws.args"
    active_map = release / MAP_NAME
    stage_old = release / ".dvtws.original.args.learning.pending"
    stage_final = release / ".dvtws.args.learning.pending"
    stage_map = release / ".auto-detect-generation.learning.pending"
    policy_path = release / "dvtws.args.global-policy.json"
    stage_policy = release / ".dvtws.args.global-policy.learning.pending"
    if (any(p.exists() or p.is_symlink() for p in (
            old_args, active_map, stage_old, stage_final,
            stage_map, stage_policy)) or
            _capture_file(argv, owner_uid=os.geteuid()) != original):
        raise AttributionError("learning_original_candidate_already_promoted")
    _secure_new_file(stage_old, original)
    _secure_new_file(stage_final, projected)
    _secure_new_file(stage_map, encoded)
    if policy is not None:
        renewed = {
            "schema": 1, "argv_sha256": _sha(projected),
            "profiles": len(segments(_text(projected))),
        }
        _secure_new_file(
            stage_policy, (json.dumps(
                renewed, sort_keys=True, separators=(",", ":")) + "\n").encode())
    if ( _capture_file(argv, owner_uid=os.geteuid()) != original or
         _capture_file(stage_old, owner_uid=os.geteuid()) != original or
         _capture_file(stage_final, owner_uid=os.geteuid()) != projected or
         _capture_file(stage_map, owner_uid=os.geteuid()) != encoded or
         (policy is not None and json.loads(_capture_file(
             policy_path, limit=16384, owner_uid=os.geteuid())) != policy)):
        raise AttributionError("learning_original_candidate_drifted_during_promotion")
    os.replace(stage_old, old_args)
    os.replace(stage_final, argv)
    os.replace(stage_map, active_map)
    if policy is not None:
        os.replace(stage_policy, policy_path)
    directory = os.open(release, os.O_RDONLY |
                        getattr(os, "O_DIRECTORY", 0) |
                        getattr(os, "O_NOFOLLOW", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    if verify_learning_promotion(work, candidate_digest) != active:
        raise AttributionError("learning_candidate_failed_promotion_verify")
    return active


def _require_original_fd9_cli(work: Path) -> None:
    if (not sys.platform.startswith("freebsd") or os.geteuid() != 0
            or work.parent != Path("/var/db/zapret2/shared-work")):
        raise AttributionError("original native FD9 staging only")
    from voice_ipfw_adapter import require_lifecycle_lock
    require_lifecycle_lock()


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] not in {"emit", "preflight", "preflight-learning", "preview", "verify-preview", "promote", "verify-active", "promote-learning", "verify-learning-active"}:
        return 64
    workspace = Path(argv[2])
    try:
        if argv[1] in {"preview", "verify-preview", "promote", "verify-active", "promote-learning", "verify-learning-active"}:
            _require_original_fd9_cli(workspace)
            operations = {
                "preview": stage_original_preview,
                "verify-preview": verify_original_preview,
                "promote": promote_original_preview,
                "verify-active": verify_original_promotion,
                "promote-learning": promote_learning_release,
                "verify-learning-active": verify_learning_promotion,
            }
            record = operations[argv[1]](workspace, argv[3])
            print(json.dumps({
                "schema": record["schema"],
                "generation": workspace.name,
                "learning_native_numbers": [
                    p["native_number"] for p in record["profiles"]
                    if p.get("role") == "learning"
                ] if record["schema"] == 3 else [],
                "observer_native_number": record.get("observer_native_number"),
            }, sort_keys=True))
        elif argv[1] == "preflight-learning":
            _require_original_fd9_cli(workspace)
            print(json.dumps(preflight_learning_tier(workspace, argv[3]),
                             sort_keys=True, separators=(",", ":")))
        elif argv[1] == "preflight":
            print(json.dumps(preflight_original_observer(workspace, argv[3]),
                             sort_keys=True, separators=(",", ":")))
        else:
            publish_origin_map(workspace, workspace / "release", argv[3])
    except (AttributionError, OSError, ValueError, UnicodeError, TypeError) as exc:
        # No malformed or partial original-FD9 candidate is accepted;
        # any promotion failure leaves the candidate unsealed.
        print("P2 source-only provenance unavailable: " + str(exc), file=sys.stderr)
        return 69
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
