#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the recording path preserves object-motion raster state at each draw."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SOURCE = r"""
#include <array>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <random>
using u32=uint32_t;
using VkPipeline=int;
constexpr int VK_NULL_HANDLE=0, VK_PIPELINE_BIND_POINT_GRAPHICS=1;
struct VkViewport { float x,y,width,height,minDepth,maxDepth; };
struct VkRect2D { struct { int x,y; } offset; struct {u32 width,height;} extent; };
/* DYNAMIC */
struct Draw { VkPipeline pipeline; VkViewport vp; VkRect2D sc; float bias[3]; };
using V=std::array<u32,6>;
using S=std::array<u32,4>;
using B=std::array<u32,3>;
V viewport(const VkViewport& v) {
    return {std::bit_cast<u32>(v.x),std::bit_cast<u32>(v.y),std::bit_cast<u32>(v.width),
            std::bit_cast<u32>(v.height),std::bit_cast<u32>(v.minDepth),std::bit_cast<u32>(v.maxDepth)};
}
S scissor(const VkRect2D& s) {
    return {u32(s.offset.x),u32(s.offset.y),s.extent.width,s.extent.height};
}
B bias(float x,float y,float z) { return {std::bit_cast<u32>(x),std::bit_cast<u32>(y),std::bit_cast<u32>(z)}; }
struct Driver {
    V v{}; S s{}; B b{};
    unsigned writes[3]{}, binds=0, valid=0;
    void vkCmdBindPipeline(int,int,int) { valid=0; ++binds; }
    void vkCmdSetViewport(int,int,int,const VkViewport* ptr) { v=viewport(*ptr); valid|=1; ++writes[0]; }
    void vkCmdSetScissor(int,int,int,const VkRect2D* ptr) { s=scissor(*ptr); valid|=2; ++writes[1]; }
    void vkCmdSetDepthBias(int,float x,float y,float z) { b=bias(x,y,z); valid|=4; ++writes[2]; }
};
int main() {
    const bool force=std::getenv("KARTRECOMP_NATIVE_NO_BIND_REUSE")!=nullptr;
    std::mt19937 rng(176);
    unsigned sum=0, expected=0, cmd=1;
    for (unsigned pass=0;pass<=1024;++pass) {
        Driver vk;
        VkPipeline last_draw_pipeline=0;
        /* DECL */
        Draw d{1,{1,2,640,360,0,1},{{0,0},{640,360}},{1,0,1}};
        Draw prev=d;
        for (unsigned i=0;i<256;++i) {
            if (pass) {
                if (rng()%7==0) d.pipeline=1+(rng()%5);
                if (rng()%4==0) d.vp.x=std::bit_cast<float>(u32(rng()%2)<<31);
                if (rng()%9==0) d.vp.maxDepth=(rng()%2)?1:0.5f;
                if (rng()%5==0) d.sc.offset.x=int(rng()%3)-1;
                if (rng()%6==0) d.sc.extent.width=320+(rng()%3);
                if (rng()%8==0) d.bias[1]=std::bit_cast<float>(0x7fc00000u|u32(rng()%3));
            }
            /* BIND */
            /* RECORD */
            const bool fresh=force || !i || d.pipeline!=prev.pipeline;
            expected += unsigned(fresh || viewport(d.vp)!=viewport(prev.vp)) +
                        unsigned(fresh || scissor(d.sc)!=scissor(prev.sc)) +
                        unsigned(fresh || bias(d.bias[0],d.bias[1],d.bias[2])!=bias(prev.bias[0],prev.bias[1],prev.bias[2]));
            prev=d;
            assert(vk.valid==7 && last_draw_pipeline==0 && vk.v==viewport(d.vp) && vk.s==scissor(d.sc));
            assert(vk.b==bias(d.bias[0],d.bias[1],d.bias[2]));
        }
        const auto calls=vk.writes[0]+vk.writes[1]+vk.writes[2];
        if (!pass) assert(calls==(force?768:3) && vk.binds==1);
        sum+=calls;
        assert(sum==expected);
    }
    std::cout<<"262,400 synthetic draws; dynamic calls: "<<sum<<"; force: "<<force<<"\n";
}
"""

def main():
    cpp = Path(sys.argv[1]).read_text(encoding="utf-8")
    begin = cpp.index("    void RunObjectMotion(")
    end = cpp.index("        objmv_prev.swap(objmv_cur);", begin)
    replay = cpp[begin:end]
    def section(src, a, b):
        start = src.index(a)
        return src[start:src.index(b, start)]
    src = SOURCE
    for name, value in {
        "DYNAMIC": section(cpp, "struct DrawDynamicState {", "// Strict, bounded decimal"),
        "DECL": section(replay, "        VkPipeline bound", "        for (const ObjMvDraw&"),
        "BIND": section(replay, "            if (d.pipeline != bound)", "            if (d.push)"),
        "RECORD": section(replay, "            if (motion_dynamic.Viewport", "            if (d.vb_count)"),
    }.items():
        src = src.replace(f"/* {name} */", value)
    with tempfile.TemporaryDirectory() as tmp:
        exe, path = Path(tmp)/"probe", Path(tmp)/"probe.cpp"
        path.write_text(src, encoding="utf-8")
        for flags in (["-O3"], ["-O1", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]):
            subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                            *flags, str(path), "-o", str(exe)], check=True)
            env = os.environ.copy()
            env.pop("KARTRECOMP_NATIVE_NO_BIND_REUSE", None)
            subprocess.run([str(exe)], env=env, check=True)
            env["KARTRECOMP_NATIVE_NO_BIND_REUSE"] = "1"
            subprocess.run([str(exe)], env=env, check=True)

if __name__ == "__main__":
    main()
