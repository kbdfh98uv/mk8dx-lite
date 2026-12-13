// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <utility>
#include <vector>

using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
namespace Tegra::Texture {
struct TICEntry {
    u64 Address() const { return 0x4000; }
};
}
struct Read {
    u64 address;
    size_t size;
    bool operator==(const Read&) const = default;
};
static std::array<std::array<u8, 128>, 16> samples;
static std::vector<Read> reads;
static int fail_at = -1;
static unsigned hashes = 0;
namespace Core::NvnHost {
bool ReadGpuMemory(u64 address, void* output, size_t size) {
    const size_t i = reads.size();
    reads.push_back({address, size});
    if (static_cast<int>(i) == fail_at) return false;
    assert(i < samples.size() && size <= samples[i].size());
    // Each read has its own contents, including reads of the same short range:
    // the test does not assume the texture stays constant across all reads.
    std::memcpy(output, samples[i].data(), size);
    return true;
}
}
static u64 HashBytes(const u8* bytes, size_t n) {
    ++hashes;
    u64 result = 5 + n;
    for (size_t i = 0; i < n; ++i) result = (result ^ bytes[i]) * 0x100000001b3ULL;
    return result;
}
struct Backend {
#include "native_texture_sample.inc"
};
static u64 Reference(const Tegra::Texture::TICEntry& tic, u32 guest_size) {
    if (!guest_size) return 0;
    u64 h = guest_size * 0x9E3779B97F4A7C15ULL;
    bool any = false;
    for (u32 k = 0; k < 16; ++k) {
        const u64 off = guest_size > 128 ? (static_cast<u64>(guest_size - 128) * k) / 15 : 0;
        u8 data[128];
        const auto bytes = std::min(128u, guest_size);
        if (!Core::NvnHost::ReadGpuMemory(tic.Address() + off, data, bytes)) return 0;
        h = HashBytes(data, bytes) ^ (h * 31);
        for (u32 b = 0; b < bytes && !any; ++b) any = data[b] != 0;
    }
    return any ? h | 1 : 0;
}
int main() {
    unsigned cases = 0;
    for (u32 size : {0u, 1u, 2u, 7u, 16u, 33u, 127u, 128u, 129u, 255u, 1024u, UINT32_MAX}) {
        for (unsigned first = 0; first <= 16; ++first) {
            for (unsigned variant = 0; variant < 4; ++variant) {
                samples.fill({});
                const auto bytes = std::min(128u, size);
                for (unsigned k = first; k < 16 && bytes != 0; ++k) {
                    if (variant == 0 && k != first) continue;
                    const auto index = variant == 1 ? 0 : (variant == 2 ? bytes - 1 : (19 * k) % bytes);
                    samples[k][index] = static_cast<u8>(k + 1);
                }
                for (fail_at = -1; fail_at < 16; ++fail_at) {
                    reads.clear();
                    const u64 want = Reference({}, size);
                    const auto expected_reads = reads;
                    reads.clear();
                    hashes = 0;
                    const auto got = Backend{}.SampleGuest({}, size);
                    assert(got == want && reads == expected_reads);
                    if (first == 16 || size == 0 || (fail_at >= 0 && fail_at <= static_cast<int>(first))) {
                        assert(hashes == 0);
                    } else if (fail_at < 0) {
                        assert(hashes == (first == 0 ? 16 : 17 - first));
                    }
                    ++cases;
                }
            }
        }
    }
    std::printf("%u equivalent texture sample hashes and ordered read traces PASS\n", cases);
}
