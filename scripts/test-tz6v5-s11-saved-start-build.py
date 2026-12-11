#!/usr/bin/env python3
"""S11 read-only original saved-unchanged Auto Start build admission scope."""
import copy
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
    "src/opnsense/scripts/OPNsense/Zapret/backend"))
from shared_apply_operation import (
    _saved_start_plan_scope, SharedOperationError,
    native_bound_saved_start_build_gate, native_bound_saved_start_sealed_gate,
    native_bound_saved_start_record_prepared, native_bound_no_change_gate)

digest = "b" * 64
candidate = {"general": {"enabled": "1"}, "hostlist": {"mode": "auto"}}
plan = {"page": "strategies", "result": "prepared", "dependencies": digest,
        "changed_fields": [], "candidate": candidate}
_saved_start_plan_scope(plan, digest)
options = {"all": {"selected": "0"}, "list": {"selected": "0"},
           "auto": {"selected": "1"}}
_saved_start_plan_scope({**plan, "candidate": {**candidate, "hostlist": {"mode": options}}}, digest)
bad = [
    {**plan, "page": "voice"},
    {**plan, "changed_fields": ["general.enabled"]},
    {**plan, "dependencies": "c" * 64},
    {**plan, "found_intent": {}},
    {**plan, "found_batch": {}},
    {**plan, "candidate": {**candidate, "general": {"enabled": "0"}}},
    {**plan, "candidate": {**candidate, "hostlist": {"mode": "list"}}},
    {**plan, "candidate": {**candidate, "hostlist": {"mode": {"auto": {"selected": "1"}, "all": {"selected": "1"}}}}},
]
for item in bad:
    try:
        _saved_start_plan_scope(item, digest)
    except SharedOperationError:
        continue
    raise AssertionError("S11 SAVED START ACCEPTED INVALID DETACHED PLAN")
with patch("shared_apply_operation.sys.platform", "linux"):
    for operation, sealed in ((None, False), ("a" * 32, False), ("a" * 32, True)):
        try:
            native_bound_no_change_gate(operation, sealed=sealed)
        except SharedOperationError:
            pass
        else:
            raise AssertionError("S13 nonnative unchanged Apply was allowed")
    try:
        native_bound_saved_start_build_gate("a" * 32)
    except SharedOperationError:
        pass
    else:
        raise AssertionError("S11 non-native admission was allowed")
    try:
        native_bound_saved_start_sealed_gate("a" * 32)
    except SharedOperationError:
        pass
    else:
        raise AssertionError("S11 non-native sealed successor was allowed")
    try:
        native_bound_saved_start_record_prepared("a" * 32)
    except SharedOperationError:
        pass
    else:
        raise AssertionError("S11 non-native original WAL mutation was allowed")
# An invented source frame or nonnative caller must never bind a WAL.
from neutral_shared_apply_source_gate import (
    native_bind_saved_start_prepared_fd9, OriginalSourceGateRefused)
with patch("neutral_shared_apply_source_gate.sys.platform", "linux"):
    try:
        native_bind_saved_start_prepared_fd9("a" * 32, b"")
    except OriginalSourceGateRefused:
        pass
    else:
        raise AssertionError("S11 non-FreeBSD root bind accepted")
# The S10 authorizing witness is BoundRootReceipt (not the pre-stage
# PreparedRootReceipt); its safety bits remain NONE and False.
from dataclasses import replace
from neutral_shared_apply_source_gate import (
    SourceGateReceipt, _saved_start_bound_receipt_qualified)
from neutral_root_bound_preflight import BoundRootReceipt
from neutral_root_stage import PreparedRootReceipt
gen = "a" * 32
oldgen = "c" * 32
root = "d" * 64
seal = "e" * 64
old = {"id": oldgen, "page": "strategies", "base": digest,
       "candidate": digest, "changed_fields": []}
detail = {"id": gen, "page": "strategies", "base": digest,
          "candidate": digest, "changed_fields": []}
before = {"schema": 1, "phase": "prepared", "detail": detail,
          "previous": old, "previous_manifest": {
              "schema": 2, "generation": oldgen, "root_sha256": root,
              "seal_sha256": seal, "candidate_sha256": digest}}
bound = {**before, "manifest": {
    "schema": 2, "generation": gen, "root_sha256": root,
    "seal_sha256": seal, "candidate_sha256": digest}}
source = SourceGateReceipt("auto", digest, (),
    generation=gen, requested_enabled=True, native_candidate_sha256=digest)
receipt = BoundRootReceipt(gen, root, seal, digest)
assert _saved_start_bound_receipt_qualified(source, receipt, bound, before, gen) is True
for mismatch in (
    PreparedRootReceipt(gen, root, seal, digest),
    replace(receipt, generation=oldgen),
    replace(receipt, physical_transition_allowed=True),
    replace(receipt, promotion_allowed=True),
    replace(receipt, authorization="START"),
    replace(receipt, native_owner_preflight_required=False),
    replace(receipt, root_sha256="f" * 64),
    replace(receipt, original_seal_sha256="f" * 64),
    replace(receipt, original_candidate_sha256="f" * 64),
):
    try:
        _saved_start_bound_receipt_qualified(source, mismatch, bound, before, gen)
    except OriginalSourceGateRefused:
        pass
    else:
        raise AssertionError("S11 accepted wrong S10 bound receipt")
