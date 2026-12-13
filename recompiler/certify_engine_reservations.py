#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict engine synthetic test: same-value, ABA, unrelated granule CLREX, retry and alignment faults."""
import argparse,hashlib,json,os,re,shutil,struct,subprocess,sys,tempfile,time
from pathlib import Path


def nso(name,words):
    text=struct.pack('<'+'I'*len(words),*words);ro,data=bytearray(256),bytearray(256)
    struct.pack_into('<7I',ro,0,0x30444f4d,0x1000,0,0,0,0,0)
    struct.pack_into('<8Q',data,0,5,0x1058,6,0x1040,10,1,11,24)
    h=bytearray(256);h[:4]=b'NSO0';h[0x40:0x60]=hashlib.sha256(name.encode()).digest()
    struct.pack_into('<4I',h,0x90,0x58,1,0x40,24);offset=len(h)
    for i,(va,seg) in enumerate(zip((0,0x1000,0x2000),(text,ro,data))):
        struct.pack_into('<4I',h,0x10+i*16,offset,va,len(seg),0)
        struct.pack_into('<I',h,0x60+i*4,len(seg));h[0xa0+i*32:0xc0+i*32]=hashlib.sha256(seg).digest();offset+=len(seg)
    return bytes(h)+text+ro+data


def metadata():
    h=bytearray(0x400);h[:4]=b'META';h[0xc],h[0xe],h[0xf]=7,0x2c,0
    struct.pack_into('<I',h,0x1c,0x100000);h[0x20:0x2e]=b'Original AOT\0\0'
    aci,acid=0x80,0x100;struct.pack_into('<4I',h,0x70,aci,0x80,acid,0x280)
    h[aci:aci+4]=b'ACI0';h[acid+0x200:acid+0x204]=b'ACID';tid=0x010000000000abcd
    struct.pack_into('<Q',h,aci+0x10,tid);struct.pack_into('<QQ',h,acid+0x210,tid,tid)
    struct.pack_into('<6I',h,aci+0x20,0x380,0x1c,0,0,0x60,4);struct.pack_into('<6I',h,acid+0x220,0x3a0,0x2c,0,0,0,0)
    struct.pack_into('<I',h,aci+0x60,0x030043f7);return bytes(h)


def adr(rd,pc,address):
    imm=(address-pc)&0x1fffff;return 0x10000000|((imm&3)<<29)|((imm>>2)<<5)|rd


def program():
    w=[0x14000002,0x1000,adr(1,8,0x2060),0x91010026,0xd2800122,0xd2800227];fix=[]
    def emit(*words):w.extend(words)
    def fail(op):fix.append((len(w),op));emit(op)
    def equal(reg,value):emit(0xf100001f|(value<<10)|(reg<<5));fail(0x54000001)
    for size in range(4):
        def str_(rt,rn=1):return 0x39000000|(size<<30)|(rn<<5)|rt
        def ldx(acq=False):return (0x085ffc00 if acq else 0x085f7c00)|(size<<30)|(1<<5)|3
        def stx(rel=False,rn=1):return (0x0800fc00 if rel else 0x08007c00)|(size<<30)|(4<<16)|(rn<<5)|7
        def ldar(rn=1):return 0x08dffc00|(size<<30)|(rn<<5)|5
        def stlr():return 0x089ffc00|(size<<30)|(1<<5)|2
        emit(str_(2),ldx());equal(3,9);emit(str_(2),stx());fail(0x34000004);emit(ldar());equal(5,9)
        emit(ldx(),str_(7),str_(2),stx());fail(0x34000004);emit(ldar());equal(5,9)
        emit(ldx(True),str_(7,6),stx(True));fail(0x35000004);emit(ldar());equal(5,17)
        emit(str_(2),ldx(True),stlr(),stx(True));fail(0x34000004);emit(ldar());equal(5,9)
        emit(ldx(),0xd5033f5f,stx());fail(0x34000004);emit(ldar());equal(5,9)
        # Both a successful store and a failed one consume the reservation.
        emit(ldx(),stx());equal(4,0);emit(stx(True));equal(4,1);emit(ldar());equal(5,17)
        emit(str_(2),ldx(True),str_(7),stx(True));equal(4,1);emit(stx());equal(4,1)
        emit(ldar());equal(5,17)
        # A store at a different address must fail without changing its target.
        emit(str_(2,6),ldx(),stx(rn=6));equal(4,1)
        emit(ldar(6));equal(5,9)
    success=len(w)*4;emit(0);failure=len(w);emit(1)
    for idx,op in fix:w[idx]=op|((failure-idx)<<5)
    return w,success


# Each fault terminates a fresh guest. A fallthrough reaches a different UDF.
ALIGNMENT = ((0x485ffc23, 8), (0x4804fc27, 9), (0x88dffc25, 10), (0x889ffc22, 11))


