#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check exact Vulkan draw-constant call suppression with a mock recorder."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

s = Path(sys.argv[1]).read_text()
assert s.count("vk.vkCmdPushConstants(") == 2
assert s.count("WriteOtherPushConstants(") == 9
assert s.count("vk.vkBeginCommandBuffer(") == 1
assert s.count("BeginDrawRecording(bi);") == 4
assert "vkCmdPushConstants2" not in s and "vkCmdExecuteCommands" not in s
assert "PushDrawConstants(prog->layout, push);" in s
struct = re.search(r"struct DrawPushState \{.*?\n\};", s, re.S)[0]
wrap = "\n".join(
    re.search(r"    void " + name + r"\(.*?^    \}", s, re.M | re.S)[0]
    for name in ("PushDrawConstants", "WriteOtherPushConstants", "BeginDrawRecording")
) + "\n    DrawPushState draw_push_state;\n"
code = r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>

using u8 = std::uint8_t;
using u32 = std::uint32_t;
using VkPipelineLayout = unsigned;
using VkShaderStageFlags = unsigned;
constexpr VkShaderStageFlags VK_SHADER_STAGE_ALL_GRAPHICS = 0x1f;
constexpr unsigned kPushSize = 48;
struct VkCommandBufferBeginInfo {};

struct Driver {
    std::array<u8, kPushSize> bytes{};
    VkPipelineLayout layout = 0;
    unsigned calls = 0;
    void vkBeginCommandBuffer(int, const VkCommandBufferBeginInfo*) {
        bytes.fill(0x55);
        layout = ~0u;
    }
    void vkCmdPushConstants(int, VkPipelineLayout next, VkShaderStageFlags,
                            u32 off, u32 n, const void* data) {
        assert(off + n <= bytes.size());
        layout = next;
        std::memcpy(bytes.data() + off, data, n);
        ++calls;
    }
};
''' + struct + r'''
struct Renderer {
    Driver vk;
    int cmd = 7;
    struct { void Invalidate() {} } draw_index_binding, draw_vertex_binding;
''' + wrap + r'''
};

int main() {
    Renderer r;
    const VkCommandBufferBeginInfo bi{};
    unsigned draws = 0;
    for (unsigned frame = 0; frame < 128; ++frame) {
        r.BeginDrawRecording(bi);
        bool miss = true;
        DrawPushState::Payload value{};
        VkPipelineLayout layout = 1;
        for (unsigned n = 0; n < 256; ++n) {
            if (n % 7 == 3) {
                value[(n + frame) % value.size()] ^= static_cast<u8>(1u << (n % 8));
                miss = true;
            }
            if (n % 11 == 4) {
                layout ^= 3;
                miss = true;
            }
            if (n % 17 == 9) {
                const unsigned alternate = 0xddccaa00 | n;
                r.WriteOtherPushConstants(11, 4, (n % 12) * 4, 4, &alternate);
                miss = true;
            }
            const auto before = r.vk.calls;
            r.PushDrawConstants(layout, value);
            assert(r.vk.calls == before + miss);
            assert(r.vk.layout == layout && r.vk.bytes == value);
            miss = false;
            ++draws;
        }
    }
    r.BeginDrawRecording(bi);
    const auto before = r.vk.calls;
    for (unsigned n = 0; n < 512; ++n) r.PushDrawConstants(1, {});
    assert(r.vk.calls == before + 1);
    r.BeginDrawRecording(bi);
    r.PushDrawConstants(1, {});
    assert(r.vk.calls == before + 2);
    // An identical final payload after a partial write must still be emitted.
    unsigned zero = 0;
    r.WriteOtherPushConstants(1, 1, 0, 4, &zero);
    r.PushDrawConstants(1, {});
    assert(r.vk.calls == before + 4);
    std::printf("PASS: %u draws, 128 recordings; 512 repeats emitted one update\n", draws);
}
'''
with tempfile.TemporaryDirectory() as tmp:
    src, exe = Path(tmp) / "model.cpp", Path(tmp) / "model"
    src.write_text(code)
    subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-O1", "-g", "-Wall", "-Wextra",
                    "-Werror", "-fsanitize=address,undefined", "-no-pie", str(src), "-o", str(exe)],
                   check=True, timeout=120)
    subprocess.run([str(exe)], check=True, timeout=30)
