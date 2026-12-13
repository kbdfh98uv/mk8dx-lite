// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "split_scalar.h"

namespace KartRuntime {
// A deferred GPU report can span two unrelated device pages. Keep backing
// identities for comparison only. Never dereference a pointer from submission.
// The device owner must keep translations stable during each individual call.
class QueryReport {
    uint64_t first_, second_;
    uintptr_t identity_[2]{};
    size_t split_;
    bool wide_;

    template<class Memory>
    auto Resolve(Memory& memory) const {
        auto* a = memory.template GetPointer<unsigned char>(first_);
        auto* b = split_ ? memory.template GetPointer<unsigned char>(second_) : a;
        return std::pair{a, b};
    }
public:
    template<class Memory>
    QueryReport(Memory& memory, uint64_t first, uint64_t second, size_t split, bool wide)
        : first_(first), second_(second), split_(split), wide_(wide) {
        if (split >= (wide ? 16u : 4u)) return;
        const auto [a, b] = Resolve(memory);
        identity_[0] = reinterpret_cast<uintptr_t>(a);
        identity_[1] = reinterpret_cast<uintptr_t>(b);
    }

    template<class Memory>
    bool Publish(Memory& memory, uint64_t value, uint64_t timestamp = 0) const {
        const auto [a, b] = Resolve(memory);
        if (!a || !b || identity_[0] != reinterpret_cast<uintptr_t>(a) ||
            identity_[1] != reinterpret_cast<uintptr_t>(b)) return false;
        auto guard = ReservationJournal::Process().Acquire();
        const auto pointer = [&](size_t offset) {
            return split_ && offset >= split_ ? b + (offset - split_) : a + offset;
        };
        const auto store = [&](size_t offset, auto word) {
            if (offset < split_ && split_ - offset < sizeof(word))
                StoreSplitScalar(offset, split_ - offset, word, pointer);
            else
                guard.StoreScalar(pointer(offset), word);
        };
        if (wide_) {
            store(8, timestamp);
            store(0, value);
        } else {
            store(0, static_cast<uint32_t>(value));
        }
        return true;
    }
};
} // namespace KartRuntime
