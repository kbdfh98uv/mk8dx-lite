#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the exact upload and cache extraction paths using synthetic decoded textures."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

HARNESS = r"""
#include <array>
#include <cstdint>
#include <cassert>
#include <iostream>
#include <mutex>
#include <optional>
#include <unordered_map>
#include <vector>

using u64 = std::uint64_t;
unsigned moves;
struct DecodedTexture {
    std::array<u64, 128> copies{};
    std::vector<unsigned> output;
    unsigned guest_size = 0;
    DecodedTexture() = default;
    DecodedTexture(DecodedTexture&& other) noexcept
        : copies(other.copies), output(std::move(other.output)), guest_size(other.guest_size) {
        ++moves;
    }
};
namespace Tegra::Texture {
struct TICEntry { u64 key, tag; unsigned size; };
}
using Tegra::Texture::TICEntry;
using SampledTexture = u64;
struct PreEntry { DecodedTexture tex; u64 sample; };
#define COMMON \
    using PredecodedMap = std::unordered_map<u64, PreEntry>; \
    std::vector<int> pre_threads; \
    std::unordered_map<u64, PreEntry> predecoded; \
    std::mutex pre_lock; \
    size_t predecoded_bytes = 0; \
    unsigned predecode_hits = 0, reads = 0, uploads = 0, decoded = 0; \
    u64 TicKey(const TICEntry& t) { return t.key; } \
    u64 SampleGuest(const TICEntry& t, unsigned n) { ++reads; return t.tag + n; } \
    DecodedTexture DecodeTexture(const TICEntry& t) { \
        ++decoded; DecodedTexture d; d.guest_size=t.size; d.output.push_back(t.tag); \
        d.copies[3] = t.key * 2; return d; \
    } \
    u64 CreateTexture(const TICEntry&, DecodedTexture& t) { \
        ++uploads; return t.copies[3] + t.output[0] * 3 + t.guest_size; \
    }

struct Before { COMMON @BEFORE@ };
struct After { COMMON @AFTER@ };
template<class Impl>
auto run(const TICEntry& t, int scenario, bool batched) {
    Impl i;
    if (scenario != 0) i.pre_threads.push_back(1);
    const bool stored = scenario == 2 || scenario == 3;
    if (stored) {
        auto &r = i.predecoded[t.key];
        r.tex.guest_size = t.size;
        r.tex.output.push_back(t.tag + 713);
        r.tex.copies[3] = 850;
        r.sample = t.size + t.tag + (scenario == 3 ? 1 : 0);
        i.predecoded_bytes = r.tex.output.capacity();
    }
    moves = 0;
    u64 out = 0;
    if (batched) {
        std::optional<DecodedTexture> decoded;
        if (i.TakePredecoded(t.key, t, decoded)) out = i.CreateTexture(t, *decoded);
        assert(i.uploads == (scenario == 2));
    } else {
        out = i.UploadTextureInner(t);
        assert(i.uploads == 1);
    }
    assert(i.predecoded.empty() && i.predecoded_bytes == 0);
    return std::array<u64, 5>{out, i.predecode_hits, i.reads, i.decoded, moves};
}
int main() {
    std::array<unsigned,4> old_moves{}, new_moves{};
    for (u64 x=0; x<512; ++x) {
        for (int k=0; k<4; ++k) {
            TICEntry t{x * 13 + 1, x * 31, static_cast<unsigned>(x*7+128)};
            const auto a = run<Before>(t, k, false), b = run<After>(t, k, false);
            for (int j=0; j<4; ++j) assert(a[j] == b[j]);
            assert(a[1] == (k == 2) && a[2] == (k >= 2) && a[3] == (k != 2));
            if constexpr (@NODE_PARITY@) {
                assert(a[4] == (k == 2));
                assert(b[4] == 0);
                // Batched upload still moves a valid hit into the deferred decode array.
                const auto batch_a = run<Before>(t, k, true);
                const auto batch_b = run<After>(t, k, true);
                assert(batch_a == batch_b && batch_b[4] == (k == 2));
            } else {
                assert(b[4] < a[4]);
            }
            old_moves[k] += a[4];
            new_moves[k] += b[4];
        }
    }
    for (int k=0; k<4; ++k)
        std::cout << k << ": " << old_moves[k] << " -> " << new_moves[k] << " moves\n";
}
"""


def extract(path):
    text = path.read_text()
    result = []
    for name in ("    SampledTexture UploadTextureInner(", "    bool TakePredecoded(",
                 "    PredecodedMap::node_type ExtractValidPredecoded("):
        if name not in text:
            continue
        i = text.index(name)
        j = text.index("\n    }\n", i)
        result.append(text[i:j+6])
    return "\n".join(result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--sanitize", action="store_true")
    p.add_argument("--node-parity", action="store_true", help="compare 0139 with direct node upload")
    a = p.parse_args()
    fixture = HARNESS.replace("@BEFORE@", extract(a.before)).replace("@AFTER@", extract(a.after))
    fixture = fixture.replace("@NODE_PARITY@", "true" if a.node_parity else "false")
    with tempfile.TemporaryDirectory() as d:
        src, bin = Path(d) / "fixture.cpp", Path(d) / "fixture"
        src.write_text(fixture)
        flags = ["-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror"]
        if a.sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run([*shlex.split(os.environ.get("CXX", "c++")), *flags, str(src), "-o", str(bin)], check=True)
        subprocess.run([str(bin)], check=True)


if __name__ == "__main__":
    main()
