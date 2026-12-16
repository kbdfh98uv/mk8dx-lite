"""Verify draw constants against the original per-draw construction."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

SOURCE = r"""
#include <array>
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <limits>
#include <random>
using u8 = std::uint8_t;
using u32 = std::uint32_t;
using f32 = float;
namespace Shader::Backend::SPIRV {
SHADER_LAYOUT
}
RENDERER_CODE

static std::array<u8, kPushSize> Reference(float scale, u32 width, u32 height,
                                          const DrawPassPush::TextureBits& bits) {
    std::array<u8, kPushSize> push{};
    std::memcpy(push.data() + Shader::Backend::SPIRV::RESCALING_LAYOUT_WORDS_OFFSET,
                bits.data(), sizeof(bits));
    const float factor = 1.0f / scale;
    std::memcpy(push.data() + Shader::Backend::SPIRV::RESCALING_LAYOUT_DOWN_FACTOR_OFFSET,
                &factor, sizeof(factor));
    const float area[4] = {static_cast<float>(width), static_cast<float>(height), 0.0f, 0.0f};
    std::memcpy(push.data() + sizeof(Shader::Backend::SPIRV::RescalingLayout), area, sizeof(area));
    return push;
}

int main() {
    std::mt19937 rng(159);
    DrawPassPush pass;
    std::size_t cases = 0, prepares = 0;
    for (unsigned i = 0; i < 12; ++i) {
        for (float scale : {1.0f, 0.5f, 0.75f, 0.91f, 1.5f, 2.0f}) {
            for (u32 width : {1u, 1280u, 3840u, 8192u}) {
                for (u32 height : {1u, 720u, 2160u, 5453u}) {
                    pass.Prepare(scale, width, height);
                    ++prepares;
                    // Keep a value copy as object-motion replay does.
                    const DrawPassPush::TextureBits zero{};
                    const auto replay = pass.ForDraw(zero);
                    for (unsigned n = 0; n < 32; ++n) {
                        DrawPassPush::TextureBits bits{};
                        if (n % 3) for (auto& word : bits) word = n % 3 == 1 ? rng() : ~u32{0};
                        assert(pass.ForDraw(bits) == Reference(scale, width, height, bits));
                        assert(replay == Reference(scale, width, height, zero));
                        ++cases;
                    }
                }
            }
        }
    }
    std::cout << cases << " byte-identical draw payloads across "
              << prepares << " passes; replay copies unchanged\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("shader_header", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    renderer = args.renderer.read_text()
    header = args.shader_header.read_text()
    render = re.search(r"^constexpr u32 kPushSize =.*?^struct DrawPassPush \{.*?^\};", renderer, re.M | re.S)
    layout = re.search(r"^constexpr u32 NUM_TEXTURE_SCALING_WORDS =.*?^constexpr u32 RENDERAREA_LAYOUT_OFFSET =[^\n]*", header, re.M | re.S)
    assert render is not None and layout is not None
    assert renderer.count("draw_pass_push.Prepare(pass_scale, width, height);") == 1
    assert renderer.count("draw_pass_push.ForDraw(texture_scaled_bits);") == 1
    with tempfile.TemporaryDirectory() as tmp:
        cpp = Path(tmp) / "push.cpp"
        exe = Path(tmp) / "push"
        cpp.write_text(SOURCE.replace("SHADER_LAYOUT", layout[0]).replace("RENDERER_CODE", render[0]))
        cxx = [os.environ.get("CXX", "c++"), "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror"]
        if args.sanitize:
            cxx += ["-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run([*cxx, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
