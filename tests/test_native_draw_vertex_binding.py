#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check vertex binding suppression against the exact patched native renderer."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

s = Path(sys.argv[1]).read_text()
assert s.count("vk.vkCmdBindVertexBuffers(") == 1
assert s.count("BindDrawVertexBuffers(") == 4
assert "vkCmdBindVertexBuffers2" not in s and "vkCmdExecuteCommands" not in s
assert s.count("BeginDrawRecording(bi);") == 4
struct = re.search(r"struct DrawVertexBinding \{.*?\n\};", s, re.S)[0]
wrap = "\n".join(
    re.search(r"    void " + name + r"\(.*?^    \}", s, re.M | re.S)[0]
    for name in ("BindDrawVertexBuffers", "BeginDrawRecording")
) + "\n    DrawVertexBinding draw_vertex_binding;\n"
code = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>

using u32 = std::uint32_t;
using VkBuffer = std::uint64_t;
using VkDeviceSize = std::uint64_t;
struct VkCommandBufferBeginInfo {};

struct Driver {
    std::array<VkBuffer,32> vb{};
    std::array<VkDeviceSize,32> off{};
    unsigned calls = 0;
    void vkBeginCommandBuffer(int, const VkCommandBufferBeginInfo*) { vb.fill(0); off.fill(0); }
    void vkCmdBindVertexBuffers(int, u32 first, u32 n, const VkBuffer* buffers, const VkDeviceSize* offsets) {
        assert(first == 0 && n > 0 && n <= vb.size());
        std::copy_n(buffers, n, vb.begin()); std::copy_n(offsets, n, off.begin()); ++calls;
    }
};
''' + struct + r'''
struct Renderer {
    Driver vk;
    int cmd = 7;
    struct { void Invalidate() {} } draw_index_binding, draw_push_state;
''' + wrap + r'''
};

int main() {
    Renderer r;
    const VkCommandBufferBeginInfo bi{};
    std::array<VkBuffer,32> buffers{};
    std::array<VkDeviceSize,32> offsets{};
    for (unsigned frame=0; frame<128; ++frame) {
        r.BeginDrawRecording(bi);
        std::array<VkBuffer,32> want_buf{};
        std::array<VkDeviceSize,32> want_off{};
        for (unsigned draw=0; draw<256; ++draw) {
            const unsigned g=draw/6;
            const unsigned n=(draw%6==2) ? g%8 : g%23;
            for (unsigned j=0;j<n;++j) {
                buffers[j]=1+((g/3+j)%5);
                offsets[j]=(g/2+j)*16ull;
            }
            const auto before=r.vk.calls;
            r.BindDrawVertexBuffers(n,buffers.data(),offsets.data());
            if (!n) assert(r.vk.calls==before);
            if (n>16) assert(r.vk.calls==before+1);
            std::copy_n(buffers.begin(),n,want_buf.begin());
            std::copy_n(offsets.begin(),n,want_off.begin());
            assert(r.vk.vb==want_buf && r.vk.off==want_off);
        }
    }
    r.BeginDrawRecording(bi);
    const auto before=r.vk.calls;
    for (unsigned draw=0;draw<512;++draw)
        r.BindDrawVertexBuffers(draw%5==0?8:1,buffers.data(),offsets.data());
    assert(r.vk.calls == before+1);
    r.BeginDrawRecording(bi);
    r.BindDrawVertexBuffers(1,buffers.data(),offsets.data());
    assert(r.vk.calls == before+2);
    std::puts("PASS: 32768 vertex-bind cases; 512 identical prefixes emitted one bind");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    src, exe = Path(tmp) / "model.cpp", Path(tmp) / "model"
    src.write_text(code)
    subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-O1", "-g", "-Wall", "-Wextra",
                    "-Werror", "-fsanitize=address,undefined", "-no-pie", str(src), "-o", str(exe)],
                   check=True, timeout=120)
    subprocess.run([str(exe)], check=True, timeout=30)
