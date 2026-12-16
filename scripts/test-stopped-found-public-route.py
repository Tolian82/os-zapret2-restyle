#!/usr/bin/env python3
"""Local tests of actual admission and extracted public Shell dispatcher; no native actions."""
import hashlib, io, json, os, re, shutil, subprocess, sys, tempfile, unittest
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
BACKEND=ROOT/'src/opnsense/scripts/OPNsense/Zapret/backend'
sys.path.insert(0,str(BACKEND))
import shared_apply_operation as journal
from auto_detect_destination_commit import _qualified_shared_found_batch
OP='f'*32; BASE='c'*64; CAND='b'*64
class Admission(unittest.TestCase):
    def scenario(self, *, old_on=True,new_on='1',fields=None,selector=True,expected=True,state='stopped',page='strategies',schema=1,change=True,mode='list',bad_seal=False,kernel='native-managed-kernel-empty',lock_fail=False,change_observation=False,command=True):
        with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
            root=Path(d); uid=os.geteuid(); store=journal.SharedApplyOperation(root/'wal',owner=uid)
            prior=dict(id='a'*32,page=page,base='d'*64,candidate=BASE,changed_fields=[])
            record=dict(schema=1,phase='committed',detail=prior,manifest=dict(schema=schema,generation=prior['id'],root_sha256='e'*64,seal_sha256='1'*64,candidate_sha256=BASE))
            store._persist_record(record)
            workroot=root/'work'; work=workroot/OP; work.mkdir(parents=True)
            rows={}
            for name in ('youtube','user','auto'):
                path=root/(name+'.txt'); path.write_bytes(b''); st=path.stat(); after='example.org\n' if name=='user' and change else ''
                rows[name]=dict(before='',after=after,before_status='present',before_revision=hashlib.sha256(b'present\0').hexdigest(),before_device=st.st_dev,before_inode=st.st_ino,before_ctime_ns=st.st_ctime_ns,before_mtime_ns=st.st_mtime_ns,before_size=0)
            _qualified_shared_found_batch(rows)
            plan=dict(page='strategies',result='prepared',dependencies=BASE,candidate={'general':{'enabled':new_on},'hostlist':{'mode':mode}},changed_fields=fields or [],found_intent={'commit_authorized':False,'config_revision':BASE},found_batch=rows)
            path=work/'plan.json'; raw=json.dumps(plan).encode(); path.write_bytes(raw)
            wal=store.root/'operation.json'; before=(wal.read_bytes(),wal.stat().st_ino,path.read_bytes(),path.stat().st_ino)
            def seam(name,**kw): return stack.enter_context(patch(name,**kw))
            seam('shared_apply_operation.sys.platform',new='freebsd15'); seam('shared_apply_operation.os.geteuid',return_value=0)
            seam('shared_apply_operation.SharedApplyOperation',return_value=store); seam('shared_apply_seal.WORK',new=workroot)
            seam('voice_ipfw_adapter.require_lifecycle_lock',side_effect=journal.SharedOperationError('test lock refused') if lock_fail else None)
            seam('neutral_root_stage.verify_original_operation_pins'); seam('neutral_root_stage._verify_original_pinned_root',return_value=json.dumps({'service':{'enabled':old_on,'target_mode':'list' if schema==1 else 'auto'}}).encode())
            seam('auto_detect_minute.inspect_inert_release',return_value='inactive'); seam('voice_live_inspect.examine_shared',return_value={'state':state,'source':'native-common','config_digest':BASE})
            seam('neutral_schema3_quiescent_preimage._zero_processes'); seam('neutral_schema3_quiescent_preimage._safe_empty_directory'); seam('neutral_schema3_previous_physical._full_prior_tree',side_effect=['old','drift'] if change_observation else None,return_value='tree')
            seam('neutral_schema3_quiescent_preimage._empty_kernel',return_value=kernel); seam('shared_apply_seal.verify_seal',return_value={'sha256':{'plan.json':'0'*64 if bad_seal else hashlib.sha256(raw).hexdigest()}})
            if command:
                stdout,stderr=io.StringIO(),io.StringIO(); action='common-bound-stopped-found-start' if selector else 'common-bound-stopped-execute'
                with redirect_stdout(stdout),redirect_stderr(stderr): rc=journal.main(['shared_apply_operation.py','native-gate',action,OP])
                self.assertEqual(rc,0 if expected else 69,stderr.getvalue())
                self.assertEqual(stdout.getvalue(),('bound-stopped-found-start=qualified\n' if selector else 'bound-stopped-schema=1\n') if expected else '')
            else:
                with self.assertRaises(journal.SharedOperationError): journal.native_bound_stopped_gui_gate(start_found=True)
            self.assertEqual((wal.read_bytes(),wal.stat().st_ino,path.read_bytes(),path.stat().st_ino),before)
            self.assertEqual(store.read(),record)
    def test_on_stopped_start(self): self.scenario()
    def test_explicit_off_to_on(self): self.scenario(old_on=False,fields=['general.enabled'])
    def test_cold_kernel(self): self.scenario(kernel='native-kernel-absent')
    def test_off_to_on_without_enable_refused(self): self.scenario(old_on=False,expected=False)
    def test_off_route_unchanged(self): self.scenario(old_on=False,new_on='0',selector=False)
    def test_old_off_route_does_not_accept_on(self): self.scenario(selector=False,expected=False)
    def test_start_rejects_off(self): self.scenario(new_on='0',expected=False)
    def test_start_rejects_unchanged(self): self.scenario(change=False,expected=False)
    def test_start_rejects_running(self): self.scenario(state='ready',expected=False)
    def test_start_rejects_voice(self): self.scenario(page='voice',expected=False)
    def test_start_rejects_auto(self): self.scenario(mode='auto',expected=False)
    def test_start_rejects_bad_seal(self): self.scenario(bad_seal=True,expected=False)
    def test_start_rejects_fd9_failure(self): self.scenario(lock_fail=True,expected=False)
    def test_start_rejects_drift(self): self.scenario(change_observation=True,expected=False)
    def test_start_rejects_stage_only(self): self.scenario(command=False,expected=False)

