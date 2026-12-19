# SPDX-License-Identifier: GPL-3.0-or-later
"""Check patched texture region translation and bounded scratch reuse."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

renderer = Path(sys.argv[1]).read_text(encoding="utf-8")
start = renderer.index("    struct TextureUploadRegions {")
stop = renderer.index("    TextureUploadRegions texture_upload_regions;", start)
pack_start = renderer.index("        const auto pack = ", renderer.index(
    "auto* const regions = texture_upload_regions.Select"))
pack_end = renderer.index("        size_t i = 0;", pack_start)
source = r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <memory>
#include <span>
#include <tuple>
#include <vulkan/vulkan_core.h>
using u32 = uint32_t;
''' + renderer[start:stop] + r'''
struct Copy {
    uint64_t buffer_offset;
    u32 buffer_row_length, buffer_image_height;
    struct { int base_level, base_layer, num_layers; } image_subresource;
    VkOffset3D image_offset;
    VkExtent3D image_extent;
};
auto fields(const VkBufferImageCopy& r) {
    return std::tuple(r.bufferOffset, r.bufferRowLength, r.bufferImageHeight,
       r.imageSubresource.aspectMask, r.imageSubresource.mipLevel,
       r.imageSubresource.baseArrayLayer, r.imageSubresource.layerCount,
       r.imageOffset.x, r.imageOffset.y, r.imageOffset.z,
       r.imageExtent.width, r.imageExtent.height, r.imageExtent.depth);
}
int main() {
    TextureUploadRegions texture_upload_regions;
    VkBufferImageCopy* medium = nullptr;
    size_t previous_allocations = 0, new_allocations = 0, regions_checked = 0;
    for (int cycle = 0; cycle < 100; ++cycle) {
        for (bool is_3d : {false, true}) {
            const VkDeviceSize src_offset = (uint64_t{1} << 32) + 64 * cycle;
''' + r'''
            for (size_t n : {0, 1, 16, 17, 24, 64, 65, 257}) {
                std::array<VkBufferImageCopy, 16> local;
                std::unique_ptr<VkBufferImageCopy[]> large;
                const bool cold = !texture_upload_regions.medium;
                auto* const dst = texture_upload_regions.Select(n, local, large);
                previous_allocations += n > local.size();
                new_allocations += (cold && texture_upload_regions.medium) || bool(large);
                if (n <= local.size()) {
                    assert(dst == local.data() && !large);
                } else if (n <= TextureUploadRegions::kRetained) {
                    if (!medium) medium = dst;
                    assert(dst == medium && !large);
                } else {
                    assert(dst == large.get() && dst != medium);
                }
''' + renderer[pack_start:pack_end] + r'''
                for (size_t i = 0; i < n; ++i) {
                    const auto x = static_cast<u32>(i);
                    const Copy c{64 * i, x + 1, x + 2, {int(x % 9), int(x), int(1 + x % 6)},
                                 {-int(x), int(x + 1), -int(x + 2)}, {x + 3, x + 4, x + 5}};
                    pack(c, dst[i]);
                    const VkBufferImageCopy ref{src_offset + 64*i, x + 1, x + 2,
                        {VK_IMAGE_ASPECT_COLOR_BIT, x % 9, is_3d ? 0u : x, is_3d ? 1u : 1+x%6},
                        {-int(x), int(x+1), -int(x+2)}, {x+3, x+4, x+5}};
                    assert(fields(dst[i]) == fields(ref));
                    ++regions_checked;
                }
            }
        }
    }
    assert(previous_allocations == 1000 && new_allocations == 401);
    assert(regions_checked == 88800);
    std::cout << regions_checked << " regions; allocations " << previous_allocations << " -> "
              << new_allocations << "; retained " << 64*sizeof(VkBufferImageCopy) << " bytes\n";
}
'''
with tempfile.TemporaryDirectory() as folder:
    cpp = Path(folder) / "check.cpp"
    exe = Path(folder) / "check"
    cpp.write_text(source, encoding="utf-8")
    subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-O2", "-fno-pie", "-no-pie",
                    "-fsanitize=address,undefined", "-I", sys.argv[2], str(cpp), "-o", str(exe)],
                   check=True)
    subprocess.run([str(exe)], check=True)
