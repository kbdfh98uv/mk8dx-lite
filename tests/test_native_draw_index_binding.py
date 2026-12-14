#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the exact patched Vulkan binding tracker against a mock driver."""
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

s = Path(sys.argv[1]).read_text()
assert s.count("vk.vkBeginCommandBuffer(") == 1
assert s.count("vk.vkCmdBindIndexBuffer(") == 1
assert s.count("BeginDrawRecording(bi);") == 4
assert "vkCmdExecuteCommands" not in s
assert "BindDrawIndexBuffer(ring, index_offset, vk_index);" in s
assert "BindDrawIndexBuffer(ring, d.index_offset, d.index_type);" in s
tracker = s[s.index("struct DrawIndexBinding {"):s.index("struct DrawDynamicState {")]
wrapper = "\n".join(
    re.search(r"    void " + name + r"\([^\n]*\n.*?^    \}", s, re.M | re.S)[0]
    for name in ("BeginDrawRecording", "BindDrawIndexBuffer")
) + "\n    DrawIndexBinding draw_index_binding;\n"
code = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <optional>
#include <tuple>

using VkBuffer = std::uint64_t;
using VkDeviceSize = std::uint64_t;
enum VkIndexType { USHORT, UINT };
struct VkCommandBufferBeginInfo {};
using Key = std::tuple<VkBuffer,VkDeviceSize,VkIndexType>;

struct Driver {
    std::optional<Key> key;
    unsigned calls = 0;
    void vkBeginCommandBuffer(int, const VkCommandBufferBeginInfo*) { key.reset(); }
    void vkCmdBindIndexBuffer(int, VkBuffer buf, VkDeviceSize off, VkIndexType type) {
        key.emplace(buf, off, type);
        ++calls;
    }
};
''' + tracker + r'''
struct Renderer {
    Driver vk;
    // Push constants have a separate fixture; provide the begin-recording hook here.
    struct { void Invalidate() {} } draw_push_state, draw_vertex_binding;
    int cmd = 7; // deliberately reuse the same handle after begin
''' + wrapper + r'''
};

int main() {
    Renderer r;
    const VkCommandBufferBeginInfo bi{};
    for (unsigned recording = 0; recording < 256; ++recording) {
        r.BeginDrawRecording(bi);
        assert(!r.vk.key);
        std::optional<Key> previous;
        for (unsigned draw = 0; draw < 512; ++draw) {
            // Some draws do not use indices; they must not poison the binding.
            if (draw % 13 == 6) continue;
            const unsigned group = (draw / 5) % 21;
            const auto buffer = 1 + group / 7;
            const auto offset = (group % 4) * 32ull;
            const auto type = group % 3 ? USHORT : UINT;
            const Key wanted{buffer,offset,type};
            const unsigned before = r.vk.calls;
            r.BindDrawIndexBuffer(buffer,offset,type);
            assert(r.vk.key == wanted);
            assert(r.vk.calls == before + (previous != wanted));
            previous = wanted;
        }
    }
    r.BeginDrawRecording(bi);
    const auto before = r.vk.calls;
    for (unsigned i = 0; i < 512; ++i) r.BindDrawIndexBuffer(10,128,USHORT);
    assert(r.vk.calls - before == 1);
    r.BeginDrawRecording(bi);
    r.BindDrawIndexBuffer(10,128,USHORT);
    r.BindDrawIndexBuffer(10,128,UINT);
    r.BindDrawIndexBuffer(10,256,UINT);
    r.BindDrawIndexBuffer(11,256,UINT);
    assert(r.vk.calls - before == 5);
    std::printf("PASS: 256 recordings; 512 identical binds emit one driver call\n");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "binding.cpp"
    bin_path = Path(tmp) / "binding"
    src.write_text(code)
    subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-O1", "-g", "-Wall", "-Wextra",
                    "-Werror", "-fsanitize=address,undefined", "-no-pie", str(src), "-o", str(bin_path)],
                   check=True, timeout=120)
    subprocess.run([str(bin_path)], check=True, timeout=30)