class ShellRoute(unittest.TestCase):
    def scenario(self,*,mode='1',branch='stopped',failure='',change=True):
        source=(BACKEND.parent/'zapret_service.sh').read_text()
        names=['shared_apply_execute_bound_stopped_found_service','shared_apply_execute_bound_found_service','shared_apply_run_service']
        # Exact function bodies, with only the local jq executable location substituted.
        jq = shutil.which('jq')
        self.assertIsNotNone(jq, 'jq is required for public Shell route coverage')
        funcs='\n'.join(re.search(r'^'+name+r'\(\)\n\{\n.*?^\}',source,re.M|re.S).group() for name in names).replace('/usr/local/bin/jq',jq)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); log=root/'calls'; frame=root/'frame'; log.touch()
            (root/'plan.json').write_text(json.dumps({'candidate':{'general':{'enabled':mode}},'found_intent':{},'found_batch':{'user':{'before':'','after':'example.org' if change else ''}}}))
            env=dict(os.environ,TEST_ROOT=d,TEST_LOG=str(log),TEST_FRAME=str(frame),TEST_OP=OP,TEST_CAND=CAND,TEST_MODE=mode,TEST_BRANCH=branch,TEST_FAIL=failure)
            stub=r'''
trace() { printf '%s\n' "$*" >> "$TEST_LOG"; }
shared_apply_has_record_service() { return 1; }
extra_resources_block_pending_start_service() { trace "resource gate"; [ "$TEST_FAIL" != resources ]; }
shared_apply_workspace() { printf '%s\n' "$TEST_ROOT"; }
shared_apply_json_field() { jq -er "$1"; }
preflight_shared_apply_journal() {
 trace "gate $*"
 case "$1" in
 common-bound-list-stopped-stage) [ "$TEST_BRANCH" = stopped ] ;;
 common-bound-list-running-stage) [ "$TEST_BRANCH" = running ] ;;
 common-bound-stopped-found-start) [ "$TEST_FAIL" != gate ] || return 69; printf '%s\n' bound-stopped-found-start=qualified ;;
 common-bound-stopped-execute) printf '%s\n' bound-stopped-schema=1 ;;
 common-bound-start) [ "$TEST_FAIL" != physical ] || return 69; printf '%s\n' bound-start=running ;;
 *) return 69 ;;
 esac
}
shared_apply_build_service() { trace "build $*"; _shared_prepare_receipt="prepared-id=$TEST_OP"; _shared_build_receipt="$_shared_prepare_receipt"; HOSTLIST_MODE=list; TRAFFIC_ARGS='fixture'; }
shared_apply_bundle_service() { trace "seal $*"; [ "$TEST_FAIL" != seal ]; }
shared_apply_original_source_gate() { trace "source $*"; [ "$TEST_FAIL" != source ]; }
shared_apply_native_config() {
 trace "config $*"
 case "$1" in
 preflight) printf '{"enabled":"%s","candidate":"%s"}\n' "$TEST_MODE" "$TEST_CAND" ;;
 found-bound-save) cat > "$TEST_FRAME"; [ "$TEST_FAIL" != save ] || return 69; printf '{"result":"found-config-saved-nonterminal","snapshot":"%s","applied":false,"commit_authorized":false,"requires_review":false}\n' "$TEST_CAND" ;;
 found-bound-finish) [ "$TEST_FAIL" != finish ] || return 69; printf '{"result":"committed","mode":"%s"}\n' "$TEST_MODE" ;;
 saved) [ "$TEST_FAIL" != readback ] || return 69; printf '{"result":"committed","enabled":"%s","snapshot":"%s"}\n' "$TEST_MODE" "$TEST_CAND" ;;
 *) return 99 ;;
 esac
}
'''
            result=subprocess.run(['sh','-c',funcs+'\n'+stub+'\nshared_apply_run_service strategies encoded'],env=env,text=True,capture_output=True,timeout=10)
            calls=log.read_text().splitlines(); saves=[c for c in calls if c.startswith('config found-bound-save ')]; finishes=[c for c in calls if c.startswith('config found-bound-finish ')];
            if not change:
                self.assertEqual(result.returncode,0,result.stderr); self.assertFalse(saves); self.assertIn('source '+OP+' --bound-list-stopped-apply',calls); return
            if mode not in ('0','1'):
                self.assertEqual(result.returncode,69); self.assertFalse(saves); return
            expected_save='config found-bound-save '+OP+' strategies '+mode+(' --stopped-predecessor' if branch=='stopped' and mode=='1' else '')
            if failure in ('resources','gate','seal','source'): self.assertFalse(saves)
            else:
                self.assertEqual(saves,[expected_save]); self.assertEqual(frame.read_bytes(),b'S10C2B1_ORIGINAL_INPUT_V1\0fixture\0'+b'\0'*9+b'list\0\0\0')
            if failure in ('resources','gate','seal','source','save'): self.assertFalse(finishes)
            else: self.assertEqual(finishes,['config found-bound-finish '+OP+' strategies'])
            if failure:
                self.assertNotEqual(result.returncode,0); self.assertEqual(result.stdout,''); self.assertFalse(any(c.endswith('--bound-list-stopped-apply') or c.endswith('--bound-list-apply') for c in calls)); return
            self.assertEqual(result.returncode,0,result.stderr)
            prefix=('apply-decision='+('START' if branch=='stopped' else 'RESTART')+'\n') if mode=='1' else ''
            self.assertEqual(result.stdout,prefix+'applied-id='+OP+'\n')
    def test_public_stopped_on(self): self.scenario()
    def test_public_stopped_off(self): self.scenario(mode='0')
    def test_public_running(self): self.scenario(branch='running')
    def test_unchanged(self): self.scenario(change=False)
    def test_invalid_mode(self): self.scenario(mode='bad')
    def test_resources_failure(self): self.scenario(failure='resources')
    def test_gate_failure(self): self.scenario(failure='gate')
    def test_seal_failure(self): self.scenario(failure='seal')
    def test_source_failure(self): self.scenario(failure='source')
    def test_save_failure(self): self.scenario(failure='save')
    def test_finish_failure(self): self.scenario(failure='finish')
    def test_readback_failure(self): self.scenario(failure='readback')
    def test_physical_failure(self): self.scenario(failure='physical')
if __name__=='__main__': unittest.main(verbosity=2)
