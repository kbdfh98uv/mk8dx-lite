// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "reservation_journal.h"

namespace KartRuntime {
// Only for unaligned scalars crossing a translation boundary. The caller
// checks the address-space limit and keeps mappings stable. Resolve both
// fragments before mutating either. Never assume adjacent host pages.
template<class T, class Resolve>
T LoadSplitScalar(uint64_t address, size_t first, Resolve resolve) {
    static_assert(std::is_trivially_copyable_v<T>);
    if (!first || first >= sizeof(T)) return {};
    const auto* a = resolve(address);
    const auto* b = resolve(address + first);
    if (!a || !b) return {};
    std::array<unsigned char, sizeof(T)> bytes{};
    for (size_t i = 0; i < sizeof(T); ++i)
        bytes[i] = ReservationJournal::LoadScalar<unsigned char>(
            i < first ? a + i : b + (i - first));
    return std::bit_cast<T>(bytes);
}

template<class T, class Resolve>
void StoreSplitScalar(uint64_t address, size_t first, T value, Resolve resolve) {
    static_assert(std::is_trivially_copyable_v<T>);
    if (!first || first >= sizeof(T)) return;
    auto* a = resolve(address);
    auto* b = resolve(address + first);
    if (!a || !b) return;
    const auto bytes = std::bit_cast<std::array<unsigned char, sizeof(T)>>(value);
    auto guard = ReservationJournal::Process().Acquire();
    for (size_t i = 0; i < sizeof(T); ++i)
        guard.StoreScalar(i < first ? a + i : b + (i - first), bytes[i]);
}
} // namespace KartRuntime
