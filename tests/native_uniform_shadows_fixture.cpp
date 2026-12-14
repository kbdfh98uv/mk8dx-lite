// SPDX-License-Identifier: GPL-3.0-or-later
// Compile against the patched engine and its pinned unordered_dense include directory.
#include "suyu_cmd/native_gpu/low_spec_uniform_shadows.h"
#include "suyu_cmd/native_gpu/low_spec_readonly_upload.h"

#include <array>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <new>
#include <unordered_map>

using KartRecomp::LowSpec::UniformShadows;
using KartRecomp::LowSpec::UpdateUniformShadow;
using Bytes = UniformShadows::Bytes;
using Old = std::unordered_map<std::uint64_t, Bytes>;

#ifdef COUNT_ALLOCATIONS
static std::size_t allocations;
[[gnu::noinline]] void* operator new(std::size_t n) {
    ++allocations;
    if (void* p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
[[gnu::noinline]] void operator delete(void* p) noexcept { std::free(p); }
[[gnu::noinline]] void operator delete(void* p, std::size_t) noexcept { std::free(p); }
#endif

int main() {
    UniformShadows cache;
    Old old;
    std::array<std::uint8_t, 65536> seed{};
    std::array<std::uint8_t, 300> data{};
    for (std::size_t i = 0; i < seed.size(); ++i) seed[i] = static_cast<std::uint8_t>(i ^ (i >> 8));
    std::size_t copies = 0;
    for (unsigned frame = 0; frame < 336; ++frame) {
        cache.Clear();
        for (const auto& [key, unused] : old) assert(cache.Find(key) == nullptr);
        old.clear();
        const unsigned count = frame % 21 == 3 ? 157 : frame % 21 < 9 ? frame % 5 + 1 : 0;
        for (unsigned i = 0; i < count; ++i) {
            const std::uint64_t key = std::uint64_t(i + frame % 13) << 36;
            for (unsigned j = 0; j < 3; ++j) {
                auto& a = old[key];
                auto& b = cache.Get(key);
                assert(a == b);
                const bool full = (i + j + frame) % 4 == 0;
                const std::size_t offset = full ? 0 : (i * 27 + j * 17) % 101;
                const std::size_t width = i % 32 == 4 ? seed.size() : full ? 150 : 256;
                const std::size_t len = (i + j) % 9 == 0 ? 0 : full ? 200 : 98;
                for (std::size_t k = 0; k < len; ++k) data[k] = static_cast<std::uint8_t>(frame + i + j + k);
                const auto* sa = a.empty() && (i % 8 != 6) ? seed.data() : nullptr;
                const auto* sb = b.empty() && (i % 8 != 6) ? seed.data() : nullptr;
                UpdateUniformShadow(a, sa, sa ? width : 0, offset, data.data(), len);
                UpdateUniformShadow(b, sb, sb ? width : 0, offset, data.data(), len);
                assert(cache.Find(key) && *cache.Find(key) == a);
                ++copies;
            }
        }
        for (const auto& [key, want] : old) assert(cache.Find(key) && *cache.Find(key) == want);
    }

    // Exercise retained slot limits, oversized payload trim, and idle expiry.
    UniformShadows limits;
    for (std::size_t i = 0; i <= UniformShadows::ReuseSlots + 2; ++i) {
        limits.Get(i).resize(i == 0 ? UniformShadows::ReuseCapacity + 1 : 4096, 0x9a);
    }
    limits.Clear();
    for (std::size_t i = 0; i <= UniformShadows::ReuseSlots + 2; ++i) {
        assert(!limits.Find(i));
        auto& v = limits.Get(i);
        assert(v.empty());
        assert(v.capacity() == ((i > 0 && i < UniformShadows::ReuseSlots) ? 4096 : 0));
    }
    limits.Clear();
    for (unsigned i = 0; i < 8; ++i) limits.Clear();
    assert(limits.Get(0).capacity() == 0);
    assert(limits.Get(1).capacity() == 0);
    std::printf("PASS: %zu interleaved shadow writes, 336 frames and retention limits\n", copies);

#ifdef COUNT_ALLOCATIONS
    auto measure = [&seed]<typename Cache>(Cache& c, unsigned count) {
        auto run = [&] {
            if constexpr (requires { c.Clear(); }) c.Clear();
            else c.clear();
            for (unsigned i = 0; i < count; ++i) {
                auto& v = [&]() -> Bytes& {
                    if constexpr (requires { c.Get(i); }) return c.Get(i);
                    else return c[i];
                }();
                UpdateUniformShadow(v, seed.data(), 4096, 20, seed.data(), 128);
            }
        };
        for (unsigned i = 0; i < 30; ++i) run();
        allocations = 0;
        const auto start = std::chrono::steady_clock::now();
        for (unsigned i = 0; i < 4000; ++i) run();
        return std::pair{double(allocations) / 4000,
                         std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - start).count() / 4000};
    };
    for (unsigned n : {1, 8, 16, 64}) {
        UniformShadows reuse;
        Old baseline;
        const auto [ba, bt] = measure(baseline, n);
        const auto [ra, rt] = measure(reuse, n);
        std::printf("%u shadows: allocations/frame %.1f -> %.1f; us/frame %.2f -> %.2f\n", n, ba, ra, bt, rt);
    }
#endif
}
