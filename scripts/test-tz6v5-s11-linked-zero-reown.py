#!/usr/bin/env python3
"""Local real-file regression for the EXACT private zero-cut reowner body.
Source is extracted from the installed candidate's AST; only FreeBSD kernel
FD9/P2a, sealed production manifests, epoch history and fstat are doubled.
"""
import ast
import contextlib
import hashlib
import json
import os
from pathlib import Path
import pwd
import stat
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/Zapret/backend'
sys.path.insert(0, str(SRC))
import auto_detect_post_drop as post
import auto_detect_epoch_receipts as epochmod
import auto_detect_fd as fdmod

source=(SRC/'auto_detect_post_drop.py').read_text()
outer=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='native_discard_linked_zero_cut_locked')
inside=next(node for node in ast.walk(outer) if isinstance(node,ast.FunctionDef) and node.name=='reown_drained_zero_cut')
code=compile(ast.fix_missing_locations(ast.Module(body=[inside],type_ignores=[])),str(SRC/'auto_detect_post_drop.py'),'exec')

class Reownership(unittest.TestCase):
    def setUp(self):
        if os.geteuid()!=0:
            self.skipTest('requires root real fchown, native FreeBSD qualification separate')
        self.tmp=tempfile.TemporaryDirectory(prefix='s11-zero-reown-')
        self.addCleanup(self.tmp.cleanup)
        t=Path(self.tmp.name)
        self.root=t/'producer'; self.root.mkdir()
        self.root.chmod(0o710)
        os.chown(self.root,0,65534)
        self.epochs=t/'epochs'; self.epochs.mkdir(mode=0o700)
        self.epochs.chmod(0o700)
        self.op='a'*32; self.candidate='b'*64
        self.folder=self.epochs/self.op; self.folder.mkdir(mode=0o700); self.folder.chmod(0o700)
        self.names=tuple(f'learning-{self.op}-{i}.txt' for i in (3,4))
        self.paths=tuple(self.root/n for n in ('inbox.txt','debug.log',*self.names))
        for i,p in enumerate(self.paths):
            p.write_bytes(b''); p.chmod(0o660)
            os.chown(p,0 if i==0 else 65534,65534)
        self.genuine_inodes=[p.stat().st_ino for p in self.paths]
        self.sources=tuple((i,'youtube',str(self.root/name)) for i,name in zip((3,4),self.names))
        self.producer=post.OriginalProducer(self.root,0,0,65534,65534,
            tuple((p.stat().st_dev,p.stat().st_ino,1) for p in self.paths),self.names)
        self.provenance={key:hashlib.sha256(key.encode()).hexdigest() for key in post.PROVENANCE_FIELDS}
        seed={**self.provenance,'schema':3,'kind':'original-fd9-learning-pretraffic-zero',
              'generation':self.op,'owner_candidate_sha256':self.candidate,
              'files':[dict(name=p.name,device=d,inode=i,nlink=l) for p,(d,i,l) in zip(self.paths,self.producer.identities)],
              'learning':[dict(native_number=n,hostlist=h,path=path,device=d,inode=i,
                       offset=0,prefix_sha256=hashlib.sha256(b'').hexdigest())
                       for (n,h,path),(d,i,l) in zip(self.sources,self.producer.identities[2:])],
              'ack_authorized':False}
        self.seed=self.folder/'pretraffic.json'
        self.seed.write_bytes((json.dumps(seed,sort_keys=True,separators=(',',':'))+'\n').encode())
        self.seed.chmod(0o600)
        self.record={'schema':1,'manifest':{'schema':2},'previous_manifest':{'schema':2},
                     'phase':'activating','detail':{'id':self.op,'candidate':self.candidate,'base':self.candidate,'page':'strategies','changed_fields':[]},
                     'previous':{'id':'c'*32,'candidate':self.candidate}}
        self.seen=0
        def attest(): self.seen+=1; return True
        self.globals=dict(ROOT=self.root,EPOCH_ROOT=self.epochs,folder=self.folder,seed=self.seed,
             names=self.names,engine=types.SimpleNamespace(pw_uid=65534,pw_gid=65534),
             queue=types.SimpleNamespace(),receipts=types.SimpleNamespace(),retired='d'*64,
             sources=self.sources,work=t/'work',record=self.record,
             OriginalProducer=post.OriginalProducer,PostDropRefused=post.PostDropRefused,
             match_zero_cut=post.match_zero_cut,_zero_cut_provenance=lambda *_:self.provenance,
             _verify_retired_history=lambda *args:None,_directory=epochmod._directory,
             _read=epochmod._read,FILE_MODE=post.FILE_MODE,FDState=fdmod.FDState,
             scope=attest,owner=attest,
             file_pin=lambda st:(st.st_dev,st.st_ino,st.st_nlink,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_uid,st.st_gid,st.st_mode),
             os=os,pwd=pwd,stat=stat,subprocess=__import__('subprocess'),json=json)
    def run_reown(self,fd_state=fdmod.FDState.DRAINED):
        env=self.globals.copy()
        exec(code,env)
        with patch.object(fdmod,'_command',lambda *a:'fstat-evidence'),patch.object(fdmod,'_all_rows',lambda *a,**kw:fd_state):
            env['reown_drained_zero_cut']()
    def check_no_mutation(self, uids):
        self.assertEqual([p.stat().st_uid for p in self.paths],uids)
        self.assertEqual([p.stat().st_ino for p in self.paths],self.genuine_inodes)
    def test_empty_nobody_files_reown_exact_inodes(self):
        self.run_reown()
        self.check_no_mutation([0,0,0,0])
        self.assertEqual([p.stat().st_size for p in self.paths],[0]*4)
        self.assertTrue(self.seed.is_file())
        self.run_reown()  # idempotent under the same seed and unchanged zero cut
        self.check_no_mutation([0,0,0,0])
    def test_busy_fd_refuses_before_chown(self):
        with self.assertRaisesRegex(post.PostDropRefused,'fd_not_drained'):
            self.run_reown(fdmod.FDState.BUSY)
        self.check_no_mutation([0,65534,65534,65534])
    def test_unknown_fd_refuses_before_chown(self):
        with self.assertRaisesRegex(post.PostDropRefused,'fd_not_drained'):
            self.run_reown(fdmod.FDState.UNKNOWN)
        self.check_no_mutation([0,65534,65534,65534])
    def test_nonempty_n_refuses(self):
        self.paths[-1].write_bytes(b'preserve!')
        with self.assertRaisesRegex(post.PostDropRefused,'inode_not_empty'):
            self.run_reown()
        self.check_no_mutation([0,65534,65534,65534])
        self.assertEqual(self.paths[-1].read_bytes(),b'preserve!')
    def test_foreign_inode_refuses(self):
        p=self.paths[-1]; p.rename(p.with_suffix('.old')); p.write_bytes(b'');p.chmod(0o660);os.chown(p,65534,65534)
        with self.assertRaisesRegex(post.PostDropRefused,'inode_not_empty'):
            self.run_reown()
        self.assertEqual([p.stat().st_uid for p in self.paths],[0,65534,65534,65534])
    def test_foreign_seed_refuses(self):
        raw=json.loads(self.seed.read_bytes()); raw['witness_sha256']='0'*64
        self.seed.write_bytes((json.dumps(raw,sort_keys=True,separators=(',',':'))+'\n').encode())
        with self.assertRaisesRegex(post.PostDropRefused,'untrusted_seed'):
            self.run_reown()
        self.check_no_mutation([0,65534,65534,65534])

if __name__=='__main__':unittest.main()
