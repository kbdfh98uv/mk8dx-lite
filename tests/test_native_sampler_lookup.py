#!/usr/bin/env python3
"""Replay synthetic game sampler lookups using the production exact-key cache."""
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
#include <random>
#include <unordered_map>
#include <vector>
using u64 = uint64_t;
using VkSampler = uint64_t;
constexpr VkSampler VK_NULL_HANDLE = 0;
"""

BODY = r"""
struct Cache {
    HotSamplerCache hot;
    std::unordered_map<u64, VkSampler> game_samplers;
    size_t lookups = 0, creations = 0;
};

template<bool use_hot, bool count = true>
VkSampler Request(Cache& c, u64 key, bool fail = false) {
    if constexpr (use_hot) {
        // PRODUCTION_LOOKUP
    } else {
        if constexpr (count) ++c.lookups;
        const auto it = c.game_samplers.find(key);
        if (it != c.game_samplers.end()) return it->second;
    }
    ++c.creations;
    if (fail) return 1;
    const auto sampler = c.game_samplers.size() + 2;
    c.game_samplers.emplace(key, sampler);
    if constexpr (use_hot) { /* PRODUCTION_STORE */ }
    return sampler;
}

int main(int argc, char**) {
    Cache baseline, candidate;
    assert(Request<false>(baseline, 0, true) == Request<true>(candidate, 0, true));
    assert(Request<false>(baseline, 0) == Request<true>(candidate, 0));
    assert(Request<false>(baseline, 0) == Request<true>(candidate, 0));
    assert(candidate.creations == 2 && candidate.lookups == 2);

    std::array<u64, 16> first{}, collision{};
    std::array<unsigned, 16> seen{};
    for (u64 k = 0; k < 1024; ++k) {
        size_t slot = &candidate.hot.Slot(k) - candidate.hot.entries.data();
        if (seen[slot] == 0) first[slot] = k;
        if (seen[slot]++ == 1) collision[slot] = k;
    }
    for (size_t i = 0; i < seen.size(); ++i) assert(seen[i] > 1);
    std::mt19937_64 rng(181);
    for (unsigned i = 0; i < 262144; ++i) {
        unsigned slot = i % 16;
        u64 key = i % 11 == 0 ? rng() : ((i / 16) % 2 ? first[slot] : collision[slot]);
        assert(Request<false>(baseline, key, i % 13 == 0) ==
               Request<true>(candidate, key, i % 13 == 0));
    }
    assert(candidate.game_samplers == baseline.game_samplers);
    assert(candidate.creations == baseline.creations);
    for (unsigned n : {1, 4, 8, 16, 128, 512}) {
        Cache a, b;
        std::vector<u64> keys;
        for (unsigned i = 0; i < n; ++i) keys.push_back(rng());
        for (unsigned i = 0; i < 4096; ++i) {
            u64 k = keys[i % n];
            assert(Request<false>(a, k) == Request<true>(b, k));
        }
        printf("%u samplers: %zu -> %zu backing searches", n, a.lookups, b.lookups);
        if (argc > 1) {
            double times[2][9]{};
            uint64_t total = 0;
            std::vector<u64> stream;
            for (unsigned i = 0; i < 4096; ++i) stream.push_back(keys[i % n]);
            for (unsigned r = 0; r < 9; ++r) {
                for (unsigned j = 0; j < 2; ++j) {
                    const bool use_hot = (j + r) % 2;
                    auto start = std::chrono::steady_clock::now();
                    if (use_hot) {
                        for (unsigned k = 0; k < 128; ++k)
                            for (u64 key : stream) total += Request<true, false>(b, key);
                    } else {
                        for (unsigned k = 0; k < 128; ++k)
                            for (u64 key : stream) total += Request<false, false>(a, key);
                    }
                    times[use_hot][r] = std::chrono::duration<double, std::nano>(
                        std::chrono::steady_clock::now() - start).count() / (128 * stream.size());
                }
            }
            for (auto& values : times) std::sort(values, values + 9);
            printf(", %.2f -> %.2f ns/lookup (checksum %llu)", times[0][4], times[1][4],
                   static_cast<unsigned long long>(total));
        }
        puts("");
    }
    puts("262,144 mixed requests matched; zero-key, failures and forced collisions verified");
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    source = args.source.read_text(encoding="utf-8")
    start = source.index("    struct HotSamplerCache {")
    end = source.index("\n    };", start) + len("\n    };")
    cache = source[start:end]
    start = source.index("        auto& hot = hot_game_samplers.Slot(key);")
    end = source.index("        using namespace Tegra::Texture;", start)
    lookup = source[start:end].replace("hot_game_samplers", "c.hot")
    lookup = lookup.replace("game_samplers", "c.game_samplers")
    marker = "        if (const auto it = "
    assert lookup.count(marker) == 1
    lookup = lookup.replace(marker, "        if constexpr (count) ++c.lookups;\n" + marker)
    start = source.index("            game_samplers.emplace(key, out);")
    end = source.index("\n        }", start)
    store = source[start:end].splitlines()[-1].strip()
    assert store == "hot = {key, out};"
    body = BODY.replace("        // PRODUCTION_LOOKUP", lookup.rstrip())
    body = body.replace("/* PRODUCTION_STORE */", f"auto& hot = c.hot.Slot(key); {store.replace('out', 'sampler')}")
    with tempfile.TemporaryDirectory() as work:
        cpp = Path(work) / "sampler.cpp"
        cpp.write_text(HEADER + cache + "\n" + body, encoding="utf-8")
        exe = cpp.with_suffix("")
        flags = ["-O3"] if not args.sanitize else [
            "-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        ]
        compiler = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*compiler, "-std=c++20", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe), *(["bench"] if args.bench else [])], check=True)


if __name__ == "__main__":
    main()
