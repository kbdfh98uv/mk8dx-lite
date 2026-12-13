// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkPipeline = u64;
using VkPrimitiveTopology = unsigned;
using VkVertexInputAttributeDescription = u32;
using VkVertexInputBindingDescription = u32;
constexpr VkPipeline VK_NULL_HANDLE = 0;
enum class Op {
    Draw, SetRenderTargets, BindProgram, BindVertexAttribs, BindVertexStreams,
    BindDepthStencil, BindColor, BindChannelMask, BindBlend, BindPolygon, PolygonOffset,
    DepthClamp, BlendColor, DepthRange, RasterizerDiscard, Texture,
};
enum class DrawKind { Other, Normal };
using VkFormat = u32;
struct Image {};
struct PipelineWalkState {
    std::vector<u64> program;
    std::vector<u32> attribs, streams;
    u64 depth_stencil{}, color{};
    u32 channel_mask{}, polygon{}, polygon_offset{}, color_id{}, uint_output_mask{};
    std::vector<Image*> colors;
    std::vector<VkFormat> color_formats;
    std::array<u64, 8> blend{};
    float bias_factor{}, bias_units{}, bias_clamp{}, blend_color[4]{}, depth_near{}, depth_far{};
    bool depth_clamp{}, discard{};
};
struct DrawState : PipelineWalkState {
    std::array<u64, 816> draw_only{};
};
struct PipelineState {
    PipelineWalkState value;
    std::span<Image* const> colors;
    std::span<const VkFormat> formats;
    PipelineState(const PipelineWalkState& st, std::span<Image* const> c, std::span<const VkFormat> f)
        : value(st), colors(c), formats(f) {}
};
struct Command {
    Op op;
    DrawKind draw = DrawKind::Normal;
    u32 stage{}, index{};
    u64 raw{}, args[1]{};
    float rgba[4]{};
    std::vector<u64> shaders;
    std::vector<u32> words;
    explicit Command(Op kind) : op(kind) {}
    const auto& Shaders() const { return shaders; }
};
struct FrameCommand { const Command* cmd; };
struct Frame { std::vector<FrameCommand> commands; };
struct ProgramEntry {
    bool ok = true, unsupported_resources = false;
    std::array<unsigned, 1> stages{1};
};
namespace LowSpec {
template<class F> void RunJobs(size_t count, u32, F f) { for (size_t i=0;i<count;++i) f(i); }
}
struct Backend {
    struct Layout { std::vector<u32> attrs, binds; } layout;
    DrawState persistent_state;
    const Command* ss_cmd = nullptr;
    const Command* hud_cmd = nullptr;
    unsigned supersample = 0, upscale = 0, ui = 0, target = 0;
    unsigned key_builds = 0, pipeline_failures = 0;
    std::map<std::vector<u64>, ProgramEntry> programs;
    std::unordered_map<std::string, VkPipeline> pipelines;
    std::vector<std::string> built;
    void RunSupersamplePoint(bool) { ++supersample; }
    void PrepareUpscalePoint(const Command&) { ++upscale; }
    void ApplyUiScale(const Command&) { ++ui; }
    Image target_image;
    void ApplyRenderTargets(PipelineWalkState& st, const Command& c, bool report) {
        assert(!report);
        ++target;
        st.color_id = c.index;
        st.colors = {&target_image, nullptr};
        st.color_formats = {33 + c.index, 0};
        st.uint_output_mask = c.index;
    }
/* EXACT_PROGRAM_LOOKUP_KEY */
    static std::optional<VkPrimitiveTopology> MapTopology(u32 raw) {
        if (raw >= 4) return {};
        return raw;
    }
    const Layout& CachedVertexLayout(unsigned, const PipelineWalkState& st) {
        layout.attrs = st.attribs;
        layout.binds = st.streams;
        return layout;
    }
    static std::string Key(const PipelineWalkState& st, VkPrimitiveTopology t,
                           std::span<const u32> attrs, std::span<const u32> binds) {
        std::string key;
        auto add = [&](const auto& v) { key.append(reinterpret_cast<const char*>(&v), sizeof(v)); };
        for (auto n : st.program) add(n);
        add(t); add(st.color); add(st.color_id); add(st.depth_stencil); add(st.channel_mask);
        add(st.polygon); add(st.polygon_offset); add(st.blend); add(st.bias_factor); add(st.bias_units);
        add(st.bias_clamp); add(st.depth_clamp); add(st.blend_color); add(st.depth_near); add(st.depth_far);
        add(attrs.size()); add(binds.size());
        for (auto v : attrs) add(v);
        for (auto v : binds) add(v);
        return key;
    }
    void PipelineKeyInto(std::string& key, const ProgramEntry&, const PipelineWalkState& st,
                         VkPrimitiveTopology topology, std::span<const u32> attrs, std::span<const u32> binds) {
        ++key_builds;
        key = Key(st, topology, attrs, binds);
    }
    VkPipeline CreatePipeline(const ProgramEntry&, const PipelineState& st, VkPrimitiveTopology topology,
                              std::span<const u32> attrs, std::span<const u32> binds) {
        assert(std::equal(st.colors.begin(), st.colors.end(), st.value.colors.begin(), st.value.colors.end()));
        assert(std::equal(st.formats.begin(), st.formats.end(), st.value.color_formats.begin(), st.value.color_formats.end()));
        built.push_back(Key(st.value, topology, attrs, binds));
        return built.size() - 1;
    }
    static u32 BoundedMemorySetting(const char*, u32, u32) { return 1; }
/* EXACT_WALK */
};

