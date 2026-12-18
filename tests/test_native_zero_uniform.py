#!/usr/bin/env python3
"""Exercise the native immutable zero-uniform ring path with synthetic draws."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

PROGRAM = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <optional>
#include <vector>
using u64 = uint64_t;
using u32 = uint32_t;
struct Ring {
    std::vector<unsigned char> arena = std::vector<unsigned char>(1u << 20, 0xa5);
    unsigned char* ring_ptr = arena.data();
    u64 zero_uniform_offset = 0, zero_uniform_size = 0;
    u64 ubo_align = 256, head = 0, limit = 1u << 19, allocations = 0, written = 0;
    std::optional<u64> Allocate(u64 size, u64 align) {
        u64 start = (head + align - 1) & ~(align - 1);
        if (start + size > limit) return std::nullopt;
        head = start + size;
        ++allocations;
        written += size;
        return start;
    }

    // PRODUCTION_HELPER

    void Reset(unsigned flight) {
        head = flight * (1u << 19);
        limit = head + (1u << 19);
        // PRODUCTION_RESET
        std::fill(arena.begin() + head, arena.begin() + limit, 0xa5);
        allocations = written = 0;
    }

    static bool Reusable(u64 size, u32 slot, int nvn_stage, bool storage) {
        struct { struct { std::vector<int> storage_buffers_descriptors; } info; } stage;
        if (storage) stage.info.storage_buffers_descriptors.push_back(1);
        return /* PRODUCTION_CONDITION */;
    }

    void Check(u64 off, u64 size) const {
        assert(off % ubo_align == 0);
        assert(std::all_of(arena.begin()+off, arena.begin()+off+size, [](auto byte) { return byte == 0; }));
    }
};

int main() {
    Ring ring;
    for (u64 size : {0, 16, 512}) {
        for (u32 slot = 0; slot < 32; ++slot) {
            for (int stage = 0; stage < 6; ++stage) {
                for (bool storage : {false, true}) {
                    const bool expected = size && !storage && slot != 2 && (slot != 0 || stage == 5);
                    assert(Ring::Reusable(size, slot, stage, storage) == expected);
                }
            }
        }
    }
    for (unsigned frame = 0; frame < 128; ++frame) {
        ring.Reset(frame % 2);
        std::vector<std::pair<u64, u64>> spans;
        for (unsigned i = 0; i < 256; ++i) {
            u64 size = (1 + ((i * 37 + frame) % 193)) * 16;
            auto offset = ring.ZeroUniformOffset(size);
            assert(offset && *offset >= (frame % 2) * (1u << 19) && *offset + size <= ring.head);
            ring.Check(*offset, size);
            spans.emplace_back(*offset, size);
        }
        for (auto [offset, size] : spans) ring.Check(offset, size);
    }
    ring.Reset(1);
    auto first = ring.ZeroUniformOffset(64);
    assert(first);
    ring.limit = ring.head;
    assert(!ring.ZeroUniformOffset(256));
    assert(ring.ZeroUniformOffset(32) == first);
    ring.Check(*first, 64);
    ring.Reset(0);
    for (unsigned i = 0; i < 512; ++i) {
        auto off = ring.ZeroUniformOffset(1024);
        assert(off && *off == 0);
        ring.Check(*off, 1024);
    }
    assert(ring.allocations == 1 && ring.written == 1024 && ring.head == 1024);
    puts("32,768 mixed uploads matched; 512 equal UBOs: 512 -> 1 allocation, 512 -> 1 KiB of zero writes");
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    src = args.source.read_text(encoding="utf-8")
    start = src.index("    std::optional<u64> ZeroUniformOffset(")
    end = src.index("\n    }", start) + len("\n    }")
    helper = src[start:end]
    start = src.index("        zero_vertex_offset.reset();") + len("        zero_vertex_offset.reset();\n")
    reset = src[start:src.index("\n", start)].strip()
    assert reset == "zero_uniform_size = 0;"
    call = src.index("                    off = ZeroUniformOffset(size);")
    start = src.rindex("} else if (", 0, call) + len("} else if (")
    end = src.index(") {", start)
    condition = src[start:end]
    program = PROGRAM.replace("    // PRODUCTION_HELPER", helper)
    program = program.replace("// PRODUCTION_RESET", reset).replace("/* PRODUCTION_CONDITION */", condition)

    with tempfile.TemporaryDirectory() as work:
        cpp = Path(work) / "zero.cpp"
        cpp.write_text(program, encoding="utf-8")
        exe = cpp.with_suffix("")
        flags = ["-O3"] if not args.sanitize else [
            "-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        ]
        compiler = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*compiler, "-std=c++20", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
