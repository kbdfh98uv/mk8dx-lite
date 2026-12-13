// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>

using u32 = std::uint32_t;
enum VkFormat : u32 {
    VK_FORMAT_UNDEFINED,
    VK_FORMAT_R8G8B8A8_UNORM,
    VK_FORMAT_R32_SFLOAT,
    VK_FORMAT_R32G32B32A32_UINT,
    VK_FORMAT_R32G32B32A32_SINT,
    VK_FORMAT_R32G32_UINT,
    VK_FORMAT_R32_UINT,
    VK_FORMAT_R16G16B16A16_UINT,
    VK_FORMAT_R8G8B8A8_UINT
};

struct DrawState {
    std::vector<VkFormat> color_formats;
    u32 uint_output_mask = 0;
};
/* EXACT_MASK */
void Bind(DrawState& st, const std::vector<VkFormat>& formats) {
    st.color_formats = formats;
    /* EXACT_BIND */
}

int main() {
    constexpr std::array formats{VK_FORMAT_R32G32B32A32_UINT, VK_FORMAT_R32G32_UINT,
        VK_FORMAT_R32_UINT, VK_FORMAT_R16G16B16A16_UINT, VK_FORMAT_R8G8B8A8_UINT,
        VK_FORMAT_UNDEFINED, VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_R32G32B32A32_SINT,
        VK_FORMAT_R32_SFLOAT};
    DrawState persistent;
    assert(persistent.uint_output_mask == 0);
    size_t cases = 0;
    for (u32 n = 0; n <= 10; ++n)
        for (u32 mask = 0; mask < (1u << n); ++mask)
            for (u32 variant = 0; variant < formats.size(); ++variant) {
                std::vector<VkFormat> list;
                for (u32 i = 0; i < n; ++i) {
                    const auto index = (mask & (1u << i)) ? (i + variant) % 5 : 5 + ((i + variant) % 4);
                    list.push_back(formats[index]);
                }
                Bind(persistent, list);
                DrawState prebuild = persistent;
                assert(persistent.uint_output_mask == (mask & 0xff));
                assert(prebuild.uint_output_mask == persistent.uint_output_mask);
                Bind(prebuild, {});
                assert(prebuild.uint_output_mask == 0);
                assert(persistent.uint_output_mask == (mask & 0xff));
                ++cases;
            }
    std::printf("%zu exact render-target mask transitions\n", cases);
}
