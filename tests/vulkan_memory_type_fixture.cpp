// SPDX-License-Identifier: GPL-3.0-or-later
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <optional>

using u32 = std::uint32_t;
using VkMemoryPropertyFlags = u32;
constexpr u32 VK_MAX_MEMORY_TYPES = 32;
constexpr u32 VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT = 1;
constexpr u32 VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT = 2;
constexpr u32 VK_MEMORY_PROPERTY_HOST_COHERENT_BIT = 4;

struct VkPhysicalDeviceMemoryProperties {
    u32 memoryTypeCount{};
    struct Entry { VkMemoryPropertyFlags propertyFlags{}; };
    std::array<Entry, VK_MAX_MEMORY_TYPES> memoryTypes{};
};

struct Linear {
    VkPhysicalDeviceMemoryProperties memory_props;
    /* EXACT_LINEAR_LOOKUP */
};

struct Indexed {
    u32 device_memory_mask{}, host_memory_mask{};
    /* EXACT_MASK_LOOKUP */
};

int main() {
    Linear old{};
    Indexed next;
    u32 state = 1;
    auto random = [&] {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        return state;
    };
    size_t compared = 0;
    auto compare = [&](u32 bits) {
        assert(next.FindMemory(bits, Indexed::MemoryUse::DeviceLocal) ==
               old.FindMemory(bits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT));
        assert(next.FindMemory(bits, Indexed::MemoryUse::HostCoherent) ==
               old.FindMemory(bits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                    VK_MEMORY_PROPERTY_HOST_COHERENT_BIT));
        compared += 2;
    };
    for (u32 count = 32; ; --count) {
        old.memory_props.memoryTypeCount = count;
        for (u32 topology = 0; topology < 128; ++topology) {
            for (auto& t : old.memory_props.memoryTypes) t.propertyFlags = random() & 63;
            // Verify bit 31, and that re-initialization clears stale masks.
            if (topology < 3) {
                for (auto& t : old.memory_props.memoryTypes) t.propertyFlags = 0;
                old.memory_props.memoryTypes.back().propertyFlags = topology ? 7 : 0;
            }
            next.SetMemoryTypeMasks(old.memory_props);
            compare(0);
            compare(~0u);
            for (u32 i = 0; i < 32; ++i) compare(1u << i);
            for (u32 i = 0; i < 256; ++i) compare(random());
        }
        if (!count) break;
    }
    std::printf("%zu equivalent Vulkan memory type selections\n", compared);
}
