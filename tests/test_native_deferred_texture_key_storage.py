#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check real deferred-texture key storage policy against the old frame loop."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


CPP = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <new>
#include <span>
#include <utility>
#include <vector>
using u64 = std::uint64_t;
using PrefetchTextureJob = std::pair<u64, unsigned>;
static bool count_allocations = false;
static unsigned allocation_count = 0;

[[gnu::noinline]] void* operator new(size_t size) {
    if (count_allocations) ++allocation_count;
    if (auto* result = std::malloc(size)) return result;
    throw std::bad_alloc{};
}
void operator delete(void* ptr) noexcept { std::free(ptr); }
void operator delete(void* ptr, size_t) noexcept { std::free(ptr); }

struct Keys {
    std::vector<u64> deferred_keys;
    // IMPLEMENTATION
    unsigned Frame(std::span<const PrefetchTextureJob> jobs, size_t done) {
        allocation_count = 0;
        count_allocations = true;
        deferred_keys.clear();
        if (done < jobs.size()) SetDeferredTextureKeys(jobs, done);
        else SizeDeferredTextureKeys(0);
        count_allocations = false;
        return allocation_count;
    }
};
struct Old {
    std::vector<u64> keys;
    unsigned Frame(std::span<const PrefetchTextureJob> jobs, size_t done) {
        allocation_count = 0;
        count_allocations = true;
        keys.clear();
        if (keys.capacity() > 1024) std::vector<u64>{}.swap(keys);
        keys.reserve(jobs.size() - done);
        for (size_t i = done; i < jobs.size(); ++i) keys.push_back(jobs[i].first);
        std::sort(keys.begin(), keys.end());
        count_allocations = false;
        return allocation_count;
    }
};
int main() {
    Keys candidate;
    Old baseline;
    std::vector<PrefetchTextureJob> jobs(32768);
    unsigned old_allocations = 0, new_allocations = 0;
    std::size_t compared_keys = 0;
    auto paired = [&](size_t count, size_t done, unsigned frame) {
        for (size_t i = 0; i < count; ++i)
            jobs[i].first = ((i * 0x9e3779b97f4a7c15ull) ^ (frame * 99991ull)) | 1;
        // Include zero, extreme and duplicate keys.
        if (done + 4 < count) {
            jobs[done].first = 0;
            jobs[done + 2].first = UINT64_MAX;
            jobs[done + 3].first = UINT64_MAX;
        }
        const auto view = std::span(jobs).first(count);
        old_allocations += baseline.Frame(view, done);
        new_allocations += candidate.Frame(view, done);
        assert(baseline.keys == candidate.deferred_keys);
        for (u64 key : baseline.keys) assert(candidate.IsDeferredTexture(key));
        assert(!candidate.IsDeferredTexture(2));
        compared_keys += baseline.keys.size();
    };
    for (unsigned frame = 0; frame < 12; ++frame) paired(6400, frame * 256, frame);
    assert(old_allocations == 12 && new_allocations == 1);
    assert(candidate.deferred_keys.capacity() >= 6400);
    const auto burst_allocations = new_allocations;
    paired(1024, 424, 12);
    assert(candidate.deferred_keys.capacity() <= 1024);
    paired(32768, 0, 13);
    paired(2048, 0, 14); // a moderately large backlog must not retain a giant table
    assert(candidate.deferred_keys.capacity() <= 8192);
    paired(2048, 2048, 15);
    assert(candidate.deferred_keys.capacity() == 0);
    assert(!candidate.IsDeferredTexture(0) && !candidate.IsDeferredTexture(UINT64_MAX));
    paired(0, 0, 16);
    std::cout << "PASS: " << compared_keys << " deferred keys unchanged, 12 -> "
              << burst_allocations << " burst allocations, large table released when quiet\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('renderer', type=Path)
    parser.add_argument('--sanitize', action='store_true')
    args = parser.parse_args()
    source = args.renderer.read_text()
    begin = source.index('    void SizeDeferredTextureKeys(')
    end = source.index('    void PrefetchTextures(', begin)
    stop = source.index('    /// Recorder:', end)
    assert source[end:stop].count('SizeDeferredTextureKeys(0);') == 2
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp) / 'probe.cpp'
        exe = Path(tmp) / 'probe'
        test.write_text(CPP.replace('    // IMPLEMENTATION', source[begin:end], 1))
        flags = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-no-pie'] if args.sanitize else []
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', *flags,
                        str(test), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    main()
