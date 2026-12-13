// SPDX-License-Identifier: GPL-3.0-or-later
#include <cassert>
#include <cstdint>
#include <cstring>
#include <optional>
#include <vector>
#include <utility>
#include <array>
using u64=std::uint64_t;
using VkBuffer=int;
using VkImageView=int;
using VkDeviceMemory=int;
constexpr int VK_NULL_HANDLE=0, VK_SUCCESS=0, VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO=1,
 VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO=2, VK_BUFFER_USAGE_TRANSFER_SRC_BIT=1,
 VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT=1, VK_MEMORY_PROPERTY_HOST_COHERENT_BIT=2;
struct VkBufferCreateInfo { int sType; u64 size=0; int usage=0; };
struct VkMemoryAllocateInfo { int sType; u64 allocationSize=0; unsigned memoryTypeIndex=0; };
struct VkMemoryRequirements { u64 size; unsigned memoryTypeBits; };
struct Mock {
    int fail=0, buffers=0, allocations=0, maps=0, destroyed_images=0, destroyed_views=0, image_memory=0;
    std::array<unsigned char,64> bytes{};
    int vkCreateBuffer(int, const VkBufferCreateInfo*,void*,int* out) {
        if(fail==1)return -1;
        ++buffers; *out=1; return 0;
    }
    void vkGetBufferMemoryRequirements(int,int,VkMemoryRequirements* r){*r={64,1};}
    int vkAllocateMemory(int,const VkMemoryAllocateInfo*,void*,int* out){
        if(fail==3)return -1;
        ++allocations; *out=2; return 0;
    }
    int vkBindBufferMemory(int,int,int,int){return fail==4?-1:0;}
    int vkMapMemory(int,int,int,u64,int,void** out){
        if(fail==5)return -1;
        ++maps; *out=fail==6?nullptr:bytes.data();return 0;
    }
    void vkUnmapMemory(int,int){assert(maps>0);--maps;}
    void vkDestroyBuffer(int,int,void*){assert(buffers>0);--buffers;}
    void vkFreeMemory(int,int m,void*){
        if(m==3){++image_memory;return;}
        assert(allocations>0);--allocations;
    }
    void vkDestroyImageView(int,int,void*){++destroyed_views;}
    void vkDestroyImage(int,int,void*){++destroyed_images;}
};
struct Texture {
    std::vector<std::pair<int,int>> views;
    int image=1,memory=3;
    template <typename Fn> void ForEachView(Fn&& fn) const {
        for (const auto& entry : views) fn(entry.second);
    }
};
struct Backend {
    Mock vk;
    int device=1;
    std::vector<std::pair<int,int>> staging_retired,staging_retired_prev;
    std::vector<Texture> retired,retired_prev;
    enum class MemoryUse { DeviceLocal, HostCoherent };
    std::optional<unsigned> FindMemory(unsigned,MemoryUse){if(vk.fail==2)return {};return 0;}
/* PATCHED_FUNCTIONS */
};
int main(){
    Backend b;
    std::array<unsigned char,64> data{};data.fill(0xab);
    for(int fail=1;fail<=6;++fail){
        b.vk.fail=fail;
        assert(!b.CreateStaging(data.data(),data.size()));
        assert(!b.vk.buffers&&!b.vk.allocations&&!b.vk.maps&&b.staging_retired.empty());
    }
    b.vk.fail=0;
    b.staging_retired.reserve(12);b.staging_retired_prev.reserve(24);
    b.retired.reserve(7);b.retired_prev.reserve(11);
    for(int frame=0;frame<100;++frame){
        assert(b.CreateStaging(data.data(),data.size()));
        assert(b.vk.bytes==data&&!b.vk.maps);
        b.retired.push_back({{{1,2}}});
        b.DestroyRetired();
        assert(b.staging_retired.empty()&&b.retired.empty());
        assert(b.staging_retired_prev.size()==1&&b.retired_prev.size()==1);
        assert(b.vk.buffers==1&&b.vk.allocations==1);
        assert(b.vk.destroyed_images==frame&&b.vk.destroyed_views==frame&&b.vk.image_memory==frame);
        assert(b.staging_retired.capacity()+b.staging_retired_prev.capacity()>=36);
        assert(b.retired.capacity()+b.retired_prev.capacity()>=18);
    }
    b.DestroyRetired();
    assert(!b.vk.buffers&&!b.vk.allocations&&b.vk.destroyed_images==100);
}
