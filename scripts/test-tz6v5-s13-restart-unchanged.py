#!/usr/bin/env python3
"""S13: actual unchanged-Restart handoff, inert native adapters only."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh"

def extract(source, name):
    marker = name + "()\n{"
    assert source.count(marker) == 1, name
    return marker + source.split(marker, 1)[1].split("\n}\n", 1)[0] + "\n}\n"

def restart_mode_contract(source):
    # Exercise the actual unbound caller, not only its unchanged helper.
    # getNodes() OptionField is an object with exactly one selected key.
    # The original scalar-only selector must fail these valid native cases.
    caller = extract(source, "shared_apply_restart_service")
    harness = r'''
preflight_shared_apply_journal() { return 0; }
shared_apply_inspect_service() { echo "committed $OLD strategies"; }
shared_apply_status_observe_service() { if [ -f "$ROOT/stopped" ]; then echo stopped; else echo ready; fi; }
shared_apply_native_config() { printf '{"enabled":"1","result":"committed","snapshot":"%s"}\n' "$DIGEST"; }
shared_apply_json_field() { jq -er "$1"; }
wan_first_service() { return 0; }
shared_apply_bundle_service() { return 0; }
shared_apply_workspace() { echo "$ROOT"; }
shared_apply_restart_unchanged_service() {
    [ "$1:$2:$3" = "committed $OLD strategies:$ROOT/release:$DIGEST" ] || return 99
    echo inert
}
shared_apply_restart_bound_service() { echo forbidden; return 99; }
shared_apply_stop_service() { : > "$ROOT/stopped"; }
shared_apply_boot_service() { rm "$ROOT/stopped"; echo auto; }
shared_apply_restart_service "committed $OLD strategies"
'''
    modes = [(mode, "auto" if mode == "auto" else "inert")
             for mode in ("all", "list", "auto")]
    for selected in ("all", "list", "auto"):
        for on, off in ((1, 0), (True, False), ("1", "0")):
            modes.append(({mode: {"value": mode, "selected": on if mode == selected else off}
                           for mode in ("all", "list", "auto")},
                          "auto" if selected == "auto" else "inert"))
    modes += [(bad, None) for bad in (
        None, [], {}, "unknown", {"all": {"selected": 0}},
        {"all": {"selected": 1}, "list": {"selected": True}},
        {"list": {"selected": 1}, "auto": {"selected": "bogus"}},
        {"list": {"selected": 1}, "auto": {}},
        {"foreign": {"selected": 1}}, {"list": "1"})]
    for mode, expected in modes:
        with tempfile.TemporaryDirectory(prefix="s13-restart-mode-") as directory:
            (Path(directory) / "plan.json").write_text(json.dumps({"candidate": {"hostlist": {"mode": mode}}}))
            env = dict(os.environ, ROOT=directory, OLD="a"*32, DIGEST="c"*64)
            p = subprocess.run(["/bin/sh"], input=caller+harness, text=True,
                               capture_output=True, env=env, timeout=8)
            assert p.returncode == (0 if expected else 69), (mode, p.returncode, p.stderr)
            assert p.stdout.strip() == (expected or ""), (mode, p.stdout)
            assert not (Path(directory)/"stopped").exists()
    print("S13_NATIVE_OPTIONFIELD_RESTART_MODE=PASS")


def main():
    source = SOURCE.read_text()
    restart_mode_contract(source)
    helper = extract(source, "shared_apply_restart_unchanged_service")
    receipt = extract(source, "shared_apply_boot_receipt_verified_service")
    harness = r'''
shared_apply_saved_start_stage_service() {
    echo stage >> "$TRACE"
    case "$FAULT" in stage) return 69;; wrong-id) echo prepared-id=wrong;; same-id) echo "prepared-id=$OLD";; *) echo "prepared-id=$NEW";; esac
}
shared_apply_prepare_service() {
    echo build >> "$TRACE"; [ "$1" = "$NEW" ] || return 99
    if [ "$BOUND" = 1 ]; then [ "$2" = bound-list ] || return 99;
    else [ "$#" = 1 ] || return 99; fi
    [ "$FAULT" != build ] || return 69
    _shared_prepare_receipt="prepared-id=$NEW"
    [ "$FAULT" != build-receipt ] || _shared_prepare_receipt=preflight-rejected=seal
}
shared_apply_bundle_service() { echo seal >> "$TRACE"; [ "$1:$2" = "verify:$NEW" ] && [ "$FAULT" != seal ]; }
shared_apply_workspace() { echo "$ROOT/new"; [ "$FAULT" != work ]; }
atomic_verify_tree() {
    case "$2" in "$ROOT/new/release") echo equal >> "$TRACE"; [ "$FAULT" != tree ];;
        "$ACTIVE_DIR") echo active >> "$TRACE"; [ "$FAULT" != active ];; *) return 99;; esac
}
shared_apply_native_config() {
    echo config >> "$TRACE"; [ "$1:$2:$3" = "preflight:$NEW:strategies" ] || return 99
    [ "$FAULT" != config ] || return 69
    en=1; changes=0; base="$DIGEST"; cand="$DIGEST"; snap="$DIGEST"; fields='[]'; result=prepared
    case "$FAULT" in disabled) en=0;; changes) changes=1;; base) base="$OTHER";; digest) base="$OTHER"; cand="$OTHER"; snap="$OTHER";; snapshot) snap="$OTHER";; fields) fields='["general.enabled"]';; result) result=other;; esac
    printf '{"result":"%s","enabled":"%s","changes":%s,"base":"%s","candidate":"%s","snapshot":"%s","fields":%s}\n' "$result" "$en" "$changes" "$base" "$cand" "$snap" "$fields"
}
shared_apply_json_field() { jq -er "$1"; }
shared_apply_inspect_service() {
    if [ -e "$ROOT/executed" ]; then
        [ "$FAULT" = owner-after ] && echo "committed $OLD voice" || echo "committed $NEW strategies"
    else
        [ "$FAULT" = owner-before ] && echo "committed $NEW strategies" || echo "committed $OLD voice"
    fi
}
shared_apply_status_observe_service() {
    if [ -e "$ROOT/executed" ]; then [ "$FAULT" = after-state ] && echo stopped || echo ready;
    else [ "$FAULT" = before-state ] && echo stopped || echo ready; fi
}
shared_apply_execute_service() {
    [ "$BOUND" = 0 ] || { echo forbidden-legacy >> "$TRACE"; return 99; }
    echo execute >> "$TRACE"; [ "$1:$2" = "$NEW:strategies" ] || return 99
    : > "$ROOT/executed"
    [ "$FAULT" != execute ] || return 70
    [ "$FAULT" != reject ] || { echo preflight-rejected=runtime-preflight; return 0; }
    [ "$FAULT" != receipt ] || { printf 'bad-receipt\napplied-id=%s\n' "$NEW"; return 0; }
    printf '{"result":"unchanged","saved":false,"change_count":0,"snapshot":"%s"}\napplied-id=%s\n' "$DIGEST" "$NEW"
}
shared_apply_original_source_gate() {
    [ "$BOUND:$1:$2" = "1:$NEW:--bound-list-restart" ] || { echo forbidden-bound >> "$TRACE"; return 99; }
    echo execute >> "$TRACE"
    : > "$ROOT/executed"
    [ "$FAULT" != execute ] || return 70
    [ "$FAULT" != reject ] || { echo preflight-rejected=runtime-preflight; return 0; }
    [ "$FAULT" != receipt ] || { printf 'apply-decision=NO_CHANGE\napplied-id=%s\n' "$NEW"; return 0; }
    printf 'apply-decision=RESTART\napplied-id=%s\n' "$NEW"
}
shared_apply_stop_service() { echo forbidden-stop >> "$TRACE"; return 99; }
shared_apply_boot_service() { echo forbidden-boot >> "$TRACE"; return 99; }
if [ "$BOUND" = 1 ]; then
    shared_apply_restart_unchanged_service "committed $OLD voice" "$ROOT/old/release" "$DIGEST" bound-list
else
    shared_apply_restart_unchanged_service "committed $OLD voice" "$ROOT/old/release" "$DIGEST"
fi
'''
    pre = ["stage", "wrong-id", "same-id", "build", "build-receipt", "seal",
           "work", "tree", "config", "disabled", "changes", "base", "digest",
           "snapshot", "fields", "result", "owner-before", "before-state", "active"]
    post = ["execute", "reject", "receipt", "owner-after", "after-state"]
    for bound in ("0", "1"):
      for fault in ["ok"] + pre + post:
        with tempfile.TemporaryDirectory(prefix="s13-restart-inert-") as directory:
            trace = Path(directory) / "trace"
            trace.touch()
            env = dict(os.environ, ROOT=directory, TRACE=str(trace),
                       ACTIVE_DIR=directory + "/active", OLD="a"*32, NEW="b"*32,
                       DIGEST="c"*64, OTHER="d"*64, FAULT=fault, BOUND=bound)
            p = subprocess.run(["/bin/sh"], input=helper + receipt + harness,
                               text=True, capture_output=True, env=env, timeout=8)
            calls = trace.read_text().splitlines()
            expected = 0 if fault == "ok" else 69 if fault in pre else 70
            assert p.returncode == expected, (fault, p.returncode, p.stdout, p.stderr, calls)
            assert not any(c.startswith("forbidden") for c in calls), (fault, calls)
            assert calls.count("execute") == (fault == "ok" or fault in post), (fault, calls)
            assert bool(p.stdout) == (fault == "ok"), (fault, p.stdout)
    print("S13_UNCHANGED_RESTART_HANDOFF=PASS")

if __name__ == "__main__":
    main()
