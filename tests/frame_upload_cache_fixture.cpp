// SPDX-License-Identifier: GPL-3.0-or-later
// Build with -std=c++20, the patched suyu src path, and the unordered_dense include path.
#include "suyu_cmd/native_gpu/low_spec_frame_upload_cache.h"

#include <cassert>
#include <cstddef>
#include <iostream>
#include <unordered_map>

using U = std::uint64_t;
struct Entry {
    U source, size, offset;
    bool operator==(const Entry&) const = default;
};
struct Counts {
    static inline std::size_t allocations{}, live{};
};
template <class T> struct Alloc {
    using value_type = T;
    Alloc() = default;
    template <class V> Alloc(const Alloc<V>&) {}
    T* allocate(std::size_t n) {
        auto* p = std::allocator<T>{}.allocate(n);
        ++Counts::allocations;
        Counts::live += n * sizeof(T);
        return p;
    }
    void deallocate(T* p, std::size_t n) {
        Counts::live -= n * sizeof(T);
        std::allocator<T>{}.deallocate(p, n);
    }
    template <class V> bool operator==(const Alloc<V>&) const { return true; }
};
using Cache = KartRecomp::LowSpec::FrameUploadCache<Entry, Alloc<std::pair<U, Entry>>>;

int main() {
    {
        Cache cache;
        std::unordered_map<U, Entry> expected;
        for (U frame = 0; frame < 128; ++frame) {
            const U count = frame % 11 == 0 ? 9200 : (frame % 9) * 129;
            for (U i = 0; i < count; ++i) {
                const U src = i * 256 + frame;
                const U size = 16 + (i % 8) * 16;
                const U normal = src * 0x9E3779B97F4A7C15ULL ^ size;
                const U snap = (src << 1) * 0xC2B2AE3D27D4EB4FULL ^ size ^ 0xA5A5;
                // Force key collisions, including after reallocation. Full
                // source/size/offset checks are still performed by the caller.
                const U key = i % 7 == 0 ? 0 : i % 2 ? normal : snap;
                const Entry e{i % 2 ? src : ~src, size, i * 16 + frame};
                const auto old = expected.find(key);
                const auto got = cache.find(key);
                assert((old == expected.end()) == (got == cache.end()));
                if (old != expected.end()) assert(old->second == got->second);
                cache[key] = expected[key] = e;
                assert(cache.find(key)->second == e);
            }
            cache.clear();
            for (const auto& [key, entry] : expected) {
                assert(cache.find(key) == cache.end());
            }
            expected.clear();
        }
    }
    assert(Counts::live == 0);
    {
        Cache cache;
        for (U i = 0; i < 8192; ++i) cache[i] = {i, 64, i * 16};
        cache.clear();
        const auto retained = Counts::live;
        const auto warmed = Counts::allocations;
        for (U frame = 0; frame < 15; ++frame) {
            for (U i = 0; i < 768; ++i) cache[i] = {i, 32, i * 16};
            cache.clear();
            assert(cache.find(0) == cache.end());
            assert(Counts::live == retained && Counts::allocations == warmed);
        }
        // An active frame resets the quiet counter without reallocating.
        for (U i = 0; i < 2048; ++i) cache[i] = {i, 64, i * 16};
        cache.clear();
        for (int i = 0; i < 15; ++i) cache.clear();
        assert(Counts::live == retained && Counts::allocations == warmed);
        cache.clear();
        assert(Counts::live < retained / 8);
        const Entry again{0, 16, 0};
        cache[0] = again;
        assert(cache.find(0)->second == again);
    }
    assert(Counts::live == 0);
    {
        Cache cache;
        for (U i = 0; i < 8192; ++i) cache[i] = {i, 64, i * 16};
        cache.clear();
        const auto burst = Counts::live;
        for (U frame = 0; frame < 16; ++frame) {
            // The last quiet frame is empty. The high-water mark, not that
            // final frame, determines the space needed for the next cycle.
            for (U i = 0; i < (frame % 3 == 0 && frame < 15 ? 768 : 0); ++i) {
                cache[i] = {i, 32, i * 16};
            }
            cache.clear();
        }
        const auto trimmed = Counts::live;
        const auto at_trim = Counts::allocations;
        assert(trimmed < burst / 8);
        for (U i = 0; i < 768; ++i) {
            const Entry v{i, 32, i * 16};
            cache[i] = v;
            assert(cache.find(i)->second == v);
        }
        assert(Counts::allocations == at_trim);
        std::cout << "Quiet workload: " << burst << " -> " << trimmed
                  << " retained bytes, zero allocations on the next 768 inserts\n";
    }
    assert(Counts::live == 0);
    std::cout << "128 frames: exact cache parity, allocation reuse and burst trimming passed\n";
}
