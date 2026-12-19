#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise real vertex layout and upload-ring handle selection in a synthetic draw."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def line(s, marker):
    return next(row for row in s.splitlines() if marker in row)


def section(s, begin, end):
    i = s.index(begin)
    return s[i:s.index(end, i)]


def main():
    source = Path(sys.argv[1]).read_text()
    cpp = r"""
#include <vulkan/vulkan.h>
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <random>
#include <span>
#include <vector>
using u8=uint8_t;
using u32=uint32_t;
using s32=int32_t;
namespace Shader { enum class Stage { VertexB, Fragment }; }
struct ProgramEntry {struct Stage{Shader::Stage stage; u32 vertex_inputs;};};
""" + section(source, "VkFormat MapVertexFormat(", "\n}\n") + "\n}\n" + r"""
struct Renderer {
    VkBuffer ring;
""" + "\n".join(line(source, key) for key in ("static constexpr size_t kGameVertexStreams",
                                                 "kGameVertexStreams + 1> ring_vertex_buffers")) + r"""
    void set(VkBuffer handle) { ring = handle;
""" + line(source, "ring_vertex_buffers.fill(ring)") + r"""
    }
""" + section(source, "    static constexpr u32 kZeroStream", "    // Layouts depend only") + r"""
    void draw(const VertexLayout& layout) {
        std::vector<VkDeviceSize> vb_offsets;
        std::vector<VkBuffer> prev;
        for (u32 stream : layout.streams) {
            prev.push_back(ring);
            vb_offsets.push_back(stream==kZeroStream ? 4096 : stream*256);
        }
""" + line(source, "const auto vb_buffers = std::span<const VkBuffer>{ring_vertex_buffers}") + r"""
        assert(vb_buffers.size()==prev.size());
        for (std::size_t i=0;i<prev.size();++i) assert(vb_buffers[i]==prev[i]);
        std::vector<VkBuffer> replay;
        replay.insert(replay.end(),vb_buffers.begin(),vb_buffers.end());
        assert(replay==prev);
    }
};

int main() {
    Renderer r;
    Renderer::VertexLayout layout;
    std::array<u32,32> attribs{}, streams{};
    std::mt19937 rng(23512);
    for (u32 phase=1;phase<=2;++phase) {
        r.set(reinterpret_cast<VkBuffer>(uintptr_t(phase)));
        for (u32 i=0;i<16;++i) attribs[i]=(10u<<21)|i;
        Renderer::ComputeVertexLayoutInto({Shader::Stage::VertexB,0xffffffffu},attribs,streams,layout);
        assert(layout.streams.size()==17 && layout.streams.back()==Renderer::kZeroStream);
        r.draw(layout);
        Renderer::ComputeVertexLayoutInto({Shader::Stage::Fragment,0xffffffffu},attribs,streams,layout);
        assert(layout.streams.empty());
        r.draw(layout);
        for (int i=0;i<2048;++i) {
            for (auto& word : attribs) word=rng();
            for (auto& word : streams) word=rng();
            Renderer::ComputeVertexLayoutInto({Shader::Stage::VertexB,static_cast<u32>(rng())},
                                               attribs,streams,layout);
            r.draw(layout);
        }
    }
    std::puts("4100 layouts matched, including 17 bindings, zero bindings and ring replacement.");
}
"""
    with TemporaryDirectory() as temp:
        s, exe = Path(temp) / "check.cpp", Path(temp) / "check"
        s.write_text(cpp)
        subprocess.run([os.environ.get("CXX", "g++"), "-O2", "-std=c++20",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie", "-I", sys.argv[2],
                        str(s), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
