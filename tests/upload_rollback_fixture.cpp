// SPDX-License-Identifier: GPL-3.0-or-later
#include <cassert>
#include <array>
#include <cstdint>
#include <cstring>
#include <map>
#include <optional>
#include <vector>

using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;
using VkBuffer = int;
enum {
    VK_NULL_HANDLE = 0, VK_SUCCESS = 0, VK_FORMAT_UNDEFINED = 0,
    VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, VK_IMAGE_CREATE_CUBE_COMPATIBLE_BIT,
    VK_IMAGE_TYPE_3D, VK_IMAGE_TYPE_2D, VK_SAMPLE_COUNT_1_BIT,
    VK_IMAGE_TILING_OPTIMAL, VK_IMAGE_USAGE_SAMPLED_BIT, VK_IMAGE_USAGE_TRANSFER_DST_BIT,
    VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,
    VK_IMAGE_ASPECT_COLOR_BIT
};
struct VkImageCreateInfo {
    int sType{}, flags{}, imageType{}, format{};
    struct { u32 width{}, height{}, depth{}; } extent{};
    u32 mipLevels{}, arrayLayers{};
    int samples{}, tiling{}, usage{};
};
struct VkMemoryRequirements { u64 size; u32 memoryTypeBits; };
struct VkMemoryAllocateInfo { int sType; u64 allocationSize{}; u32 memoryTypeIndex{}; };

namespace Tegra::Texture {
enum class TextureType { Other, TextureCubemap, TextureCubeArray };
struct TICEntry {
    struct { TextureType Value() const { return TextureType::Other; } } texture_type;
    int x_source{}, y_source{}, z_source{}, w_source{};
    u64 Address() const { return 1234; }
};
}
namespace VideoCommon { enum class ImageType { e2D, e3D }; }
struct DecodedTexture {
    enum class Status { Ok, Unsupported, Unmapped, TooLarge };
    Status status{Status::Ok};
    struct {
        int format = 15;
        VideoCommon::ImageType type = VideoCommon::ImageType::e2D;
        struct { u32 width = 1, height = 1, depth = 1; } size;
        struct { int levels = 1, layers = 1; } resources;
    } info;
    u64 guest_size{}, content_hash{};
    size_t host_size{};
    std::vector<int> copies{1, 2};
    std::vector<u8> output;
};
struct SampledTexture {
    int format{}, image{}, memory{}, swizzle{};
    u64 gpu_address{}, guest_size{}, content_hash{}, checked_frame{}, bytes{}, last_used{};
    u32 levels{}, layers{};
    bool cube{}, is_3d{}, ok{};
};
static int MapPixelFormat(int f) { return f; }
static int MapSwizzle(int v) { return v; }
static int FixSwizzle(int, const std::array<int, 4>&) { return 0; }

struct VulkanMock {
    enum class Fail { No, Image, Allocation, Bind, Staging };
    Fail fail{};
    int next = 100;
    std::map<int, size_t> memory_bytes;
    std::map<int, int> buffers;
    std::map<int, int> images;
    size_t StagingBytes() const {
        size_t sum = 0;
        for (const auto& [buf, memory] : buffers) { (void)buf; sum += memory_bytes.at(memory); }
        return sum;
    }
    int vkCreateImage(int, const VkImageCreateInfo*, void*, int* out) {
        if (fail == Fail::Image) return -1;
        *out = next++;
        images.emplace(*out, 0);
        return VK_SUCCESS;
    }
    void vkGetImageMemoryRequirements(int, int image, VkMemoryRequirements* out) {
        assert(images.contains(image));
        *out = {4096, 1};
    }
    int vkAllocateMemory(int, const VkMemoryAllocateInfo* req, void*, int* out) {
        if (fail == Fail::Allocation) return -1;
        *out = next++;
        memory_bytes.emplace(*out, req->allocationSize);
        return VK_SUCCESS;
    }
    int vkBindImageMemory(int, int image, int memory, u64) {
        if (fail == Fail::Bind) return -1;
        assert(memory_bytes.contains(memory));
        images.at(image) = memory;
        return VK_SUCCESS;
    }
    void vkDestroyImage(int, int image, void*) { assert(images.erase(image) == 1); }
    void vkDestroyBuffer(int, int buffer, void*) { assert(buffers.erase(buffer) == 1); }
    void vkFreeMemory(int, int memory, void*) {
        for (const auto& [buf, m] : buffers) { (void)buf; assert(m != memory); }
        for (const auto& [img, m] : images) { (void)img; assert(m != memory); }
        assert(memory_bytes.erase(memory) == 1);
    }
};

