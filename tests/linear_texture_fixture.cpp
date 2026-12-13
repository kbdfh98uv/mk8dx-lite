// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <utility>
#include <vector>

using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
struct Dimensions { u32 width, height, depth{}; };
namespace Tegra::Texture {
struct TICEntry { u64 Address() const { return 987; } };
}
namespace VideoCore::Surface {
u32 DefaultBlockWidth(u32 format) { return format ? 4 : 1; }
u32 DefaultBlockHeight(u32 format) { return format ? 4 : 1; }
u32 BytesPerBlock(u32 format) { return format ? 16 : 4; }
}
namespace VideoCommon {
struct BufferImageCopy {
    size_t buffer_offset, buffer_size;
    u32 buffer_row_length, buffer_image_height;
    struct { u32 base_level, base_layer, num_layers; } image_subresource;
    Dimensions image_offset, image_extent;
};
}
struct DecodedTexture {
    struct { u32 format; Dimensions size; u32 pitch; } info;
    enum class Status { TooLarge, Unmapped, Ok } status{Status::TooLarge};
    size_t guest_size{}, host_size{};
    u64 content_hash{0};
    std::vector<u8> output;
    std::vector<VideoCommon::BufferImageCopy> copies;
};
namespace Core::NvnHost {
std::vector<u8> fixture;
size_t hole{};
bool fail{};
size_t reads{};
__attribute__((noinline)) bool ReadGpuMemory(u64 address, u8* out, size_t n) {
    ++reads;
    assert(address == 987 && n <= fixture.size());
    if (fail) return false;
    if (n) std::memcpy(out, fixture.data(), n);
    if (hole && n > hole) std::memset(out + hole, 0, n - hole);
    return true;
}
}
// Cheap deterministic stand-in for hashing all bytes, including the padding.
__attribute__((noinline)) u64 HashBytes(const u8* p, size_t n) {
    u64 sum = n;
    size_t i = 0;
    for (; i + 8 <= n; i += 8) {
        u64 word;
        std::memcpy(&word, p + i, 8);
        sum += word;
    }
    for (; i < n; ++i) sum += p[i];
    return sum;
}

/* ROW_HELPERS */
struct TexturePack {
    static TexturePack Instance() { return {}; }
    bool Enabled() const { return false; }
    bool DumpEnabled() const { return false; }
};
struct Decoder {
/* HASH_POLICY */
/* LINEAR_DECODER */
};

int main() {
    using namespace Core::NvnHost;
    fixture.resize(16u << 20);
    for (size_t i = 0; i < fixture.size(); ++i)
        fixture[i] = static_cast<u8>(i * 47 + i/13);
    const Decoder decoder;
    for (u32 format : {0u,1u})
        for (u32 width : {4u,32u,128u,641u,2048u})
            for (u32 height : {1u,32u,359u,513u})
                for (u32 padding : {0u,1u,64u,256u,2048u})
                    for (size_t cut : {size_t{0},size_t{321}}) {
                        const u32 blocks = format ? (width+3)/4 : width;
                        const u32 rows = format ? (height+3)/4 : height;
                        const u32 row_bytes = blocks * (format ? 16 : 4);
                        const u32 pitch = row_bytes + padding;
                        DecodedTexture out{};
                        out.info = {format, {width,height}, pitch};
                        hole = cut;
                        const auto before = reads;
                        decoder.DecodeLinearTexture({}, out);
                        assert(reads == before + 1);
                        assert(out.status == DecodedTexture::Status::Ok);
                        assert(out.guest_size == pitch*rows && out.host_size == row_bytes*rows);
                        assert(out.copies.size() == 1);
                        const auto& copy = out.copies.front();
                        assert(copy.buffer_offset == 0 && copy.buffer_size == out.host_size);
                        assert(copy.buffer_row_length == 0 && copy.buffer_image_height == 0);
                        assert(copy.image_extent.width == width && copy.image_extent.height == height &&
                               copy.image_extent.depth == 1 && copy.image_subresource.num_layers == 1);
                        auto expected = std::vector<u8>(fixture.begin(), fixture.begin()+out.guest_size);
                        if (cut && expected.size() > cut)
                            std::fill(expected.begin()+cut, expected.end(), 0);
                        assert(out.content_hash == (expected.size() <= (4u << 20) ? HashBytes(expected.data(), expected.size()) : 0));
                        for (u32 y=0; y<rows; ++y) {
                            const u8* row = expected.data() + static_cast<size_t>(y)*pitch;
                            assert(std::memcmp(out.output.data()+static_cast<size_t>(y)*row_bytes,
                                               row,row_bytes) == 0);
                        }
                    }
    for (u32 pitch : {2559u, 1u << 20}) {
        DecodedTexture out{};
        out.info = {0, {640,360}, pitch};
        const auto before = reads;
        decoder.DecodeLinearTexture({}, out);
        assert(reads == before && out.status == DecodedTexture::Status::TooLarge);
        assert(out.output.empty() && out.copies.empty());
    }
    fail = true;
    for (u32 pitch : {2560u,4096u}) {
        DecodedTexture out{};
        out.info = {0, {640,360}, pitch};
        decoder.DecodeLinearTexture({}, out);
        assert(out.status == DecodedTexture::Status::Unmapped &&
               out.output.empty() && out.copies.empty() && out.content_hash == 0);
    }
}
