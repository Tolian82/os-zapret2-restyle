#!/usr/bin/env python3
"""S10c2b1: genuine original P2e shared-build source -> managed parity.

Linux test runner exercises import-only read-only projection; installed
FreeBSD root+original FD9 alone can call the production stdin CLI. No
second runtime builder, mutable manifest, engine action or platform bypass.
"""
from __future__ import annotations

import importlib.util
import json
from dataclasses import replace
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))

import neutral_shared_apply_source_gate as gate
from neutral_shared_apply_source_gate import (
    FIELDS, MARKER, decode_pipe, qualify_source_to_managed,
    OriginalSourceGateRefused, _fixed_unclassified_reason, _owned_under_original_p2)
from neutral_resource_compiler import ResourceCompileError
from neutral_native_parity import NativeParityRefused
from shared_apply_seal import create_seal, verify_seal
from neutral_root_stage import attest_prepared_source_root, _stage_candidate, RootStageRefused
from neutral_root_bound_preflight import _attest_bound_candidate
from shared_apply_operation import SharedApplyOperation, SharedOperationError
import auto_detect_origin_map as origin
import hashlib

BUILDER = ROOT / "scripts/test-p2e-original-shared-build.py"
STRATEGY = (
    "--filter-tcp=443\n<HOSTLIST:youtube>\n--lua-desync=fake\n"
    "--new\n--filter-udp=443\n<IPSET:telegram>\n--lua-desync=fake\n"
    "--new\n--filter-tcp=443\n<HOSTLIST:user>\n--lua-desync=fake\n"
    "--new\n--filter-tcp=80\n<HOSTLIST:youtube>\n--lua-desync=fake\n"
    "--new\n--filter-udp=3478\n<IPSET:telegram>\n--lua-desync=fake\n"
)


def original_builder():
    spec = importlib.util.spec_from_file_location("s10c2b1_original", BUILDER)
    if spec is None or spec.loader is None:
        raise AssertionError("ORIGINAL_P2E_FIXTURE_UNAVAILABLE")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def original_input(strategy: str, *, mode: str, exclude: str,
                   exclude_ipset: str) -> dict[str, bytes]:
    values = {
        "strategy": strategy, "youtube": "youtube.com", "user": "example.org",
        "telegram": "91.108.13.10", "discord": "", "x": "", "sip": "",
        "custom": "", "exclude_domains": exclude,
        "exclude_ipset": exclude_ipset,
        "mode": mode, "port": "19899", "wan": "lo0",
    }
    assert set(values) == set(FIELDS)
    return {name: value.encode("utf-8") for name, value in values.items()}


class OriginalFd9SourceGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p2e = original_builder()

    def original(self, *, mode="auto", voice=False, exclude="", exclude_ipset=""):
        fixture = self.p2e.OriginalSharedGeneration("runTest")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.build(STRATEGY, mode=mode, voice_on=voice,
                      exclude_domains=exclude, exclude_ipset=exclude_ipset,
                      rule_max="19099")
        inputs = original_input(STRATEGY, mode=mode, exclude=exclude,
                                exclude_ipset=exclude_ipset)
        keyword = {"work": fixture.work, "sources": BACKEND,
                   "inputs": inputs, "owned_known": None,
                   "owner_uid": os.geteuid(),
                   "active_managed": fixture.active / "managed",
                   # The source-only P2e fixture has no protected PHP
                   # preflight; native production MUST supply that actual SHA.
                   "candidate_sha256": "d" * 64 if mode == "auto" else None}
        return fixture, keyword

    def original_plan(self, fixture):
        # Genuine original P2e builder produces candidate.xml and release;
        # shared_apply_request.php normally owns this sibling plan on FD9.
        (fixture.work / "plan.json").write_text(
            __import__("json").dumps({
                "result": "prepared", "page": "strategies",
                "candidate": {"general": {"enabled": "1"}},
                "changed_fields": [], "dependencies": "a" * 64,
            }, sort_keys=True, separators=(",", ":")) + "\n")

    def test_fixed_native_refusal_reason_redaction(self):
        from config_projection_opnsense import NativeProjectionError
        from auto_detect_owned_sources import OwnedSourcesRefused
        from shared_apply_seal import SharedBundleError
        self.assertEqual(_fixed_unclassified_reason(NativeProjectionError("INVALID_MODEL_ATTRIBUTES")),
                         "INVALID_MODEL_ATTRIBUTES")
        self.assertEqual(_fixed_unclassified_reason(OwnedSourcesRefused("unsafe_ownership_directory")),
                         "P1_UNSAFE_OWNERSHIP_DIRECTORY")
        for error in (ValueError("private-secret.example"),
                      NativeProjectionError("private-secret.example"),
                      OwnedSourcesRefused("private-secret.example"),
                      SharedBundleError("private-secret.example")):
            code = _fixed_unclassified_reason(error)
            self.assertRegex(code, r"^[A-Z0-9_]{4,64}$")
            self.assertNotIn("private", code)

    def test_first_apply_uncertainty_reports_only_wal_phase_and_original_stage(self):
        from contextlib import redirect_stderr
        from io import BytesIO, StringIO
        from types import SimpleNamespace

        raw = b"S10_FIRST_TRACE=D18\nprivate value\nS10_FIRST_TRACE=D26\nS10_FIRST_TRACE=D99\n"
        code = gate._first_enabled_uncertain_reason(raw, {"phase": "activated"})
        self.assertEqual(code, "S10_FIRST_ENABLED_APPLY_OUTCOME_UNCERTAIN_ACTIVATED_D18")
        refused = StringIO()
        with (patch.object(gate.sys, "stdin", SimpleNamespace(buffer=BytesIO(b""))),
              patch.object(gate, "native_first_auto_gui_handoff_fd9",
                           side_effect=OriginalSourceGateRefused(code)),
              redirect_stderr(refused)):
            self.assertEqual(gate.main(["op", "candidate", "--first-auto-apply"]), 70)
        self.assertEqual(refused.getvalue(), f"ORIGINAL_SOURCE_GATE_REFUSAL={code}\n")
        self.assertEqual(gate._first_enabled_uncertain_reason(b"S10_FIRST_TRACE=D18", None),
                         gate._FIRST_ENABLED_UNCERTAIN)
        self.assertEqual(gate._first_enabled_uncertain_reason(raw + b"x" * 8192, None),
                         gate._FIRST_ENABLED_UNCERTAIN)

    def test_missing_file_role_is_fixed_and_no_path_leaks(self):
        missing = FileNotFoundError(2, "private-host.example",
                                    "/var/db/zapret2/shared-work/private/traffic.input")
        self.assertEqual(_fixed_unclassified_reason(missing), "MISSING_STRATEGY_INPUT")
        unknown = FileNotFoundError(2, "private-host.example",
                                    "/tmp/private-host.example")
        self.assertEqual(_fixed_unclassified_reason(unknown), "ORIGINAL_FILE_MISSING")

    def test_missing_auto_directory_requires_proven_absent_p1_for_all_list(self):
        import tempfile
        from auto_detect_owned_sources import OwnedSourcesRefused
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            work = base / "work"
            work.mkdir(mode=0o700)
            (work / "plan.json").write_text('{"page":"voice","result":"prepared"}\n')
            owned = base / "auto-detect-owned"
            auto_lock = base / "missing-auto-directory" / ".auto-domains.lock"
            with patch("auto_detect_owned_sources.OWNED_ROOT", owned), \
                 patch("auto_detect_gui_hostlist.AUTO_LOCK", auto_lock):
                for mode in (b"all", b"list"):
                    self.assertIsNone(_owned_under_original_p2(
                        work, os.geteuid(), mode=mode))
                with self.assertRaises(FileNotFoundError):
                    _owned_under_original_p2(work, os.geteuid(), mode=b"auto")
                owned.mkdir(mode=0o700)
                with self.assertRaisesRegex(
                    OriginalSourceGateRefused, "P1_OWNER_PRESENT_BUT_GUI_LOCK_ABSENT"):
                    _owned_under_original_p2(work, os.geteuid(), mode=b"all")

    def test_stdin_original_scalars_are_bounded_and_lossless(self):
        inputs = original_input(STRATEGY, mode="list", exclude="",
                                exclude_ipset="")
        input_bytes = MARKER + b"\0" + b"\0".join(inputs[name] for name in FIELDS) + b"\0"
        self.assertEqual(decode_pipe(input_bytes), inputs)
        for bad in (b"", input_bytes[:-1], b"UNKNOWN\0" + input_bytes,
                    input_bytes + b"extra\0"):
            with self.subTest(bad=bad[:20]), self.assertRaises(OriginalSourceGateRefused):
                decode_pipe(bad)

    def test_real_original_all_list_auto_and_voice_with_five_ordered_profiles(self):
        for mode in ("all", "list", "auto"):
            for voice in (False, True):
                with self.subTest(mode=mode, voice=voice):
                    fixture, kw = self.original(
                        mode=mode, voice=voice, exclude="ads.example.org",
                        exclude_ipset="203.0.113.0/24")
                    before = (fixture.release / "dvtws.args").read_bytes()
                    proof = qualify_source_to_managed(**kw)
                    self.assertEqual(proof.status,
                                     "ORIGINAL_NONACTIVATING_SOURCE_MANAGED_PARITY")
                    self.assertEqual(proof.mode, mode)
                    self.assertEqual(proof.authorization, "NONE")
                    self.assertFalse(proof.physical_transition_allowed)
                    self.assertEqual(len(proof.managed_locators), 9)
                    self.assertEqual(proof.original_args_sha256,
                                     __import__("hashlib").sha256(before).hexdigest())
                    self.assertGreaterEqual(proof.native_profile_count, 5)
                    self.assertIn(proof.native_source_map_status,
                                  ("ORIGINAL_NONAUTO_NO_SOURCE_MAP",
                                   "ORIGINAL_NONACTIVATING_MAP_AND_OWNER_INDEPENDENT_PROPOSAL"))
                    if mode != "auto":
                        self.assertEqual(proof.known_learning_count, 0)
                    self.assertEqual(before, (fixture.release / "dvtws.args").read_bytes())
                    self.assertFalse((fixture.release / "auto-detect-generation.json").exists())

    def test_real_original_changed_source_and_generated_bytes_refuse(self):
        fixture, kw = self.original(mode="list", exclude="ads.example.org",
                                    exclude_ipset="203.0.113.0/24")
        self.assertTrue(qualify_source_to_managed(**kw).managed_locators)
        data = dict(kw["inputs"], youtube=b"not-the-original.example.org")
        with self.assertRaises(ResourceCompileError):
            qualify_source_to_managed(**dict(kw, inputs=data))
        data = dict(kw["inputs"], mode=b"all")
        with self.assertRaises(OriginalSourceGateRefused):
            qualify_source_to_managed(**dict(kw, inputs=data))
        file = fixture.release / "managed" / "ipset-telegram.txt"
        file.write_bytes(file.read_bytes() + b"203.0.113.3\n")
        with self.assertRaises(ResourceCompileError):
            qualify_source_to_managed(**kw)

    def test_auto_requires_php_digest_and_exact_original_map(self):
        fixture, kw = self.original(mode="auto", voice=True,
                                    exclude="ads.example.org",
                                    exclude_ipset="198.51.100.0/24")
        self.assertTrue(qualify_source_to_managed(**kw).original_args_sha256)
        for digest in (None, "", "g" * 64, "a" * 63):
            with self.subTest(digest=digest), self.assertRaises(
                    OriginalSourceGateRefused):
                qualify_source_to_managed(**dict(kw, candidate_sha256=digest))
        src = fixture.release / "auto-detect-source-map.json"
        original = src.read_bytes()
        record = __import__("json").loads(original)
        record["final_args_sha256"] = "0" * 64
        src.write_text(__import__("json").dumps(record))
        with self.assertRaises(NativeParityRefused):
            qualify_source_to_managed(**kw)

    def test_original_argv_voice_ipfw_and_nonautos_tamper_refused(self):
        for mode in ("auto", "list", "all"):
            with self.subTest(mode=mode):
                fixture, kw = self.original(
                    mode=mode, voice=True, exclude="ads.example.org",
                    exclude_ipset="203.0.113.0/24")
                result = qualify_source_to_managed(**kw)
                self.assertGreater(result.native_profile_count, 0)
                file = fixture.release / "voice-plan.json"
                original = file.read_bytes()
                plan = __import__("json").loads(original)
                plan["capture"]["ordinary_rule_base"] = 19099
                file.write_text(__import__("json").dumps(plan))
                with self.assertRaises(NativeParityRefused):
                    qualify_source_to_managed(**kw)
                file.write_bytes(original)
                args = fixture.release / "dvtws.args"
                args.write_bytes(args.read_bytes().replace(b"--port=19899\n", b"--port=19900\n", 1))
                with self.assertRaises(NativeParityRefused):
                    qualify_source_to_managed(**kw)

    def test_nonautos_forbid_map_or_auto_digest(self):
        fixture, kw = self.original(mode="list")
        with self.assertRaises(OriginalSourceGateRefused):
            qualify_source_to_managed(
                **dict(kw, candidate_sha256="d" * 64))
        (fixture.release / "auto-detect-source-map.json").write_text("{}")
        with self.assertRaises(OriginalSourceGateRefused):
            qualify_source_to_managed(**kw)

    def test_real_original_final_seal_all_list_and_promoted_auto(self):
        for mode in ("all", "list", "auto"):
            for voice in (False, True):
                with self.subTest(mode=mode, voice=voice):
                    fixture, kw = self.original(
                        mode=mode, voice=voice, exclude="ads.example.org",
                        exclude_ipset="203.0.113.0/24")
                    before = qualify_source_to_managed(**kw)
                    self.original_plan(fixture)
                    if mode == "auto":
                        candidate = kw["candidate_sha256"]
                        original = origin.preflight_learning_tier(fixture.work, candidate)
                        self.assertGreater(len(original["learning_native_numbers"]), 0)
                        origin.promote_learning_release(fixture.work, candidate)
                        self.assertEqual(
                            origin.verify_learning_promotion(fixture.work, candidate)["schema"], 3)
                    create_seal(fixture.work, owner=os.geteuid())
                    sealed = qualify_source_to_managed(**dict(kw, sealed=True))
                    self.assertEqual(sealed.status, "ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY")
                    self.assertEqual(sealed.authorization, "NONE")
                    self.assertFalse(sealed.physical_transition_allowed)
                    self.assertEqual(sealed.original_args_sha256, before.original_args_sha256)
                    self.assertEqual(
                        sealed.final_args_sha256,
                        hashlib.sha256((fixture.release / "dvtws.args").read_bytes()).hexdigest())
                    self.assertEqual(
                        sealed.original_seal_sha256,
                        hashlib.sha256((fixture.work / "bundle-seal.json").read_bytes()).hexdigest())
                    self.assertEqual(verify_seal(fixture.work, owner=os.geteuid())["id"],
                                     fixture.work.name)
                    if mode == "auto":
                        self.assertNotEqual(sealed.final_args_sha256, before.original_args_sha256)
                    else:
                        self.assertEqual(sealed.final_args_sha256, before.original_args_sha256)

    def _s14_known_edit_pair(self, new_manual):
        import shutil
        import xml.etree.ElementTree as ET
        from auto_detect_effective_known import compose_stage
        from shared_apply_seal import _release_hash
        uid = os.geteuid()
        base, candidate = "d" * 64, "e" * 64
        strategy = "--filter-tcp=443\n<HOSTLIST:youtube>\n--lua-desync=fake\n--new\n--filter-tcp=80\n<HOSTLIST:user>\n--lua-desync=fake\n"
        old_manual = "youtube.com"
        owned = {"youtube": b"learned.example.org\n", "user": b"learned.example.org\n"}
        fixtures = []
        def build(manual, digest, changed):
            fixture = self.p2e.OriginalSharedGeneration("runTest")
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            if fixtures:
                # Preserve a shared parent and static reference before build.
                fixture.work.rmdir()
                fixture.work = fixtures[0].root / fixture.work.name
                fixture.work.mkdir(mode=0o700)
                fixture.release = fixture.work / "release"
                fixture.static = fixtures[0].static
            fixtures.append(fixture)
            fixture.build(strategy, mode="auto", rule_max="19099", youtube_domains=manual)
            tree = ET.parse(fixture.work / "candidate.xml")
            model = tree.getroot().find("./OPNsense/Zapret")
            for section, field, value in (("general", "enabled", "1"),
                    ("hostlist", "youtubedomains", manual), ("hostlist", "userdomains", "example.org")):
                branch = model.find(section)
                node = branch.find(field)
                if node is None:
                    node = ET.SubElement(branch, field)
                node.text = value
            tree.write(fixture.work / "candidate.xml", encoding="utf-8")
            plan = {"result":"prepared", "page":"strategies", "dependencies":base,
                    "changed_fields":changed, "candidate":{"general":{"enabled":"1"},
                    "hostlist":{"mode":"auto", "youtubedomains":manual,"userdomains":"example.org"}}}
            (fixture.work / "plan.json").write_text(json.dumps(plan))
            return fixture
        old = build(old_manual, base, [])
        new = build(new_manual, candidate, ["hostlist.youtubedomains"])
        private = old.root / "owned-parent"
        private.mkdir(mode=0o700)
        root = private / "owned"
        root.mkdir(mode=0o700)
        values = {"manifest.json": json.dumps({"schema":1,"kind":"native-auto-owned-known-hostlists",
                  "known":["youtube","user"],"initial_config_sha256":base}).encode(),
                  **{name+".txt":raw for name,raw in owned.items()}}
        for name, raw in values.items():
            (root/name).write_bytes(raw)
            (root/name).chmod(0o600)
        def compose(release):
            compose_stage(release/"managed/hostlist-youtube.txt",release/"managed/hostlist-user.txt",
                          root=root,lock=private/"destination.lock",owner_uid=uid)
        def qualify(fixture, manual, digest, known):
            inputs = original_input(strategy,mode="auto",exclude="",exclude_ipset="")
            inputs["youtube"] = manual.encode()
            result = qualify_source_to_managed(work=fixture.work,sources=BACKEND,inputs=inputs,
                    owned_known=known,owner_uid=uid,candidate_sha256=digest,sealed=True,
                    engine_version="v1.0.7")
            self.assertFalse(result.physical_transition_allowed)
            return result.effective
        # Original predecessor sealed before controlled P1-managed evolution.
        origin.promote_learning_release(old.work,base)
        old_seal = create_seal(old.work,owner=uid)
        old_effective = qualify(old,old_manual,base,None)
        live = old.root/"retired"
        shutil.copytree(old.release,live)
        compose(live)
        retired = _release_hash(live,uid)
        pins = origin.observe_retired_managed_postimages(old.work,live,retired,owner=uid)
        compose(new.release)
        origin.promote_learning_release(new.work,candidate)
        new_seal = create_seal(new.work,owner=uid)
        new_effective = qualify(new,new_manual,candidate,owned)
        return (old, new, live, retired, pins, owned, old_seal, new_seal,
                old_effective, new_effective, base, candidate)

    def test_s14_known_edit_retired_successor_compiler_parity(self):
        from shared_apply_seal import _release_hash
        uid = os.geteuid()
        (old, new, live, retired, pins, owned, old_seal, new_seal,
         _, _, base, candidate) = self._s14_known_edit_pair("youtube.com\n!learned.example.org")
        proof = origin.verify_learning_retired_successor
        kwargs = dict(retired_postimages=pins,owned_known=owned)
        # The candidate is distinct from the original ACK-qualified preimage.
        self.assertNotEqual(pins,tuple((path,hashlib.sha256((new.release/path).read_bytes()).hexdigest())
                                      for path,_ in pins))
        self.assertEqual(proof(old.work,new.work,base,candidate,retired,**kwargs),pins)
        for bad in (dict(kwargs,owned_known={"youtube":b"", "user":b""}),
                    dict(kwargs,retired_postimages=pins[::-1]),
                    dict(kwargs,retired_postimages=None),dict(kwargs,owned_known=None)):
            with self.assertRaises((ValueError,RuntimeError)):
                proof(old.work,new.work,base,candidate,retired,**bad)
        # Before retirement the old seal predates learned rows. Check the
        # candidate against the original compiler, not the old sealed list bytes.
        initial = origin.verify_learning_changed_successor
        initial(old.work,new.work,base,candidate,owned_known=owned)
        with self.assertRaises((ValueError,RuntimeError)):
            initial(old.work,new.work,base,candidate)
        with self.assertRaises((ValueError,RuntimeError)):
            initial(old.work,new.work,base,candidate,owned_known={"youtube":b"foreign.example.org\n", "user":b""})
        # Historical proof must use the exact previously qualified seal, not mutable P1.
        seal_pin = hashlib.sha256((new.work / "bundle-seal.json").read_bytes()).hexdigest()
        historical = dict(retired_postimages=pins, qualified_candidate_seal_sha256=seal_pin)
        self.assertEqual(proof(old.work,new.work,base,candidate,retired,**historical),pins)
        initial(old.work,new.work,base,candidate,qualified_candidate_seal_sha256=seal_pin)
        for bad in (dict(qualified_candidate_seal_sha256="0"*64),
                    dict(qualified_candidate_seal_sha256=seal_pin,owned_known=owned)):
            with self.assertRaises((ValueError,RuntimeError)):
                initial(old.work,new.work,base,candidate,**bad)
        for bad in (dict(historical, qualified_candidate_seal_sha256="0"*64),
                    dict(historical, retired_postimages=None),
                    dict(historical, retired_postimages=pins[::-1]),
                    dict(historical, owned_known=owned)):
            with self.assertRaises((ValueError,RuntimeError)):
                proof(old.work,new.work,base,candidate,retired,**bad)
        # Even a semantically valid but differently encoded seal is not the pinned one.
        seal_path = new.work / "bundle-seal.json"
        original_seal = seal_path.read_bytes()
        try:
            seal_path.write_bytes(original_seal + b" ")
            self.assertEqual(verify_seal(new.work,owner=uid),new_seal)
            with self.assertRaises((ValueError,RuntimeError)):
                proof(old.work,new.work,base,candidate,retired,**historical)
            with self.assertRaises((ValueError,RuntimeError)):
                initial(old.work,new.work,base,candidate,qualified_candidate_seal_sha256=seal_pin)
        finally:
            seal_path.write_bytes(original_seal)
        # No unlisted or mixed Config edit may qualify through this path.
        plan = json.loads((new.work / "plan.json").read_bytes())
        prior_xml = (old.work / "candidate.xml").read_bytes()
        candidate_xml = (new.work / "candidate.xml").read_bytes()
        compiler = origin._learning_known_edit_postimages
        for bad_plan in ({**plan,"changed_fields":[]},
                         {**plan,"changed_fields":["hostlist.youtubedomains"]*2},
                         {**plan,"changed_fields":["hostlist.youtubedomains","general.autorestart"]},
                         {**plan,"changed_fields":["hostlist.userdomains"]},
                         {**plan,"found_intent":{}},
                         {**plan,"candidate":{**plan["candidate"],"hostlist":{
                             **plan["candidate"]["hostlist"],"userdomains":"foreign.example"}}}):
            with self.assertRaises((ValueError,RuntimeError)):
                compiler(prior_xml,candidate_xml,bad_plan,base,owned)
        with self.assertRaises((ValueError,RuntimeError)):
            compiler(prior_xml,candidate_xml.replace(b"<divertport>19899</divertport>",
                    b"<divertport>19900</divertport>"),plan,base,owned)
        self.assertEqual(verify_seal(old.work,owner=uid),old_seal)
        self.assertEqual(verify_seal(new.work,owner=uid),new_seal)
        self.assertEqual(_release_hash(live,uid),retired)

    def test_s14_auto_single_list_live_projection_and_owner_identity(self):
        import shutil
        from shared_apply_seal import _release_hash
        from auto_detect_owner import _valid_learning_active, GenerationRefused, MAP_NAME
        uid = os.geteuid()
        (old, new, live, retired, pins, owned, old_seal, new_seal,
         old_effective, new_effective, base, candidate) = self._s14_known_edit_pair(
            "youtube.com\nmanual.example.org")
        name = "hostlist-youtube.txt"
        # The old seal predates both learned P1 rows.
        stale = gate._ordinary_effective_decision((old_effective, True), (new_effective, True))
        self.assertEqual(stale.kind, "RESTART_REQUIRED")
        self.assertEqual(set(stale.changed_active), {name, "hostlist-user.txt"})
        # Detached observation only: native ACK/owner/Config/FD9 proof remains mandatory.
        self.assertEqual(origin.verify_learning_retired_successor(
            old.work,new.work,base,candidate,retired,
            retired_postimages=pins,owned_known=owned), pins)
        observed = {Path(path).name: digest for path, digest in pins}
        effective_live = replace(old_effective,
            linked=tuple((key, observed.get(key, sha)) for key,sha in old_effective.linked),
            unlinked=tuple((key, observed.get(key, sha)) for key,sha in old_effective.unlinked))
        decision = gate._ordinary_effective_decision((effective_live,True),(new_effective,True))
        self.assertEqual(decision.kind,"RELOAD_SAFE_CANDIDATE")
        self.assertEqual(decision.changed_active,(name,))
        self.assertEqual(decision.changed_inactive,())
        self.assertFalse(decision.physical_transition_allowed)
        # Drive the actual native PREPARED semantic consumer with genuine
        # old/new seals and evolved HOSTLIST bytes. Only FreeBSD owner/FD9
        # observations and the already qualified pinned-source reads are mocked.
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_native_parity import NativeParity
        from neutral_schema3_previous_preimage import PreviousRuntimeReceipt
        from neutral_schema3_previous_physical import CompletePriorPreimage
        op, prior = new.work.name, old.work.name
        root, old_root = "1" * 64, "2" * 64
        source = gate.SourceGateReceipt("auto", "3" * 64, (),
            status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            generation=op, original_seal_sha256=hashlib.sha256(
                (new.work/"bundle-seal.json").read_bytes()).hexdigest(),
            effective=new_effective, requested_enabled=True,
            native=NativeParity("auto", "4" * 64, "5" * 64,
                "ORIGINAL_SOURCE_MAP", 0, 2, 2, (), (), "6" * 64, 19000, 19099))
        record = {"schema":2, "phase":"prepared",
            "detail":{"id":op,"base":base,"candidate":candidate,
                      "page":"strategies","changed_fields":["hostlist.youtubedomains"]},
            "previous":{"id":prior,"candidate":base,"page":"strategies"},
            "manifest":{"schema":2,"root_sha256":root,"seal_sha256":source.original_seal_sha256},
            "previous_manifest":{"schema":2,"root_sha256":old_root,
                "seal_sha256":hashlib.sha256((old.work/"bundle-seal.json").read_bytes()).hexdigest()}}
        physical = CompletePriorPreimage(op,root,prior,old_seal["sha256"]["release"],
            retired,base,"tun0",5432,"birth",6543,"monitor-birth","7" * 64)
        state = PreviousRuntimeReceipt(op,root,prior,base,"ready",5,2)
        store = Mock(read=Mock(return_value=record))
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
            # Portable fixture files belong to the runner, not native root.
            # Keep real seal/read/ACK/preimage verifiers and their owner
            # checks; translate only the native UID on these fixture paths.
            real_seal, real_read = gate.verify_seal, gate._read
            real_observe = origin.observe_retired_managed_postimages
            real_edit = gate._observe_learning_single_edit
            def fixture_path(path):
                self.assertTrue(Path(path).is_relative_to(old.root))
            def fixture_seal(path, *, owner):
                self.assertEqual(owner, 0)
                fixture_path(path)
                return real_seal(path, owner=uid)
            def fixture_read(path, owner_uid, limit, **kwargs):
                self.assertEqual(owner_uid, 0)
                fixture_path(path)
                return real_read(path, uid, limit, **kwargs)
            def fixture_observe(previous, active, tree, *, owner):
                self.assertEqual(owner, 0)
                fixture_path(previous); fixture_path(active)
                return real_observe(previous, active, tree, owner=uid)
            def fixture_edit(**kwargs):
                self.assertEqual(kwargs["owner_uid"], 0)
                for key in ("previous", "successor", "active"):
                    fixture_path(kwargs[key])
                with patch.object(gate.os, "geteuid", return_value=uid), \
                        patch.object(gate, "verify_seal", real_seal), \
                        patch.object(gate, "_read", real_read), \
                        patch.object(origin, "observe_retired_managed_postimages", real_observe):
                    return real_edit(**dict(kwargs, owner_uid=uid))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch.object(gate, "verify_seal", side_effect=fixture_seal))
            stack.enter_context(patch.object(gate, "_read", side_effect=fixture_read))
            stack.enter_context(patch.object(origin, "observe_retired_managed_postimages", side_effect=fixture_observe))
            stack.enter_context(patch.object(gate, "_observe_learning_single_edit", side_effect=fixture_edit))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",return_value=store))
            stack.enter_context(patch("shared_apply_seal.WORK",old.work.parent))
            stack.enter_context(patch("neutral_schema3_previous_physical.COMMON_ACTIVE",live))
            stack.enter_context(patch.object(gate,"_s10_native_bound_engine_readback",
                return_value={"engine_version":"v1.0.7"}))
            stack.enter_context(patch.object(gate,"_read_pinned_effective",
                side_effect=lambda *,detail,**kw: (new_effective if detail["id"]==op else old_effective,True)))
            stack.enter_context(patch("neutral_schema3_previous_preimage.attest_prepared_previous_under_fd9",
                return_value=state))
            physical_read=stack.enter_context(patch(
                "neutral_schema3_previous_physical.attest_previous_physical_under_fd9",return_value=physical))
            proposal=gate.native_plan_original_prepared_fd9(source)
            self.assertEqual(proposal.decision,decision)
            self.assertEqual(proposal.lifecycle_proposal,"RELOAD")
            self.assertEqual(proposal.authorization,"NONE")
            self.assertFalse(proposal.promotion_allowed)
            self.assertFalse(proposal.physical_transition_allowed)
            self.assertTrue(proposal.final_original_fd9_reattest_required)
            # Wrong independently observed tree, old seal, or out-of-scope
            # edit may never become a corrected semantic proposal.
            for bad in (replace(physical,active_release_sha256="0" * 64),
                        replace(physical,old_release_sha256="0" * 64)):
                physical_read.return_value=bad
                with self.assertRaises(gate.OriginalSourceGateRefused):
                    gate.native_plan_original_prepared_fd9(source)
            physical_read.return_value=physical
            record["detail"]["changed_fields"].append("general.autorestart")
            with self.assertRaises(gate.OriginalSourceGateRefused):
                gate.native_plan_original_prepared_fd9(source)
            record["detail"]["changed_fields"].pop()
            # The existing locked native consumer must use the exact same
            # ACK-qualified decision and genuine compiler/CAS observation.
            # Only native lock/owner readers are substituted in this fixture.
            from contextlib import contextmanager
            from neutral_schema3_previous_physical import LockedRunningPredecessor, PriorRunningToken
            running = PriorRunningToken(5432,"birth",6543,"monitor-birth","7" * 64)
            locked = LockedRunningPredecessor(op,prior,old_root,base,retired,running,"8" * 64)
            held = {"tree":retired,"owned":owned}
            @contextmanager
            def lock_observation(record_arg, *, queue_fd, config_fd):
                self.assertIs(record_arg,record)
                self.assertEqual((queue_fd,config_fd),(3,4))
                yield held["tree"], held["owned"]
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
            stack.enter_context(patch("auto_detect_original_lock_handoff.prepared_learning_observation_locked",
                side_effect=lock_observation))
            stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":b"auto"}))
            stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",return_value=source))
            stack.enter_context(patch.object(gate,"_s10_native_bound_engine_readback",
                return_value={"engine_version":"v1.0.7","engine_sha256":"9" * 64}))
            attested = stack.enter_context(patch(
                "neutral_schema3_previous_physical.attest_bound_running_predecessor_under_fd9",return_value=locked))
            stack.enter_context(patch("neutral_schema3_previous_physical._running_executable_identity",
                return_value=(1,2,"9" * 64)))
            stack.enter_context(patch("neutral_schema3_previous_physical._running_native",return_value=running))
            legacy = stack.enter_context(patch.object(gate,"_managed_change_preimages",
                side_effect=AssertionError("legacy sealed preimage")))
            def recheck(**kw):
                return gate.native_recheck_running_prepared_fd9(op,b"original",source=source,
                    semantic=proposal,config_fd=4,config_digest=base,**kw)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                recheck()
            exact = recheck(queue_fd=3)
            self.assertEqual(exact.learning_single_edit.before_tree_sha256,retired)
            self.assertEqual(exact.learning_single_edit.name,name)
            self.assertEqual(exact.learning_single_edit.acked_postimages,pins)
            self.assertEqual(exact.learning_single_edit.logical_candidate_sha256,candidate)
            self.assertEqual(exact.running,running)
            self.assertIsNone(exact.managed_preimages)
            self.assertFalse(exact.physical_transition_allowed)
            self.assertEqual(exact.authorization,"NONE")
            attested.assert_called_with(record,preimage=physical,config_fd=4,config_digest=base,queue_fd=3)
            held["tree"]="0" * 64
            with self.assertRaises(gate.OriginalSourceGateRefused):
                recheck(queue_fd=3)
            held["tree"]=retired
            # Reconstruct the proposal under the original FD4/P2a lock.
            import io
            from shared_apply_operation import _config_save_witness
            wire = gate._managed_handoff_wire(source, proposal, b"original", learning=True)
            witness = _config_save_witness(record["detail"], new_seal["sha256"]["plan.json"])
            writer = stack.enter_context(patch.object(gate, "native_write_running_managed_file_fd9",
                return_value={**record, "phase": "managed-writing"}))
            def handoff(data=wire, fd=3):
                return gate.native_write_managed_handoff_locked(op, witness, io.BytesIO(data),
                    config_fd=4, queue_fd=fd)
            self.assertEqual(handoff()["phase"], "managed-writing")
            writer.assert_called_once_with(op, b"original", source=source, semantic=proposal,
                config_fd=4, config_digest=base, queue_fd=3)
            writer.reset_mock()
            for fd in (None, 4, 9):
                with self.assertRaises(gate.OriginalSourceGateRefused):
                    handoff(fd=fd)
            held["tree"]="0" * 64
            with self.assertRaises(gate.OriginalSourceGateRefused):
                handoff()
            held["tree"]=retired
            header, raw = wire.split(b"\n", 1)
            altered = json.loads(header)
            altered["semantic"]="0" * 64
            with self.assertRaises(gate.OriginalSourceGateRefused):
                handoff(gate._managed_handoff_json(altered)+b"\n"+raw)
            writer.assert_not_called()
            legacy.assert_not_called()
            store._persist_record.assert_not_called()
        # Existing writer must refuse a detached observation of live drift.
        with self.assertRaises(gate.OriginalSourceGateRefused):
            gate._managed_change_preimages(effective_live,new_effective,decision,
                previous_release=old.release,candidate_release=new.release,
                active=live,owner_uid=uid)
        relative = "managed/"+name
        wanted = dict(new_effective.linked)[name]
        expected = _release_hash(live,uid,replacements=((relative,observed[name],wanted),))
        projected = old.root/"single-projected"
        shutil.copytree(live,projected)
        (projected/relative).write_bytes((new.release/relative).read_bytes())
        self.assertEqual(_release_hash(projected,uid),expected)
        self.assertNotEqual(expected,new_seal["sha256"]["release"])
        # The original semantic gate must produce a distinct, non-authorizing
        # live-edit preimage, rather than passing drift to the schema1 writer.
        scope = dict(previous=old.work, successor=new.work, active=live,
                     previous_digest=base, candidate_digest=candidate,
                     ack_tree_sha256=retired, owned_known=owned,
                     old=old_effective, candidate=new_effective, owner_uid=uid)
        observe = gate._observe_learning_single_edit
        receipt = observe(**scope)
        self.assertEqual(receipt, observe(**scope))
        self.assertEqual((receipt.physical_generation, receipt.physical_candidate_sha256),
                         (old.work.name, base))
        self.assertEqual((receipt.logical_generation, receipt.logical_candidate_sha256),
                         (new.work.name, candidate))
        self.assertEqual((receipt.before_tree_sha256, receipt.after_tree_sha256), (retired, expected))
        self.assertEqual(receipt.acked_postimages, pins)
        self.assertEqual((receipt.name, receipt.before_sha256, receipt.after_sha256),
                         (name, observed[name], wanted))
        self.assertEqual(receipt.live_identity[1], (live/relative).stat().st_ino)
        self.assertEqual(receipt.candidate_identity[1], (new.release/relative).stat().st_ino)
        self.assertEqual(receipt.physical_seal_sha256,
                         hashlib.sha256((old.work/'bundle-seal.json').read_bytes()).hexdigest())
        self.assertEqual(receipt.logical_seal_sha256,
                         hashlib.sha256((new.work/'bundle-seal.json').read_bytes()).hexdigest())
        self.assertEqual(receipt.authorization,"NONE")
        self.assertFalse(receipt.physical_transition_allowed)
        # Exact pre-P1 sealed bytes cannot restore the live learned preimage.
        self.assertNotEqual((old.release/relative).read_bytes(), (live/relative).read_bytes())
        reconstruct = gate._reconstruct_learning_single_edit_images
        images = dict(previous=old.work, successor=new.work, receipt=receipt,
                      owned_known=owned, owner_uid=uid)
        self.assertEqual(receipt.owned_source_sha256, tuple(
            (key, hashlib.sha256(value).hexdigest()) for key,value in sorted(owned.items())))
        before, after = reconstruct(**images)
        self.assertEqual(before, (live/relative).read_bytes())
        self.assertEqual(after, (projected/relative).read_bytes())
        # The target may already contain the new bytes (crash after CAS).
        # Reconstruction is independent of that target, and returns only data.
        (projected/relative).write_bytes(before)
        self.assertEqual(_release_hash(projected,uid),retired)
        (projected/relative).write_bytes(after)
        self.assertEqual(_release_hash(projected,uid),expected)
        self.assertEqual(reconstruct(**images),(before,after))
        same_output_owned = {**owned,"youtube":owned["youtube"]+b"youtube.com\n"}
        compiler = origin._learning_known_edit_images
        original_args = ((old.work/"candidate.xml").read_bytes(),
                         (new.work/"candidate.xml").read_bytes(),
                         json.loads((new.work/"plan.json").read_bytes()), base)
        self.assertEqual(compiler(*original_args,owned),
                         compiler(*original_args,same_output_owned))
        for bad in (dict(receipt=replace(receipt, before_sha256="0"*64)),
                    dict(receipt=replace(receipt, after_tree_sha256="0"*64)),
                    dict(receipt=replace(receipt, physical_seal_sha256="0"*64)),
                    dict(receipt=replace(receipt, logical_seal_sha256="0"*64)),
                    dict(receipt=replace(receipt, owned_source_sha256=receipt.owned_source_sha256[::-1])),
                    dict(owned_known=same_output_owned),
                    dict(receipt=replace(receipt, authorization="WRITE"))):
            with self.assertRaises((ValueError,RuntimeError)):
                reconstruct(**dict(images,**bad))
        for bad in (dict(ack_tree_sha256="0"*64), dict(active=old.release),
                    dict(owned_known={"youtube":b"foreign.example.org\n", "user":b""}),
                    dict(candidate=replace(new_effective, linked=tuple(
                        (k, "0"*64 if k==name else h) for k,h in new_effective.linked))),
                    dict(old=replace(old_effective, linked=tuple(
                        (k,h) for k,h in old_effective.linked if k!=name),
                        unlinked=tuple(sorted(old_effective.unlinked+((name,dict(old_effective.linked)[name]),)))))):
            with self.assertRaises((ValueError,RuntimeError)):
                observe(**dict(scope,**bad))
        # Even replacement by an identical file changes the CAS identity.
        target = live/relative
        temp = target.with_suffix(".temporary")
        temp.write_bytes(target.read_bytes())
        temp.chmod(target.stat().st_mode & 0o777)
        os.replace(temp,target)
        self.assertNotEqual(receipt,observe(**scope))
        for path in (MAP_NAME,origin.ORIGIN_FILE,"dvtws.args","dvtws.original.args"):
            self.assertEqual((projected/path).read_bytes(),(old.release/path).read_bytes())
        raw = (projected/MAP_NAME).read_bytes()
        source = json.loads((projected/origin.ORIGIN_FILE).read_bytes())
        original = (projected/"dvtws.original.args").read_bytes()
        argv = (projected/"dvtws.args").read_bytes()
        self.assertTrue(_valid_learning_active(raw,{"id":old.work.name,"candidate":base},source,original,argv))
        for owner in ({"id":old.work.name,"candidate":candidate},
                      {"id":new.work.name,"candidate":candidate}):
            with self.assertRaises(GenerationRefused):
                _valid_learning_active(raw,owner,source,original,argv)
        self.assertEqual(verify_seal(old.work,owner=uid),old_seal)
        self.assertEqual(verify_seal(new.work,owner=uid),new_seal)
        self.assertEqual(_release_hash(live,uid),retired)

    def test_s14_managed_learning_ack_anchor_refuses_history_substitution(self):
        from unittest.mock import Mock
        from auto_detect_owner import LearningGenerationProof, OwnerToken
        import auto_detect_cursor_chain as chain
        epoch, ack = "2"*64, "8"*64
        generation = "a"*32
        proof = LearningGenerationProof(OwnerToken(5432,"birth","dvtws2"),
            generation,generation,"d"*64,"3"*64,"4"*64,())
        work = Path("/original") / generation
        queue = Mock(uid=0, locked_fd=3)
        queue.segments.return_value = []
        receipts = Mock(uid=0)
        tip = dict(root=work/"chain", cycle=0, sequence=1, slot=None,
            intent=None, acked_plans=({},), epoch_sha256=epoch,
            previous_ack_sha256=ack)
        with patch.object(chain,"CursorChain") as factory, \
                patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                patch("shared_apply_seal._project_acked_learning_tree",return_value="c"*64) as project:
            read = factory.return_value.learning_tip
            read.return_value = tip
            def run(**extra):
                return gate._managed_learning_ack_anchor_locked(queue,receipts,proof,
                    work,queue_fd=3,epoch=epoch,**extra)
            self.assertEqual(run(expected_tree="c"*64),(1,ack))
            project.assert_called_once()
            self.assertEqual(run(),(1,ack))
            for change in (dict(cycle=1),dict(slot=work),dict(intent={}),
                           dict(debug_cut_pending=work),dict(sequence=2),
                           dict(epoch_sha256="0"*64),dict(previous_ack_sha256="bad"),
                           dict(previous_ack_sha256=epoch)):
                read.return_value = {**tip,**change}
                with self.assertRaises((ValueError,RuntimeError)):
                    run()
            read.return_value = {**tip,"sequence":0,"acked_plans":(),"previous_ack_sha256":epoch}
            self.assertEqual(run(),(0,epoch))
            read.side_effect = [tip,{**tip,"previous_ack_sha256":"9"*64}]
            with self.assertRaises((ValueError,RuntimeError)):
                run()
            read.side_effect = None
            read.return_value = tip
            queue.segments.return_value = [work]
            with self.assertRaises((ValueError,RuntimeError)):
                run()
            queue.segments.return_value = []
            project.return_value = "0"*64
            with self.assertRaises((ValueError,RuntimeError)):
                run(expected_tree="c"*64)

    def test_s14_managed_config_checkpoint_keeps_original_locks_and_epoch(self):
        import fcntl
        import stat
        import tempfile
        from contextlib import ExitStack
        from types import SimpleNamespace
        from auto_detect_queue import DurableInbox, QueueSafetyError
        from auto_detect_original_lock_handoff import assert_inherited_config_fd, inherited_original_locks
        from auto_detect_destination_commit import exclusive_destination_lock
        from managed_inode_barrier import _payload
        from shared_apply_operation import (_managed_learning_intent, _managed_learning_terminal_pair,
            _config_save_witness, _managed_config_ready)
        uid = os.geteuid()
        prior = dict(id="a"*32,page="strategies",base="b"*64,candidate="c"*64,changed_fields=[])
        detail = dict(id="d"*32,page="strategies",base=prior["candidate"],candidate="e"*64,
                      changed_fields=["hostlist.youtubedomains"])
        def manifest(owner, seal):
            return dict(schema=2,generation=owner["id"],candidate_sha256=owner["candidate"],
                        root_sha256="f"*64,seal_sha256=seal)
        prepared = dict(schema=1,phase="prepared",detail=detail,previous=prior,
                        manifest=manifest(detail,"1"*64),previous_manifest=manifest(prior,"2"*64))
        def identity(inode, ctime=1, mtime=1, filemode=stat.S_IFREG|0o600, links=1):
            return [1,inode,ctime,mtime,7,filemode,uid,os.getgid(),links]
        owned = {"user":"one.example\n", "youtube":"two.example\n"}
        edit = gate.LearningSingleEditPreimage(prior["id"],prior["candidate"],"2"*64,
            detail["id"],detail["candidate"],"1"*64,"3"*64,"4"*64,
            (("managed/hostlist-youtube.txt","5"*64),("managed/hostlist-user.txt","6"*64)),
            gate._learning_owned_source_pins({k:v.encode() for k,v in owned.items()}),
            "hostlist-youtube.txt","5"*64,"7"*64,tuple(identity(11)),tuple(identity(12)))
        epoch, anchor, running = "8"*64, (1,"9"*64), "0"*64
        row = _managed_learning_intent(prepared,edit,running_sha256=running,
                                      epoch_sha256=epoch,ack_anchor=anchor)
        token = ".auto-detect-"+"a"*32+".tmp"
        row.update(ready=dict(device=1,inode=13,mtime_ns=2,size=7,sha256=edit.after_sha256,temp=token),
                   barrier=dict(directory=identity(14,filemode=stat.S_IFDIR|0o700,links=2),
                                record=identity(15),sha256=hashlib.sha256(_payload(token)).hexdigest()),
                   installed=identity(13,ctime=3,mtime=2))
        writing = dict(prepared,phase="managed-writing",managed=row)
        saving = dict(writing,phase="managed-config-saving")
        proof = SimpleNamespace(operation_id=prior["id"],generation=prior["id"],
                                owner_candidate_sha256=prior["candidate"],learning=())
        plan = "a"*64
        witness = _config_save_witness(detail,plan)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            parent = Path(folder)
            config, target = parent/"config.xml", parent/"target.lock"
            base, candidate = b"<base/>", b"<candidate/>"
            config.write_bytes(base)
            target.touch(mode=0o600)
            qroot = parent/"queue"
            qroot.mkdir(mode=0o700)
            (qroot/"pending").mkdir(mode=0o700)
            (qroot/"inbox.txt").touch(mode=0o600)
            owner = DurableInbox(qroot,owner_uid=uid)
            borrowed = DurableInbox(qroot,owner_uid=uid)
            stack.enter_context(owner.exclusive())
            queue_fd = fcntl.fcntl(owner.locked_fd,fcntl.F_DUPFD,20)
            stack.callback(os.close,queue_fd)
            config_file = stack.enter_context(config.open("r+b"))
            config_fd = fcntl.fcntl(config_file.fileno(),fcntl.F_DUPFD,20)
            stack.callback(os.close,config_fd)
            fcntl.flock(config_fd,fcntl.LOCK_EX)
            store = SharedApplyOperation(parent/"journal",owner=uid)
            store._persist_record(writing)
            self.assertFalse(_managed_config_ready(writing))
            def locks():
                self.assertEqual(borrowed.locked_fd,queue_fd)
                for path in (config,owner.lock,target):
                    with path.open("rb") as other, self.assertRaises(BlockingIOError):
                        fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
            def physical(record, fd, *, saved=False):
                self.assertEqual(store.read(),record)
                self.assertEqual(fd,config_fd)
                expected = candidate if saved else base
                if os.pread(fd,1024,0)!=expected:
                    raise OriginalSourceGateRefused("fixture wrong Config image")
                return proof,epoch
            def installed(*args, **kwargs):
                locks()
                self.assertEqual(kwargs["learning_owned"](),{k:v.encode() for k,v in owned.items()})
            def history(*args, **kwargs):
                locks()
                return anchor
            def sync(fd):
                if fd==config_fd:
                    locks()
                    if fail_sync[0]:
                        raise OSError("fixture Config fsync failure")
                    syncs.append(fd)
                real_sync(fd)
            def persist(record):
                locks()
                if record["phase"]=="committed":
                    self.assertTrue(syncs)
                return real_persist(record)
            real_sync, real_persist = os.fsync, store._persist_record
            syncs, fail_sync = [], [False]
            stack.enter_context(patch.object(gate.sys,"platform","freebsd"))
            stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",return_value=store))
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd",
                side_effect=lambda fd,path,**kw:assert_inherited_config_fd(fd,config,owner_uid=uid)))
            stack.enter_context(patch("auto_detect_original_lock_handoff.inherited_original_locks",
                side_effect=lambda q,qfd,cfd,path,**kw:inherited_original_locks(q,qfd,cfd,config,owner_uid=uid)))
            stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock",
                side_effect=lambda path,owner_uid,**kw:exclusive_destination_lock(target,uid,**kw)))
            stack.enter_context(patch("auto_detect_destination_commit._attest_bound_managed_installed_locked",
                                     side_effect=installed))
            stack.enter_context(patch("auto_detect_owner.attest_managed_learning_predecessor",side_effect=physical))
            stack.enter_context(patch("auto_detect_post_drop._original_epoch_queue",return_value=(borrowed,object())))
            stack.enter_context(patch("auto_detect_owned_sources.read_owned",return_value=owned))
            stack.enter_context(patch.object(gate,"verify_seal",return_value={"sha256":{"plan.json":plan}}))
            history_mock = stack.enter_context(patch.object(gate,"_managed_learning_ack_anchor_locked",side_effect=history))
            stack.enter_context(patch.object(gate,"_native_managed_running_digest",return_value=running))
            stack.enter_context(patch.object(store,"_persist_record",side_effect=persist))
            stack.enter_context(patch.object(gate.os,"fsync",side_effect=sync))
            def run(saved, **changes):
                args = dict(operation=detail["id"],witness_sha256=witness,config_fd=config_fd,queue_fd=queue_fd,saved=saved)
                return gate._native_checkpoint_managed_learning_config_fd9(**dict(args,**changes))
            self.assertEqual(gate.native_attest_managed_learning_config_fd9(detail["id"],witness,
                              config_fd=config_fd,queue_fd=queue_fd),writing)
            self.assertEqual(store.read(),writing)
            with self.assertRaises(OriginalSourceGateRefused):
                run(False,witness_sha256="b"*64)
            with self.assertRaises(OriginalSourceGateRefused):
                run(True)
            self.assertEqual(store.read(),writing)
            self.assertEqual(run(False),saving)
            with self.assertRaises(OriginalSourceGateRefused):
                run(True)
            self.assertEqual(store.read(),saving)
            self.assertEqual(syncs,[])
            os.pwrite(config_fd,candidate,0)
            os.ftruncate(config_fd,len(candidate))
            history_mock.side_effect = lambda *a,**kw:(1,"b"*64)
            with self.assertRaises(OriginalSourceGateRefused):
                run(True)
            self.assertEqual(store.read(),saving)
            history_mock.side_effect = history
            fail_sync[0] = True
            with self.assertRaises(QueueSafetyError) as failed_sync:
                run(True)
            self.assertIsInstance(failed_sync.exception.__cause__,OSError)
            self.assertEqual(store.read(),saving)
            self.assertEqual(syncs,[])
            fail_sync[0] = False
            terminal = run(True)
            self.assertEqual(store.read(),terminal)
            self.assertEqual(terminal["phase"],"committed")
            self.assertEqual(_managed_learning_terminal_pair(terminal),
                             ((detail,prepared["manifest"]),(prior,prepared["previous_manifest"]),edit,anchor))
            self.assertEqual(syncs,[config_fd])
            with self.assertRaises(OriginalSourceGateRefused):
                run(True)
            self.assertEqual(store.read(),terminal)
            self.assertEqual(os.pread(config_fd,1024,0),candidate)
            self.assertEqual(set(store.root.iterdir()),{store.root/"operation.json"})

    def test_s14_auto_single_list_original_wal_cas_rollback(self):
        from auto_detect_destination_commit import (
            _write_bound_managed_file_locked, _restore_bound_managed_file_locked,
            _attest_bound_managed_installed_locked)
        from shared_apply_operation import (_managed_config_ready, committed_owner,
            committed_manifest, MAX_RECORD)
        from shared_apply_seal import _release_hash
        uid = os.geteuid()
        (old, new, live, retired, pins, owned, old_seal, new_seal,
         old_effective, new_effective, base, candidate) = self._s14_known_edit_pair(
            "youtube.com\nmanual.example.org")
        parent = old.work.parent
        store = SharedApplyOperation(parent / "cas-journal", owner=uid)
        prior = {"id": old.work.name, "page": "strategies", "base": base,
                 "candidate": base, "changed_fields": []}
        detail = {"id": new.work.name, "page": "strategies", "base": base,
                  "candidate": candidate, "changed_fields": ["hostlist.youtubedomains"]}
        def pin(d, work):
            return {"schema": 2, "generation": d["id"], "candidate_sha256": d["candidate"],
                    "root_sha256": "a" * 64,
                    "seal_sha256": hashlib.sha256((work / "bundle-seal.json").read_bytes()).hexdigest()}
        prepared = {"schema": 1, "phase": "prepared", "detail": detail, "previous": prior,
                    "manifest": pin(detail, new.work), "previous_manifest": pin(prior, old.work)}
        def observe():
            return gate._observe_learning_single_edit(previous=old.work, successor=new.work,
                active=live, previous_digest=base, candidate_digest=candidate,
                ack_tree_sha256=retired, owned_known=owned, old=old_effective,
                candidate=new_effective, owner_uid=uid)
        receipt = observe()
        target = live / "managed" / receipt.name
        before, after = target.read_bytes(), (new.release / "managed" / receipt.name).read_bytes()
        self.assertNotEqual(before, (old.release / "managed" / receipt.name).read_bytes())
        # Portable: native FD9/root proof mocked; seals, bytes, inodes, WAL real.
        opts = dict(parent=parent, active=live, attest=lambda: True,
                    learning_owned=lambda: dict(owned))
        for fault in (False, True):
            with self.subTest(after_rename_failure=fault), \
                    patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                    patch("neutral_root_stage.verify_original_operation_pins"):
                store._persist_record(prepared)
                receipt = observe()
                replace_file = os.replace
                seen = []
                def replace_once(source, dest, **kwargs):
                    if Path(dest) == target:
                        intent = store.read()
                        self.assertEqual(intent["phase"], "managed-writing")
                        self.assertIn("learning", intent["managed"])
                        self.assertEqual(intent["managed"]["ready"]["inode"], Path(source).stat().st_ino)
                        seen.append(True)
                    result = replace_file(source, dest, **kwargs)
                    if fault and Path(dest) == target:
                        raise OSError("S14 injected after rename")
                    return result
                with patch("os.replace", side_effect=replace_once):
                    if fault:
                        with self.assertRaisesRegex(OSError, "S14 injected after rename"):
                            _write_bound_managed_file_locked(store, prepared, receipt, **opts,
                                running_sha256="1"*64, learning_epoch_sha256="2"*64,
                                learning_ack_anchor=(1,"8"*64))
                    else:
                        _write_bound_managed_file_locked(store, prepared, receipt, **opts,
                            running_sha256="1"*64, learning_epoch_sha256="2"*64,
                                learning_ack_anchor=(1,"8"*64))
                pending = store.read()
                self.assertEqual(seen, [True])
                self.assertEqual(target.read_bytes(), after)
                self.assertEqual(_release_hash(live, uid), receipt.after_tree_sha256)
                self.assertLess((store.root / "operation.json").stat().st_size, MAX_RECORD)
                self.assertFalse(_managed_config_ready(pending))
                self.assertEqual("installed" in pending["managed"], not fault)
                if not fault:
                    _attest_bound_managed_installed_locked(store, pending, parent=parent,
                        active=live, learning_owned=opts["learning_owned"])
                with self.assertRaises(SharedOperationError):
                    store._checkpoint_managed_config(pending, saved=False, attest=lambda: True,
                        shared_work_parent=parent)
                with self.assertRaises((ValueError, RuntimeError)):
                    _restore_bound_managed_file_locked(store, pending,
                        parent=parent, active=live, attest=lambda: True)
                with self.assertRaises((ValueError, RuntimeError)):
                    _restore_bound_managed_file_locked(store, pending, **dict(opts,
                        learning_owned=lambda: {**owned, "youtube": owned["youtube"]+b"youtube.com\n"}))
                self.assertEqual(store.read(), pending)
                self.assertEqual(target.read_bytes(), after)
                restored = _restore_bound_managed_file_locked(store, pending, **opts)
                self.assertEqual(restored["phase"], "restored")
                self.assertEqual(committed_owner(restored), prior)
                self.assertEqual(committed_manifest(restored), prepared["previous_manifest"])
                self.assertEqual(target.read_bytes(), before)
                self.assertEqual(_release_hash(live, uid), retired)
                self.assertEqual(verify_seal(old.work, owner=uid), old_seal)
                self.assertEqual(verify_seal(new.work, owner=uid), new_seal)
        # A crash just after intent fsync has no owned scratch namespace yet.
        with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                patch("neutral_root_stage.verify_original_operation_pins"):
            store._persist_record(prepared)
            receipt = observe()
            with patch("auto_detect_destination_commit._replace",
                       side_effect=OSError("S14 injected after intent")):
                with self.assertRaisesRegex(OSError, "S14 injected after intent"):
                    _write_bound_managed_file_locked(store, prepared, receipt, **opts,
                        running_sha256="1"*64, learning_epoch_sha256="2"*64,
                                learning_ack_anchor=(1,"8"*64))
            pending = store.read()
            self.assertNotIn("ready", pending["managed"])
            from shared_apply_operation import _validate_record
            for key, value in (("schema", 2),
                               ("candidate_identity", pending["managed"]["before_identity"]),
                               ("ack_sequence", True), ("ack_sequence", 513),
                               ("ack_sequence", 0), ("ack_sha256", "2"*64),
                               ("acked_postimages", list(reversed(pending["managed"]["learning"]["acked_postimages"])))):
                bad = json.loads(json.dumps(pending))
                bad["managed"]["learning"][key] = value
                with self.assertRaises(SharedOperationError):
                    _validate_record(bad)
            residue = target.parent / ".auto-detect-00000000000000000000000000000000.tmp"
            residue.write_bytes(b"foreign")
            with self.assertRaises((ValueError, RuntimeError)):
                _restore_bound_managed_file_locked(store, pending, **opts)
            self.assertEqual(residue.read_bytes(), b"foreign")
            self.assertEqual(store.read(), pending)
            residue.unlink()  # Test-owned fixture only, not production recovery.
            self.assertEqual(_restore_bound_managed_file_locked(store, pending, **opts)["phase"], "restored")
            self.assertEqual(_release_hash(live, uid), retired)

        # Exercise the original native writer entry (not just its file primitive).
        # Only native process/epoch/descriptor and P1 readers are substituted;
        # the file lock, compiled files, CAS, WAL and rollback remain real.
        from contextlib import ExitStack, nullcontext
        from unittest.mock import Mock
        from neutral_schema3_previous_physical import LockedRunningPredecessor, PriorRunningToken
        from auto_detect_owner import LearningGenerationProof, OwnerToken
        running = PriorRunningToken(5432,"birth",6543,"monitor-birth","7"*64)
        executable = (1,2,"9"*64)
        epoch = "2"*64
        proof = LearningGenerationProof(OwnerToken(5432,"birth","dvtws2"),
            prior["id"],prior["id"],base,"3"*64,"4"*64,())
        effective_live = replace(old_effective,linked=tuple(
            (k,dict((Path(path).name,h) for path,h in pins).get(k,h)) for k,h in old_effective.linked),
            unlinked=tuple((k,dict((Path(path).name,h) for path,h in pins).get(k,h)) for k,h in old_effective.unlinked))
        decision = gate._ordinary_effective_decision((effective_live,True),(new_effective,True))
        semantic = gate.OriginalSemanticReceipt(detail["id"],prior["id"],"a"*64,"a"*64,
            decision,None,lifecycle_proposal="RELOAD")
        source = gate.SourceGateReceipt("auto","3"*64,(),generation=detail["id"],
            effective=new_effective,requested_enabled=True)
        lock = parent / "native-target.lock"
        lock.touch(mode=0o600)
        queue = Mock(uid=0,locked_fd=3)
        queue.segments.return_value = []
        receipts = Mock(uid=0)
        plans = ({"live": {Path(path).name.removeprefix("hostlist-").removesuffix(".txt"): {
            "path": str(live/path), "before": hashlib.sha256((old.release/path).read_bytes()).hexdigest(),
            "after": digest} for path,digest in pins
            if hashlib.sha256((old.release/path).read_bytes()).hexdigest() != digest}},)
        tip = dict(root=old.work/"chain",cycle=0,sequence=1,slot=None,intent=None,
            acked_plans=plans,epoch_sha256=epoch,previous_ack_sha256="8"*64,
            acked_sha256=("8"*64,))
        for fault in (False, True):
            store._persist_record(prepared)
            receipt = observe()
            physical = LockedRunningPredecessor(detail["id"],prior["id"],"a"*64,base,
                retired,running,epoch,executable_identity=executable,learning_single_edit=receipt)
            with ExitStack() as stack:
                stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",return_value=store))
                stack.enter_context(patch("shared_apply_seal.WORK",parent))
                stack.enter_context(patch("neutral_schema3_previous_physical.COMMON_ACTIVE",live))
                stack.enter_context(patch("auto_detect_gui_hostlist.AUTO_LOCK",lock))
                # Exercise the actual flock and inode checks on a test-owned
                # lock; native callers must still request UID 0.
                import shared_apply_seal as seal_module
                from auto_detect_destination_commit import exclusive_destination_lock
                real_seal = gate.verify_seal
                real_acked = seal_module._project_acked_learning_tree
                real_managed = seal_module._project_managed_learning_tree
                def fixture_lock(path, owner_uid, **kwargs):
                    self.assertEqual((path, owner_uid), (lock, 0))
                    return exclusive_destination_lock(path, uid, **kwargs)
                def fixture_seal(path, *, owner):
                    self.assertIn(owner, (0, uid))
                    self.assertTrue(Path(path).is_relative_to(parent))
                    return real_seal(path, owner=uid)
                def fixture_projection(fn):
                    def project(work, active, evidence, *, owner, **kwargs):
                        self.assertEqual((work, active, owner), (old.work, live, 0))
                        return fn(work, active, evidence, owner=uid, **kwargs)
                    return project
                stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock",
                    side_effect=fixture_lock))
                stack.enter_context(patch.object(gate, "verify_seal", side_effect=fixture_seal))
                stack.enter_context(patch.object(seal_module, "_project_acked_learning_tree",
                    side_effect=fixture_projection(real_acked)))
                stack.enter_context(patch.object(seal_module, "_project_managed_learning_tree",
                    side_effect=fixture_projection(real_managed)))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("auto_detect_post_drop._original_epoch_queue",return_value=(queue,receipts)))
                chain = stack.enter_context(patch("auto_detect_cursor_chain.CursorChain"))
                chain.return_value.learning_tip.return_value = tip
                stack.enter_context(patch("auto_detect_original_lock_handoff.inherited_original_locks",return_value=nullcontext()))
                stack.enter_context(patch("auto_detect_owned_sources.read_owned",return_value={k:v.decode() for k,v in owned.items()}))
                stack.enter_context(patch("auto_detect_owner.attest_prepared_ordinary_learning_predecessor",return_value=(proof,epoch)))
                pending_attest=stack.enter_context(patch("auto_detect_owner.attest_managed_learning_predecessor",return_value=(proof,epoch),create=True))
                stack.enter_context(patch.object(gate,"native_recheck_running_prepared_fd9",return_value=physical))
                stack.enter_context(patch.object(gate,"_native_managed_running_digest",return_value=gate._managed_running_digest(running,executable)))
                write = lambda: gate.native_write_running_managed_file_fd9(detail["id"],b"original",
                    source=source,semantic=semantic,config_fd=4,config_digest=base,queue_fd=3)
                original_replace=os.replace
                def replace_once(src,dst,**kwargs):
                    out=original_replace(src,dst,**kwargs)
                    if fault and Path(dst)==target and target.read_bytes()==after:
                        raise OSError("S14 injected native writer after rename")
                    return out
                with patch("os.replace",side_effect=replace_once):
                    if fault:
                        with self.assertRaisesRegex(OSError,"S14 injected native writer after rename"):
                            write()
                    else:
                        result=write()
                        self.assertEqual(result,store.read())
                        self.assertIn("installed",result["managed"])
                        self.assertEqual(result["managed"]["learning"]["ack_sequence"],1)
                        self.assertEqual(result["managed"]["learning"]["ack_sha256"],"8"*64)
                        self.assertFalse(_managed_config_ready(result))
                        self.assertEqual(target.read_bytes(),after)
                        # Fresh original Config-held evidence after CAS, before any save.
                        from shared_apply_operation import _config_save_witness
                        witness = _config_save_witness(detail, new_seal["sha256"]["plan.json"])
                        def pre_save(**changes):
                            args = dict(operation=detail["id"], witness_sha256=witness,
                                        config_fd=4, queue_fd=3)
                            # The public native admission is mocked only for
                            # this call; actual fixture-owner readback stays real.
                            from auto_detect_destination_commit import _attest_bound_managed_installed_locked
                            def fixture_installed(*args, **kwargs):
                                with patch.object(gate.os, "geteuid", return_value=uid):
                                    return _attest_bound_managed_installed_locked(*args, **kwargs)
                            with patch.object(gate.sys, "platform", "freebsd"), \
                                    patch.object(gate.os, "geteuid", return_value=0), \
                                    patch("auto_detect_destination_commit._attest_bound_managed_installed_locked",
                                          side_effect=fixture_installed):
                                return gate.native_attest_managed_learning_config_fd9(**dict(args, **changes))
                        self.assertEqual(pre_save(), result)
                        # Identical installed bytes do not prove the same ACK prefix.
                        chain.return_value.learning_tip.return_value = {**tip,"previous_ack_sha256":"9"*64}
                        with self.assertRaises((ValueError,RuntimeError)):
                            pre_save()
                        chain.return_value.learning_tip.return_value = tip
                        for bad in (dict(witness_sha256="0"*64), dict(queue_fd=4),
                                    dict(queue_fd=9), dict(queue_fd=None),
                                    dict(operation=prior["id"])):
                            with self.assertRaises((ValueError,RuntimeError)):
                                pre_save(**bad)
                        with patch("auto_detect_owned_sources.read_owned", return_value={
                                **{k:v.decode() for k,v in owned.items()},
                                "youtube":owned["youtube"].decode()+"youtube.com\n"}):
                            with self.assertRaises((ValueError,RuntimeError)):
                                pre_save()
                        with patch("auto_detect_owner.attest_managed_learning_predecessor",
                                   return_value=(proof,"0"*64)):
                            with self.assertRaises((ValueError,RuntimeError)):
                                pre_save()
                        with patch.object(gate,"_native_managed_running_digest",return_value="0"*64):
                            with self.assertRaises((ValueError,RuntimeError)):
                                pre_save()
                        self.assertEqual(store.read(), result)
                        self.assertEqual(target.read_bytes(), after)
                        self.assertFalse(_managed_config_ready(result))
                        _restore_bound_managed_file_locked(store,result,**opts)
                self.assertTrue(pending_attest.called)
                self.assertEqual(store.read()["phase"],"restored")
                self.assertEqual(target.read_bytes(),before)
                self.assertEqual(_release_hash(live,uid),retired)

    def test_same_original_source_to_prepared_and_bound_root(self):
        for mode in ("all", "list", "auto"):
            with self.subTest(mode=mode):
                fixture, kw = self.original(mode=mode, voice=True)
                self.original_plan(fixture)
                digest = "d" * 64
                if mode == "auto":
                    origin.promote_learning_release(fixture.work, digest)
                create_seal(fixture.work, owner=os.geteuid())
                source = qualify_source_to_managed(
                    **dict(kw, sealed=True, engine_version="v1.0.7"))
                self.assertEqual(source.effective.argv_sha256, source.original_args_sha256)
                self.assertEqual(source.native.original_args_sha256, source.original_args_sha256)
                journal_root = fixture.work.parent / "journal"
                journal = SharedApplyOperation(journal_root, owner=os.geteuid())
                detail = {"id": fixture.work.name, "page": "strategies",
                          "base": "a" * 64, "candidate": digest, "changed_fields": []}
                journal.advance("prepared", detail)
                before = journal.read()
                args = dict(source=source, candidate_sha256=digest, enabled=True,
                            parent=fixture.work.parent, journal_root=journal_root,
                            owner_uid=os.geteuid())
                with self.assertRaises(RootStageRefused):
                    attest_prepared_source_root(**dict(args, candidate_sha256="c" * 64))
                for altered in (replace(source, original_seal_sha256="0" * 64),
                                replace(source, final_args_sha256="0" * 64),
                                replace(source, candidate_input_sha256="0" * 64)):
                    with self.assertRaises(RootStageRefused):
                        attest_prepared_source_root(**dict(args, source=altered))
                candidate = attest_prepared_source_root(**args)
                self.assertEqual(journal.read(), before)
                self.assertFalse((fixture.work / "manifest.json").exists())
                self.assertFalse(candidate.physical_transition_allowed)
                common = dict(generation=fixture.work.name, native=source.native,
                              effective=source.effective, mode=mode, enabled=True,
                              parent=fixture.work.parent, journal_root=journal_root,
                              owner_uid=os.geteuid(), schema3=mode == "auto")
                staged = _stage_candidate(candidate=candidate, **common)
                with patch("voice_ipfw_adapter.require_lifecycle_lock", return_value=None):
                    bound = journal.bind_prepared_manifest(
                        generation=fixture.work.name, effective=source.effective,
                        native=source.native, mode=mode, enabled=True,
                        shared_work_parent=fixture.work.parent, schema3=mode == "auto")
                recheck = _attest_bound_candidate(**common)
                self.assertEqual(staged.root_sha256, candidate.sha256)
                self.assertEqual(bound["manifest"]["root_sha256"], candidate.sha256)
                self.assertEqual(recheck.root_sha256, candidate.sha256)
                self.assertEqual(journal.read()["phase"], "prepared")
                # Original source can be re-read only with its exact pinned
                # sibling. The normal unbound source path still refuses it.
                with self.assertRaises(OriginalSourceGateRefused):
                    qualify_source_to_managed(
                        **dict(kw, sealed=True, engine_version="v1.0.7"))
                self.assertEqual(qualify_source_to_managed(
                    **dict(kw, sealed=True, engine_version="v1.0.7",
                           bound_root_sha256=bound["manifest"]["root_sha256"])), source)
                with self.assertRaises(OriginalSourceGateRefused):
                    qualify_source_to_managed(
                        **dict(kw, sealed=True, engine_version="v1.0.7",
                               bound_root_sha256="0" * 64))
                with self.assertRaises(SharedOperationError):
                    journal.advance("activating", detail)


    def test_s10_bound_original_fd9_to_real_sealed_s08d_for_all_list_auto(self):
        """Genuine original source with simulated native owner; NEVER a Start."""
        from unittest.mock import patch
        for mode in ("all", "list", "auto"):
            with self.subTest(mode=mode):
                fixture, kw = self.original(mode=mode, voice=True)
                self.original_plan(fixture)
                if mode == "auto":
                    origin.promote_learning_release(fixture.work,
                                                    kw["candidate_sha256"])
                create_seal(fixture.work, owner=os.geteuid())
                expected = qualify_source_to_managed(
                    **dict(kw, sealed=True, engine_version="v1.0.7"))
                wire = MARKER + b"\0" + b"\0".join(
                    kw["inputs"][name] for name in FIELDS) + b"\0"
                bound = {
                    "engine_version": "v1.0.7", "source_commit": "a" * 40,
                    "engine_sha256": "b" * 64,
                    "status": "S10_ORIGINAL_BOUND_ENGINE_VERSION_READ_ONLY",
                    "authorization": "NONE",
                    "physical_transition_allowed": False,
                    "build_provenance_verified": False,
                }
                calls = []

                def original(operation, payload, digest=None, *,
                             sealed=False, engine_version=None):
                    calls.append((operation, payload, digest,
                                  sealed, engine_version))
                    # The outer native-entry check must see synthetic
                    # FreeBSD uid=0. This disposable P2e tree is actually
                    # owned by the CI user: restore THAT real owner while
                    # the genuine Auto promoter reattests its file inodes.
                    with patch.object(gate.os, "geteuid",
                                      return_value=kw["owner_uid"]):
                        return qualify_source_to_managed(**dict(
                            kw, sealed=sealed, engine_version=engine_version))

                args = (fixture.work.name, wire,
                        kw["candidate_sha256"] if mode == "auto" else None)
                original_bytes = ((fixture.release / "dvtws.args").read_bytes(),
                                  (fixture.work / "bundle-seal.json").read_bytes())
                with patch.object(gate.sys, "platform", "freebsd15"), \
                     patch.object(gate.os, "geteuid", return_value=0), \
                     patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                     patch.object(gate, "_s10_native_bound_engine_readback",
                                  side_effect=[bound, bound]), \
                     patch.object(gate, "native_original_fd9",
                                  side_effect=original):
                    observed = gate.native_original_bound_effective_fd9(*args)
                self.assertEqual(observed, expected)
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0],
                                 (args[0], wire, args[2], True, "v1.0.7"))
                self.assertEqual(observed.effective.argv_sha256,
                                 observed.native.original_args_sha256)
                self.assertEqual(observed.effective.authorization, "NONE")
                self.assertFalse(observed.effective.physical_transition_allowed)
                self.assertEqual(
                    original_bytes,
                    ((fixture.release / "dvtws.args").read_bytes(),
                     (fixture.work / "bundle-seal.json").read_bytes()))

    def test_s10_native_engine_recheck_and_refusal_do_not_activate(self):
        from types import SimpleNamespace
        id = "a" * 32
        wire = MARKER + b"\0" + b"mock\0"
        identity = {
            "engine_version": "v1.0.7", "source_commit": "a" * 40,
            "engine_sha256": "b" * 64,
            "status": "S10_ORIGINAL_BOUND_ENGINE_VERSION_READ_ONLY",
            "authorization": "NONE", "physical_transition_allowed": False,
            "build_provenance_verified": False,
        }
        model = SimpleNamespace(
            generation=id, status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            authorization="NONE", physical_transition_allowed=False,
            native=SimpleNamespace(original_args_sha256="c" * 64),
            effective=SimpleNamespace(argv_sha256="c" * 64),
            original_args_sha256="c" * 64,
            original_seal_sha256="d" * 64)
        with patch.object(gate.sys, "platform", "linux"), \
             patch.object(gate, "_s10_native_bound_engine_readback") as rd:
            with self.assertRaisesRegex(OriginalSourceGateRefused,
                                        "NATIVE_ORIGINAL_FD9_REQUIRED"):
                gate.native_original_bound_effective_fd9(id, wire)
            rd.assert_not_called()
        with patch.object(gate.sys, "platform", "freebsd15"), \
             patch.object(gate.os, "geteuid", return_value=0), \
             patch("voice_ipfw_adapter.require_lifecycle_lock",
                   side_effect=RuntimeError("no inherited FD9")), \
             patch.object(gate, "_s10_native_bound_engine_readback") as rd:
            with self.assertRaises(RuntimeError):
                gate.native_original_bound_effective_fd9(id, wire)
            rd.assert_not_called()
        for altered in (
                {"authorization": "START"},
                {"physical_transition_allowed": True},
                {"build_provenance_verified": True},
                {"status": "legacy-display-only"},
                {"engine_version": "forged=bad"},
                {"engine_sha256": "not-a-digest"},
                {"foreign": "unowned"},
        ):
            with self.subTest(altered=altered), \
                 patch.object(gate.sys, "platform", "freebsd15"), \
                 patch.object(gate.os, "geteuid", return_value=0), \
                 patch("voice_ipfw_adapter.require_lifecycle_lock"), \
                 patch.object(gate, "_s10_native_bound_engine_readback",
                              return_value={**identity, **altered}), \
                 patch.object(gate, "native_original_fd9") as original:
                with self.assertRaisesRegex(OriginalSourceGateRefused,
                                            "S10_BOUND_ENGINE_UNQUALIFIED"):
                    gate.native_original_bound_effective_fd9(id, wire)
                original.assert_not_called()
        # An apparently valid original bundle is NOT a backdoor to an
        # activating receipt; fake/wrong typed source is always rejected.
        with patch.object(gate.sys, "platform", "freebsd15"), \
             patch.object(gate.os, "geteuid", return_value=0), \
             patch("voice_ipfw_adapter.require_lifecycle_lock"), \
             patch.object(gate, "_s10_native_bound_engine_readback",
                          return_value=identity), \
             patch.object(gate, "native_original_fd9", return_value=model):
            with self.assertRaisesRegex(OriginalSourceGateRefused,
                                        "S10_EFFECTIVE_SOURCE_UNQUALIFIED"):
                gate.native_original_bound_effective_fd9(id, wire)
        # Even an authentic typed source cannot pass if the original
        # setup-bound ELF changes during the independent source recheck.
        fixture, kw = self.original(mode="list", voice=True)
        self.original_plan(fixture)
        create_seal(fixture.work, owner=os.geteuid())
        qualified = qualify_source_to_managed(
            **dict(kw, sealed=True, engine_version="v1.0.7"))
        changed = {**identity, "engine_sha256": "f" * 64}
        with patch.object(gate.sys, "platform", "freebsd15"), \
             patch.object(gate.os, "geteuid", return_value=0), \
             patch("voice_ipfw_adapter.require_lifecycle_lock"), \
             patch.object(gate, "_s10_native_bound_engine_readback",
                          side_effect=[identity, changed]), \
             patch.object(gate, "native_original_fd9",
                          return_value=qualified):
            with self.assertRaisesRegex(OriginalSourceGateRefused,
                                        "S10_BOUND_ENGINE_CHANGED"):
                gate.native_original_bound_effective_fd9(fixture.work.name, wire)

    def test_s10_cli_only_accepts_explicit_sealed_original_protocol(self):
        import contextlib
        import io
        from types import SimpleNamespace
        id = "a" * 32
        digest = "d" * 64
        stdout = io.StringIO()
        receipt = SimpleNamespace(
            effective=SimpleNamespace(structural_sha256="e" * 64))
        for argv, expected_digest in (
                ([id, "--sealed", "--s10-effective"], None),
                ([id, digest, "--sealed", "--s10-effective"], digest)):
            with self.subTest(argv=argv), \
                 patch.object(gate.sys, "stdin",
                              SimpleNamespace(buffer=io.BytesIO(b"input"))), \
                 patch.object(gate, "native_original_bound_effective_fd9",
                              return_value=receipt) as native, \
                 contextlib.redirect_stdout(stdout):
                self.assertEqual(gate.main(argv), 0)
                native.assert_called_once_with(id, b"input", expected_digest)
        self.assertEqual(stdout.getvalue(),
                         ("S10_ORIGINAL_EFFECTIVE_INPUT_READ_ONLY=" +
                          "e" * 64 + "\n") * 2)
        for invalid in (
                [id, "--s10-effective"],
                [id, digest, "--s10-effective"],
                [id, "--sealed", "--s10-effective", "foreign"],
                [id, "--s10-effective", "--sealed"],
                [id, digest, "--s10-effective", "--sealed"],
                [id, "--sealed", digest, "--s10-effective"],
        ):
            with self.subTest(invalid=invalid), \
                 patch.object(gate, "native_original_bound_effective_fd9") as native:
                self.assertEqual(gate.main(invalid), 64)
                native.assert_not_called()



    def test_one_original_prepared_source_binding_all_list_auto(self):
        """Same original P2e tree, root writer and WAL; no activator."""
        import xml.etree.ElementTree as ET
        from neutral_schema3_saved_wan_preimage import SavedWanPreimageRefused
        for mode in ("all", "list", "auto"):
            with self.subTest(mode=mode):
                fixture, kw = self.original(mode=mode, voice=True)
                # This existing portable P2e fixture omits general.enabled
                # from XML, although its original rendered shell uses "1".
                # Supply the corresponding model scalar before sealing.
                xml = fixture.work / "candidate.xml"
                tree = ET.parse(xml)
                ET.SubElement(tree.find("./OPNsense/Zapret/general"),
                              "enabled").text = "1"
                strategy = ET.SubElement(tree.find("./OPNsense/Zapret"), "strategy")
                ET.SubElement(strategy, "trafficargs").text = STRATEGY
                tree.write(xml, encoding="utf-8")
                self.original_plan(fixture)
                digest = "d" * 64
                if mode == "auto":
                    origin.promote_learning_release(fixture.work, digest)
                create_seal(fixture.work, owner=os.geteuid())
                source = qualify_source_to_managed(
                    **dict(kw, sealed=True, engine_version="v1.0.7"))
                self.assertIs(source.requested_enabled, True)
                store = SharedApplyOperation(fixture.work.parent / "journal",
                                             owner=os.geteuid())
                detail = {"id": fixture.work.name, "page": "strategies",
                          "base": "a" * 64, "candidate": digest, "changed_fields": []}
                before = store.advance("prepared", detail)
                config = {"result": "prepared", "base": detail["base"],
                          "snapshot": digest, "candidate": digest,
                          "enabled": "1", "changes": 0, "fields": []}
                root = fixture.work / "manifest.json"
                args = dict(store=store, parent=fixture.work.parent,
                            before=before, source=source,
                            read_config=lambda: config, config_receipt=config)
                with patch("voice_ipfw_adapter.require_lifecycle_lock"):
                    with self.assertRaises(SavedWanPreimageRefused):
                        gate._bind_original_prepared_source(
                            **dict(args, config_receipt={**config, "enabled": "0"}))
                    self.assertFalse(root.exists())
                    with self.assertRaises(SavedWanPreimageRefused):
                        gate._bind_original_prepared_source(
                            **dict(args, read_config=lambda: {**config, "base": "b" * 64}))
                    self.assertEqual(store.read(), before)
                    self.assertFalse(root.exists())
                    receipt = gate._bind_original_prepared_source(**args)
                    bound = store.read()
                    self.assertEqual(bound["phase"], "prepared")
                    self.assertEqual(bound["manifest"]["schema"],
                                     2 if mode == "auto" else 1)
                    self.assertEqual(bound["manifest"]["root_sha256"],
                                     hashlib.sha256(root.read_bytes()).hexdigest())
                    self.assertEqual(bound["manifest"]["root_sha256"],
                                     receipt.root_sha256)
                    pinned = dict(detail=detail, binding=bound["manifest"],
                                  parent=fixture.work.parent, sources=BACKEND,
                                  owner_uid=os.geteuid(), engine_version="v1.0.7")
                    old = gate._read_pinned_effective(**pinned)
                    self.assertEqual(old, (source.effective, True))
                    self.assertEqual(gate.plan(old[0], source.effective).kind,
                                     "NO_CHANGE")
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate._read_pinned_effective(**dict(
                            pinned, engine_version="v99.0.1"))
                    # traffic.input is outside the original seal; the
                    # old semantic read must still reject source drift.
                    traffic = fixture.work / "traffic.input"
                    original_traffic = traffic.read_bytes()
                    try:
                        traffic.write_bytes(b"--filter-tcp=1234\n")
                        with self.assertRaisesRegex(OriginalSourceGateRefused,
                                                    "PINNED_STRATEGY_MISMATCH"):
                            gate._read_pinned_effective(**pinned)
                    finally:
                        traffic.write_bytes(original_traffic)
                    self.assertEqual(gate._read_pinned_effective(**pinned), old)
                    # Original producer inputs are needed at creation,
                    # not a durable second configuration for the old root.
                    traffic.unlink()
                    self.assertEqual(gate._read_pinned_effective(**pinned), old)
                    self.assertEqual(receipt.authorization, "NONE")
                    self.assertFalse(receipt.physical_transition_allowed)
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate._bind_original_prepared_source(**args)
                    self.assertEqual(store.read(), bound)
                    with self.assertRaises(SharedOperationError):
                        store.advance("activating", detail)
                    self.assertEqual(store.read(), bound)
                    recovered = store.recover_prepared(
                        fixture.work.name, lambda: bool(verify_seal(
                            fixture.work, owner=os.geteuid())),
                        shared_work_parent=fixture.work.parent)
                    self.assertEqual(recovered["phase"], "restored")
                    self.assertEqual(recovered["manifest"], bound["manifest"])
                    self.assertTrue(root.is_file())

    def test_final_seal_ref_and_native_drift_refuse_without_action(self):
        fixture, kw = self.original(mode="auto", voice=True)
        self.assertEqual(qualify_source_to_managed(**kw).mode, "auto")
        self.original_plan(fixture)
        origin.promote_learning_release(fixture.work, kw["candidate_sha256"])
        create_seal(fixture.work, owner=os.geteuid())
        self.assertTrue(qualify_source_to_managed(**dict(kw, sealed=True)).original_seal_sha256)
        with self.assertRaises((ValueError, RuntimeError)):
            qualify_source_to_managed(
                **dict(kw, sealed=True, candidate_sha256="c" * 64))
        target = fixture.release / "auto-detect-generation.json"
        original = target.read_bytes()
        target.write_bytes(original + b" ")
        with self.assertRaises((ValueError, RuntimeError)):
            qualify_source_to_managed(**dict(kw, sealed=True))
        target.write_bytes(original)
        self.assertTrue(qualify_source_to_managed(**dict(kw, sealed=True)).original_seal_sha256)

    def test_sealed_root_collision_and_unsealed_refuse(self):
        fixture, kw = self.original(mode="list")
        with self.assertRaises((ValueError, RuntimeError, OSError)):
            qualify_source_to_managed(**dict(kw, sealed=True))
        self.original_plan(fixture)
        create_seal(fixture.work, owner=os.geteuid())
        self.assertTrue(qualify_source_to_managed(**dict(kw, sealed=True)).original_seal_sha256)
        extra = fixture.work / "manifest.json"
        extra.write_text("{}")
        with self.assertRaises((ValueError, RuntimeError)):
            qualify_source_to_managed(**dict(kw, sealed=True))
        extra.unlink()
        (fixture.release / "dvtws.original.args").write_bytes(b"forged")
        with self.assertRaises((ValueError, RuntimeError)):
            qualify_source_to_managed(**dict(kw, sealed=True))

    def test_original_registry_and_source_map_are_not_reconstructed(self):
        fixture, kw = self.original(mode="auto")
        path = fixture.work / "storage-catalog.tsv"
        saved = path.read_bytes()
        path.write_bytes(saved + b"ipset.foreign\tmanaged\tforeign.txt\n")
        with self.assertRaises(OriginalSourceGateRefused):
            qualify_source_to_managed(**kw)
        # A failed read-only witness never changes the original native argv.
        self.assertIn(b"--port=19899", (fixture.release / "dvtws.args").read_bytes())


    def test_s10_ordinary_reload_fences_unproven_multi_list_changes(self):
        from neutral_effective_diff import EffectiveSnapshot, plan
        links = (("hostlist-youtube.txt", "1" * 64),
                 ("hostlist-user.txt", "2" * 64))
        draft = (("hostlist-exclude.txt", "3" * 64),)
        old = EffectiveSnapshot("4" * 64, "5" * 64, links, draft, 0)
        single = replace(old, linked=((links[0][0], "6" * 64), links[1]))
        multi = replace(single, linked=(single.linked[0], (links[1][0], "7" * 64)))
        mixed = replace(single, unlinked=((draft[0][0], "8" * 64),))
        inactive = replace(old, unlinked=mixed.unlinked)
        self.assertEqual(plan(old, multi).kind, "RELOAD_SAFE_CANDIDATE")
        for after, expected in ((old, "NO_CHANGE"), (single, "RELOAD_SAFE_CANDIDATE"),
                                (multi, "RESTART_REQUIRED"), (mixed, "RESTART_REQUIRED"),
                                (inactive, "SAVE_ONLY"),
                                (replace(single, structural_sha256="9" * 64), "RESTART_REQUIRED")):
            with self.subTest(expected=expected):
                decision = gate._ordinary_effective_decision((old, True), (after, True))
                self.assertEqual(decision.kind, expected)
                self.assertEqual(decision.changed_active, plan(old, after).changed_active)
                self.assertEqual(decision.changed_inactive, plan(old, after).changed_inactive)
                self.assertFalse(decision.physical_transition_allowed)
                self.assertEqual(gate._running_lifecycle_proposal(False, decision), "STOP")
        self.assertEqual(gate._ordinary_effective_decision(None, (single, True)).kind,
                         "RESTART_REQUIRED")

    def test_running_trace_only_complete_fixed_codes(self):
        raw = (b"S13_RUNNING_TRACE=SH14\n"
               b"S13_RUNNING_TRACE=PLL1234\n"
               b"S13_RUNNING_TRACE=private.example\n"
               b"S13_RUNNING_TRACE=SH02 extra\n"
               b"S13_RUNNING_TRACE=SH20")
        self.assertEqual(gate._running_trace_codes(raw), ["SH14", "PLL1234"])
        self.assertEqual(gate._running_trace_codes(b"x" * 8193), [])
        self.assertEqual(gate._running_trace_codes(b"S13_RUNNING_TRACE=PH01"), [])
        self.assertEqual(gate._running_trace_codes(b"S13_RUNNING_TRACE=SH99\n"), [])

    def test_s13_native_managed_seed_uses_real_strategies_payload_and_one_file(self):
        # The installed fixture must use the original page whitelist and
        # actual generated bytes, not a synthetic EffectiveSnapshot alone.
        import subprocess
        from shared_apply_seal import _release_hash
        path = ROOT / "scripts/stage2-opnsense-schema3-native-lifecycle.py"
        spec = importlib.util.spec_from_file_location("s13_native_fixture", path)
        canary = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(canary)
        fields = canary.managed_list_seed()
        whitelist = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/StrategySettingsPayload.php"
        php = ('require $argv[1]; $f=json_decode($argv[2],true,512,JSON_THROW_ON_ERROR);'
               'try { echo json_encode(\\OPNsense\\Zapret\\Api\\StrategySettingsPayload::overlay([], $f),'
               'JSON_THROW_ON_ERROR); } catch (\\InvalidArgumentException $e) { exit(42); }')
        def check_payload(payload):
            return subprocess.run(["php","-r",php,str(whitelist),json.dumps(payload)],
                                  capture_output=True,text=True,timeout=10)
        accepted = check_payload(fields)
        self.assertEqual(accepted.returncode,0,accepted.stderr)
        self.assertEqual(json.loads(accepted.stdout),fields)
        # Reproduce the old forbidden seed and retain the correct refusal.
        rejected = check_payload({"strategy":{"trafficargs":"--filter-tcp=443"},
                                  "hostlist":{"customips":"198.51.100.0/24",
                                              "discordips":"192.0.2.0/24"}})
        self.assertEqual(rejected.returncode,42)
        values = dict(fields["hostlist"])
        values["excludedomains"] = "blocked.example"
        values["excludeipset"] = "192.0.2.0/25"
        fixtures = []
        import xml.etree.ElementTree as ET
        from jinja2 import Environment, FileSystemLoader
        from shared_apply_render import observe_rendered_images, TARGETS
        from reload_check_config import _observe_model_pair, _observe_known_candidate, _parse_model
        from reload_check_runtime import RunningObservation
        import reload_check_readonly as cli
        from component_inventory import classify

        class NativeConfigFacade:
            def __init__(self, path): self.path = Path(path)
            def get(self):
                return {"OPNsense": {"Zapret": _parse_model(self.path.read_bytes())}}
        class Helpers:
            def __init__(self, data): self.data = data
            def exists(self, tag):
                node = self.data
                for part in tag.split('.'):
                    if part not in node: return False
                    node = node[part]
                return True
        class NativeTemplateFacade:
            def __init__(self):
                self._j2_env = Environment(loader=FileSystemLoader(str(
                    ROOT/'src/opnsense/service/templates')), trim_blocks=True,
                    extensions=['jinja2.ext.do', 'jinja2.ext.loopcontrols'])
            def list_module(self, name):
                assert name == 'OPNsense/Zapret'
                return {'+TARGETS': TARGETS}
            def set_config(self, value): self._config = value
            def generate(self, *args): raise AssertionError('writer forbidden')
        upstream = os.environ.get("S14_OPNSENSE_CORE")
        if upstream is not None:
            # In focused CI require exact stock OPNsense modules, not a
            # facade. Pin bytes before importing, keep outputs in scratch.
            module_root = Path(upstream).resolve()
            pins = {
                "__init__.py": "1e0e40618806d2711352fb16e0ac7ce975dda51a",
                "config.py": "7832cf94fae23ad1fb411f9a1e59b49909b0b52c",
                "template.py": "54adc420bb418a3779d2fc0afff678d15c223f67",
                "addons/__init__.py": "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
                "addons/template_helpers.py": "8edfab39774350c8c552bed1d7f1bd3fcb895a1e",
            }
            for name, digest in pins.items():
                raw = (module_root / 'modules' / name).read_bytes()
                self.assertEqual(hashlib.sha1(("blob " + str(len(raw)) + "\0").encode() + raw).hexdigest(), digest)
            self.assertNotIn('modules', sys.modules)
            sys.path.insert(0, str(module_root))
            self.addCleanup(sys.path.remove, str(module_root))
            from modules import config, template
            from modules.addons import template_helpers
            for mod, name in ((config, 'config.py'), (template, 'template.py'),
                              (template_helpers, 'addons/template_helpers.py')):
                self.assertEqual(Path(mod.__file__).resolve(), module_root / 'modules' / name)
            from shared_apply_render import canonical_rendered_images
            def native_template(**kwargs):
                return template.Template(template_dir=str(ROOT / 'src/opnsense/service/templates') + '/', **kwargs)
            def render(path, raw, uid):
                observed = observe_rendered_images(path, raw, uid, template_factory=native_template,
                        config_factory=config.Config, helpers_factory=template_helpers.Helpers)
                original = canonical_rendered_images(raw, template_factory=native_template,
                                                     config_factory=config.Config)
                self.assertEqual(observed, original)
                return observed
        else:
            def render(path, raw, uid):
                return observe_rendered_images(path, raw, uid, template_factory=NativeTemplateFacade,
                        config_factory=NativeConfigFacade, helpers_factory=Helpers)
        def build(values, strategy=None, *, voice_on=False):
            strategy = strategy or fields["strategy"]["trafficargs"]
            registered = {name: values.get(name+"ips", "91.108.13.10" if name == "telegram" else "")
                          for name in ("telegram", "discord", "x", "sip", "custom")}
            fixture = self.p2e.OriginalSharedGeneration("runTest")
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            if fixtures:
                fixture.static = fixtures[0].static
            fixtures.append(fixture)
            fixture.build(strategy, mode="list",rule_max="19099", voice_on=voice_on,
                          youtube_domains=values["youtubedomains"],user_domains=values["userdomains"],
                          exclude_domains=values["excludedomains"],
                          exclude_ipset=values["excludeipset"], registered_ips=registered)
            from neutral_resource_compiler import compile_known_hostlists
            known, manual_empty, effective_empty, owned_supplied = compile_known_hostlists(
                values["youtubedomains"].encode("utf-8"), values["userdomains"].encode("utf-8"), None)
            self.assertEqual((manual_empty, effective_empty, owned_supplied), ((), (), False))
            self.assertEqual(known, {name: (fixture.release / "managed" / ("hostlist-"+name+".txt")).read_bytes()
                                     for name in ("youtube", "user")})
            # Fill the original fixture's incomplete XML with the exact
            # scalars passed to its real shell builder. Render installed
            # template source via Jinja with only the native modules facaded.
            xml = fixture.work / 'candidate.xml'
            tree = ET.parse(xml)
            model = tree.find('./OPNsense/Zapret')
            ET.SubElement(model.find('general'), 'enabled').text = '1'
            strategy_node = ET.SubElement(model, 'strategy')
            ET.SubElement(strategy_node, 'trafficargs').text = strategy
            ET.SubElement(strategy_node, 'extraargs').text = ''
            for name in ('youtube', 'user'):
                ET.SubElement(model.find('hostlist'), name+'domains').text = values[name+'domains']
            for name in ('discord', 'x', 'sip', 'custom'):
                item = ET.SubElement(model.find('voice'), name)
                ET.SubElement(item, 'enabled').text = '0'
                ET.SubElement(item, 'args').text = ''
            ET.SubElement(model.find('hostlist'), 'excludeipset').text = values['excludeipset']
            ET.SubElement(model.find('hostlist'), 'excludedomains').text = values['excludedomains']
            tree.write(xml, encoding='utf-8')
            self.original_plan(fixture)
            create_seal(fixture.work, owner=os.geteuid())
            inputs = original_input(strategy, mode='list',
                                    exclude=values['excludedomains'], exclude_ipset=values['excludeipset'])
            inputs.update({name: value.encode() for name, value in registered.items()})
            inputs.update(youtube=values['youtubedomains'].encode(), user=values['userdomains'].encode())
            proof = qualify_source_to_managed(work=fixture.work, sources=BACKEND, inputs=inputs,
                    owned_known=None, owner_uid=os.geteuid(), sealed=True, engine_version='v1.0.7')
            return fixture.release, proof.effective
        old, old_effective = build(values)
        baseline, baseline_effective = old, old_effective
        def check_candidate(previous, effective, current, expected, rc):
            old_xml, new_xml = (p.parent/'candidate.xml' for p in (previous, current))
            def image():
                return [(p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_ctime_ns)
                        for p in (old_xml, new_xml)]
            before = image()
            model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
            candidate = _observe_known_candidate(new_xml, old_xml, uid, model, effective,
                        BACKEND, sealed_uid=uid, render=render, owned_reader=lambda: None)
            self.assertEqual(candidate, expected)
            observation = RunningObservation(previous.parent.name, model, {}, effective, 'tree',
                        None, (), {}, None, 'lo0', None, False, None, candidate=candidate)
            facts = classify({'plugin':'installed', 'engine':'valid', 'config':'initialized',
                              'manifest':'valid', 'runtime':'RUNNING'})
            with patch.object(cli, 'collect', return_value=facts), \
                    patch('reload_check_runtime.observe_native_running_pair', return_value=(observation, observation)), \
                    patch('builtins.print') as emit:
                actual = cli.main(['reload_check_readonly.py', '--json'])
            result = json.loads(emit.call_args.args[0])
            self.assertEqual((actual, result['decision']), rc)
            self.assertFalse(result['physical_transition_allowed'])
            self.assertEqual(result['authorization'], 'NONE')
            self.assertEqual(result['lifecycle_result']['exit_status'], actual)
            self.assertEqual(image(), before)
            with self.assertRaises(ValueError):
                _observe_known_candidate(new_xml, old_xml, uid, model, effective, BACKEND,
                    sealed_uid=uid, render=render, owned_reader=lambda: {'youtube': b'foreign.example\n', 'user': b''})
            return candidate
        uid = os.geteuid()
        for name,field,before,after,choice in canary.MANAGED_LIST_CASES:
            with self.subTest(choice=choice):
                args = (old/"dvtws.args").read_text()
                self.assertEqual("--hostlist=/usr/local/etc/zapret2/runtime-v2/managed/"+name in args,
                                 choice=="RELOAD")
                self.assertEqual((old/"managed"/name).read_text().splitlines(),[before])
                values[field] = after
                changed, changed_effective = build(values)
                check_candidate(old, old_effective, changed, changed_effective,
                                (0, 'RELOAD_SAFE') if choice == 'RELOAD' else (2, 'REFUSE'))
                former,wanted = ((p/"managed"/name).read_bytes() for p in (old,changed))
                self.assertEqual(wanted.decode().splitlines(),[after])
                self.assertNotEqual(former,wanted)
                self.assertEqual(_release_hash(old,uid,replacement=("managed/"+name,
                    hashlib.sha256(former).hexdigest(),hashlib.sha256(wanted).hexdigest())),
                    _release_hash(changed,uid))
                old, old_effective = changed, changed_effective
        check_candidate(baseline, baseline_effective, old, old_effective, (2, 'RESTART_REQUIRED'))
        old_xml, new_xml = (p.parent/'candidate.xml' for p in (baseline, old))
        before = new_xml.read_bytes()
        for bad in (before.replace(b'<mode>list</mode>', b'<mode>all</mode>'),
                    before.replace(b'<divertport>19899</divertport>', b'<divertport>19898</divertport>'),
                    before.replace(values['youtubedomains'].encode(), b''),
                    before.replace(values['youtubedomains'].encode(), b'not a domain!')):
            self.assertNotEqual(bad, before)
            try:
                new_xml.write_bytes(bad)
                model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
                with self.assertRaises(ValueError):
                    _observe_known_candidate(new_xml, old_xml, uid, model, baseline_effective,
                        BACKEND, sealed_uid=uid, render=render, owned_reader=lambda: None)
            finally:
                new_xml.write_bytes(before)
        # Changing a nonempty global exclusion changes only its existing
        # managed resource, not profile selection or native arguments.
        values['excludedomains'] = 'another-blocked.example'
        changed, changed_effective = build(values)
        self.assertIn('hostlist-exclude.txt', dict(old_effective.linked))
        self.assertEqual(old_effective.structural_sha256, changed_effective.structural_sha256)
        self.assertEqual(old_effective.argv_sha256, changed_effective.argv_sha256)
        name = 'managed/hostlist-exclude.txt'
        former, wanted = ((p / name).read_bytes() for p in (old, changed))
        self.assertNotEqual(former, wanted)
        self.assertEqual(_release_hash(old, uid, replacement=(name,
            hashlib.sha256(former).hexdigest(), hashlib.sha256(wanted).hexdigest())),
            _release_hash(changed, uid))
        check_candidate(old, old_effective, changed, changed_effective, (0, 'RELOAD_SAFE'))
        old_xml, new_xml = (p.parent/'candidate.xml' for p in (old, changed))
        before = new_xml.read_bytes()
        for invalid in (b'', b'not a domain!'):
            try:
                new_xml.write_bytes(before.replace(values['excludedomains'].encode(), invalid))
                model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
                with self.assertRaises(ValueError):
                    _observe_known_candidate(new_xml, old_xml, uid, model, old_effective,
                        BACKEND, sealed_uid=uid, render=render, owned_reader=lambda: None)
            finally:
                new_xml.write_bytes(before)
        def tampered_render(path, raw, owner):
            images = render(path, raw, owner)
            if path == new_xml:
                images['hostlist-exclude.txt'] += b'foreign.example\n'
            return images
        model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
        with self.assertRaisesRegex(ValueError, 'RELOAD_KNOWN_EXCLUDE_TEMPLATE_UNVERIFIED'):
            _observe_known_candidate(new_xml, old_xml, uid, model, old_effective,
                BACKEND, sealed_uid=uid, render=tampered_render, owned_reader=lambda: None)
        # Active global Exclude IPSet changes the original batch manifest
        # and Voice plan as well as the managed file. Never claim Reload.
        old, old_effective = changed, changed_effective
        values['excludeipset'] = '192.0.2.128/25'
        changed, changed_effective = build(values)
        self.assertIn('ipset-exclude.txt', dict(old_effective.linked))
        self.assertEqual(old_effective.structural_sha256, changed_effective.structural_sha256)
        self.assertEqual(old_effective.argv_sha256, changed_effective.argv_sha256)
        images = [{p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in root.rglob("*") if p.is_file()} for root in (old, changed)]
        self.assertEqual(set(images[0]), set(images[1]))
        self.assertEqual({name for name in images[0] if images[0][name] != images[1][name]},
                         {"managed/ipset-exclude.txt", "ipset-manifest.json", "voice-plan.json"})
        check_candidate(old, old_effective, changed, changed_effective, (2, 'RESTART_REQUIRED'))
        old_xml, new_xml = (p.parent/'candidate.xml' for p in (old, changed))
        before = new_xml.read_bytes()
        for invalid in (b'', b'192.0.2.1/25', b'0.0.0.0/0'):
            try:
                new_xml.write_bytes(before.replace(values['excludeipset'].encode(), invalid))
                model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
                with self.assertRaises(ValueError):
                    _observe_known_candidate(new_xml, old_xml, uid, model, old_effective,
                        BACKEND, sealed_uid=uid, render=render, owned_reader=lambda: None)
            finally:
                new_xml.write_bytes(before)
        # Registered IPSet content: existing active references and unchanged
        # presence. One active logical change and a batch of inactive edits.
        from ipset_policy import LISTS
        registered = LISTS[:-1]
        for i, name in enumerate(registered, 1):
            values[name+'ips'] = f'198.51.100.{i}'
        registered_strategy = "--filter-tcp=443\n<IPSET:telegram>\n--lua-desync=fake"
        old, old_effective = build(values, registered_strategy)
        values['telegramips'] = '198.51.100.11'
        changed, changed_effective = build(values, registered_strategy)
        self.assertIn('ipset-telegram.txt', dict(old_effective.linked))
        self.assertEqual(old_effective.structural_sha256, changed_effective.structural_sha256)
        check_candidate(old, old_effective, changed, changed_effective, (2, 'RESTART_REQUIRED'))
        old, old_effective = changed, changed_effective
        for i, name in enumerate(registered[1:], 12):
            values[name+'ips'] = f'198.51.100.{i}'
        changed, changed_effective = build(values, registered_strategy)
        check_candidate(old, old_effective, changed, changed_effective, (2, 'REFUSE'))
        old_xml, new_xml = (p.parent/'candidate.xml' for p in (old, changed))
        before = new_xml.read_bytes()
        for invalid in (b'', b'198.51.100.1/24', b'0.0.0.0/0'):
            try:
                new_xml.write_bytes(before.replace(values['customips'].encode(), invalid))
                model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
                with self.assertRaises(ValueError):
                    _observe_known_candidate(new_xml, old_xml, uid, model, old_effective,
                        BACKEND, sealed_uid=uid, render=render, owned_reader=lambda: None)
            finally:
                new_xml.write_bytes(before)
        # Combined Voice + Strategies: the original common release must
        # be identical except for the one attached HOSTLIST, including the
        # Voice capture/plan and exact final argv. This is not a Voice edit.
        values['telegramips'] = '91.108.13.10'
        old, old_effective = build(values, voice_on=True)
        values['youtubedomains'] = 'voice-hostlist.example'
        changed, changed_effective = build(values, voice_on=True)
        capture = json.loads((old / 'voice-plan.json').read_bytes())['capture']
        self.assertTrue(capture['voice'])
        self.assertIn('hostlist-youtube.txt', dict(old_effective.linked))
        self.assertEqual(old_effective.structural_sha256, changed_effective.structural_sha256)
        self.assertEqual(old_effective.argv_sha256, changed_effective.argv_sha256)
        name = 'managed/hostlist-youtube.txt'
        former, wanted = ((p / name).read_bytes() for p in (old, changed))
        self.assertNotEqual(former, wanted)
        self.assertEqual(_release_hash(old, uid, replacement=(name,
            hashlib.sha256(former).hexdigest(), hashlib.sha256(wanted).hexdigest())),
            _release_hash(changed, uid))
        check_candidate(old, old_effective, changed, changed_effective, (0, 'RELOAD_SAFE'))
        old_xml, new_xml = (p.parent/'candidate.xml' for p in (old, changed))
        before = new_xml.read_bytes()
        for original, altered in ((b'91.108.13.10', b'91.108.13.11'),
                                  (b'--filter-udp=3478', b'--filter-udp=3479')):
            self.assertIn(original, before)
            try:
                new_xml.write_bytes(before.replace(original, altered))
                model = _observe_model_pair(new_xml, old_xml, uid, sealed_uid=uid)
                with self.assertRaises(ValueError):
                    _observe_known_candidate(new_xml, old_xml, uid, model, old_effective,
                        BACKEND, sealed_uid=uid, render=render, owned_reader=lambda: None)
            finally:
                new_xml.write_bytes(before)
        print('S14_COMBINED_VOICE_HOSTLIST_ORIGINAL_PARITY=PASS', flush=True)
        print('S14_REGISTERED_IPSET_ORIGINAL_PARITY=PASS', flush=True)
        print('S14_EXCLUDE_IPSET_ORIGINAL_PARITY=PASS', flush=True)
        print('S14_EXCLUDE_HOSTLIST_ORIGINAL_PARITY=PASS', flush=True)
        if upstream is not None:
            print("S14_STOCK_OPNSENSE_TEMPLATE_PARITY=PASS", flush=True)

    def test_rl4_multi_inactive_real_release_projection(self):
        """Real Strategies fields + original generator, no synthetic list names."""
        import subprocess
        from shared_apply_seal import _release_hash
        strategy = "--filter-tcp=443\n<IPSET:telegram>\n--lua-desync=fake"
        payload = {"hostlist": {"userdomains": "new.example", "youtubedomains": "example.org"}}
        whitelist = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/StrategySettingsPayload.php"
        php = ('require $argv[1]; echo json_encode(\\OPNsense\\Zapret\\Api\\StrategySettingsPayload::overlay([], '
               'json_decode($argv[2],true,512,JSON_THROW_ON_ERROR)),JSON_THROW_ON_ERROR);')
        reply = subprocess.run(["php", "-r", php, str(whitelist), json.dumps(payload)],
                               capture_output=True, text=True, timeout=10)
        self.assertEqual(reply.returncode, 0, reply.stderr)
        self.assertEqual(json.loads(reply.stdout), payload)
        fixtures = []
        for user, youtube in (("old.example", "example.com"), ("new.example", "example.org")):
            fixture = self.p2e.OriginalSharedGeneration("runTest")
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            if fixtures:
                fixture.static = fixtures[0].static
            fixtures.append(fixture)
            fixture.build(strategy, mode="list", rule_max="19099", user_domains=user, youtube_domains=youtube)
        old, new = (fixture.release for fixture in fixtures)
        names = ("hostlist-user.txt", "hostlist-youtube.txt")
        args = (old / "dvtws.args").read_bytes()
        self.assertEqual(args, (new / "dvtws.args").read_bytes())
        self.assertIn(b"--ipset=/usr/local/etc/zapret2/runtime-v2/managed/ipset-telegram.txt", args)
        replacements = []
        for name in names:
            self.assertNotIn(name.encode(), args)
            relative = "managed/" + name
            before, after = ((release / relative).read_bytes() for release in (old, new))
            self.assertNotEqual(before, after)
            replacements.append((relative, hashlib.sha256(before).hexdigest(), hashlib.sha256(after).hexdigest()))
        self.assertEqual(_release_hash(old, os.geteuid(), replacements=tuple(replacements)), _release_hash(new, os.geteuid()))

    def test_s14_active_ipset_requires_original_restart_before_wal(self):
        from neutral_effective_diff import EffectiveSnapshot, plan
        from shared_apply_seal import _release_hash
        from ipset_policy import LISTS
        fixtures, effective = [], []
        for value in ("192.0.2.0/25", "192.0.2.128/25"):
            fixture = self.p2e.OriginalSharedGeneration("runTest")
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            if fixtures:
                fixture.static = fixtures[0].static
            fixtures.append(fixture)
            fixture.build(STRATEGY, mode="list", rule_max="19099", exclude_ipset=value)
            self.original_plan(fixture)
            create_seal(fixture.work, owner=os.geteuid())
            proof = qualify_source_to_managed(work=fixture.work, sources=BACKEND,
                inputs=original_input(STRATEGY, mode="list", exclude="", exclude_ipset=value),
                owned_known=None, owner_uid=os.geteuid(), sealed=True, engine_version="v1.0.7")
            effective.append(proof.effective)
        old, new = effective
        releases = [fixture.release for fixture in fixtures]
        images = [{p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in root.rglob("*") if p.is_file()} for root in releases]
        self.assertEqual(set(images[0]), set(images[1]))
        self.assertEqual({name for name in images[0] if images[0][name] != images[1][name]},
                         {"managed/ipset-exclude.txt", "ipset-manifest.json", "voice-plan.json"})
        self.assertEqual(old.structural_sha256, new.structural_sha256)
        self.assertEqual(old.argv_sha256, new.argv_sha256)
        self.assertEqual(plan(old, new).kind, "RELOAD_SAFE_CANDIDATE")
        name = "managed/ipset-exclude.txt"
        old_hash, new_hash = (_release_hash(root, os.geteuid()) for root in releases)
        projected = _release_hash(releases[0], os.geteuid(),
            replacements=((name, images[0][name], images[1][name]),))
        self.assertNotEqual(projected, new_hash)
        decision = gate._ordinary_effective_decision((old, True), (new, True))
        self.assertEqual((decision.kind, decision.changed_active, decision.changed_inactive),
                         ("RESTART_REQUIRED", ("ipset-exclude.txt",), ()))
        self.assertEqual(gate._managed_names(decision, "RESTART"), ())
        self.assertEqual(gate._bound_list_apply_choice((old, True), (new, True),
            config_changed=True, old_hash=old_hash, new_hash=new_hash, projected_hash=None), "RESTART")
        for changed, final in ((False, new_hash), (True, old_hash)):
            with self.assertRaises(gate.BoundListChoiceRefused):
                gate._bound_list_apply_choice((old, True), (new, True), config_changed=changed,
                    old_hash=old_hash, new_hash=final, projected_hash=None)
        # Every registered IPSet participates in the original batch manifest.
        for registered in LISTS:
            with self.subTest(registered=registered):
                filename = "ipset-" + registered + ".txt"
                prior = EffectiveSnapshot("a"*64, "b"*64, ((filename, "c"*64),), (), 0)
                candidate = replace(prior, linked=((filename, "d"*64),))
                self.assertEqual(gate._ordinary_effective_decision((prior, True),
                    (candidate, True)).kind, "RESTART_REQUIRED")
                inactive = replace(prior, linked=(), unlinked=prior.linked)
                inactive_changed = replace(candidate, linked=(), unlinked=candidate.linked)
                self.assertEqual(gate._ordinary_effective_decision((inactive, True),
                    (inactive_changed, True)).kind, "SAVE_ONLY")

    def test_s13_public_list_choice_before_prepared(self):
        from neutral_effective_diff import EffectiveSnapshot
        links = (("hostlist-youtube.txt", "1" * 64), ("hostlist-user.txt", "2" * 64))
        draft = (("hostlist-exclude.txt", "3" * 64),)
        old = EffectiveSnapshot("4" * 64, "5" * 64, links, draft, 0)
        single = replace(old, linked=(links[0], (links[1][0], "6" * 64)))
        multi = replace(single, linked=((links[0][0], "7" * 64), single.linked[1]))
        mixed = replace(single, unlinked=((draft[0][0], "8" * 64),))
        inactive = replace(old, unlinked=mixed.unlinked)
        structural = replace(single, structural_sha256="9" * 64)
        external = replace(single, external_ref_count=1)
        def select(after, *, changed=True, before=old, enabled=True, old_enabled=True,
                   final="new", projected="new"):
            return gate._bound_list_apply_choice((before, old_enabled), (after, enabled),
                config_changed=changed, old_hash="old", new_hash=final, projected_hash=projected)
        self.assertEqual(select(old, changed=False, final="old", projected=None), "NO_CHANGE")
        self.assertEqual(select(single), "RELOAD")
        self.assertEqual(select(inactive), "SAVE_ONLY")
        self.assertEqual(select(multi), "RESTART")
        self.assertEqual(select(mixed), "RESTART")
        self.assertEqual(select(structural), "RESTART")
        # A Target Mode change with explicit selectors may preserve all
        # release bytes but not the independently attested structural
        # snapshot. Only an actual Config change permits this route.
        same_release_structural = replace(old, structural_sha256="9" * 64)
        self.assertEqual(select(same_release_structural, final="old", projected=None),
                         "RESTART")
        with self.assertRaises(gate.BoundListChoiceRefused):
            select(same_release_structural, changed=False, final="old", projected=None)
        with self.assertRaises(gate.BoundListChoiceRefused):
            select(replace(same_release_structural, external_ref_count=1),
                   final="old", projected=None)
        with self.assertRaises(gate.BoundListChoiceRefused):
            select(replace(same_release_structural, argv_sha256="0" * 64),
                   final="old", projected=None)
        self.assertEqual(select(single, enabled=False), "STOP")
        self.assertEqual(select(inactive, enabled=False), "STOP")
        self.assertEqual(select(old, enabled=False, final="old"), "STOP")
        two_drafts = replace(old, unlinked=draft + (("hostlist-extra.txt", "a" * 64),))
        two_changed = replace(two_drafts, unlinked=((draft[0][0], "b" * 64),
                                                   ("hostlist-extra.txt", "c" * 64)))
        self.assertEqual(select(two_changed, before=two_drafts), "SAVE_ONLY")
        for after, kwargs in ((old, {}), (old, {"changed": False}),
                              (single, {"changed": False}), (single, {"projected": None}),
                              (single, {"projected": "foreign"}), (single, {"final": "old"}),
                              (single, {"enabled": False, "changed": False}),
                              (single, {"old_enabled": False}),
                              (multi, {"changed": False}), (mixed, {"final": "old"}),
                              (structural, {"changed": False}),
                              (inactive, {"changed": False}),
                              (inactive, {"projected": "foreign"}),
                              (inactive, {"enabled": False, "changed": False}),
                              (replace(inactive, external_ref_count=1), {}),
                              (two_changed, {"before": two_drafts, "projected": "foreign"}),
                              (external, {}),
                              (replace(old, external_ref_count=1), {
                                  "before": replace(old, external_ref_count=1),
                                  "changed": False, "final": "old", "projected": None})):
            with self.subTest(after=after, kwargs=kwargs):
                with self.assertRaises(gate.BoundListChoiceRefused):
                    select(after, **kwargs)
        with patch.object(gate, "native_bound_list_gui_apply_fd9",
                          side_effect=gate.BoundListChoiceRefused("scope")):
            from io import BytesIO, StringIO
            from types import SimpleNamespace
            with patch.object(gate.sys, "stdin", SimpleNamespace(buffer=BytesIO(b"frame"))), \
                 patch.object(gate.sys, "stdout", StringIO()) as out:
                self.assertEqual(gate.main(["a"*32, "--bound-list-apply"]), 0)
                self.assertEqual(out.getvalue(), "preflight-rejected=runtime-preflight\n")
        from io import BytesIO, StringIO
        from types import SimpleNamespace
        op = "a"*32
        for page in ("voice", "strategies"):
            with self.subTest(page=page), patch.object(gate, "native_bound_list_gui_apply_fd9",
                    return_value=("RESTART",op)) as route, \
                 patch.object(gate.sys, "stdin", SimpleNamespace(buffer=BytesIO(b"frame"))), \
                 patch.object(gate.sys, "stdout", StringIO()) as out, \
                 patch.object(gate.sys, "stderr", StringIO()):
                self.assertEqual(gate.main([op,"--bound-voice-lineage-apply","foreign"]),64)
                route.assert_not_called()
                self.assertEqual(gate.main([op,"--bound-voice-lineage-apply",page]),0)
                route.assert_called_once_with(op,b"frame",voice_lineage_page=page)
                self.assertEqual(out.getvalue(),"apply-decision=RESTART\napplied-id="+op+"\n")

    def test_s13_changed_wan_detached_gate_preserves_both_capture_pins(self):
        from contextlib import ExitStack
        import neutral_schema3_quiescent_preimage as quiescent
        import neutral_schema3_saved_wan_preimage as saved
        # Pure mocked reads, no filesystem access to these production paths.
        parent = Path("/var/db/zapret2/shared-work")
        old_work = parent / ("b"*32)
        work = parent / ("a"*32)
        detail = {"id":work.name,"page":"strategies","base":"c"*64,
                  "candidate":"d"*64,"changed_fields":["general.waninterface"]}
        with ExitStack() as stack:
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch.object(gate,"_read",side_effect=lambda path,*a:
                json.dumps({"capture":{"wan":"lo0" if path.parent.parent == old_work else "lo1"}}).encode()))
            old = stack.enter_context(patch.object(saved,"_native_wan",return_value="lo0"))
            resolve = stack.enter_context(patch.object(quiescent,"_sealed_candidate_wan",return_value="lo1"))
            address = stack.enter_context(patch.object(quiescent,"_require_candidate_wan_address"))
            gate._bound_list_structural_wan(detail,old_work,work)
            resolve.assert_called_once_with({"detail":detail},parent=work.parent,
                                           owner_uid=0,config_fd=None,inert=True)
            address.assert_called_once_with("lo1")
            with self.assertRaises(gate.BoundListChoiceRefused):
                gate._bound_list_structural_wan({**detail,"changed_fields":["hostlist.mode"]},old_work,work)
            old.return_value="lo2"
            with self.assertRaises(gate.BoundListChoiceRefused):
                gate._bound_list_structural_wan(detail,old_work,work)
            old.return_value="lo0"
            resolve.return_value="lo2"
            with self.assertRaises(gate.BoundListChoiceRefused):
                gate._bound_list_structural_wan(detail,old_work,work)
            resolve.return_value="lo1"
            address.side_effect=quiescent.QuiescentPreimageRefused("no address")
            with self.assertRaises(quiescent.QuiescentPreimageRefused):
                gate._bound_list_structural_wan(detail,old_work,work)

    def test_s13_public_structural_choice_uses_only_original_running_writer(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import CompletePriorPreimage
        op, old_id = "a"*32, "b"*32
        base, candidate, root, old_root, seal = (c*64 for c in "cdef1")
        prior = {"id":old_id,"candidate":base}
        bound = {"phase":"prepared","detail":{"id":op,"page":"strategies",
                 "base":base,"candidate":candidate,"changed_fields":["general.enabled"]},
                 "previous":prior,"manifest":{"schema":1,"root_sha256":root,"seal_sha256":seal},
                 "previous_manifest":{"schema":1,"root_sha256":old_root}}
        committed = {**bound,"phase":"committed"}
        physical = CompletePriorPreimage(op,root,old_id,"2"*64,"2"*64,base,"tun0",
                                         101,"old",102,"monitor","3"*64)
        effective = EffectiveSnapshot("4"*64,"5"*64,(),(),0)
        for enabled, choice in ((True,"RESTART"),(False,"STOP")):
            with self.subTest(choice=choice), ExitStack() as stack:
                source = gate.SourceGateReceipt("list","6"*64,(),generation=op,
                    original_seal_sha256=seal,effective=effective,requested_enabled=enabled)
                semantic = gate.OriginalSemanticReceipt(op,old_id,root,old_root,
                    gate.EffectiveDecision("RESTART_REQUIRED",(),()),physical,
                    lifecycle_proposal=choice)
                store = Mock(read=Mock(return_value=bound))
                stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._observe_idle_producer", return_value=None))
                stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":b"list"}))
                stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",return_value=source))
                stack.enter_context(patch.object(gate,"native_plan_original_prepared_fd9",return_value=semantic))
                def apply(*args, **kwargs):
                    self.assertEqual(store.read(),bound)
                    self.assertEqual(kwargs,{"source":source,"semantic":semantic})
                    store.read.return_value=committed
                    return committed
                run = stack.enter_context(patch.object(gate,"native_run_running_bound_apply_fd9",side_effect=apply))
                managed = stack.enter_context(patch.object(gate,"native_run_managed_apply_fd9"))
                with self.assertRaises(OriginalSourceGateRefused):
                    gate.native_coordinate_original_prepared_fd9(op,b"frame",
                        running_choice="STOP" if enabled else "RESTART")
                run.assert_not_called()
                self.assertEqual(gate.native_coordinate_original_prepared_fd9(op,b"frame",running_choice=choice),
                    ("running-committed",committed,source,semantic))
                run.assert_called_once()
                store.read.return_value=bound
                run.side_effect=RuntimeError("uncertain")
                with self.assertRaisesRegex(RuntimeError,"uncertain"):
                    gate.native_coordinate_original_prepared_fd9(op,b"frame",running_choice=choice)
                self.assertEqual(store.read(),bound)
                managed.assert_not_called()

    def test_s13_voice_structural_dispatch_requires_explicit_page_and_no_fallback(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import CompletePriorPreimage
        op, old_id = "a"*32, "b"*32
        base, candidate, root, old_root, seal = (c*64 for c in "cdef1")
        for page, prior_page in (("voice","strategies"), ("voice","voice"), ("strategies","voice")):
            with self.subTest(page=page, prior=prior_page), ExitStack() as stack:
                fields = ["voice.telegram.enabled"] if page == "voice" else ["strategy.trafficargs"]
                detail = {"id":op,"page":page,"base":base,"candidate":candidate,"changed_fields":fields}
                bound = {"phase":"prepared","detail":detail,
                         "previous":{"id":old_id,"page":prior_page,"candidate":base},
                         "manifest":{"schema":1,"root_sha256":root,"seal_sha256":seal},
                         "previous_manifest":{"schema":1,"root_sha256":old_root}}
                committed = {**bound,"phase":"committed"}
                physical = CompletePriorPreimage(op,root,old_id,"2"*64,"2"*64,base,"tun0",
                                                 101,"old",102,"monitor","3"*64)
                source = gate.SourceGateReceipt("list","6"*64,(),generation=op,
                    original_seal_sha256=seal,effective=EffectiveSnapshot("4"*64,"5"*64,(),(),0),
                    requested_enabled=True)
                semantic = gate.OriginalSemanticReceipt(op,old_id,root,old_root,
                    gate.EffectiveDecision("RESTART_REQUIRED",(),()),physical,
                    lifecycle_proposal="RESTART")
                store = Mock(read=Mock(return_value=bound))
                stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._observe_idle_producer",return_value=None))
                stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":b"list"}))
                src = stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",return_value=source))
                stack.enter_context(patch.object(gate,"native_plan_original_prepared_fd9",return_value=semantic))
                def write(*args, **kwargs):
                    self.assertEqual(kwargs, {"source":source,"semantic":semantic})
                    store.read.return_value=committed
                    return committed
                writer = stack.enter_context(patch.object(gate,"native_run_running_bound_apply_fd9",side_effect=write))
                managed = stack.enter_context(patch.object(gate,"native_run_managed_apply_fd9"))
                other_page = "strategies" if page == "voice" else "voice"
                for choice, requested in (("RESTART",other_page), ("STOP",page), (None,page),
                                          ("RESTART_UNCHANGED",page), ("RESTART","foreign")):
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate.native_coordinate_original_prepared_fd9(op,b"frame",
                            running_choice=choice,running_voice_page=requested)
                src.return_value = replace(source,requested_enabled=False)
                with self.assertRaises(OriginalSourceGateRefused):
                    gate.native_coordinate_original_prepared_fd9(op,b"frame",
                        running_choice="RESTART",running_voice_page=page)
                src.return_value = source
                writer.assert_not_called()
                self.assertEqual(gate.native_coordinate_original_prepared_fd9(op,b"frame",
                    running_choice="RESTART",running_voice_page=page),
                    ("running-committed",committed,source,semantic))
                writer.assert_called_once()
                managed.assert_not_called()

    def test_s13_unchanged_restart_is_not_ordinary_apply(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import CompletePriorPreimage
        op, old_id = "a"*32, "b"*32
        base, root, old_root, seal = (c*64 for c in "cde1")
        detail = {"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        bound = {"phase":"prepared","detail":detail,
                 "previous":{"id":old_id,"candidate":base},
                 "manifest":{"schema":1,"root_sha256":root,"seal_sha256":seal},
                 "previous_manifest":{"schema":1,"root_sha256":old_root}}
        source = gate.SourceGateReceipt("list","6"*64,(),generation=op,
            original_seal_sha256=seal,effective=EffectiveSnapshot("4"*64,"5"*64,(),(),0),
            requested_enabled=True)
        physical = CompletePriorPreimage(op,root,old_id,"2"*64,"2"*64,base,"tun0",
                                         101,"old",102,"monitor","3"*64)
        semantic = gate.OriginalSemanticReceipt(op,old_id,root,old_root,
            gate.EffectiveDecision("NO_CHANGE",(),()),physical,lifecycle_proposal="NO_CHANGE")
        committed = {**bound,"phase":"committed"}
        store = Mock(read=Mock(return_value=bound))
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
            stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("neutral_schema3_quiescent_preimage._observe_idle_producer", return_value=None))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",return_value=store))
            stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":b"list"}))
            stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",return_value=source))
            stack.enter_context(patch.object(gate,"native_plan_original_prepared_fd9",return_value=semantic))
            proof = stack.enter_context(patch.object(gate,"_attest_unchanged_restart_releases"))
            def run(*a, **kw):
                self.assertEqual(kw["semantic"],replace(semantic,lifecycle_proposal="RESTART"))
                store.read.return_value=committed
                return committed
            writer = stack.enter_context(patch.object(gate,"native_run_running_bound_apply_fd9",side_effect=run))
            self.assertEqual(gate.native_coordinate_original_prepared_fd9(op,b"frame")[0],
                             "lifecycle-executor-required")
            writer.assert_not_called()
            with self.assertRaises(OriginalSourceGateRefused):
                gate.native_coordinate_original_prepared_fd9(op,b"frame",running_choice="RESTART")
            writer.assert_not_called()
            proof.side_effect=OriginalSourceGateRefused("changed release")
            with self.assertRaises(OriginalSourceGateRefused):
                gate.native_coordinate_original_prepared_fd9(op,b"frame",running_choice="RESTART_UNCHANGED")
            writer.assert_not_called()
            proof.side_effect=None
            self.assertEqual(gate.native_coordinate_original_prepared_fd9(op,b"frame",
                running_choice="RESTART_UNCHANGED"),
                ("running-committed",committed,source,replace(semantic,lifecycle_proposal="RESTART")))
            writer.assert_called_once()

    def test_s13_first_inert_public_handoff_only_original_bound_coordinator(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        import shared_apply_operation as journal
        from neutral_effective_diff import EffectiveSnapshot
        op, base, candidate, digest = "a"*32, "b"*64, "c"*64, "d"*64
        detail={"id":op,"page":"strategies","base":base,"candidate":candidate,
                "changed_fields":["general.waninterface"]}
        before={"schema":1,"phase":"prepared","detail":detail}
        for mode in ("all","list"):
            for enabled in (True,False):
                for fault in ("ok","old-owner","same-image","external","route","state","journal"):
                    with self.subTest(mode=mode,enabled=enabled,fault=fault), ExitStack() as stack:
                        stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                        stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                        stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                        stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":mode.encode()}))
                        store=stack.enter_context(patch.object(journal,"SharedApplyOperation")).return_value
                        current=before
                        if fault=="old-owner":
                            current={**before,"previous":detail}
                        if fault=="same-image":
                            current={**before,"detail":{**detail,"base":candidate,"changed_fields":[]}}
                        store.read.return_value=current
                        eff=EffectiveSnapshot("1"*64,"2"*64,(),(),1 if fault=="external" else 0)
                        source=gate.SourceGateReceipt(mode,digest,(),generation=op,
                            requested_enabled=enabled,effective=eff)
                        source_read=stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",
                            return_value=source))
                        choice="START" if enabled else "SAVE_ONLY"
                        result={**before,"phase":"committed","manifest":{"schema":1}}
                        if enabled:
                            result["first_running_sha256"]=digest
                        expected_route="first-enabled-committed" if enabled else "first-disabled-committed"
                        def dispatch(identity,frame):
                            self.assertEqual((identity,frame),(op,b"frame"))
                            store.read.return_value=result if fault!="journal" else before
                            return ("wrong" if fault=="route" else expected_route),result,source,Mock(lifecycle_proposal=choice)
                        coordinator=stack.enter_context(patch.object(gate,"native_coordinate_original_prepared_fd9",side_effect=dispatch))
                        stack.enter_context(patch.object(journal,"native_bound_inert_saved_state",
                            return_value="on-stopped" if fault=="state" else ("on-running" if enabled else "off-stopped")))
                        if fault=="ok":
                            self.assertEqual(gate.native_first_inert_gui_handoff_fd9(op,b"frame",candidate),choice)
                        else:
                            with self.assertRaises(gate.OriginalSourceGateRefused):
                                gate.native_first_inert_gui_handoff_fd9(op,b"frame",candidate)
                        if fault in ("old-owner","same-image","external"):
                            coordinator.assert_not_called()
                        else:
                            coordinator.assert_called_once_with(op,b"frame")
                        store.advance.assert_not_called()
                        store._persist_record.assert_not_called()

    def test_s13_remove_cli_reports_only_bounded_refusal(self):
        import contextlib
        import io
        for error, expected in (
                (OriginalSourceGateRefused("S13_REMOVE_PREPARED_SOURCE_REQUIRED"),
                 "S13_REMOVE_PREPARED_SOURCE_REQUIRED"),
                (OriginalSourceGateRefused("S13_STOPPED_ACTIVATING_SX21"),
                 "S13_STOPPED_ACTIVATING_SX21"),
                (OriginalSourceGateRefused("private /conf/config.xml value"), None),
                (ValueError("S13_REMOVE_PREPARED_SOURCE_REQUIRED"), None)):
            with self.subTest(error=error), patch.object(
                    gate, "native_run_inert_remove_sealed_fd9", side_effect=error) as run:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(gate.main(["a"*32, "--inert-remove-trial"]), 70)
                self.assertEqual(out.getvalue(), "")
                line = err.getvalue()
                if expected is not None:
                    self.assertEqual(line, "ORIGINAL_SOURCE_GATE_REFUSAL=" + expected + "\n")
                else:
                    self.assertRegex(line, r"^ORIGINAL_SOURCE_GATE_REFUSAL=S13_STOPPED_(?:REFUSED_[A-Z]+_L[0-9]+|APPLY_REFUSED)\n$")
                self.assertNotIn("private", line)
                self.assertNotIn("/conf", line)
                run.assert_called_once_with("a"*32)

    def test_s13_stopped_refusal_diagnostics_only_bounded_codes(self):
        for error, expected in (
                (gate.OriginalSourceGateRefused("S13_STOPPED_APPLY_PREIMAGE_CHANGED"),
                 "S13_STOPPED_APPLY_PREIMAGE_CHANGED"),
                (gate.OriginalSourceGateRefused("private /conf/config.xml value"),
                 "S13_STOPPED_APPLY_REFUSED"),
                (ValueError("S13_STOPPED_APPLY_PREIMAGE_CHANGED"),"S13_STOPPED_APPLY_REFUSED")):
            self.assertEqual(gate._stopped_refusal_code(error), expected)
        for raw, expected in (
                (b"S13_STOPPED_TRACE=PH00\nS13_STOPPED_TRACE=SH14\n",
                 "S13_STOPPED_ACTIVATING_SH14"),
                (b"S13_STOPPED_TRACE=QLL1234\nprivate path\n",
                 "S13_STOPPED_ACTIVATING_QLL1234"),
                (b"S13_STOPPED_TRACE=PH01\nS13_STOPPED_TRACE=SX21\nS13_STOPPED_TRACE=QLL2216\n",
                 "S13_STOPPED_ACTIVATING_SX21"),
                (b"S13_STOPPED_TRACE=SX17\nS13_STOPPED_TRACE=SX23\nS13_STOPPED_TRACE=QLL2216\n",
                 "S13_STOPPED_ACTIVATING_SX00"),
                (b"S13_STOPPED_TRACE=SX99\nS13_STOPPED_TRACE=QLL2216\n",
                 "S13_STOPPED_ACTIVATING_QLL2216"),
                (b"S13_STOPPED_TRACE=SX05\nS13_STOPPED_TRACE=QLL2216\n",
                 "S13_STOPPED_ACTIVATING_SX05"),
                (b"S13_STOPPED_TRACE=PH00 extra\n",
                 "S13_STOPPED_HANDOFF_OUTCOME_UNCERTAIN_ACTIVATING"),
                (b"S13_STOPPED_TRACE=PH00", "S13_STOPPED_HANDOFF_OUTCOME_UNCERTAIN_ACTIVATING"),
                (b"x"*8193, "S13_STOPPED_HANDOFF_OUTCOME_UNCERTAIN_ACTIVATING")):
            self.assertEqual(gate._stopped_php_refusal_code(raw, {"phase":"activating"}), expected)

        # Same-request detail is admitted only by the exact changed STOPPED
        # join, never an old trace, another phase or the Remove caller.
        for marker, rc, code in (("SX21", 70, "divert4-operation-not-permitted"),
                                 ("SX22", 1, None), ("SX23", 1, "invalid-argument")):
            prefix = f"S13_STOPPED_TRACE={marker}\n".encode("ascii")
            raw = prefix + f"S13_STOPPED_DIAGNOSTIC={marker}:{rc}:{code or '-'}\n".encode("ascii")
            base = "S13_STOPPED_ACTIVATING_" + marker
            expected = base + "_RC" + str(rc) + ("_" + code.upper().replace("-", "_") if code else "")
            self.assertEqual(gate._stopped_php_refusal_code(raw, {"phase":"activating"}), base)
            self.assertEqual(gate._stopped_php_refusal_code(raw, {"phase":"activating"},
                qualified_diagnostic=True), expected)
            self.assertEqual(gate._stopped_refusal_code(gate.OriginalSourceGateRefused(expected)), expected)
            self.assertEqual(gate._stopped_php_refusal_code(raw, {"phase":"activated"},
                qualified_diagnostic=True), "S13_STOPPED_ACTIVATED_" + marker)
            for bad in (raw + b"S13_STOPPED_DIAGNOSTIC=private\n", raw.rstrip(b"\n"),
                        prefix + f"S13_STOPPED_DIAGNOSTIC={marker}:2:private.example\n".encode("ascii"),
                        prefix + f"S13_STOPPED_DIAGNOSTIC={marker}:1:{'invalid-argument' if marker != 'SX23' else 'hostlists-load'}\n".encode("ascii")):
                self.assertEqual(gate._stopped_php_refusal_code(bad, {"phase":"activating"},
                    qualified_diagnostic=True), base)
        for bad in ("S13_STOPPED_ACTIVATING_SX21_RC1_PRIVATE",
                    "S13_STOPPED_ACTIVATING_SX23_RC70_INVALID_ARGUMENT",
                    "S13_STOPPED_ACTIVATING_SX21_RC1_INVALID_ARGUMENT"):
            self.assertEqual(gate._stopped_refusal_code(gate.OriginalSourceGateRefused(bad)),
                "S13_STOPPED_APPLY_REFUSED")

    def test_s13_remove_unbound_prepared_resume_no_activation(self):
        from contextlib import ExitStack
        from unittest.mock import Mock, MagicMock
        import shared_apply_operation as journal
        import neutral_root_stage as roots
        import neutral_schema3_quiescent_preimage as cold
        import neutral_schema3_saved_wan_preimage as config
        import shared_apply_seal as sealmod
        import neutral_schema3_previous_physical as previous
        import auto_detect_minute as minute
        import auto_detect_destination_commit as destination
        op,old,base,root,seal="a"*32,"b"*32,"c"*64,"d"*64,"e"*64
        detail={"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        prior={**detail,"id":old}
        def manifest(item):
            return {"schema":1,"generation":item["id"],"root_sha256":root,
                    "seal_sha256":seal,"candidate_sha256":base}
        before={"schema":1,"phase":"prepared","detail":detail,"previous":prior,
                "previous_manifest":manifest(prior)}
        bound={**before,"manifest":manifest(detail)}
        xml=b"sealed candidate"
        old_hash,new_hash="1"*64,"2"*64
        resource={"resource":{"journal":{"trial_binding":{"seal_sha256":seal}},
                    "locations":{"lua/extra.lua":"quarantine"}},"sha256":"f"*64}
        old_root={"service":{"enabled":True,"target_mode":"list"}}
        frame=gate.MARKER+b"\0"+b"\0".join(original_input(STRATEGY,mode="list",exclude="",exclude_ipset="")[k] for k in gate.FIELDS)+b"\0"
        receipt={"result":"prepared","snapshot":base,"base":base,"candidate":base,
                 "enabled":"1","changes":0,"fields":[]}
        for case in ("ok","wrong-phase","foreign-id","trial-context","inode-returned","auto",
                     "live","dirty-tree","config-drift","wrong-frame","pending-root","post-bind-race"):
            with self.subTest(case=case), ExitStack() as stack:
                current={**before,"phase":"activating"} if case=="wrong-phase" else before
                store=Mock(read=Mock(return_value=current))
                stack.enter_context(patch.object(sys,"platform","freebsd15"))
                stack.enter_context(patch.object(os,"geteuid",return_value=0))
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1","EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"1" if case=="trial-context" else "0"}))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                proof={**resource,"resource":{**resource["resource"],"locations":{"lua/extra.lua":"live"}}} if case=="inode-returned" else resource
                stack.enter_context(patch.object(journal,"native_attest_inert_remove_rollback",return_value=proof))
                stack.enter_context(patch.object(roots,"_verify_original_pinned_root",return_value=json.dumps(
                    {"service":{"enabled":True,"target_mode":"auto"}} if case=="auto" else old_root).encode()))
                stack.enter_context(patch.object(roots,"_original_plan_matches",return_value=True))
                stack.enter_context(patch.object(gate,"verify_seal",side_effect=lambda work,**kw:{"sha256":{
                    "release":old_hash if work.name==old else new_hash,"candidate.xml":hashlib.sha256(xml).hexdigest()}}))
                stack.enter_context(patch.object(minute,"inspect_inert_release",return_value="inactive"))
                stack.enter_context(patch.object(cold,"_present",return_value=False))
                stack.enter_context(patch.object(cold,"_reject_cold_recovery_residue"))
                active=MagicMock(); active.name="runtime-v2"; active.parent.iterdir.return_value=[]
                stack.enter_context(patch("voice_live_inspect.COMMON_ACTIVE",active))
                stack.enter_context(patch.object(cold,"_cold_recovery_trees",return_value=(new_hash if case=="dirty-tree" else old_hash,None,None,None)))
                stack.enter_context(patch.object(previous,"_full_prior_tree",return_value=old_hash))
                zero=stack.enter_context(patch.object(cold,"_zero_processes"))
                if case=="live": zero.side_effect=cold.QuiescentPreimageRefused("live")
                stack.enter_context(patch.object(cold,"_empty_kernel",return_value="empty"))
                stack.enter_context(patch.object(cold,"_observe_idle_producer",return_value=None))
                stack.enter_context(patch.object(config,"_native_preflight",return_value={**receipt,"enabled":"0"} if case=="config-drift" else receipt))
                stack.enter_context(patch.object(destination,"exclusive_destination_lock",return_value=MagicMock()))
                stack.enter_context(patch.object(destination,"_attest_managed_unchanged_found_locked"))
                stack.enter_context(patch.object(gate,"_read",return_value=xml))
                stack.enter_context(patch.object(gate,"_resume_saved_start_frame",return_value=frame.replace(b"\0list\0",b"\0all\0") if case=="wrong-frame" else frame))
                def bind(operation,raw,*,resume_staged):
                    self.assertEqual((operation,raw,resume_staged),(op,frame,True))
                    if case=="pending-root": raise roots.RootStageRefused("STAGED_ROOT_INCOMPLETE")
                    store.read.return_value={**bound,"phase":"activating"} if case=="post-bind-race" else bound
                binder=stack.enter_context(patch.object(gate,"native_bind_original_prepared_fd9",side_effect=bind))
                forward=stack.enter_context(patch.object(gate,"native_run_inert_remove_trial_fd9"))
                if case=="ok":
                    self.assertEqual(gate.native_resume_inert_remove_prepared_fd9(op),bound)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        gate.native_resume_inert_remove_prepared_fd9("9"*32 if case=="foreign-id" else op)
                self.assertEqual(binder.call_count,int(case in ("ok","pending-root","post-bind-race")))
                forward.assert_not_called()

    def test_s13_remove_sealed_forward_entry(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        import shared_apply_operation as journal
        old,op,base="a"*32,"b"*32,"c"*64
        owner={"id":old,"page":"strategies","candidate":base}
        record={"schema":1,"phase":"committed","detail":{**owner,"base":base,"changed_fields":[]},
                "manifest":{"schema":1,"generation":old,"candidate_sha256":base,
                            "root_sha256":"d"*64,"seal_sha256":"e"*64}}
        xml=b"<opnsense/>"
        seal={"id":op,"sha256":{"candidate.xml":hashlib.sha256(xml).hexdigest()}}
        final={"phase":"committed","detail":{"id":op}}
        cases=("ok-list","ok-all","linux","not-root","missing-setup","missing-trial","rollback",
               "old-id","foreign-owner","pending","schema2","bad-seal","bad-hash","auto",
               "seal-race","xml-race","wal-race","owner-race","join-refused")
        for fault in cases:
            with self.subTest(fault=fault), ExitStack() as stack:
                current=dict(record)
                if fault=="pending": current["phase"]="prepared"
                if fault=="schema2": current["manifest"]={**record["manifest"],"schema":2}
                store=Mock(read=Mock(return_value=current))
                if fault=="wal-race": store.read.side_effect=[current,{**current,"phase":"prepared"}]
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                witness=stack.enter_context(patch.object(journal,"native_remove_trial_context",
                    return_value={**owner,"id":"9"*32} if fault=="foreign-owner" else owner))
                if fault=="owner-race": witness.side_effect=[owner,{**owner,"candidate":"9"*64}]
                stack.enter_context(patch.object(sys,"platform","linux" if fault=="linux" else "freebsd15"))
                stack.enter_context(patch.object(os,"geteuid",return_value=1000 if fault=="not-root" else 0))
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"0" if fault=="missing-setup" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"0" if fault=="missing-trial" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1" if fault=="rollback" else "0"}))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                sealed=stack.enter_context(patch.object(gate,"verify_seal",return_value=seal))
                if fault=="bad-seal": sealed.return_value={**seal,"id":"9"*32}
                if fault=="bad-hash": sealed.return_value={**seal,"sha256":{"candidate.xml":"9"*64}}
                if fault=="seal-race": sealed.side_effect=[seal,{**seal,"id":"9"*32}]
                reader=stack.enter_context(patch.object(gate,"_read",return_value=xml))
                if fault=="xml-race": reader.side_effect=[xml,b"<other/>"]
                inputs=original_input(STRATEGY,mode="auto" if fault=="auto" else
                    "all" if fault=="ok-all" else "list",exclude="",exclude_ipset="")
                frame=MARKER+b"\0"+b"\0".join(inputs[k] for k in FIELDS)+b"\0"
                stack.enter_context(patch.object(gate,"_resume_saved_start_frame",return_value=frame))
                joined=stack.enter_context(patch.object(gate,"native_run_inert_remove_trial_fd9",return_value=final))
                if fault=="join-refused": joined.side_effect=OriginalSourceGateRefused("refused")
                if fault.startswith("ok-"):
                    self.assertEqual(gate.native_run_inert_remove_sealed_fd9(op),final)
                else:
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate.native_run_inert_remove_sealed_fd9(old if fault=="old-id" else op)
                if fault.startswith("ok-") or fault=="join-refused":
                    joined.assert_called_once_with(op,frame)
                else:
                    joined.assert_not_called()

    def test_s13_remove_joined_trial_exact_unchanged_receipt_no_replay(self):
        from unittest.mock import Mock
        from contextlib import ExitStack
        import shared_apply_operation as journal
        from neutral_schema3_quiescent_preimage import QuiescentPreimage
        sys.path.insert(0,str(BACKEND.parent))
        import extra_resources_transaction as resources
        op,old,base,root,seal="a"*32,"b"*32,"c"*64,"d"*64,"e"*64
        detail={"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        prior={**detail,"id":old}
        owner={k:prior[k] for k in ("id","page","candidate")}
        witness={"owner":owner,"journal":{"phase":"restarting","trial_binding":{
            "owner":{k:detail[k] for k in ("id","page","candidate")},"seal_sha256":seal}},
            "upstream":{"lua/native.lua":"f"*64}}
        pin=hashlib.sha256(json.dumps(witness,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()
        activating={"schema":1,"phase":"activating","detail":detail,"previous":prior,
            "manifest":{"schema":1},"previous_manifest":{"schema":1},
            "stopped_predecessor":{"enabled":True,"remove_trial_sha256":pin}}
        final={k:v for k,v in activating.items() if k!="stopped_predecessor"}
        final["phase"]="committed"
        source=gate.SourceGateReceipt("list","1"*64,(),generation=op,requested_enabled=True)
        physical=QuiescentPreimage(op,root,old,"2"*64,base,base,"tun0","committed-stopped",
                    "native-kernel-absent","inert-no-producer-data")
        for fault in ("ok","pin","rc","saved-receipt","foreign-receipt","missing-commit","owner","runtime","quarantine"):
            with self.subTest(fault=fault), ExitStack() as stack:
                store=Mock(read=Mock(return_value=activating))
                receipt={"result":"unchanged","saved":False,"applied":False,"snapshot":base,"change_count":0}
                if fault=="saved-receipt": receipt["saved"]=True
                if fault=="foreign-receipt": receipt["snapshot"]="f"*64
                def join(record,preimage):
                    self.assertEqual((record,preimage),(activating,physical))
                    if fault not in ("rc","missing-commit"): store.read.return_value=final
                    return Mock(returncode=70 if fault=="rc" else 0,stdout=json.dumps(receipt).encode()+b"\n",
                                stderr=b"S13_STOPPED_TRACE=SX21\nprivate path\n")
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(gate,"_s10_native_bound_engine_readback",return_value={"engine_sha256":"3"*64}))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(gate,"native_begin_inert_remove_activation_fd9",return_value=(activating,source,physical)))
                stack.enter_context(patch.object(journal,"native_attest_inert_remove_pending",return_value="f"*64 if fault=="pin" else pin))
                stack.enter_context(patch.object(journal,"native_remove_rollback_pair",return_value={"state":"trial","old":owner,"trial":"f"*32 if fault=="owner" else op}))
                stack.enter_context(patch.object(journal,"native_bound_inert_saved_state",return_value="on-stopped" if fault=="runtime" else "on-running"))
                stack.enter_context(patch.object(resources,"attest_quarantined_remove_trial",return_value={**witness,"upstream":{}} if fault=="quarantine" else witness))
                joined=stack.enter_context(patch.object(gate,"_join_original_stopped_bound_php_fd9",side_effect=join))
                if fault=="ok":
                    self.assertEqual(gate.native_run_inert_remove_trial_fd9(op,b"frame"),final)
                else:
                    with self.assertRaises(gate.OriginalSourceGateRefused) as refused:
                        gate.native_run_inert_remove_trial_fd9(op,b"frame")
                    if fault == "rc":
                        self.assertEqual(str(refused.exception), "S13_STOPPED_ACTIVATING_SX21")
                self.assertEqual(joined.call_count,0 if fault=="pin" else 1)

    def test_s13_remove_activation_uses_original_quiescent_checkpoint(self):
        from unittest.mock import Mock
        from neutral_schema3_quiescent_preimage import QuiescentPreimage
        import shared_apply_operation as journal
        op, old, base, root, seal = "a"*32,"b"*32,"c"*64,"d"*64,"e"*64
        detail = {"id":op,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        pin = {"schema":1,"generation":op,"root_sha256":root,"seal_sha256":seal,"candidate_sha256":base}
        bound = {"schema":1,"phase":"prepared","detail":detail,"previous":{**detail,"id":old},
                 "manifest":pin,"previous_manifest":{**pin,"generation":old,"root_sha256":"1"*64}}
        source = gate.SourceGateReceipt("list","2"*64,(),generation=op,requested_enabled=True,
                                       original_seal_sha256=seal)
        physical = QuiescentPreimage(op,root,old,"3"*64,base,base,"tun0",
                    "committed-stopped","native-kernel-absent","inert-no-producer-data")
        semantic = gate.OriginalSemanticReceipt(op,old,root,"1"*64,
                    gate.EffectiveDecision("NO_CHANGE",(),()),physical,lifecycle_proposal="START")
        for case in ("pass","owner-drift","physical-drift","pin-drift"):
            with self.subTest(case=case):
                store = Mock(read=Mock(return_value=bound))
                activating = {**bound,"phase":"activating","stopped_predecessor":{
                    "enabled":True,"remove_trial_sha256":"f"*64}}
                if case=="pin-drift":
                    activating["stopped_predecessor"]["remove_trial_sha256"]="9"*64
                def begin(identity, frame, **kw):
                    self.assertEqual((identity,frame),(op,b"frame"))
                    self.assertEqual(kw,{"stopped":True,"stopped_remove":True})
                    store.read.return_value=activating
                    return activating, replace(physical,verified_wan_device="tun1") if case=="physical-drift" else physical
                if case=="owner-drift":
                    store.read.return_value={**bound,"phase":"restored"}
                with patch("voice_ipfw_adapter.require_lifecycle_lock"), patch.object(journal,"SharedApplyOperation",return_value=store), patch.object(journal,"native_attest_inert_remove_pending",return_value="f"*64), patch.object(gate,"native_prepare_inert_remove_trial_fd9",return_value=(bound,source,semantic)), patch.object(gate,"native_begin_quiescent_bound_promotion_fd9",side_effect=begin) as checkpoint, patch.object(gate,"native_run_stopped_bound_apply_fd9") as actuator:
                    if case=="pass":
                        self.assertEqual(gate.native_begin_inert_remove_activation_fd9(op,b"frame"),
                                         (activating,source,physical))
                    else:
                        with self.assertRaises(gate.OriginalSourceGateRefused):
                            gate.native_begin_inert_remove_activation_fd9(op,b"frame")
                    self.assertEqual(checkpoint.call_count,0 if case=="owner-drift" else 1)
                    actuator.assert_not_called()

    def test_s13_auto_remove_prepared_bind_preserves_resource_pin(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import copy
        import shared_apply_operation as journal
        import shared_apply_seal as seal
        from neutral_root_bound_preflight import BoundRootReceipt
        from neutral_schema3_quiescent_preimage import QuiescentPreimage
        sys.path.insert(0, str(BACKEND.parent))
        import extra_resources_transaction as resources
        old, new, digest = "a"*32, "b"*32, "c"*64
        prior = {"id":old,"page":"strategies","base":digest,
                 "candidate":digest,"changed_fields":[]}
        detail = {**prior,"id":new}
        owner = {key:prior[key] for key in ("id","page","candidate")}
        binding = {"owner":{key:detail[key] for key in ("id","page","candidate")},
                   "seal_sha256":"d"*64}
        oldpin = {"schema":2,"generation":old,"root_sha256":"e"*64,
                  "seal_sha256":"f"*64,"candidate_sha256":digest}
        newpin = {**oldpin,"generation":new,"root_sha256":"1"*64,
                  "seal_sha256":binding["seal_sha256"]}
        initial = {"schema":1,"phase":"prepared","detail":detail,
                   "previous":prior,"previous_manifest":oldpin}
        bound = {**initial,"manifest":newpin}
        source = gate.SourceGateReceipt("auto",digest,(),generation=new,
                    requested_enabled=True,native_candidate_sha256=digest)
        receipt = BoundRootReceipt(new,newpin["root_sha256"],
                    newpin["seal_sha256"],digest)
        physical = QuiescentPreimage(new,newpin["root_sha256"],old,"2"*64,
                    digest,digest,"lo0","committed-stopped",
                    "native-managed-kernel-empty","original-epoch-ack-retired")
        semantic = gate.OriginalSemanticReceipt(new,old,newpin["root_sha256"],
                    oldpin["root_sha256"],gate.EffectiveDecision("NO_CHANGE",(),()),
                    physical,lifecycle_proposal="START")
        for fault in ("ok","missing-context","missing-pin","wrong-seal","foreign-owner",
                      "witness-race","bound-race","wrong-root-schema","proposal-race"):
            with self.subTest(fault=fault), TemporaryDirectory() as folder, ExitStack() as stack:
                root = Path(folder)
                store = SharedApplyOperation(root/"wal")
                store._persist_record(initial)
                state = root/"extra-resources"
                (state/"transaction").mkdir(parents=True)
                resource = {"schema":1,"mode":"remove","phase":"restarting",
                    "native_owner":owner,"previous":{"lua/extra.lua":"3"*64},
                    "incoming":{},"source_commit":"4"*40,"trial_binding":binding}
                if fault == "missing-pin":
                    resource.pop("trial_binding")
                if fault == "wrong-seal":
                    resource["trial_binding"] = {**binding,"seal_sha256":"5"*64}
                path = state/"transaction/journal.json"
                path.write_text(json.dumps(resource))
                calls = []
                drift = [False]
                def witness(*args):
                    calls.append(1)
                    value = {"owner":owner,"journal":json.loads(path.read_text()),
                             "upstream":{"lua/upstream.lua":"6"*64}}
                    if fault == "foreign-owner":
                        value["owner"] = {**owner,"id":"7"*32}
                    if fault == "witness-race" and len(calls)>1 or drift[0]:
                        value["upstream"]["lua/other.lua"] = "8"*64
                    return copy.deepcopy(value)
                def binder(operation, frame):
                    self.assertEqual(operation,new)
                    self.assertEqual(store.read(),initial)
                    store._persist_record(bound if fault != "wrong-root-schema" else {
                        **bound,"manifest":{**newpin,"schema":1}})
                    if fault == "bound-race":
                        drift[0] = True
                    return source, receipt
                def proposal(*args):
                    if fault == "proposal-race":
                        drift[0] = True
                    return semantic
                prepared = journal.native_remove_prepared_trial
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"0" if fault=="missing-context" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"1"}))
                for mod,name,value in (
                    (gate.sys,"platform","freebsd15"), (gate.os,"geteuid",lambda:0),
                    (journal,"SharedApplyOperation",lambda *a,**kw:store),
                    (journal,"native_remove_prepared_trial",lambda:prepared(store.root,state)),
                    (journal,"_native_remove_seal_digest",lambda operation:binding["seal_sha256"]),
                    (resources,"attest_quarantined_remove_trial",witness),
                    (seal,"WORK",root), (seal,"verify_seal",lambda *a,**kw:{"sealed":True}),
                    (origin,"verify_learning_start_successor",lambda *a:None),
                    (journal,"_saved_start_plan_scope",lambda *a:None),
                    (gate,"decode_pipe",lambda *a:{"mode":b"auto"}),
                    (gate,"_read",lambda *a:b"{}"),
                    (gate,"native_plan_original_prepared_fd9",proposal)):
                    stack.enter_context(patch.object(mod,name,value))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                bind = stack.enter_context(patch.object(gate,"native_bind_original_prepared_fd9",
                                                       side_effect=binder))
                actuator = stack.enter_context(patch.object(gate,"native_run_stopped_bound_apply_fd9"))
                original = path.read_bytes()
                if fault == "ok":
                    gate.native_bind_auto_remove_prepared_fd9(new,b"frame")
                    self.assertEqual(store.read(),bound)
                    bind.assert_called_once()
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        gate.native_bind_auto_remove_prepared_fd9(new,b"frame")
                    if fault not in ("bound-race","wrong-root-schema","proposal-race"):
                        bind.assert_not_called()
                        self.assertEqual(store.read(),initial)
                    else:
                        self.assertEqual(store.read()["phase"],"prepared")
                self.assertEqual(path.read_bytes(),original)
                actuator.assert_not_called()

    def test_s13_remove_prepared_exact_bound_scope(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import shared_apply_operation as journal
        import shared_apply_seal as seal
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_quiescent_preimage import QuiescentPreimage
        from neutral_schema3_saved_wan_preimage import _qualified_config
        from unittest.mock import Mock
        sys.path.insert(0, str(BACKEND.parent))
        import extra_resources_transaction as resources
        old_id, operation, base = "a"*32, "b"*32, "c"*64
        prior = {"id":old_id,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        owner = {key:prior[key] for key in ("id","page","candidate")}
        pin = {"schema":1,"generation":old_id,"root_sha256":"d"*64,
               "seal_sha256":"e"*64,"candidate_sha256":base}
        normal = {"schema":1,"phase":"committed","detail":prior,"manifest":pin}
        cases = ("all","list","missing-lock","off","foreign-owner","reused",
                 "resource-drift","config-drift","found-drift","external-ref",
                 "pin-drift","bind-drift","physical-drift","semantic-drift")
        post_prepare = ("bind-drift","physical-drift","semantic-drift")
        for case in cases:
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                root = Path(folder)
                store = SharedApplyOperation(root / "wal")
                store._persist_record(normal)
                work = root / operation
                work.mkdir()
                plan = {"page":"strategies","result":"prepared","dependencies":base,"changed_fields":[]}
                raw = json.dumps(plan).encode()
                seal_raw = b"sealed"
                (work/"plan.json").write_bytes(raw)
                (work/"bundle-seal.json").write_bytes(seal_raw)
                seal_sha = hashlib.sha256(seal_raw).hexdigest()
                detail = {"id":operation,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
                manifest = {**pin,"generation":operation,"root_sha256":"f"*64,"seal_sha256":seal_sha}
                mode = "all" if case == "all" else "list"
                source = gate.SourceGateReceipt(mode,"1"*64,(),generation=operation,
                    requested_enabled=True,original_seal_sha256=seal_sha,
                    effective=EffectiveSnapshot("2"*64,"3"*64,(),(),1 if case=="external-ref" else 0))
                resource = {"owner":owner,"journal":{"phase":"restarting","native_owner":owner},
                            "upstream":{"lua/native.lua":"4"*64}}
                if case=="foreign-owner":
                    resource = {**resource,"owner":{**owner,"id":"9"*32}}
                if case=="reused":
                    resource["journal"]["trial_binding"] = {"owner":owner,"seal_sha256":seal_sha}
                state = {"value":resource,"calls":0}
                def witness(*args):
                    state["calls"] += 1
                    if case=="resource-drift" and state["calls"] == 2:
                        return {**state["value"],"upstream":{}}
                    return state["value"]
                def pin_trial(identity):
                    self.assertEqual(identity,operation)
                    self.assertEqual(store.read(),normal)
                    binding = {"owner":{k:detail[k] for k in ("id","page","candidate")},
                               "seal_sha256":"9"*64 if case=="pin-drift" else seal_sha}
                    state["value"] = {**state["value"],"journal":{
                        **state["value"]["journal"],"trial_binding":binding}}
                def bind(identity, frame):
                    current = store.read()
                    self.assertEqual(current["phase"],"prepared")
                    self.assertEqual(state["value"]["journal"]["trial_binding"]["seal_sha256"],seal_sha)
                    store._persist_record({**current,"manifest":manifest})
                    return (replace(source, original_seal_sha256="9"*64) if case=="bind-drift" else source), None
                physical = QuiescentPreimage(operation,manifest["root_sha256"],old_id,"5"*64,
                    base,base,"tun0","committed-stopped","native-kernel-absent","inert-no-producer-data")
                if case=="physical-drift":
                    physical = replace(physical, previous_generation="9"*32)
                semantic = gate.OriginalSemanticReceipt(operation,old_id,manifest["root_sha256"],
                    pin["root_sha256"],gate.EffectiveDecision("NO_CHANGE",(),()),physical,
                    lifecycle_proposal="START")
                semantic_again = replace(semantic,lifecycle_proposal="SAVE_ONLY") if case=="semantic-drift" else semantic
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"0" if case=="missing-lock" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"1"}))
                stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch.object(journal,"native_bound_list_stopped_gate",return_value=normal))
                stack.enter_context(patch.object(journal,"native_bound_inert_saved_state",
                    return_value="off-stopped" if case=="off" else "on-stopped"))
                stack.enter_context(patch.object(journal,"native_pin_remove_trial",side_effect=pin_trial))
                stack.enter_context(patch.object(journal,"native_remove_prepared_trial",
                    return_value={"id":operation,"phase":"prepared","old":owner}))
                stack.enter_context(patch.object(resources,"attest_quarantined_remove_trial",side_effect=witness))
                stack.enter_context(patch.object(seal,"WORK",root))
                stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":mode.encode()}))
                stack.enter_context(patch.object(gate,"_read",side_effect=lambda path,*a,**kw:path.read_bytes()))
                stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_preflight",return_value={
                    "result":"prepared","snapshot":"9"*64 if case=="config-drift" else base,
                    "enabled":"1","changes":0,"base":base,"candidate":base,"fields":[]}))
                stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",return_value=source))
                stack.enter_context(patch.object(gate,"verify_seal",return_value={
                    "sha256":{"plan.json":hashlib.sha256(raw).hexdigest()}}))
                stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock"))
                stack.enter_context(patch("auto_detect_destination_commit._attest_managed_unchanged_found_locked",
                    side_effect=ValueError("Found drift") if case=="found-drift" else None))
                binder = stack.enter_context(patch.object(gate,"native_bind_original_prepared_fd9",side_effect=bind))
                stack.enter_context(patch.object(gate,"native_plan_original_prepared_fd9",side_effect=[semantic,semantic_again]))
                actuator = stack.enter_context(patch.object(gate,"native_run_stopped_bound_apply_fd9"))
                original = (store.root/"operation.json").read_bytes()
                if case in ("all","list"):
                    result, actual, proposal = gate.native_prepare_inert_remove_trial_fd9(operation,b"frame")
                    self.assertEqual(result["manifest"],manifest)
                    self.assertEqual(result["phase"],"prepared")
                    self.assertEqual(result,store.read())
                    self.assertEqual(actual,source)
                    self.assertEqual(proposal,semantic)
                    binder.assert_called_once()
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        gate.native_prepare_inert_remove_trial_fd9(operation,b"frame")
                    if case not in post_prepare:
                        self.assertEqual((store.root/"operation.json").read_bytes(),original)
                        binder.assert_not_called()
                    else:
                        self.assertEqual(store.read()["phase"],"prepared")
                actuator.assert_not_called()

    def test_s13_stopped_unchanged_choice_retains_original_owner(self):
        from unittest.mock import Mock
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import shared_apply_operation as journal
        import shared_apply_seal as seal
        import neutral_schema3_saved_wan_preimage as config
        from neutral_effective_diff import EffectiveSnapshot
        old_id, operation, base, candidate = "a"*32, "b"*32, "c"*64, "d"*64
        old = EffectiveSnapshot("1"*64,"2"*64,(),(),0)
        prior = {"id":old_id,"page":"strategies","base":base,"candidate":base,"changed_fields":[]}
        pin = {"schema":1,"generation":old_id,"root_sha256":"a"*64,
               "seal_sha256":"b"*64,"candidate_sha256":base}
        normal = {"schema":1,"phase":"committed","detail":prior,"manifest":pin}
        aborted = {**prior,"id":"e"*32,"candidate":candidate,"changed_fields":["general.enabled"]}
        restored = {"schema":1,"phase":"restored","detail":aborted,"previous":prior,
                    "manifest":{**pin,"generation":aborted["id"],"candidate_sha256":candidate},
                    "previous_manifest":pin}
        cases = ("on","off","restored-on","changed-on-on","changed-off-off",
                 "changed-off-on","changed-on-off","changed-restored-on","tree-drift",
                 "found-drift","state-drift","external-ref","owner-drift",
                 "changed-wan","changed-wan-on","changed-wan-off","changed-wan-wrong",
                 "changed-wan-noip","changed-producer","changed-ref","changed-kernel",
                 "changed-delta","changed-dispatch","changed-runtime","changed-receipt",
                 "changed-idle","changed-idle-drift","changed-idle-after")
        for case in cases:
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                before = restored if case in ("restored-on","changed-restored-on") else normal
                changed = case.startswith("changed-")
                old_enabled = case not in ("off","changed-off-off","changed-off-on","changed-wan-off")
                enabled = case not in ("off","changed-off-off","changed-on-off","changed-wan-off")
                fields = (["general.waninterface"] if case.startswith("changed-wan-") else
                          ["general.enabled"] if changed and case!="changed-delta" else [])
                digest = candidate if changed else base
                work = Path(folder)/operation
                work.mkdir()
                (work/"release").mkdir()
                (work/"release/voice-plan.json").write_text(json.dumps({"capture":{"wan":"tun0"}}))
                plan = {"page":"strategies","result":"prepared","dependencies":base,"changed_fields":fields}
                raw = json.dumps(plan).encode()
                seal_raw = b"sealed"
                (work/"plan.json").write_bytes(raw)
                (work/"bundle-seal.json").write_bytes(seal_raw)
                source = gate.SourceGateReceipt("list","e"*64,(),generation=operation,
                    requested_enabled=enabled,original_seal_sha256=hashlib.sha256(seal_raw).hexdigest(),
                    effective=replace(old,external_ref_count=1) if case=="external-ref" else old)
                old_effective = replace(old,external_ref_count=1) if case=="changed-ref" else old
                stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                store = stack.enter_context(patch.object(journal,"SharedApplyOperation")).return_value
                store.read.return_value=before
                stack.enter_context(patch.object(journal,"native_bound_list_stopped_gate",
                    side_effect=[before,None] if case=="owner-drift" else None,return_value=before))
                def state(identity,page):
                    self.assertEqual(page,"strategies")
                    if identity==old_id:
                        return "on-running" if case=="state-drift" else ("on-stopped" if old_enabled else "off-stopped")
                    self.assertEqual(identity,operation)
                    return "on-stopped" if case=="changed-runtime" else ("on-running" if enabled else "off-stopped")
                stack.enter_context(patch.object(journal,"native_bound_inert_saved_state",side_effect=state))
                stack.enter_context(patch.object(seal,"WORK",Path(folder)))
                stack.enter_context(patch.object(seal,"_release_hash",return_value="old"))
                stack.enter_context(patch.object(gate,"decode_pipe",return_value={"mode":b"list"}))
                stack.enter_context(patch.object(gate,"_read",side_effect=lambda path,*a,**kw:path.read_bytes()))
                stack.enter_context(patch.object(config,"_native_preflight",return_value={
                    "result":"prepared","snapshot":digest,"enabled":"1" if enabled else "0",
                    "changes":len(fields),"base":base,"candidate":digest,"fields":fields}))
                stack.enter_context(patch.object(config,"_native_wan",
                    return_value="tun9" if case=="changed-wan" or case.startswith("changed-wan-") else "tun0"))
                resolve = stack.enter_context(patch("neutral_schema3_quiescent_preimage._sealed_candidate_wan",
                    return_value="tun9" if case=="changed-wan-wrong" else "tun0"))
                address = stack.enter_context(patch("neutral_schema3_quiescent_preimage._require_candidate_wan_address",
                    side_effect=ValueError("no IP") if case=="changed-wan-noip" else None))
                idle_rows = ((7,11,0,hashlib.sha256(b"").hexdigest()),
                             (7,12,0,hashlib.sha256(b"").hexdigest()))
                different = (idle_rows[0],(7,13,0,idle_rows[1][3]))
                idle = idle_rows if case.startswith("changed-idle") else None
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._observe_idle_producer",
                    return_value=idle,
                    side_effect=(ValueError("producer residue") if case=="changed-producer" else
                        [idle,different] if case=="changed-idle-drift" else
                        [idle,idle,different] if case=="changed-idle-after" else None)))
                stack.enter_context(patch("voice_ipfw_adapter.shared_release_manifest",
                    return_value={"rule_base":19000,"rule_max":19010 if case=="changed-kernel" else 19099}))
                stack.enter_context(patch.object(gate,"_s10_native_bound_engine_readback",return_value={
                    "engine_version":"v1.0.7","engine_sha256":"f"*64}))
                stack.enter_context(patch.object(gate,"native_original_bound_effective_fd9",return_value=source))
                stack.enter_context(patch.object(gate,"_read_pinned_effective",return_value=(old_effective,old_enabled)))
                stack.enter_context(patch.object(gate,"verify_seal",side_effect=lambda path,owner:{
                    "sha256":{"release":"different" if case=="tree-drift" and path.name==operation else "old",
                              "plan.json":hashlib.sha256(raw).hexdigest()}}))
                from auto_detect_destination_commit import DestinationRefused
                stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock"))
                stack.enter_context(patch("auto_detect_destination_commit._attest_managed_unchanged_found_locked",
                    side_effect=DestinationRefused("changed source") if case=="found-drift" else None))
                detail = {"id":operation,"page":"strategies","base":base,"candidate":digest,"changed_fields":fields}
                result = {"schema":1,"phase":"committed","detail":detail,"previous":prior,
                          "previous_manifest":pin,"manifest":{**pin,"generation":operation,"candidate_sha256":digest}}
                choice = "START" if enabled else "SAVE_ONLY"
                def dispatch(identity, frame, *, stopped_choice, stopped_idle=None):
                    self.assertEqual((identity,frame,stopped_choice,stopped_idle),(operation,b"frame",choice,idle))
                    store.advance.assert_called_once_with("prepared",detail)
                    if case=="changed-dispatch":
                        raise gate.BoundListChoiceRefused("post-PREPARED refusal")
                    store.read.return_value=result
                    semantic = Mock(decision=gate._ordinary_effective_decision(
                        (old_effective,old_enabled),(source.effective,enabled)),lifecycle_proposal=choice)
                    return ("wrong" if case=="changed-receipt" else "stopped-committed"),result,source,semantic
                coordinator=stack.enter_context(patch.object(gate,"native_coordinate_original_prepared_fd9",side_effect=dispatch))
                changed_success=("changed-on-on","changed-off-off","changed-off-on",
                                 "changed-on-off","changed-restored-on","changed-wan-on","changed-wan-off",
                                 "changed-idle")
                post_prepare_fail=("changed-dispatch","changed-runtime","changed-receipt","changed-idle-after")
                if case in ("on","off","restored-on"):
                    self.assertEqual(gate.native_bound_list_stopped_gui_fd9(operation,b"frame"),
                                     (choice,old_id))
                elif case in changed_success:
                    self.assertEqual(gate.native_bound_list_stopped_gui_fd9(operation,b"frame"),
                                     (choice,operation))
                else:
                    with self.assertRaises(gate.OriginalSourceGateRefused) as refused:
                        gate.native_bound_list_stopped_gui_fd9(operation,b"frame")
                    if case in post_prepare_fail:
                        self.assertNotIsInstance(refused.exception,gate.BoundListChoiceRefused)
                if case in changed_success + post_prepare_fail:
                    store.advance.assert_called_once_with("prepared",detail)
                    coordinator.assert_called_once()
                else:
                    store.advance.assert_not_called()
                    coordinator.assert_not_called()
                if case == "changed-wan-on":
                    self.assertEqual(resolve.call_count, 2)
                    resolve.assert_called_with({"detail": detail}, parent=Path(folder),
                                               owner_uid=0, config_fd=None, inert=True)
                    self.assertEqual(address.call_count, 2)
                    address.assert_called_with("tun0")
                elif case == "changed-wan-wrong":
                    resolve.assert_called_once()
                    address.assert_not_called()
                elif case == "changed-wan-noip":
                    resolve.assert_called_once()
                    address.assert_called_once_with("tun0")
                else:
                    resolve.assert_not_called()
                    address.assert_not_called()
                store._persist_record.assert_not_called()

    def test_s13_public_list_dispatch_uses_only_original_managed_writer(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        from tempfile import TemporaryDirectory
        import shared_apply_operation as journal
        import shared_apply_seal as seal
        import neutral_schema3_saved_wan_preimage as config
        import neutral_schema3_previous_physical as physical
        from neutral_effective_diff import EffectiveSnapshot
        old_id, operation, base, candidate = "a"*32, "b"*32, "c"*64, "d"*64
        old = EffectiveSnapshot("1"*64, "2"*64, (("hostlist-user.txt", "3"*64),),
                                (("hostlist-exclude.txt", "3"*64),), 0)
        changed = replace(old, linked=(("hostlist-user.txt", "4"*64),))
        inactive = replace(old, unlinked=(("hostlist-exclude.txt", "4"*64),))
        prior = {"id": old_id, "page": "strategies", "candidate": base,
                 "base": base, "changed_fields": []}
        pin = {"schema": 1, "generation": old_id, "root_sha256":"a"*64,
               "seal_sha256":"b"*64, "candidate_sha256":base}
        normal = {"schema": 1, "phase": "committed", "detail": prior, "manifest": pin}
        abandoned = {**prior, "id":"f"*32, "candidate":candidate, "changed_fields":["general.enabled"]}
        restored = {"schema":1,"phase":"restored","detail":abandoned,
                    "manifest":{**pin,"generation":abandoned["id"],"candidate_sha256":candidate},
                    "previous":prior,"previous_manifest":pin}
        for case in ("restored-nochange","restored-reload","restored-restart","restored-aborted-id",
                     "nochange", "reload", "found-preview", "found-write", "projection",
                     "uncertain", "pid-drift", "save-only", "save-projection", "save-pid-drift",
                     "save-uncertain", "save-wrong-receipt", "restart", "off",
                     "restart-wan", "restart-producer", "restart-pid-same", "off-running",
                     "restart-idle", "restart-idle-drift", "restart-idle-after",
                     "restart-uncertain", "explicit-restart", "explicit-pid-same",
                     "explicit-config-drift", "explicit-tree-drift",
                     "voice-restart", "voice-repeat", "voice-to-strategies",
                     "voice-nochange", "voice-reload", "voice-uncertain", "voice-off", "voice-wrong-page"):
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                voice_case = case.startswith("voice-")
                voice_page = ("strategies" if case == "voice-to-strategies" else "voice") if voice_case else None
                page = voice_page or "strategies"
                if case in ("voice-repeat", "voice-to-strategies"):
                    prior = {**prior, "page":"voice"}
                    before = {**normal, "detail":prior}
                else:
                    prior = {**prior, "page":"strategies"}
                    before = restored if case.startswith("restored-") else normal
                saving = case.startswith("save-")
                explicit = case.startswith("explicit-") or case == "restored-restart"
                equal = case in ("nochange","restored-nochange","voice-nochange") or explicit and case != "explicit-config-drift"
                structural = case.startswith(("restart", "off")) or explicit or case in (
                    "voice-restart","voice-repeat","voice-to-strategies","voice-uncertain","voice-off","voice-wrong-page")
                enabled = not (case.startswith("off") or case == "voice-off")
                new = (old if equal else replace(changed, structural_sha256="9"*64) if structural and enabled else
                       inactive if saving else changed)
                name = "hostlist-exclude.txt" if saving else "hostlist-user.txt"
                proposal = ("RESTART" if enabled else "STOP") if structural else ("SAVE_ONLY" if saving else "RELOAD")
                root = Path(folder)
                work = root / operation
                work.mkdir()
                idle = ((7,11,0,hashlib.sha256(b"").hexdigest()),
                        (7,12,0,hashlib.sha256(b"").hexdigest())) if case.startswith("restart-idle") else None
                if structural:
                    for rel, wan in ((root/old_id/"release", "tun0"),
                                     (work/"release", "tun1" if case == "restart-wan" else "tun0")):
                        rel.mkdir(parents=True)
                        (rel/"voice-plan.json").write_text(json.dumps({"capture":{"wan":wan}}))
                    stack.enter_context(patch("neutral_schema3_quiescent_preimage._observe_idle_producer",
                        side_effect=(ValueError("foreign producer") if case == "restart-producer" else
                                     [idle,None] if case == "restart-idle-drift" else
                                     [idle,idle,None] if case == "restart-idle-after" else None),
                        return_value=idle))
                fields = ([] if equal else ["general.enabled"] if not enabled else
                          ["voice.telegram.enabled"] if voice_page == "voice" else ["hostlist.userdomains"])
                digest = base if equal else candidate
                plan = {"page": "strategies" if case == "voice-wrong-page" else page,
                        "result": "prepared", "dependencies": base,
                        "changed_fields": fields}
                if case in ("found-preview", "found-write"):
                    plan["found_intent"] = {"config_revision":base,"commit_authorized":False}
                    plan["found_batch"] = {}
                    verified = {n:(b"", b"x" if case == "found-write" and n == "user" else b"",
                                   (), "present") for n in ("youtube","user","auto")}
                    stack.enter_context(patch("auto_detect_destination_commit._qualified_shared_found_batch",
                                              return_value=verified))
                plan_raw = json.dumps(plan).encode()
                seal_raw = b"original seal"
                (work / "plan.json").write_bytes(plan_raw)
                (work / "bundle-seal.json").write_bytes(seal_raw)
                source = gate.SourceGateReceipt("list", "e"*64, (),
                    generation=operation, requested_enabled=enabled,
                    original_seal_sha256=hashlib.sha256(seal_raw).hexdigest(),
                    effective=old if case == "nochange" else new)
                detail = {"id": operation, "page": page, "base": base,
                          "candidate": digest, "changed_fields": fields}
                committed = {"schema": 1, "phase": "committed", "detail": detail,
                             "previous": prior, "manifest": {"schema": 1},
                             "previous_manifest": pin}
                state = [before]
                engine = {"engine_version": "v1.0.7", "engine_sha256": "f"*64}
                token = SimpleNamespace(pid=123, monitor_pid=124, birth="old")
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                store = stack.enter_context(patch.object(journal, "SharedApplyOperation")).return_value
                store.read.side_effect = lambda: state[0]
                def prepared(phase, detail):
                    self.assertEqual(phase, "prepared")
                    state[0] = {"phase": "prepared", "detail": detail}
                store.advance.side_effect = prepared
                owner_gate = stack.enter_context(patch.object(journal, "native_bound_list_running_gate", return_value=before))
                start_gate = stack.enter_context(patch.object(journal, "native_bound_start_preflight",
                    return_value="stopped" if case == "off" else "running"))
                stack.enter_context(patch.object(seal, "WORK", root))
                stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
                stack.enter_context(patch.object(gate, "_read", side_effect=lambda path,*a,**kw:path.read_bytes()))
                config_gate = stack.enter_context(patch.object(config, "_native_preflight", return_value={
                    "result":"prepared", "snapshot":digest, "enabled":"1" if enabled else "0", "changes":len(fields),
                    "base":base, "candidate":digest, "fields":fields}))
                stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback", return_value=engine))
                stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9", return_value=source))
                stack.enter_context(patch.object(gate, "_read_pinned_effective", return_value=(old,True)))
                stack.enter_context(patch.object(gate, "verify_seal", side_effect=lambda path,owner: {
                    "sha256":{"release": "old" if path.name == old_id or (equal and case != "explicit-tree-drift") else "new",
                              "plan.json":hashlib.sha256(plan_raw).hexdigest()}}))
                stack.enter_context(patch.object(gate, "_managed_change_preimages", return_value=(
                    (name,"3"*64,"4"*64,(),(),()),)))
                stack.enter_context(patch.object(seal, "_release_hash", return_value=(
                    "foreign" if case in ("projection", "save-projection") else "new")))
                proc = stack.enter_context(patch.object(physical, "_running_native", return_value=token))
                stack.enter_context(patch.object(physical, "_running_executable_identity", return_value=("binary",)))
                decision = gate._ordinary_effective_decision((old,True),(new,enabled))
                options = ({"running_choice":"RESTART_UNCHANGED" if explicit else proposal}
                           if structural else {})
                if idle is not None:
                    options["running_idle"] = idle
                if voice_case:
                    options["running_voice_page"] = page
                def coordinate(*args, **kwargs):
                    self.assertEqual(state[0]["phase"], "prepared")
                    self.assertEqual(kwargs, options)
                    if case in ("uncertain", "save-uncertain", "restart-uncertain", "voice-uncertain"):
                        raise gate.OriginalSourceGateRefused("uncertain")
                    state[0] = committed
                    if case in ("pid-drift", "save-pid-drift", "restart", "explicit-restart","restored-restart",
                                "restart-idle","restart-idle-after",
                                "voice-restart","voice-repeat","voice-to-strategies"):
                        proc.return_value = SimpleNamespace(pid=456,monitor_pid=457,birth="replacement")
                    return "running-committed" if structural else "managed-committed", committed, source, SimpleNamespace(
                        decision=decision, lifecycle_proposal="RELOAD" if case == "save-wrong-receipt" else proposal)
                run = stack.enter_context(patch.object(gate, "native_coordinate_original_prepared_fd9",
                                                       side_effect=coordinate))
                if case in ("nochange","restored-nochange"):
                    self.assertEqual(gate.native_bound_list_gui_apply_fd9(operation,b"frame"),
                                     ("NO_CHANGE",old_id))
                elif case == "restored-aborted-id":
                    with self.assertRaises(gate.OriginalSourceGateRefused):
                        gate.native_bound_list_gui_apply_fd9(abandoned["id"],b"frame")
                elif case in ("reload", "found-preview", "save-only", "restart", "off", "explicit-restart",
                              "restored-reload","restored-restart","restart-idle",
                              "voice-restart","voice-repeat","voice-to-strategies"):
                    self.assertEqual(gate.native_bound_list_gui_apply_fd9(operation,b"frame",explicit_restart=explicit,
                        **({} if not voice_case else {"voice_lineage_page":page})), (proposal,operation))
                    if voice_case:
                        start_gate.assert_called_once_with(operation,page)
                        self.assertTrue(all(c.args == (operation,page) for c in config_gate.call_args_list))
                        self.assertTrue(all(c.kwargs == {"page":"voice"} for c in owner_gate.call_args_list))
                else:
                    with self.assertRaises(gate.OriginalSourceGateRefused):
                        gate.native_bound_list_gui_apply_fd9(operation,b"frame",explicit_restart=explicit,
                            **({} if not voice_case else {"voice_lineage_page":page}))
                if case in ("projection","nochange","found-write","save-projection","restart-wan","restart-producer",
                            "explicit-config-drift","explicit-tree-drift","restored-nochange","restored-aborted-id",
                            "restart-idle-drift","voice-nochange","voice-reload","voice-off","voice-wrong-page"):
                    store.advance.assert_not_called()
                    run.assert_not_called()
                    self.assertEqual(state[0],before)
                else:
                    store.advance.assert_called_once_with("prepared",detail)
                    run.assert_called_once_with(operation,b"frame",
                        **options)

    def test_s14_public_running_learning_candidate_stays_prepared_only(self):
        """Existing detached selector qualifies Auto but does not publish a WAL.

        Source parity and native observations are modeled here; the separate
        original-generator regression proves genuine source-to-output parity.
        """
        from contextlib import ExitStack
        from types import SimpleNamespace
        from tempfile import TemporaryDirectory
        import shared_apply_operation as journal
        import shared_apply_seal as seal
        import neutral_schema3_saved_wan_preimage as config
        import neutral_schema3_previous_physical as physical
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_native_parity import NativeParity
        old_id, operation, base, candidate = "a"*32, "b"*32, "c"*64, "d"*64
        old = EffectiveSnapshot("1"*64, "2"*64, (), (), 0)
        new = replace(old, structural_sha256="3"*64, argv_sha256="4"*64)
        prior = {"id": old_id, "page": "strategies", "candidate": base,
                 "base": base, "changed_fields": []}
        pin = {"schema": 1, "generation": old_id, "root_sha256":"a"*64,
               "seal_sha256":"b"*64, "candidate_sha256":base}
        before = {"schema": 1, "phase": "committed", "detail": prior, "manifest": pin}
        cases = ("qualified", "config-mode-only", "disabled", "foreign-reference", "no-learner",
                 "source-digest", "source-mode", "unchanged-runtime", "found-write", "owner-drift",
                 "producer-drift", "wan-drift", "explicit-restart", "voice-lineage")
        for case in cases:
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                root = Path(folder)
                work = root / operation
                for path, wan in ((root/old_id, "lo0"), (work, "lo1" if case == "wan-drift" else "lo0")):
                    (path/"release").mkdir(parents=True)
                    (path/"release/voice-plan.json").write_text(json.dumps({"capture":{"wan":wan}}))
                fields = ["hostlist.mode", "general.autorestart"] if case == "config-mode-only" else ["hostlist.mode"]
                plan = {"page":"strategies", "result":"prepared", "dependencies":base, "changed_fields":fields}
                if case == "found-write":
                    plan.update(found_intent={}, found_batch={})
                plan_raw = json.dumps(plan).encode()
                seal_raw = b"sealed"
                (work/"plan.json").write_bytes(plan_raw)
                (work/"bundle-seal.json").write_bytes(seal_raw)
                native = NativeParity("auto", "4"*64, "5"*64, "qualified", 1, 1,
                    0 if case == "no-learner" else 1, (), (), "6"*64, 19000, 19099)
                source = gate.SourceGateReceipt("list" if case == "source-mode" else "auto", "e"*64, (),
                    status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY", generation=operation,
                    native_candidate_sha256="0"*64 if case == "source-digest" else candidate,
                    native=native, requested_enabled=case != "disabled",
                    original_seal_sha256=hashlib.sha256(seal_raw).hexdigest(),
                    effective=old if case == "unchanged-runtime" else replace(new, external_ref_count=1)
                    if case == "foreign-reference" else new)
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                store = stack.enter_context(patch.object(journal, "SharedApplyOperation")).return_value
                store.read.return_value=before
                owner = stack.enter_context(patch.object(journal, "native_bound_list_running_gate", return_value=before))
                if case == "owner-drift":
                    owner.side_effect=[before, {**before, "phase":"restored"}]
                stack.enter_context(patch.object(seal, "WORK", root))
                stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode":b"auto"}))
                stack.enter_context(patch.object(gate, "_read", side_effect=lambda path,*a,**kw:path.read_bytes()))
                stack.enter_context(patch.object(config, "_native_preflight", return_value={
                    "result":"prepared", "snapshot":candidate, "enabled":"0" if case == "disabled" else "1",
                    "changes":len(fields), "base":base, "candidate":candidate, "fields":fields}))
                stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback", return_value={
                    "engine_version":"v1.0.7", "engine_sha256":"f"*64}))
                read_source = stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9", return_value=source))
                stack.enter_context(patch.object(gate, "_read_pinned_effective", return_value=(old,True)))
                stack.enter_context(patch.object(gate, "verify_seal", side_effect=lambda path,owner: {
                    "sha256":{"release":"old" if path.name==old_id else "new", "plan.json":hashlib.sha256(plan_raw).hexdigest()}}))
                idle = stack.enter_context(patch("neutral_schema3_quiescent_preimage._observe_idle_producer", return_value=None))
                if case == "producer-drift":
                    idle.side_effect=[None, ((7,11,0,hashlib.sha256(b"").hexdigest()),
                                             (7,12,0,hashlib.sha256(b"").hexdigest()))]
                stack.enter_context(patch.object(physical, "_running_native", return_value=SimpleNamespace(pid=123)))
                stack.enter_context(patch.object(physical, "_running_executable_identity", return_value=(1,2,"f"*64)))
                run = stack.enter_context(patch.object(gate, "native_coordinate_original_prepared_fd9"))
                if case == "qualified":
                    with self.assertRaisesRegex(gate.BoundListChoiceRefused, "S14_RUNNING_LEARNING_CUTOVER_REQUIRED"):
                        gate.native_bound_list_gui_apply_fd9(operation,b"frame")
                    self.assertEqual(read_source.call_count, 2)
                    read_source.assert_called_with(operation,b"frame",candidate)
                    self.assertEqual(idle.call_count,2)
                else:
                    with self.assertRaises(gate.OriginalSourceGateRefused) as refused:
                        gate.native_bound_list_gui_apply_fd9(operation,b"frame", explicit_restart=case=="explicit-restart",
                            **({"voice_lineage_page":"strategies"} if case=="voice-lineage" else {}))
                    self.assertNotEqual(str(refused.exception), "S14_RUNNING_LEARNING_CUTOVER_REQUIRED")
                store.advance.assert_not_called()
                store._persist_record.assert_not_called()
                run.assert_not_called()
                self.assertEqual(store.read(),before)

    def test_s13_managed_found_preview_uses_original_p1_cas(self):
        import auto_detect_destination_commit as destination
        import auto_detect_owned_sources as owned
        import auto_detect_gui_hostlist as gui
        from domain_policy import PublicSuffixList
        from tempfile import TemporaryDirectory
        psl_raw = (b"// ===BEGIN ICANN DOMAINS===\ncom\nnet\n"
                   b"// ===END ICANN DOMAINS===\n"
                   b"// ===BEGIN PRIVATE DOMAINS===\nexample.com\n"
                   b"// ===END PRIVATE DOMAINS===\n")
        psl = PublicSuffixList(psl_raw, hashlib.sha256(psl_raw).hexdigest())
        with TemporaryDirectory() as folder, patch.object(PublicSuffixList, "load", return_value=psl):
            root = Path(folder)
            uid = os.geteuid()
            source = root / "owned"
            source.mkdir(mode=0o700)
            auto = root / "auto.txt"
            work = root / "work"
            work.mkdir(mode=0o700)
            base = "c"*64
            manifest = {"schema": 1, "kind": "native-auto-owned-known-hostlists",
                        "known": ["youtube", "user"], "initial_config_sha256": base}
            (source / "manifest.json").write_text(json.dumps(manifest))
            rows = {}
            for name in ("youtube", "user", "auto"):
                path = source / (name + ".txt") if name != "auto" else auto
                if name == "auto":
                    rows[name] = dict(before="", after="", before_status="missing",
                        before_revision=hashlib.sha256(b"missing\0").hexdigest(),
                        before_device=0, before_inode=0, before_ctime_ns=0,
                        before_mtime_ns=0, before_size=0)
                    continue
                path.write_bytes(b"")
                path.chmod(0o600)
                st = path.stat()
                rows[name] = dict(before="", after="", before_status="present",
                    before_revision=hashlib.sha256(b"present\0").hexdigest(),
                    before_device=st.st_dev, before_inode=st.st_ino,
                    before_ctime_ns=st.st_ctime_ns, before_mtime_ns=st.st_mtime_ns,
                    before_size=st.st_size)
            (source / "manifest.json").chmod(0o600)
            plan = {"page":"strategies", "result":"prepared", "dependencies":base,
                    "found_intent":{"config_revision":base,"commit_authorized":False},
                    "found_batch":rows}
            def write_plan():
                raw = json.dumps(plan).encode()
                (work / "plan.json").write_bytes(raw)
                return {"sha256":{"plan.json":hashlib.sha256(raw).hexdigest()}}
            def attest(seal):
                with patch.object(owned,"OWNED_ROOT",source), patch.object(gui,"AUTO_HOSTLIST",auto):
                    destination._attest_managed_unchanged_found_locked(work,seal,uid)
            original = write_plan()
            image = destination._managed_unchanged_found_rows(plan)
            self.assertEqual(list(image), ["youtube","user","auto"])
            attest(original)
            # A changed source must be refused even if the candidate is re-sealed.
            for name in rows:
                rows[name]["after"] = "example.net\n"
                with self.assertRaises((ValueError,RuntimeError)):
                    attest(write_plan())
                rows[name]["after"] = ""
            # Reject incomplete and unauthorized Found metadata.
            intent = plan.pop("found_intent")
            with self.assertRaises(destination.DestinationRefused):
                attest(write_plan())
            plan["found_intent"] = intent
            intent["commit_authorized"] = True
            with self.assertRaises(destination.DestinationRefused):
                attest(write_plan())
            intent["commit_authorized"] = False
            original = write_plan()
            # Original physical CAS, not merely identical bytes: same-byte
            # replacement and appearance of a previously missing source fail.
            path = source / "youtube.txt"
            replacement = source / "replacement"
            replacement.write_bytes(b"")
            replacement.chmod(0o600)
            replacement.replace(path)
            with self.assertRaises((ValueError,RuntimeError)):
                attest(original)
            st = path.stat()
            rows["youtube"].update(before_device=st.st_dev,before_inode=st.st_ino,
                                   before_ctime_ns=st.st_ctime_ns,before_mtime_ns=st.st_mtime_ns)
            original = write_plan()
            attest(original)
            auto.write_bytes(b"")
            auto.chmod(0o600)
            with self.assertRaises((ValueError,RuntimeError)):
                attest(original)
            auto.unlink()
            attest(original)
            # A different plan's seal is never accepted.
            with self.assertRaises(destination.DestinationRefused):
                attest({"sha256":{"plan.json":"0"*64}})

    def test_s10_managed_change_preimages_pin_exact_old_and_new_bytes(self):
        import hashlib
        import tempfile
        from neutral_effective_diff import EffectiveSnapshot, EffectiveDecision

        sha = lambda data: hashlib.sha256(data).hexdigest()
        name = "hostlist-youtube.txt"
        before, after = b"old.example\n", b"new.example\n"
        old = EffectiveSnapshot("1"*64, "2"*64, ((name, sha(before)),), (), 0)
        new = replace(old, linked=((name, sha(after)),))
        decision = gate._ordinary_effective_decision((old, True), (new, True))
        with tempfile.TemporaryDirectory() as tmp:
            previous, candidate, active = [Path(tmp) / n for n in ("old", "new", "active")]
            for root in (previous, candidate, active):
                (root / "managed").mkdir(parents=True)
                (root / "managed" / name).write_bytes(after if root == candidate else before)
            live = active / "managed" / name
            args = dict(previous_release=previous, candidate_release=candidate,
                        active=active, owner_uid=os.geteuid())

            def observe():
                return gate._managed_change_preimages(old, new, decision, **args)

            first = observe()
            self.assertEqual(first, observe())
            self.assertEqual(first[0][:3], (name, sha(before), sha(after)))
            self.assertEqual(first[0][-1][1], live.stat().st_ino)
            temp = live.with_suffix(".temp")
            temp.write_bytes(before)
            os.replace(temp, live)
            self.assertNotEqual(first, observe())
            live.write_bytes(after)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                observe()
            live.write_bytes(before)
            (candidate / "managed" / name).write_bytes(before)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                observe()
            (candidate / "managed" / name).write_bytes(after)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                gate._managed_change_preimages(old, new,
                    EffectiveDecision("NO_CHANGE", (), ()), **args)
            self.assertEqual(live.read_bytes(), before)

    def test_s10_locked_running_recheck_uses_same_original_source_and_decision(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import (
            CompletePriorPreimage, LockedRunningPredecessor, PriorRunningToken)
        op, old_id = "a" * 32, "b" * 32
        base, candidate, seal, root, old_root = (c * 64 for c in "cdef1")
        old = EffectiveSnapshot("2" * 64, "3" * 64,
                                (("hostlist-youtube.txt", "4" * 64),), (), 0)
        new = replace(old, linked=(("hostlist-youtube.txt", "5" * 64),))
        source = gate.SourceGateReceipt("list", "6" * 64, (),
            generation=op, original_seal_sha256=seal, effective=new,
            requested_enabled=True)
        preimage = CompletePriorPreimage(op, root, old_id, "7" * 64, "7" * 64,
            base, "tun0", 5432, "birth", 6543, "monitor-birth", "8" * 64)
        semantic = gate.OriginalSemanticReceipt(op, old_id, root, old_root,
            gate._ordinary_effective_decision((old, True), (new, True)), preimage,
            lifecycle_proposal="RELOAD")
        record = {"phase": "prepared", "detail": {"id": op, "base": base,
                  "candidate": candidate}, "previous": {"id": old_id, "candidate": base},
                  "manifest": {"root_sha256": root, "seal_sha256": seal},
                  "previous_manifest": {"root_sha256": old_root}}
        physical = LockedRunningPredecessor(op, old_id, old_root, base, "7" * 64,
            PriorRunningToken(5432, "birth", 6543, "monitor-birth", "8" * 64), None)
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
            store = stack.enter_context(patch("shared_apply_operation.SharedApplyOperation",
                return_value=Mock(read=Mock(return_value=record))))
            stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
            stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback",
                return_value={"engine_version": "v1.0.7", "engine_sha256": "a" * 64}))
            fresh = stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=source))
            stack.enter_context(patch.object(gate, "_read_pinned_effective", side_effect=
                lambda *, detail, **kw: (new if detail["id"] == op else old, True)))
            attested = stack.enter_context(patch(
                "neutral_schema3_previous_physical.attest_bound_running_predecessor_under_fd9",
                return_value=physical))
            nested = stack.enter_context(patch.object(gate, "native_plan_original_prepared_fd9"))
            exe = stack.enter_context(patch(
                "neutral_schema3_previous_physical._running_executable_identity",
                return_value=(1, 2, "a" * 64)))
            running = stack.enter_context(patch(
                "neutral_schema3_previous_physical._running_native", return_value=physical.running))
            managed = stack.enter_context(patch.object(gate, "_managed_change_preimages",
                return_value=(("hostlist-youtube.txt", "old", "new", (1, 2), (1, 3), (1, 4)),)))

            def run(**kw):
                args = dict(source=source, semantic=semantic, config_fd=4, config_digest=base)
                args.update(kw)
                return gate.native_recheck_running_prepared_fd9(op, b"original", **args)

            self.assertEqual(run(), replace(physical, executable_identity=(1, 2, "a" * 64),
                                            managed_preimages=managed.return_value))
            self.assertEqual(managed.call_count, 2)
            self.assertEqual(exe.call_count, 2)
            self.assertEqual(running.call_count, 2)
            exe.side_effect = ((1, 2, "a" * 64), (1, 3, "a" * 64))
            with self.assertRaises(gate.OriginalSourceGateRefused):
                run()
            exe.side_effect = None
            self.assertEqual(fresh.call_count, 4)
            fresh.assert_called_with(op, b"original", None, bound_record=record)
            self.assertEqual(attested.call_count, 4)
            managed.side_effect = (managed.return_value, (("changed-inode",),))
            with self.assertRaises(gate.OriginalSourceGateRefused):
                run()
            managed.side_effect = None
            nested.assert_not_called()
            for bad in (dict(config_fd=9), dict(config_digest=candidate),
                        dict(semantic=replace(semantic, lifecycle_proposal="RESTART")),
                        dict(semantic=replace(semantic, promotion_allowed=True))):
                with self.assertRaises(gate.OriginalSourceGateRefused):
                    run(**bad)
            fresh.side_effect = (source, replace(source, candidate_input_sha256="9" * 64))
            with self.assertRaises(gate.OriginalSourceGateRefused):
                run()
            fresh.side_effect = None
            attested.side_effect = (physical, replace(physical, epoch_sha256="a" * 64))
            with self.assertRaises(gate.OriginalSourceGateRefused):
                run()
            attested.side_effect = None
            store.return_value.read.return_value = {**record, "phase": "activating"}
            with self.assertRaises(gate.OriginalSourceGateRefused):
                run()
            store.return_value._persist_record.assert_not_called()
            store.return_value._advance_bound_ordinary.assert_not_called()
            nested.assert_not_called()

    def test_s13_running_apply_parent_retains_original_idle_queue(self):
        from contextlib import ExitStack, contextmanager
        from unittest.mock import Mock
        import subprocess
        import io
        import shared_apply_operation as journal
        import neutral_schema3_quiescent_preimage as cold
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import CompletePriorPreimage
        op, old_id = "a"*32, "b"*32
        base, candidate, root, old_root, seal = (c*64 for c in "cdef1")
        detail = {"id":op,"page":"strategies","base":base,"candidate":candidate,
                  "changed_fields":["hostlist.mode"]}
        record = {"phase":"prepared","detail":detail,
                  "previous":{"id":old_id,"page":"strategies","candidate":base},
                  "manifest":{"schema":1,"root_sha256":root,"seal_sha256":seal},
                  "previous_manifest":{"schema":1,"root_sha256":old_root}}
        terminal = {**record,"phase":"committed"}
        old = EffectiveSnapshot("2"*64,"3"*64,(),(),0)
        new = replace(old,structural_sha256="4"*64)
        source = gate.SourceGateReceipt("list","3"*64,(),generation=op,
            original_seal_sha256=seal,effective=new,requested_enabled=True)
        proof = CompletePriorPreimage(op,root,old_id,"5"*64,"5"*64,base,"tun0",
                                      101,"old",102,"monitor","3"*64)
        semantic = gate.OriginalSemanticReceipt(op,old_id,root,old_root,
            gate._ordinary_effective_decision((old,True),(new,True)),proof,
            lifecycle_proposal="RESTART")
        empty = hashlib.sha256(b"").hexdigest()
        rows = ((7,11,0,empty),(7,12,0,empty))
        pin = journal._running_idle_producer_digest(rows)
        wire = gate._managed_handoff_wire(source,semantic,b"frame",running=True,idle_pin=pin)
        self.assertEqual(json.loads(wire.split(b"\n",1)[0])["idle_producer_sha256"],pin)
        for fault in ("ok","voice","drift","after","wrong-wal"):
            with self.subTest(fault=fault), ExitStack() as stack:
                events = []
                current = record if fault != "voice" else {**record,"detail":{
                    **detail,"page":"voice","changed_fields":["voice.telegram.enabled"]}}
                expected = {**current,"phase":"committed"}
                store = Mock(read=Mock(return_value=current))
                queue = Mock(root=cold.PRODUCER_ROOT,uid=0,locked_fd=7)
                receipts = Mock(root=cold.EPOCH_ROOT)

                @contextmanager
                def lock(*,existing_only):
                    self.assertTrue(existing_only)
                    events.append("lock")
                    try:
                        yield queue
                    finally:
                        events.append("unlock")

                queue.exclusive.side_effect=lock
                def observe(q,r):
                    self.assertEqual((q,r),(queue,receipts))
                    self.assertIn("lock",events)
                    self.assertNotIn("unlock",events)
                    return ((7,13,0,empty),rows[1]) if (
                        fault=="drift" or fault=="after" and "php" in events) else rows

                def php(command,**kwargs):
                    self.assertEqual(events,["lock"])
                    events.append("php")
                    self.assertEqual(command[-4:],["running-bound-apply",op,current["detail"]["page"],"--queue-fd=7"])
                    self.assertEqual(kwargs["pass_fds"],(9,7))
                    self.assertEqual(kwargs["input_data"],wire)
                    if fault!="wrong-wal":
                        store.read.return_value=expected
                    return subprocess.CompletedProcess(command,0,json.dumps({
                        "result":"saved","saved":True,"applied":False,
                        "snapshot":candidate,"change_count":1}).encode(),b"")

                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch("auto_detect_post_drop._original_epoch_queue",return_value=(queue,receipts)))
                stack.enter_context(patch.object(cold,"_verify_idle_producer",side_effect=observe))
                child = stack.enter_context(patch.object(cold,"_run_bound_restore_joined",side_effect=php))
                if fault in ("ok","voice"):
                    self.assertEqual(gate.native_run_running_bound_apply_fd9(op,b"frame",
                        source=source,semantic=semantic,idle=rows),expected)
                else:
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate.native_run_running_bound_apply_fd9(op,b"frame",
                            source=source,semantic=semantic,idle=rows)
                self.assertEqual(events,["lock","unlock"] if fault=="drift" else ["lock","php","unlock"])
                self.assertEqual(child.call_count,0 if fault=="drift" else 1)

        # A digest without the actual inherited FD3 is not a valid input.
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
            stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
            stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=Mock(read=Mock(return_value=record))))
            stack.enter_context(patch.object(gate,"verify_seal",return_value={"sha256":{"plan.json":"6"*64}}))
            witness = journal._config_save_witness(detail,"6"*64)
            promotion = stack.enter_context(patch.object(gate,"native_begin_running_bound_promotion_fd9"))
            with self.assertRaises(OriginalSourceGateRefused):
                gate.native_write_managed_handoff_locked(op,witness,io.BytesIO(wire),config_fd=4,running=True)
            with self.assertRaises(OriginalSourceGateRefused):
                gate.native_write_managed_handoff_locked(op,witness,io.BytesIO(wire),config_fd=4,running=False,queue_fd=3)
            promotion.assert_not_called()

    def test_s13_running_promotion_checkpoints_original_wal_before_any_stop(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import shared_apply_operation as journal
        import neutral_schema3_quiescent_preimage as cold
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import (
            CompletePriorPreimage, LockedRunningPredecessor, PriorRunningToken)
        op, old_id = "a" * 32, "b" * 32
        base, candidate, seal, root, old_root = (c * 64 for c in "cdef1")
        old = EffectiveSnapshot("2" * 64, "3" * 64, (), (), 0)
        new = replace(old, structural_sha256="4" * 64)
        prior = {"id": old_id, "page": "strategies", "base": "5" * 64,
                 "candidate": base, "changed_fields": ["strategy.trafficargs"]}
        detail = {"id": op, "page": "strategies", "base": base,
                  "candidate": candidate, "changed_fields": ["strategy.trafficargs"]}
        def pin(d, r, s):
            return {"schema": 1, "generation": d["id"], "root_sha256": r,
                    "seal_sha256": s, "candidate_sha256": d["candidate"]}
        before = {"schema": 1, "phase": "prepared", "detail": detail, "previous": prior,
                  "manifest": pin(detail, root, seal),
                  "previous_manifest": pin(prior, old_root, "6" * 64)}
        source = gate.SourceGateReceipt("list", "6" * 64, (), generation=op,
            original_seal_sha256=seal, effective=new, requested_enabled=True)
        preimage = CompletePriorPreimage(op, root, old_id, "7" * 64, "7" * 64,
            base, "tun0", 5432, "birth", 6543, "monitor-birth", "8" * 64)
        semantic = gate.OriginalSemanticReceipt(op, old_id, root, old_root,
            gate._ordinary_effective_decision((old, True), (new, True)), preimage,
            lifecycle_proposal="RESTART")
        physical = LockedRunningPredecessor(op, old_id, old_root, base, "7" * 64,
            PriorRunningToken(5432, "birth", 6543, "monitor-birth", "8" * 64),
            None, executable_identity=(1, 2, 33261, 0, 0, 1, 100, 4, 5, "9" * 64))
        for case in ("restart", "off", "race", "wrong-owner", "reload", "missing-exe",
                     "foreign-epoch", "wrong-fd", "idle-ok", "idle-race"):
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                store = SharedApplyOperation(Path(folder) / "journal")
                store._persist_record(before)
                original = (store.root / "operation.json").read_bytes()
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                stack.enter_context(patch.object(journal, "SharedApplyOperation", return_value=store))
                stack.enter_context(patch.object(cold, "SharedApplyOperation", return_value=store))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(cold, "require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
                recheck = stack.enter_context(patch.object(gate, "native_recheck_running_prepared_fd9",
                    return_value=physical))
                idle = ((7,11,0,hashlib.sha256(b"").hexdigest()),
                        (7,12,0,hashlib.sha256(b"").hexdigest())) if case.startswith("idle-") else None
                check_idle = stack.enter_context(patch(
                    "neutral_schema3_previous_physical._attest_running_cutover_producer_locked",
                    return_value=idle, side_effect=[idle,None] if case=="idle-race" else None))
                proposal, current = semantic, source
                if case == "off":
                    current = replace(source, requested_enabled=False)
                    proposal = replace(semantic, lifecycle_proposal="STOP",
                                       previous_physical=replace(preimage, resolved_wan_device=None))
                elif case == "race":
                    recheck.side_effect = (physical, replace(physical, running=replace(
                        physical.running, pid=5433)))
                elif case == "wrong-owner":
                    recheck.return_value = replace(physical, previous_generation="0" * 32)
                elif case == "reload":
                    proposal = replace(semantic, lifecycle_proposal="RELOAD")
                elif case == "missing-exe":
                    recheck.return_value = replace(physical, executable_identity=None)
                elif case == "foreign-epoch":
                    recheck.return_value = replace(physical, epoch_sha256="0" * 64)

                def run():
                    return gate.native_begin_running_bound_promotion_fd9(op, b"frame",
                        source=current, semantic=proposal, config_fd=9 if case == "wrong-fd" else 4,
                        config_digest=base, **({} if idle is None else {
                            "idle_pin":journal._running_idle_producer_digest(idle),"queue_fd":3}))

                if case not in ("restart", "off","idle-ok"):
                    with self.assertRaises((OriginalSourceGateRefused, SharedOperationError)):
                        run()
                    self.assertEqual((store.root / "operation.json").read_bytes(), original)
                    continue
                record, actual = run()
                self.assertEqual(actual, physical)
                self.assertEqual(record["phase"], "activating")
                self.assertEqual(record["running_predecessor"]["state"], "running")
                self.assertEqual(record["running_predecessor"].get("idle_producer_sha256"),
                    None if idle is None else journal._running_idle_producer_digest(idle))
                self.assertEqual(record["running_predecessor"]["previous_id"], old_id)
                self.assertEqual(record["running_predecessor"]["root_sha256"], old_root)
                self.assertEqual(record["running_predecessor"]["config_sha256"], base)
                self.assertEqual(record["running_predecessor"]["release_sha256"], physical.release_sha256)
                self.assertEqual(store.read(), record)
                self.assertEqual(recheck.call_count, 2)
                self.assertFalse(journal.native_lifecycle_gate(
                    "common-recover-activating", root=store.root)["safe_to_mutate"])
                with self.assertRaises(cold.QuiescentPreimageRefused):
                    cold.attest_inert_bound_cold_recovery(record, restored=False)
                with self.assertRaises(cold.QuiescentPreimageRefused):
                    cold.finish_bound_cold_restore_locked(op, base, config_fd=4)
                for phase in ("activated", "restored", "committed"):
                    with self.assertRaises(SharedOperationError):
                        store._advance_bound_ordinary(phase, record, lambda: True)
                with self.assertRaises(SharedOperationError):
                    store._persist_record({**record, "running_predecessor": {
                        **record["running_predecessor"], "previous_id": op}})
                self.assertEqual(store.read(), record)

    def test_s13_running_idle_producer_pin_and_inherited_observation(self):
        from contextlib import ExitStack, nullcontext
        from dataclasses import asdict
        from unittest.mock import Mock
        import hashlib
        import shared_apply_operation as journal
        import neutral_schema3_previous_physical as physical
        import neutral_schema3_quiescent_preimage as cold

        op, old_id = "a"*32, "b"*32
        base, candidate, root, old_root, release = (c*64 for c in "cdef1")
        prior = {"id":old_id, "page":"strategies", "candidate":base}
        detail = {"id":op, "page":"strategies", "base":base, "candidate":candidate}
        record = {"schema":1,"phase":"activating","detail":detail,"previous":prior,
                  "manifest":{"schema":1,"root_sha256":root},
                  "previous_manifest":{"schema":1,"root_sha256":old_root}}
        running = physical.PriorRunningToken(101,"old",102,"monitor","2"*64)
        proof = physical.LockedRunningPredecessor(op,old_id,old_root,base,release,
            running,None,executable_identity=(1,2,33261,0,0,1,100,4,5,"3"*64))
        legacy = journal._running_predecessor_pin(record,proof)
        self.assertNotIn("idle_producer_sha256", legacy)
        self.assertEqual(legacy["proof_sha256"], hashlib.sha256(json.dumps(
            asdict(proof),sort_keys=True,separators=(",",":"),ensure_ascii=True,
            allow_nan=False).encode("ascii")).hexdigest())
        absent = {**record,"running_predecessor":legacy}
        journal._validate_running_predecessor(absent)
        empty = hashlib.sha256(b"").hexdigest()
        rows = ((7,11,0,empty),(7,12,0,empty))
        digest = journal._running_idle_producer_digest(rows)
        self.assertNotEqual(digest, journal._stopped_idle_producer_digest(rows))
        self.assertNotEqual(digest, journal._running_idle_producer_digest(rows[::-1]))
        self.assertNotEqual(digest, journal._running_idle_producer_digest(
            ((7,13,0,empty),rows[1])))
        for bad in ((rows[0],rows[0]), ((7,11,1,empty),rows[1]), list(rows)):
            with self.assertRaises(journal.SharedOperationError):
                journal._running_idle_producer_digest(bad)
        marker = journal._running_predecessor_pin(record,proof,idle_producer=rows)
        self.assertEqual(marker, {**legacy,"idle_producer_sha256":digest})
        marked = {**record,"running_predecessor":marker}
        journal._validate_running_predecessor(marked)
        for phase in ("activated","config-saved"):
            journal._validate_running_predecessor({**marked,"phase":phase,
                "running_predecessor":{**marker,"activated_sha256":"4"*64}})
        for bad in ({**marker,"idle_producer_sha256":None},
                    {**marker,"idle_producer_sha256":"x"*64},
                    {**marker,"unexpected":True}):
            with self.assertRaises(journal.SharedOperationError):
                journal._validate_running_predecessor({**record,"running_predecessor":bad})
        foreign = {**marked,"detail":{**detail,"page":"voice"}}
        with self.assertRaises(journal.SharedOperationError):
            journal._validate_running_predecessor(foreign)
        with ExitStack() as stack:
            queue = Mock(root=cold.PRODUCER_ROOT,uid=0)
            queue.inherited_exclusive.side_effect = lambda fd: nullcontext()
            receipts = Mock(root=cold.EPOCH_ROOT)
            original = stack.enter_context(patch(
                "auto_detect_post_drop._original_epoch_queue",return_value=(queue,receipts)))
            empty_check = stack.enter_context(patch.object(cold,"_safe_empty_directory"))
            idle_check = stack.enter_context(patch.object(cold,"_verify_idle_producer",return_value=rows))
            observe = physical._attest_running_cutover_producer_locked
            self.assertIsNone(observe(absent,config_fd=4,queue_fd=None))
            empty_check.assert_called_once_with(cold.PRODUCER_ROOT,0)
            for current, fd in ((absent,3),(marked,None),(marked,4),(marked,9),(marked,True)):
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    observe(current,config_fd=4,queue_fd=fd)
            original.assert_not_called()
            self.assertEqual(observe(marked,config_fd=4,queue_fd=3),rows)
            queue.inherited_exclusive.assert_called_once_with(3)
            idle_check.assert_called_once_with(queue,receipts)
            queue.exclusive.assert_not_called()
            self.assertEqual(cold._cold_locked_producer(marked,3,config_fd=4),(None,rows))
            with self.assertRaises(cold.QuiescentPreimageRefused):
                cold._cold_locked_producer(marked,None)
            idle_check.return_value = ((7,13,0,empty),rows[1])
            with self.assertRaises(physical.PreviousPhysicalRefused):
                observe(marked,config_fd=4,queue_fd=3)
            queue.root = cold.PRODUCER_ROOT.with_name("foreign")
            with self.assertRaises(physical.PreviousPhysicalRefused):
                observe(marked,config_fd=4,queue_fd=3)
            self.assertEqual(empty_check.call_count,1)
            queue.exclusive.assert_not_called()

    @unittest.skipUnless(os.geteuid() == 0, "real original root-owned P2a fixture requires root")
    def test_s14_running_learning_inherited_idle_real_files(self):
        """Real flock and original base files; no FreeBSD engine or Config mutation."""
        import fcntl
        import pwd
        from tempfile import TemporaryDirectory
        from auto_detect_queue import DurableInbox, QueueSafetyError
        from auto_detect_epoch_receipts import EpochReceipts
        import neutral_schema3_previous_physical as physical
        import neutral_schema3_quiescent_preimage as cold
        from shared_apply_operation import _running_idle_producer_digest

        prior = {"id":"a"*32, "page":"strategies", "candidate":"b"*64}
        detail = {"id":"c"*32, "page":"strategies", "base":"b"*64,
                  "candidate":"d"*64, "changed_fields":["hostlist.mode"]}
        record = {"phase":"prepared", "detail":detail, "previous":prior,
                  "manifest":{"schema":2}, "previous_manifest":{"schema":1},
                  "running_predecessor":{}}
        with TemporaryDirectory() as directory:
            base = Path(directory)
            base.chmod(0o701)
            root, epoch = base / "producer", base / "epochs"
            gid = pwd.getpwnam("nobody").pw_gid
            self.assertGreater(gid, 0)
            def fresh_queue():
                return DurableInbox(root, owner_uid=0, writer_gid=gid)
            receipts = EpochReceipts(epoch, owner_uid=0, writer_gid=gid)
            with patch.object(cold, "PRODUCER_ROOT", root), patch.object(cold, "EPOCH_ROOT", epoch), \
                    patch("auto_detect_post_drop._original_epoch_queue",
                          side_effect=lambda: (fresh_queue(), receipts)) as original:
                def observe(image=record, fd=None, **kw):
                    return physical._attest_running_cutover_producer_locked(
                        image, config_fd=4, queue_fd=fd, **kw)
                absent = observe(detached_learning=True)
                self.assertFalse(root.exists())
                original.assert_not_called()
                root.mkdir(mode=0o700)
                empty_root = observe(detached_learning=True)
                # Rollback must distinguish a previously absent producer
                # from an existing empty directory (and its exact inode).
                self.assertNotEqual(absent, empty_root)
                self.assertEqual(absent.layout[0], "absent")
                self.assertEqual(empty_root.layout[0], "empty")
                self.assertEqual(list(root.iterdir()), [])
                old_root = base / "old-producer"
                root.rename(old_root)
                root.mkdir(mode=0o700)
                self.assertNotEqual(observe(detached_learning=True), empty_root)
                original_check = cold._safe_empty_directory
                def replace_during_check(path, uid):
                    original_check(path, uid)
                    path.rename(base / "changed-producer")
                    path.mkdir(mode=0o700)
                with patch.object(cold, "_safe_empty_directory", side_effect=replace_during_check):
                    with self.assertRaises(physical.PreviousPhysicalRefused):
                        observe(detached_learning=True)
                os.chown(root, 0, gid)
                root.chmod(0o710)
                (root / "pending").mkdir(mode=0o700)
                for name in ("inbox.txt", "debug.log"):
                    file = root / name
                    file.write_bytes(b"")
                    os.chown(file, 0, gid)
                    file.chmod(0o660)
                epoch.mkdir(mode=0o700)
                history = epoch / ("e"*32)
                history.mkdir(mode=0o700)
                history_file = history / "unchanged"
                history_file.write_bytes(b"historical witness, not a validated epoch")
                parent = fresh_queue()
                with parent.exclusive():
                    rows = cold._verify_idle_producer(parent, receipts)
                    marked = {**record,"running_predecessor":{
                        "idle_producer_sha256":_running_idle_producer_digest(rows)}}
                    parent_fd = parent.locked_fd
                    lock_inode = os.fstat(parent_fd).st_ino
                    fd = fcntl.fcntl(parent_fd, fcntl.F_DUPFD, 10)
                    try:
                        idle = observe(marked, fd, detached_learning=True)
                        self.assertEqual(idle.rows, rows)
                        self.assertEqual(idle.layout[0], "idle")
                        original_idle = cold._verify_idle_producer
                        def replace_pending_during_check(queue, receipts):
                            result = original_idle(queue, receipts)
                            queue.pending.rename(base / "prior-pending")
                            queue.pending.mkdir(mode=0o700)
                            return result
                        with patch.object(cold, "_verify_idle_producer", side_effect=replace_pending_during_check):
                            with self.assertRaises(physical.PreviousPhysicalRefused):
                                observe(marked, fd, detached_learning=True)
                        # Root namespace identity changed but the original
                        # P2a file lock and both data inodes remain intact.
                        changed = observe(marked, fd, detached_learning=True)
                        self.assertEqual(changed.rows, rows)
                        self.assertNotEqual(changed.layout, idle.layout)
                        # Default cold/ordinary observer stays schema1-only.
                        with self.assertRaises(physical.PreviousPhysicalRefused):
                            observe(marked, fd)
                        with self.assertRaises(physical.PreviousPhysicalRefused):
                            observe({**marked,"phase":"activating"}, fd, detached_learning=True)
                        with self.assertRaises(physical.PreviousPhysicalRefused):
                            observe({**marked,"running_predecessor":None}, fd, detached_learning=True)
                        # Borrowing the original OFD may never release it.
                        with self.assertRaises(QueueSafetyError):
                            with fresh_queue().exclusive(existing_only=True):
                                self.fail("borrowed recheck released the original lock")
                        foreign = os.open(parent.lock, os.O_RDONLY | os.O_NOFOLLOW)
                        other_fd = fcntl.fcntl(foreign, fcntl.F_DUPFD, 10)
                        try:
                            with self.assertRaises(QueueSafetyError):
                                observe(marked, other_fd, detached_learning=True)
                        finally:
                            os.close(other_fd)
                            os.close(foreign)
                        with self.assertRaises(cold.QuiescentPreimageRefused):
                            observe(detached_learning=True)
                        debug = root / "debug.log"
                        debug.write_bytes(b"retained\n")
                        with self.assertRaises(cold.QuiescentPreimageRefused):
                            observe(marked, fd, detached_learning=True)
                        self.assertEqual(debug.read_bytes(), b"retained\n")
                        debug.write_bytes(b"")
                        self.assertEqual(observe(marked, fd, detached_learning=True).rows, rows)
                        # Same empty content on a different inode is refused.
                        replacement = base / "replacement"
                        replacement.write_bytes(b"")
                        os.chown(replacement, 0, gid)
                        replacement.chmod(0o660)
                        os.replace(replacement, parent.inbox)
                        with self.assertRaises(physical.PreviousPhysicalRefused):
                            observe(marked, fd, detached_learning=True)
                        self.assertEqual(parent.inbox.read_bytes(), b"")
                        self.assertEqual(history_file.read_bytes(), b"historical witness, not a validated epoch")
                        self.assertEqual(parent.locked_fd, parent_fd)
                        self.assertEqual(os.fstat(parent_fd).st_ino, lock_inode)
                        with self.assertRaises(QueueSafetyError):
                            with fresh_queue().exclusive(existing_only=True):
                                self.fail("failed recheck released the original lock")
                    finally:
                        os.close(fd)

    def test_s13_running_voice_page_lineage_keeps_original_wal_and_queue(self):
        from contextlib import ExitStack, nullcontext
        from unittest.mock import Mock
        import shared_apply_operation as journal
        import neutral_schema3_previous_physical as physical
        import neutral_schema3_quiescent_preimage as cold

        op, old_id = "a"*32, "b"*32
        base, candidate, root, old_root, release = (c*64 for c in "cdef1")
        running = physical.PriorRunningToken(101,"old",102,"monitor","2"*64)
        proof = physical.LockedRunningPredecessor(op,old_id,old_root,base,release,
            running,None,executable_identity=(1,2,33261,0,0,1,100,4,5,"3"*64))
        empty = hashlib.sha256(b"").hexdigest()
        rows = ((7,11,0,empty),(7,12,0,empty))
        for page, prior_page in (("voice","strategies"), ("voice","voice"), ("strategies","voice")):
            with self.subTest(page=page, prior=prior_page), ExitStack() as stack:
                fields = ["voice.telegram.enabled"] if page == "voice" else ["strategy.trafficargs"]
                detail = {"id":op,"page":page,"base":base,"candidate":candidate,"changed_fields":fields}
                prior = {"id":old_id,"page":prior_page,"candidate":base}
                record = {"schema":1,"phase":"activating","detail":detail,"previous":prior,
                          "manifest":{"schema":1,"root_sha256":root},
                          "previous_manifest":{"schema":1,"root_sha256":old_root}}
                marker = journal._running_predecessor_pin(record,proof,idle_producer=rows)
                marked = {**record,"running_predecessor":marker}
                journal._validate_running_predecessor(marked)
                for phase in ("activated","config-saved"):
                    journal._validate_running_predecessor({**marked,"phase":phase,
                        "running_predecessor":{**marker,"activated_sha256":"4"*64}})
                self.assertEqual(gate._managed_handoff_scope({**record,"phase":"prepared"},op,running=True),detail)
                if page == "voice":
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate._managed_handoff_scope({**record,"phase":"prepared"},op)
                for bad in ({**detail,"page":"foreign"}, {**detail,"candidate":base},
                            {**detail,"changed_fields":[]}, {**detail,"changed_fields":fields*2},
                            {**detail,"base":"0"*64}):
                    with self.assertRaises(journal.SharedOperationError):
                        journal._validate_running_predecessor({**marked,"detail":bad})
                for bad in ({**marked,"previous":{**prior,"page":"foreign"}},
                            {**marked,"previous":{**prior,"candidate":"0"*64}},
                            {**marked,"found":{}}):
                    with self.assertRaises(journal.SharedOperationError):
                        journal._validate_running_predecessor(bad)
                queue = Mock(root=cold.PRODUCER_ROOT,uid=0)
                queue.inherited_exclusive.side_effect = lambda fd: nullcontext()
                receipts = Mock(root=cold.EPOCH_ROOT)
                stack.enter_context(patch("auto_detect_post_drop._original_epoch_queue",
                    return_value=(queue,receipts)))
                stack.enter_context(patch.object(cold,"_verify_idle_producer",return_value=rows))
                self.assertEqual(physical._attest_running_cutover_producer_locked(
                    marked,config_fd=4,queue_fd=3),rows)
                self.assertEqual(cold._cold_locked_producer(marked,3,config_fd=4),(None,rows))
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical._attest_running_cutover_producer_locked(marked,config_fd=4,queue_fd=None)
                queue.exclusive.assert_not_called()

    def test_s14_candidate_engine_only_original_readers(self):
        import subprocess
        import tempfile
        import neutral_schema3_previous_physical as physical
        birth = "Sat Dec 12 20:00:00 2026"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = root / "dvtws.args"
            args.write_text("--filter-tcp=443\n")
            args.chmod(0o600)
            child, monitor, daemon = (root / name for name in ("child", "monitor", "daemon"))
            child.write_text("101\n"); child.chmod(0o600)
            expected = [physical.CHILD_EXEC,"--filter-tcp=443","--sockarg=0x200","--user=nobody"]
            census = f"1 /sbin/init\n101 {physical.CHILD_EXEC} --filter-tcp=443\n"
            shown = birth + " " + " ".join(expected) + "\n"
            def runner(command, **kwargs):
                self.assertEqual(command[0],"/bin/ps")
                if "-A" in command: out = census
                else:
                    self.assertEqual(command[command.index("-p")+1],"101")
                    out = shown
                return subprocess.CompletedProcess(command,0,out,"")
            def observe(argv_reader=lambda _: expected):
                return physical._running_native_engine_only(root,owner_uid=os.geteuid(),
                    child_pidfile=child,monitor_pidfile=monitor,daemon_pidfile=daemon,
                    runner=runner,argv_reader=argv_reader)
            token = observe()
            self.assertEqual((type(token),token.pid,token.started),
                             (physical.CandidateEngineOnlyToken,101,birth))
            with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"ARGV_MISMATCH"):
                observe(lambda _: expected[:-1])
            for path in (monitor,daemon):
                path.write_text("102\n")
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"SUPERVISOR_PIDFILE_PRESENT"):
                    observe()
                path.unlink()
            original = census
            for extra in (f"102 {physical.CHILD_EXEC}\n",f"102 /bin/sh {physical.MONITOR_EXEC}\n",
                          f"102 daemon: {physical.MONITOR_EXEC}[103]\n", "102 daemon: supervisor_loop.sh[103]\n"):
                census = original + extra
                with self.assertRaises(physical.PreviousPhysicalRefused): observe()
            census = original
            from unittest.mock import Mock
            reads = Mock(side_effect=[expected,expected[:-1]])
            with self.assertRaises(physical.PreviousPhysicalRefused): observe(reads)
            with patch.object(physical,"_owner_snapshot",return_value=False):
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"ENGINE_ONLY_RACED"): observe()
            child.unlink()
            with self.assertRaises((OSError,ValueError,RuntimeError)): observe()

    def test_s13_running_cutover_real_observer_changed_and_unchanged_config(self):
        # Exercise the actual observer, not a mock of the function under test.
        # Old code raises UnboundLocalError on changed Config before P1 proof.
        from contextlib import ExitStack, nullcontext
        from unittest.mock import Mock
        import shared_apply_operation as journal
        import neutral_schema3_previous_physical as physical
        op, old_id = "a" * 32, "b" * 32
        base, root, old_root, release = (c * 64 for c in "cdef")
        prior = {"id":old_id, "page":"strategies", "base":"1"*64,
                 "candidate":base, "changed_fields":["hostlist.mode"]}
        def pin(d, r):
            return {"schema":1,"generation":d["id"],"root_sha256":r,
                    "seal_sha256":"2"*64,"candidate_sha256":d["candidate"]}
        running = physical.PriorRunningToken(101,"old",102,"monitor","3"*64)
        executable = (1,2,33261,0,0,1,100,4,5,"4"*64)
        proof = physical.LockedRunningPredecessor(op,old_id,old_root,base,
            release,running,None,executable_identity=executable)
        for changed in (True, False):
            with self.subTest(changed=changed), ExitStack() as stack:
                detail = {"id":op,"page":"strategies","base":base,
                          "candidate":"5"*64 if changed else base,
                          "changed_fields":["hostlist.mode"] if changed else []}
                record = {"schema":1,"phase":"activating","detail":detail,
                          "previous":prior,"manifest":pin(detail,root),
                          "previous_manifest":pin(prior,old_root)}
                record["running_predecessor"] = journal._running_predecessor_pin(record,proof)
                stack.enter_context(patch("sys.platform","freebsd15"))
                stack.enter_context(patch("os.geteuid",return_value=0))
                stack.enter_context(patch.object(physical,"require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch.object(physical,"SharedApplyOperation",
                    return_value=Mock(read=Mock(return_value=record))))
                stack.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                def pinned(*,detail,binding,parent,owner_uid):
                    mode = "list" if changed and detail["id"] == op else "all"
                    return json.dumps({"service":{"enabled":True,"target_mode":mode}}).encode()
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",side_effect=pinned))
                stack.enter_context(patch("auto_detect_minute.inspect_inert_release",return_value="inactive"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._safe_empty_directory"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._reject_cold_recovery_residue"))
                stack.enter_context(patch("neutral_schema3_quiescent_preimage._present",return_value=False))
                stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock",
                    side_effect=lambda *a: nullcontext()))
                found = stack.enter_context(patch("auto_detect_destination_commit._attest_managed_unchanged_found_locked"))
                seal = {"sha256":{"release":release}}
                check = stack.enter_context(patch.object(physical,"verify_seal",return_value=seal))
                stack.enter_context(patch.object(gate,"_s10_native_bound_engine_readback",
                    return_value={"engine_sha256":"4"*64}))
                manifest = {"rule_base":19000,"rule_max":19099,"rules":{},"tables":{}}
                stack.enter_context(patch("voice_ipfw_adapter.shared_release_manifest",return_value=manifest))
                stack.enter_context(patch("voice_ipfw_adapter.FreeBSDIPFWAdapter"))
                kernel = stack.enter_context(patch("voice_firewall_transaction.verify_prior_state"))
                trees = stack.enter_context(patch.object(physical,"_full_prior_tree",return_value=release))
                engine_process = stack.enter_context(patch.object(physical,"_running_native",return_value=running))
                executable_proof = stack.enter_context(patch.object(physical,"_running_executable_identity",return_value=executable))
                zero = stack.enter_context(patch("neutral_schema3_quiescent_preimage._zero_processes"))
                self.assertEqual(physical.attest_running_bound_cutover_locked(record,
                    config_fd=4,config_digest=base,stage="before"),proof)
                self.assertEqual(found.call_count,2)
                self.assertEqual(kernel.call_count,2)
                self.assertEqual(check.call_count,2 if changed else 6)
                # Actual D15 -> D16 read-only observer. The old release is
                # no longer at ACTIVE, and neither engine nor monitor may
                # exist. Only old IPFW may be present before D17.
                backup = physical.COMMON_ACTIVE.with_name("runtime-v2-backups") / (
                    physical.COMMON_ACTIVE.name + "-" + op)
                new_tree = "6"*64 if changed else release
                def installed_tree(work, path, uid):
                    if (work.name,path,uid) == (op,physical.COMMON_ACTIVE,0):
                        return new_tree
                    if (work.name,path,uid) == (old_id,backup,0):
                        return release
                    raise AssertionError("incorrect prelaunch physical path")
                trees.side_effect = installed_tree
                engine_process.reset_mock()
                executable_proof.reset_mock()
                kernel.reset_mock()
                found.reset_mock()
                receipt = physical.attest_running_bound_cutover_locked(record,
                    config_fd=4,config_digest=base,stage="prelaunch")
                self.assertEqual(receipt,physical.RunningBoundCutoverReceipt(
                    op,root,base,new_tree,release,True,None,None,
                    "native-managed-kernel-prior-quiescent"))
                self.assertEqual(zero.call_count,2)
                self.assertEqual(kernel.call_count,2)
                self.assertEqual(found.call_count,2)
                engine_process.assert_not_called()
                executable_proof.assert_not_called()
                zero.side_effect = RuntimeError("orphan process")
                with self.assertRaisesRegex(RuntimeError,"orphan process"):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="prelaunch")
                zero.side_effect = None
                trees.side_effect = lambda work,path,uid: "7"*64 if path == backup else new_tree
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"BACKUP_CHANGED"):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="prelaunch")
                trees.side_effect = installed_tree
                kernel.side_effect = RuntimeError("foreign IPFW")
                with self.assertRaisesRegex(RuntimeError,"foreign IPFW"):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="prelaunch")
                kernel.side_effect = None
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest="8"*64,stage="prelaunch")
                # Combined physical half borrows the destination writer's
                # P2 scope. It must not call the ordinary unchanged predicate
                # or permit another stage; file proof is in the caller.
                ordinary = dict(record)
                record["found"] = {"schema":1,"kind":journal.FOUND_KIND,
                    "plan_sha256":"9"*64,"sources":list(journal.FOUND_NAMES),"runtime_mode":"1"}
                found.reset_mock()
                locks = stack.enter_context(patch("auto_detect_destination_commit.exclusive_destination_lock",
                    side_effect=AssertionError("nested P2 lock")))
                if not changed:
                    # Equal Config can have a different Found-derived release.
                    check.side_effect = lambda work,owner: {"sha256":{"release":
                        "6"*64 if work.name == op else release}}
                    new_tree = "6"*64
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="prelaunch")
                combined = physical._attest_running_found_prelaunch_locked(record,
                    config_fd=4,config_digest=base)
                self.assertEqual(combined.release_sha256,new_tree)
                self.assertIsNone(combined.running)
                locks.assert_not_called()
                found.assert_not_called()
                # The same observer supplies the full old-owner proof
                # before the joined WAL is allowed to enter activating.
                activating = dict(record)
                record["phase"] = "prepared"
                record.pop("running_predecessor")
                trees.side_effect = lambda work,path,uid: (
                    release if (work.name,path,uid) == (old_id,physical.COMMON_ACTIVE,0)
                    else (_ for _ in ()).throw(AssertionError("wrong prior tree")))
                self.assertEqual(physical._attest_running_found_prepared_locked(
                    record,config_fd=4,config_digest=base),(proof,None))
                locks.assert_not_called()
                found.assert_not_called()
                executable_proof.side_effect = physical.PreviousPhysicalRefused("foreign executable")
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"foreign executable"):
                    physical._attest_running_found_prepared_locked(record,config_fd=4,config_digest=base)
                executable_proof.side_effect = None
                record.clear()
                record.update(activating)
                # Crash before Stop: exact old owner may still be alive.
                # The physical proof must not use the ordinary P2 route
                # or permit an already attributed file write in this scope.
                def intact():
                    return physical._observe_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="rollback-intact",
                        queue_fd=None,found_prelaunch=True)
                self.assertEqual(intact(),proof)
                locks.assert_not_called()
                found.assert_not_called()
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="rollback-intact")
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"OWNER_REQUIRED"):
                    physical._observe_running_bound_cutover_locked(record,
                        config_fd=4,config_digest="8"*64,stage="rollback-intact",
                        queue_fd=None,found_prelaunch=True)
                with patch("neutral_schema3_quiescent_preimage._present",
                           side_effect=lambda path: path == backup):
                    with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"BACKUP_RESIDUE"):
                        intact()
                kernel.side_effect = RuntimeError("foreign IPFW")
                with self.assertRaisesRegex(RuntimeError,"foreign IPFW"):
                    intact()
                kernel.side_effect = None
                engine_process.return_value = replace(running,started="reused")
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"PREIMAGE_CHANGED"):
                    intact()
                engine_process.return_value = running
                record["phase"] = "found-restoring"
                record["found"]["stages"] = {}
                record["found"]["restoring"] = {}
                self.assertEqual(intact(),proof)
                # Any file-write stage requires another recovery proof.
                record["found"]["stages"] = {"youtube":{"state":"ready","pin":{}}}
                with self.assertRaises((physical.PreviousPhysicalRefused,journal.SharedOperationError)):
                    intact()
                record["found"]["stages"] = {}
                record["found"]["post"] = {}
                with self.assertRaises((physical.PreviousPhysicalRefused,journal.SharedOperationError)):
                    intact()
                record["found"] = {k:v for k,v in record["found"].items()
                    if k not in ("post","stages","restoring")}
                record["phase"] = "activating"
                trees.side_effect = installed_tree
                record["phase"] = "found-files-writing"
                record["found"]["stages"] = {}
                self.assertEqual(physical._attest_running_found_prelaunch_locked(record,
                    config_fd=4,config_digest=base),combined)
                record["phase"] = "found-restoring"
                record["found"]["restoring"] = {}
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical._attest_running_found_prelaunch_locked(record,
                        config_fd=4,config_digest=base)
                # A rollback-only observation may still use the exact
                # D15 backup and candidate tree after the original Stop.
                def quiescent():
                    return physical._observe_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="rollback-quiescent",
                        queue_fd=None,found_prelaunch=True)
                self.assertEqual(quiescent(),combined)
                locks.assert_not_called()
                found.assert_not_called()
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="rollback-quiescent")
                zero.side_effect = RuntimeError("orphan process")
                with self.assertRaisesRegex(RuntimeError,"orphan process"):
                    quiescent()
                zero.side_effect = None
                kernel.side_effect = RuntimeError("foreign IPFW")
                with self.assertRaisesRegex(RuntimeError,"foreign IPFW"):
                    quiescent()
                kernel.side_effect = None
                trees.side_effect = lambda work,path,uid: "7"*64 if path == backup else new_tree
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"BACKUP_CHANGED"):
                    quiescent()
                trees.side_effect = installed_tree
                for phase in ("activating", "found-files-writing"):
                    record["phase"] = phase
                    record["found"].pop("restoring",None)
                    if phase == "activating":
                        record["found"].pop("stages",None)
                    else:
                        record["found"]["stages"] = {}
                    self.assertEqual(quiescent(),combined)
                # Candidate rollback accepts only exact complete prior or
                # staged kernel images, with exact candidate owner or zero
                # processes. No generic fallback to the ordinary observer.
                from voice_firewall_transaction import VoiceFirewallError
                record["phase"] = "found-files-written"
                record["found"]["post"] = {name: dict(status="present", device=1,
                    inode=n+2, ctime_ns=3, mtime_ns=4, size=5, sha256="a"*64)
                    for n,name in enumerate(journal.FOUND_NAMES)}
                def candidate_rollback():
                    return physical._observe_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="rollback-candidate",
                        queue_fd=None,found_prelaunch=True)
                with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"LAUNCH_CLAIM_SCOPE"):
                    candidate_rollback()
                record["running_predecessor"] = {**record["running_predecessor"],"found_launch_claimed":True}
                from neutral_schema3_previous_physical import CandidateEngineOnlyToken
                partial = CandidateEngineOnlyToken(running.pid,running.started,running.argv_sha256)
                with patch("voice_firewall_transaction.verify_staged_state") as staged_kernel, \
                     patch.object(physical,"_running_native_engine_only",return_value=partial) as engine_only:
                    for kernel_state in ("prior","staged"):
                        kernel.side_effect = None if kernel_state=="prior" else VoiceFirewallError("not prior")
                        for live in (False,True):
                            with patch("neutral_schema3_quiescent_preimage._present",
                                       side_effect=lambda path: live and path in (physical.CHILD_PID,physical.MONITOR_PID)):
                                observed = candidate_rollback()
                            self.assertEqual(observed.kernel_state,"native-managed-kernel-"+kernel_state)
                            self.assertEqual(observed.running,running if live else None)
                            self.assertEqual(observed.executable_identity,executable if live else None)
                            self.assertEqual(observed.backup_sha256,release)
                        with patch("neutral_schema3_quiescent_preimage._present",
                                   side_effect=lambda path: path == physical.CHILD_PID):
                            observed = candidate_rollback()
                            self.assertEqual((observed.running,observed.executable_identity),(partial,executable))
                            self.assertEqual(observed.kernel_state,"native-managed-kernel-"+kernel_state)
                        engine_only.assert_called()
                    staged_kernel.side_effect = VoiceFirewallError("partial or foreign kernel")
                    with self.assertRaisesRegex(VoiceFirewallError,"partial or foreign"):
                        candidate_rollback()
                    staged_kernel.side_effect = None
                    zero.side_effect = RuntimeError("orphan process")
                    with self.assertRaisesRegex(RuntimeError,"orphan process"):
                        candidate_rollback()
                    zero.side_effect = None
                    with patch("neutral_schema3_quiescent_preimage._present",
                               side_effect=lambda path: path == physical.CHILD_PID):
                        engine_only.side_effect = RuntimeError("unqualified partial owner")
                        with self.assertRaisesRegex(RuntimeError,"unqualified partial owner"):
                            candidate_rollback()
                        engine_only.side_effect = None
                    kernel.side_effect = None
                # Actual joined Config-saving/saved observer: only the
                # independently supplied candidate image can confirm the
                # saved phase, with no ordinary nested P2 acquisition.
                record["running_predecessor"]["activated_sha256"] = "a"*64
                record["phase"] = "found-config-saving"
                def config_observe(stage, digest):
                    return physical._observe_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=digest,stage=stage,
                        queue_fd=None,found_prelaunch=True)
                with patch("voice_firewall_transaction.verify_staged_state") as staged_kernel, \
                     patch("voice_firewall_transaction.plan_postcommit_cleanup") as cleanup:
                    staged_receipt = config_observe("staged",detail["candidate"])
                    self.assertEqual(staged_receipt.kernel_state,"native-managed-kernel-staged")
                    self.assertEqual(staged_receipt.running,running)
                    staged_kernel.assert_called()
                    with self.assertRaises(physical.PreviousPhysicalRefused):
                        config_observe("saved",detail["candidate"])
                    if changed:
                        with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"OWNER_REQUIRED"):
                            config_observe("staged",base)
                    if changed:
                        self.assertEqual(config_observe("rollback-candidate",base).kernel_state,
                            "native-managed-kernel-prior")
                        with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"OWNER_REQUIRED"):
                            config_observe("rollback-candidate",detail["candidate"])
                    else:
                        with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"IMAGE_AMBIGUOUS"):
                            config_observe("rollback-candidate",base)
                    record["phase"] = "found-config-saved"
                    self.assertEqual(config_observe("saved",detail["candidate"]).kernel_state,
                        "native-managed-kernel-saved")
                    cleanup.assert_called()
                    self.assertEqual(config_observe("final",detail["candidate"]).kernel_state,
                        "native-managed-kernel-final")
                    with self.assertRaises(physical.PreviousPhysicalRefused):
                        config_observe("rollback-candidate",base)
                    if changed:
                        with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"OWNER_REQUIRED"):
                            config_observe("final",base)
                locks.assert_not_called(); found.assert_not_called()
                record["running_predecessor"] = {k:v for k,v in record["running_predecessor"].items()
                    if k not in ("found_launch_claimed","activated_sha256")}
                record["found"].pop("post")
                # A physically restored predecessor may have a new PID.
                # Require the old sealed tree, base Config and old IPFW,
                # including absence of candidate-only tables. Found file
                # restoration is a separate proof in the caller's P2 scope.
                record["phase"] = "found-restoring"
                stage_pin = {"device":1,"inode":2,"mtime_ns":3,"size":4,"sha256":"a"*64}
                record["found"]["stages"] = {"youtube":{"state":"installed","pin":stage_pin}}
                record["found"]["restoring"] = {"youtube":{**stage_pin,"inode":5}}
                trees.side_effect = lambda work,path,uid: (
                    release if (work.name,path,uid) == (old_id,physical.COMMON_ACTIVE,0)
                    else (_ for _ in ()).throw(AssertionError("wrong restored tree")))
                replacement = replace(running,pid=201,started="replacement",monitor_pid=202)
                engine_process.return_value = replacement
                expected_restored = replace(proof,running=replacement)
                old_manifest = {**manifest,"tables":{"old":[]}}
                new_manifest = {**manifest,"tables":{"candidate":[]}}
                with patch("voice_ipfw_adapter.shared_release_manifest",
                           side_effect=lambda path: old_manifest if path.parent.name == old_id else new_manifest):
                    def restored():
                        return physical._observe_running_bound_cutover_locked(record,
                            config_fd=4,config_digest=base,stage="rollback-restored",
                            queue_fd=None,found_prelaunch=True)
                    self.assertEqual(restored(),expected_restored)
                    self.assertEqual(kernel.call_args.args[1:],(old_manifest,new_manifest))
                    locks.assert_not_called()
                    found.assert_not_called()
                    with self.assertRaises(physical.PreviousPhysicalRefused):
                        physical.attest_running_bound_cutover_locked(record,
                            config_fd=4,config_digest=base,stage="rollback-restored")
                    with patch("neutral_schema3_quiescent_preimage._present",
                               side_effect=lambda path: path == backup):
                        with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"BACKUP_RESIDUE"):
                            restored()
                    with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"OWNER_REQUIRED"):
                        physical._observe_running_bound_cutover_locked(record,
                            config_fd=4,config_digest="8"*64,stage="rollback-restored",
                            queue_fd=None,found_prelaunch=True)
                    kernel.side_effect = RuntimeError("candidate table residue")
                    with self.assertRaisesRegex(RuntimeError,"candidate table residue"):
                        restored()
                    kernel.side_effect = None
                    engine_process.side_effect = [replacement,replace(replacement,started="changed")]
                    with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"WITNESS_CHANGED"):
                        restored()
                    engine_process.side_effect = None
                    trees.side_effect = None
                    trees.return_value = "7"*64
                    with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"PREIMAGE_CHANGED"):
                        restored()
                    trees.return_value = release
                    record["phase"] = "found-files-writing"
                    record["found"].pop("restoring")
                    with self.assertRaisesRegex(physical.PreviousPhysicalRefused,"SCOPE_REQUIRED"):
                        restored()
                engine_process.return_value = running
                record.clear()
                record.update(ordinary)
                check.side_effect = None
                locks.side_effect = lambda *a: nullcontext()
                # A changed P1 preimage remains a hard refusal, not a fallback.
                trees.side_effect = None
                found.side_effect = physical.PreviousPhysicalRefused("changed source")
                with self.assertRaises(physical.PreviousPhysicalRefused):
                    physical.attest_running_bound_cutover_locked(record,
                        config_fd=4,config_digest=base,stage="before")

    def test_s13_running_cutover_joins_original_actuator_once(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import subprocess
        import shared_apply_operation as journal
        import neutral_schema3_previous_physical as physical
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken, RunningBoundCutoverReceipt)
        op, old_id = "a" * 32, "b" * 32
        base, candidate, root, old_root = (c * 64 for c in "cdef")
        prior = {"id": old_id, "page": "strategies", "base": "1" * 64,
                 "candidate": base, "changed_fields": ["strategy.trafficargs"]}
        detail = {"id": op, "page": "strategies", "base": base,
                  "candidate": candidate, "changed_fields": ["strategy.trafficargs"]}
        def pin(d, r):
            return {"schema": 1, "generation": d["id"], "root_sha256": r,
                    "seal_sha256": "2" * 64, "candidate_sha256": d["candidate"]}
        initial = {"schema": 1, "phase": "prepared", "detail": detail, "previous": prior,
                   "manifest": pin(detail, root), "previous_manifest": pin(prior, old_root)}
        old = LockedRunningPredecessor(op, old_id, old_root, base, "3" * 64,
            PriorRunningToken(101, "old", 102, "monitor", "4" * 64), None,
            executable_identity=(1, 2, 33261, 0, 0, 1, 100, 4, 5, "5" * 64))
        record = {**initial, "phase": "activating",
                  "running_predecessor": journal._running_predecessor_pin(initial, old)}
        for case in ("restart", "off", "preimage-drift", "rollback", "uncertain", "receipt-drift"):
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                enabled = case != "off"
                running = PriorRunningToken(201, "new", 202, "new-monitor", "6" * 64) if enabled else None
                receipt = RunningBoundCutoverReceipt(op, root, base, "7" * 64,
                    old.release_sha256, enabled, running,
                    old.executable_identity if enabled else None, "native-managed-kernel-staged")
                store = SharedApplyOperation(Path(folder) / "journal")
                store._persist_record(record)
                stack.enter_context(patch.object(journal, "SharedApplyOperation", return_value=store))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    return_value=json.dumps({"service":{"enabled":enabled}}).encode()))
                def observe(record, *, config_fd, config_digest, stage):
                    self.assertEqual(config_fd, 4)
                    self.assertEqual(config_digest, base)
                    if stage == "before":
                        return replace(old, running=replace(old.running,pid=103)) if case == "preimage-drift" else old
                    if stage == "restored":
                        if case == "uncertain":
                            raise physical.PreviousPhysicalRefused("uncertain")
                        return old
                    return receipt
                attested = stack.enter_context(patch.object(physical,
                    "attest_running_bound_cutover_locked", side_effect=observe))
                def activate(command, **kw):
                    self.assertEqual(command[-4:], ("shared-apply-running-bound-physical", op,
                                                    candidate, "1" if enabled else "0"))
                    self.assertEqual(kw["pass_fds"], (9,4))
                    self.assertEqual(store.read(), record)
                    if case == "receipt-drift":
                        attested.side_effect = lambda *a, **k: replace(receipt, release_sha256="8" * 64)
                        return subprocess.CompletedProcess(command, 0, b"wrong\n")
                    return subprocess.CompletedProcess(command,
                        70 if case in ("rollback", "uncertain") else 0,
                        b"" if case in ("rollback", "uncertain") else b"running-bound-physical=activated\n")
                joined = stack.enter_context(patch(
                    "neutral_schema3_quiescent_preimage._run_bound_restore_joined", side_effect=activate))
                def run():
                    return gate.native_install_running_bound_locked(record, preimage=old,
                        config_fd=4, config_digest=base)
                if case in ("restart","off"):
                    result, actual = run()
                    self.assertEqual(actual, receipt)
                    self.assertEqual(result["phase"], "activated")
                    self.assertIn("activated_sha256", result["running_predecessor"])
                    self.assertEqual(store.read(), result)
                    with self.assertRaises(SharedOperationError):
                        store._advance_bound_ordinary("config-saved", result, lambda: True)
                else:
                    with self.assertRaises(OriginalSourceGateRefused) as refused:
                        run()
                    if case == "rollback":
                        self.assertEqual(str(refused.exception),"S13_RUNNING_INSTALL_OLD_RUNTIME_ATTESTED")
                    self.assertEqual(store.read(), record)
                self.assertEqual(joined.call_count, 0 if case == "preimage-drift" else 1)

    def test_s13_running_config_commit_only_after_saved_proof(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import shared_apply_operation as journal
        import neutral_schema3_previous_physical as physical
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken, RunningBoundCutoverReceipt)
        op, old_id = "a" * 32, "b" * 32
        base, candidate, root, old_root, plan = (c * 64 for c in "cdef1")
        prior = {"id": old_id, "page": "strategies", "base": "2" * 64,
                 "candidate": base, "changed_fields": ["strategy.trafficargs"]}
        detail = {"id": op, "page": "strategies", "base": base,
                  "candidate": candidate, "changed_fields": ["strategy.trafficargs"]}
        def pin(d, r):
            return {"schema": 1, "generation": d["id"], "root_sha256": r,
                    "seal_sha256": "3" * 64, "candidate_sha256": d["candidate"]}
        before = {"schema": 1, "phase": "prepared", "detail": detail, "previous": prior,
                  "manifest": pin(detail, root), "previous_manifest": pin(prior, old_root)}
        old = LockedRunningPredecessor(op, old_id, old_root, base, "4" * 64,
            PriorRunningToken(101,"old",102,"monitor","5" * 64), None,
            executable_identity=(1,2,33261,0,0,1,100,4,5,"6" * 64))
        saved = journal._config_observation_witness(detail, plan, candidate)
        pre = journal._config_save_witness(detail, plan)
        manifest = {"rule_base":19000,"rule_max":19099,"rules":{},"tables":{}}
        for case in ("restart", "off", "resume", "foreign", "pid-drift", "cleanup-fail"):
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                enabled = case != "off"
                receipt = RunningBoundCutoverReceipt(op, root, base, "7" * 64, old.release_sha256,
                    enabled, PriorRunningToken(201,"new",202,"monitor","8"*64) if enabled else None,
                    old.executable_identity if enabled else None, "native-managed-kernel-staged")
                record = {**before, "phase":"activated","running_predecessor":{
                    **journal._running_predecessor_pin(before, old),
                    "activated_sha256":gate._managed_handoff_digest(receipt)}}
                if case == "resume":
                    record["phase"] = "config-saved"
                store = SharedApplyOperation(Path(folder)/"journal")
                store._persist_record(record)
                stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                stack.enter_context(patch("shared_apply_seal.verify_seal",return_value={"sha256":{"plan.json":plan}}))
                stack.enter_context(patch("voice_ipfw_adapter.shared_release_manifest",return_value=manifest))
                stack.enter_context(patch("voice_ipfw_adapter.FreeBSDIPFWAdapter"))
                def observe(current, *, config_fd, config_digest, stage):
                    self.assertEqual(store.read(),current)
                    if case == "pid-drift":
                        return replace(receipt,running=replace(receipt.running,pid=999))
                    return replace(receipt,kernel_state="native-managed-kernel-"+stage)
                # staged/saved/final are independent native observations.
                stack.enter_context(patch.object(physical,"attest_running_bound_cutover_locked",side_effect=observe))
                def cleanup(*args):
                    self.assertEqual(store.read()["phase"],"config-saved")
                    if case == "cleanup-fail":
                        raise RuntimeError("interrupted cleanup")
                clear = stack.enter_context(patch("voice_firewall_transaction.cleanup_committed",side_effect=cleanup))
                if case not in ("resume","pid-drift"):
                    self.assertEqual(gate.native_checkpoint_running_bound_config_fd9(
                        op,pre,config_fd=4,saved=False),record)
                    clear.assert_not_called()
                # Use a real file descriptor for the original fsync seam.
                with open(Path(folder)/"config","w+b") as config:
                    fd = config.fileno()
                    if fd == 9:
                        self.fail("unexpected FD9 test descriptor")
                    if case in ("foreign","pid-drift","cleanup-fail"):
                        with self.assertRaises((OriginalSourceGateRefused,RuntimeError)):
                            gate.native_checkpoint_running_bound_config_fd9(op,
                                "0"*64 if case=="foreign" else saved,config_fd=fd,saved=True)
                        self.assertEqual(store.read()["phase"],
                            "config-saved" if case=="cleanup-fail" else "activated")
                    else:
                        result = gate.native_checkpoint_running_bound_config_fd9(op,saved,
                            config_fd=fd,saved=True)
                        self.assertEqual(result,{**before,"phase":"committed"})
                        self.assertEqual(store.read(),result)
                self.assertEqual(clear.call_count,0 if case in ("foreign","pid-drift") else 1)

    def test_s13_running_recovery_keeps_original_running_owner(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        import subprocess
        import shared_apply_operation as journal
        import neutral_schema3_previous_physical as physical
        import neutral_schema3_quiescent_preimage as cold
        from neutral_schema3_previous_physical import (
            LockedRunningPredecessor, PriorRunningToken, RunningBoundCutoverReceipt)
        op, old_id = "a" * 32, "b" * 32
        base, candidate, root, old_root, plan = (c * 64 for c in "cdef1")
        prior = {"id": old_id, "page": "strategies", "base": "2" * 64,
                 "candidate": base, "changed_fields": ["strategy.trafficargs"]}
        detail = {"id": op, "page": "strategies", "base": base,
                  "candidate": candidate, "changed_fields": ["strategy.trafficargs"]}
        def pin(d, r):
            return {"schema": 1, "generation": d["id"], "root_sha256": r,
                    "seal_sha256": "3" * 64, "candidate_sha256": d["candidate"]}
        before = {"schema": 1, "phase":"prepared", "detail":detail, "previous":prior,
                  "manifest":pin(detail,root), "previous_manifest":pin(prior,old_root)}
        old = LockedRunningPredecessor(op, old_id, old_root, base, "4"*64,
            PriorRunningToken(101,"old",102,"monitor","5"*64), None,
            executable_identity=(1,2,33261,0,0,1,100,4,5,"6"*64))
        restored = replace(old, running=replace(old.running,pid=301))
        for case in ("pristine","auto-restored","restart","off","foreign","staged-drift",
                     "restore-fail","cold-gap","saved","saved-base","save-unproven",
                     "cold-base","cold-saved","cold-config-saved","cold-restore-fail",
                     "equal-pristine","equal-activated","equal-cold-activating",
                     "equal-cold-activated","equal-cold-config-saved","equal-tree-drift"):
            with self.subTest(case=case), TemporaryDirectory() as folder, ExitStack() as stack:
                equal = case.startswith("equal-")
                case_detail = {**detail, "candidate":base,"changed_fields":[]} if equal else detail
                case_before = {**before, "detail":case_detail, "manifest":pin(case_detail,root)}
                enabled = case != "off"
                receipt = RunningBoundCutoverReceipt(op,root,base,old.release_sha256 if equal else "7"*64,old.release_sha256,
                    enabled,PriorRunningToken(201,"new",202,"monitor","8"*64) if enabled else None,
                    old.executable_identity if enabled else None,"native-managed-kernel-staged")
                record = {**case_before,"phase":"activating","running_predecessor":
                          journal._running_predecessor_pin(case_before,old)}
                if case not in ("pristine","auto-restored","cold-gap","save-unproven",
                                "equal-pristine","equal-cold-activating"):
                    record["phase"] = "config-saved" if case in ("saved-base","cold-config-saved","equal-cold-config-saved") else "activated"
                    record["running_predecessor"]["activated_sha256"] = gate._managed_handoff_digest(receipt)
                store = SharedApplyOperation(Path(folder)/"journal")
                store._persist_record(record)
                stack.enter_context(patch.object(gate.sys,"platform","freebsd15"))
                stack.enter_context(patch.object(gate.os,"geteuid",return_value=0))
                stack.enter_context(patch.object(journal,"SharedApplyOperation",return_value=store))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
                from contextlib import redirect_stdout
                from io import StringIO
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(journal.main(["shared_apply_operation.py", "inspect"]), 0)
                self.assertEqual(output.getvalue(), "running-" + record["phase"] +
                    " " + op + " strategies " + old_id + " strategies\n")
                self.assertFalse(journal.native_lifecycle_gate(root=store.root)["safe_to_mutate"])
                stack.enter_context(patch("shared_apply_seal.verify_seal",side_effect=lambda path, owner: {
                    "sha256":{"plan.json":plan,"release":
                    "9"*64 if case == "equal-tree-drift" and path.name == op else old.release_sha256}}))
                stack.enter_context(patch.object(gate,"verify_seal",side_effect=lambda path, owner: {
                    "sha256":{"plan.json":plan,"release":
                    "9"*64 if case == "equal-tree-drift" and path.name == op else old.release_sha256}}))
                stack.enter_context(patch.object(gate,"_read",return_value=b'{"capture":{"wan":"tun0"}}'))
                stack.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked",return_value="tun0"))
                state = [case in ("pristine","auto-restored","equal-pristine")]
                def observe(current, *, config_fd, config_digest, stage):
                    self.assertEqual(store.read(),current)
                    if stage == "restored":
                        if not state[0]:
                            raise physical.PreviousPhysicalRefused("old not running")
                        return old if case in ("pristine","equal-pristine") else restored
                    self.assertEqual(stage,"staged")
                    return replace(receipt,release_sha256="9"*64) if case=="staged-drift" else receipt
                stack.enter_context(patch.object(physical,"attest_running_bound_cutover_locked",side_effect=observe))
                def activate(command, **kw):
                    self.assertEqual(command[-3], "shared-apply-running-bound-restore-physical")
                    self.assertEqual(kw["pass_fds"][0],9)
                    self.assertEqual(store.read(),record)
                    if case=="restore-fail":
                        return subprocess.CompletedProcess(command,70,b"")
                    state[0]=True
                    return subprocess.CompletedProcess(command,0,b"running-bound-physical=restored\n")
                joined=stack.enter_context(patch("neutral_schema3_quiescent_preimage._run_bound_restore_joined",side_effect=activate))
                saved=stack.enter_context(patch.object(gate,"native_checkpoint_running_bound_config_fd9",
                    return_value={**case_before,"phase":"committed"}))
                cold_cases = ("cold-base","cold-saved","cold-config-saved","cold-restore-fail",
                              "equal-cold-activating","equal-cold-activated","equal-cold-config-saved")
                def cold_observe(current, *, restored, config_fd, config_digest, running_cold):
                    self.assertTrue(running_cold)
                    self.assertEqual(store.read(), current)
                    if case not in cold_cases:
                        raise cold.QuiescentPreimageRefused("not an empty cold image")
                    if restored:
                        self.assertIn(case, ("cold-base","equal-cold-activating"))
                cold_probe = stack.enter_context(patch.object(cold,"attest_inert_bound_cold_recovery",
                    side_effect=cold_observe))
                parked = stack.enter_context(patch.object(cold,"_restore_bound_parked_cold_locked",
                    return_value=False))
                installed = stack.enter_context(patch.object(cold,"_restore_bound_installed_cold_locked",
                    side_effect=cold.QuiescentPreimageRefused("uncertain restore")
                        if case == "cold-restore-fail" else None, return_value=True))
                remove = stack.enter_context(patch.object(cold,"_retire_running_rollback_residue_locked"))
                image = candidate if case in ("saved","save-unproven","cold-saved","cold-config-saved") else base
                witness = journal._config_observation_witness(case_detail,plan,image)
                if case=="foreign":
                    witness="0"*64
                with open(Path(folder)/"config","w+b") as config:
                    fd=config.fileno()
                    if case in ("foreign","staged-drift","restore-fail","cold-gap","saved-base","save-unproven",
                                "cold-restore-fail","equal-tree-drift"):
                        with self.assertRaises((OriginalSourceGateRefused,RuntimeError,ValueError)):
                            gate.native_finish_running_bound_recovery_locked(op,witness,config_fd=fd)
                        self.assertEqual(store.read(),record)
                    elif case in ("saved","cold-saved","cold-config-saved","equal-activated",
                                  "equal-cold-activated","equal-cold-config-saved"):
                        self.assertEqual(gate.native_finish_running_bound_recovery_locked(
                            op,witness,config_fd=fd),{**case_before,"phase":"committed"})
                        if case not in ("saved","equal-activated"):
                            self.assertEqual(store.read(),{**case_before,"phase":"committed"})
                    else:
                        result=gate.native_finish_running_bound_recovery_locked(op,witness,config_fd=fd)
                        self.assertEqual(result,{**case_before,"phase":"restored"})
                        self.assertEqual(store.read(),result)
                        self.assertEqual(journal.committed_owner(result),prior)
                        self.assertTrue(journal.restored_inert_owner(result))
                        self.assertFalse(journal.restored_linked_start_owner(result))
                        self.assertEqual(store.clear_runtime_exit(old_id),result)
                        self.assertEqual(store.read(),result)
                        with self.assertRaises(journal.SharedOperationError):
                            store.clear_runtime_exit(op)
                        self.assertFalse(journal.restored_inert_owner(
                            {**result, "detail": {**case_detail, "base": "9"*64}}))
                self.assertEqual(joined.call_count,1 if case in ("restart","off","restore-fail") else 0)
                self.assertEqual(saved.call_count,1 if case in ("saved","equal-activated") else 0)
                self.assertEqual(parked.call_count,1 if case in ("cold-base","cold-restore-fail","equal-cold-activating") else 0)
                self.assertEqual(installed.call_count,parked.call_count)
                self.assertEqual(remove.call_count,1 if case in ("cold-base","equal-cold-activating") else 0)
                if case in cold_cases:
                    self.assertGreaterEqual(cold_probe.call_count,2)

    def test_s13_running_recovery_dispatch_exact_receipt(self):
        """Actual original shell dispatch; fake ONLY the native child seams."""
        import subprocess
        from tempfile import TemporaryDirectory
        import os
        source = (Path(gate.__file__).parent.parent / "zapret_service.sh").read_text()
        start = source.index("\nshared_apply_recover_running_service()\n")
        end = source.index("\n# The managed-file recovery", start)
        functions = source[start:end]
        driver = r'''
shared_apply_inspect_service() {
    if [ -f "$TEST_DONE" ]; then printf '%s\n' "$FINAL"; else printf '%s\n' "$PENDING"; fi
}
shared_apply_native_config() {
    case "$1" in
        running-bound-recover)
            [ "$2:$3" = "$NEW:$NEW_PAGE" ] || return 69
            printf '%s\n' recover >> "$TEST_TRACE"
            [ "$CASE" != php-refused ] || return 69
            : > "$TEST_DONE"
            printf '%s\n' "$REPLY" ;;
        saved)
            [ "$2:$3" = "$SELECTED:$SELECTED_PAGE" ] || return 69
            printf '%s\n' saved >> "$TEST_TRACE"
            printf '{"result":"committed","snapshot":"%064d","enabled":"%s"}\n' 0 "$ENABLED" ;;
        *) return 69 ;;
    esac
}
shared_apply_json_field() { cat >/dev/null; printf '%s\n' "$ENABLED"; }
shared_apply_boot_service() {
    [ "$1:$2" = "$FINAL:start" ] || return 69
    printf '%s\n' boot >> "$TEST_TRACE"
}
preflight_shared_apply_journal() {
    [ "$1:$2:$3" = "common-bound-inert-stop:$SELECTED:$SELECTED_PAGE" ] || return 69
    printf '%s\n' inert-stop >> "$TEST_TRACE"
    printf '%s\n' bound-inert-stop=stopped
}
shared_apply_status_observe_service() { printf '%s\n' stopped; }
shared_apply_resume_running_service "$PENDING" "$VERB"
'''
        old, new = "b"*32, "a"*32
        for case, phase, result, enabled, verb, rc, trace in (
                ("old-warm-or-cold", "activating", "restored", "1", "start", 0, ["recover","saved","boot"]),
                ("saved-on", "config-saved", "committed", "1", "start", 0, ["recover","saved","boot"]),
                ("saved-off", "activated", "committed", "0", "reconfigure", 0, ["recover","saved","inert-stop","saved"]),
                ("off-not-started", "activated", "committed", "0", "start", 69, ["recover","saved","inert-stop","saved"]),
                ("php-refused", "activated", "restored", "1", "start", 70, ["recover"]),
                ("impossible-restored", "config-saved", "restored", "1", "start", 70, ["recover"]),
                ("impossible-committed", "activating", "committed", "1", "start", 70, ["recover"]),
                ("wrong-receipt", "activated", "foreign", "1", "start", 70, ["recover"]),
                ("wrong-owner", "activated", "committed", "1", "start", 70, ["recover"]),
                ("voice-restored", "activating", "restored", "1", "start", 0, ["recover","saved","boot"]),
                ("voice-committed", "config-saved", "committed", "1", "start", 0, ["recover","saved","boot"]),
                ("voice-to-strategies", "activated", "restored", "1", "start", 0, ["recover","saved","boot"]),
                ("voice-repeat", "activated", "committed", "1", "start", 0, ["recover","saved","boot"]),
                ("voice-wrong-owner-page", "activated", "committed", "1", "start", 70, ["recover"])):
            with self.subTest(case=case), TemporaryDirectory() as folder:
                new_page = "voice" if case.startswith("voice-") and case != "voice-to-strategies" else "strategies"
                old_page = "voice" if case in ("voice-to-strategies","voice-repeat") else "strategies"
                selected = old if result == "restored" else new
                selected_page = old_page if result == "restored" else new_page
                final = old if case == "wrong-owner" else selected
                final_page = "strategies" if case == "voice-wrong-owner-page" else selected_page
                env = {**os.environ, "CASE":case, "NEW":new, "SELECTED":selected,
                    "NEW_PAGE":new_page, "SELECTED_PAGE":selected_page,
                    "PENDING":"running-" + phase + " " + new + " " + new_page + " " + old + " " + old_page,
                    "FINAL":"committed " + final + " " + final_page,
                    "REPLY":json.dumps({"result":result,"id":new}, separators=(",",":")),
                    "ENABLED":enabled, "VERB":verb,
                    "TEST_DONE":str(Path(folder)/"done"), "TEST_TRACE":str(Path(folder)/"trace")}
                actual = subprocess.run(["/bin/sh"], input=functions+driver, env=env,
                    text=True, capture_output=True, timeout=10)
                self.assertEqual(actual.returncode,rc,actual.stderr)
                self.assertEqual((Path(folder)/"trace").read_text().splitlines(),trace)

    def test_cli_entry_uses_canonical_module_for_exact_root_receipt_type(self):
        import runpy
        from unittest.mock import patch
        from neutral_root_stage import attest_prepared_source_root

        def cli():
            from neutral_shared_apply_source_gate import SourceGateReceipt
            # The compiler imports that exact class, not a structural lookalike.
            self.assertIs(SourceGateReceipt, gate.SourceGateReceipt)
            self.assertEqual(attest_prepared_source_root.__module__, "neutral_root_stage")
            return 23

        with patch.object(gate, "main", side_effect=cli) as entry:
            with self.assertRaises(SystemExit) as exited:
                runpy.run_path(str(Path(gate.__file__)), run_name="__main__")
            self.assertEqual(exited.exception.code, 23)
            entry.assert_called_once_with()

    def test_first_auto_gui_only_dispatches_exact_first_enabled_owner(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        op, base, candidate = "a" * 32, "b" * 64, "c" * 64
        record = {"phase": "prepared", "detail": {"id": op, "page": "strategies",
                  "base": base, "candidate": candidate,
                  "changed_fields": ["general.enabled", "hostlist.mode"]}}
        source = gate.SourceGateReceipt("auto", "f" * 64, (), generation=op,
            original_seal_sha256="e" * 64, requested_enabled=True)
        committed = {**record, "phase": "committed", "manifest": {"schema": 2},
                     "first_running_sha256": "1" * 64, "first_pretraffic_sha256": "2" * 64}
        store = Mock(read=Mock(return_value=record))
        def dispatch(*args):
            store.read.return_value = committed
            return "first-enabled-committed", committed, source, None
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            decode = stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"auto"}))
            fresh = stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=source))
            run = stack.enter_context(patch.object(gate, "native_coordinate_original_prepared_fd9",
                side_effect=dispatch))
            def call(digest=candidate):
                return gate.native_first_auto_gui_handoff_fd9(op, b"original", digest)
            for invalid in ({**record, "previous": {}}, {**record, "found": {}},
                            {**record, "manifest": {}}, {**record, "phase": "committed"},
                            {**record, "detail": {**record["detail"], "page": "voice"}},
                            {**record, "detail": {**record["detail"], "changed_fields": ["hostlist.mode"]}}):
                store.read.return_value = invalid
                with self.assertRaises(OriginalSourceGateRefused):
                    call()
            store.read.return_value = record
            with self.assertRaises(OriginalSourceGateRefused):
                call("0" * 64)
            decode.return_value = {"mode": b"list"}
            with self.assertRaises(OriginalSourceGateRefused):
                call()
            decode.return_value = {"mode": b"auto"}
            fresh.return_value = replace(source, requested_enabled=False)
            with self.assertRaises(OriginalSourceGateRefused):
                call()
            run.assert_not_called()
            fresh.return_value = source
            self.assertIsNone(call())
            run.assert_called_once_with(op, b"original")
            store.read.return_value = record
            run.reset_mock()
            run.side_effect = RuntimeError("uncertain")
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                call()
            run.assert_called_once()

    def test_original_prepared_first_enabled_has_one_start_and_no_fallback(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_schema3_quiescent_preimage import QuiescentPreimage

        op, base, candidate = "a" * 32, "b" * 64, "c" * 64
        root, seal = "d" * 64, "e" * 64
        before = {"phase": "prepared", "detail": {"id": op, "page": "strategies",
                  "base": base, "candidate": candidate, "changed_fields": ["general.enabled"]},
                  "manifest": {"schema": 1, "root_sha256": root, "seal_sha256": seal}}
        committed = {**before, "phase": "committed", "first_running_sha256": "1" * 64}
        preimage = QuiescentPreimage(op, root, None, None, base, candidate, "tun0",
            "first-install-empty", "native-kernel-absent", "no-prior-data")
        source = gate.SourceGateReceipt("list", "f" * 64, (), generation=op,
            original_seal_sha256=seal, requested_enabled=True)
        semantic = gate.OriginalSemanticReceipt(op, None, root, None,
            gate.EffectiveDecision("RESTART_REQUIRED", (), ()), preimage,
            lifecycle_proposal="START")
        store = Mock(read=Mock(return_value=before))

        def install(*args, **kw):
            self.assertEqual(kw, {"source": source, "semantic": semantic})
            store.read.return_value = committed
            return committed

        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
            stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=source))
            stack.enter_context(patch.object(gate, "native_plan_original_prepared_fd9",
                return_value=semantic))
            managed = stack.enter_context(patch.object(gate, "native_run_managed_apply_fd9"))
            disabled = stack.enter_context(patch.object(gate, "native_run_first_disabled_apply_fd9"))
            enabled = stack.enter_context(patch.object(gate, "native_run_first_enabled_apply_fd9",
                side_effect=install))
            self.assertEqual(gate.native_coordinate_original_prepared_fd9(op, b"source"),
                ("first-enabled-committed", committed, source, semantic))
            enabled.assert_called_once()
            disabled.assert_not_called()
            managed.assert_not_called()
            store.read.return_value = before
            enabled.reset_mock()
            enabled.side_effect = RuntimeError("uncertain")
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                gate.native_coordinate_original_prepared_fd9(op, b"source")
            enabled.assert_called_once()
            disabled.assert_not_called()
            managed.assert_not_called()


    def test_original_prepared_dispatch_uses_only_first_disabled_save_owner(self):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_schema3_quiescent_preimage import QuiescentPreimage

        op, base, candidate = "a" * 32, "b" * 64, "c" * 64
        root, seal = "d" * 64, "e" * 64
        before = {"phase": "prepared", "detail": {"id": op, "page": "voice",
                  "base": base, "candidate": candidate, "changed_fields": ["general.enabled"]},
                  "manifest": {"schema": 1, "root_sha256": root, "seal_sha256": seal}}
        committed = {**before, "phase": "committed"}
        preimage = QuiescentPreimage(op, root, None, None, base, candidate, None,
            "first-install-empty", "native-kernel-absent", "no-prior-data")
        source = gate.SourceGateReceipt("list", "f" * 64, (), generation=op,
            original_seal_sha256=seal, requested_enabled=False)
        semantic = gate.OriginalSemanticReceipt(op, None, root, None,
            gate.EffectiveDecision("RESTART_REQUIRED", (), ()), preimage,
            lifecycle_proposal="SAVE_ONLY")
        store = Mock(read=Mock(return_value=before))
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
            stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=source))
            stack.enter_context(patch.object(gate, "native_plan_original_prepared_fd9",
                return_value=semantic))
            managed = stack.enter_context(patch.object(gate, "native_run_managed_apply_fd9"))
            first = stack.enter_context(patch.object(gate, "native_run_first_disabled_apply_fd9",
                side_effect=lambda *a, **kw: (setattr(store.read, "return_value", committed) or committed)))
            self.assertEqual(gate.native_coordinate_original_prepared_fd9(op, b"source"),
                ("first-disabled-committed", committed, source, semantic))
            managed.assert_not_called()
            first.assert_called_once()
            first.reset_mock()
            store.read.return_value = before
            stack.enter_context(patch.object(gate, "native_run_first_disabled_apply_fd9",
                side_effect=RuntimeError("uncertain")))
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                gate.native_coordinate_original_prepared_fd9(op, b"source")
            managed.assert_not_called()


    def test_s10_prepared_dispatch_joins_managed_route_without_lifecycle_fallback(self):
        for inactive in (False, True):
            with self.subTest(inactive=inactive):
                self._s10_prepared_dispatch_joins_managed_route_without_lifecycle_fallback(inactive)

    def _s10_prepared_dispatch_joins_managed_route_without_lifecycle_fallback(self, inactive):
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import CompletePriorPreimage
        from neutral_schema3_quiescent_preimage import QuiescentPreimage

        op, old_id = "a" * 32, "b" * 32
        base, candidate, seal, root, old_root = (c * 64 for c in "cdef1")
        old = EffectiveSnapshot("2" * 64, "3" * 64,
                                (("hostlist-youtube.txt", "4" * 64),), (), 0)
        if inactive:
            old = replace(old, linked=(), unlinked=old.linked)
            new = replace(old, unlinked=(("hostlist-youtube.txt", "5" * 64),))
        else:
            new = replace(old, linked=(("hostlist-youtube.txt", "5" * 64),))
        source = gate.SourceGateReceipt("list", "6" * 64, (),
            generation=op, original_seal_sha256=seal, effective=new, requested_enabled=True)
        physical = CompletePriorPreimage(op, root, old_id, "7" * 64, "7" * 64,
            base, "tun0", 5432, "birth", 6543, "monitor-birth", "8" * 64)
        semantic = gate.OriginalSemanticReceipt(op, old_id, root, old_root,
            gate._ordinary_effective_decision((old, True), (new, True)), physical,
            lifecycle_proposal="SAVE_ONLY" if inactive else "RELOAD")
        bound = {"phase": "prepared", "detail": {"id": op, "base": base,
                 "candidate": candidate, "page": "strategies",
                 "changed_fields": ["hostlist.youtubedomains"]},
                 "previous": {"id": old_id, "candidate": base},
                 "manifest": {"schema": 1, "root_sha256": root, "seal_sha256": seal},
                 "previous_manifest": {"schema": 1, "root_sha256": old_root}}
        unbound = {k: v for k, v in bound.items() if k != "manifest"}
        committed = {**bound, "phase": "committed"}
        raw = b"original"
        store = Mock(read=Mock(return_value=unbound))

        def bind(*args):
            store.read.return_value = bound
            return source, None

        def managed(*args, **kw):
            self.assertEqual(store.read(), bound)
            self.assertEqual(kw, {"source": source, "semantic": semantic})
            store.read.return_value = committed
            return committed

        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
            binding = stack.enter_context(patch.object(gate, "native_bind_original_prepared_fd9",
                side_effect=bind))
            fresh = stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=source))
            plan = stack.enter_context(patch.object(gate, "native_plan_original_prepared_fd9",
                return_value=semantic))
            run = stack.enter_context(patch.object(gate, "native_run_managed_apply_fd9",
                side_effect=managed))
            promote = stack.enter_context(patch.object(gate, "native_begin_quiescent_bound_promotion_fd9"))

            def dispatch():
                return gate.native_coordinate_original_prepared_fd9(op, raw)

            self.assertEqual(dispatch(), ("managed-committed", committed, source, semantic))
            binding.assert_called_once_with(op, raw)
            fresh.assert_not_called()
            store.read.return_value = bound
            self.assertEqual(dispatch()[0], "managed-committed")
            fresh.assert_called_once_with(op, raw, None, bound_record=bound)

            store.read.return_value = bound
            run.reset_mock()
            plan.return_value = replace(semantic, lifecycle_proposal="RESTART")
            self.assertEqual(dispatch()[0:2], ("lifecycle-executor-required", bound))
            run.assert_not_called()
            plan.return_value = replace(semantic, candidate_root_sha256="0" * 64)
            with self.assertRaises(OriginalSourceGateRefused):
                dispatch()
            run.assert_not_called()
            plan.return_value = semantic
            run.side_effect = RuntimeError("uncertain")
            with self.assertRaisesRegex(RuntimeError, "uncertain"):
                dispatch()
            run.assert_called_once()
            promote.assert_not_called()
            self.assertEqual(store.read(), bound)

    def test_s10_managed_handoff_joins_original_config_owner_and_refuses_drift(self):
        for inactive in (False, True):
            with self.subTest(inactive=inactive):
                self._s10_managed_handoff_joins_original_config_owner_and_refuses_drift(inactive)

    def _s10_managed_handoff_joins_original_config_owner_and_refuses_drift(self, inactive):
        from contextlib import ExitStack
        import io
        import subprocess
        import json
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_schema3_previous_physical import CompletePriorPreimage
        from shared_apply_operation import _config_save_witness

        op, old_id = "a" * 32, "b" * 32
        base, candidate, seal, root, old_root = (c * 64 for c in "cdef1")
        old = EffectiveSnapshot("2" * 64, "3" * 64,
                                (("hostlist-youtube.txt", "4" * 64),), (), 0)
        if inactive:
            old = replace(old, linked=(), unlinked=old.linked)
            new = replace(old, unlinked=(("hostlist-youtube.txt", "5" * 64),))
        else:
            new = replace(old, linked=(("hostlist-youtube.txt", "5" * 64),))
        source = gate.SourceGateReceipt("list", "6" * 64, (),
            generation=op, original_seal_sha256=seal, effective=new, requested_enabled=True)
        physical = CompletePriorPreimage(op, root, old_id, "7" * 64, "7" * 64,
            base, "tun0", 5432, "birth", 6543, "monitor-birth", "8" * 64)
        semantic = gate.OriginalSemanticReceipt(op, old_id, root, old_root,
            gate._ordinary_effective_decision((old, True), (new, True)), physical,
            lifecycle_proposal="SAVE_ONLY" if inactive else "RELOAD")
        record = {"phase": "prepared", "detail": {"id": op, "base": base,
                  "candidate": candidate, "page": "strategies",
                  "changed_fields": ["hostlist.youtubedomains"]},
                  "previous": {"id": old_id, "candidate": base},
                  "manifest": {"schema": 1, "root_sha256": root, "seal_sha256": seal},
                  "previous_manifest": {"schema": 1, "root_sha256": old_root}}
        raw = b"original"
        wire = gate._managed_handoff_wire(source, semantic, raw)
        plan_sha = "9" * 64
        witness = _config_save_witness(record["detail"], plan_sha)
        committed = {**record, "phase": "committed"}
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
            store = Mock(read=Mock(return_value=record))
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch.object(gate, "verify_seal",
                return_value={"sha256": {"plan.json": plan_sha}}))
            stack.enter_context(patch.object(gate, "decode_pipe", return_value={"mode": b"list"}))
            fresh = stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=source))
            stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback",
                return_value={"engine_version": "v1.0.7"}))
            stack.enter_context(patch.object(gate, "_read_pinned_effective", side_effect=
                lambda *, detail, **kw: (new if detail["id"] == op else old, True)))
            write = stack.enter_context(patch.object(gate, "native_write_running_managed_file_fd9",
                return_value={**record, "phase": "managed-writing"}))
            nested = stack.enter_context(patch.object(gate, "native_plan_original_prepared_fd9"))
            joined = stack.enter_context(patch("neutral_schema3_quiescent_preimage._run_bound_restore_joined"))

            def locked(value=wire, digest=witness, fd=4):
                return gate.native_write_managed_handoff_locked(
                    op, digest, io.BytesIO(value), config_fd=fd)

            self.assertEqual(locked()["phase"], "managed-writing")
            write.assert_called_once_with(op, raw, source=source, semantic=semantic,
                                          config_fd=4, config_digest=base)
            write.reset_mock()
            for bad in (b" " + wire, b"{}\n" + raw, b"x" * 8194 + b"\n" + raw):
                with self.assertRaises(gate.OriginalSourceGateRefused):
                    locked(bad)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                locked(digest="0" * 64)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                locked(fd=9)
            fresh.return_value = replace(source, candidate_input_sha256="0" * 64)
            with self.assertRaises(gate.OriginalSourceGateRefused):
                locked()
            fresh.return_value = source
            write.assert_not_called()
            nested.assert_not_called()
            store._persist_record.assert_not_called()

            def php(command, **kw):
                self.assertEqual(command[-3:], ["managed-apply", op, "strategies"])
                self.assertEqual(kw["input_data"], wire)
                self.assertEqual(kw["pass_fds"], (9,))
                store.read.return_value = committed
                return subprocess.CompletedProcess(command, 0, json.dumps({
                    "result": "saved", "saved": True, "applied": False,
                    "snapshot": candidate, "change_count": 1}).encode())

            joined.side_effect = php
            self.assertEqual(gate.native_run_managed_apply_fd9(op, raw,
                source=source, semantic=semantic), committed)
            store.read.return_value = record
            joined.side_effect = None
            joined.return_value = subprocess.CompletedProcess([], 0, b'{"result":"saved"}')
            with self.assertRaises(gate.OriginalSourceGateRefused):
                gate.native_run_managed_apply_fd9(op, raw, source=source, semantic=semantic)
            self.assertEqual(joined.call_count, 2)
            store._persist_record.assert_not_called()

    def test_s14_running_list_to_auto_original_semantic_restart_only(self):
        """Two genuine original builds; native readers and shell transport modeled.

        Preserve the reusable S08d/P2e semantics for the future original
        cross-schema transaction. This is not a native activation witness.
        """
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_schema3_previous_physical import (CompletePriorPreimage,
            LockedRunningPredecessor, PriorRunningToken,
            DetachedLearningProducerPreimage, LockedRunningLearningPreimage)
        from neutral_schema3_previous_preimage import PreviousRuntimeReceipt
        import xml.etree.ElementTree as ET

        mode = "list"
        builds = []
        strategy = "--filter-tcp=443\n<HOSTLIST:user>\n--lua-desync=fake\n"
        for target in (mode, "auto"):
            fixture = self.p2e.OriginalSharedGeneration("runTest")
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
            fixture.build(strategy, mode=target, voice_on=True, rule_max="19099")
            kw = dict(work=fixture.work, sources=BACKEND,
                inputs=original_input(strategy, mode=target, exclude="", exclude_ipset=""),
                owned_known=None, owner_uid=os.geteuid(),
                active_managed=fixture.active / "managed",
                candidate_sha256="d" * 64 if target == "auto" else None)
            xml = fixture.work / "candidate.xml"
            tree = ET.parse(xml)
            z = tree.find("./OPNsense/Zapret")
            ET.SubElement(z.find("general"), "enabled").text = "1"
            ET.SubElement(ET.SubElement(z, "strategy"), "trafficargs").text = strategy
            tree.write(xml, encoding="utf-8")
            self.original_plan(fixture)
            if target == "auto":
                origin.promote_learning_release(fixture.work, kw["candidate_sha256"])
            create_seal(fixture.work, owner=os.geteuid())
            source = qualify_source_to_managed(
                **dict(kw, sealed=True, engine_version="v1.0.7"))
            self.assertIs(source.requested_enabled, True)
            builds.append((fixture, source))
        (old_fixture, old), (new_fixture, new) = builds
        self.assertNotEqual(old.generation, new.generation)
        self.assertEqual(old.native.learning_native_count, 0)
        self.assertGreater(new.native.learning_native_count, 0)
        self.assertEqual(new.effective.external_ref_count, 0)
        self.assertNotEqual(old.effective.structural_sha256, new.effective.structural_sha256)
        self.assertEqual(gate._ordinary_effective_decision(
            (old.effective, True), (new.effective, True)).kind, "RESTART_REQUIRED")
        base, wanted = "a" * 64, "d" * 64
        prior = {"id": old.generation, "page": "strategies", "candidate": base}
        record = {"phase": "prepared", "detail": {"id": new.generation,
            "page": "strategies", "base": base, "candidate": wanted,
            "changed_fields": ["hostlist.mode"]}, "previous": prior,
            "manifest": {"schema": 2, "root_sha256": "4" * 64,
                         "seal_sha256": new.original_seal_sha256},
            "previous_manifest": {"schema": 1, "root_sha256": "8" * 64,
                                  "seal_sha256": old.original_seal_sha256}}
        old_release = verify_seal(old_fixture.work, owner=os.geteuid())["sha256"]["release"]
        physical = CompletePriorPreimage(new.generation, "4" * 64,
            old.generation, old_release, old_release, base, "lo0", 5432,
            "native-child-birth", 6543, "native-monitor-birth", "6" * 64)
        state = PreviousRuntimeReceipt(new.generation, "4" * 64,
            old.generation, base, "ready", 5, 2)
        pins = {f.work: (f.work / "bundle-seal.json").read_bytes() for f, _ in builds}
        store = Mock(read=Mock(return_value=record))
        with ExitStack() as stack:
            stack.enter_context(patch("shared_apply_operation.SharedApplyOperation", return_value=store))
            stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
            stack.enter_context(patch.object(gate.sys, "platform", "freebsd15"))
            stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
            stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback",
                return_value={"engine_version": "v1.0.7"}))
            stack.enter_context(patch.object(gate, "_read_pinned_effective",
                side_effect=lambda *, detail, **kw: (
                    old.effective if detail["id"] == old.generation else new.effective, True)))
            stack.enter_context(patch("neutral_schema3_previous_preimage.attest_prepared_previous_under_fd9",
                return_value=state))
            stack.enter_context(patch("neutral_schema3_previous_physical.attest_previous_physical_under_fd9",
                return_value=physical))
            proposal = gate.native_plan_original_prepared_fd9(new)
            self.assertEqual(proposal.lifecycle_proposal, "RESTART")
            self.assertEqual(proposal.decision.kind, "RESTART_REQUIRED")
            self.assertEqual(proposal.previous_generation, old.generation)
            self.assertIs(proposal.previous_physical, physical)
            self.assertEqual(proposal.authorization, "NONE")
            self.assertFalse(proposal.promotion_allowed)
            self.assertFalse(proposal.physical_transition_allowed)
            self.assertTrue(proposal.final_original_fd9_reattest_required)
            # Reuse the existing FD4 recheck: genuine source and wire,
            # modeled native readers, no learner creation or WAL write.
            raw = MARKER + b"\0" + b"\0".join(original_input(
                strategy, mode="auto", exclude="", exclude_ipset="")[k]
                for k in FIELDS) + b"\0"
            token = PriorRunningToken(5432, "native-child-birth", 6543,
                                      "native-monitor-birth", "6" * 64)
            locked = LockedRunningPredecessor(new.generation, old.generation,
                "8" * 64, base, old_release, token, None)
            stack.enter_context(patch("auto_detect_original_lock_handoff.assert_inherited_config_fd"))
            # Use the original physical observer with the actual two generated
            # firewall manifests. Only FreeBSD process/kernel/WAN and root
            # pin readers are modeled. No actuator, no new queue or writer.
            import neutral_schema3_previous_physical as phys
            import voice_ipfw_adapter as ipfw
            from tempfile import TemporaryDirectory
            from shutil import copytree
            native_observe = phys.attest_bound_running_predecessor_under_fd9
            uid = os.getuid()
            old_manifest = ipfw.shared_release_manifest(old_fixture.work / "release")
            new_manifest = ipfw.shared_release_manifest(new_fixture.work / "release")
            self.assertNotEqual(old_manifest["rules"], new_manifest["rules"])
            class WorkRoots(type(Path())):
                def __truediv__(self, generation):
                    return {old.generation: old_fixture.work, new.generation: new_fixture.work}[generation]
            with TemporaryDirectory() as directory, ExitStack() as native:
                active = Path(directory) / "runtime-v2"
                copytree(old_fixture.work / "release", active)
                original_tree = phys._full_prior_tree
                original_bytes = phys._secure_bytes
                from auto_detect_minute import inspect_inert_release
                native.enter_context(patch.object(phys, "WORK", WorkRoots()))
                native.enter_context(patch.object(phys, "COMMON_ACTIVE", active))
                native.enter_context(patch.object(phys, "require_lifecycle_lock"))
                native.enter_context(patch.object(phys, "SharedApplyOperation", return_value=store))
                native.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                roots = native.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                    side_effect=lambda *, detail, **kw: json.dumps({"schema": 1 if detail["id"] == old.generation else 2,
                        "generation": detail["id"], "service": {"enabled": True,
                        "target_mode": "list" if detail["id"] == old.generation else "auto"}}).encode()))
                native.enter_context(patch.object(phys, "_full_prior_tree",
                    side_effect=lambda work, active, owner_uid: original_tree(work, active, uid)))
                native.enter_context(patch.object(phys, "_secure_bytes",
                    side_effect=lambda path, limit, owner_uid: original_bytes(path, limit, uid)))
                native.enter_context(patch("auto_detect_minute.inspect_inert_release",
                    side_effect=lambda release, owner_uid: inspect_inert_release(release, owner_uid=uid)))
                native.enter_context(patch.object(phys, "_running_native", return_value=token))
                wan = native.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked", return_value="lo0"))
                policy = native.enter_context(patch.object(phys, "_run", return_value="1\n"))
                adapter = Mock(rule_base=19000, rule_max=19099)
                adapter.list_rules.return_value = old_manifest["rules"]
                adapter.get_table.side_effect = lambda name: old_manifest["tables"].get(name)
                native.enter_context(patch.object(ipfw, "FreeBSDIPFWAdapter", return_value=adapter))
                def pre_cut(**kwargs):
                    return native_observe(record, preimage=physical, config_fd=4,
                        config_digest=base, learning_cutover=True, **kwargs)
                self.assertEqual(pre_cut(), locked)
                adapter.list_rules.assert_called_with(19000, 19099)
                wan.assert_called_with(4)
                for bad_wan in ("em1", None):
                    wan.return_value = bad_wan
                    with self.assertRaises(phys.PreviousPhysicalRefused):
                        pre_cut()
                wan.return_value = "lo0"
                policy.return_value = "0\n"
                with self.assertRaises(phys.PreviousPhysicalRefused):
                    pre_cut()
                policy.return_value = "1\n"
                adapter.list_rules.return_value = new_manifest["rules"]
                with self.assertRaises(phys.PreviousPhysicalRefused):
                    pre_cut()
                adapter.list_rules.return_value = old_manifest["rules"]
                for residue in (active.parent / ("." + active.name + ".stage." + new.generation),
                        active.parent / ("." + active.name + ".old." + new.generation),
                        active.parent / ("." + active.name + ".stage.123"),
                        active.with_name("runtime-v2-backups") / (active.name + "-" + new.generation)):
                    residue.mkdir(parents=True)
                    with self.assertRaises(phys.PreviousPhysicalRefused):
                        pre_cut()
                    residue.rmdir()
                self.assertEqual(pre_cut(), locked)
                roots.side_effect = lambda *, detail, **kw: json.dumps({"schema": 1 if detail["id"] == old.generation else 2,
                    "generation": detail["id"], "service": {"enabled": True,"target_mode": "list"}}).encode()
                with self.assertRaises(phys.PreviousPhysicalRefused):
                    pre_cut()
                self.assertTrue(all(call[0] in ("list_rules", "get_table")
                                    for call in adapter.method_calls))
            fresh = stack.enter_context(patch.object(gate, "native_original_bound_effective_fd9",
                return_value=new))
            bound = stack.enter_context(patch(
                "neutral_schema3_previous_physical.attest_bound_running_predecessor_under_fd9",
                return_value=locked))
            exe = stack.enter_context(patch(
                "neutral_schema3_previous_physical._running_executable_identity",
                return_value=(1, 2, "a" * 64)))
            running = stack.enter_context(patch(
                "neutral_schema3_previous_physical._running_native", return_value=token))
            managed = stack.enter_context(patch.object(gate, "_managed_change_preimages"))
            gate._s10_native_bound_engine_readback.return_value["engine_sha256"] = "a" * 64

            def recheck(**overrides):
                args = dict(source=new, semantic=proposal, config_fd=4, config_digest=base)
                args.update(overrides)
                return gate.native_recheck_running_prepared_fd9(new.generation, raw, **args)

            proof = recheck()
            self.assertEqual(proof, replace(locked, executable_identity=exe.return_value))
            self.assertEqual(proof.authorization, "NONE")
            self.assertFalse(proof.physical_transition_allowed)
            self.assertIsNone(proof.epoch_sha256)
            self.assertIsNone(proof.managed_preimages)
            self.assertIsNone(proof.learning_single_edit)
            self.assertEqual(fresh.call_count, 2)
            fresh.assert_called_with(new.generation, raw, wanted, bound_record=record)
            self.assertEqual(bound.call_count, 2)
            # The next cross-schema physical transaction must borrow the
            # exact inert P2a lock before FD4 (or prove absent/empty root).
            # This remains an observation, not an ACTIVATING permit.
            import neutral_schema3_quiescent_preimage as cold
            import shared_apply_operation as journal
            from contextlib import nullcontext
            empty = hashlib.sha256(b"").hexdigest()
            rows = ((7, 11, 0, empty), (7, 12, 0, empty))
            idle_pin = journal._running_idle_producer_digest(rows)
            queue = Mock(root=cold.PRODUCER_ROOT, uid=0)
            queue.inherited_exclusive.side_effect = lambda fd: nullcontext()
            receipts = Mock(root=cold.EPOCH_ROOT)
            queue_factory = stack.enter_context(patch(
                "auto_detect_post_drop._original_epoch_queue", return_value=(queue, receipts)))
            empty_root = stack.enter_context(patch.object(cold, "_safe_empty_directory"))
            idle_rows = stack.enter_context(patch.object(cold, "_verify_idle_producer", return_value=rows))
            empty_layout = ("absent",)
            idle_layout = ("idle", (7, 10), (7, 14), (7, 15))
            layout = stack.enter_context(patch(
                "neutral_schema3_previous_physical._learning_producer_layout",
                side_effect=lambda root, fd: empty_layout if fd is None else idle_layout))
            self.assertEqual(recheck(learning_cutover=True),
                LockedRunningLearningPreimage(proof, DetachedLearningProducerPreimage(empty_layout, None)))
            self.assertGreaterEqual(empty_root.call_count, 4)
            empty_root.assert_called_with(cold.PRODUCER_ROOT, 0)
            queue_factory.assert_not_called()
            learning = recheck(learning_cutover=True, queue_fd=3, idle_pin=idle_pin)
            self.assertEqual(learning, LockedRunningLearningPreimage(
                proof, DetachedLearningProducerPreimage(idle_layout, rows)))
            # The existing durable ordinary pin must not accept the new
            # read-only cross-schema receipt as an authorization.
            with self.assertRaises(journal.SharedOperationError):
                journal._running_predecessor_pin(record, learning)
            # Two individually stable observations with different layouts
            # are not the same producer preimage.
            layout.side_effect = [("absent",)] * 4 + [("empty", (7, 10))] * 4
            with self.assertRaises(OriginalSourceGateRefused):
                recheck(learning_cutover=True)
            layout.side_effect = lambda root, fd: empty_layout if fd is None else idle_layout
            self.assertEqual(idle_rows.call_count, 4)
            self.assertEqual(queue.inherited_exclusive.call_count, 4)
            self.assertTrue(all(call.args == (3,) for call in queue.inherited_exclusive.call_args_list))
            # The inert old-owner observer is NOT the schema2 ACK-preview route.
            self.assertNotIn("queue_fd", bound.call_args.kwargs)
            self.assertIs(bound.call_args.kwargs["learning_cutover"], True)
            queue.exclusive.assert_not_called()
            for bad in (dict(queue_fd=3), dict(idle_pin=idle_pin),
                        dict(queue_fd=4, idle_pin=idle_pin), dict(queue_fd=9, idle_pin=idle_pin),
                        dict(queue_fd=True, idle_pin=idle_pin), dict(queue_fd=3, idle_pin="0"*64),
                        dict(queue_fd=3, idle_pin="bad"),
                        dict(source=replace(new, native_candidate_sha256="0"*64)),
                        dict(source=replace(new, requested_enabled=False)),
                        dict(source=replace(new, native=replace(new.native, learning_native_count=0))),
                        dict(semantic=replace(proposal, lifecycle_proposal="RELOAD"))):
                with self.subTest(cutover_bad=tuple(bad)):
                    with self.assertRaises(OriginalSourceGateRefused):
                        recheck(learning_cutover=True, **bad)
            for fault in ("idle-inode", "idle-between-observations", "foreign-root", "foreign-epoch-root"):
                with self.subTest(cutover_fault=fault):
                    if fault == "idle-inode":
                        idle_rows.return_value = ((7, 13, 0, empty), rows[1])
                    elif fault == "idle-between-observations":
                        idle_rows.side_effect = [rows, ((7, 13, 0, empty), rows[1])]
                    elif fault == "foreign-root":
                        queue.root = cold.PRODUCER_ROOT.with_name("foreign")
                    else:
                        receipts.root = cold.EPOCH_ROOT.with_name("foreign")
                    with self.assertRaises(OriginalSourceGateRefused):
                        recheck(learning_cutover=True, queue_fd=3, idle_pin=idle_pin)
                    idle_rows.return_value = rows
                    idle_rows.side_effect = None
                    queue.root = cold.PRODUCER_ROOT
                    receipts.root = cold.EPOCH_ROOT
            empty_root.side_effect = cold.QuiescentPreimageRefused("residual producer")
            with self.assertRaises(OriginalSourceGateRefused):
                recheck(learning_cutover=True)
            empty_root.side_effect = None
            for bad in (dict(learning_cutover=1), dict(idle_pin=idle_pin)):
                with self.assertRaises(OriginalSourceGateRefused):
                    recheck(**bad)
            for invalid_record in ({**record, "detail":{**record["detail"], "changed_fields":["general.autorestart"]}},
                                   {**record, "previous_manifest":{**record["previous_manifest"], "schema":2}},
                                   {**record, "manifest":{**record["manifest"], "schema":1}}):
                store.read.return_value = invalid_record
                with self.assertRaises(OriginalSourceGateRefused):
                    recheck(learning_cutover=True)
            store.read.return_value = record
            queue.exclusive.assert_not_called()
            # Never reuse the learning-to-learning queue admission for
            # an ordinary prior, or interpret RESTART as RELOAD.
            for bad in (dict(config_digest=wanted), dict(config_fd=9),
                        dict(queue_fd=5), dict(semantic=replace(proposal, promotion_allowed=True)),
                        dict(semantic=replace(proposal, lifecycle_proposal="RELOAD"))):
                with self.subTest(bad=tuple(bad)):
                    with self.assertRaises(OriginalSourceGateRefused):
                        recheck(**bad)
            for mock, changed in (
                (fresh, replace(new, original_seal_sha256="9" * 64)),
                (running, replace(token, started="changed-birth")),
                (exe, (1, 3, "a" * 64)),
            ):
                mock.side_effect = (mock.return_value, changed)
                with self.assertRaises(OriginalSourceGateRefused):
                    recheck()
                mock.side_effect = None
            # Old schema1-only actuator must stay fenced until the new
            # complete owner/epoch transaction is implemented.
            with self.assertRaisesRegex(OriginalSourceGateRefused,
                                        "S13_RUNNING_PROMOTION_SCOPE_REQUIRED"):
                gate.native_begin_running_bound_promotion_fd9(new.generation, raw,
                    source=new, semantic=proposal, config_fd=4, config_digest=base)
            managed.assert_not_called()
            store._persist_record.assert_not_called()
            store._advance_bound_ordinary.assert_not_called()
            self.assertEqual(store.read(), record)
            # Join the genuine generated pair to the actual existing WAL
            # writer. Native process, kernel, FD4 and epoch history readers
            # remain modeled here; separate filesystem tests exercise them.
            import stat
            from tempfile import TemporaryDirectory
            from auto_detect_learning_gc import completed_history_digest
            full = {**record,"schema":1,
                "previous":{**prior,"base":"b"*64,"changed_fields":[]},
                "manifest":{**record["manifest"],"generation":new.generation,
                            "candidate_sha256":wanted},
                "previous_manifest":{**record["previous_manifest"],"generation":old.generation,
                                     "candidate_sha256":base}}
            exe.return_value=(1,2,3,4,5,6,7,8,9,"a"*64)
            root_id=(7,10,stat.S_IFDIR|0o700,0,0,2,10,11)
            pending_id=(7,14,stat.S_IFDIR|0o700,0,0,2,10,11)
            lock_id=(7,15,stat.S_IFREG|0o600,0,0,1,10,11)
            layout.side_effect=lambda root, fd: (("absent",) if fd is None else
                ("idle",root_id,pending_id,lock_id))
            histories=(("absent",None,0,completed_history_digest(())),
                       ("completed",(7,20,stat.S_IFDIR|0o700,0,0,3,10,11),1,"a"*64))
            # Exercise the parent across each PHP lifetime. Only the child
            # transport and original queue readers are modeled in this section.
            from contextlib import contextmanager
            from types import SimpleNamespace
            queue.locked_fd = 7
            queue.exclusive.side_effect = lambda *, existing_only: nullcontext()
            for existing in (True,False):
                for fault in ("none","lost-launch","foreign-response","in-flight","after-launch"):
                    calls = []
                    store.read.return_value = full
                    def image(state=None, boot=None):
                        marker = {"schema":2}
                        if state:
                            marker["d16"] = {"state":state}
                        if boot:
                            marker["bootstrap"] = {"state":boot}
                        return {**full,"phase":"activating","running_predecessor":marker}
                    @contextmanager
                    def fresh(operation, *, claim):
                        self.assertEqual(claim, image(boot="claimed"))
                        calls.append("acquire")
                        store.read.return_value = image(boot="ready")
                        try:
                            yield SimpleNamespace(locked_fd=3)
                        finally:
                            calls.append("release")
                    def close(operation, *, claim):
                        self.assertEqual(claim,image("cleaned","closing"))
                        self.assertEqual(calls[-1],"release")
                        calls.append("close")
                        store.read.return_value=image("cleaned","closed")
                    def child(command, *, pass_fds, input_data, **kw):
                        action=command[2].removeprefix("running-learning-")
                        self.assertEqual(command[3:5],[new.generation,"strategies"])
                        fd = 7 if existing else (3 if "acquire" in calls and "release" not in calls else None)
                        self.assertEqual(pass_fds,(9,fd) if fd else (9,))
                        self.assertEqual(command[5:], ["--queue-fd="+str(fd)] if fd else [])
                        calls.append(action)
                        if action=="prepare":
                            self.assertEqual(input_data,gate._managed_handoff_wire(new,proposal,raw,
                                running=True,idle_pin=idle_pin if existing else None))
                            store.read.return_value=image(boot=None if existing else "claimed")
                            result="installed" if existing else "claimed"
                        else:
                            self.assertIsNone(input_data)
                            if action=="launch":
                                store.read.return_value=image(
                                    "launching" if fault=="in-flight" else "launched",None if existing else "ready")
                                if fault in ("lost-launch","in-flight"):
                                    raise OSError("joined receipt lost")
                                result="committed" if fault=="foreign-response" else "launched"
                            elif fd==3:
                                store.read.return_value=image("cleaned","closing")
                                result="closing"
                            else:
                                store.read.return_value={**full,"phase":"restored"}
                                result="restored"
                        reply=json.dumps({"result":result,"id":new.generation},separators=(",",":"))
                        return SimpleNamespace(returncode=0,stdout=(reply+"\n").encode())
                    with patch.object(cold,"_run_bound_restore_joined",side_effect=child), \
                            patch.object(gate,"native_prepare_running_learning_bootstrap_fd9",fresh), \
                            patch.object(gate,"native_close_running_learning_bootstrap_fd9",close):
                        def attempt():
                            with gate.native_running_learning_engine_fd9(new.generation,raw,
                                    source=new,semantic=proposal,idle=rows if existing else None) as running_image:
                                self.assertIn(fault,("none","after-launch"))
                                self.assertEqual(running_image,store.read())
                                if fault=="after-launch":
                                    raise OSError("failure after launch")
                        if fault=="none":
                            attempt()
                        else:
                            with self.assertRaises((OSError,OriginalSourceGateRefused)):
                                attempt()
                        if fault=="in-flight":
                            self.assertNotIn("abort",calls)
                            self.assertEqual(store.read()["running_predecessor"]["d16"]["state"],"launching")
                        else:
                            self.assertEqual(calls,["prepare","launch","abort"] if existing else
                                ["prepare","acquire","launch","abort","release","close","abort"])
                            self.assertEqual(store.read(),{**full,"phase":"restored"})
            store.read.return_value=record
            for queue_args, expected_history in (({},histories[0]),
                    ({"queue_fd":3,"idle_pin":idle_pin},histories[1])):
                with TemporaryDirectory() as directory, ExitStack() as joined:
                    real=SharedApplyOperation(Path(directory)/"wal",owner=os.getuid())
                    real._persist_record(full)
                    joined.enter_context(patch.object(journal,"SharedApplyOperation",return_value=real))
                    joined.enter_context(patch("neutral_root_stage.verify_original_operation_pins"))
                    hist=joined.enter_context(patch("auto_detect_learning_gc.observe_completed_learning_history",
                                                    return_value=expected_history))
                    def checkpoint():
                        return gate.native_checkpoint_running_learning_prepared_fd9(
                            new.generation,raw,source=new,semantic=proposal,
                            config_fd=4,config_digest=base,**queue_args)
                    hist.side_effect=[expected_history,
                        histories[1] if expected_history==histories[0] else histories[0]]
                    with self.assertRaises(SharedOperationError):
                        checkpoint()
                    self.assertEqual(real.read(),full)
                    hist.side_effect=None
                    hist.reset_mock()
                    written, observed, history=checkpoint()
                    self.assertEqual(history,expected_history)
                    self.assertEqual(written["phase"],"prepared")
                    self.assertEqual(written["running_predecessor"],
                        journal._running_learning_prepared_pin(full,observed,history))
                    self.assertEqual(real.read(),written)
                    self.assertEqual(hist.call_count,2)
                    self.assertTrue(all(call.kwargs["exclude"]==(new.generation,old.generation)
                                        for call in hist.call_args_list))
                    with self.assertRaises(OriginalSourceGateRefused):
                        checkpoint()
                    # The next physical coordinator must freshly compare the
                    # durable pre-cut witness, without re-publishing it or
                    # treating it as permission to act. Real original WAL.
                    raw_wal = (real.root / "operation.json").read_bytes()
                    def reattest():
                        return gate.native_reattest_running_learning_prepared_fd9(
                            new.generation, raw, source=new, semantic=proposal,
                            config_fd=4, config_digest=base, **queue_args)
                    with patch.object(real, "_persist_record", wraps=real._persist_record) as persist:
                        self.assertEqual(reattest(), (written, observed, history))
                        hist.return_value = histories[1] if history == histories[0] else histories[0]
                        with self.assertRaises(OriginalSourceGateRefused):
                            reattest()
                        hist.return_value = history
                        # A valid but different history must also refuse,
                        # including a change between complete observations.
                        changed_history = (("empty", root_id, 0, completed_history_digest(()))
                            if history == histories[0] else (*history[:-1], "b" * 64))
                        hist.return_value = changed_history
                        with self.assertRaises(OriginalSourceGateRefused):
                            reattest()
                        hist.return_value = history
                        hist.side_effect = [history, changed_history]
                        with self.assertRaises(OriginalSourceGateRefused):
                            reattest()
                        hist.side_effect = None
                        with self.assertRaises(OriginalSourceGateRefused):
                            recheck(learning_cutover=True, **queue_args)
                        original_exe = exe.return_value
                        exe.return_value = (*original_exe[:-1], "b" * 64)
                        with self.assertRaises(OriginalSourceGateRefused):
                            reattest()
                        exe.return_value = original_exe
                        original_layout = layout.side_effect
                        layout.side_effect = lambda root, fd: (
                            ("empty", root_id) if fd is None else
                            ("idle", root_id, pending_id, (*lock_id[:-1], 12)))
                        with self.assertRaises(OriginalSourceGateRefused):
                            reattest()
                        layout.side_effect = original_layout
                        self.assertEqual(reattest(), (written, observed, history))
                        persist.assert_not_called()
                    self.assertEqual((real.root / "operation.json").read_bytes(), raw_wal)
                    # Durable first cut claim must be distinct from PREPARED.
                    # No old physical or recovery route may consume it.
                    def transition(*, cancel=False):
                        return gate.native_transition_running_learning_cutover_fd9(
                            new.generation, raw, source=new, semantic=proposal,
                            config_fd=4, config_digest=base, cancel=cancel, **queue_args)
                    hist.return_value = changed_history
                    with self.assertRaises((OriginalSourceGateRefused, SharedOperationError)):
                        transition()
                    hist.return_value = history
                    self.assertEqual(real.read(), written)
                    claimed, cut_proof, cut_history = transition()
                    self.assertEqual(claimed, {**written, "phase": "activating",
                        "running_predecessor": {**written["running_predecessor"],
                            "state": "running-learning-activating"}})
                    self.assertEqual((cut_proof, cut_history), (observed, history))
                    self.assertEqual(real.read(), claimed)
                    self.assertIsNone(journal.committed_owner(claimed))
                    self.assertFalse(journal.native_lifecycle_gate("common-apply", root=real.root)["safe_to_mutate"])
                    from contextlib import redirect_stdout, redirect_stderr
                    from io import StringIO
                    out, err = StringIO(), StringIO()
                    with redirect_stdout(out), redirect_stderr(err):
                        self.assertNotEqual(journal.main(["shared_apply_operation.py", "inspect"]), 0)
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn("requires dedicated recovery", err.getvalue())
                    for phase, marker in (("prepared", claimed["running_predecessor"]),
                            ("activating", written["running_predecessor"]),
                            ("activated", claimed["running_predecessor"])):
                        with self.assertRaises(SharedOperationError):
                            journal._validate_record({**claimed, "phase": phase, "running_predecessor": marker})
                    # Reject the old shell-facing physical observer before
                    # it can see or mutate any runtime state.
                    with self.assertRaises(phys.PreviousPhysicalRefused):
                        phys.attest_running_bound_cutover_locked(claimed, config_fd=4,
                            config_digest=base, stage="before")
                    for action in (lambda: transition(), lambda: reattest(),
                            lambda: real.recover_prepared(new.generation, lambda: True),
                            lambda: real.advance("restored", full["detail"]),
                            lambda: real._advance_bound_ordinary("activated", claimed, lambda: True),
                            lambda: real.recover_activating_pristine(new.generation, old.generation, lambda: True)):
                        with self.assertRaises((OriginalSourceGateRefused, SharedOperationError)):
                            action()
                    # Exercise the original D15 physical segment on the two
                    # real sealed trees and WAL. Native process/kernel/Config
                    # observations and the joined shell transport are modeled.
                    from shutil import copytree, rmtree
                    from types import SimpleNamespace
                    active_d15 = Path(directory) / "d15" / "runtime-v2"
                    active_d15.parent.mkdir()
                    copytree(old_fixture.work / "release", active_d15)
                    backup_d15 = active_d15.with_name("runtime-v2-backups") / (active_d15.name + "-" + new.generation)
                    orig_tree, orig_bytes = phys._full_prior_tree, phys._secure_bytes
                    orig_seal, orig_promotion = phys.verify_seal, origin.verify_learning_promotion
                    orig_trees = cold._cold_recovery_trees
                    uid = os.getuid()
                    def promotion(work, digest):
                        with patch.object(os, "geteuid", return_value=uid):
                            return orig_promotion(work, digest)
                    with ExitStack() as d15:
                        d15.enter_context(patch.object(phys, "WORK", WorkRoots()))
                        d15.enter_context(patch.object(phys, "COMMON_ACTIVE", active_d15))
                        d15.enter_context(patch.object(phys, "SharedApplyOperation", return_value=real))
                        d15.enter_context(patch.object(phys, "require_lifecycle_lock"))
                        d15.enter_context(patch.object(phys, "_full_prior_tree",
                            side_effect=lambda work, active, owner_uid: orig_tree(work, active, uid)))
                        d15.enter_context(patch.object(phys, "_secure_bytes",
                            side_effect=lambda path, limit, owner_uid: orig_bytes(path, limit, uid)))
                        d15.enter_context(patch.object(phys, "verify_seal",
                            side_effect=lambda work, owner: orig_seal(work, owner=uid)))
                        d15.enter_context(patch.object(cold, "_cold_recovery_trees",
                            side_effect=lambda *a, **kw: orig_trees(*a, **{**kw, "owner_uid": uid})))
                        d15.enter_context(patch.object(origin, "verify_learning_promotion", side_effect=promotion))
                        d15.enter_context(patch("auto_detect_minute.inspect_inert_release",
                            side_effect=lambda release, owner_uid: inspect_inert_release(release, owner_uid=uid)))
                        d15.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                            side_effect=lambda *, detail, **kw: json.dumps({"schema": 1 if detail["id"] == old.generation else 2,
                                "generation": detail["id"], "service": {"enabled": True,
                                "target_mode": "list" if detail["id"] == old.generation else "auto"}}).encode()))
                        d15.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan_locked", return_value="lo0"))
                        d15.enter_context(patch.object(phys, "_run", return_value="1\n"))
                        adapter = Mock(rule_base=19000, rule_max=19099)
                        adapter.list_rules.return_value = old_manifest["rules"]
                        adapter.get_table.side_effect = lambda name: old_manifest["tables"].get(name)
                        d15.enter_context(patch.object(ipfw, "FreeBSDIPFWAdapter", return_value=adapter))
                        zero = d15.enter_context(patch.object(cold, "_zero_processes"))
                        plan_hash = orig_seal(new_fixture.work, owner=uid)["sha256"]["plan.json"]
                        witness = journal._config_observation_witness(full["detail"], plan_hash, base)
                        qargs = {"queue_fd": 3} if queue_args else {}
                        def attest(stage, proof=witness):
                            return phys.attest_running_learning_install_locked(claimed,
                                config_fd=4, witness=proof, stage=stage, **qargs)
                        self.assertEqual(attest("before"), observed.owner)
                        with self.assertRaises(phys.PreviousPhysicalRefused):
                            attest("before", "0" * 64)
                        with self.assertRaises((ValueError, RuntimeError, OSError)):
                            attest("prelaunch")
                        before_wal = real.read()
                        # A fresh PREPARED claim is the only install entry.
                        # Exercise the actual coordinator and its actual
                        # guard; substitute only the joined shell transport.
                        def install(proof=witness):
                            return gate.native_install_running_learning_prelaunch_fd9(new.generation,
                                proof, raw, source=new, semantic=proposal,
                                config_fd=4, config_digest=base, **queue_args)
                        d15.enter_context(patch.object(gate, "verify_seal",
                            side_effect=lambda work, owner: orig_seal(work, owner=uid)))
                        d15.enter_context(patch("shared_apply_seal.WORK", WorkRoots()))
                        real._persist_record(written)
                        with self.assertRaises(OriginalSourceGateRefused):
                            install("0" * 64)
                        self.assertEqual(real.read(), written)
                        if queue_args:
                            with patch("auto_detect_epoch_receipts.MAX_EPOCHS", history[2]), \
                                    patch.object(gate, "native_transition_running_learning_cutover_fd9") as cut:
                                with self.assertRaisesRegex(OriginalSourceGateRefused,
                                        "S14_RUNNING_LEARNING_HISTORY_CAPACITY"):
                                    install()
                                cut.assert_not_called()
                            self.assertEqual(real.read(), written)
                        def install_shell(command, **kw):
                            self.assertEqual(command[-(4 if queue_args else 3):],
                                ("prepare", new.generation, witness) + (("--inherited-queue",) if queue_args else ()))
                            self.assertEqual(kw["pass_fds"], (9,4,3) if queue_args else (9,4))
                            self.assertEqual(phys.native_guard_running_learning_install_shell_locked(
                                new.generation, witness, "prepare", config_fd=4, **qargs), wanted)
                            backup_d15.parent.mkdir(exist_ok=True)
                            active_d15.rename(backup_d15)
                            copytree(new_fixture.work / "release", active_d15)
                            return SimpleNamespace(returncode=0, stdout=b"running-learning-d15=installed\n")
                        runner = d15.enter_context(patch.object(cold, "_run_bound_restore_joined",
                            side_effect=OSError("lost shell reply before mutation")))
                        with self.assertRaises(OSError):
                            install()
                        self.assertEqual(real.read(), claimed)
                        with self.assertRaises(OriginalSourceGateRefused):
                            install()
                        runner.assert_called_once()
                        with patch.object(gate, "_fsync_running_learning_config", return_value=None):
                            self.assertEqual(gate.native_restore_running_learning_install_fd9(new.generation,
                                witness, config_fd=4, **qargs), {**full, "phase": "restored"})
                        runner.assert_called_once()
                        real._persist_record(written)
                        runner.reset_mock()
                        runner.side_effect = install_shell
                        # The PHP child receives observations only. Reconstruct the
                        # effective decision from both bound roots before the first cut.
                        from io import BytesIO
                        real._persist_record(full)
                        wire = gate._managed_handoff_wire(new, proposal, raw, running=True,
                            idle_pin=queue_args.get("idle_pin"))
                        d15.enter_context(patch("auto_detect_owner._observe_managed_config_image",
                            return_value=("model", base)))
                        def joined_prepare(data=wire, digest=witness, **fds):
                            return gate.native_running_learning_step_locked("prepare",
                                new.generation, digest, BytesIO(data), config_fd=4, **fds)
                        for data, digest, fds in (
                                (wire, "0"*64, qargs), (b" " + wire, witness, qargs),
                                (wire.replace(b'"source":"', b'"source":"0'), witness, qargs),
                                (wire, witness, {} if queue_args else {"queue_fd":3})):
                            with self.assertRaises((ValueError,RuntimeError)):
                                joined_prepare(data, digest, **fds)
                            self.assertEqual(real.read(), full)
                            runner.assert_not_called()
                        with patch.object(gate, "native_claim_running_learning_bootstrap_fd9",
                                return_value=claimed) as bootstrap:
                            self.assertEqual(joined_prepare(**qargs), "installed" if queue_args else "claimed")
                            self.assertEqual(bootstrap.call_count, int(not queue_args))
                        self.assertEqual(real.read(), claimed)
                        with self.assertRaises(OriginalSourceGateRefused):
                            joined_prepare(**qargs)
                        ready = attest("prelaunch")
                        runner.assert_called_once()
                        self.assertEqual(ready, attest("prelaunch"))
                        with self.assertRaises(OriginalSourceGateRefused):
                            install()
                        runner.assert_called_once()
                        self.assertIsNone(ready.running)
                        self.assertEqual(ready.backup_sha256, old_release)
                        zero.assert_called()
                        with self.assertRaises((ValueError, RuntimeError, OSError)):
                            attest("before")
                        hist.return_value = changed_history
                        with self.assertRaises((ValueError, RuntimeError, OSError)):
                            attest("prelaunch")
                        hist.return_value = history
                        self.assertEqual(real.read(), before_wal)
                        # Original shell restoration must be called once,
                        # only for this exact quiescent D15 image. The final
                        # original owner may have a different process birth.
                        new_token = replace(token, pid=5433, started="restored-child-birth",
                                            monitor_pid=6544, monitor_started="restored-monitor-birth")
                        def restore_shell(command, **kw):
                            self.assertEqual(command[-(4 if queue_args else 3):],
                                ("restore", new.generation, witness) + (("--inherited-queue",) if queue_args else ()))
                            self.assertEqual(kw["pass_fds"], (9,4,3) if queue_args else (9,4))
                            self.assertEqual(attest("prelaunch"), ready)
                            rmtree(active_d15)
                            backup_d15.rename(active_d15)
                            running.return_value = new_token
                            return SimpleNamespace(returncode=0, stdout=b"running-learning-d15=restored\n")
                        runner.reset_mock()
                        # Lost reply after physical restore must not cause
                        # a second Start. Exercise this with the empty layout;
                        # the retained P2a layout exercises the normal reply.
                        def lost_restore(command, **kw):
                            restore_shell(command, **kw)
                            raise OSError("lost shell restore reply")
                        runner.side_effect = restore_shell if queue_args else lost_restore
                        # The coordinator's Config FD4 is modeled, not a
                        # real Config write; WAL persistence still fsyncs.
                        with patch.object(gate, "_fsync_running_learning_config", return_value=None):
                            if not queue_args:
                                with self.assertRaises(OSError):
                                    gate.native_restore_running_learning_install_fd9(new.generation,
                                        witness, config_fd=4, **qargs)
                                self.assertEqual(real.read(), claimed)
                            result = gate.native_restore_running_learning_install_fd9(new.generation,
                                witness, config_fd=4, **qargs)
                        self.assertEqual(result, {**full, "phase": "restored"})
                        self.assertEqual(real.read(), result)
                        runner.assert_called_once()
                        self.assertEqual(running.return_value, new_token)
                        # A failed or restored attempt cannot replay the
                        # physical install under the old durable claim.
                        with self.assertRaises((ValueError, RuntimeError, OSError)):
                            attest("before")
                        self.assertTrue(all(call[0] in ("list_rules", "get_table") for call in adapter.method_calls))
                        real._persist_record(claimed)
                        running.return_value = token
                    # A zero-cut abort requires the same fresh, intact old
                    # PID/executable/producer/history proof, not a seal alone.
                    hist.return_value = changed_history
                    with self.assertRaises((OriginalSourceGateRefused, SharedOperationError)):
                        transition(cancel=True)
                    hist.return_value = history
                    self.assertEqual(real.read(), claimed)
                    running.return_value = replace(token, started="different-process-birth")
                    with self.assertRaises(OriginalSourceGateRefused):
                        transition(cancel=True)
                    running.return_value = token
                    exe.return_value = (*original_exe[:-1], "b" * 64)
                    with self.assertRaises(OriginalSourceGateRefused):
                        transition(cancel=True)
                    exe.return_value = original_exe
                    hist.side_effect = [history, changed_history]
                    with self.assertRaises(SharedOperationError):
                        transition(cancel=True)
                    hist.side_effect = None
                    self.assertEqual(real.read(), claimed)
                    restored, restored_proof, restored_history = transition(cancel=True)
                    self.assertEqual(restored, {**full, "phase": "restored"})
                    self.assertEqual((restored_proof, restored_history), (observed, history))
                    # A lost reply after the atomic fsync must leave the
                    # activating obligation; never downgrade to PREPARED.
                    real._persist_record(written)
                    persist_real = real._persist_record
                    def lost_reply(record):
                        persist_real(record)
                        raise OSError("simulated lost durable claim reply")
                    with patch.object(real, "_persist_record", side_effect=lost_reply):
                        with self.assertRaises(OSError):
                            transition()
                    self.assertEqual(real.read(), claimed)
                    restored, _, _ = transition(cancel=True)
                    self.assertEqual(real.read(), restored)
                    # Preserve the older PREPARED-only abort regression too.
                    real._persist_record(written)
                    restored = real.recover_prepared(new.generation, lambda: True)
                    self.assertEqual(restored, {**full,"phase":"restored"})
                    # A pristine abort must not strand the old schema1 owner
                    # merely because the uninstalled candidate is schema2.
                    self.assertTrue(journal.restored_inert_owner(restored))
                    self.assertEqual(journal.committed_owner(restored),full["previous"])
                    self.assertEqual(journal.committed_manifest(restored),full["previous_manifest"])
                    from shutil import copytree
                    import neutral_schema3_quiescent_preimage as cold
                    import shared_apply_seal as seal_module
                    from auto_detect_minute import inspect_inert_release
                    uid = os.getuid()
                    active = Path(directory)/"runtime-v2"
                    copytree(old_fixture.work/"release",active)
                    original_seal = seal_module.verify_seal
                    original_promotion = origin.verify_learning_promotion
                    original_trees = cold._cold_recovery_trees
                    original_tree = phys._full_prior_tree
                    def promotion(work,digest):
                        with patch.object(os,"geteuid",return_value=uid):
                            return original_promotion(work,digest)
                    with ExitStack() as abort:
                        abort.enter_context(patch.object(seal_module,"WORK",WorkRoots()))
                        abort.enter_context(patch("voice_live_inspect.COMMON_ACTIVE",active))
                        abort.enter_context(patch.object(cold,"EPOCH_ROOT",Path(directory)/"epochs"))
                        abort.enter_context(patch.object(seal_module,"verify_seal",
                            side_effect=lambda work,owner:original_seal(work,owner=uid)))
                        abort.enter_context(patch.object(origin,"verify_learning_promotion",side_effect=promotion))
                        abort.enter_context(patch.object(cold,"_cold_recovery_trees",
                            side_effect=lambda *a,**kw:original_trees(*a,**{**kw,"owner_uid":uid})))
                        abort.enter_context(patch("auto_detect_minute.inspect_inert_release",
                            side_effect=lambda release,owner_uid:inspect_inert_release(release,owner_uid=uid)))
                        roots = abort.enter_context(patch("neutral_root_stage._verify_original_pinned_root",
                            side_effect=lambda *,detail,**kw:json.dumps({"service":{"enabled":True,
                                "target_mode":"list" if detail["id"]==old.generation else "auto"}}).encode()))
                        abort.enter_context(patch.object(phys,"_full_prior_tree",
                            side_effect=lambda work,active,owner_uid:original_tree(work,active,uid)))
                        saved = abort.enter_context(patch("neutral_schema3_saved_wan_preimage._native_call",
                            return_value=(json.dumps({"result":"committed","snapshot":base,"enabled":"1"})+"\n").encode()))
                        abort.enter_context(patch("neutral_schema3_saved_wan_preimage._native_wan",return_value="lo0"))
                        abort.enter_context(patch.object(gate,"_read",return_value=b'{"capture":{"wan":"lo0"}}'))
                        abort.enter_context(patch.object(cold,"_observe_idle_producer",return_value=None))
                        abort.enter_context(patch.object(cold,"_zero_processes"))
                        abort.enter_context(patch.object(cold,"_empty_kernel",return_value="empty"))
                        runtime = abort.enter_context(patch("voice_live_inspect.examine_shared",
                            return_value={"source":"native-common","state":"ready","config_digest":base}))
                        def start():
                            return journal.native_bound_start_preflight(old.generation,"strategies")
                        self.assertEqual(start(),"running")
                        runtime.return_value["state"]="stopped"
                        self.assertEqual(start(),"stopped")
                        config = saved.return_value
                        saved.return_value = (json.dumps({"result":"committed","snapshot":wanted,"enabled":"1"})+"\n").encode()
                        with self.assertRaises(journal.SharedOperationError):
                            start()
                        saved.return_value = config
                        for residue in (Path(directory)/"epochs"/new.generation,
                                Path(directory)/"epochs"/old.generation,
                                active.parent/("."+active.name+".stage."+"f"*32),
                                active.parent/("."+active.name+".stage."+new.generation),
                                active.parent/("."+active.name+".old."+new.generation),
                                active.with_name("runtime-v2-backups")/(active.name+"-"+new.generation),
                                active.with_name("runtime-v2-backups")/(active.name+"-"+new.generation+"-aborted-stage")):
                            residue.mkdir(parents=True,exist_ok=False)
                            with self.assertRaises(journal.SharedOperationError):
                                start()
                            residue.rmdir()
                        from shutil import rmtree
                        rmtree(active)
                        copytree(new_fixture.work/"release",active)
                        with self.assertRaises(journal.SharedOperationError):
                            start()
                        rmtree(active)
                        copytree(old_fixture.work/"release",active)
                        self.assertEqual(start(),"stopped")
                        roots.side_effect=lambda *,detail,**kw:json.dumps({"service":{"enabled":True,
                            "target_mode":"list"}}).encode()
                        with self.assertRaises(journal.SharedOperationError):
                            start()
                        self.assertEqual(real.read(),restored)
        self.assertEqual({f.work: (f.work / "bundle-seal.json").read_bytes()
                          for f, _ in builds}, pins)

    def test_s10_running_enabled_off_stop_overrides_legacy_restart_and_pinned_no_change(self):
        """Injected old running process: identical S08d can NEVER suppress STOP.

        Actual P2e source/native/effective data is used, but the disabled
        bound candidate, previous pinned snapshot and physical old-owner
        observation are injected: this is NOT installed FreeBSD proof.
        """
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_schema3_previous_physical import CompletePriorPreimage
        from neutral_schema3_previous_preimage import PreviousRuntimeReceipt

        fixture, kw = self.original(mode="list", voice=True)
        import xml.etree.ElementTree as ET
        xml = fixture.work / "candidate.xml"
        tree = ET.parse(xml)
        ET.SubElement(tree.find("./OPNsense/Zapret/general"), "enabled").text = "1"
        strategy = ET.SubElement(tree.find("./OPNsense/Zapret"), "strategy")
        ET.SubElement(strategy, "trafficargs").text = STRATEGY
        tree.write(xml, encoding="utf-8")
        self.original_plan(fixture)
        create_seal(fixture.work, owner=os.geteuid())
        genuine = qualify_source_to_managed(
            **dict(kw, sealed=True, engine_version="v1.0.7"))
        self.assertEqual(genuine.status, "ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY")
        self.assertIs(genuine.requested_enabled, True)
        disabled = replace(genuine, requested_enabled=False)
        old_id = "e" * 32 if genuine.generation != "e" * 32 else "f" * 32
        old = {"id": old_id, "candidate": "a" * 64}
        detail = {"id": genuine.generation, "base": old["candidate"]}
        manifest = {"root_sha256": "4" * 64,
                    "seal_sha256": genuine.original_seal_sha256}
        physical = CompletePriorPreimage(
            genuine.generation, manifest["root_sha256"], old_id,
            "5" * 64, "5" * 64, old["candidate"], None,
            5432, "native-child-birth", 6543, "native-monitor-birth",
            "6" * 64)
        original_files = {
            file.name: file.read_bytes()
            for file in (fixture.work / "candidate.xml",
                         fixture.work / "bundle-seal.json")}
        for pinned in (False, True):
            with self.subTest(old_pinned=pinned), ExitStack() as stack:
                before = {"phase": "prepared", "detail": detail,
                          "previous": old, "manifest": manifest}
                if pinned:
                    before["previous_manifest"] = {"root_sha256": "8" * 64}
                store = Mock(read=Mock(return_value=before))
                stack.enter_context(patch(
                    "shared_apply_operation.SharedApplyOperation",
                    return_value=store))
                stack.enter_context(patch(
                    "voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                engine = stack.enter_context(patch.object(
                    gate, "_s10_native_bound_engine_readback",
                    return_value={"engine_version": "v1.0.7"}))
                def pinned_read(*, detail, **unused):
                    return genuine.effective, detail["id"] != genuine.generation
                read = stack.enter_context(patch.object(
                    gate, "_read_pinned_effective", side_effect=pinned_read))
                state = PreviousRuntimeReceipt(
                    genuine.generation, manifest["root_sha256"],
                    old_id, old["candidate"], "ready", 5, 2)
                previous_read = stack.enter_context(patch(
                    "neutral_schema3_previous_preimage.attest_prepared_previous_under_fd9",
                    return_value=state))
                native = stack.enter_context(patch(
                    "neutral_schema3_previous_physical.attest_previous_physical_under_fd9",
                    return_value=physical))
                result = gate.native_plan_original_prepared_fd9(disabled)
                self.assertEqual(result.lifecycle_proposal, "STOP")
                self.assertEqual(result.decision.kind,
                                 "NO_CHANGE" if pinned else "RESTART_REQUIRED")
                self.assertEqual(result.previous_generation, old_id)
                self.assertEqual(result.candidate_root_sha256,
                                 manifest["root_sha256"])
                self.assertIs(result.previous_physical, physical)
                self.assertEqual(result.authorization, "NONE")
                self.assertFalse(result.physical_transition_allowed)
                self.assertFalse(result.promotion_allowed)
                self.assertTrue(result.final_original_fd9_reattest_required)
                self.assertGreaterEqual(read.call_count, 2)
                self.assertEqual(engine.call_count, 2)
                previous_read.assert_called_once_with(
                    generation=genuine.generation,
                    native=genuine.native,
                    effective=genuine.effective, enabled=False)
                native.assert_called_once_with(
                    generation=genuine.generation,
                    native=genuine.native,
                    effective=genuine.effective, enabled=False)
                self.assertEqual(store.read(), before)
        self.assertEqual({
            file.name: file.read_bytes()
            for file in (fixture.work / "candidate.xml",
                         fixture.work / "bundle-seal.json")}, original_files)

    def test_s10_running_off_refuses_incomplete_owner_and_active_wan_forgery(self):
        """Synthetic seams refuse before any lifecycle dispatcher/action."""
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_schema3_previous_physical import (
            CompletePriorPreimage, PreviousPhysicalRefused)
        from neutral_schema3_previous_preimage import PreviousRuntimeReceipt
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_native_parity import NativeParity
        # Strict exact-type check runs before any filesystem or physical probe.
        malformed = gate.SourceGateReceipt(
            mode="list", candidate_input_sha256="a" * 64,
            managed_locators=(),
            status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            generation="d" * 32, original_seal_sha256="e" * 64,
            native=NativeParity(
                "list", "a" * 64, "a" * 64, "ORIGINAL_NONAUTO_NO_SOURCE_MAP",
                0, 1, 0, (), (), "a" * 64, 19000, 19099),
            effective=EffectiveSnapshot("a" * 64, "a" * 64, (), (), 0),
            requested_enabled="0")
        with patch("voice_ipfw_adapter.require_lifecycle_lock"), \
             patch.object(gate.sys, "platform", "freebsd"), \
             patch.object(gate.os, "geteuid", return_value=0), \
             patch.object(gate, "_s10_native_bound_engine_readback") as engine, \
             self.assertRaises(OriginalSourceGateRefused):
            gate.native_plan_original_prepared_fd9(malformed)
        engine.assert_not_called()

        # No running-owner physical proof means no STOP proposal. The
        # original stopped/cold reader is NOT a fallback for this route.
        genuine = gate.SourceGateReceipt(
            mode="list", candidate_input_sha256="a" * 64,
            managed_locators=(),
            status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            generation="d" * 32, original_seal_sha256="e" * 64,
            native=NativeParity(
                "list", "a" * 64, "a" * 64, "ORIGINAL_NONAUTO_NO_SOURCE_MAP",
                0, 1, 0, (), (), "a" * 64, 19000, 19099),
            effective=EffectiveSnapshot("a" * 64, "a" * 64, (), (), 0),
            requested_enabled=False)
        previous = {"id": "f" * 32, "candidate": "b" * 64}
        before = {"phase": "prepared",
                  "detail": {"id": genuine.generation, "base": "b" * 64},
                  "previous": previous,
                  "manifest": {"root_sha256": "c" * 64,
                               "seal_sha256": genuine.original_seal_sha256}}
        def pinned_read(*, detail, **unused):
            return genuine.effective, False
        for case in ("old-owner-failed", "unexpected-wan", "journal-raced"):
            with self.subTest(case=case), ExitStack() as stack:
                store = Mock(read=Mock(return_value=before))
                if case == "journal-raced":
                    store.read.side_effect = [before, {**before, "phase": "restored"}]
                stack.enter_context(patch(
                    "shared_apply_operation.SharedApplyOperation", return_value=store))
                stack.enter_context(patch(
                    "voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                stack.enter_context(patch.object(
                    gate, "_s10_native_bound_engine_readback",
                    return_value={"engine_version": "v1.0.7"}))
                stack.enter_context(patch.object(
                    gate, "_read_pinned_effective", side_effect=pinned_read))
                witness = CompletePriorPreimage(
                    genuine.generation, "c" * 64, previous["id"],
                    "d" * 64, "d" * 64, previous["candidate"],
                    "tun0", 1, "birth", 2, "birth", "e" * 64)
                state = PreviousRuntimeReceipt(
                    genuine.generation, "c" * 64, previous["id"],
                    previous["candidate"], "ready", 5, 2)
                stack.enter_context(patch(
                    "neutral_schema3_previous_preimage.attest_prepared_previous_under_fd9",
                    return_value=state))
                native = stack.enter_context(patch(
                    "neutral_schema3_previous_physical.attest_previous_physical_under_fd9",
                    side_effect=(PreviousPhysicalRefused("unsafe")
                                 if case == "old-owner-failed" else None),
                    return_value=witness))
                with self.assertRaises(OriginalSourceGateRefused):
                    gate.native_plan_original_prepared_fd9(genuine)
                if case == "journal-raced":
                    native.assert_called_once()


    def test_s10_stopped_and_strict_cold_proposals_never_authorize_action(self):
        """Synthetic owner/FD9 result seams; original physical proofs stay unmodified.

        This test intentionally does NOT claim an installed stopped owner.
        The other S10 tests attest the actual P2e root in isolation.
        """
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_native_parity import NativeParity
        from neutral_schema3_previous_preimage import PreviousRuntimeReceipt
        from neutral_schema3_quiescent_preimage import QuiescentPreimage

        effective = EffectiveSnapshot("a" * 64, "a" * 64, (), (), 0)
        native = NativeParity(
            "list", "a" * 64, "a" * 64, "ORIGINAL_NONAUTO_NO_SOURCE_MAP",
            0, 1, 0, (), (), "a" * 64, 19000, 19099)
        source = gate.SourceGateReceipt(
            mode="list", candidate_input_sha256="a" * 64,
            managed_locators=(), status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            generation="d" * 32, original_seal_sha256="e" * 64,
            native=native, effective=effective, requested_enabled=True)
        detail = {"id": source.generation, "base": "b" * 64,
                  "candidate": "c" * 64}
        pin = {"root_sha256": "4" * 64,
               "seal_sha256": source.original_seal_sha256}
        former = {"id": "f" * 32, "candidate": detail["base"]}
        cases = (
            ("stopped-off", True, False, False, "SAVE_ONLY"),
            ("stopped-on", True, True, False, "START"),
            ("stopped-pinned-off", True, False, True, "SAVE_ONLY"),
            ("stopped-pinned-on", True, True, True, "START"),
            ("stopped-pinned-idle", True, True, True, "START"),
            ("cold-off", False, False, False, "SAVE_ONLY"),
            ("cold-on", False, True, False, "START"),
        )
        for name, has_prior, enabled, pinned, action in cases:
            with self.subTest(name=name), ExitStack() as stack:
                candidate = replace(source, requested_enabled=enabled)
                record = {"phase": "prepared", "detail": detail,
                          "manifest": pin}
                if has_prior:
                    record["previous"] = former
                if pinned:
                    record["previous_manifest"] = {"root_sha256": "5" * 64}
                store = Mock(read=Mock(return_value=record))
                stack.enter_context(patch(
                    "shared_apply_operation.SharedApplyOperation", return_value=store))
                lock = stack.enter_context(patch(
                    "voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                engine = stack.enter_context(patch.object(
                    gate, "_s10_native_bound_engine_readback",
                    return_value={"engine_version": "v1.0.7"}))
                old_enabled = False  # prior STOPPED can be saved as OFF
                def pinned_effective(*, detail, **unused):
                    return (effective,
                            enabled if detail["id"] == source.generation
                            else old_enabled)
                read = stack.enter_context(patch.object(
                    gate, "_read_pinned_effective", side_effect=pinned_effective))
                observed = PreviousRuntimeReceipt(
                    candidate.generation, pin["root_sha256"],
                    former["id"], former["candidate"], "stopped", 0, 0)
                previous_read = stack.enter_context(patch(
                    "neutral_schema3_previous_preimage.attest_prepared_previous_under_fd9",
                    return_value=observed))
                proof = QuiescentPreimage(
                    candidate.generation, pin["root_sha256"],
                    former["id"] if has_prior else None,
                    "6" * 64 if has_prior else None,
                    detail["base"], detail["candidate"],
                    "tun0" if enabled else None,
                    "committed-stopped" if has_prior else "first-install-empty",
                    "native-managed-kernel-empty",
                    ("inert-idle-producer" if name == "stopped-pinned-idle" else
                     "inert-no-producer-data" if has_prior else "no-prior-data"),
                    idle_producer=((1, 2, 0, "a" * 64), (1, 3, 0, "a" * 64))
                    if name == "stopped-pinned-idle" else None)
                quiescent = stack.enter_context(patch(
                    "neutral_schema3_quiescent_preimage.attest_quiescent_under_fd9",
                    return_value=proof))
                running = stack.enter_context(patch(
                    "neutral_schema3_previous_physical.attest_previous_physical_under_fd9"))
                result = gate.native_plan_original_prepared_fd9(candidate)
                self.assertEqual(result.lifecycle_proposal, action)
                self.assertEqual(result.decision.kind,
                                 "NO_CHANGE" if pinned else "RESTART_REQUIRED")
                self.assertEqual(result.previous_generation,
                                 former["id"] if has_prior else None)
                self.assertEqual(result.previous_root_sha256,
                                 "5" * 64 if pinned else None)
                self.assertIs(result.previous_physical, proof)
                self.assertEqual(result.authorization, "NONE")
                self.assertFalse(result.physical_transition_allowed)
                self.assertFalse(result.promotion_allowed)
                self.assertTrue(result.final_original_fd9_reattest_required)
                self.assertEqual(engine.call_count, 2)
                self.assertEqual(read.call_count, 4 if pinned else 2)
                self.assertGreaterEqual(lock.call_count, 2)
                if has_prior:
                    previous_read.assert_called_once()
                else:
                    previous_read.assert_not_called()
                quiescent.assert_called_once_with(
                    generation=candidate.generation, native=native,
                    effective=effective, enabled=enabled)
                running.assert_not_called()
                self.assertEqual(store.read(), record)
                if name == "stopped-pinned-idle":
                    for idle in (None, (), ((1, 2), (1, 3))):
                        quiescent.return_value = replace(proof, idle_producer=idle)
                        with self.assertRaises(gate.OriginalSourceGateRefused):
                            gate.native_plan_original_prepared_fd9(candidate)

    def test_s10_wrong_state_incomplete_owner_cannot_fall_through(self):
        """A READY failure never becomes STOPPED; bad cold cannot become START."""
        from contextlib import ExitStack
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_native_parity import NativeParity
        from neutral_schema3_previous_preimage import PreviousRuntimeReceipt
        from neutral_schema3_previous_physical import PreviousPhysicalRefused
        from neutral_schema3_quiescent_preimage import (
            QuiescentPreimage, QuiescentPreimageRefused)

        effective = EffectiveSnapshot("a" * 64, "a" * 64, (), (), 0)
        native = NativeParity(
            "list", "a" * 64, "a" * 64, "ORIGINAL_NONAUTO_NO_SOURCE_MAP",
            0, 1, 0, (), (), "a" * 64, 19000, 19099)
        source = gate.SourceGateReceipt(
            "list", "a" * 64, (),
            status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            generation="d" * 32, original_seal_sha256="e" * 64,
            native=native, effective=effective, requested_enabled=True)
        former = {"id": "f" * 32, "candidate": "b" * 64}
        detail = {"id": source.generation, "base": former["candidate"],
                  "candidate": "c" * 64}
        pin = {"root_sha256": "4" * 64, "seal_sha256": source.original_seal_sha256}
        for case in ("ready-old-owner-failed", "stopped-retirement-failed",
                     "cold-foreign-active", "stopped-wan-forged",
                     "stopped-unknown", "cold-has-prior-pin"):
            with self.subTest(case=case), ExitStack() as stack:
                cold = case.startswith("cold-")
                record = {"phase": "prepared", "detail": detail, "manifest": pin}
                if not cold:
                    record["previous"] = former
                if case == "cold-has-prior-pin":
                    record["previous_manifest"] = {"root_sha256": "5" * 64}
                store = Mock(read=Mock(return_value=record))
                stack.enter_context(patch(
                    "shared_apply_operation.SharedApplyOperation", return_value=store))
                stack.enter_context(patch(
                    "voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(gate.sys, "platform", "freebsd"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                engine = stack.enter_context(patch.object(
                    gate, "_s10_native_bound_engine_readback",
                    return_value={"engine_version": "v1.0.7"}))
                candidate = (replace(source, requested_enabled=False)
                             if case == "stopped-wan-forged" else source)
                stack.enter_context(patch.object(
                    gate, "_read_pinned_effective",
                    return_value=(effective, candidate.requested_enabled)))
                state = ("ready" if case == "ready-old-owner-failed"
                         else "foreign" if case == "stopped-unknown"
                         else "stopped")
                previous = stack.enter_context(patch(
                    "neutral_schema3_previous_preimage.attest_prepared_previous_under_fd9",
                    return_value=PreviousRuntimeReceipt(
                        source.generation, pin["root_sha256"],
                        former["id"], former["candidate"], state, 0, 0)))
                running = stack.enter_context(patch(
                    "neutral_schema3_previous_physical.attest_previous_physical_under_fd9",
                    side_effect=PreviousPhysicalRefused("native-owner-missing")))
                proof = QuiescentPreimage(
                    source.generation, pin["root_sha256"],
                    former["id"] if not cold else None,
                    "6" * 64 if not cold else None,
                    detail["base"], detail["candidate"],
                    "tun0", "committed-stopped" if not cold else "first-install-empty",
                    "native-managed-kernel-empty",
                    "inert-no-producer-data" if not cold else "no-prior-data")
                if case == "cold-foreign-active":
                    proof = replace(proof, old_state="committed-stopped",
                                    previous_generation=former["id"])
                # An OFF candidate must refuse a fabricated active WAN.
                quiescent = stack.enter_context(patch(
                    "neutral_schema3_quiescent_preimage.attest_quiescent_under_fd9",
                    side_effect=(QuiescentPreimageRefused("retirement-incomplete")
                                 if case == "stopped-retirement-failed" else None),
                    return_value=proof))
                with self.assertRaises(OriginalSourceGateRefused):
                    gate.native_plan_original_prepared_fd9(candidate)
                if case == "ready-old-owner-failed":
                    running.assert_called_once()
                    quiescent.assert_not_called()
                elif case in ("stopped-retirement-failed", "stopped-wan-forged"):
                    running.assert_not_called()
                    quiescent.assert_called_once()
                else:
                    running.assert_not_called()
                if case == "cold-has-prior-pin":
                    engine.assert_not_called()
                    previous.assert_not_called()
                    quiescent.assert_not_called()
                self.assertEqual(store.read(), record)


    def test_s10_found_prepared_source_cas_readonly(self):
        """Injected native lock/CAS seams, never a physical Found qualification."""
        from contextlib import ExitStack, contextmanager
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_native_parity import NativeParity
        from auto_detect_destination_commit import DestinationRefused

        raw = b'{"sealed":"original-found-plan"}'
        seal = b'{"sealed":"original-bundle"}'
        operation = "d" * 32
        detail = {"id": operation, "base": "b" * 64, "candidate": "c" * 64}
        expected = gate.SourceGateReceipt(
            "list", "a" * 64, (),
            status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
            generation=operation, original_seal_sha256=hashlib.sha256(seal).hexdigest(),
            native=NativeParity("list", "a" * 64, "a" * 64,
                                "ORIGINAL_NONAUTO_NO_SOURCE_MAP",
                                0, 1, 0, (), (), "a" * 64, 19000, 19099),
            effective=EffectiveSnapshot("a" * 64, "a" * 64, (), (), 0),
            requested_enabled=True)
        inputs = original_input(STRATEGY, mode="list", exclude="", exclude_ipset="")
        wire = MARKER + b"\0" + b"\0".join(inputs[k] for k in FIELDS) + b"\0"
        for case in ("ok", "wrong-phase", "wrong-plan", "prior-pin",
                     "old-config-drift", "first-cas", "late-cas",
                     "wrong-seal", "journal-drift", "plan-drift",
                     "config-fd-lost"):
            with self.subTest(case=case), ExitStack() as stack:
                record = {"phase": "prepared", "detail": detail,
                          "found": {"plan_sha256": hashlib.sha256(raw).hexdigest()}}
                if case == "wrong-phase":
                    record["phase"] = "found-files-writing"
                if case == "wrong-plan":
                    record["found"]["plan_sha256"] = "0" * 64
                if case == "prior-pin":
                    record["previous_manifest"] = {}
                if case == "old-config-drift":
                    record["previous"] = {"candidate": "0" * 64}
                store = Mock()
                store.read.return_value = record
                rows = {"original": "rows"}
                targets = {"original": "targets"}
                verified = {"validated": "rows"}
                held = [False]
                @contextmanager
                def p2(*args):
                    self.assertFalse(held[0], "recursive P2")
                    held[0] = True
                    try:
                        yield
                    finally:
                        held[0] = False

                def attest():
                    self.assertTrue(held[0])
                    if case == "config-fd-lost" and cas.call_count:
                        raise DestinationRefused("config_fd_changed")
                    return True

                def observe(*args, **kwargs):
                    self.assertTrue(held[0])
                    if case == "first-cas" or (case == "late-cas" and cas.call_count == 2):
                        raise DestinationRefused("planned_preimage_drift")

                def source(*args):
                    self.assertFalse(held[0], "source reader needs same P2")
                    if case == "journal-drift":
                        store.read.return_value = {**record, "phase": "restored"}
                    return (replace(expected, original_seal_sha256="0" * 64)
                            if case == "wrong-seal" else expected)

                stack.enter_context(patch.object(gate.sys, "platform", "freebsd"))
                stack.enter_context(patch.object(gate.os, "geteuid", return_value=0))
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                context = stack.enter_context(patch(
                    "auto_detect_destination_commit._native_found_wal_context",
                    return_value=(store, record, raw, rows, targets, attest)))
                stack.enter_context(patch(
                    "auto_detect_destination_commit._qualified_shared_found_batch",
                    return_value=verified))
                stack.enter_context(patch(
                    "auto_detect_destination_commit.exclusive_destination_lock",
                    side_effect=p2))
                cas = stack.enter_context(patch(
                    "auto_detect_effective_known._verify_planned_preimages_locked",
                    side_effect=observe))
                stack.enter_context(patch.object(
                    gate, "_read", side_effect=lambda path, *args:
                        seal if path.name == "bundle-seal.json" else
                        (b"changed" if case == "plan-drift" else raw)))
                bridge = stack.enter_context(patch.object(
                    gate, "native_original_bound_effective_fd9", side_effect=source))
                if case == "ok":
                    receipt = gate.native_attest_found_prepared_fd9(operation, wire, 4)
                    self.assertIs(receipt.source, expected)
                    self.assertEqual(receipt.plan_sha256, hashlib.sha256(raw).hexdigest())
                    self.assertEqual(receipt.config_base_sha256, detail["base"])
                    self.assertEqual(receipt.config_candidate_sha256, detail["candidate"])
                    self.assertEqual(receipt.authorization, "NONE")
                    self.assertFalse(receipt.physical_transition_allowed)
                    self.assertFalse(receipt.promotion_allowed)
                    self.assertTrue(receipt.final_original_fd9_reattest_required)
                    self.assertEqual(cas.call_count, 2)
                    bridge.assert_called_once_with(operation, wire, None)
                else:
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate.native_attest_found_prepared_fd9(operation, wire, 4)
                context.assert_called_once_with(operation, 4)
                store._persist_record.assert_not_called()
                store.advance.assert_not_called()
                store.bind_prepared_manifest.assert_not_called()
                self.assertFalse(held[0])


    def test_found_root_binding_preserves_original_source_fence_and_p2(self):
        from contextlib import ExitStack, contextmanager
        from unittest.mock import Mock
        from neutral_root_stage import PreparedRootReceipt

        operation = "d" * 32
        base = "b" * 64
        candidate_sha = "c" * 64
        plan = b'{"sealed":"original-found-plan"}'
        seal = b'{"sealed":"original-bundle"}'
        plan_sha = hashlib.sha256(plan).hexdigest()
        seal_sha = hashlib.sha256(seal).hexdigest()
        old = {"id": "e" * 32, "candidate": base}
        old_pin = {"generation": old["id"], "root_sha256": "a" * 64}
        pending = {"phase": "prepared", "detail": {
            "id": operation, "base": base, "candidate": candidate_sha},
            "found": {"plan_sha256": plan_sha}, "previous": old,
            "previous_manifest": old_pin}
        source = gate.SourceGateReceipt(
            "list", "f" * 64, (), generation=operation,
            original_args_sha256="a" * 64, final_args_sha256="a" * 64,
            original_seal_sha256=seal_sha, requested_enabled=False)
        first = gate.FoundPreparedSourceReceipt(source, plan_sha, base, candidate_sha)
        staged = PreparedRootReceipt(operation, "1" * 64, seal_sha, candidate_sha)
        bound = dict(pending, manifest={
            "schema": 1, "generation": operation, "root_sha256": staged.root_sha256,
            "seal_sha256": seal_sha, "candidate_sha256": candidate_sha})

        for drift in ("none", "base", "prebind", "postbind"):
            with self.subTest(drift=drift), ExitStack() as stack:
                held = [False]
                state = [pending]
                store = Mock()
                store.read.side_effect = lambda: state[0]
                store.root = Path("/disposable/journal")
                @contextmanager
                def p2(*args):
                    self.assertFalse(held[0], "nested original P2")
                    held[0] = True
                    try:
                        yield
                    finally:
                        held[0] = False
                def original_source(*args, **kwargs):
                    self.assertFalse(held[0], "original source reader needs P2")
                    self.assertEqual(state[0], pending)
                    return first
                def stage(**kwargs):
                    self.assertTrue(held[0])
                    self.assertEqual(kwargs["found_plan_sha256"], plan_sha)
                    return staged
                def bind(**kwargs):
                    self.assertTrue(held[0])
                    self.assertEqual(kwargs["found_plan_sha256"], plan_sha)
                    state[0] = bound
                    return bound
                def cas(*args, **kwargs):
                    self.assertTrue(held[0])
                    if ((drift == "prebind" and check.call_count == 2) or
                            (drift == "postbind" and check.call_count == 3)):
                        raise ValueError("simulated CAS drift")

                store.bind_prepared_manifest.side_effect = bind
                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback",
                                                 return_value={"engine": "same"}))
                stack.enter_context(patch(
                    "auto_detect_destination_commit._native_found_wal_context",
                    return_value=(store, pending, plan, {}, {}, lambda: True)))
                stack.enter_context(patch(
                    "auto_detect_destination_commit._qualified_shared_found_batch",
                    return_value={}))
                stack.enter_context(patch(
                    "auto_detect_destination_commit.exclusive_destination_lock",
                    side_effect=p2))
                check = stack.enter_context(patch(
                    "auto_detect_effective_known._verify_planned_preimages_locked",
                    side_effect=cas))
                reader = stack.enter_context(patch.object(
                    gate, "native_attest_found_prepared_fd9", side_effect=original_source))
                candidate = Mock(sha256=staged.root_sha256)
                stack.enter_context(patch("neutral_root_stage.attest_prepared_source_root",
                                          return_value=candidate))
                writer = stack.enter_context(patch("neutral_root_stage._stage_candidate",
                                                   side_effect=stage))
                stack.enter_context(patch("neutral_root_stage._verify_original_pinned_root"))
                stack.enter_context(patch.object(
                    gate, "_read", side_effect=lambda path, *args:
                    seal if path.name == "bundle-seal.json" else plan))
                if drift == "none":
                    self.assertEqual(gate.native_bind_found_prepared_fd9(
                        operation, b"native-wire", 4, config_digest=base), (first, staged))
                    self.assertEqual(state[0], bound)
                    self.assertEqual(check.call_count, 3)
                else:
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate.native_bind_found_prepared_fd9(
                            operation, b"native-wire", 4,
                            config_digest="0" * 64 if drift == "base" else base)
                    self.assertEqual(state[0], bound if drift == "postbind" else pending)
                if drift == "base":
                    reader.assert_not_called()
                    writer.assert_not_called()
                else:
                    reader.assert_called_once_with(
                        operation, b"native-wire", 4, _expected_record=pending)
                self.assertFalse(held[0])


    def test_found_bound_semantic_uses_existing_diff_and_original_p2(self):
        from contextlib import ExitStack, contextmanager
        from unittest.mock import Mock
        from neutral_effective_diff import EffectiveSnapshot
        from neutral_native_parity import NativeParity
        from neutral_root_bound_preflight import BoundRootReceipt
        from neutral_schema3_quiescent_preimage import QuiescentPreimage

        op, old_id = "d" * 32, "e" * 32
        base, digest, seal, root_sha = "a" * 64, "b" * 64, "c" * 64, "d" * 64
        raw = b"original sealed found plan"
        plan_sha = hashlib.sha256(raw).hexdigest()
        prior = {"id": old_id, "candidate": base}
        pin = {"schema": 1, "root_sha256": root_sha,
               "seal_sha256": seal, "candidate_sha256": digest}
        old_pin = {"schema": 1, "root_sha256": "e" * 64}
        links = (("hostlist-youtube.txt", "1" * 64),
                 ("hostlist-user.txt", "2" * 64))
        old_effective = EffectiveSnapshot("3" * 64, "4" * 64, links, (), 0)
        changed = (("hostlist-youtube.txt", "5" * 64), links[1])
        candidate = replace(old_effective, linked=changed)
        native = NativeParity("list", "4" * 64, "4" * 64, "absent",
                              0, 1, 0, (), (), "6" * 64, 19000, 19001)
        for case in ("legacy", "single", "multiple-active", "multiple-source",
                     "stopped", "stopped-qualified", "stopped-proof-drift",
                     "disabled", "bad-base", "cas-drift", "pid-drift",
                     "epoch", "epoch-drift", "epoch-refusal"):
            with self.subTest(case=case), ExitStack() as stack:
                effective = (replace(candidate, linked=(changed[0],
                    ("hostlist-user.txt", "7" * 64)))
                    if case == "multiple-active" else candidate)
                enabled = case != "disabled"
                source = gate.SourceGateReceipt(
                    "list", "8" * 64, (),
                    status="ORIGINAL_SEALED_POSTPROMOTION_PARITY_ONLY",
                    generation=op, original_seal_sha256=seal,
                    native=native, effective=effective, requested_enabled=enabled)
                witness = gate.FoundPreparedSourceReceipt(
                    source, plan_sha, base, digest)
                before = {"phase": "prepared", "detail": {
                    "id": op, "base": base, "candidate": digest},
                    "found": {"plan_sha256": plan_sha}, "previous": prior,
                    "manifest": pin}
                stopped_qualified = case in ("stopped-qualified", "stopped-proof-drift")
                if stopped_qualified:
                    before["detail"]["page"] = prior["page"] = "strategies"
                    before["found"]["runtime_mode"] = "1"
                else:
                    prior.pop("page", None)
                if case != "legacy":
                    before["previous_manifest"] = {
                        **old_pin, "schema": 2 if case.startswith("epoch") else 1}
                store = Mock(read=Mock(return_value=before))
                store.root = Path("/disposable/journal")
                verified = {"youtube": (b"old", b"new"), "auto": (
                    b"old", b"new" if case == "multiple-source" else b"old")}
                held = [False]

                @contextmanager
                def p2(*args):
                    self.assertFalse(held[0])
                    held[0] = True
                    try:
                        yield
                    finally:
                        held[0] = False

                def check(*args, **kwargs):
                    self.assertTrue(held[0])
                    if case == "cas-drift" and cas.call_count == 2:
                        raise ValueError("changed original preimage")

                def read_pinned(*, detail, **kwargs):
                    self.assertTrue(held[0])
                    return (effective, enabled) if detail["id"] == op else (
                        old_effective, True)

                stack.enter_context(patch("voice_ipfw_adapter.require_lifecycle_lock"))
                stack.enter_context(patch(
                    "auto_detect_destination_commit._native_found_wal_context",
                    return_value=(store, before, raw, {}, {}, lambda: True)))
                stack.enter_context(patch(
                    "auto_detect_destination_commit._qualified_shared_found_batch",
                    return_value=verified))
                stack.enter_context(patch(
                    "auto_detect_destination_commit.exclusive_destination_lock", side_effect=p2))
                cas = stack.enter_context(patch(
                    "auto_detect_effective_known._verify_planned_preimages_locked", side_effect=check))
                stack.enter_context(patch.object(gate, "_s10_native_bound_engine_readback",
                                                 return_value={"engine_version": "v1.0.7"}))
                stack.enter_context(patch.object(gate, "_read_pinned_effective",
                                                 side_effect=read_pinned))
                bound = stack.enter_context(patch(
                    "neutral_root_bound_preflight._attest_bound_candidate",
                    return_value=BoundRootReceipt(op, root_sha, seal, digest)))
                stack.enter_context(patch(
                    "voice_live_inspect.examine_pending_found_previous",
                    return_value={"id": old_id,
                                  "state": "stopped" if case.startswith("stopped") else "ready"}))
                stack.enter_context(patch(
                    "neutral_schema3_previous_physical._full_prior_tree",
                    return_value="9" * 64))
                proof = QuiescentPreimage(op,root_sha,old_id,"9"*64,base,digest,
                    "wan0","committed-stopped","native-managed-kernel-empty",
                    "inert-no-producer-data")
                def stopped(*args, **kwargs):
                    self.assertTrue(held[0])
                    self.assertEqual((args,kwargs),((before,),{"config_fd":4,"config_digest":base}))
                    return replace(proof,verified_wan_device="wan1") if (
                        case=="stopped-proof-drift" and stopped_observer.call_count==2) else proof
                stopped_observer = stack.enter_context(patch(
                    "neutral_schema3_quiescent_preimage._attest_stopped_found_prepared_locked",
                    side_effect=stopped,create=True))
                from types import SimpleNamespace
                runtime = SimpleNamespace(pid=1733, started="birth")
                running = stack.enter_context(patch(
                    "neutral_schema3_previous_physical._running_native",
                    side_effect=[runtime, SimpleNamespace(pid=1733, started="other-birth")
                                 if case == "pid-drift" else runtime]))
                learning = SimpleNamespace(operation_id=old_id, generation=old_id,
                    owner_candidate_sha256=base, owner=runtime)
                epoch = stack.enter_context(patch(
                    "auto_detect_owner.attest_prepared_found_learning_predecessor",
                    side_effect=(ValueError("epoch absent") if case == "epoch-refusal"
                                 else [(learning, "1" * 64),
                                       (learning, ("2" if case == "epoch-drift" else "1") * 64)])))
                if case in ("bad-base", "cas-drift", "pid-drift",
                            "epoch-drift", "epoch-refusal", "stopped-proof-drift"):
                    with self.assertRaises(OriginalSourceGateRefused):
                        gate.native_plan_found_prepared_fd9(
                            witness, 4, config_digest="0" * 64 if case == "bad-base" else base)
                else:
                    receipt = gate.native_plan_found_prepared_fd9(witness, 4, config_digest=base)
                    self.assertEqual(receipt.decision.kind,
                        "RELOAD_SAFE_CANDIDATE" if case in ("single", "stopped", "stopped-qualified", "epoch")
                        else "RESTART_REQUIRED")
                    self.assertEqual(receipt.reload_candidate, case in ("single", "epoch"))
                    self.assertEqual(receipt.previous_running_epoch_sha256,
                                     "1" * 64 if case == "epoch" else None)
                    self.assertEqual(epoch.call_count, 2 if case == "epoch" else 0)
                    self.assertEqual(receipt.authorization, "NONE")
                    self.assertFalse(receipt.physical_transition_allowed)
                    self.assertFalse(receipt.promotion_allowed)
                    self.assertEqual(receipt.plan_sha256, plan_sha)
                    self.assertEqual(receipt.previous_root_sha256,
                                     None if case == "legacy" else old_pin["root_sha256"])
                    self.assertEqual(bound.call_count, 2)
                    self.assertEqual(bound.call_args.kwargs["found_plan_sha256"], plan_sha)
                    self.assertEqual(cas.call_count, 4 if stopped_qualified else 2)
                    self.assertEqual(running.call_count, 0 if case.startswith("stopped") else 2)
                    self.assertEqual(stopped_observer.call_count, 2 if stopped_qualified else 0)
                    self.assertEqual(getattr(receipt,"previous_stopped_preimage",None),
                                     proof if stopped_qualified else None)
                store._persist_record.assert_not_called()
                store.advance.assert_not_called()
                store.bind_prepared_manifest.assert_not_called()
                self.assertFalse(held[0])

if __name__ == "__main__":
    unittest.main(verbosity=2)
