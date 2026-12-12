// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <optional>
#include <span>
#include <string>
#include <tuple>
#include <vector>

using u32 = uint32_t;
using u64 = uint64_t;
using ImageKey = std::tuple<u64, u64, u32, u32, u32>;
enum class Op { Draw, SetRenderTargets, Other };
enum { VK_FORMAT_A2B10G10R10_UNORM_PACK32 = 61 };
struct FormatInfo { u32 format; };
static size_t format_lookups = 0;
static std::optional<FormatInfo> MapFormat(u32 f) {
    ++format_lookups;
    if (!f) return std::nullopt;
    return FormatInfo{f};
}
static u32 TexelClass(u32 f) { return f; }
struct TextureDesc {
    bool valid = false;
    u32 width = 0, height = 0, format = 0;
    u64 pool = 0, offset = 0;
};
struct Extra {
    TextureDesc depth;
    std::vector<TextureDesc> colors;
};
struct Command {
    Op op;
    Extra extra;
    const Extra& Ex() const { return extra; }
};
struct FrameCommand { const Command* cmd; };
struct Frame {
    TextureDesc present;
    std::vector<FrameCommand> commands;
};
static std::string debug_row;
namespace fmt {
static std::string String(const char* s) { return s; }
template <typename T> std::string String(T n) { return std::to_string(n); }
template <typename... Args>
std::string format(const char*, Args... args) {
    std::string out;
    ((out += String(args) + ':'), ...);
    return out;
}
}
static void TestLog(const char*, u64, const std::string& row) { debug_row = row; }
template <typename... Args>
static void TestLog(const char*, Args...) {}
#define LOG_INFO(category, ...) TestLog(__VA_ARGS__)

struct Scanner {
    bool frame_has_scene = false, multi_view = false, multi_view_logged = false, multi_tonemap_frame = false;
    const Command *hud_cmd = nullptr, *tm_cmd = nullptr, *ss_cmd = nullptr;
    std::optional<ImageKey> ui_key;
    ImageKey ss_key{}, tm_key{};
    TextureDesc ss_desc{}, tm_desc{};
    float scene_ratio = 1;
    u64 frames = 1;
    void ResetCommands() { hud_cmd = tm_cmd = ss_cmd = nullptr; }
    static u32 PictureWidth(const Frame&) { return 1280; }
/* EXACT_UPSCALE */
};

static TextureDesc Tex(u32 width, u32 format, u64 offset) {
    return {true, width, width / 2, format, 123, offset};
}
static Command Pass(TextureDesc color, bool depth = false) {
    return {Op::SetRenderTargets, {TextureDesc{depth}, {color}}};
}
static Frame MakeFrame(const std::vector<Command>& commands, TextureDesc present) {
    Frame frame{present, {}};
    for (const auto& c : commands) frame.commands.push_back({&c});
    return frame;
}
static void CheckScratch(const Scanner& s, bool released = false) {
#ifndef REFERENCE
    assert(s.upscale_pass_scratch.empty());
    assert(s.upscale_pass_scratch.capacity() <= 128);
    if (released) assert(s.upscale_pass_scratch.capacity() == 0);
#else
    (void)s;
    (void)released;
#endif
}
int main() {
    const auto scene = Tex(1280, 1, 100);
    const auto tm = Tex(1920, 61, 200);
    const auto screen = Tex(1920, 1, 300);
    const auto ui = Tex(1920, 61, 400);
    const Command draw{Op::Draw, {}};
    Scanner s;
    {
        const std::vector<Command> commands{Pass(scene, true), draw, Pass(tm), draw, Pass(tm), draw, Pass(screen)};
        const auto frame = MakeFrame(commands, screen);
        s.scene_ratio = 1.5f;
        const size_t before = format_lookups;
        s.FindUpscalePoint(frame);
#ifdef REFERENCE
        assert(format_lookups - before == 8);
#else
        assert(format_lookups - before == 4);
#endif
        assert(s.frame_has_scene && s.hud_cmd == &commands[4] && s.tm_cmd == &commands[2] && s.ss_cmd == &commands[2]);
        const std::string debug = debug_row;
#ifndef REFERENCE
        const auto capacity = s.upscale_pass_scratch.capacity();
        assert(capacity >= 4);
#endif
        if (std::getenv("KARTRECOMP_PASS_LOG")) assert(!debug.empty());
        CheckScratch(s);
        s.FindUpscalePoint(frame);
        assert(debug_row == debug);
#ifndef REFERENCE
        assert(s.upscale_pass_scratch.capacity() == capacity);
#endif
        CheckScratch(s);
    }
    {
        const std::vector<Command> commands{Pass(ui), draw, Pass(scene, true), Pass(tm), Pass(ui)};
        s.ResetCommands();
        s.FindUpscalePoint(MakeFrame(commands, screen));
        assert(s.frame_has_scene && s.hud_cmd == &commands[4] && s.tm_cmd == &commands[3]);
        assert(s.ui_key && std::get<1>(*s.ui_key) == ui.offset);
        CheckScratch(s);
    }
    {
        const std::vector<Command> commands{Pass(scene, true), Pass(tm), Pass(scene, true), Pass(tm)};
        s.ResetCommands();
        s.FindUpscalePoint(MakeFrame(commands, screen));
        assert(!s.frame_has_scene && s.multi_view && s.ui_key && std::get<1>(*s.ui_key) == tm.offset);
        CheckScratch(s);
    }
    for (const unsigned n : {1u, 8u, 9u, 16u, 17u, 33u}) {
        std::vector<Command> commands;
        const TextureDesc target = Tex(1920, 61, 1000 + n - 1);
        for (unsigned i = 0; i < n; ++i) {
            commands.push_back(Pass(Tex(1920, 61, 1000 + i)));
            commands.push_back(draw);
        }
        commands.push_back(Pass(target));  // duplicate after any spill
        commands.push_back(draw);
        commands.push_back(Pass(scene, true));
        const size_t tonemap_index = commands.size();
        commands.push_back(Pass(tm));
        commands.push_back(Pass(target));
        Scanner many;
        many.FindUpscalePoint(MakeFrame(commands, screen));
        assert(many.frame_has_scene && many.ui_key && std::get<1>(*many.ui_key) == target.offset);
        assert(many.hud_cmd == &commands.back() && many.tm_cmd == &commands[tonemap_index]);
        CheckScratch(many);
    }
    {
        const auto zero_width = Tex(0, 61, 501);
        const auto unknown_format = Tex(1920, 0, 502);
        const std::vector<Command> commands{
            Pass(zero_width), draw, Pass(unknown_format), draw,
            Pass(scene, true), Pass(tm), draw, Pass(screen)};
        Scanner special;
        special.FindUpscalePoint(MakeFrame(commands, screen));
        assert(special.frame_has_scene && !special.ui_key
            && special.hud_cmd == &commands[7] && special.tm_cmd == &commands[5]);
        CheckScratch(special);
    }
    {
        const std::vector<Command> commands(257, Pass(tm));
        s.ResetCommands();
        s.FindUpscalePoint(MakeFrame(commands, screen));
        assert(!s.frame_has_scene);
        CheckScratch(s, true);
    }
    {
        s.ResetCommands();
        s.FindUpscalePoint(MakeFrame({}, screen));
        assert(!s.frame_has_scene);
        CheckScratch(s, true);
    }
    std::puts("Upscale pass scratch, HUD, early UI, split-screen and overflow PASS");
}
