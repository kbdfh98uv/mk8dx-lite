#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare prebuild key discovery for synthetic register writes and draws.

Usage: python3 tests/test_native_prebuild_register_reuse.py BEFORE_CPP AFTER_CPP
Add --sanitize for ASan/UBSan. Sources are assembled renderers from before
and after patch 0165. No guest data, driver, FPS, or actual race is measured.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def extract(path):
    source = path.read_text()
    start = source.index("    bool PrebuildPipelines(const Frame& frame)")
    start = source.index("            case Op::BindDepthStencil:", start)
    end = source.index("            case Op::BindPolygon:", start)
    return source[start:end]


MAIN = r"""
#include <array>
#include <cstdint>
#include <iostream>
#include <optional>
#include <random>
#include <set>
#include <tuple>
#include <vector>
using u32=uint32_t;
using u64=uint64_t;
enum class Op { BindDepthStencil, BindColor, BindChannelMask, BindBlend, OtherState, Draw };
struct Cmd { Op op; u64 raw; };
struct State { u64 depth_stencil{}, color{}, other{}; u32 channel_mask{}; std::array<u64,8> blend{}; };
using Key=std::tuple<u64,u64,u64,u32,std::array<u64,8>,u32>;
struct Result { std::vector<Key> order; size_t lookups=0; };

Result walk(const std::vector<Cmd>& commands, bool candidate, State st) {
    std::optional<u32> checked_topology;
    std::set<Key> queued;
    Result result;
    for (const auto& c : commands) {
        switch(c.op) {
        case Op::OtherState:
            st.other=c.raw;
            break;
        case Op::Draw: {
            const auto topology=static_cast<u32>(c.raw);
            if(checked_topology && *checked_topology==topology) continue;
            checked_topology=topology;
            ++result.lookups;
            const Key key{st.depth_stencil,st.color,st.other,st.channel_mask,st.blend,topology};
            if(queued.insert(key).second) result.order.push_back(key);
            continue;
        }
        default:
            if (candidate) {
                switch(c.op) { /* AFTER */ default: std::abort(); }
            } else {
                switch(c.op) { /* BEFORE */ default: std::abort(); }
            }
        }
        checked_topology.reset();
    }
    return result;
}
int main() {
    std::vector<Cmd> loop;
    for(unsigned i=0;i<512;++i) {
        loop.insert(loop.end(), {{Op::BindDepthStencil,42}, {Op::BindColor,17},
                                {Op::BindChannelMask,4|(static_cast<u64>(i)<<32)},
                                {Op::BindBlend,24}, {Op::Draw,3}});
    }
    auto a=walk(loop,false,{}), b=walk(loop,true,{});
    if(a.order!=b.order || a.lookups!=512 || b.lookups!=1) std::abort();
    std::cout<<"Repeated-register lookups: "<<a.lookups<<" -> "<<b.lookups<<"\n";
    std::mt19937_64 random(83227);
    size_t checked=0;
    for(unsigned seq=0;seq<2048;++seq) {
        std::vector<Cmd> commands;
        State initial{random()%8,random()%8,random()%8,static_cast<u32>(random()%8),{}};
        for(auto& x:initial.blend) x=random()%24;
        for(unsigned i=0;i<200;++i) {
            auto op=static_cast<Op>(random()%6);
            u64 v=random()%(seq%2 ? 8 : 2);
            if(op==Op::BindBlend) v=random()%24;
            if(op==Op::BindChannelMask) v|=(random() & 0xffffffff00000000ULL);
            if(seq%16==0 && (op==Op::BindDepthStencil || op==Op::BindColor)) v=random();
            commands.push_back({op,v});
        }
        auto x=walk(commands,false,initial), y=walk(commands,true,initial);
        if(x.order!=y.order || y.lookups>x.lookups) std::abort();
        checked+=commands.size();
    }
    std::cout<<"Identical ordered distinct keys over 2048 sequences / "<<checked<<" commands\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="prebuild-register-") as tmp:
        root = Path(tmp)
        cpp, exe = root / "test.cpp", root / "test"
        cpp.write_text(MAIN.replace("/* BEFORE */", extract(args.before))
                       .replace("/* AFTER */", extract(args.after)))
        opts = (["-O1", "-g", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
                if args.sanitize else ["-O3"])
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        *opts, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
