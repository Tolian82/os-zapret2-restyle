#!/usr/bin/env python3
"""Original saved-Start coordinator against real modules and fsynced WAL.
Only native process/kernel, root seal, Config/P2a authority and epoch I/O
are doubled. No appliance state, real service or actual dvtws2 is touched.
"""
import contextlib
import copy
import os
from pathlib import Path
import subprocess
import sys
import types
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
    'src/opnsense/scripts/OPNsense/Zapret/backend'))
import auto_detect_effective_known as ek
import auto_detect_original_lock_handoff as locks
import auto_detect_origin_map as origin
import auto_detect_post_drop as post
import neutral_root_stage as roots
# Keep the real dispatcher for the focused pin tests; Coordinator.setUp
# doubles this entry for the orchestration tests only.
_ORIGINAL_VERIFY_OPERATION_PINS = roots.verify_original_operation_pins
import neutral_shared_apply_source_gate as source
import neutral_schema3_previous_physical as physical
import neutral_schema3_quiescent_preimage as q
import neutral_schema3_saved_wan_preimage as wan
import shared_apply_operation as op
import shared_apply_seal as seal
import voice_firewall_transaction as fw
import voice_ipfw_adapter as ipfw
import voice_live_inspect as live

_ORIGINAL_STAGED_ATTEST = q.attest_bound_quiescent_staged_under_fd9

OLD, NEW, RETRY = 'a'*32, 'b'*32, 'c'*32
DIG, OLD_ROOT, NEW_ROOT, TREE, NEW_TREE, SEED, READY = (x*64 for x in 'def1234')

def detail(i):
    return {'id':i,'page':'strategies','base':DIG,'candidate':DIG,'changed_fields':[]}

def pin(i, root):
    return {'schema':2,'generation':i,'root_sha256':root,
            'seal_sha256':'5'*64,'candidate_sha256':DIG}

