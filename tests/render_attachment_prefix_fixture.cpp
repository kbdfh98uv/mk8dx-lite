// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include <string>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkFormat = u32;
constexpr u64 VK_NULL_HANDLE = 0;
constexpr u32 VK_FORMAT_UNDEFINED = 0, VK_FORMAT_D32_SFLOAT_S8_UINT = 77;
constexpr u32 VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO = 100, VK_STRUCTURE_TYPE_RENDERING_INFO = 101;
constexpr u32 VK_IMAGE_LAYOUT_GENERAL = 150, VK_ATTACHMENT_LOAD_OP_LOAD = 160, VK_ATTACHMENT_STORE_OP_STORE = 170;

constexpr u32 VK_FORMAT_R8G8B8A8_UNORM = 12, VK_FORMAT_R8G8B8A8_SRGB = 14;
constexpr u32 VK_FORMAT_B8G8R8A8_UNORM = 15, VK_FORMAT_A8B8G8R8_UNORM_PACK32 = 16;
constexpr u32 VK_IMAGE_ASPECT_COLOR_BIT = 1;
namespace fmt { template <class... A> std::string format(const char*, A&&...) { return {}; } }
struct VkImageCopy {
    struct { u32 aspect, level, layer, count; } srcSubresource, dstSubresource;
    struct { u32 width, height, depth; } extent;
};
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
    struct { VkFormat format; bool depth = false; } info;
    u32 image = 1, layers = 1;
};
struct DrawState {
    std::vector<Image*> colors;
    std::vector<u32> color_formats, color_levels, color_layers;
    struct BcCopy { Image* proxy; Image* bc; u32 level, layer; };
    std::vector<BcCopy> bc_copies;
    Image* depth = nullptr;
    u32 depth_layer = 0;
};
struct Driver {
    u32 calls = 0, w = 0, h = 0, count = 0;
    std::array<VkRenderingAttachmentInfo, 8> colors{};
    VkRenderingAttachmentInfo depth{};
    bool has_depth = false, has_stencil = false;
    unsigned ends = 0, copies = 0;
    void vkCmdEndRendering(int) { ++ends; }
    void vkCmdCopyImage(int, u32, u32, u32, u32, u32 count, const VkImageCopy* r) {
        assert(count == 1 && r->extent.depth == 1);
        ++copies;
    }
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
    Image* pass_first_color = nullptr;
    std::vector<DrawState::BcCopy> pass_bc_copies;
    std::vector<u32> pass_view_formats, dumps;
    bool dump_frame = false;
    unsigned pass_index = 0, depth_dumps = 0, bc_copies_done = 0, barriers = 0;
    Image* read_image = nullptr;
    unsigned read_kind = 0, read_level = 0, read_layer = 0;
    void MemoryBarrier() { ++barriers; }
    void ReadbackDepth(Image* img, const std::string&, u32 layer) {
        read_image = img; read_kind = 1; read_layer = layer;
    }
    void ReadbackRaw(Image* img, const std::string&, u32 layer) {
        read_image = img; read_kind = 2; read_layer = layer;
    }
    void ReadbackImage(Image* img, const std::string&, u32, u32, u32 layer, u32 level) {
        read_image = img; read_kind = 3; read_layer = layer; read_level = level;
    }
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
    /* EXACT_END_RENDERING */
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
            assert(b.pass_first_color == (st.colors.empty() ? nullptr : st.colors.front()));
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
            assert(b.pass_first_color == nullptr);
        }
        ++cases;
    }
    for (unsigned mode = 0; mode < 7; ++mode) {
        Backend b;
        DrawState st;
        Image color{100, 512, 256, 4, 512, false, 1, 1, {18}};
        Image later{200, 512, 256, 4, 512, false, 1, 1, {19}};
        Image depth{300, 512, 256, 1, 512, false, 1, 1, {77, true}};
        st.colors = {&color, &later};
        st.depth = &depth;
        st.depth_layer = 5;
        st.color_formats = {mode == 2 ? VK_FORMAT_R8G8B8A8_UNORM : color.info.format, later.info.format};
        st.color_levels = {2, 0};
        st.color_layers = {3, 0};
        st.bc_copies = {{&color, &later, 0, 0}};
        if (mode == 0) st.colors.clear();
        if (mode == 1) st.colors[0] = nullptr;
        if (mode == 5) color.info.depth = true;
        if (mode == 6) color.guest_width = 256;
        b.dump_frame = mode != 4;
        assert(b.BeginRendering(st));
        b.pass_draws = 1;
        st.colors.assign(1, &later); // diagnostics must use the prior pass's first slot
        b.EndRendering();
        assert(b.vk.ends == 1 && b.vk.copies == 1 && b.bc_copies_done == 1 && b.barriers == 2);
        if (mode <= 1) assert(b.read_kind == 1 && b.read_image == &depth && b.read_layer == 5);
        else if (mode == 2) assert(b.read_kind == 2 && b.read_image == &color && b.read_layer == 3);
        else if (mode == 3)
            assert(b.read_kind == 3 && b.read_image == &color && b.read_layer == 3 && b.read_level == 2);
        else assert(b.read_kind == 0 && b.read_image == nullptr);
        b.EndRendering();
        assert(b.vk.ends == 1);
    }
    std::printf("%u render attachment equivalence cases and 7 readback/copy routes PASS\n", cases);
}
