// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <span>
#include <thread>
#include <unordered_set>
#include <utility>
#include <vector>

#if defined(KARTRECOMP_USE_PINNED_DENSE)
#include <ankerl/unordered_dense.h>
#else
// Standalone mock builds do not fetch Suyu's pinned dependency.
namespace ankerl::unordered_dense { template<class T> using set = std::unordered_set<T>; }
#endif

using u32 = uint32_t;
using u64 = uint64_t;
enum class Op { BindProgram, BindTexture, Draw, Other };
struct Command {
    Op op;
    u32 stage{}, index{};
    u64 handle{};
    std::vector<u64> stages;
    std::span<const u64> Shaders() const { return stages; }
};
struct FrameCommand { const Command* cmd; };
struct Frame { std::vector<FrameCommand> commands; };
namespace Tegra::Texture {
struct TICEntry { u32 id; };
}
struct Profile {
    enum { PrebuildTextures };
    struct Scope { Scope(Profile&, int) {} };
};
static u32 BoundedMemorySetting(const char*, u32 count, u32) { return count; }
namespace LowSpec {
template <typename F>
void RunJobs(size_t count, u32, F fn) {
    for (size_t i = 0; i < count; ++i) fn(i);
}
}
struct Renderer {
/* EXACT_STAGE_COMPARE */
    using TextureTable = std::array<std::array<u64, 32>, 6>;
    struct ProgramEntry {
        bool speculative = false, ok = true;
        u64 handle = 0;
    };
    Profile prof;
    std::map<std::vector<u64>, ProgramEntry, ProgramStagesLess> programs;
    ProgramEntry* last_program = nullptr;
    std::span<const u64> last_program_stages;
    int speculation_misses = 0, program_failures = 0;
    size_t speculation_checks = 0, destroys = 0;
    std::vector<std::pair<u64, u64>> builds;
    std::vector<TextureTable> build_tables;
    std::vector<u32> prefetched;
    bool SpeculationHolds(const ProgramEntry& e, std::span<const u64>, const TextureTable& textures) {
        ++speculation_checks;
        return e.handle == textures[0][0];
    }
    void DestroyProgram(ProgramEntry&) { ++destroys; }
/* EXACT_ID_SET */
    void QueueTexturePrefetch(u32 id, PrefetchTextureJobs& jobs,
                              PrefetchTextureKeySet& keys) {
        if (keys.Insert(id % 1024)) jobs.Push(id, Tegra::Texture::TICEntry{id});
    }
    void PrefetchTextures(std::span<const PrefetchTextureJob> jobs) {
        for (const auto& item : jobs) prefetched.push_back(item.second.id);
    }
    ProgramEntry BuildProgram(const std::vector<u64>& code, const TextureTable& textures) {
        builds.emplace_back(code.at(0), textures[0][0]);
        build_tables.push_back(textures);
        return {false, code[0] != 4, textures[0][0]};
    }
/* EXACT_PROGRAM_SCAN */
};

