#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare real pass collection loops. Usage: python3 check_upscale_draw_counts.py BEFORE AFTER."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def collect(path, name):
    s = Path(path).read_text()
    struct = s[s.index("    struct UpscalePass {"):s.index("    std::vector<UpscalePass> upscale_pass_scratch;")]
    s = s[s.index("    void FindUpscalePoint("):]
    key = s[s.index("        const auto key_of"):s.index("        auto& passes")]
    loop = s[s.index("        size_t first_depth ="):s.index("        frame_has_scene = last_depth != SIZE_MAX;")]
    return f"namespace {name} {{\n" + struct + """
    auto collect(const Frame& frame, [[maybe_unused]] bool log_passes) {
        using Pass = UpscalePass;
        std::vector<Pass> passes;
    """ + key + loop + """
        return std::tuple{passes, first_depth, last_depth, last_any_depth};
    }}
    """


HEADER = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstddef>
#include <vector>
#include <optional>
#include <tuple>
#include <random>
using u32 = uint32_t;
using ImageKey = std::tuple<int, int, int, u32, u32>;
constexpr int VK_FORMAT_A2B10G10R10_UNORM_PACK32 = 2;
struct FormatInfo {int format;};
struct TextureDesc {bool valid{}; int pool{}, offset{}, format{}; u32 width{}, height{};};
enum class Op {Draw, SetRenderTargets, Other};
struct Extra {TextureDesc depth; std::vector<TextureDesc> colors;};
struct Command {Op op; Extra e; const Extra& Ex() const {return e;}};
struct FrameCommand {const Command* cmd;};
struct Frame {TextureDesc present; std::vector<FrameCommand> commands;};
u32 PictureWidth(const Frame&) {return 1280;}
int TexelClass(int format) {return format;}
std::optional<FormatInfo> MapFormat(int format) {
    if (format == 0) return std::nullopt;
    return FormatInfo{format};
}
"""

TEST = r"""
std::pair<int,int> check(const std::vector<Command>& commands) {
    Frame frame{.present = {.width=1920}, .commands = {}};
    for (const auto& c : commands) frame.commands.push_back({&c});
    auto [ref, first, last, any] = base::collect(frame, false);
    int old_writes=0, new_writes=0;
    for (const bool log : {false,true}) {
        auto [got, f, l, a] = opt::collect(frame, log);
        assert(f==first && l==last && a==any && got.size()==ref.size());
        for (size_t i=0; i<ref.size(); ++i) {
            const auto& x=ref[i]; const auto& y=got[i];
            assert(x.cmd==y.cmd && x.key==y.key && x.depth==y.depth &&
                   x.tonemap_format==y.tonemap_format);
            if (log) assert(x.draws == y.draws);
            else {
                bool presence = i<first && x.key && x.tonemap_format && x.draws>0;
                assert(y.draws==static_cast<u32>(presence));
                old_writes+=x.draws; new_writes+=y.draws;
            }
        }
    }
    return {old_writes,new_writes};
}

int main() {
    std::mt19937 gen(68127);
    constexpr u32 widths[]{0,320,1280,1920,2000};
    for (int i=0;i<3072;++i) {
        std::vector<Command> cs;
        const unsigned size=gen()%700;
        for (unsigned j=0;j<size;++j) {
            const auto op=static_cast<Op>(gen()%3);
            Command command{op, {}};
            if (op==Op::SetRenderTargets) {
                command.e.depth.valid=(gen()%(i%2 ? 8 : 300))==0;
                if (gen()%12)
                    command.e.colors.push_back(TextureDesc{.valid=(gen()%8)!=0, .pool=1,
                        .offset=int(gen()%19), .format=int(gen()%3),
                        .width=widths[gen()%5], .height=720});
            }
            cs.push_back(std::move(command));
        }
        check(cs);
    }
    std::vector<Command> track{{Op::SetRenderTargets, {{},{{.valid=true,.format=2,.width=1920}}}}};
    for (int j=0;j<32;++j) track.push_back({Op::Draw, {}});
    track.push_back({Op::SetRenderTargets, {{.valid=true},{{.valid=true,.format=1,.width=1280}}}});
    for (int j=0;j<2048;++j) track.push_back({Op::Draw, {}});
    auto [old_writes,new_writes] = check(track);
    assert(old_writes==2080 && new_writes==1);
    std::printf("3073 sequences (logging on/off); ordinary draw counter writes: %d -> %d\n",
                old_writes,new_writes);
}
"""

with TemporaryDirectory() as d:
    src, binary = Path(d) / "test.cpp", Path(d) / "test"
    src.write_text(HEADER + collect(sys.argv[1], "base") + collect(sys.argv[2], "opt") + TEST)
    subprocess.run([os.environ.get("CXX", "g++"), "-O2", "-g", "-std=c++20", "-Werror", "-Wall",
                    "-Wextra", "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                    str(src), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
