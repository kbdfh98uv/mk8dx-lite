#!/usr/bin/env python3
"""Compare the actual Vulkan layout derivation and prebuild memo before/after 0198."""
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
    setup = section(body, "        std::span<const u32> attribs", "        PrebuildTopologyMemo")
    setup = setup.replace("        const ProgramEntry* prebuild_program = nullptr;\n", "")
    setup = setup.replace("        std::optional<u32> prebuild_program_mask;\n", "")
    cases = section(body, "            case Op::BindVertexAttribs:", "            // A repeated register")
    layout = section(body, "                const auto& layout" if name == "baseline"
                     else "                const auto& vs =", "                PipelineKeyInto(")
    return f"""
size_t {name}(const State& persistent_state, std::span<const Command> commands,
              std::vector<Observation>& result) {{
    const ProgramEntry* prebuild_program = &persistent_state.program;
    calls = 0;
{setup}
    Memo checked_topologies;
    for (const auto& c : commands) {{
        switch (c.op) {{
{cases}
            case Op::Program: prebuild_program = &c.program; break;
            case Op::Other: break;
            case Op::Draw:
{layout}
                result.push_back(Observe(layout));
                checked_topologies.seen = true;
                continue;
        }}
        checked_topologies.seen = false;
    }}
    return calls;
}}
"""


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: check_prebuild_vertex_layout.py before.cpp after.cpp Vulkan-Headers/include")
    old, new = (Path(path).read_text() for path in sys.argv[1:3])
    vertex_format = section(new, "VkFormat MapVertexFormat(", "\n}\n") + "\n}\n"
    layouts = section(new, "    static constexpr u32 kZeroStream", "    // ------------------------------------------------------------- programs")
    if "kGameVertexStreams" in layouts:
        limit = next(line for line in new.splitlines() if "static constexpr size_t kGameVertexStreams" in line)
        layouts = limit + "\n" + layouts
    layouts = layouts.replace("        static const bool enabled", "        ++calls;\n        static const bool enabled", 1)
    harness = r"""
#include <vulkan/vulkan.h>
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <span>
#include <vector>
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;
using s32 = int32_t;
namespace Shader { enum class Stage { VertexB, VertexA, Fragment }; }
struct ProgramEntry {
    struct Stage { Shader::Stage stage{}; u32 vertex_inputs{}; u64 data{}; };
    std::array<Stage,1> stages{{{Shader::Stage::VertexB, 3, 11}}};
};
enum class Op { BindVertexAttribs, BindVertexStreams, Program, Other, Draw };
struct Command {
    Op op;
    std::vector<u32> words{};
    ProgramEntry program{};
};
struct State {
    ProgramEntry program{};
    std::vector<u32> attribs{(10u<<21), (105u<<21)|1u|(12u<<7)};
    std::vector<u32> streams{24,0,32,1};
};
struct Memo {
    bool seen{};
    bool Any() const { return seen; }
};
""" + vertex_format + r"""
struct Renderer {
    size_t calls = 0;
""" + layouts + r"""
    VertexLayout draw_layout;
    std::array<VertexLayoutEntry,64> vertex_layout_cache{};
    using Observation = std::vector<u32>;
    static Observation Observe(const VertexLayout& l) {
        Observation v{u32(l.attrs.size()), u32(l.binds.size()), u32(l.streams.size())};
        for (const auto& a : l.attrs) v.insert(v.end(),{a.location,a.binding,u32(a.format),a.offset});
        for (const auto& b : l.binds) v.insert(v.end(),{b.binding,b.stride,u32(b.inputRate)});
        v.insert(v.end(),l.streams.begin(),l.streams.end());
        return v;
    }
""" + walk(old, "baseline") + walk(new, "candidate") + r"""
};
int main() {
    const State st;
    Renderer base, memo;
    std::vector<Renderer::Observation> a,b;
    auto check = [&](const std::vector<Command>& cmds) {
        a.clear(); b.clear();
        const auto x = base.baseline(st,cmds,a), y = memo.candidate(st,cmds,b);
        assert(a == b && y <= x);
        return std::pair{x,y};
    };
    std::vector<Command> steady;
    for (u32 i=0; i<512; ++i) {
        Command p{Op::Program};
        p.program.stages.front().data = i + 20;
        steady.push_back(p);
        steady.push_back({Op::Other});
        steady.push_back({Op::Draw});
    }
    auto [old_calls,new_calls] = check(steady);
    assert(old_calls == 512 && new_calls == 1 && a.size() == 512);
    size_t layouts = 0;
    for (u32 seed=0; seed<512; ++seed) {
        std::vector<Command> mixed;
        u32 x=seed+123;
        auto next = [&] { x=x*1664525u+1013904223u; return x^(x>>15); };
        for (u32 j=0; j<64; ++j) {
            switch (next()%7) {
            case 0: {
                Command p{Op::Program};
                auto& vs=p.program.stages.front();
                vs.stage=static_cast<Shader::Stage>(next()%3);
                vs.vertex_inputs=next();
                vs.data=u64(next()%8)*64; // include address reuse and slot collisions
                mixed.push_back(p); break;
            }
            case 1: {
                Command c{Op::BindVertexAttribs};
                for (u32 i=next()%40; i; --i) c.words.push_back(next());
                mixed.push_back(std::move(c)); break;
            }
            case 2: {
                Command c{Op::BindVertexStreams};
                for (u32 i=next()%40; i; --i) c.words.push_back(next()%256);
                mixed.push_back(std::move(c)); break;
            }
            case 3: mixed.push_back({Op::BindVertexAttribs,st.attribs}); break;
            case 4: mixed.push_back({Op::BindVertexStreams,st.streams}); break;
            default: mixed.push_back({Op::Other}); break;
            }
            mixed.push_back({Op::Draw});
        }
        check(mixed);
        layouts += a.size();
    }
    std::cout << layouts << " full Vulkan layouts matched; " << old_calls << " -> "
              << new_calls << " layout lookups with unchanged vertex inputs\n";
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "check.cpp"
        exe = src.with_suffix("")
        src.write_text(harness)
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-O2",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                        "-I", sys.argv[3], str(src), "-o", str(exe)], check=True)
        for cache in ("0", "1"):
            print("KARTRECOMP_NATIVE_LAYOUT_CACHE =", cache, flush=True)
            subprocess.run([str(exe)], env={**os.environ, "KARTRECOMP_NATIVE_LAYOUT_CACHE": cache},
                           check=True)


if __name__ == "__main__":
    main()
