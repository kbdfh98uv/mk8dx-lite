#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise every unique scalar exclusive/ordered word in local original NSOs.

Independent bit-mask inventory, actual generated ABI6 C, deterministic memory
fixture. No private words, addresses or code are included in the report.
This does not certify production memory ordering or device coherence.
"""
import argparse
from collections import Counter
import ctypes as C
import json
from pathlib import Path
import shutil
import struct
import tempfile
from linked_atomics import form
from build_bundle import NAMES, read_module
from inspect_image import parse, require
from emit_c import generate
from test_emit_c import Context, U64, image
from test_native_performance import compile_source

MASK = (1 << 64) - 1
BASE = 0x10000
ADDRESS = 0x20000
LOAD = C.CFUNCTYPE(U64, C.c_void_p, U64, C.c_uint32)
STORE = C.CFUNCTYPE(None, C.c_void_p, U64, C.c_uint32, U64)
EXSTORE = C.CFUNCTYPE(C.c_uint32, C.c_void_p, U64, C.c_uint32, U64)
CLEAR = C.CFUNCTYPE(None, C.c_void_p)
EVENT = C.CFUNCTYPE(C.c_uint, C.c_void_p, C.c_uint, U64, C.c_uint32, U64)


def inventory(exefs):
    words, counts = set(), {}
    for name in NAMES:
        path = Path(exefs) / name
        if not path.is_file(): continue
        im = parse(read_module(path)); require(im.kind == 'NSO0','expected NSO')
        count = Counter()
        for seg in im.segments:
            if 'x' not in seg.flags: continue
            for w, in struct.iter_unpack('<I', seg.data):
                f = form(w)
                if f: words.add(w); count[f[0]] += 1
        counts[name] = dict(count)
    return words, counts


class Host(C.Structure):
    _fields_ = [('user',C.c_void_p),('load',LOAD),('store',STORE),
                ('excl_load',LOAD),('excl_store',EXSTORE),('clear_excl',CLEAR)]


def exercise(words, compilers=('gcc','clang')):
    words = sorted(set(words)); require(bool(words),'no forms')
    body = [item for w in words for item in (w, 0xd65f03c0)]
    code, _ = generate(image(body), roots=list(range(0, len(body)*4,8)),
                       production_candidate=True, guest_cpu='cortex-a57', local_chains=True,
                       candidate_system_events=True)
    result = {}
    for cc in compilers:
        require(bool(shutil.which(cc)), 'missing requested compiler')
        with tempfile.TemporaryDirectory() as tmp:
            lib = compile_source(Path(tmp), cc, code, 'atomic.so')
            guard = lib.recomp_image_guard_gen_v1
            guard.argtypes = [C.c_uint32,C.POINTER(U64),C.POINTER(U64),C.POINTER(C.POINTER(U64))]
            guard.restype = C.POINTER(C.c_uint32)
            lo,end = U64(),U64(); ptr = C.POINTER(U64)()
            generation = guard(2,C.byref(lo),C.byref(end),C.byref(ptr))
            assert generation
            lib.recomp_image_fastmem_v1.argtypes = [C.c_uint32,C.c_uint32,U64,C.c_uint32,C.c_uint32]
            assert lib.recomp_image_fastmem_v1(12,5,MASK-3,872,880)
            assert lib.recomp_image_guard_v2(2) == 2
            lib.recomp_image_set_base(BASE);generation[0]=1
            calls=[]; mode='ok'; memory=0; current=None
            @EVENT
            def event(_,op,pc,word,addr):
                calls.append(('event',op,pc,word,addr))
                return 2
            if any(form(w)[1]>1 for w in words):
                lib.recomp_image_system_events_v1.argtypes = [C.c_uint,EVENT]
                assert lib.recomp_image_system_events_v1(1,event)
            @LOAD
            def load(_,addr,size):
                if not size:
                    if addr < BASE or addr >= BASE+4*len(body) or addr&3: return 0
                    return (1<<32)|body[(addr-BASE)//4]
                calls.append(('load',addr,size))
                if mode=='fault':current.halted=5
                return memory
            @LOAD
            def exload(_,addr,size):
                calls.append(('exload',addr,size))
                if mode=='fault':current.halted=5
                return memory
            @STORE
            def store(_,addr,size,value):
                nonlocal memory
                calls.append(('store',addr,size,value&((1<<(8*size))-1)))
                if mode=='fault':current.halted=5;return
                memory=value&((1<<(8*size))-1)
            @EXSTORE
            def exstore(_,addr,size,value):
                nonlocal memory
                calls.append(('exstore',addr,size,value&((1<<(8*size))-1)))
                if mode=='fault':current.halted=5;return 1
                if mode=='lost':return 1
                memory=value&((1<<(8*size))-1);return 0
            @CLEAR
            def clear(_):
                calls.append(('clear',))
                if mode=='fault':current.halted=5
            host=Host(None,load,store,exload,exstore,clear)
            n=0
            for i,w in enumerate(words):
                op,size,rt,rn,rs=form(w)
                variants=['ok','fault'] if op!='DMB' else ['ok']
                if op in ('STXR','STLXR'):variants+=['lost']
                if size>1:variants+=['misaligned']
                for mode in variants:
                    c=Context();current=c;calls.clear()
                    for k in range(32):c.x[k]=(0x91abcdef12345678+k*0x111111111111111)&MASK
                    c.pc=BASE+i*8;c.chain_budget=1;c.pending_svc=MASK;c.host_mem=C.addressof(host)
                    c.n=1;c.z=1;c.fpsr=0x8000010;c.fpcr=0x400000
                    if size:c.x[rn]=ADDRESS+int(mode=='misaligned')
                    memory=0xfedcba9876543210; initial=memory
                    want=Context.from_buffer_copy(bytes(c));want.chain_budget=0
                    expected=[]; want_memory=initial
                    if mode=='misaligned':
                        want.halted=5
                        event_op=10 if op=='LDAR' else 11 if op=='STLR' else 8 if op in ('LDXR','LDAXR') else 9
                        expected=[('event',event_op,c.pc,w,ADDRESS+1)]
                    else:
                        if op in ('LDAR','LDXR','LDAXR'):
                            expected=[('load' if op=='LDAR' else 'exload',ADDRESS,size)]
                            if rt!=31 and mode!='fault':want.x[rt]=initial&((1<<(8*size))-1)
                        elif op in ('STLR','STXR','STLXR'):
                            value=(0 if rt==31 else c.x[rt])&((1<<(8*size))-1)
                            expected=[('store' if op=='STLR' else 'exstore',ADDRESS,size,value)]
                            if mode=='ok':want_memory=value
                            if op!='STLR' and rs!=31 and mode!='fault':want.x[rs]=int(mode=='lost')
                        elif op=='CLREX':expected=[('clear',)]
                        if mode=='fault':want.halted=5
                        else:want.pc+=4
                    lib.recomp_image_run_slice(C.byref(c))
                    assert bytes(c)==bytes(want), (op,size,mode,'state mismatch')
                    assert calls==expected, (op,size,mode,'callback mismatch')
                    assert memory==want_memory, (op,size,mode,'memory mismatch')
                    n+=1
            result[cc]=n
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--exefs',required=True,type=Path)
    p.add_argument('--cc',action='append',choices=('gcc','clang'));args=p.parse_args()
    words,counts=inventory(args.exefs)
    report={'modules':counts,'unique_forms':len(words),'cases':exercise(words,args.cc or ('gcc','clang')),
            'scope':'generated ABI6/SE1 scalar exclusive/ordered forms with synthetic callback memory and precise alignment events; not a production backend certificate'}
    print(json.dumps(report,sort_keys=True))

if __name__=='__main__':main()
