#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare actual renderer snapshot storage. Usage: python3 SCRIPT BEFORE AFTER."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def extract(path, name):
    s = Path(path).read_text()
    t = s[s.index("    void PrebuildPrograms("):]
    table = next(line for line in s.splitlines() if "using TextureTable =" in line)
    a = t.index("        // ", t.index("const TextureTable*>> jobs;"))
    b = t.index("        // Membership only:", a)
    c = t.index("                    if (!latest_snapshot ||")
    d = t.index("                    jobs.emplace_back(", c)
    return f"namespace {name} {{\n" + table + """
    auto simulate(const std::vector<Action>& commands) {
        TextureTable textures{};
        std::vector<const TextureTable*> jobs;
    """ + t[a:b] + """
        for(const auto &command : commands) {
            if (command.slot >= 0) {
                textures[command.slot/32][command.slot%32] = command.value;
                texture_table_touched = true;
                continue;
            }
    """ + t[c:d] + """
            jobs.push_back(latest_snapshot);
        }
        std::vector<TextureTable> contents;
        contents.reserve(jobs.size());
        for (const auto* job : jobs) contents.push_back(*job);
        // Every nonempty block is a heap array, plus vector metadata if used.
        return std::pair{contents,texture_blocks.size() + (texture_blocks.capacity() != 0)};
    }}
    """


HEADER = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <random>
#include <vector>
using u64=std::uint64_t;
struct Action {int slot; u64 value;};
"""

TEST = r"""
int main() {
    std::vector<Action> one{{5,19},{-1,0},{5,21},{5,19},{-1,0},{-1,0}};
    const auto [a, old_allocs] = previous::simulate(one);
    const auto [b, new_allocs] = candidate::simulate(one);
    assert(a==b && a.size()==3 && b[0][0][5]==19 && old_allocs==2 && new_allocs==0);
    std::mt19937 rng(43242);
    std::size_t snapshots=0;
    for (int i=0;i<1024;++i) {
        std::vector<Action> run;
        for (unsigned j=0, n=rng()%512; j<n; ++j) {
            const int slot=(rng()%5==0)? -1 : rng()%192;
            run.push_back({slot, rng()%16});
        }
        auto [a, ca] = previous::simulate(run);
        auto [b, cb] = candidate::simulate(run);
        assert(a==b && cb<=ca);
        snapshots+=a.size();
    }
    const auto [empty, empty_allocs] = candidate::simulate({{191,255}});
    assert(empty.empty() && empty_allocs==0);
    std::printf("1024 mixed sequences / %zu published snapshot views matched; one unique snapshot: %zu -> %zu heap allocations\n",
                snapshots, old_allocs,new_allocs);
}
"""

with TemporaryDirectory() as temp:
    cpp, binary = Path(temp) / "check.cpp", Path(temp) / "check"
    cpp.write_text(HEADER + extract(sys.argv[1], "previous") + extract(sys.argv[2], "candidate") + TEST)
    subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", "-O2", "-g", "-Werror", "-Wall",
                    "-Wextra", "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                    str(cpp), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
