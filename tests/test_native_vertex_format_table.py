#!/usr/bin/env python3
"""Compare the vertex format lookup and complete vertex layouts before/after 0180.

Pass the renderer source before and after applying patch 0180 and the Vulkan
headers directory. Use --bench for timings or --sanitize for ASan and UBSan.
"""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

def get(p,name):
 s=Path(p).read_text(); i=s.index(name); i=s.rfind('\n',0,i)+1; a=s.index('{',i); n=1; b=a
 while n:
  b+=1;n+=(s[b]=='{')-(s[b]=='}')
 return s[i:b+1]
headers = r'''#include <vulkan/vulkan.h>
#include <array>
#include <bit>
#include <chrono>
#include <cassert>
#include <cstdint>
#include <random>
#include <vector>
#include <cstdio>
#include <algorithm>
using u32=uint32_t; using s32=int32_t; using u8=uint8_t;
namespace Shader { enum class Stage { VertexB, Other }; }
struct ProgramEntry { struct Stage { Shader::Stage stage; u32 vertex_inputs; }; };
struct PipelineWalkState { std::vector<u32> attribs,streams; };
static constexpr u32 kZeroStream=0xff;
'''

body = r'''
bool eq(const VertexLayout&a,const VertexLayout&b){
 if(a.streams!=b.streams||a.binds.size()!=b.binds.size()||a.attrs.size()!=b.attrs.size()) return false;
 for(size_t i=0;i<a.binds.size();++i){ const auto x=a.binds[i],y=b.binds[i]; if(x.binding!=y.binding||x.stride!=y.stride||x.inputRate!=y.inputRate)return false;}
 for(size_t i=0;i<a.attrs.size();++i){ const auto x=a.attrs[i],y=b.attrs[i]; if(x.binding!=y.binding||x.offset!=y.offset||x.location!=y.location||x.format!=y.format)return false;}
 return true;
}
struct Case{ProgramEntry::Stage shader; PipelineWalkState state;};
using Fn=void (*)(const ProgramEntry::Stage&,const PipelineWalkState&,VertexLayout&);
int main(int argc,char**){
 std::mt19937 rng(1818); VertexLayout a,b;
 for(u32 i=0;i<256;++i) assert(MapVertexFormat(i)==MapVertexFormatTable(i)); std::array<std::vector<Case>,5> groups;
 for(u32 i=0;i<65536;++i){
  u32 k=i%5; Case x{{i%127?Shader::Stage::VertexB:Shader::Stage::Other, static_cast<u32>(rng())},{}};
  auto& s=x.state;
  if(k<4){
   const u32 attrs=1u<<(k+1); x.shader.vertex_inputs=(1u<<attrs)-1;
   for(u32 j=0;j<attrs;++j){u32 f=1+rng()%48, stream=k==3?j:rng()%(k+2); if(i%128==3&&j==0)f=0; else if(k==2 && j%3==2) f=105; else if(k==3 && j%3==2) f=81+rng()%28;
    s.attribs.push_back(stream|((rng()%1024)<<7)|(f<<21));}
   s.streams.resize(32);
  }else{
   s.attribs.resize(rng()%33); for(auto& z:s.attribs)z=rng();
   s.streams.resize(rng()%33);
  }
  for(auto& z:s.streams) z=4*(rng()%32);
  ComputeVertexLayoutInto(x.shader,s,a); Candidate(x.shader,s,b);
  assert(eq(a,b));
  if(groups[k].size()<512)groups[k].push_back(std::move(x));
 }
 // Exercise all 17 concurrent bindings, with the zero stream assigned first, last or between.
 for(u32 zero=0;zero<=16;++zero){
  Case x{{Shader::Stage::VertexB,0x1ffff},{{},{}}};
  for(u32 i=0,j=0;i<=16;++i)x.state.attribs.push_back(i==zero?0:((105u<<21)|j++));
  ComputeVertexLayoutInto(x.shader,x.state,a); Candidate(x.shader,x.state,b);
  assert(a.binds.size()==17&&eq(a,b));
 }
 puts("All 256 format IDs and 65553 layouts match");
 if(argc<2)return 0;
 Fn f[]={ComputeVertexLayoutInto,Candidate};
 uint64_t sum=0;
 for(auto& g:groups){
  double times[2][9];
  for(int j=0;j<9;++j) for(int k=0;k<2;++k){
   int v=(j+k)%2; const auto start=std::chrono::steady_clock::now();
   for(int run=0;run<512;++run) for(auto& x:g){ f[v](x.shader,x.state,a); sum+=a.attrs.size()+(a.attrs.empty()?0:a.attrs.back().binding); }
   times[v][j]=std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-start).count()/(512*g.size());
  }
  for(auto& t:times){ std::sort(t,t+9); printf(" %.2f",t[4]);} puts("");
 }
 printf("%llu\n",static_cast<unsigned long long>(sum));
}
'''



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--vulkan-include", type=Path, required=True)
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()

    before = args.before
    after = args.after
    o = get(before, 'static void ComputeVertexLayoutInto(')
    v = get(after, 'static void ComputeVertexLayoutInto(').replace('ComputeVertexLayoutInto', 'Candidate')
    parts = (get(before,'VkFormat MapVertexFormat('),get(after,'VkFormat MapVertexFormat(').replace('MapVertexFormat','MapVertexFormatTable'),get(before,'struct VertexLayout {')+';',o,v.replace('MapVertexFormat','MapVertexFormatTable'))
    with tempfile.TemporaryDirectory() as temp:
        cpp = Path(temp) / "layout.cpp"
        binary = cpp.with_suffix("")
        cpp.write_text("\n".join((headers, *parts, body)), encoding="utf-8")
        flags = ["-O3"]
        if args.sanitize:
            flags = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        command = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*command, "-std=c++20", "-I", str(args.vulkan_include),
                        *flags, str(cpp), "-o", str(binary)], check=True)
        subprocess.run([str(binary), *(["bench"] if args.bench else [])], check=True)


if __name__ == "__main__":
    main()
