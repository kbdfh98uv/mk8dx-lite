// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <span>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

using VkPipeline = std::uint64_t;
constexpr VkPipeline VK_NULL_HANDLE = 0;
struct ProgramEntry {};
using VkFormat = unsigned;
struct Image {};
struct DrawState {
    int state = 3;
    std::vector<Image*> colors;
    std::vector<VkFormat> color_formats;
};
struct PipelineState {
    int state;
    std::span<Image* const> colors;
    std::span<const VkFormat> formats;
    PipelineState(const DrawState& st, std::span<Image* const> c, std::span<const VkFormat> f)
        : state(st.state), colors(c), formats(f) {}
};
using VkPrimitiveTopology = unsigned;
using VkVertexInputAttributeDescription = unsigned;
using VkVertexInputBindingDescription = unsigned;
struct Layout { std::vector<unsigned> attrs, binds; };

/* EXACT_ARENA */

template <typename Map>
static bool Prebuild(Map& live, const std::vector<std::string>& input, bool no_parallel,
                     std::vector<std::size_t>& scheduled, unsigned& pipeline_failures) {
    const std::unordered_map<unsigned, ProgramEntry> p{{1, {}}};
    const auto it = p.begin();
    DrawState st;
    std::array<Image, 8> images;
    std::vector<std::vector<Image*>> expected_colors;
    std::vector<std::vector<VkFormat>> expected_formats;
    const auto topology = &it->first;
    std::vector<Layout> layouts;
    Map pipelines;
    pipelines.swap(live);
    /* EXACT_QUEUE_TYPES */
    for (std::size_t i = 0; i < input.size(); ++i) {
        key = input[i];
        Layout layout;
        for (unsigned j = 0; j < i % 33; ++j) layout.attrs.push_back(i * 33 + j);
        for (unsigned j = 0; j < i % 18; ++j) layout.binds.push_back(i * 18 + j);
        st.colors.clear();
        st.color_formats.clear();
        for (unsigned j = 0; j < i % 9; ++j) {
            st.colors.push_back((i + j) % 3 == 0 ? nullptr : &images[j]);
            st.color_formats.push_back(100 * i + j);
        }
        /* EXACT_QUEUE_DISCOVERY */
        expected_colors.push_back(st.colors);
        expected_formats.push_back(st.color_formats);
        layouts.push_back(std::move(layout));
        scheduled.push_back(i);
    }
    /* EXACT_FINISH_WALK */
    // Invalidate the walk's backing vectors before any worker reads the snapshots.
    decltype(st.colors){}.swap(st.colors);
    decltype(st.color_formats){}.swap(st.color_formats);
    const auto build = [&](std::size_t start) {
        for (std::size_t i = start; i < jobs.size(); i += 3) {
            const auto CreatePipeline = [&](const ProgramEntry& prog, PipelineState s, VkPrimitiveTopology prim,
                                            std::span<const unsigned> attrs, std::span<const unsigned> binds) {
                assert(&prog == &it->second && s.state == 3 && prim == 1);
                assert(std::equal(attrs.begin(), attrs.end(), layouts[i].attrs.begin(), layouts[i].attrs.end()));
                assert(std::equal(binds.begin(), binds.end(), layouts[i].binds.begin(), layouts[i].binds.end()));
                assert(std::equal(s.colors.begin(), s.colors.end(), expected_colors[i].begin(), expected_colors[i].end()));
                assert(std::equal(s.formats.begin(), s.formats.end(), expected_formats[i].begin(), expected_formats[i].end()));
                // Null is an attempted-but-failed pipeline, not a lookup miss.
                return i % 7 == 0 ? VK_NULL_HANDLE : i + 100;
            };
            /* EXACT_QUEUE_WORKER */
        }
    };
    std::thread first(build, 0), second(build, 1);
    build(2);
    first.join();
    second.join();
    /* EXACT_QUEUE_PUBLICATION */
    pipelines.swap(live);
    return true;
}

static std::string Key(unsigned i, std::size_t width) {
    std::string key(width, static_cast<char>(i * 73));
    for (unsigned j = 0; j < 4; ++j) key[j] = static_cast<char>(i >> (8 * j));
    key[width - 1] = '\0';
    return key;
}
struct Collide { std::size_t operator()(const std::string&) const noexcept { return 0; } };

template <typename Map>
static void Check(unsigned unique, unsigned draws, std::size_t width, bool no_parallel) {
    Map live{{Key(0, width), 999}, {Key(1, width), 998}};
    std::unordered_set<std::string> seen{Key(0, width), Key(1, width)};
    std::vector<std::string> input;
    std::vector<std::size_t> scheduled, expected;
    for (unsigned i = 0; i < draws; ++i) {
        input.push_back(Key((i * 17) % unique, width));
        if (seen.insert(input.back()).second) expected.push_back(i);
    }
    unsigned failures = 0, expected_failures = 0;
    assert(Prebuild(live, input, no_parallel, scheduled, failures) == !expected.empty());
    if (no_parallel) assert(scheduled.empty());
    else assert(scheduled == expected);
    if (expected.size() >= 2 && !no_parallel) {
        assert(live.size() == 2 + expected.size());
        for (std::size_t i = 0; i < expected.size(); ++i) {
            const auto handle = i % 7 == 0 ? VK_NULL_HANDLE : i + 100;
            expected_failures += handle == VK_NULL_HANDLE;
            assert(live.at(input[expected[i]]) == handle);
        }
    } else {
        assert(live.size() == 2);
    }
    assert(live.at(Key(0, width)) == 999 && live.at(Key(1, width)) == 998);
    assert(failures == expected_failures);
}

int main() {
    unsigned cases = 0;
    for (bool no_parallel : {false, true})
        for (auto draws : {0u, 1u, 2u, 31u, 512u})
            for (auto unique : {1u, 3u, 16u, 257u})
                for (auto width : {8u, 48u, 384u}) {
                    Check<std::unordered_map<std::string, VkPipeline>>(unique, draws, width, no_parallel);
                    Check<std::unordered_map<std::string, VkPipeline, Collide>>(unique, draws, width, no_parallel);
                    cases += 2;
                }
    std::printf("%u pending pipeline identity and publication cases PASS\n", cases);
}
