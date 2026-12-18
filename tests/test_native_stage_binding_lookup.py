#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check native stage binding slots across shader stages."""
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
#include <string>
#include <utility>
#include <vector>
using u32=uint32_t;
using u64=uint64_t;
static unsigned mappings=0;
namespace Shader {
enum class Stage { VertexB, TessellationControl, TessellationEval, Geometry, Fragment, Compute, VertexA };
struct Info { std::vector<u32> descriptors; u32 loads; };
}
/* MAP */
struct ProgramEntry {
    struct Stage {
        Shader::Stage stage;
        int module;
        Shader::Info info;
        u64 data;
        std::vector<u32> spirv;
        u64 constants;
        u32 vertex_inputs=0;
        int nvn_stage=0;
    };
    std::vector<Stage> stages;
};
u64 ConstantsAddress(u64 a) { return a+12; }
u32 VertexInputMask(u32 v) { return v ^ 0x12345678u; }
int main() {
    using E=Shader::Stage;
    constexpr std::array expected{0,3,4,2,1,0,0};
    const int module=1;
    std::mt19937 rng{178};
    for (unsigned pass=0;pass<128;++pass) {
        ProgramEntry entry;
        entry.stages.reserve(expected.size());
        for (size_t si=0;si<expected.size();++si) {
            const auto len=1+rng()%64;
            const u32 mask=rng();
            struct Translation { E stage; Shader::Info info; u64 data; };
            Translation t{static_cast<E>(si),{std::vector<u32>(len,mask),mask},si+64};
            /* STORE */
            assert(stage.info.descriptors==t.info.descriptors);
            assert(stage.nvn_stage==expected[si] && stage.module==module && stage.constants==si+76);
            assert(stage.vertex_inputs==(si==0?VertexInputMask(mask):0));
        }
        for (unsigned i=0;i<2048;++i) {
            const auto index=rng()%expected.size();
            const auto& stage=entry.stages[index];
            /* LOOKUP */
            assert(nvn_stage==expected[index]);
        }
    }
    assert(mappings==896);
    std::cout<<"262,144 equivalent binding lookups; 896 build-time mappings, no draw-time mappings\n";
}
"""

def main():
    cpp=Path(sys.argv[1]).read_text(encoding="utf-8")
    def section(a,b):
        return cpp[cpp.index(a):cpp.index(b,cpp.index(a))]
    src=PROBE.replace("/* MAP */",section("int NvnStage(", "VkShaderStageFlagBits VkStage").replace("    switch", "    ++mappings;\n    switch",1))
    src=src.replace("/* STORE */",section("            entry.stages.push_back({t.stage,","            entry.stages.back().module_token"))
    src=src.replace("/* LOOKUP */",section("            const int nvn_stage = stage.nvn_stage;", "            VkWriteDescriptorSet w"))
    with tempfile.TemporaryDirectory() as tmp:
        exe,path=Path(tmp)/"probe",Path(tmp)/"probe.cpp"
        path.write_text(src,encoding="utf-8")
        for flags in (["-O3"],["-O1","-fsanitize=address,undefined","-fno-pie","-no-pie"]):
            subprocess.run([os.getenv("CXX","g++"),"-std=c++20",*flags,str(path),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)

if __name__=="__main__":
    main()
