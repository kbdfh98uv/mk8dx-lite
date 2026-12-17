#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Differential check for draw-only dynamic state in the pipeline prepass."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

NAMES = ("PolygonOffset", "BlendColor", "DepthRange")


def cases(text):
    return "".join(match.group(0) for name in NAMES if (match := re.search(
        rf"^            case Op::{name}:.*?(?:break|continue);[^\n]*\n",
        text, re.M | re.S)))


def extract(path):
    src = path.read_text(encoding="utf-8")
    before, walk = src.split("    bool PrebuildPipelines(", 1)
    walk, draw = walk.split("    /// A texture the frame binds", 1)
    memo = before[before.index("    class PrebuildTopologyMemo"):]
    return memo, cases(walk), cases(draw)


MAIN = r"""
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <random>
#include <set>
#include <utility>
#include <vector>
using u32 = uint32_t;
using u64 = uint64_t;
/* MEMO */
enum class Op { PolygonOffset, BlendColor, DepthRange, StaticState, Draw };
struct Command { Op op; float rgba[4]; u32 value; };
struct State {
    float bias_factor=0,bias_units=0,bias_clamp=0;
    float blend_color[4]{};
    float depth_near=0,depth_far=1;
};
struct Result { size_t lookups=0; std::vector<std::pair<u32,u32>> keys; };
template<bool Old> Result walk(const std::vector<Command>& commands) {
    [[maybe_unused]] State st;
    PrebuildTopologyMemo memo;
    std::set<std::pair<u32,u32>> queued;
    Result result;
    u32 fixed=0;
    for (const auto& c : commands) {
        switch(c.op) {
        case Op::Draw:
            if(memo.First(c.value) && c.value<9) {
                ++result.lookups;
                if(queued.emplace(fixed,c.value).second) result.keys.emplace_back(fixed,c.value);
            }
            continue;
        case Op::StaticState: fixed=c.value; break;
        default:
            if constexpr(Old) { switch(c.op) { /* OLD */ default: std::abort(); } }
            else { continue; }
        }
        memo.Clear();
    }
    return result;
}
int main() {
    std::vector<Command> cmds;
    for(u32 i=0;i<512;++i) {
        const float n=static_cast<float>(i);
        cmds.insert(cmds.end(), {{Op::PolygonOffset,{n, n+1, -n},0},
              {Op::BlendColor,{n,-n,n+1,1},0},{Op::DepthRange,{0,n},0},
              {Op::Draw,{},1+i%2}});
    }
    auto old=walk<true>(cmds), now=walk<false>(cmds);
    if(old.lookups!=512 || now.lookups!=2 || old.keys!=now.keys) return 1;
    std::mt19937 rng(172);
    constexpr u32 batches=2048, n=256;
    for(u32 i=0;i<batches;++i) {
        cmds.clear();
        for(u32 j=0;j<n;++j) {
            const auto op=static_cast<Op>(rng()%5);
            const u32 x=static_cast<u32>(rng());
            const float f=std::bit_cast<float>(x);
            cmds.push_back({op,{f,2,-0.0f,1},x%(i%2?9:40)});
        }
        old=walk<true>(cmds); now=walk<false>(cmds);
        if(old.keys!=now.keys || now.lookups>old.lookups) return 2;
    }
    std::cout << "512 -> 2 lookups; identical ordered keys across " << batches*n
              << " mixed commands; draw cases unchanged\n";
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--sanitize", action="store_true")
    args = p.parse_args()
    memo, before, draw_before = extract(args.before)
    memo_after, after, draw_after = extract(args.after)
    assert memo == memo_after and before and not after
    assert all("case Op::" + name in before and "case Op::" + name in draw_after
               for name in NAMES)
    assert draw_before == draw_after
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        src.write_text(MAIN.replace("/* MEMO */", memo).replace("/* OLD */", before))
        opts = (["-O1", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
                if args.sanitize else ["-O3"])
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        *opts, str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