def verify(report, lines, success, word=0, operation=7):
    def require(condition, reason):
        if not condition:
            raise RuntimeError(reason)

    bases = re.findall(r'^\s*(0x[0-9a-fA-F]+)\s+main\s*$', report, re.M)
    require(len(bases) == 1, 'expected one main mapping')
    base = int(bases[0], 16)
    kind, address = (3, base + 0x2061) if word else (0, 0)
    expected = (f'pc={base + success:#x} word={word:#x} kind={kind} '
                f'op={operation} address={address:#x}')
    events = re.findall(r'SE1 guest process exception: thread=\d+ (.*)', lines)
    require(events == [expected], f'expected {expected}, got {events}')
    for marker in ('static -> JIT', 'JIT -> static', 'unresolved import traps'):
        values = re.findall(r'^\s*' + re.escape(marker) + r'\s*:\s*(\d+)\b', report, re.M)
        require(values == ['0'], f'{marker}: {values}')
    require(re.search(r'(?<![0-9])0 \(0 lookup miss, 0 unimplemented opcode\)', report)
            and 'no transitions - fully static' in report, 'incomplete static coverage')
    require(not re.search(r'^\s*threads killed with no JIT fallback\s*:\s*[1-9]', report, re.M),
            'guest thread killed')
    blocks = re.findall(r'^\s*static blocks executed\s*:\s*(\d+)', report, re.M)
    require(len(blocks) == 1 and int(blocks[0]) > 0, 'missing native execution')
    return int(blocks[0])


def run(a, engine, word=0, operation=7):
    if word:
        words, success = [0x14000002, 0x1000, adr(1, 8, 0x2061), word, 1], 12
    else:
        words, success = program()
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);exefs=root/'exefs';exefs.mkdir();romfs=root/'romfs';romfs.mkdir();bundle=root/'bundle';coverage=root/'coverage.txt'
        (exefs/'rtld').write_bytes(nso('rtld',[0x14000002,0x1000,adr(1,8,0x3000),0xd61f0020]));(exefs/'main').write_bytes(nso('main',words));(exefs/'main.npdm').write_bytes(metadata())
        subprocess.run([sys.executable,str(Path(__file__).with_name('build_bundle.py')),'--exefs',str(exefs),'--out',str(bundle),'--candidate','--engine-version',a.version,'--update','4.0.1','--expected-module','rtld','--expected-module','main','--guest-cpu','cortex-a57','--profile','n100','--candidate-system-events'],check=True,timeout=120,stdout=subprocess.DEVNULL)
        shutil.copyfile(bundle/'module.candidate.json',bundle/'module.json') # synthetic only
        env={**os.environ,'KARTRECOMP_VERIFY_BOOT':'1','KARTRECOMP_NATIVE_GPU':'off','KARTRECOMP_APP_NAME':'kartrecomp','KARTRECOMP_DECRYPTED':'1','KARTRECOMP_ROMFS_DIR':str(romfs),'KARTRECOMP_NO_MODS':'1','SDL_VIDEODRIVER':'dummy','SDL_AUDIODRIVER':'dummy','SUYU_RECOMP_COVERAGE_PATH':str(coverage),'HOME':str(root),'XDG_DATA_HOME':str(root/'data'),'XDG_CONFIG_HOME':str(root/'config'),'XDG_CACHE_HOME':str(root/'cache')}
        log=root/'data/kartrecomp/log/suyu_log.txt'
        with (root/'stdout').open('w') as out:
            proc=subprocess.Popen([str(engine),'--module-dir',str(bundle),str(exefs/'main')],env=env,stdout=out,stderr=subprocess.STDOUT)
            try:
                end=time.monotonic()+30
                while time.monotonic()<end:
                    report=coverage.read_text() if coverage.exists() else '';lines=log.read_text(errors='replace') if log.exists() else ''
                    if '=== END RECOMP EXECUTION COVERAGE ===' in report and 'SE1 guest process exception:' in lines:break
                    if proc.poll() is not None:raise RuntimeError('engine exited: '+(root/'stdout').read_text()[-3000:])
                    time.sleep(.1)
                else:raise RuntimeError('no terminal report: '+lines[-3000:])
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        return verify(report, lines, success, word, operation)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--engine',type=Path,required=True);p.add_argument('--version',required=True);a=p.parse_args();engine=a.engine.resolve()
    blocks = run(a, engine)
    faults = [run(a, engine, word, op) for word, op in ALIGNMENT]
    print(json.dumps(dict(widths=[8, 16, 32, 64], scenarios_per_width=8,
                          native_blocks=blocks, alignment_fault_blocks=faults,
                          zero_fallback=True, scope='strict CPU backend, synthetic guest, GPU disabled')))


if __name__ == '__main__':
    main()
