#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check exact prebuild declaration branches before/after patch 0166.

Usage: python3 tests/test_native_prebuild_declaration_reuse.py BEFORE_CPP AFTER_CPP
Use --sanitize to test with ASan/UBSan. This models key discovery only.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def extract(path):
    source = path.read_text()
    routine = source.index("    bool PrebuildPipelines(const Frame& frame)")
    start = source.index("            case Op::BindProgram:", routine)
    end = source.index("            case Op::BindDepthStencil:", start)
    return source[start:end]


MAIN = r"""
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <optional>
#include <random>
#include <set>
#include <span>
#include <tuple>
#include <vector>
using u32 = uint32_t;
using u64 = uint64_t;
enum class Op { BindProgram, BindVertexAttribs, BindVertexStreams, Draw, NewPass };
struct Cmd {
    Op op;
    u32 stage{};
    std::vector<u64> stages;
    std::vector<u32> words;
    std::span<const u64> Shaders() const { return stages; }
};
using Key = std::tuple<std::vector<u64>, std::vector<u32>, std::vector<u32>, u32, u32>;
struct State {
    std::vector<u64> program;
    std::vector<u32> attribs, streams;
    u32 pass{};
    bool operator==(const State&) const = default;
};
struct Result { std::vector<Key> order; State final; size_t lookups{}; };

template <bool after>
Result walk(const std::vector<Cmd>& commands, State st) {
    std::optional<u32> checked_topology;
    std::set<Key> unique;
    Result r;
    for (const auto& c : commands) {
        switch(c.op) {
        case Op::NewPass: st.pass = c.stage; break;
        case Op::Draw: {
            if (st.program.empty()) continue;
            if (checked_topology && *checked_topology == c.stage) continue;
            checked_topology = c.stage;
            ++r.lookups;
            const Key key{st.program, st.attribs, st.streams, st.pass, c.stage};
            if (unique.insert(key).second) r.order.push_back(key);
            continue;
        }
        default:
            if constexpr(after) {
                switch(c.op) { /* CANDIDATE */ default: std::abort(); }
            } else {
                switch(c.op) { /* BASELINE */ default: std::abort(); }
            }
            break;
        }
        checked_topology.reset();
    }
    r.final = st;
    return r;
}

std::pair<size_t, size_t> check(const std::vector<Cmd>& commands, const State& initial={}) {
    auto a=walk<false>(commands,initial), b=walk<true>(commands,initial);
    if(a.order!=b.order || a.final!=b.final || b.lookups>a.lookups) std::abort();
    return {a.lookups,b.lookups};
}

int main() {
    std::vector<Cmd> narrow;
    for (unsigned i=0;i<512;++i) {
        narrow.insert(narrow.end(), {{Op::BindProgram,0,{0x1000,0x2000,0x3000},{}},
                                     {Op::BindVertexAttribs,0,{},{2,1,4}},
                                     {Op::BindVertexStreams,0,{},{8,0,16,1}},
                                     {Op::BindProgram,0x20,{0x7000+i},{}},
                                     {Op::Draw,3,{},{}}});
    }
    auto [before,after]=check(narrow);
    if(before!=512 || after!=1) std::abort();
    std::cout<<"Identical declarations: "<<before<<" -> "<<after<<" prebuild lookups\n";
    // Changes in the last element, size, topology or new pass still need a key.
    narrow.insert(narrow.end(), {{Op::BindVertexStreams,0,{},{8,0,16,2}},
                                  {Op::Draw,3,{},{}},
                                  {Op::BindVertexAttribs,0,{},{2,1,4,0}},
                                  {Op::Draw,3,{},{}},
                                  {Op::BindProgram,0,{0x1000,0x2000,0x3100},{}},
                                  {Op::Draw,3,{},{}},
                                  {Op::Draw,4,{},{}}, {Op::NewPass,2,{},{}},
                                  {Op::Draw,4,{},{}}});
    if (check(narrow).second!=6) std::abort();

    std::mt19937_64 rng(166);
    State state{{1,2},{5,0},{4,0},0};
    size_t count=0;
    for(unsigned run=0;run<1024;++run) {
        std::vector<Cmd> commands;
        for(unsigned i=0;i<256;++i) {
            auto kind=static_cast<Op>(rng()%5);
            auto val=static_cast<u32>(rng()%7);
            Cmd c{kind,val,{},{}};
            switch(kind) {
            case Op::BindProgram:
                c.stage = rng()%2 ? 0x20 : 0;
                c.stages.resize(rng()%7, 0x1000);
                if(!c.stages.empty()) c.stages.back() += val;
                break;
            case Op::BindVertexAttribs:
            case Op::BindVertexStreams:
                c.words.resize(rng()%33);
                if(!c.words.empty()) c.words.back()=val;
                break;
            default: break;
            }
            commands.push_back(std::move(c));
        }
        check(commands,state);
        count+=commands.size();
    }
    std::cout<<"Identical ordered distinct keys and final state across "<<count<<" commands\n";
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--sanitize", action="store_true")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="prebuild-declaration-") as tmp:
        cpp, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        cpp.write_text(MAIN.replace("/* BASELINE */", extract(a.before))
                       .replace("/* CANDIDATE */", extract(a.after)), encoding="utf-8")
        flags = (["-O1", "-g", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
                 if a.sanitize else ["-O3"])
        subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra",
                        "-Werror", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
