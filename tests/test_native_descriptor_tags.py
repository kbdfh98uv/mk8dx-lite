#!/usr/bin/env python3
"""Compare original and compact per-thread descriptor caches with synthetic bytes."""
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
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <random>
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;
"""

BODY = r"""
template<size_t Count>
struct OriginalTable {
    std::array<DescCacheEntry, Count> entries;
    template<typename Reader>
    bool Read(u64 gen, u32 id, void* out, Reader read) {
        auto& e = entries[id & (Count - 1)];
        if (e.gen != gen || e.id != id) {
            e.ok = read(id, e.raw.data());
            e.gen = gen;
            e.id = id;
        }
        if (e.ok) std::memcpy(out, e.raw.data(), 32);
        return e.ok;
    }
};

template<size_t Count>
void Test(bool bench) {
    auto prev = std::make_unique<OriginalTable<Count>>();
    auto next = std::make_unique<DescCacheTable<Count>>();
    static_assert(sizeof(*next) == 40 * Count + 8);
    std::printf("%zu slots: %zu -> %zu bytes\n", Count, sizeof(*prev), sizeof(*next));
    std::mt19937 rng(182 + Count);
    size_t reads[2]{};
    const auto check = [&](u64 gen, u32 id, bool ok, u32 mark) {
        std::array<u8, 32> a, b;
        a.fill(0xcd);
        b.fill(0xcd);
        const auto reader = [&](unsigned which) {
            return [&, which](u32 i, u8* out) {
                ++reads[which];
                if (ok) for (unsigned j = 0; j < 32; ++j) out[j] = (i >> (j % 20)) ^ j ^ mark;
                return ok;
            };
        };
        bool x = prev->Read(gen, id, a.data(), reader(0));
        bool y = next->Read(gen, id, b.data(), reader(1));
        assert(x == y && a == b && reads[0] == reads[1]);
    };

    constexpr u64 period = 1ULL << 30;
    check(1, 0, false, 0);
    check(1, 0, true, 1); // cache the failed read
    check(1, Count, true, 2); // collide with ID 0
    check(1, 0, true, 3);
    check(period + 1, 0, true, 4); // same low bits, different epoch
    check(period + 1, 0, false, 5);
    check(5 * period + 1, 0, false, 6); // worker skipped multiple epochs
    check(5 * period + 1, 0, true, 7);
    check(UINT64_MAX, UINT32_MAX, true, 8);
    check(0, UINT32_MAX, false, 9);
    check(0, UINT32_MAX, true, 10);

    const std::array<u64, 8> gens{1, 2, period - 1, period, period + 1, 2 * period + 1,
                                  UINT64_MAX - 1, UINT64_MAX};
    for (u64 gen : gens) {
        for (u32 i = 0; i < 16384; ++i) {
            u32 id = i % 4 == 0 ? static_cast<u32>(rng()) : (i + i / 64) % 64;
            check(gen, id, i % 13 != 0, i);
        }
    }

    if (!bench) return;
    const auto timings = [&](auto& table, size_t n, u64 stride, u64 offset) {
        std::array<u8, 32> out{};
        u64 sum = 0;
        const auto reader = [](u32 id, u8* dst) {
            std::memset(dst, id & 255, 32);
            return true;
        };
        const auto start = std::chrono::steady_clock::now();
        for (u64 i = 0; i < 1048576; ++i) {
            bool ok = table.Read(offset + i / stride, (i * 3571 + offset) & (n - 1),
                                 out.data(), reader);
            sum += ok ? out[i % 32] : 0;
        }
        return std::pair{std::chrono::duration<double,std::nano>(
                             std::chrono::steady_clock::now() - start).count() / 1048576, sum};
    };
    for (auto n : {size_t{128}, Count}) {
        for (u64 stride : {size_t(1048576), size_t(65536)}) {
            std::array<double, 9> a{}, b{};
            for (u64 r = 0; r < 9; ++r) {
                const u64 offset = (r + 1) * 1024;
                auto x = timings(*prev, n, stride, offset);
                auto y = timings(*next, n, stride, offset);
                assert(x.second == y.second);
                a[r] = x.first;
                b[r] = y.first;
            }
            std::sort(a.begin(), a.end());
            std::sort(b.begin(), b.end());
            std::printf("%zu active IDs, %llu requests/frame: %.2f -> %.2f ns\n",
                        n, static_cast<unsigned long long>(stride), a[4], b[4]);
        }
    }
}

int main(int argc, char**) {
    Test<4096>(argc > 1);
    Test<8192>(argc > 1);
    puts("262,166 requests matched: full IDs, read failures, and generation rollover");
}
"""


def extract(path, marker):
    source = path.read_text(encoding="utf-8")
    start = source.index(marker)
    end = source.index("\n};", start) + len("\n};")
    return source[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    before = extract(args.before, "struct DescCacheEntry {")
    after = extract(args.after, "template <size_t Count>\nstruct DescCacheTable {")
    with tempfile.TemporaryDirectory() as work:
        cpp = Path(work) / "descriptors.cpp"
        cpp.write_text("\n".join((HEADER, before, after, BODY)), encoding="utf-8")
        exe = cpp.with_suffix("")
        flags = ["-O3"] if not args.sanitize else [
            "-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        ]
        compiler = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*compiler, "-std=c++20", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe), *(["bench"] if args.bench else [])], check=True)


if __name__ == "__main__":
    main()
