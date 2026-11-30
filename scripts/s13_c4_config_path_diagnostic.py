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
