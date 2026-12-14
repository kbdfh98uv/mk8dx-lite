#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the production flight-pool helpers with original Vulkan mocks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]).read_text()
begin = source.index("    VkResult AllocateFlightDescriptors(")
end = source.index("    bool CreateSamplers()", begin)
helpers = source[begin:end]
assert source.count("AllocateFlightDescriptors(") == 3  # helper, graphics, FSR
assert source.count("ResetFlightDescriptors(") == 2
assert "vk.vkAllocateDescriptorSets(device, &info, sets)" in helpers
assert "descriptor_pool" not in source  # allocations cannot read the old alias
assert source.index("vk.vkWaitForFences(device, 1, &flights[next_flight].fence") < source.index(
    "        ResetFlightDescriptors();")
code = r"""
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
using VkDescriptorPool = unsigned;
using VkDescriptorSet = unsigned;
using VkResult = int;
enum { VK_SUCCESS = 0, VK_ERROR_UNKNOWN = -13 };
struct VkDescriptorSetAllocateInfo { unsigned descriptorPool{}, descriptorSetCount{}; };

struct Driver {
    unsigned allocations{}, resets{};
    bool alloc_fails{}, reset_fails{}, fence_waited{};
    std::array<unsigned,2> live{};
    unsigned expected_pool{};
    VkResult vkAllocateDescriptorSets(int, VkDescriptorSetAllocateInfo* info, VkDescriptorSet* sets){
        assert(info->descriptorPool==expected_pool);
        ++allocations;
        if(alloc_fails)return VK_ERROR_UNKNOWN;
        for(unsigned i=0;i<info->descriptorSetCount;++i) sets[i]=1+live[expected_pool-1]++;
        return VK_SUCCESS;
    }
    VkResult vkResetDescriptorPool(int, VkDescriptorPool pool, int flags){
        assert(fence_waited && pool==expected_pool && flags==0);
        ++resets;
        if(reset_fails)return VK_ERROR_UNKNOWN;
        live[pool-1]=0;return VK_SUCCESS;
    }
};
struct Fixture {
    struct Flight{VkDescriptorPool descriptors; bool descriptors_used{};};
    std::array<Flight,2> flights{{{1,false},{2,false}}};
    unsigned flight{};
    int device{};
    Driver vk;
    HELPERS
};
int main(){
    size_t cases{};
    for(unsigned mask=0;mask<4096;++mask){
        Fixture f;
        std::array<bool,2> dirty{};
        unsigned allocations{},resets{};
        for(unsigned frame=0;frame<32;++frame){
            unsigned slot=(frame+((mask>>(frame%12))&1))%2;
            f.flight=slot;
            f.vk.expected_pool=slot+1;
            f.vk.reset_fails=(mask&7u) == frame%23;
            f.vk.fence_waited=true;
            if(dirty[slot]){
                ++resets;
                if(!f.vk.reset_fails) dirty[slot]=false;
            }
            f.ResetFlightDescriptors();
            f.vk.fence_waited=false;
            assert(f.vk.resets==resets && f.flights[slot].descriptors_used==dirty[slot]);
            const unsigned n=(mask>>(frame%10))%4;
            for(unsigned i=0;i<n;++i){
                VkDescriptorSetAllocateInfo info{0, i%2+1};
                VkDescriptorSet sets[2]{};
                f.vk.alloc_fails=(i+mask)%3==0;
                auto got=f.AllocateFlightDescriptors(info,sets);
                assert((got==VK_SUCCESS)==!f.vk.alloc_fails);
                assert(f.vk.allocations==++allocations);
                dirty[slot]=true;
            }
            for(unsigned i=0;i<2;++i)assert(f.flights[i].descriptors_used==dirty[i]);
            ++cases;
        }
    }
    Fixture empty;
    for(unsigned i=0;i<120;++i){empty.flight=i%2;empty.ResetFlightDescriptors();}
    assert(empty.vk.resets==0);
    std::cout<<cases<<" flight transitions and 120 empty frames checked\n";
}
"""
with tempfile.TemporaryDirectory() as tmp:
    src=Path(tmp)/"fixture.cpp"
    exe=Path(tmp)/"fixture"
    src.write_text(code.replace("HELPERS", helpers))
    subprocess.run([os.environ.get("CXX","g++"),"-std=c++20","-O2","-fno-pie","-no-pie",
                    "-fsanitize=address,undefined",str(src),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],env=dict(os.environ,ASAN_OPTIONS="detect_leaks=0"),check=True)