static Frame MakeFrame(const std::vector<Command>& commands) {
    Frame frame;
    for (const auto& cmd : commands) frame.commands.push_back({&cmd});
    return frame;
}
static Command Draw(u32 raw) {
    Command cmd{Op::Draw}; cmd.args[0] = raw; return cmd;
}
static Command Program(u64 id, unsigned stage = 0) {
    Command cmd{Op::BindProgram}; cmd.stage = stage; cmd.shaders = {id}; return cmd;
}
static Backend MakeBackend() {
    Backend b;
    for (u64 program : {1, 2}) {
        b.programs.emplace(std::vector<u64>{program}, ProgramEntry{});
        b.programs.emplace(std::vector<u64>{program, UINT64_MAX, 1}, ProgramEntry{});
    }
    return b;
}
#ifndef PIPELINE_BENCH
int main() {
    auto b = MakeBackend();
    std::vector<Command> commands{Draw(0), Program(1), Draw(0), Command{Op::Texture}, Draw(0),
        Program(9, 0x20), Draw(0), Draw(1), Draw(1), Draw(99), Draw(99),
        Draw(0), Program(2), Draw(0), Draw(0), Command{Op::SetRenderTargets}, Draw(0)};
    commands[15].index = 1;
    b.ss_cmd = b.hud_cmd = &commands[15];
    for (auto kind : {Op::BindVertexAttribs, Op::BindVertexStreams, Op::BindDepthStencil, Op::BindColor,
                     Op::BindChannelMask, Op::BindBlend, Op::BindPolygon, Op::PolygonOffset, Op::DepthClamp,
                     Op::BlendColor, Op::DepthRange, Op::RasterizerDiscard}) {
        Command state{kind};
        state.index = 1; state.raw = 1; state.rgba[0] = 1; state.words = {1, 2, 3};
        commands.push_back(state);
        commands.push_back(Draw(0));
        commands.push_back(Draw(0));
    }
    b.ss_cmd = b.hud_cmd = &commands[15];
    assert(b.PrebuildPipelines(MakeFrame(commands)));
    assert(b.key_builds == 16);
    if (std::getenv("KARTRECOMP_NATIVE_NOPARALLEL"))
        assert(b.built.empty() && b.pipelines.empty() && b.pipeline_failures == 0);
    else
        assert(b.built.size() == 15 && b.pipelines.size() == 15 && b.pipeline_failures == 1);
    assert(b.supersample == 1 && b.upscale == 1 && b.ui == 1 && b.target == 1);
    for (size_t i=0;i<b.built.size();++i) assert(b.pipelines.at(b.built[i])==i);
    std::puts("Pipeline walk state invalidation and publication PASS");
}
#endif
