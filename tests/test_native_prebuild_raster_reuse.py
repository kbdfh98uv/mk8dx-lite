#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the renderer's rasterizer register cases against the preceding version."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def memo(path):
    source = path.read_text(encoding="utf-8")
    return source[source.index("    class PrebuildTopologyMemo"):
                  source.index("    bool PrebuildPipelines(")]


def extract(path):
    source = path.read_text(encoding="utf-8").split("    bool PrebuildPipelines(", 1)[1]
    names = ("BindPolygon", "DepthClamp", "RasterizerDiscard")
    return "".join("            case Op::" + name + source.split("            case Op::" + name, 1)[1]
                   .split("            case Op::", 1)[0] for name in names)


MAIN = r"""
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <random>
#include <set>
#include <tuple>
#include <vector>
using u32=uint32_t;
using u64=uint64_t;
enum class Op { BindPolygon, DepthClamp, RasterizerDiscard, Other, Draw };
struct Cmd { Op op; u64 raw; u32 index; };
struct State { u32 polygon{}, polygon_offset{}, other{}; bool depth_clamp{}, discard{};
               bool operator==(const State&) const = default; };
using Key=std::tuple<u32,u32,u32,bool,u32>;
struct Result { std::vector<Key> keys; State final; size_t lookups=0; };
/* MEMO */

template<bool New> Result walk(const std::vector<Cmd>& commands, State st) {
    PrebuildTopologyMemo memo;
    std::set<Key> queued;
    Result result;
    for(const auto& c : commands) {
        switch(c.op) {
        case Op::Other: st.other=c.index; break;
        case Op::Draw: {
            if(st.discard || !memo.First(c.index) || c.index>=9) continue;
            ++result.lookups;
            auto key=Key{st.polygon,st.polygon_offset,st.other,st.depth_clamp,c.index};
            if(queued.insert(key).second) result.keys.push_back(key);
            continue;
        }
        default:
            if constexpr(New) { switch(c.op) { /* AFTER */ default: std::abort(); } }
            else { switch(c.op) { /* BEFORE */ default: std::abort(); } }
        }
        memo.Clear();
    }
    result.final=st;
    return result;
}
int main() {
    std::vector<Cmd> cmds;
    for(u32 i=0;i<512;++i)
        cmds.insert(cmds.end(), {{Op::BindPolygon,(u64{i}<<32)|6,4},{Op::DepthClamp,0,1+i},
                    {Op::RasterizerDiscard,0,0},{Op::Draw,0,1+i%2}});
    auto old=walk<false>(cmds,{}), now=walk<true>(cmds,{});
    if(old.lookups!=512 || now.lookups!=2 || old.keys!=now.keys || old.final!=now.final) return 1;
    cmds={{Op::Draw,0,4},{Op::RasterizerDiscard,0,3},{Op::Draw,0,4},
          {Op::RasterizerDiscard,0,0},{Op::Draw,0,4},{Op::BindPolygon,0,4},{Op::Draw,0,4},
          {Op::DepthClamp,0,1},{Op::Draw,0,4},{Op::DepthClamp,0,0},{Op::Draw,0,4}};
    old=walk<false>(cmds,{}); now=walk<true>(cmds,{});
    if(old.keys!=now.keys || now.keys.size()!=3 || old.final!=now.final) return 2;
    std::mt19937_64 rng(171);
    constexpr unsigned batches=2048,n=256;
    for(unsigned i=0;i<batches;++i) {
        cmds.clear();
        State init{u32(rng()%8),u32(rng()%8),u32(rng()%8),bool(rng()%2),bool(rng()%2)};
        for(unsigned j=0;j<n;++j) {
            const auto op=static_cast<Op>(rng()%6==0?4:rng()%5);
            u32 idx=static_cast<u32>(rng()%(i%2?5:40));
            cmds.push_back({op,(rng()&0xffffffff00000000ULL)|(rng()%8),idx});
        }
        old=walk<false>(cmds,init); now=walk<true>(cmds,init);
        if(old.keys!=now.keys || old.final!=now.final || now.lookups>old.lookups) return 3;
    }
    std::cout<<"512 -> 2 pipeline lookups; same ordered distinct keys and final state across "
             <<batches*n<<" mixed commands\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="prebuild-raster-") as tmp:
        root = Path(tmp)
        cpp, exe = root / "test.cpp", root / "test"
        cpp.write_text(MAIN.replace("/* MEMO */", memo(args.before)).replace("/* BEFORE */", extract(args.before))
                       .replace("/* AFTER */", extract(args.after)))
        opts = (["-O1", "-g", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
                if args.sanitize else ["-O3"])
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        *opts, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