struct Renderer {
    VulkanMock vk;
    const int device = 1, ring = 1;
    u64 frames = 3, textures_unsupported{}, unmapped_reads{}, textures_created{};
    u64 ring_head = 37, capacity = 1u << 20;
    std::vector<u8> ring_storage = std::vector<u8>(capacity);
    u8* ring_ptr = ring_storage.data();
    std::vector<std::pair<int, int>> staging_retired;
    std::vector<u8> staged_data;
    size_t submissions = 0;

    std::optional<u64> Allocate(u64 size, u64 align) {
        const u64 off = (ring_head + align - 1) & ~(align - 1);
        if (off + size > capacity) return std::nullopt;
        ring_head = off + size;
        return off;
    }
    std::optional<int> CreateStaging(const u8* src, u64 size) {
        if (vk.fail == VulkanMock::Fail::Staging) return std::nullopt;
        const int buffer = vk.next++;
        const int memory = vk.next++;
        vk.buffers.emplace(buffer, memory);
        vk.memory_bytes.emplace(memory, size);
        staging_retired.emplace_back(buffer, memory);
        staged_data.assign(src, src + size);
        return buffer;
    }
    enum class MemoryUse { DeviceLocal, HostCoherent };
    std::optional<u32> FindMemory(u32, MemoryUse) { return 0; }
/* EXACT_UPLOAD_SETUP */
    void CheckSubmission(VkBuffer src_buffer, u64 src_offset, SampledTexture& tex, const std::vector<int>& copies) {
        ++submissions;
        assert(copies.size() == 2);
        assert(vk.images.at(tex.image) == tex.memory);
        if (src_buffer == ring) assert(ring_ptr[src_offset] == 0x65);
        else assert(vk.buffers.contains(src_buffer) && staged_data[0] == 0x65);
        tex.ok = true;
    }
};

static DecodedTexture MakeTexture(size_t bytes) {
    DecodedTexture d;
    d.host_size = bytes;
    d.output.resize(bytes, 0x65);
    return d;
}
int main() {
    using Fail = VulkanMock::Fail;
    for (size_t size : {size_t{257}, size_t{2u << 20}}) {
        for (bool full_ring : {false, true}) {
            Renderer r;
            if (full_ring) r.ring_head = r.capacity - 15;
            // An earlier, successfully submitted allocation must remain live.
            auto previous = MakeTexture(2u << 20);
            const auto uploaded = r.CreateTexture({}, previous);
            assert(uploaded.ok && r.submissions == 1);
            const auto saved = r.ring_head;
            auto retired = r.staging_retired;
            const auto live = r.vk.StagingBytes();
            for (Fail fail : {Fail::Image, Fail::Allocation, Fail::Bind}) {
                r.vk.fail = fail;
                for (int i = 0; i < 3; ++i) {
                    auto d = MakeTexture(size);
                    const auto tex = r.CreateTexture({}, d);
                    assert(!tex.ok && !tex.image && !tex.memory && tex.format == VK_FORMAT_UNDEFINED);
                    assert(r.ring_head == saved && r.staging_retired == retired && r.vk.StagingBytes() == live);
                    assert(r.vk.images.size() == 1 && r.vk.memory_bytes.size() == 2 && r.submissions == 1);
                }
            }
            if (size > (1u << 20) || full_ring) {
                r.vk.fail = Fail::Staging;
                auto staging_fail = MakeTexture(size);
                assert(!r.CreateTexture({}, staging_fail).ok && r.ring_head == saved && r.staging_retired == retired);
            }
            r.vk.fail = Fail::No;
            auto good = MakeTexture(size);
            assert(r.CreateTexture({}, good).ok && r.submissions == 2);
            assert(good.output.empty());
            if (size <= (1u << 20) && !full_ring) {
                assert(r.ring_head == ((saved + 15) & ~u64{15}) + size && r.staging_retired == retired);
            } else {
                assert(r.ring_head == saved && r.vk.StagingBytes() == live + size);
            }
        }
    }
}
