// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <tuple>
#include <utility>
#include <variant>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkImage = u64;
using VkDeviceMemory = u64;
using VkImageView = u64;
using VkFormat = u32;
using VkImageViewType = u32;
constexpr VkImageViewType VK_IMAGE_VIEW_TYPE_2D = 1, VK_IMAGE_VIEW_TYPE_3D = 2,
    VK_IMAGE_VIEW_TYPE_CUBE = 3, VK_IMAGE_VIEW_TYPE_2D_ARRAY = 5, VK_IMAGE_VIEW_TYPE_CUBE_ARRAY = 6;
using VkImageAspectFlags = u32;
constexpr u64 VK_NULL_HANDLE = 0;
constexpr int VK_IMAGE_LAYOUT_UNDEFINED = 0, VK_IMAGE_LAYOUT_GENERAL = 1;
constexpr u32 VK_IMAGE_ASPECT_COLOR_BIT = 1, VK_IMAGE_ASPECT_DEPTH_BIT = 2;
#define LOG_ERROR(...) ((void)0)
#define LOG_INFO(...) ((void)0)
struct VkImageSubresourceRange { u32 aspectMask, mip, levels, layer, layers; };
struct VkImageSubresourceLayers { u32 aspect, mip, layer, layers; };
struct Extent { u32 w, h, d; };
struct Offset { std::int32_t x, y, z; };
struct VkImageCopy {
    VkImageSubresourceLayers srcSubresource;
    Offset srcOffset;
    VkImageSubresourceLayers dstSubresource;
    Offset dstOffset;
    Extent extent;
};
/* EXACT_RECREATION_TYPES */
struct Driver {
    u64 source = 0, destination = 0;
    unsigned finished = 0;
    std::vector<VkImageCopy> copies;
    void vkCmdEndRendering(int) { ++finished; }
    void vkCmdCopyImage(int, u64 src, int src_layout, u64 dst, int dst_layout,
                        u32 count, const VkImageCopy* regs) {
        assert(src_layout == VK_IMAGE_LAYOUT_GENERAL && dst_layout == VK_IMAGE_LAYOUT_GENERAL);
        source = src;
        destination = dst;
        copies.assign(regs, regs + count);
    }
};
struct Backend {
    Driver vk;
    int cmd = 0;
    u64 last_draw_pipeline = 77;
    bool rendering = false, fail = false;
    float cur_scale = 0.5f, cur_wide = 1.0f;
    u32 scale_resizes = 0, transitions = 0, barriers = 0;
    std::vector<Image*> pending_init;
    std::vector<RetiredTexture> retired;
    static float ShadowBoost(const Image&, float) { return 1.0f; }
    static bool ScaleActive(float f) { return f != 1.0f; }
    static u32 ScaleDim(u32 n, float f) { return static_cast<u32>(n * f); }
    static VkImageSubresourceRange Range(const Image& i) {
        return {i.info.depth ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT, 0, i.levels, 0, i.layers};
    }
    bool AllocImageStorage(Image& image, const FormatInfo* info, bool is_3d) {
        assert(info == &image.info && is_3d == (image.depth > 1));
        assert(!image.image && !image.memory && !image.attach_view && !image.sample_view);
        assert(image.views.empty() && image.sample_views.empty());
        image.image = 100;
        if (fail) return false; // The real allocator may already have destroyed this handle.
        image.memory = 200;
        image.attach_view = 300;
        image.sample_view = 301;
        return true;
    }
    void Barrier(u64 dst, VkImageSubresourceRange, int src, int end) {
        assert(dst == 100 && src == VK_IMAGE_LAYOUT_UNDEFINED && end == VK_IMAGE_LAYOUT_GENERAL);
        ++transitions;
    }
    void MemoryBarrier() { ++barriers; }
    /* EXACT_PENDING_INIT */
    /* EXACT_RECREATION_FUNCTIONS */
};

