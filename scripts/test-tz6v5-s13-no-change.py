#!/usr/bin/env python3
"""Actual ordinary NO_CHANGE source, read-only adapters stubbed."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
source = SOURCE.read_text()
marker = "shared_apply_no_change_service()\n{"
assert source.count(marker) == 1
helper = marker + source.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"
harness = r'''
shared_apply_has_record_service(){ [ "$FAULT" != absent ]; }
preflight_shared_apply_journal(){ [ "$FAULT" != bound ]; }
ordinary_service_owner_service(){ case "$FAULT" in legacy) echo legacy;; pending) return 69;; *) echo "committed $OLD voice";; esac; }
shared_apply_workspace(){ case "$1" in "$NEW") echo "$ROOT/new";; "$OLD") echo "$ROOT/old";; *) return 69;; esac; }
shared_apply_unbound_root_preflight_service(){ [ "$FAULT" != root ]; }
shared_apply_bundle_service(){ case "$1:$2" in "verify:$NEW") [ "$FAULT" != seal-new ];; "verify:$OLD") [ "$FAULT" != seal-old ];; *) return 69;; esac; }
shared_apply_json_field(){ jq -er "$1"; }
shared_apply_native_config(){
 case "$1:$2:$3" in
 "preflight:$NEW:strategies") [ "$FAULT" != preflight ] || return 69; d="$DIGEST"; [ "$FAULT" != bad-digest ] || d=bad; e=1; [ "$FAULT" != disabled ] && [ "$FAULT" != stopped-disabled ] || e=0; printf '{"result":"prepared","changes":0,"fields":[],"enabled":"%s","base":"%s","snapshot":"%s","candidate":"%s"}\n' "$e" "$d" "$d" "$d";;
 "saved:$OLD:voice") [ "$FAULT" != saved ] || return 69; d="$DIGEST"; [ "$FAULT" != config-drift ] || d="$OTHER"; if [ -e "$ROOT/saved" ] && [ "$FAULT" = saved-after ]; then d="$OTHER"; fi; touch "$ROOT/saved"; printf '{"result":"committed","enabled":"1","snapshot":"%s"}\n' "$d";; *) return 69;; esac
}
shared_apply_original_source_gate(){ [ "$1:$2" = "$NEW:--sealed" ] && [ "$FAULT" != source ]; }
atomic_verify_tree(){ case "$1:$2" in "$ROOT/old/release:$ROOT/new/release") [ "$FAULT" != changed-list ];; "$ROOT/old/release:$ACTIVE_DIR") [ "$FAULT" != active-drift ];; *) return 69;; esac; }
shared_apply_status_observe_service(){ [ "$FAULT" != unknown ] || return 69; if { [ "$FAULT" = stopped ] || [ "$FAULT" = stopped-disabled ]; } || { [ "$FAULT" = state-after ] && [ -e "$ROOT/seen" ]; }; then echo stopped; else echo ready; fi; touch "$ROOT/seen"; }
shared_apply_inspect_service(){ [ "$FAULT" != owner-drift ] || return 69; echo "committed $OLD voice"; }
_shared_prepare_receipt="prepared-id=$NEW"
HOSTLIST_MODE=list
[ "$FAULT" != auto ] || HOSTLIST_MODE=auto
[ "$FAULT" != receipt ] || _shared_prepare_receipt=bad
shared_apply_no_change_service "$NEW" strategies
'''
cases = {'ok':0,'native-optionfield':0,'stopped':3,'disabled':3,'stopped-disabled':3,'absent':3,'bound':3,'legacy':3,'pending':69,
         'root':69,'seal-new':69,'seal-old':69,'preflight':69,'bad-digest':69,
         'saved':69,'config-drift':69,'saved-after':69,'source':69,'changed-list':3,
         'unknown':69,'active-drift':69,'state-after':69,'owner-drift':69,
         'receipt':69,'found':3,'changed-fields':3,'auto':3,'bad-page':69}
for fault, expected in cases.items():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / 'new').mkdir()
        plan = {'page':'strategies','changed_fields':[],'candidate':{'hostlist':{'mode':'list'}}}
        if fault == 'found':
            plan['found_intent'] = {}
        if fault == 'changed-fields':
            plan['changed_fields'] = ['general.enabled']
        if fault == 'auto':
            plan['candidate']['hostlist']['mode'] = 'auto'
        if fault == 'native-optionfield':
            plan['candidate']['hostlist']['mode'] = {'all': {'selected': '0'}, 'list': {'selected': '1'}, 'auto': {'selected': '0'}}
        if fault == 'bad-page':
            plan['page'] = 'voice'
        (root / 'new/plan.json').write_text(json.dumps(plan))
        env = dict(os.environ, FAULT=fault, ROOT=d, OLD='a'*32, NEW='b'*32,
                   DIGEST='c'*64, OTHER='d'*64, ACTIVE_DIR=d+'/active')
        result = subprocess.run(['/bin/sh'], input=helper+harness, text=True,
                                capture_output=True, env=env, timeout=8)
        out = 'apply-decision=NO_CHANGE\napplied-id='+'a'*32+'\n' if expected == 0 else ''
        assert (result.returncode, result.stdout) == (expected, out), (
            fault, result.returncode, result.stdout, result.stderr)
print('S13_NO_CHANGE_ORDINARY=PASS')

# Bound Auto: exercise the actual read-only gate with real detached files,
# stubbing only original native process/Config/lock/immutable-seal witnesses.
import copy
import hashlib
import sys
from contextlib import ExitStack
from unittest.mock import patch
sys.path.insert(0, str(SOURCE.parent / "backend"))
import shared_apply_operation as op
# Import native witness modules on the actual test platform before mocking it.
import auto_detect_origin_map, neutral_schema3_saved_wan_preimage
import shared_apply_render, shared_apply_seal, voice_ipfw_adapter

old, new, digest = "a"*32, "b"*32, "c"*64
original = {"phase":"committed", "detail":{"id":old,"page":"strategies","candidate":digest},
            "manifest":{"schema":2}}
original_plan = {"result":"prepared","page":"strategies","dependencies":digest,
                 "changed_fields":[],"candidate":{"general":{"enabled":"1"},
                                                 "hostlist":{"mode":"auto"}}}
original_config = {"result":"prepared","base":digest,"candidate":digest,"snapshot":digest,
                   "fields":[],"changes":0,"enabled":"1"}
for fault in ("stage", "build", "sealed", "stopped", "changed", "found",
              "wrong-page", "config-drift", "seal-drift", "projection-drift",
              "same-generation", "foreign", "owner-race", "detached-residue"):
    record, plan, config = map(copy.deepcopy, (original, original_plan, original_config))
    if fault == "changed":
        plan["changed_fields"] = ["general.autorestart"]
    if fault == "found":
        plan["found_intent"] = {}
    if fault == "wrong-page":
        plan["page"] = "voice"
    if fault == "config-drift":
        config["snapshot"] = "d"*64
    if fault == "foreign":
        record["manifest"]["schema"] = 1
    with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
        root = Path(d)
        work = root / new
        work.mkdir()
        (work / "plan.json").write_text(json.dumps(plan))
        (work / "candidate.xml").write_text("<config/>")
        if fault == "detached-residue":
            (work / "extra").touch()
        seal = {"sha256":{"plan.json":hashlib.sha256((work / "plan.json").read_bytes()).hexdigest()}}
        if fault == "seal-drift":
            seal["sha256"]["plan.json"] = "d"*64
        stack.enter_context(patch.object(op.sys, "platform", "freebsd15"))
        stack.enter_context(patch.object(op.os, "geteuid", return_value=0))
        stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
        store = stack.enter_context(patch.object(op, "SharedApplyOperation")).return_value
        store.read.side_effect = ([record, record, record, {**record,"phase":"restored"}]
                                  if fault == "owner-race" else None)
        store.read.return_value = record
        stack.enter_context(patch.object(op, "committed_owner", return_value=record["detail"]))
        stack.enter_context(patch.object(op, "committed_manifest", return_value=record["manifest"]))
        stack.enter_context(patch.object(op, "native_bound_start_preflight",
            return_value="stopped" if fault == "stopped" else "running"))
        stack.enter_context(patch("shared_apply_render.regular", side_effect=lambda path,*a,**kw:path.stat()))
        stack.enter_context(patch("shared_apply_seal.WORK", root))
        stack.enter_context(patch("shared_apply_seal.verify_seal", return_value=seal))
        stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_preflight", return_value=config))
        project = stack.enter_context(patch("auto_detect_origin_map.verify_learning_start_successor"))
        if fault == "projection-drift":
            project.side_effect = op.SharedOperationError("projection refused")
        try:
            result = op.native_bound_no_change_gate(
                None if fault == "stage" else old if fault == "same-generation" else new,
                sealed=fault in ("sealed","seal-drift","projection-drift"))
        except op.SharedOperationError:
            assert fault not in ("stage","build","sealed"), fault
        else:
            assert fault in ("stage","build","sealed") and result == old, fault
            if fault == "sealed":
                assert project.call_count == 2, fault
        assert (work / "plan.json").read_text() == json.dumps(plan)
        assert (work / "candidate.xml").read_text() == "<config/>"
print("S13_NO_CHANGE_BOUND_AUTO=PASS")
