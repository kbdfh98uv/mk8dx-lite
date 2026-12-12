// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <bit>
#include <bitset>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>

using u32 = std::uint32_t;
using s32 = std::int32_t;
using VkFormat = int;
constexpr int VK_FORMAT_UNDEFINED = 0;
constexpr int VK_FORMAT_R32G32B32A32_SFLOAT = 1;
constexpr int VK_VERTEX_INPUT_RATE_VERTEX = 0;
constexpr int VK_VERTEX_INPUT_RATE_INSTANCE = 1;
struct VkVertexInputAttributeDescription {
    u32 location, binding;
    int format;
    u32 offset;
    bool operator==(const VkVertexInputAttributeDescription&) const = default;
};
struct VkVertexInputBindingDescription {
    u32 binding, stride;
    int input_rate;
    bool operator==(const VkVertexInputBindingDescription&) const = default;
};
namespace Shader {
enum class Stage { VertexB, Fragment };
struct VaryingState {
    std::bitset<512> mask;
    bool Generic(std::size_t i) const {
        for (std::size_t c = 0; c < 4; ++c)
            if (mask[32 + i * 4 + c]) return true;
        return false;
    }
};
}

struct DrawState {
    std::vector<u32> attribs, streams;
};
struct ProgramEntry {
    struct Stage {
        Shader::Stage stage = Shader::Stage::VertexB;
        struct { Shader::VaryingState loads; } info;
        u32 vertex_inputs = 0;
    };
};

static VkFormat MapVertexFormat(u32 word) {
    return word % 7 == 0 ? VK_FORMAT_UNDEFINED : static_cast<int>(word + 1);
}

#include "native_vertex_input_mask.inc"
#include "native_vertex_input_reference.inc"

int main() {
    u32 seed = 0xf081a53d;
    const auto next = [&] {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        return seed;
    };
    VertexLayout old, now;
    for (u32 i = 0; i < 16384; ++i) {
        ProgramEntry::Stage vs;
        if (i % 17 == 0) vs.stage = Shader::Stage::Fragment;
        for (u32 input = 0; input < 32; ++input) {
            for (u32 c = 0; c < 4; ++c) {
                const bool read = i % 19 == 0 || (i % 13 != 0 && next() % (1 + i % 17) == 0);
                vs.info.loads.mask[32 + input * 4 + c] = read;
            }
        }
        vs.info.loads.mask[481] = true; // non-generic reads do not affect layouts
        vs.vertex_inputs = vs.stage == Shader::Stage::VertexB ? VertexInputMask(vs.info.loads) : 0;
        DrawState st;
        st.attribs.resize(next() % 34);
        st.streams.resize(next() % 34);
        for (auto& a : st.attribs) a = next();
        for (auto& s : st.streams) s = next() & 255;
        ReferenceLayout(vs, st, old);
        ComputeVertexLayoutInto(vs, st, now);
        assert(old.attrs == now.attrs && old.binds == now.binds && old.streams == now.streams);
    }
    std::puts("16384 vertex layout equivalence cases PASS");
}
