#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the exact prefetch job queues before and after the runtime patch."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

CPP = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <new>
#include <span>
#include <vector>
using u64 = std::uint64_t;
namespace Tegra::Texture {
struct TICEntry { std::array<u64, 4> words; };
}
using Tegra::Texture::TICEntry;
static bool counting = false;
static bool fail_next = false;
static unsigned allocations = 0;
[[gnu::noinline]] void* operator new(size_t size) {
    if (fail_next) { fail_next = false; throw std::bad_alloc{}; }
    if (counting) ++allocations;
    if (auto* p = std::malloc(size)) return p;
    throw std::bad_alloc{};
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }
// JOB
// OLD
// NEW
int main() {
    std::vector<PrefetchTextureJob> scratch;
    unsigned old_alloc = 0, new_alloc = 0;
    size_t compared = 0;
    auto fill = [&](size_t count, unsigned sequence, bool measure) {
        unsigned fresh = 0, reused = 0;
        {
            Old old;
            New now{scratch};
            for (size_t i = 0; i < count; ++i) {
                const u64 key = (i * 0x9e3779b97f4a7c15ull) ^ sequence;
                const TICEntry tic{{i, sequence, ~key, i % 3}};
                counting = true;
                allocations = 0;
                old.Push(key, tic);
                fresh += allocations;
                allocations = 0;
                now.Push(key, tic);
                reused += allocations;
                counting = false;
            }
            auto a = old.View(), b = now.View();
            assert(a.size() == count && b.size() == count);
            for (size_t i = 0; i < count; ++i)
                assert(a[i].first == b[i].first && a[i].second.words == b[i].second.words);
            compared += count;
        }
        assert(scratch.empty() && scratch.capacity() * sizeof(PrefetchTextureJob) <= 64 * 1024);
        if (count <= 8 || count == 4096) assert(scratch.capacity() == 0);
        if (measure) { old_alloc += fresh; new_alloc += reused; }
        return reused;
    };
    for (unsigned i = 0; i < 12; ++i) fill(600, i, true);
    assert(old_alloc > 2 * new_alloc && new_alloc > 0);
    for (size_t n : {0, 8, 9, 16, 17, 1024, 4096, 600, 2}) fill(n, 99, false);
    try {
        New now{scratch};
        for (int i = 0; i < 8; ++i) now.Push(i, TICEntry{});
        fail_next = true;
        now.Push(9, TICEntry{});
        std::abort();
    } catch (const std::bad_alloc&) {}
    assert(scratch.empty() && scratch.capacity() == 0);
    assert(fill(600, 101, false) > 0);
    assert(fill(600, 102, false) == 0);
    std::cout << old_alloc << " -> " << new_alloc << " allocations across 12 busy frames; "
              << compared << " identical ordered records\n";
}
"""


def block(path):
    source = path.read_text()
    start = source.index("    struct PrefetchTextureJob {")
    end = source.index("    /// Translates", start)
    code = source[start:end]
    job = code[:code.index("    };") + 6]
    return job, code[code.index("    class PrefetchTextureJobs {"):]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    job, baseline = block(args.baseline)
    new_job, candidate = block(args.candidate)
    assert job == new_job
    source = CPP.replace("// JOB", job).replace("// OLD", baseline.replace("PrefetchTextureJobs", "Old"))
    source = source.replace("// NEW", candidate.replace("PrefetchTextureJobs", "New"))
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "test.cpp"
        fixture.write_text(source)
        binary = fixture.with_suffix("")
        flags = (["-O1", "-fno-omit-frame-pointer", "-fsanitize=address,undefined"]
                 if args.sanitize else ["-O3"])
        subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", *flags,
                        str(fixture), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