static Command Bind(u64 id, u32 stage = 0) { return {Op::BindProgram, stage, 0, 0, {id}}; }
static Command Texture(u64 id) { return {Op::BindTexture, 0, 0, id, {}}; }
static const Command draw{Op::Draw, 0, 0, 0, {}};
static Frame MakeFrame(const std::vector<Command>& commands) {
    Frame f;
    for (const auto& c : commands) f.commands.push_back({&c});
    return f;
}
int main() {
    const bool parallel = !std::getenv("KARTRECOMP_NATIVE_NOPARALLEL");
    const bool prefetch = !std::getenv("KARTRECOMP_NATIVE_NOPREFETCH");
    Renderer r;
    r.programs.emplace(std::vector<u64>{1}, Renderer::ProgramEntry{true, true, 15});
    r.programs.emplace(std::vector<u64>{2}, Renderer::ProgramEntry{true, true, 16});
    const auto cached = r.programs.find(std::vector<u64>{2});
    r.last_program = &cached->second;
    r.last_program_stages = cached->first;
    const std::vector<Command> commands{
        draw, Bind(1), Texture(15), draw, Texture(99), draw, Bind(900, 0x20), draw,
        Bind(2), draw, Texture(16), draw, Bind(2), draw,
        Bind(3), Texture(20), draw, Texture(21), draw,
        {Op::BindProgram, 0, 0, 0, {}}, draw, Bind(4), draw, Bind(1), draw, Bind(3), draw,
    };
    r.PrebuildPrograms(MakeFrame(commands));
    assert(r.speculation_checks == 2 && r.speculation_misses == 1 && r.destroys == 1);
    assert(!r.programs.at({1}).speculative && r.last_program == nullptr && r.last_program_stages.empty());
    if (parallel) {
        assert((r.builds == std::vector<std::pair<u64, u64>>{{2, 99}, {3, 20}, {4, 21}}));
        assert(r.program_failures == 1 && r.programs.at({2}).handle == 99 && r.programs.at({3}).handle == 20);
    } else {
        assert(r.builds.empty() && !r.programs.contains({2}) && !r.programs.contains({3}) && !r.programs.contains({4}));
    }
    if (prefetch) assert((r.prefetched == std::vector<u32>{15, 99, 16, 20, 21}));
    else assert(r.prefetched.empty());

    // Compare membership and first occurrence through every promotion size.
    for (u32 count : {0u, 1u, 7u, 8u, 9u, 16u, 64u, 128u, 512u, 1024u, 4096u}) {
        Renderer::PrefetchTextureKeySet keys;
        std::unordered_set<u64> reference;
        for (u32 i = 0; i < count; ++i) {
            for (u64 k : {u64(i), u64(i % 19) << 42, UINT64_MAX - i, u64(i)}) {
                assert(keys.Insert(k) == reference.insert(k).second);
            }
        }
    }
    {
        Renderer aliases;
        std::vector<Command> work;
        std::vector<u32> expected;
        for (u32 i = 1; i <= 48; ++i) {
            work.push_back(Texture(i));
            work.push_back(Texture(i + 1024)); // different handle ID, same descriptor key
            expected.push_back(i);
        }
        aliases.PrebuildPrograms(MakeFrame(work));
        if (prefetch) assert(aliases.prefetched == expected);
        else assert(aliases.prefetched.empty());
    }

    // Lexicographic lookup must distinguish prefixes, order, and high bits.
    {
        using Key = std::vector<u64>;
        const std::array<Key, 10> keys{{
            {}, {0}, {0, 0}, {0, 1}, {1}, {1, 0}, {1, 0, 0},
            {1, UINT64_MAX}, {u64{1} << 63}, {UINT64_MAX},
        }};
        Renderer::ProgramStagesLess less;
        Renderer warm;
        for (size_t i = 0; i < keys.size(); ++i) {
            warm.programs.emplace(keys[i], Renderer::ProgramEntry{false, true, i});
            for (const auto& other : keys) {
                assert(less(std::span{keys[i]}, other) == (keys[i] < other));
                assert(less(keys[i], std::span{other}) == (keys[i] < other));
            }
        }
        for (size_t i = 0; i < keys.size(); ++i) {
            assert(warm.programs.find(std::span{keys[i]})->second.handle == i);
        }
        assert(warm.programs.find(std::span<const u64>{std::array<u64, 2>{1, 2}}) == warm.programs.end());

        if (parallel) {
            Renderer cold;
            {
                const std::vector<Command> work{
                    {Op::BindProgram, 0, 0, 0, {1, 0}}, draw,
                    Bind(1), draw,
                    {Op::BindProgram, 0, 0, 0, {1, 0}}, draw,
                    {Op::BindProgram, 0, 0, 0, {1, 0, 0}}, draw,
                    Bind(900, 0x20), draw, // compute bind must not replace graphics stages
                    Bind(UINT64_MAX), draw,
                };
                cold.PrebuildPrograms(MakeFrame(work));
            }
            // The input commands are gone: the queued nodes own their keys.
            assert(cold.builds.size() == 4 && cold.programs.size() == 4);
            for (size_t i : {4u, 5u, 6u, 9u}) {
                assert(cold.programs.find(std::span{keys[i]}) != cold.programs.end());
            }
        }
    }

    // One miss is still left to the immediate draw, not a worker.
    Renderer single;
    const std::vector<Command> one{Bind(2), draw, draw, draw};
    single.PrebuildPrograms(MakeFrame(one));
    assert(single.builds.empty() && single.programs.empty());

    if (parallel) {
        Renderer batch;
        std::vector<Command> work;
        std::vector<Renderer::TextureTable> expected;
        Renderer::TextureTable current{};
        // Shared snapshots, duplicate rebinding, and changes in the final
        // texture slot. Subsequent writes must never change earlier jobs.
        for (u64 id = 10; id < 270; ++id) {
            if (id % 13 == 0) current[5][31] = id;
            work.push_back({Op::BindTexture, 5, 31, current[5][31], {}});
            work.push_back(Bind(id));
            work.push_back(draw);
            expected.push_back(current);
            if (id % 7 == 0) {
                work.push_back(Texture(id));
                work.push_back(draw);
                current[0][0] = id;
            }
        }
        batch.PrebuildPrograms(MakeFrame(work));
        assert(batch.build_tables == expected);
        for (u64 i = 0; i < expected.size(); ++i) assert(batch.builds[i].first == i + 10);

        // Crossing the 512-entry boundary must not change any previously
        // saved table, even when every program sees different bindings.
        Renderer dense;
        work.clear();
        expected.clear();
        current = {};
        for (u64 i = 0; i < 513; ++i) {
            const u32 stage = (i / 32) % 6;
            const u32 slot = i % 32;
            current[stage][slot] = i + 1;
            work.push_back({Op::BindTexture, stage, slot, i + 1, {}});
            work.push_back(Bind(i + 10));
            work.push_back(draw);
            expected.push_back(current);
        }
        dense.PrebuildPrograms(MakeFrame(work));
        assert(dense.build_tables == expected);
        for (u64 i = 0; i < expected.size(); ++i) assert(dense.builds[i].first == i + 10);
    }
}
