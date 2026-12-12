// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <vector>

using u64 = std::uint64_t;
namespace Tegra::Texture { using TICEntry = int; }
using DecodedTexture = int;
using SampledTexture = int;

namespace LowSpec {
struct Batch { size_t attempts{}, limit{}; };
thread_local Batch batch;
template <class F> void RunJobs(size_t attempts, size_t limit, F run) {
    batch = {attempts, std::min(attempts, limit)};
    for (size_t i = 0; i < attempts; ++i) run(i);
}
}

template<bool candidate>
struct Renderer {
    std::mutex lock;
    std::vector<int> pre_threads;
    unsigned hit_mask{};
    size_t probes{};
    size_t decodes{};
    u64 TicKey(int v) const { return v; }
    bool TakePredecoded(u64 key, int tic, int& out) {
        std::scoped_lock guard{lock};
        ++probes;
        assert(key == static_cast<u64>(tic));
        if (hit_mask & (1u << tic)) {
            out = tic * 2;
            return true;
        }
        return false;
    }
    int DecodeTexture(int tic) { ++decodes; return tic * 2; }
    int CreateTexture(int tic, int d) const { assert(d == tic * 2); return d; }

    /* EXACT_UPLOAD_BOTH */

    int Upload(int tic) {
        if constexpr (candidate) return UploadTextureInner(tic);
        return UploadTextureReference(tic);
    }

    std::pair<int, std::array<int, 16>> Run(size_t end, size_t count) {
        std::array<int, 16> decoded{};
        [[maybe_unused]] std::array<char, 16> have{};
        const size_t done = 0;
        std::array<std::pair<u64, int>, 16> jobs;
        for (size_t i = 0; i < jobs.size(); ++i) jobs[i] = {i, static_cast<int>(i)};
        int taken = 0;
        LowSpec::batch = {};
        /* EXACT_BATCH_BOTH */
        return {taken, decoded};
    }
};

int main() {
    Renderer<false> base;
    Renderer<true> next;
    std::size_t checked = 0;
    for (size_t n = 1; n <= 16; ++n) {
        for (unsigned scenario = 0; scenario <= (1u << n); ++scenario) {
            const bool enabled = scenario != (1u << n);
            const unsigned mask = enabled ? scenario : 0;
            for (auto* workers : {&base.pre_threads, &next.pre_threads}) workers->assign(enabled, 1);
            base.hit_mask = next.hit_mask = mask;
            base.decodes = next.decodes = base.probes = next.probes = 0;
            const size_t count = (mask % 16) + 1;
            const auto expected = base.Run(n, count);
            const auto batch = LowSpec::batch;
            assert(next.Run(n, count) == expected);
            assert(LowSpec::batch.attempts == batch.attempts && LowSpec::batch.limit == batch.limit);
            assert(next.decodes == base.decodes && next.probes == (enabled ? n : 0));
            assert(expected.first == std::popcount(mask));
            assert(next.Upload(n - 1) == base.Upload(n - 1));
            assert(next.decodes == base.decodes && next.probes == (enabled ? n + 1 : 0));
            ++checked;
        }
    }
    std::printf("%zu texture-cache cases; zero lock/probe calls with no workers\n", checked);
}
