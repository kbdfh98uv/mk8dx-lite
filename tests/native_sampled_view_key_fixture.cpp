// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <tuple>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkImageView = u64;
using VkFormat = u32;
using VkImageViewType = u32;
enum VkComponentSwizzle : u32 { VK_COMPONENT_SWIZZLE_IDENTITY, Zero, One, Red, Green, Blue, Alpha };
struct VkComponentMapping { VkComponentSwizzle r{}, g{}, b{}, a{}; bool operator==(const VkComponentMapping&) const = default; };
constexpr u32 VK_FORMAT_UNDEFINED = 0, VK_IMAGE_VIEW_TYPE_2D = 1, VK_IMAGE_VIEW_TYPE_3D = 2,
              VK_IMAGE_VIEW_TYPE_CUBE = 3, VK_IMAGE_VIEW_TYPE_2D_ARRAY = 5, VK_IMAGE_VIEW_TYPE_CUBE_ARRAY = 6,
              VK_IMAGE_ASPECT_COLOR_BIT = 1, VK_IMAGE_ASPECT_DEPTH_BIT = 2, VK_IMAGE_ASPECT_STENCIL_BIT = 4,
              VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO = 15;
constexpr u64 VK_NULL_HANDLE = 0;
struct VkImageSubresourceRange { u32 aspectMask{}, baseMipLevel{}, levelCount{}, baseArrayLayer{}, layerCount{}; };
struct VkImageViewCreateInfo {
    u32 sType;
    u64 image{};
    u32 viewType{}, format{};
    VkComponentMapping components{};
    VkImageSubresourceRange subresourceRange{};
};
struct FormatInfo { VkFormat format = 7; bool depth = false; };
struct Image {
    FormatInfo info;
    u64 image = 42;
    u32 levels = 1, depth = 1, layers = 1;
    bool cube = false;
    VkImageView sample_view = 900, attach_view = 901;
    /* EXACT_SAMPLED_VIEW_MAP */
};
struct Driver {
    bool fail = false;
    std::vector<VkImageViewCreateInfo> calls;
    void vkCreateImageView(int, const VkImageViewCreateInfo* vci, const void*, VkImageView* view) {
        calls.push_back(*vci);
        if (!fail) *view = calls.size();
    }
};
struct Backend {
    Driver vk;
    int device = 0;
    static bool ViewFormatOk(const Image* img, VkFormat format, const char*) {
        return format == img->info.format || (!img->info.depth && format == 8);
    }
    static VkImageSubresourceRange Range(const Image& img) {
        return {img.info.depth ? (VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT) : VK_IMAGE_ASPECT_COLOR_BIT,
                0, img.levels, 0, img.layers};
    }
    bool AllocateViews(Image& img, const FormatInfo* info, bool is_3d) {
        /* EXACT_ALLOCATION_TAIL */
    }
    /* EXACT_SAMPLE_FUNCTIONS */
};

int main() {
    static_assert(sizeof(decltype(Image::sample_views)::value_type) ==
                  sizeof(std::map<std::tuple<VkFormat, VkImageViewType, u32>, VkImageView>::value_type));
    // Exhaust every legal selector and every distinct range of a u32-sized
    // image, including ranges larger than today's test GPUs support.
    for (u32 mask = 0; mask < 4096; ++mask) {
        if ((mask & 7) == 7 || ((mask >> 3) & 7) == 7 ||
            ((mask >> 6) & 7) == 7 || ((mask >> 9) & 7) == 7) continue;
        VkComponentMapping m{VkComponentSwizzle(mask & 7), VkComponentSwizzle(mask >> 3 & 7),
                             VkComponentSwizzle(mask >> 6 & 7), VkComponentSwizzle(mask >> 9 & 7)};
        for (u32 type = 0; type <= 6; ++type)
            for (u32 base = 0; base < 32; ++base)
                for (u32 count = 1; count <= 32 - base; ++count) {
                    const auto [f, settings, range] = Backend::SampleViewKey(7, type, m, base, count);
                    assert(f == 7 && (settings >> 12) == type && (settings & 4095) == mask);
                    assert((range >> 32) == base && static_cast<u32>(range) == count);
                }
    }
    Backend render;
    Image large;
    large.levels = 18;
    // These keys coincided in the former fold (0x1000 for each).
    const auto single = render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_2D, {}, 0, 1);
    const VkComponentMapping blue_zero{VK_COMPONENT_SWIZZLE_IDENTITY, VK_COMPONENT_SWIZZLE_IDENTITY, Zero};
    const auto mip_chain = render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_2D, blue_zero, 0, 17);
    assert(single != mip_chain && render.vk.calls.size() == 2);
    assert(render.vk.calls[0].subresourceRange.levelCount == 1);
    assert(render.vk.calls[1].subresourceRange.levelCount == 17 && render.vk.calls[1].components == blue_zero);
    assert(render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_2D, blue_zero, 0, 17) == mip_chain);
    // Canonical ranges retain exact format/type distinctions and cached null results.
    const auto clamped = render.SampleViewFor(&large, 8, VK_IMAGE_VIEW_TYPE_2D, {}, 99, 100);
    assert(clamped == render.SampleViewFor(&large, 8, VK_IMAGE_VIEW_TYPE_2D, {}, 17, 1));
    assert(clamped != render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_2D, {}, 17, 1));
    render.vk.fail = true;
    assert(!render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_2D_ARRAY, {}, 0, 1));
    render.vk.fail = false;
    const auto calls = render.vk.calls.size();
    assert(!render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_2D_ARRAY, {}, 0, 1));
    assert(!render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_CUBE));
    assert(!render.SampleViewFor(&large, 7, VK_IMAGE_VIEW_TYPE_3D));
    assert(render.vk.calls.size() == calls);
    Image depth;
    depth.info.depth = true;
    depth.levels = 5;
    assert(render.AllocateViews(depth, &depth.info, false));
    assert(render.vk.calls.size() == calls + 2);
    const auto& sample = render.vk.calls[calls].subresourceRange;
    const auto& attachment = render.vk.calls[calls + 1].subresourceRange;
    assert(sample.aspectMask == VK_IMAGE_ASPECT_DEPTH_BIT && sample.levelCount == 5);
    assert(attachment.aspectMask == (VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT) && attachment.levelCount == 1);
    assert(render.SampleViewFor(&depth, 8, VK_IMAGE_VIEW_TYPE_2D, blue_zero) == depth.sample_view);
    assert(render.vk.calls.size() == calls + 2);
    const auto depth_mip = render.SampleViewFor(&depth, 7, VK_IMAGE_VIEW_TYPE_2D, blue_zero, 2, 1);
    assert(depth_mip == render.SampleViewFor(&depth, 7, VK_IMAGE_VIEW_TYPE_2D, {Alpha}, 2, 1));
    assert(render.vk.calls.size() == calls + 3);
    assert(render.vk.calls.back().components == VkComponentMapping{});
    std::puts("PASS 8,874,096 sampled-view keys, depth aspect/mip reuse and cached failures");
}
