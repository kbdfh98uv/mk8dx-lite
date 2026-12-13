// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <vector>
using u32=uint32_t;
using VkImage=uint64_t;
using VkImageLayout=u32;
constexpr u32 VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER=1,VK_ACCESS_MEMORY_WRITE_BIT=2,
 VK_ACCESS_MEMORY_READ_BIT=4,VK_IMAGE_LAYOUT_UNDEFINED=0,VK_IMAGE_LAYOUT_GENERAL=1,
 VK_QUEUE_FAMILY_IGNORED=~0u,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT=8;
struct VkImageSubresourceRange {u32 aspectMask,baseMipLevel,levelCount,baseArrayLayer,layerCount;bool operator==(const VkImageSubresourceRange&)const=default;};
struct VkImageMemoryBarrier {
 u32 sType;const void* pNext;u32 srcAccessMask,dstAccessMask;
 VkImageLayout oldLayout,newLayout;u32 srcQueueFamilyIndex,dstQueueFamilyIndex;
 VkImage image;VkImageSubresourceRange subresourceRange;
};
struct Image {VkImage image;VkImageSubresourceRange range;size_t pending_init_slot=0;};
struct Harness {
 bool rendering=false;
 int closes=0;
 Image* end_prepare=nullptr;
 unsigned cmd=1;
 std::vector<Image*> pending_init;
 struct Api {
  std::vector<VkImageMemoryBarrier> barriers;
  unsigned calls=0;
  void vkCmdPipelineBarrier(unsigned,u32 src,u32 dst,u32 flags,u32 mem,const void*,u32 buf,const void*,u32 n,const VkImageMemoryBarrier* b){
   assert(src==VK_PIPELINE_STAGE_ALL_COMMANDS_BIT&&dst==src&&flags==0&&mem==0&&buf==0&&n>0&&n<=16);
   for(u32 i=0;i<n;++i){
    assert(b[i].sType==VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER&&b[i].pNext==nullptr);
    for(u32 j=0;j<i;++j)assert(b[i].image!=b[j].image);
    barriers.push_back(b[i]);
   }++calls;
  }
 } vk;
 VkImageSubresourceRange Range(const Image& i){return i.range;}
 void EndRendering(){assert(rendering);rendering=false;++closes;if(end_prepare)Prepare(end_prepare);}
 void Barrier(VkImage img,VkImageSubresourceRange range,VkImageLayout from,VkImageLayout to){
  assert(!rendering);VkImageMemoryBarrier b{};b.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
  b.srcAccessMask=VK_ACCESS_MEMORY_WRITE_BIT;b.dstAccessMask=VK_ACCESS_MEMORY_READ_BIT|VK_ACCESS_MEMORY_WRITE_BIT;
  b.oldLayout=from;b.newLayout=to;b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;b.image=img;b.subresourceRange=range;
  vk.vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,0,0,nullptr,0,nullptr,1,&b);
 }
/* EXACT_IMAGE_INIT */
};
int main(){
 const char* flag=std::getenv("KARTRECOMP_NATIVE_BATCH_IMAGE_INIT");
 const char* low=std::getenv("KARTRECOMP_LOW_SPEC");
 const bool expected=flag?(flag[0]=='1'&&flag[1]=='\0'):(low&&low[0]=='1'&&low[1]=='\0');
 const bool enabled=Harness::BatchImageInitEnabled();
 assert(enabled==expected);
 for(u32 n=0;n<=257;++n)for(bool active:{false,true}){
  std::vector<Image> images(n);
  Harness h;h.rendering=active;
  for(u32 i=0;i<n;++i){images[i]={i+1,{1+i%2,0,1+i%8,0,1+i%6}};h.QueueImageInit(images[i]);}
  h.FlushPendingImages();assert(h.pending_init.empty()&&h.closes==int(active&&n));
  assert(h.vk.barriers.size()==n&&h.vk.calls==(enabled?(n+15)/16:n));
  for(u32 i=0;i<n;++i){const auto& b=h.vk.barriers[i];assert(b.image==images[i].image&&b.subresourceRange==images[i].range&&b.oldLayout==0&&b.newLayout==1&&b.srcAccessMask==2&&b.dstAccessMask==6&&b.srcQueueFamilyIndex==~0u&&b.dstQueueFamilyIndex==~0u);}
  h.FlushPendingImages();assert(h.vk.barriers.size()==n);
 }
 for(bool same:{false,true}){
  Image a{1,{1,0,1,0,1}},b{2,{1,0,1,0,1}};Harness h;h.QueueImageInit(a);h.QueueImageInit(b);h.rendering=true;h.end_prepare=same?&a:&b;h.Prepare(&a);h.FlushPendingImages();
  assert(h.vk.barriers.size()==2&&h.closes==1&&h.pending_init.empty());
  assert(h.vk.barriers[0].image==(same?1u:2u)&&h.vk.barriers[1].image==(same?2u:1u));
 }
 Image a{1,{1,0,1,0,1}},b{2,{1,0,1,0,1}},alias{1,{1,0,1,0,1}};Harness h;
 h.QueueImageInit(a);h.QueueImageInit(b);h.QueueImageInit(alias);h.FlushPendingImages();
 assert(h.vk.barriers.size()==3&&h.vk.calls==(enabled?2u:3u));
 for (u32 n=1;n<=256;++n) {
  std::vector<Image> images(n);
  Harness h;
  for(u32 i=0;i<n;++i){images[i]={i+1,{1,0,1,0,1}};h.QueueImageInit(images[i]);}
  // A copied slot does not give a temporary ownership of a pending record.
  auto not_queued=images[0];h.Prepare(&not_queued);h.Prepare(nullptr);
  assert(h.vk.barriers.empty());
  for(u32 i=1;i<n;i+=2){h.Prepare(&images[i]);h.Prepare(&images[i]);}
  h.FlushPendingImages();
  assert(h.pending_init.empty()&&h.vk.barriers.size()==n);
  size_t pos=0;
  for(u32 i=1;i<n;i+=2)assert(h.vk.barriers[pos++].image==i+1);
  for(u32 i=0;i<n;i+=2)assert(h.vk.barriers[pos++].image==i+1);
  for(const auto& i:images)assert(i.pending_init_slot==0);
  for(auto& i:images)h.QueueImageInit(i);
  for(auto& i:images)h.ForgetImageInit(&i);
  assert(h.pending_init.empty());
  h.rendering=true;h.FlushPendingImages();assert(h.rendering&&h.closes==0);
 }
 std::cout<<"772 batch/slot configurations, reentrant preparation and duplicate fallback PASS\n";
}
