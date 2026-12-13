// SPDX-License-Identifier: GPL-3.0-or-later
#include "../split_scalar.h"
#include <cassert>
#include <cstring>
#include <iostream>

using namespace KartRuntime;

template<class T>
void Check(T value) {
    alignas(64) unsigned char ram[192]{};
    auto& journal = ReservationJournal::Process();
    for (size_t first = 1; first < sizeof(T); ++first) {
        const auto start = 64 - first;
        for (unsigned missing = 0; missing < 3; ++missing) {
            std::memset(ram, 0xa5, sizeof ram);
            unsigned char expected[sizeof ram];
            std::memcpy(expected, ram, sizeof ram);
            auto resolve = [&](uint64_t address) -> unsigned char* {
                assert(address == start || address == 64);
                if (address == start) return missing == 1 ? nullptr : ram + start;
                return missing == 2 ? nullptr : ram + 128;
            };
            const auto base = reinterpret_cast<uintptr_t>(ram);
            auto a = journal.Acquire().Capture(base);
            auto gap = journal.Acquire().Capture(base + 64);
            auto b = journal.Acquire().Capture(base + 128);
            if (!missing) {
                std::memcpy(expected + start, &value, first);
                std::memcpy(expected + 128, reinterpret_cast<unsigned char*>(&value) + first,
                            sizeof(T) - first);
            }
            StoreSplitScalar(start, first, value, resolve);
            assert(!std::memcmp(expected, ram, sizeof ram));
            assert(LoadSplitScalar<T>(start, first, resolve) == (missing ? T{} : value));
            auto guard = journal.Acquire();
            assert(guard.Matches(a, base) == bool(missing));
            assert(guard.Matches(b, base + 128) == bool(missing));
            assert(guard.Matches(gap, base + 64));
        }
    }
}

int main() {
    Check<uint16_t>(0xdead);
    Check<uint32_t>(0xdeadbeef);
    Check<uint64_t>(0x0123456789abcdefULL);
    std::cout << "PASS 33 split scalar mapping and invalidation cases\n";
}
