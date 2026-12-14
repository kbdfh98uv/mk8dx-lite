#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile the exact SnapshotBuffer bodies and compare frame offsets, bytes and allocations."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HARNESS = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <new>
using u8 = std::uint8_t;
size_t alloc_count, requested, last_capacity;
void* operator new[](size_t n) {
    ++alloc_count; requested += n; last_capacity = n;
    if (auto* p = std::malloc(n)) return p;
    throw std::bad_alloc{};
}
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete[](void* p, size_t) noexcept { std::free(p); }
@BEFORE@
@AFTER@
int main() {
    constexpr size_t MiB = 1u<<20;
    size_t empty_old_count=0, avoided_bytes=0, cases=0;
    for (size_t prior : {size_t{0}, size_t{4}, 2*MiB, 8*MiB}) {
        const size_t hint = prior + (prior >> 2) + MiB;
        for (size_t first : {size_t{0}, size_t{16}, hint-1, hint, hint+1, 2*hint+1}) {
            for (size_t next : {size_t{0}, size_t{16}, hint, 2*hint+17}) {
                ++cases;
                Old old;
                New candidate;
                alloc_count = requested = last_capacity = 0;
                old.reserve(hint);
                const size_t o1 = old.grow(first);
                if (first) std::memset(old.data()+o1, 57, first);
                const size_t o2 = old.grow(next);
                if (next) std::memset(old.data()+o2, 108, next);
                const size_t allocations_before=alloc_count, capacity_before=last_capacity;
                alloc_count = requested = last_capacity = 0;
                candidate.HintCapacity(hint);
                assert(!candidate.data() && alloc_count == 0);
                const size_t n1 = candidate.grow(first);
                if (first) std::memset(candidate.data()+n1, 57, first);
                const size_t n2 = candidate.grow(next);
                if (next) std::memset(candidate.data()+n2, 108, next);
                assert(o1 == n1 && o2 == n2 && old.size() == candidate.size());
                if (first+next) {
                    assert(alloc_count <= allocations_before && last_capacity == capacity_before);
                    assert(std::memcmp(old.data(), candidate.data(), old.size()) == 0);
                } else {
                    assert(!candidate.data() && alloc_count == 0 && requested == 0);
                    empty_old_count += allocations_before;
                    avoided_bytes += capacity_before;
                }
                New queued = std::move(candidate);
                candidate = {};
                assert(!candidate.data() && candidate.size() == 0);
                if (first+next) assert(std::memcmp(old.data(), queued.data(), queued.size()) == 0);
            }
        }
    }
    assert(cases == 96 && empty_old_count == 4 && avoided_bytes > 4*MiB);
}
"""


def body(path, name):
    s = Path(path).read_text()
    i = s.index("class SnapshotBuffer {")
    j = s.index("\n};", i) + 3
    return s[i:j].replace("class SnapshotBuffer", f"class {name}", 1)


def main():
    before, after = sys.argv[1:]
    with tempfile.TemporaryDirectory() as d:
        src, exe = Path(d) / "snapshot.cpp", Path(d) / "snapshot"
        src.write_text(HARNESS.replace("@BEFORE@", body(before, "Old")).replace("@AFTER@", body(after, "New")))
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-O2",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("96 frame cases: identical live offsets, bytes and capacity; no allocation in empty frames")


if __name__ == "__main__":
    main()