try:
    _saved_start_bound_receipt_qualified(source, receipt,
        {**bound, "phase": "activating"}, before, gen)
except OriginalSourceGateRefused:
    pass
else:
    raise AssertionError("S11 accepted prematurely activating bound WAL")

# The native FD3/FD4 prelaunch guard is not a portable or public actuator.
from auto_detect_effective_known import native_attest_saved_start_locked, EffectiveKnownRefused
with patch("auto_detect_effective_known.sys.platform", "linux"):
    try:
        native_attest_saved_start_locked("a" * 32, digest, config_fd=4, queue_fd=3)
    except EffectiveKnownRefused:
        pass
    else:
        raise AssertionError("S11 non-FreeBSD inherited lock gate accepted")
# A verified terminal RESTORED linked Auto Start is a detached GUI stage
# only. The original Start preflight, not a phase label, authorizes staging.
from shared_apply_operation import (
    native_bound_stopped_gui_gate, restored_linked_start_owner)
restored = {**bound, "phase": "restored"}
assert restored_linked_start_owner(restored)
for requested, runtime, race, allowed in (
    (None, "stopped", False, True),
    (None, "running", False, False),
    (None, "stopped", True, False),
    ("f" * 32, "stopped", False, False),
):
    with patch("shared_apply_operation.sys.platform", "freebsd13"), \
         patch("shared_apply_operation.os.geteuid", return_value=0), \
         patch("voice_ipfw_adapter.require_lifecycle_lock"), \
         patch("shared_apply_operation.SharedApplyOperation") as store, \
         patch("shared_apply_operation.native_bound_start_preflight", return_value=runtime) as check:
        store.return_value.read.side_effect = [restored, None if race else restored]
        try:
            result = native_bound_stopped_gui_gate(requested)
        except SharedOperationError:
            assert not allowed
        else:
            assert allowed and result == 2
        if requested is None:
            check.assert_called_once_with(oldgen, "strategies")
        else:
            check.assert_not_called()
# A distinct changed disabled successor is admissible only as a historical
# Start shape; do not broaden the existing linked-GUI or Found predicates.
from shared_apply_operation import (
    restored_changed_auto_start_owner, restored_auto_start_owner)
changed = copy.deepcopy(restored)
changed["detail"]["candidate"] = "f" * 64
changed["detail"]["changed_fields"] = ["general.enabled", "hostlist.mode"]
changed["manifest"]["schema"] = 1
changed["manifest"]["candidate_sha256"] = changed["detail"]["candidate"]
assert restored_changed_auto_start_owner(changed)
assert restored_auto_start_owner(changed)
from shared_apply_operation import _retired_stopped_fields
enabled_changed = copy.deepcopy(changed)
enabled_changed["detail"]["changed_fields"] = ["hostlist.mode"]
assert restored_changed_auto_start_owner(enabled_changed)
assert restored_auto_start_owner(enabled_changed)
assert _retired_stopped_fields(True, ["hostlist.mode"])
assert _retired_stopped_fields(False, ["general.enabled", "hostlist.mode"])
for fields in ([], ["general.enabled"], ["hostlist.mode", "general.enabled"],
               ["hostlist.mode", "general.waninterface"], ["hostlist.mode", "hostlist.mode"], None):
    assert not _retired_stopped_fields(True, fields)
assert not _retired_stopped_fields(False, ["hostlist.mode"])
assert not restored_linked_start_owner(changed)
assert restored_auto_start_owner(restored)
assert not restored_changed_auto_start_owner(restored)
for key, value in (("phase", "activated"), ("phase", "committed"),
                   ("phase", "restore-failed"), ("found", {}),
                   ("failure", {}), ("stop_force", {}), ("stopped_predecessor", {})):
    bad = {**changed, key: value}
    assert not restored_auto_start_owner(bad), key
for key, value in (("base", "a" * 64), ("page", "voice"),
                   ("changed_fields", ["general.enabled"]),
                   ("changed_fields", ["hostlist.mode", "general.waninterface"]),
                   ("changed_fields", ["general.enabled", "hostlist.mode", "general.waninterface"]),
                   ("id", oldgen)):
    bad = copy.deepcopy(changed)
    bad["detail"][key] = value
    assert not restored_auto_start_owner(bad), key
for key, value in (("schema", 1), ("candidate_sha256", "a" * 64)):
    bad = copy.deepcopy(changed)
    bad["previous_manifest"][key] = value
    assert not restored_auto_start_owner(bad), key
