#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare exact renderer binding builders before/after uniform range caching."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

FIXTURE = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <limits>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkShaderStageFlags = u32;
enum VkDescriptorType {
    VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
    VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER,
    VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE
};
struct VkDescriptorSetLayoutBinding {
    u32 binding;
    VkDescriptorType type;
    u32 count;
    VkShaderStageFlags flags;
    const void* immutable;
    bool operator==(const VkDescriptorSetLayoutBinding&) const = default;
};
namespace Shader {
struct Desc { u32 count, index, cbuf_index; };
struct Info {
    static constexpr u32 MAX_CBUFS = 18;
    std::array<u32, MAX_CBUFS> constant_buffer_used_sizes{};
    std::vector<Desc> constant_buffer_descriptors, storage_buffers_descriptors,
        texture_buffer_descriptors, image_buffer_descriptors, texture_descriptors, image_descriptors;
};
}

@OLD@
@NEW@

int main() {
    static_assert(sizeof(before::DescriptorRef) == sizeof(after::DescriptorRef));
    const std::array<u32, 13> edge{
        0, 1, 15, 16, 17, 255, 256, 65520, 65521, 65535, 65536, 65537,
        std::numeric_limits<u32>::max(),
    };
    size_t uniform_count = 0, total = 0;
    for (u32 trial=0; trial < 2048; ++trial) {
        before::ProgramEntry old;
        after::ProgramEntry now;
        std::vector<VkDescriptorSetLayoutBinding> old_bindings, now_bindings;
        std::array<Shader::Info, 6> stages;
        u32 ob = 0, nb = 0;
        for (u32 stage = 0; stage < stages.size(); ++stage) {
            auto& info = stages[stage];
            for (u32 slot = 0; slot < info.constant_buffer_used_sizes.size(); ++slot) {
                info.constant_buffer_used_sizes[slot] =
                    trial % 2 ? edge[(slot + stage + trial) % edge.size()] :
                    ((trial + 3) * (slot + 77) * (stage + 7)) % 131072;
            }
            std::array lists{&info.constant_buffer_descriptors, &info.storage_buffers_descriptors,
                &info.texture_buffer_descriptors, &info.image_buffer_descriptors,
                &info.texture_descriptors, &info.image_descriptors};
            for (u32 k = 0; k < lists.size(); ++k) {
                for (u32 n = 0, count = (trial >> ((k + stage) % 6)) % 9; n < count; ++n) {
                    const u32 slot = (trial + n * (trial % 3) + stage * 7) % info.MAX_CBUFS;
                    lists[k]->push_back({1 + (n + k) % 8, slot, (slot + n % 3) % 20});
                }
            }
            before::AppendProgramBindings(old, old_bindings, info, 1u << stage, stage, ob);
            after::AppendProgramBindings(now, now_bindings, info, 1u << stage, stage, nb);
        }
        assert(ob == nb && old_bindings == now_bindings);
        assert(old.descriptors.size() == now.descriptors.size());
        assert(old.draw_image_elements == now.draw_image_elements);
        assert(old.draw_buffer_infos == now.draw_buffer_infos);
        assert(old.unsupported_resources == now.unsupported_resources);
        for (size_t i = 0; i < old.descriptors.size(); ++i) {
            const auto& a = old.descriptors[i];
            const auto& b = now.descriptors[i];
            assert(a.type == b.type && a.count == b.count && a.stage_index == b.stage_index);
            if (a.type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER) {
                const auto& info = stages[a.stage_index];
                @OLD_DRAW@
                @NEW_DRAW@
                assert(slot == cb.index && new_size == size);
                ++uniform_count;
            } else {
                assert(a.desc_index == b.desc_index && a.fallback_uniform_write == b.buffer_arg);
            }
            ++total;
        }
    }
    std::cout << total << " equivalent bindings, including " << uniform_count
              << " uniform slot/range pairs; " << sizeof(before::DescriptorRef)
              << " bytes per descriptor in both implementations\n";
}
"""


def extract(path, name):
    source = path.read_text()
    start = source.index("constexpr u32 kNoFallbackUniformWrite")
    end = source.index("\n};", source.index("struct DescriptorRef", start)) + 3
    declaration = source[start:end]
    begin = source.index("    static void AppendProgramBindings(")
    end = source.index("\n    }\n", begin) + len("\n    }\n")
    body = source[begin:end]
    program = """struct ProgramEntry {
        std::vector<DescriptorRef> descriptors;
        size_t draw_image_elements{};
        u32 draw_buffer_infos{};
        bool unsupported_resources{};
    };"""
    begin = source.index("            if (d.type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER) {")
    end = source.index("std::optional<u64> off;", begin)
    draw = source[source.index("\n", begin):end].strip()
    draw = draw.replace("stage.info", "info")
    draw = draw.replace("d.", "a." if name == "before" else "b.")
    if name == "after":
        draw = draw.replace("const u64 size =", "const u64 new_size =")
    return f"namespace {name} {{\n{declaration}\n{program}\n{body}\n}}", draw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    old, old_draw = extract(args.before, "before")
    new, new_draw = extract(args.after, "after")
    fixture = (FIXTURE.replace("@OLD@", old).replace("@NEW@", new)
               .replace("@OLD_DRAW@", old_draw).replace("@NEW_DRAW@", new_draw))
    with tempfile.TemporaryDirectory() as scratch:
        src, exe = Path(scratch) / "test.cpp", Path(scratch) / "test"
        src.write_text(fixture)
        flags = ["-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror"]
        if args.sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run([*shlex.split(os.environ.get("CXX", "c++")), *flags, str(src), "-o", str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
