#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise patch 0167's exact memo and primitive mapping on synthetic draws."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


MAIN = r"""
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <optional>
#include <random>
#include <set>
#include <utility>
#include <vector>
using u32 = uint32_t;
enum VkPrimitiveTopology {
    VK_PRIMITIVE_TOPOLOGY_POINT_LIST, VK_PRIMITIVE_TOPOLOGY_LINE_LIST,
    VK_PRIMITIVE_TOPOLOGY_LINE_STRIP, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,
    VK_PRIMITIVE_TOPOLOGY_TRIANGLE_STRIP, VK_PRIMITIVE_TOPOLOGY_TRIANGLE_FAN,
};
/* MAPPING */
/* MEMO */
struct Draw { u32 mode, state; bool invalidate=false, eligible=true, program_ok=true; };
struct Result {
    std::vector<std::pair<u32,VkPrimitiveTopology>> queue;
    size_t searches=0;
};
template <bool candidate>
Result walk(const std::vector<Draw>& draws) {
    std::optional<u32> prior;
    PrebuildTopologyMemo memo;
    std::set<std::pair<u32,VkPrimitiveTopology>> seen;
    Result r;
    for (const auto& draw: draws) {
        if(draw.invalidate) { prior.reset(); memo.Clear(); }
        if(!draw.eligible) continue;
        const auto raw = draw.mode;
        std::optional<VkPrimitiveTopology> topology;
        if constexpr (candidate) {
            if(!memo.First(raw)) continue;
            topology=MapTopology(raw);
            if(!topology) continue;
            ++r.searches;
            if(!draw.program_ok) continue;
        } else {
            if(prior && *prior==raw) continue;
            prior=raw;
            ++r.searches;
            if(!draw.program_ok) continue;
            topology=MapTopology(raw);
            if(!topology) continue;
        }
        const auto key=std::pair{draw.state,*topology};
        if(seen.insert(key).second) r.queue.push_back(key);
    }
    return r;
}
int main() {
    PrebuildTopologyMemo memo;
    if(memo.Any() || !memo.First(32) || !memo.First(UINT32_MAX) || memo.Any()) return 1;
    for (u32 i=0;i<32;++i) if(!memo.First(i) || memo.First(i)) return 2;
    if(!memo.Any()) return 3;
    memo.Clear();
    if(memo.Any() || !memo.First(31) || memo.First(31)) return 4;

    std::vector<Draw> sample;
    for(unsigned i=0;i<512;++i) sample.push_back({(i%2)?4u:5u,7});
    auto a=walk<false>(sample), b=walk<true>(sample);
    if(a.queue!=b.queue || a.searches!=512 || b.searches!=2) return 5;
    std::cout<<"Alternating primitive modes: "<<a.searches<<" -> "<<b.searches<<" program searches\n";
    sample.clear();
    for(unsigned i=0;i<512;++i) sample.push_back({5,7});
    if(walk<false>(sample).searches!=1 || walk<true>(sample).searches!=1) return 6;
    std::mt19937 rng(167);
    for(int run=0;run<2048;++run) {
        sample.clear();
        u32 state=0;
        bool supported=true;
        for(unsigned i=0;i<256;++i) {
            const bool reset=(rng()%13)==0;
            if(reset) { ++state; supported=rng()%5!=0; }
            u32 raw=rng()%8;
            if(rng()%7==0) raw=31+rng()%3;
            if(rng()%17==0) raw=UINT32_MAX;
            sample.push_back({raw,state,reset,rng()%5!=0,supported});
        }
        a=walk<false>(sample);
        b=walk<true>(sample);
        if(a.queue!=b.queue || b.searches>a.searches) return 7;
    }
    std::cout<<"Identical distinct pipeline-key order across 524288 synthetic draws\n";
}
"""


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--sanitize", action="store_true")
    args = cli.parse_args()
    src = args.source.read_text(encoding="utf-8")
    begin = src.index("std::optional<VkPrimitiveTopology> MapTopology(")
    mapper = src[begin:src.index("\n}\n", begin)+2]
    begin = src.index("    class PrebuildTopologyMemo {")
    memo = src[begin:src.index("\n    };", begin)+7]
    # Guard the tested ordering in the consuming production routine.
    begin = src.index("    bool PrebuildPipelines(")
    end = src.index("    /// A texture the frame binds", begin)
    walk = src[begin:end]
    first = walk.index("!checked_topologies.First(raw_topology)")
    mapping = walk.index("MapTopology(raw_topology)")
    search = walk.index("programs.find(datas)")
    reset = walk.index("checked_topologies.Clear()")
    assert first < mapping < search < reset
    flags = (["-O1", "-g", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
             if args.sanitize else ["-O3"])
    with tempfile.TemporaryDirectory(prefix="prebuild-topology-") as tmp:
        cpp, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        cpp.write_text(MAIN.replace("/* MAPPING */", mapper).replace("/* MEMO */", memo), encoding="utf-8")
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra",
                        "-Werror", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
