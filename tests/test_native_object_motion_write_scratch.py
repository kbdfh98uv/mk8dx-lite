#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check object-motion descriptor pointers, ordering, and bounded allocation."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PROBE = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <new>
#include <random>
#include <span>
#include <vector>
using u32=uint32_t;
using u64=uint64_t;
constexpr u64 VK_NULL_HANDLE=0;
static size_t allocs=0;
void* operator new(size_t n) {
    if (void* p=std::malloc(n)) { ++allocs; return p; }
    throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }
struct VkDescriptorBufferInfo {u64 buffer,offset,range;};
struct VkDescriptorImageInfo {u64 sampler,imageView; u32 imageLayout;};
struct VkWriteDescriptorSet {
    u32 sType; const void* pNext; u64 dstSet;
    u32 dstBinding,dstArrayElement,descriptorCount,descriptorType;
    const VkDescriptorImageInfo* pImageInfo;
    const VkDescriptorBufferInfo* pBufferInfo;
    const void* pTexelBufferView;
    bool operator==(const VkWriteDescriptorSet&) const = default;
};
/* SCRATCH */
int main() {
    std::array<VkDescriptorBufferInfo,256> b{};
    std::array<VkDescriptorImageInfo,256> im{};
    std::array<VkWriteDescriptorSet,96> source{};
    std::array<u32,96> indices{};
    std::mt19937 rand{177};
    for (unsigned i=0;i<source.size();++i) {
        indices[i]=2*i;
        source[i]={35,nullptr,i%2,i,i%5,1+i%3,10+i%2,nullptr,nullptr,nullptr};
    }
    const auto backup=source;
    auto writes=std::span{source};
    auto info=std::span{indices};
    const auto check=[&](ObjectMotionWriteScratch& s, size_t first, size_t count) {
        auto out=s.Prepare(writes.subspan(first,count),info.subspan(first,count),b,im);
        assert(out.size()==count);
        for (size_t i=0;i<count;++i) {
            auto expect=source[first+i];
            if (expect.dstSet==0) expect.pBufferInfo=&b[indices[first+i]];
            else expect.pImageInfo=&im[indices[first+i]];
            expect.dstSet=0;
            assert(out[i]==expect);
        }
    };
    size_t old_small_allocs=0, new_small_allocs=0;
    for (unsigned pass=0;pass<120;++pass) {
        ObjectMotionWriteScratch s;
        std::vector<VkWriteDescriptorSet> original;
        size_t n=allocs;
        original.assign(source.begin(), source.begin()+16);
        old_small_allocs+=allocs-n;
        n=allocs;
        for (size_t i=0;i<16;++i) check(s,i,16-i);
        check(s,0,0);
        new_small_allocs+=allocs-n;
        assert(s.overflow.capacity()==0);
    }
    assert(old_small_allocs==120 && new_small_allocs==0);
    ObjectMotionWriteScratch s;
    check(s,0,16);
    size_t n=allocs;
    check(s,0,17);
    assert(allocs==n+1);
    check(s,0,96);
    n=allocs;
    for (unsigned i=0;i<32768;++i) {
        const size_t first=rand()%source.size();
        const size_t count=rand()%(source.size()+1-first);
        check(s,first,count);
    }
    assert(allocs==n && backup==source);
    std::cout<<"Fresh small passes: "<<old_small_allocs<<" -> "<<new_small_allocs
             <<" allocations; 32,768 mixed ranges equivalent; capacity reused after peak\n";
}
"""

def main():
    cpp = Path(sys.argv[1]).read_text(encoding="utf-8")
    begin = cpp.index("    struct ObjectMotionWriteScratch {")
    end = cpp.index("    /// Draws the kept opaque draws", begin)
    assert "write_scratch.Prepare(std::span{objmv_writes}.subspan" in cpp[end:]
    with tempfile.TemporaryDirectory() as tmp:
        exe, src = Path(tmp)/"probe", Path(tmp)/"probe.cpp"
        src.write_text(PROBE.replace("/* SCRATCH */", cpp[begin:end]), encoding="utf-8")
        for flags in (["-O3"], ["-O1", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]):
            subprocess.run([os.getenv("CXX","g++"),"-std=c++20",*flags,str(src),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)

if __name__ == "__main__":
    main()
