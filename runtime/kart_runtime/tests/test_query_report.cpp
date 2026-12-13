// SPDX-License-Identifier: GPL-3.0-or-later
#include "../query_report.h"
#include <cassert>
#include <cstring>
#include <iostream>

struct Memory {
    unsigned char *first, *second;
    template<class T> T* GetPointer(uint64_t address) {
        assert(address == 1 || address == 9);
        return address == 1 ? first : second;
    }
};

int main() {
    using namespace KartRuntime;
    alignas(64) unsigned char ram[256];
    unsigned cases = 0;
    for (size_t width : {4u, 16u}) {
        for (size_t split = 0; split < width; ++split) {
            const auto offset = 64 - (split ? split : width);
            Memory memory{ram + offset, ram + 128};
            QueryReport report(memory, 1, 9, split, width == 16);
            const uint64_t value = 0x123456789abcdef0ULL;
            const uint64_t stamp = 0xfedcba9876543210ULL;
            const uint64_t words[]{value, stamp};
            for (int mode = 0; mode < (split ? 5 : 3); ++mode) {
                auto current = memory;
                if (mode == 1) current.first = nullptr;
                if (mode == 2) current.first = ram + 192;
                if (mode == 3) current.second = nullptr;
                if (mode == 4) current.second = ram + 192;
                std::memset(ram, 0xa5, sizeof ram);
                unsigned char expected[sizeof ram];
                std::memcpy(expected, ram, sizeof ram);
                if (!mode) {
                    std::memcpy(expected + offset, words, split ? split : width);
                    if (split) std::memcpy(expected + 128,
                        reinterpret_cast<const unsigned char*>(words) + split, width - split);
                }
                auto& journal = ReservationJournal::Process();
                const auto key = reinterpret_cast<uintptr_t>(ram);
                auto a = journal.Acquire().Capture(key);
                auto b = journal.Acquire().Capture(key + 128);
                assert(report.Publish(current, value, stamp) == !mode);
                assert(std::memcmp(ram, expected, sizeof ram) == 0);
                auto guard = journal.Acquire();
                assert(guard.Matches(a, key) == bool(mode));
                assert(guard.Matches(b, key + 128) == (mode || !split));
                ++cases;
            }
        }
    }
    std::cout << "PASS " << cases << " query mapping and invalidation cases\n";
}
