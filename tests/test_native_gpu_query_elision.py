#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the renderer's frame query commands against a recording driver."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

MAIN = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <random>
#include <vector>
using u64=uint64_t;
constexpr int VK_SUCCESS=0, VK_QUERY_RESULT_64_BIT=1, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT=2;
#define LOG_INFO(...) ((void)0)
struct Driver {
    std::array<unsigned,2> slots{};
    std::vector<unsigned> calls;
    size_t reads=0;
    std::array<u64,4> sample{10,11,12,13};
    void vkCmdResetQueryPool(int, int pool, unsigned first, unsigned count) {
        assert(pool && count==4); slots[first/4]=0; calls.push_back(first+8);
    }
    void vkCmdWriteTimestamp(int,int,int pool,unsigned idx) {
        assert(pool && slots[idx/4]==idx%4);
        ++slots[idx/4]; calls.push_back(idx);
    }
    int vkGetQueryPoolResults(int,int pool,unsigned idx,unsigned count,
                              size_t size,u64* out,size_t stride,int flags) {
        assert(pool && count==4 && size==32 && stride==8 && flags==VK_QUERY_RESULT_64_BIT);
        assert(slots[idx/4]==4); ++reads;
        for(unsigned i=0;i<4;++i) out[i]=sample[i];
        return VK_SUCCESS;
    }
};
struct Renderer {
    Driver vk;
    int cmd=1,device=1,gpu_queries=1;
    bool hud_cmd=false,gpu_ts_upscale=false;
    unsigned flight=0;
    struct Flight { bool ts_pending=false; } flights[2];
    u64 timestamp_mask=~u64{0};
    double timestamp_period=50,gpu_ms_sum[3]{};
    unsigned gpu_ms_count=0;
    /* COLLECT */
    void start() { /* START */ }
    void upscale() { /* FIRST */ /* SECOND */ }
    void end() { /* END */ }
};
int main() {
    for(int pool : {0,1}) {
        Renderer r; r.gpu_queries=pool;
        std::mt19937 rand(173);
        size_t complete=0,reads=0;
        for(unsigned i=0;i<32768;++i) {
            r.flight=i%2;
            const bool previous=r.flights[r.flight].ts_pending;
            r.CollectGpuTiming();
            assert(!r.flights[r.flight].ts_pending);
            reads+=previous;
            assert(r.vk.reads==reads);
            r.hud_cmd=rand()%3!=0;
            const bool produced=r.hud_cmd && rand()%3!=0;
            r.vk.calls.clear();
            r.start();
            if(produced) r.upscale();
            r.end();
            assert(r.flights[r.flight].ts_pending==bool(pool && produced));
            const unsigned base=r.flight*4;
            std::vector<unsigned> expected;
            if(pool && r.hud_cmd) expected={base+8,base};
            if(pool && produced) {
                expected.insert(expected.end(),{base+1,base+2,base+3});
                ++complete;
            }
            assert(r.vk.calls==expected);
        }
        for(r.flight=0;r.flight<2;++r.flight) r.CollectGpuTiming();
        assert(r.vk.reads==complete);
    }
    for (unsigned bits=36;bits<=64;++bits) {
        const auto timestamp_valid_bits=bits;
        u64 timestamp_mask=0;
        /* MASK */
        assert(timestamp_mask==(~u64{0}>>(64-bits)));
        for (unsigned phase=0;phase<3;++phase) {
            Renderer r;
            r.timestamp_mask=timestamp_mask;
            const u64 start=r.timestamp_mask-10*phase-5;
            for (unsigned i=0;i<4;++i) r.vk.sample[i]=(start+10*i)&r.timestamp_mask;
            r.vk.slots[0]=4;
            r.flights[0].ts_pending=true;
            r.CollectGpuTiming();
            const double expected=10*(r.timestamp_period*1e-6);
            assert(r.gpu_ms_count==1 && r.vk.reads==1);
            for (const double ms:r.gpu_ms_sum) assert(ms==expected);
        }
    }
    std::cout<<"87 wrapped frame samples, widths 36–64 bits; 65,536 synthetic frames: 3 -> 0 query commands without an upscale point; "
             <<"all completed samples retain reset, four writes, and one read\n";
}
"""

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("renderer",type=Path)
    p.add_argument("--sanitize",action="store_true")
    args=p.parse_args()
    text=args.renderer.read_text(encoding="utf-8")
    def section(start,end):
        return text.split(start,1)[1].split(end,1)[0]
    col="    void CollectGpuTiming() {"+section("    void CollectGpuTiming() {","    void CollectMvTiming()")
    start=section("        BeginFrameScale(frame);\n","        if (!dummies_cleared)")
    upscale=section("        frame_upscaled = true;\n","        if (++hook_runs")
    first=upscale.split("        MemoryBarrier();",1)[0]
    second=upscale.split("        CaptureHdrClean(up);\n",1)[1]
    end="        if (gpu_ts_upscale) {"+section("        if (gpu_ts_upscale) {","        vk.vkEndCommandBuffer(cmd);")
    assert text.count("BeginFrameScale(frame);")==1
    assert text.count("RunUpscalePoint(c);")==1
    assert text.rfind("if (hud_cmd && &c == hud_cmd && !post_phase)",0,text.index("RunUpscalePoint(c);"))>=0
    assert text.index("CollectGpuTiming();",text.index("        flight = next_flight;"))<text.index("BeginFrameScale(frame);")
    mask="timestamp_mask = "+section("timestamp_mask = ",";")+";"
    out=MAIN.replace("/* MASK */",mask)
    for name,code in {"COLLECT":col,"START":start,"FIRST":first,"SECOND":second,"END":end}.items():
        out=out.replace("/* "+name+" */",code)
    flags=["-O1","-fsanitize=address,undefined","-fno-pie","-no-pie"] if args.sanitize else ["-O3"]
    with tempfile.TemporaryDirectory() as tmp:
        cpp,exe=Path(tmp)/"test.cpp",Path(tmp)/"test"
        cpp.write_text(out,encoding="utf-8")
        subprocess.run([os.getenv("CXX","g++"),"-std=c++20","-Wall","-Wextra","-Werror",*flags,str(cpp),"-o",str(exe)],check=True)
        subprocess.run([str(exe)],check=True)

if __name__=="__main__":
    main()