class Coordinator(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack(); self.addCleanup(stack.close)
        self.t = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        actual_uid = os.geteuid()
        store_class = op.SharedApplyOperation
        secure = op._secure
        self.store = store_class(self.t/'journal', owner=0)
        # On portable non-root runners translate the test WAL owner to the
        # actual fixture owner, preserving real mode/inode checks.
        stack.enter_context(patch.object(op, '_secure',
            side_effect=lambda path, *, directory, owner: secure(path, directory=directory, owner=actual_uid)))
        self.initial = {'schema':1,'phase':'prepared','detail':detail(NEW),
            'previous':detail(OLD),'manifest':pin(NEW,NEW_ROOT),
            'previous_manifest':pin(OLD,OLD_ROOT)}
        self.store._persist_record(copy.deepcopy(self.initial))
        config = self.t/'config.xml'; config.write_bytes(b'<config/>')
        # Preserve the test runner's descriptor 4 if it is open.
        try: saved_fd = os.dup(4)
        except OSError: saved_fd = None
        fd = os.open(config, os.O_RDWR)
        if fd != 4: os.dup2(fd,4); os.close(fd)
        def restore():
            if saved_fd is None: os.close(4)
            else: os.dup2(saved_fd,4); os.close(saved_fd)
        stack.callback(restore)
        active = self.t/'runtime-v2'; active.mkdir()
        epochs = self.t/'epochs'; epochs.mkdir()
        self.idle = ((1,2,0,'6'*64),(1,3,0,'6'*64))
        self.preimage = q.QuiescentPreimage(NEW,NEW_ROOT,OLD,TREE,DIG,DIG,'lo0',
            'committed-stopped','native-managed-kernel-empty','original-epoch-ack-retired',
            retired_ready_sha256=READY,idle_producer=self.idle)
        self.running = object()
        self.staged = q.StagedBoundRuntimeReceipt(NEW,NEW_ROOT,DIG,NEW_TREE,TREE,self.running,
            'native-managed-kernel-staged',DIG,SEED,READY,None)
        self.final = physical.FinalBoundRuntimeReceipt(NEW,NEW_ROOT,DIG,NEW_TREE,self.running,
            '7'*64,'native-managed-kernel-final',SEED,READY,None)
        self.calls=[]
        self.reply = subprocess.CompletedProcess([],0,b'saved-start-physical=activated\n',b'')
        def launch(command, **kw):
            self.assertEqual(self.store.read()['phase'],'activating')
            self.assertEqual(command[-5:], ('shared-apply-saved-start-physical',NEW,DIG,'lo0','--inherited-queue'))
            self.assertEqual(kw['pass_fds'],(9,4,3)); self.calls.append('launch')
            return self.reply
        def epoch(record, **kw):
            self.assertEqual(self.store.read()['phase'],'epoch-finalizing')
            self.assertEqual(kw['activated_receipt'],self.staged)
            self.calls.append('epoch'); return {'pretraffic_sha256':SEED}
        def cleanup(*a,**kw):
            self.assertEqual(self.store.read()['phase'],'epoch-finalizing'); self.calls.append('ipfw')
        for module,name,value in (
            (op,'DEFAULT_ROOT',self.store.root), (op,'SharedApplyOperation',lambda *args, **kw:self.store),
            (seal,'WORK',self.t/'work'), (live,'COMMON_ACTIVE',active), (q,'EPOCH_ROOT',epochs),
            (locks,'CONFIG_PATH',config), (locks,'assert_inherited_config_fd',lambda *a,**kw:None),
            (roots,'verify_original_operation_pins',lambda **kw:None),
            (origin,'verify_learning_start_successor',lambda *a:None),
            (q,'_zero_processes',lambda *a:None), (q,'_cold_locked_producer',lambda *a:((READY,self.idle),self.idle)),
            (q,'_empty_kernel',lambda *a:'native-managed-kernel-empty'),
            (wan,'_native_wan_locked',lambda fd:'lo0'),
            (physical,'_full_prior_tree',lambda *a:TREE), (ipfw,'require_lifecycle_lock',lambda:None),
            (q,'_run_bound_restore_joined',launch),
            (q,'attest_bound_quiescent_staged_under_fd9',lambda *a,**kw:self.staged),
            (physical,'attest_bound_candidate_final_under_fd9',lambda *a,**kw:self.final),
            (ipfw,'shared_release_manifest',lambda *a:{'rule_base':19000,'rule_max':19099}),
            (ipfw,'FreeBSDIPFWAdapter',lambda *a,**kw:object()),
            (fw,'cleanup_committed',cleanup), (post,'native_finish_linked_bound_learning_epoch_locked',epoch),
        ): stack.enter_context(patch.object(module,name,value, create=name in (
                "native_finish_linked_bound_learning_epoch_locked",
                "_attest_restored_linked_start_retirement")))
        stack.enter_context(patch.object(sys,'platform','freebsd15'))
        stack.enter_context(patch.object(os,'geteuid',return_value=0))
        self.config=config
    def test_resume_saved_source_original_shell_frame(self):
        import shared_apply_render as render
        template = (b"TRAFFIC_ARGS=$(cat <<'EOF'\n--new\n\nEOF\n)\n"
                    b"USER_DOMAINS='example.org'\nHOSTLIST_MODE=auto\nDIVERT_PORT=1234\nWAN_IF=wan\n")
        with patch.object(render,"canonical_rendered_images",return_value={"zapret.conf":template}):
            frame = source._resume_saved_start_frame(b"<opnsense/>")
        parsed = source.decode_pipe(frame)
        self.assertEqual(parsed["strategy"],b"--new")
        self.assertEqual(parsed["user"],b"example.org")
        self.assertEqual(parsed["exclude_ipset"],b"")
        self.assertEqual((parsed["mode"],parsed["port"],parsed["wan"]),(b"auto",b"1234",b"wan"))
        with patch.object(render,"canonical_rendered_images",return_value={"zapret.conf":b"HOSTLIST_MODE=wrong\n"}):
            with self.assertRaises(source.OriginalSourceGateRefused):
                source._resume_saved_start_frame(b"<opnsense/>")

    def start(self):
        return ek._native_execute_saved_start_locked(NEW,DIG,config_fd=4,queue_fd=3)
    def test_changed_linked_durable_preimage_and_activated_pins(self):
        import hashlib
        from dataclasses import replace
        candidate = "9" * 64
        before = copy.deepcopy(self.initial)
        before["detail"].update(candidate=candidate, changed_fields=["general.autorestart"])
        before["manifest"]["candidate_sha256"] = candidate
        self.store._persist_record(before)
        empty = hashlib.sha256(b"").hexdigest()
        idle = ((1, 2, 0, empty), (1, 3, 0, empty))
        preimage = replace(self.preimage, config_candidate_sha256=candidate, idle_producer=idle)
        staged = replace(self.staged, observed_config_sha256=DIG)
        with patch.object(roots, "verify_original_operation_pins"), \
             patch.object(q, "attest_bound_quiescent_staged_under_fd9", return_value=staged), \
             patch.object(q, "_first_running_digest", return_value="8" * 64):
            # A source-only proposal cannot be substituted for an actual native witness.
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("activating", before, lambda: False,
                    linked_learning_preimage=preimage)
            self.assertEqual(self.store.read(), before)
            current = self.store._advance_bound_ordinary("activating", before, lambda: True,
                linked_learning_preimage=preimage)
            self.assertEqual(op._linked_learning_preimage(current), preimage)
            self.assertEqual(self.store.read(), current)
            self.assertNotIn("first_running_sha256", current)
            self.assertNotIn("stopped_predecessor", current)
            for bad in (
                    {**current, "linked_learning": {**current["linked_learning"], "wan": ""}},
                    {**current, "linked_learning": {**current["linked_learning"], "idle_producer":
                        [[1,2,0,empty],[1,2,0,empty]]}},
                    {**current, "linked_learning": {**current["linked_learning"], "pretraffic_sha256": SEED}},
                    {**current, "detail": {**current["detail"], "changed_fields": ["hostlist.mode"]}},
                    {**current, "phase": "committed"},
                    {**current, "stopped_predecessor": {"enabled": True}}):
                with self.assertRaises(op.SharedOperationError):
                    op._validate_record(bad)
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("activated", current, lambda: True)
            self.assertEqual(self.store.read(), current)
            activated, receipt = self.store._record_native_bound_activated(current,
                preimage=preimage, config_fd=4, config_digest=DIG, queue_fd=3)
            self.assertEqual(receipt, staged)
            self.assertEqual(activated["linked_learning"]["running_sha256"], "8" * 64)
            self.assertEqual(activated["linked_learning"]["pretraffic_sha256"], SEED)
            self.assertFalse(op._linked_learning_pins_match(activated, self.running, 4,
                                                            pretraffic_sha256="7"*64))
            self.assertTrue(op._linked_learning_pins_match(activated, self.running, 4,
                                                           pretraffic_sha256=SEED))
            # Native Config must now be candidate, not the old saved base.
            with self.assertRaises(op.SharedOperationError):
                self.store._record_native_bound_saved(activated, preimage=preimage,
                    activated_receipt=receipt, config_fd=4, config_digest=DIG, queue_fd=3)
            self.assertEqual(self.store.read(), activated)
            with patch.object(q, "attest_bound_quiescent_staged_under_fd9",
                              return_value=replace(staged, observed_config_sha256=candidate)):
                saved = self.store._record_native_bound_saved(activated, preimage=preimage,
                    activated_receipt=receipt, config_fd=4, config_digest=candidate, queue_fd=3)
            self.assertEqual(saved, {**activated, "phase": "epoch-finalizing"})
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("restored", saved, lambda: True)
            final = replace(self.final, config_sha256=candidate)
            with patch.object(physical, "attest_bound_candidate_final_under_fd9", return_value=final):
                result = self.store._finish_native_bound_ordinary(saved, config_fd=4,
                    config_digest=candidate, enabled=True, runtime_mode="1",
                    activated_receipt=receipt, queue_fd=3)
            expected = {**before, "phase": "committed"}
            self.assertEqual(result, expected)
            self.assertEqual(self.store.read(), expected)


    def test_running_changed_auto_detached_gate_is_read_only(self):
        import hashlib
        import json
        import shared_apply_render as render

        candidate = "9" * 64
        previous = {"schema": 1, "phase": "committed",
                    "detail": detail(OLD), "manifest": pin(OLD, OLD_ROOT)}
        self.store._persist_record(previous)
        work = self.t / "work"
        work.mkdir(mode=0o700)
        old, new = work / OLD, work / NEW
        for directory in (old, new):
            directory.mkdir(mode=0o700)
        old_xml = (b"<opnsense><OPNsense><Zapret><general><enabled>1</enabled>"
                   b"<waninterface>lo0</waninterface><autorestart>daily</autorestart>"
                   b"</general><hostlist><mode>auto</mode></hostlist></Zapret></OPNsense></opnsense>")
        changed_xml = old_xml.replace(b">daily<", b">off<")
        self.config.write_bytes(old_xml)
        (old / "candidate.xml").write_bytes(old_xml)
        (new / "candidate.xml").write_bytes(changed_xml)
        plan = {"result": "prepared", "page": "strategies", "dependencies": DIG,
                "changed_fields": ["general.autorestart"],
                "candidate": {"general": {"enabled": "1", "autorestart": "off"},
                              "hostlist": {"mode": "auto"}}}
        def put(value):
            (new / "plan.json").write_text(json.dumps(value))
        put(plan)
        for path in (old / "candidate.xml", new / "candidate.xml", new / "plan.json"):
            path.chmod(0o600)
        receipt = {"result": "prepared", "snapshot": candidate, "enabled": "1",
                   "changes": 1, "base": DIG, "candidate": candidate,
                   "fields": ["general.autorestart"]}
        uid = work.stat().st_uid
        regular = render.regular
        def signature():
            return {"sha256": {name: hashlib.sha256((new / name).read_bytes()).hexdigest()
                               for name in ("plan.json", "candidate.xml")}}
        with patch.object(render, "regular", side_effect=lambda p, owner, **kw: regular(p, uid, **kw)), \
             patch.object(op, "native_bound_start_preflight", return_value="running") as running, \
             patch.object(wan, "_native_preflight", return_value=receipt) as native, \
             patch.object(seal, "verify_seal", side_effect=lambda *a, **kw: signature()), \
             patch.object(origin, "verify_learning_changed_successor") as projection:
            gate = op.native_bound_running_changed_auto_gate
            self.assertEqual(gate(NEW), (OLD, candidate))
            projection.assert_not_called()
            self.assertEqual(gate(NEW, sealed=True), (OLD, candidate))
            projection.assert_called_with(old, new, DIG, candidate)
            self.assertEqual(self.store.read(), previous)
            self.assertEqual(self.config.read_bytes(), old_xml)
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_no_change_gate(NEW)
            for bad in ({**plan, "found_intent": {}},
                        {**plan, "changed_fields": ["general.waninterface"]},
                        {**plan, "dependencies": candidate}):
                put(bad)
                with self.assertRaises(op.SharedOperationError):
                    gate(NEW)
            put(plan)
            for bad in (changed_xml.replace(b">lo0<", b">em0<"), old_xml):
                (new / "candidate.xml").write_bytes(bad)
                with self.assertRaises(op.SharedOperationError):
                    gate(NEW)
            (new / "candidate.xml").write_bytes(changed_xml)
            native.return_value = {**receipt, "candidate": DIG, "snapshot": DIG}
            with self.assertRaises(op.SharedOperationError):
                gate(NEW)
            native.return_value = receipt
            self.config.write_bytes(old_xml.replace(b">lo0<", b">em0<"))
            with self.assertRaises(op.SharedOperationError):
                gate(NEW)
            self.config.write_bytes(old_xml)
            running.return_value = "stopped"
            with self.assertRaises(op.SharedOperationError):
                gate(NEW)
            running.return_value = "running"
            with patch.object(sys, "platform", "linux"):
                with self.assertRaises(op.SharedOperationError):
                    gate(NEW)
            self.assertEqual(self.store.read(), previous)
            self.assertEqual(self.config.read_bytes(), old_xml)
            self.assertEqual((new / "candidate.xml").read_bytes(), changed_xml)


    def test_retired_successor_preserves_exact_p1_postimages_in_new_seal(self):
        import hashlib
        import json
        work = self.t / "projection"
        work.mkdir()
        old, active, new = work / OLD, work / "active", work / NEW
        old_xml = (b"<opnsense><OPNsense><Zapret><general><enabled>1</enabled>"
                   b"<autorestart>daily</autorestart></general><hostlist><mode>auto</mode>"
                   b"</hostlist></Zapret></OPNsense></opnsense>")
        unchanged = {"result":"prepared","page":"strategies","dependencies":DIG,
                     "changed_fields":[],"candidate":{"general":{"enabled":"1"},
                     "hostlist":{"mode":"auto"}}}
        managed = {"managed/hostlist-youtube.txt":b"old.example\n",
                   "managed/hostlist-user.txt":b"user.example\n"}
        projected = {**managed,"managed/hostlist-youtube.txt":b"old.example\nnew.example\n"}
        files = {**managed,"dvtws.args":b"old-identity\n","ipfw.txt":b"original\n"}
        def create(root, data, *, plan=unchanged, xml=old_xml):
            root.mkdir()
            (root/"release").mkdir()
            (root/"release"/"managed").mkdir()
            for name, raw in data.items():
                (root/"release"/name).write_bytes(raw)
            (root/"candidate.xml").write_bytes(xml)
            (root/"plan.json").write_text(json.dumps(plan))
            return seal.create_seal(root,owner=uid)
        uid = work.stat().st_uid
        # The coordinator fixtures emulate root; hashing uses the actual
        # temp-directory owner and real immutable bundle seals.
        with patch.object(os,"geteuid",return_value=uid), \
             patch.object(origin,"_learning_successor_projection",return_value={"dvtws.args":b"new-identity\n"}), \
             patch.object(origin,"verify_learning_promotion"):
            create(old,files)
            active.mkdir()
            (active/"managed").mkdir()
            for name, raw in {**files,**projected}.items():
                (active/name).write_bytes(raw)
            retired = seal._release_hash(active,uid)
            original = seal.verify_seal(old,owner=uid)
            expected = tuple((name,hashlib.sha256(raw).hexdigest()) for name,raw in projected.items())
            next_files = {**files,**projected,"dvtws.args":b"new-identity\n"}
            create(new,next_files)
            proof = origin.verify_learning_retired_successor
            self.assertEqual(proof(old,new,DIG,DIG,retired),expected)
            observe = origin.observe_retired_managed_postimages
            self.assertEqual(observe(old, active, retired, owner=uid), expected)
            (active/"ipfw.txt").write_bytes(b"foreign\n")
            with self.assertRaises(origin.AttributionError):
                observe(old, active, retired, owner=uid)
            (active/"ipfw.txt").write_bytes(files["ipfw.txt"])
            project = origin._retired_managed_projection
            replacements = project(old/"release", expected, retired, owner=uid)
            self.assertEqual(tuple((name, after) for name, _, after in replacements), expected)
            self.assertEqual(seal._release_hash(old/"release",uid,replacements=replacements),retired)
            wrong_candidate = ((expected[0][0], hashlib.sha256(b"different.example\n").hexdigest()),
                               expected[1])
            for pins in (wrong_candidate, expected[::-1], expected[:1],
                         (expected[0],expected[0]), (("ipfw.txt",expected[0][1]),expected[1]),
                         ((expected[0][0],"bad"),expected[1])):
                with self.assertRaises(origin.AttributionError):
                    project(old/"release",pins,retired,owner=uid)
            self.assertEqual(seal.verify_seal(old,owner=uid),original)
            for changes, retired_hash in (
                    ({"managed/hostlist-youtube.txt":managed["managed/hostlist-youtube.txt"]},retired),
                    ({"managed/hostlist-user.txt":b"foreign.example\n"},retired),
                    ({"ipfw.txt":b"foreign\n"},retired),
                    ({}, "0"*64)):
                # Separate fresh immutable candidate; never re-seal one.
                trial = work / ("%032x" % (len(list(work.iterdir()))+1))
                create(trial,{**next_files,**changes})
                with self.assertRaises(origin.AttributionError):
                    proof(old,trial,DIG,DIG,retired_hash)
            trial = work / ("f"*32)
            changed = {**unchanged,"changed_fields":["general.autorestart"],
                       "candidate":{"general":{"enabled":"1","autorestart":"off"},
                                    "hostlist":{"mode":"auto"}}}
            create(trial,next_files,plan=changed,xml=old_xml.replace(b">daily<",b">off<"))
            self.assertEqual(proof(old,trial,DIG,"9"*64,retired),expected)

    def test_running_auto_retirement_intent_durable_and_fenced(self):
        import hashlib
        import json
        from auto_detect_owner import LearningGenerationProof, OwnerToken
        import auto_detect_owner as owner
        from auto_detect_epoch_receipts import EpochReceipts

        previous = {"schema": 1, "phase": "committed", "detail": detail(OLD),
                    "manifest": pin(OLD, OLD_ROOT),
                    "first_running_sha256": "1" * 64, "first_pretraffic_sha256": "2" * 64}
        self.store._persist_record(previous)
        proof = LearningGenerationProof(OwnerToken(123, "Mon Dec  1 01:00:00 2025",
            "/usr/local/bin/dvtws2"), OLD, OLD, DIG, "3"*64, "4"*64, ((1,"n","p"),))
        seal_raw = b'{"sha256":{"release":"abc"}}'
        with patch.object(op, "native_bound_running_changed_auto_gate", return_value=(OLD, "9"*64)) as gate, \
             patch.object(owner, "attest_learning_running_generation", return_value=proof) as running, \
             patch.object(origin, "_capture_file", return_value=seal_raw), \
             patch.object(EpochReceipts, "verify_learning_stopped_epoch", return_value={"epoch": OLD}), \
             patch.object(seal, "verify_seal", return_value=json.loads(seal_raw)):
            record_intent = op.native_bound_running_changed_auto_record_intent
            original_config = self.config.read_bytes()
            # Exact owner witness is mandatory, failure before fsync preserves the old record.
            running.return_value = types.SimpleNamespace()
            with self.assertRaises(op.SharedOperationError):
                record_intent(NEW)
            self.assertEqual(self.store.read(), previous)
            running.return_value = proof
            gate.side_effect = [(OLD, "9"*64), (OLD, "8"*64)]
            with self.assertRaises(op.SharedOperationError):
                record_intent(NEW)
            self.assertEqual(self.store.read(), previous)
            gate.side_effect = None
            result = record_intent(NEW)
            self.assertEqual(result["phase"], op.RUNNING_AUTO_RETIRING)
            self.assertEqual(result["previous"], previous["detail"])
            self.assertEqual(result["previous_manifest"], previous["manifest"])
            self.assertEqual(result["running_auto_retirement"]["previous_record"], previous)
            self.assertEqual(result["running_auto_retirement"]["candidate_seal_sha256"],
                             hashlib.sha256(seal_raw).hexdigest())
            self.assertEqual(self.store.read(), result)
            self.assertEqual(self.config.read_bytes(), original_config)
            self.assertEqual(list(self.store.root.iterdir()), [self.store.root / op.RECORD])
            self.assertIsNone(op.committed_owner(result))
            self.assertIsNone(op.committed_manifest(result))
            for action in (None, "common-apply", "strategy-lab-native", "common-recover-activating"):
                self.assertFalse(op.native_lifecycle_gate(action, root=self.store.root)["safe_to_mutate"])
            with self.assertRaises(op.SharedOperationError):
                self.store.advance("prepared", detail(RETRY))
            with self.assertRaises(op.SharedOperationError):
                self.store.advance("restored", result["detail"])
            with self.assertRaises(op.SharedOperationError):
                record_intent(NEW)
            for bad in (
                    {**result, "phase": "prepared"},
                    {k:v for k,v in result.items() if k != "running_auto_retirement"},
                    {**result, "detail": {**result["detail"], "candidate": DIG}},
                    {**result, "previous_manifest": pin(OLD, NEW_ROOT)},
                    {**result, "running_auto_retirement": {
                        **result["running_auto_retirement"], "previous_record": result}},
                    {**result, "running_auto_retirement": {
                        **result["running_auto_retirement"], "candidate_seal_sha256": "bad"}}):
                with self.assertRaises(op.SharedOperationError):
                    op._validate_record(bad)
            self.assertEqual(self.store.read(), result)
            # The only warm recovery writes the same original WAL, never
            # a new Config, process, epoch or candidate. No ordinary
            # Start return string or partially stopped owner may clear it.
            with patch.object(op, "native_bound_start_preflight", return_value="stopped") as warm, \
                 patch.object(q, "_reject_cold_recovery_residue") as residue:
                cancel = op.native_bound_running_auto_cancel_intent
                with self.assertRaises(op.SharedOperationError):
                    cancel(NEW)
                self.assertEqual(self.store.read(), result)
                warm.return_value = "running"
                with self.assertRaises(op.SharedOperationError):
                    cancel(NEW)
                warm.return_value = "running-auto-retirement-warm"
                (q.EPOCH_ROOT / NEW).mkdir()
                with self.assertRaises(op.SharedOperationError):
                    cancel(NEW)
                (q.EPOCH_ROOT / NEW).rmdir()
                active = live.COMMON_ACTIVE
                stage = active.parent / f".{active.name}.stage.{NEW}"
                stage.mkdir()
                with self.assertRaises(op.SharedOperationError):
                    cancel(NEW)
                stage.rmdir()
                with patch.object(origin, "_capture_file", return_value=b'{"other":1}'):
                    with self.assertRaises(op.SharedOperationError):
                        cancel(NEW)
                self.assertEqual(self.store.read(), result)
                self.assertEqual(cancel(NEW), previous)
                self.assertEqual(self.store.read(), previous)
                warm.assert_called_with(OLD, "strategies", _running_auto_retirement=result)
                self.assertEqual(self.config.read_bytes(), original_config)
                self.assertEqual(list(self.store.root.iterdir()), [self.store.root / op.RECORD])

    def test_pending_auto_cleanup_preserves_running_intent(self):
        import auto_detect_owner as owner
        from auto_detect_epoch_receipts import EpochReceipts
        import hashlib
        previous = {"schema": 1, "phase": "committed", "detail": detail(OLD),
                    "manifest": pin(OLD, OLD_ROOT),
                    "first_running_sha256": "1"*64, "first_pretraffic_sha256": "2"*64}
        candidate = {**detail(NEW), "candidate": "9"*64, "changed_fields": ["general.autorestart"]}
        pending = {"schema": 1, "phase": op.RUNNING_AUTO_RETIRING,
            "detail": candidate, "previous": previous["detail"],
            "previous_manifest": previous["manifest"],
            "running_auto_retirement": {"schema": 1, "previous_record": previous,
                "candidate_seal_sha256": "8"*64, "running_proof_sha256": "7"*64}}
        self.store._persist_record(pending)
        proof = owner.StopFinalizationProof(OLD, DIG, 123, "Mon Dec  1 01:00:00 2025",
                                             "3"*64, "4"*64)
        config = self.config.read_bytes()
        manifest = {"rule_base":19000, "rule_max":19099, "rules":{19000:"rule"}, "tables":{}}
        def resume(adapter, observed):
            checkpoint = self.store.read()
            self.assertEqual(checkpoint["phase"], op.RUNNING_AUTO_RETIRING)
            self.assertEqual(checkpoint["running_auto_retirement"], pending["running_auto_retirement"])
            self.assertEqual(checkpoint["stop_cleanup"]["pid"], proof.pid)
            self.assertEqual(observed, manifest)
        with patch.object(op, "native_bound_auto_stop_gate", return_value=proof) as gate, \
             patch.object(ipfw, "shared_release_manifest", return_value=manifest), \
             patch.object(fw, "resume_original_stop_cleanup", side_effect=resume) as actuator, \
             patch.object(fw, "verify_prior_state") as verify:
            cleanup = op.native_bound_stop_cleanup
            with self.assertRaises(op.SharedOperationError):
                cleanup(OLD, "begin")
            gate.assert_not_called()
            cleanup(OLD, "begin", _pending_auto_retirement=pending)
            checkpoint = self.store.read()
            self.assertEqual({k:v for k,v in checkpoint.items() if k != "stop_cleanup"}, pending)
            self.assertEqual(checkpoint["stop_cleanup"]["operation_id"], OLD)
            self.assertEqual(checkpoint["stop_cleanup"]["seal_sha256"], previous["manifest"]["seal_sha256"])
            self.assertIsNone(op.committed_owner(checkpoint))
            actuator.assert_not_called()
            with self.assertRaises(op.SharedOperationError):
                cleanup(OLD, "resume", _pending_auto_retirement=pending)
            with self.assertRaises(op.SharedOperationError):
                cleanup(OLD, "finish", _pending_auto_retirement=checkpoint)
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_running_auto_cancel_intent(NEW)
            for key, value in (("operation_id", NEW), ("seal_sha256", "0"*64)):
                bad = {**checkpoint, "stop_cleanup": {**checkpoint["stop_cleanup"], key:value}}
                with self.assertRaises(op.SharedOperationError):
                    op._validate_record(bad)
            cleanup(OLD, "inspect", _pending_auto_retirement=checkpoint)
            actuator.assert_not_called()
            cleanup(OLD, "resume", _pending_auto_retirement=checkpoint)
            actuator.assert_called_once()
            verify.assert_called_once()
            self.assertEqual(self.store.read(), checkpoint)
            self.assertEqual(self.config.read_bytes(), config)
            self.assertEqual(list(self.store.root.iterdir()), [self.store.root / op.RECORD])

    def test_pending_auto_retirement_coordinator_resumes_only_original_effects(self):
        import hashlib
        import json
        import auto_detect_owner as owner
        import auto_detect_minute as minute
        previous = {"schema": 1, "phase": "committed", "detail": detail(OLD),
                    "manifest": pin(OLD, OLD_ROOT),
                    "first_running_sha256": "1"*64, "first_pretraffic_sha256": "2"*64}
        candidate = {**detail(NEW), "candidate": "9"*64, "changed_fields": ["general.autorestart"]}
        raw = b'{"sha256":{"release":"abc"}}'
        pending = {"schema": 1, "phase": op.RUNNING_AUTO_RETIRING,
            "detail": candidate, "previous": previous["detail"],
            "previous_manifest": previous["manifest"],
            "running_auto_retirement": {"schema": 1, "previous_record": previous,
                "candidate_seal_sha256": hashlib.sha256(raw).hexdigest(),
                "running_proof_sha256": "7"*64}}
        cleanup = {"operation_id": OLD, "candidate_sha256": DIG, "pid": 123,
            "started": "Mon Dec  1 01:00:00 2025", "argv_sha256": "3"*64,
            "epoch_sha256": "4"*64, "schema":1, "stage":"cleanup",
            "seal_sha256": previous["manifest"]["seal_sha256"],
            "observed_at":"2026-12-03T08:30:00Z"}
        checkpoint = {**pending, "stop_cleanup": cleanup}
        proof = owner.LearningGenerationProof(
            owner.OwnerToken(123, cleanup["started"], "/usr/local/bin/dvtws2"),
            OLD, OLD, DIG, "3"*64, "4"*64, ((1,"n","p"),))
        scope = owner.PendingAutoLearningScope(OLD, "f"*64)
        config = self.config.read_bytes()
        manifest = {"rule_base":19000, "rule_max":19099, "rules":{19000:"rule"}, "tables":{}}
        empty = {**manifest, "rules":{}}
        native = {"result":"prepared", "snapshot":candidate["candidate"],
            "enabled":"1", "changes":1, "base":DIG,
            "candidate":candidate["candidate"], "fields":["general.autorestart"]}
        with patch.object(owner.PendingAutoLearningScope, "from_record", return_value=scope), \
             patch.object(owner.PendingAutoLearningScope, "read_record", return_value=checkpoint), \
             patch.object(owner.PendingAutoLearningScope, "__call__", return_value=proof), \
             patch.object(owner.PendingAutoLearningScope, "require_empty_ipfw", return_value=proof), \
             patch.object(origin, "_capture_file", return_value=raw) as capture, \
             patch.object(origin, "verify_learning_changed_successor"), \
             patch.object(seal, "verify_seal", return_value=json.loads(raw)), \
             patch.object(wan, "_native_preflight", return_value=native) as preflight, \
             patch.object(q, "_reject_cold_recovery_residue"), \
             patch.object(ipfw, "shared_release_manifest", return_value=manifest), \
             patch.object(fw, "plan_original_stop_cleanup", return_value=(empty, ())) as plan, \
             patch.object(op, "native_bound_stop_cleanup") as actuator, \
             patch.object(minute, "native_retire_once") as retire, \
             patch.object(minute, "native_retired_ready") as ready:
            run = op.native_bound_pending_auto_retire
            self.store._persist_record(pending)
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            retire.assert_not_called()
            self.store._persist_record(checkpoint)
            with self.assertRaises(op.SharedOperationError):
                run(RETRY)
            with patch.object(origin, "_capture_file", return_value=b'{"bad":1}'):
                with self.assertRaises(op.SharedOperationError):
                    run(NEW)
            preflight.return_value = {**native, "base":"0"*64}
            with self.assertRaises(wan.SavedWanPreimageRefused):
                run(NEW)
            preflight.return_value = native
            retire.assert_not_called()
            actuator.assert_not_called()
            # Empty kernel: resume original P1, then terminal retirement,
            # without requiring old managed-tree equality for physical Stop.
            responses = iter(("processed","idle"))
            def cycle(**kwargs):
                self.assertIs(kwargs["_pending_auto_scope"], scope)
                self.assertEqual(self.store.read(), checkpoint)
                print("auto-detect-retire="+next(responses))
                return 0
            def ready_ok(**kwargs):
                self.assertIs(kwargs["_pending_auto_scope"], scope)
                print("auto-detect-retire=ready")
                return 0
            retire.side_effect = cycle
            ready.side_effect = ready_ok
            self.assertEqual(run(NEW), checkpoint)
            self.assertEqual(retire.call_count, 2)
            ready.assert_called_once_with(_pending_auto_scope=scope)
            actuator.assert_not_called()
            # Only exact ordered remaining original rules/tables invoke
            # existing physical cleanup; old WAL remains pending throughout.
            for remaining in ((manifest,()), (empty,(("retired","table",()),))):
                plan.return_value = remaining
                retire.side_effect = lambda **kw: (print("auto-detect-retire=idle"),0)[1]
                actuator.reset_mock()
                self.assertEqual(run(NEW), checkpoint)
                actuator.assert_called_once_with(OLD,"resume",_pending_auto_retirement=checkpoint)
            plan.return_value = (empty,())
            actuator.reset_mock()
            ready.side_effect = lambda **kw: 69
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            retire.side_effect = lambda **kw: 69
            ready.reset_mock()
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            ready.assert_not_called()
            retire.side_effect = lambda **kw: (print("auto-detect-retire=processed"),0)[1]
            retire.reset_mock()
            with self.assertRaisesRegex(op.SharedOperationError, "budget exhausted"):
                run(NEW)
            self.assertEqual(retire.call_count,16)
            actuator.assert_not_called()
            ready.assert_not_called()
            self.assertEqual(self.store.read(), checkpoint)
            self.assertIsNone(op.committed_owner(checkpoint))
            # The shell's private dispatcher checks both IDs and never
            # replays signals after the durable cleanup checkpoint.
            with patch.object(op, "_observe_pending_auto_retirement", return_value=(proof,raw,native)), \
                 patch.object(op, "native_bound_auto_stop_gate") as stop_gate, \
                 patch.object(op, "native_bound_pending_auto_retire", return_value=checkpoint) as retire_step:
                step = op.native_bound_pending_auto_stop_step
                self.assertEqual(step(NEW,OLD,"classify"),"cleanup")
                for action in ("warm","continuation","finalization","cleanup-begin"):
                    with self.assertRaises(op.SharedOperationError):
                        step(NEW,OLD,action)
                with self.assertRaises(op.SharedOperationError):
                    step(RETRY,OLD,"retire")
                self.assertEqual(step(NEW,OLD,"retire"),"retired")
                retire_step.assert_called_once_with(NEW)
                stop_gate.assert_not_called()
            self.assertEqual(self.config.read_bytes(),config)
            self.assertEqual(list(self.store.root.iterdir()), [self.store.root / op.RECORD])

    def test_running_auto_retired_handoff_persists_original_running_obligation(self):
        import hashlib
        import auto_detect_owner as owner
        import auto_detect_minute as minute
        previous = {"schema": 1, "phase": "committed", "detail": detail(OLD),
                    "manifest": pin(OLD, OLD_ROOT),
                    "first_running_sha256": "1"*64, "first_pretraffic_sha256": "2"*64}
        candidate = {**detail(NEW), "candidate": "9"*64, "changed_fields": ["general.autorestart"]}
        pending = {"schema": 1, "phase": op.RUNNING_AUTO_RETIRING,
            "detail": candidate, "previous": previous["detail"],
            "previous_manifest": previous["manifest"],
            "running_auto_retirement": {"schema": 1, "previous_record": previous,
                "candidate_seal_sha256": "8"*64, "running_proof_sha256": "7"*64}}
        cleanup = {"operation_id": OLD, "candidate_sha256": DIG, "pid": 123,
            "started": "Mon Dec  1 01:00:00 2025", "argv_sha256": "3"*64,
            "epoch_sha256": "4"*64, "schema":1, "stage":"cleanup",
            "seal_sha256": previous["manifest"]["seal_sha256"],
            "observed_at":"2026-12-03T08:30:00Z"}
        checkpoint = {**pending, "stop_cleanup": cleanup}
        scope = owner.PendingAutoLearningScope(OLD, owner.PendingAutoLearningScope._digest(checkpoint))
        proof = object()
        empty = hashlib.sha256(b"").hexdigest()
        idle = ((1,2,0,empty),(1,3,0,empty))
        config = self.config.read_bytes()
        managed_bytes = {"hostlist-youtube.txt":b"youtube.example\n",
                         "hostlist-user.txt":b"user.example\n"}
        pins = tuple(("managed/"+name,hashlib.sha256(data).hexdigest())
                     for name,data in managed_bytes.items())
        from unittest.mock import MagicMock
        queue = MagicMock(root=q.PRODUCER_ROOT, uid=0)
        receipts = types.SimpleNamespace(root=q.EPOCH_ROOT)
        def ready_ok(**kwargs):
            self.assertIs(kwargs["_pending_auto_scope"], scope)
            print("auto-detect-retire=ready")
            return 0
        with patch.object(owner.PendingAutoLearningScope, "from_record", return_value=scope), \
             patch.object(owner.PendingAutoLearningScope, "require_empty_ipfw", return_value=proof), \
             patch.object(op, "_observe_pending_auto_retirement", return_value=(proof,b"seal","config")), \
             patch.object(op, "_native_bound_terminal_acked_tree", return_value=TREE) as tree, \
             patch.object(origin, "observe_retired_managed_postimages", return_value=pins) as observe_pins, \
             patch.object(post, "_original_epoch_queue", return_value=(queue,receipts)), \
             patch.object(q, "_retired_ready_digest", return_value=READY), \
             patch.object(q, "_verify_retired_history"), \
             patch.object(q, "_verify_idle_producer", return_value=idle), \
             patch.object(minute, "native_retired_ready", side_effect=ready_ok) as ready, \
             patch.object(minute, "native_retire_once") as p1, \
             patch.object(op, "native_bound_stop_cleanup") as cleanup_actuator:
            run = op.native_bound_pending_auto_record_prepared
            self.store._persist_record(pending)
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            self.store._persist_record(checkpoint)
            with self.assertRaises(op.SharedOperationError):
                run(RETRY)
            ready.side_effect = lambda **kw: 69
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            tree.assert_not_called()
            ready.side_effect = ready_ok
            tree.side_effect = [TREE, NEW_TREE]
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            self.assertEqual(self.store.read(),checkpoint)
            tree.side_effect = None
            observe_pins.side_effect = [pins, ((pins[0][0], "c"*64), pins[1])]
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            self.assertEqual(self.store.read(),checkpoint)
            observe_pins.side_effect = None
            result = run(NEW)
            self.assertEqual(result["phase"], "prepared")
            marker = result["running_auto_origin"]
            self.assertEqual(marker["schema"], 2)
            self.assertEqual(marker["retired_postimages"], [list(row) for row in pins])
            legacy = copy.deepcopy(result)
            legacy["running_auto_origin"]["schema"] = 1
            del legacy["running_auto_origin"]["retired_postimages"]
            op._validate_record(legacy)
            for invalid in ([], [list(row) for row in pins[::-1]],
                            [list(pins[0]), list(pins[0])],
                            [[pins[0][0], "bad"], list(pins[1])]):
                with self.assertRaises(op.SharedOperationError):
                    op._validate_record({**result, "running_auto_origin":
                        {**marker, "retired_postimages": invalid}})
            self.assertEqual(marker["retirement"], pending["running_auto_retirement"])
            self.assertEqual(marker["cleanup"], cleanup)
            self.assertEqual(marker["wal_sha256"], scope.wal_sha256)
            self.assertEqual(marker["retired_tree_sha256"], TREE)
            self.assertEqual(marker["retired_ready_sha256"], READY)
            self.assertEqual(marker["idle_producer"], [list(row) for row in idle])
            self.assertEqual(self.store.read(), result)
            self.assertIsNone(op.committed_owner(result))
            # Real native sealed rebuild and saved-recovery gates must pass
            # the independently ACK-qualified retired pair, not derive it
            # from the proposed successor. Native I/O seams alone are doubled.
            from unittest.mock import Mock
            import shared_apply_render as render
            work = seal.WORK / RETRY
            plan = b"{}"
            changed_config = {"result":"prepared", "snapshot":candidate["candidate"], "enabled":"1",
                "changes":1, "base":DIG, "candidate":candidate["candidate"],
                "fields":["general.autorestart"]}
            saved_config = {"result":"prepared", "snapshot":DIG, "enabled":"1",
                "changes":0, "base":DIG, "candidate":DIG, "fields":[]}
            for gate, record, receipt in (
                (op.native_bound_running_auto_rebuild_gate, result, changed_config),
                (op.native_bound_running_auto_recovery_candidate_gate,
                    {**result,"phase":op.RUNNING_AUTO_RESTORE_REQUIRED}, saved_config)):
                self.store._persist_record(record)
                history = (proof,TREE,READY,idle,pins,receipt)
                with contextlib.ExitStack() as native:
                    for module,name,kwargs in (
                        (op,"native_bound_running_auto_recovery_gate",{"return_value":history}),
                        (origin,"_capture_file",{"side_effect":lambda path,*a: plan if path.name == "plan.json" else config}),
                        (render,"regular",{}),
                        (op,"_changed_auto_plan_scope",{}), (op,"_saved_start_plan_scope",{}),
                        (wan,"_native_preflight",{"return_value":receipt}),
                        (seal,"verify_seal",{"return_value":{"id":RETRY}})):
                        native.enter_context(patch.object(module,name,**kwargs))
                    project = native.enter_context(patch.object(origin,"verify_learning_retired_successor",return_value=pins))
                    gate(NEW, RETRY, sealed=True)
                    self.assertGreaterEqual(project.call_count, 2)
                    for call in project.call_args_list:
                        self.assertEqual(call.args,(seal.WORK / OLD,work,DIG,receipt["candidate"],TREE))
                        self.assertEqual(call.kwargs,{"retired_postimages":pins})
                    project.return_value = ((pins[0][0],"0"*64),pins[1])
                    with self.assertRaises(op.SharedOperationError):
                        gate(NEW, RETRY, sealed=True)
                    self.assertEqual(self.store.read(), record)
            self.store._persist_record(result)
            # Both unbound and bound preactivation refusals must retain
            # original RUNNING intent; no generic restored owner is visible.
            from unittest.mock import Mock
            with patch.object(op, "native_bound_running_auto_recovery_gate") as recover:
                recover.side_effect = [(proof,TREE), (proof,NEW_TREE)]
                with self.assertRaises(op.SharedOperationError):
                    op.native_bound_running_auto_abort_prepared(NEW)
                self.assertEqual(self.store.read(),result)
                recover.side_effect = None
                recover.return_value = (proof,TREE)
                aborted = op.native_bound_running_auto_abort_prepared(NEW)
                self.assertEqual(aborted, {**result,"phase":op.RUNNING_AUTO_RESTORE_REQUIRED})
                self.assertIsNone(op.committed_owner(aborted))
                self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                with self.assertRaises(op.SharedOperationError):
                    op.native_bound_running_auto_abort_prepared(NEW)
                self.store._persist_record(result)
            self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
            with self.assertRaises(op.SharedOperationError):
                self.store.recover_prepared(NEW, lambda: True)
            with self.assertRaises(op.SharedOperationError):
                self.store.advance("restored",candidate)
            with self.assertRaises(op.SharedOperationError):
                run(NEW)
            for key, value in (("wal_sha256","0"*64), ("idle_producer", [[1,2,0,empty]]*2),
                               ("cleanup",{**cleanup,"pid":456})):
                with self.assertRaises(op.SharedOperationError):
                    op._validate_record({**result,"running_auto_origin":{**marker,key:value}})
            bound = {**result, "manifest":{**pin(NEW,NEW_ROOT),
                "candidate_sha256":candidate["candidate"], "seal_sha256":"8"*64}}
            op._validate_record(bound)
            with self.assertRaises(op.SharedOperationError):
                op._validate_record({**bound,"manifest":{**bound["manifest"],"seal_sha256":"0"*64}})
            # Transfer both pre-bind and bound failures to a fresh saved
            # Config ID in the actual original fsynced WAL. No launcher.
            import json
            fresh_seal = {"id": RETRY, "schema": 1, "sha256": {"release": NEW_TREE}}
            raw = json.dumps(fresh_seal).encode()
            transfer = op.native_bound_running_auto_recovery_record_prepared
            for failed in (result, bound):
                failed = {**failed, "phase": op.RUNNING_AUTO_RESTORE_REQUIRED}
                self.store._persist_record(failed)
                with patch.object(op, "native_bound_running_auto_recovery_candidate_gate") as gate, patch.object(origin, "_capture_file", return_value=raw), patch.object(seal, "verify_seal", return_value=fresh_seal):
                    gate.side_effect = op.SharedOperationError("changed retired postimage")
                    with self.assertRaises(op.SharedOperationError):
                        transfer(NEW, RETRY)
                    self.assertEqual(self.store.read(), failed)
                    gate.side_effect = None
                    successor = transfer(NEW, RETRY)
                    self.assertEqual(gate.call_count, 3)
                    self.assertEqual(self.store.read(), successor)
                    self.assertEqual(successor["phase"], "prepared")
                    self.assertEqual(successor["detail"], detail(RETRY))
                    self.assertEqual(successor["previous"], previous["detail"])
                    saved_origin = successor["running_auto_origin"]
                    self.assertEqual({k:v for k,v in saved_origin.items() if k != "recovery"}, marker)
                    self.assertEqual(saved_origin["recovery"], {
                        "schema": 1, "failed_detail": failed["detail"],
                        "failed_manifest": failed.get("manifest"),
                        "failed_wal_sha256": owner.PendingAutoLearningScope._digest(failed),
                        "candidate_seal_sha256": hashlib.sha256(raw).hexdigest()})
                    with patch.object(origin, "verify_learning_retired_successor", return_value=pins) as project:
                        self.assertEqual(origin.verify_learning_recovery_successor(successor, self.t), pins)
                        project.assert_called_once_with(self.t / OLD, self.t / RETRY,
                            successor["detail"]["base"], successor["detail"]["candidate"],
                            saved_origin["retired_tree_sha256"], retired_postimages=pins)
                        project.return_value = ((pins[0][0], "0"*64), pins[1])
                        with self.assertRaises(origin.AttributionError):
                            origin.verify_learning_recovery_successor(successor, self.t)
                    self.assertIsNone(op.committed_owner(successor))
                    self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                    with self.assertRaises(op.SharedOperationError):
                        transfer(NEW, RETRY)
                    with self.assertRaises(op.SharedOperationError):
                        self.store.recover_prepared(RETRY, lambda: True)
                    corrupted = copy.deepcopy(successor)
                    corrupted["running_auto_origin"]["retired_postimages"][0][1] = "0"*64
                    with self.assertRaises(op.SharedOperationError):
                        op._validate_record(corrupted)
                    corrupted = copy.deepcopy(successor)
                    corrupted["running_auto_origin"]["recovery"]["failed_detail"]["candidate"] = "0"*64
                    with self.assertRaises(op.SharedOperationError):
                        op._validate_record(corrupted)
                    corrupted = copy.deepcopy(successor)
                    corrupted["detail"]["candidate"] = "0"*64
                    with self.assertRaises(op.SharedOperationError):
                        op._validate_record(corrupted)
                    if failed.get("manifest") is not None:
                        corrupted = copy.deepcopy(successor)
                        corrupted["running_auto_origin"]["recovery"]["failed_manifest"] = None
                        with self.assertRaises(op.SharedOperationError):
                            op._validate_record(corrupted)
            # Rebuild the same exact schedule intention with a fresh ID
            # after retirement, not by modifying the original seal.
            self.store._persist_record(result)
            rebuild = op.native_bound_running_auto_rebuild_record_prepared
            with contextlib.ExitStack() as rebuild_stack:
                gate = rebuild_stack.enter_context(patch.object(op,"native_bound_running_auto_rebuild_gate"))
                rebuild_stack.enter_context(patch.object(origin,"_capture_file",return_value=raw))
                rebuild_stack.enter_context(patch.object(seal,"verify_seal",return_value=fresh_seal))
                gate.side_effect = op.SharedOperationError("retired postimage changed")
                with self.assertRaises(op.SharedOperationError):
                    rebuild(NEW, RETRY)
                self.assertEqual(self.store.read(),result)
                gate.side_effect = None
                rebuilt = rebuild(NEW,RETRY)
                self.assertEqual(self.store.read(),rebuilt)
                self.assertEqual(rebuilt["detail"],{**candidate,"id":RETRY})
                self.assertEqual(rebuilt["running_auto_origin"]["rebuilt"],{
                    "schema":1,"original_detail":candidate,
                    "prepared_wal_sha256":owner.PendingAutoLearningScope._digest(result),
                    "candidate_seal_sha256":hashlib.sha256(raw).hexdigest()})
                self.assertIsNone(op.committed_owner(rebuilt))
                self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                with self.assertRaises(op.SharedOperationError):
                    rebuild(NEW, RETRY)
                for bad in (
                    {**rebuilt,"detail":{**rebuilt["detail"],"candidate":"0"*64}},
                    {**rebuilt,"running_auto_origin":{**rebuilt["running_auto_origin"],
                        "rebuilt":{**rebuilt["running_auto_origin"]["rebuilt"],"prepared_wal_sha256":"0"*64}}},
                    {**rebuilt,"detail":{**rebuilt["detail"],"id":NEW}}):
                    with self.assertRaises(op.SharedOperationError):
                        op._validate_record(bad)
                # The actual recovery gate must re-attest the transferred
                # candidate against the independently read original live pair.
                import auto_detect_learning_retirement as retirement
                with contextlib.ExitStack() as actual_recovery:
                    retired_scope = Mock()
                    retired_scope.read_record.return_value = rebuilt
                    retired_scope.require_empty_ipfw.return_value = proof
                    for module,name,kwargs in (
                        (owner.RetiredRunningAutoScope,"from_record",{"return_value":retired_scope}),
                        (origin,"_capture_file",{"side_effect":lambda path,*a: managed_bytes.get(path.name,raw)}),
                        (wan,"_native_preflight",{"return_value":changed_config}),
                        (q,"_reject_cold_recovery_residue",{}), (q,"_present",{"return_value":False}),
                        (seal,"_release_hash",{"return_value":TREE}),
                        (retirement,"retired_learning_stopped",{"return_value":True})):
                        actual_recovery.enter_context(patch.object(module,name,**kwargs))
                    project = actual_recovery.enter_context(patch.object(origin,"verify_learning_retired_successor",return_value=pins))
                    self.assertEqual(op.native_bound_running_auto_recovery_gate(RETRY),
                                     (proof,TREE,READY,idle,pins,changed_config))
                    self.assertGreaterEqual(project.call_count,2)
                    for call in project.call_args_list:
                        self.assertEqual(call.args,(seal.WORK / OLD,seal.WORK / RETRY,DIG,candidate["candidate"],TREE))
                        self.assertEqual(call.kwargs,{"retired_postimages":pins})
                    project.return_value = ((pins[0][0],"0"*64),pins[1])
                    with self.assertRaises(op.SharedOperationError):
                        op.native_bound_running_auto_recovery_gate(RETRY)
                    self.assertEqual(self.store.read(),rebuilt)
                    project.reset_mock()
                    with patch.object(origin,"_capture_file",side_effect=lambda path,*a:
                            b"changed" if path.name == "hostlist-youtube.txt" else managed_bytes.get(path.name,raw)):
                        with self.assertRaises(op.SharedOperationError):
                            op.native_bound_running_auto_recovery_gate(RETRY)
                    project.assert_not_called()
                    self.assertEqual(self.store.read(),rebuilt)
                rebuilt_bound = {**rebuilt,"manifest":{**pin(RETRY,NEW_ROOT),
                    "candidate_sha256":candidate["candidate"],"seal_sha256":hashlib.sha256(raw).hexdigest()}}
                op._validate_record(rebuilt_bound)
                rebuilt_failed = {**rebuilt_bound,"phase":op.RUNNING_AUTO_RESTORE_REQUIRED}
                self.store._persist_record(rebuilt_failed)
                # A subsequent saved recovery retains BOTH immutable prior
                # attempts, rather than losing the initial retirement intent.
                new_recovery = "e"*32
                saved_seal = {**fresh_seal,"id":new_recovery}
                saved_raw = json.dumps(saved_seal).encode()
                with contextlib.ExitStack() as saved_stack:
                    saved_stack.enter_context(patch.object(op,"native_bound_running_auto_recovery_candidate_gate"))
                    saved_stack.enter_context(patch.object(origin,"_capture_file",return_value=saved_raw))
                    saved_stack.enter_context(patch.object(seal,"verify_seal",return_value=saved_seal))
                    after_rebuild = transfer(RETRY,new_recovery)
                self.assertEqual(after_rebuild["detail"],detail(new_recovery))
                self.assertEqual(after_rebuild["running_auto_origin"]["rebuilt"],rebuilt["running_auto_origin"]["rebuilt"])
                self.assertEqual(after_rebuild["running_auto_origin"]["recovery"]["failed_detail"],rebuilt["detail"])
                self.assertEqual(after_rebuild["running_auto_origin"]["recovery"]["failed_manifest"],rebuilt_bound["manifest"])
                self.assertEqual(self.store.read(),after_rebuild)
                self.assertTrue(op._running_auto_retired_projection(rebuilt_bound))
                self.assertTrue(op._running_auto_retired_projection(after_rebuild))
                self.assertFalse(op._running_auto_recovery_attempt(rebuilt_bound))
                self.assertTrue(op._running_auto_recovery_attempt(after_rebuild))
                self.assertFalse(op._running_auto_retired_projection(bound))
                # Real locked changed coordinator selects retired projection,
                # not the ordinary original sealed tree. Both are doubled
                # only at the physical/source boundaries.
                from dataclasses import replace
                import auto_detect_owner as ao
                self.store._persist_record(rebuilt_bound)
                value = b'{"candidate":{"general":{"autorestart":"off"}}}'
                with contextlib.ExitStack() as projection_stack:
                    for module,name,kwargs in (
                        (origin,"verify_learning_recovery_successor",{}),
                        (origin,"verify_learning_changed_successor",{"side_effect":AssertionError("ordinary projection")}),
                        (physical,"_recovery_prior_tree",{"return_value":TREE}),
                        (physical,"_full_prior_tree",{"side_effect":AssertionError("ordinary tree")}),
                        (ao,"_secure_bytes",{"return_value":value}),
                        (op,"_changed_auto_plan_scope",{"return_value":"off"}),
                        (op,"_changed_auto_model_scope",{}),
                        (q,"_cold_locked_producer",{"return_value":((READY,idle),idle)}),
                    ):
                        projection_stack.enter_context(patch.object(module,name,**kwargs))
                    selected, verified = ek._native_saved_start_preimage_locked(RETRY,DIG,
                        config_fd=4,queue_fd=3,changed=True)
                    self.assertEqual(selected,rebuilt_bound)
                    self.assertEqual(verified,replace(self.preimage,generation=RETRY,
                        config_candidate_sha256=candidate["candidate"],idle_producer=idle))
                    with patch.object(physical,"_recovery_prior_tree",return_value=NEW_TREE):
                        with self.assertRaises(op.SharedOperationError):
                            ek._native_saved_start_preimage_locked(RETRY,DIG,config_fd=4,queue_fd=3,changed=True)
                self.assertEqual(self.store.read(),rebuilt_bound)
            # Only dedicated recovery selection exposes original pending IDs.
            self.assertEqual(op._running_auto_recovery_selection(bound),
                             "running-auto-prepared " + NEW + " strategies")
            self.assertEqual(op._running_auto_recovery_selection({**bound, "phase": op.RUNNING_AUTO_RESTORE_REQUIRED}),
                             "running-auto-restore-required " + NEW + " strategies")
            self.assertEqual(op._running_auto_recovery_selection(successor),
                             "running-auto-recovery-unbound-prepared " + RETRY + " strategies")
            self.store._persist_record(successor)
            resumed = {**successor, "manifest": {**pin(RETRY,NEW_ROOT),
                "seal_sha256": saved_origin["recovery"]["candidate_seal_sha256"]}}
            xml = b"<opnsense/>"
            frame = source.MARKER + b"\0" + b"\0".join([b""] * 10 + [b"auto",b"1234",b"wan"]) + b"\0"
            def bind_resume(i, raw_pipe, *, resume_staged=False):
                self.assertEqual((i,raw_pipe,resume_staged),(RETRY,frame,True))
                self.assertEqual(self.store.read(),successor)
                self.store._persist_record(resumed)
            with contextlib.ExitStack() as resume_stack:
                gate = resume_stack.enter_context(patch.object(op,"native_bound_running_auto_recovery_gate",return_value=("retired",)))
                resume_stack.enter_context(patch.object(origin,"_capture_file",return_value=xml))
                resume_stack.enter_context(patch.object(source,"verify_seal",return_value={"sha256":{"candidate.xml":hashlib.sha256(xml).hexdigest()}}))
                resume_stack.enter_context(patch.object(source,"_resume_saved_start_frame",return_value=frame))
                binder = resume_stack.enter_context(patch.object(source,"native_bind_saved_start_prepared_fd9",side_effect=bind_resume))
                gate.side_effect = [("retired",),("changed",)]
                with self.assertRaises(source.OriginalSourceGateRefused):
                    source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                binder.assert_not_called()
                self.assertEqual(self.store.read(),successor)
                gate.side_effect = None
                source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                binder.assert_called_once_with(RETRY,frame,resume_staged=True)
                self.assertEqual(self.store.read(),resumed)
                with self.assertRaises(source.OriginalSourceGateRefused):
                    source.native_resume_running_auto_recovery_bind_fd9(RETRY)
            # The exact native Config canonicalizer, not a doubled digest.
            # Stock metadata alone may change; every actual setting and
            # foreign leaf remains pinned, and races still fence the bind.
            schema = (Path(__file__).resolve().parents[1] /
                "src/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml").read_bytes()
            schema_path = Path("/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml")
            xml = (b'<opnsense><revision><time>1760000000</time></revision>'
                   b'<system><hostname>fixture</hostname></system>'
                   b'<OPNsense><Zapret version="2.0.0" persisted_at="1760000000.00">'
                   b'<general><enabled>1</enabled></general></Zapret></OPNsense></opnsense>')
            metadata = xml.replace(b"1760000000", b"1760000001")
            with contextlib.ExitStack() as boot_stack:
                self.store._persist_record(successor)
                boot_stack.enter_context(patch.object(op,"native_bound_running_auto_recovery_gate",return_value=("retired",)))
                live_reads = [metadata]
                def captured(path, *args):
                    if path == locks.CONFIG_PATH:
                        return live_reads.pop(0) if len(live_reads) > 1 else live_reads[0]
                    self.assertEqual(path.name, "candidate.xml")
                    return xml
                boot_stack.enter_context(patch.object(origin,"_capture_file",side_effect=captured))
                def read_schema(path, uid, limit):
                    self.assertEqual((path,uid,limit),(schema_path,0,65536))
                    return schema
                boot_stack.enter_context(patch.object(source,"_read",side_effect=read_schema))
                seal_check = boot_stack.enter_context(patch.object(source,"verify_seal",return_value={"sha256":{"candidate.xml":hashlib.sha256(xml).hexdigest()}}))
                render = boot_stack.enter_context(patch.object(source,"_resume_saved_start_frame",return_value=frame))
                binder = boot_stack.enter_context(patch.object(source,"native_bind_saved_start_prepared_fd9",side_effect=bind_resume))
                for drift in (metadata.replace(b"<enabled>1",b"<enabled>0"),
                              metadata.replace(b"fixture",b"foreign"),
                              metadata.replace(b'version="2.0.0"',b'version="0.0.0"')):
                    live_reads[:] = [drift]
                    with self.assertRaises((ValueError,RuntimeError)):
                        source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                    self.assertEqual(self.store.read(),successor)
                    binder.assert_not_called()
                    render.assert_not_called()
                live_reads[:] = [metadata, metadata, xml, xml]
                with self.assertRaises(source.OriginalSourceGateRefused):
                    source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                binder.assert_not_called()
                self.assertEqual(self.store.read(),successor)
                render.reset_mock()
                live_reads[:] = [metadata]
                source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                render.assert_called_once_with(xml)
                binder.assert_called_once_with(RETRY,frame,resume_staged=True)
                self.assertEqual(self.store.read(),resumed)
                # The actual cold Boot refusal was the strict model-version
                # gate. Only a previously sealed initial-zero image can
                # use the existing bounded canonicalizer exception.
                xml = xml.replace(b'version="2.0.0"', b'version="0.0.0"')
                seal_check.return_value = {"sha256":{"candidate.xml":hashlib.sha256(xml).hexdigest()}}
                migration_guard = q._safe_empty_directory
                migrations = self.t / "Migrations"
                def observe_migrations(path, uid):
                    self.assertEqual((path, uid), (schema_path.parent / "Migrations", 0))
                    migration_guard(migrations, migrations.parent.lstat().st_uid)
                with patch.object(q, "_safe_empty_directory", side_effect=observe_migrations):
                    self.store._persist_record(successor)
                    render.reset_mock()
                    binder.reset_mock()
                    for drift in (metadata.replace(b"<enabled>1", b"<enabled>0"),
                                  metadata.replace(b"fixture", b"foreign"),
                                  metadata.replace(b'version="2.0.0"', b'version="1.0.0"')):
                        live_reads[:] = [drift]
                        with self.assertRaises((ValueError, RuntimeError)):
                            source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                        self.assertEqual(self.store.read(),successor)
                    migrations.mkdir()
                    (migrations / "M1.php").write_text("fixture")
                    live_reads[:] = [metadata]
                    with self.assertRaises((ValueError, RuntimeError)):
                        source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                    self.assertEqual(self.store.read(),successor)
                    (migrations / "M1.php").unlink()
                    render.assert_not_called()
                    binder.assert_not_called()
                    for saved_boot in (metadata, metadata.replace(b'version="2.0.0"', b'version="0.0.0"')):
                        self.store._persist_record(successor)
                        live_reads[:] = [saved_boot]
                        render.reset_mock()
                        binder.reset_mock()
                        source.native_resume_running_auto_recovery_bind_fd9(RETRY)
                        render.assert_called_once_with(xml)
                        binder.assert_called_once_with(RETRY,frame,resume_staged=True)
                        self.assertEqual(self.store.read(),resumed)
            # Real saved Start coordinator with the recovery marker, same
            # FD9/FD3/FD4 path and fsynced WAL. Only native witnesses doubled.
            from dataclasses import replace
            recovered = {**successor, "manifest": {**pin(RETRY,NEW_ROOT),
                "seal_sha256": saved_origin["recovery"]["candidate_seal_sha256"]}}
            self.assertEqual(op._running_auto_recovery_selection(recovered),
                             "running-auto-recovery-bound-prepared " + RETRY + " strategies")
            self.assertEqual(op._running_auto_recovery_selection({**recovered, "phase": op.RUNNING_AUTO_RESTORE_REQUIRED}),
                             "running-auto-recovery-restored " + RETRY + " strategies")
            pre = replace(self.preimage,generation=RETRY,idle_producer=idle)
            staged = replace(self.staged,generation=RETRY)
            final = replace(self.final,generation=RETRY)
            launches = []
            def launch_recovery(command, **kw):
                current = self.store.read()
                self.assertEqual(current["phase"], "activating")
                self.assertEqual(op._linked_learning_preimage(current),pre)
                self.assertEqual(current["running_auto_origin"],saved_origin)
                self.assertEqual(command[-5:], ("shared-apply-saved-start-physical", RETRY, DIG, "lo0", "--inherited-queue"))
                self.assertEqual(kw["pass_fds"],(9,4,3))
                launches.append(RETRY)
                return self.reply
            def finish_recovery(current, **kw):
                self.assertEqual(current["phase"], "epoch-finalizing")
                self.assertEqual(current["running_auto_origin"],saved_origin)
                self.assertEqual(kw["preimage"],pre)
                return {"pretraffic_sha256":SEED}
            with contextlib.ExitStack() as recovery_stack:
                for module, name, kwargs in (
                    (origin, "verify_learning_recovery_successor", {}),
                    (owner, "_secure_bytes", {"return_value": config}),
                    (physical, "_recovery_prior_tree", {"return_value": TREE}),
                    (q, "_cold_locked_producer", {"return_value": ((READY,idle),idle)}),
                    (q, "_first_running_digest", {"return_value": "8"*64}),
                    (q, "_run_bound_restore_joined", {"side_effect": launch_recovery}),
                    (q, "attest_bound_quiescent_staged_under_fd9", {"return_value": staged}),
                    (physical, "attest_bound_candidate_final_under_fd9", {"return_value": final}),
                    (post, "native_finish_linked_bound_learning_epoch_locked", {"side_effect": finish_recovery}),
                ):
                    recovery_stack.enter_context(patch.object(module,name,**kwargs))
                self.store._persist_record(recovered)
                # Same real FD4, exact original recovery PREPARED WAL and
                # native Config comparator; only schema/file witness inputs
                # are doubled. Metadata drift must not block physical Start.
                schema = (Path(__file__).resolve().parents[1] /
                    "src/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml").read_bytes()
                sealed_xml = (b'<opnsense><revision><time>1760000000</time></revision>'
                    b'<system><hostname>fixture</hostname></system><OPNsense>'
                    b'<Zapret version="0.0.0"><general><enabled>1</enabled></general>'
                    b'</Zapret></OPNsense></opnsense>')
                boot_xml = sealed_xml.replace(b"1760000000", b"1760000001").replace(
                    b'version="0.0.0"', b'version="2.0.0"')
                migration_guard = q._safe_empty_directory
                with patch.object(owner,"_secure_bytes",return_value=sealed_xml), \
                     patch.object(source,"_read",return_value=schema), \
                     patch.object(q,"_safe_empty_directory",side_effect=lambda path,uid:
                         migration_guard(self.t / "empty-migrations", self.t.lstat().st_uid)):
                    try:
                        for live in (boot_xml.replace(b"fixture",b"foreign"),
                                     boot_xml.replace(b"<enabled>1",b"<enabled>0")):
                            self.config.write_bytes(live)
                            with self.assertRaises((ValueError,RuntimeError)):
                                ek._native_saved_start_preimage_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                            self.assertEqual(self.store.read(),recovered)
                            self.assertEqual(launches,[])
                        self.config.write_bytes(boot_xml)
                        selected, observed = ek._native_saved_start_preimage_locked(
                            RETRY,DIG,config_fd=4,queue_fd=3)
                        self.assertEqual((selected,observed),(recovered,pre))
                        self.assertEqual(self.config.read_bytes(),boot_xml)
                        self.assertEqual(launches,[])
                    finally:
                        self.config.write_bytes(config)
                with patch.object(physical,"_recovery_prior_tree",return_value=NEW_TREE):
                    with self.assertRaises(op.SharedOperationError):
                        ek._native_execute_saved_start_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                self.assertEqual(self.store.read(),recovered)
                self.assertEqual(launches,[])
                self.reply = subprocess.CompletedProcess([],70,b"saved-start-physical=failed:D16:70:no-live-pid\n",b"")
                with self.assertRaisesRegex(ek.EffectiveKnownRefused,"RECOVERY_RUNNING_STILL_REQUIRED"):
                    ek._native_execute_saved_start_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                self.assertEqual(self.store.read(),{**recovered,"phase":op.RUNNING_AUTO_RESTORE_REQUIRED})
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(launches,[RETRY])
                restored = self.store.read()
                with patch.object(op,"native_bound_running_auto_recovery_gate") as gate:
                    gate.side_effect = [("restored",),("changed",)]
                    with self.assertRaises(op.SharedOperationError):
                        op.native_bound_running_auto_rearm_restored(RETRY)
                    self.assertEqual(self.store.read(),restored)
                    gate.side_effect = None
                    gate.return_value = ("restored",)
                    with self.assertRaises(op.SharedOperationError):
                        op.native_bound_running_auto_rearm_restored(NEW)
                    self.assertEqual(op.native_bound_running_auto_rearm_restored(RETRY),recovered)
                    self.assertEqual(self.store.read(),recovered)
                    with self.assertRaises(op.SharedOperationError):
                        op.native_bound_running_auto_rearm_restored(RETRY)
                    self.assertEqual(self.store.read(),recovered)
                self.assertEqual(launches,[RETRY])
                # Lost late receipt: resume only an already activated or
                # epoch-finalizing exact owner, with no second launch.
                self.store._persist_record(recovered)
                activating = self.store._advance_bound_ordinary("activating", recovered, lambda:True,
                    linked_learning_preimage=pre, _running_auto_origin=saved_origin)
                self.assertEqual(op._running_auto_recovery_selection(activating),
                    "running-auto-recovery-activating "+RETRY+" strategies")
                active = self.store._advance_bound_ordinary("activated", activating, lambda:True,
                    linked_learning_activation=("8"*64,SEED), _running_auto_origin=saved_origin)
                self.store._persist_record(activating)
                terminal = {k:v for k,v in active.items() if k not in ("linked_learning","running_auto_origin")}
                terminal["phase"] = "committed"
                def complete_activating(store, record, preimage, **kw):
                    self.assertEqual((record,preimage),(active,pre))
                    self.assertEqual(kw,{"config_fd":4,"queue_fd":3})
                    self.assertEqual(store.read(),active)
                    store._persist_record(terminal)
                    return terminal
                with patch.object(op,"_saved_start_plan_scope"), \
                     patch.object(owner,"_secure_bytes",side_effect=lambda path,*a:b"{}" if path.name=="plan.json" else config), \
                     patch.object(ek,"_finish_changed_auto_saved_locked",side_effect=complete_activating) as finish:
                    with patch.object(q,"attest_bound_quiescent_staged_under_fd9",side_effect=op.SharedOperationError("uncertain physical outcome")):
                        with self.assertRaises(op.SharedOperationError):
                            ek.native_reconcile_saved_auto_running_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(self.store.read(),activating)
                    finish.assert_not_called()
                    with patch.object(q,"attest_bound_quiescent_staged_under_fd9",return_value=replace(staged,running=None)):
                        with self.assertRaises(op.SharedOperationError):
                            ek.native_reconcile_saved_auto_running_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(self.store.read(),activating)
                    finish.assert_not_called()
                    self.assertEqual(ek.native_reconcile_saved_auto_running_locked(RETRY,DIG,config_fd=4,queue_fd=3),terminal)
                    finish.assert_called_once()
                    self.assertEqual(self.store.read(),terminal)
                self.assertEqual(launches,[RETRY])
                for phase in ("activated","epoch-finalizing"):
                    late = {**active,"phase":phase}
                    self.store._persist_record(late)
                    self.assertEqual(op._running_auto_recovery_selection(late),
                        "running-auto-recovery-"+phase+" "+RETRY+" strategies")
                    terminal = {k:v for k,v in late.items() if k not in ("linked_learning","running_auto_origin")}
                    terminal["phase"] = "committed"
                    def complete(store, record, preimage, **kw):
                        self.assertEqual((record,preimage),(late,pre))
                        self.assertEqual(kw,{"config_fd":4,"queue_fd":3})
                        store._persist_record(terminal)
                        return terminal
                    with patch.object(op,"_saved_start_plan_scope"), \
                         patch.object(ek,"_finish_changed_auto_saved_locked",side_effect=complete) as finish:
                        with self.assertRaises(ek.EffectiveKnownRefused):
                            ek.native_reconcile_saved_auto_running_locked(RETRY,"0"*64,config_fd=4,queue_fd=3)
                        finish.assert_not_called()
                        self.assertEqual(self.store.read(),late)
                        with patch.object(owner,"_secure_bytes",side_effect=lambda path,*a: b"{}" if path.name=="plan.json" else b"wrong"), \
                             patch.object(source,"_read",return_value=schema):
                            with self.assertRaises(ek.EffectiveKnownRefused):
                                ek.native_reconcile_saved_auto_running_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                        finish.assert_not_called()
                        with patch.object(owner,"_secure_bytes",side_effect=lambda path,*a:b"{}" if path.name=="plan.json" else config):
                            self.assertEqual(ek.native_reconcile_saved_auto_running_locked(RETRY,DIG,config_fd=4,queue_fd=3),terminal)
                        finish.assert_called_once()
                        self.assertEqual(self.store.read(),terminal)
                    self.assertEqual(launches,[RETRY])
                # Independent success fixture, not an automatic replay.
                self.store._persist_record(recovered)
                self.reply = subprocess.CompletedProcess([],0,b"saved-start-physical=activated\n",b"")
                committed_recovery = ek._native_execute_saved_start_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                expected = {k:v for k,v in recovered.items() if k != "running_auto_origin"}
                self.assertEqual(committed_recovery,{**expected,"phase":"committed"})
                self.assertEqual(self.store.read(),committed_recovery)
                self.assertEqual(launches,[RETRY,RETRY])
            self.store._persist_record(bound)
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("activating", bound, lambda: True)
            self.assertEqual(self.store.read(),bound)
            # Original linked checkpoints retain the exact RUNNING origin.
            # Generic call still refuses; a scope mismatch cannot progress.
            from dataclasses import replace
            preimage = replace(self.preimage, config_candidate_sha256=candidate["candidate"],
                idle_producer=idle)
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("activating",bound,lambda:True,
                    linked_learning_preimage=preimage, _running_auto_origin={})
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("activating",bound,lambda:True,
                    linked_learning_preimage=replace(preimage, previous_release_sha256=NEW_TREE),
                    _running_auto_origin=marker)
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("activating",bound,lambda:False,
                    linked_learning_preimage=preimage, _running_auto_origin=marker)
            # Exercise the existing actual changed-Auto begin coordinator,
            # with only native locked observations doubled. It must pass
            # the exact retained origin to the original fsynced writer.
            for field, value in (("retired_ready_sha256","0"*64),
                                 ("idle_producer",((1,4,0,empty),(1,5,0,empty))),
                                 ("previous_release_sha256",NEW_TREE)):
                with self.assertRaises(op.SharedOperationError):
                    op._qualify_running_auto_linked_preimage(bound, replace(preimage, **{field:value}))
            op._qualify_running_auto_linked_preimage(bound, preimage)
            with patch.object(ek, "_native_saved_start_preimage_locked",return_value=(bound,preimage)), \
                 patch.object(seal, "verify_seal",return_value={"sha256":{"plan.json":"a"*64}}), \
                 patch.object(q, "_reject_cold_recovery_residue"):
                witness = op._config_save_witness(candidate,"a"*64)
                with self.assertRaises(ek.EffectiveKnownRefused):
                    ek._native_begin_changed_auto_locked(NEW,"0"*64,config_fd=4,queue_fd=3)
                self.assertEqual(self.store.read(),bound)
                activating, observed = ek._native_begin_changed_auto_locked(NEW,witness,config_fd=4,queue_fd=3)
                self.assertEqual(observed,preimage)
            self.assertEqual(activating["running_auto_origin"],marker)
            self.assertEqual(op._linked_learning_preimage(activating),preimage)
            for phase in ("activating","activated"):
                current = self.store.read()
                if phase == "activated":
                    current = self.store._advance_bound_ordinary("activated",current,lambda:True,
                        linked_learning_activation=("6"*64,SEED),_running_auto_origin=marker)
                self.assertEqual(current["running_auto_origin"],marker)
                restored = self.store._advance_bound_ordinary("restored",current,lambda:True,
                    _running_auto_origin=marker)
                self.assertEqual(restored["phase"],op.RUNNING_AUTO_RESTORE_REQUIRED)
                self.assertEqual(restored["running_auto_origin"],marker)
                self.assertNotIn("linked_learning",restored)
                self.assertIsNone(op.committed_owner(restored))
                self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                with self.assertRaises(op.SharedOperationError):
                    self.store.advance("prepared",detail(RETRY))
                self.store._persist_record(activating)
            activated = self.store._advance_bound_ordinary("activated",activating,lambda:True,
                linked_learning_activation=("6"*64,SEED),_running_auto_origin=marker)
            finalizing = self.store._advance_bound_ordinary("epoch-finalizing",activated,lambda:True,
                _running_auto_origin=marker)
            self.assertEqual(finalizing["running_auto_origin"],marker)
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("committed",finalizing,lambda:True)
            with self.assertRaises(op.SharedOperationError):
                self.store._advance_bound_ordinary("committed",finalizing,lambda:False,
                    _running_auto_origin=marker)
            self.assertEqual(self.store.read(),finalizing)
            committed = self.store._advance_bound_ordinary("committed",finalizing,lambda:True,
                _running_auto_origin=marker)
            self.assertEqual(committed["phase"],"committed")
            self.assertNotIn("running_auto_origin",committed)
            self.assertNotIn("linked_learning",committed)
            self.assertEqual(op.committed_owner(committed),candidate)
            self.assertEqual(self.config.read_bytes(),config)
            self.assertEqual(list(self.store.root.iterdir()), [self.store.root / op.RECORD])
            p1.assert_not_called()
            cleanup_actuator.assert_not_called()

    def test_changed_auto_config_finish_never_replays_activation_or_saves(self):
        image = "9" * 64
        record = {"detail":{"base":DIG,"candidate":image}}
        proof = object()
        restored = {"phase":"restored"}
        committed = {"phase":"committed"}
        with patch.object(ek, "_changed_auto_locked_scope",return_value=(self.store,record,proof,DIG)), \
             patch.object(ek, "_finish_changed_auto_base_locked",return_value=restored) as base, \
             patch.object(ek, "_finish_changed_auto_saved_locked",return_value=committed) as saved, \
             patch.object(ek, "native_execute_changed_auto_locked") as launch:
            with self.assertRaises(ek.EffectiveKnownRefused):
                ek.native_finish_changed_auto_locked(NEW,"6"*64,config_fd=4,queue_fd=3,recovery=False)
            base.assert_not_called()
            self.assertEqual(ek.native_finish_changed_auto_locked(NEW,"6"*64,
                config_fd=4,queue_fd=3,recovery=True),restored)
            base.assert_called_once()
            saved.assert_not_called()
            launch.assert_not_called()
        with patch.object(ek,"_changed_auto_locked_scope",return_value=(self.store,record,proof,image)), \
             patch.object(ek,"_finish_changed_auto_saved_locked",return_value=committed) as saved, \
             patch.object(ek,"_finish_changed_auto_base_locked") as base:
            for recovery in (False,True):
                self.assertEqual(ek.native_finish_changed_auto_locked(NEW,"6"*64,
                    config_fd=4,queue_fd=3,recovery=recovery),committed)
            self.assertEqual(saved.call_count,2)
            base.assert_not_called()

    def test_auto_remove_activating_checkpoint_retains_exact_resource_pin(self):
        import json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
            "src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        owner = {key:self.initial["previous"][key] for key in ("id","page","candidate")}
        binding = {"owner":{key:self.initial["detail"][key] for key in ("id","page","candidate")},
                   "seal_sha256":self.initial["manifest"]["seal_sha256"]}
        state = self.t / "resource-state"
        (state / "transaction").mkdir(parents=True)
        path = state / "transaction/journal.json"
        prepared = op.native_remove_prepared_trial
        resource = {"schema":1,"mode":"remove","phase":"restarting",
                    "native_owner":owner,"previous":{"lua/extra.lua":"1"*64},
                    "incoming":{},"source_commit":"2"*40,"trial_binding":binding}
        for fault in ("ok","missing-context","missing-pin","wrong-seal",
                      "wrong-fd","wrong-queue","resource-race","postwrite-race",
                      "residue","wrong-phase"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                self.store._persist_record(copy.deepcopy(self.initial))
                self.calls.clear()
                current = copy.deepcopy(resource)
                if fault == "missing-pin":
                    current.pop("trial_binding")
                if fault == "wrong-seal":
                    current["trial_binding"]["seal_sha256"] = "9"*64
                if fault == "wrong-phase":
                    current["phase"] = "committing"
                path.write_text(json.dumps(current))
                resource_bytes = path.read_bytes()
                wal_bytes = (self.store.root/"operation.json").read_bytes()
                observations = []
                def witness(*args):
                    phase = self.store.read()["phase"]
                    observations.append(phase)
                    result = {"owner":owner,"journal":json.loads(path.read_text()),
                              "upstream":{"lua/upstream.lua":"3"*64}}
                    if fault == "wrong-phase":
                        raise op.SharedOperationError("wrong resource phase")
                    if (fault == "resource-race" and len(observations)>2 or
                            fault == "postwrite-race" and phase=="activating"):
                        result["upstream"]["lua/other.lua"] = "4"*64
                    return copy.deepcopy(result)
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"0" if fault=="missing-context" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"1"}))
                for mod,name,value in (
                    (resources,"attest_quarantined_remove_trial",witness),
                    (op,"native_remove_prepared_trial",lambda:prepared(self.store.root,state)),
                    (op,"_native_remove_seal_digest",lambda operation:binding["seal_sha256"])):
                    stack.enter_context(patch.object(mod,name,value))
                if fault == "residue":
                    residue = q.EPOCH_ROOT / NEW
                    residue.mkdir()
                    stack.callback(residue.rmdir)
                if fault == "ok":
                    record, proof = ek.native_begin_auto_remove_locked(
                        NEW,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(record,{**self.initial,"phase":"activating"})
                    self.assertEqual(proof,self.preimage)
                    self.assertEqual(self.store.read(),record)
                    self.assertIn("activating",observations)
                    # No replay of the ACTIVATING checkpoint.
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_begin_auto_remove_locked(NEW,DIG,config_fd=4,queue_fd=3)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_begin_auto_remove_locked(NEW,DIG,
                            config_fd=5 if fault=="wrong-fd" else 4,
                            queue_fd=6 if fault=="wrong-queue" else 3)
                    if fault == "postwrite-race":
                        self.assertEqual(self.store.read(),{**self.initial,"phase":"activating"})
                    else:
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),wal_bytes)
                self.assertEqual(path.read_bytes(),resource_bytes)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_joined_execution_preserves_resource_through_commit(self):
        import json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
            "src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        owner = {key:self.initial["previous"][key] for key in ("id","page","candidate")}
        binding = {"owner":{key:self.initial["detail"][key] for key in ("id","page","candidate")},
                   "seal_sha256":self.initial["manifest"]["seal_sha256"]}
        state = self.t / "execute-resources"
        (state / "transaction").mkdir(parents=True)
        path = state / "transaction/journal.json"
        resource = {"schema":1,"mode":"remove","phase":"restarting",
                    "native_owner":owner,"previous":{"lua/extra.lua":"1"*64},
                    "incoming":{},"source_commit":"2"*40,"trial_binding":binding}
        prepared = op.native_remove_prepared_trial
        begin = resources.begin_remove_rollback
        failed_launches = ("typed-failure","zero-cut","nonempty-cut","intent-race",
                           "preimage-drift")
        launcher = q._run_bound_restore_joined
        epoch = post.native_finish_linked_bound_learning_epoch_locked
        success = self.reply
        for fault in ("ok","shell-refusal",*failed_launches,"ambiguous",
                      "launch-drift","activated-drift","epoch-drift","committed-drift"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                self.store._persist_record(copy.deepcopy(self.initial))
                path.write_text(json.dumps(resource))
                original = path.read_bytes()
                self.calls.clear()
                self.reply = success
                observations = []
                drift = [False]
                selected = []
                cleanup_calls = []
                successor = q.EPOCH_ROOT / NEW
                def remove_fixture():
                    if successor.exists():
                        for item in successor.iterdir():
                            item.unlink()
                        successor.rmdir()
                stack.callback(remove_fixture)
                def witness(*args):
                    phase = self.store.read()["phase"]
                    observations.append(phase)
                    result = {"owner":owner,"journal":json.loads(path.read_text()),
                              "upstream":{"lua/upstream.lua":"3"*64}}
                    if (drift[0] or fault == "activated-drift" and phase == "activated" or
                            fault == "committed-drift" and phase == "committed"):
                        result["upstream"]["lua/other.lua"] = "4"*64
                    return copy.deepcopy(result)
                def rollback_witness(*args, **kw):
                    result = witness()
                    self.assertIs(result["journal"]["rollback_intent"],True)
                    result["locations"] = {"lua/extra.lua":"quarantine"}
                    return result
                def select(root, ignored, *, expected_trial=None):
                    self.assertEqual(self.store.read()["phase"],"activating")
                    if fault == "intent-race":
                        drift[0] = True
                    answer = begin(root,state,expected_trial=expected_trial)
                    selected.append(answer)
                    return answer
                def discard(record, preimage, **kw):
                    self.assertEqual(record,self.store.read())
                    self.assertEqual(preimage,self.preimage)
                    self.assertEqual(kw,{"config_fd":4,"queue_fd":3})
                    self.assertIs(json.loads(path.read_text())["rollback_intent"],True)
                    self.assertEqual(os.environ["EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"],"1")
                    cleanup_calls.append(1)
                    if fault == "nonempty-cut":
                        raise ek.EffectiveKnownRefused("nonempty fixture: zero-cut refused")
                    self.assertEqual((successor/"pretraffic.json").read_bytes(),b"")
                    remove_fixture()
                def launch(command, **kw):
                    if fault == "shell-refusal":
                        with patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"0"}):
                            # Child uses the original saved Start guard but
                            # must additionally require its Remove witness.
                            ek.native_guard_saved_start_shell_locked(NEW,DIG,"lo0",
                                config_fd=4,queue_fd=3)
                        self.fail("resource guard permitted missing setup owner")
                    ek.native_guard_saved_start_shell_locked(NEW,DIG,"lo0",
                        config_fd=4,queue_fd=3)
                    result = launcher(command,**kw)
                    if fault == "launch-drift":
                        drift[0] = True
                    if fault in ("zero-cut","nonempty-cut"):
                        successor.mkdir()
                        (successor/"pretraffic.json").write_bytes(
                            b"" if fault=="zero-cut" else b"retained nonempty evidence")
                    if fault == "preimage-drift":
                        different = tuple((row[0],row[1]+10,row[2],row[3]) for row in self.idle)
                        stack.enter_context(patch.object(q,"_cold_locked_producer",
                            return_value=((READY,different),different)))
                    return result
                def finalize(*args, **kw):
                    result = epoch(*args,**kw)
                    if fault == "epoch-drift":
                        drift[0] = True
                    return result
                if fault in failed_launches:
                    self.reply = subprocess.CompletedProcess([],70,
                        b"saved-start-physical=failed:D16:1:no-live-pid\n",b"")
                if fault == "ambiguous":
                    self.reply = subprocess.CompletedProcess([],70,b"",b"")
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"0"}))
                for mod,name,value in (
                    (resources,"attest_quarantined_remove_trial",witness),
                    (resources,"attest_remove_rollback_resources",rollback_witness),
                    (resources,"begin_remove_rollback",select),
                    (post,"native_discard_linked_zero_cut_locked",discard),
                    (op,"native_remove_prepared_trial",lambda:prepared(self.store.root,state)),
                    (op,"_native_remove_seal_digest",lambda operation:binding["seal_sha256"]),
                    (q,"_run_bound_restore_joined",launch),
                    (post,"native_finish_linked_bound_learning_epoch_locked",finalize)):
                    stack.enter_context(patch.object(mod,name,value))
                if fault == "ok":
                    result = ek.native_execute_auto_remove_locked(NEW,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(result,{**self.initial,"phase":"committed"})
                    self.assertEqual(self.calls,["launch","ipfw","epoch"])
                    for phase in ("prepared","activating","activated","epoch-finalizing","committed"):
                        self.assertIn(phase,observations)
                else:
                    with self.assertRaises((ValueError,RuntimeError)) as caught:
                        ek.native_execute_auto_remove_locked(NEW,DIG,config_fd=4,queue_fd=3)
                    self.assertNotIsInstance(caught.exception,ek.SavedStartPhysicalRestored)
                    expected = {"activated-drift":"activated","epoch-drift":"epoch-finalizing",
                                "committed-drift":"committed","typed-failure":"restored",
                                "zero-cut":"restored"}.get(fault,"activating")
                    self.assertEqual(self.store.read()["phase"],expected)
                    self.assertEqual(self.calls,[] if fault == "shell-refusal" else
                        ["launch","ipfw","epoch"] if fault in ("epoch-drift","committed-drift") else
                        ["launch"])
                # No replay, no resource COMMITTING, no removal or Config save.
                before = list(self.calls)
                with self.assertRaises((ValueError,RuntimeError)):
                    ek.native_execute_auto_remove_locked(NEW,DIG,config_fd=4,queue_fd=3)
                self.assertEqual(self.calls,before)
                if fault in ("typed-failure","zero-cut","nonempty-cut","preimage-drift"):
                    self.assertEqual(json.loads(path.read_bytes()),{**resource,"rollback_intent":True})
                    self.assertEqual(len(selected),1)
                else:
                    self.assertEqual(path.read_bytes(),original)
                    self.assertEqual(selected,[])
                self.assertEqual(cleanup_calls,[1] if fault in ("zero-cut","nonempty-cut") else [])
                self.assertEqual(os.environ["EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE"],"0")
                if fault == "nonempty-cut":
                    self.assertEqual((successor/"pretraffic.json").read_bytes(),
                                     b"retained nonempty evidence")
                else:
                    self.assertFalse(successor.exists())
                self.assertEqual(self.config.read_bytes(),b"<config/>")
        self.reply = success






    def test_auto_remove_restore_locked_historical_proof(self):
        import hashlib
        import auto_detect_learning_gc as gc
        import auto_detect_learning_retirement as retirement
        import auto_detect_fd as fd
        import auto_detect_cursor_chain as chain
        import auto_detect_destination_commit as destination
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        empty=hashlib.sha256(b"").hexdigest()
        idle=((1,2,0,empty),(1,3,0,empty))
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[list(row) for row in idle]}
        record={**self.initial,"phase":op.AUTO_REMOVE_RESTORING,"auto_remove_restore":marker}
        finished={**record,"phase":op.AUTO_REMOVE_TREE_RESTORED}
        plan_sha="7"*64
        witness=op._config_observation_witness(record["detail"],plan_sha,DIG)
        active=live.COMMON_ACTIVE
        work=seal.WORK
        _,_,_,_,parked,archive=seal._retired_remove_restore_paths(record,active)
        positives=("pristine","parked","backed-up","installed","returned-prefix","returned-all")
        verify_cases=("verify-ok","verify-partial","verify-wrong-phase","verify-metadata")
        handoff_cases=("handoff-ok","handoff-no-claim","handoff-mutation","handoff-busy")
        for fault in (*positives,*verify_cases,*handoff_cases,"bad-witness","old-history","trial-history","idle","wrong-ack",
                      "foreign-found","found-drift","busy-fd","wrong-tree","guard-race",
                      "lost-receipt","return-failure","tree-wal-lost","already-restored-wrong-layout"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                handoff=fault in handoff_cases
                verify_only=fault in verify_cases or (handoff and fault!="handoff-mutation")
                resumed=handoff or fault in ("returned-prefix","returned-all","already-restored-wrong-layout",
                    "verify-ok","verify-partial","verify-metadata")
                activation={"wan":"lo0","kernel":"native-managed-kernel-empty"}
                if fault!="handoff-no-claim":
                    activation["launch_claimed"]=True
                handoff_record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,
                    "detail":detail(RETRY),"previous":finished["previous"],
                    "previous_manifest":finished["previous_manifest"],
                    "manifest":pin(RETRY,"8"*64),
                    "auto_remove_recovery":{"schema":1,"restored_record":finished,
                        "restored_wal_sha256":op._auto_remove_checkpoint_digest(finished),
                        "candidate_seal_sha256":"5"*64,"activation":activation}}
                self.store._persist_record(handoff_record if handoff else (finished if resumed else record))
                state=["installed" if handoff or fault in ("returned-prefix","returned-all","verify-ok","verify-partial","verify-metadata") else
                    fault if fault in ("parked","backed-up","installed") else "pristine"]
                calls=[]; projections=[]
                locations={"lua/one.lua":"live" if fault in ("returned-prefix","returned-all","verify-ok","verify-partial","verify-metadata") else "quarantine",
                           "files/fake/two.bin":"live" if fault in ("returned-all","verify-ok","verify-metadata") else "quarantine"}
                if handoff:
                    locations={name:"live" for name in locations}
                initial_bytes=(self.store.root/"operation.json").read_bytes()
                parent=self
                class Queue:
                    root=q.PRODUCER_ROOT
                    uid=0
                    held=False
                    @contextlib.contextmanager
                    def inherited_exclusive(self, value):
                        parent.assertEqual(value,3)
                        self.held=True
                        try:
                            yield self
                        finally:
                            self.held=False
                    def segments(self):
                        parent.assertTrue(self.held)
                        return []
                queue=Queue()
                receipts=types.SimpleNamespace(root=q.EPOCH_ROOT)
                gui=[False]
                class Writer:
                    def __init__(self, r, qu, targets, lock):
                        parent.assertIs(r,receipts); parent.assertIs(qu,queue)
                        self.targets=targets
                    @contextlib.contextmanager
                    def exclusive_targets(self):
                        parent.assertTrue(queue.held)
                        gui[0]=True
                        try:
                            yield self
                        finally:
                            gui[0]=False
                proof=types.SimpleNamespace(generation=NEW,operation_id=NEW,
                    owner_candidate_sha256=DIG,owner=object())
                def held():
                    self.assertTrue(queue.held and gui[0])
                def old_history(r,qu,re,ready):
                    held()
                    self.assertEqual((r,qu,re,ready),(finished if handoff else self.store.read(),
                        queue,receipts,READY))
                    if fault=="old-history":
                        raise ValueError("fixture history refused")
                def completed(re,qu,gen,**kw):
                    held()
                    self.assertEqual((re,qu,gen),(receipts,queue,NEW))
                    self.assertEqual(kw,{"expected_candidate":DIG,"expected_ready_sha256":SEED})
                    if fault=="trial-history":
                        raise ValueError("fixture trial history refused")
                def tip(pr,folder,**kw):
                    held()
                    self.assertIs(pr,proof)
                    self.assertEqual(folder,work/NEW)
                    self.assertFalse(kw["reclaim_unsealed"])
                    self.assertIn("auto",kw["_projection_targets"])
                    plan={"live":{},"writes":{
                        "foreign" if fault=="foreign-found" else "auto":{
                            "after":"0"*64 if fault=="found-drift" else empty}}}
                    return {"cycle":0,"root":self.t/NEW/"chain","sequence":1,
                        "slot":None,"intent":None,"previous_ack_sha256":"8"*64,
                        "acked_plans":() if fault=="wrong-ack" else (plan,)}
                def project(folder,physical,plans,**kw):
                    held()
                    self.assertEqual(folder,work/NEW)
                    self.assertEqual(physical,parked if state[0]=="parked" else archive
                        if state[0] in ("backed-up","installed") else active)
                    self.assertEqual(kw,{"owner":0,"_retired_logical_active":
                        Path("/usr/local/etc/zapret2/runtime-v2")})
                    projections.append(physical)
                    return ("0"*64 if fault=="wrong-tree" else NEW_TREE,(),())
                def census(path,device,inode,*,owner,writer_gid,attest_owner):
                    held()
                    self.assertIs(owner,proof.owner)
                    self.assertTrue(attest_owner())
                    return fd.FDState.BUSY if fault in ("busy-fd","handoff-busy") else fd.FDState.DRAINED
                def retire(re,qu,pr,folder,*,attest,inspect,repair):
                    held()
                    self.assertFalse(repair)
                    self.assertEqual((re,qu,pr,folder),(receipts,queue,proof,work/NEW))
                    self.assertIs(attest(),proof)
                    calls.append("fd")
                    return inspect(self.t/"old-debug.log",1,2,owner=proof.owner,
                                   writer_gid=1) is fd.FDState.DRAINED
                def install(r,*,config_fd,queue_fd,attest):
                    held()
                    self.assertEqual((r,config_fd,queue_fd),(record,4,3))
                    self.assertTrue(attest())
                    calls.append("install")
                    state[0]="installed"
                    if fault=="guard-race":
                        self.store._persist_record({**record,"auto_remove_restore":{
                            **marker,"restored_tree_sha256":"9"*64}})
                    if fault=="lost-receipt":
                        raise ValueError("fixture receipt lost")
                    self.assertTrue(attest()) if fault!="guard-race" else attest()
                    return {"state":"installed"}
                def read(operation, *, allow_tree_restored=False):
                    self.assertEqual(operation,NEW)
                    value=self.store.read()
                    if value["phase"]==op.AUTO_REMOVE_TREE_RESTORED and not allow_tree_restored:
                        raise ValueError("fixture requires private restored reader")
                    if fault=="tree-wal-lost" and value["phase"]==op.AUTO_REMOVE_TREE_RESTORED:
                        raise ValueError("fixture completion readback lost")
                    return value
                def resource(r, *, restore_checkpoint):
                    held()
                    self.assertTrue(restore_checkpoint)
                    self.assertEqual(r,finished)
                    self.assertEqual(self.store.read(),finished)
                    return {"locations":dict(locations)}
                def returned(root,state,witness,*,attest):
                    held()
                    self.assertEqual(self.store.read(),finished)
                    self.assertEqual(witness,{"locations":dict(locations)})
                    self.assertTrue(attest())
                    calls.append("return")
                    locations["lua/one.lua"]="live"
                    if fault=="return-failure":
                        raise ValueError("fixture interrupted resource return")
                    locations["files/fake/two.bin"]="live"
                    self.assertTrue(attest())
                    return {"locations":dict(locations)}
                def verify_returned(root,state):
                    held()
                    calls.append("verify")
                    if fault=="verify-metadata" or set(locations.values())!={"live"}:
                        raise ValueError("fixture incomplete original resources")
                    return {"locations":dict(locations)}
                def ready(root,gen,uid):
                    return READY if gen==OLD else SEED
                for mod,name,fn in (
                    (q,"require_lifecycle_lock",lambda:None),
                    (q,"_verify_idle_producer",lambda *a:() if fault=="idle" else idle),
                    (q,"_verify_retired_history",old_history),
                    (q,"_retired_ready_digest",ready),
                    (q,"_install_auto_remove_restore_tree_locked",install),
                    (op,"native_read_auto_remove_restore_checkpoint",read),
                    (op,"native_attest_auto_remove_rollback",resource),
                    (resources,"_return_auto_remove_inodes",returned),
                    (resources,"attest_auto_remove_returned_resources",verify_returned),
                    (seal,"verify_seal",lambda *a,**kw:{"sha256":{"plan.json":plan_sha}}),
                    (seal,"_attest_retired_remove_restore_layout",lambda *a,**kw:state[0]),
                    (seal,"_project_learning_tree",project),
                    (post,"_original_epoch_queue",lambda:(queue,receipts)),
                    (gc,"qualified_completed_learning",completed),
                    (gc,"_proof",lambda *a:proof),
                    (chain,"CursorChain",lambda *a:types.SimpleNamespace(learning_tip=tip)),
                    (retirement,"retired_learning_stopped",retire),
                    (fd,"_probe_original_inode",census),
                    (destination,"DestinationCommit",Writer),
                    (destination,"_target",lambda *a:(b"",object())),
                    (destination,"_file_identity",lambda *a:(1,2,3,4,0))):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                stack.enter_context(patch.object(q,"WORK",work))
                stack.enter_context(patch.object(q,"COMMON_ACTIVE",active))
                if handoff:
                    config_guard=stack.enter_context(patch.object(locks,"assert_inherited_config_fd",
                        side_effect=AssertionError("Config accessed after handoff")))
                    stack.enter_context(patch.object(op,"_native_auto_remove_verification_scope",
                        return_value=(handoff_record,finished)))
                    resource_guard=stack.enter_context(patch.object(op,"_attest_auto_remove_returned_history",
                        return_value={"locations":dict(locations)}))
                    def check():
                        return q.native_install_auto_remove_restore_locked(NEW,witness,
                            config_fd=None,queue_fd=3,verify_only=verify_only)
                    if fault=="handoff-ok":
                        self.assertEqual(check(),{"result":"resources-qualified","id":NEW})
                        resource_guard.assert_called_once_with(handoff_record,finished)
                        self.assertEqual(calls,["fd","verify","verify"])
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            check()
                    self.assertNotIn("install",calls)
                    self.assertNotIn("return",calls)
                    config_guard.assert_not_called()
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),initial_bytes)
                    self.assertFalse(queue.held or gui[0])
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    continue
                if verify_only:
                    if fault=="verify-ok":
                        self.assertEqual(q.native_install_auto_remove_restore_locked(NEW,witness,
                            config_fd=4,queue_fd=3,verify_only=True),{"result":"resources-qualified","id":NEW})
                        self.assertEqual(calls,["fd","verify","verify"])
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            q.native_install_auto_remove_restore_locked(NEW,witness,
                                config_fd=4,queue_fd=3,verify_only=True)
                    self.assertNotIn("install",calls)
                    self.assertNotIn("return",calls)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),initial_bytes)
                elif fault in positives:
                    self.assertEqual(q.native_install_auto_remove_restore_locked(NEW,witness,
                        config_fd=4,queue_fd=3),{"result":"resources-restored","id":NEW})
                    self.assertEqual(calls,["fd","return","fd"] if resumed else
                        ["fd","install","fd","return","fd"])
                    self.assertEqual(projections[0],parked if fault=="parked" else archive
                        if fault in ("backed-up","installed","returned-prefix","returned-all") else active)
                    self.assertEqual(projections[-1],archive)
                    self.assertEqual(set(locations.values()),{"live"})
                    self.assertIsNone(op.committed_owner(self.store.read()))
                    self.assertIsNone(op.committed_manifest(self.store.read()))
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        q.native_install_auto_remove_restore_locked(NEW,
                            "0"*64 if fault=="bad-witness" else witness,config_fd=4,queue_fd=3)
                    self.assertEqual(calls.count("install"),
                        1 if fault in ("guard-race","lost-receipt","return-failure","tree-wal-lost") else 0)
                    self.assertEqual(calls.count("return"),1 if fault=="return-failure" else 0)
                self.assertFalse(queue.held or gui[0])
                self.assertEqual(self.store.read()["phase"],op.AUTO_REMOVE_TREE_RESTORED if
                    fault in (*positives,"return-failure","tree-wal-lost","already-restored-wrong-layout",
                              "verify-ok","verify-partial","verify-metadata")
                    else op.AUTO_REMOVE_RESTORING)
                self.assertEqual(self.config.read_bytes(),b"<config/>")

    def test_auto_remove_restore_tree_original_fd9(self):
        import hashlib
        import json
        empty = hashlib.sha256(b"").hexdigest()
        idle = ((1,2,0,empty),(1,3,0,empty))
        marker = {"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
            "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
            "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
            "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                                  ["managed/hostlist-user.txt","3"*64,"4"*64]],
            "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
            "idle_producer":[list(row) for row in idle]}
        record = {**self.initial,"phase":op.AUTO_REMOVE_RESTORING,"auto_remove_restore":marker}
        finished={**record,"phase":op.AUTO_REMOVE_TREE_RESTORED}
        for fault in ("ok","resumed","wrong-fd","wrong-root","idle","wrong-receipt",
                      "child-failure","wal-race","no-tree-checkpoint","partial-return",
                      "verify-ok","verify-wrong-phase","verify-partial","verify-wrong-receipt"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                verify_only=fault.startswith("verify-")
                self.store._persist_record(finished if fault in ("resumed","verify-ok","verify-partial","verify-wrong-receipt") else record)
                initial_bytes=(self.store.root/"operation.json").read_bytes()
                parent = self
                class Queue:
                    root = q.PRODUCER_ROOT if fault!="wrong-root" else parent.t
                    uid = 0
                    locked_fd = 5 if fault=="wrong-fd" else 3
                    held = False
                    @contextlib.contextmanager
                    def exclusive(self, *, existing_only):
                        parent.assertTrue(existing_only)
                        self.held = True
                        try:
                            yield self
                        finally:
                            self.held = False
                queue=Queue()
                receipts=types.SimpleNamespace(root=q.EPOCH_ROOT)
                calls=[]
                def read(operation, *, allow_tree_restored=False):
                    self.assertEqual(operation,NEW)
                    self.assertTrue(allow_tree_restored)
                    return self.store.read()
                def joined(command, **kw):
                    self.assertTrue(queue.held)
                    self.assertEqual(command[-4:],["auto-remove-verify-restored" if verify_only
                        else "auto-remove-restore-tree",NEW,"strategies","--queue-fd=3"])
                    self.assertEqual(kw,{"budget":180,"pass_fds":(9,3),"capture_output":True})
                    calls.append(command)
                    if verify_only:
                        return subprocess.CompletedProcess(command,0,
                            (json.dumps({"result":"resources-restored" if fault=="verify-wrong-receipt"
                                else "resources-qualified","id":NEW},separators=(",",":"))+"\n").encode(),b"")
                    if fault=="wal-race":
                        self.store._persist_record({**finished,"auto_remove_restore":{**marker,
                            "restored_tree_sha256":"9"*64}})
                    elif fault not in ("no-tree-checkpoint","child-failure"):
                        self.store._persist_record(finished)
                    return subprocess.CompletedProcess(command,69 if fault=="child-failure" else 0,
                        (json.dumps({"result":"installed" if fault=="wrong-receipt" else "resources-restored",
                            "id":NEW},separators=(",",":"))+"\n").encode(),b"")
                for mod,name,fn in (
                    (op,"native_read_auto_remove_restore_checkpoint",read),
                    (op,"native_attest_auto_remove_rollback",lambda *a,**kw:{"locations":
                        {"lua/one.lua":"quarantine" if fault in ("partial-return","verify-partial") else "live"}}),
                    (post,"_original_epoch_queue",lambda:(queue,receipts)),
                    (q,"_verify_idle_producer",lambda *a:() if fault=="idle" else idle),
                    (q,"_run_bound_restore_joined",joined)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                if fault in ("ok","resumed","verify-ok"):
                    self.assertEqual(ek.native_auto_remove_restore_tree_original_fd9(NEW,verify_only=verify_only),
                                     {"result":"resources-qualified" if verify_only else "resources-restored","id":NEW})
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_auto_remove_restore_tree_original_fd9(NEW,verify_only=verify_only)
                if verify_only:
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),initial_bytes)
                self.assertFalse(queue.held)
                self.assertEqual(len(calls),0 if fault in ("wrong-fd","wrong-root","idle","verify-wrong-phase") else 1)
                self.assertEqual(self.store.read()["phase"],op.AUTO_REMOVE_TREE_RESTORED if
                    fault in ("ok","resumed","wrong-receipt","wal-race","partial-return",
                    "verify-ok","verify-partial","verify-wrong-receipt") else op.AUTO_REMOVE_RESTORING)
                self.assertEqual(self.config.read_bytes(),b"<config/>")




    def test_auto_remove_fresh_recovery_single_attempt_and_retired_ready(self):
        import hashlib
        import auto_detect_minute as minute
        from unittest.mock import MagicMock
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        activation={"wan":"lo0","kernel":"native-managed-kernel-empty"}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,"activation":activation}}
        claimed={**record,"auto_remove_recovery":{**record["auto_remove_recovery"],
            "activation":{**activation,"launch_claimed":True}}}
        preimage=op._auto_remove_recovery_preimage(record)
        for fault in ("claim","replay","wan","before-race","after-race","ready","ready-no-claim",
                      "ready-wal","ready-history","ready-kernel","ready-fd","minute-route"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=claimed if fault in ("replay","ready","ready-wal","ready-history",
                    "ready-kernel","ready-fd","minute-route") else record
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                calls=[]
                def observe(operation,digest,**kw):
                    self.assertEqual((operation,digest,kw),(RETRY,DIG,
                        {"config_fd":4,"queue_fd":3,"activating":True}))
                    actual=self.store.read()
                    calls.append(actual)
                    if fault=="before-race" and len(calls)==2:
                        raise ValueError("prewrite drift")
                    if fault=="after-race" and actual==claimed:
                        raise ValueError("postwrite drift")
                    return actual,preimage
                stack.enter_context(patch.object(ek,"_native_auto_remove_recovery_start_preimage_locked",
                    side_effect=observe))
                def claim():
                    return ek._native_claim_auto_remove_recovery_start_locked(
                        RETRY,DIG,"em1" if fault=="wan" else "lo0",config_fd=4,queue_fd=3)
                if fault=="claim":
                    self.assertEqual(claim(),(claimed,preimage))
                    self.assertEqual(self.store.read(),claimed)
                    self.assertEqual(calls,[record,record,claimed])
                    with self.assertRaises((ValueError,RuntimeError)):
                        claim()
                    self.assertEqual(calls,[record,record,claimed])
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek._native_begin_auto_remove_recovery_start_locked(
                            RETRY,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(calls,[record,record,claimed])
                    malformed=copy.deepcopy(claimed)
                    malformed["auto_remove_recovery"]["activation"]["launch_claimed"]=False
                    with self.assertRaises((ValueError,RuntimeError)):
                        op._validate_record(malformed)
                elif fault in ("replay","wan","before-race","after-race"):
                    with self.assertRaises((ValueError,RuntimeError)):
                        claim()
                    self.assertEqual(self.store.read(),claimed if fault in ("replay","after-race") else record)
                    if fault=="replay":
                        self.assertEqual(calls,[])
                else:
                    def pristine(ident,*,phase):
                        self.assertEqual((ident,phase),(RETRY,op.AUTO_REMOVE_RECOVERY_ACTIVATING))
                        return record if fault=="ready-wal" else claimed
                    stack.enter_context(patch.object(q,"SharedApplyOperation",return_value=self.store))
                    stack.enter_context(patch.object(q,"require_lifecycle_lock"))
                    stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_pristine",side_effect=pristine))
                    stack.enter_context(patch.object(seal,"verify_seal",return_value={"sha256":{"plan.json":"7"*64}}))
                    check=stack.enter_context(patch.object(q,"native_install_auto_remove_restore_locked",
                        return_value={"result":"foreign" if fault=="ready-history" else "resources-qualified","id":NEW}))
                    stack.enter_context(patch.object(q,"_empty_kernel",return_value="foreign" if fault=="ready-kernel"
                        else "native-managed-kernel-empty"))
                    config=stack.enter_context(patch.object(locks,"assert_inherited_config_fd",
                        side_effect=AssertionError("Config accessed after handoff")))
                    if fault=="minute-route":
                        import io
                        stack.enter_context(patch.object(minute,"require_lifecycle_lock"))
                        stack.enter_context(patch.object(minute,"_entry_present",return_value=True))
                        stack.enter_context(patch.object(minute,"_secure_bytes",return_value=b'{"schema":3}'))
                        stack.enter_context(patch("pwd.getpwnam",return_value=types.SimpleNamespace(pw_gid=1)))
                        output=io.StringIO()
                        with contextlib.redirect_stdout(output):
                            self.assertEqual(minute.native_retired_ready(queue_fd=3),0)
                        self.assertEqual(output.getvalue(),"auto-detect-retire=ready\n")
                    elif fault=="ready":
                        self.assertIsNone(q.native_auto_remove_recovery_retired_ready(queue_fd=3))
                        self.assertEqual(check.call_count,2)
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            q.native_auto_remove_recovery_retired_ready(queue_fd=5 if fault=="ready-fd" else 3)
                    if fault in ("ready","minute-route"):
                        check.assert_called_with(NEW,op._config_observation_witness(
                            history["detail"],"7"*64,DIG),config_fd=None,queue_fd=3,verify_only=True)
                    config.assert_not_called()
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_epoch_finalizer(self):
        self._check_auto_remove_epoch_finalizer(cold_successor=False)

    def test_auto_remove_cold_epoch_finalizer(self):
        self._check_auto_remove_epoch_finalizer(cold_successor=True)

    def _check_auto_remove_epoch_finalizer(self, *, cold_successor):
        import hashlib
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        import auto_detect_owner as owner
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,
                   "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True},
                   "staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        if cold_successor:
            terminal={**self.initial,"phase":"committed"}
            selected={"owner":{"id":RETRY,"page":"strategies","candidate":DIG},
                "seal_sha256":"5"*64,"prior_wal_sha256":op._auto_remove_checkpoint_digest(terminal),
                "retired_tree_sha256":NEW_TREE,
                "managed":[["managed/hostlist-youtube.txt","1"*64],["managed/hostlist-user.txt","2"*64]]}
            prepared=op._auto_remove_cold_prepared_projection(terminal,selected)
            record={**prepared,"manifest":pin(RETRY,"8"*64),"phase":op.AUTO_REMOVE_COLD_EPOCH_FINALIZING,
                "auto_remove_cold_activation":{"wan":"lo0","kernel":"native-managed-kernel-empty",
                    "retired_ready_sha256":READY,"idle_producer":[[1,2,0,empty],[1,3,0,empty]],
                    "launch_claimed":True},
                "auto_remove_cold_staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}
        work=seal.WORK/RETRY
        running=SimpleNamespace(pid=123,started="birth")
        proof=SimpleNamespace(generation=RETRY,operation_id=RETRY,owner_candidate_sha256=DIG,
                              owner=running,learning=())
        names=(f"learning-{RETRY}-3.txt",)
        data={"pretraffic_sha256":SEED,"generation":RETRY}
        # Portable source fixture for the real held-FD4 comparator. Only
        # the installed model path is substituted, not Config identity.
        schema = (Path(__file__).resolve().parents[1] /
            "src/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml").read_bytes()
        schema_path = Path("/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml")
        live_xml = (b'<opnsense><OPNsense><Zapret version="2.0.0">'
                    b'<general><enabled>1</enabled></general>'
                    b'</Zapret></OPNsense></opnsense>')
        self.config.write_bytes(live_xml)
        faults=("ok","retry","wrong-phase","wrong-fd","config","wan","backup","resource",
                      "process","history","seed","conflict","cleanup","readback","late-history",
                      "verify-ok","verify-missing","verify-conflict","verify-kernel",
                      "verify-process","verify-history","verify-late-history","verify-late-receipt",
                      "committed-ok","committed-process","committed-kernel","committed-receipt",
                      "committed-seed","committed-backup","cold-ok","cold-process",
                      "cold-kernel","cold-epoch","cold-inode","cold-cursor","cold-pending")
        if cold_successor:
            faults=tuple(fault for fault in faults if fault!="backup")+("cold-backup",)
        for fault in faults:
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                actual={**record,"phase":op.AUTO_REMOVE_COLD_ACTIVATED if cold_successor else op.AUTO_REMOVE_RECOVERY_ACTIVATED} if fault=="wrong-phase" else record
                cold_case=fault.startswith("cold-")
                committed_case=fault.startswith("committed-") or cold_case
                pending=actual
                if committed_case and fault!="cold-pending":
                    actual=(op._auto_remove_cold_terminal(pending) if cold_successor
                            else op._auto_remove_recovery_terminal(pending))
                self.store._persist_record(actual)
                raw=(self.store.root/"operation.json").read_bytes()
                folder=self.t/"epochs"/RETRY
                folder.mkdir(exist_ok=True)
                epoch=folder/"epoch.json"
                epoch.unlink(missing_ok=True)
                verify_only = fault.startswith("verify-") or committed_case
                if fault in ("retry","conflict") or (verify_only and fault!="verify-missing"):
                    epoch.write_bytes(b"fixture")
                before_epoch = epoch.read_bytes() if epoch.exists() else None
                zero=folder/"pretraffic.json"
                if cold_case:
                    zero.write_bytes(b"fixture")
                    stack.callback(zero.unlink,missing_ok=True)
                events=[]
                def mock(mod,name,**kw):
                    return stack.enter_context(patch.object(mod,name,**kw))
                def read_schema(path, uid, limit):
                    self.assertEqual((path,uid,limit),(schema_path,0,65536))
                    return schema
                schema_read = mock(source,"_read",side_effect=read_schema)
                mock(owner,"_secure_bytes",return_value=live_xml.replace(b"<enabled>1",b"<enabled>0")
                     if fault=="config" else live_xml)
                mock(wan,"_native_wan_locked",return_value="em1" if fault=="wan" else "lo0")
                mock(physical,"_full_prior_tree",return_value=NEW_TREE)
                mock(physical,"_running_native",return_value=running)
                mock(q,"_first_running_digest",return_value="0"*64 if fault in ("process","verify-process","committed-process") else "9"*64)
                mock(q,"_verify_prior_idle_inode_identity")
                mock(seal,"_attest_retired_remove_restore_layout",return_value="pristine" if fault in ("backup","committed-backup") else "installed")
                mock(op,"_attest_auto_remove_returned_history",
                     side_effect=ValueError("resource drift") if fault=="resource" else None)
                if cold_successor:
                    mock(seal,"_release_hash",return_value="0"*64 if fault in
                         ("cold-backup","committed-backup") else NEW_TREE)
                    mock(origin,"verify_learning_retired_successor",
                         return_value=tuple(tuple(row) for row in selected["managed"]))
                    mock(op,"_native_read_auto_remove_recovery_handoff_fd9",
                        side_effect=ValueError("resource drift") if fault=="resource" else
                        lambda **kw:(self.store.read(),None,None))
                staged_owner = mock(owner,"attest_bound_learning_staged_generation",return_value=proof)
                terminal_owner = mock(owner,"attest_learning_running_generation",return_value=proof)
                stopped_owner = mock(owner,"attest_learning_stopped_generation",return_value=proof)
                stopped_census = mock(q,"_zero_processes",side_effect=ValueError("surviving process")
                    if fault=="cold-process" else None)
                empty_kernel = mock(q,"_empty_kernel",return_value="foreign" if fault=="cold-kernel"
                    else "native-managed-kernel-empty")
                mock(post,"_learning_release_sources",return_value=(work,DIG,()))
                mock(post,"_qualified_learning_sources",return_value=(RETRY,names))
                check=mock(post,"_auto_remove_cold_pretraffic_history" if cold_successor else "_auto_remove_recovery_pretraffic_history",
                    side_effect=[READY,"0"*64] if fault in ("late-history","verify-late-history") else None,
                    return_value="0"*64 if fault in ("history","verify-history") else READY)
                queue, receipts=MagicMock(),MagicMock()
                mock(post,"_original_epoch_queue",return_value=(queue,receipts))
                cold_data={**data,"files":[{"name":"inbox.txt","device":1,"inode":2,"nlink":1},
                                           {"name":"debug.log","device":1,"inode":3,"nlink":1}]}
                if cold_case:
                    queue.root=self.t/"producer"
                    queue.inbox=queue.root/"inbox.txt"
                    queue.writer_gid=1
                    queue.segments.return_value=["foreign"] if fault=="cold-cursor" else []
                    receipts._generation.return_value=folder
                    import auto_detect_debug_window as debug
                    def read_file(path,*,owner_uid,writer_gid):
                        self.assertEqual((owner_uid,writer_gid),(0,1))
                        inode=2 if path==queue.inbox else 3
                        if fault=="cold-inode":
                            inode+=10
                        return SimpleNamespace(st_dev=1,st_ino=inode,st_nlink=1,
                            st_size=0,st_mtime_ns=0),b""
                    mock(debug,"_read_exact",side_effect=read_file)
                def seed(pr,qu,*,workspace,attest):
                    self.assertEqual((pr,qu,workspace),(proof,queue,work))
                    self.assertEqual(attest(),proof)
                    return folder,{**data,"pretraffic_sha256":"0"*64} if fault in ("seed","committed-seed") else data
                receipts._attest_learning_running_seed.side_effect=seed
                receipts.verify_learning_stopped_epoch.return_value=(
                    {**data,"generation":NEW} if fault in ("conflict","readback","verify-conflict","committed-receipt") else data)
                if fault=="verify-late-receipt":
                    receipts.verify_learning_stopped_epoch.side_effect=[data,{**data,"generation":NEW}]
                if cold_case:
                    receipts.verify_learning_stopped_epoch.return_value=(
                        {**cold_data,"pretraffic_sha256":"0"*64} if fault=="cold-epoch" else cold_data)
                def cleanup(*a):
                    self.assertEqual(self.store.read(),record)
                    events.append("cleanup")
                    if fault=="cleanup":
                        raise ValueError("partial cleanup")
                plan = mock(fw,"plan_postcommit_cleanup",return_value=[])
                cleanup_mock = mock(fw,"cleanup_committed",side_effect=cleanup)
                kernel = mock(fw,"verify_prior_state",side_effect=ValueError("not final")
                              if fault in ("verify-kernel","committed-kernel") else None)
                def finish(pr,qu,*,workspace,attest,expected_pretraffic_sha256):
                    self.assertEqual((pr,qu,workspace,expected_pretraffic_sha256),(proof,queue,work,SEED))
                    self.assertEqual(attest(),proof)
                    self.assertEqual(events,["cleanup"])
                    events.append("epoch")
                    if not epoch.exists():
                        epoch.write_bytes(b"fixture")
                    return data
                receipts.finish_learning_running.side_effect=finish
                def execute():
                    if cold_case:
                        function = (post._attest_auto_remove_cold_stopped_locked if cold_successor
                                    else post._attest_auto_remove_recovery_stopped_locked)
                        return function(actual,pending=pending,config_fd=4,config_digest=DIG,queue_fd=3)
                    if committed_case:
                        function = (post._attest_auto_remove_cold_committed_locked if cold_successor
                                    else post._attest_auto_remove_recovery_committed_locked)
                        return function(actual,pending=pending,config_fd=4,config_digest=DIG,queue_fd=3)
                    if cold_successor:
                        function = (post.native_attest_auto_remove_cold_running_locked if verify_only
                                    else post.native_finish_auto_remove_cold_epoch_locked)
                    else:
                        function = (post.native_attest_auto_remove_recovery_running_locked
                                    if verify_only else post.native_finish_auto_remove_recovery_epoch_locked)
                    return function(actual,config_fd=4,config_digest=DIG,queue_fd=5 if fault=="wrong-fd" else 3)
                if verify_only:
                    with patch.object(post.os,"fsync",side_effect=AssertionError("read-only fsync")) as sync:
                        if fault=="cold-ok":
                            self.assertEqual(execute(),cold_data)
                            self.assertGreaterEqual(stopped_census.call_count,2)
                            self.assertGreaterEqual(empty_kernel.call_count,2)
                            self.assertGreaterEqual(stopped_owner.call_count,2)
                            receipts._attest_learning_running_seed.assert_not_called()
                            queue.inherited_exclusive.assert_called_once_with(3)
                            queue.exclusive.assert_not_called()
                        elif fault in ("verify-ok","committed-ok"):
                            self.assertEqual(execute(),data)
                            self.assertEqual(check.call_count,0 if committed_case else 2)
                            self.assertGreaterEqual(kernel.call_count,2)
                            queue.inherited_exclusive.assert_called_once_with(3)
                            queue.exclusive.assert_not_called()
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                execute()
                        sync.assert_not_called()
                    if committed_case:
                        staged_owner.assert_not_called()
                        if cold_case:
                            terminal_owner.assert_not_called()
                            kernel.assert_not_called()
                            receipts._attest_learning_running_seed.assert_not_called()
                        elif fault!="committed-backup":
                            self.assertGreaterEqual(terminal_owner.call_count,1)
                    plan.assert_not_called()
                    cleanup_mock.assert_not_called()
                    receipts.finish_learning_running.assert_not_called()
                    self.assertEqual(events,[])
                    self.assertEqual(epoch.read_bytes() if epoch.exists() else None,before_epoch)
                elif fault in ("ok","retry"):
                    self.assertEqual(execute(),data)
                    self.assertEqual(events,["cleanup","epoch"])
                    self.assertEqual(check.call_count,2)
                    queue.inherited_exclusive.assert_called_once_with(3)
                    queue.exclusive.assert_not_called()
                else:
                    if fault=="config":
                        with self.assertRaisesRegex(source.OriginalSourceGateRefused,
                                "RUNNING_AUTO_RECOVERY_CONFIG_FD4_CHANGED"):
                            execute()
                        schema_read.assert_called_once_with(schema_path,0,65536)
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            execute()
                    self.assertEqual(events,["cleanup","epoch"] if fault in ("readback","late-history")
                        else ["cleanup"] if fault=="cleanup" else [])
                self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(op.committed_owner(self.store.read()),
                                 detail(RETRY) if committed_case and fault!="cold-pending" else None)
                self.assertEqual(self.config.read_bytes(),live_xml)
                self.assertEqual(self.calls,[])

    def test_auto_remove_cold_retry_transfer(self):
        import hashlib
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        empty=hashlib.sha256(b"").hexdigest()
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,
            "auto_remove_restore":{"schema":1,"operation_id":NEW,"previous_id":OLD,
                "candidate_sha256":DIG,"resource_scope_sha256":"5"*64,
                "previous_tree_sha256":TREE,"trial_tree_sha256":NEW_TREE,
                "restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}}
        previous_pending={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,
            "detail":detail(RETRY),"previous":history["previous"],
            "previous_manifest":history["previous_manifest"],"manifest":pin(RETRY,"8"*64),
            "auto_remove_recovery":{"schema":1,"restored_record":history,
                "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                "candidate_seal_sha256":"5"*64,
                "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True},
                "staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        previous=op._auto_remove_recovery_terminal(previous_pending)
        fresh="d"*32
        selected={"owner":{"id":fresh,"page":"strategies","candidate":DIG},
            "seal_sha256":"5"*64,"prior_wal_sha256":op._auto_remove_checkpoint_digest(previous),
            "retired_tree_sha256":NEW_TREE,
            "managed":[["managed/hostlist-youtube.txt","1"*64],["managed/hostlist-user.txt","2"*64]]}
        pending={**op._auto_remove_cold_prepared_projection(previous,selected),
            "phase":op.AUTO_REMOVE_COLD_EPOCH_FINALIZING,"manifest":pin(fresh,"8"*64),
            "auto_remove_cold_activation":{"wan":"lo0","kernel":"native-managed-kernel-empty",
                "retired_ready_sha256":READY,"idle_producer":[[1,2,0,empty],[1,3,0,empty]],
                "launch_claimed":True},
            "auto_remove_cold_staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}
        terminal=op._auto_remove_cold_terminal(pending)
        handoff=op._auto_remove_cold_handoff_pin(pending)
        owner=lambda ident:{"id":ident,"page":"strategies","candidate":DIG}
        initial={"schema":1,"mode":"remove","phase":"restarting","previous":{"lua/extra.lua":"1"*64},
            "incoming":{},"source_commit":"2"*40,"native_owner":owner(OLD),
            "trial_binding":{"owner":owner(NEW),"seal_sha256":"5"*64},"rollback_intent":True,
            "auto_remove_handoff":op._auto_remove_recovery_handoff_pin(previous_pending),
            "auto_remove_cold_successor":selected}
        failed={**pending,"phase":op.AUTO_REMOVE_COLD_FAILED}
        failed.pop("auto_remove_cold_staged")
        successor="e"*32
        raw_seal=b'{"id":"'+successor.encode()+b'"}'
        next_pin={**selected,"owner":owner(successor),"seal_sha256":hashlib.sha256(raw_seal).hexdigest()}
        expected=op._auto_remove_cold_prepared_projection(previous,next_pin)
        preimage=op._auto_remove_cold_preimage(failed)
        root=self.t/"resources"; state=self.t/"state"; work=state/"transaction"
        work.mkdir(parents=True)
        for fault in ("ok","pin-retry","lost-pin","lost-wal","foreign","consumed","wrong-fd","pristine","seal","prepared-retry"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=expected if fault=="prepared-retry" else failed
                self.store._persist_record(start)
                journal=copy.deepcopy(initial)
                if fault in ("pin-retry","prepared-retry","foreign"):
                    journal["auto_remove_cold_failures"]=[failed]
                    journal["auto_remove_cold_successor"]=next_pin
                if fault=="foreign":
                    journal["auto_remove_cold_successor"]={**next_pin,"owner":owner("f"*32)}
                resources._json_write(work/"journal.json",journal)
                before=(work/"journal.json").read_bytes()
                raw=(self.store.root/"operation.json").read_bytes()
                def returned(*a):
                    current=resources._load_journal(work)
                    resources._validate_auto_remove_cold_failures(current)
                    return {"journal":current,"owner":owner(OLD),"locations":{"lua/extra.lua":"live"}}
                def lineage(**kw):
                    return self.store.read(),previous_pending,returned()
                def pristine(*a,**kw):
                    if fault=="pristine":
                        raise ValueError("foreign runtime")
                    self.assertEqual(self.store.read(),failed)
                    return failed,preimage
                def capture(path,*a,**kw):
                    if path.name==seal.SEAL:
                        return raw_seal
                    if path.name=="plan.json":
                        return b"{}"
                    raise AssertionError(path)
                original_pin=resources._pin_auto_remove_cold_retry
                def pin_retry(r,s,**kw):
                    result=original_pin(root,state,**kw)
                    if fault=="lost-pin":
                        raise ValueError("pin readback lost")
                    return result
                def read_prepared(*a,**kw):
                    if fault=="lost-wal":
                        raise ValueError("WAL readback lost")
                    return self.store.read()
                import auto_detect_owner as auto_owner
                for mod,name,fn in (
                    (resources,"attest_auto_remove_returned_resources",returned),
                    (resources,"_pin_auto_remove_cold_retry",pin_retry),
                    (op,"_native_read_auto_remove_recovery_handoff_fd9",lineage),
                    (op,"_native_read_auto_remove_cold_prepared_fd9",read_prepared),
                    (ek,"_native_auto_remove_cold_start_preimage_locked",pristine),
                    (origin,"_capture_file",capture),
                    (origin,"verify_learning_retired_successor",lambda *a:tuple(tuple(row) for row in selected["managed"])),
                    (seal,"verify_seal",lambda *a,**kw:{"id":successor if fault!="seal" else "0"*32}),
                    (auto_owner,"_secure_bytes",lambda *a:b"<config/>"),
                    (source,"transferred_saved_config_fd4",lambda *a:(b"<config/>",None)),
                    (op,"_saved_start_plan_scope",lambda *a:None),
                    (wan,"_native_preflight",lambda *a:(_ for _ in ()).throw(AssertionError("nested Config reader under FD4"))),
                    (q,"_present",lambda *a:False)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                with patch.object(resources,"_json_write",wraps=resources._json_write) as writes, patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                    def retry():
                        return op._native_retry_auto_remove_cold_prepared_locked(
                            fresh if fault=="consumed" else successor,config_digest=DIG,
                            config_fd=5 if fault=="wrong-fd" else 4,queue_fd=3)
                    if fault in ("ok","pin-retry","prepared-retry"):
                        self.assertEqual(retry(),expected)
                        self.assertEqual(retry(),expected)
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            retry()
                    self.assertEqual(writes.call_count,1 if fault in ("ok","lost-pin","lost-wal") else 0)
                    self.assertEqual(persist.call_count,1 if fault in ("ok","pin-retry","lost-wal") else 0)
                final=expected if fault in ("ok","pin-retry","lost-wal","prepared-retry") else failed
                self.assertEqual(self.store.read(),final)
                self.assertIsNone(op.committed_owner(final))
                if fault in ("ok","pin-retry","lost-pin","lost-wal","prepared-retry"):
                    self.assertEqual(returned()["journal"]["auto_remove_cold_failures"],[failed])
                    self.assertEqual(returned()["journal"]["auto_remove_cold_successor"],next_pin)
                else:
                    self.assertEqual((work/"journal.json").read_bytes(),before)
                if final==start:
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # Actual FD9 route uses a fresh generation or the durable retry pin,
        # borrows original P2a only for the transfer, and binds after release.
        for fault in ("new","pinned","consumed","build","foreign","queue","wrong-fd","receipt","lost-wal","pin-changed"):
            with self.subTest(retry_route=fault),contextlib.ExitStack() as stack:
                self.store._persist_record(failed)
                journal=copy.deepcopy(initial)
                if fault=="pinned":
                    journal["auto_remove_cold_failures"]=[failed]
                    journal["auto_remove_cold_successor"]=next_pin
                witness={"owner":owner("0"*32 if fault=="foreign" else OLD),"journal":journal,
                    "locations":{"lua/extra.lua":"live"}}
                bound={**expected,"manifest":{**pin(successor,"8"*64),"seal_sha256":next_pin["seal_sha256"]}}
                final={k:v for k,v in bound.items() if k!="auto_remove_cold_successor"}
                final["phase"]="committed"
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1","EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"0"}))
                def returned(*a):
                    return copy.deepcopy(witness)
                stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=returned))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                    side_effect=lambda **kw:(self.store.read(),previous_pending,returned())))
                held=[]
                class Queue:
                    root=q.PRODUCER_ROOT if fault!="queue" else self.t/"foreign"
                    uid=0
                    locked_fd=4 if fault=="wrong-fd" else 3
                    @contextlib.contextmanager
                    def exclusive(self,*,existing_only):
                        if not existing_only: raise AssertionError("queue initialized")
                        held.append(True)
                        try: yield
                        finally: held.pop()
                stack.enter_context(patch.object(post,"_original_epoch_queue",
                    return_value=(Queue(),types.SimpleNamespace(root=q.EPOCH_ROOT))))
                calls=[]
                def child(command,**kw):
                    if command[-2]=="extra-resources-native-build-auto-cold":
                        self.assertEqual(held,[])
                        self.assertEqual(command[-1],fresh)
                        self.assertEqual(kw["pass_fds"],(9,))
                        calls.append("build")
                        return types.SimpleNamespace(returncode=0,stdout=b"bad\n" if fault=="build" else
                            ("auto-remove-cold-sealed="+(fresh if fault=="consumed" else successor)+"\n").encode())
                    if command[-4]=="auto-remove-cold-retry":
                        self.assertEqual(held,[True])
                        self.assertEqual(command[-3:],(successor,"strategies","--queue-fd=3"))
                        self.assertEqual(kw["pass_fds"],(9,3))
                        calls.append("transfer")
                        if fault!="lost-wal": self.store._persist_record(expected)
                        witness["journal"]["auto_remove_cold_successor"]=next_pin
                        witness["journal"]["auto_remove_cold_failures"]=[] if fault=="pin-changed" else [failed]
                        return types.SimpleNamespace(returncode=0,stdout=b"bad\n" if fault=="receipt" else
                            ('{"result":"auto-remove-cold-prepared","id":"'+successor+'"}\n').encode())
                    self.assertEqual(held,[])
                    self.assertEqual(command[-2:],("extra-resources-native-join-auto-recovery",successor))
                    self.assertEqual(kw["pass_fds"],(9,))
                    calls.append("join")
                    self.store._persist_record(final)
                    return types.SimpleNamespace(returncode=0,stdout=
                        ('{"result":"auto-remove-recovery-complete","id":"'+successor+'"}\n').encode())
                stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=child))
                def bind(ident):
                    self.assertEqual(held,[])
                    self.assertEqual(ident,successor)
                    self.store._persist_record(bound)
                    return bound
                binder=stack.enter_context(patch.object(source,"native_bind_auto_remove_cold_prepared_fd9",side_effect=bind))
                if fault in ("new","pinned"):
                    self.assertEqual(ek.native_resume_auto_remove_selected_fd9(OLD,DIG),"RESTORED")
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_resume_auto_remove_selected_fd9(OLD,DIG)
                self.assertEqual(calls,(["build"] if fault not in ("pinned","foreign") else [])+
                    (["transfer"] if fault in ("new","pinned","receipt","lost-wal","pin-changed") else [])+
                    (["join"] if fault in ("new","pinned") else []))
                self.assertEqual(binder.call_count,1 if fault in ("new","pinned") else 0)
                self.assertEqual(held,[])
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # FD9-only detached build qualification. The existing queue and
        # immutable sources are verified before and after the renderer.
        from unittest.mock import MagicMock
        import shared_apply_render as render
        # Real detached directory; never replace the process-wide os.listdir,
        # because the original WAL must still validate its own directory.
        detached_work=seal.WORK/successor
        detached_work.mkdir(parents=True)
        (detached_work/"candidate.xml").write_bytes(b"<config/>")
        (detached_work/"plan.json").write_bytes(b"{}")
        for fault in ("detached","sealed","consumed","pinned","producer","tree","config","foreign-seal"):
            with self.subTest(build=fault),contextlib.ExitStack() as stack:
                self.store._persist_record(failed)
                wal=(self.store.root/"operation.json").read_bytes()
                journal=copy.deepcopy(initial)
                if fault=="pinned":
                    journal["auto_remove_cold_failures"]=[failed]
                    journal["auto_remove_cold_successor"]=next_pin
                witness={"journal":journal}
                queue=MagicMock()
                queue.locked_fd=3
                stack.enter_context(patch.object(post,"_original_epoch_queue",return_value=(queue,None)))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                    return_value=(failed,previous_pending,witness)))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_cold_prepared_fd9",return_value=failed))
                stack.enter_context(patch.object(render,"regular",return_value=None))
                stack.enter_context(patch.object(q,"_reject_cold_recovery_residue",return_value=None))
                stack.enter_context(patch.object(q,"_present",return_value=False))
                stack.enter_context(patch.object(q,"_cold_locked_producer",return_value=(None,None) if fault=="producer" else ((READY,preimage.idle_producer),preimage.idle_producer)))
                stack.enter_context(patch.object(seal,"_release_hash",return_value=TREE if fault=="tree" else NEW_TREE))
                stack.enter_context(patch.object(wan,"_native_preflight",return_value={}))
                stack.enter_context(patch.object(wan,"_qualified_config",return_value=None))
                stack.enter_context(patch.object(wan,"_native_wan",return_value="lo0"))
                stack.enter_context(patch.object(op,"_saved_start_plan_scope",return_value=None))
                def capture_build(path,*args,**kw):
                    if path.name==seal.SEAL:
                        return raw_seal
                    if path.name=="plan.json":
                        return b"{}"
                    if path==locks.CONFIG_PATH and fault=="config":
                        return b"<foreign/>"
                    return b"<config/>"
                stack.enter_context(patch.object(origin,"_capture_file",side_effect=capture_build))
                stack.enter_context(patch.object(seal,"verify_seal",return_value={"id":successor if fault!="foreign-seal" else "0"*32}))
                stack.enter_context(patch.object(origin,"verify_learning_retired_successor",
                    return_value=tuple(tuple(row) for row in selected["managed"])))
                sealed=fault in ("sealed","foreign-seal")
                def build():
                    return op.native_auto_remove_cold_build_gate(fresh,fresh if fault=="consumed" else successor,sealed=sealed)
                with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")), patch.object(resources,"_json_write",side_effect=AssertionError("resource write")):
                    if fault in ("detached","sealed"):
                        self.assertEqual(build(),{"generation":successor,"previous":previous["detail"]["id"],
                            "tree_sha256":NEW_TREE,"sealed":sealed,
                            "managed":tuple(tuple(row) for row in selected["managed"]) if sealed else None})
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            build()
                self.assertEqual((self.store.root/"operation.json").read_bytes(),wal)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_cold_terminal_handoff(self):
        import hashlib
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        empty=hashlib.sha256(b"").hexdigest()
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,
            "auto_remove_restore":{"schema":1,"operation_id":NEW,"previous_id":OLD,
                "candidate_sha256":DIG,"resource_scope_sha256":"5"*64,
                "previous_tree_sha256":TREE,"trial_tree_sha256":NEW_TREE,
                "restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}}
        previous_pending={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,
            "detail":detail(RETRY),"previous":history["previous"],
            "previous_manifest":history["previous_manifest"],"manifest":pin(RETRY,"8"*64),
            "auto_remove_recovery":{"schema":1,"restored_record":history,
                "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                "candidate_seal_sha256":"5"*64,
                "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True},
                "staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        previous=op._auto_remove_recovery_terminal(previous_pending)
        fresh="d"*32
        selected={"owner":{"id":fresh,"page":"strategies","candidate":DIG},
            "seal_sha256":"5"*64,"prior_wal_sha256":op._auto_remove_checkpoint_digest(previous),
            "retired_tree_sha256":NEW_TREE,
            "managed":[["managed/hostlist-youtube.txt","1"*64],["managed/hostlist-user.txt","2"*64]]}
        pending={**op._auto_remove_cold_prepared_projection(previous,selected),
            "phase":op.AUTO_REMOVE_COLD_EPOCH_FINALIZING,"manifest":pin(fresh,"8"*64),
            "auto_remove_cold_activation":{"wan":"lo0","kernel":"native-managed-kernel-empty",
                "retired_ready_sha256":READY,"idle_producer":[[1,2,0,empty],[1,3,0,empty]],
                "launch_claimed":True},
            "auto_remove_cold_staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}
        terminal=op._auto_remove_cold_terminal(pending)
        handoff=op._auto_remove_cold_handoff_pin(pending)
        owner=lambda ident:{"id":ident,"page":"strategies","candidate":DIG}
        initial={"schema":1,"mode":"remove","phase":"restarting","previous":{"lua/extra.lua":"1"*64},
            "incoming":{},"source_commit":"2"*40,"native_owner":owner(OLD),
            "trial_binding":{"owner":owner(NEW),"seal_sha256":"5"*64},"rollback_intent":True,
            "auto_remove_handoff":op._auto_remove_recovery_handoff_pin(previous_pending),
            "auto_remove_cold_successor":selected}
        data={"generation":fresh,"pretraffic_sha256":SEED}
        root=self.t/"resources"; state=self.t/"state"; work=state/"transaction"
        work.mkdir(parents=True)
        for fault in ("ok","retry","unbound","foreign","proof","lost-terminal","replay"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=terminal if fault=="replay" else pending
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                journal=copy.deepcopy(initial)
                if fault in ("retry","lost-terminal","replay"):
                    journal["auto_remove_cold_handoff"]=handoff
                if fault=="foreign":
                    journal["auto_remove_cold_handoff"]={**handoff,"committed_wal_sha256":"0"*64}
                resources._json_write(work/"journal.json",journal)
                def returned(*a):
                    current=resources._load_journal(work)
                    if "auto_remove_cold_handoff" in current:
                        resources._validate_auto_remove_cold_handoff(current["auto_remove_cold_handoff"],current)
                    return {"journal":current,"owner":owner(OLD),"locations":{"lua/extra.lua":"live"}}
                def lineage(**kw):
                    witness=returned()
                    actual=self.store.read()
                    if actual["phase"]=="committed" and not kw.get("cold_terminal"):
                        raise ValueError("terminal not admitted")
                    return actual,previous_pending,witness
                original_pin=resources._pin_auto_remove_cold_handoff
                stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=returned))
                stack.enter_context(patch.object(resources,"_pin_auto_remove_cold_handoff",
                    side_effect=lambda r,s,**kw:original_pin(root,state,**kw)))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",side_effect=lineage))
                stack.enter_context(patch.object(post,"native_attest_auto_remove_cold_running_locked",
                    side_effect=ValueError("foreign proof") if fault=="proof" else None,return_value=data))
                stack.enter_context(patch.object(post,"_attest_auto_remove_cold_committed_locked",
                    side_effect=ValueError("lost terminal proof") if fault=="lost-terminal" else None,return_value=data))
                args=dict(config_fd=4,config_digest=DIG,queue_fd=3)
                with patch.object(resources,"_json_write",wraps=resources._json_write) as writes,                         patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                    if fault in ("ok","retry","lost-terminal"):
                        self.assertEqual(op.native_pin_auto_remove_cold_handoff_locked(pending,**args),handoff)
                        self.assertEqual(op.native_pin_auto_remove_cold_handoff_locked(pending,**args),handoff)
                        self.assertEqual(writes.call_count,1 if fault=="ok" else 0)
                        self.assertEqual(persist.call_count,0)
                        if fault=="lost-terminal":
                            with self.assertRaises((ValueError,RuntimeError)):
                                op._native_finish_auto_remove_cold_committed_locked(pending,**args)
                        else:
                            self.assertEqual(op._native_finish_auto_remove_cold_committed_locked(pending,**args),terminal)
                        self.assertEqual(persist.call_count,1)
                        self.assertEqual(self.store.read(),terminal)
                        self.assertEqual(returned()["journal"]["auto_remove_cold_handoff"],handoff)
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._native_finish_auto_remove_cold_committed_locked(pending,**args)
                        self.assertEqual(persist.call_count,1)
                    else:
                        if fault!="unbound":
                            with self.assertRaises((ValueError,RuntimeError)):
                                op.native_pin_auto_remove_cold_handoff_locked(pending,**args)
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._native_finish_auto_remove_cold_committed_locked(pending,**args)
                        self.assertEqual(persist.call_count,0)
                        self.assertEqual(writes.call_count,0)
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # Exact multi-cycle projection only: no resource journal or WAL writes.
        origin_pin=initial["auto_remove_handoff"]
        first_failed_id="e"*32
        first_failed_pin={**selected,"owner":owner(first_failed_id)}
        first_failed={**op._auto_remove_cold_prepared_projection(previous,first_failed_pin),
            "phase":op.AUTO_REMOVE_COLD_FAILED,"manifest":pin(first_failed_id,"8"*64),
            "auto_remove_cold_activation":pending["auto_remove_cold_activation"]}
        cycle={"handoff":handoff,"failures":[first_failed]}
        next_id="f"*32
        next_selected={**selected,"owner":owner(next_id),
            "prior_wal_sha256":op._auto_remove_checkpoint_digest(terminal)}
        next_prepared=op._auto_remove_cold_after_terminal_projection(
            origin_pin,[cycle],terminal,next_selected)
        self.assertEqual(next_prepared["previous"],terminal["detail"])
        self.assertEqual(next_prepared["previous_manifest"],terminal["manifest"])
        next_pending={**next_prepared,"phase":op.AUTO_REMOVE_COLD_EPOCH_FINALIZING,
            "manifest":pin(next_id,"8"*64),
            "auto_remove_cold_activation":pending["auto_remove_cold_activation"],
            "auto_remove_cold_staged":pending["auto_remove_cold_staged"]}
        next_terminal=op._auto_remove_cold_terminal(next_pending)
        second={"handoff":op._auto_remove_cold_handoff_pin(next_pending),"failures":[]}
        cycles=[cycle,second]
        image=copy.deepcopy(cycles)
        self.assertEqual(op._auto_remove_cold_completed_chain(origin_pin,cycles),
            (next_terminal,frozenset((OLD,NEW,RETRY,fresh,first_failed_id,next_id))))
        self.assertEqual(cycles,image)
        for exhausted in (OLD,NEW,RETRY,fresh,first_failed_id,next_id):
            with self.subTest(completed_exhausted=exhausted):
                with self.assertRaises((ValueError,RuntimeError)):
                    op._auto_remove_cold_after_terminal_projection(origin_pin,cycles,
                        next_terminal,{**next_selected,"owner":owner(exhausted),
                        "prior_wal_sha256":op._auto_remove_checkpoint_digest(next_terminal)})
        for bad in ([second,cycle],[cycle,cycle],
                    [{**cycle,"failures":[first_failed,first_failed]}],
                    [{**cycle,"failures":[pending]}],
                    [{**cycle,"handoff":{**handoff,"committed_wal_sha256":"0"*64}}],
                    [{**cycle,"failures":[{**first_failed,"previous":detail(NEW)}]}],
                    [{**cycle,"failures":[{**first_failed,"auto_remove_cold_successor":
                        {**first_failed_pin,"retired_tree_sha256":"0"*64}}]}]):
            with self.subTest(completed_invalid=bad):
                with self.assertRaises((ValueError,RuntimeError)):
                    op._auto_remove_cold_completed_chain(origin_pin,bad)
        with self.assertRaises((ValueError,RuntimeError)):
            op._auto_remove_cold_after_terminal_projection(origin_pin,[cycle],first_failed,next_selected)
        with self.assertRaises((ValueError,RuntimeError)):
            op._auto_remove_cold_after_terminal_projection(origin_pin,[cycle],terminal,
                {**next_selected,"prior_wal_sha256":"0"*64})

        # A cold terminal STOPPED is a previously successful generation,
        # not a failed launch. Retain the exact resource handoff and WAL.
        for fault in ("ok","pending","missing-pin","foreign-pin","epoch","proof","race","wrong-fd","wrong-queue"):
            with self.subTest(cold_terminal=fault),contextlib.ExitStack() as stack:
                start=pending if fault=="pending" else terminal
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                journal={**initial,"auto_remove_cold_handoff":handoff}
                if fault=="missing-pin": journal.pop("auto_remove_cold_handoff")
                if fault=="foreign-pin":
                    journal["auto_remove_cold_handoff"]={**handoff,"committed_wal_sha256":"0"*64}
                witness={"owner":owner(OLD),"journal":journal,"locations":{"lua/extra.lua":"live"}}
                observed=[]
                def lineage(*,config_fd,config_digest,cold_prepared,cold_terminal):
                    self.assertEqual((config_fd,config_digest,cold_prepared,cold_terminal),(4,DIG,True,True))
                    observed.append(True)
                    return self.store.read(),previous_pending,witness if fault!="race" or len(observed)==1 else {**witness,"owner":owner(NEW)}
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",side_effect=lineage))
                def stopped(current,**kw):
                    self.assertEqual(current,terminal)
                    self.assertEqual(kw,{"pending":pending,"config_fd":4,"config_digest":DIG,"queue_fd":3})
                    if fault=="proof": raise ValueError("foreign physical owner")
                    return {**data,"pretraffic_sha256":"0"*64} if fault=="epoch" else data
                proof=stack.enter_context(patch.object(post,"_attest_auto_remove_cold_stopped_locked",side_effect=stopped))
                with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")), \
                     patch.object(resources,"_json_write",side_effect=AssertionError("resource write")):
                    if fault=="ok":
                        self.assertEqual(op._native_attest_auto_remove_cold_terminal_stopped_locked(
                            config_fd=4,config_digest=DIG,queue_fd=3),(terminal,pending,data))
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._native_attest_auto_remove_cold_terminal_stopped_locked(
                                config_fd=5 if fault=="wrong-fd" else 4,config_digest=DIG,
                                queue_fd=6 if fault=="wrong-queue" else 3)
                self.assertEqual(proof.call_count,0 if fault in ("pending","missing-pin","foreign-pin","wrong-fd","wrong-queue") else 1)
                if fault in ("wrong-fd","wrong-queue"): self.assertEqual(observed,[])
                self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        for fault in ("ok","verify","pending","foreign-pin","backup","kernel","epoch","worker"):
            with self.subTest(cold_terminal_retire=fault),contextlib.ExitStack() as stack:
                import auto_detect_owner as auto_owner
                import auto_detect_minute as minute
                import auto_detect_epoch_receipts as epoch_mod
                start=pending if fault=="pending" else terminal
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                journal={**initial,"auto_remove_cold_handoff":handoff if fault!="foreign-pin" else
                    {**handoff,"committed_wal_sha256":"0"*64}}
                witness={"owner":owner(OLD),"journal":journal,"locations":{"lua/extra.lua":"live"}}
                def lineage(**kw):
                    self.assertEqual(kw,{"config_digest":DIG,"cold_prepared":True,"cold_terminal":True})
                    return self.store.read(),previous_pending,witness
                proof=types.SimpleNamespace(generation=fresh,operation_id=fresh,owner_candidate_sha256=DIG)
                cfg={"result":"prepared","snapshot":DIG,"enabled":"1","changes":0,"base":DIG,"candidate":DIG,"fields":[]}
                events=[]
                def retire():
                    events.append("worker")
                    if fault=="worker": return 69
                    print("auto-detect-retire="+("processed" if events.count("worker")==1 else "idle"))
                    return 0
                def ready():
                    events.append("ready")
                    print("auto-detect-retire=ready")
                    return 0
                for mod,name,fn in (
                    (op,"_native_read_auto_remove_recovery_handoff_fd9",lineage),
                    (auto_owner,"attest_learning_stopped_generation",lambda:proof),
                    (wan,"_native_preflight",lambda *a:cfg),(wan,"_native_wan",lambda:"lo0"),
                    (seal,"_release_hash",lambda *a:"0"*64 if fault=="backup" else NEW_TREE),
                    (origin,"verify_learning_retired_successor",lambda *a:tuple(tuple(row) for row in selected["managed"])),
                    (q,"_empty_kernel",lambda *a:"foreign" if fault=="kernel" else "native-managed-kernel-empty"),
                    (epoch_mod,"EpochReceipts",lambda **kw:types.SimpleNamespace(verify_learning_stopped_epoch=lambda *a,**kw:
                        {**data,"pretraffic_sha256":"0"*64} if fault=="epoch" else data)),
                    (minute,"native_retire_once",retire),(minute,"native_retired_ready",ready),
                    (op,"_native_bound_terminal_acked_tree",lambda *a:NEW_TREE)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")), \
                     patch.object(resources,"_json_write",side_effect=AssertionError("resource write")), \
                     patch.object(locks,"assert_inherited_config_fd",side_effect=AssertionError("nested FD4")):
                    def execute():
                        return op._native_retire_auto_remove_recovery_cold_fd9(
                            config_digest=DIG,verify_only=fault=="verify",_cold_terminal=True)
                    if fault in ("ok","verify"):
                        self.assertEqual(execute(),{"result":"retired","generation":fresh,"tree_sha256":NEW_TREE})
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            execute()
                self.assertEqual(events,["worker","worker","ready"] if fault=="ok" else
                    ["ready"] if fault=="verify" else ["worker"] if fault=="worker" else [])
                self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # Reuse the same durable fixture, but actually detach the transaction
        # directory using the original resource writer and real filesystem.
        root.mkdir()
        (root/"lua").mkdir()
        live_resource=root/"lua/extra.lua"
        live_resource.write_bytes(b"returned-original")
        inode=live_resource.stat().st_ino
        for fault in ("epoch","pending","committed","legacy","foreign","proof",
                      "quarantine","lost-terminal","lost-detach","claimed"):
            with self.subTest(resume=fault),contextlib.ExitStack() as stack:
                work.mkdir(exist_ok=True)
                qdir=resources._quarantine_path(root)
                qdir.mkdir(exist_ok=True)
                if fault=="quarantine":
                    (qdir/"foreign").write_bytes(b"foreign")
                start=pending if fault in ("epoch","pending","lost-terminal") else terminal
                if fault=="claimed":
                    start={**pending,"phase":op.AUTO_REMOVE_COLD_ACTIVATING}
                    start.pop("auto_remove_cold_staged")
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                journal=copy.deepcopy(initial)
                if fault not in ("epoch","claimed"):
                    journal["auto_remove_cold_handoff"]=handoff
                if fault=="foreign":
                    journal["auto_remove_cold_handoff"]={**handoff,"committed_wal_sha256":"0"*64}
                resources._json_write(work/"journal.json",journal)
                before=(work/"journal.json").read_bytes()
                def returned(*a):
                    current=resources._load_journal(work)
                    if "auto_remove_cold_handoff" in current:
                        resources._validate_auto_remove_cold_handoff(current["auto_remove_cold_handoff"],current)
                    return {"journal":current,"owner":owner(OLD),"locations":{"lua/extra.lua":"live"}}
                def lineage(**kw):
                    actual=self.store.read()
                    return actual,previous_pending,returned()
                def committed_proof(*a,**kw):
                    if fault=="proof" or fault=="lost-terminal" or (fault=="lost-detach" and not work.exists()):
                        raise ValueError("committed evidence refused")
                    self.assertEqual(self.store.read(),terminal)
                    return data
                original_pin=resources._pin_auto_remove_cold_handoff
                original_finish=resources._finish_auto_remove_recovery_handoff
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=returned))
                stack.enter_context(patch.object(resources,"_pin_auto_remove_cold_handoff",
                    side_effect=lambda r,s,**kw:original_pin(root,state,**kw)))
                stack.enter_context(patch.object(resources,"_finish_auto_remove_recovery_handoff",
                    side_effect=lambda r,s,**kw:original_finish(root,state,**kw)))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",side_effect=lineage))
                stack.enter_context(patch.object(post,"native_attest_auto_remove_cold_running_locked",return_value=data))
                stack.enter_context(patch.object(post,"_attest_auto_remove_cold_committed_locked",side_effect=committed_proof))
                epoch=stack.enter_context(patch.object(post,"native_finish_auto_remove_cold_epoch_locked",return_value=data))
                args=dict(config_fd=4,config_digest=DIG,queue_fd=3)
                with patch.object(resources,"_json_write",wraps=resources._json_write) as writes, patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                    if fault in ("epoch","pending","committed"):
                        self.assertEqual(op._native_resume_auto_remove_cold_handoff_locked(**args),"RESTORED")
                    elif fault=="legacy":
                        with self.assertRaises((ValueError,RuntimeError)):
                            original_finish(root,state,witness=returned(),attest=lambda:True)
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._native_resume_auto_remove_cold_handoff_locked(**args)
                    self.assertEqual(epoch.call_count,1 if fault=="epoch" else 0)
                    self.assertEqual(writes.call_count,1 if fault=="epoch" else 0)
                    self.assertEqual(persist.call_count,1 if fault in ("epoch","pending","lost-terminal") else 0)
                detached=fault in ("epoch","pending","committed","lost-detach")
                self.assertEqual(work.exists(),not detached)
                self.assertEqual(self.store.read(),terminal if fault!="claimed" else start)
                if not detached:
                    self.assertEqual((work/"journal.json").read_bytes(),before)
                if fault not in ("epoch","pending","lost-terminal"):
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(live_resource.stat().st_ino,inode)
                self.assertEqual(live_resource.read_bytes(),b"returned-original")
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])
                if fault=="quarantine":
                    (qdir/"foreign").unlink()
                if qdir.exists():
                    qdir.rmdir()

        # Production selector distinguishes the original committed trial
        # from a selected successor and never falls through on Auto.
        for fault in ("legacy","selected","foreign","failed-retire","committed","handoff"):
            with self.subTest(dispatch=fault),contextlib.ExitStack() as stack:
                start=copy.deepcopy(previous if fault=="handoff" else previous_pending if fault=="selected" else self.initial)
                start["phase"]=op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING if fault=="selected" else "committed"
                if fault=="legacy":
                    start.pop("manifest"); start.pop("previous_manifest")
                self.store._persist_record(start)
                witness={"owner":owner("0"*32 if fault=="foreign" else OLD),
                    "journal":{"phase":"restarting","rollback_intent":True},
                    "locations":{"lua/extra.lua":"quarantine"}}
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                if fault=="handoff":
                    witness["journal"]["auto_remove_handoff"]=op._auto_remove_recovery_handoff_pin(previous_pending)
                    witness["locations"]["lua/extra.lua"]="live"
                stack.enter_context(patch.object(resources,"_safe_state"))
                stack.enter_context(patch.object(resources,"_load_journal",return_value=witness["journal"]))
                ordinary=stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",return_value=witness))
                returned=stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",return_value=witness))
                stack.enter_context(patch.object(op,"native_attest_auto_remove_rollback",return_value=witness))
                def begin(trial):
                    self.assertEqual(trial,NEW)
                    restored={**history,"phase":op.AUTO_REMOVE_RESTORING}
                    self.store._persist_record(restored)
                    return restored
                checkpoint=stack.enter_context(patch.object(op,"native_begin_auto_remove_retired_restore",side_effect=begin))
                transport=stack.enter_context(patch.object(q,"_run_bound_restore_joined",
                    return_value=types.SimpleNamespace(returncode=70 if fault=="failed-retire" else 0,
                        stdout=("native-auto-remove-retired="+NEW+"\n").encode())))
                continuation=stack.enter_context(patch.object(ek,"native_resume_auto_remove_selected_fd9",return_value="RESTORED"))
                if fault in ("foreign","failed-retire"):
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_dispatch_auto_remove_recovery_fd9(OLD,"strategies",DIG)
                else:
                    self.assertEqual(ek.native_dispatch_auto_remove_recovery_fd9(OLD,"strategies",DIG),
                        "NOT_APPLICABLE" if fault=="legacy" else "RESTORED")
                self.assertEqual(transport.call_count,1 if fault in ("committed","failed-retire") else 0)
                self.assertEqual(checkpoint.call_count,1 if fault=="committed" else 0)
                self.assertEqual(continuation.call_count,1 if fault in ("committed","selected","handoff") else 0)
                if fault=="handoff":
                    ordinary.assert_not_called()
                    self.assertEqual(returned.call_count,2)
                else:
                    returned.assert_not_called()

        # TREE_RESTORED precedes inode return; do not mistake it for
        # completed return after a cut between the WAL fsync and rename.
        for fault in ("restoring","split","returned","wrong-receipt","lost-wal","lost-return"):
            with self.subTest(tree_cut=fault),contextlib.ExitStack() as stack:
                start={**history,"phase":op.AUTO_REMOVE_RESTORING} if fault=="restoring" else history
                self.store._persist_record(start)
                journal={k:v for k,v in initial.items() if not k.startswith("auto_remove_")}
                witness={"owner":owner(OLD),"journal":journal,
                    "locations":{"lua/extra.lua":"live" if fault=="returned" else "quarantine"}}
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                stack.enter_context(patch.object(op,"native_attest_auto_remove_rollback",
                    side_effect=lambda *a,**kw:copy.deepcopy(witness)))
                def returned(*a):
                    if set(witness["locations"].values())!={"live"}:
                        raise ValueError("partial resource return")
                    return copy.deepcopy(witness)
                stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=returned))
                stack.enter_context(patch.object(op,"_attest_auto_remove_returned_history",side_effect=lambda *a:returned()))
                def restore(ident):
                    self.assertEqual(ident,NEW)
                    if fault!="lost-wal": self.store._persist_record(history)
                    if fault!="lost-return": witness["locations"]["lua/extra.lua"]="live"
                    return {"result":"bad" if fault=="wrong-receipt" else "resources-restored","id":ident}
                # Lost WAL fixture must actually retain an invalid phase.
                if fault=="lost-wal": self.store._persist_record({**history,"phase":op.AUTO_REMOVE_RESTORING})
                worker=stack.enter_context(patch.object(ek,"native_auto_remove_restore_tree_original_fd9",side_effect=restore))
                build=stack.enter_context(patch.object(q,"_run_bound_restore_joined",
                    return_value=types.SimpleNamespace(returncode=70,stdout=b"")))
                # A deliberate build refusal stops all cases at the next
                # boundary, so no fresh physical execution is mocked here.
                with self.assertRaises((ValueError,RuntimeError)):
                    ek.native_resume_auto_remove_selected_fd9(OLD,DIG)
                worker.assert_called_once_with(NEW)
                self.assertEqual(build.call_count,1 if fault in ("restoring","split","returned") else 0)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # A committed first recovery can be RUNNING or cold STOPPED.
        # Only the latter enters original retirement/build; a pinned
        # successor is reused even if the transfer receipt was lost.
        for fault in ("ready","stopped","pinned","ambiguous","foreign","retire",
                      "build","pin","transfer","join"):
            with self.subTest(cold_selection=fault),contextlib.ExitStack() as stack:
                self.store._persist_record(previous)
                journal={k:v for k,v in initial.items() if k!="auto_remove_cold_successor"}
                if fault=="pinned": journal["auto_remove_cold_successor"]=selected
                witness={"owner":owner(OLD),"journal":journal,"locations":{"lua/extra.lua":"live"}}
                prepared={k:v for k,v in pending.items() if k not in
                    ("manifest","auto_remove_cold_activation","auto_remove_cold_staged")}
                prepared["phase"]=op.AUTO_REMOVE_COLD_PREPARED
                bound={**prepared,"manifest":pending["manifest"]}
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                def returned(*a):
                    return copy.deepcopy(witness)
                stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=returned))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                    side_effect=lambda **kw:(self.store.read(),previous_pending,returned())))
                state=stack.enter_context(patch.object(live,"examine_shared",return_value={
                    "source":"foreign" if fault=="foreign" else "native-common","config_digest":DIG,
                    "state":"interrupted" if fault=="ambiguous" else "ready" if fault in ("ready","join") else "stopped"}))
                retire=stack.enter_context(patch.object(op,"_native_retire_auto_remove_recovery_cold_fd9",
                    return_value={"result":"retired","generation":RETRY if fault!="retire" else OLD,
                        "tree_sha256":selected["retired_tree_sha256"]}))
                def pin_successor(generation,**kw):
                    self.assertEqual(generation,fresh)
                    if fault!="pin": witness["journal"]["auto_remove_cold_successor"]=selected
                    return selected
                pin_write=stack.enter_context(patch.object(op,"_native_pin_auto_remove_cold_successor_fd9",
                    side_effect=pin_successor))
                def transfer(generation,**kw):
                    self.assertEqual(generation,fresh)
                    if fault!="transfer": self.store._persist_record(prepared)
                    return prepared
                transfer_write=stack.enter_context(patch.object(op,"_native_record_auto_remove_cold_prepared_fd9",side_effect=transfer))
                def bind(generation):
                    self.assertEqual(generation,fresh)
                    self.store._persist_record(bound)
                    return bound
                bind_write=stack.enter_context(patch.object(source,"native_bind_auto_remove_cold_prepared_fd9",side_effect=bind))
                actions=[]
                def child(command,**kw):
                    self.assertEqual(kw["pass_fds"],(9,))
                    action,ident=command[-2:]
                    actions.append(action)
                    if action=="extra-resources-native-build-auto-cold":
                        self.assertEqual(ident,RETRY)
                        return types.SimpleNamespace(returncode=0,stdout=b"bad\n" if fault=="build" else
                            ("auto-remove-cold-sealed="+fresh+"\n").encode())
                    self.assertEqual(action,"extra-resources-native-join-auto-recovery")
                    expected=previous if fault in ("ready","join") else terminal
                    self.assertEqual(ident,expected["detail"]["id"])
                    self.store._persist_record(expected)
                    return types.SimpleNamespace(returncode=70 if fault=="join" else 0,
                        stdout=('{"result":"auto-remove-recovery-complete","id":"'+ident+'"}\n').encode())
                stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=child))
                if fault in ("ready","stopped","pinned"):
                    self.assertEqual(ek.native_resume_auto_remove_selected_fd9(OLD,DIG),"RESTORED")
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_resume_auto_remove_selected_fd9(OLD,DIG)
                self.assertEqual(state.call_count,0 if fault=="pinned" else 1)
                self.assertEqual(retire.call_count,1 if fault in ("stopped","retire","build","pin","transfer") else 0)
                self.assertEqual(pin_write.call_count,1 if fault in ("stopped","pin","transfer") else 0)
                self.assertEqual(transfer_write.call_count,1 if fault in ("stopped","pinned","transfer") else 0)
                self.assertEqual(bind_write.call_count,1 if fault in ("stopped","pinned") else 0)
                self.assertEqual(actions,(["extra-resources-native-build-auto-cold"] if fault in
                    ("stopped","build","pin","transfer") else [])+
                    (["extra-resources-native-join-auto-recovery"] if fault in ("ready","stopped","pinned","join") else []))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # The same public recovery journey resumes after the cold terminal
        # or after its next pin, before the common WAL transfer.
        for pinned in (False,True):
            with self.subTest(cold_terminal_pin=pinned),contextlib.ExitStack() as stack:
                self.store._persist_record(terminal)
                journal={**initial,"auto_remove_cold_handoff":handoff,
                         "auto_remove_cold_failures":[first_failed]}
                archived={k:v for k,v in journal.items() if k not in
                          ("auto_remove_cold_handoff","auto_remove_cold_failures")}
                archived.update(auto_remove_cold_completed=[cycle],auto_remove_cold_successor=next_selected)
                witness={"owner":owner(OLD),"journal":copy.deepcopy(archived if pinned else journal),
                         "locations":{"lua/extra.lua":"live"}}
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                def returned(*a):
                    return copy.deepcopy(witness)
                stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=returned))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                    side_effect=lambda **kw:(self.store.read(),previous_pending,returned())))
                status=stack.enter_context(patch.object(live,"examine_shared",return_value={
                    "source":"native-common","config_digest":DIG,"state":"stopped"}))
                retire=stack.enter_context(patch.object(op,"_native_retire_auto_remove_recovery_cold_fd9",
                    return_value={"result":"retired","generation":fresh,
                                  "tree_sha256":next_selected["retired_tree_sha256"]}))
                def pin_successor(generation,**kw):
                    self.assertEqual(generation,next_id)
                    witness["journal"]=copy.deepcopy(archived)
                    return next_selected
                pin_write=stack.enter_context(patch.object(op,"_native_pin_auto_remove_cold_successor_fd9",side_effect=pin_successor))
                def transfer(generation,**kw):
                    self.assertEqual(generation,next_id)
                    self.assertEqual(witness["journal"],archived)
                    self.store._persist_record(next_prepared)
                    return next_prepared
                transfer_write=stack.enter_context(patch.object(op,"_native_record_auto_remove_cold_prepared_fd9",side_effect=transfer))
                bound={**next_prepared,"manifest":next_pending["manifest"]}
                def bind(generation):
                    self.assertEqual(generation,next_id)
                    self.store._persist_record(bound)
                    return bound
                stack.enter_context(patch.object(source,"native_bind_auto_remove_cold_prepared_fd9",side_effect=bind))
                actions=[]
                def child(command,**kw):
                    self.assertEqual(kw["pass_fds"],(9,))
                    action,ident=command[-2:]
                    actions.append(action)
                    if action=="extra-resources-native-build-auto-cold":
                        self.assertEqual(ident,fresh)
                        return types.SimpleNamespace(returncode=0,stdout=("auto-remove-cold-sealed="+next_id+"\n").encode())
                    self.assertEqual((action,ident),("extra-resources-native-join-auto-recovery",next_id))
                    self.store._persist_record(next_terminal)
                    return types.SimpleNamespace(returncode=0,stdout=('{"result":"auto-remove-recovery-complete","id":"'+next_id+'"}\n').encode())
                stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=child))
                self.assertEqual(ek.native_resume_auto_remove_selected_fd9(OLD,DIG),"RESTORED")
                if pinned:
                    status.assert_not_called()
                    retire.assert_not_called()
                    pin_write.assert_not_called()
                else:
                    retire.assert_called_once_with(config_digest=DIG,_cold_terminal=True)
                    pin_write.assert_called_once_with(next_id,config_digest=DIG)
                transfer_write.assert_called_once_with(next_id,config_digest=DIG)
                self.assertEqual(actions,([] if pinned else ["extra-resources-native-build-auto-cold"])+
                    ["extra-resources-native-join-auto-recovery"])
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

        # FD9 continuation binds the actual selected generation before the
        # joined child. These doubles do not grant any native proof.
        import neutral_shared_apply_source_gate as source_gate
        for cold in (False,True):
            epoch_record = pending if cold else previous_pending
            terminal_record = terminal if cold else previous
            prepared_record = copy.deepcopy(epoch_record)
            if cold:
                prepared_record["phase"]=op.AUTO_REMOVE_COLD_PREPARED
                prepared_record.pop("auto_remove_cold_activation")
                prepared_record.pop("auto_remove_cold_staged")
            else:
                prepared_record["phase"]=op.AUTO_REMOVE_RECOVERY_PREPARED
                prepared_record["auto_remove_recovery"].pop("activation")
                prepared_record["auto_remove_recovery"].pop("staged")
            unbound={k:v for k,v in prepared_record.items() if k!="manifest"}
            ident=prepared_record["detail"]["id"]
            for fault in ("prepared","bound","epoch","foreign","bind-changed","bad-reply"):
                with self.subTest(fd9=fault,cold=cold),contextlib.ExitStack() as stack:
                    start=epoch_record if fault=="epoch" else prepared_record if fault=="bound" else unbound
                    self.store._persist_record(start)
                    witness={"owner":owner(OLD),"journal":copy.deepcopy(initial),"locations":{"lua/extra.lua":"live"}}
                    if fault=="foreign":
                        witness["owner"]=owner("0"*32)
                    stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                        "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                    stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",return_value=witness))
                    stack.enter_context(patch.object(op,"_attest_auto_remove_returned_history",return_value=witness))
                    stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                        side_effect=lambda **kw:(self.store.read(),previous_pending,witness)))
                    def bind(generation):
                        self.assertEqual(generation,ident)
                        self.store._persist_record(prepared_record)
                        return unbound if fault=="bind-changed" else prepared_record
                    bound=stack.enter_context(patch.object(source_gate,"native_bind_auto_remove_cold_prepared_fd9" if cold else
                        "native_bind_auto_remove_recovery_prepared_fd9",side_effect=bind))
                    def join(command,**kw):
                        self.assertEqual(command[-2:],("extra-resources-native-join-auto-recovery",ident))
                        self.assertEqual(kw["pass_fds"],(9,))
                        self.assertEqual(self.store.read(),epoch_record if fault=="epoch" else prepared_record)
                        self.store._persist_record(terminal_record)
                        return types.SimpleNamespace(returncode=0,stdout=b"bad\n" if fault=="bad-reply" else
                            ('{"result":"auto-remove-recovery-complete","id":"'+ident+'"}\n').encode())
                    child=stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=join))
                    if fault in ("prepared","bound","epoch"):
                        self.assertEqual(ek.native_resume_auto_remove_selected_fd9(OLD,DIG),"RESTORED")
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            ek.native_resume_auto_remove_selected_fd9(OLD,DIG)
                    self.assertEqual(bound.call_count,0 if fault in ("epoch","foreign") else 1)
                    self.assertEqual(child.call_count,0 if fault in ("foreign","bind-changed") else 1)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])

        # Joined dispatcher uses the actual durable phase. The original
        # physical/checkpoint/terminal handlers are doubled here; their
        # independent real-WAL/receipt tests above remain unchanged.
        for cold in (False,True):
            epoch_record = pending if cold else previous_pending
            terminal_record = terminal if cold else previous
            selected_id = epoch_record["detail"]["id"]
            phases = ((op.AUTO_REMOVE_COLD_PREPARED,op.AUTO_REMOVE_COLD_ACTIVATING,
                op.AUTO_REMOVE_COLD_ACTIVATED,op.AUTO_REMOVE_COLD_EPOCH_FINALIZING) if cold else
                (op.AUTO_REMOVE_RECOVERY_PREPARED,op.AUTO_REMOVE_RECOVERY_ACTIVATING,
                op.AUTO_REMOVE_RECOVERY_ACTIVATED,op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING))
            staged_record={**epoch_record,"phase":phases[2]}
            claimed_record=copy.deepcopy(epoch_record)
            claimed_record["phase"]=phases[1]
            if cold:
                claimed_record.pop("auto_remove_cold_staged")
                unclaimed_record=copy.deepcopy(claimed_record)
                unclaimed_record["auto_remove_cold_activation"].pop("launch_claimed")
                prepared_record={k:v for k,v in unclaimed_record.items() if k!="auto_remove_cold_activation"}
            else:
                claimed_record["auto_remove_recovery"].pop("staged")
                unclaimed_record=copy.deepcopy(claimed_record)
                unclaimed_record["auto_remove_recovery"]["activation"].pop("launch_claimed")
                prepared_record=copy.deepcopy(unclaimed_record)
                prepared_record["auto_remove_recovery"].pop("activation")
            prepared_record["phase"]=phases[0]
            transfer_journal=copy.deepcopy(initial)
            if not cold:
                transfer_journal.pop("auto_remove_cold_successor")
            pin_value=handoff if cold else op._auto_remove_recovery_handoff_pin(epoch_record)
            pin_key="auto_remove_cold_handoff" if cold else "auto_remove_handoff"
            transfer_journal.pop(pin_key,None)
            for fault in ("prepared","unclaimed","claimed","activated","epoch","pinned",
                          "committed","foreign-id","wrong-fd","bad-epoch","failed-join","foreign-pin"):
                with self.subTest(joined=fault,cold=cold),contextlib.ExitStack() as stack:
                    start={"prepared":prepared_record,"unclaimed":unclaimed_record,
                        "claimed":claimed_record,"activated":staged_record,
                        "committed":terminal_record}.get(fault,epoch_record)
                    if fault=="failed-join":
                        start=prepared_record
                    self.store._persist_record(start)
                    before=(self.store.root/"operation.json").read_bytes()
                    journal=copy.deepcopy(transfer_journal)
                    if fault in ("pinned","committed"):
                        journal[pin_key]=pin_value
                    if fault=="foreign-pin":
                        journal[pin_key]={"foreign":True}
                    events=[]
                    def witness(*a,**kw):
                        return {"journal":copy.deepcopy(journal)}
                    def launch(operation,**kw):
                        events.append("launch")
                        self.assertEqual(operation,selected_id)
                        if fault=="failed-join":
                            raise ValueError("ambiguous receipt")
                        self.store._persist_record(staged_record)
                        return staged_record,None
                    def checkpoint(record,**kw):
                        events.append("checkpoint")
                        self.assertEqual(record,staged_record)
                        return self.store._persist_record(epoch_record)
                    def finish_epoch(record,**kw):
                        events.append("epoch")
                        return {"generation":selected_id,"pretraffic_sha256":
                            "0"*64 if fault=="bad-epoch" else SEED}
                    def pin_handoff(record,**kw):
                        events.append("pin")
                        journal[pin_key]=pin_value
                        return pin_value
                    def resume(**kw):
                        events.append("resume")
                        if fault in ("foreign-pin","bad-epoch"):
                            raise ValueError("independent terminal proof refused")
                        self.store._persist_record(terminal_record)
                        return "RESTORED"
                    stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                        "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                    stack.enter_context(patch.object(resources,"attest_auto_remove_returned_resources",side_effect=witness))
                    stack.enter_context(patch.object(op,"_attest_auto_remove_returned_history",side_effect=witness))
                    stack.enter_context(patch.object(ek,"_native_execute_auto_remove_cold_start_locked" if cold else
                        "_native_execute_auto_remove_recovery_start_locked",side_effect=launch))
                    stack.enter_context(patch.object(self.store,"_record_native_auto_remove_cold_epoch_finalizing" if cold else
                        "_record_native_auto_remove_recovery_epoch_finalizing",side_effect=checkpoint))
                    stack.enter_context(patch.object(post,"native_finish_auto_remove_recovery_epoch_locked",side_effect=finish_epoch))
                    stack.enter_context(patch.object(op,"native_pin_auto_remove_recovery_handoff_locked",side_effect=pin_handoff))
                    stack.enter_context(patch.object(op,"_native_resume_auto_remove_cold_handoff_locked" if cold else
                        "_native_resume_auto_remove_recovery_handoff_locked",side_effect=resume))
                    def dispatch():
                        return ek._native_resume_auto_remove_joined_locked(
                            "0"*32 if fault=="foreign-id" else selected_id,DIG,
                            config_fd=5 if fault=="wrong-fd" else 4,queue_fd=3)
                    if fault in ("prepared","unclaimed","activated","epoch","pinned","committed"):
                        self.assertEqual(dispatch(),"RESTORED")
                        self.assertEqual(self.store.read(),terminal_record)
                        expected=(["launch"] if fault in ("prepared","unclaimed") else [])
                        if fault in ("prepared","unclaimed","activated"):
                            expected.append("checkpoint")
                        if not cold and fault!="committed":
                            if fault!="pinned":
                                expected.append("epoch")
                            expected.append("pin")
                        self.assertEqual(events,expected+["resume"])
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            dispatch()
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),before)
                        self.assertEqual(events,["launch"] if fault=="failed-join" else
                            (["resume"] if cold else ["epoch"] if fault=="bad-epoch" else [])
                            if fault in ("foreign-pin","bad-epoch") else [])
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])

    def test_auto_remove_forward_fd9_join(self):
        import hashlib
        import io
        old={"schema":1,"phase":"committed","detail":detail(OLD),"manifest":pin(OLD,OLD_ROOT)}
        prepared={k:v for k,v in self.initial.items() if k!="manifest"}
        bound=copy.deepcopy(self.initial)
        terminal={**bound,"phase":"committed"}
        owner={k:old["detail"][k] for k in ("id","page","candidate")}
        witness={"owner":owner,"journal":{"trial_binding":{"owner":detail(NEW)}},
            "upstream":{"lua/upstream.lua":"1"*64}}
        xml=b"<config/>"
        sealed={"id":NEW,"sha256":{"candidate.xml":hashlib.sha256(xml).hexdigest()}}
        for fault in ("ok","alternate-fd","foreign","mode","prepared-changed","bind-changed",
                      "queue","wrong-fd","wrong-receipt","lost-terminal","not-running","replay"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                self.store._persist_record(terminal if fault=="replay" else old)
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"0" if fault=="foreign" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"0"}))
                stack.enter_context(patch.object(op,"native_remove_trial_context",return_value=owner))
                stack.enter_context(patch.object(source,"verify_seal",return_value=sealed))
                stack.enter_context(patch.object(source,"_read",return_value=xml))
                stack.enter_context(patch.object(source,"_resume_saved_start_frame",return_value=b"frame"))
                stack.enter_context(patch.object(source,"decode_pipe",return_value={"mode":b"list" if fault=="mode" else b"auto"}))
                stack.enter_context(patch.object(op,"native_attest_auto_remove_pending",return_value=witness))
                def record(ident):
                    self.assertEqual(ident,NEW)
                    self.store._persist_record(prepared)
                    return {**prepared,"phase":"activating"} if fault=="prepared-changed" else prepared
                write=stack.enter_context(patch.object(op,"native_bound_auto_remove_record_prepared",side_effect=record))
                def bind(ident,raw):
                    self.assertEqual((ident,raw),(NEW,b"frame"))
                    if fault!="bind-changed": self.store._persist_record(bound)
                binding=stack.enter_context(patch.object(source,"native_bind_auto_remove_prepared_fd9",side_effect=bind))
                held=[]
                class Queue:
                    root=q.PRODUCER_ROOT if fault!="queue" else self.t/"foreign"
                    uid=0
                    locked_fd=9 if fault=="wrong-fd" else 4 if fault=="alternate-fd" else 3
                    @contextlib.contextmanager
                    def exclusive(self,*,existing_only):
                        if not existing_only: raise AssertionError("queue initialized")
                        held.append(True)
                        try: yield
                        finally: held.pop()
                stack.enter_context(patch.object(post,"_original_epoch_queue",
                    return_value=(Queue(),types.SimpleNamespace(root=q.EPOCH_ROOT))))
                def join(command,**kw):
                    self.assertEqual(held,[True])
                    fd=4 if fault=="alternate-fd" else 3
                    self.assertEqual(kw["pass_fds"],(9,fd))
                    self.assertEqual(command[-4:],("auto-remove-trial-join",NEW,"strategies",f"--queue-fd={fd}"))
                    self.assertEqual(self.store.read(),bound)
                    if fault!="lost-terminal": self.store._persist_record(terminal)
                    return types.SimpleNamespace(returncode=0,stdout=b"bad\n" if fault=="wrong-receipt" else
                        ('{"result":"auto-remove-trial-committed","id":"'+NEW+'"}\n').encode())
                child=stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=join))
                def running(ident,page):
                    self.assertEqual(held,[])
                    self.assertEqual((ident,page),(NEW,"strategies"))
                    return "stopped" if fault=="not-running" else "running"
                attest=stack.enter_context(patch.object(op,"native_bound_start_preflight",side_effect=running))
                out=io.StringIO(); err=io.StringIO()
                stack.enter_context(contextlib.redirect_stdout(out))
                stack.enter_context(contextlib.redirect_stderr(err))
                rc=source.main([NEW,"--auto-remove-trial"])
                success=fault in ("ok","alternate-fd")
                self.assertEqual(rc,0 if success else 70)
                self.assertEqual(out.getvalue(),"native-remove-applied="+NEW+"\n" if success else "")
                if fault=="wrong-fd":
                    self.assertIn("S13_REMOVE_TRIAL_QUEUE_FD",err.getvalue())
                self.assertEqual(write.call_count,0 if fault in ("foreign","mode","replay") else 1)
                self.assertEqual(binding.call_count,0 if fault in ("foreign","mode","replay","prepared-changed") else 1)
                self.assertEqual(child.call_count,1 if fault in ("ok","alternate-fd","wrong-receipt","lost-terminal","not-running") else 0)
                self.assertEqual(attest.call_count,1 if fault in ("ok","alternate-fd","not-running") else 0)
                self.assertEqual(held,[])
                self.assertEqual(self.config.read_bytes(),xml)
                self.assertEqual(self.calls,[])

    def test_auto_remove_forward_join_cli(self):
        import io
        for fault in ("ok","missing","wrong-queue","foreign-context","restore","nonterminal","uncertain"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                out=io.StringIO(); err=io.StringIO()
                stack.enter_context(contextlib.redirect_stdout(out))
                stack.enter_context(contextlib.redirect_stderr(err))
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_TRIAL":"0" if fault=="foreign-context" else "1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1" if fault=="restore" else "0"}))
                invoke=stack.enter_context(patch.object(ek,"native_execute_auto_remove_locked",
                    side_effect=ValueError("private diagnostic") if fault=="uncertain" else None,
                    return_value={"phase":"activated" if fault=="nonterminal" else "committed","detail":detail(NEW)}))
                args=["execute-auto-remove-trial-locked",NEW,DIG,"--inherited-queue"]
                if fault=="missing": args.pop()
                if fault=="wrong-queue": args[-1]="--queue-fd=4"
                rc=ek.main(args)
                if fault=="ok":
                    self.assertEqual(rc,0)
                    self.assertEqual(out.getvalue(),'{"result":"auto-remove-trial-committed","id":"'+NEW+'"}\n')
                else:
                    self.assertEqual(rc,64 if fault in ("missing","wrong-queue") else 70)
                    self.assertEqual(out.getvalue(),"")
                    self.assertNotIn("private diagnostic",err.getvalue())
                if fault in ("missing","wrong-queue","foreign-context","restore"):
                    invoke.assert_not_called()
                else:
                    invoke.assert_called_once_with(NEW,DIG,config_fd=4,queue_fd=3)

    def test_auto_remove_joined_cli(self):
        import io
        for fault in ("ok","missing","wrong-queue","extra","uncertain","nonterminal"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                out=io.StringIO(); err=io.StringIO()
                stack.enter_context(contextlib.redirect_stdout(out))
                stack.enter_context(contextlib.redirect_stderr(err))
                invoke=stack.enter_context(patch.object(ek,"_native_resume_auto_remove_joined_locked",
                    side_effect=ValueError("private diagnostic") if fault=="uncertain" else None,
                    return_value="pending" if fault=="nonterminal" else "RESTORED"))
                args=["resume-auto-remove-joined-locked",RETRY,DIG,"--inherited-queue"]
                if fault=="missing": args.pop()
                if fault=="wrong-queue": args[-1]="--queue-fd=4"
                if fault=="extra": args.append("foreign")
                rc=ek.main(args)
                if fault=="ok":
                    self.assertEqual(rc,0)
                    self.assertEqual(out.getvalue(),'{"result":"auto-remove-recovery-complete","id":"'+RETRY+'"}\n')
                else:
                    self.assertEqual(rc,64 if fault in ("missing","wrong-queue","extra") else 70)
                    self.assertEqual(out.getvalue(),"")
                    self.assertNotIn("private diagnostic",err.getvalue())
                if fault in ("missing","wrong-queue","extra"):
                    invoke.assert_not_called()
                else:
                    invoke.assert_called_once_with(RETRY,DIG,config_fd=4,queue_fd=3)

    def test_auto_remove_cold_epoch_checkpoint(self):
        import hashlib
        from dataclasses import replace
        empty=hashlib.sha256(b"").hexdigest()
        terminal={**self.initial,"phase":"committed"}
        selected={"owner":{"id":RETRY,"page":"strategies","candidate":DIG},
            "seal_sha256":"5"*64,"prior_wal_sha256":op._auto_remove_checkpoint_digest(terminal),
            "retired_tree_sha256":NEW_TREE,
            "managed":[["managed/hostlist-youtube.txt","1"*64],["managed/hostlist-user.txt","2"*64]]}
        prepared=op._auto_remove_cold_prepared_projection(terminal,selected)
        record={**prepared,"manifest":pin(RETRY,"8"*64),"phase":op.AUTO_REMOVE_COLD_ACTIVATED,
            "auto_remove_cold_activation":{"wan":"lo0","kernel":"native-managed-kernel-empty",
                "retired_ready_sha256":READY,"idle_producer":[[1,2,0,empty],[1,3,0,empty]],
                "launch_claimed":True},
            "auto_remove_cold_staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}
        expected={**record,"phase":op.AUTO_REMOVE_COLD_EPOCH_FINALIZING}
        preimage=op._auto_remove_cold_preimage(record)
        good=replace(self.staged,generation=RETRY,root_sha256="8"*64,backup_sha256=NEW_TREE)
        for fault in ("ok","wrong-fd","wrong-config","seed","process","backup","kernel",
                      "before-race","after-race","replay"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=expected if fault=="replay" else record
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                calls=[]
                def observe(actual,**kw):
                    self.assertEqual(self.store.read(),actual)
                    self.assertEqual(kw,dict(preimage=preimage,config_fd=4,
                        config_digest=DIG,queue_fd=3,_auto_remove_cold=True))
                    calls.append(actual["phase"])
                    if fault=="before-race" and len(calls)==2 or fault=="after-race" and actual==expected:
                        return replace(good,release_sha256="0"*64)
                    changes={"seed":dict(pretraffic_sha256="0"*64),
                        "backup":dict(backup_sha256=TREE),"kernel":dict(kernel_state="empty")}
                    return replace(good,**changes.get(fault,{}))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                    side_effect=lambda **kw:(self.store.read(),None,None)))
                stack.enter_context(patch.object(q,"attest_bound_quiescent_staged_under_fd9",side_effect=observe))
                stack.enter_context(patch.object(q,"_first_running_digest",
                    return_value="0"*64 if fault=="process" else "9"*64))
                def advance():
                    return self.store._record_native_auto_remove_cold_epoch_finalizing(
                        record,config_fd=4,config_digest="0"*64 if fault=="wrong-config" else DIG,
                        queue_fd=5 if fault=="wrong-fd" else 3)
                if fault=="ok":
                    self.assertEqual(advance(),expected)
                    self.assertEqual(calls,[op.AUTO_REMOVE_COLD_ACTIVATED]*2+
                        [op.AUTO_REMOVE_COLD_EPOCH_FINALIZING])
                    self.assertEqual(op._auto_remove_cold_preimage(expected),preimage)
                    self.assertFalse(op.native_lifecycle_gate("common-apply",root=self.store.root)["safe_to_mutate"])
                    with self.assertRaises((ValueError,RuntimeError)):
                        self.store.advance("committed",detail(RETRY))
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        advance()
                    self.assertEqual(self.store.read(),expected if fault in ("after-race","replay") else record)
                    if fault!="after-race":
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_epoch_checkpoint(self):
        import hashlib
        from dataclasses import replace
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATED,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,
                   "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True},
                   "staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        expected={**record,"phase":op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING}
        preimage=op._auto_remove_recovery_preimage(record)
        good=replace(self.staged,generation=RETRY,root_sha256="8"*64,
            backup_sha256=marker["restored_tree_sha256"])
        for fault in ("ok","wrong-fd","wrong-config","seed","process","backup","kernel",
                      "before-race","after-race","replay"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=expected if fault=="replay" else record
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                calls=[]
                def observe(actual,**kw):
                    self.assertEqual(self.store.read(),actual)
                    self.assertEqual(kw,dict(preimage=preimage,config_fd=4,
                        config_digest=DIG,queue_fd=3,_auto_remove_recovery=True))
                    calls.append(actual["phase"])
                    if fault=="before-race" and len(calls)==2 or fault=="after-race" and actual==expected:
                        return replace(good,release_sha256="0"*64)
                    changes={"seed":dict(pretraffic_sha256="0"*64),
                        "backup":dict(backup_sha256=TREE),"kernel":dict(kernel_state="empty")}
                    return replace(good,**changes.get(fault,{}))
                stack.enter_context(patch.object(q,"attest_bound_quiescent_staged_under_fd9",side_effect=observe))
                stack.enter_context(patch.object(q,"_first_running_digest",
                    return_value="0"*64 if fault=="process" else "9"*64))
                def advance():
                    return self.store._record_native_auto_remove_recovery_epoch_finalizing(
                        record,config_fd=4,config_digest="0"*64 if fault=="wrong-config" else DIG,
                        queue_fd=5 if fault=="wrong-fd" else 3)
                if fault=="ok":
                    self.assertEqual(advance(),expected)
                    self.assertEqual(calls,[op.AUTO_REMOVE_RECOVERY_ACTIVATED]*2+
                        [op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING])
                    self.assertEqual(op._auto_remove_recovery_preimage(expected),preimage)
                    self.assertFalse(op.native_lifecycle_gate("common-apply",root=self.store.root)["safe_to_mutate"])
                    with self.assertRaises((ValueError,RuntimeError)):
                        self.store.advance("committed",detail(RETRY))
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        advance()
                    self.assertEqual(self.store.read(),expected if fault in ("after-race","replay") else record)
                    if fault!="after-race":
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_cold_joined_physical_start(self):
        import hashlib
        from dataclasses import replace
        empty=hashlib.sha256(b"").hexdigest()
        terminal={**self.initial,"phase":"committed"}
        selected={"owner":{"id":RETRY,"page":"strategies","candidate":DIG},
            "seal_sha256":"5"*64,"prior_wal_sha256":op._auto_remove_checkpoint_digest(terminal),
            "retired_tree_sha256":NEW_TREE,
            "managed":[["managed/hostlist-youtube.txt","1"*64],["managed/hostlist-user.txt","2"*64]]}
        prepared=op._auto_remove_cold_prepared_projection(terminal,selected)
        activation={"wan":"lo0","kernel":"native-managed-kernel-empty",
            "retired_ready_sha256":READY,"idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        record={**prepared,"manifest":pin(RETRY,"8"*64),"phase":op.AUTO_REMOVE_COLD_ACTIVATING,
            "auto_remove_cold_activation":activation}
        claimed={**record,"auto_remove_cold_activation":{**activation,"launch_claimed":True}}
        preimage=op._auto_remove_cold_preimage(record)
        good=replace(self.staged,generation=RETRY,root_sha256="8"*64,backup_sha256=NEW_TREE)
        expected={**claimed,"phase":op.AUTO_REMOVE_COLD_ACTIVATED,
            "auto_remove_cold_staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}
        failed={**claimed,"phase":op.AUTO_REMOVE_COLD_FAILED}
        witness={"journal":{"auto_remove_cold_successor":selected}}
        for fault in ("ok","refused","typed-failure","ambiguous","timeout","no-claim",
                      "preimage","staged","replay","activated-replay","failed-replay",
                      "failure-seed","failure-foreign","failure-preimage","failure-postwrite"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=claimed if fault=="replay" else expected if fault=="activated-replay" else failed if fault=="failed-replay" else record
                self.store._persist_record(start)
                calls=[]
                def observe(operation,digest,**kw):
                    actual=self.store.read()
                    self.assertEqual((operation,digest,kw),(RETRY,DIG,
                        {"config_fd":4,"queue_fd":3,**({"failed":True} if actual==failed else {"activating":True})}))
                    if actual["phase"] not in (op.AUTO_REMOVE_COLD_ACTIVATING,op.AUTO_REMOVE_COLD_FAILED):
                        raise ValueError("not pristine")
                    if fault=="preimage" or (fault=="failure-preimage" and actual==claimed and calls==["launch","claim"]) or (fault=="failure-postwrite" and actual==failed):
                        raise ValueError("preimage changed")
                    return actual,preimage
                stack.enter_context(patch.object(ek,"_native_auto_remove_cold_start_preimage_locked",
                    side_effect=observe))
                def launch(command,**kw):
                    self.assertEqual(command[-5:],("shared-apply-auto-remove-cold-physical",
                        RETRY,DIG,"lo0","--inherited-queue"))
                    self.assertEqual(kw,{"pass_fds":(9,4,3),"budget":120,"capture_output":True})
                    self.assertEqual(self.store.read(),record)
                    calls.append("launch")
                    if fault=="refused":
                        return subprocess.CompletedProcess(command,69,b"",b"")
                    if fault!="no-claim":
                        self.assertEqual(ek._native_claim_auto_remove_cold_start_locked(
                            RETRY,DIG,"lo0",config_fd=4,queue_fd=3),(claimed,preimage))
                    if fault=="timeout":
                        raise subprocess.TimeoutExpired(command,120)
                    calls.append("claim")
                    if fault=="typed-failure" or fault.startswith("failure-"):
                        return subprocess.CompletedProcess(command,70,
                            b"saved-start-physical=failed:D16:70:no-live-pid\n",b"")
                    if fault=="ambiguous":
                        return subprocess.CompletedProcess(command,0,b"foreign\n",b"")
                    return subprocess.CompletedProcess(command,0,b"saved-start-physical=activated\n",b"")
                stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=launch))
                stack.enter_context(patch.object(q,"attest_bound_quiescent_staged_under_fd9",
                    return_value=replace(good,pretraffic_sha256=None) if fault=="staged" else good))
                stack.enter_context(patch.object(q,"_first_running_digest",return_value="9"*64))
                stack.enter_context(patch.object(op,"_native_read_auto_remove_recovery_handoff_fd9",
                    side_effect=lambda **kw:(self.store.read(),None,{"journal":{**witness["journal"],"auto_remove_cold_handoff":{}}} if fault=="failure-foreign" else witness)))
                stack.enter_context(patch.object(q,"_reject_cold_recovery_residue",return_value=None))
                stack.enter_context(patch.object(q,"_present",return_value=fault=="failure-seed"))
                discard=stack.enter_context(patch.object(post,"native_discard_linked_zero_cut_locked",
                    side_effect=ValueError("nonempty seed") if fault=="failure-seed" else AssertionError("unexpected cleanup")))
                def execute():
                    return ek._native_execute_auto_remove_cold_start_locked(
                        RETRY,DIG,config_fd=4,queue_fd=3)
                if fault=="ok":
                    self.assertEqual(execute(),(expected,good))
                    self.assertEqual(self.store.read(),expected)
                    with self.assertRaises((ValueError,RuntimeError)):
                        execute()
                else:
                    with self.assertRaises((ValueError,RuntimeError,subprocess.TimeoutExpired)):
                        execute()
                    self.assertEqual(self.store.read(),expected if fault=="activated-replay" else
                        failed if fault in ("typed-failure","failure-postwrite","failed-replay") else
                        record if fault in ("refused","no-claim","preimage") else claimed)
                self.assertEqual(calls,[] if fault in ("preimage","replay","activated-replay","failed-replay") else
                    ["launch"] if fault in ("refused","timeout") else ["launch","claim"])
                self.assertEqual(discard.call_count,1 if fault=="failure-seed" else 0)
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_joined_physical_start(self):
        import hashlib
        from dataclasses import replace
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        activation={"wan":"lo0","kernel":"native-managed-kernel-empty"}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,"activation":activation}}
        claimed={**record,"auto_remove_recovery":{**record["auto_remove_recovery"],
            "activation":{**activation,"launch_claimed":True}}}
        preimage=op._auto_remove_recovery_preimage(record)
        good=replace(self.staged,generation=RETRY,root_sha256="8"*64,
            backup_sha256=marker["restored_tree_sha256"])
        expected={**claimed,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATED,
            "auto_remove_recovery":{**claimed["auto_remove_recovery"],"staged":{
                "running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        for fault in ("ok","refused","typed-failure","ambiguous","timeout","no-claim",
                      "preimage","staged","replay","activated-replay"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=claimed if fault=="replay" else expected if fault=="activated-replay" else record
                self.store._persist_record(start)
                calls=[]
                def observe(operation,digest,**kw):
                    self.assertEqual((operation,digest,kw),(RETRY,DIG,
                        {"config_fd":4,"queue_fd":3,"activating":True}))
                    actual=self.store.read()
                    if actual["phase"]!=op.AUTO_REMOVE_RECOVERY_ACTIVATING:
                        raise ValueError("not pristine")
                    if fault=="preimage":
                        raise ValueError("preimage changed")
                    return actual,preimage
                stack.enter_context(patch.object(ek,"_native_auto_remove_recovery_start_preimage_locked",
                    side_effect=observe))
                def launch(command,**kw):
                    self.assertEqual(command[-5:],("shared-apply-auto-remove-recovery-physical",
                        RETRY,DIG,"lo0","--inherited-queue"))
                    self.assertEqual(kw,{"pass_fds":(9,4,3),"budget":120,"capture_output":True})
                    self.assertEqual(self.store.read(),record)
                    calls.append("launch")
                    if fault=="refused":
                        return subprocess.CompletedProcess(command,69,b"",b"")
                    if fault!="no-claim":
                        self.assertEqual(ek._native_claim_auto_remove_recovery_start_locked(
                            RETRY,DIG,"lo0",config_fd=4,queue_fd=3),(claimed,preimage))
                    if fault=="timeout":
                        raise subprocess.TimeoutExpired(command,120)
                    if fault=="typed-failure":
                        return subprocess.CompletedProcess(command,70,
                            b"saved-start-physical=failed:D16:70:no-live-pid\n",b"")
                    if fault=="ambiguous":
                        return subprocess.CompletedProcess(command,0,b"foreign\n",b"")
                    return subprocess.CompletedProcess(command,0,b"saved-start-physical=activated\n",b"")
                stack.enter_context(patch.object(q,"_run_bound_restore_joined",side_effect=launch))
                stack.enter_context(patch.object(q,"attest_bound_quiescent_staged_under_fd9",
                    return_value=replace(good,pretraffic_sha256=None) if fault=="staged" else good))
                stack.enter_context(patch.object(q,"_first_running_digest",return_value="9"*64))
                def execute():
                    return ek._native_execute_auto_remove_recovery_start_locked(
                        RETRY,DIG,config_fd=4,queue_fd=3)
                if fault=="ok":
                    self.assertEqual(execute(),(expected,good))
                    self.assertEqual(self.store.read(),expected)
                    with self.assertRaises((ValueError,RuntimeError)):
                        execute()
                else:
                    with self.assertRaises((ValueError,RuntimeError,subprocess.TimeoutExpired)):
                        execute()
                    self.assertEqual(self.store.read(),expected if fault=="activated-replay" else
                        record if fault in ("refused","no-claim","preimage") else claimed)
                self.assertEqual(calls,[] if fault in ("preimage","replay","activated-replay") else ["launch"])
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_staged_physical_attester(self):
        import hashlib
        import json
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        import auto_detect_owner as owner
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,
                   "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True}}}
        preimage=op._auto_remove_recovery_preimage(record)
        staged={**record,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATED,
                "auto_remove_recovery":{**record["auto_remove_recovery"],"staged":{
                    "running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        running=SimpleNamespace(pid=123,started="birth")
        proof=SimpleNamespace(generation=RETRY,operation_id=RETRY,owner_candidate_sha256=DIG,
                              owner=running,learning=())
        names=(f"learning-{RETRY}-3.txt",)
        for fault in ("activating","activated","ordinary","config","wan","backup","history",
                      "process","ipfw","seed-pin","running-pin","tree-pin"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                actual=staged if fault in ("activated","seed-pin","running-pin","tree-pin") else record
                self.store._persist_record(actual)
                raw=(self.store.root/"operation.json").read_bytes()
                queue, receipts=MagicMock(),MagicMock()
                receipts.verify_learning_running_pretraffic.return_value="0"*64 if fault=="seed-pin" else SEED
                def mock(mod,name,**kw):
                    return stack.enter_context(patch.object(mod,name,**kw))
                mock(q,"SharedApplyOperation",return_value=self.store)
                mock(q,"WORK",new=self.t/"work")
                mock(q,"COMMON_ACTIVE",new=self.t/"runtime-v2")
                mock(q,"require_lifecycle_lock")
                mock(q,"_full_prior_tree",return_value="0"*64 if fault=="tree-pin" else NEW_TREE)
                mock(q,"FreeBSDIPFWAdapter")
                mock(q,"shared_release_manifest",return_value={"rule_base":19000,"rule_max":19099})
                mock(q,"_verify_prior_idle_inode_identity")
                mock(q,"_first_running_digest",return_value="0"*64 if fault=="running-pin" else "9"*64)
                mock(owner,"_secure_bytes",return_value=b"<foreign/>" if fault=="config" else b"<config/>")
                mock(wan,"_native_wan_locked",return_value="em1" if fault=="wan" else "lo0")
                mock(roots,"_verify_original_pinned_root",return_value=json.dumps({
                    "schema":2,"generation":RETRY,"service":{"enabled":True,"target_mode":"auto"}}))
                mock(roots,"_original_plan_matches",return_value=True)
                mock(seal,"_stat")
                mock(seal,"_release_hash",return_value=TREE if fault=="backup" else marker["restored_tree_sha256"])
                mock(physical,"_running_native",return_value=running)
                mock(fw,"verify_staged_state",side_effect=ValueError("kernel drift") if fault=="ipfw" else None)
                mock(owner,"attest_bound_learning_staged_generation",return_value=(
                    SimpleNamespace(**{**vars(proof),"generation":NEW}) if fault=="process" else proof))
                mock(post,"_qualified_learning_sources",return_value=(RETRY,names))
                mock(post,"_original_epoch_queue",return_value=(queue,receipts))
                attest_history=mock(post,"_auto_remove_recovery_pretraffic_history",
                    return_value="0"*64 if fault=="history" else READY)
                def observe():
                    return _ORIGINAL_STAGED_ATTEST(actual,preimage=preimage,config_fd=4,
                        config_digest=DIG,queue_fd=3,_auto_remove_recovery=fault!="ordinary")
                if fault in ("activating","activated"):
                    result=observe()
                    self.assertEqual((result.generation,result.running,result.pretraffic_sha256,
                        result.backup_sha256,result.kernel_state),(RETRY,running,SEED,
                        marker["restored_tree_sha256"],"native-managed-kernel-staged"))
                    self.assertEqual(attest_history.call_count,2)
                    attest_history.assert_called_with(actual,self.t/"work"/RETRY,3,names,preparing=False)
                    self.assertEqual(queue.inherited_exclusive.call_count,2)
                    queue.exclusive.assert_not_called()
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        observe()
                self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_activated_exact_wal(self):
        import hashlib
        from dataclasses import replace
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,
                   "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True}}}
        preimage=op._auto_remove_recovery_preimage(record)
        good=replace(self.staged,generation=RETRY,root_sha256="8"*64,
                     backup_sha256=marker["restored_tree_sha256"])
        expected={**record,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATED,
                  "auto_remove_recovery":{**record["auto_remove_recovery"],"staged":{
                      "running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        for fault in ("ok","wrong-fd","wrong-config","preimage","no-process","no-seed","backup",
                      "kernel","root","ready","before-race","after-race","process-race"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                self.store._persist_record(record)
                raw=(self.store.root/"operation.json").read_bytes()
                calls=[]
                def staged(actual,**kw):
                    self.assertEqual(self.store.read(),actual)
                    self.assertEqual(kw,dict(preimage=preimage,config_fd=4,config_digest=DIG,
                                           queue_fd=3,_auto_remove_recovery=True))
                    calls.append(actual["phase"])
                    if fault=="before-race" and len(calls)==2:
                        return replace(good,release_sha256="0"*64)
                    if fault=="after-race" and actual==expected:
                        return replace(good,release_sha256="0"*64)
                    changes={"no-process":dict(running=None),"no-seed":dict(pretraffic_sha256=None),
                             "backup":dict(backup_sha256=TREE),"kernel":dict(kernel_state="empty"),
                             "root":dict(root_sha256=NEW_ROOT),"ready":dict(retired_ready_sha256=SEED)}
                    return replace(good,**changes.get(fault,{}))
                stack.enter_context(patch.object(q,"attest_bound_quiescent_staged_under_fd9",side_effect=staged))
                stack.enter_context(patch.object(q,"_first_running_digest",
                    side_effect=lambda *a,**kw:"0"*64 if fault=="process-race" and len(calls)>1 else "9"*64))
                def advance():
                    return self.store._record_native_auto_remove_recovery_activated(
                        record,preimage=replace(preimage,verified_wan_device="em1") if fault=="preimage" else preimage,
                        config_fd=4,queue_fd=5 if fault=="wrong-fd" else 3,
                        config_digest="0"*64 if fault=="wrong-config" else DIG)
                if fault=="ok":
                    self.assertEqual(advance(),(expected,good))
                    self.assertEqual(calls,[op.AUTO_REMOVE_RECOVERY_ACTIVATING]*2+[op.AUTO_REMOVE_RECOVERY_ACTIVATED])
                    self.assertEqual(self.store.read(),expected)
                    self.assertIsNone(op.committed_owner(expected))
                    self.assertEqual(op._auto_remove_recovery_preimage(expected),preimage)
                    self.assertFalse(op.native_lifecycle_gate("common-apply",root=self.store.root)["safe_to_mutate"])
                    with self.assertRaises((ValueError,RuntimeError)):
                        advance()
                    with self.assertRaises((ValueError,RuntimeError)):
                        self.store.advance("committed",detail(RETRY))
                    for malformed in ({**expected,"phase":"committed"},
                        {**expected,"auto_remove_recovery":record["auto_remove_recovery"]}):
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._validate_record(malformed)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        advance()
                    self.assertEqual(self.store.read(),expected if fault=="after-race" else record)
                    if fault!="after-race":
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_locked_start_preimage(self):
        import hashlib
        import auto_detect_owner as owner
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        bound={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_PREPARED,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64}}
        plan_sha="7"*64
        witness=op._config_observation_witness(history["detail"],plan_sha,DIG)
        original_config=source.transferred_saved_config_fd4
        for fault in ("ok","unbound","digest","fd","config","history","history-late",
                      "resource-race","kernel","wan","wal-race","activate","activate-retry",
                      "activate-lost-proof","activate-prewrite-race","activate-pin-drift",
                      "activate-residue"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                start=({k:v for k,v in bound.items() if k!="manifest"} if fault=="unbound" else bound)
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                calls=[]
                activated={**bound,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATING,
                    "auto_remove_recovery":{**bound["auto_remove_recovery"],
                        "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty"}}}
                def reader(operation):
                    self.assertEqual(operation,RETRY)
                    record=self.store.read()
                    op._validate_record(record)
                    return record
                def history_check(trial, seen, *, config_fd, queue_fd, verify_only):
                    self.assertEqual((trial,seen,config_fd,queue_fd,verify_only),
                        (NEW,witness,4,3,True))
                    actual=self.store.read()
                    self.assertIn(actual,(bound,activated))
                    self.assertEqual(op._native_auto_remove_verification_scope(NEW),(actual,history))
                    calls.append("history")
                    if fault=="wal-race":
                        self.store._persist_record({k:v for k,v in bound.items() if k!="manifest"})
                    result=("resources-restored" if fault=="history" or
                            (fault=="history-late" and len(calls)>1) or
                            (fault=="activate-lost-proof" and actual==activated) or
                            (fault=="activate-prewrite-race" and len(calls)>2) else "resources-qualified")
                    return {"result":result,"id":NEW}
                def resources(actual, prior):
                    self.assertIn(actual,(bound,activated))
                    self.assertEqual(prior,history)
                    return {"inode":len(calls) if fault=="resource-race" else 7}
                def config_attest(xml,fd):
                    self.assertEqual((xml,fd),(b"<config/>",4))
                    if fault=="config":
                        return (b"<changed/>", (1,2), None)
                    return original_config(xml,fd)
                for mod,name,fn in (
                    (op,"native_read_auto_remove_recovery_prepared",reader),
                    (q,"native_install_auto_remove_restore_locked",history_check),
                    (op,"_attest_auto_remove_returned_history",resources),
                    (seal,"_attest_retired_remove_restore_layout",lambda *a,**kw:"installed"),
                    (seal,"verify_seal",lambda *a,**kw:{"sha256":{"plan.json":plan_sha}}),
                    (owner,"_secure_bytes",lambda *a:b"<config/>"),
                    (source,"transferred_saved_config_fd4",config_attest),
                    (q,"_empty_kernel",lambda path:"changed" if fault=="kernel" and
                        path.parent.name==RETRY else "native-managed-kernel-empty"),
                    (q,"_sealed_candidate_wan",lambda *a,**kw:"em1" if fault=="wan" else "lo0")):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                if fault.startswith("activate"):
                    if fault in ("activate-pin-drift","activate-residue"):
                        self.store._persist_record(activated)
                        if fault=="activate-pin-drift":
                            altered=copy.deepcopy(activated)
                            altered["auto_remove_recovery"]["activation"]["wan"]="em1"
                            self.store._persist_record(altered)
                            # Keep original historical seam aligned to the actual durable record.
                            activated=altered
                        else:
                            residue=q.EPOCH_ROOT/RETRY
                            residue.mkdir()
                            stack.callback(residue.rmdir)
                    if fault in ("activate","activate-retry"):
                        record,proof=ek._native_begin_auto_remove_recovery_start_locked(
                            RETRY,DIG,config_fd=4,queue_fd=3)
                        self.assertEqual(record,activated)
                        self.assertEqual(proof,op._auto_remove_recovery_preimage(activated))
                        self.assertIsNone(op.committed_owner(record))
                        self.assertFalse(op.native_lifecycle_gate("common-apply",
                            root=self.store.root)["safe_to_mutate"])
                        self.assertFalse(op.native_lifecycle_gate("common-recover-activating",
                            root=self.store.root)["safe_to_mutate"])
                        with self.assertRaises((ValueError,RuntimeError)):
                            self.store.advance("activated",detail(RETRY))
                        with self.assertRaises((ValueError,RuntimeError)):
                            self.store.advance("prepared",detail("f"*32))
                        if fault=="activate-retry":
                            with patch.object(self.store,"_persist_record",side_effect=AssertionError("retry wrote WAL")):
                                self.assertEqual(ek._native_begin_auto_remove_recovery_start_locked(
                                    RETRY,DIG,config_fd=4,queue_fd=3),(record,proof))
                        for malformed in (
                                {k:v for k,v in record.items() if k!="manifest"},
                                {**record,"phase":"activating"},
                                {**record,"phase":"committed"},
                                {**record,"auto_remove_recovery":bound["auto_remove_recovery"]}):
                            with self.assertRaises((ValueError,RuntimeError)):
                                op._validate_record(malformed)
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            ek._native_begin_auto_remove_recovery_start_locked(
                                RETRY,DIG,config_fd=4,queue_fd=3)
                        expected=bound if fault=="activate-prewrite-race" else activated
                        self.assertEqual(self.store.read(),expected)
                        self.assertIsNone(op.committed_owner(self.store.read()))
                elif fault=="ok":
                    record,proof=ek._native_auto_remove_recovery_start_preimage_locked(
                        RETRY,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(record,bound)
                    self.assertEqual(proof.previous_release_sha256,marker["restored_tree_sha256"])
                    self.assertEqual(proof.old_state,"auto-remove-recovery-stopped")
                    self.assertEqual(proof.retirement_state,"original-auto-remove-two-epochs-retired")
                    self.assertEqual(proof.retired_ready_sha256,READY)
                    self.assertEqual(proof.idle_producer,tuple(tuple(row) for row in marker["idle_producer"]))
                    self.assertEqual((proof.authorization,proof.physical_transition_allowed,
                        proof.promotion_allowed),("NONE",False,False))
                    self.assertEqual(calls,["history","history"])
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek._native_saved_start_preimage_locked(RETRY,DIG,config_fd=4,queue_fd=3)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek._native_auto_remove_recovery_start_preimage_locked(
                            RETRY,"9"*64 if fault=="digest" else DIG,
                            config_fd=4,queue_fd=2 if fault=="fd" else 3)
                if fault!="wal-race" and not fault.startswith("activate"):
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_cold_start_preimage(self):
        import auto_detect_owner as owner
        terminal={**self.initial,"phase":"committed"}
        fresh="d"*32
        selected={"owner":{"id":fresh,"page":"strategies","candidate":DIG},
            "seal_sha256":"5"*64,"prior_wal_sha256":op._auto_remove_checkpoint_digest(terminal),
            "retired_tree_sha256":NEW_TREE,
            "managed":[["managed/hostlist-youtube.txt","1"*64],
                       ["managed/hostlist-user.txt","2"*64]]}
        prepared=op._auto_remove_cold_prepared_projection(terminal,selected)
        pinned={**prepared,"manifest":pin(fresh,"8"*64)}
        import hashlib
        idle=((1,2,0,hashlib.sha256(b"").hexdigest()),(1,3,0,hashlib.sha256(b"").hexdigest()))
        config_image=(b"<config/>",("fixture-inode",),None)
        for fault in ("ok","unbound","foreign","wrong-fd","config","retirement",
                      "tree","kernel","wan","race","activate","claim-lost"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                start=prepared if fault=="unbound" else pinned
                self.store._persist_record(start)
                raw=(self.store.root/"operation.json").read_bytes()
                def read_cold(operation):
                    if operation!=fresh:
                        raise ValueError("foreign cold generation")
                    return self.store.read()
                def read_activating(operation,*,config_digest,activating):
                    self.assertEqual((operation,config_digest,activating),(fresh,DIG,True))
                    self.assertEqual(self.store.read()["phase"],op.AUTO_REMOVE_COLD_ACTIVATING)
                    return self.store.read()
                observed=[]
                def read_tree(path,uid):
                    self.assertEqual((path,uid),(live.COMMON_ACTIVE,0))
                    observed.append("tree")
                    return TREE if fault=="tree" or (fault=="race" and len(observed)>2) else NEW_TREE
                def kernel(path):
                    return "native-kernel-absent" if fault=="kernel" and path==seal.WORK/fresh/"release" else "native-managed-kernel-empty"
                for mod,name,fn in (
                    (op,"native_read_auto_remove_cold_prepared",read_cold),
                    (op,"_native_read_auto_remove_cold_prepared_fd9",read_activating),
                    (owner,"_secure_bytes",lambda *a:b"<config/>"),
                    (source,"transferred_saved_config_fd4",lambda *a:
                        (b"<foreign/>",(),None) if fault=="config" else config_image),
                    (q,"_cold_locked_producer",lambda *a:
                        ((READY,()),idle) if fault=="retirement" else ((READY,idle),idle)),
                    (seal,"_release_hash",read_tree),
                    (q,"_empty_kernel",kernel),
                    (q,"_sealed_candidate_wan",lambda *a,**kw:"em0" if fault=="wan" else "lo0")):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                if fault in ("activate","claim-lost"):
                    with patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                        def begin():
                            return ek._native_begin_auto_remove_cold_start_locked(fresh,DIG,config_fd=4,queue_fd=3)
                        def claim(wan_device="lo0"):
                            return ek._native_claim_auto_remove_cold_start_locked(fresh,DIG,wan_device,config_fd=4,queue_fd=3)
                        active,proof=begin()
                        self.assertEqual(active["phase"],op.AUTO_REMOVE_COLD_ACTIVATING)
                        self.assertEqual(active["auto_remove_cold_successor"],selected)
                        self.assertEqual(op._auto_remove_cold_preimage(active),proof)
                        self.assertEqual(begin(),(active,proof))
                        self.assertEqual(persist.call_count,1)
                        for bad in ({**active,"phase":op.AUTO_REMOVE_COLD_PREPARED},
                                    {**active,"auto_remove_cold_activation":{**active["auto_remove_cold_activation"],"launch_claimed":False}},
                                    {**active,"auto_remove_cold_activation":{**active["auto_remove_cold_activation"],"idle_producer":[]}}):
                            with self.assertRaises((ValueError,RuntimeError)):
                                op._validate_record(bad)
                        with self.assertRaises((ValueError,RuntimeError)):
                            claim("em0")
                        self.assertEqual(persist.call_count,1)
                        if fault=="claim-lost":
                            original=ek._native_auto_remove_cold_start_preimage_locked
                            def lost(*a,**kw):
                                if self.store.read()["auto_remove_cold_activation"].get("launch_claimed"):
                                    raise ValueError("lost post-claim proof")
                                return original(*a,**kw)
                            with patch.object(ek,"_native_auto_remove_cold_start_preimage_locked",side_effect=lost):
                                with self.assertRaises((ValueError,RuntimeError)):
                                    claim()
                        else:
                            claimed,receipt=claim()
                            self.assertEqual(receipt,proof)
                            self.assertEqual(claimed,self.store.read())
                        claimed=self.store.read()
                        self.assertTrue(claimed["auto_remove_cold_activation"]["launch_claimed"])
                        self.assertEqual(claimed["auto_remove_cold_successor"],selected)
                        raw_claimed=(self.store.root/"operation.json").read_bytes()
                        for retry in (begin,claim):
                            with self.assertRaises((ValueError,RuntimeError)):
                                retry()
                        with self.assertRaises((ValueError,RuntimeError)):
                            self.store.advance("activated",detail(fresh))
                        self.assertEqual(persist.call_count,2)
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw_claimed)
                        self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                        self.assertIsNone(op.committed_owner(claimed))
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                    def check():
                        return ek._native_auto_remove_cold_start_preimage_locked(
                            "e"*32 if fault=="foreign" else fresh,DIG,
                            config_fd=5 if fault=="wrong-fd" else 4,queue_fd=3)
                    if fault=="ok":
                        record,proof=check()
                        self.assertEqual(record,pinned)
                        self.assertEqual(proof,q.QuiescentPreimage(fresh,"8"*64,NEW,NEW_TREE,
                            DIG,DIG,"lo0","auto-remove-cold-stopped",
                            "native-managed-kernel-empty","original-auto-remove-cold-epoch-retired",
                            retired_ready_sha256=READY,idle_producer=idle))
                        self.assertEqual(check(),(record,proof))
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            check()
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    self.assertIsNone(op.committed_owner(start))
                    self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])

    def test_auto_remove_fresh_recovery_root_binding(self):
        import hashlib
        import json
        import neutral_root_bound_preflight as bound
        empty=hashlib.sha256(b"").hexdigest()
        initial={**self.initial,"phase":"committed"}
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        fresh={ "schema":1,"phase":op.AUTO_REMOVE_RECOVERY_PREPARED,"detail":detail(RETRY),
            "previous":history["previous"],"previous_manifest":history["previous_manifest"],
            "auto_remove_recovery":{"schema":1,"restored_record":history,
                "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                "candidate_seal_sha256":"5"*64}}
        manifest=pin(RETRY,"8"*64)
        pinned={**fresh,"manifest":manifest}
        work=seal.WORK/RETRY
        work.mkdir(parents=True)
        (work/"candidate.xml").write_bytes(b"<config/>")
        config={"result":"prepared","snapshot":DIG,"enabled":"1","changes":0,
                "base":DIG,"candidate":DIG,"fields":[]}
        good=roots.PreparedRootReceipt(RETRY,manifest["root_sha256"],manifest["seal_sha256"],DIG)
        for fault in ("ok","staged","bound","wrong-mode","wrong-seal","history","history-after",
                      "config","config-xml","receipt","post-bind","wrong-trial"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                start=pinned if fault=="bound" else fresh
                self.store._persist_record(start)
                before=(self.store.root/"operation.json").read_bytes()
                calls=[]
                src=types.SimpleNamespace(effective=object(),native=object(),
                    original_seal_sha256=manifest["seal_sha256"])
                def reader(operation):
                    self.assertEqual(operation,RETRY)
                    record=self.store.read()
                    op._validate_record(record)
                    return record
                def joined(trial,*,verify_only):
                    self.assertEqual((trial,verify_only),(NEW,True))
                    actual,old=op._native_auto_remove_verification_scope(trial)
                    self.assertEqual(actual,self.store.read())
                    self.assertEqual(old,history)
                    if fault=="history" or (fault=="history-after" and actual==pinned):
                        return {"result":"resources-restored","id":NEW}
                    return {"result":"resources-qualified","id":NEW}
                def capture(path,limit,uid=None):
                    if path==work/"candidate.xml" and fault=="config-xml":
                        return b"<foreign/>"
                    return path.read_bytes()
                def verify(**kwargs):
                    calls.append("attest")
                    if fault=="post-bind" and self.store.read()==pinned:
                        raise ValueError("fixture lost post-bind proof")
                    if fault=="wrong-seal":
                        return roots.PreparedRootReceipt(RETRY,good.root_sha256,"9"*64,DIG)
                    return good
                def bind_root(operation,raw,*,resume_staged):
                    self.assertEqual((operation,raw,resume_staged),(RETRY,b"frame",True))
                    calls.append("bind")
                    self.assertEqual(roots._journal(RETRY,journal_root=self.store.root,
                        owner_uid=0),(fresh,DIG))
                    record=self.store.bind_prepared_manifest(RETRY,effective=src.effective,
                        native=src.native,mode="list" if fault=="wrong-mode" else "auto",
                        enabled=True,schema3=fault!="wrong-mode",shared_work_parent=seal.WORK)
                    self.assertEqual(record,pinned)
                    return src, (roots.PreparedRootReceipt(RETRY,"9"*64,good.original_seal_sha256,DIG)
                        if fault=="receipt" else good)
                def bound_source(operation,raw,digest,*,bound_record):
                    self.assertEqual((operation,raw,digest,bound_record),(RETRY,b"frame",DIG,pinned))
                    calls.append("bound-read")
                    return src
                for mod,name,fn in (
                    (op,"native_read_auto_remove_recovery_prepared",reader),
                    (ek,"native_auto_remove_restore_tree_original_fd9",joined),
                    (origin,"_capture_file",capture),
                    (wan,"_native_preflight",lambda *a:{**config,"enabled":"0"} if fault=="config" else config),
                    (source,"_resume_saved_start_frame",lambda xml:b"frame"),
                    (source,"native_bind_original_prepared_fd9",bind_root),
                    (source,"native_original_bound_effective_fd9",bound_source),
                    (bound,"_attest_bound_candidate",lambda **kw:good),
                    (roots,"attest_staged_schema3_candidate",verify),
                    (roots,"_verify_original_pinned_root",lambda **kw:None)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                if fault=="wrong-trial":
                    with self.assertRaises((ValueError,RuntimeError)):
                        op._native_auto_remove_verification_scope(OLD)
                elif fault in ("ok","staged","bound"):
                    if fault=="staged":
                        # Native wrapper always selects resume_staged; the
                        # actual existing sibling writer is tested separately.
                        (work/"manifest.json").write_text("{}")
                        stack.callback((work/"manifest.json").unlink)
                    self.assertEqual(source.native_bind_auto_remove_recovery_prepared_fd9(RETRY),pinned)
                    if fault=="bound":
                        self.assertEqual(calls,["bound-read"])
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),before)
                    else:
                        self.assertEqual(calls,["bind","attest","attest"])
                    self.assertIsNone(op.committed_owner(pinned))
                    self.assertFalse(op.native_lifecycle_gate("common-apply",
                        root=self.store.root)["safe_to_mutate"])
                    with self.assertRaises((ValueError,RuntimeError)):
                        self.store.advance("activating",detail(RETRY))
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        source.native_bind_auto_remove_recovery_prepared_fd9(RETRY)
                    if fault in ("history-after","receipt","post-bind"):
                        self.assertEqual(self.store.read(),pinned)
                    else:
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),before)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
        for bad in ({**pinned,"manifest":{**manifest,"schema":1}},
                    {**pinned,"manifest":{**manifest,"seal_sha256":"9"*64}},
                    {**pinned,"phase":"prepared"}):
            with self.assertRaises((ValueError,RuntimeError)):
                op._validate_record(bad)

    def test_auto_remove_recovery_handoff(self):
        import hashlib
        import json
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        initial={**self.initial,"phase":"committed"}
        owner={key:initial["previous"][key] for key in ("id","page","candidate")}
        binding={"owner":{key:initial["detail"][key] for key in ("id","page","candidate")},
                 "seal_sha256":initial["manifest"]["seal_sha256"]}
        journal={"schema":1,"mode":"remove","phase":"restarting","native_owner":owner,
            "previous":{"lua/extra.lua":"1"*64},"incoming":{},"source_commit":"2"*40,
            "trial_binding":binding,"rollback_intent":True}
        original={"owner":owner,"journal":journal,"upstream":{"lua/upstream.lua":"3"*64},
                  "locations":{"lua/extra.lua":"quarantine"}}
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":op._auto_remove_resource_scope_sha256(initial,original),
                "previous_tree_sha256":TREE,"trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        history={**initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        record={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_EPOCH_FINALIZING,"detail":detail(RETRY),
               "previous":history["previous"],"previous_manifest":history["previous_manifest"],
               "manifest":pin(RETRY,"8"*64),
               "auto_remove_recovery":{"schema":1,"restored_record":history,
                   "restored_wal_sha256":op._auto_remove_checkpoint_digest(history),
                   "candidate_seal_sha256":"5"*64,
                   "activation":{"wan":"lo0","kernel":"native-managed-kernel-empty","launch_claimed":True},
                   "staged":{"running_sha256":"9"*64,"pretraffic_sha256":SEED,"release_sha256":NEW_TREE}}}
        handoff=op._auto_remove_recovery_handoff_pin(record)
        terminal={k:v for k,v in record.items() if k!="auto_remove_recovery"}
        terminal["phase"]="committed"
        self.assertEqual(handoff["committed_wal_sha256"],op._auto_remove_checkpoint_digest(terminal))
        state=self.t/"resources"; work=state/"transaction"; work.mkdir(parents=True)
        path=work/"journal.json"
        writer=resources._json_write
        original_pin=resources._pin_auto_remove_recovery_handoff
        for fault in ("ok","retry","foreign-pin","resource-drift","proof-refused",
                      "postwrite-proof","wrong-phase","wrong-fd","ordinary-recover",
                      "terminal-ok","terminal-unpinned","terminal-foreign","terminal-drift",
                      "terminal-preproof","terminal-postproof","terminal-postresource","terminal-repeat",
                      "complete-ok","complete-unpinned","complete-foreign","complete-drift",
                      "complete-proof","complete-uncertain","complete-pending","complete-fd",
                      "complete-lost-memory","recover-pending","recover-committed",
                      "recover-foreign","recover-snapshot","recover-resource","recover-wal",
                      "resume-pending","resume-committed","resume-preproof",
                      "resume-postproof","resume-completion","resume-drift","resume-unpinned",
                      "resume-committed-proof","cold-scope-ok","cold-scope-pending",
                      "cold-scope-resource","cold-scope-proof",
                      "retire-ok","retire-resume","retire-pending","retire-resource",
                      "retire-config","retire-epoch","retire-kernel","retire-worker",
                      "retire-receipt","retire-ready","retire-tree","retire-verify","retire-verify-ready",
                      "retire-verify-tree","successor-build","successor-sealed","successor-reused",
                      "successor-pending","successor-resource","successor-xml","successor-plan",
                      "successor-residue","successor-projection","successor-retirement-race",
                      "successor-pin","successor-pin-retry","successor-pin-foreign",
                      "successor-pin-race","successor-pin-refusal",
                      "transfer-ok","transfer-retry","transfer-unpinned","transfer-foreign",
                      "transfer-drift","transfer-postwrite"):
            with self.subTest(fault=fault),contextlib.ExitStack() as stack:
                actual={**record,"phase":op.AUTO_REMOVE_RECOVERY_ACTIVATED} if fault=="wrong-phase" else record
                complete_case=fault.startswith("complete-")
                recover_case=fault.startswith("recover-")
                resume_case=fault.startswith("resume-")
                cold_case=fault.startswith("cold-scope-")
                retire_case=fault.startswith("retire-")
                successor_case=fault.startswith(("successor-","transfer-"))
                transfer_case=fault.startswith("transfer-")
                if (complete_case and fault!="complete-pending") or (
                        recover_case and fault!="recover-pending") or fault in (
                        "resume-committed","resume-completion","resume-committed-proof") or (
                        cold_case and fault!="cold-scope-pending") or (
                        retire_case and fault!="retire-pending") or (
                        successor_case and fault!="successor-pending"):
                    actual=terminal
                if fault=="recover-wal":
                    # A structurally valid but foreign committed generation.
                    # Refusal must come from the handoff reader, not the
                    # original WAL writer's immutable binding validator.
                    actual={**terminal,"detail":detail(NEW),"manifest":pin(NEW,NEW_ROOT)}
                self.store._persist_record(actual)
                raw=(self.store.root/"operation.json").read_bytes()
                start=copy.deepcopy(journal)
                terminal_case=fault.startswith("terminal-")
                if fault in ("retry","ordinary-recover","terminal-ok","terminal-drift",
                             "terminal-preproof","terminal-postproof","terminal-postresource","terminal-repeat",
                             "complete-ok","complete-drift","complete-proof","complete-uncertain",
                             "complete-pending","complete-fd","complete-lost-memory",
                             "recover-pending","recover-committed","recover-resource","recover-wal",
                             "resume-pending","resume-committed","resume-preproof","resume-postproof",
                             "resume-completion","resume-drift","resume-committed-proof",
                             "cold-scope-ok","cold-scope-pending","cold-scope-resource","cold-scope-proof") or retire_case or successor_case:
                    start["auto_remove_handoff"]=handoff
                elif fault in ("foreign-pin","terminal-foreign","complete-foreign","recover-foreign"):
                    start["auto_remove_handoff"]={**handoff,"pending_wal_sha256":"0"*64}
                elif fault=="recover-snapshot":
                    start["auto_remove_handoff"]={**handoff,"pending_record":{**record,"phase":"committed"}}
                writer(path,start)
                before=path.read_bytes()
                def returned(*a):
                    current=resources._load_journal(work)
                    witness={**original,"journal":current,"locations":{"lua/extra.lua":"live"}}
                    if fault in ("resource-drift","terminal-drift","complete-drift","recover-resource","resume-drift","cold-scope-resource","retire-resource","successor-resource") or (
                            fault=="terminal-postresource" and self.store.read()==terminal):
                        witness["upstream"]={**witness["upstream"],"lua/foreign.lua":"4"*64}
                    return witness
                def attest(*a,**kw):
                    self.assertEqual(self.store.read(),actual)
                    if fault in ("proof-refused","terminal-preproof","resume-preproof") or (fault=="postwrite-proof" and
                            "auto_remove_handoff" in resources._load_journal(work)):
                        raise ValueError("final proof refused")
                    return {"generation":RETRY,"pretraffic_sha256":SEED}
                def terminal_attest(current,*,pending,config_fd,config_digest,queue_fd):
                    self.assertEqual((current,pending,config_fd,config_digest,queue_fd),
                                     (terminal,record,4,DIG,3))
                    self.assertEqual(self.store.read(),terminal)
                    if fault in ("terminal-postproof","complete-proof","resume-postproof","resume-committed-proof"):
                        raise ValueError("committed physical proof refused")
                    return {"generation":RETRY,"pretraffic_sha256":SEED}
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                for mod,name,fn in (
                    (resources,"attest_auto_remove_returned_resources",returned),
                    (resources,"_pin_auto_remove_recovery_handoff",lambda root,state_path,**kw:
                        original_pin(self.t,state,**kw)),
                    (op,"_native_remove_seal_digest",lambda *a:binding["seal_sha256"]),
                    (post,"native_attest_auto_remove_recovery_running_locked",attest),
                    (post,"_attest_auto_remove_recovery_committed_locked",terminal_attest)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                writes=stack.enter_context(patch.object(resources,"_json_write",wraps=writer))
                def execute():
                    return op.native_pin_auto_remove_recovery_handoff_locked(actual,
                        config_fd=5 if fault=="wrong-fd" else 4,config_digest=DIG,queue_fd=3)
                if successor_case:
                    import shared_apply_render as render
                    fresh="d"*32
                    detached=seal.WORK/fresh
                    detached.mkdir(parents=True,exist_ok=True)
                    plan={"result":"prepared","page":"strategies","dependencies":DIG,
                          "changed_fields":[],"candidate":{"general":{"enabled":"1"},
                          "hostlist":{"mode":"auto"}}}
                    if fault=="successor-plan":
                        plan["candidate"]["hostlist"]["mode"]="list"
                    (detached/"plan.json").write_text(json.dumps(plan))
                    (detached/"candidate.xml").write_bytes(
                        b"<foreign/>" if fault=="successor-xml" else b"<config/>")
                    residue=q.EPOCH_ROOT/fresh
                    if fault=="successor-residue":
                        residue.mkdir()
                        stack.callback(residue.rmdir)
                    events=[]
                    def retirement(*,config_digest,verify_only):
                        self.assertEqual((config_digest,verify_only),(DIG,True))
                        events.append("retired")
                        return {"result":"retired","generation":RETRY,"tree_sha256":
                            TREE if fault=="successor-retirement-race" and len(events)>1 else NEW_TREE}
                    managed=(("managed/hostlist-youtube.txt","3"*64),("managed/hostlist-user.txt","4"*64))
                    def project(old,new,base,candidate,tree):
                        self.assertEqual((old,new,base,candidate,tree),
                            (seal.WORK/RETRY,detached,DIG,DIG,NEW_TREE))
                        events.append("project")
                        return managed[:1] if fault=="successor-projection" else managed
                    config={"result":"prepared","snapshot":DIG,"enabled":"1",
                            "changes":0,"base":DIG,"candidate":DIG,"fields":[]}
                    # Portable runner owns fixture files as its real UID.
                    # Preserve the original reader's inode/mode/size checks.
                    capture=origin._capture_file
                    real_uid=self.config.stat().st_uid
                    def capture_fixture(path,limit,owner_uid=None):
                        return capture(path,limit,real_uid if owner_uid==0 else owner_uid)
                    for mod,name,fn in (
                        (origin,"_capture_file",capture_fixture),
                        (op,"_native_retire_auto_remove_recovery_cold_fd9",retirement),
                        (render,"regular",lambda path,*a,**kw:path.stat()),
                        (origin,"verify_learning_retired_successor",project),
                        (seal,"verify_seal",lambda *a,**kw:{"id":fresh}),
                        (wan,"_native_preflight",lambda *a:config)):
                        stack.enter_context(patch.object(mod,name,side_effect=fn))
                    sealed=fault in ("successor-sealed","successor-projection")
                    pin_case=fault.startswith("successor-pin") or transfer_case
                    if pin_case:
                        sealed_bytes=json.dumps({"id":fresh}).encode()
                        (detached/seal.SEAL).write_bytes(sealed_bytes)
                        selected={"owner":{"id":fresh,"page":"strategies","candidate":DIG},
                            "seal_sha256":hashlib.sha256(sealed_bytes).hexdigest(),
                            "prior_wal_sha256":handoff["committed_wal_sha256"],
                            "retired_tree_sha256":NEW_TREE,"managed":[list(row) for row in managed]}
                        if fault in ("successor-pin-retry","successor-pin-foreign"):
                            start["auto_remove_cold_successor"]=selected if fault=="successor-pin-retry" else {
                                **selected,"seal_sha256":"0"*64}
                            writer(path,start)
                            before=path.read_bytes()
                        if transfer_case:
                            if fault!="transfer-unpinned":
                                start["auto_remove_cold_successor"]=selected
                                writer(path,start)
                                before=path.read_bytes()
                            projected=op._auto_remove_cold_prepared_projection(terminal,selected)
                            if fault=="transfer-retry":
                                self.store._persist_record(projected)
                            original_select=resources._pin_auto_remove_cold_successor
                            def pin_again(*,pin,attest):
                                return original_select(self.t,state,pin=pin,attest=attest)
                            stack.enter_context(patch.object(resources,"_pin_auto_remove_cold_successor",
                                side_effect=lambda root,state_path,**kw:pin_again(**kw)))
                            original_read=op._native_read_auto_remove_cold_prepared_fd9
                            def read_prepared(*a,**kw):
                                if fault=="transfer-postwrite":
                                    raise ValueError("fixture lost readback")
                                return original_read(*a,**kw)
                            stack.enter_context(patch.object(op,"_native_read_auto_remove_cold_prepared_fd9",
                                side_effect=read_prepared))
                            if fault=="transfer-drift":
                                stack.enter_context(patch.object(origin,"verify_learning_retired_successor",
                                    return_value=managed[:1]))
                            # No nested resource writes during exact pin retry.
                            with patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                                def transfer():
                                    return op._native_record_auto_remove_cold_prepared_fd9(
                                        "e"*32 if fault=="transfer-foreign" else fresh,config_digest=DIG)
                                if fault in ("transfer-ok","transfer-retry"):
                                    self.assertEqual(transfer(),projected)
                                else:
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        transfer()
                                self.assertEqual(persist.call_count,1 if fault in (
                                    "transfer-ok","transfer-postwrite") else 0)
                            # Fixture setup used the captured writer directly; the transfer must not write resources.
                            self.assertEqual(writes.call_count,0)
                            self.assertEqual(path.read_bytes(),before)
                            committed=fault not in ("transfer-ok","transfer-retry","transfer-postwrite")
                            self.assertEqual(self.store.read(),terminal if committed else projected)
                            if not committed:
                                self.assertIsNone(op.committed_owner(self.store.read()))
                                self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                            self.assertEqual(self.config.read_bytes(),b"<config/>")
                            self.assertEqual(self.calls,[])
                            if fault=="transfer-ok":
                                import neutral_root_bound_preflight as bound
                                cold_binding={**pin(fresh,NEW_ROOT),"seal_sha256":selected["seal_sha256"]}
                                pinned={**projected,"manifest":cold_binding}
                                good=roots.PreparedRootReceipt(fresh,NEW_ROOT,selected["seal_sha256"],DIG)
                                src=types.SimpleNamespace(effective=object(),native=object(),
                                    original_seal_sha256=selected["seal_sha256"])
                                def bind_root(operation,raw,*,resume_staged):
                                    self.assertEqual((operation,raw,resume_staged),(fresh,b"frame",True))
                                    self.assertEqual(roots._journal(fresh,journal_root=self.store.root,
                                        owner_uid=0),(projected,DIG))
                                    self.assertEqual(self.store.bind_prepared_manifest(fresh,
                                        effective=src.effective,native=src.native,mode="auto",enabled=True,
                                        schema3=True,shared_work_parent=seal.WORK),pinned)
                                    return src,good
                                def bound_source(operation,raw,digest,*,bound_record):
                                    self.assertEqual((operation,raw,digest,bound_record),(fresh,b"frame",DIG,pinned))
                                    return src
                                for mod,name,fn in (
                                    (source,"_resume_saved_start_frame",lambda xml:b"frame"),
                                    (source,"native_bind_original_prepared_fd9",bind_root),
                                    (source,"native_original_bound_effective_fd9",bound_source),
                                    (bound,"_attest_bound_candidate",lambda **kw:good),
                                    (roots,"attest_staged_schema3_candidate",lambda **kw:good),
                                    (roots,"_verify_original_pinned_root",lambda **kw:None)):
                                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                                for bad in ({**pinned,"manifest":{**cold_binding,"schema":1}},
                                            {**pinned,"manifest":{**cold_binding,"seal_sha256":"9"*64}},
                                            {**pinned,"phase":"prepared"}):
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        op._validate_record(bad)
                                with patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        self.store.bind_prepared_manifest(fresh,effective=src.effective,
                                            native=src.native,mode="list",enabled=True,
                                            schema3=False,shared_work_parent=seal.WORK)
                                    self.assertEqual(persist.call_count,0)
                                    self.assertEqual(source.native_bind_auto_remove_cold_prepared_fd9(fresh),pinned)
                                    self.assertEqual(persist.call_count,1)
                                    raw_bound=(self.store.root/"operation.json").read_bytes()
                                    self.assertEqual(source.native_bind_auto_remove_cold_prepared_fd9(fresh),pinned)
                                    self.assertEqual(persist.call_count,1)
                                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw_bound)
                                    self.assertEqual(op.native_read_auto_remove_cold_prepared(fresh),pinned)
                                    self.assertIsNone(op.committed_owner(pinned))
                                    self.assertFalse(op.native_lifecycle_gate(root=self.store.root)["safe_to_mutate"])
                                    with self.assertRaises((ValueError,RuntimeError)):
                                        self.store.advance("activating",detail(fresh))
                                    with patch.object(wan,"_native_preflight",return_value={**config,"enabled":"0"}):
                                        with self.assertRaises((ValueError,RuntimeError)):
                                            source.native_bind_auto_remove_cold_prepared_fd9(fresh)
                                    self.assertEqual(persist.call_count,1)
                                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw_bound)
                                self.assertEqual(writes.call_count,0)
                                self.assertEqual(path.read_bytes(),before)
                                self.assertEqual(self.config.read_bytes(),b"<config/>")
                                self.assertEqual(self.calls,[])
                            (detached/seal.SEAL).unlink()
                            continue
                        original_select=resources._pin_auto_remove_cold_successor
                        def select(root,state_path,*,pin,attest):
                            self.assertEqual(pin,selected)
                            if fault=="successor-pin-refusal":
                                raise ValueError("fixture refused")
                            result=original_select(self.t,state,pin=pin,attest=attest)
                            if fault=="successor-pin-race":
                                raise ValueError("lost pin readback")
                            return result
                        stack.enter_context(patch.object(resources,"_pin_auto_remove_cold_successor",
                            side_effect=select))
                        with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                            def pin_successor():
                                return op._native_pin_auto_remove_cold_successor_fd9(fresh,config_digest=DIG)
                            if fault in ("successor-pin","successor-pin-retry"):
                                self.assertEqual(pin_successor(),selected)
                            else:
                                with self.assertRaises((ValueError,RuntimeError)):
                                    pin_successor()
                        self.assertEqual(writes.call_count,1 if fault in ("successor-pin","successor-pin-race") else 0)
                        if fault in ("successor-pin","successor-pin-race","successor-pin-retry"):
                            self.assertEqual(resources._load_journal(work)["auto_remove_cold_successor"],selected)
                        else:
                            self.assertEqual(path.read_bytes(),before)
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                        self.assertEqual(self.config.read_bytes(),b"<config/>")
                        self.assertEqual(self.calls,[])
                        (detached/seal.SEAL).unlink()
                        continue
                    with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                        def qualify():
                            return op._native_qualify_auto_remove_cold_successor_fd9(
                                RETRY if fault=="successor-reused" else fresh,
                                config_digest=DIG,sealed=sealed)
                        if fault in ("successor-build","successor-sealed"):
                            self.assertEqual(qualify(),{"generation":fresh,"previous":RETRY,
                                "tree_sha256":NEW_TREE,"sealed":sealed,
                                "managed":managed if sealed else None})
                            self.assertEqual(events.count("retired"),2)
                            self.assertEqual(events.count("project"),3 if sealed else 0)
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                qualify()
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if retire_case:
                    import auto_detect_owner as auto_owner
                    import auto_detect_minute as minute
                    import auto_detect_epoch_receipts as epoch_mod
                    from types import SimpleNamespace
                    proof=SimpleNamespace(generation=RETRY,operation_id=RETRY,
                        owner_candidate_sha256=DIG)
                    config={"result":"prepared","snapshot":DIG,"enabled":"1",
                            "changes":0,"base":DIG,"candidate":DIG,"fields":[]}
                    if fault=="retire-config":
                        config["enabled"]="0"
                    receipt={"generation":RETRY,"pretraffic_sha256":
                             "0"*64 if fault=="retire-epoch" else SEED}
                    receipts=SimpleNamespace(verify_learning_stopped_epoch=lambda *a,**kw:receipt)
                    events=[]
                    def once():
                        self.assertEqual(self.store.read(),terminal)
                        events.append("worker")
                        if fault=="retire-worker":
                            return 69
                        print("auto-detect-retire="+(
                            "foreign" if fault=="retire-receipt" else
                            "processed" if fault=="retire-ok" and events.count("worker")==1 else "idle"))
                        return 0
                    def ready():
                        events.append("ready")
                        print("auto-detect-retire="+("foreign" if fault in ("retire-ready","retire-verify-ready") else "ready"))
                        return 0
                    for mod,name,fn in (
                        (auto_owner,"attest_learning_stopped_generation",lambda:proof),
                        (wan,"_native_preflight",lambda *a:config),
                        (wan,"_native_wan",lambda:"lo0"),
                        (q,"_empty_kernel",lambda *a:"foreign" if fault=="retire-kernel" else "native-managed-kernel-empty"),
                        (epoch_mod,"EpochReceipts",lambda **kw:receipts),
                        (minute,"native_retire_once",once),
                        (minute,"native_retired_ready",ready),
                        (op,"_native_bound_terminal_acked_tree",
                         lambda *a:None if fault in ("retire-tree","retire-verify-tree") else NEW_TREE)):
                        stack.enter_context(patch.object(mod,name,side_effect=fn))
                    with patch.object(locks,"assert_inherited_config_fd",
                            side_effect=AssertionError("FD4 re-acquisition")), \
                            patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                        def retire():
                            return op._native_retire_auto_remove_recovery_cold_fd9(
                                config_digest=DIG,verify_only=fault.startswith("retire-verify"))
                        if fault in ("retire-ok","retire-resume","retire-verify"):
                            self.assertEqual(retire(),{"result":"retired","generation":RETRY,"tree_sha256":NEW_TREE})
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                retire()
                    self.assertEqual(events,["worker","worker","ready"] if fault=="retire-ok" else
                        ["worker","ready"] if fault in ("retire-resume","retire-ready","retire-tree") else
                        ["ready"] if fault in ("retire-verify","retire-verify-ready") else
                        ["worker"] if fault in ("retire-worker","retire-receipt") else [])
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if cold_case:
                    def stopped(current,*,pending,config_fd,config_digest,queue_fd):
                        self.assertEqual((current,pending,config_fd,config_digest,queue_fd),
                                         (terminal,record,4,DIG,3))
                        self.assertEqual(self.store.read(),terminal)
                        if fault=="cold-scope-proof":
                            raise ValueError("foreign process")
                        return {"generation":RETRY,"pretraffic_sha256":SEED}
                    with patch.object(post,"_attest_auto_remove_recovery_stopped_locked",
                            side_effect=stopped) as cold, \
                            patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                        def classify():
                            return op._native_attest_auto_remove_recovery_cold_locked(
                                config_fd=4,config_digest=DIG,queue_fd=3)
                        if fault=="cold-scope-ok":
                            self.assertEqual(classify(),(terminal,record,
                                {"generation":RETRY,"pretraffic_sha256":SEED}))
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                classify()
                        self.assertEqual(cold.call_count,1 if fault in (
                            "cold-scope-ok","cold-scope-proof") else 0)
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if resume_case:
                    def finish_resources(root,state_path,*,witness,attest):
                        self.assertEqual(self.store.read(),terminal)
                        self.assertEqual(witness,returned())
                        self.assertTrue(attest())
                        if fault=="resume-completion":
                            raise ValueError("fixture resource completion refused")
                        return "RESTORED"
                    with patch.object(resources,"_finish_auto_remove_recovery_handoff",
                            side_effect=finish_resources) as finish_resource, \
                            patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                        def resume():
                            return op._native_resume_auto_remove_recovery_handoff_locked(
                                config_fd=4,config_digest=DIG,queue_fd=3)
                        if fault in ("resume-pending","resume-committed"):
                            self.assertEqual(resume(),"RESTORED")
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                resume()
                        published=fault in ("resume-pending","resume-postproof")
                        self.assertEqual(persist.call_count,1 if published else 0)
                        self.assertEqual(finish_resource.call_count,1 if fault in (
                            "resume-pending","resume-committed","resume-completion") else 0)
                    self.assertEqual(self.store.read(),terminal if published else actual)
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if recover_case:
                    def recover_handoff():
                        return op._native_read_auto_remove_recovery_handoff_locked(
                            config_fd=4,config_digest=DIG,queue_fd=3)
                    with patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                        if fault in ("recover-pending","recover-committed"):
                            self.assertEqual(recover_handoff(),(actual,record,returned()))
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                recover_handoff()
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if complete_case:
                    def finish_resources(root,state_path,*,witness,attest):
                        self.assertEqual(witness,returned())
                        self.assertTrue(attest())
                        if fault=="complete-uncertain":
                            raise ValueError("fixture detachment uncertain")
                        return "RESTORED"
                    with patch.object(resources,"_finish_auto_remove_recovery_handoff",
                            side_effect=finish_resources) as finish_resource, \
                            patch.object(self.store,"_persist_record",side_effect=AssertionError("WAL write")):
                        def complete():
                            return op._native_finish_auto_remove_recovery_resources_locked(terminal,
                                pending=None if fault=="complete-lost-memory" else record,
                                config_fd=5 if fault=="complete-fd" else 4,
                                config_digest=DIG,queue_fd=3)
                        if fault in ("complete-ok","complete-lost-memory"):
                            self.assertEqual(complete(),"RESTORED")
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                complete()
                        self.assertEqual(finish_resource.call_count,
                            1 if fault in ("complete-ok","complete-uncertain","complete-lost-memory") else 0)
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if terminal_case:
                    with patch.object(self.store,"_persist_record",wraps=self.store._persist_record) as persist:
                        def finish():
                            return op._native_finish_auto_remove_recovery_committed_locked(record,
                                config_fd=4,config_digest=DIG,queue_fd=3)
                        if fault in ("terminal-ok","terminal-repeat"):
                            self.assertEqual(finish(),terminal)
                            if fault=="terminal-repeat":
                                with self.assertRaises((ValueError,RuntimeError)):
                                    finish()
                        else:
                            with self.assertRaises((ValueError,RuntimeError)):
                                finish()
                        published=fault in ("terminal-ok","terminal-repeat","terminal-postproof","terminal-postresource")
                        self.assertEqual(persist.call_count,1 if published else 0)
                    self.assertEqual(writes.call_count,0)
                    self.assertEqual(path.read_bytes(),before)
                    self.assertEqual(self.store.read(),terminal if published else record)
                    self.assertEqual(op.committed_owner(self.store.read()),detail(RETRY) if published else None)
                    self.assertEqual(self.config.read_bytes(),b"<config/>")
                    self.assertEqual(self.calls,[])
                    continue
                if fault=="ordinary-recover":
                    from unittest.mock import MagicMock
                    # Model an actual legacy caller without the new route;
                    # an unrestricted MagicMock invents a callable for every attribute.
                    lifecycle=MagicMock(spec=["stop","start","assert_started","assert_stopped",
                        "recover_prepared_native_common_apply","restore_previous_native_common_apply"])
                    with self.assertRaisesRegex(resources.TransactionError,"AUTO_REMOVE_RECOVERY_HANDOFF_PENDING"):
                        resources.recover(self.t,state,lifecycle)
                    self.assertEqual(lifecycle.mock_calls,[])
                elif fault in ("ok","retry"):
                    self.assertEqual(execute(),handoff)
                    self.assertEqual(resources._load_journal(work),{**journal,"auto_remove_handoff":handoff})
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        execute()
                self.assertEqual(writes.call_count,1 if fault in ("ok","postwrite-proof") else 0)
                if fault in ("ok","postwrite-proof"):
                    self.assertEqual(resources._load_journal(work),{**journal,"auto_remove_handoff":handoff})
                else:
                    self.assertEqual(path.read_bytes(),before)
                self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertIsNone(op.committed_owner(self.store.read()))
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_auto_remove_fresh_recovery_wal_transfer(self):
        import hashlib
        import json
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        empty=hashlib.sha256(b"").hexdigest()
        initial={**self.initial,"phase":"committed"}
        owner={key:initial["previous"][key] for key in ("id","page","candidate")}
        binding={"owner":{key:initial["detail"][key] for key in ("id","page","candidate")},
                 "seal_sha256":initial["manifest"]["seal_sha256"]}
        journal={"schema":1,"mode":"remove","phase":"restarting","native_owner":owner,
            "previous":{"lua/extra.lua":"1"*64},"incoming":{},"source_commit":"2"*40,
            "trial_binding":binding,"rollback_intent":True}
        original={"owner":owner,"journal":journal,"upstream":{"lua/upstream.lua":"3"*64},
                  "locations":{"lua/extra.lua":"quarantine"}}
        returned={**original,"locations":{"lua/extra.lua":"live"}}
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":op._auto_remove_resource_scope_sha256(initial,original),
                "previous_tree_sha256":TREE,"trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        finished={**initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        work=seal.WORK/RETRY
        work.mkdir(parents=True)
        fresh_seal={"id":RETRY}
        raw_seal=(json.dumps(fresh_seal,sort_keys=True,separators=(",",":"))+"\n").encode()
        (work/seal.SEAL).write_bytes(raw_seal)
        expected={"schema":1,"phase":op.AUTO_REMOVE_RECOVERY_PREPARED,"detail":detail(RETRY),
            "previous":finished["previous"],"previous_manifest":finished["previous_manifest"],
            "auto_remove_recovery":{"schema":1,"restored_record":finished,
                "restored_wal_sha256":op._auto_remove_checkpoint_digest(finished),
                "candidate_seal_sha256":hashlib.sha256(raw_seal).hexdigest()}}
        for fault in ("ok","old-id","same-id","pending","candidate-refused","partial",
                      "resource-drift","seal-drift","pin-refused","postwrite-resource",
                      "postwrite-layout","postwrite-epoch"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                before={**finished,"phase":op.AUTO_REMOVE_RESTORING} if fault=="pending" else finished
                self.store._persist_record(before)
                raw=(self.store.root/"operation.json").read_bytes()
                calls=[]
                def candidate(operation,fresh,*,sealed):
                    self.assertEqual((operation,fresh,sealed),(NEW,RETRY,True))
                    self.assertEqual(self.store.read(),before)
                    calls.append("candidate")
                    if fault=="candidate-refused":
                        raise ValueError("fixture refused")
                def resource(*args):
                    witness=copy.deepcopy(returned)
                    if fault=="partial":
                        witness["locations"]["lua/extra.lua"]="quarantine"
                    if fault=="resource-drift" or (fault=="postwrite-resource" and self.store.read()==expected):
                        witness["upstream"]["lua/foreign.lua"]="9"*64
                    return witness
                def pins(*,record,parent,owner_uid):
                    self.assertEqual((record,parent,owner_uid),(expected,seal.WORK,0))
                    if fault=="pin-refused":
                        raise ValueError("fixture pin refused")
                def capture(path,limit,uid):
                    return b'{"id":"foreign"}' if fault=="seal-drift" else raw_seal
                def present(path):
                    return fault=="postwrite-epoch" and self.store.read()==expected and path==q.EPOCH_ROOT/RETRY
                for mod,name,fn in (
                    (op,"native_read_auto_remove_restore_checkpoint",lambda *a,**kw:self.store.read()),
                    (op,"native_bound_auto_remove_recovery_candidate_gate",candidate),
                    (op,"_native_remove_seal_digest",lambda *a:binding["seal_sha256"]),
                    (resources,"attest_auto_remove_returned_resources",resource),
                    (roots,"verify_original_operation_pins",pins),
                    (origin,"_capture_file",capture),
                    (seal,"verify_seal",lambda *a,**kw:fresh_seal),
                    (seal,"_attest_retired_remove_restore_layout",
                        lambda *a,**kw:"parked" if fault=="postwrite-layout" else "installed"),
                    (q,"_present",present)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                stack.enter_context(patch.dict(os.environ,{"EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"1"}))
                fresh=OLD if fault=="old-id" else NEW if fault=="same-id" else RETRY
                if fault=="ok":
                    self.assertEqual(op.native_bound_auto_remove_recovery_record_prepared(NEW,fresh),expected)
                    self.assertEqual(op.native_read_auto_remove_recovery_prepared(RETRY),expected)
                    self.assertEqual(calls,["candidate","candidate"])
                    durable=(self.store.root/"operation.json").read_bytes()
                    self.assertLess(len(durable),op.MAX_RECORD)
                    self.assertIsNone(op.committed_owner(expected))
                    self.assertIsNone(op.committed_manifest(expected))
                    for action in (None,"common-apply","strategy-lab-native","common-recover-activating"):
                        self.assertFalse(op.native_lifecycle_gate(action,root=self.store.root)["safe_to_mutate"])
                    for call in (lambda: self.store.advance("activating",detail(RETRY)),
                                 lambda: self.store.recover_prepared(RETRY,lambda *a:True),
                                 lambda: op.native_bound_auto_remove_recovery_record_prepared(NEW,RETRY),
                                 lambda: op.native_read_auto_remove_recovery_prepared(OLD)):
                        with self.assertRaises((ValueError,RuntimeError)):
                            call()
                    for change in ("phase","history","digest","seal","prior","fresh","recursive"):
                        altered=copy.deepcopy(expected)
                        m=altered["auto_remove_recovery"]
                        if change=="phase": altered["phase"]="prepared"
                        if change=="history": m["restored_record"]["phase"]=op.AUTO_REMOVE_RESTORING
                        if change=="digest": m["restored_wal_sha256"]="0"*64
                        if change=="seal": m["candidate_seal_sha256"]="invalid"
                        if change=="prior": altered["previous"]["candidate"]="9"*64
                        if change=="fresh": altered["detail"]["id"]=NEW
                        if change=="recursive": m["restored_record"]=copy.deepcopy(expected)
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._validate_record(altered)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),durable)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_bound_auto_remove_recovery_record_prepared(NEW,fresh)
                    if fault.startswith("postwrite-"):
                        self.assertEqual(self.store.read(),expected)
                        with self.assertRaises((ValueError,RuntimeError)):
                            op.native_read_auto_remove_recovery_prepared(RETRY)
                    else:
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")

        # Exercise the new immutable pin dispatcher itself, with only the
        # actual appliance root/seal readers doubled. The nested historical
        # trial must not disappear when the fresh record becomes current.
        managed=tuple((name,after) for name,_,after in marker["managed_postimages"])
        for fault in ("pins-ok","trial-pin","fresh-seal","managed-projection"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(roots,"verify_original_operation_pins",
                    new=_ORIGINAL_VERIFY_OPERATION_PINS))
                seen=[]
                def pinned(*,detail,binding,parent,owner_uid):
                    self.assertEqual((parent,owner_uid),(seal.WORK,0))
                    seen.append(detail["id"])
                    if fault=="trial-pin" and detail["id"]==NEW:
                        raise ValueError("fixture original trial pin changed")
                def project(old,new,base,candidate,tree):
                    self.assertEqual((old,new,base,candidate,tree),
                        (seal.WORK/OLD,work,DIG,DIG,marker["restored_tree_sha256"]))
                    return managed[:1] if fault=="managed-projection" else managed
                for mod,name,fn in (
                    (roots,"_verify_original_pinned_root",pinned),
                    (roots,"verify_seal",lambda *a,**kw:fresh_seal),
                    (origin,"_capture_file",lambda *a:b'{"id":"foreign"}' if fault=="fresh-seal" else raw_seal),
                    (origin,"verify_learning_retired_successor",project)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                if fault=="pins-ok":
                    roots.verify_original_operation_pins(record=expected,parent=seal.WORK,owner_uid=0)
                    self.assertEqual(seen,[OLD,NEW,OLD])
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        roots.verify_original_operation_pins(record=expected,parent=seal.WORK,owner_uid=0)

    def test_auto_remove_fresh_recovery_candidate_gate(self):
        import hashlib
        import json
        import shared_apply_render as render
        empty=hashlib.sha256(b"").hexdigest()
        marker={"schema":1,"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                "resource_scope_sha256":"5"*64,"previous_tree_sha256":TREE,
                "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                "managed_postimages":[["managed/hostlist-youtube.txt","1"*64,"2"*64],
                    ["managed/hostlist-user.txt","3"*64,"4"*64]],
                "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                "idle_producer":[[1,2,0,empty],[1,3,0,empty]]}
        finished={**self.initial,"phase":op.AUTO_REMOVE_TREE_RESTORED,"auto_remove_restore":marker}
        managed=tuple((name,after) for name,_,after in marker["managed_postimages"])
        config={"result":"prepared","snapshot":DIG,"enabled":"1","changes":0,
                "base":DIG,"candidate":DIG,"fields":[]}
        work=seal.WORK/RETRY
        work.mkdir(parents=True)
        for fault in ("build","sealed","same-id","old-id","pending","history-refused",
                      "epoch-residue","backup-residue","foreign-source","changed-plan",
                      "changed-xml","config-drift","lost-managed","seal-drift","history-race"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                self.store._persist_record({**finished,"phase":op.AUTO_REMOVE_RESTORING}
                    if fault=="pending" else finished)
                raw=(self.store.root/"operation.json").read_bytes()
                plan={"result":"prepared","page":"strategies","dependencies":DIG,
                      "changed_fields":[],"candidate":{"general":{"enabled":"1"},
                      "hostlist":{"mode":"auto"}}}
                if fault=="changed-plan":
                    plan["changed_fields"]=["general.enabled"]
                (work/"plan.json").write_text(json.dumps(plan))
                (work/"candidate.xml").write_bytes(b"<foreign/>" if fault=="changed-xml" else b"<config/>")
                sealed=fault in ("sealed","lost-managed","seal-drift")
                if fault=="foreign-source":
                    (work/"foreign").touch()
                if fault=="epoch-residue":
                    (q.EPOCH_ROOT/RETRY).mkdir()
                backup=live.COMMON_ACTIVE.with_name("runtime-v2-backups")/f"runtime-v2-{RETRY}"
                if fault=="backup-residue":
                    backup.mkdir(parents=True)
                def clear():
                    if fault=="foreign-source": (work/"foreign").unlink()
                    if fault=="epoch-residue": (q.EPOCH_ROOT/RETRY).rmdir()
                    if fault=="backup-residue": backup.rmdir()
                stack.callback(clear)
                history_calls=[]; seal_calls=[]; projection_calls=[]
                def history(operation,*,verify_only):
                    self.assertEqual((operation,verify_only),(NEW,True))
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                    history_calls.append(operation)
                    if fault=="history-refused" or (fault=="history-race" and len(history_calls)>1):
                        return {"result":"resources-restored","id":NEW}
                    return {"result":"resources-qualified","id":NEW}
                def project(old,new,base,candidate,tree):
                    self.assertEqual((old,new,base,candidate,tree),
                        (seal.WORK/OLD,work,DIG,DIG,marker["restored_tree_sha256"]))
                    projection_calls.append(tree)
                    return managed[:1] if fault=="lost-managed" else managed
                def sealed_read(*a,**kw):
                    seal_calls.append(1)
                    return {"id":RETRY,"signature":len(seal_calls) if fault=="seal-drift" else 1}
                def capture(path,limit,owner_uid=None):
                    data=path.read_bytes()
                    self.assertLessEqual(len(data),limit)
                    return data
                for mod,name,fn in (
                    (op,"native_read_auto_remove_restore_checkpoint",lambda *a,**kw:self.store.read()),
                    (ek,"native_auto_remove_restore_tree_original_fd9",history),
                    (render,"regular",lambda path,*a,**kw:path.stat()),
                    (origin,"_capture_file",capture),
                    (origin,"verify_learning_retired_successor",project),
                    (wan,"_native_preflight",lambda *a:{**config,"enabled":"0"} if fault=="config-drift" else config),
                    (seal,"verify_seal",sealed_read)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                fresh=NEW if fault=="same-id" else OLD if fault=="old-id" else RETRY
                if fault in ("build","sealed"):
                    self.assertIsNone(op.native_bound_auto_remove_recovery_candidate_gate(NEW,fresh,sealed=sealed))
                    self.assertEqual(history_calls,[NEW,NEW])
                    self.assertEqual(len(projection_calls),3 if sealed else 0)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_bound_auto_remove_recovery_candidate_gate(NEW,fresh,sealed=sealed)
                self.assertEqual((self.store.root/"operation.json").read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")

    def test_auto_remove_retired_restore_checkpoint(self):
        import hashlib
        import json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
            "src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        initial = {**copy.deepcopy(self.initial), "phase":"committed"}
        owner = {key:initial["previous"][key] for key in ("id","page","candidate")}
        binding = {"owner":{key:initial["detail"][key] for key in ("id","page","candidate")},
                   "seal_sha256":initial["manifest"]["seal_sha256"]}
        journal = {"schema":1,"mode":"remove","phase":"restarting",
                   "native_owner":owner,"previous":{"lua/extra.lua":"1"*64},
                   "incoming":{},"source_commit":"2"*40,"trial_binding":binding,
                   "rollback_intent":True}
        original = {"owner":owner,"journal":journal,"upstream":{"lua/upstream.lua":"3"*64},
                    "locations":{"lua/extra.lua":"quarantine"}}
        empty = hashlib.sha256(b"").hexdigest()
        images = (("managed/hostlist-youtube.txt","1"*64,"2"*64),
                  ("managed/hostlist-user.txt","3"*64,"4"*64))
        token = op._auto_remove_resource_scope_sha256(initial, original)
        preimage = {"operation_id":NEW,"previous_id":OLD,"candidate_sha256":DIG,
                    "resource_scope_sha256":token,"previous_tree_sha256":TREE,
                    "trial_tree_sha256":NEW_TREE,"restored_tree_sha256":"6"*64,
                    "managed_postimages":images,"previous_ready_sha256":READY,
                    "trial_ready_sha256":SEED,"idle_producer":((1,2,0,empty),(1,3,0,empty))}
        for fault in ("ok","foreign-id","missing-context","missing-intent","committing",
                      "returned-inode","retire-refused","wrong-token","bad-postimage",
                      "bad-idle","foreign-epoch","resource-race","postwrite-race"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                self.store._persist_record(initial)
                path = self.t / "restore-checkpoint-resource.json"
                path.write_text(json.dumps(original))
                wal = (self.store.root/"operation.json").read_bytes()
                raw = path.read_bytes()
                calls = []
                def witness(*args):
                    result = json.loads(path.read_text())
                    if fault == "missing-intent":
                        result["journal"].pop("rollback_intent")
                    if fault == "committing":
                        result["journal"]["phase"]="committing"
                    if fault == "returned-inode":
                        result["locations"]["lua/extra.lua"]="live"
                    if ((fault == "resource-race" and calls) or
                            (fault == "postwrite-race" and
                             self.store.read()["phase"] == op.AUTO_REMOVE_RESTORING)):
                        result["upstream"]["lua/foreign.lua"]="4"*64
                    return result
                def retire(operation):
                    self.assertEqual(operation,NEW)
                    self.assertEqual(self.store.read(),initial)
                    calls.append("preimage")
                    if fault == "retire-refused":
                        raise op.SharedOperationError("fixture retirement refused")
                    result = copy.deepcopy(preimage)
                    if fault == "wrong-token":
                        result["resource_scope_sha256"]="9"*64
                    if fault == "bad-postimage":
                        result["managed_postimages"]=(("managed/foreign.txt","1"*64,"2"*64),images[1])
                    if fault == "bad-idle":
                        result["idle_producer"]=((1,2,0,empty),(1,2,0,empty))
                    if fault == "foreign-epoch":
                        result["previous_id"]="9"*32
                    return result
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"0" if fault=="missing-context" else "1"}))
                stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",
                                                  side_effect=witness))
                stack.enter_context(patch.object(op,"_native_remove_seal_digest",
                                                  return_value=binding["seal_sha256"]))
                stack.enter_context(patch.object(op,"native_auto_remove_retired_restore_preimage",
                                                  side_effect=retire))
                if fault=="ok":
                    result=op.native_begin_auto_remove_retired_restore(NEW)
                    marker={**json.loads(json.dumps(preimage)),"schema":1}
                    self.assertEqual(result,{**initial,"phase":op.AUTO_REMOVE_RESTORING,
                                            "auto_remove_restore":marker})
                    # A second reader of the durable file, no cached state.
                    self.assertEqual(op.native_read_auto_remove_restore_checkpoint(NEW),result)
                    self.assertIsNone(op.committed_owner(result))
                    self.assertIsNone(op.committed_manifest(result))
                    for action in (None,"common-apply","strategy-lab-native",
                                   "common-recover-saved","common-recover-activated"):
                        self.assertFalse(op.native_lifecycle_gate(action,root=self.store.root)
                                         ["safe_to_mutate"])
                    pending=(self.store.root/"operation.json").read_bytes()
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_begin_auto_remove_retired_restore(NEW)
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_read_auto_remove_restore_checkpoint(OLD)
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_attest_auto_remove_rollback(result)
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_auto_remove_stop_scope(NEW)
                    with self.assertRaises((ValueError,RuntimeError)):
                        self.store.advance("prepared",detail(RETRY))
                    with self.assertRaises((ValueError,RuntimeError)):
                        self.store.advance("restored",initial["detail"])
                    for altered in ({**result,"phase":"committed"},
                                    {k:v for k,v in result.items() if k!="auto_remove_restore"},
                                    {**result,"stop_cleanup":{}},
                                    {**result,"auto_remove_restore":{**marker,"schema":True}}):
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._validate_record(altered)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),pending)
                    self.assertEqual(calls,["preimage"])
                    finished={**result,"phase":op.AUTO_REMOVE_TREE_RESTORED}
                    with patch.object(seal,"_attest_retired_remove_restore_layout",return_value="staged"):
                        with self.assertRaises((ValueError,RuntimeError)):
                            op._native_finish_auto_remove_tree_restore_locked(result,
                                config_fd=4,queue_fd=3,attest=lambda:True)
                    self.assertEqual((self.store.root/"operation.json").read_bytes(),pending)
                    with patch.object(seal,"_attest_retired_remove_restore_layout",return_value="installed"):
                        self.assertEqual(op._native_finish_auto_remove_tree_restore_locked(result,
                            config_fd=4,queue_fd=3,attest=lambda:True),finished)
                    self.assertEqual(op.native_read_auto_remove_restore_checkpoint(NEW,
                        allow_tree_restored=True),finished)
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_read_auto_remove_restore_checkpoint(NEW)
                    moved=copy.deepcopy(original)
                    moved["locations"]["lua/extra.lua"]="live"
                    path.write_text(json.dumps(moved))
                    self.assertEqual(op.native_read_auto_remove_restore_checkpoint(NEW,
                        allow_tree_restored=True),finished)
                    with self.assertRaises((ValueError,RuntimeError)):
                        op._native_finish_auto_remove_tree_restore_locked(finished,
                            config_fd=4,queue_fd=3,attest=lambda:True)
                    for action in (None,"common-apply","strategy-lab-native"):
                        self.assertFalse(op.native_lifecycle_gate(action,root=self.store.root)
                                         ["safe_to_mutate"])
                    moved["upstream"]["lua/foreign.lua"]="9"*64
                    path.write_text(json.dumps(moved))
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_read_auto_remove_restore_checkpoint(NEW,allow_tree_restored=True)
                    path.write_bytes(raw)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_begin_auto_remove_retired_restore(OLD if fault=="foreign-id" else NEW)
                    if fault=="postwrite-race":
                        self.assertEqual(self.store.read()["phase"],op.AUTO_REMOVE_RESTORING)
                        with self.assertRaises((ValueError,RuntimeError)):
                            op.native_read_auto_remove_restore_checkpoint(NEW)
                    else:
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),wal)
                    if fault in ("foreign-id","missing-context","missing-intent","committing","returned-inode"):
                        self.assertEqual(calls,[])
                self.assertEqual(path.read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")

    def test_auto_remove_retired_restore_preimage(self):
        import json
        import auto_detect_learning_gc as gc
        initial = {**copy.deepcopy(self.initial), "phase":"committed"}
        self.store._persist_record(initial)
        old, trial = seal.WORK / OLD, seal.WORK / NEW
        projected = "6"*64
        images = (("managed/hostlist-youtube.txt","1"*64,"2"*64),
                  ("managed/hostlist-user.txt","3"*64,"4"*64))
        token = "5"*64
        class Queue:
            def __init__(self):
                self.held = False
            @contextlib.contextmanager
            def exclusive(self, *, existing_only):
                self_outer.assertTrue(existing_only)
                self_outer.assertFalse(self.held)
                self.held = True
                try:
                    yield self
                finally:
                    self.held = False
        self_outer = self
        for fault in ("ok","config","foreign-tree","old-history","trial-history",
                      "idle","residue","scope-race","projection-race"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                queue = Queue()
                receipt = object()
                calls = []
                reads = []
                def scope(operation, *, retired=False):
                    self.assertEqual(operation,NEW)
                    self.assertFalse(queue.held)
                    calls.append(("scope",retired))
                    if fault == "scope-race" and len(calls)>2:
                        return "9"*64
                    return token
                def config(args):
                    self.assertFalse(queue.held)
                    self.assertEqual(args[-3:],("saved",NEW,"strategies"))
                    return (json.dumps({"result":"committed","snapshot":"0"*64
                        if fault=="config" else DIG,"enabled":"1"})+"\n").encode()
                def history(record, qobj, rec, ready):
                    self.assertTrue(queue.held)
                    self.assertEqual((record,qobj,rec,ready),(initial,queue,receipt,READY))
                    calls.append("old-history")
                    if fault == "old-history":
                        raise ValueError("fixture old history refused")
                def completed(rec, qobj, generation, **kw):
                    self.assertTrue(queue.held)
                    self.assertEqual((rec,qobj,generation),(receipt,queue,NEW))
                    self.assertEqual(kw,{"expected_candidate":DIG,"expected_ready_sha256":SEED})
                    calls.append("trial-history")
                    if fault=="trial-history":
                        raise ValueError("fixture trial history refused")
                def idle(qobj, rec):
                    self.assertTrue(queue.held)
                    if fault=="idle":
                        raise ValueError("fixture idle refused")
                    return self.idle
                def project(previous, successor, active, tree, *, owner):
                    self.assertFalse(queue.held)
                    self.assertEqual((previous,successor,active,tree,owner),
                                     (old,trial,live.COMMON_ACTIVE,NEW_TREE,0))
                    reads.append(1)
                    if fault=="foreign-tree":
                        raise ValueError("fixture foreign tree")
                    return (TREE, "9"*64 if fault=="projection-race" and len(reads)>1
                            else projected, images)
                if fault=="residue":
                    residue = live.COMMON_ACTIVE.parent / (".runtime-v2.stage."+NEW)
                    residue.mkdir()
                    stack.callback(residue.rmdir)
                for mod,name,fn in (
                    (op,"native_auto_remove_stop_scope",scope),
                    (wan,"_native_call",config),
                    (origin,"verify_learning_start_successor",lambda *a:None),
                    (op,"_native_bound_terminal_acked_tree",lambda *a:NEW_TREE),
                    (seal,"_project_retired_remove_predecessor",project),
                    (post,"_original_epoch_queue",lambda:(queue,receipt)),
                    (q,"_retired_ready_digest",lambda root, gen, uid:READY if gen==OLD else SEED),
                    (q,"_verify_retired_history",history),
                    (gc,"qualified_completed_learning",completed),
                    (q,"_verify_idle_producer",idle)):
                    stack.enter_context(patch.object(mod,name,side_effect=fn))
                wal = (self.store.root/"operation.json").read_bytes()
                if fault=="ok":
                    result = op.native_auto_remove_retired_restore_preimage(NEW)
                    self.assertEqual(result,{"operation_id":NEW,"previous_id":OLD,
                        "candidate_sha256":DIG,"resource_scope_sha256":token,
                        "previous_tree_sha256":TREE,"trial_tree_sha256":NEW_TREE,
                        "restored_tree_sha256":projected,"managed_postimages":images,
                        "previous_ready_sha256":READY,"trial_ready_sha256":SEED,
                        "idle_producer":self.idle})
                    self.assertEqual(calls.count("old-history"),2)
                    self.assertEqual(calls.count("trial-history"),2)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_auto_remove_retired_restore_preimage(NEW)
                self.assertFalse(queue.held)
                self.assertEqual((self.store.root/"operation.json").read_bytes(),wal)
                self.assertEqual(self.config.read_bytes(),b"<config/>")

    def test_auto_remove_committed_retirement_scope(self):
        import json
        import auto_detect_minute as minute
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
            "src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        initial = {**copy.deepcopy(self.initial), "phase":"committed"}
        owner = {key:initial["previous"][key] for key in ("id","page","candidate")}
        binding = {"owner":{key:initial["detail"][key] for key in ("id","page","candidate")},
                   "seal_sha256":initial["manifest"]["seal_sha256"]}
        journal = {"schema":1,"mode":"remove","phase":"restarting",
                   "native_owner":owner,"previous":{"lua/extra.lua":"1"*64},
                   "incoming":{},"source_commit":"2"*40,"trial_binding":binding,
                   "rollback_intent":True}
        original = {"owner":owner,"journal":journal,"upstream":{"lua/upstream.lua":"3"*64},
                    "locations":{"lua/extra.lua":"quarantine"}}
        cleanup = {"schema":1,"stage":"cleanup","operation_id":NEW,"candidate_sha256":DIG,
                   "pid":321,"started":"Mon Nov 30 12:00:00 2026","argv_sha256":"8"*64,
                   "epoch_sha256":"9"*64,"seal_sha256":binding["seal_sha256"],
                   "observed_at":"2026-12-05T05:00:00Z"}
        for fault in ("ok","resume-cleanup","cleanup-not-finished","force-intent","missing-context",
                      "missing-intent","committing","wrong-pin","foreign-id","returned-inode",
                      "precommit","terminal-refusal","fd-refusal","resource-race","wal-race"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                current = copy.deepcopy(initial)
                if fault in ("resume-cleanup","cleanup-not-finished"):
                    current["stop_cleanup"] = cleanup
                if fault == "force-intent":
                    current["stop_force"] = {**{k:v for k,v in cleanup.items()
                                               if k != "seal_sha256"}, "stage":"intent"}
                if fault == "precommit":
                    current["phase"] = "activated"
                self.store._persist_record(current)
                path = self.t / "retirement-resource.json"
                path.write_text(json.dumps(original))
                wal = (self.store.root/"operation.json").read_bytes()
                raw = path.read_bytes()
                calls = []
                reads = []
                def witness(*args):
                    result = json.loads(path.read_text())
                    reads.append(1)
                    if fault == "missing-intent":
                        result["journal"].pop("rollback_intent")
                    if fault == "committing":
                        result["journal"]["phase"]="committing"
                    if fault == "wrong-pin":
                        result["journal"]["trial_binding"]["seal_sha256"]="9"*64
                    if fault == "returned-inode":
                        result["locations"]["lua/extra.lua"]="live"
                    if fault == "resource-race" and len(reads)>2:
                        result["upstream"]["lua/foreign.lua"]="4"*64
                    return result
                def terminal(operation):
                    self.assertEqual(operation,NEW)
                    calls.append("terminal")
                    if fault == "terminal-refusal":
                        raise op.SharedOperationError("terminal fixture refused")
                    if fault == "wal-race":
                        self.store._persist_record({**initial,"stop_cleanup":cleanup})
                def ready():
                    calls.append("ready")
                    if fault == "fd-refusal":
                        return 69
                    print("auto-detect-retire=ready")
                    return 0
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"0" if fault=="missing-context" else "1"}))
                stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",
                                                  side_effect=witness))
                stack.enter_context(patch.object(op,"_native_remove_seal_digest",
                                                  return_value=binding["seal_sha256"]))
                stack.enter_context(patch.object(op,"native_bound_terminal_stop_noop",side_effect=terminal))
                stack.enter_context(patch.object(minute,"native_retired_ready",side_effect=ready))
                if fault in ("ok","resume-cleanup"):
                    token = op.native_auto_remove_stop_scope(NEW)
                    self.assertRegex(token,r"^[a-f0-9]{64}$")
                    self.assertEqual(calls,[])
                    if fault == "resume-cleanup":
                        self.store._persist_record(initial)
                    self.assertEqual(op.native_auto_remove_stop_scope(NEW,retired=True),token)
                    self.assertEqual(calls,["terminal","ready"])
                    self.assertEqual(self.store.read(),initial)
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_attest_auto_remove_rollback(initial)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        op.native_auto_remove_stop_scope(OLD if fault=="foreign-id" else NEW,retired=True)
                    if fault not in ("terminal-refusal","fd-refusal","resource-race","wal-race"):
                        self.assertEqual(calls,[])
                    if fault != "wal-race":
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),wal)
                self.assertEqual(path.read_bytes(),raw)
                self.assertEqual(self.config.read_bytes(),b"<config/>")

    def test_auto_remove_pristine_rollback_retains_resource_obligation(self):
        import json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
            "src/opnsense/scripts/OPNsense/Zapret"))
        import extra_resources_transaction as resources
        owner = {key:self.initial["previous"][key] for key in ("id","page","candidate")}
        binding = {"owner":{key:self.initial["detail"][key] for key in ("id","page","candidate")},
                   "seal_sha256":self.initial["manifest"]["seal_sha256"]}
        resource = {"schema":1,"mode":"remove","phase":"restarting",
                    "native_owner":owner,"previous":{"lua/extra.lua":"1"*64},
                    "incoming":{},"source_commit":"2"*40,"trial_binding":binding,
                    "rollback_intent":True}
        for fault in ("prepared","activating","missing-context","missing-intent",
                      "committing","wrong-pin","wrong-owner","wrong-fd","wrong-queue",
                      "returned-inode","successor-epoch","resource-race","postwrite-race"):
            with self.subTest(fault=fault), contextlib.ExitStack() as stack:
                initial = {**copy.deepcopy(self.initial),
                           "phase":"prepared" if fault=="prepared" else "activating"}
                self.store._persist_record(initial)
                self.calls.clear()
                path = self.t / "rollback-resource.json"
                path.write_text(json.dumps(resource))
                original = path.read_bytes()
                wal = (self.store.root/"operation.json").read_bytes()
                reads = []
                def witness(*args):
                    phase = self.store.read()["phase"]
                    reads.append(phase)
                    result = {"owner":copy.deepcopy(owner),"journal":json.loads(path.read_text()),
                              "upstream":{"lua/upstream.lua":"3"*64},
                              "locations":{"lua/extra.lua":"quarantine"}}
                    if fault == "missing-intent":
                        result["journal"].pop("rollback_intent")
                    if fault == "committing":
                        result["journal"]["phase"]="committing"
                    if fault == "wrong-pin":
                        result["journal"]["trial_binding"]["seal_sha256"]="9"*64
                    if fault == "wrong-owner":
                        result["owner"]["id"]="9"*32
                    if fault == "returned-inode":
                        result["locations"]["lua/extra.lua"]="live"
                    if (fault == "resource-race" and len(reads)>2 or
                            fault == "postwrite-race" and phase=="restored"):
                        result["upstream"]["lua/foreign.lua"]="4"*64
                    return result
                stack.enter_context(patch.dict(os.environ,{
                    "EXTRA_RESOURCES_SETUP_LOCK_OWNER":"1",
                    "EXTRA_RESOURCES_NATIVE_REMOVE_RESTORE":"0" if fault=="missing-context" else "1"}))
                stack.enter_context(patch.object(resources,"attest_remove_rollback_resources",
                                                  side_effect=witness))
                stack.enter_context(patch.object(op,"_native_remove_seal_digest",
                                                  return_value=binding["seal_sha256"]))
                if fault == "successor-epoch":
                    residue=q.EPOCH_ROOT / NEW
                    residue.mkdir()
                    stack.callback(residue.rmdir)
                if fault in ("prepared","activating"):
                    result=ek.native_finish_auto_remove_pristine_rollback_locked(
                        NEW,DIG,config_fd=4,queue_fd=3)
                    self.assertEqual(result,{**initial,"phase":"restored"})
                    self.assertEqual(self.store.read(),result)
                    self.assertTrue(op.restored_linked_start_owner(result))
                    self.assertIn("restored",reads)
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_finish_auto_remove_pristine_rollback_locked(
                            NEW,DIG,config_fd=4,queue_fd=3)
                else:
                    with self.assertRaises((ValueError,RuntimeError)):
                        ek.native_finish_auto_remove_pristine_rollback_locked(
                            NEW,DIG,config_fd=5 if fault=="wrong-fd" else 4,
                            queue_fd=6 if fault=="wrong-queue" else 3)
                    if fault=="postwrite-race":
                        self.assertEqual(self.store.read(),{**initial,"phase":"restored"})
                    else:
                        self.assertEqual((self.store.root/"operation.json").read_bytes(),wal)
                self.assertEqual(path.read_bytes(),original)
                self.assertEqual(self.config.read_bytes(),b"<config/>")
                self.assertEqual(self.calls,[])

    def test_success_real_wal(self):
        self.assertEqual(self.start(),{**self.initial,'phase':'committed'})
        self.assertEqual(self.calls,['launch','ipfw','epoch'])
        self.assertEqual(self.store.read()['phase'],'committed')
        self.assertEqual(self.config.read_bytes(),b'<config/>')
        with self.assertRaises(ek.EffectiveKnownRefused): self.start()
        self.assertEqual(self.calls,['launch','ipfw','epoch'])
    def test_failed_start_restores_real_wal_and_retry_owner(self):
        self.reply=subprocess.CompletedProcess([],70,b'saved-start-physical=failed\n',b'')
        with self.assertRaises(ek.EffectiveKnownRefused): self.start()
        restored=self.store.read()
        self.assertEqual(restored,{**self.initial,'phase':'restored'})
        self.assertTrue(op.restored_linked_start_owner(restored))
        self.assertEqual(self.calls,['launch'])
        successor=self.store.advance('prepared',detail(RETRY))
        self.assertEqual(successor['previous'],detail(OLD))
        self.assertEqual(successor['previous_manifest'],pin(OLD,OLD_ROOT))
        self.assertNotIn('manifest',successor)
    def test_typed_failure_requires_restored_real_wal(self):
        from component_inventory import classify
        from status_error_original import read_qualified_failure, verify_saved_start_failure_reply
        import hashlib
        import json
        for stage, rc, cause, stderr in (
                ('D16', 1, 'no-live-pid', None), ('D16', 70, 'no-live-pid', None),
                ('D16', 1, 'stability-unverified', None), ('D16', 70, 'stability-unverified', None),
                ('D16', 1, 'no-live-pid', 'divert4-address-in-use'),
                ('D16', 70, 'stability-unverified', 'out-of-memory'),
                ('D17', 1, 'rule-add-rejected', None),
                ('D17', 1, 'rule-add-rejected', 'invalid-argument')):
            with self.subTest(stage=stage, rc=rc, cause=cause, stderr=stderr):
                self.store._persist_record(copy.deepcopy(self.initial))
                self.calls.clear()
                suffix = ':stderr=' + stderr if stderr is not None else ''
                receipt = f'saved-start-physical=failed:{stage}:{rc}:{cause}{suffix}\n'.encode()
                self.reply = subprocess.CompletedProcess([],70,receipt,b'')
                with self.assertRaises(ek.SavedStartPhysicalRestored) as result:
                    self.start()
                self.assertEqual((result.exception.stage, result.exception.activation_exit_status,
                                  result.exception.cause), (stage, rc, cause))
                restored = self.store.read()
                expected = {**self.initial, 'phase':'restored'}
                event = restored['saved_start_failure']
                self.assertEqual(event['operation_id'], NEW)
                self.assertIsNone(event['exit_status'])
                self.assertEqual(event.get('stderr_code'), stderr)
                expected['saved_start_failure'] = event
                facts = classify({'plugin':'installed', 'engine':'valid',
                    'config':'initialized', 'manifest':'valid', 'runtime':'STOPPED'})
                original = (self.store.root/'operation.json').read_bytes()
                diagnostic = read_qualified_failure(facts, reader=self.store.read)
                self.assertEqual(diagnostic['operation_id'], NEW)
                self.assertEqual(diagnostic['runtime_after'], 'STOPPED')
                expected_excerpt = {
                    None: None, 'invalid-argument': 'ipfw: getsockopt(IP_FW_XADD): Invalid argument',
                    'divert4-address-in-use': 'bind (DIVERT4): Address already in use',
                    'out-of-memory': 'out of memory',
                }[stderr]
                self.assertEqual(diagnostic['stderr_excerpt'], expected_excerpt)
                self.assertEqual(diagnostic['code'],
                    'IPFW_ATTACH_FAILED' if stage == 'D17' else 'ENGINE_START_UNVERIFIED')
                self.assertEqual(diagnostic['stage'], 'ipfw-attach' if stage == 'D17' else 'engine-start')
                digest = hashlib.sha256(json.dumps(event, sort_keys=True,
                    separators=(',', ':'), ensure_ascii=True).encode('ascii')).hexdigest()
                self.assertEqual(diagnostic['log_ref'], 'original-shared-apply-journal:' + NEW + ':' + digest)
                payload = result.exception.receipt
                self.assertEqual(payload, {
                    'result':'saved-start-restored-failure', 'id':NEW, 'stage':stage,
                    'activation_exit_status':rc, 'cause':cause,
                    'stderr_excerpt':expected_excerpt, 'log_ref':diagnostic['log_ref'],
                })
                lifecycle_code, marker = {
                    'no-live-pid': ('ENGINE_START_NO_LIVE_PID','engine-start-no-live-pid'),
                    'stability-unverified': ('ENGINE_START_STABILITY_UNVERIFIED','engine-start-stability-unverified'),
                    'rule-add-rejected': ('IPFW_ATTACH_FAILED','ipfw-attach-failed'),
                }[cause]
                php = {**payload, 'lifecycle_result': {
                    'schema':1, 'action':'start', 'operation_id':NEW, 'code':lifecycle_code,
                    'stage':stage, 'exit_status':70, 'runtime_before':'STOPPED',
                    'runtime_after':'STOPPED', 'active_generation':None, 'verification':'verified',
                    'stderr_excerpt':expected_excerpt, 'log_ref':diagnostic['log_ref'],
                }}
                encode = lambda row: json.dumps(row, separators=(',', ':'), ensure_ascii=True).encode('ascii')
                self.assertEqual(verify_saved_start_failure_reply(encode(php), NEW,
                    reader=self.store.read), marker)
                from status_error_original import saved_start_apply_failure_payload
                self.assertEqual(saved_start_apply_failure_payload(encode(php), NEW,
                    reader=self.store.read), {**php['lifecycle_result'], 'action':'apply'})
                raced = iter((restored, None))
                with self.assertRaises(ValueError):
                    saved_start_apply_failure_payload(encode(php), NEW, reader=lambda: next(raced))
                forged_reply = copy.deepcopy(php)
                forged_reply['lifecycle_result']['log_ref'] = None
                with self.assertRaises(ValueError):
                    verify_saved_start_failure_reply(encode(forged_reply), NEW, reader=self.store.read)
                with self.assertRaises((ValueError, op.SharedOperationError)):
                    verify_saved_start_failure_reply(encode(php), OLD, reader=self.store.read)
                for update in ({'operation_id':OLD}, {'stderr_code':'private.example'},
                               {'exit_status':1}, {'action':'runtime-failure'}):
                    forged = copy.deepcopy(restored)
                    forged['saved_start_failure'].update(update)
                    with self.assertRaises(op.SharedOperationError):
                        op._validate_record(forged)
                self.assertEqual((self.store.root/'operation.json').read_bytes(), original)
                self.assertEqual(restored, expected)
                self.assertTrue(op.restored_linked_start_owner(restored))
                self.assertEqual(op.committed_owner(restored), detail(OLD))
                self.assertEqual(self.calls, ['launch'])
                self.assertEqual(self.config.read_bytes(), b'<config/>')
                successor = self.store.advance('prepared', detail(RETRY))
                self.assertEqual(successor['previous'], detail(OLD))
                self.assertNotIn('saved_start_failure', successor)

    def test_typed_failure_does_not_override_restore_refusal(self):
        self.reply = subprocess.CompletedProcess([],70,
            b'saved-start-physical=failed:D16:1:no-live-pid\n',b'')
        with patch.object(ek, '_native_restore_pristine_saved_start_locked',
                          side_effect=ek.EffectiveKnownRefused('restore-refused')):
            with self.assertRaises(ek.EffectiveKnownRefused) as result:
                self.start()
        self.assertNotIsInstance(result.exception, ek.SavedStartPhysicalRestored)
        self.assertEqual(self.store.read()['phase'], 'activating')
        self.assertEqual(self.calls, ['launch'])

    def test_invalid_typed_receipt_never_authorizes_restore(self):
        for rc, receipt in (
                (0, b'saved-start-physical=failed:D16:1:no-live-pid\n'),
                (70, b'saved-start-physical=failed:D17:70:rule-add-rejected\n'),
                (70, b'saved-start-physical=failed:D16:1:rule-add-rejected\n'),
                (70, b'saved-start-physical=failed:D16:1:no-live-pid\nextra\n'),
                (70, b'saved-start-physical=failed:D17:1:rule-add-rejected:stderr=private-example\n'),
                (70, b'saved-start-physical=failed:D16:1:no-live-pid:stderr=invalid-argument\n'),
                (70, b'saved-start-physical=failed:D17:1:rule-add-rejected:stderr=divert4-address-in-use\n'),
                (70, b'saved-start-physical=failed:D17:1:rule-add-rejected:stderr=invalid-argument\nextra\n')):
            with self.subTest(rc=rc, receipt=receipt):
                self.store._persist_record(copy.deepcopy(self.initial))
                self.calls.clear()
                self.reply = subprocess.CompletedProcess([],rc,receipt,b'')
                with self.assertRaises(ek.EffectiveKnownRefused) as result:
                    self.start()
                self.assertNotIsInstance(result.exception, ek.SavedStartPhysicalRestored)
                self.assertEqual(self.store.read()['phase'], 'activating')
                self.assertEqual(self.calls, ['launch'])

    def test_ambiguous_receipt_preserves_activating(self):
        self.reply=subprocess.CompletedProcess([],70,b'',b'')
        with self.assertRaises(ek.EffectiveKnownRefused): self.start()
        self.assertEqual(self.store.read()['phase'],'activating')
        self.assertEqual(self.calls,['launch'])
    def test_restored_preflight_accepts_only_old_stopped_owner(self):
        restored={**self.initial,'phase':'restored'}
        self.store._persist_record(restored)
        proof=types.SimpleNamespace(operation_id=OLD,generation=OLD,
                                    owner_candidate_sha256=DIG)
        ready={'state':'stopped','source':'native-common','config_digest':DIG}
        import auto_detect_owner as owner
        with contextlib.ExitStack() as stack:
            for module,name,value in (
                (wan,'_native_call',lambda *a:b'{"result":"committed","snapshot":"'+DIG.encode()+b'","enabled":"1"}\n'),
                (source,'_s10_native_bound_engine_readback',lambda:{'engine_version':'v1.0.7'}),
                (source,'_read_pinned_effective',lambda **kw:({},True)),
                (source,'_read',lambda *a:b'{"capture":{"wan":"lo0"}}'),
                (wan,'_native_wan',lambda:'lo0'),
                (live,'examine_shared',lambda record:ready),
                (op,'_attest_restored_linked_start_retirement',lambda r:(proof,READY,self.idle)),
                (owner,'attest_learning_stopped_generation',lambda: self.fail('ordinary stopped route reused')),
                (q,'_retired_ready',lambda *a:self.fail('generic retired-ready route reused')),
            ): stack.enter_context(patch.object(module,name,value, create=name in (
                "native_finish_linked_bound_learning_epoch_locked",
                "_attest_restored_linked_start_retirement")))
            self.assertEqual(op.native_bound_start_preflight(OLD,'strategies'),'stopped')
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(NEW,'strategies')
            (q.EPOCH_ROOT/NEW).mkdir()
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies')
            (q.EPOCH_ROOT/NEW).rmdir()
            ready['state']='ready'
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies')
            self.assertEqual(self.store.read(),restored)
    def test_inert_stop_preflight_is_independent_of_current_config_and_wan(self):
        record = {"schema":1,"phase":"committed","detail":detail(OLD),
                  "manifest":{**pin(OLD,OLD_ROOT),"schema":1}}
        self.store._persist_record(record)
        state = {"state":"ready","source":"native-common","config_digest":DIG}
        root = {"service":{"enabled":True,"target_mode":"list"}}
        token = types.SimpleNamespace(pid=123, started="original")
        enabled = [True]
        import json
        import auto_detect_minute as minute
        with contextlib.ExitStack() as stack:
            for module,name,value in (
                (source,'_s10_native_bound_engine_readback',lambda:{'engine_version':'v1.0.7','engine_sha256':DIG}),
                (source,'_read_pinned_effective',lambda **kw:({},enabled[0])),
                (source,'_read',lambda *a:b'{"capture":{"wan":"lo0"}}'),
                (roots,'_verify_original_pinned_root',lambda **kw:json.dumps(root).encode()),
                (live,'examine_shared',lambda record:state),
                (physical,'_running_native',lambda *a,**kw:token),
                (physical,'_running_executable_identity',lambda *a,**kw:("binary",)),
                (minute,'inspect_inert_release',lambda *a,**kw:'inactive'),
                (q,'_observe_idle_producer',lambda *a:self.idle),
            ): stack.enter_context(patch.object(module,name,value))
            config = stack.enter_context(patch.object(wan,'_native_call',
                side_effect=ValueError("Config drift")))
            wan_read = stack.enter_context(patch.object(wan,'_native_wan',
                side_effect=ValueError("WAN missing")))
            self.assertEqual(op.native_bound_start_preflight(OLD,'strategies',
                _inert_stop_only=True),'running')
            config.assert_not_called(); wan_read.assert_not_called()
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies')
            state['state']='stopped'
            self.assertEqual(op.native_bound_start_preflight(OLD,'strategies',
                _inert_stop_only=True),'stopped')
            enabled[0]=False; root['service']['enabled']=False
            self.assertEqual(op.native_bound_start_preflight(OLD,'strategies',
                _inert_stop_only=True),'stopped')
            state['state']='ready'
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies',_inert_stop_only=True)
            enabled[0]=True; root['service']['enabled']=True
            state['state']='partial'
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies',_inert_stop_only=True)
            state['state']='ready'
            root['service']['target_mode']='auto'
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies',_inert_stop_only=True)
            root['service']['target_mode']='all'
            self.assertEqual(op.native_bound_start_preflight(OLD,'strategies',
                _inert_stop_only=True),'running')
            for operation, page, options in ((NEW,'strategies',{}),(OLD,'voice',{}),
                    (OLD,'strategies',{'force':True}),(OLD,'strategies',{'_retirement_only':True})):
                with self.assertRaises(op.SharedOperationError):
                    op.native_bound_start_preflight(operation,page,_inert_stop_only=True,**options)
            self.store._persist_record({**record,'manifest':pin(OLD,OLD_ROOT)})
            with self.assertRaises(op.SharedOperationError):
                op.native_bound_start_preflight(OLD,'strategies',_inert_stop_only=True)
            self.assertEqual(self.config.read_bytes(),b'<config/>')

    def test_reload_check_integrates_original_modules_without_fd9(self):
        """Use actual S04/S05/S08d, Config reader, WAL and public CLI."""
        import io
        import json
        import pwd
        import auto_detect_minute as minute
        import component_inventory_opnsense as inventory
        import config_projection_opnsense as projection
        import reload_check_admission as admission
        import reload_check_readonly as cli
        import reload_check_runtime as runtime
        import reload_check_wan as wan_check
        from neutral_effective_diff import EffectiveSnapshot
        record = {"schema": 1, "phase": "committed", "detail": detail(OLD),
                  "manifest": {**pin(OLD, OLD_ROOT), "schema": 1}}
        self.store._persist_record(record)
        raw = (b"<opnsense><OPNsense><Zapret><general><enabled>1</enabled>"
               b"<waninterface>lo0</waninterface></general><strategy>"
               b"<trafficargs>--foo=abc</trafficargs></strategy><hostlist>"
               b"<mode>all</mode></hostlist></Zapret></OPNsense></opnsense>")
        self.config.write_bytes(raw)
        work = seal.WORK / OLD
        release = work / "release"
        release.mkdir(parents=True)
        (work / "candidate.xml").write_bytes(raw)
        (release / "voice-plan.json").write_bytes(b'{"capture":{"logical_wan":"lo0","wan":"lo0"}}')
        actual_uid = self.config.stat().st_uid
        original_read = source._read
        state = {"state": "ready", "source": "native-common", "config_digest": DIG}
        effective = EffectiveSnapshot(DIG, DIG, (("hostlist-user.txt", DIG),), (), 0)
        token = physical.PriorRunningToken(123, "birth", 456, "monitor-birth", DIG)
        def image():
            return tuple((p, p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns,
                          p.stat().st_ctime_ns) for p in (self.config, work / "candidate.xml",
                          release / "voice-plan.json", self.store.root / op.RECORD))
        with contextlib.ExitStack() as stack:
            for module, name, value in (
                (projection, "CONFIG", self.config),
                (pwd, "getpwnam", lambda name: types.SimpleNamespace(pw_uid=80)),
                (seal, "verify_seal", lambda *a, **kw: {}),
                (source, "_read", lambda path, uid, maximum, **kw: original_read(path, actual_uid, maximum, **kw)),
                (source, "_read_pinned_effective", lambda **kw: (effective, True)),
                (live, "examine_shared", lambda *a: state),
                (physical, "_running_native", lambda *a, **kw: token),
                (physical, "_running_executable_identity", lambda *a, **kw: ("binary",)),
                (minute, "inspect_inert_release", lambda *a, **kw: "inactive"),
                (q, "_observe_idle_producer", lambda *a: self.idle),
                (q, "_require_candidate_wan_address", lambda device: None),
                (wan_check, "_interfaces", lambda: frozenset(("lo0",))),
                (admission, "observe_clear_obligations", lambda: None),
                (runtime, "_observe_bound_engine", lambda: {"engine_version": "v1.0.7", "engine_sha256": DIG}),
                (cli, "collect", lambda: inventory.collect(plugin=lambda: "installed",
                    engine=lambda: "valid", config=lambda: inventory.probe_config(path=self.config, owner=actual_uid))),
            ):
                stack.enter_context(patch.object(module, name, value))
            fd9 = stack.enter_context(patch.object(ipfw, "require_lifecycle_lock", side_effect=AssertionError("FD9 acquired")))
            def invoke():
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    rc = cli.main(["reload_check_readonly.py", "--json"])
                return rc, json.loads(out.getvalue())
            before = image()
            # Diagnostic of an old fixture if its formerly accepted baseline
            # no longer meets one of the source native-observation predicates.
            # Do not log paths/Config/args; just a fixed refusal class.
            import re
            try:
                sample = runtime.observe_native_running_pair()
                cli.project_preflight(cli.collect(), sample)
            except Exception as exc:
                cause = re.search(r"\\bRELOAD_[A-Z0-9_]{2,64}\\b", str(exc))
                print("S14_SOURCE_RELOAD_BASELINE_DIAG=" +
                      type(exc).__name__ + ":" +
                      (cause.group() if cause else "UNCLASSIFIED"), file=sys.stderr)
            rc, row = invoke()
            self.assertEqual((rc, row["decision"], row["lifecycle_result"]["active_generation"]),
                             (0, "RELOAD_SAFE", OLD))
            self.assertFalse(row["physical_transition_allowed"])
            self.assertEqual(image(), before)
            self.config.write_bytes(raw.replace(b"--foo=abc", b"--foo=xyz"))
            before = image()
            rc, row = invoke()
            self.assertEqual((rc, row["decision"]), (2, "REFUSE"))
            self.assertEqual(image(), before)
            # A learned Auto tree is eligible only on the exact original
            # full-tree mismatch with a successful detached ACK observation.
            import auto_detect_owner as owner
            from auto_detect_fd import OwnerToken
            auto_record = {**record, "manifest": pin(OLD, OLD_ROOT)}
            self.store._persist_record(auto_record)
            raw_auto = raw.replace(b"<mode>all</mode>", b"<mode>auto</mode>")
            self.config.write_bytes(raw_auto)
            (work / "candidate.xml").write_bytes(raw_auto)
            epoch = owner.LearningGenerationProof(OwnerToken(123, "birth", live.CHILD_EXEC),
                OLD, OLD, DIG, DIG, DIG, ())
            with patch.object(owner, "_attest_core", return_value=epoch), \
                 patch.object(physical, "_full_prior_tree", side_effect=physical.PreviousPhysicalRefused(
                     "PREVIOUS_FULL_ACTIVE_TREE_CHANGED")), \
                 patch.object(locks, "preview_native_running_learning_tree", return_value=TREE) as ack:
                before = image()
                rc, row = invoke()
                self.assertEqual((rc, row["decision"]), (0, "RELOAD_SAFE"))
                self.assertFalse(row["physical_transition_allowed"])
                self.assertEqual(image(), before)
                self.assertEqual(ack.call_count, 4)
                self.assertTrue(all(c.args == (OLD,) and c.kwargs == {"detached": True}
                                    for c in ack.call_args_list))
                ack.side_effect = ValueError("incomplete original history")
                self.assertEqual(invoke()[0], 2)
                self.assertEqual(image(), before)
                ack.reset_mock(side_effect=True)
                self.config.write_bytes(raw_auto.replace(b"--foo=abc", b"--foo=xyz"))
                self.assertEqual(invoke()[0], 2)
                ack.assert_not_called()
            fd9.assert_not_called()

    def test_explicit_reload_uses_original_running_preimage_and_real_wal(self):
        """Only native boundaries are doubled; exercise the complete new producer."""
        import signal
        import auto_detect_minute as minute
        import reload_check_admission as admission
        import reload_request as reload
        from neutral_effective_diff import EffectiveSnapshot
        from lifecycle_result import FIELDS
        record = {"schema": 1, "phase": "committed", "detail": detail(OLD),
                  "manifest": {**pin(OLD, OLD_ROOT), "schema": 1}}
        self.store._persist_record(record)
        state = {"state": "ready", "source": "native-common", "config_digest": DIG}
        effective = EffectiveSnapshot(DIG, DIG, (("hostlist-user.txt", DIG),), (), 0)
        token = physical.PriorRunningToken(123, "birth", 456, "monitor-birth", DIG)
        wal = self.store.root / op.RECORD
        before = (wal.read_bytes(), self.config.read_bytes(), wal.stat().st_ino,
                  wal.stat().st_mtime_ns, wal.stat().st_ctime_ns)
        with contextlib.ExitStack() as stack:
            for module, name, value in (
                (seal, "verify_seal", lambda *a, **kw: {}),
                (wan, "_native_call", lambda *a: b'{"result":"committed","snapshot":"' + DIG.encode() + b'","enabled":"1"}\n'),
                (source, "_s10_native_bound_engine_readback", lambda: {"engine_version": "v1.0.7", "engine_sha256": DIG}),
                (source, "_read_pinned_effective", lambda **kw: (effective, True)),
                (source, "_read", lambda *a: b'{"capture":{"wan":"lo0"}}'),
                (wan, "_native_wan", lambda: "lo0"),
                (live, "examine_shared", lambda *a: state),
                (physical, "_running_native", lambda *a, **kw: token),
                (physical, "_running_executable_identity", lambda *a, **kw: ("binary",)),
                (minute, "inspect_inert_release", lambda *a, **kw: "inactive"),
                (q, "_observe_idle_producer", lambda *a: self.idle),
                (admission, "observe_clear_obligations", lambda: None),
            ):
                stack.enter_context(patch.object(module, name, value))
            kill = stack.enter_context(patch.object(reload.os, "kill"))
            result = reload.request()
            self.assertEqual(set(result), FIELDS)
            self.assertEqual((result["code"], result["verification"], result["active_generation"]),
                             ("RELOAD_REQUESTED", "requested", OLD))
            kill.assert_called_once_with(123, signal.SIGHUP)
            kill.reset_mock()
            # A stopped owner does not become a Start or a signal target.
            state["state"] = "stopped"
            self.assertEqual(reload.request()["code"], "NOT_RUNNING")
            kill.assert_not_called()
            # A real native Config gate refusal prevents any signal.
            state["state"] = "ready"
            with patch.object(wan, "_native_call", side_effect=ValueError("Config drift")):
                refused = reload.request()
                self.assertEqual((refused["code"], refused["stage"]),
                                 ("RELOAD_REFUSED", "config"))
                self.assertIsNone(refused["stderr_excerpt"])
            with patch.object(source, "_s10_native_bound_engine_readback",
                              side_effect=ValueError("private engine details")):
                refused = reload.request()
                self.assertEqual((refused["code"], refused["stage"]),
                                 ("RELOAD_REFUSED", "engine"))
                self.assertIsNone(refused["stderr_excerpt"])
            kill.assert_not_called()
            # A changed owner following the syscall cannot claim success.
            def lose_owner(*args):
                state["state"] = "interrupted"
            kill.side_effect = lose_owner
            self.assertEqual(reload.request()["code"], "RELOAD_UNCERTAIN")
            kill.assert_called_once_with(123, signal.SIGHUP)
            kill.reset_mock(side_effect=True)
            state["state"] = "ready"
            # Separate Auto owner with actual WAL. The ordinary Start gate
            # must still refuse drift; only explicit Reload may project ACKs.
            import auto_detect_owner as owner
            from auto_detect_fd import OwnerToken
            self.store._persist_record({**record, "manifest": pin(OLD, OLD_ROOT)})
            epoch = owner.LearningGenerationProof(OwnerToken(123, "birth", live.CHILD_EXEC),
                OLD, OLD, DIG, DIG, DIG, ())
            auto_before = (wal.read_bytes(), self.config.read_bytes(), wal.stat().st_ino,
                           wal.stat().st_mtime_ns, wal.stat().st_ctime_ns)
            with patch.object(owner, "attest_learning_running_generation", return_value=epoch), \
                 patch.object(physical, "_full_prior_tree", side_effect=physical.PreviousPhysicalRefused(
                     "PREVIOUS_FULL_ACTIVE_TREE_CHANGED")), \
                 patch.object(seal, "verify_seal", return_value={
                     "schema": 1, "sha256": {"release": DIG}}), \
                 patch.object(seal, "_release_hash", return_value=TREE), \
                 patch.object(locks, "preview_native_running_learning_tree", return_value=TREE) as ack:
                with self.assertRaisesRegex(op.SharedOperationError, "bound-start-preflight:release"):
                    op.native_bound_start_preflight(OLD, "strategies")
                ack.assert_not_called()
                self.assertEqual(reload.request()["code"], "RELOAD_REQUESTED")
                kill.assert_called_once_with(123, signal.SIGHUP)
                self.assertTrue(all(c.args == (OLD,) and c.kwargs == {"detached": False}
                                    for c in ack.call_args_list))
                kill.reset_mock()
                ack.side_effect = ValueError("incomplete history")
                self.assertEqual(reload.request()["code"], "RELOAD_REFUSED")
                kill.assert_not_called()
                self.assertEqual(auto_before, (wal.read_bytes(), self.config.read_bytes(),
                    wal.stat().st_ino, wal.stat().st_mtime_ns, wal.stat().st_ctime_ns))
            # The fixture intentionally changed the WAL between scenarios.
            before = auto_before
        self.assertEqual(before, (wal.read_bytes(), self.config.read_bytes(),
                                  wal.stat().st_ino, wal.stat().st_mtime_ns,
                                  wal.stat().st_ctime_ns))

    def test_foreign_candidate_pin_rejected(self):
        restored={**self.initial,'phase':'restored'}
        restored['manifest']={**restored['manifest'],'generation':OLD}
        self.assertFalse(op.restored_linked_start_owner(restored))

if __name__=='__main__': unittest.main()
