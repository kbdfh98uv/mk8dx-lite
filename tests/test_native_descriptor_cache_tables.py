#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the patched renderer descriptor caches with the previous implementation.

Pass the complete before/after vk_shadow_backend.cpp sources. This runs only
the two cache implementations against synthetic readers, without Vulkan.
"""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile


def extract(path):
    source = path.read_text()
    first = source.index("std::atomic<u64> g_desc_generation{1};")
    end = source.index("/// The render thread's vertex uploads", first)
    return source[first:end]


FIXTURE = r"""
#include <array>
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <memory>
#include <new>
#include <string_view>
#include <thread>

using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
struct AllocationLog {
    size_t count{}, bytes{};
};
thread_local AllocationLog* log_allocations = nullptr;
void* operator new(size_t n) {
    if (void* ptr = std::malloc(n)) {
        if (log_allocations) {
            ++log_allocations->count;
            log_allocations->bytes += n;
        }
        return ptr;
    }
    throw std::bad_alloc{};
}
void operator delete(void* ptr) noexcept { std::free(ptr); }
void operator delete(void* ptr, size_t) noexcept { std::free(ptr); }
namespace Core::NvnHost {
    thread_local unsigned calls{};
    thread_local u64 pool_generation = 1;
    bool Read(bool texture, u32 id, void* out) {
        ++calls;
        auto* bytes = static_cast<u8*>(out);
        for (int i = 0; i < 32; ++i)
            bytes[i] = static_cast<u8>(((id >> (i % 4 * 8)) ^ (i * 17)) + texture + pool_generation);
        return (id + pool_generation + texture) % 13 != 0;
    }
    bool ReadTextureDescriptor(u32 id, void* out) { return Read(true, id, out); }
    bool ReadSamplerDescriptor(u32 id, void* out) { return Read(false, id, out); }
}
namespace before {
@BEFORE@
}
namespace after {
@AFTER@
bool lookup(bool texture, u32 id, void* out) {
    return texture ? CachedDescriptor<true>(id, out) : CachedDescriptor<false>(id, out);
}
}
struct Sample {
    bool ok{};
    unsigned reads{};
    std::array<u8, 32> bytes;
};
template <auto lookup>
Sample Check(bool texture, u32 id) {
    Sample result{};
    result.bytes.fill(0x5a);
    const auto old = Core::NvnHost::calls;
    result.ok = lookup(texture, id, result.bytes.data());
    result.reads = Core::NvnHost::calls - old;
    return result;
}
int main(int argc, char** argv) {
    const bool disabled = argc > 1 && std::string_view{argv[1]} == "disabled";
    const size_t textures = 8192 * sizeof(before::DescCache::Entry);
    const size_t samplers = 4096 * sizeof(before::DescCache::Entry);
    for (unsigned kind = 0; kind < 4; ++kind) {
        // Fresh thread for each mixture, so allocation logs capture first use.
        std::thread([&] {
            AllocationLog old{}, now{};
            for (unsigned i = 0; i < 16384 && kind != 3; ++i) {
                const bool texture = kind == 0 || (kind == 2 && i % 2 == 0);
                // Repeated hits, collisions between IDs sharing slots, failures,
                // and generation changes. Also exercise the complete u32 key.
                const u32 id = (i % 4 == 3 ? 0x80000000u : 0u) + (i / 12 % 37) +
                               (i % 48 >= 24 ? (texture ? 8192 : 4096) : 0);
                const u64 gen = i / 108 + 1;
                Core::NvnHost::pool_generation = gen;
                before::g_desc_generation.store(gen, std::memory_order_relaxed);
                after::g_desc_generation.store(gen, std::memory_order_relaxed);
                log_allocations = &old;
                const auto a = Check<before::CachedDescriptor>(texture, id);
                log_allocations = &now;
                const auto b = Check<after::lookup>(texture, id);
                log_allocations = nullptr;
                assert(a.ok == b.ok && a.bytes == b.bytes && a.reads == b.reads);
                if (!disabled && !a.ok) {
                    std::array<u8, 32> untouched;
                    untouched.fill(0x5a);
                    assert(a.bytes == untouched);
                }
            }
            assert(old.bytes == (disabled || kind == 3 ? 0 : textures + samplers));
            assert(old.count == (disabled || kind == 3 ? 0 : 1));
            const size_t expected = disabled || kind == 3 ? 0
                                    : kind == 0 ? textures : kind == 1 ? samplers
                                    : textures + samplers;
            assert(now.bytes == expected);
            assert(now.count == (disabled || kind == 3 ? 0 : kind == 2 ? 2 : 1));
            std::cout << "case " << kind << ": " << old.bytes << " -> "
                      << now.bytes << " allocated cache bytes\n";
        }).join();
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    fixture = FIXTURE.replace("@BEFORE@", extract(args.before)).replace("@AFTER@", extract(args.after))
    with tempfile.TemporaryDirectory() as scratch:
        source = Path(scratch) / "fixture.cpp"
        exe = Path(scratch) / "fixture"
        source.write_text(fixture)
        compiler = shlex.split(os.environ.get("CXX", "c++"))
        flags = ["-std=c++20", "-O2", "-pthread"]
        if args.sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run([*compiler, *flags, str(source), "-o", str(exe)], check=True)
        for value, name in (("1", "enabled"), ("0", "disabled")):
            subprocess.run([str(exe), name], check=True,
                           env={**os.environ, "KARTRECOMP_DESC_CACHE": value})


if __name__ == "__main__":
    main()