bad = copy.deepcopy(changed)
bad["detail"]["candidate"] = digest
bad["manifest"]["candidate_sha256"] = digest
assert not restored_auto_start_owner(bad)
# A valid historical shape alone cannot grant Force Start or accept a
# different operation ID. Exercise the actual early native preflight gate.
from shared_apply_operation import native_bound_start_preflight
for operation, force in ((oldgen, True), (gen, False)):
    with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
         patch("shared_apply_operation.SharedApplyOperation") as store:
        store.return_value.read.return_value = changed
        try:
            native_bound_start_preflight(operation, "strategies", force=force)
        except SharedOperationError:
            pass
        else:
            raise AssertionError("restored changed Auto granted invalid Start")
# Terminal rollback layout: retain only the original sealed backup and
# exact abandoned stage; refuse changed bytes, rename gaps and epochs.
import json
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from shared_apply_operation import _attest_restored_changed_auto_layout
from neutral_schema3_quiescent_preimage import QuiescentPreimageRefused
with TemporaryDirectory() as tmp:
    active = Path(tmp) / "runtime-v2"
    active.mkdir()
    backups = active.with_name("runtime-v2-backups")
    backups.mkdir()
    epochs = Path(tmp) / "epochs"
    epochs.mkdir()
    work = Path(tmp) / "work"
    backup = backups / (active.name + "-" + gen)
    archive = backups / (active.name + "-" + gen + "-aborted-stage")
    backup.mkdir()
    archive.mkdir()
    hashes = {active: "1" * 64, backup: "1" * 64, archive: "2" * 64}
    def read_root(*, detail, **kwargs):
        return json.dumps({"service": {"target_mode": "auto" if detail["id"] == oldgen else "list",
                                       "enabled": detail["id"] == oldgen}}).encode()
    def read_seal(path, *, owner):
        return {"sha256": {"release": "1" * 64 if path.name == oldgen else "2" * 64}}
    with ExitStack() as stack:
        for target, kwargs in (
            ("voice_ipfw_adapter.require_lifecycle_lock", {}),
            ("voice_live_inspect.COMMON_ACTIVE", {"new": active}),
            ("neutral_schema3_quiescent_preimage.EPOCH_ROOT", {"new": epochs}),
            ("shared_apply_seal.WORK", {"new": work}),
            ("neutral_root_stage._verify_original_pinned_root", {"side_effect": read_root}),
            ("shared_apply_seal.verify_seal", {"side_effect": read_seal}),
            ("shared_apply_seal._stat", {}),
            ("shared_apply_seal._release_hash", {"side_effect": lambda path, owner: hashes[path]}),
            ("auto_detect_minute.inspect_inert_release", {"return_value": "inactive"}),
        ):
            stack.enter_context(patch(target, **kwargs))
        expected = (("1" * 64, None, None, "1" * 64), "2" * 64)
        assert _attest_restored_changed_auto_layout(changed) == expected
        # The mode-only restored successor must be ON, not a forged OFF root.
        try:
            _attest_restored_changed_auto_layout(enabled_changed)
        except SharedOperationError as exc:
            assert str(exc) == "restored changed Auto Start sealed scope refused"
        else:
            raise AssertionError("mode-only restored Auto accepted disabled successor")
        with patch("neutral_root_stage._verify_original_pinned_root",
                   side_effect=lambda *, detail, **kw: json.dumps({"service": {
                       "target_mode": "auto" if detail["id"] == oldgen else "list",
                       "enabled": True}}).encode()):
            assert _attest_restored_changed_auto_layout(enabled_changed) == expected
        for path, error, code in (
                (backup, QuiescentPreimageRefused, "BOUND_COLD_RECOVERY_ARTIFACT_CHANGED"),
                (archive, SharedOperationError, "restored changed Auto Start archived stage changed"),
                (active, QuiescentPreimageRefused, "BOUND_COLD_RECOVERY_ARTIFACT_CHANGED")):
            old_hash = hashes[path]
            hashes[path] = "3" * 64
            try:
                _attest_restored_changed_auto_layout(changed)
            except error as exc:
                assert str(exc) == code, (path, str(exc))
            else:
                raise AssertionError("restored changed Auto accepted changed tree")
            finally:
                hashes[path] = old_hash
        for path in (epochs / gen, active.parent / (".runtime-v2.stage." + gen),
                     active.parent / (".runtime-v2.old." + oldgen)):
            path.mkdir()
            try:
                _attest_restored_changed_auto_layout(changed)
            except SharedOperationError as exc:
                expected_code = ("restored changed Auto Start sealed scope refused"
                                 if path.parent == epochs else
                                 "restored changed Auto Start atomic residue")
                assert str(exc) == expected_code, (path, str(exc))
            else:
                raise AssertionError("restored changed Auto accepted unfinished residue")
            finally:
                path.rmdir()
        assert _attest_restored_changed_auto_layout(changed) == expected
print("S13_RETIRED_AUTO_ENABLED_FIELDS_SOURCE=PASS")
print("S13_RESTORED_CHANGED_AUTO_START_LAYOUT_SOURCE=PASS")
print("S13_RESTORED_CHANGED_AUTO_START_SCOPE_SOURCE=PASS")
print("S13_RESTORED_AUTO_GUI_STAGE_ONLY_SOURCE=PASS")
print("S11_SAVED_START_BUILD_READONLY_SOURCE=PASS")
