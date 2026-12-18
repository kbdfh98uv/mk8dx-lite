#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fault-inject timestamp pool creation without requiring a physical driver."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

TEMPLATE = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <limits>
using u32=uint32_t;
using u64=uint64_t;
using VkQueryPool=int;
constexpr int VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO=1, VK_QUERY_TYPE_TIMESTAMP=2;
constexpr int VK_SUCCESS=0, VK_NULL_HANDLE=0, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT=4;
constexpr int VK_QUERY_RESULT_64_BIT=8;
#define LOG_INFO(...) ((void)0)
struct VkQueryPoolCreateInfo { int structure; int queryType=0; u32 queryCount=0; };
struct Driver {
    bool fail=false;
    u64 sample_mask=~u64{0};
    unsigned creates=0, resets=0, writes=0, reads=0;
    std::array<unsigned,2> next{};
    int vkCreateQueryPool(int, const VkQueryPoolCreateInfo* info, void*, VkQueryPool* pool) {
        assert(info->queryType==VK_QUERY_TYPE_TIMESTAMP && (info->queryCount==4 || info->queryCount==8));
        ++creates; *pool=fail ? 99 : 42; return fail ? -1 : VK_SUCCESS;
    }
    void vkCmdResetQueryPool(int, VkQueryPool pool, unsigned i, unsigned n) {
        assert(pool==42 && (i==0 || i==2) && n==2); ++resets; next[i/2]=0;
    }
    void vkCmdWriteTimestamp(int,int,VkQueryPool pool,unsigned i) {
        assert(pool==42 && next[i/2]++==i%2); ++writes;
    }
    int vkGetQueryPoolResults(int,VkQueryPool pool,unsigned i,unsigned count,size_t n,
                              u64* out,size_t stride,int flags) {
        assert(pool==42 && next[i/2]==2 && count==2 && n==16 && stride==8 && flags==VK_QUERY_RESULT_64_BIT);
        ++reads; out[0]=sample_mask-4; out[1]=5; return VK_SUCCESS;
    }
};
struct Probe {
    Driver vk;
    int device=1, cmd=1;
    u32 timestamp_valid_bits=0, flight=0, dispatches=0, mv_ms_count=0;
    u64 timestamp_mask=0;
    float timestamp_period=1;
    double mv_ms_sum=0;
    VkQueryPool mv_queries=0;
    struct Flight { bool mv_pending=false; } flights[2];
    /* CREATE */
    /* COLLECT */
    void MotionPass() {
        /* START */
        ++dispatches;
        /* END */
    }
};
int main() {
    constexpr unsigned frames=16384;
    for (u32 bits:{0u,36u,64u}) for (float period:{0.0f,1.0f,std::numeric_limits<float>::quiet_NaN()})
    for (bool fail:{false,true}) {
        Probe p; p.timestamp_valid_bits=bits; p.timestamp_period=period; p.vk.fail=fail;
        p.timestamp_mask=p.vk.sample_mask=bits ? ~u64{0}>>(64-bits) : 0;
        const bool supported=bits && period>0.0f, usable=supported && !fail;
        assert(p.CreateTimingPool(8)==(usable?42:0));
        p.mv_queries=p.CreateTimingPool(4);
        assert(p.vk.creates==(supported?2:0));
        for (u32 i=0;i<frames;++i) {
            p.flight=i%2; p.CollectMvTiming(); p.MotionPass();
            assert(p.flights[p.flight].mv_pending==usable);
        }
        for (p.flight=0;p.flight<2;++p.flight) p.CollectMvTiming();
        assert(p.dispatches==frames);
        assert(p.vk.resets==(usable?frames:0) && p.vk.writes==(usable?frames*2:0));
        assert(p.vk.reads==(usable?frames:0));
        assert(p.mv_ms_count==(usable?frames%600:0));
        if (usable) {
            const double expected=10*p.timestamp_period*1e-6*(frames%600);
            assert(p.mv_ms_sum>expected-1e-9 && p.mv_ms_sum<expected+1e-9);
        }
    }
    std::cout<<"294,912 synthetic motion passes: dispatch unaffected; no timing calls without a valid pool\n";
}
"""

def main():
    cpp = Path(sys.argv[1]).read_text()
    def section(start, end):
        return cpp[cpp.index(start):cpp.index(end, cpp.index(start))]
    assert 'timestamp_valid_bits = qprops[i].timestampValidBits;' in cpp
    assert 'gpu_queries = CreateTimingPool(4 * kFlights);' in cpp
    assert 'mv_queries = CreateTimingPool(2 * kFlights);' in cpp
    start = cpp.index('            vk.vkCmdResetQueryPool(cmd, mv_queries')
    end = cpp.index('            vk.vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, mv_queries, flight * 2 + 1);')
    def block(index):
        a = cpp.rindex('        if (mv_queries) {', 0, index)
        b = cpp.index('        }', index) + len('        }')
        assert b - a < 400
        return cpp[a:b]
    src = TEMPLATE.replace('/* CREATE */', section('    VkQueryPool CreateTimingPool(', '    bool InitMv()'))
    src = src.replace('/* COLLECT */', section('    void CollectMvTiming()', '    // -------' ))
    src = src.replace('/* START */', block(start)).replace('/* END */', block(end))
    with tempfile.TemporaryDirectory() as tmp:
        prog = Path(tmp)/'probe.cpp'
        prog.write_text(src)
        exe = Path(tmp)/'probe'
        for flags in (['-O2'], ['-O1','-g','-fsanitize=address,undefined','-fno-pie','-no-pie']):
            subprocess.run([os.environ.get('CXX','g++'),'-std=c++20',*flags,str(prog),'-o',str(exe)],check=True)
            subprocess.run([str(exe)],check=True)

if __name__ == '__main__':
    main()
