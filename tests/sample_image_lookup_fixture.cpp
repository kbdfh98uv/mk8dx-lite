// SPDX-License-Identifier: GPL-3.0-or-later
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <iterator>
#include <map>
#include <optional>
#include <tuple>
using u64 = std::uint64_t;
using u32 = std::uint32_t;
using ImageKey = std::tuple<u64, u64, u32, u32, u32>;
struct Image { u32 guest_width, guest_height; };
struct TextureDesc { u64 pool, offset; u32 width, height, format; bool valid; };
struct Format { u32 format; };
static std::optional<Format> MapFormat(u32 format) {
    if (format < 6) return Format{format};
    return std::nullopt;
}
static u32 TexelClass(u32 format) { return format / 2; }
struct Backend {
    std::map<ImageKey, Image> images;
    bool post_phase = false;
    Image *up_alias = nullptr, *ss_alias = nullptr;
    ImageKey tm_key{}, ss_key{};
    u32 unsupported_formats = 0;
    /* EXACT_SAMPLE_IMAGE_LOOKUP */

    Image* Baseline(const TextureDesc& t, u32& unsupported) {
        if (!t.valid) return nullptr;
        if (t.width && t.height) {
            if (const auto info = MapFormat(t.format)) {
                const ImageKey key{t.pool, t.offset, TexelClass(info->format), t.width, t.height};
                if (post_phase && up_alias && key == tm_key) return up_alias;
                if (ss_alias && key == ss_key) return ss_alias;
                if (auto it = images.find(key); it != images.end()) return &it->second;
            } else {
                ++unsupported;
            }
        }
        if (t.pool == 0) return nullptr;
        auto it = images.lower_bound(ImageKey{t.pool, t.offset, 0, 0, 0});
        for (; it != images.end(); ++it) {
            if (std::get<0>(it->first) != t.pool || std::get<1>(it->first) != t.offset) break;
            if (it->second.guest_width == t.width && it->second.guest_height == t.height) return &it->second;
        }
        return nullptr;
    }
};
int main() {
    unsigned cases = 0;
    for (u32 seed = 0; seed < 19; ++seed) {
        Backend b;
        for (u32 pool = 0; pool < 5; ++pool)
            for (u32 off = 2; off < 15; off += 2)
                for (u32 cls = 0; cls < 3; ++cls)
                    for (u32 w : {4u, 8u, 16u}) for (u32 h : {4u, 8u}) {
                        const u32 tag = seed * 13 + pool * 7 + off * 19 + cls * 37 + w * 3 + h;
                        if (seed && tag % 7 < 2) {
                            // Include guest dimensions that differ from key dimensions.
                            b.images.emplace(ImageKey{pool, off, cls, w, h},
                                             Image{tag % 5 ? w : 0u, tag % 3 ? h : h * 2});
                        }
                    }
        Image up{4, 4}, ss{8, 4};
        b.up_alias = seed % 2 ? &up : nullptr;
        b.ss_alias = seed % 3 ? &ss : nullptr;
        b.tm_key = {seed % 6, 4, 2, 8, 4};
        b.ss_key = seed % 2 ? b.tm_key : ImageKey{seed % 6, 6, 0, 16, 8};
        for (bool post : {false, true}) {
            b.post_phase = post;
            for (u32 pool = 0; pool < 6; ++pool) for (u32 off = 0; off < 17; ++off)
                for (u32 format = 0; format < 8; ++format)
                    for (u32 w : {0u, 4u, 8u, 16u}) for (u32 h : {0u, 4u, 8u, 16u}) {
                        const TextureDesc t{pool, off, w, h, format, ((pool ^ off ^ format ^ seed) & 15) != 0};
                        u32 unsupported = b.unsupported_formats;
                        Image* expected = b.Baseline(t, unsupported);
                        assert(b.FindSampleImage(t) == expected && b.unsupported_formats == unsupported);
                        ++cases;
                    }
        }
    }
    std::printf("%u exact sample image resolution cases PASS\n", cases);
}
