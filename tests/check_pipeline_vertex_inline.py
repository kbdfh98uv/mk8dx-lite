#!/usr/bin/env python3
"""Verify prebuild's inline vertex-input arenas against the heap-only path."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def main():
    renderer, vulkan_headers = map(Path, sys.argv[1:])
    text = renderer.read_text()
    start = text.index("    template <class T>\n    class PipelineVertexArena")
    end = text.index("    // Native primitive modes", start)
    arena = text[start:end].replace("    public:", "    public:\n"
        "        size_t Blocks() const { return blocks.size(); }", 1)
    pattern = r"        std::array<VkVertexInputAttributeDescription, \d+> inline_attrs;\n" \
              r"        std::array<VkVertexInputBindingDescription, \d+> inline_binds;\n" \
              r"        PipelineVertexArena<VkVertexInputAttributeDescription> queued_attrs.*\n" \
              r"        PipelineVertexArena<VkVertexInputBindingDescription> queued_binds.*\n"
    declarations = re.search(pattern, text).group()
    harness = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstring>
#include <iostream>
#include <memory>
#include <span>
#include <vector>
#include <vulkan/vulkan.h>
""" + arena + r"""
using A = VkVertexInputAttributeDescription;
using B = VkVertexInputBindingDescription;
struct Job {
    std::span<const A> attrs;
    std::span<const B> binds;
};

void check(unsigned seed, size_t count, bool small) {
""" + declarations + r"""
    PipelineVertexArena<A> old_attrs;
    PipelineVertexArena<B> old_binds;
    std::array<Job, 64> before, after;
    std::array<A, 32> a;
    std::array<B, 16> b;
    for (size_t job = 0; job < count; ++job) {
        const size_t na = small ? 8 : (seed + job * 29) % (a.size() + 1);
        const size_t nb = small ? 4 : (seed + job * 11) % (b.size() + 1);
        for (unsigned i = 0; i < na; ++i)
            a[i] = {i, static_cast<uint32_t>(job), VK_FORMAT_R8G8B8A8_UNORM, seed + 4*i};
        for (unsigned i = 0; i < nb; ++i)
            b[i] = {i, seed + 8*i, job % 2 ? VK_VERTEX_INPUT_RATE_INSTANCE : VK_VERTEX_INPUT_RATE_VERTEX};
        auto attrs = std::span{a}.first(na);
        auto binds = std::span{b}.first(nb);
        before[job] = {old_attrs.Keep(attrs), old_binds.Keep(binds)};
        after[job] = {queued_attrs.Keep(attrs), queued_binds.Keep(binds)};
    }
    // Check every span after all blocks have grown, as the worker would.
    for (size_t job = 0; job < count; ++job) {
        const auto [oa, ob] = before[job];
        const auto [aa, ab] = after[job];
        assert(oa.size() == aa.size() && ob.size() == ab.size());
        for (size_t i = 0; i < oa.size(); ++i)
            assert(oa[i].location == aa[i].location && oa[i].binding == aa[i].binding &&
                   oa[i].format == aa[i].format && oa[i].offset == aa[i].offset);
        for (size_t i = 0; i < ob.size(); ++i)
            assert(ob[i].binding == ab[i].binding && ob[i].stride == ab[i].stride &&
                   ob[i].inputRate == ab[i].inputRate);
    }
    const size_t old_blocks = old_attrs.Blocks() + old_binds.Blocks();
    const size_t new_blocks = queued_attrs.Blocks() + queued_binds.Blocks();
    if (small && count == 4) {
        assert(old_blocks == 6 && new_blocks == 0);
        std::cout << "PASS: four pipelines: " << old_blocks << " -> " << new_blocks
                  << " heap data blocks\n";
    } else if (small && count == 64) {
        assert(new_blocks < old_blocks);
        std::cout << "PASS: 64 pipelines: " << old_blocks << " -> " << new_blocks
                  << " heap data blocks\n";
    }
}

int main() {
    check(8, 4, true);
    check(8, 64, true);
    for (unsigned seed = 0; seed < 512; ++seed) check(seed, seed % 65, false);
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        src.write_text(harness)
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-O1", "-g", "-Wall", "-Wextra",
                        "-Werror", "-fno-pie", "-no-pie", "-fsanitize=address,undefined",
                        "-I" + str(vulkan_headers), str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
