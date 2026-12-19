#!/usr/bin/env python3
"""Compare prebuild program lookups before and after patch 0197."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def section(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start)]


def walk(source, name):
    body = section(source, "    bool PrebuildPipelines(", "    /// A texture the frame binds")
    setup = section(body, "        std::vector<u64> program_key;", "        PrebuildTopologyMemo")
    bind = section(body, "            case Op::BindProgram:", "            case Op::BindVertexAttribs:")
    lookup = section(body, "                auto lookup =" if name == "baseline" else
                     "                if (prebuild_program_mask !=", "                const auto& layout")
    entry = "it->second" if name == "baseline" else "*prebuild_program"
    return f"""
size_t {name}(const State& persistent_state, std::span<const Command> commands,
              const Programs& programs, std::vector<int>& results) {{
    programs.calls = 0;
{setup}
    Memo checked_topologies;
    for (const auto& c : commands) {{
        switch (c.op) {{
{bind}
            case Op::SetMask: st.uint_output_mask = c.stage; break;
            case Op::ColorChange: break;
            case Op::Draw:
                if (program.empty() || !checked_topologies.First(c.stage)) continue;
{lookup}
                results.push_back(({entry}).index);
                continue;
        }}
        checked_topologies.Clear();
    }}
    return programs.calls;
}}
"""


def main():
    old, new = (Path(path).read_text() for path in sys.argv[1:])
    helpers = section(new, "    struct ProgramStagesLess", "    using TextureTable") + section(
        new, "    static void ExtendIntegerProgramKey", "    /// Bit i:")
    harness = r"""
#include <algorithm>
#include <cassert>
#include <compare>
#include <cstdint>
#include <iostream>
#include <map>
#include <optional>
#include <span>
#include <string>
#include <vector>
using u32 = uint32_t;
using u64 = uint64_t;
enum class Op { BindProgram, SetMask, ColorChange, Draw };
struct Command {
    Op op;
    u32 stage = 0;
    std::vector<u64> words;
    std::span<const u64> Shaders() const { return words; }
};
struct PipelineWalkState { u32 uint_output_mask = 0; };
struct State : PipelineWalkState {
    std::vector<u64> program{11,22};
    std::vector<u32> attribs, streams;
};
struct Memo {
    u32 seen = 0;
    bool Any() const { return seen; }
    bool First(u32 raw) {
        u32 mask = 1u << raw;
        bool first = !(seen & mask);
        seen |= mask;
        return first;
    }
    void Clear() { seen = 0; }
};
struct ProgramEntry { int index; bool ok = true; bool unsupported_resources = false; };
""" + helpers + r"""
struct Programs : std::map<std::vector<u64>, ProgramEntry, ProgramStagesLess> {
    using Base = std::map<std::vector<u64>, ProgramEntry, ProgramStagesLess>;
    mutable size_t calls = 0;
    auto find(std::span<const u64> key) const { ++calls; return Base::find(key); }
};
""" + walk(old, "baseline") + walk(new, "candidate") + r"""
int main() {
    const State state;
    Programs programs;
    programs.emplace(std::vector<u64>{11,22}, ProgramEntry{1});
    programs.emplace(std::vector<u64>{11,22,~0ULL,1}, ProgramEntry{2});
    programs.emplace(std::vector<u64>{11,22,~0ULL,5}, ProgramEntry{3,false});
    programs.emplace(std::vector<u64>{15}, ProgramEntry{4,true,true});
    programs.emplace(std::vector<u64>{19}, ProgramEntry{5});
    std::vector<int> a, b;
    auto check = [&](const std::vector<Command>& commands) {
        a.clear(); b.clear();
        auto x = baseline(state, commands, programs, a);
        auto y = candidate(state, commands, programs, b);
        assert(a == b && y <= x);
        return std::pair{x,y};
    };
    std::vector<Command> steady;
    for (unsigned i=0; i<512; ++i) {
        steady.push_back({Op::ColorChange});
        steady.push_back({Op::Draw, i%4});
    }
    auto [base, memo] = check(steady);
    assert(base==512 && memo==1 && b.size()==512);
    std::vector<Command> missing = steady;
    missing.insert(missing.begin(), {Op::BindProgram,0,{777}});
    assert((check(missing) == std::pair<size_t,size_t>{512,1}) && b.empty());
    size_t states = 0;
    for (unsigned i=0; i<512; ++i) {
        std::vector<Command> commands;
        for (unsigned j=0; j<64; ++j) {
            switch ((i + j/3) % 8) {
                case 0: commands.push_back({Op::BindProgram,0,{11,22}}); break;
                case 1: commands.push_back({Op::SetMask,j%2 ? 1u : 5u}); break;
                case 2: commands.push_back({Op::BindProgram,0x20,{19}}); break;
                case 3: commands.push_back({Op::BindProgram,0,{15}}); break;
                case 4: commands.push_back({Op::BindProgram,0,{19}}); break;
                case 5: commands.push_back({Op::SetMask,0}); break;
                case 6: commands.push_back({Op::BindProgram,0,{}}); break;
                default: commands.push_back({Op::ColorChange}); break;
            }
            commands.push_back({Op::Draw,j%4});
        }
        check(commands);
        states += b.size();
    }
    std::cout << "Stable or missing program: " << base << " -> " << memo
              << " map searches; " << states << " mixed successful draws matched\n";
}
"""
    with tempfile.TemporaryDirectory() as directory:
        src = Path(directory) / "test.cpp"
        exe = src.with_suffix("")
        src.write_text(harness)
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-O2",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
