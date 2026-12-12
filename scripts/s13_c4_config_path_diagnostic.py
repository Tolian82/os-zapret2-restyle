#!/usr/bin/env python3
"""Privacy-safe C4-B1 *test-only* XML model path change inventory.

No XML values, raw Config, field hashes or attributes are written to Actions
logs. SHA256 digests go only into the root-owned disposable VM witness.
Unknown XML tag names are replaced by stable positional placeholders; known
model tags come exclusively from the published Zapret schema.
Never use this inventory to authorize service Start or a restoration receipt.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET

KNOWN = frozenset((
    "Zapret", "general", "enabled", "waninterface", "divertport",
    "autorestart", "ports", "strategy", "httpargs", "httpsargs",
    "trafficargs", "extraargs", "voice", "telegram", "discord", "x",
    "sip", "custom", "args", "strategylab", "enablequic", "hostlist",
    "mode", "domains", "youtubedomains", "telegramips", "discordips",
    "xips", "sipips", "customips", "userdomains", "excludedomains",
    "excludeipset",
))
MAX_NODES = 256
MAX_DEPTH = 14
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
CHANGE_NAMES = ("value", "attributes", "child_order", "added", "removed")


class InventoryRefused(ValueError):
    pass


def _need(condition: bool, code: str) -> None:
    if not condition:
        raise InventoryRefused(code)


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
        separators=(",", ":"), allow_nan=False).encode("ascii")).hexdigest()


def inventory(raw_xml: bytes) -> dict:
    _need(type(raw_xml) is bytes and 0 < len(raw_xml) < 1048576,
          "config-xml-size")
    try:
        root = ET.fromstring(raw_xml)
    except (ET.ParseError, UnicodeError) as error:
        raise InventoryRefused("config-xml-parse") from error
    _need(root.tag == "opnsense", "config-root")
    models = root.findall("./OPNsense/Zapret")
    _need(len(models) == 1, "config-zapret-unique")
    data = {}

    def walk(node, path, depth):
        _need(depth <= MAX_DEPTH and len(data) < MAX_NODES, "config-model-bounds")
        _need(type(node.tag) is str, "config-non-element")
        _need(path not in data, "config-path-collision")
        children = list(node)
        labels = []
        counts = {}
        for child in children:
            _need(type(child.tag) is str, "config-child-element")
            label = child.tag if child.tag in KNOWN else "unknown"
            count = counts.get(label, 0)
            counts[label] = count + 1
            labels.append((label, count))
        text = node.text
        if text is None or not text.strip():
            text = None
        data[path] = {
            "value": _hash(text),
            "attributes": _hash(sorted(node.attrib.items())),
            "child_order": _hash(labels),
        }
        for child, (label, count) in zip(children, labels):
            walk(child, path + "/" + label + "[" + str(count) + "]", depth + 1)

    walk(models[0], "Zapret", 0)
    return {"schema": 1, "nodes": data}


def version_metadata_only_footprint(raw_xml: bytes) -> dict:
    """A *test-only* strict full Config digest excluding TWO exact metadata nodes.

    Only /opnsense/revision and the 'version' attribute on
    /opnsense/OPNsense/Zapret may differ. Every other subtree, text,
    attribute, ordering and unknown field remains in the digest. This is a
    diagnostic fingerprint, never a recovery authorization.
    """
    import copy
    _need(type(raw_xml) is bytes and 0 < len(raw_xml) < 1048576,
          "config-xml-size")
    try:
        root = copy.deepcopy(ET.fromstring(raw_xml))
    except (ET.ParseError, UnicodeError) as error:
        raise InventoryRefused("config-xml-parse") from error
    _need(root.tag == "opnsense" and len(root.findall("revision")) <= 1,
          "config-root-revision-unique")
    models = root.findall("./OPNsense/Zapret")
    _need(len(models) == 1, "config-zapret-unique")
    version_present = "version" in models[0].attrib
    version_value = models[0].attrib.pop("version", None)
    for revision in root.findall("revision"):
        root.remove(revision)

    def strip_ws(node):
        if not (node.text or "").strip():
            node.text = None
        node.tail = None
        for child in node:
            strip_ws(child)

    strip_ws(root)
    encoded = ET.tostring(root, encoding="utf-8")
    return {
        "full_digest": hashlib.sha256(encoded).hexdigest(),
        "version_present": version_present,
        # Raw version is not in any result; tests may check it via a
        # local caller-scoped predicate without logging user Config values.
        "version_is_nonempty": bool(version_value),
    }


def root_version_matches_declared_schema(raw_xml: bytes, model_xml: bytes) -> bool:
    """Check boot's Zapret/@version against the installed published model.

    Do not leak versions or private Config XML in the result.
    """
    _need(type(model_xml) is bytes and 0 < len(model_xml) < 65536,
          "model-schema-size")
    try:
        declared = ET.fromstring(model_xml)
        config = ET.fromstring(raw_xml)
    except (ET.ParseError, UnicodeError) as error:
        raise InventoryRefused("model-schema-parse") from error
    _need(declared.tag == "model", "model-schema-root")
    versions = declared.findall("version")
    _need(len(versions) == 1 and versions[0].text and
          re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", versions[0].text.strip()),
          "model-schema-version")
    found = config.findall("./OPNsense/Zapret")
    _need(config.tag == "opnsense" and len(found) == 1,
          "config-zapret-unique")
    return found[0].get("version") == versions[0].text.strip()


SCOPE_KNOWN = KNOWN | frozenset((
    "opnsense", "system", "firmware", "plugins", "hostname", "timezone",
    "webgui", "ssh", "dnsserver", "interfaces", "wan", "lan", "lo0",
    "filter", "nat", "rules", "rule", "dhcpd", "unbound", "installedpackages",
    "OPNsense", "revision", "version", "lastchange", "widgets", "theme",
    "syslog", "logging", "snmpd", "ntpd", "cron", "users", "user",
))
MAX_SCOPE_NODES = 300
MAX_SCOPE_DEPTH = 2


def config_scope_inventory(raw_xml: bytes) -> dict:
    """Hashed read-only *whole Config* diagnostic, excluding exact metadata.

    Store only hashes under the disposable witness. Paths contain *only*
    explicit schema-known tags; unknown XML element names are never emitted.
    Depth three is sufficient to locate foreign OPNsense/system subtrees;
    each recorded hash covers the entire subtree below that node.
    """
    import copy
    _need(type(raw_xml) is bytes and 0 < len(raw_xml) < 1048576,
          "config-xml-size")
    try:
        root = copy.deepcopy(ET.fromstring(raw_xml))
    except (ET.ParseError, UnicodeError) as err:
        raise InventoryRefused("config-xml-parse") from err
    _need(root.tag == "opnsense" and len(root.findall("revision")) <= 1,
          "config-root")
    models = root.findall("./OPNsense/Zapret")
    _need(len(models) == 1, "config-zapret-unique")
    for meta in root.findall("revision"):
        root.remove(meta)
    models[0].attrib.pop("version", None)

    def normalize(node):
        if not (node.text or "").strip():
            node.text = None
        node.tail = None
        for child in node:
            normalize(child)

    normalize(root)
    scope = {}

    def walk(node, path, depth):
        _need(len(scope) < MAX_SCOPE_NODES, "config-scope-bounds")
        _need(path not in scope, "config-scope-path-collision")
        scope[path] = hashlib.sha256(
            ET.tostring(node, encoding="utf-8")).hexdigest()
        if depth >= MAX_SCOPE_DEPTH:
            return
        offsets = {}
        for child in list(node):
            label = child.tag if child.tag in SCOPE_KNOWN else "unknown"
            count = offsets.get(label, 0)
            offsets[label] = count + 1
            walk(child, path + "/" + label + "[" + str(count) + "]", depth + 1)

    walk(root, "config", 0)
    return {"schema": 1, "nodes": scope}


def config_scope_changes(first: dict, second: dict, limit: int = 24) -> dict:
    """Select deepest differing path per branch; nothing but safe tags."""
    _need(type(limit) is int and 1 <= limit <= 64, "scope-diff-limit")
    for scope in (first, second):
        _need(type(scope) is dict and set(scope) == {"schema", "nodes"}
              and scope["schema"] == 1 and type(scope["nodes"]) is dict
              and 0 < len(scope["nodes"]) <= MAX_SCOPE_NODES, "scope-schema")
        for path, digest in scope["nodes"].items():
            _need(type(path) is str and len(path) <= 300
                  and type(digest) is str and HEX64.fullmatch(digest),
                  "scope-digest")
    a, b = first["nodes"], second["nodes"]
    drift = sorted(path for path in set(a) | set(b) if a.get(path) != b.get(path))
    smallest = [path for path in drift if not any(
        other.startswith(path + "/") for other in drift if other != path)]
    return {"schema": 1, "changed_scopes": len(drift),
            "truncated": len(smallest) > limit, "paths": smallest[:limit]}


SAFE_ROOT_ATTR_KEYS = frozenset((
    "version", "uuid", "id", "name", "enabled", "schema", "revision",
    # OPNsense stable/26.7 BaseModel::toXML explicitly writes these on
    # versioned model roots, separate from all user Config fields.
    "persisted_at", "description",
))


def zapret_root_attribute_index(raw_xml: bytes) -> dict:
    """Hashes keyed by allowlisted XML names only; no Config values are emitted."""
    _need(type(raw_xml) is bytes and 0 < len(raw_xml) < 1048576,
          "config-xml-size")
    try:
        root = ET.fromstring(raw_xml)
    except (ET.ParseError, UnicodeError) as error:
        raise InventoryRefused("config-xml-parse") from error
    models = root.findall("./OPNsense/Zapret")
    _need(root.tag == "opnsense" and len(models) == 1,
          "config-zapret-unique")
    result = {}
    unknown = []
    for key, value in models[0].attrib.items():
        if key in SAFE_ROOT_ATTR_KEYS:
            result[key] = _hash(value)
        else:
            unknown.append((key, value))
    # Never print an unknown attribute name, and never lose sensitivity
    # to its value or the exact set of its names.
    result["unknown_all"] = _hash(sorted(unknown))
    return {"schema": 1, "attributes": result}


def root_attribute_changes(before: dict, after: dict) -> dict:
    for item in (before, after):
        _need(type(item) is dict and set(item) == {"schema", "attributes"}
              and item["schema"] == 1 and type(item["attributes"]) is dict
              and set(item["attributes"]).issubset(
                  SAFE_ROOT_ATTR_KEYS | {"unknown_all"}) and
              all(type(v) is str and HEX64.fullmatch(v)
                  for v in item["attributes"].values()), "root-attrs-inventory")
    x, y = before["attributes"], after["attributes"]
    delta = []
    for key in sorted(set(x) | set(y)):
        if x.get(key) != y.get(key):
            label = ("unknown" if key == "unknown_all" else key)
            state = ("added" if key not in x else "removed" if key not in y
                     else "changed")
            delta.append({"name": label, "kind": state})
    return {"schema": 1, "changes": delta}


def sorted_metadata_only_footprint(raw_xml: bytes) -> str:
    """Full canonical Config: ignores only revision, Zapret/@version and XML
    attribute ordering; all other names, values and element order are retained.
    The hash is private and only its match boolean can be reported.
    """
    import copy
    _need(type(raw_xml) is bytes and 0 < len(raw_xml) < 1048576,
          "config-xml-size")
    try:
        root = copy.deepcopy(ET.fromstring(raw_xml))
    except (ET.ParseError, UnicodeError) as err:
        raise InventoryRefused("config-xml-parse") from err
    _need(root.tag == "opnsense" and len(root.findall("revision")) <= 1,
          "config-root-revision-unique")
    models = root.findall("./OPNsense/Zapret")
    _need(len(models) == 1, "config-zapret-unique")
    for row in root.findall("revision"):
        root.remove(row)
    models[0].attrib.pop("version", None)

    def canonicalize(node):
        if not (node.text or "").strip():
            node.text = None
        node.tail = None
        attributes = sorted(node.attrib.items())
        node.attrib.clear()
        node.attrib.update(attributes)
        for child in node:
            canonicalize(child)

    canonicalize(root)
    return hashlib.sha256(ET.tostring(root, encoding="utf-8")).hexdigest()



def bounded_boot_metadata_digest(raw_xml: bytes, model_xml: bytes) -> str:
    """Diagnostic only: strict config equality excluding verified BaseModel metadata.

    The stable/26.7 BaseModel::toXML authoritatively emits version, persisted_at
    and description on a versioned root. The declared model XML is required:
    version and description must be valid *for this installed plugin*. Even
    known but foreign values are refused. All other attribute/text/element
    data including every non-Zapret subtree stays in this digest.
    """
    import copy
    _need(type(raw_xml) is bytes and 0 < len(raw_xml) < 1048576 and
          type(model_xml) is bytes and 0 < len(model_xml) < 65536,
          "boot-metadata-xml-size")
    _need(b"<!DOCTYPE" not in raw_xml.upper() and
          b"<!ENTITY" not in raw_xml.upper(), "boot-metadata-dtd-refused")
    try:
        root = copy.deepcopy(ET.fromstring(raw_xml))
        model = ET.fromstring(model_xml)
    except (ET.ParseError, UnicodeError) as error:
        raise InventoryRefused("boot-metadata-parse") from error
    _need(root.tag == "opnsense" and len(root.findall("revision")) <= 1 and
          model.tag == "model" and len(model.findall("version")) == 1 and
          len(model.findall("description")) == 1, "boot-metadata-schema")
    version, description = model.findtext("version"), model.findtext("description")
    _need(version is not None and
          re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is not None and
          description is not None and len(description) <= 200,
          "boot-metadata-declared-model")
    found = root.findall("./OPNsense/Zapret")
    _need(len(found) == 1, "boot-metadata-unique-model")
    target = found[0]
    original_version = target.attrib.get("version")
    if original_version is not None:
        _need(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", original_version)
              is not None and
              tuple(map(int, original_version.split("."))) <=
              tuple(map(int, version.split("."))),
              "boot-metadata-unqualified-version")
    persisted_at = target.attrib.get("persisted_at")
    if persisted_at is not None:
        _need(re.fullmatch(r"[0-9]{9,12}\.[0-9]{2}", persisted_at) is not None
              and int(persisted_at.split(".")[0]) > 946684800,
              "boot-metadata-invalid-timestamp")
    if "description" in target.attrib:
        _need(target.attrib["description"] == description,
              "boot-metadata-foreign-description")
    for item in ("version", "persisted_at", "description"):
        target.attrib.pop(item, None)
    for revision in root.findall("revision"):
        root.remove(revision)

    def canon(node):
        if not (node.text or "").strip():
            node.text = None
        node.tail = None
        attrs = sorted(node.attrib.items())
        node.attrib.clear()
        node.attrib.update(attrs)
        for child in node:
            canon(child)

    canon(root)
    return hashlib.sha256(ET.tostring(root, encoding="utf-8")).hexdigest()


def changes(before: dict, after: dict, limit: int = 32) -> dict:
    _need(type(limit) is int and 1 <= limit <= 256, "diff-limit")
    for snap in (before, after):
        _need(type(snap) is dict and set(snap) == {"schema", "nodes"}
              and snap["schema"] == 1 and type(snap["nodes"]) is dict
              and len(snap["nodes"]) <= MAX_NODES, "diff-schema")
        for path, item in snap["nodes"].items():
            _need(type(path) is str and len(path) <= 800 and
                  type(item) is dict and
                  set(item) == {"value", "attributes", "child_order"} and
                  all(type(v) is str and HEX64.fullmatch(v)
                      for v in item.values()), "diff-inventory")
    left, right = before["nodes"], after["nodes"]
    found = []
    for path in sorted(set(left) | set(right)):
        if path not in left:
            found.append({"path": path, "kind": "added"})
        elif path not in right:
            found.append({"path": path, "kind": "removed"})
        else:
            for name in ("value", "attributes", "child_order"):
                if left[path][name] != right[path][name]:
                    found.append({"path": path, "kind": name})
    return {"schema": 1, "changed_count": len(found), "truncated": len(found) > limit,
            "changes": found[:limit]}
