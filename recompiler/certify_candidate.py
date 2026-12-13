#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify trusted local, full-text SE1 ABI6 candidates with a native host.
This is coverage, handshake, control transfer and event-transport evidence,
not a Horizon/device backend certificate or authorization to launch the title.
Private game bytes, native code, addresses and raw audits stay local.
"""
import argparse
from collections import Counter
import ctypes as C
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
from build_bundle import NAMES, digest, read_module
from certify_indirect import full_entry_record, raw_transfers
from flow_decode import HOSTED_SYSTEM_OPS, known_fallthrough
from phase9_evidence import exception_encoding
from inspect_image import ImageError, U64, parse, require
from relocate import plan, align
from run_bundle import Context, P, U64T, bind, validate_layout
from production_manifest import render_manifest
import linked_atomics

EXPORTS=('recomp_image_abi','recomp_image_features','recomp_image_entry',
         'kart_aot_experimental_verify_v1','recomp_image_guard_gen_v1',
         'recomp_image_fastmem_v1','recomp_image_guard_v2','recomp_image_set_base',
         'recomp_image_lookup','recomp_image_run_slice','recomp_image_cntpct_v1',
         'recomp_image_guest_ctr_v1','recomp_image_system_events_v1')
class Exports(C.Structure):
    _fields_=[(n,P) for n in EXPORTS]
class Module(C.Structure):
    _fields_=[('slot',C.c_uint),('base',U64T),('size',U64T),('text_offset',U64T),
              ('text_size',U64T),('entry',U64T),('text',P),('exports',Exports)]
class Fault(C.Structure):
    _fields_=[('kind',C.c_uint),('op',C.c_uint),('pc',U64T),('word',C.c_uint32),('address',U64T)]


def read_json(path,limit=1<<30):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<=limit,'invalid report file')
    return json.loads(path.read_text())


def open_candidate(exefs,bundle,expected):
    """Validate every identity before dlopen. Hashes bind local inputs, not trust."""
    manifest=read_json(bundle/'bundle.candidate.json',1<<20)
    require(manifest.get('format')=='kart-production-candidate-aot-1' and
            manifest.get('guest_context_abi')==6 and manifest.get('candidate_system_events') is True and
            manifest.get('guest_cpu')=='cortex-a57' and manifest.get('full_text_candidates') is True and
            manifest.get('engine_compatible') is False and manifest.get('coverage_complete') is False,
            'wrong full-text SE1 candidate manifest')
    require(not (bundle/'module.json').exists() and not (bundle/'module.pending.json').exists(),
            'unexpected production acceptance stamp')
    records=manifest['modules'];names=tuple(r['name'] for r in records)
    require(names==tuple(expected)==tuple(n for n in NAMES if (exefs/n).exists() or (exefs/n).is_symlink()),'inventory mismatch')
    preview=bundle/'module.candidate.json';preview_doc=read_json(preview,1<<20)
    require(preview.read_bytes()==render_manifest(preview_doc['engineVersion'],preview_doc['update'],names,names)
            and digest(preview)==manifest['candidate_manifest_sha256'],'candidate preview mismatch')
    images=[];paths=[]
    for r in records:
        name=r['name'];raw=read_module(exefs/name);im=parse(raw)
        require(im.kind=='NSO0' and hashlib.sha256(raw).hexdigest()==r['input_sha256'] and im.entry==r['entry'],'original input mismatch')
        filename='recompiled_'+('image' if name=='main' else name)+'.so'
        require(r['filename']==filename,'native filename mismatch')
        path=bundle/filename
        for p,k in ((path,'native_sha256'),(bundle/name/'image.c','source_sha256'),
                    (bundle/name/'aot_context.h','context_sha256'),(bundle/name/'image.json','metadata_sha256')):
            require(p.is_file() and not p.is_symlink() and digest(p)==r[k],'candidate artifact hash mismatch')
        metadata=read_json(bundle/name/'image.json')
        full=full_entry_record(im)
        require(metadata.get('native_entry_map')==full and r['translated']==full['supported'] and
                metadata.get('translated')==full['supported'],'incomplete native text bitmap')
        images.append((name,im));paths.append(path)
    mappings,_,_,writes=plan(images)
    require(manifest.get('relocation_preflight',{}).get('writes')==len(writes),'relocation inventory mismatch')
    return manifest,mappings,paths,len(writes)


class NativeSession:
    def __init__(self,mappings,paths,features,host_path):
        self.libs=[];self.buffers=[];modules=[];self.handle=None
        self.host=C.CDLL(str(host_path));self.expected=0
        self.retire=bind(self.host,'kart_candidate_cert_retire_v1',None,[P])
        self.run=bind(self.host,'kart_candidate_cert_run_v1',C.c_uint,[P,C.POINTER(Context),C.POINTER(Fault)])
        self.lookup=bind(self.host,'kart_candidate_cert_lookup_v1',C.c_uint,[P,U64T])
        for m,path in zip(mappings,paths):
            lib=C.CDLL(str(path),mode=C.RTLD_LOCAL);validate_layout(lib);self.libs.append(lib)
            code=[s for s in m.image.segments if 'x' in s.flags]
            require(len(code)==1,'expected one executable segment');seg=code[0]
            buf=C.create_string_buffer(seg.data);self.buffers.append(buf)
            exports=Exports(*(C.cast(getattr(lib,n),P).value if hasattr(lib,n) else None for n in EXPORTS))
            slot=NAMES.index(m.name);self.expected|=1<<slot
            modules.append(Module(slot,m.bias,align(max(s.va+s.memsz for s in m.image.segments)),
                                  seg.va,len(seg.data),m.image.entry,C.addressof(buf),exports))
        array=(Module*len(modules))(*modules);status=C.c_uint()
        setup=bind(self.host,'kart_candidate_cert_prepare_v1',P,[C.POINTER(Module),C.c_size_t,C.c_uint,C.c_uint,C.POINTER(C.c_uint)])
        self.handle=setup(array,len(array),self.expected,features,C.byref(status))
        require(bool(self.handle),f'native candidate negotiation failed (stage {status.value})')
    def __enter__(self):return self
    def __exit__(self,*args):
        if self.handle:self.retire(self.handle);self.handle=None
    def execute(self,ctx):
        fault=Fault();status=self.run(self.handle,C.byref(ctx),C.byref(fault));return status,fault


def state(pc,budget=1):
    c=Context();c.pc=pc;c.pending_svc=U64;c.chain_budget=budget
    for r in range(32):c.x[r]=0x1234000000000000+r
    c.n=1;c.c=1;c.fpsr=0x10;return c


def alignment_form(word):
    """Independent raw encoding inventory; no translator decoder dependency."""
    scalar=word&0x3ffffc00
    store=word&0x3fe0fc00
    pair_load=word&0xbfff8000
    pair_store=word&0xbfe08000
    rt,rn,rt2,rs=word&31,(word>>5)&31,(word>>10)&31,(word>>16)&31
    size=1<<(word>>30)
    if scalar in (0x085f7c00,0x085ffc00):return 8,size,rn
    if scalar==0x08dffc00:return 10,size,rn
    if scalar==0x089ffc00:return 11,size,rn
    if store in (0x08007c00,0x0800fc00) and (rs==31 or rs not in (rt,rn)):
        return 9,size,rn
    if pair_load in (0x887f0000,0x887f8000) and rt!=rt2:
        return 8,8<<((word>>30)&1),rn
    if pair_store in (0x88200000,0x88208000) and (rs==31 or rs not in (rt,rt2,rn)):
        return 9,8<<((word>>30)&1),rn
    return None


def verify(session,mappings):
    probe = bind(session.host, 'kart_candidate_cert_atomic_v1', C.c_uint,
                 [P, C.POINTER(Context), C.POINTER(Fault), C.POINTER(linked_atomics.Probe)])
    def run_probe(ctx, fault, cell):
        return probe(session.handle, ctx, fault, cell)
    results=[];targets=[0,1,U64];choices=[]
    for m in mappings:
        seg=next(s for s in m.image.segments if 'x' in s.flags)
        targets.extend((m.bias+seg.va,m.bias+seg.va+len(seg.data)-4,m.bias+seg.va+1))
    targets=tuple(dict.fromkeys(targets))
    for m in mappings:
        atomic_sites = atomic_cases = 0
        counts=Counter();cases=0;direct=0;events=Counter();alignment=Counter();faults=0;br=blr=ret=None
        seg=next(s for s in m.image.segments if 'x' in s.flags)
        begin=m.bias+seg.va;end=begin+len(seg.data)
        for pc in (begin,end-4):require(session.lookup(session.handle,pc)==1,'registry entry missing')
        # Each module's every aligned entry was already checked in native C++
        # before its publication. Check all raw indirect transfers independently.
        for off,op,rn in raw_transfers(m.image):
            pc=m.bias+off;counts[op]+=1
            if br is None and op=='BR' and rn not in (30,31):br=(pc,rn)
            if blr is None and op=='BLR' and rn!=31:blr=(pc,rn)
            if ret is None and op=='RET' and rn==30:ret=pc
            for target in targets:
                c=state(pc)
                if rn!=31:c.x[rn]=target
                expected=Context.from_buffer_copy(c);expected.pc=target if rn!=31 else 0;expected.chain_budget=0
                if op=='BLR':expected.x[30]=pc+4
                status,_=session.execute(c);require(status==0 and bytes(c)==bytes(expected),'native indirect mismatch');cases+=1
        choices.append((br,blr,ret))
        for i,(word,) in enumerate(struct.iter_unpack('<I',seg.data)):
            pc=begin+4*i;major=word>>26
            if major in (5,0x25):
                imm=word&0x3ffffff
                if imm&(1<<25):imm-=1<<26
                c=state(pc);expected=Context.from_buffer_copy(c);expected.pc=(pc+4*imm)&U64;expected.chain_budget=0
                if major==0x25:expected.x[30]=pc+4
                status,_=session.execute(c);require(status==0 and bytes(c)==bytes(expected),'native direct mismatch');direct+=1
            if (word & 0x3f000000) == 0x08000000 or word >> 16 == 0xd503:
                checked = linked_atomics.check(run_probe, state, Fault, pc, word)
                atomic_sites += int(bool(checked))
                atomic_cases += checked
            form=alignment_form(word)
            if form and form[1]>1:
                op,size,rn=form
                # Fault on mapped immutable text, deliberately offset one byte.
                # No ordinary or exclusive memory callback may be reached.
                address=begin+1
                require(address&(size-1),'alignment fixture address unexpectedly aligned')
                c=state(pc);c.x[rn]=address
                expected=Context.from_buffer_copy(c);expected.chain_budget=0;expected.halted=5
                status,fault=session.execute(c)
                require(status==2 and bytes(c)==bytes(expected) and
                    (fault.kind,fault.op,fault.pc,fault.word,fault.address)==(3,op,pc,word,address),
                    'native alignment fault mismatch')
                alignment[str(op)]+=1
            name=known_fallthrough(word)
            op=HOSTED_SYSTEM_OPS.get(name,0)
            if not op and exception_encoding(word,'cortex-a57'):op=7
            if not op:continue
            c=state(pc);rn=word&31;address=0
            if 4<=op<=6:
                if rn!=31:c.x[rn]=begin;address=begin
            expected=Context.from_buffer_copy(c);expected.chain_budget=0
            if op==7 or (4<=op<=6 and not address):expected.halted=5
            else:expected.pc+=4
            status,fault=session.execute(c);require(bytes(c)==bytes(expected),'native SE1 state mismatch')
            if expected.halted:
                require(status==2 and (fault.kind,fault.op,fault.pc,fault.word,fault.address)==(0 if op==7 else 1,op,pc,word,address),'native SE1 fault mismatch')
                faults+=op==7
            else:require(status==0,'native SE1 retirement mismatch')
            events['undefined' if op==7 else name]+=1
            if 4<=op<=6 and rn!=31:
                c=state(pc);c.x[rn]=U64;expected=Context.from_buffer_copy(c);expected.chain_budget=0;expected.halted=5
                status,f=session.execute(c);require(status==2 and bytes(c)==bytes(expected) and
                    (f.kind,f.op,f.pc,f.word,f.address)==(1,op,pc,word,U64),'native SE1 translation fault mismatch')
        results.append(dict(module=m.name,entries=len(seg.data)//4,direct_sites=direct,
                    atomic_sites=atomic_sites,atomic_cases=atomic_cases,
                    indirect_sites=dict(counts),indirect_cases=cases,events=dict(events),
                    alignment_events=dict(alignment),undefined_events=faults))
    cross=miss=0;return_pc=0x7ffffffffc
    for br,blr,_ in choices:
        for src,call in ((br,False),(blr,True)):
            if src is None:continue
            pc,rn=src
            for _,_,dest in choices:
                if dest is None:continue
                c=state(pc,2);c.x[30]=return_pc;c.x[rn]=dest
                expected=Context.from_buffer_copy(c);expected.pc=pc+4 if call else return_pc;expected.chain_budget=0
                if call:expected.x[30]=pc+4
                status,_=session.execute(c);require(status==0 and bytes(c)==bytes(expected),'native cross-module mismatch');cross+=1
            for dest in (0,1,U64):
                c=state(pc,2);c.x[rn]=dest;status,_=session.execute(c)
                require(status==1 and c.pc==dest and c.chain_budget==1 and not c.halted,'native invalid target accepted');miss+=1
    return dict(modules=results,entries=sum(m['entries'] for m in results),
                cross_module=cross,invalid_targets=miss,production_ready=False,
                scope='native ABI6 full-text coverage, control transfers and single-cell atomic callbacks and SE1 event/alignment transport; not Horizon delivery')


def certify(exefs,bundle,expected,cxx='c++'):
    manifest,mappings,paths,writes=open_candidate(Path(exefs),Path(bundle),expected)
    with tempfile.TemporaryDirectory() as tmp:
        host=Path(tmp)/'host.so';source=Path(__file__).with_name('candidate_cert_host.cpp')
        subprocess.run([cxx,'-std=c++20','-O2','-Wall','-Wextra','-Werror','-shared','-fPIC','-fvisibility=hidden',str(source),'-o',str(host)],check=True,timeout=120)
        with NativeSession(mappings,paths,manifest['required_features'],host) as session:result=verify(session,mappings)
    return dict(**result,relocation_writes=writes,required_features=manifest['required_features'])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--exefs',type=Path,required=True);p.add_argument('--bundle',type=Path,required=True)
    p.add_argument('--expected-module',action='append',required=True);p.add_argument('--cxx',default='c++');a=p.parse_args()
    try:print(json.dumps(certify(a.exefs,a.bundle,a.expected_module,a.cxx),sort_keys=True))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError) as exc:p.exit(2,f'candidate certification: {exc}\n')
if __name__=='__main__':main()
