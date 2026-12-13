// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkFormat = u32;
constexpr u64 VK_NULL_HANDLE = 0;
constexpr u32 VK_FORMAT_UNDEFINED = 0, VK_FORMAT_D32_SFLOAT_S8_UINT = 77;
constexpr u32 VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO = 100, VK_STRUCTURE_TYPE_RENDERING_INFO = 101;
constexpr u32 VK_IMAGE_LAYOUT_GENERAL = 150, VK_ATTACHMENT_LOAD_OP_LOAD = 160, VK_ATTACHMENT_STORE_OP_STORE = 170;

struct VkRenderingAttachmentInfo {
    u32 sType;
    const void* pNext;
    u64 imageView;
    u32 imageLayout, resolveMode;
    u64 resolveImageView;
    u32 resolveImageLayout, loadOp, storeOp;
    std::array<u32, 4> clearValue;
};
struct VkRenderingInfo {
    u32 sType = 0;
    struct { struct { int x, y; } origin; struct { u32 w, h; } extent; } renderArea{};
    u32 layerCount = 0, colorAttachmentCount = 0;
    const VkRenderingAttachmentInfo *pColorAttachments = nullptr, *pDepthAttachment = nullptr, *pStencilAttachment = nullptr;
};
struct Image {
    u32 id, width, height, levels, guest_width;
    bool scaled;
    float scale, wide;
    struct { VkFormat format; } info;
};
struct DrawState {
    std::vector<Image*> colors;
    std::vector<u32> color_formats, color_levels, color_layers, bc_copies;
    Image* depth = nullptr;
    u32 depth_layer = 0;
};
struct Driver {
    u32 calls = 0, w = 0, h = 0, count = 0;
    std::array<VkRenderingAttachmentInfo, 8> colors{};
    VkRenderingAttachmentInfo depth{};
    bool has_depth = false, has_stencil = false;
    void vkCmdBeginRendering(int, const VkRenderingInfo* ri) {
        ++calls;
        assert(ri->sType == VK_STRUCTURE_TYPE_RENDERING_INFO && ri->layerCount == 1);
        assert(ri->renderArea.origin.x == 0 && ri->renderArea.origin.y == 0);
        w = ri->renderArea.extent.w; h = ri->renderArea.extent.h; count = ri->colorAttachmentCount;
        assert(count <= colors.size());
        std::copy_n(ri->pColorAttachments, count, colors.begin());
        has_depth = ri->pDepthAttachment;
        has_stencil = ri->pStencilAttachment;
        if (has_depth) depth = *ri->pDepthAttachment;
        if (has_stencil) assert(ri->pStencilAttachment == ri->pDepthAttachment);
    }
};
struct Backend {
    Driver vk;
    int cmd = 0;
    bool rendering = false, flush = false, draw_check = false;
    u64 last_draw_pipeline = 42;
    u32 preparations = 0, flushes = 0;
    std::vector<Image*> pass_colors;
    std::vector<u32> pass_bc_copies, pass_view_formats;
    Image* pass_depth = nullptr;
    float pass_scale = 0, pass_wide = 0;
    u32 pass_depth_layer = 0, pass_guest_width = 0, pass_color_format = 0,
        pass_color_layer = 0, pass_color_level = 0, pass_draws = 0, render_width = 0, render_height = 0;
    bool BatchImageInitEnabled() const { return flush; }
    bool DrawCheckEnabled() const { return draw_check; }
    void FlushPendingImages() { ++flushes; }
    void Prepare(Image*) { ++preparations; }
    static u64 ViewFor(Image* img, u32 format, u32 level, u32 layer) {
        return img->id + 100 * format + 10000 * level + 1000000 * layer;
    }
    /* EXACT_BEGIN_RENDERING */
};
int main() {
    unsigned cases = 0;
    for (u32 count : {0u, 1u, 2u, 4u, 8u, 9u}) for (u32 mask : {0u, 1u, 0x54u, 0xffu})
    for (u32 depth_kind : {0u, 1u, 2u}) for (bool flush : {false, true})
    for (bool draw_check : {false, true}) for (bool short_formats : {false, true}) {
        Backend b;
        DrawState st;
        Image color{5, 256, 128, 4, 256, true, 0.5f, 1, {12}};
        Image depth{8, 64, 64, 1, 64, false, 1, 1, {depth_kind == 2 ? VK_FORMAT_D32_SFLOAT_S8_UINT : 13u}};
        b.flush = flush;
        b.draw_check = draw_check;
        st.depth = depth_kind ? &depth : nullptr;
        st.depth_layer = depth_kind;
        u32 want_w = st.depth ? 64u : UINT32_MAX, want_h = want_w;
        u32 preparations = st.depth ? 1 : 0;
        for (u32 i = 0; i < count; ++i) {
            st.colors.push_back(mask & (1u << i) ? &color : nullptr);
            st.color_levels.push_back(i);
            st.color_layers.push_back(i % 2);
            st.color_formats.push_back(color.info.format + i);
            if (i < 8 && st.colors.back()) {
                ++preparations;
                want_w = std::min(want_w, 256u >> std::min(i, 3u));
                want_h = std::min(want_h, 128u >> std::min(i, 3u));
            }
        }
        if (short_formats) st.color_formats.resize(count / 2);
        const bool drew = b.BeginRendering(st);
        assert(drew == (preparations > 0) && b.vk.calls == static_cast<u32>(drew));
        assert(b.preparations == preparations && b.flushes == static_cast<u32>(flush));
        if (!draw_check || !drew) {
            assert(b.pass_view_formats.empty() && b.pass_view_formats.capacity() == 0);
        }
        if (drew) {
            if (draw_check) assert(b.pass_view_formats.size() == b.vk.count);
            assert(b.vk.w == want_w && b.vk.h == want_h && b.vk.count == std::min(8u, count));
            assert(b.vk.has_depth == (depth_kind != 0) && b.vk.has_stencil == (depth_kind == 2));
            for (u32 i = 0; i < b.vk.count; ++i) {
                const auto& a = b.vk.colors[i];
                const bool bound = st.colors[i];
                assert(a.sType == VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO && a.pNext == nullptr);
                assert(a.resolveMode == 0 && a.resolveImageView == 0 && a.resolveImageLayout == 0);
                assert((a.clearValue == std::array<u32, 4>{}));
                const u32 fmt = bound && i < st.color_formats.size() ? 12 + i : VK_FORMAT_UNDEFINED;
                if (draw_check) assert(b.pass_view_formats[i] == fmt);
                assert(a.imageView == (bound ? b.ViewFor(&color, fmt, std::min(i, 3u), i % 2) : 0));
                assert(a.imageLayout == (bound ? VK_IMAGE_LAYOUT_GENERAL : 0));
                assert(a.loadOp == (bound ? VK_ATTACHMENT_LOAD_OP_LOAD : 0));
                assert(a.storeOp == (bound ? VK_ATTACHMENT_STORE_OP_STORE : 0));
            }
            if (st.depth) assert(b.vk.depth.imageView == b.ViewFor(&depth, VK_FORMAT_UNDEFINED, 0, depth_kind));
            assert(b.last_draw_pipeline == VK_NULL_HANDLE);
            assert(b.BeginRendering(st) && b.vk.calls == 1 && b.preparations == preparations);
            b.rendering = false; // Re-open a smaller pass; previous slots must not be read.
            st.colors.clear(); st.color_formats.clear();
            st.depth = &depth;
            assert(b.BeginRendering(st) && b.vk.calls == 2 && b.vk.count == 0);
            assert(b.pass_view_formats.empty());
        }
        ++cases;
    }
    std::printf("%u render attachment equivalence cases PASS\n", cases);
}
