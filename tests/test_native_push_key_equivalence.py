#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify exact descriptor-key reuse in the patched renderer with Vulkan-shaped mocks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).read_text()
fn = src.split("    enum class PushKeyStatus", 1)[1].split("    // Fallback devices", 1)[0]
harness = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkPipelineLayout = u64;
enum VkDescriptorType { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
                        VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, OTHER };
struct VkDescriptorBufferInfo { u64 buffer, offset, range; };
struct VkDescriptorImageInfo { u64 sampler, imageView; u32 imageLayout; };
struct VkWriteDescriptorSet {
    u32 dstBinding, dstArrayElement, descriptorCount;
    VkDescriptorType descriptorType;
    const VkDescriptorBufferInfo* pBufferInfo;
    const VkDescriptorImageInfo* pImageInfo;
    const void* pNext;
};
CODE
std::optional<std::string> Reference(VkPipelineLayout layout,
                                     const std::vector<VkWriteDescriptorSet>& writes) {
    if (!layout || writes.empty() || writes.size()>128) return {};
    std::string result;
    const auto put=[&](auto v) { result.append(reinterpret_cast<const char*>(&v),sizeof(v)); };
    put(layout); put(static_cast<u32>(writes.size()));
    u64 total = 0;
    for (const auto& w : writes) {
        total += w.descriptorCount;
        if(w.pNext || w.descriptorCount == 0 || total>128) return {};
        put(w.dstBinding);put(w.dstArrayElement);put(w.descriptorType);put(w.descriptorCount);
        for(u32 k=0;k<w.descriptorCount;++k) {
            if(w.descriptorType==VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER) {
                if(!w.pImageInfo) return {};
                auto x=w.pImageInfo[k];put(x.sampler);put(x.imageView);put(x.imageLayout);
            } else if(w.descriptorType==VK_DESCRIPTOR_TYPE_STORAGE_BUFFER ||
                      w.descriptorType==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER) {
                if(!w.pBufferInfo) return {};
                auto x=w.pBufferInfo[k];put(x.buffer);put(x.offset);put(x.range);
            } else return {};
        }
    }
    return result;
}
int main(){
    std::vector<VkDescriptorBufferInfo> buffers(129);
    std::vector<VkDescriptorImageInfo> images(129);
    for(u64 i=0;i<129;++i){buffers[i]={i*3+1,i*8,4+i};images[i]={i*11,i+1,static_cast<u32>(i%3)};}
    std::string exact,actual;
    size_t count=0,hits=0;
    auto check=[&](auto layout,const std::vector<VkWriteDescriptorSet>& writes,bool reuse=true) {
        const auto old=reuse?Reference(layout,writes):std::nullopt;
        const auto s=reuse?UpdatePushDescriptorKey(actual,layout,writes):PushKeyStatus::Unavailable;
        if(!old){assert(s==PushKeyStatus::Unavailable);actual.clear();exact.clear();}
        else{
            assert(s==(*old==exact?PushKeyStatus::Unchanged:PushKeyStatus::Changed));
            hits+=s==PushKeyStatus::Unchanged;assert(actual==*old);exact=*old;
        }
        ++count;
    };
    for(u32 n=0;n<=129;++n) for(u32 mode=0;mode<64;++mode){
        VkWriteDescriptorSet x{mode,mode%4,n,static_cast<VkDescriptorType>(mode%3),
                              buffers.data(),images.data(),nullptr};
        std::vector<VkWriteDescriptorSet> writes{x};
        if(mode%5==0)writes.push_back(x);
        check(1,writes); check(1,writes); check(2,writes);
        writes[0].dstArrayElement^=1;check(2,writes);
        if(mode%2)++buffers[0].range;
        if(mode%4)++images[0].imageLayout;
        check(2,writes);check(2,writes, false);
        check(2,writes);check(0,writes);
        writes[0].pNext=&mode;check(1,writes);writes[0].pNext=nullptr;
        writes[0].pBufferInfo=nullptr;writes[0].pImageInfo=nullptr;check(1,writes);
        writes.assign(n,VkWriteDescriptorSet{2,0,1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,buffers.data(),nullptr,nullptr});
        check(3,writes);check(3,writes);
    }
    assert(hits>1000);std::cout<<count<<" descriptor sequences matched byte-for-byte\n";
}
"""
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "fixture.cpp"
    exe = Path(tmp) / "fixture"
    source.write_text(harness.replace("CODE", "enum class PushKeyStatus" + fn))
    subprocess.run([os.environ.get("CXX","g++"), "-std=c++20", "-O2", "-fno-pie", "-no-pie",
                    "-fsanitize=address,undefined", str(source), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"), check=True)
