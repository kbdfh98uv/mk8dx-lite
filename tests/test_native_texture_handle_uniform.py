#!/usr/bin/env python3
"""Verify per-stage texture-handle upload reuse with synthetic draw data."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

HEADER = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <optional>
#include <random>
#include <vector>
using u64 = uint64_t;
using u32 = uint32_t;
using u8 = uint8_t;
constexpr u32 kTextureHandleBase = 0x20;
"""

BODY = r"""
struct Ring {
    std::vector<u8> memory = std::vector<u8>(1024 * 1024, 0xa5);
    u8* ring_ptr = memory.data();
    static constexpr u64 kFlight = 512 * 1024;
    u64 ubo_align = 256, head = 0, limit = kFlight, allocations = 0, written = 0;

    std::optional<u64> Allocate(u64 bytes, u64 align) {
        const auto off = (head + align - 1) & ~(align - 1);
        if (off + bytes > limit) return std::nullopt;
        head = off + bytes;
        ++allocations;
        written += bytes;
        return off;
    }

    // PRODUCTION_UPLOAD

    std::array<TextureHandleUpload, 6> texture_handle_uploads;
    void Reset(unsigned flight) {
        head = flight * kFlight;
        limit = head + kFlight;
        std::fill(memory.begin() + head, memory.begin() + limit, 0xa5);
        allocations = written = 0;
        // PRODUCTION_RESET
    }

    static bool Reusable(u64 size, u32 slot, bool storage) {
        struct { struct { std::vector<int> storage_buffers_descriptors; } info; } stage;
        if (storage) stage.info.storage_buffers_descriptors.push_back(0);
        return /* PRODUCTION_CONDITION */;
    }

    void Check(unsigned flight, u64 off, size_t bytes, const std::array<u64, 32>& handles) {
        assert(off % ubo_align == 0 && off >= flight * kFlight && off + bytes <= head);
        std::vector<u8> ref(bytes, 0);
        for (size_t i = 0; i < handles.size() && kTextureHandleBase + (i + 1) * 8 <= bytes; ++i) {
            std::memcpy(ref.data() + kTextureHandleBase + i * 8, &handles[i], 8);
        }
        assert(std::memcmp(memory.data() + off, ref.data(), bytes) == 0);
    }
};

int main() {
    Ring ring;
    std::array<u64, 32> handles{};
    for (u64 size : {0, 16, 288})
        for (u32 slot = 0; slot < 32; ++slot)
            for (bool storage : {false, true})
                assert(Ring::Reusable(size, slot, storage) == (size && slot == 2 && !storage));
    std::mt19937_64 rng(184);
    for (unsigned frame = 0; frame < 128; ++frame) {
        ring.Reset(frame % 2);
        for (unsigned i = 0; i < 512; ++i) {
            const unsigned stage = i % 6;
            size_t size = (i % 16 < 12) ? 64 + stage * 8 : 1 + rng() % 512;
            if (i % 5 == 0) handles[rng() % handles.size()] = rng();
            const auto off = ring.TextureHandleUniformOffset(size, handles, ring.texture_handle_uploads[stage]);
            assert(off);
            ring.Check(frame % 2, *off, size, handles);
        }
    }
    ring.Reset(0);
    auto& last = ring.texture_handle_uploads[0];
    const auto first = ring.TextureHandleUniformOffset(43, handles, last);
    assert(first);
    handles[1] ^= 1; // past the one complete handle, so the 3 trailing bytes stay zero
    assert(ring.TextureHandleUniformOffset(43, handles, last) == first);
    ring.Check(0, *first, 43, handles);
    ring.limit = ring.head;
    auto changed = handles;
    changed[0] ^= 1;
    assert(!ring.TextureHandleUniformOffset(43, changed, last));
    assert(ring.TextureHandleUniformOffset(43, handles, last) == first);
    ring.Check(0, *first, 43, handles);

    ring.Reset(1);
    for (unsigned i = 0; i < 1024; ++i) {
        const auto off = ring.TextureHandleUniformOffset(288, handles, last);
        assert(off);
        ring.Check(1, *off, 288, handles);
    }
    assert(ring.allocations == 1 && ring.written == 288);
    puts("65,536 synthetic draws matched; 1,024 equal uploads: 288 KiB -> 288 bytes");
}
"""


def extract(source, marker, closing):
    start = source.index(marker)
    end = source.index(closing, start) + len(closing)
    return source[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    src = args.source.read_text(encoding="utf-8")
    funcs = [extract(src, marker, "\n}") for marker in (
        "constexpr size_t TextureHandleCount(", "void WriteTextureHandleCbuf(",
    )]
    helper = extract(src, "    struct TextureHandleUpload {", "\n    };")
    helper += "\n" + extract(src, "    std::optional<u64> TextureHandleUniformOffset(", "\n    }")
    reset = extract(src, "        for (auto& upload : texture_handle_uploads)", "\n").strip()
    call = src.index("                    off = TextureHandleUniformOffset(")
    start = src.rindex("} else if (", 0, call) + len("} else if (")
    condition = src[start:src.index(") {", start)]
    program = BODY.replace("    // PRODUCTION_UPLOAD", helper)
    program = program.replace("// PRODUCTION_RESET", reset).replace("/* PRODUCTION_CONDITION */", condition)
    with tempfile.TemporaryDirectory() as work:
        cpp = Path(work) / "texture.cpp"
        cpp.write_text("\n".join((HEADER, *funcs, program)), encoding="utf-8")
        exe = cpp.with_suffix("")
        flags = ["-O3"] if not args.sanitize else [
            "-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        ]
        compiler = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*compiler, "-std=c++20", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
