#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay the exact renderer snapshot block with synthetic program jobs."""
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
#include <memory>
#include <random>
#include <vector>
using u64 = uint64_t;
struct TextureTable {
    std::array<std::array<u64,32>,6> data;
    static inline unsigned comparisons = 0;
    bool operator!=(const TextureTable& other) const {
        ++comparisons;
        return data != other.data;
    }
    auto& operator[](unsigned index) { return data[index]; }
};
struct Command { unsigned op, stage, index; u64 handle; };
struct Result {
    std::vector<decltype(TextureTable::data)> snapshots;
    std::vector<unsigned> reuse;
    unsigned compares;
};
template<bool New> Result walk(const std::vector<Command>& commands) {
    TextureTable textures{};
    TextureTable::comparisons = 0;
    std::vector<unsigned> queued;
    /* STATE */
    std::vector<std::pair<unsigned, const TextureTable*>> jobs;
    for (const auto& c : commands) {
        if (c.op == 0) {
            /* BIND */
            continue;
        }
        const auto key = c.index;
        if (std::find(queued.begin(), queued.end(), key) != queued.end()) continue;
        queued.push_back(key);
        /* SNAPSHOT */
        jobs.emplace_back(key, latest_snapshot);
    }
    Result r{};
    std::vector<const TextureTable*> seen;
    for (const auto& [key, ptr] : jobs) {
        auto it = std::find(seen.begin(),seen.end(),ptr);
        if(it == seen.end()) { r.reuse.push_back(seen.size()); seen.push_back(ptr); }
        else r.reuse.push_back(it - seen.begin());
        r.snapshots.push_back(ptr->data);
    }
    r.compares = TextureTable::comparisons;
    return r;
}
int main() {
    std::vector<Command> commands{{0,5,31,9}};
    for(unsigned i=0; i<512; ++i) commands.push_back({1,0,i,0});
    auto a=walk<false>(commands), b=walk<true>(commands);
    if(a.compares!=511 || b.compares!=0 || a.snapshots!=b.snapshots ||
       a.reuse!=b.reuse || b.reuse.back()!=0) return 1;
    commands={{1,0,0,0},{0,5,31,1},{1,0,0,0},{1,0,1,0},
              {0,5,31,1},{1,0,2,0},{0,5,31,7},{0,5,31,1},
              {1,0,3,0},{0,6,0,99},{0,2,32,99},{1,0,4,0}};
    a=walk<false>(commands); b=walk<true>(commands);
    if(a.snapshots!=b.snapshots || a.reuse!=b.reuse ||
       b.reuse!=std::vector<unsigned>{0,1,1,1,1} || b.compares!=3) return 2;
    std::mt19937 rng(170);
    constexpr unsigned batches=2048,n=256;
    for(unsigned i=0;i<batches;++i) {
        commands.clear();
        for(unsigned j=0;j<n;++j)
            commands.push_back({unsigned(rng()%2),unsigned(rng()%8),unsigned(rng()%38),rng()%7});
        a=walk<false>(commands); b=walk<true>(commands);
        if(a.snapshots!=b.snapshots || a.reuse!=b.reuse || b.compares>a.compares) return 3;
    }
    std::cout << "511 -> 0 texture table comparisons for 512 new jobs; "
              << batches*n << " mixed commands agree on texture values and snapshot reuse\n";
}
"""


def sections(path):
    src = path.read_text(encoding="utf-8").split("    void PrebuildPrograms(", 1)[1]
    state = src[src.index("        std::vector<std::unique_ptr<TextureTable[]>> texture_blocks;"):
                src.index("        // Membership only:")]
    bind = src.split("            case Op::BindTexture:\n", 1)[1].split("                if (c.handle", 1)[0]
    snap = src.split("                    // A burst often compiles", 1)[1]
    snap = "                    // A burst often compiles" + snap[:snap.index("                    jobs.emplace_back")]
    return state, bind, snap


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--sanitize", action="store_true")
    args = p.parse_args()
    a, b = sections(args.baseline), sections(args.candidate)
    code = CODE.replace("/* STATE */", b[0].replace("bool texture_table_touched", "[[maybe_unused]] bool texture_table_touched"))
    for tag, i in (("BIND", 1), ("SNAPSHOT", 2)):
        code = code.replace("/* " + tag + " */", "if constexpr (New) {\n" + b[i] + "} else {\n" + a[i] + "}")
    flags = ["-O3"] if not args.sanitize else [
        "-O1", "-g", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
    with tempfile.TemporaryDirectory() as tmp:
        cpp, exe = Path(tmp) / "fixture.cpp", Path(tmp) / "fixture"
        cpp.write_text(code, encoding="utf-8")
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
