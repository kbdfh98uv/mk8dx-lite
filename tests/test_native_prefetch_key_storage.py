#!/usr/bin/env python3
"""Compare the production texture-key sets using the project's dense header."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

FIXTURE = r"""
#include <ankerl/unordered_dense.h>
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <new>
#include <optional>
#include <unordered_set>
using u64 = uint64_t;
static size_t allocations;
void* operator new(size_t n) {
    ++allocations;
    if (auto* p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc{};
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }
BASE
NEXT
int main() {
    std::optional<PrefetchDenseKeys> scratch;
    size_t base_alloc = 0, next_alloc = 0, checked = 0;
    const auto frame = [&](size_t unique, bool busy) {
        const auto start = allocations;
        {
            Baseline base;
            for (size_t i=0; i<unique*3; ++i)
                assert(base.Insert((i%unique) * 0x9e3779b97f4a7c15ULL) == (i<unique));
        }
        const auto before = allocations;
        {
            PrefetchTextureKeySet candidate{scratch};
            for (size_t i=0; i<unique*3; ++i) {
                assert(candidate.Insert((i%unique) * 0x9e3779b97f4a7c15ULL) == (i<unique));
                ++checked;
            }
        }
        if (busy) { base_alloc += before-start; next_alloc += allocations-before; }
    };
    frame(0, false);
    frame(8, false);
    assert(!scratch);
    for (size_t i=0; i<12; ++i) {
        frame(600, true);
        assert(scratch && scratch->empty() && scratch->bucket_count() <= 2048);
    }
    assert(base_alloc > 0 && next_alloc * 4 < base_alloc);
    frame(4, false);
    assert(!scratch);
    frame(600, false);
    assert(scratch);
    frame(5000, false);
    assert(!scratch);
    frame(600, false);
    assert(scratch && scratch->empty());
    {
        PrefetchTextureKeySet abandoned{scratch};
        for (u64 i=0; i<20; ++i) assert(abandoned.Insert(i));
    }
    {
        PrefetchTextureKeySet following{scratch};
        for (u64 i=0; i<20; ++i) assert(following.Insert(i));
    }
    std::cout << base_alloc << " -> " << next_alloc
              << " allocations, 12 busy frames; " << checked << " key decisions validated\n";
}
"""

def snippet(path, start):
    source = path.read_text()
    return source[source.index(start):source.index('    struct PrefetchTextureJob', source.index(start))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('dense_include', type=Path)
    parser.add_argument('--sanitize', action='store_true')
    args = parser.parse_args()
    base = snippet(args.base, '    class PrefetchTextureKeySet').replace('PrefetchTextureKeySet', 'Baseline')
    candidate = snippet(args.candidate, '    using PrefetchDenseKeys =')
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        cpp, binary = root/'test.cpp', root/'test'
        cpp.write_text(FIXTURE.replace('BASE', base).replace('NEXT', candidate))
        flags = ['-O2'] if not args.sanitize else ['-O1', '-g', '-fsanitize=address,undefined',
                                                   '-fno-omit-frame-pointer', '-fno-pie', '-no-pie']
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', *flags, '-I', str(args.dense_include),
                        str(cpp), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    main()
