// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <span>
#include <vector>
using u64 = std::uint64_t;
using u32 = std::uint32_t;
constexpr u64 marker = ~u64{0};
struct DrawState { u32 uint_output_mask = 0; bool textures = true; };
struct ProgramEntry { bool ok; bool speculative; unsigned generation; };
struct Map : std::map<std::vector<u64>, ProgramEntry> {
    unsigned lookups = 0;
    auto try_emplace(const std::vector<u64>& key) {
        ++lookups;
        return std::map<std::vector<u64>, ProgramEntry>::try_emplace(key);
    }
};
struct Backend {
    Map programs;
    ProgramEntry* last_program = nullptr;
    u32 last_program_mask = 0;
    std::span<const u64> last_program_stages;
    std::vector<u64> program_key_scratch;
    unsigned speculation_misses = 0, program_failures = 0, builds = 0, destruction = 0;
    static bool SpeculationHolds(const ProgramEntry&, const std::vector<u64>&, bool allowed) {
        return allowed;
    }
    void DestroyProgram(ProgramEntry&) { ++destruction; }
    ProgramEntry BuildProgram(const std::vector<u64>& stages, bool, u32) {
        return {stages.front() != 3, false, ++builds};
    }
    void ResetMemo() {
        last_program = nullptr;
        last_program_stages = {};
    }
/* EXACT_KEY */
/* EXACT_MEMO */
};

int main() {
    const char* value = std::getenv("KARTRECOMP_PROGRAM_MEMO");
    const bool memo = !(value && *value == '0');
    Backend b;
    DrawState st;
    std::vector<u64> stages{1, 51};
    auto* normal = b.GetProgram(stages, st);
    auto& normal_key = b.programs.find(stages)->first;
    assert(normal->generation == 1 && b.programs.lookups == 1);
    if (memo) assert(b.last_program_stages.data() == normal_key.data());
    std::vector<u64> different_storage = stages;
    assert(b.GetProgram(different_storage, st) == normal);
    assert(b.programs.lookups == (memo ? 1u : 2u));
    st.uint_output_mask = 4;
    const auto* integer = b.GetProgram(stages, st);
    assert(integer != normal && integer->generation == 2);
    if (memo) {
        const auto& key = b.programs.find({1, 51, marker, 4})->first;
        assert(b.last_program_stages.size() == stages.size() && b.last_program_stages.data() == key.data());
    }
    st.uint_output_mask = 8;
    assert(b.GetProgram(stages, st) != integer);
    st.uint_output_mask = 4;
    assert(b.GetProgram(stages, st) == integer);
    st.uint_output_mask = 0;
    assert(b.GetProgram(stages, st) == normal);

    b.ResetMemo(); // same order as speculative replacement and the frame-start reset
    b.programs.erase(stages);
    b.programs.emplace(stages, ProgramEntry{true, true, 1234});
    st.textures = false;
    normal = b.GetProgram(stages, st);
    assert(b.speculation_misses == 1 && b.destruction == 1 && !normal->speculative);
    assert(b.GetProgram(stages, st) == normal && b.builds == 4);
    b.ResetMemo();
    b.programs.erase(stages);
    b.programs.emplace(stages, ProgramEntry{true, true, 4321});
    st.textures = true;
    assert(b.GetProgram(stages, st)->generation == 4321 && b.builds == 4);

    stages = {3};
    assert(!b.GetProgram(stages, st)->ok);
    assert(!b.GetProgram(stages, st)->ok && b.program_failures == 1 && b.builds == 5);
    if (memo) assert(b.last_program_stages.size() == 1);
    else assert(!b.last_program && b.last_program_stages.empty());
    std::puts("Program memo: owned prefixes, stable hits, mask variants, replacement and failure PASS");
}
