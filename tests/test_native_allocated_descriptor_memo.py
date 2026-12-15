#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the renderer's allocated-set memo, with synthetic Vulkan handles."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

FIXTURE = r"""
#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string>
#include <unordered_map>
#include <vector>

using VkDescriptorSet = std::uint64_t;
using VkDescriptorSetLayout = std::uint64_t;
constexpr VkDescriptorSet VK_NULL_HANDLE = 0;
@MEMO@

void Check() {
    AllocatedDescriptorCache cache;
    AllocatedDescriptorMemo memo;
    std::string key(200, '\0');
    auto insert = [&](VkDescriptorSet handle) {
        auto [it, inserted] = cache.emplace(key, handle);
        assert(inserted);
        memo.last = &*it;
    };
    unsigned checks = 0;
    for (unsigned frame = 0; frame < 32; ++frame) {
        memo.last = nullptr;
        cache.clear();
        assert(memo.Find(cache, key) == VK_NULL_HANDLE);
        for (unsigned i = 0; i < 512; ++i) {
            key[5] = static_cast<char>(i % 64);
            key[199] = static_cast<char>(i / 64);
            assert(memo.Find(cache, key) == VK_NULL_HANDLE);
            insert(frame * 512 + i + 1);
            assert(memo.Find(cache, key) == frame * 512 + i + 1);
            checks += 2;
        }
        // The earlier memo node must survive a forced rehash. Cache keys have
        // embedded NULs, common prefixes and differences in their last byte.
        cache.rehash(cache.bucket_count() * 2 + 1);
        assert(memo.Find(cache, key) == (frame + 1) * 512);
        cache.rehash(0);
        ++checks;
        for (unsigned i = 0; i < 1024; ++i) {
            const unsigned index = (i * 73 / 2) % 512;
            key[5] = static_cast<char>(index % 64);
            key[199] = static_cast<char>(index / 64);
            assert(memo.Find(cache, key) == frame * 512 + index + 1);
            ++checks;
        }
    }
    memo.last = nullptr;
    cache.clear();
    key.assign(8, '\0'); // layout-only key, same bytes reused in another frame
    insert(7);
    memo.last = nullptr;
    cache.clear();
    assert(memo.Find(cache, key) == VK_NULL_HANDLE);
    insert(21);
    assert(memo.Find(cache, key) == 21);
    std::cout << checks + 2 << " exact allocated descriptor lookups PASS\n";
}

template<bool Cached>
double Measure(const AllocatedDescriptorCache& cache, const std::vector<std::string>& keys,
               unsigned repeat) {
    constexpr unsigned iterations = 1 << 19;
    AllocatedDescriptorMemo memo;
    std::uint64_t total = 0;
    const auto start = std::chrono::steady_clock::now();
    for (unsigned i = 0; i < iterations; ++i) {
        const auto& key = keys[(i >> repeat) & 255];
        if constexpr (Cached) total += memo.Find(cache, key);
        else total += cache.find(key)->second;
    }
    const auto finish = std::chrono::steady_clock::now();
    assert(total == static_cast<std::uint64_t>(iterations) * 257 / 2);
    return std::chrono::duration<double, std::nano>(finish - start).count() / iterations;
}

int main(int argc, char**) {
    Check();
    if (argc == 1) return 0;
    for (unsigned size : {8u, 200u, 500u}) {
        AllocatedDescriptorCache cache;
        std::vector<std::string> keys;
        for (unsigned i = 0; i < 256; ++i) {
            std::string key(size, '\0');
            for (unsigned j = 0; j < size; ++j) key[j] = static_cast<char>(i * (j + 1));
            cache.emplace(key, i + 1);
            keys.push_back(std::move(key));
        }
        for (unsigned repeat : {0u, 1u, 3u}) {
            std::array<double, 7> old{}, now{};
            for (unsigned i = 0; i < old.size(); ++i) {
                if (i % 2 == 0) {
                    old[i] = Measure<false>(cache, keys, repeat);
                    now[i] = Measure<true>(cache, keys, repeat);
                } else {
                    now[i] = Measure<true>(cache, keys, repeat);
                    old[i] = Measure<false>(cache, keys, repeat);
                }
            }
            std::sort(old.begin(), old.end());
            std::sort(now.begin(), now.end());
            std::cout << size << " bytes, " << (1 << repeat) << " repeats: "
                      << old[3] << " -> " << now[3] << " ns/lookup\n";
        }
    }
}
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    renderer = args.renderer.read_text()
    start = renderer.index("    using AllocatedDescriptorCache =")
    end = renderer.index("    void PushDrawDescriptors(", start)
    assert "allocated_descriptor_memo.last = nullptr;\n        descriptor_cache.clear();" in renderer
    assert renderer.count("descriptor_cache.clear()") == 1
    assert "set = allocated_descriptor_memo.Find(descriptor_cache, key);" in renderer
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "fixture.cpp"
        binary = root / "fixture"
        source.write_text(FIXTURE.replace("@MEMO@", renderer[start:end]))
        flags = ["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie"] if args.sanitize else ["-O3"]
        subprocess.run([*shlex.split(os.environ.get("CXX", "c++")), "-std=c++20", *flags,
                        str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary), *(["bench"] if args.bench else [])], check=True)


if __name__ == "__main__":
    main()
