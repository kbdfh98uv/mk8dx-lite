#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the exact bind case with deterministic program/texture outcomes."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

CODE = r"""
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <map>
#include <random>
#include <span>
#include <vector>
using Key = std::vector<uint64_t>;
enum class Op { BindProgram, Texture, Draw };
struct Command {
    Op op;
    Key key{};
    unsigned stage = 0;
    unsigned texture = 0;
    std::span<const uint64_t> Shaders() const { return key; }
};
using Jobs = std::vector<std::pair<Key,unsigned>>;
struct Result {
    unsigned searches = 0, misses = 0;
    Jobs jobs;
    std::map<Key,unsigned> programs;
};
template<bool New> Result walk(const std::vector<Command>& cmds, bool serial) {
    Result r;
    // 0 = settled, otherwise the texture required by a speculative entry.
    r.programs = {{{1,2}, 3}, {{1,3}, 7}, {{1,4}, 0}};
    std::map<Key,unsigned> queued;
    std::span<const uint64_t> bound;
    unsigned texture = 0;
    bool program_checked = false;
    for (const auto& c : cmds) {
        switch (c.op) {
        /* BIND */
        case Op::Texture: texture = c.texture; break;
        case Op::Draw: {
            if (program_checked || bound.empty()) break;
            program_checked = true;
            ++r.searches;
            Key key(bound.begin(), bound.end());
            auto found = r.programs.find(key);
            if (found != r.programs.end() && found->second) {
                if (found->second == texture) found->second = 0;
                else {
                    r.programs.erase(found);
                    found = r.programs.end();
                    ++r.misses;
                }
            }
            if (!serial && found == r.programs.end() && queued.try_emplace(key, texture).second)
                r.jobs.emplace_back(key,texture);
            break;
        }}
    }
    return r;
}
int main() {
    std::vector<Command> example;
    for(unsigned i=0;i<512;++i) {
        example.push_back({Op::BindProgram,{1,2}});
        example.push_back({Op::Texture,{},0,i});
        example.push_back({Op::Draw});
    }
    auto a=walk<false>(example,false), b=walk<true>(example,false);
    if(a.searches!=512 || b.searches!=1 || a.jobs!=b.jobs || b.jobs!=Jobs{{{1,2},0}}) return 1;
    std::mt19937 rng(168);
    constexpr unsigned batches=2048, n=256;
    const std::array<Key,9> keys{{{}, {1}, {1,2}, {1,3}, {1,4}, {1,2,3}, {1,2,4}, {2,3}, {1,2}}};
    for(unsigned i=0;i<batches;++i) {
        example.clear();
        for(unsigned j=0;j<n;++j) {
            switch(rng()%4) {
            case 0: case 1: example.push_back({Op::BindProgram,keys[rng()%keys.size()],
                                               rng()%4 ? 0u : 0x20u}); break;
            case 2: example.push_back({Op::Texture,{},0,static_cast<unsigned>(rng()%11)}); break;
            default: example.push_back({Op::Draw}); break;
            }
        }
        for(bool serial : {false,true}) {
            a=walk<false>(example,serial); b=walk<true>(example,serial);
            if(a.jobs!=b.jobs || a.programs!=b.programs || a.misses!=b.misses || b.searches>a.searches)
                return 2;
        }
    }
    std::cout << "512 -> 1 program searches; identical snapshots and speculation decisions for "
              << batches*n << " mixed commands per mode\n";
}
"""

def bind_case(path):
    source = path.read_text(encoding="utf-8")
    start = source.index("    void PrebuildPrograms(")
    bind = source.index("            case Op::BindProgram:", start)
    end = source.index("            case Op::BindTexture:", bind)
    body = source[bind:end].split("case Op::BindProgram:", 1)[1]
    # Move the terminating switch break outside each constexpr arm.
    i = body.rindex("                break;")
    if "const auto next" in body:
        body = body[:i] + body[i:].replace("                break;", "", 1)
    else:
        body = "{" + body[:i] + "}"
    return body

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--sanitize", action="store_true")
    args = p.parse_args()
    case = ("case Op::BindProgram: if constexpr (New) " + bind_case(args.candidate)
            + " else " + bind_case(args.baseline) + " break;")
    flags = ["-O3"] if not args.sanitize else [
        "-O1", "-g", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
    with tempfile.TemporaryDirectory() as tmp:
        cpp, exe = Path(tmp) / "fixture.cpp", Path(tmp) / "fixture"
        cpp.write_text(CODE.replace("/* BIND */", case), encoding="utf-8")
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)

if __name__ == "__main__":
    main()
