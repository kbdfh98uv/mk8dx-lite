#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the assembled scissor transform and count its rounding operations."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]).read_text()
assert source.count("scissor_memo.Reuse(st.scissor, pass_scale, vx, pillar_x)") == 1
start = source.index("    static u32 ScaleDim(")
end = source.index("    /// Ultra quality: shadow maps", start)
methods = source[start:end].replace("std::lround(", "CountRound(")
header = r"""
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
using s32 = std::int32_t;
using u32 = std::uint32_t;
struct VkRect2D {
    struct { s32 x, y; } offset;
    struct { u32 width, height; } extent;
};
unsigned round_calls = 0;
long CountRound(double x) { ++round_calls; return std::lround(x); }
struct Renderer {
"""
body = r"""
};
bool Equal(VkRect2D a, VkRect2D b) {
    return a.offset.x == b.offset.x && a.offset.y == b.offset.y &&
           a.extent.width == b.extent.width && a.extent.height == b.extent.height;
}
int main() {
    Renderer::DrawScissorMemo memo;
    const std::array<s32, 4> base{17, 25, 853, 473};
    unsigned count = 0;
    for (float sy : {0.0f, .4f, .5f, .75f, .9999f, 1.0f, 1.25f}) {
        for (float sx : {.25f, .8f, 1.0f, 1.25f}) {
            for (float x : {-30.5f, -0.0f, 0.0f, 20.25f, 72.5f}) {
                for (s32 delta : {-1040, -473, -25, -1, 0, 1, 17, 500}) {
                    for (unsigned field = 0; field < base.size(); ++field) {
                        auto rect = base;
                        rect[field] += delta;
                        const auto expected = Renderer::DrawScissor(rect.data(), sy, sx, x);
                        for (unsigned repeat = 0; repeat < 12; ++repeat) {
                            const auto result = memo.Reuse(rect.data(), sy, sx, x);
                            assert(Equal(expected, result));
                            ++count;
                        }
                    }
                }
            }
        }
    }
    assert(count == 53760);
    constexpr unsigned stable = 512;
    Renderer::DrawScissorMemo fresh;
    round_calls = 0;
    for (unsigned i = 0; i < stable; ++i)
        fresh.Reuse(base.data(), .5f, .625f, 36.5f);
    assert(round_calls == 4);  // Without reuse: four roundings per draw.
    // A unit-scale draw is computed directly and cannot poison the scaled memo.
    fresh.Reuse(base.data(), 1.0f, 1.0f, 0.0f);
    fresh.Reuse(base.data(), .5f, .625f, 36.5f);
    assert(round_calls == 4);
    std::printf("%u exact comparisons; %u -> %u roundings for %u repeated draws\n",
                count, 4 * stable, round_calls, stable);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    src, exe = Path(tmp) / "scissor.cpp", Path(tmp) / "scissor"
    src.write_text(header + methods + body)
    subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-no-pie", str(src), "-o", str(exe)],
                   check=True, timeout=120)
    subprocess.run([str(exe)], check=True, timeout=30)
