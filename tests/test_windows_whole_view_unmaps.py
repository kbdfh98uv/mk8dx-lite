#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare two exact host_memory.cpp revisions with mocked Windows calls.

Pass the source file before this patch, the file after it, the unordered_dense
include root, and the Boost root (or a combined Boost include directory).
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

PREAMBLE = r"""
#include <ankerl/unordered_dense.h>
#include <boost/icl/separate_interval_set.hpp>
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <iterator>
#include <set>
#include <vector>
#define ASSERT(c) assert(c)
#define LOG_CRITICAL(...) assert(false)
#define _WIN32
constexpr int MEM_PRESERVE_PLACEHOLDER = 2;
static size_t hashes;
struct CountHash {
    using is_avalanching = void;
    uint64_t operator()(size_t key) const {
        ++hashes;
        return ankerl::unordered_dense::hash<size_t>{}(key);
    }
};
using Intervals = boost::icl::separate_interval_set<size_t>;
using Op = std::array<size_t, 4>;
struct Host {
    static constexpr size_t virtual_size = 480;
    std::array<uint8_t, virtual_size> arena{};
    uint8_t* virtual_base = arena.data();
    void* process{};
    Intervals placeholders;
    ankerl::unordered_dense::map<size_t, size_t, CountHash> placeholder_host_pointers;
    std::set<size_t> handler_views;
    std::vector<Op> calls;
    bool pfn_UnmapViewOfFile2(void*, const uint8_t* p, int flags) {
        assert(flags == MEM_PRESERVE_PLACEHOLDER);
        calls.push_back({1, static_cast<size_t>(p - virtual_base), 0, 0});
        return true;
    }
    void Split(size_t a, size_t n) { calls.push_back({2, a, n, 0}); }
    void MapView(size_t a, size_t h, size_t n) { calls.push_back({3, a, h, n}); }
    void Coalesce(size_t a, size_t n) { calls.push_back({4, a, n, 0}); }
    void TrackPlaceholder(size_t a, size_t h, size_t n) {
        placeholders.insert({a, a+n});
        placeholder_host_pointers.emplace(a, h);
    }
    void untrack_reference(Intervals::iterator it);
    void untrack_candidate(Intervals::iterator it);
    bool unmap_reference(size_t a, size_t n);
    bool unmap_candidate(size_t a, size_t n);
};
"""

CHECKS = r"""
int main() {
    size_t cases = 0, whole_before = 0, whole_after = 0, whole = 0, partial = 0;
    for (size_t layout = 0; layout < 8; ++layout) {
        for (size_t a = 0; a < Host::virtual_size; a += 16) {
            for (size_t stop = a + 16; stop <= Host::virtual_size; stop += 16) {
                Host reference, candidate;
                for (size_t i = 0; i < 5; ++i) {
                    size_t address = 16 + i*88 + (layout % 3)*8;
                    size_t length = 32 + ((layout+i)%4)*8;
                    reference.TrackPlaceholder(address, 2048 + i*128, length);
                    candidate.TrackPlaceholder(address, 2048 + i*128, length);
                    if ((layout+i)%2) {
                        reference.handler_views.insert(address);
                        candidate.handler_views.insert(address);
                    }
                }
                while (true) {
                    auto first = reference.placeholders.find({a, stop});
                    const bool full = first != reference.placeholders.end() &&
                        a <= first->lower() && stop >= first->upper();
                    hashes = 0;
                    const bool rb = reference.unmap_reference(a, stop-a);
                    const size_t old_hashes = hashes;
                    hashes = 0;
                    const bool cb = candidate.unmap_candidate(a, stop-a);
                    const size_t new_hashes = hashes;
                    assert(rb == cb);
                    assert(reference.calls == candidate.calls);
                    assert(reference.placeholders == candidate.placeholders);
                    assert(reference.placeholder_host_pointers == candidate.placeholder_host_pointers);
                    assert(reference.handler_views == candidate.handler_views);
                    if (!rb) {
                        assert(old_hashes == new_hashes);
                        break;
                    }
                    if (full) {
                        assert(new_hashes + 1 == old_hashes);
                        whole_before += old_hashes;
                        whole_after += new_hashes;
                        ++whole;
                    } else {
                        assert(new_hashes == old_hashes);
                        ++partial;
                    }
                }
                ++cases;
            }
        }
    }
    assert(whole && partial);
    printf("PASS: %zu ranges; %zu whole and %zu partial unmaps; whole-view hashes %zu -> %zu\n",
           cases, whole, partial, whole_before, whole_after);
}
"""


def extract(source, start, stop, tag):
    begin = source.index(start)
    end = source.index(stop, begin)
    return (source[begin:end].replace("bool UnmapOnePlaceholder(", f"bool Host::unmap_{tag}(")
            .replace("void UntrackPlaceholder(", f"void Host::untrack_{tag}(")
            .replace("UntrackPlaceholder(it)", f"untrack_{tag}(it)"))


def main():
    before, after, dense, boost = map(Path, sys.argv[1:])
    includes = [str(dense)]
    if (boost / "libs").is_dir():
        includes.extend(str(p) for p in sorted((boost / "libs").glob("*/include")))
    else:
        includes.append(str(boost))
    code = "#include <cstdio>\n" + PREAMBLE
    for f, tag in ((before, "reference"), (after, "candidate")):
        source = f.read_text(encoding="utf-8")
        code += extract(source, "    bool UnmapOnePlaceholder(", "    void MapView(", tag)
        code += extract(source, "    void UntrackPlaceholder(", "    /// Return true when", tag)
    with tempfile.TemporaryDirectory() as folder:
        cpp, binary = Path(folder)/"unmap.cpp", Path(folder)/"unmap"
        cpp.write_text(code + CHECKS, encoding="utf-8")
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-O2",
                        *[arg for p in includes for arg in ("-isystem", p)],
                        str(cpp), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
