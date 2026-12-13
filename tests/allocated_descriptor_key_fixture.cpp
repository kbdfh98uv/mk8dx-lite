// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <string>
#include <vector>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkDescriptorSetLayout = u64;
struct BufferInfo { u64 buffer, offset, range; };
struct ImageInfo { u64 sampler, imageView; u32 imageLayout; };
struct VkWriteDescriptorSet {
    u32 dstBinding, descriptorType, descriptorCount, dstArrayElement;
    const BufferInfo* pBufferInfo;
    const ImageInfo* pImageInfo;
};

[[gnu::noinline]] static void Reference(std::string& key, VkDescriptorSetLayout layout,
                                      const std::vector<VkWriteDescriptorSet>& writes) {
    key.clear();
    const auto put = [&key](const void* p, size_t n) { key.append(static_cast<const char*>(p), n); };
    put(&layout, sizeof(layout));
    for (const auto& w : writes) {
        put(&w.dstBinding, sizeof(w.dstBinding));
        put(&w.descriptorType, sizeof(w.descriptorType));
        put(&w.descriptorCount, sizeof(w.descriptorCount));
        for (u32 k = 0; k < w.descriptorCount; ++k) {
            if (w.pBufferInfo) {
                const auto& b = w.pBufferInfo[k];
                put(&b.buffer, sizeof(b.buffer));
                put(&b.offset, sizeof(b.offset));
                put(&b.range, sizeof(b.range));
            }
            if (w.pImageInfo) {
                const auto& im = w.pImageInfo[k];
                put(&im.sampler, sizeof(im.sampler));
                put(&im.imageView, sizeof(im.imageView));
                put(&im.imageLayout, sizeof(im.imageLayout));
            }
        }
    }
}
struct Candidate {
/* EXACT_ALLOCATED_DESCRIPTOR_KEY */
};
struct Inputs {
    std::array<BufferInfo, 64> buffers{};
    std::array<ImageInfo, 64> images{};
    std::vector<VkWriteDescriptorSet> writes;
    void Fill(unsigned count, unsigned width, unsigned mode, u64 seed) {
        for (size_t j = 0; j < buffers.size(); ++j) {
            buffers[j] = {seed ^ (j*j), seed + j*17, seed*3-j};
            images[j] = {seed + j, seed ^ (j*11), static_cast<u32>(seed*j)};
        }
        writes.resize(count);
        for (unsigned i = 0; i < count; ++i) {
            const auto kind = (mode == 4) ? i%4 : mode;
            writes[i] = {i*7, kind, width, i*19,
                         (kind&1) ? buffers.data() : nullptr,
                         (kind&2) ? images.data() : nullptr};
        }
    }
};
template<auto Build>
static double Benchmark(std::string& key, const Inputs& in) {
    constexpr size_t iterations = 250000;
    auto start = std::chrono::steady_clock::now();
    for (size_t i = 0; i < iterations; ++i) {
        Build(key, i, in.writes);
        asm volatile("" : : "g"(&key) : "memory");
    }
    return std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now()-start).count()/iterations;
}
int main(int argc, char**) {
    Inputs input;
    std::string want, got;
    unsigned cases = 0;
    std::mt19937_64 rng(71);
    for (unsigned width : {0u, 1u, 2u, 3u, 7u, 21u, 37u, 64u})
        for (unsigned count : {0u, 1u, 2u, 4u, 8u, 16u, 31u, 53u})
            for (unsigned mode = 0; mode < 5; ++mode)
                for (unsigned i = 0; i < 21; ++i) {
                    const auto layout = rng();
                    input.Fill(count, width, mode, rng());
                    Reference(want, layout, input.writes);
                    Candidate::BuildAllocatedDescriptorKey(got, layout, input.writes);
                    if (want != got) std::abort();
                    ++cases;
                }
    std::printf("%u byte-identical allocated descriptor keys PASS\n", cases);
    if (argc == 1) return 0;
    for (unsigned count : {0u, 1u, 4u, 12u, 24u, 64u}) {
        input.Fill(count, 1, 4, 123);
        std::array<double, 7> a{}, b{};
        for (unsigned i = 0; i < a.size(); ++i) {
            if (i % 2) {
                a[i] = Benchmark<Reference>(want, input);
                b[i] = Benchmark<Candidate::BuildAllocatedDescriptorKey>(got, input);
            } else {
                b[i] = Benchmark<Candidate::BuildAllocatedDescriptorKey>(got, input);
                a[i] = Benchmark<Reference>(want, input);
            }
        }
        std::sort(a.begin(), a.end());
        std::sort(b.begin(), b.end());
        std::printf("%u writes: %.2f -> %.2f ns/key\n", count, a[3], b[3]);
    }
}
