#!/usr/bin/env python3
"""Compare the prebuild bind walk and key lookup before and after patch 0196."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def walk(source, name):
    body = section(source, "    bool PrebuildPipelines(", "    /// A texture the frame binds")
    setup = section(body, "        PipelineWalkState st =", "        PrebuildTopologyMemo")
    cases = section(body, "            case Op::BindProgram:", "            // A repeated register")
    lookup = section(body, "                const auto& datas =" if name == "baseline" else
                     "                auto lookup =", "                if (it == programs.end()")
    bindings = ("st.program, st.attribs, st.streams" if name == "baseline"
                else "program, attribs, streams")
    return f"""
size_t {name}(const State& persistent_state, std::span<const Command> commands,
              const Programs& programs, std::vector<Observation>& output) {{
    std::vector<u64> program_key;
    allocations = 0;
{setup}
    Memo checked_topologies;
    for (const auto& c : commands) {{
        switch (c.op) {{
{cases}
            case Op::Mask: st.uint_output_mask = c.stage; break;
            case Op::Draw:
                if (!checked_topologies.First(c.stage)) continue;
{lookup}
                output.push_back(Observe({bindings}, it == programs.end() ? -1 : it->second));
                continue;
        }}
        checked_topologies.Clear();
    }}
    return allocations;
}}
"""


def main():
    old, new = (Path(path).read_text() for path in sys.argv[1:])
    helpers = (
        section(old, "    static const std::vector<u64>& ProgramLookupKey", "    /// Bit i:") +
        section(new, "    static void ExtendIntegerProgramKey", "    /// Bit i:") +
        section(new, "    struct ProgramStagesLess", "    using TextureTable")
    )
    harness = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <compare>
#include <cstdlib>
#include <cstdint>
#include <iostream>
#include <map>
#include <new>
#include <span>
#include <vector>

using u64 = uint64_t;
using u32 = uint32_t;
size_t allocations;
void* operator new(size_t bytes) {
    ++allocations;
    if (auto p = std::malloc(bytes ? bytes : 1)) return p;
    throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }

enum class Op { BindProgram, BindVertexAttribs, BindVertexStreams, Mask, Draw };
struct Command {
    Op op;
    u32 stage;
    std::vector<u64> stages;
    std::vector<u32> words;
    std::span<const u64> Shaders() const { return stages; }
};
struct PipelineWalkState {
    u32 uint_output_mask{};
};
struct State : PipelineWalkState {
    std::vector<u64> program{11, 22};
    std::vector<u32> attribs{1, 2, 3, 4};
    std::vector<u32> streams{12, 0, 8, 1};
};

struct Memo {
    u32 seen = 0;
    bool Any() const { return seen; }
    bool First(u32 topology) {
        const u32 bit = 1u << topology;
        const bool first = !(seen & bit);
        seen |= bit;
        return first;
    }
    void Clear() { seen = 0; }
};
struct Observation {
    std::array<u64, 16> p{};
    std::array<u32, 40> a{}, s{};
    size_t np{}, na{}, ns{};
    int lookup{};
    bool operator==(const Observation&) const = default;
};
Observation Observe(std::span<const u64> p, std::span<const u32> a, std::span<const u32> s, int lookup) {
    Observation o;
    assert(p.size() <= o.p.size() && a.size() <= o.a.size() && s.size() <= o.s.size());
    std::ranges::copy(p, o.p.begin());
    std::ranges::copy(a, o.a.begin());
    std::ranges::copy(s, o.s.begin());
    o.np = p.size(); o.na = a.size(); o.ns = s.size(); o.lookup = lookup;
    return o;
}
""" + helpers + r"""
using Programs = std::map<std::vector<u64>, int, ProgramStagesLess>;
""" + walk(old, "baseline").replace("PipelineWalkState st", "State st") + walk(new, "candidate") + r"""
int main() {
    const State state;
    const Programs programs{{{}, 1}, {{11,22}, 2}, {{13}, 3}, {{16,19,29}, 4},
                            {{11,22,~0ULL,1}, 5}, {{13,~0ULL,7}, 6}};
    const auto fixed = std::vector<Command>{{Op::Draw,0,{},{}},
        {Op::BindProgram,0,{11,22},{}},{Op::Draw,0,{},{}},{Op::Draw,1,{},{}},
        {Op::BindProgram,0x20,{13},{}},{Op::Draw,1,{},{}},
        {Op::BindVertexAttribs,0,{},{}},{Op::Draw,1,{},{}},
        {Op::BindVertexStreams,0,{},std::vector<u32>(37,12)},{Op::Draw,1,{},{}},
        {Op::BindProgram,0,{16,19,29},{}},{Op::Draw,1,{},{}},
        {Op::BindProgram,0,{},{}},{Op::Draw,1,{},{}},
        {Op::BindProgram,0,{13},{}},{Op::Mask,7,{},{}},{Op::Draw,0,{},{}}};
    std::vector<Observation> a,b;
    a.reserve(128); b.reserve(128);
    size_t draws = 0, initial_before = 0, initial_after = 0;
    for (unsigned i=0; i<512; ++i) {
        auto commands = fixed;
        for (unsigned j=0; j<32; ++j) {
            switch ((i+j*7)%5) {
                case 0: commands.push_back({Op::BindProgram, j%2 ? 0u : 0x20u, {u64(j%11+10)}, {}}); break;
                case 1: commands.push_back({Op::BindVertexAttribs, 0, {}, std::vector<u32>((i+j)%40,j%7)}); break;
                case 2: commands.push_back({Op::BindVertexStreams, 0, {}, std::vector<u32>((i+j)%40,i%13)}); break;
                case 3: commands.push_back({Op::Mask, (i+j)%8, {}, {}}); break;
                case 4: break;
            }
            commands.push_back({Op::Draw, (i+j)%16, {}, {}});
        }
        a.clear(); b.clear();
        baseline(state, commands, programs, a);
        candidate(state, commands, programs, b);
        assert(a == b);
        draws += a.size();
    }
    // Isolate inherited non-empty bindings and many updates, no integer
    // program scratch and no allocations in observation storage.
    std::vector<Command> changed = fixed;
    changed.erase(changed.end()-2);
    a.clear(); b.clear();
    initial_before = baseline(state, changed, programs, a);
    initial_after = candidate(state, changed, programs, b);
    assert(a == b && initial_before >= 3 && initial_after == 0);
    std::cout << draws << " draw states and program keys matched; "
              << initial_before << " -> " << initial_after << " bind-walk allocations\n";
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "test.cpp"
        exe = src.with_suffix("")
        src.write_text(harness)
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-O2",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
