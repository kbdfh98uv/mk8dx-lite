// SPDX-License-Identifier: GPL-3.0-or-later
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <vector>

using u64 = std::uint64_t;
using u32 = std::uint32_t;

#include "native_program_lookup_key.inc"

int main() {
    using Key = std::vector<u64>;
    Key scratch{1234, 5678};
    const auto* original = scratch.data();
    const auto capacity = scratch.capacity();
    std::map<Key, u32> programs;
    for (u32 n = 0; n <= 8; ++n) {
        for (u32 prefix = 0; prefix <= 32; ++prefix) {
            Key stages(n);
            for (u32 i = 0; i < n; ++i) stages[i] = (u64{i} << 61) ^ (prefix * 7 + i);
            if (prefix == 32 && n > 1) stages[n - 2] = UINT64_MAX;
            for (u32 mask = 0; mask <= 255; ++mask) {
                Key expected = stages;
                const Key snapshot = scratch;
                const auto* before = scratch.data();
                const auto cap = scratch.capacity();
                if (mask) {
                    expected.push_back(UINT64_MAX);
                    expected.push_back(mask);
                }
                const auto& key = ProgramLookupKey(scratch, stages, mask);
                assert(expected == key);
                assert(&key == (mask ? &scratch : &stages));
                if (!mask) {
                    assert(scratch == snapshot && before == scratch.data() && cap == scratch.capacity());
                    if (n == 0 && prefix == 0) {
                        assert(original == scratch.data() && capacity == scratch.capacity());
                    }
                }
                const auto [it, inserted] = programs.try_emplace(key, mask);
                const auto [again, duplicate_insert] = programs.try_emplace(key, UINT32_MAX);
                assert(it == again && !duplicate_insert && it->first == expected);
                if (inserted) assert(it->second == mask);
            }
        }
    }
    assert(programs.find({})->second == 0);
    assert(programs.find({UINT64_MAX, 255})->second == 255);
    std::puts("76032 program lookup cases preserve key bytes, ownership and memo variants");
}
