#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify renderer worker caps, environment parsing, and one CPU probe per cap."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PROBE = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
using u32=uint32_t;
static unsigned host_cpus=0, probes=0;
static unsigned HostConcurrency() { ++probes; return host_cpus; }
/* OPTIONS */
int main(int argc, char** argv) {
    assert(argc==4);
    host_cpus=std::strtoul(argv[1],nullptr,10);
    const u32 pipeline=std::strtoul(argv[2],nullptr,10);
    const u32 texture=std::strtoul(argv[3],nullptr,10);
    for(unsigned i=0;i<8192;++i) {
        assert(PipelineWorkerCount()==pipeline);
        assert(PipelineWorkerCount()==pipeline);
        assert(TextureWorkerCount()==texture);
    }
    assert(probes==2);
}
"""

def main():
    cpp=Path(sys.argv[1]).read_text(encoding="utf-8")
    text=cpp[cpp.index("static u32 BoundedMemorySetting("):cpp.index("static bool FitsPredecodeBudget(")]
    assert cpp.count("= PipelineWorkerCount();")==2
    assert cpp.count("= TextureWorkerCount();")==1
    src=PROBE.replace("/* OPTIONS */",text.replace("std::thread::hardware_concurrency()", "HostConcurrency()"))
    cases=(
        (None,None,None,None), ("1","1",1,1), ("8","16",8,16),
        ("9","17",None,None), ("0","",None,None), ("+1","1 ",None,None),
        ("0002","0003",2,3), ("4294967296","4294967296",None,None),
        ("a","４",None,None), ("3",None,3,None), (None,"5",None,5),
    )
    with tempfile.TemporaryDirectory() as tmp:
        exe,path=Path(tmp)/"probe",Path(tmp)/"probe.cpp"
        path.write_text(src,encoding="utf-8")
        for flags in (["-O3"],["-O1","-fsanitize=address,undefined","-fno-pie","-no-pie"]):
            subprocess.run([os.getenv("CXX","g++"),"-std=c++20",*flags,str(path),"-o",str(exe)],check=True)
            for cpu in (0,1,2,4,8,16,32,128):
                for envp,envt,p,t in cases:
                    env=os.environ.copy()
                    for k,v in (("PIPELINE",envp),("TEXTURE",envt)):
                        key=f"KARTRECOMP_NATIVE_{k}_WORKERS"
                        if v is None:
                            env.pop(key,None)
                        else:
                            env[key]=v
                    subprocess.run([str(exe),str(cpu),str(p or max(1,min(8,cpu//2))),
                                    str(t or max(1,min(16,cpu)))],env=env,check=True)
    print("88 worker-cap configurations; 24,576 lookups require two CPU probes per process")

if __name__=="__main__":
    main()