int main() {
    u32 cases = 0;
    for (u32 op = 0; op < 3; ++op)
        for (bool fail : {false, true})
            for (bool alias : {false, true})
                for (const auto& [levels, views] : {std::pair{1u, 0u}, {3u, 1u}, {3u, 4u}, {3u, 16u},
                                                  {16u, 4u}, {17u, 4u}, {32u, 4u}}) {
                    Backend b;
                    b.fail = fail;
                    b.rendering = op == 2;
                    b.retired.emplace_back(55, 56, RetiredTexture::TargetViewList{});
                    Image i;
                    i.image = 10;
                    i.memory = 20;
                    i.attach_view = 30;
                    i.sample_view = alias ? 30 : 31;
                    i.width = i.height = i.guest_width = i.guest_height = 64;
                    i.layers = 2;
                    i.levels = levels;
                    i.scalable = true;
                    i.info = {9, alias};
                    for (u32 n = 0; n < views; ++n) {
                        i.views.emplace(std::tuple{n, 0u, 0u}, 1000 + n);
                        i.sample_views.emplace(std::tuple{n, 0u, 0u}, 2000 + n);
                    }
                    const auto* attach_node = views ? &*i.views.begin() : nullptr;
                    const auto* sample_node = views ? &*i.sample_views.begin() : nullptr;
                    b.QueueImageInit(i);
                    if (op == 0) b.ResizeImageScale(i);
                    if (op == 1) b.GrowImageLevels(&i, levels + 1);
                    if (op == 2) b.GrowImageLayers(&i, 6, 8);
                    assert(i.info.format == 9 && i.info.depth == alias && i.scalable);
                    assert(i.guest_width == 64 && i.guest_height == 64 && i.depth == 1);
                    assert(b.retired.front().image == 55);
                    assert(b.vk.finished == (op == 2 ? 1u : 0u) && !b.rendering);
                    if (fail) {
                        assert(i.image == 10 && i.memory == 20 && i.attach_view == 30);
                        assert(i.sample_view == (alias ? 30u : 31u));
                        assert(i.layers == 2 && i.levels == levels && !i.cube && i.width == 64 && !i.scaled);
                        assert(i.views.size() == views && i.sample_views.size() == views);
                        if (views) assert(&*i.views.begin() == attach_node && &*i.sample_views.begin() == sample_node);
                        assert(b.retired.size() == 1 && !b.transitions && !b.barriers && b.pending_init.size() == 1 && i.pending_init_slot == 1);
                        assert(b.vk.copies.empty());
                    } else {
                        assert(i.image == 100 && i.memory == 200 && i.attach_view == 300 && i.sample_view == 301);
                        assert(i.layers == (op == 2 ? 6u : 2u) && i.levels == (op == 1 ? levels + 1 : levels));
                        assert(i.cube == (op == 2) && i.width == (op == 0 ? 32u : 64u) && i.scaled == (op == 0));
                        assert(i.views.empty() && i.sample_views.empty() && b.retired.size() == 2 && b.transitions == 1);
                        const auto& r = b.retired.back();
                        assert(r.image == 10 && r.memory == 20);
                        assert(r.TargetViews().size() == 2 * views + (alias ? 1u : 2u));
                        size_t slot = 0;
                        assert(r.TargetViews().at(slot++) == 30);
                        if (!alias) assert(r.TargetViews().at(slot++) == 31);
                        for (u32 n = 0; n < views; ++n) assert(r.TargetViews().at(slot++) == 1000 + n);
                        for (u32 n = 0; n < views; ++n) assert(r.TargetViews().at(slot++) == 2000 + n);
                        assert(b.pending_init.size() == (op == 0 ? 0u : 1u) && i.pending_init_slot == b.pending_init.size());
                        assert(b.barriers == (op == 0 ? 0u : 2u) && b.vk.copies.size() == (op == 0 ? 0u : op == 1 ? 1u : levels));
                        if (op != 0) assert(b.vk.source == 10 && b.vk.destination == 100);
                        for (u32 n = 0; n < b.vk.copies.size(); ++n) {
                            const auto& c = b.vk.copies[n];
                            assert(c.srcSubresource.mip == n && c.dstSubresource.mip == n);
                            assert(c.srcSubresource.layers == 2 && c.dstSubresource.layers == 2);
                            assert(c.srcOffset.x == 0 && c.srcOffset.y == 0 && c.srcOffset.z == 0);
                            assert(c.dstOffset.x == 0 && c.dstOffset.y == 0 && c.dstOffset.z == 0);
                            assert(c.srcSubresource.aspect == (alias ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT));
                            assert(c.extent.w == std::max(1u, 64u >> n) && c.extent.h == std::max(1u, 64u >> n) && c.extent.d == 1);
                        }
                    }
                    ++cases;
                }
    std::printf("%u image recreation and recovery cases PASS\n", cases);
}
