#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the renderer's prefetch slot allocation and payload lifetime."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <new>
#include <optional>
#include <span>
#include <vector>

static unsigned arrays = 0;
void* operator new[](size_t size) {
    ++arrays;
    if (auto* ptr = std::malloc(size)) return ptr;
    throw std::bad_alloc{};
}
void operator delete[](void* ptr) noexcept { std::free(ptr); }
void operator delete[](void* ptr, size_t) noexcept { std::free(ptr); }

struct DecodedTexture {
    static inline unsigned live = 0;
    unsigned key;
    std::vector<unsigned char> output;
    explicit DecodedTexture(unsigned key_) : key(key_), output(128, key_ & 255) { ++live; }
    ~DecodedTexture() { --live; }
};
// IMPLEMENTATION

int main() {
    using Slot = PrefetchDecodeSlots::Slot;
    PrefetchDecodeSlots cache;
    unsigned total = 0;
    for (unsigned frame = 0; frame < 120; ++frame) {
        constexpr size_t count = 16;
        auto baseline = std::make_unique_for_overwrite<Slot[]>(count);
        auto reused = cache.Begin(count);
        for (unsigned batch = 0; batch < 4; ++batch) {
            const unsigned n = 1 + (frame + batch) % count;
            for (unsigned i = 0; i < n; ++i) {
                assert(!baseline[i] && !reused[i]);
                const unsigned key = frame * 1000 + batch * 100 + i;
                baseline[i].emplace(key);
                reused[i].emplace(key);
            }
            for (unsigned i = 0; i < n; ++i) {
                assert(baseline[i]->key == reused[i]->key && baseline[i]->output == reused[i]->output);
                baseline[i].reset();
                reused[i].reset(); // simulate successful or failed upload disposing decoded data
                ++total;
            }
            assert(!DecodedTexture::live);
        }
        reused.Finish();
    }
    assert(arrays == 121); // 120 old allocations plus one reused allocation
    // Early exit or exception must not retain decoded payloads in the cache.
    try {
        auto batch = cache.Begin(16);
        batch[0].emplace(4);
        batch[15].emplace(5);
        throw 42;
    } catch (int value) { assert(value == 42); }
    assert(!DecodedTexture::live);
    {
        auto batch = cache.Begin(16);
        for (unsigned i = 0; i < 16; ++i) assert(!batch[i]);
        batch.Finish();
    }
    assert(arrays == 121);
    PrefetchDecodeSlots growing;
    for (unsigned n : {2u, 4u, 3u, 8u, 7u, 16u, 2u}) {
        auto batch = growing.Begin(n);
        for (unsigned i = 0; i < n; ++i) assert(!batch[i]);
        batch.Finish();
    }
    assert(arrays == 125);
    std::cout << "PASS: " << total << " decoded records, 120 -> 1 slot allocations; cleanup and growth verified\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('renderer', type=Path)
    parser.add_argument('--sanitize', action='store_true')
    args = parser.parse_args()
    source = args.renderer.read_text()
    start = source.index('class PrefetchDecodeSlots {')
    end = source.index('\n// Preserve the old 16-bit scan', start)
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp) / 'probe.cpp'
        exe = Path(tmp) / 'probe'
        test.write_text(FIXTURE.replace('// IMPLEMENTATION', source[start:end], 1))
        flags = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-no-pie'] if args.sanitize else []
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', *flags,
                        str(test), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    main()
